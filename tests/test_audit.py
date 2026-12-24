import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sym_model.audit import STATES, Audit, Row, _containment, _fingerprint, audit, cluster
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


# The aggregate grouping evidence, in the order the audit publishes it.
EVIDENCE = (
    "declared_notes",
    "relations",
    "crossing_relations",
    "undeclared_notes",
    "missing_required",
    "unmatched_declarations",
    "unknown_relations",
    "inapplicable_relations",
    "clusters",
    "singleton_clusters",
)


def counts(groups: bytes, *values: int, coverage: str = "complete") -> dict[str, object]:
    digest = hashlib.sha256(groups).hexdigest()
    tally = dict(zip(EVIDENCE, values, strict=True))
    return {"sha256": digest, **tally, "coverage": coverage}


def declare(*rows: tuple[str, str, str]) -> bytes:
    """Declaration rows. A `key` naming a state declares the absence instead."""
    return "".join(
        json.dumps({"id": key, "relation": relation, "state" if value in STATES else "key": value})
        + "\n"
        for key, relation, value in rows
    ).encode()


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
                (pair,) = checked.findings
                # An exact match reports 1.0 regardless of containment, so short notes leak.
                overlap = 1.0 if kind == "exact" else expected
                self.assertEqual((pair.kind, pair.overlap), (kind, overlap))
                self.assertEqual(pair.rows, (Row("train", 1), Row("dev", 1)))
                self.assertEqual(
                    checked.counts,
                    {
                        "exact": 0,
                        "overlap": 0,
                        "grouped": 0,
                        "ambiguous": 0,
                        kind: 1,
                        "findings": 1,
                    },
                )
        # Degenerate notes are reported so a reviewer can see why a pair matched.
        counted = check("Tea again.", RUN + "toast")
        self.assertEqual(
            [(s.short_notes, s.repetitive_notes) for s in counted.splits], [(1, 0), (0, 1)]
        )

    def test_notes_with_no_words_report_no_measurable_overlap(self) -> None:
        # Two different punctuation-only notes normalize to the same empty string.
        # Comparing them would report an exact duplicate of nothing, so the audit
        # reports the overlap as unavailable instead and counts the notes.
        checked = check("...", "!!!")
        self.assertEqual((checked.status, checked.findings), ("clean", ()))
        self.assertEqual([(s.short_notes, s.empty_notes) for s in checked.splits], [(1, 1), (1, 1)])
        # A measured zero is the other case, covered by the containment table above.

    def test_a_reused_id_is_an_ambiguous_join_rather_than_a_membership(self) -> None:
        # One id in two splits is either one note across a boundary or two notes
        # issued one identity, and nothing here can tell those apart. Without the
        # check, the dev note would inherit the train note's author and cross.
        reused = declare(
            ("t0", "author", "wren"),
            ("t0", "template", "breakfast"),
            ("d0", "author", "lark"),
            ("d0", "template", "sleep"),
        )
        splits = {"train": notes("t", MORNING), "dev": notes("d", "Slept badly.")}
        collision = {name: data.replace(b'"d0"', b'"t0"') for name, data in splits.items()}
        checked = audit(collision, groups=reused)
        self.assertEqual(checked.status, "finding")
        self.assertEqual(
            checked.counts,
            {"exact": 0, "overlap": 0, "grouped": 0, "ambiguous": 1, "findings": 1},
        )
        (finding,) = checked.findings
        self.assertEqual(
            (finding.kind, finding.overlap, finding.rows),
            ("ambiguous", None, (Row("train", 1), Row("dev", 1))),
        )
        # The ambiguous note joins nothing, so its declarations cannot cross a
        # boundary, and the coverage it leaves behind is visible to issue 2.
        assert checked.grouping is not None
        self.assertEqual(
            (checked.grouping["coverage"], checked.grouping["undeclared_notes"]),
            ("partial", 1),
        )
        # The same files with distinct ids are clean and fully declared.
        self.assertEqual(
            audit(splits, groups=reused).grouping, counts(reused, 2, 4, 0, 0, 0, 0, 0, 0, 2, 0)
        )

    def test_relations_are_kinded_simultaneous_and_separately_reported(self) -> None:
        # t0 shares a template family with two other splits, an author and a minimal
        # pair with dev, and pivots a second pair. Every relation is retained and
        # checked on its own, and one crossing is one relation however many rows it
        # spans. The keys avoid hex characters so the privacy check cannot match a digest.
        lineage = declare(
            ("t0", "template", "breakfast"),
            ("t0", "author", "wren-7"),
            ("t0", "pair", "tea-negation"),
            ("t0", "pair", "toast-kind"),
            ("d0", "template", "breakfast"),
            ("d0", "author", "wren-7"),
            ("d0", "pair", "tea-negation"),
            ("h0", "template", "breakfast"),
            ("h0", "author", "lark-9"),
            # A template and an author sharing one local name are two clusters, so
            # this note joins none of t0's relations.
            ("h1", "template", "wren-7"),
            ("h1", "author", "breakfast"),
        )
        splits = {
            "train": notes("t", MORNING),
            "dev": notes("d", "Plain rice and steamed greens, no drink with it."),
            "held": notes(
                "h",
                "Slept badly after the long drive north.",
                "Cold start, then a long walk by the canal.",
            ),
        }
        checked = audit(splits, groups=lineage)
        # The notes share no wording, so only declared relations can cross.
        self.assertEqual(
            checked.counts,
            {"exact": 0, "overlap": 0, "grouped": 3, "ambiguous": 0, "findings": 3},
        )
        crossed = (Row("train", 1), Row("dev", 1))
        self.assertEqual(
            [(finding.kind, finding.overlap, finding.rows) for finding in checked.findings],
            [
                # One template family in three splits is one crossing over three rows.
                ("grouped", None, (*crossed, Row("held", 1))),
                # The author and the minimal pair span the same two rows and are
                # still two findings: two independent boundaries were breached.
                ("grouped", None, crossed),
                ("grouped", None, crossed),
            ],
        )
        # Two minimal pairs on one note are two relations, not one merged cluster.
        self.assertEqual(checked.grouping, counts(lineage, 4, 7, 3, 0, 0, 0, 0, 0, 3, 0))
        # A group key can name an author, so no key may reach any output.
        self.assertNotIn("wren", json.dumps(checked.report(rows=True)))

    def test_missing_unmatched_and_unknown_declarations_stay_visible(self) -> None:
        # A note with no author declared at all leaves a required relationship
        # missing, which does not fail the audit and does block a freeze.
        partial = declare(("t0", "template", "breakfast"), ("absent-1", "author", "ghost"))
        loose = check(MORNING, "Slept badly.", groups=partial)
        self.assertEqual(loose.status, "clean")
        self.assertEqual(
            loose.grouping, counts(partial, 2, 1, 0, 1, 2, 1, 0, 0, 2, 1, coverage="partial")
        )
        # Declared absences are coverage: the note says what is unknown about it.
        stated = declare(
            ("t0", "author", "unknown"),
            ("t0", "template", "inapplicable"),
            ("d0", "author", "lark"),
            ("d0", "template", "inapplicable"),
        )
        said = check(MORNING, "Slept badly.", groups=stated)
        self.assertEqual(said.grouping, counts(stated, 2, 1, 0, 0, 0, 0, 1, 2, 2, 1))

    def test_the_primary_sampling_cluster_follows_the_declared_relations(self) -> None:
        # Issue 23 resamples clusters, so one note yields one reproducible choice
        # while issue 1 keeps checking every relation the note declares.
        known = {"author": ["wren"], "template": ["breakfast"], "pair": ["tea-negation"]}
        self.assertEqual(cluster(known), ("author", "wren"))
        # An unknown writer with a known template clusters on the template family.
        self.assertEqual(
            cluster({"author": [], "template": ["breakfast"]}), ("template", "breakfast")
        )
        # Missing information for both leaves no cluster, so the note stands alone.
        self.assertIsNone(cluster({"author": [], "template": []}))
        # A repeatable relation contributes its lowest key, never a row order.
        self.assertEqual(
            cluster({"pair": ["toast-kind", "tea-negation"]}), ("pair", "tea-negation")
        )

    def test_broken_declarations_stop_the_audit(self) -> None:
        splits = {"train": notes("t", MORNING), "dev": notes("d", "Slept badly.")}
        lineage = declare(("t0", "author", "wren-7"), ("t0", "template", "breakfast"))
        # Repeating a single-valued relation is a mistake, not a second relation, and
        # a repeated JSON field must stop the audit rather than keep the last value.
        for broken in (
            lineage + declare(("t0", "author", "lark-9")),
            lineage + declare(("t0", "author", "unknown")),
            lineage + declare(("t0", "pair", "tea")) + declare(("t0", "pair", "tea")),
            b'{"id":"t0","relation":"author","key":"wren-7","key":"lark-9"}\n',
            b'{"id":"t0","id":"d0","relation":"author","key":"wren-7"}\n',
            # A version 1 membership row names no relation kind, so it is refused
            # rather than read as an opaque key. See the migration in the docs.
            b'{"id":"t0","group":"author:wren-7"}\n',
            b'{"id":"t0","relation":"writer","key":"wren-7"}\n',
            b'{"id":"t0","relation":"author","state":"missing"}\n',
            # Every note has an origin, so an author is at worst unknown.
            b'{"id":"t0","relation":"author","state":"inapplicable"}\n',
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
            self.assertEqual((report["status"], report["locations"]), ("clean", []))
            written = out.read_text()
            attestation = json.loads(written)
            self.assertEqual(attestation["attestation_version"], 2)
            self.assertNotIn("locations", attestation)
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
            self.assertEqual(
                report["findings"],
                {"exact": 1, "overlap": 1, "grouped": 0, "ambiguous": 0, "findings": 2},
            )
            # Every unordered pair of splits is compared, not only the first two.
            self.assertEqual(
                [(found["kind"], found["rows"]) for found in report["locations"]],
                [
                    ("overlap", [{"split": "train", "line": 1}, {"split": "held", "line": 2}]),
                    ("exact", [{"split": "dev", "line": 2}, {"split": "held", "line": 1}]),
                ],
            )
            # A grouping-only crossing must fail the command with no shared wording.
            apart = work / "apart.jsonl"
            apart.write_bytes(notes("a", "Slept badly after the long drive north."))
            lineage = work / "lineage.jsonl"
            lineage.write_bytes(
                declare(("train-1", "author", "wren-7"), ("a0", "author", "wren-7"))
            )
            only = self.run_audit("--split", f"apart={apart}", "--groups", str(lineage), "--rows")
            self.assertEqual(only.returncode, 1)
            grouped = json.loads(only.stdout)
            self.assertEqual(
                grouped["findings"],
                {"exact": 0, "overlap": 0, "grouped": 1, "ambiguous": 0, "findings": 1},
            )
            self.assertEqual(
                [(found["kind"], found["rows"]) for found in grouped["locations"]],
                [("grouped", [{"split": "train", "line": 1}, {"split": "apart", "line": 1}])],
            )
            self.assertIn("name each split once", self.run_audit("--split", f"train={leak}").stderr)
