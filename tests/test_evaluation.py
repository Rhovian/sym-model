import unittest
from collections.abc import Mapping
from pathlib import Path

from sym_model.evaluation import (
    FLOW,
    OBSERVED,
    PENDING,
    PIPELINE,
    REASONS,
    Finding,
    Scores,
    evaluate,
)
from sym_model.records import (
    ABSENT,
    AFFIRMED,
    Claim,
    Note,
    Prediction,
    RecordError,
    Span,
    merge,
    read_notes,
    read_predictions,
)

ROOT = Path(__file__).resolve().parents[1]

type Predictions = dict[str, list[Prediction]]

# Only offsets, kinds and the category reach the scorer. The texts are invented.
TEA, RICE, TOAST = Span("drink", 0, 3), Span("food", 4, 8), Span("food", 8, 13)
# "Tea, no chest pain." labels the drink present and the whole symptom absent.
PAIN, INSIDE, AROUND = Span("symptom", 8, 18), Span("symptom", 14, 18), Span("symptom", 5, 18)
# "I planned tea, skipped it, then had tea" repeats one word with two outcomes.
PLANNED, DRANK = Span("drink", 10, 13), Span("drink", 36, 39)
OTHER_KIND = Span("symptom", 0, 3)  # a third kind drafted at a labeled mention
# Claims with no occurrence. One the writer hedged, one whose subject the
# annotator could not establish, and one that was never the writer's. A
# passage reporting nobody's consumption reaches the scorer from the fixture.
HEDGED, UNKNOWN = Claim(assertion="uncertain"), Claim("unknown")
NOT_MINE = Claim("other")


#: One stage's published counts, any of which may be null where unavailable.
type Flow = tuple[int | None, ...]


def rows(scores: Scores) -> list[dict[str, object]]:
    stages = scores.accounting["stages"]
    assert isinstance(stages, list)
    return [row for row in stages if isinstance(row, dict)]


def _count(value: object) -> int | None:
    """One published count: a whole number, or null where the stage has none.

    Anything else is a defect in the report, so it is named here rather than
    coerced or skipped, which would let a stage publish `"1"` unnoticed.
    """
    assert value is None or (isinstance(value, int) and not isinstance(value, bool)), value
    return value


def flow(scores: Scores) -> dict[str, Flow]:
    """Each stage's counts in the published order, keyed by stage name."""
    return {str(row["stage"]): tuple(_count(row[name]) for name in FLOW) for row in rows(scores)}


def _text(value: float | int | str | None) -> str:
    """Render one metric for the case table. An undefined ratio is a dash."""
    return "-" if value is None else f"{value:g}" if isinstance(value, float) else str(value)


def notes(mentions: Mapping[Span, bool | Claim], category: str = "mixed") -> dict[str, Note]:
    """A bare flag is a v1 mention: absent records no reason for an absence."""
    claims = {
        s: m if isinstance(m, Claim) else AFFIRMED if m else ABSENT for s, m in mentions.items()
    }
    return {"a": Note(category, "invented note", claims)}


def decisions() -> tuple[dict[str, Note], Predictions]:
    """Load the decisions fixture, rejecting dropped predictions."""
    notes = read_notes((ROOT / "examples/decisions.jsonl").read_bytes())
    predictions, dropped = read_predictions(
        (ROOT / "examples/decisions-predictions.jsonl").read_bytes(), notes
    )
    assert dropped == 0, f"the fixture holds {dropped} malformed predicted spans"
    return notes, predictions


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
#: The invented fixture carrying the policy contrasts, read once.
DECISIONS = decisions()
WITHHELD = "1 0 0 0 - 0 0 0 1 0 0 0 - 1 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 1 1 blocked"
#: What that same note scores once only one of the two claims is confident.
DRAFTED = "1 1 0 0 0 1 1 1 1 1 0 0 - 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 undecided"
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
COLUMNS = """notes notes_with_drafts wrong_notes wrong_note_rate wrong_note_rate_with_drafts
    exact_notes exact_note_rate found items recall ramble_found ramble_items ramble_recall
    missed_items wrong_items false_events wrong_kinds wrong_subjects uncertain_items
    reviewed_mistakes unresolved_overlaps unresolved_unlabeled confirmed_false_events
    unresolved_mentions
    unresolved_annotations contradicted_mentions drafts_on_empty_notes suppressed_by_occurrence
    suppressed_expected_mentions dropped_predictions review_queue unresolved gate"""

