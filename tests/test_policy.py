import unittest
from collections.abc import Callable
from pathlib import Path

from sym_model.calibration import agreement
from sym_model.evaluation import evaluate
from sym_model.projections import (
    ORDERED_KINDS,
    TAGGER_LABELS,
    SpanFamily,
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
#: Each mention a fixture is expected to hold, in offset order.
type Rows = dict[str, tuple[tuple[str, str, Claim], ...]]
# The guide's documented surface form for every policy fixture. Those rows carry
# no claim fields, so a false reads back as a generalized absence and a true as
# the writer's own affirmation.
SURFACES: Rows = {
    "pair-plan": (("drink", "tea", ABSENT), ("drink", "tea", AFFIRMED)),
    "pair-negation": (("drink", "Tea", AFFIRMED), ("symptom", "chest pain", ABSENT)),
    "compound-nested": (("drink", "Green tea", AFFIRMED), ("food", "toast", ABSENT)),
    "dose-time": (("medication", "paracetamol", AFFIRMED), ("medication", "dose", ABSENT)),
    "other-speaker": (("drink", "water", AFFIRMED),),
    "planted": (("drink", "ginger tea", AFFIRMED),),
    "uncertain": (("symptom", "mild headache", AFFIRMED), ("drink", "coffee", ABSENT)),
    "variants": (("food", "yoghurt", AFFIRMED), ("food", "yogurt", AFFIRMED)),
}
# Every claim example's surface form and full claim, in offset order.
CLAIMS: Rows = {
    "correction": (
        ("food", "toast", Claim(assertion="retracted")),
        ("food", "cereal", AFFIRMED),
    ),
    "repeat": (
        ("drink", "tea", Claim(assertion="planned")),
        ("drink", "tea", Claim(assertion="skipped")),
        ("drink", "tea", AFFIRMED),
    ),
    "uncertain": (("food", "rice", Claim(assertion="uncertain")),),
    "other-subject": (("food", "soup", Claim("other")), ("drink", "water", AFFIRMED)),
}
#: No kind has a target, which is also what a note with nothing to draft projects to.
EMPTY: dict[str, list[tuple[int, int]]] = dict.fromkeys(ORDERED_KINDS, [])


def pair(*mentions: tuple[Span, bool | Claim]) -> dict[str, Note]:
    """One invented note. A bare flag is the v1 claim, affirmed or absent."""
    claims = {s: m if isinstance(m, Claim) else AFFIRMED if m else ABSENT for s, m in mentions}
    return {"n": Note("mixed", PAIN, claims)}


# Every stage keyed on the mention's identity, each of which must refuse gold the
# reader refuses rather than letting one mention overwrite another.
STAGES: tuple[Callable[[dict[str, Note]], object], ...] = (
    lambda notes: agreement(notes, notes),
    lambda notes: tagger_labels(notes["n"]),
    lambda notes: span_targets(notes["n"]),
    lambda notes: unexpressible(notes["n"], "tagger"),
    lambda notes: unexpressible(notes["n"], "span"),
    lambda notes: evaluate(notes, {"n": []}, 0.0),
)


class ProjectionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.notes = read_notes((ROOT / "examples/policy.jsonl").read_bytes())
        self.claims = read_notes((ROOT / "examples/events.jsonl").read_bytes())

    def test_label_order_covers_every_kind_and_state(self) -> None:
        # A kind added to the reader must reach the exported label order.
        self.assertEqual(set(ORDERED_KINDS), KINDS)
        self.assertEqual(len(TAGGER_LABELS), 1 + 4 * len(ORDERED_KINDS))
        self.assertEqual(TAGGER_LABELS[0], "O")
        self.assertEqual(len(set(TAGGER_LABELS)), len(TAGGER_LABELS))

    def test_fixture_mentions_slice_the_quoted_text_and_round_trip(self) -> None:
        for notes, expected in ((self.notes, SURFACES), (self.claims, CLAIMS)):
            self.assertEqual(notes.keys(), expected.keys())
            for key, note in notes.items():
                with self.subTest(note=key):
                    spans = sorted(note.events.items(), key=lambda item: item[0].start)
                    sliced = tuple((s.kind, note.text[s.start : s.end], c) for s, c in spans)
                    self.assertEqual(sliced, expected[key])
                    # Whether the 17 labels can carry this note is decided from the
                    # expected claims, never from the helper the tagger refuses by.
                    if all(c.occurred is not None for _, _, c in expected[key]):
                        labels = tagger_labels(note)
                        self.assertEqual(len(labels), len(note.text))
                        self.assertEqual(decode_tagger(labels), note.mentions)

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

    def test_claims_project_or_report_their_loss(self) -> None:
        hedged, others = self.claims["uncertain"], self.claims["other-subject"]
        repeat = self.claims["repeat"]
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
        # The span family reports what it dropped beside what it kept, so an empty
        # projection of a wholly unexpressible note cannot read as an empty note.
        water = SpanFamily({**EMPTY, "drink": [(20, 25)]}, ((8, 12),))
        self.assertEqual(span_targets(others), water)
        self.assertEqual(span_targets(hedged), SpanFamily(EMPTY, ((10, 14),)))
        self.assertEqual(span_targets(repeat).lost, ((8, 11), (21, 24)))
        with self.assertRaises(RecordError):
            unexpressible(repeat, "both")

    def test_invalid_gold_is_refused_by_every_stage_in_either_order(self) -> None:
        # Two kinds on one range would overwrite each other in any stage keyed on
        # the range, so each refuses it as the reader does, whichever comes first.
        drafted, denied = (TEA, True), (Span("food", 0, 3), False)
        for mentions in ((drafted, denied), (denied, drafted)):
            clash = pair(*mentions)
            for index, stage in enumerate(STAGES):
                first = mentions[0][0].kind
                with self.subTest(first=first, stage=index), self.assertRaises(RecordError):
                    stage(clash)

    def test_span_family_keeps_positives_only(self) -> None:
        plan = self.notes["pair-plan"]
        self.assertEqual(
            span_targets(plan), SpanFamily({**EMPTY, "drink": [(36, 39)]}, ((10, 13),))
        )
        self.assertEqual(
            span_targets(self.notes["variants"]),
            SpanFamily({**EMPTY, "food": [(9, 16), (26, 32)]}, ()),
        )


class CalibrationTest(unittest.TestCase):
    def test_each_disagreement_class_is_counted_once(self) -> None:
        first = {
            "agree": pair((TEA, True))["n"],
            "kind": pair((TEA, True))["n"],
            "both": pair((TEA, True))["n"],
            "occurrence": pair((PAIN_SPAN, False))["n"],
            # Same kind, same range, same assertion: only the subject is disputed.
            "subject": pair((TEA, Claim("other")))["n"],
            "boundary": pair((PAIN_SPAN, False))["n"],
            "split": pair((Span("symptom", 8, 13), False), (Span("symptom", 14, 18), False))["n"],
            "mine": pair((TEA, True))["n"],
            "theirs": pair()["n"],  # Two isolated claims, so the two counters differ.
        }
        second = {
            "agree": pair((TEA, True))["n"],
            "kind": pair((Span("food", 0, 3), True))["n"],
            # A kind mismatch takes precedence, so one mention disputed on both the
            # kind and the claim is one conflict rather than two.
            "both": pair((Span("food", 0, 3), False))["n"],
            "occurrence": pair((PAIN_SPAN, True))["n"],
            "subject": pair((TEA, True))["n"],
            "boundary": pair((Span("symptom", 14, 18), False))["n"],
            "split": pair((Span("symptom", 8, 18), False))["n"],
            "mine": pair()["n"],
            "theirs": pair((TEA, True), (PAIN_SPAN, False))["n"],
        }
        counts = {
            "notes": 9,
            "agreed": 1,
            "kind_conflicts": 2,
            "occurrence_conflicts": 2,
            "boundary_conflicts": 5,
            "only_first": 1,
            "only_second": 2,
        }
        self.assertEqual(agreement(first, second), counts)
        # Reversal swaps those two counters and nothing else, so no swap of them passes.
        self.assertEqual(agreement(second, first), counts | {"only_first": 2, "only_second": 1})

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
