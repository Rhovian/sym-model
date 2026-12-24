import unittest
from collections.abc import Mapping

from sym_model.evaluation import PENDING, REASONS, Finding, evaluate
from sym_model.records import ABSENT, AFFIRMED, Claim, Note, Prediction, RecordError, Span
from sym_model.windows import merge

type Predictions = dict[str, list[Prediction]]

# Only offsets, kinds and the category reach the scorer. The texts are invented.
TEA, RICE, TOAST = Span("drink", 0, 3), Span("food", 4, 8), Span("food", 8, 13)
# "Tea, no chest pain." labels the drink present and the whole symptom absent.
PAIN, INSIDE, AROUND = Span("symptom", 8, 18), Span("symptom", 14, 18), Span("symptom", 5, 18)
# "I planned tea, skipped it, then had tea" repeats one word with two outcomes.
PLANNED, DRANK = Span("drink", 10, 13), Span("drink", 36, 39)
OTHER_KIND = Span("symptom", 0, 3)  # a third kind drafted at a labeled mention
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


def drafts(*spans: Span, had: bool = True, score: float = 1) -> Predictions:
    return {"a": [Prediction(span, had, score) for span in spans]}


def hits(*scored: Prediction) -> Predictions:
    """One note's predictions where `drafts` would flatten the scores or claims."""
    return {"a": list(scored)}


def supplied(pass_: Predictions, merged: bool, step: int) -> Predictions:
    """The same pass as the scorer sees it: either prediction path, either order."""
    return {note: merge(p[::step]) if merged else p[::step] for note, p in pass_.items()}


