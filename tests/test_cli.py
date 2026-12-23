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


def score(
    notes: str, predictions: str, threshold: str, *extra: str, cwd: Path
) -> subprocess.CompletedProcess[str]:
    # Keep subprocess output in the given working directory.
    command = [sys.executable, "-m", "sym_model", "evaluate", notes, predictions]
    command += ["--threshold", threshold, "--candidate", "fixture", *extra]
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, env=env)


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
        note = {"id": NOTE_ID, "category": "mixed", "text": "Tea, no toast."}
        # One hit, one draft on the labeled negative and one malformed span.
        spans = [dict(TEA, score=0.9), dict(TOAST, score=0.9), dict(TEA, end=0, score=0.9)]
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            gold = work / "notes.jsonl"
            gold.write_text(json.dumps({**note, "spans": [TEA, dict(TOAST, had=False)]}) + "\n")
            predictions = work / "predictions.jsonl"
            predictions.write_text(json.dumps({"id": NOTE_ID, "spans": spans}) + "\n")

            def run(*extra: str) -> subprocess.CompletedProcess[str]:
                return score(str(gold), str(predictions), "0.5", *extra, cwd=work)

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

    def test_a_fixture_run_reproduces_and_a_decision_run_refuses_gaps(self) -> None:
        note = {"id": NOTE_ID, "category": "mixed", "text": "Tea, no toast.", "spans": [TEA]}
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            gold, predictions = work / "notes.jsonl", work / "predictions.jsonl"
            gold.write_text(json.dumps(note) + "\n")
            predictions.write_text(
                json.dumps({"id": NOTE_ID, "spans": [dict(TEA, score=0.9)]}) + "\n"
            )
            inputs = (str(gold), str(predictions))

            def compare(*records: str) -> dict[str, object]:
                command = [sys.executable, "-m", "sym_model", "lineage", *records]
                env = {**os.environ, "PYTHONPATH": str(ROOT)}
                done = subprocess.run(command, cwd=work, capture_output=True, text=True, env=env)
                report: dict[str, object] = json.loads(done.stdout)
                return report

            for name in ("first", "second"):
                (work / f"{name}.json").write_text(score(*inputs, "0.5", cwd=work).stdout)
            # The same inputs and rules at the same revision reproduce byte for byte.
            self.assertEqual(compare("first.json", "second.json")["changed"], [])
            gold.write_text(json.dumps({**note, "category": "ramble"}) + "\n")
            (work / "edited.json").write_text(score(*inputs, "0.5", cwd=work).stdout)
            changed = compare("first.json", "edited.json")
            self.assertIs(changed["reproduced"], False)
            fields = changed["changed"]
            assert isinstance(fields, list)
            self.assertIn("sha256.notes", fields)

            # A decision run states every gap and scores nothing.
            refused = score(*inputs, "0.5", "--mode", "decision", cwd=work)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("run.checkpoint.sha256", refused.stderr)
            self.assertEqual(refused.stdout, "")

            # The fixture sidecar is bound to the example files, so the same
            # evidence offered for other inputs is contradicted, not accepted.
            sidecar = ("--lineage", str(ROOT / "examples/lineage.json"), "--stage", "quantized")
            wrong = score(*inputs, "0.5", "--mode", "decision", *sidecar, cwd=work)
            self.assertNotEqual(wrong.returncode, 0)
            for field in ("run.outputs.predictions", "run.data_manifest.notes"):
                self.assertIn(field, wrong.stderr)
            self.assertEqual(wrong.stdout, "")

            # Offered for the run it really describes, only a dirty tree blocks it.
            supplied = score(*EXAMPLES, "0.70", "--mode", "decision", *sidecar, cwd=ROOT)
            if supplied.returncode:
                # The only field a clean commit would have supplied.
                self.assertTrue(supplied.stderr.strip().endswith("lacks: ['source_revision']"))
            else:
                report = json.loads(supplied.stdout)
                run = report["lineage"]["run"]
                self.assertEqual(
                    (report["lineage"]["missing"], report["lineage"]["conflicts"]), ([], [])
                )
                self.assertEqual(report["lineage"]["stage"], "quantized")
                # Only safe values were published out of the sidecar.
                self.assertEqual(run["epochs"], 3)
                self.assertNotIn("supervision", json.dumps(report))
