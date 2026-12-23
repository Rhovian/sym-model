"""Connect an aggregate run record to the code, inputs and rules that produced it.

An exploratory run records whatever provenance exists, so dev scoring keeps
working while a candidate is still being explored. A decision run must carry all
of it, in the right shape, agreeing with the run actually scored, and is refused
otherwise, so incomplete evidence is never promoted silently.

Nothing here reads a model. A training run declares what the scorer cannot
observe in a sidecar, and only two things happen to that sidecar: fields the
scorer can check are checked against the real inputs, and nothing else is
published. Free text and any unlisted key are linked by digest, never copied,
because a training command can hold a private path or a credential and a
manifest can hold note text or a writer identifier.
"""

import hashlib
import json
import re
from pathlib import Path

from . import SEED
from .evaluation import PENDING, REASONS
from .projections import ORDERED_KINDS, POLICY_VERSION, TAGGER_LABELS
from .records import KINDS, MAX_CHARS

# 4 adds the three counts policy 1.1.0 needs, which are `wrong_subjects`,
# `unresolved_mentions` and `unresolved_annotations`. Every field version 3
# reported keeps its name and its meaning.
SCHEMA_VERSION = 4
MODES = ("exploratory", "decision")
# The primary seed comes from the lock. The two finalist replicates are fixed by
# the experiment matrix, before any score, and are declared here rather than in
# the lock: they belong to one sweep, not to the project's own determinism.
REPLICATE_SEEDS = (2029, 3511)
SEEDS = (SEED, *REPLICATE_SEEDS)
# A result exists at four points. The metrics block separates raw counts
# (``unfiltered_*``) from filtered ones; only the caller knows which artifact
# produced the predictions, so the stage is declared rather than inferred.
STAGES = ("raw", "filtered", "exported", "quantized")
# The scorer expects both filters to have already run, in this order.
POST_PROCESSING = ["occurrence", "confidence"]
# A research comparison scores development predictions. A separate evaluator
# opens the sealed tests under the frozen protocol, never this scorer.
SPLITS = ("dev",)
_DIGEST = re.compile(r"[0-9a-f]{64}")
_REVISION = re.compile(r"[0-9a-f]{40}")
# A short name, so no path, credential, newline or control character qualifies.
_LABEL = re.compile(r"[\w][\w .+-]{0,63}")

# Dotted sidecar paths a decision run must supply and the shape each must hold.
# ``hardware`` and ``argv`` are structural, so a placeholder string cannot stand
# in for them, and both are published as a digest only: a device name can
# identify a machine and a command line can hold a private path or a credential.
# A ``label`` is a short name the scorer cannot verify at all; see the protocol.
SHAPES: dict[str, str] = {
    "checkpoint.revision": "revision",
    "checkpoint.sha256": "digest",
    "tokenizer.revision": "revision",
    "tokenizer.sha256": "digest",
    "data_manifest.split": "split",
    "data_manifest.sha256": "digest",
    "data_manifest.notes": "digest",
    "epochs": "history",
    "configuration.seed": "seed",
    "configuration.sha256": "digest",
    "filters.threshold": "threshold",
    "filters.post_processing": "post_processing",
    # The protocol says the context and kind filters already ran, so the record
    # has to identify them: the scorer's own two-step list cannot.
    "filters.context": "digest",
    "filters.kinds": "digest",
    # A checkpoint can be scored at a clean checkout it was never trained at,
    # so the training code and environment are declared separately.
    "training.revision": "revision",
    "training.uv_lock": "digest",
    "training.environment": "digest",
    "rules.label_schema": "digest",
    "rules.rule_set": "digest",
    "hardware": "hardware",
    "training_command": "argv",
    "outputs.predictions": "digest",
}
# An exported or quantized result also has to say how it was built.
STAGE_SHAPES: dict[str, dict[str, str]] = {
    "exported": {"export.runtime": "label", "export.sha256": "digest"},
    "quantized": {
        "export.runtime": "label",
        "export.sha256": "digest",
        "quantization.method": "label",
        "quantization.sha256": "digest",
    },
}
# One entry per build path. Both stages declare the export pair, and a repeated
# declared subfield would name the same changed field twice in a comparison.
_BUILD_PATHS = tuple(dict.fromkeys(p for extra in STAGE_SHAPES.values() for p in extra))
# Fields that differ between two reproductions of the same run.
VOLATILE = frozenset({"created_at", "fingerprint"})
RECORD_FIELDS = frozenset(
    {
        "schema_version",
        "created_at",
        "source_revision",
        "python",
        "platform",
        "machine",
        "project_seed",
        "candidate",
        "base_revision",
        "threshold",
        "sha256",
        "dropped_invalid_predictions",
        "lineage",
        "metrics",
        "fingerprint",
    }
)


