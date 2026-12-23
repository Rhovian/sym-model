"""Validate invented JSONL and score supplied dev predictions without model access."""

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
from .evaluation import evaluate
from .lineage import (
    MODES,
    POST_PROCESSING,
    SCHEMA_VERSION,
    STAGES,
    at,
    changed,
    describe,
    fingerprint,
    is_record,
    label_schema,
    rule_set,
)
from .records import RecordError, read_notes, read_predictions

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


def read_lineage(path: Path | None) -> dict[str, object] | None:
    """Read the sidecar holding provenance the scorer cannot observe."""
    if path is None:
        return None
    supplied = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(supplied, dict):
        raise RecordError("expected a JSON object of run provenance")
    return supplied


def run(args: argparse.Namespace) -> dict[str, object]:
    if args.command == "lineage":
        records = [json.loads(path.read_text(encoding="utf-8")) for path in args.records]
        if not all(is_record(record) for record in records):
            raise RecordError("expected two aggregate run records")
        # A hand-edited record no longer digests to its own fingerprint.
        verified = [fingerprint(record) == record["fingerprint"] for record in records]
        fields = changed(*records)
        return {
            "reproduced": not fields and all(verified),
            "verified": verified,
            "fingerprint": [record["fingerprint"] for record in records],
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

    outputs = args.predictions.read_bytes()
    predictions, dropped = read_predictions(outputs, notes)
    scores = evaluate(notes, predictions, args.threshold, dropped=dropped)
    if args.review:
        # Note ids and offsets. The caller chose a path outside the checkout.
        with args.review.open("x", encoding="utf-8") as file:
            json.dump([dataclasses.asdict(f) for f in scores.queue], file, indent=2)
            file.write("\n")
    candidate = CANDIDATES.get(args.candidate)
    revision = source_revision()
    supplied = read_lineage(args.lineage)
    # The lock pairs each model revision with its tokenizer revision, so both
    # must name it. Without a pinned candidate they still have to agree.
    pinned = candidate["revision"] if candidate else at(supplied, "checkpoint.revision")
    # Fields the scorer can check itself, bound to the run actually being scored.
    # The seed is checked against the declared set by its shape, so a finalist
    # replicate records without touching the lock.
    bindings: dict[str, object] = {
        "data_manifest.notes": digest(gold),
        "outputs.predictions": digest(outputs),
        "data_manifest.split": "dev",
        "filters.threshold": args.threshold,
        "filters.post_processing": POST_PROCESSING,
        "rules.label_schema": label_schema(),
        "rules.rule_set": rule_set(),
        "checkpoint.revision": pinned,
        "tokenizer.revision": pinned,
    }
    provenance = describe(
        mode=args.mode,
        stage=args.stage,
        run=supplied,
        revision=revision,
        bindings=bindings,
    )
    if args.mode == "decision" and (provenance["missing"] or provenance["conflicts"]):
        # Never let incomplete or contradicted evidence stand in for a decision.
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
    score.add_argument("--threshold", type=float, required=True)
    score.add_argument("--candidate", choices=["fixture", *CANDIDATES], required=True)
    score.add_argument("--mode", choices=MODES, default="exploratory")
    score.add_argument("--stage", choices=STAGES, default="filtered")
    score.add_argument("--lineage", type=Path, metavar="PATH", help="run provenance sidecar")
    score.add_argument("--record", metavar="NAME", help="write a new aggregate report under runs/")
    score.add_argument("--review", type=Path, metavar="PATH", help="write the queue to PATH")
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
    except json.JSONDecodeError, UnicodeDecodeError:
        parser.error("expected a JSON run record or provenance sidecar")
    except FileExistsError:
        parser.error("run or review file already exists, choose another name")
    except OSError:
        parser.error("could not read input or create run record")


if __name__ == "__main__":
    main()
