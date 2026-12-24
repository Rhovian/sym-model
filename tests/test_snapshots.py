import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sym_model import SEED
from sym_model.freeze import manifest, queues, read_attestation, verify
from sym_model.records import Note, RecordError, read_notes
from sym_model.review import (
    ATTESTS,
    PASSES,
    SPLITS,
    Queue,
    bindings,
    digest,
    disagreements,
    outcome,
    read_independence,
    read_resolution,
    read_review,
    reconcile,
    resolve,
    review_sample,
    review_template,
)

ROOT = Path(__file__).resolve().parents[1]
FILES = {name: ROOT / f"examples/splits/{name}.jsonl" for name in SPLITS}
ATTESTATION = ROOT / "examples/splits/attestation.json"
TEA = "Tea and toast."
MUG = "The mug is clean."


def row(key: str, text: str, *spans: tuple[str, int, int, bool | str]) -> str:
    """A reviewer row. A boolean is the v1 flag, a string is a 1.1.0 assertion."""
    return json.dumps(
        {
            "id": key,
            "category": "mixed",
            "text": text,
            "spans": [
                {"kind": k, "start": s, "end": e, "had" if type(c) is bool else "assertion": c}
                for k, s, e, c in spans
            ],
        }
    )


def jsonl(*rows: str) -> bytes:
    return "".join(f"{line}\n" for line in rows).encode()


def queue_of(name: str) -> Queue:
    return Queue.of(name, FILES[name].read_bytes())


def gold_pass(name: str, ids: tuple[str, ...] | None = None) -> bytes:
    """A reviewer who happened to agree with the committed labels on every queued note."""
    lines = {json.loads(line)["id"]: line for line in FILES[name].read_text().splitlines()}
    return jsonl(*(lines[key] for key in (queue_of(name).ids if ids is None else ids)))


def report_of(name: str, *passes: bytes) -> bytes:
    first, second = passes or (gold_pass(name), gold_pass(name))
    return json.dumps(reconcile(queue_of(name), first, second).document()).encode()


def disputed_pass(name: str) -> bytes:
    """The other reviewer read the first queued note's drink as a food."""
    lines = gold_pass(name).decode().splitlines()
    return jsonl(lines[0].replace('"kind": "drink"', '"kind": "food"', 1), *lines[1:])


def attested(name: str, report: bytes | None = None, **changes: object) -> bytes:
    """The custodian's independence record, bound to whatever passes a review compared."""
    review = json.loads(report if report is not None else report_of(name))
    acts = [f"store/act-{letter}" for letter in "ab"]
    record: dict[str, object] = {
        "independence_version": 1,
        "split": name,
        "queue_sha256": review["queue_sha256"],
        "custodian": "custodian-7",
        "acts": [
            {"act": act, "pass_sha256": sha}
            for act, sha in zip(acts, review["passes_sha256"], strict=True)
        ],
        "attests": list(ATTESTS),
    }
    return json.dumps(record | changes).encode()


def clean() -> tuple[dict[str, bytes], dict[str, bytes], bytes]:
    splits = {name: FILES[name].read_bytes() for name in SPLITS}
    return splits, {name: report_of(name) for name in SPLITS}, ATTESTATION.read_bytes()


def manifest_of(
    splits: dict[str, bytes],
    reviews: dict[str, bytes],
    attestation: bytes,
    *,
    resolutions: dict[str, bytes] | None = None,
    independence: dict[str, bytes] | None = None,
    revision: str | None = None,
) -> dict[str, object]:
    """A freeze whose independence evidence follows the reviews it is given."""
    if independence is None:
        independence = {name: attested(name, reviews[name]) for name in reviews}
    return manifest(
        splits,
        reviews,
        attestation,
        resolutions=resolutions,
        independence=independence,
        revision=revision,
    )


def edit(data: bytes, **changes: object) -> bytes:
    return json.dumps(json.loads(data) | changes).encode()


def without(data: bytes, field: str) -> bytes:
    return json.dumps({k: v for k, v in json.loads(data).items() if k != field}).encode()


