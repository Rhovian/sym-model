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
