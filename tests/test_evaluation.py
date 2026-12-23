import unittest

from sym_model.evaluation import METRIC_FIELDS, Finding, evaluate
from sym_model.records import Note, Prediction, RecordError, Span

# Only offsets, kinds and the category reach the scorer. The texts are invented.
TEA, RICE, TOAST = Span("drink", 0, 3), Span("food", 4, 8), Span("food", 8, 13)
# "Tea, no chest pain." labels the drink present and the whole symptom absent.
PAIN, INSIDE, AROUND = Span("symptom", 8, 18), Span("symptom", 14, 18), Span("symptom", 5, 18)
# "I planned tea, skipped it, then had tea" repeats one word with two outcomes.
PLANNED, DRANK = Span("drink", 10, 13), Span("drink", 36, 39)
# One boundary pair under two kinds with opposite labels, plus a third kind drafted on it.
CONFLICT, OTHER_KIND = {TEA: True, Span("food", 0, 3): False}, Span("symptom", 0, 3)


def _text(value: float | int | str | None) -> str:
    """Render one metric for the case table. An undefined ratio is a dash."""
    return "-" if value is None else f"{value:g}" if isinstance(value, float) else str(value)


def notes(mentions: dict[Span, bool], category: str = "mixed") -> dict[str, Note]:
    return {"a": Note(category, "invented note", mentions)}


def drafts(*spans: Span, had: bool = True, score: float = 1) -> dict[str, list[Prediction]]:
    return {"a": [Prediction(span, had, score) for span in spans]}


RAMBLE = notes({TEA: True, RICE: False}, "ramble")
HIT = Prediction(TEA, True, 0.7)
REPEATED = {"a": [HIT, HIT, Prediction(RICE, False, 1), Prediction(RICE, True, 0.69)]}
OVERLAPS = notes({TEA: True, PAIN: False})
TWO_NOTES = {"a": Note("ramble", "first", {TEA: True}), "b": Note("single", "second", {TEA: True})}
KIND_AND_EXTRA = {
    "a": [Prediction(Span("food", 0, 3), True, 1), Prediction(RICE, True, 1)],
    "b": [Prediction(TEA, True, 1)],
}

# Cases assert the whole vector against the header, so a rename fails. Order is documented only.
COLUMNS = """notes wrong_notes wrong_note_rate exact_notes exact_note_rate found items recall
    ramble_found ramble_items ramble_recall missed_items wrong_items false_events wrong_kinds
    unresolved_overlaps unresolved_unlabeled drafts_on_empty_notes suppressed_by_occurrence
    suppressed_expected_mentions unfiltered_found unfiltered_recall unfiltered_wrong_items
    unfiltered_wrong_notes dropped_predictions review_queue unresolved gate"""

CASES = (
    (
        "identical drafts count once and the flag filters first",
        RAMBLE,
        REPEATED,
        0.7,
        "1 0 0 1 1 1 1 1 1 1 1 0 0 0 0 0 0 0 1 0 1 1 1 1 0 0 0 undecided",
    ),
    (
        "equality at the threshold admits the negative draft",
        RAMBLE,
        REPEATED,
        0.69,
        "1 1 1 0 0 1 1 1 1 1 1 0 1 1 0 0 0 0 1 0 1 1 1 1 0 1 0 pending_ruling",
    ),
    (
        "a wrong kind and an unlabeled draft differ",
        TWO_NOTES,
        KIND_AND_EXTRA,
        0.0,
        "2 1 0.5 1 0.5 1 2 0.5 0 1 0 1 2 0 1 0 1 0 0 0 1 0.5 2 1 0 3 1 blocked",
    ),
    (
        "containment either way is unresolved",
        OVERLAPS,
        drafts(TEA, INSIDE, AROUND),
        0.0,
        "1 1 1 0 0 1 1 1 0 0 - 0 2 0 0 2 0 0 0 0 1 1 2 1 0 2 2 blocked",
    ),
    (
        "a repeated word scores by offsets, not text or kind",
        notes({PLANNED: False, DRANK: True}, "ramble"),
        drafts(PLANNED, DRANK, score=0.8),
        0.5,
        "1 1 1 0 0 1 1 1 1 1 1 0 1 1 0 0 0 0 0 0 1 1 1 1 0 1 0 pending_ruling",
    ),
    (
        "a labeled negative is a false event under any kind",
        notes({TEA: True, TOAST: False}),
        drafts(Span("symptom", 8, 13)),
        0.0,
        "1 1 1 0 0 0 1 0 0 0 - 1 1 1 0 0 0 0 0 0 0 0 1 1 0 2 0 pending_ruling",
    ),
    (
        "labels disagreeing at one boundary pair stay unresolved",
        notes(CONFLICT),
        drafts(OTHER_KIND),
        0.0,
        "1 1 1 0 0 0 1 0 0 0 - 1 1 0 0 1 0 0 0 0 0 0 1 1 0 2 1 blocked",
    ),
    (
        "the opposite label order scores the same",
        notes(dict(reversed(list(CONFLICT.items())))),
        drafts(OTHER_KIND),
        0.0,
        "1 1 1 0 0 0 1 0 0 0 - 1 1 0 0 1 0 0 0 0 0 0 1 1 0 2 1 blocked",
    ),
    (
        "a note with no positives has no denominator and no slice",
        notes({TEA: False}, "empty"),
        drafts(TEA),
        1.0,
        "1 1 1 0 0 0 0 - 0 0 - 0 1 1 0 0 0 1 0 0 0 - 1 1 0 1 0 pending_ruling",
    ),
    (
        "a confident draft called absent on a real mention is queued once",
        notes({TEA: True}, "single"),
        drafts(TEA, had=False),
        0.5,
        "1 0 0 0 0 0 1 0 0 0 - 1 0 0 0 0 0 0 1 1 1 1 0 0 0 1 0 undecided",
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

    def test_invalid_threshold(self) -> None:
        for threshold in (-0.1, 1.01, float("nan")):
            with self.assertRaises(RecordError):
                evaluate(notes({}), drafts(), threshold)


class MetricFieldsTest(unittest.TestCase):
    def test_declared_fields_match_the_report(self) -> None:
        # The lineage comparison names only declared fields, so a metric added
        # here without a name there would be reported as its parent instead.
        scores = evaluate(notes({TEA: True}), drafts(TEA), 0.5)
        self.assertEqual(tuple(scores.metrics), METRIC_FIELDS)