def strings(value: object) -> set[str]:
    """Every string anywhere in a document, so a privacy check cannot miss a path."""
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        return {found for item in value.values() for found in strings(item)}
    if isinstance(value, list):
        return {found for item in value for found in strings(item)}
    return set()


def blocked(frozen: dict[str, object]) -> list[object]:
    reasons = frozen["blocked_by"]
    return reasons if isinstance(reasons, list) else [reasons]


def trail(frozen: dict[str, object], name: str) -> dict[str, object]:
    review = frozen["review"]
    assert isinstance(review, dict)
    entry = review[name]
    assert isinstance(entry, dict)
    return entry


class QueueTest(unittest.TestCase):
    def test_sample_is_a_seeded_tenth_rounded_up_and_not_a_prefix(self) -> None:
        # A fixed prefix, floor rounding or a seed-insensitive draw would each satisfy a
        # weaker test while breaking the stated policy, so pin all three.
        notes = {f"n{index:02d}": Note("mixed", TEA, {}) for index in reversed(range(11))}
        sample = review_sample("train", notes)
        # Reversed insertion order: the draw must come from the sorted ids, not the file.
        self.assertEqual(sample, review_sample("train", dict(reversed(notes.items()))))
        self.assertEqual(len(sample), 2)  # ceil(11/10), not 1
        self.assertEqual(sample, review_sample("train", notes))
        self.assertNotEqual(sample, tuple(sorted(notes))[:2])
        self.assertNotEqual(sample, review_sample("train", notes, seed=1))
        self.assertEqual(sample, tuple(sorted(sample)))
        for name in ("dev", "test"):
            with self.subTest(split=name):
                queue = queue_of(name)
                self.assertEqual(queue.ids, tuple(sorted(queue.notes)))
        with self.assertRaises(RecordError):
            review_sample("sealed", notes)

    def test_two_passes_differing_only_on_the_reason_do_not_agree(self) -> None:
        # Both passes say the tea never reached the writer, so a digest over the
        # derived flag alone would have called this round unanimous.
        text = "Planned tea, skipped tea, then had tea."
        planned = jsonl(row("t01", text, ("drink", 8, 11, "planned")))
        retracted = jsonl(row("t01", text, ("drink", 8, 11, "retracted")))
        notes = read_notes(planned)
        queue = Queue("train", digest(b"x"), notes, ("t01",), review_template(notes, ("t01",)))
        review = reconcile(queue, planned, retracted)
        self.assertEqual(review.counts["occurrence_conflicts"], 1)
        self.assertEqual(review.agreed["t01"], {})
        # Each reason also has its own agreed outcome, which one boolean could not say.
        self.assertNotEqual(
            reconcile(queue, planned, planned).outcome_sha256,
            reconcile(queue, retracted, retracted).outcome_sha256,
        )

    def test_a_template_is_not_a_valid_completed_pass(self) -> None:
        # Completion is structural: a queue row has no spans field at all, so the reader
        # refuses it as gold however it is serialized, and no digest decides the question.
        queue = queue_of("dev")
        rows = [json.loads(line) for line in queue.template.decode().splitlines()]
        self.assertEqual([raw["id"] for raw in rows], list(queue.ids))
        self.assertEqual({key for raw in rows for key in raw}, {"id", "category", "text"})
        compact = jsonl(*(json.dumps(raw, separators=(",", ":")) for raw in rows))
        self.assertNotEqual(compact, queue.template)
        for shape in (queue.template, compact):
            with self.subTest(length=len(shape)), self.assertRaises(RecordError):
                read_notes(shape)

    def test_reconciliation_separates_coverage_from_agreement(self) -> None:
        # The calibration classes themselves are covered by tests/test_policy.py. What is
        # new here is queue coverage: a wholly empty pass, a dropped row, a row outside
        # the queue, and a completed pass that found nothing.
        notes = read_notes(jsonl(row("t01", TEA, ("drink", 0, 3, True)), row("t09", MUG)))
        queue = Queue(
            "train", digest(b"x"), notes, ("t01", "t09"), review_template(notes, ("t01", "t09"))
        )
        both = jsonl(row("t01", TEA, ("drink", 0, 3, True)), row("t09", MUG))
        for name, (first, second, expected) in {
            "none reviewed": (b"", b"", {"notes": 0, "missing_rows": 2, "extra_rows": 0}),
            "one row left": (
                both,
                jsonl(row("t01", TEA, ("drink", 0, 3, True))),
                {"notes": 1, "missing_rows": 1, "extra_rows": 0},
            ),
            "outside the queue": (
                both,
                both + jsonl(row("zz", MUG)),
                {"notes": 2, "missing_rows": 0, "extra_rows": 1},
            ),
            "complete": (both, both, {"notes": 2, "missing_rows": 0, "extra_rows": 0}),
        }.items():
            with self.subTest(case=name):
                review = reconcile(queue, first, second)
                self.assertEqual({key: review.counts[key] for key in expected}, expected)
                self.assertEqual(disagreements(review.counts), 0)
        # A complete unanimous pass agrees with the file, so both digests are the labels.
        complete = reconcile(queue, both, both)
        self.assertEqual(complete.outcome_sha256, queue.labels)
        # One differing kind agrees on nothing of that mention, so the agreed set holds
        # only the other note: the digest is over mentions, not notes.
        other = jsonl(row("t01", TEA, ("food", 0, 3, True)), row("t09", MUG))
        split = reconcile(queue, both, other)
        self.assertEqual(disagreements(split.counts), 1)
        self.assertEqual(split.outcome_sha256, outcome({"t01": {}, "t09": {}}))
        with self.assertRaises(RecordError):
            reconcile(queue, both, jsonl(row("t01", MUG)))


class ResolutionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.queue = queue_of("dev")
        self.agreed = gold_pass("dev")
        self.disputed = disputed_pass("dev")

    def test_an_adjudication_cannot_replace_independently_agreed_labels(self) -> None:
        # The bypass this closes: adjudicate a unanimous review, or adjudicate a real
        # difference while quietly relabelling notes nobody disputed. A settled total and
        # a final digest cannot tell those apart, so the passes are recompared here.
        unanimous = report_of("dev")
        with self.assertRaises(RecordError) as nothing:
            resolve(self.queue, unanimous, self.agreed, self.agreed, self.agreed)
        self.assertIn("nothing to adjudicate", str(nothing.exception))

        report = report_of("dev", self.agreed, self.disputed)
        lines = self.agreed.decode().splitlines()
        # d01 holds an agreed rice mention and a wine mention the passes disagree about;
        # d02 is wholly agreed. Both agreed mentions are protected, because the mention
        # and not the note is the annotation unit.
        no_rice = lines[0].replace('{"kind": "food", "start": 4, "end": 8, "had": true}, ', "")
        for name, rows in {
            "a wholly agreed note": [*lines[:1], lines[1].replace("symptom", "food", 1), lines[2]],
            "the note also in dispute": [no_rice, *lines[1:]],
        }.items():
            with self.subTest(reopened=name), self.assertRaises(RecordError) as reopened:
                resolve(self.queue, report, self.agreed, self.disputed, jsonl(*rows))
            self.assertIn("reopen", str(reopened.exception))

        # Nor may it add a mention nobody put forward. Every agreed mention survives
        # such a pass, so only the second protection catches it.
        def plus(index: int, span: tuple[str, int, int, bool]) -> bytes:
            rows = [json.loads(line) for line in lines]
            kind, start, end, had = span
            rows[index]["spans"].append({"kind": kind, "start": start, "end": end, "had": had})
            return jsonl(*(json.dumps(raw) for raw in rows))

        def present() -> bytes:
            """Pass B's reading of the disputed wine, but asserting the writer had it."""
            rows = [json.loads(line) for line in self.disputed.decode().splitlines()]
            rows[0]["spans"][1]["had"] = True
            return jsonl(*(json.dumps(raw) for raw in rows))

        for name, invented in {
            # `morning` in d02: a substring both passes agreed is not a mention. The
            # note itself is not empty, it carries an agreed symptom mention.
            "a wholly agreed note": plus(1, ("food", 18, 25, True)),
            "the note also in dispute": plus(0, ("food", 0, 3, True)),
            # Both passes marked the wine absent, so this kind was proposed and this
            # occurrence was not. A membership test on the span alone would admit it.
            "a proposed span, a new occurrence": present(),
        }.items():
            with self.subTest(added=name), self.assertRaises(RecordError) as added:
                resolve(self.queue, report, self.agreed, self.disputed, invented)
            self.assertIn("put forward", str(added.exception))
        # A report that does not describe the passes it claims cannot be resolved either.
        with self.assertRaises(RecordError):
            resolve(self.queue, unanimous, self.agreed, self.disputed, self.agreed)

    def test_a_resolution_clears_a_difference_and_stays_bound_to_its_review(self) -> None:
        report = report_of("dev", self.agreed, self.disputed)
        settled = resolve(
            self.queue, report, self.agreed, self.disputed, self.agreed, evidence="store/ref-7"
        )
        self.assertEqual((settled.resolved, settled.reopened), (1, 0))
        self.assertEqual(settled.outcome_sha256, self.queue.labels)
        self.assertEqual(settled.review_sha256, digest(report))
        self.assertNotEqual(settled.agreed_sha256, settled.outcome_sha256)

        splits, reviews, attestation = clean()
        reviews["dev"] = report
        self.assertIn(
            "unresolved_disagreements", blocked(manifest_of(splits, reviews, attestation))
        )
        document = json.dumps(settled.document()).encode()
        frozen = manifest_of(splits, reviews, attestation, resolutions={"dev": document})
        self.assertEqual((frozen["gate"], frozen["blocked_by"]), ("frozen", []))
        # The trail keeps what was counted before adjudication beside what settled it.
        entry = trail(frozen, "dev")
        self.assertEqual(entry["counts"], read_review(report).counts)
        self.assertEqual(
            entry["resolution"],
            {
                "review_sha256": digest(report),
                "agreed_sha256": settled.agreed_sha256,
                "outcome_sha256": self.queue.labels,
                "resolved": 1,
                "reopened": 0,
                "added": 0,
                "evidence": "store/ref-7",
            },
        )
        for reason, swap in (
            ("resolution_not_bound_to_this_review", edit(document, review_sha256="0" * 64)),
            ("resolution_not_bound_to_this_review", edit(document, agreed_sha256="0" * 64)),
            ("labels_not_reviewed", edit(document, outcome_sha256="0" * 64)),
            ("resolution_leaves_disagreements", edit(document, resolved=99)),
            ("resolution_reopened_agreed_labels", edit(document, reopened=1)),
            ("resolution_added_unreviewed_mentions", edit(document, added=1)),
        ):
            with self.subTest(reason=reason, swap=digest(swap)[:8]):
                given = manifest_of(splits, reviews, attestation, resolutions={"dev": swap})
                self.assertIn(reason, blocked(given))
        # When adjudication changes a label, the settled outcome is the adjudicator's and
        # the committed file no longer matches: it has to be rewritten before it freezes.
        changed = resolve(self.queue, report, self.agreed, self.disputed, self.disputed)
        self.assertEqual((changed.resolved, changed.reopened), (1, 0))
        self.assertNotEqual(changed.outcome_sha256, self.queue.labels)
        self.assertIn(
            "labels_not_reviewed",
            blocked(
                manifest_of(
                    splits,
                    reviews,
                    attestation,
                    resolutions={"dev": json.dumps(changed.document()).encode()},
                )
            ),
        )
        # The evidence reference is published, so it must be an identifier, not prose.
        for unsafe in ("a note about Tea, no toast", "ref 7", ""):
            with self.subTest(evidence=unsafe), self.assertRaises(RecordError):
                resolve(
                    self.queue, report, self.agreed, self.disputed, self.agreed, evidence=unsafe
                )
        for bad in (
            edit(document, evidence="two words"),
            edit(document, resolved=0),
            edit(document, resolved=True),
            edit(document, policy_version="0.9.0"),
            edit(document, outcome_sha256="settled"),
        ):
            with self.subTest(length=len(bad)), self.assertRaises(RecordError):
                read_resolution(bad)


