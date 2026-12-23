import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ("examples/notes.jsonl", "examples/predictions.jsonl")
NOTE_ID = "queue-fixture-note"
TEA = {"kind": "drink", "start": 0, "end": 3, "had": True}
TOAST = {"kind": "food", "start": 8, "end": 13, "had": True}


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
    note = {"id": NOTE_ID, "category": "mixed", "text": "Tea, no toast.", "spans": [TEA]}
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
            declared = ("--lineage", str(ROOT / "examples/lineage.json"), "--stage", "quantized")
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
                    "--stage",
                    "quantized",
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
        # digests drift from the sources the fixture sidecar pins.
        sidecar = ("--lineage", str(ROOT / "examples/lineage.json"), "--stage", "quantized")
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name in ("one", "two"):
                done = cli(
                    "evaluate",
                    *EXAMPLES,
                    "--threshold",
                    "0.70",
                    "--candidate",
                    "fixture",
                    "--mode",
                    "decision",
                    *sidecar,
                    cwd=ROOT,
                )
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
