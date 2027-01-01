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
from collections.abc import Callable
from pathlib import Path

from . import SEED
from .evaluation import PENDING, REASONS, STAGES
from .projections import ORDERED_KINDS, POLICY_VERSION, TAGGER_LABELS
from .records import KINDS, MAX_CHARS, RecordError
from .rules import (
    ABSENCE_CUES,
    CORRECTION_CUES,
    DELAY_CUES,
    LEXICON,
    LEXICON_VERSION,
    OBJECT_PHRASES,
    SUBJECT_CUES,
)

# 5 replaces the `unfiltered_*` metrics with the `accounting` block, which says
# what each prediction stage received, emitted and cost; separates the prediction
# stage from the build that ran inference and from the run type whose evidence a
# decision needs; and adds the `rules.*` identities the scorer computes for the
# steps a run executed here. The declared `filters.context` and `filters.kinds`
# stay, and stay required of an already filtered pass: they describe filtering
# this checkout never ran and no computed identity replaces them. Every other
# field version 4 reported keeps its name and its meaning. A schema 4 record is
# still readable as itself, but comparing one directly needs its inputs rescored
# here.
# Schema 6 adds policy 2.0.0 error reasons, reviewed outcomes, confirmed
# false events and the wrong-note rate among notes with drafts. Rescore
# older inputs before comparing runs, even with an unchanged checkpoint.
SCHEMA_VERSION = 6
MODES = ("exploratory", "decision")
# The primary seed comes from the lock. The two finalist replicates are fixed by
# the experiment matrix, before any score, and are declared here rather than in
# the lock: they belong to one sweep, not to the project's own determinism.
REPLICATE_SEEDS = (2029, 3511)
SEEDS = (SEED, *REPLICATE_SEEDS)
# How a result was built, independent of the prediction stage ``STAGES`` declares
# and split from it deliberately: ``STAGES`` belongs to the scorer that applies
# it, which is why the import above runs this way round, and ``BUILDS`` to the
# provenance shapes keyed on it below. No scorer can tell an exported or quantized
# artifact from the checkpoint, so the caller states it: a prefiltered native run
# and a raw quantized one are both recordable, and different questions.
BUILDS = ("native", "onnx-fp32", "onnx-int8")
# What produced the predictions, which is what decides the evidence a decision
# run must carry: a rules-only baseline has no training run and no checkpoint,
# where a trained candidate has all of it. The table below is versioned so a
# report can say which edition of these requirements it was checked against.
# Other run types are added by the experiments that produce them, not ahead of
# them: an untuned reference belongs to
# [issue 4](https://github.com/Rhovian/sym-model/issues/4).
EVIDENCE_VERSION = 1
# The filters this scorer applies itself, in the order the accounting records
# them. The context and kind rules run after these, from `sym_model.rules`, and
# are identified by their own digests rather than named here.
POST_PROCESSING = ["confidence", "conflicts", "occurrence"]
# A research comparison scores development predictions. A separate evaluator
# opens the sealed tests under the frozen protocol, never this scorer.
SPLITS = ("dev",)
_DIGEST = re.compile(r"[0-9a-f]{64}")
_REVISION = re.compile(r"[0-9a-f]{40}")
#: A lexicon version. Checked for shape so an earlier one stays comparable.
_VERSION = re.compile(r"\d{1,4}(\.\d{1,4}){2}")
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
    # A checkpoint can be scored at a clean checkout it was never trained at,
    # so the training code and environment are declared separately.
    "training.revision": "revision",
    "training.uv_lock": "digest",
    "training.environment": "digest",
    # What turned text into claims and what withheld one, for the steps this run
    # executed here: computed from the code and tables that ran, restated by the
    # record and checked against them. A run that executed a step elsewhere, or
    # not at all, has no such identity and declares none.
    "rules.label_schema": "digest",
    "rules.rule_set": "digest",
    "rules.matcher": "digest",
    "rules.lexicon": "digest",
    "rules.context": "digest",
    "rules.kinds": "digest",
    # Filtering that ran before the CLI saw a prediction. The producer declares
    # it, the scorer checks its shape alone, and it is never compared with a
    # local identity, because no local step corresponds to it.
    "filters.context": "digest",
    "filters.kinds": "digest",
    "hardware": "hardware",
    "training_command": "argv",
    "outputs.predictions": "digest",
}
#: Which rule steps a run executes in this checkout, by run type and prediction
#: stage. This is the single source of the identities a report publishes, the
#: evidence a decision run must restate and the bindings the scorer checks, so a
#: step that never ran cannot acquire a hash from any of the three. The matcher
#: and the lexicon run only where the dictionary produced the predictions; the
#: context and kind rules run wherever the scorer applies them, which is a raw
#: pass. An already filtered pass executes none of them here.
LOCAL_RULES: dict[tuple[str, str], tuple[str, ...]] = {
    ("rules", "raw"): ("matcher", "lexicon", "context", "kinds"),
    ("trained", "raw"): ("context", "kinds"),
    ("trained", "filtered"): (),
}
#: Every run type the table above defines, so the two cannot drift apart.
RUN_TYPES = tuple(dict.fromkeys(run_type for run_type, _ in LOCAL_RULES))
#: What a producer declares about filtering the scorer never saw. Required of an
#: already filtered pass, which cannot otherwise say which filtering produced its
#: numbers, and inapplicable to a pass whose rule stages ran here.
UPSTREAM = ("filters.context", "filters.kinds")
# The evidence every run carries: the notes it scored, the threshold and
# post-processing it applied, the reader and policy digests, the machine and the
# predictions it produced.
_SHARED = (
    "data_manifest.split",
    "data_manifest.sha256",
    "data_manifest.notes",
    "filters.threshold",
    "filters.post_processing",
    "rules.label_schema",
    "rules.rule_set",
    "hardware",
    "outputs.predictions",
)
#: Evidence only a run with a model behind it can have.
_MODEL_ONLY = (
    "checkpoint.revision",
    "checkpoint.sha256",
    "tokenizer.revision",
    "tokenizer.sha256",
    "epochs",
    "configuration.seed",
    "configuration.sha256",
    "training.revision",
    "training.uv_lock",
    "training.environment",
    "training_command",
)
#: Evidence a run type may carry and is checked on, without needing it. A rules
#: run may pin extra configuration; it has no seed, because nothing in the
#: matcher or the rules is sampled.
OPTIONAL: dict[str, tuple[str, ...]] = {"rules": ("configuration.sha256",), "trained": ()}
#: The one value a sidecar may put at a path its run type has no evidence for.
INAPPLICABLE = "inapplicable"
# A converted build also has to say how it was built.
BUILD_SHAPES: dict[str, dict[str, str]] = {
    "onnx-fp32": {"export.runtime": "label", "export.sha256": "digest"},
    "onnx-int8": {
        "export.runtime": "label",
        "export.sha256": "digest",
        "quantization.method": "label",
        "quantization.sha256": "digest",
    },
}
# One entry per build path. Both converted builds declare the export pair, and a
# repeated declared subfield would name the same changed field twice.
_BUILD_PATHS = tuple(dict.fromkeys(p for extra in BUILD_SHAPES.values() for p in extra))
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
        "accounting",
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