CASES = (
    (
        "identical drafts count once and the flag filters first",
        RAMBLE,
        REPEATED,
        0.7,
        "1 1 0 0 0 1 1 1 1 1 1 1 1 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 undecided",
    ),
    (
        # Equality admits the 0.69 positive beside the absent claim at 1.0, and
        # the two then contradict each other at one mention. The negative draft
        # is no longer admitted on its own: nothing is drafted or suppressed.
        "equality at the threshold turns the negative draft into a conflict",
        RAMBLE,
        REPEATED,
        0.69,
        "1 1 0 0 0 0 0 1 1 1 1 1 1 0 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 1 1 blocked",
    ),
    (
        "a wrong kind and an unlabeled draft differ",
        TWO_NOTES,
        KIND_AND_EXTRA,
        0.0,
        "2 2 1 0.5 0.5 1 0.5 1 2 0.5 0 1 0 1 2 0 1 0 0 0 0 1 0 0 0 0 0 0 0 0 3 1 blocked",
    ),
    (
        "containment either way is unresolved",
        OVERLAPS,
        drafts(TEA, INSIDE, AROUND),
        0.0,
        "1 1 1 1 1 0 0 1 1 1 0 0 - 0 2 0 0 0 0 0 2 0 0 0 0 0 0 0 0 0 2 2 blocked",
    ),
    (
        "a repeated word scores by offsets, not text or kind",
        notes({PLANNED: False, DRANK: True}, "ramble"),
        drafts(PLANNED, DRANK, score=0.8),
        0.5,
        "1 1 1 1 1 0 0 1 1 1 1 1 1 0 1 1 0 0 0 0 0 0 1 0 0 0 0 0 0 0 1 0 pending_ruling",
    ),
    (
        "a labeled negative is a false event under any kind",
        notes({TEA: True, TOAST: False}),
        drafts(Span("symptom", 8, 13)),
        0.0,
        "1 1 1 1 1 0 0 0 1 0 0 0 - 1 1 1 0 0 0 0 0 0 1 0 0 0 0 0 0 0 2 0 pending_ruling",
    ),
    (
        "a note with no positives has no denominator and no slice",
        notes({TEA: False}, "empty"),
        drafts(TEA),
        1.0,
        "1 1 1 1 1 0 0 0 0 - 0 0 - 0 1 1 0 0 0 0 0 0 1 0 0 0 1 0 0 0 1 0 pending_ruling",
    ),
    (
        # The second December 29 contrast. Not a recall target and not a
        # negative, but decided: a suggestion on it is a wrong item and a wrong
        # note, and `confirmed_false_events` stays zero because the note
        # establishes no false event. Under 1.1.0 this was pending and blocked.
        "a draft on a hedged item is a wrong item and no confirmed false event",
        notes({TEA: HEDGED}, "single"),
        drafts(TEA),
        0.0,
        "1 1 1 1 1 0 0 0 0 - 0 0 - 0 1 0 0 0 1 0 0 0 0 0 0 0 1 0 0 0 1 0 undecided",
    ),
    (
        # The one claim still pending, drafted **at its own boundaries**: not a
        # wrong item, not a confirmed wrong subject, not an exact note. Defect
        # this kills: extending the hedge rule to an unknown subject.
        "a draft on a pending mention is unresolved rather than wrong",
        notes({TEA: UNKNOWN}, "single"),
        drafts(TEA),
        0.0,
        "1 1 0 0 0 0 0 0 0 - 0 0 - 0 0 0 0 0 0 0 0 0 0 1 1 0 0 0 0 0 2 2 blocked",
    ),
    (
        # Abstaining on a hedge is now the correct output, so the note is an
        # exact match rather than a blocked one, and with no draft anywhere the
        # conditional wrong-note rate is undefined rather than zero.
        "abstaining on a hedged item is an exact note and an undefined rate",
        notes({TEA: HEDGED}, "single"),
        drafts(),
        0.0,
        "1 0 0 0 - 1 1 0 0 - 0 0 - 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 undecided",
    ),
    (
        # An open claim suppresses nothing else on its note, and an unknown subject
        # blocks on its own without any draft to prompt it.
        "a proven wrong draft still counts beside an unknown subject",
        notes({TEA: UNKNOWN, RICE: False}),
        drafts(RICE),
        0.0,
        "1 1 1 1 1 0 0 0 0 - 0 0 - 0 1 1 0 0 0 0 0 0 1 0 1 0 0 0 0 0 2 1 blocked",
    ),
    (
        # The issue's requirement on the scoring side: the hedge costs the soup
        # and nothing else. Recall keeps its denominator and finds the drink.
        "a hedge beside a definite item costs only the hedge",
        notes({TEA: True, RICE: HEDGED}),
        drafts(TEA, RICE),
        0.0,
        "1 1 1 1 1 0 0 1 1 1 0 0 - 0 1 0 0 0 1 0 0 0 0 0 0 0 0 0 0 0 1 0 undecided",
    ),
    (
        "the policy contrasts score as the guide says they do",
        DECISIONS[0],
        DECISIONS[1],
        0.70,
        (
            "13 12 8 0.615385 0.666667 5 0.384615 10 10 1 1 1 1 0 10 2 0 2 3 0 1 2 4 0 0 0 5"
            " 0 0 0 10 3 blocked"
        ),
    ),
    (
        # The writer never denied the soup, so this is not a false event.
        "a draft on another person's item is a wrong subject",
        notes({TEA: NOT_MINE, RICE: True}),
        drafts(TEA, RICE),
        0.0,
        "1 1 1 1 1 0 0 1 1 1 0 0 - 0 1 0 0 1 0 0 0 0 1 0 0 0 0 0 0 0 1 0 pending_ruling",
    ),
    (
        "a confident draft called absent on a real mention is queued once",
        notes({TEA: True}, "single"),
        drafts(TEA, had=False),
        0.5,
        "1 0 0 0 - 0 0 0 1 0 0 0 - 1 0 0 0 0 0 0 0 0 0 0 0 0 0 1 1 0 1 0 undecided",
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
        "1 0 0 0 - 0 0 0 0 - 0 0 - 0 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 1 1 blocked",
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
        "1 0 0 0 - 0 0 0 1 0 0 0 - 1 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 1 1 blocked",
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
        "1 1 0 0 0 0 0 1 1 1 1 1 1 0 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 1 1 blocked",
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
        # The range alone is the mention's identity, so a draft at a hedged
        # mention's own boundaries is a hedged item whatever kind it carries,
        # rather than a wrong kind, and it is queued once under that one reason.
        self.assertEqual(
            evaluate(notes({TEA: HEDGED}), drafts(OTHER_KIND), 0).queue,
            (Finding("a", "uncertain_items", OTHER_KIND),),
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

    def test_stages_account_for_what_each_one_prevented_and_cost(self) -> None:
        # Defects this catches: counting an accurate absence as a wrong item the
        # filters removed, which is the misreading `unfiltered_*` encouraged;
        # charging a discarded duplicate as a lost item; and one step both
        # preventing an error and costing a real item without saying so. The
        # conflict, validation and filter steps are pinned in the CLI probe.
        # Also pinned here, each a counting rule nothing else covers: the better
        # of two scores for one claim, a removal on an unsettled mention
        # preventing nothing, and grading that reads the kind and the open claim
        # rather than the occurrence alone.
        both = notes({TEA: True, TOAST: False})
        absence = hits(Prediction(TEA, True, 0.9), Prediction(TOAST, False, 0.99))
        repeated = hits(HIT, HIT, Prediction(TOAST, True, 0.6))
        cases: tuple[tuple[str, dict[str, Note], Predictions, float, dict[str, Flow]], ...] = (
            (
                # The issue's own case: the absent toast is observed correctly,
                # so suppressing it prevents no wrong draft and costs no item.
                "an accurate absence is a correct observation, not a prevented error",
                both,
                absence,
                0.5,
                {"occurrence": (2, 1, 1, 0, 0), "drafts": (1, 1, 0, 0, 0)},
            ),
            (
                "a discarded duplicate is no item lost, and the threshold stops a false event",
                both,
                repeated,
                0.7,
                {"deduplication": (3, 2, 1, 0, 0), "confidence": (2, 1, 1, 1, 0)},
            ),
            (
                "one step higher the same threshold also removes the real drink",
                both,
                repeated,
                0.95,
                {"confidence": (2, 0, 2, 1, 1), "drafts": (0, 0, 0, 0, 0)},
            ),
        )
        # A matching change to gold and prediction can hide an incorrect boundary.
        policy = read_notes((ROOT / "examples/policy.jsonl").read_bytes())
        for key in ("uncertain", "supplement"):
            actual, checked = DECISIONS[0][key], policy[key]
            self.assertEqual((actual.text, actual.mentions), (checked.text, checked.mentions))
        rules_run = evaluate(*DECISIONS, 0.70, stage="raw")
        self.assertEqual((rules_run.metrics["found"], rules_run.metrics["items"]), (10, 10))
        self.assertEqual(flow(rules_run)["context"], (20, 16, 4, 4, 0))
        # A duplicate across windows must keep the higher score.
        straddle = hits(Prediction(TEA, True, 0.6), Prediction(TEA, True, 0.8))
        kept = evaluate(PRESENT, straddle, 0.7, stage="raw")
        self.assertEqual(flow(kept)["confidence"], (1, 1, 0, 0, 0))
        self.assertEqual(kept.metrics["found"], 1)
        # Withholding a hedge prevents a wrong draft. An unknown subject stays pending.
        for claim, consequence in ((HEDGED, (1, 0, 1, 1, 0)), (UNKNOWN, (1, 0, 1, 0, 0))):
            removed = evaluate(notes({TEA: claim}), drafts(TEA, score=0.4), 0.5, stage="raw")
            with self.subTest(assertion=claim.assertion, subject=claim.subject):
                self.assertEqual(flow(removed)["confidence"], consequence)
        # A hedge leaves occurrence unknown, so even a predicted denial grades as pending.
        for predicted, grades in (
            (drafts(OTHER_KIND, RICE, TOAST), (0, 0, 1, 2)),
            (hits(Prediction(RICE, False, 1)), (0, 0, 0, 1)),
        ):
            graded = evaluate(
                notes({TEA: True, RICE: HEDGED, TOAST: UNKNOWN}),
                predicted,
                0.0,
                stage="raw",
            ).accounting["understanding"]
            assert isinstance(graded, dict)
            with self.subTest(grades=grades):
                self.assertEqual(tuple(graded[key] for key in OBSERVED), grades)
        for name, gold, predictions, threshold, expected in cases:
            scores = evaluate(gold, predictions, threshold, stage="raw")
            measured = flow(scores)
            with self.subTest(name):
                self.assertEqual({k: measured[k] for k in expected}, expected)
                # Every stage says what it received, emitted and why.
                self.assertEqual(
                    [row["stage"] for row in rows(scores)], [stage for stage, _ in PIPELINE]
                )
                # The final drafts reconcile with the published metrics.
                metrics = scores.metrics
                self.assertEqual(
                    measured["drafts"][1],
                    sum(
                        int(_text(metrics[key]))
                        for key in ("found", "wrong_items", "unresolved_mentions")
                    ),
                )
                # Nothing is lost twice, and nothing is lost without a stage.
                understanding = scores.accounting["understanding"]
                assert isinstance(understanding, dict)
                lost = sum(measured[stage][4] or 0 for stage, _ in PIPELINE)
                found = int(_text(metrics["found"]))
                self.assertEqual(understanding["correct_positive"], found + lost)
                graded = sum(int(_text(understanding[key])) for key in OBSERVED)
                self.assertEqual(graded, understanding["observed"])

    def test_prefiltered_evidence_is_absent_rather_than_zero(self) -> None:
        # Defect: reporting a filtered run as though the model observed exactly
        # what was supplied, and rerunning the project's rules over a pass that
        # has already been through them, which credits this run for that work.
        scored = evaluate(PRESENT, drafts(TEA), 0.5)
        prefiltered = flow(scored)
        self.assertIsNone(scored.accounting["understanding"])
        for stage in ("observations", "context", "kinds"):
            with self.subTest(stage=stage):
                self.assertEqual(prefiltered[stage], (None,) * len(FLOW))
        # A null count is absent evidence; anything else is a defect the helper
        # names rather than coerces or skips.
        for bad in ("1", 0.5, True):
            row = {"stage": "confidence", **dict.fromkeys(FLOW, bad)}
            with self.subTest(bad=bad), self.assertRaises(AssertionError):
                flow(Scores({}, {"stages": [row]}, ()))
        raw = evaluate(PRESENT, drafts(TEA), 0.5, stage="raw")
        self.assertEqual(flow(raw)["observations"], (None, 1, None, None, None))
        # The rules run on a raw pass and remove nothing from this one.
        self.assertEqual(flow(raw)["context"], (1, 1, 0, 0, 0))
        with self.assertRaises(RecordError):
            evaluate(PRESENT, drafts(TEA), 0.5, stage="exported")
        # A replay stops after a stage this run applies, and the stages past the
        # cut pass on what the cut left rather than reporting a hole or a zero.
        cut = flow(evaluate(PRESENT, drafts(TEA), 0.5, stage="raw", cutoff="confidence"))
        self.assertEqual([cut[stage] for stage in ("confidence", "kinds")], [(1, 1, 0, 0, 0)] * 2)
        for refused in ("drafts", "context"):
            # `context` only runs on a raw pass, so it is no cut point here.
            with self.subTest(cutoff=refused), self.assertRaises(RecordError):
                evaluate(PRESENT, drafts(TEA), 0.5, cutoff=refused)

    def test_a_reviewed_verdict_reaches_the_count_without_touching_the_gold(self) -> None:
        notes, predictions = DECISIONS
        before = {key: dict(note.events) for key, note in notes.items()}
        overlap = {("negated", INSIDE.range): "false_events"}
        ordinary = dict.fromkeys(
            (("usual", (37, 42)), ("supplement", (27, 37))), "reviewed_mistakes"
        )
        # Preserve each draft and its reason even when one note repeats a reason.
        errors = [
            ("forgotten", Span("food", 26, 30), "uncertain_items"),
            ("forgotten", Span("drink", 38, 42), "uncertain_items"),
            ("forgotten", Span("medication", 51, 61), "uncertain_items"),
            ("others", Span("food", 8, 12), "wrong_subjects"),
            ("planted", Span("drink", 40, 43), "wrong_subjects"),
            ("skipped", Span("food", 8, 14), "false_events"),
            ("worry", Span("symptom", 17, 22), "false_events"),
            ("negated", INSIDE, "unresolved_overlaps"),
            ("usual", Span("medication", 37, 42), "unresolved_unlabeled"),
            ("supplement", Span("medication", 27, 37), "unresolved_unlabeled"),
        ]
        for verdicts in ({}, overlap, overlap | ordinary):
            with self.subTest(reviewed=len(verdicts)):
                expected = [
                    Finding(key, verdicts.get((key, span.range), reason), span)
                    for key, span, reason in errors
                ]
                run = evaluate(notes, predictions, 0.70, resolutions=verdicts)
                self.assertCountEqual(run.queue, expected)
                self.assertEqual({key: n.events for key, n in notes.items()}, before)
                for reason in REASONS:
                    self.assertEqual(run.metrics[reason], sum(f.reason == reason for f in expected))
                for metric, value in (
                    ("items", 10),
                    ("found", 10),
                    ("recall", 1.0),
                    ("wrong_notes", 8),
                    ("wrong_items", 10),
                    ("review_queue", 10),
                    ("confirmed_false_events", 5 if verdicts else 4),
                    ("unresolved", 3 - len(verdicts)),
                    ("gate", "pending_ruling" if len(verdicts) == 3 else "blocked"),
                ):
                    self.assertEqual(run.metrics[metric], value, metric)
        # Only unresolved drafts can receive a verdict.
        for label, verdict in (
            ("wrong kind", {("negated", (14, 18)): "wrong_kinds"}),
            ("wrong subject", {("planted", (40, 43)): "reviewed_mistakes"}),
            ("denial", {("worry", (17, 22)): "reviewed_mistakes"}),
            ("hedge", {("forgotten", (26, 30)): "false_events"}),
            ("no such draft", {("negated", (99, 100)): "false_events"}),
            ("no such note", {("absent", (14, 18)): "false_events"}),
        ):
            with self.subTest(refused=label), self.assertRaises(RecordError):
                evaluate(notes, predictions, 0.70, resolutions=verdict)

        # Before conflict filtering, a ruling must identify exactly one draft.
        gold = {"a": Note("empty", "Output tea. Maybe green tea.", {Span("drink", 18, 27): HEDGED})}

        def replay(reason: str, span: Span, *extra: Span) -> Scores:
            return evaluate(
                gold,
                drafts(span, *extra),
                0.5,
                stage="raw",
                cutoff="confidence",
                resolutions={("a", span.range): reason},
            )

        tea = Span("drink", 7, 10)
        for reason, span, confirmed in (
            ("wrong_subjects", tea, 1),
            ("uncertain_items", Span("drink", 24, 27), 0),
        ):
            with self.subTest(reason=reason):
                run = replay(reason, span)
                self.assertEqual(run.queue, (Finding("a", reason, span),))
                self.assertEqual(run.metrics[reason], 1)
                self.assertEqual(run.metrics["confirmed_false_events"], confirmed)
        with self.assertRaises(RecordError):
            replay("wrong_subjects", tea, Span("food", *tea.range))

    def test_invalid_threshold(self) -> None:
        for threshold in (-0.1, 1.01, float("nan")):
            with self.assertRaises(RecordError):
                evaluate(notes({}), drafts(), threshold)
