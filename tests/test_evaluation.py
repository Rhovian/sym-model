import unittest

from sym_model.evaluation import evaluate
from sym_model.records import Note, Prediction, RecordError, Span

TEA = Span("drink", 0, 3)
RICE = Span("food", 4, 8)


class EvaluationTest(unittest.TestCase):
    def test_filter_before_scoring_and_count_once(self) -> None:
        notes = {"a": Note("ramble", "Tea rice", {TEA: True, RICE: False})}
        hit = Prediction(TEA, True, 0.7)
        preds = {"a": [hit, hit, Prediction(RICE, False, 1), Prediction(RICE, True, 0.69)]}
        result = evaluate(notes, preds, 0.7)
        self.assertEqual(result["wrong_items"], 0)
        self.assertEqual(result["found"], 1)
        self.assertEqual(result["ramble_recall"], 1)
        self.assertEqual(evaluate(notes, preds, 0.69)["drafts_on_negative_mentions"], 1)

    def test_wrong_kind_and_unmatched_span_count_per_note(self) -> None:
        notes = {
            "a": Note("ramble", "Tea rice", {TEA: True}),
            "b": Note("single", "Tea", {TEA: True}),
        }
        preds = {
            "a": [Prediction(Span("food", 0, 3), True, 1), Prediction(RICE, True, 1)],
            "b": [Prediction(TEA, True, 1)],
        }
        result = evaluate(notes, preds, 0)
        self.assertEqual(result["wrong_items"], 2)
        self.assertEqual(result["wrong_note_rate"], 0.5)
        self.assertEqual(result["recall"], 0.5)
        self.assertEqual(result["ramble_recall"], 0)

    def test_empty_denominators(self) -> None:
        notes = {"a": Note("empty", "Tea", {TEA: False})}
        result = evaluate(notes, {"a": [Prediction(TEA, True, 1)]}, 1)
        self.assertEqual(result["drafts_on_empty_notes"], 1)
        self.assertIsNone(result["recall"])
        self.assertIsNone(result["ramble_recall"])

    def test_invalid_threshold(self) -> None:
        for threshold in (-0.1, 1.01, float("nan")):
            with self.assertRaises(RecordError):
                evaluate({"a": Note("empty", "Tea", {})}, {"a": []}, threshold)