def canonical(value: object) -> str:
    """One byte sequence per value, independent of field order."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(*parts: object) -> str:
    return hashlib.sha256(canonical(parts).encode()).hexdigest()


def _source(*names: str) -> list[str]:
    """Digest the files implementing a rule, so a changed predicate moves with it."""
    root = Path(__file__).resolve().parents[1]
    return [hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names]


def label_schema() -> str:
    """Moves with the label set, the kind order, the policy version or its text."""
    return _digest(
        POLICY_VERSION,
        ORDERED_KINDS,
        TAGGER_LABELS,
        _source("sym_model/projections.py", "docs/annotation.md"),
    )


def rule_set() -> str:
    """Moves with the reader contract, the error or pending counts, or a predicate."""
    return _digest(
        MAX_CHARS,
        sorted(KINDS),
        REASONS,
        PENDING,
        _source("sym_model/records.py", "sym_model/evaluation.py"),
    )


def _shapes(stage: str) -> dict[str, str]:
    return {**SHAPES, **STAGE_SHAPES.get(stage, {})}


def at(run: object, path: str) -> object:
    """Follow a dotted path into a sidecar, or ``None`` where it does not lead."""
    for key in path.split("."):
        if not isinstance(run, dict):
            return None
        run = run.get(key)
    return run


def _valid(kind: str, value: object) -> bool:
    """Reject a truthy placeholder standing in for real evidence."""
    match kind:
        case "digest" | "revision":
            pattern = _DIGEST if kind == "digest" else _REVISION
            return isinstance(value, str) and pattern.fullmatch(value) is not None
        case "split":
            return value in SPLITS
        case "seed":
            # A predeclared seed, so a replicate is recordable and an
            # undeclared seed is not. See docs/experiments.md.
            return value in SEEDS and type(value) is int
        case "threshold":
            return (
                isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value <= 1
            )
        case "post_processing":
            return value == POST_PROCESSING
        case "history":
            return (
                isinstance(value, list)
                and bool(value)
                and all(
                    isinstance(e, dict)
                    and type(e.get("epoch")) is int
                    and type(e.get("dev_loss")) in (int, float)
                    for e in value
                )
            )
        case "hardware":
            return isinstance(value, dict) and all(
                isinstance(value.get(key), str) and bool(value[key].strip())
                for key in ("device", "platform", "machine")
            )
        case "argv":
            return (
                isinstance(value, list)
                and len(value) >= 2
                and all(isinstance(token, str) and bool(token.strip()) for token in value)
            )
        case _:
            return isinstance(value, str) and _LABEL.fullmatch(value) is not None


def missing(stage: str, run: object, revision: str | None) -> tuple[str, ...]:
    """Name every provenance field a decision run lacks or fills with a placeholder."""
    gaps = [] if revision else ["source_revision"]
    gaps += [f"run.{p}" for p, kind in _shapes(stage).items() if not _valid(kind, at(run, p))]
    return tuple(gaps)


def conflicts(stage: str, run: object, bindings: dict[str, object]) -> tuple[str, ...]:
    """Name declared fields that contradict the run actually being scored."""
    shapes = _shapes(stage)
    return tuple(
        f"run.{path}"
        for path, expected in bindings.items()
        if _valid(shapes[path], value := at(run, path)) and value != expected
    )


def summary(stage: str, run: object) -> dict[str, object] | None:
    """Publish safe values only. Unsafe material is linked by digest, never copied.

    Keys are the declared dotted paths, so an unlisted key cannot reach a report
    even as a name. The whole sidecar is digested so private storage can be
    matched back to this record.
    """
    if not isinstance(run, dict):
        return None
    safe: dict[str, object] = {"sha256": _digest(run)}
    for path, kind in _shapes(stage).items():
        value = at(run, path)
        if not _valid(kind, value):
            continue
        if kind in ("hardware", "argv", "label"):
            value = _digest(value)
        elif kind == "history":
            assert isinstance(value, list)
            value = len(value)  # Per-epoch losses stay in private storage.
        safe[path] = value
    return safe


def describe(
    *,
    mode: str,
    stage: str,
    run: object,
    revision: str | None,
    bindings: dict[str, object],
) -> dict[str, object]:
    return {
        "mode": mode,
        "stage": stage,
        "label_schema": label_schema(),
        "rule_set": rule_set(),
        "post_processing": POST_PROCESSING,
        "run": summary(stage, run),
        "missing": list(missing(stage, run, revision)),
        "conflicts": list(conflicts(stage, run, bindings)),
    }


def fingerprint(report: dict[str, object]) -> str:
    """Digest everything in a report that two reproductions must share."""
    return _digest({key: value for key, value in report.items() if key not in VOLATILE})


# The blocks a comparison walks into, and the declared subfields of each. Nothing
# else is named: an undeclared key could itself be private, and the metrics are
# compared as one block rather than inventoried a second time here.
SUBFIELDS: dict[str, tuple[str, ...]] = {
    "": tuple(sorted(RECORD_FIELDS - VOLATILE)),
    "sha256": ("notes", "predictions", "models.lock.toml", "uv.lock"),
    "lineage": (
        "mode",
        "stage",
        "label_schema",
        "rule_set",
        "post_processing",
        "run",
        "missing",
        "conflicts",
    ),
    "lineage.run": ("sha256", *SHAPES, *_BUILD_PATHS),
}


def is_record(value: object) -> bool:
    """A comparison needs two real run records, so no stray object is reproduced.

    The minimum provenance must be there, values and not only keys: a record
    naming no code, no candidate and no rules is not evidence of a run. The
    source revision stays nullable, which is what an exploratory run on a dirty
    checkout records. Metric names and authenticity are deliberately not checked.
    """
    if not (isinstance(value, dict) and value.keys() == RECORD_FIELDS):
        return False
    inputs, lineage, metrics = value["sha256"], value["lineage"], value["metrics"]
    if not (isinstance(inputs, dict) and isinstance(lineage, dict) and isinstance(metrics, dict)):
        return False
    revision = value["source_revision"]
    return (
        value["schema_version"] == SCHEMA_VERSION
        and _valid("digest", value["fingerprint"])
        and (revision is None or _valid("revision", revision))
        and isinstance(value["candidate"], str)
        and bool(value["candidate"].strip())
        and bool(metrics)
        and all(_valid("digest", d) for d in inputs.values())
        and set(SUBFIELDS["sha256"]) <= inputs.keys()
        and set(SUBFIELDS["lineage"]) <= lineage.keys()
        and lineage["mode"] in MODES
        and lineage["stage"] in STAGES
        and all(_valid("digest", lineage[rule]) for rule in ("label_schema", "rule_set"))
        and all(isinstance(lineage[gap], list) for gap in ("missing", "conflicts"))
        and (lineage["run"] is None or isinstance(lineage["run"], dict))
    )


def changed(before: dict[str, object], after: dict[str, object]) -> list[str]:
    """Name the declared fields two run records disagree on.

    Volatile fields are excluded by comparing the fingerprints, so two genuine
    reproductions with different timestamps agree. A difference outside the
    declared subfields is reported as its block rather than by key name.
    """
    if fingerprint(before) == fingerprint(after):
        return []
    return sorted(_fields(before, after, ""))


def _fields(before: object, after: object, path: str) -> list[str]:
    if before == after:
        return []
    fields = SUBFIELDS.get(path)
    if fields is None or not isinstance(before, dict) or not isinstance(after, dict):
        return [path or "record"]
    names: list[str] = []
    for field in fields:
        child = f"{path}.{field}" if path else field
        names += _fields(before.get(field), after.get(field), child)
    return names or [path or "record"]
