import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


class CommandTest(unittest.TestCase):
    def test_example(self) -> None:
        for threshold, wrong, found in (("0.55", 1, 2), ("0.70", 0, 2), ("0.71", 0, 1)):
            result = subprocess.check_output(
                [
                    sys.executable,
                    "-m",
                    "sym_model",
                    "evaluate",
                    "examples/notes.jsonl",
                    "examples/predictions.jsonl",
                    "--threshold",
                    threshold,
                    "--candidate",
                    "fixture",
                ],
                text=True,
                cwd=ROOT,
            )
            report = json.loads(result)
            self.assertEqual(report["metrics"]["wrong_notes"], wrong)
            self.assertEqual(report["metrics"]["found"], found)
            self.assertIsNone(report["base_revision"])
            self.assertEqual(
                report["sha256"]["notes"],
                hashlib.sha256((ROOT / "examples/notes.jsonl").read_bytes()).hexdigest(),
            )

    def test_reports_are_aggregate_and_exclusive(self) -> None:
        with TemporaryDirectory() as tmp:
            # Keep subprocess output in a temporary working directory.
            command = [
                sys.executable,
                "-m",
                "sym_model",
                "evaluate",
                str(ROOT / "examples/notes.jsonl"),
                str(ROOT / "examples/predictions.jsonl"),
                "--threshold",
                "0.7",
                "--candidate",
                "fixture",
                "--record",
            ]
            for name, success in (("../escape", False), ("trial", True), ("trial", False)):
                result = subprocess.run(
                    [*command, name],
                    cwd=tmp,
                    capture_output=True,
                    text=True,
                    env={**os.environ, "PYTHONPATH": str(ROOT)},
                )
                self.assertEqual(result.returncode == 0, success)
            contents = (Path(tmp) / "runs/trial.json").read_text()
            self.assertNotIn("Tea", contents)
            self.assertNotIn(str(ROOT), contents)
            self.assertEqual(json.loads(contents)["threshold"], 0.7)
