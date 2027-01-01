"""Dev scoring with exact boundaries, separated error reasons and a review queue."""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from . import rules
from .records import (
    Claim,
    Note,
    Prediction,
    RecordError,
    Span,
    contradictions,
    disjoint,
    merge,
    overlapping,
)

type Metrics = dict[str, float | int | str | None]

# Wrong drafts that exact comparison cannot settle. An overlap is not proof of
# a false event. These wait for the annotation policy or private adjudication.
UNRESOLVED = ("unresolved_overlaps", "unresolved_unlabeled")
# Every wrong item falls in exactly one reason, so these sum to `wrong_items`.
# `false_events` keeps its original meaning, the writer's own item labeled as not
# having reached them; a draft on an item that was nobody's or another person's,
# or on one the writer could not say they had, is counted apart from it.
REASONS = (
    "false_events",
    "wrong_kinds",
    "wrong_subjects",
    "uncertain_items",
    "reviewed_mistakes",
    *UNRESOLVED,
)
# A private ruling can replace an unresolved reason. Only the first two
# reasons establish a false event, whether measured directly or reviewed.
CONFIRMED = ("false_events", "wrong_subjects")
VERDICTS = (*CONFIRMED, "uncertain_items", "reviewed_mistakes")
# Outside the wrong-item partition, because none of these is a wrong item. An
# unsettled claim, a draft sitting on one, and a mention two confident
# predictions contradict each other about all block the gate without counting as
# errors. The first two are pending because no approved policy settles them; the
# third blocks by the owner's ruling on a contradicted mention. Each is also a
# review reason, so the queue entry and the published count carry one name.
PENDING = ("unresolved_mentions", "unresolved_annotations", "contradicted_mentions")
#: The one claim no approved policy settles, named for the private review queue.
OPEN_CLAIM = "unknown_subject"
# What the supplied predictions are. `raw` means the model's own observations,
# `filtered` means a pass a context or kind filter has already pruned. Only the
# caller knows which, so it is declared rather than inferred, and a `filtered`
# run reports the observation evidence as unavailable instead of inventing zeros
# for it. This says nothing about the build that ran inference: a native,
# exported or quantized artifact is declared separately.
STAGES = ("raw", "filtered")
# Every stage a prediction passes, in order, with the unit each one counts. The
# order is the order of execution: each stage is measured on what the stage
# before it left standing, so no stage is credited for a draft a later one would
# have stopped. See [stage accounting](../docs/protocol.md#stage-accounting).
PIPELINE: tuple[tuple[str, str], ...] = (
    ("observations", "predicted spans"),
    ("validation", "predicted spans"),
    ("deduplication", "claims"),
    ("confidence", "claims"),
    ("conflicts", "claims"),
    ("occurrence", "claims"),
    ("context", "claims"),
    ("kinds", "claims"),
    ("drafts", "drafts"),
)
# The project's two rule stages, in `sym_model.rules`, run here on the claims
# every earlier stage left standing. The rules baseline and a raw pass of model
# predictions execute the same two functions, so no declaration about what a
# filter kept exists or is needed. An already filtered pass ran them upstream at
# an unknown version, so for one they are unavailable rather than zero.
FILTERS = ("context", "kinds")
#: The two rule stages by name, so the pipeline order alone decides when each runs.
RULES: dict[str, Callable[[str, list[Prediction]], list[Prediction]]] = {
    "context": rules.context,
    "kinds": rules.kinds,
}
# The stages the scorer applies itself and a replay may stop after.
APPLIED = ("deduplication", "confidence", "conflicts", "occurrence", *FILTERS)
# What each stage reports. `entered`, `left` and `removed` count everything in
# the stage's own unit; the two consequences count mentions, out of the ones
# that entered the stage with a draft still ahead of them, which is a narrower
# denominator and is published as such.
FLOW = ("entered", "left", "removed", "wrong_drafts_prevented", "correct_items_lost")
# How one observed claim compares with the note's **occurrence**, in claims out
# of `observed`. An absence the note confirms is a correct observation and no
# draft at all, so it is neither a found item nor a wrong one. `pending` is a
# mention whose occurrence the note leaves open — a different question from
# whether the draft decision is settled, which a hedge settles.
OBSERVED = ("correct_positive", "correct_absence", "wrong_claims", "pending")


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
    accounting: dict[str, object]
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
        return "wrong_subjects"  # nobody's or another person's, which the writer never denied
    if claim.assertion == "uncertain":
        # No basis for the draft, so a wrong item, but the note denies nothing,
        # which is why this reason sits outside `CONFIRMED`.
        return "uncertain_items"
    return "false_events"  # the writer's own words, labeled as not having reached them