def rule_fields(run_type: str, stage: str) -> tuple[str, ...] | None:
    """What a run of this shape publishes under `lineage.rules`, or None if no
    such run exists. The lexicon version travels with the lexicon, so only a run
    that matched against it reports one."""
    steps = LOCAL_RULES.get((run_type, stage))
    return None if steps is None else (*(("version",) if "lexicon" in steps else ()), *steps)


def executed(run_type: str, stage: str) -> dict[str, str]:
    """The rule identities this run actually produced, and nothing else.

    A step that ran elsewhere or not at all gets no entry, rather than a hash of
    local code it never touched, and nothing is digested for it either: a run
    that executed no rule step reads no source and returns an empty block.

    Each digest covers one step's own table beside the source of
    `sym_model/rules.py`, so a changed term moves the lexicon alone and a changed
    cue the context rules alone, but an edit anywhere in that file — a comment
    included — moves the matcher, the context and the kind identities together.
    The digests separate the tables, not the code.
    """
    if (fields := rule_fields(run_type, stage)) is None:
        raise RecordError("no run of that type produces predictions at that stage")
    if not fields:
        return {}
    source = _source("sym_model/rules.py")
    identify: dict[str, Callable[[], str]] = {
        "version": lambda: LEXICON_VERSION,
        "matcher": lambda: _digest(source, _source("sym_model/records.py")),
        "lexicon": lambda: _digest(LEXICON_VERSION, sorted(LEXICON.items())),
        "context": lambda: _digest(source, ABSENCE_CUES, DELAY_CUES, SUBJECT_CUES, CORRECTION_CUES),
        "kinds": lambda: _digest(source, OBJECT_PHRASES),
    }
    return {field: identify[field]() for field in fields}


def _shapes(build: str) -> dict[str, str]:
    """Every path any run may declare, with the shape each has to hold."""
    return {**SHAPES, **BUILD_SHAPES.get(build, {})}


