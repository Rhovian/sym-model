import unittest
from pathlib import Path

from sym_model.calibration import agreement
from sym_model.projections import (
    ORDERED_KINDS,
    TAGGER_LABELS,
    decode_tagger,
    span_targets,
    tagger_labels,
    unexpressible,
)
from sym_model.records import ABSENT, AFFIRMED, KINDS, Claim, Note, RecordError, Span, read_notes

ROOT = Path(__file__).resolve().parents[1]
PAIN = "Tea, no chest pain."
TEA = Span("drink", 0, 3)
PAIN_SPAN = Span("symptom", 8, 18)
# The guide's documented surface form for every policy fixture, in offset order.
SURFACES = {
    "pair-plan": (("drink", "tea", False), ("drink", "tea", True)),
    "pair-negation": (("drink", "Tea", True), ("symptom", "chest pain", False)),
    "compound-nested": (("drink", "Green tea", True), ("food", "toast", False)),
    "dose-time": (("medication", "paracetamol", True), ("medication", "dose", False)),
    "other-speaker": (("drink", "water", True),),
    "planted": (("drink", "ginger tea", True),),
    "uncertain": (("symptom", "mild headache", True), ("drink", "coffee", False)),
    "variants": (("food", "yoghurt", True), ("food", "yogurt", True)),
}


# Every claim example's documented surface form and claim, in offset order.
CLAIMS = {
    "correction": (
        ("food", "toast", "writer", "retracted"),
        ("food", "cereal", "writer", "affirmed"),
    ),
    "repeat": (
        ("drink", "tea", "writer", "planned"),
        ("drink", "tea", "writer", "skipped"),
        ("drink", "tea", "writer", "affirmed"),
    ),
    "uncertain": (("food", "rice", "writer", "uncertain"),),
    "other-subject": (
        ("food", "soup", "other", "affirmed"),
        ("drink", "water", "writer", "affirmed"),
    ),
}


def pair(*mentions: tuple[Span, bool | Claim]) -> dict[str, Note]:
    """One invented note. A bare flag is the v1 claim: affirmed, or absent with no reason."""
    claims = {s: m if isinstance(m, Claim) else AFFIRMED if m else ABSENT for s, m in mentions}
    return {"n": Note("mixed", PAIN, claims)}


class ProjectionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.notes = read_notes((ROOT / "examples/policy.jsonl").read_bytes())

    def test_label_order_covers_every_kind_and_state(self) -> None:
        # A kind added to the reader must reach the exported label order.
        self.assertEqual(set(ORDERED_KINDS), KINDS)
        self.assertEqual(len(TAGGER_LABELS), 1 + 4 * len(ORDERED_KINDS))
        self.assertEqual(TAGGER_LABELS[0], "O")
        self.assertEqual(len(set(TAGGER_LABELS)), len(TAGGER_LABELS))

    def test_tagger_round_trip_preserves_offsets_and_occurrence(self) -> None:
        self.assertEqual(self.notes.keys(), SURFACES.keys())
        for key, note in self.notes.items():
            with self.subTest(note=key):
                labels = tagger_labels(note)
                self.assertEqual(len(labels), len(note.text))
                self.assertEqual(decode_tagger(labels), note.mentions)
                ordered = sorted(note.mentions.items(), key=lambda item: item[0].start)
                self.assertEqual(
                    tuple((s.kind, note.text[s.start : s.end], had) for s, had in ordered),
                    SURFACES[key],
                )

    def test_adjacent_mentions_of_one_kind_stay_separate(self) -> None:
        # Same kind and state, so only the beginning prefix separates the two mentions.
        # decode_tagger also consumes predicted labels, which the reader never screens.
        note = Note(
            "mixed", "Teatea", dict.fromkeys((Span("drink", 0, 3), Span("drink", 3, 6)), AFFIRMED)
        )
        self.assertEqual(decode_tagger(tagger_labels(note)), note.mentions)

    def test_unknown_label_is_refused(self) -> None:
        with self.assertRaises(RecordError):
            decode_tagger(["B-drink-maybe"])

    def test_claim_examples_slice_the_text_the_guide_quotes(self) -> None:
        notes = read_notes((ROOT / "examples/events.jsonl").read_bytes())
        self.assertEqual(notes.keys(), CLAIMS.keys())
        for key, note in notes.items():
            ordered = sorted(note.events.items(), key=lambda item: item[0].start)
            with self.subTest(note=key):
                self.assertEqual(
                    tuple(
                        (s.kind, note.text[s.start : s.end], c.subject, c.assertion)
                        for s, c in ordered
                    ),
                    CLAIMS[key],
                )

    def test_claims_project_or_report_their_loss(self) -> None:
        notes = read_notes((ROOT / "examples/events.jsonl").read_bytes())
        hedged, others, repeat = notes["uncertain"], notes["other-subject"], notes["repeat"]
        # The 17 labels have no cell for an unavailable occurrence, so both the
        # writer's hedge and another person's item are refused, not flattened.
        for note in (hedged, others):
            with self.subTest(lost=unexpressible(note, "tagger")), self.assertRaises(RecordError):
                tagger_labels(note)
        self.assertEqual(unexpressible(hedged, "tagger"), ((10, 14),))
        self.assertEqual(unexpressible(others, "tagger"), ((8, 12),))
        # An absence still projects; only its reason collapses, and the gold keeps it.
        self.assertEqual(tagger_labels(repeat)[8], "B-drink-absent")
        self.assertEqual(repeat.events[Span("drink", 8, 11)].assertion, "planned")
        # The span family keeps drafted mentions only and names what it dropped.
        self.assertEqual(span_targets(others)["drink"], [(20, 25)])
        self.assertEqual(unexpressible(repeat, "span"), ((8, 11), (21, 24)))
        with self.assertRaises(RecordError):
            unexpressible(repeat, "both")

    def test_invalid_gold_is_refused_by_every_stage(self) -> None:
        # Two kinds on one range would overwrite each other in any stage keyed on
        # the range, so each refuses it the way the reader does.
        clash = pair((TEA, True), (Span("food", 0, 3), False))
        stages = (
            lambda: agreement(clash, clash),
            lambda: tagger_labels(clash["n"]),
            lambda: span_targets(clash["n"]),
            lambda: unexpressible(clash["n"], "tagger"),
            lambda: unexpressible(clash["n"], "span"),
        )
        for index, stage in enumerate(stages):
            with self.subTest(stage=index), self.assertRaises(RecordError):
                stage()

    def test_span_family_keeps_positives_only(self) -> None:
        plan = self.notes["pair-plan"]
        self.assertEqual(plan.mentions[Span("drink", 10, 13)], False)
        self.assertEqual(span_targets(plan)["drink"], [(36, 39)])
        self.assertEqual(
            span_targets(self.notes["variants"]),
            {"symptom": [], "food": [(9, 16), (26, 32)], "drink": [], "medication": []},
        )


