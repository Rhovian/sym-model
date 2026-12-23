import unittest
from collections.abc import Mapping

from sym_model.evaluation import PENDING, REASONS, Finding, evaluate
from sym_model.records import ABSENT, AFFIRMED, Claim, Note, Prediction, RecordError, Span

# Only offsets, kinds and the category reach the scorer. The texts are invented.
TEA, RICE, TOAST = Span("drink", 0, 3), Span("food", 4, 8), Span("food", 8, 13)
# "Tea, no chest pain." labels the drink present and the whole symptom absent.
PAIN, INSIDE, AROUND = Span("symptom", 8, 18), Span("symptom", 14, 18), Span("symptom", 5, 18)
# "I planned tea, skipped it, then had tea" repeats one word with two outcomes.
PLANNED, DRANK = Span("drink", 10, 13), Span("drink", 36, 39)
# One boundary pair under two kinds with opposite labels, plus a third kind drafted on it.
CONFLICT, OTHER_KIND = {TEA: True, Span("food", 0, 3): False}, Span("symptom", 0, 3)
# Claims with no occurrence. One the writer hedged, one whose subject the
# annotator could not establish, and one that was never the writer's.
HEDGED, UNKNOWN, NOT_MINE = Claim(assertion="uncertain"), Claim("unknown"), Claim("other")


def _text(value: float | int | str | None) -> str:
    """Render one metric for the case table. An undefined ratio is a dash."""
    return "-" if value is None else f"{value:g}" if isinstance(value, float) else str(value)


def notes(mentions: Mapping[Span, bool | Claim], category: str = "mixed") -> dict[str, Note]:
    """A bare flag is a v1 mention: absent records no reason for an absence."""
    claims = {
        s: m if isinstance(m, Claim) else AFFIRMED if m else ABSENT for s, m in mentions.items()
    }
    return {"a": Note(category, "invented note", claims)}


def drafts(*spans: Span, had: bool = True, score: float = 1) -> dict[str, list[Prediction]]:
    return {"a": [Prediction(span, had, score) for span in spans]}


RAMBLE = notes({TEA: True, RICE: False}, "ramble")
HIT = Prediction(TEA, True, 0.7)
REPEATED = {"a": [HIT, HIT, Prediction(RICE, False, 1), Prediction(RICE, True, 0.69)]}
OVERLAPS = notes({TEA: True, PAIN: False})
TWO_NOTES = {
    "a": Note("ramble", "first", {TEA: AFFIRMED}),
    "b": Note("single", "second", {TEA: AFFIRMED}),
}
KIND_AND_EXTRA = {
    "a": [Prediction(Span("food", 0, 3), True, 1), Prediction(RICE, True, 1)],
    "b": [Prediction(TEA, True, 1)],
}

# Cases assert the whole vector against the header, so a rename fails. Order is documented only.
COLUMNS = """notes wrong_notes wrong_note_rate exact_notes exact_note_rate found items recall
    ramble_found ramble_items ramble_recall missed_items wrong_items false_events wrong_kinds
    wrong_subjects unresolved_overlaps unresolved_unlabeled unresolved_mentions
    unresolved_annotations drafts_on_empty_notes suppressed_by_occurrence
    suppressed_expected_mentions unfiltered_found unfiltered_recall unfiltered_wrong_items
    unfiltered_wrong_notes dropped_predictions review_queue unresolved gate"""