def _verdict(
    note: str,
    span: Span,
    index: dict[tuple[int, int], tuple[str, Claim]],
    outstanding: dict[tuple[str, tuple[int, int]], str],
) -> str:
    """Consume one verdict only if the original draft needed review."""
    reason = _reason(span, index)
    verdict = outstanding.pop((note, span.range), None)
    if verdict is None:
        return reason
    if reason not in UNRESOLVED:
        raise RecordError("only an unresolved draft can be adjudicated")
    return verdict


def _draftable(claims: list[Prediction]) -> set[Span]:
    """The mentions a draft could still come from if this stage were the last.

    An absent claim is not one, so `occurrence` removes claims that were never
    draftable and both its consequences are zero by construction. An expected
    mention called absent is the model's error, not a stage's, and
    `suppressed_expected_mentions` counts it beside, not inside, this accounting:
    [the protocol](../docs/protocol.md#what-each-counter-counts).
    """
    return {claim.span for claim in claims if claim.had}


def _consequence(
    before: set[Span], after: set[Span], expected: set[Span], pending: set[tuple[int, int]]
) -> tuple[int, int]:
    """What one stage prevented and what it cost, in mentions out of what entered.

    Both are counted over the mentions a draft could still come from, so an
    absence the stage removed is neither, a duplicate of a surviving draft is
    neither, and a real item is charged once, to the stage its last claim left.
    A draft on an unsettled mention is pending rather than wrong here too.
    """
    gone = before - after
    prevented = sum(span not in expected and span.range not in pending for span in gone)
    return prevented, len(gone & expected)


def _observed(claim: Prediction, index: dict[tuple[int, int], tuple[str, Claim]]) -> str:
    """Grade occurrence before filtering. Ineligibility alone cannot prove a denial."""
    labeled = index.get(claim.span.range)
    if labeled is None:
        return "wrong_claims"  # a mention the note records nowhere
    kind, gold = labeled
    if gold.occurred is None:
        return "pending"  # the note settles no occurrence at this mention
    if kind != claim.span.kind or gold.occurred != claim.had:
        return "wrong_claims"
    return "correct_positive" if claim.had else "correct_absence"


def _row(stage: str, unit: str, evidence: str, **counts: int | None) -> dict[str, object]:
    """One stage's accounting. Every count it cannot establish stays null."""
    return {"stage": stage, "unit": unit, "evidence": evidence, **dict.fromkeys(FLOW), **counts}


def _accounting(
    flow: Counter[str],
    observed: Counter[str],
    *,
    stage: str,
    dropped: int,
    items: int,
    applied: tuple[str, ...],
    matching: dict[str, object] | None,
) -> dict[str, object]:
    """Account for every stage, filling nothing in where the evidence is absent."""
    admitted, raw = flow["deduplication.entered"], stage == "raw"
    stages: list[dict[str, object]] = []
    carried: int | None = None  # what the stage before this one left standing
    for name, unit in PIPELINE:
        blank = _row(name, unit, "unavailable")  # the row no evidence can fill
        if name == "observations":
            # Nothing observes what a model considered and did not emit, so what
            # entered this stage does not exist at any stage setting. What left
            # it is the supplied pass itself, and only where that pass is raw.
            row = _row(name, unit, "measured", left=admitted + dropped) if raw else blank
        elif name == "validation":
            # A rejected span never became a claim, so what it would have
            # drafted is unknowable rather than nothing.
            row = _row(
                name, unit, "measured", entered=admitted + dropped, left=admitted, removed=dropped
            )
        elif name in APPLIED and name not in applied:
            # A rule stage an already filtered pass ran upstream at a version
            # this scorer cannot see, or a stage a replay stopped before. The
            # first cannot be recovered; the second removed nothing here and
            # passed on what the stage before it left, so a cut leaves no hole.
            passed = {"entered": carried, "left": carried, **dict.fromkeys(FLOW[2:], 0)}
            row = blank if name in FILTERS and not raw else _row(name, unit, "not_run", **passed)
        else:
            # A stage the scorer applied, counted from the per-note flow. On the
            # terminal `drafts` row see
            # [the protocol](../docs/protocol.md#what-each-counter-counts).
            entered, left = flow[f"{name}.entered"], flow[f"{name}.left"]
            row = _row(
                name,
                unit,
                "measured",
                entered=entered,
                left=left,
                removed=entered - left,
                wrong_drafts_prevented=flow[f"{name}.wrong_drafts_prevented"],
                correct_items_lost=flow[f"{name}.correct_items_lost"],
            )
        stages.append(row)
        if isinstance(standing := row["left"], int):
            carried = standing
    return {
        "stages": stages,
        # What the dictionary itself covered, where the dictionary is what ran.
        "matching": matching,
        # Filled in by a caller that replays the same predictions stage by stage.
        # Declared here so the whole published shape has one definition.
        "replay": None,
        # Understanding rather than draft quality, and only where the supplied
        # predictions are the observations themselves.
        "understanding": {
            "observed": sum(observed.values()),
            **{name: observed[name] for name in OBSERVED},
            "recall": _ratio(observed["correct_positive"], items),
        }
        if raw
        else None,
    }


