"""Dev scoring with exact boundaries, separated error reasons and a review queue."""

from collections import Counter
from dataclasses import dataclass

from .records import (
    Claim,
    Note,
    Prediction,
    RecordError,
    Span,
    contradictions,
    disjoint,
    overlapping,
)

type Metrics = dict[str, float | int | str | None]

# Wrong drafts that exact comparison cannot settle. An overlap is not proof of
# a false event. These wait for the annotation policy or private adjudication.
UNRESOLVED = ("unresolved_overlaps", "unresolved_unlabeled")
# Every wrong item falls in exactly one reason, so these sum to `wrong_items`.
# `false_events` keeps its original meaning, the writer's own item labeled as not
# having reached them. A draft on another person's item is counted apart rather
# than folded into it.
REASONS = ("false_events", "wrong_kinds", "wrong_subjects", *UNRESOLVED)
# Outside that partition, because none of these is a wrong item. An unsettled
# claim, a draft sitting on one, and a mention two confident predictions
# contradict each other about all block the gate without counting as errors.
# The first two are pending because no approved policy settles them; the third
# blocks by the owner's ruling on a contradicted mention. Each is also a review
# reason, so the queue entry and the published count carry one name.
PENDING = ("unresolved_mentions", "unresolved_annotations", "contradicted_mentions")
# Which question an unsettled claim leaves open, for the private review queue.
OPEN_CLAIMS = {True: "unknown_subject", False: "writer_uncertainty"}


@dataclass(frozen=True)
class Finding:
    """Private review entry. It carries a note id and offsets. Never publish it."""

    note: str
    reason: str
    span: Span


@dataclass(frozen=True)
class Scores:
    """Publishable aggregate counts beside the private review queue."""

    metrics: Metrics
    queue: tuple[Finding, ...]


def _order(span: Span) -> tuple[int, int, str]:
    return span.start, span.end, span.kind


def _ratio(found: int, items: int) -> float | None:
    return found / items if items else None


def _reason(span: Span, index: dict[tuple[int, int], tuple[str, Claim]]) -> str:
    """Classify one wrong draft without deciding a case the labels cannot settle.

    The index is keyed on the mention's identity, so disjoint gold puts at most
    one claim at a draft's boundaries and the order of labels cannot matter.
    """
    labeled = index.get(span.range)
    if labeled is None:
        # A partial overlap, a containment, or labels that disagree at one boundary pair.
        return "unresolved_overlaps" if overlapping(span.range, index) else "unresolved_unlabeled"
    claim = labeled[1]
    if claim.drafted:
        return "wrong_kinds"  # the right mention under the wrong kind
    if claim.subject != "writer":
        return "wrong_subjects"  # someone else's item, which the writer never denied
    return "false_events"  # the writer's own words, labeled as not having reached them


