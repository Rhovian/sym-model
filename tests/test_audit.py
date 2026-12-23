import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sym_model.audit import Audit, Row, _containment, _fingerprint, audit
from sym_model.records import RecordError

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ("examples/audit/train.jsonl", "examples/audit/dev.jsonl", "examples/audit/groups.jsonl")
MORNING = "Tea and toast this morning again"
LONG = "Tea and toast this morning again, then rice at noon."
# Shares one of MORNING's two shingles, so containment is exactly the boundary.
HALF = "Tea and toast this morning, nothing else."
# Nine words against eleven sharing six, so containment is 0.4: clean at 0.50 only.
NINE = "Tea and toast this morning again then rice later"
ELEVEN = "Tea and toast this morning again before the clinic visit today"
# A long repeated run with differing tails. Both notes count as repetitive.
RUN = "tea " * 9
# NFKC compatibility forms fold onto MORNING. Without NFKC they share no word.
WIDE = "Ｔｅａ ａｎｄ ｔｏａｓｔ ｔｈｉｓ ｍｏｒｎｉｎｇ ａｇａｉｎ"


def notes(prefix: str, *texts: str) -> bytes:
    rows = (
        {"id": f"{prefix}{at}", "category": "mixed", "text": text, "spans": []}
        for at, text in enumerate(texts)
    )
    return "".join(json.dumps(row) + "\n" for row in rows).encode()


def counts(groups: bytes, *values: int) -> dict[str, object]:
    fields = ("declared_notes", "groups", "crossing_groups", "ungrouped_notes")
    digest = hashlib.sha256(groups).hexdigest()
    return {"sha256": digest, **dict(zip(fields, values, strict=True))}


def check(left: str, right: str, *, groups: bytes | None = None) -> Audit:
    return audit({"train": notes("t", left), "dev": notes("d", right)}, groups=groups)


class OverlapTest(unittest.TestCase):
    def test_containment_over_the_smaller_note_and_the_inclusive_boundary(self) -> None:
        # The measured containment is asserted for every case, then the 0.50 verdict.
        # The denominator is the smaller distinct shingle count, so a short note
        # contained in a long one leaks however much extra the long one carries.
        cases = (
            (MORNING, HALF, 0.5, "overlap"),
            (LONG, HALF, 1 / 3, None),
            (LONG, MORNING + ", then rice", 1.0, "overlap"),
            # Clean only because the boundary is 0.50; a 0.40 threshold would leak.
            (NINE, ELEVEN, 0.4, None),
            # Repetitive on both sides: a positions denominator would read 1/6 here.
            (RUN + "toast", RUN + "rice", 0.5, "overlap"),
            (WIDE, MORNING, 1.0, "exact"),
            # Under five words there is no shingle, so only an exact match can leak.
            ("Tea again.", "Tea again, tea.", 0.0, None),
            ("Tea again.", "Tea, again!", 0.0, "exact"),
            ("tea  and TOAST this morning again!", MORNING, 1.0, "exact"),
        )
        for left, right, expected, kind in cases:
            with self.subTest(expected=expected, kind=kind):
                checked = check(left, right)
                if kind is None:
                    # The rejected score itself, which no public field reports.
                    measured = _containment(_fingerprint(1, left), _fingerprint(1, right))
                    self.assertEqual((measured, checked.status), (expected, "clean"))
                    continue
                (pair,) = checked.pairs
                # An exact match reports 1.0 regardless of containment, so short notes leak.
                overlap = 1.0 if kind == "exact" else expected
                self.assertEqual((pair.kind, pair.overlap), (kind, overlap))
                self.assertEqual(pair.rows, (Row("train", 1), Row("dev", 1)))
                self.assertEqual(
                    checked.leaks, {"exact": 0, "overlap": 0, "grouped": 0, kind: 1, "pairs": 1}
                )
        # Degenerate notes are reported so a reviewer can see why a pair matched.
        counted = check("Tea again.", RUN + "toast")
        self.assertEqual(
            [(s.short_notes, s.repetitive_notes) for s in counted.splits], [(1, 0), (0, 1)]
        )

    def test_grouping_retains_every_relation_and_gates_the_attestation(self) -> None:
        # t0 shares a template family with dev and an author with held. Both must fire.
        # The author key avoids hex characters so the privacy check cannot match a digest.
        lineage = (
            b'{"id":"t0","group":"template:breakfast"}\n'
            b'{"id":"t0","group":"author:wren-7"}\n'
            b'{"id":"d0","group":"template:breakfast"}\n'
            b'{"id":"h0","group":"author:wren-7"}\n'
        )
        splits = {
            "train": notes("t", MORNING),
            "dev": notes("d", "Plain rice and steamed greens, no drink with it."),
            "held": notes("h", "Slept badly after the long drive north."),
        }
        checked = audit(splits, groups=lineage)
        # The three notes share no wording, so only declared relations can leak.
        self.assertEqual(checked.leaks, {"exact": 0, "overlap": 0, "grouped": 2, "pairs": 2})
        crossed = [(Row("train", 1), Row("dev", 1)), (Row("train", 1), Row("held", 1))]
        self.assertEqual(
            [(pair.kind, pair.overlap, pair.rows) for pair in checked.pairs],
            [("grouped", None, rows) for rows in crossed],
        )
        self.assertEqual(checked.grouping, counts(lineage, 3, 2, 2, 0))
        # A group key can name an author, so no key may reach any output.
        self.assertNotIn("wren", json.dumps(checked.report(rows=True)))
        # An undeclared note leaves lineage evidence incomplete for a freeze.
        lone = b'{"id":"t0","group":"pair-tea"}\n'
        loose = check(MORNING, "Slept badly.", groups=lone)
        self.assertEqual(loose.grouping, counts(lone, 1, 1, 0, 1))
        # Repeating a membership is a mistake, not a second relation. A repeated JSON
        # field must stop the audit too rather than silently keep the last value: the
        # lost "group" below is the crossing one, which would attest clean.
        for broken in (
            lineage + b'{"id":"t0","group":"author:wren-7"}\n',
            b'{"id":"t0","group":"author:wren-7","group":"template:train-only"}\n',
            b'{"id":"t0","id":"d0","group":"author:wren-7"}\n',
        ):
            with self.assertRaises(RecordError):
                audit(splits, groups=broken)
        with self.assertRaises(RecordError):
            check(MORNING, HALF).attestation(created_at="t", source_revision=None)


