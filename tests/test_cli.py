import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sym_model.evaluation import FLOW, OBSERVED

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ("examples/notes.jsonl", "examples/predictions.jsonl")
BASELINE = "examples/baseline.jsonl"
#: What a baseline publishes under `lineage.rules`, in order.
BASELINE_STEPS = ("version", "matcher", "lexicon", "context", "kinds")
SCORE = ("evaluate", *EXAMPLES, "--threshold", "0.70", "--candidate", "fixture")
#: Every report path, with the invented sidecar that completes its evidence and
#: the rule identities that run of that shape executes in this checkout.
RUNS = (
    (
        "rules",
        ("baseline", BASELINE, "--threshold", "0.70"),
        "examples/baseline-lineage.json",
        BASELINE_STEPS,
    ),
    (
        "raw trained",
        (*SCORE, "--stage", "raw"),
        "examples/raw-lineage.json",
        ("context", "kinds"),
    ),
    (
        "filtered trained",
        # The converted-build fixture, so its export and quantization evidence
        # is required here and a conflict on any build without them.
        (*SCORE, "--build", "onnx-int8"),
        "examples/lineage.json",
        (),
    ),
)
NOTE_ID = "queue-fixture-note"
TEA = {"kind": "drink", "start": 0, "end": 3, "had": True}
TOAST = {"kind": "food", "start": 8, "end": 13, "had": True}
TEXT = "Tea, no toast."


def cli(*command: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    # Keep subprocess output in the given working directory.
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    argv = [sys.executable, "-m", "sym_model", *command]
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, env=env)


def score(
    notes: str, predictions: str, threshold: str, *extra: str, cwd: Path
) -> subprocess.CompletedProcess[str]:
    command = ("evaluate", notes, predictions, "--threshold", threshold)
    return cli(*command, "--candidate", "fixture", *extra, cwd=cwd)


def fixture(work: Path, **changes: object) -> tuple[str, str]:
    """One labeled note and one confident correct draft, in `work`."""
    note = {"id": NOTE_ID, "category": "mixed", "text": TEXT, "spans": [TEA]}
    gold, predictions = work / "notes.jsonl", work / "predictions.jsonl"
    gold.write_text(json.dumps({**note, **changes}) + "\n")
    predictions.write_text(json.dumps({"id": NOTE_ID, "spans": [dict(TEA, score=0.9)]}) + "\n")
    return str(gold), str(predictions)