def evaluate(
    notes: dict[str, Note],
    predictions: dict[str, list[Prediction]],
    threshold: float,
    *,
    dropped: int = 0,
) -> Scores:
    if not 0 <= threshold <= 1:
        raise RecordError("threshold must be between 0 and 1")
    if not notes or notes.keys() != predictions.keys():
        raise RecordError("expected matching nonempty note and prediction sets")

    counts: Counter[str] = Counter()
    queue: list[Finding] = []
    for key, note in notes.items():
        # Invalid gold stops the run. It is not a prediction's fault, and the
        # index it returns is the identity every comparison below is keyed on.
        index = disjoint(note.events)
        # Draft eligibility rather than occurrence. An unsettled claim is neither a
        # recall target nor a negative, and is reported on its own below.
        expected = {span for span, claim in note.events.items() if claim.drafted}
        unsettled = [
            (OPEN_CLAIMS[claim.subject == "unknown"], span)
            for span, claim in note.events.items()
            if not claim.settled
        ]
        # A draft on one of those is pending, not wrong, so it stays out of every
        # wrong-item count and diagnostic and is reported as unresolved instead.
        pending = {span.range for _, span in unsettled}
        confident = [p for p in predictions[key] if p.score >= threshold]
        # One mention, two confident claims. Withheld from drafting and from
        # suppression alike, queued, and blocking selection: the owner's rule for
        # this case, in [the evidence log](../docs/evidence.md#decision-log).
        # Resolved here alone, so both prediction paths report the same numbers.
        conflicted = contradictions(confident)
        settled = [p for p in confident if p.span.range not in conflicted]
        drafts = {p.span for p in settled if p.had}
        hidden = {p.span for p in settled if not p.had}  # removed by the occurrence flag
        unfiltered = {p.span for p in predictions[key]}
        undecided = {span for span in drafts if span.range in pending}
        errors, missed = drafts - expected - undecided, expected - drafts
        counts["items"] += len(expected)
        counts["found"] += len(expected & drafts)
        counts["wrong_items"] += len(errors)
        counts["missed_items"] += len(missed)
        counts["wrong_notes"] += bool(errors)
        # A note holding an open claim is not an exact match either, because it
        # is not yet known what a correct output on it would be.
        counts["exact_notes"] += not errors and not missed and not unsettled and not conflicted
        counts["suppressed_by_occurrence"] += len(hidden)
        counts["unfiltered_found"] += len(expected & unfiltered)
        raw_errors = {span for span in unfiltered - expected if span.range not in pending}
        counts["unfiltered_wrong_items"] += len(raw_errors)
        counts["unfiltered_wrong_notes"] += bool(raw_errors)
        if not expected and not pending:
            # With an open claim the note is not known to be free of events.
            counts["drafts_on_empty_notes"] += len(drafts)
        if note.category == "ramble":
            counts["ramble_items"] += len(expected)
            counts["ramble_found"] += len(expected & drafts)
        # One entry per error. A suppressed mention is queued under that reason, not twice.
        errs = [(_reason(span, index), span) for span in errors]
        errs += [("suppressed_expected_mentions", span) for span in hidden & expected]
        # An expected mention still counts as missed, but is queued under the
        # conflict that withheld it rather than as a plain omission.
        errs += [
            ("missed_mentions", span) for span in missed - hidden if span.range not in conflicted
        ]
        errs += [("unresolved_mentions", span) for span in undecided]
        # One entry per contradicted mention: the range locates it and the
        # reviewer re-reads the clause, which is what a kind disagreement needs.
        errs += [("contradicted_mentions", span) for span in conflicted.values()]
        errs += unsettled
        counts["unresolved_annotations"] += len(unsettled)
        for reason, span in sorted(errs, key=lambda item: _order(item[1])):
            counts[reason] += 1
            queue.append(Finding(key, reason, span))

    # A dropped malformed prediction is an unexplained output, not a clean miss.
    unresolved = sum(counts[reason] for reason in (*UNRESOLVED, *PENDING)) + dropped
    total = len(notes)
    metrics: Metrics = {
        "notes": total,
        "wrong_notes": counts["wrong_notes"],
        "wrong_note_rate": counts["wrong_notes"] / total,
        "exact_notes": counts["exact_notes"],
        "exact_note_rate": counts["exact_notes"] / total,
        "found": counts["found"],
        "items": counts["items"],
        "recall": _ratio(counts["found"], counts["items"]),
        "ramble_found": counts["ramble_found"],
        "ramble_items": counts["ramble_items"],
        "ramble_recall": _ratio(counts["ramble_found"], counts["ramble_items"]),
        "missed_items": counts["missed_items"],
        "wrong_items": counts["wrong_items"],
        **{reason: counts[reason] for reason in REASONS},
        **{reason: counts[reason] for reason in PENDING},
        "drafts_on_empty_notes": counts["drafts_on_empty_notes"],
        "suppressed_by_occurrence": counts["suppressed_by_occurrence"],
        "suppressed_expected_mentions": counts["suppressed_expected_mentions"],
        "unfiltered_found": counts["unfiltered_found"],
        "unfiltered_recall": _ratio(counts["unfiltered_found"], counts["items"]),
        "unfiltered_wrong_items": counts["unfiltered_wrong_items"],
        "unfiltered_wrong_notes": counts["unfiltered_wrong_notes"],
        "dropped_predictions": dropped,
        "review_queue": len(queue),
        "unresolved": unresolved,
        # Never "pass". Whether proven false events block selection needs an owner ruling.
        "gate": "blocked"
        if unresolved
        else "pending_ruling"
        if counts["false_events"] or counts["wrong_subjects"]
        else "undecided",
    }
    return Scores(metrics, tuple(queue))