class CommandTest(unittest.TestCase):
    def run_audit(self, *extra: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-m", "sym_model.audit", "--split", f"train={FIXTURES[0]}"]
        command += ["--split", f"dev={FIXTURES[1]}", *extra]
        env = {**os.environ, "PYTHONPATH": str(ROOT)}
        return subprocess.run(command, cwd=cwd, capture_output=True, text=True, env=env)

    def test_clean_fixtures_attest_without_text_or_identifiers(self) -> None:
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "attestation.json"
            groups = ("--groups", FIXTURES[2])
            done = self.run_audit(*groups, "--rows", "--attest", str(out))
            self.assertEqual(done.returncode, 0, done.stderr)
            report = json.loads(done.stdout)
            self.assertEqual((report["status"], report["pairs"]), ("clean", []))
            written = out.read_text()
            attestation = json.loads(written)
            self.assertEqual(attestation["attestation_version"], 1)
            self.assertNotIn("pairs", attestation)
            self.assertEqual(
                [split["sha256"] for split in attestation["splits"]],
                [split["sha256"] for split in report["splits"]],
            )
            # The grouping file is supplied, so this reaches the exclusive open.
            self.assertIn("already exists", self.run_audit(*groups, "--attest", str(out)).stderr)
            # Note text, ids, group keys and input paths stay out of both outputs.
            for private in ("train-1", "dev-1", "rice", "headache", "wren", "lark", FIXTURES[0]):
                self.assertNotIn(private, done.stdout)
                self.assertNotIn(private, written)

    def test_either_kind_of_leak_fails_with_row_references_only(self) -> None:
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            leak = work / "held.jsonl"
            leak.write_bytes(notes("h", "Slept badly.", "tea  and TOAST this morning again!"))
            done = self.run_audit("--split", f"held={leak}", "--rows")
            self.assertEqual(done.returncode, 1)
            report = json.loads(done.stdout)
            self.assertEqual(report["leaks"], {"exact": 1, "overlap": 1, "grouped": 0, "pairs": 2})
            # Every unordered pair of splits is compared, not only the first two.
            self.assertEqual(
                [(pair["kind"], pair["rows"]) for pair in report["pairs"]],
                [
                    ("overlap", [{"split": "train", "line": 1}, {"split": "held", "line": 2}]),
                    ("exact", [{"split": "dev", "line": 2}, {"split": "held", "line": 1}]),
                ],
            )
            # A grouping-only crossing must fail the command with no shared wording.
            apart = work / "apart.jsonl"
            apart.write_bytes(notes("a", "Slept badly after the long drive north."))
            lineage = work / "lineage.jsonl"
            lineage.write_text(
                '{"id":"train-1","group":"author:wren-7"}\n{"id":"a0","group":"author:wren-7"}\n'
            )
            only = self.run_audit("--split", f"apart={apart}", "--groups", str(lineage), "--rows")
            self.assertEqual(only.returncode, 1)
            grouped = json.loads(only.stdout)
            self.assertEqual(grouped["leaks"], {"exact": 0, "overlap": 0, "grouped": 1, "pairs": 1})
            self.assertEqual(
                [(pair["kind"], pair["rows"]) for pair in grouped["pairs"]],
                [("grouped", [{"split": "train", "line": 1}, {"split": "apart", "line": 1}])],
            )
            self.assertIn("name each split once", self.run_audit("--split", f"train={leak}").stderr)
