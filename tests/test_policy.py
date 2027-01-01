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
    # 2.0.0 leaves the referring head unlabeled, so the clause keeps one mention.
    "dose-time": (("medication", "paracetamol", AFFIRMED),),
    "other-speaker": (("drink", "water", AFFIRMED),),
    "planted": (("drink", "ginger tea", AFFIRMED),),
    "uncertain": (("symptom", "headache", AFFIRMED), ("drink", "coffee", ABSENT)),
    "severity": tuple(("symptom", word, AFFIRMED) for word in ("headache", "chest pain", "nausea")),
    "supplement": (("medication", "multivitamin", AFFIRMED), ("food", "breakfast", AFFIRMED)),
    "types": tuple(("medication", word, AFFIRMED) for word in ("vitamin D", "iron", "magnesium")),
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
    # Every contrast the 2026-12-29 decisions name, as the guide documents them.
    "felt": (("symptom", "shaky", AFFIRMED),),
    "low-mood": (("symptom", "Low mood", AFFIRMED),),
    "future-worry": (("symptom", "shaky", Claim(assertion="planned")),),
    "unclear-symptom": (("symptom", "Shaky", Claim(assertion="uncertain")),),
    "commentary": (),
    "forgotten": (
        ("food", "pear", Claim(assertion="uncertain")),
        ("drink", "milk", Claim(assertion="uncertain")),
        ("medication", "cetirizine", Claim(assertion="uncertain")),
    ),
    "bare-meal": (("food", "supper", AFFIRMED),),
    "named-meal": (("food", "beans", AFFIRMED),),
    "skipped-meal": (("food", "supper", Claim(assertion="skipped")),),
    "generic-dose": (("medication", "loratadine", AFFIRMED),),
    "mixed-claims": (("food", "soup", Claim(assertion="uncertain")), ("drink", "tea", AFFIRMED)),
    "scenery": (("drink", "tea", Claim("nobody")), ("drink", "ginger tea", AFFIRMED)),
}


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
                    # A claim the 17 labels cannot carry costs its own mention,
                    # not the note, so every fixture round-trips whatever its
                    # claims are. Only a pending one refuses, pinned below.
                    labels = tagger_labels(note)
                    self.assertEqual(len(labels), len(note.text))
                    self.assertEqual(decode_tagger(labels), note.mentions)
                    targets = {
                        k: [s.range for s, c in spans if s.kind == k and c == AFFIRMED]
                        for k in ORDERED_KINDS
                    }
                    lost = tuple(s.range for s, c in spans if c != AFFIRMED)
                    self.assertEqual(span_targets(note), SpanFamily(targets, lost))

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
        # The 17 labels have no cell for an unavailable occurrence, so a hedge
        # and an item that was not the writer's are reported lost, flattened to
        # neither `absent` nor a refusal: the positions keep the outside label.
        # `mixed-claims` is the issue's own requirement, a hedge beside a
        # definite item.
        mixed = self.claims["mixed-claims"]
        # The definite neighbour surviving is the defect issue 46 names: under
        # 1.1.0 the tagger rejected each of these notes outright. The round trip
        # itself is asserted for every fixture row above and is not repeated.
        for note, lost, kept in (
            (hedged, (10, 14), None),
            (others, (8, 12), 20),
            (mixed, (24, 28), 45),
        ):
            with self.subTest(lost=lost):
                self.assertEqual(unexpressible(note, "tagger"), (lost,))
                labels = tagger_labels(note)
                self.assertEqual(set(labels[lost[0] : lost[1]]), {"O"})
                if kept is not None:
                    self.assertEqual(labels[kept], "B-drink-present")
        # An absence still projects; only its reason collapses, and the gold keeps it.
        self.assertEqual(tagger_labels(repeat)[8], "B-drink-absent")
        self.assertEqual(repeat.events[Span("drink", 8, 11)].assertion, "planned")
        with self.assertRaises(RecordError):
            unexpressible(repeat, "both")

    def test_a_pending_claim_is_the_one_that_refuses_a_whole_note(self) -> None:
        # No approved policy says what either family should learn at an unknown
        # subject, so labeling it outside would take that decision here. Defect
        # this kills: extending the hedge rule to a claim nothing has settled.
        mixed = self.claims["mixed-claims"]
        pending = dict(mixed.events)
        pending[Span("food", 24, 28)] = Claim("unknown")
        note = Note("mixed", mixed.text, pending)
        self.assertEqual(span_targets(note).lost, ((24, 28),))
        with self.assertRaises(RecordError):
            tagger_labels(note)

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

    def test_prepared_batch_is_blank_and_the_retained_pass_cannot_be_counted(self) -> None:
        batch = read_notes((ROOT / "examples/calibration/batch.jsonl").read_bytes())
        mine = read_notes((ROOT / "examples/calibration/labels-15.jsonl").read_bytes())
        # Every row of the template is unlabeled, which in *that* fixture means
        # not yet labeled rather than no mention found.
        for key, note in batch.items():
            with self.subTest(note=key):
                self.assertEqual(note.events, {})
        self.assertTrue(any(note.mentions for note in mine.values()))
        # The historical pass covers only the original 13 notes.
        self.assertLess(mine.keys(), batch.keys())
        for key, note in mine.items():
            with self.subTest(retained=key):
                self.assertEqual(note.text, batch[key].text)