CASES = (
    (
        "identical drafts count once and the flag filters first",
        RAMBLE,
        REPEATED,
        0.7,
        "1 0 0 1 1 1 1 1 1 1 1 0 0 0 0 0 0 0 0 0 0 1 0 1 1 1 1 0 0 0 undecided",
    ),
    (
        "equality at the threshold admits the negative draft",
        RAMBLE,
        REPEATED,
        0.69,
        "1 1 1 0 0 1 1 1 1 1 1 0 1 1 0 0 0 0 0 0 0 1 0 1 1 1 1 0 1 0 pending_ruling",
    ),
    (
        "a wrong kind and an unlabeled draft differ",
        TWO_NOTES,
        KIND_AND_EXTRA,
        0.0,
        "2 1 0.5 1 0.5 1 2 0.5 0 1 0 1 2 0 1 0 0 1 0 0 0 0 0 1 0.5 2 1 0 3 1 blocked",
    ),
    (
        "containment either way is unresolved",
        OVERLAPS,
        drafts(TEA, INSIDE, AROUND),
        0.0,
        "1 1 1 0 0 1 1 1 0 0 - 0 2 0 0 0 2 0 0 0 0 0 0 1 1 2 1 0 2 2 blocked",
    ),
    (
        "a repeated word scores by offsets, not text or kind",
        notes({PLANNED: False, DRANK: True}, "ramble"),
        drafts(PLANNED, DRANK, score=0.8),
        0.5,
        "1 1 1 0 0 1 1 1 1 1 1 0 1 1 0 0 0 0 0 0 0 0 0 1 1 1 1 0 1 0 pending_ruling",
    ),
    (
        "a labeled negative is a false event under any kind",
        notes({TEA: True, TOAST: False}),
        drafts(Span("symptom", 8, 13)),
        0.0,
        "1 1 1 0 0 0 1 0 0 0 - 1 1 1 0 0 0 0 0 0 0 0 0 0 0 1 1 0 2 0 pending_ruling",
    ),
    (
        "a note with no positives has no denominator and no slice",
        notes({TEA: False}, "empty"),
        drafts(TEA),
        1.0,
        "1 1 1 0 0 0 0 - 0 0 - 0 1 1 0 0 0 0 0 0 1 0 0 0 - 1 1 0 1 0 pending_ruling",
    ),
    (
        # Neither a recall target nor a negative: the claim itself is open.
        "an unsettled claim is reported rather than guessed",
        notes({TEA: HEDGED}, "single"),
        drafts(TEA),
        0.0,
        "1 0 0 0 0 0 0 - 0 0 - 0 0 0 0 0 0 0 1 1 0 0 0 0 - 0 0 0 2 2 blocked",
    ),
    (
        # Pending with nothing drafted is still pending, so it is not an exact note.
        "an open claim keeps a note out of the exact count without a draft",
        notes({TEA: HEDGED}, "single"),
        drafts(),
        0.0,
        "1 0 0 0 0 0 0 - 0 0 - 0 0 0 0 0 0 0 0 1 0 0 0 0 - 0 0 0 1 1 blocked",
    ),
    (
        # An open claim suppresses nothing else on its note, and an unknown subject
        # blocks on its own without any draft to prompt it.
        "a proven wrong draft still counts beside an unknown subject",
        notes({TEA: UNKNOWN, RICE: False}),
        drafts(RICE),
        0.0,
        "1 1 1 0 0 0 0 - 0 0 - 0 1 1 0 0 0 0 0 1 0 0 0 0 - 1 1 0 2 1 blocked",
    ),
    (
        # The writer never denied the soup, so this is not a false event.
        "a draft on another person's item is a wrong subject",
        notes({TEA: NOT_MINE, RICE: True}),
        drafts(TEA, RICE),
        0.0,
        "1 1 1 0 0 1 1 1 0 0 - 0 1 0 0 1 0 0 0 0 0 0 0 1 1 1 1 0 1 0 pending_ruling",
    ),
    (
        "a confident draft called absent on a real mention is queued once",
        notes({TEA: True}, "single"),
        drafts(TEA, had=False),
        0.5,
        "1 0 0 0 0 0 1 0 0 0 - 1 0 0 0 0 0 0 0 0 0 1 1 1 1 0 0 0 1 0 undecided",
    ),
)


class EvaluationTest(unittest.TestCase):
    def test_metrics(self) -> None:
        for name, gold, predictions, threshold, expected in CASES:
            with self.subTest(name):
                result = evaluate(gold, predictions, threshold).metrics
                actual = {key: _text(value) for key, value in result.items()}
                self.assertEqual(actual, dict(zip(COLUMNS.split(), expected.split(), strict=True)))

    def test_review_queue_and_dropped_outputs(self) -> None:
        # One entry per error, ordered by offsets inside the note.
        self.assertEqual(
            evaluate(OVERLAPS, drafts(INSIDE), 0).queue,
            (Finding("a", "missed_mentions", TEA), Finding("a", "unresolved_overlaps", INSIDE)),
        )
        # A discarded malformed output is unexplained, so the run cannot pass.
        self.assertEqual(evaluate(RAMBLE, REPEATED, 0.7, dropped=1).metrics["gate"], "blocked")
        # The range alone is the mention's identity, so a wrong kind at a pending
        # mention's own boundaries is pending too rather than a wrong kind.
        self.assertEqual(
            evaluate(notes({TEA: HEDGED}), drafts(OTHER_KIND), 0).queue,
            (
                Finding("a", "writer_uncertainty", TEA),
                Finding("a", "unresolved_mentions", OTHER_KIND),
            ),
        )
        # An unknown subject is queued under its own open question, with no draft.
        self.assertEqual(
            evaluate(notes({TEA: UNKNOWN}), drafts(), 0).queue,
            (Finding("a", "unknown_subject", TEA),),
        )

    def test_reason_counts_partition_the_wrong_items(self) -> None:
        # Defect: a pending count folded into the reasons, which would break the
        # protocol's promise that every wrong item falls in exactly one reason.
        for name, gold, predictions, threshold, _ in CASES:
            with self.subTest(name):
                metrics = evaluate(gold, predictions, threshold).metrics
                partition = [_text(metrics[reason]) for reason in REASONS]
                self.assertEqual(sum(map(int, partition)), metrics["wrong_items"])
                self.assertFalse(set(REASONS) & set(PENDING))

    def test_invalid_threshold(self) -> None:
        for threshold in (-0.1, 1.01, float("nan")):
            with self.assertRaises(RecordError):
                evaluate(notes({}), drafts(), threshold)