PRESENT = notes({TEA: True}, "single")
#: The vector a withheld mention on a present item produces, whatever the split.
WITHHELD = "1 0 0 0 0 0 1 0 0 0 - 1 0 0 0 0 0 0 0 0 1 0 0 0 1 1 0 0 0 1 1 blocked"
#: What that same note scores once only one of the two claims is confident.
DRAFTED = "1 0 0 1 1 1 1 1 0 0 - 0 0 0 0 0 0 0 0 0 0 0 0 0 1 1 0 0 0 0 0 undecided"
RAMBLE = notes({TEA: True, RICE: False}, "ramble")
HIT = Prediction(TEA, True, 0.7)
REPEATED = hits(HIT, HIT, Prediction(RICE, False, 1), Prediction(RICE, True, 0.69))
SPLIT = hits(Prediction(TEA, True, 0.75), Prediction(TEA, False, 0.99))
NARROW = hits(Prediction(TEA, True, 0.75), Prediction(TEA, False, 0.70))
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
    unresolved_annotations contradicted_mentions drafts_on_empty_notes suppressed_by_occurrence
    suppressed_expected_mentions unfiltered_found unfiltered_recall unfiltered_wrong_items
    unfiltered_wrong_notes dropped_predictions review_queue unresolved gate"""

CASES = (
    (
        "identical drafts count once and the flag filters first",
        RAMBLE,
        REPEATED,
        0.7,
        "1 0 0 1 1 1 1 1 1 1 1 0 0 0 0 0 0 0 0 0 0 0 1 0 1 1 1 1 0 0 0 undecided",
    ),
    (
        # Equality admits the 0.69 positive beside the absent claim at 1.0, and
        # the two then contradict each other at one mention. The negative draft
        # is no longer admitted on its own: nothing is drafted or suppressed.
        "equality at the threshold turns the negative draft into a conflict",
        RAMBLE,
        REPEATED,
        0.69,
        "1 0 0 0 0 1 1 1 1 1 1 0 0 0 0 0 0 0 0 0 1 0 0 0 1 1 1 1 0 1 1 blocked",
    ),
    (
        "a wrong kind and an unlabeled draft differ",
        TWO_NOTES,
        KIND_AND_EXTRA,
        0.0,
        "2 1 0.5 1 0.5 1 2 0.5 0 1 0 1 2 0 1 0 0 1 0 0 0 0 0 0 1 0.5 2 1 0 3 1 blocked",
    ),
    (
        "containment either way is unresolved",
        OVERLAPS,
        drafts(TEA, INSIDE, AROUND),
        0.0,
        "1 1 1 0 0 1 1 1 0 0 - 0 2 0 0 0 2 0 0 0 0 0 0 0 1 1 2 1 0 2 2 blocked",
    ),
    (
        "a repeated word scores by offsets, not text or kind",
        notes({PLANNED: False, DRANK: True}, "ramble"),
        drafts(PLANNED, DRANK, score=0.8),
        0.5,
        "1 1 1 0 0 1 1 1 1 1 1 0 1 1 0 0 0 0 0 0 0 0 0 0 1 1 1 1 0 1 0 pending_ruling",
    ),
    (
        "a labeled negative is a false event under any kind",
        notes({TEA: True, TOAST: False}),
        drafts(Span("symptom", 8, 13)),
        0.0,
        "1 1 1 0 0 0 1 0 0 0 - 1 1 1 0 0 0 0 0 0 0 0 0 0 0 0 1 1 0 2 0 pending_ruling",
    ),
    (
        "a note with no positives has no denominator and no slice",
        notes({TEA: False}, "empty"),
        drafts(TEA),
        1.0,
        "1 1 1 0 0 0 0 - 0 0 - 0 1 1 0 0 0 0 0 0 0 1 0 0 0 - 1 1 0 1 0 pending_ruling",
    ),
    (
        # Neither a recall target nor a negative: the claim itself is open.
        "an unsettled claim is reported rather than guessed",
        notes({TEA: HEDGED}, "single"),
        drafts(TEA),
        0.0,
        "1 0 0 0 0 0 0 - 0 0 - 0 0 0 0 0 0 0 1 1 0 0 0 0 0 - 0 0 0 2 2 blocked",
    ),
    (
        # Pending with nothing drafted is still pending, so it is not an exact note.
        "an open claim keeps a note out of the exact count without a draft",
        notes({TEA: HEDGED}, "single"),
        drafts(),
        0.0,
        "1 0 0 0 0 0 0 - 0 0 - 0 0 0 0 0 0 0 0 1 0 0 0 0 0 - 0 0 0 1 1 blocked",
    ),
    (
        # An open claim suppresses nothing else on its note, and an unknown subject
        # blocks on its own without any draft to prompt it.
        "a proven wrong draft still counts beside an unknown subject",
        notes({TEA: UNKNOWN, RICE: False}),
        drafts(RICE),
        0.0,
        "1 1 1 0 0 0 0 - 0 0 - 0 1 1 0 0 0 0 0 1 0 0 0 0 0 - 1 1 0 2 1 blocked",
    ),
    (
        # The writer never denied the soup, so this is not a false event.
        "a draft on another person's item is a wrong subject",
        notes({TEA: NOT_MINE, RICE: True}),
        drafts(TEA, RICE),
        0.0,
        "1 1 1 0 0 1 1 1 0 0 - 0 1 0 0 1 0 0 0 0 0 0 0 0 1 1 1 1 0 1 0 pending_ruling",
    ),
    (
        "a confident draft called absent on a real mention is queued once",
        notes({TEA: True}, "single"),
        drafts(TEA, had=False),
        0.5,
        "1 0 0 0 0 0 1 0 0 0 - 1 0 0 0 0 0 0 0 0 0 0 1 1 1 1 0 0 0 1 0 undecided",
    ),
    # --- #31. One mention, two confident claims. ---
    (
        # The issue's own case. Direct scoring used to queue a suppressed
        # expected mention while merging first left the queue empty.
        "a present drink claimed both present and absent is withheld",
        PRESENT,
        SPLIT,
        0.70,
        WITHHELD,
    ),
    (
        # Equal scores cannot rank the claims, and nor can unequal ones.
        "a tie resolves exactly as an unequal split does",
        PRESENT,
        hits(Prediction(TEA, True, 0.8), Prediction(TEA, False, 0.8)),
        0.70,
        WITHHELD,
    ),
    (
        # Abstaining removes the false event the positive claim alone drafted.
        "an explicitly absent drink is withheld rather than drafted",
        notes({TEA: False}, "empty"),
        SPLIT,
        0.70,
        "1 0 0 0 0 0 0 - 0 0 - 0 0 0 0 0 0 0 0 0 1 0 0 0 0 - 1 1 0 1 1 blocked",
    ),
    (
        # `>` in place of `>=` would admit one claim and draft it.
        "threshold equality admits the absent claim and the conflict with it",
        PRESENT,
        NARROW,
        0.70,
        WITHHELD,
    ),
    (
        # The same evidence one step up: a conflict needs both claims confident.
        "raising the threshold past one claim leaves an ordinary draft",
        PRESENT,
        NARROW,
        0.71,
        DRAFTED,
    ),
    (
        # Withholding these would abstain on every mention two windows saw.
        "exact duplicates are one claim rather than a conflict",
        PRESENT,
        hits(Prediction(TEA, True, 0.75), Prediction(TEA, True, 0.99)),
        0.70,
        DRAFTED,
    ),
    (
        # Identity keyed on `(kind, start, end)` would score a wrong kind here.
        "a kind disagreement at one range is withheld, not scored as a wrong kind",
        PRESENT,
        hits(Prediction(TEA, True, 0.75), Prediction(Span("food", 0, 3), True, 0.99)),
        0.70,
        "1 0 0 0 0 0 1 0 0 0 - 1 0 0 0 0 0 0 0 0 1 0 0 0 1 1 1 1 0 1 1 blocked",
    ),
    (
        # Identical offsets, not identical text: the drink the writer had is
        # still drafted from the same pass that contradicted the planned one.
        "a repeated word conflicts at one offset and drafts at the other",
        notes({PLANNED: False, DRANK: True}, "ramble"),
        hits(
            Prediction(PLANNED, True, 0.75),
            Prediction(PLANNED, False, 0.99),
            Prediction(DRANK, True, 0.75),
        ),
        0.70,
        "1 0 0 0 0 1 1 1 1 1 1 0 0 0 0 0 0 0 0 0 1 0 0 0 1 1 1 1 0 1 1 blocked",
    ),
)


class EvaluationTest(unittest.TestCase):
    def test_metrics(self) -> None:
        # Every case through both prediction paths and both input orders: #31
        # requires one answer from the same evidence, queue included.
        self.assertFalse(set(REASONS) & set(PENDING))
        for name, gold, predictions, threshold, expected in CASES:
            vector = dict(zip(COLUMNS.split(), expected.split(), strict=True))
            runs = {
                (path, order): evaluate(gold, supplied(predictions, merged, step), threshold)
                for path, merged in (("direct", False), ("merged", True))
                for order, step in (("given", 1), ("reversed", -1))
            }
            for (path, order), scores in runs.items():
                with self.subTest(name, path=path, order=order):
                    actual = {key: _text(value) for key, value in scores.metrics.items()}
                    self.assertEqual(actual, vector)
            with self.subTest(name):
                self.assertEqual(len({scores.queue for scores in runs.values()}), 1)
                plain = runs["direct", "given"].metrics
                partition = sum(int(_text(plain[reason])) for reason in REASONS)
                self.assertEqual(partition, plain["wrong_items"])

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
        # Queued once under the lowest kind, not per competing kind nor as an omission.
        clash = hits(Prediction(Span("food", 0, 3), True, 1), Prediction(TEA, False, 1))
        self.assertEqual(
            evaluate(PRESENT, clash, 0).queue, (Finding("a", "contradicted_mentions", TEA),)
        )

    def test_invalid_threshold(self) -> None:
        for threshold in (-0.1, 1.01, float("nan")):
            with self.assertRaises(RecordError):
                evaluate(notes({}), drafts(), threshold)
