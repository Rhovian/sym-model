import unittest
from pathlib import Path

from sym_model.calibration import agreement
from sym_model.projections import (
    ORDERED_KINDS,
    TAGGER_LABELS,
    decode_tagger,
    span_targets,
    tagger_labels,
)
from sym_model.records import KINDS, Note, RecordError, Span, read_notes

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


def pair(*mentions: tuple[Span, bool]) -> dict[str, Note]:
    return {"n": Note("mixed", PAIN, dict(mentions))}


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
        note = Note("mixed", "Teatea", {Span("drink", 0, 3): True, Span("drink", 3, 6): True})
        self.assertEqual(decode_tagger(tagger_labels(note)), note.mentions)

    def test_unknown_label_is_refused(self) -> None:
        with self.assertRaises(RecordError):
            decode_tagger(["B-drink-maybe"])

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