class CalibrationTest(unittest.TestCase):
    def test_each_disagreement_class_is_counted_once(self) -> None:
        first = {
            "agree": pair((TEA, True))["n"],
            "kind": pair((TEA, True))["n"],
            "occurrence": pair((PAIN_SPAN, False))["n"],
            "boundary": pair((PAIN_SPAN, False))["n"],
            "split": pair((Span("symptom", 8, 13), False), (Span("symptom", 14, 18), False))["n"],
            "mine": pair((TEA, True))["n"],
            "theirs": pair()["n"],
        }
        second = {
            "agree": pair((TEA, True))["n"],
            "kind": pair((Span("food", 0, 3), True))["n"],
            "occurrence": pair((PAIN_SPAN, True))["n"],
            "boundary": pair((Span("symptom", 14, 18), False))["n"],
            "split": pair((Span("symptom", 8, 18), False))["n"],
            "mine": pair()["n"],
            "theirs": pair((TEA, True))["n"],
        }
        self.assertEqual(
            agreement(first, second),
            {
                "notes": 7,
                "agreed": 1,
                "kind_conflicts": 1,
                "occurrence_conflicts": 1,
                "boundary_conflicts": 5,
                "only_first": 1,
                "only_second": 1,
            },
        )
        # only_first and only_second are 1 each by construction, so a retained count
        # must not depend on which pass was named first.
        self.assertEqual(agreement(second, first), agreement(first, second))

    def test_passes_must_describe_the_same_batch(self) -> None:
        for second in ({}, {"other": pair((TEA, True))["n"]}, {"n": Note("mixed", "Tea", {})}):
            with self.subTest(second=sorted(second)), self.assertRaises(RecordError):
                agreement(pair((TEA, True)), second)

    def test_prepared_batch_matches_the_reviewer_template(self) -> None:
        batch = read_notes((ROOT / "examples/calibration/batch.jsonl").read_bytes())
        mine = read_notes((ROOT / "examples/calibration/labels-15.jsonl").read_bytes())
        self.assertEqual(batch.keys(), mine.keys())
        for key, note in batch.items():
            with self.subTest(note=key):
                self.assertEqual(note.mentions, {})
                self.assertEqual(note.text, mine[key].text)
        self.assertTrue(any(note.mentions for note in mine.values()))
