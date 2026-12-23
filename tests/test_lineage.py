import hashlib
import unittest
from pathlib import Path

from sym_model import SEED
from sym_model.evaluation import REASONS
from sym_model.lineage import (
    POST_PROCESSING,
    RECORD_FIELDS,
    REPLICATE_SEEDS,
    SCHEMA_VERSION,
    canonical,
    changed,
    conflicts,
    describe,
    fingerprint,
    is_record,
    label_schema,
    missing,
    rule_set,
    summary,
)
from sym_model.projections import ORDERED_KINDS, POLICY_VERSION, TAGGER_LABELS
from sym_model.records import KINDS, MAX_CHARS

HEX = "a" * 64
REV = "b" * 40
# Every path a decision run must carry, named rather than derived from `missing`.
REQUIRED = tuple(
    f"run.{path}"
    for group, fields in (
        ("checkpoint", ("revision", "sha256")),
        ("tokenizer", ("revision", "sha256")),
        ("data_manifest", ("split", "sha256", "notes")),
        ("", ("epochs",)),
        ("configuration", ("seed", "sha256")),
        ("filters", ("threshold", "post_processing", "context", "kinds")),
        ("training", ("revision", "uv_lock", "environment")),
        ("rules", ("label_schema", "rule_set")),
        ("", ("hardware", "training_command")),
        ("outputs", ("predictions",)),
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
        "filters": {
            "threshold": 0.7,
            "post_processing": POST_PROCESSING,
            "context": HEX,
            "kinds": HEX,
        },
        "training": {"revision": REV, "uv_lock": HEX, "environment": HEX},
        "rules": {"label_schema": HEX, "rule_set": HEX},
        "hardware": {"device": "cpu", "platform": "Darwin", "machine": "arm64"},
        "training_command": ["uv", "run", "--locked", "python", "-m", "sym_model.smoke"],
        "outputs": {"predictions": HEX},
    }
    return {**run, **changes}


def report(**fields: object) -> dict[str, object]:
    return {"sha256": {"notes": "a"}, "lineage": {"rule_set": "r"}, **fields}


class ProvenanceTest(unittest.TestCase):
    def test_decision_fields_follow_the_stage_and_reject_placeholders(self) -> None:
        # Defects: a quantized score recorded without export provenance, and a
        # truthy placeholder or a dropped nested hash passing as evidence.
        placeholders = dict.fromkeys(sidecar(), "recorded")
        cases: tuple[tuple[str, object, str | None, tuple[str, ...]], ...] = (
            ("filtered", sidecar(), "abc", ()),
            ("raw", sidecar(), "abc", ()),
            ("exported", sidecar(), "abc", ("run.export.runtime", "run.export.sha256")),
            ("quantized", {**sidecar(), **BUILD}, "abc", ()),
            # A clean commit is itself provenance, so a dirty tree cannot decide.
            ("quantized", {**sidecar(), **BUILD}, None, ("source_revision",)),
            # Every placeholder is rejected. The expected gaps are named here, not
            # computed by `missing`, so dropping a required path is still caught.
            ("filtered", placeholders, "abc", REQUIRED),
            ("filtered", {}, "abc", REQUIRED),
            ("filtered", sidecar(epochs=[]), "abc", ("run.epochs",)),
            (
                "filtered",
                sidecar(configuration={"sha256": HEX}),
                "abc",
                ("run.configuration.seed",),
            ),
            # The matrix fixes two finalist replicates, so both record without
            # touching the lock, and an undeclared seed stays a gap.
            *(
                ("filtered", sidecar(configuration={"seed": seed, "sha256": HEX}), "abc", ())
                for seed in (SEED, *REPLICATE_SEEDS)
            ),
            (
                "filtered",
                sidecar(configuration={"seed": 4096, "sha256": HEX}),
                "abc",
                ("run.configuration.seed",),
            ),
            ("filtered", sidecar(checkpoint={"revision": REV}), "abc", ("run.checkpoint.sha256",)),
            (
                "filtered",
                sidecar(data_manifest={"split": "sealed", "sha256": HEX, "notes": HEX}),
                "abc",
                ("run.data_manifest.split",),
            ),
        )
        for stage, run, revision, gaps in cases:
            with self.subTest(stage=stage, revision=revision):
                self.assertEqual(missing(stage, run, revision), gaps)
        # Exploratory scoring records the gaps once instead of refusing.
        described = describe(
            mode="exploratory", stage="filtered", run={}, revision=None, bindings={}
        )
        self.assertEqual(described["missing"], ["source_revision", *REQUIRED])

    def test_declared_evidence_must_match_the_run_scored(self) -> None:
        # Defect: an output hash, threshold or rule digest naming a different run.
        bindings: dict[str, object] = {
            "outputs.predictions": HEX,
            "data_manifest.notes": HEX,
            "filters.threshold": 0.7,
            "filters.post_processing": POST_PROCESSING,
            "rules.rule_set": HEX,
        }
        self.assertEqual(conflicts("filtered", sidecar(), bindings), ())
        # The lock pairs each model revision with its tokenizer revision, so a
        # diverged pair is a conflict even when both are well formed.
        paired: dict[str, object] = {"checkpoint.revision": REV, "tokenizer.revision": REV}
        self.assertEqual(conflicts("filtered", sidecar(), paired), ())
        self.assertEqual(
            conflicts("filtered", sidecar(tokenizer={"revision": "c" * 40, "sha256": HEX}), paired),
            ("run.tokenizer.revision",),
        )
        self.assertEqual(
            conflicts("filtered", sidecar(outputs={"predictions": "c" * 64}), bindings),
            ("run.outputs.predictions",),
        )
        self.assertEqual(
            conflicts(
                "filtered", sidecar(filters={"threshold": 0.5, "post_processing": []}), bindings
            ),
            ("run.filters.threshold",),  # the empty list is a gap, not a conflict
        )
        # A field that is absent is reported as missing, never as agreeing.
        self.assertEqual(conflicts("filtered", {}, bindings), ())
        self.assertIn("run.outputs.predictions", missing("filtered", {}, "abc"))

    def test_only_safe_values_are_published(self) -> None:
        # Defect: note text, an identifier, a private path or a credential copied
        # out of the sidecar into the aggregate record.
        private = ["scp", "/Users/secret/notes.jsonl", "host:", "#", "token=abc123"]
        run = sidecar(
            training_command=private,
            data_manifest={"split": "dev", "sha256": HEX, "notes": HEX, "writer": "w-0031"},
        )
        published = summary("filtered", run)
        assert published is not None
        rendered = canonical(published)
        for secret in ("/Users/secret", "token=abc123", "w-0031", "writer", "supervision"):
            self.assertNotIn(secret, rendered)
        # Required free text survives as a digest, so private storage still matches.
        again = summary("raw", run)
        assert again is not None
        self.assertEqual(published["training_command"], again["training_command"])
        self.assertNotEqual(published["training_command"], private)
        self.assertEqual(published["epochs"], 1)  # a count, not per-epoch losses
        # A build label is bounded and single line, and is published as a digest.
        for bad in ("/Users/secret/key.pem", "tok=abc123", "onnx\nruntime", "x" * 65, ""):
            with self.subTest(label=bad[:12]):
                built = {**run, **BUILD, "export": {"runtime": bad, "sha256": HEX}}
                self.assertIn("run.export.runtime", missing("exported", built, "abc"))
        shown = summary("quantized", {**run, **BUILD})
        assert shown is not None
        self.assertNotEqual(shown["export.runtime"], BUILD["export"]["runtime"])
        self.assertEqual(published["configuration.seed"], 1729)
        self.assertIsNone(summary("filtered", "not an object"))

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
                (MAX_CHARS, sorted(KINDS), REASONS)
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
        stub = dict.fromkeys(RECORD_FIELDS, 1) | {"schema_version": SCHEMA_VERSION}
        blocks: dict[str, object] = dict.fromkeys(("sha256", "lineage", "metrics"), {})
        self.assertFalse(is_record({}))
        self.assertFalse(is_record(dict.fromkeys(RECORD_FIELDS, 1)))
        self.assertFalse(is_record(stub))  # fingerprint 1 is not a digest
        self.assertFalse(is_record(stub | {"fingerprint": "writer w-0031 said: Tea, no toast."}))
        # The substantive blocks must be objects, not the integer 1.
        self.assertFalse(is_record(stub | {"fingerprint": HEX}))
        self.assertTrue(is_record(stub | {"fingerprint": HEX} | blocks))


if __name__ == "__main__":
    unittest.main()