class FreezeTest(unittest.TestCase):
    def test_review_reports_must_be_consistent_current_and_aggregate(self) -> None:
        # The gate trusts this document, so a forged or stale one must not read clean.
        report = report_of("dev")
        self.assertEqual(read_review(report).notes_sha256, digest(FILES["dev"].read_bytes()))
        counts = json.loads(report)["counts"]
        for name, bad in {
            "not json": b"[]",
            "repeated field": b'{"split": "dev", "split": "test"}',
            "runaway nesting": b"[" * 2000,
            "another schema": edit(report, schema_version=2),
            "another policy": edit(report, policy_version="0.9.0"),
            "no pass digests": without(report, "passes_sha256"),
            "one pass digest": edit(report, passes_sha256=["0" * 64]),
            "blank pass digests": edit(report, passes_sha256=["", ""]),
            "outcome is not a digest": edit(report, outcome_sha256="agreed"),
            "extra counter": edit(report, counts=counts | {"operator_lark": 1}),
            "missing counter": edit(
                report, counts={k: v for k, v in counts.items() if k != "agreed"}
            ),
            "negative counter": edit(report, counts=counts | {"only_first": -1}),
        }.items():
            with self.subTest(case=name), self.assertRaises(RecordError):
                read_review(bad)
        # A report may still claim coverage it does not have, so the gate recomputes it.
        splits, reviews, attestation = clean()
        for claimed in (dict.fromkeys(counts, 0), counts | {"notes": 2}):
            with self.subTest(notes=claimed["notes"]):
                given = manifest_of(
                    splits, reviews | {"dev": edit(report, counts=claimed)}, attestation
                )
                self.assertIn("review_coverage_inconsistent", blocked(given))
        # A dropped note carrying no mentions leaves the outcome digest intact, and an
        # extra row never reaches it, so only these blockers stand between them and a
        # freeze. Removing either from `outstanding` must fail here.
        for reason, claimed in (
            ("unreviewed_notes", counts | {"notes": 2, "missing_rows": 1}),
            ("notes_outside_the_queue", counts | {"extra_rows": 1}),
        ):
            with self.subTest(reason=reason):
                forged = edit(report, counts=claimed)
                self.assertIn(
                    reason, blocked(manifest_of(splits, reviews | {"dev": forged}, attestation))
                )

    def test_a_review_of_another_sample_cannot_cover_this_queue(self) -> None:
        # Same split bytes and the same queue size, but another seed drew other ids.
        # Nothing else in the report distinguishes them, so the queue digest must.
        splits, reviews, attestation = clean()
        data = splits["train"]
        notes = read_notes(data)
        here = queue_of("train")
        there = review_sample("train", notes, seed=SEED + 1)
        self.assertNotEqual(there, here.ids)
        other = Queue("train", digest(data), notes, there, review_template(notes, there))
        passes = gold_pass("train", there)
        report = reconcile(other, passes, passes)
        self.assertEqual((report.notes_sha256, report.split), (digest(data), "train"))
        self.assertEqual(report.counts["queued"], len(here.ids))
        self.assertNotEqual(report.queue_sha256, digest(here.template))
        document = json.dumps(report.document()).encode()
        frozen = manifest_of(splits, reviews | {"train": document}, attestation)
        self.assertIn("review_not_bound_to_these_files", blocked(frozen))

    def test_duplicate_audit_evidence_must_be_complete_and_consistent(self) -> None:
        # Absent evidence is not clean evidence: an empty findings object satisfies
        # `any` and a grouping object with no digest satisfies a presence check.
        attestation = ATTESTATION.read_bytes()
        covered = json.loads(attestation)["splits"]
        grouping = json.loads(attestation)["grouping"]
        findings = json.loads(attestation)["findings"]
        self.assertEqual(read_attestation(attestation).status, "clean")
        for name, bad in {
            "no finding counters": edit(attestation, findings={}),
            "one finding counter missing": edit(
                attestation, findings={k: v for k, v in findings.items() if k != "findings"}
            ),
            "unrecognized finding counter": edit(attestation, findings=findings | {"maybe": 0}),
            "negative finding counter": edit(attestation, findings=findings | {"findings": -1}),
            "grouping without a digest": edit(
                attestation, grouping={k: v for k, v in grouping.items() if k != "sha256"}
            ),
            "grouping digest not a digest": edit(
                attestation, grouping=grouping | {"sha256": "unknown"}
            ),
            "grouping with a private field": edit(
                attestation, grouping=grouping | {"author_lark": 3}
            ),
            "grouping without a coverage verdict": edit(
                attestation, grouping={k: v for k, v in grouping.items() if k != "coverage"}
            ),
            # Version 1 carried no identity findings and no coverage verdict, so a
            # freeze cannot read one as evidence under this contract.
            "a version 1 attestation": edit(attestation, attestation_version=1),
            "another check": edit(attestation, check="near_duplicates"),
            "no status": without(attestation, "status"),
            "unrecognized status": edit(attestation, status="reviewer_lark"),
            "unnamed file": edit(attestation, splits=[{"notes": 10, "sha256": "0" * 64}]),
            "repeated split": edit(attestation, splits=[covered[0], covered[0]]),
        }.items():
            with self.subTest(case=name), self.assertRaises(RecordError):
                read_attestation(bad)
        splits, reviews, _ = clean()

        def grouped(**changes: object) -> bytes:
            return edit(attestation, grouping=grouping | changes)

        stale = edit(attestation, splits=[covered[0] | {"sha256": "0" * 64}, *covered[1:]])
        for reason, audit in (
            ("duplicate_audit_not_clean", edit(attestation, status="finding")),
            (
                "duplicate_audit_not_clean",
                edit(attestation, findings=findings | {"ambiguous": 1, "findings": 1}),
            ),
            ("duplicate_audit_without_grouping_evidence", without(attestation, "grouping")),
            ("duplicate_audit_covers_other_notes", grouped(declared_notes=15)),
            ("relationship_coverage_incomplete", grouped(coverage="partial")),
            ("relationship_coverage_incomplete", grouped(missing_required=1)),
            ("duplicate_audit_grouping_inconsistent", grouped(crossing_relations=1)),
            ("duplicate_audit_grouping_inconsistent", grouped(relations=0)),
            ("duplicate_audit_not_bound_to_these_files", stale),
        ):
            with self.subTest(reason=reason, audit=digest(audit)[:8]):
                frozen = manifest_of(splits, reviews, audit)
                self.assertEqual(frozen["gate"], "blocked")
                self.assertIn(reason, blocked(frozen))
        # An unapproved parameter is named by its blocker and never echoed.
        odd = manifest_of(splits, reviews, edit(attestation, denominator="jaccard_union"))
        self.assertIn("duplicate_audit_parameters_not_approved", blocked(odd))
        self.assertNotIn("jaccard_union", json.dumps(odd))

    def test_independence_evidence_separates_agreement_from_a_reused_submission(self) -> None:
        # Two reviewers who agree on every mention submit identical bytes, so no
        # digest comparison and no difference count can tell genuine agreement from
        # one submission handed in twice. The custodian's record is the evidence.
        splits, reviews, attestation = clean()
        acts = json.loads(attested("dev", reviews["dev"]))["acts"]
        self.assertEqual(
            json.loads(reviews["dev"])["passes_sha256"], [digest(gold_pass("dev"))] * 2
        )
        self.assertEqual({act["pass_sha256"] for act in acts}, {digest(gold_pass("dev"))})
        frozen = manifest_of(splits, reviews, attestation)
        self.assertEqual((frozen["gate"], frozen["blocked_by"]), ("frozen", []))
        # Only the number of acts, the custodian and the claims are published.
        self.assertEqual(
            trail(frozen, "dev")["independence"],
            {
                "acts": PASSES,
                "custodian": "custodian-7",
                "attests": list(ATTESTS),
                "sha256": digest(attested("dev", reviews["dev"])),
            },
        )
        self.assertFalse(strings(frozen) & {act["act"] for act in acts})

        def record(**changes: object) -> dict[str, bytes]:
            given = {name: attested(name, reviews[name]) for name in SPLITS}
            return given | {"dev": attested("dev", reviews["dev"], **changes)}

        for reason, given in (
            # One act, twice: the same annotation act cannot be its own check.
            ("reused_submission", record(acts=[acts[0], acts[0]])),
            ("independence_not_bound_to_this_queue", record(queue_sha256="0" * 64)),
            (
                "independence_not_bound_to_these_passes",
                record(acts=[acts[0], acts[1] | {"pass_sha256": "0" * 64}]),
            ),
            ("independence_claims_incomplete", record(attests=list(ATTESTS[:-1]))),
            (
                "independence_not_attested",
                {name: attested(name, reviews[name]) for name in ("train", "test")},
            ),
        ):
            with self.subTest(reason=reason):
                blocking = manifest_of(splits, reviews, attestation, independence=given)
                self.assertEqual(blocking["gate"], "blocked")
                self.assertIn(reason, blocked(blocking))
        cases: dict[str, dict[str, object]] = {
            "another version": {"independence_version": 2},
            "one act": {"acts": [acts[0]]},
            "an act without a digest": {"acts": [{"act": "store/act-a"}, acts[1]]},
            "an act digest that is not a digest": {
                "acts": [acts[0] | {"pass_sha256": "x"}, acts[1]]
            },
            "a custodian who is not a reference": {"custodian": "Lark, second reader"},
            "an act that is not a reference": {
                "acts": [acts[0] | {"act": "reviewer lark"}, acts[1]]
            },
            "a claim that is not a reference": {"attests": [*ATTESTS, "they sat apart"]},
            "another split": {"split": "sealed"},
        }
        # Two distinct passes, so the order the record lists the acts in can matter.
        two = report_of("dev", gold_pass("dev"), disputed_pass("dev"))
        digests = json.loads(two)["passes_sha256"]
        self.assertNotEqual(*digests)
        signed = read_independence(attested("dev", two))
        # A record describes two acts, not a first and a second submission.
        self.assertEqual(bindings(signed, queue_of("dev"), tuple(reversed(digests))), ())
        for name, bad in cases.items():
            with self.subTest(case=name), self.assertRaises(RecordError):
                read_independence(attested("dev", reviews["dev"], **bad))

    def test_clean_review_and_audit_freeze_an_aggregate_manifest(self) -> None:
        splits, reviews, attestation = clean()
        frozen = manifest_of(splits, reviews, attestation, revision="0" * 40)
        self.assertEqual((frozen["gate"], frozen["blocked_by"]), ("frozen", []))
        # Independent expectations for the published counts and digests.
        self.assertEqual(
            frozen["splits"],
            {
                "train": {"notes": 10, "sha256": digest(FILES["train"].read_bytes())},
                "dev": {"notes": 3, "sha256": digest(FILES["dev"].read_bytes())},
                "test": {"notes": 3, "sha256": digest(FILES["test"].read_bytes())},
            },
        )
        self.assertEqual(
            frozen["review_policy"],
            {
                "sampled_split": "train",
                "sample_denominator": 10,
                "reviewed_in_full": ["dev", "test"],
                "independent_passes": 2,
            },
        )
        entry = trail(frozen, "dev")
        self.assertEqual(
            entry["sha256"],
            {
                "report": digest(reviews["dev"]),
                "queue": digest(queue_of("dev").template),
                "agreed_outcome": queue_of("dev").labels,
                "passes": [digest(gold_pass("dev"))] * 2,
            },
        )
        self.assertIsNone(entry["resolution"])
        # The manifest travels publicly. Check every string it publishes, not a
        # chosen few: no value may be a note id and no note text may appear at all.
        notes = {key: note for name in SPLITS for key, note in read_notes(splits[name]).items()}
        self.assertFalse(strings(frozen) & notes.keys())
        for text in {note.text for note in notes.values()}:
            self.assertNotIn(text, json.dumps(frozen))
        with self.assertRaises(RecordError):
            manifest_of({"train": splits["train"]}, reviews, attestation)
        with self.assertRaises(RecordError):
            manifest_of(splits, {n: reviews[n] for n in ("train", "dev")}, attestation)
        with self.assertRaises(RecordError):
            manifest_of(splits, reviews, attestation, resolutions={"sealed": b"{}"})

    def test_changed_labels_and_changed_bytes_both_invalidate_a_snapshot(self) -> None:
        # The queue omits labels, so two reviewers can agree while the frozen file carries
        # a different one; and a whitespace-only edit changes no label at all.
        splits, reviews, attestation = clean()
        frozen = manifest_of(splits, reviews, attestation)
        self.assertTrue(verify(frozen, splits))
        self.assertTrue(verify(json.loads(json.dumps(frozen)), splits))
        relabelled = splits | {
            "test": splits["test"].replace(b'"kind": "medication"', b'"kind": "food"', 1)
        }
        self.assertEqual(
            digest(queue_of("test").template), digest(queues(relabelled)["test"].template)
        )
        self.assertIn("labels_not_reviewed", blocked(manifest_of(relabelled, reviews, attestation)))
        for name in SPLITS:
            with self.subTest(split=name):
                spaced = splits | {name: splits[name].replace(b'{"id"', b'{ "id"', 1)}
                self.assertEqual(read_notes(spaced[name]).keys(), read_notes(splits[name]).keys())
                self.assertFalse(verify(frozen, spaced))
                self.assertIn(
                    "review_not_bound_to_these_files",
                    blocked(manifest_of(spaced, reviews, attestation)),
                )

    def test_command_line_queue_review_resolve_and_gate(self) -> None:
        # Only what the entry points add: writing a queue once, the argument pairings,
        # a resolution round trip and the exit code. The gate itself is covered above.
        env = {**os.environ, "PYTHONPATH": str(ROOT)}

        def call(*command: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-m", *command], capture_output=True, text=True, env=env, cwd=ROOT
            )

        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            paths = {name: work / f"{name}-review.json" for name in SPLITS}
            for name in ("train", "test"):
                paths[name].write_bytes(report_of(name))
            template, first = work / "queue.jsonl", work / "first.jsonl"
            first.write_bytes(gold_pass("dev"))
            second = work / "second.jsonl"
            second.write_bytes(disputed_pass("dev"))
            review = ("sym_model.review", "dev", str(FILES["dev"]), "--template", str(template))
            done = call(*review, "--first", str(first), "--second", str(second))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(template.read_bytes(), queue_of("dev").template)
            self.assertEqual(json.loads(done.stdout)["blockers"], ["unresolved_disagreements"])
            paths["dev"].write_text(done.stdout)
            self.assertIn("already exists", call(*review).stderr)
            # The custodian checks the independence record before handing it on.
            records = {name: work / f"{name}-acts.json" for name in SPLITS}
            for name in SPLITS:
                records[name].write_bytes(attested(name, paths[name].read_bytes()))
            checked = call(*review[:3], "--independence", str(records["dev"]))
            self.assertEqual(checked.returncode, 0, checked.stderr)
            self.assertEqual(
                json.loads(checked.stdout)["independence"]["acts"], PASSES, checked.stdout
            )
            # The check refuses what the freeze would block on, rather than printing
            # a shape check a custodian could read as a binding one.
            refused = call(*review[:3], "--independence", str(records["train"]))
            self.assertEqual(refused.returncode, 2)
            self.assertIn("independence_not_bound_to_this_queue", refused.stderr)
            self.assertIn(
                "both independent passes", call(*review[:3], "--first", str(first)).stderr
            )
            unpaired = call(*review[:3], "--resolve", str(first), "--report", str(paths["dev"]))
            self.assertIn("the two passes the review compared", unpaired.stderr)

            def freeze(*extra: str) -> subprocess.CompletedProcess[str]:
                command = ["sym_model.freeze", "--attestation", str(ATTESTATION)]
                for name in SPLITS:
                    command += [
                        "--split",
                        f"{name}={FILES[name]}",
                        "--review",
                        f"{name}={paths[name]}",
                        "--independence",
                        f"{name}={records[name]}",
                    ]
                return call(*command, *extra)

            self.assertEqual(freeze().returncode, 1)
            settled = work / "dev-resolution.json"
            done = call(
                *review[:3],
                "--first",
                str(first),
                "--second",
                str(second),
                "--resolve",
                str(first),
                "--report",
                str(paths["dev"]),
                "--evidence",
                "store/ref-7",
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            settled.write_text(done.stdout)
            output = work / "manifest.json"
            done = freeze("--resolution", f"dev={settled}", "--output", str(output))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(output.read_text())["gate"], "frozen")
            self.assertIn(
                "already exists",
                freeze("--resolution", f"dev={settled}", "--output", str(output)).stderr,
            )
