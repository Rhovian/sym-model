"""Validate invented JSONL, run the rules baseline and score dev predictions offline."""

import argparse
import dataclasses
import hashlib
import json
import platform
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from . import CANDIDATES, SEED
from .evaluation import APPLIED, FILTERS, STAGES, evaluate
from .lineage import (
    BUILDS,
    MODES,
    POST_PROCESSING,
    SCHEMA_VERSION,
    at,
    canonical,
    changed,
    describe,
    executed,
    fingerprint,
    is_record,
    label_schema,
    rule_set,
)
from .records import Prediction, RecordError, read_notes, read_predictions
from .rules import LEXICON, LEXICON_VERSION, observe

ROOT = Path(__file__).resolve().parents[1]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def source_revision() -> str | None:
    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()

    try:
        if not git("status", "--porcelain"):
            return git("rev-parse", "HEAD")
    except OSError, subprocess.CalledProcessError:
        pass
    return None


def load_json(path: Path) -> object:
    """Read JSON a digest can be taken over.

    `canonical` rejects what JSON decoding accepts but digesting cannot carry:
    NaN, Infinity, an overflowing literal such as 1e400, and an oversized
    integer. Deep nesting exhausts the stack in either the decoder or the
    digest. Catching both here keeps malformed input on the safe diagnostic
    path instead of raising out of the fingerprint later.
    """
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        canonical(value)
    except ValueError, RecursionError:
        raise RecordError("expected finite JSON in a run record or provenance sidecar") from None
    return value


def _as_jsonl(predictions: dict[str, list[Prediction]]) -> bytes:
    """The matcher's own output, in the prediction format, so a baseline run
    hashes and reproduces exactly like a supplied pass."""
    return "".join(
        json.dumps(
            {
                "id": key,
                "spans": [
                    {
                        "kind": claim.span.kind,
                        "start": claim.span.start,
                        "end": claim.span.end,
                        "had": claim.had,
                        "score": claim.score,
                    }
                    for claim in claims
                ],
            },
            sort_keys=True,
        )
        + "\n"
        for key, claims in predictions.items()
    ).encode()


def read_lineage(path: Path | None) -> dict[str, object] | None:
    """Read the sidecar holding provenance the scorer cannot observe."""
    if path is None:
        return None
    supplied = load_json(path)
    if not isinstance(supplied, dict):
        raise RecordError("expected a JSON object of run provenance")
    return supplied