def _expected(run_type: str, stage: str, build: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """What this run must declare, and what it may not declare at all.

    Version 1 of the table in [the protocol](../docs/protocol.md#evidence-by-run-type),
    read off `LOCAL_RULES` so the requirements cannot drift from the identities a
    report publishes. Anything neither required nor optional is inapplicable: the
    sidecar may say so with the sentinel and may not state a value.
    """
    if (steps := LOCAL_RULES.get((run_type, stage))) is None:
        raise RecordError("no run of that type produces predictions at that stage")
    required = (
        *_SHARED,
        *(f"rules.{step}" for step in steps),
        *(UPSTREAM if stage == "filtered" else ()),
        *(() if run_type == "rules" else _MODEL_ONLY),
        *BUILD_SHAPES.get(build, {}),
    )
    permitted = {*required, *OPTIONAL[run_type]}
    # Over every path any run can declare, not only this build's: an export
    # digest is as fabricated on a native run as a checkpoint is on a baseline.
    return required, tuple(p for p in (*SHAPES, *_BUILD_PATHS) if p not in permitted)


def at(run: object, path: str) -> object:
    """Follow a dotted path into a sidecar, or ``None`` where it does not lead.

    A group marked inapplicable marks every field under it, so a run type with
    no checkpoint at all says so once instead of repeating the sentinel at every
    leaf. Nothing else propagates: an absent group is absent, not exempt.
    """
    for key in path.split("."):
        if run == INAPPLICABLE:
            return INAPPLICABLE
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
        case "version":
            return isinstance(value, str) and _VERSION.fullmatch(value) is not None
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


def missing(
    run_type: str, stage: str, build: str, run: object, revision: str | None
) -> tuple[str, ...]:
    """Name every field a decision run of this type lacks or fills with a placeholder.

    Marking a required field inapplicable is a gap, not an exemption: the run
    type is what decides what applies, and a producer cannot waive its own
    evidence by relabelling it.
    """
    gaps = [] if revision else ["source_revision"]
    shapes, (required, _) = _shapes(build), _expected(run_type, stage, build)
    gaps += [
        f"run.{p}"
        for p in required
        if at(run, p) == INAPPLICABLE or not _valid(shapes[p], at(run, p))
    ]
    return tuple(gaps)


def conflicts(
    run_type: str, stage: str, build: str, run: object, bindings: dict[str, object]
) -> tuple[str, ...]:
    """Name declared fields that contradict the run actually being scored.

    Evidence the run type has none of contradicts it too. A rules-only baseline
    naming a checkpoint or a training command has fabricated model provenance,
    so only the explicit sentinel may stand at such a path. A binding this run
    has no shape for is ignored rather than raised on.
    """
    shapes, (_, barred) = _shapes(build), _expected(run_type, stage, build)
    stated = tuple(f"run.{path}" for path in barred if at(run, path) not in (None, INAPPLICABLE))
    checked = {p: v for p, v in bindings.items() if p in shapes and p not in barred}
    return stated + tuple(
        f"run.{path}"
        for path, expected in checked.items()
        if _valid(shapes[path], value := at(run, path)) and value != expected
    )


def summary(run_type: str, stage: str, build: str, run: object) -> dict[str, object] | None:
    """Publish safe values only. Unsafe material is linked by digest, never copied.

    Keys are the declared dotted paths, so an unlisted key cannot reach a report
    even as a name. The whole sidecar is digested so private storage can be
    matched back to this record.
    """
    if not isinstance(run, dict):
        return None
    safe: dict[str, object] = {"sha256": _digest(run)}
    _, barred = _expected(run_type, stage, build)
    for path, kind in _shapes(build).items():
        value = at(run, path)
        # A value at an inapplicable path is a conflict, so it is never published.
        if path in barred or not _valid(kind, value):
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
    build: str,
    run_type: str,
    rules: dict[str, str],
    run: object,
    revision: str | None,
    bindings: dict[str, object],
) -> dict[str, object]:
    """Report the lineage of one run. `rules` is what `executed` returned for
    this run, passed in rather than recomputed, so the identities published here
    and the bindings checked below come from one computation."""
    return {
        "mode": mode,
        "stage": stage,
        "build": build,
        "run_type": run_type,
        "evidence_version": EVIDENCE_VERSION,
        "label_schema": label_schema(),
        "rule_set": rule_set(),
        # Only the steps this run executed here. An empty block is a run that
        # executed none, which is the honest report for an already filtered pass.
        "rules": rules,
        "post_processing": POST_PROCESSING,
        "run": summary(run_type, stage, build, run),
        "missing": list(missing(run_type, stage, build, run, revision)),
        "conflicts": list(conflicts(run_type, stage, build, run, bindings)),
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
        "build",
        "run_type",
        "evidence_version",
        "label_schema",
        "rule_set",
        "rules",
        "post_processing",
        "run",
        "missing",
        "conflicts",
    ),
    # The union, so a comparison walks whichever subset each record published.
    "lineage.rules": ("version", "matcher", "lexicon", "context", "kinds"),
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
        and lineage["build"] in BUILDS
        and lineage["run_type"] in RUN_TYPES
        and isinstance(value["accounting"], dict)
        and bool(value["accounting"])
        and isinstance(identity := lineage["rules"], dict)
        # Exactly the steps this run type and stage execute here, so a record
        # naming an identity its run never produced is not a record, and an
        # impossible pairing of the two is not one either.
        and (fields := rule_fields(lineage["run_type"], lineage["stage"])) is not None
        and identity.keys() == set(fields)
        and all(_valid("digest", d) for step, d in identity.items() if step != "version")
        # The version is checked for shape, not against this checkout's: an
        # earlier lexicon's record stays a record, and `changed` names
        # `lineage.rules.version` as the field that moved.
        and ("version" not in fields or _valid("version", identity["version"]))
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