class CommandTest(unittest.TestCase):
    def test_example(self) -> None:
        for threshold, wrong, found in (("0.55", 1, 2), ("0.70", 0, 2), ("0.71", 0, 1)):
            report = json.loads(score(*EXAMPLES, threshold, cwd=ROOT).stdout)
            self.assertEqual(report["metrics"]["wrong_notes"], wrong)
            self.assertEqual(report["metrics"]["found"], found)
            self.assertIsNone(report["base_revision"])
            self.assertEqual(
                report["sha256"]["notes"],
                hashlib.sha256((ROOT / EXAMPLES[0]).read_bytes()).hexdigest(),
            )

    def test_reports_are_aggregate_and_the_queue_stays_private(self) -> None:
        # One hit, one draft on the labeled negative and one malformed span.
        spans = [dict(TEA, score=0.9), dict(TOAST, score=0.9), dict(TEA, end=0, score=0.9)]
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            gold, predictions = fixture(work, spans=[TEA, dict(TOAST, had=False)])
            (work / "predictions.jsonl").write_text(
                json.dumps({"id": NOTE_ID, "spans": spans}) + "\n"
            )

            def run(*extra: str) -> subprocess.CompletedProcess[str]:
                return score(gold, predictions, "0.5", *extra, cwd=work)

            for name, success in (("../escape", False), ("trial", True), ("trial", False)):
                self.assertEqual(run("--record", name).returncode == 0, success)
            # The queue names notes, so refuse any path inside the checkout.
            self.assertIn("outside the checkout", run("--review", str(ROOT)).stderr)
            self.assertEqual(run("--review", str(work / "queue.json")).returncode, 0)
            queue = json.loads((work / "queue.json").read_text())
            self.assertEqual([(e["note"], e["reason"]) for e in queue], [(NOTE_ID, "false_events")])

            contents = (work / "runs/trial.json").read_text()
            report = json.loads(contents)
            self.assertEqual(report["threshold"], 0.5)
            # A discarded malformed output reaches the gate.
            self.assertEqual(report["dropped_invalid_predictions"], 1)
            self.assertEqual(report["metrics"]["gate"], "blocked")
            for private in ("Tea", "toast", NOTE_ID, str(ROOT)):
                self.assertNotIn(private, contents)

    def test_the_rules_baseline_runs_end_to_end_and_accounts_for_every_stage(self) -> None:
        # The real matcher and rules on the invented fixtures. Defects this
        # kills: a baseline that drafts whatever the dictionary matched; stage
        # counts that credit a rule for a claim the threshold had already
        # dropped; a replay whose final counts do not match the accounting
        # beside it; and a rules-only run reporting model or training evidence.
        notes = str(ROOT / "examples/baseline.jsonl")
        done = cli("baseline", notes, "--threshold", "0.70", "--replay", cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        report: dict[str, Any] = json.loads(done.stdout)
        block, metrics = report["accounting"], report["metrics"]
        stages = {row["stage"]: row for row in block["stages"]}
        # Every stage the scorer applied, with a real error prevented by each
        # rule stage and a real item lost by the threshold and by `context`.
        self.assertEqual(
            {
                name: tuple(stages[name][field] for field in ("evidence", *FLOW))
                for name in ("observations", "confidence", "context", "kinds")
            },
            {
                "observations": ("measured", None, 14, None, None, None),
                "confidence": ("measured", 14, 13, 1, 0, 1),
                "context": ("measured", 13, 5, 8, 7, 1),
                "kinds": ("measured", 5, 4, 1, 1, 0),
            },
        )
        # The dictionary abstained on the one term it gives two kinds, so that
        # item is missed rather than drafted under a guess.
        self.assertEqual(block["matching"]["abstained"], 1)
        self.assertEqual((metrics["found"], metrics["items"], metrics["wrong_items"]), (4, 7, 0))
        # Observed positives are either drafted or charged to exactly one stage.
        lost = sum(stages[name]["correct_items_lost"] or 0 for name in stages)
        self.assertEqual(block["understanding"]["correct_positive"], metrics["found"] + lost)
        self.assertEqual(stages["drafts"]["left"], metrics["found"] + metrics["wrong_items"])
        # The replay scores the same predictions with the pipeline cut short, so
        # the trade each stage makes is measured rather than read off the row.
        cuts = {row["stop_after"]: (row["found"], row["wrong_items"]) for row in block["replay"]}
        self.assertEqual(
            (cuts["occurrence"], cuts["context"], cuts["kinds"]), ((5, 8), (4, 1), (4, 0))
        )
        self.assertEqual(cuts["kinds"], (metrics["found"], metrics["wrong_items"]))
        # A rules-only run identifies what ran and claims nothing it has not got.
        lineage = report["lineage"]
        self.assertEqual((lineage["run_type"], lineage["stage"]), ("rules", "raw"))
        self.assertEqual(lineage["rules"]["version"], block["matching"]["lexicon_version"])
        for absent in ("checkpoint", "tokenizer", "epochs", "training"):
            self.assertNotIn(f"run.{absent}", " ".join(lineage["missing"]))
        for private in ("Tea", "toast", "ginger", "mum"):
            self.assertNotIn(private, done.stdout)

    def test_a_prefiltered_pass_reports_no_rule_evidence(self) -> None:
        # Defect: a pass a context or kind filter already pruned scored as
        # though this run's rules had done the work, which would report filter
        # rows and observation grades for a step the scorer never saw.
        # The per-stage null counts are asserted in the scorer's own tests; what
        # this one covers is the report the CLI actually writes.
        report: dict[str, Any] = json.loads(score(*EXAMPLES, "0.70", cwd=ROOT).stdout)
        self.assertIsNone(report["accounting"]["understanding"])
        self.assertIsNone(report["accounting"]["matching"])
        # The build decides the required provenance; the stage does not.
        built = json.loads(score(*EXAMPLES, "0.70", "--build", "onnx-int8", cwd=ROOT).stdout)
        self.assertEqual(built["metrics"], report["metrics"])
        self.assertEqual(built["lineage"]["build"], "onnx-int8")
        self.assertIn("run.export.sha256", built["lineage"]["missing"])
        # Raw says what the model observed; the same metrics come out either way.
        raw = json.loads(score(*EXAMPLES, "0.70", "--stage", "raw", cwd=ROOT).stdout)
        understood = raw["accounting"]["understanding"]
        self.assertEqual(tuple(understood[key] for key in OBSERVED), (2, 1, 1, 0))
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            # An earlier record says which version it is and is not compared.
            (work / "old.json").write_text(json.dumps(report | {"schema_version": 4}))
            (work / "new.json").write_text(json.dumps(report))
            stale = cli("lineage", "old.json", "new.json", cwd=work)
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("rescore both runs", stale.stderr)

    def test_a_fixture_run_reproduces_and_detects_a_changed_input(self) -> None:
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            inputs = fixture(work)

            def compare(*records: str) -> dict[str, object]:
                done = cli("lineage", *records, cwd=work)
                self.assertEqual(done.returncode, 0, done.stderr)
                report: dict[str, object] = json.loads(done.stdout)
                return report

            for name in ("first", "second"):
                (work / f"{name}.json").write_text(score(*inputs, "0.5", cwd=work).stdout)
            # Defect: reporting any pair as reproduced, or never verifying one.
            same = compare("first.json", "second.json")
            self.assertEqual(
                (same["reproduced"], same["verified"], same["changed"]), (True, [True, True], [])
            )

            fixture(work, category="ramble")
            (work / "edited.json").write_text(score(*inputs, "0.5", cwd=work).stdout)
            edited = compare("first.json", "edited.json")
            # The metrics are one block; the changed input is named exactly.
            self.assertEqual(
                (edited["reproduced"], edited["verified"], edited["changed"]),
                (False, [True, True], ["metrics", "sha256.notes"]),
            )

            # Defect: trusting a record's stored fingerprint instead of recomputing.
            stale = json.loads((work / "first.json").read_text())
            stale["metrics"]["recall"] = 0.5
            (work / "stale.json").write_text(json.dumps(stale))
            tampered = compare("first.json", "stale.json")
            self.assertEqual(
                (tampered["reproduced"], tampered["verified"], tampered["changed"]),
                (False, [True, False], ["metrics"]),
            )

    def test_a_decision_run_refuses_before_scoring_or_writing_anything(self) -> None:
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            inputs = fixture(work)
            queue = work / "queue.json"
            refused = score(*inputs, "0.5", "--mode", "decision", "--review", str(queue), cwd=work)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("run.training.revision", refused.stderr)
            self.assertEqual(refused.stdout, "")
            # Defect: refusing only after the queue is written, so a corrected
            # retry fails to create it. The refusal must leave the path free.
            self.assertFalse(queue.exists())
            self.assertEqual(score(*inputs, "0.5", "--review", str(queue), cwd=work).returncode, 0)
            self.assertTrue(queue.exists())

            # Defect: a non-finite or oversized literal escaping as a traceback.
            malformed = work / "bad.json"
            # None of these can be digested, and a deeply nested array is not an
            # object either, so each is refused with a safe diagnostic.
            for bad in (
                '{"epochs": [{"epoch": 1, "dev_loss": NaN}]}',
                '{"a": 1e400}',
                "[" * 200_000 + "]" * 200_000,
            ):
                malformed.write_text(bad)
                done = score(*inputs, "0.5", "--lineage", str(malformed), cwd=work)
                self.assertNotEqual(done.returncode, 0)
                self.assertRegex(done.stderr, r"error: expected ")
                self.assertNotIn("Traceback", done.stderr)
                self.assertNotIn("RecursionError", done.stderr)

            # Defect: the sidecar's bound fields unchecked at the real binding.
            # This evidence describes the example files, not these inputs.
            declared = ("--lineage", str(ROOT / "examples/lineage.json"), "--build", "onnx-int8")
            wrong = score(*inputs, "0.5", "--mode", "decision", *declared, cwd=work)
            for field in ("run.outputs.predictions", "run.data_manifest.notes"):
                self.assertIn(field, wrong.stderr)
            # Defect: dropping either rule binding at the real command. The
            # fixture sidecar agrees with the current rules, so only a stale
            # declaration scored against them shows this.
            stale = json.loads((ROOT / "examples/lineage.json").read_text())
            for rule in ("rule_set", "label_schema"):
                stale["rules"] = {**stale["rules"], rule: "e" * 64}
                (work / "stale.json").write_text(json.dumps(stale))
                refused = cli(
                    "evaluate",
                    *EXAMPLES,
                    "--threshold",
                    "0.70",
                    "--candidate",
                    "fixture",
                    "--mode",
                    "decision",
                    "--build",
                    "onnx-int8",
                    "--lineage",
                    str(work / "stale.json"),
                    cwd=ROOT,
                )
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(f"run.rules.{rule}", refused.stderr)

            # Defect: the pinned candidate revision unchecked at the real binding.
            other = cli(
                "evaluate",
                *EXAMPLES,
                "--threshold",
                "0.70",
                "--candidate",
                "microsoft/deberta-v3-base",
                "--mode",
                "decision",
                *declared,
                cwd=ROOT,
            )
            self.assertIn("run.checkpoint.revision", other.stderr)
            self.assertIn("run.tokenizer.revision", other.stderr)

    @unittest.skipUnless(
        not subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip(),
        "a decision run needs a clean checkout, which is itself the provenance",
    )
    def test_the_fixture_decision_run_reproduces_from_a_clean_commit(self) -> None:
        # Defect: a decision run that cannot actually succeed, or whose rule
        # digests drift from the sources and tables the fixture sidecars pin.
        # Both run types are covered: a rules-only baseline must reach a
        # decision record with no model, tokenizer or training evidence at all.
        for name, command, sidecar, _ in RUNS:
            with self.subTest(name), TemporaryDirectory() as tmp:
                work = Path(tmp)
                declared = ("--mode", "decision", "--lineage", str(ROOT / sidecar))
                for name in ("one", "two"):
                    done = cli(*command, *declared, cwd=ROOT)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    (work / f"{name}.json").write_text(done.stdout)
                report = json.loads((work / "one.json").read_text())
                self.assertEqual(
                    (report["lineage"]["missing"], report["lineage"]["conflicts"]), ([], [])
                )
                self.assertRegex(report["source_revision"], r"^[0-9a-f]{40}$")
                compared = json.loads(cli("lineage", "one.json", "two.json", cwd=work).stdout)
                self.assertEqual(
                    (compared["reproduced"], compared["verified"], compared["changed"]),
                    (True, [True, True], []),
                )

    def test_each_report_path_claims_only_the_rules_it_executed(self) -> None:
        # The defect: binding and publishing the local matcher, lexicon and rule
        # hashes on every run, including runs where none of those executed. Also
        # covers what the clean-commit check above cannot on a dirty tree — a
        # sidecar drifted from the rule digests — because a dirty tree's only
        # extra gap is the revision itself.
        identities = {}
        for name, command, sidecar, expected in RUNS:
            with self.subTest(name), TemporaryDirectory() as tmp:
                work = Path(tmp)
                for repeat in ("one", "two"):
                    done = cli(*command, "--lineage", str(ROOT / sidecar), cwd=ROOT)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    (work / f"{repeat}.json").write_text(done.stdout)
                lineage = json.loads((work / "one.json").read_text())["lineage"]
                # Exactly the steps this shape runs here, and nothing else.
                self.assertEqual(tuple(lineage["rules"]), expected)
                self.assertEqual(lineage["conflicts"], [])
                self.assertLessEqual(set(lineage["missing"]), {"source_revision"})
                identities[name] = lineage["rules"]
                # Every path's report is still a record the comparison accepts,
                # including the one publishing an empty rules block.
                compared = cli("lineage", "one.json", "two.json", cwd=work)
                self.assertEqual(compared.returncode, 0, compared.stderr)
                self.assertEqual(json.loads(compared.stdout)["reproduced"], True, compared.stdout)
        # One computed set behind both: the shared steps agree across paths, and
        # a filtered pass claims none of them rather than zero-filling.
        self.assertEqual(
            identities["raw trained"],
            {k: v for k, v in identities["rules"].items() if k in ("context", "kinds")},
        )
        self.assertEqual(identities["filtered trained"], {})
        # Dropping a run type's own evidence is still refused, and an upstream
        # filter digest is not interchangeable with a locally executed identity.
        swapped = (
            ("raw trained", 1, "examples/lineage.json", "run.filters.context"),
            ("filtered trained", 2, "examples/raw-lineage.json", "run.rules.context"),
        )
        for name, index, wrong, named in swapped:
            with self.subTest(f"{name} with the wrong sidecar"):
                refused = cli(
                    *RUNS[index][1],
                    "--mode",
                    "decision",
                    "--lineage",
                    str(ROOT / wrong),
                    cwd=ROOT,
                )
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(named, refused.stderr)


if __name__ == "__main__":
    unittest.main()