def run(args: argparse.Namespace) -> dict[str, object]:
    if args.command == "lineage":
        records = [load_json(path) for path in args.records]
        # A record from an earlier schema is identifiable rather than mute: it
        # says which version it is, and only its own revision's checkout reads
        # it. Rescore its inputs here to compare the numbers directly.
        if any(
            isinstance(record, dict) and record.get("schema_version") != SCHEMA_VERSION
            for record in records
        ):
            raise RecordError(f"rescore both runs, this checkout reads schema {SCHEMA_VERSION}")
        if not all(is_record(record) for record in records):
            raise RecordError("expected two aggregate run records")
        before, after = (record for record in records if isinstance(record, dict))
        # A hand-edited record no longer digests to its own fingerprint.
        verified = [fingerprint(record) == record["fingerprint"] for record in (before, after)]
        fields = changed(before, after)
        return {
            "reproduced": not fields and all(verified),
            "verified": verified,
            "fingerprint": [record["fingerprint"] for record in (before, after)],
            "changed": fields,
        }
    if args.command in ("prepare", "tokenizers"):
        from .tokenization import check, prepare

        if args.command == "prepare":
            return {"cached": prepare()}
        return {"tokenizers": {name: check(name) for name in CANDIDATES}}

    gold = args.notes.read_bytes()
    notes = read_notes(gold)
    if args.command == "validate":
        return {"notes": len(notes), "sha256": digest(gold)}

    if args.command == "baseline":
        # The matcher reads note text and nothing else, so these predictions are
        # the raw observations by construction rather than by declaration.
        matched = {key: observe(note.text) for key, note in notes.items()}
        predictions = {key: claims for key, (claims, _) in matched.items()}
        dropped, stage, build, run_type = 0, "raw", "native", "rules"
        matching: dict[str, object] | None = {
            "lexicon_version": LEXICON_VERSION,
            "terms": len(LEXICON),
            "matched": sum(len(claims) for claims in predictions.values()),
            # A term the lexicon gives more than one kind, emitted as nothing.
            "abstained": sum(count for _, count in matched.values()),
        }
        outputs = _as_jsonl(predictions)
    else:
        outputs = args.predictions.read_bytes()
        predictions, dropped = read_predictions(outputs, notes)
        stage, matching = args.stage, None
        build, run_type = args.build, "trained"
    candidate = CANDIDATES.get(args.candidate)
    revision = source_revision()
    supplied = read_lineage(args.lineage)
    # The lock pairs each model revision with its tokenizer revision, so both
    # must name it. Without a pinned candidate they still have to agree.
    pinned = candidate["revision"] if candidate else at(supplied, "checkpoint.revision")
    # Fields the scorer can check itself, bound to the run actually being scored.
    # The seed is checked against the declared set by its shape, so a finalist
    # replicate records without touching the lock.
    # Only the rule steps this run executed here. An upstream filter has no local
    # identity to compare with, so it is shape-checked as a producer declaration
    # and never appears as a binding.
    identity = executed(run_type, stage)
    bindings: dict[str, object] = {
        "data_manifest.notes": digest(gold),
        "outputs.predictions": digest(outputs),
        "data_manifest.split": "dev",
        "filters.threshold": args.threshold,
        "filters.post_processing": POST_PROCESSING,
        "rules.label_schema": label_schema(),
        "rules.rule_set": rule_set(),
        # Computed from the code and tables that ran, so a sidecar naming another
        # matcher, lexicon or cue table is a conflict rather than a declaration.
        **{f"rules.{step}": value for step, value in identity.items() if step != "version"},
        "checkpoint.revision": pinned,
        "tokenizer.revision": pinned,
    }
    provenance = describe(
        mode=args.mode,
        stage=stage,
        build=build,
        run_type=run_type,
        rules=identity,
        run=supplied,
        revision=revision,
        bindings=bindings,
    )
    if args.mode == "decision" and (provenance["missing"] or provenance["conflicts"]):
        # Refuse before scoring and before writing the review queue, so a
        # corrected retry still finds its own review path free.
        # Only field names reach this message, never a supplied value.
        faults = [
            f"{label}: {names}"
            for label, names in (
                ("lacks", provenance["missing"]),
                ("contradicted", provenance["conflicts"]),
            )
            if names
        ]
        raise RecordError(f"decision run {', '.join(faults)}")

    scores = evaluate(
        notes, predictions, args.threshold, dropped=dropped, stage=stage, matching=matching
    )
    # The same predictions replayed with the pipeline stopped after each stage,
    # so the final counts at every cut are measured rather than inferred from
    # the accounting beside them. Nothing about the inputs changes between cuts.
    cuts = [cut for cut in APPLIED if stage == "raw" or cut not in FILTERS]
    replay = (
        [
            {
                "stop_after": cut,
                **{
                    field: evaluate(
                        notes,
                        predictions,
                        args.threshold,
                        dropped=dropped,
                        stage=stage,
                        cutoff=cut,
                    ).metrics[field]
                    for field in ("found", "items", "wrong_items", "wrong_notes")
                },
            }
            for cut in cuts
        ]
        if args.replay
        else None
    )
    scores.accounting["replay"] = replay
    if args.review:
        # Note ids and offsets. The caller chose a path outside the checkout.
        with args.review.open("x", encoding="utf-8") as file:
            json.dump([dataclasses.asdict(f) for f in scores.queue], file, indent=2)
            file.write("\n")
    report: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "source_revision": revision,
        "python": platform.python_version(),
        "platform": platform.system(),
        "machine": platform.machine(),
        "project_seed": SEED,
        "candidate": args.candidate,
        "base_revision": candidate["revision"] if candidate else None,
        "threshold": args.threshold,
        "sha256": {
            "notes": digest(gold),
            "predictions": digest(outputs),
            "models.lock.toml": digest((ROOT / "models.lock.toml").read_bytes()),
            "uv.lock": digest((ROOT / "uv.lock").read_bytes()),
        },
        "dropped_invalid_predictions": dropped,
        "lineage": provenance,
        "metrics": scores.metrics,
        # What each stage received, emitted and cost, aggregate only.
        "accounting": scores.accounting,
    }
    report["fingerprint"] = fingerprint(report)
    if args.record:
        output = Path("runs") / f"{args.record}.json"
        output.parent.mkdir(exist_ok=True)
        with output.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2, allow_nan=False)
            file.write("\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="check labeled notes")
    validate.add_argument("notes", type=Path)
    commands.add_parser("prepare", help="download pinned tokenizer assets, the only networked step")
    commands.add_parser("tokenizers", help="check cached tokenizers, windows and offsets offline")
    score = commands.add_parser("evaluate", help="score supplied dev predictions")
    score.add_argument("notes", type=Path)
    score.add_argument("predictions", type=Path)
    score.add_argument("--candidate", choices=["fixture", *CANDIDATES], required=True)
    score.add_argument("--stage", choices=STAGES, default="filtered", help="what was supplied")
    score.add_argument("--build", choices=BUILDS, default="native", help="what ran inference")
    rules = commands.add_parser("baseline", help="run the deterministic rules baseline")
    rules.add_argument("notes", type=Path)
    # The dictionary is the candidate, so there is nothing to choose.
    rules.set_defaults(candidate="rules")
    for scored in (score, rules):
        scored.add_argument("--threshold", type=float, required=True)
        scored.add_argument("--mode", choices=MODES, default="exploratory")
        scored.add_argument("--lineage", type=Path, metavar="PATH", help="run provenance sidecar")
        scored.add_argument("--record", metavar="NAME", help="write a report under runs/")
        scored.add_argument("--review", type=Path, metavar="PATH", help="write the queue to PATH")
        scored.add_argument(
            "--replay",
            action="store_true",
            help="also score the same predictions with the pipeline stopped after each stage",
        )
    compare = commands.add_parser("lineage", help="compare two aggregate run records")
    compare.add_argument("records", type=Path, nargs=2)
    args = parser.parse_args()
    name = getattr(args, "record", None)
    if name is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
        parser.error("use a short lowercase run name with digits or hyphens")
    review = getattr(args, "review", None)
    if review is not None and review.resolve().is_relative_to(ROOT):
        parser.error("write the review queue outside the checkout, it names notes")
    try:
        print(json.dumps(run(args), indent=2, allow_nan=False))
    except RecordError as exc:
        parser.error(str(exc))
    except FileExistsError:
        parser.error("run or review file already exists, choose another name")
    except OSError:
        parser.error("could not read input or create run record")


if __name__ == "__main__":
    main()