def evaluate(
    notes: dict[str, Note],
    predictions: dict[str, list[Prediction]],
    threshold: float,
    *,
    dropped: int = 0,
    stage: str = "filtered",
    cutoff: str | None = None,
    matching: dict[str, object] | None = None,
    resolutions: Mapping[tuple[str, tuple[int, int]], str] | None = None,
) -> Scores:
    """Apply private verdicts to unresolved drafts without altering the gold.

    Each key pairs a note ID with a predicted range from this run.
    """
    if not 0 <= threshold <= 1:
        raise RecordError("threshold must be between 0 and 1")
    if stage not in STAGES:
        raise RecordError("unknown prediction stage")
    raw = stage == "raw"
    if cutoff is not None and (cutoff not in APPLIED or (cutoff in FILTERS and not raw)):
        raise RecordError("stop a replay after a stage this run applies")
    # The stages this run applies, in order. The rule stages run on a raw pass
    # only: an already filtered one ran them upstream at a version the scorer
    # cannot see, so rerunning them here would credit this one for that work.
    applied = APPLIED[: len(APPLIED) - (0 if raw else len(FILTERS))]
    if cutoff is not None:
        applied = applied[: applied.index(cutoff) + 1]
    if not notes or notes.keys() != predictions.keys():
        raise RecordError("expected matching nonempty note and prediction sets")
    resolved = dict(resolutions or {})
    if any(verdict not in VERDICTS for verdict in resolved.values()):
        raise RecordError("a reviewer's verdict must name a reason they may assign")
    if any(note not in notes for note, _ in resolved):
        raise RecordError("a verdict names a note this run did not score")

    counts: Counter[str] = Counter()
    # Stage accounting, keyed `stage.count`, and the observation grades beside it.
    flow: Counter[str] = Counter()
    observed: Counter[str] = Counter()
    queue: list[Finding] = []
    for key, note in notes.items():
        # Invalid gold stops the run. It is not a prediction's fault, and the
        # index it returns is the identity every comparison below is keyed on.
        index = disjoint(note.events)
        # Draft eligibility rather than occurrence. An unsettled claim is neither a
        # recall target nor a negative, and is reported on its own below.
        expected = {span for span, claim in note.events.items() if claim.drafted}
        unsettled = [(OPEN_CLAIM, span) for span, claim in note.events.items() if not claim.settled]
        # A draft on one of those is pending, not wrong, so it stays out of every
        # wrong-item count and diagnostic and is reported as unresolved instead.
        pending = {span.range for _, span in unsettled}
        supplied = predictions[key]
        # One claim reported twice is one claim, collapsed to its best score by
        # the same `merge` the window path uses, so it is never an item lost.
        distinct = merge(supplied)
        confident = [p for p in distinct if p.score >= threshold]
        # One mention, two confident claims. Withheld from drafting and from
        # suppression alike, queued, and blocking selection: the owner's rule for
        # this case, in [the evidence log](../docs/evidence.md#decision-log).
        # Resolved here alone, so both prediction paths report the same numbers.
        # Withheld only where the stage ran, so a replay that stops short of it
        # does not report a count for a stage it never reached.
        conflicted = contradictions(confident) if "conflicts" in applied else {}
        settled = [p for p in confident if p.span.range not in conflicted]
        positive = [p for p in settled if p.had]
        # Each stage on what the stage before it left standing. The project's own
        # rule stages come last and run on the survivors, so neither is credited
        # for a claim the threshold had already dropped or the conflict rule had
        # already withheld. A replay stops after the stage `cutoff` names.
        leaving: dict[str, tuple[list[Prediction], list[Prediction]]] = {
            "deduplication": (supplied, distinct),
            "confidence": (distinct, confident),
            "conflicts": (confident, settled),
            "occurrence": (settled, positive),
        }
        standing = positive
        steps: list[tuple[str, list[Prediction], list[Prediction]]] = []
        for name in applied:
            before, after = leaving.get(name) or (standing, RULES[name](note.text, standing))
            steps.append((name, before, after))
            standing = after
        # A draft needs a positive claim, so a replay that stops before the
        # occurrence stage still drafts nothing from an absence.
        drafts = _draftable(standing)
        hidden = {p.span for p in settled if not p.had} if "occurrence" in applied else set()
        undecided = {span for span in drafts if span.range in pending}
        errors, missed = drafts - expected - undecided, expected - drafts
        counts["items"] += len(expected)
        counts["found"] += len(expected & drafts)
        counts["wrong_items"] += len(errors)
        counts["missed_items"] += len(missed)
        counts["wrong_notes"] += bool(errors)
        # Every error is a draft, so a wrong note is always one of these.
        counts["notes_with_drafts"] += bool(drafts)
        # A note holding an open claim is not an exact match either, because it
        # is not yet known what a correct output on it would be.
        counts["exact_notes"] += not errors and not missed and not unsettled and not conflicted
        counts["suppressed_by_occurrence"] += len(hidden)
        # What each stage received, emitted and cost, in its own unit. Both
        # consequences are read off the mentions a draft could still come from,
        # so the absences the occurrence flag removes are counted as neither.
        for name, before, after in steps:
            prevented, lost = _consequence(_draftable(before), _draftable(after), expected, pending)
            flow[f"{name}.entered"] += len(before)
            flow[f"{name}.left"] += len(after)
            flow[f"{name}.wrong_drafts_prevented"] += prevented
            flow[f"{name}.correct_items_lost"] += lost
        # The final drafts, which reconcile with `found`, `wrong_items` and
        # `unresolved_mentions`: every surviving draft is one of those three.
        flow["drafts.entered"] += len(standing)
        flow["drafts.left"] += len(drafts)
        # Graded only where the supplied pass is the model's own output.
        for claim in distinct if raw else []:
            observed[_observed(claim, index)] += 1
        if not expected and not pending:
            # With an open claim the note is not known to be free of events.
            counts["drafts_on_empty_notes"] += len(drafts)
        if note.category == "ramble":
            counts["ramble_items"] += len(expected)
            counts["ramble_found"] += len(expected & drafts)
        # Before the conflict filter a range may still have two competing kinds.
        if resolved and "conflicts" not in applied:
            at = Counter(span.range for span in errors)
            if any(n > 1 and (key, bounds) in resolved for bounds, n in at.items()):
                raise RecordError("a verdict names a range this run drafted more than once")
        # One entry per error. A suppressed mention is queued under that reason, not twice.
        errs = [(_verdict(key, span, index, resolved), span) for span in errors]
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

    if resolved:
        # Whatever is still outstanding settled nothing, which would quietly
        # overstate what was reviewed.
        raise RecordError("a verdict names no unresolved draft of this run")
    # A dropped malformed prediction is an unexplained output, not a clean miss.
    unresolved = sum(counts[reason] for reason in (*UNRESOLVED, *PENDING)) + dropped
    total = len(notes)
    metrics: Metrics = {
        "notes": total,
        # Both denominators, so either rate below can be read without
        # recomputing it. The conditional one is null where nothing was
        # suggested: abstaining everywhere is not a perfect rate.
        "notes_with_drafts": counts["notes_with_drafts"],
        "wrong_notes": counts["wrong_notes"],
        "wrong_note_rate": counts["wrong_notes"] / total,
        "wrong_note_rate_with_drafts": _ratio(counts["wrong_notes"], counts["notes_with_drafts"]),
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
        # Summed from the reasons above rather than counted again.
        "confirmed_false_events": sum(counts[reason] for reason in CONFIRMED),
        **{reason: counts[reason] for reason in PENDING},
        "drafts_on_empty_notes": counts["drafts_on_empty_notes"],
        "suppressed_by_occurrence": counts["suppressed_by_occurrence"],
        "suppressed_expected_mentions": counts["suppressed_expected_mentions"],
        "dropped_predictions": dropped,
        "review_queue": len(queue),
        "unresolved": unresolved,
        # Never "pass". Whether proven false events block selection needs an owner ruling.
        "gate": "blocked"
        if unresolved
        else "pending_ruling"
        if any(counts[reason] for reason in CONFIRMED)
        else "undecided",
    }
    accounting = _accounting(
        flow,
        observed,
        stage=stage,
        dropped=dropped,
        items=counts["items"],
        applied=applied,
        matching=matching,
    )
    return Scores(metrics, accounting, tuple(queue))
