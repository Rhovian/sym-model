import hashlib
import unittest
from pathlib import Path

from sym_model import SEED
from sym_model.evaluation import PENDING, REASONS
from sym_model.lineage import (
    EVIDENCE_VERSION,
    INAPPLICABLE,
    POST_PROCESSING,
    RECORD_FIELDS,
    REPLICATE_SEEDS,
    SCHEMA_VERSION,
    SUBFIELDS,
    canonical,
    changed,
    conflicts,
    describe,
    executed,
    fingerprint,
    is_record,
    label_schema,
    missing,
    rule_set,
    summary,
)
from sym_model.projections import ORDERED_KINDS, POLICY_VERSION, TAGGER_LABELS
from sym_model.records import KINDS, MAX_CHARS, RecordError
from sym_model.rules import LEXICON_VERSION

HEX = "a" * 64
#: The rule steps a baseline executes, in the order a report publishes them.
RULE_STEPS = ("matcher", "lexicon", "context", "kinds")


def _valid_digest(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= set("0123456789abcdef")


REV = "b" * 40
# Every path a filtered trained decision run must carry, named in the order the
# table emits rather than derived from `missing`, so dropping a required path or
# reordering the table is still caught.
REQUIRED = tuple(
    f"run.{path}"
    for group, fields in (
        ("data_manifest", ("split", "sha256", "notes")),
        ("filters", ("threshold", "post_processing")),
        ("rules", ("label_schema", "rule_set")),
        ("", ("hardware",)),
        ("outputs", ("predictions",)),
        # Upstream filtering, which this stage declares and no local step matches.
        ("filters", ("context", "kinds")),
        ("checkpoint", ("revision", "sha256")),
        ("tokenizer", ("revision", "sha256")),
        ("", ("epochs",)),
        ("configuration", ("seed", "sha256")),
        ("training", ("revision", "uv_lock", "environment")),
        ("", ("training_command",)),
    )
    for path in (f"{group}.{f}" if group else f for f in fields)
)
BUILD = {
    "export": {"runtime": "onnxruntime", "sha256": HEX},
    "quantization": {"method": "dynamic int8", "sha256": HEX},
}


def sidecar(**changes: object) -> dict[str, object]:
    run: dict[str, object] = {
        "checkpoint": {"revision": REV, "sha256": HEX},
        "tokenizer": {"revision": REV, "sha256": HEX},
        "data_manifest": {"split": "dev", "sha256": HEX, "notes": HEX},
        "epochs": [{"epoch": 1, "dev_loss": 0.5}],
        "configuration": {"seed": 1729, "sha256": HEX},
        "filters": dict.fromkeys(("context", "kinds"), HEX)
        | {"threshold": 0.7, "post_processing": POST_PROCESSING},
        "training": {"revision": REV, "uv_lock": HEX, "environment": HEX},
        "rules": {"label_schema": HEX, "rule_set": HEX},
        "hardware": {"device": "cpu", "platform": "Darwin", "machine": "arm64"},
        "training_command": ["uv", "run", "--locked", "python", "-m", "sym_model.smoke"],
        "outputs": {"predictions": HEX},
    }
    return {**run, **changes}


RECORD: dict[str, object] = {
    "schema_version": SCHEMA_VERSION,
    "created_at": "2026-12-23T00:00:00+00:00",
    "source_revision": REV,
    "python": "3.14.11",
    "platform": "Darwin",
    "machine": "arm64",
    "project_seed": SEED,
    "candidate": "microsoft/deberta-v3-base",
    "base_revision": REV,
    "threshold": 0.7,
    "dropped_invalid_predictions": 0,
    "sha256": dict.fromkeys(SUBFIELDS["sha256"], HEX),
    "lineage": {
        **dict.fromkeys(("label_schema", "rule_set"), HEX),
        "mode": "decision",
        "stage": "filtered",
        "build": "onnx-int8",
        "run_type": "trained",
        "evidence_version": EVIDENCE_VERSION,
        # A filtered pass executed no rule step here, so it publishes none.
        "rules": {},
        "post_processing": POST_PROCESSING,
        "run": {"sha256": HEX},
        "missing": [],
        "conflicts": [],
    },
    "metrics": {"notes": 3, "recall": 1.0, "gate": "undecided"},
    "accounting": {"stages": [], "matching": None, "understanding": None, "replay": None},
    "fingerprint": HEX,
}


def report(**fields: object) -> dict[str, object]:
    return {"sha256": {"notes": "a"}, "lineage": {"rule_set": "r"}, **fields}


class ProvenanceTest(unittest.TestCase):
    def test_decision_fields_follow_the_build_and_reject_placeholders(self) -> None:
        # Defects: a quantized score recorded without export provenance, and a
        # truthy placeholder or a dropped nested hash passing as evidence. The
        # required provenance follows the build, never the prediction stage.
        placeholders = dict.fromkeys(sidecar(), "recorded")
        cases: tuple[tuple[str, object, str | None, tuple[str, ...]], ...] = (
            ("native", sidecar(), "abc", ()),
            ("onnx-fp32", sidecar(), "abc", ("run.export.runtime", "run.export.sha256")),
            ("onnx-int8", {**sidecar(), **BUILD}, "abc", ()),
            # A clean commit is itself provenance, so a dirty tree cannot decide.
            ("onnx-int8", {**sidecar(), **BUILD}, None, ("source_revision",)),
            # Every placeholder is rejected. The expected gaps are named here, not
            # computed by `missing`, so dropping a required path is still caught.
            ("native", placeholders, "abc", REQUIRED),
            ("native", {}, "abc", REQUIRED),
            ("native", sidecar(epochs=[]), "abc", ("run.epochs",)),
            (
                "native",
                sidecar(configuration={"sha256": HEX}),
                "abc",
                ("run.configuration.seed",),
            ),
            # The matrix fixes two finalist replicates, so both record without
            # touching the lock, and an undeclared seed stays a gap.
            *(
                ("native", sidecar(configuration={"seed": seed, "sha256": HEX}), "abc", ())
                for seed in (SEED, *REPLICATE_SEEDS)
            ),
            (
                "native",
                sidecar(configuration={"seed": 4096, "sha256": HEX}),
                "abc",
                ("run.configuration.seed",),
            ),
            ("native", sidecar(checkpoint={"revision": REV}), "abc", ("run.checkpoint.sha256",)),
            (
                "native",
                sidecar(data_manifest={"split": "sealed", "sha256": HEX, "notes": HEX}),
                "abc",
                ("run.data_manifest.split",),
            ),
        )
        for build, run, revision, gaps in cases:
            with self.subTest(build=build, revision=revision):
                self.assertEqual(missing("trained", "filtered", build, run, revision), gaps)
        # Exploratory scoring records the gaps once instead of refusing.
        described = describe(
            mode="exploratory",
            stage="filtered",
            build="native",
            run_type="trained",
            rules={},
            run={},
            revision=None,
            bindings={},
        )
        self.assertEqual(described["missing"], ["source_revision", *REQUIRED])

    def test_evidence_follows_the_steps_a_run_actually_executed(self) -> None:
        # The defect this exists for: binding and publishing the local matcher,
        # lexicon and rule hashes on every run, including runs where none of
        # those executed, which manufactures provenance to satisfy the schema.
        # Also pinned: a baseline forced to invent a checkpoint or a training
        # history it has none of, the same run passing while it names one
        # anyway, and a producer waiving required evidence by relabelling it.
        shapes: dict[tuple[str, str], tuple[str, ...]] = {
            ("rules", "raw"): ("version", "matcher", "lexicon", "context", "kinds"),
            ("trained", "raw"): ("context", "kinds"),
            ("trained", "filtered"): (),
        }
        for (run_type, stage), fields in shapes.items():
            with self.subTest(run_type=run_type, stage=stage):
                identity = executed(run_type, stage)
                self.assertEqual(tuple(identity), fields)
                # Each step is identified apart, so a changed table moves one.
                digests = [d for step, d in identity.items() if step != "version"]
                self.assertEqual(len(set(digests)), len(digests))
                self.assertTrue(all(_valid_digest(d) for d in digests))
                if fields:
                    self.assertEqual(identity["context"], executed("trained", "raw")["context"])
        self.assertEqual(executed("rules", "raw")["version"], LEXICON_VERSION)
        # No run of that shape exists, so no identity is produced for one.
        with self.assertRaises(RecordError):
            executed("rules", "filtered")

        base: dict[str, object] = {
            "data_manifest": {"split": "dev", "sha256": HEX, "notes": HEX},
            "hardware": {"device": "cpu", "platform": "Darwin", "machine": "arm64"},
            "outputs": {"predictions": HEX},
        }
        rules: dict[str, object] = {
            **base,
            "filters": {"threshold": 0.7, "post_processing": POST_PROCESSING},
            "rules": dict.fromkeys(
                ("label_schema", "rule_set", "matcher", "lexicon", "context", "kinds"), HEX
            ),
            # One sentinel marks a whole group, and the optional column is
            # checked where it is present rather than required.
            **dict.fromkeys(("checkpoint", "tokenizer", "epochs", "training"), INAPPLICABLE),
            "training_command": INAPPLICABLE,
            "configuration": {"seed": INAPPLICABLE, "sha256": HEX},
        }
        self.assertEqual(missing("rules", "raw", "native", rules, REV), ())
        # Each run's own gap list, named rather than derived: a rules run
        # needs no checkpoint, a raw pass no upstream filter digest, and a
        # filtered pass no local rule identity.
        self.assertEqual(
            missing("rules", "raw", "native", base, REV),
            (
                "run.filters.threshold",
                "run.filters.post_processing",
                "run.rules.label_schema",
                "run.rules.rule_set",
                "run.rules.matcher",
                "run.rules.lexicon",
                "run.rules.context",
                "run.rules.kinds",
            ),
        )
        # Evidence a run has no step for contradicts it, in both directions: a
        # rules-only baseline naming a checkpoint, a filtered pass naming a
        # local rule identity, and a raw pass naming an upstream filter.
        for name, run_type, stage, extra, named in (
            (
                "a baseline with a checkpoint",
                "rules",
                "raw",
                {"checkpoint": {"revision": REV}},
                ("run.checkpoint.revision",),
            ),
            (
                "a filtered pass with local rules",
                "trained",
                "filtered",
                {"rules": {"label_schema": HEX, "rule_set": HEX, "context": HEX}},
                ("run.rules.context",),
            ),
            (
                "a raw pass with upstream filters",
                "trained",
                "raw",
                {"filters": {"threshold": 0.7, "post_processing": POST_PROCESSING, "kinds": HEX}},
                ("run.filters.kinds",),
            ),
        ):
            with self.subTest(name):
                run = {**(rules if run_type == "rules" else sidecar()), **extra}
                self.assertEqual(conflicts(run_type, stage, "native", run, {}), named)
        # Nothing a run has no step for reaches a published summary either.
        published = summary("trained", "filtered", "native", {**sidecar(), "rules": {"kinds": HEX}})
        assert published is not None
        self.assertNotIn("rules.kinds", published)
        # Marking required evidence inapplicable is a gap, not an exemption.
        waived = {**rules, "outputs": {"predictions": INAPPLICABLE}}
        self.assertEqual(
            missing("rules", "raw", "native", waived, REV), ("run.outputs.predictions",)
        )

    def test_an_earlier_lexicon_version_stays_comparable_and_is_named(self) -> None:
        # Defect: refusing a record from an earlier lexicon, which would make a
        # baseline result uncomparable the moment a term is added instead of
        # reporting which field moved.
        def baseline(version: str) -> dict[str, object]:
            """A rules-only run record whose lexicon carries the given version."""
            rules: dict[str, str] = {"version": version, **dict.fromkeys(RULE_STEPS, HEX)}
            lineage: dict[str, object] = {
                "mode": "decision",
                "stage": "raw",
                "build": "native",
                "run_type": "rules",
                "evidence_version": EVIDENCE_VERSION,
                "label_schema": HEX,
                "rule_set": HEX,
                "rules": rules,
                "post_processing": POST_PROCESSING,
                "run": {"sha256": HEX},
                "missing": [],
                "conflicts": [],
            }
            return {**RECORD, "lineage": lineage}

        current, older = baseline(LEXICON_VERSION), baseline("0.0.9")
        for record in (current, older):
            self.assertTrue(is_record(record))
        self.assertEqual(changed(current, older), ["lineage.rules.version"])
        # A version that is not a version at all is still refused.
        self.assertFalse(is_record(baseline("latest")))

    def test_declared_evidence_must_match_the_run_scored(self) -> None:
        # Defect: an output hash, threshold or rule digest naming a different run.
        bindings: dict[str, object] = {
            "outputs.predictions": HEX,
            "data_manifest.notes": HEX,
            "filters.threshold": 0.7,
            "filters.post_processing": POST_PROCESSING,
            "rules.rule_set": HEX,
        }
        self.assertEqual(conflicts("trained", "filtered", "native", sidecar(), bindings), ())
        # The lock pairs each model revision with its tokenizer revision, so a
        # diverged pair is a conflict even when both are well formed.
        paired: dict[str, object] = {"checkpoint.revision": REV, "tokenizer.revision": REV}
        self.assertEqual(conflicts("trained", "filtered", "native", sidecar(), paired), ())
        self.assertEqual(
            conflicts(
                "trained",
                "filtered",
                "native",
                sidecar(tokenizer={"revision": "c" * 40, "sha256": HEX}),
                paired,
            ),
            ("run.tokenizer.revision",),
        )
        self.assertEqual(
            conflicts(
                "trained",
                "filtered",
                "native",
                sidecar(outputs={"predictions": "c" * 64}),
                bindings,
            ),
            ("run.outputs.predictions",),
        )
        self.assertEqual(
            conflicts(
                "trained",
                "filtered",
                "native",
                sidecar(filters={"threshold": 0.5, "post_processing": []}),
                bindings,
            ),
            ("run.filters.threshold",),  # the empty list is a gap, not a conflict
        )
        # A field that is absent is reported as missing, never as agreeing.
        self.assertEqual(conflicts("trained", "filtered", "native", {}, bindings), ())
        gaps = missing("trained", "filtered", "native", {}, "abc")
        self.assertIn("run.outputs.predictions", gaps)

    def test_only_safe_values_are_published(self) -> None:
        # Defect: note text, an identifier, a private path or a credential copied
        # out of the sidecar into the aggregate record.
        private = ["scp", "/Users/secret/notes.jsonl", "host:", "#", "token=abc123"]
        run = sidecar(
            training_command=private,
            data_manifest={"split": "dev", "sha256": HEX, "notes": HEX, "writer": "w-0031"},
        )
        published = summary("trained", "filtered", "native", run)
        assert published is not None
        rendered = canonical(published)
        for secret in ("/Users/secret", "token=abc123", "w-0031", "writer", "supervision"):
            self.assertNotIn(secret, rendered)
        # Required free text survives as a digest, so private storage still matches.
        again = summary("trained", "filtered", "onnx-fp32", run)
        assert again is not None
        self.assertEqual(published["training_command"], again["training_command"])
        self.assertNotEqual(published["training_command"], private)
        self.assertEqual(published["epochs"], 1)  # a count, not per-epoch losses
        # A build label is bounded and single line, and is published as a digest.
        for bad in ("/Users/secret/key.pem", "tok=abc123", "onnx\nruntime", "x" * 65, ""):
            with self.subTest(label=bad[:12]):
                built = {**run, **BUILD, "export": {"runtime": bad, "sha256": HEX}}
                gaps = missing("trained", "filtered", "onnx-fp32", built, "abc")
                self.assertIn("run.export.runtime", gaps)
        shown = summary("trained", "filtered", "onnx-int8", {**run, **BUILD})
        assert shown is not None
        for path, group, field in (
            ("export.runtime", "export", "runtime"),
            ("quantization.method", "quantization", "method"),
        ):
            with self.subTest(path=path):
                self.assertNotEqual(shown[path], BUILD[group][field])
        self.assertEqual(published["configuration.seed"], 1729)
        self.assertIsNone(summary("trained", "filtered", "native", "not an object"))

    def test_digests_cover_the_constants_and_the_rule_sources(self) -> None:
        # Defect: a rule digest over constants alone, which leaves a changed word
        # boundary, classification predicate or policy text undetected.
        root = Path(__file__).resolve().parents[1]

        def files(*names: str) -> list[str]:
            return [hashlib.sha256((root / n).read_bytes()).hexdigest() for n in names]

        for computed, parts in (
            (
                label_schema(),
                (POLICY_VERSION, ORDERED_KINDS, TAGGER_LABELS)
                + (files("sym_model/projections.py", "docs/annotation.md"),),
            ),
            (
                rule_set(),
                (MAX_CHARS, sorted(KINDS), REASONS, PENDING)
                + (files("sym_model/records.py", "sym_model/evaluation.py"),),
            ),
        ):
            with self.subTest(parts=len(parts)):
                expected = hashlib.sha256(canonical(list(parts)).encode()).hexdigest()
                self.assertEqual(computed, expected)
        self.assertNotEqual(label_schema(), rule_set())

    def test_comparison_needs_records_names_what_moved_and_never_echoes_a_key(self) -> None:
        first = report(created_at="then", fingerprint="x")
        self.assertEqual(changed(first, report(created_at="now", fingerprint="y")), [])
        self.assertEqual(fingerprint(first), fingerprint(report(created_at="now")))
        self.assertEqual(changed(first, report(sha256={"notes": "b"})), ["sha256.notes"])
        self.assertEqual(changed(first, report(lineage={"rule_set": "s"})), ["lineage.rule_set"])
        # Both converted builds declare the export paths; a changed one is named once.
        built = report(lineage={"run": {"export.sha256": "a"}})
        self.assertEqual(
            changed(built, report(lineage={"run": {"export.sha256": "b"}})),
            ["lineage.run.export.sha256"],
        )
        # An unexpected key could itself be private, whether it sits in one
        # record or in both with different values, so only the parent is named.
        leaky = report(created_at="then", fingerprint="x", lineage={"rule_set": "r", "w-31": 1})
        self.assertEqual(changed(first, leaky), ["lineage"])
        shared = report(lineage={"rule_set": "r", "note Tea, no toast.": 1})
        other = report(lineage={"rule_set": "r", "note Tea, no toast.": 2})
        self.assertEqual(changed(shared, other), ["lineage"])
        self.assertNotIn("Tea", canonical(changed(shared, other)))
        # An unexpected key that agrees is no difference and is still not named.
        self.assertEqual(changed(shared, shared), [])
        self.assertEqual(
            changed(first, report(created_at="then", fingerprint="x", extra=1)), ["record"]
        )
        # Two stray objects are not a reproduction, and the fingerprint is
        # printed back, so free text in that field is not a record either.
        # The positive case is a real report, so acceptance is never promised for
        # a shape the scorer would not produce.
        real = RECORD
        self.assertTrue(is_record(real))
        # The fingerprint is printed back, so free text there is not a record.
        # Asserted against the accepted fixture, which fails on this guard alone.
        self.assertFalse(is_record(real | {"fingerprint": 1}))
        self.assertFalse(is_record(real | {"fingerprint": "writer w-0031 said: Tea."}))
        stub: dict[str, object] = dict.fromkeys(RECORD_FIELDS, 1)
        stub |= {"schema_version": SCHEMA_VERSION, "fingerprint": HEX}
        self.assertFalse(is_record({}))
        self.assertFalse(is_record(dict.fromkeys(RECORD_FIELDS, 1)))
        # Keys alone are not provenance: a record naming no code, candidate or
        # rules is not evidence of a run, whatever its fingerprint recomputes to.
        lineage = real["lineage"]
        assert isinstance(lineage, dict)
        cases: tuple[dict[str, object], ...] = (
            stub,  # the integer 1 for every block
            stub | dict.fromkeys(("sha256", "lineage", "metrics"), {}),  # empty blocks
            real | {"sha256": dict.fromkeys(SUBFIELDS["sha256"], 1)},  # digests as integers
            real | {"lineage": {"mode": "decision"}},  # the block is missing fields
            real | {"metrics": {}},
            real | {"candidate": 1},
            real | {"source_revision": "dirty"},
            real | {"lineage": {**lineage, "mode": "approved"}},
            real | {"lineage": {**lineage, "stage": 1}},
            real | {"lineage": {**lineage, "build": "int8"}},
            real | {"lineage": {**lineage, "run_type": "untuned"}},
            # A filtered pass executed no rule step, so naming one is not a record.
            real | {"lineage": {**lineage, "rules": {"matcher": HEX}}},
            # A record with no stage accounting at all is not a schema 5 record.
            real | {"accounting": {}},
            real | {"accounting": 1},
            real | {"lineage": {**lineage, "rule_set": 1}},
            real | {"lineage": {**lineage, "label_schema": "stale"}},
            real | {"lineage": {**lineage, "missing": 1}},
            real | {"lineage": {**lineage, "conflicts": None}},
            real | {"lineage": {**lineage, "run": 1}},
        )
        for index, broken in enumerate(cases):
            with self.subTest(case=index):
                self.assertFalse(is_record(broken))
        # An exploratory run on a dirty checkout records a null revision, and
        # with no sidecar a null run. The comparator checks shape and checksum;
        # decision eligibility is the scorer's own check, enforced separately.
        exploring: dict[str, object] = {**lineage, "mode": "exploratory"}
        self.assertTrue(is_record(real | {"source_revision": None, "lineage": exploring}))
        self.assertTrue(is_record(real | {"lineage": {**exploring, "run": None}}))


if __name__ == "__main__":
    unittest.main()
