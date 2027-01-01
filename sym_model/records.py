"""Read invented notes and scored mentions in the original Unicode coordinates.

A note records what the writer claimed: a range of the original text, a kind, a
subject and an assertion. Whether the event reached the writer, and whether it
may be drafted, are derived here and never stored twice. See
[the policy](../docs/annotation.md#the-writers-claim).
"""

import json
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

KINDS = frozenset({"symptom", "food", "drink", "medication"})
# Whose consumption or body a passage reports. `nobody` reports no one's: an
# instruction addressed to the model, a quoted command, a code literal or an
# object. Recording one lets a draft there be proven wrong.
SUBJECTS = frozenset({"writer", "other", "nobody", "unknown"})
# Ways an item did not reach the writer. `absent` is the umbrella value, because
# a v1 negative records no reason, and nothing here guesses which one it meant.
ABSENCES = frozenset({"absent", "negated", "skipped", "planned", "retracted"})
ASSERTIONS = ABSENCES | {"affirmed", "uncertain"}
MAX_CHARS = 4000


class RecordError(ValueError):
    """Safe to display. Never interpolate input values into these errors."""


@dataclass(frozen=True)
class Span:
    kind: str
    start: int
    end: int

    @property
    def range(self) -> tuple[int, int]:
        """Mention identity. The reader, the agreement counts, the review digest
        and the scorer all compare mentions on this and then ask what each
        claims, so a wrong kind is never mistaken for a different mention."""
        return self.start, self.end


@dataclass(frozen=True)
class Claim:
    """What one mention asserts, independent of any model's label set."""

    subject: str = "writer"
    assertion: str = "affirmed"

    def __post_init__(self) -> None:
        if self.subject not in SUBJECTS or self.assertion not in ASSERTIONS:
            raise RecordError("invalid subject or assertion")

    @property
    def occurred(self) -> bool | None:
        """Evidence that the event reached the writer, or None where unavailable.

        A hedge leaves it open, and an item that was not the writer's never
        settles it for the writer at all. A hedge is never reported as a denial,
        here or downstream: absent evidence keeps its own value.
        """
        if self.subject != "writer" or self.assertion == "uncertain":
            return None
        return self.assertion == "affirmed"

    @property
    def settled(self) -> bool:
        """Whether the draft decision follows from this claim at all.

        Only a subject the annotator could not identify leaves it open. Under
        [policy 2.0.0](../docs/annotation.md#uncertainty) a writer who cannot say
        whether an event happened has given no basis for a suggestion, which
        decides the draft without deciding the occurrence.
        """
        return self.subject != "unknown"

    @property
    def drafted(self) -> bool | None:
        """Draft eligibility, a separate policy over the same claim.

        None is pending rather than no, and only an unknown subject produces it.
        No approved policy covers that claim, and a scorer that blocks the gate
        over one is being conservative rather than ruling on it.
        """
        return None if not self.settled else self.occurred is True


AFFIRMED = Claim()
#: A v1 negative, meaning it did not reach the writer with no reason recorded.
ABSENT = Claim(assertion="absent")


@dataclass(frozen=True)
class Note:
    category: str
    text: str
    events: dict[Span, Claim]

    @property
    def mentions(self) -> dict[Span, bool]:
        """The occurrence view both model families project from.

        A claim the note leaves unavailable is missing from it rather than
        converted to a positive or a negative, and `unexpressible` reports the
        loss that costs each model family.
        """
        return {
            span: had for span, claim in self.events.items() if (had := claim.occurred) is not None
        }


def overlapping(mention: tuple[int, int], ranges: Iterable[tuple[int, int]]) -> bool:
    """The one definition of two mentions sharing a code point, called by the
    reader, the identity index, the agreement counts and the scorer, so an
    exclusive edge cannot come to mean different things in different stages."""
    start, end = mention
    return any(start < right and left < end for left, right in ranges)


def disjoint(events: dict[Span, Claim]) -> dict[tuple[int, int], tuple[str, Claim]]:
    """Index mentions by identity, refusing gold `read_notes` would have rejected.

    Calibration, scoring and the projections all take `Note` objects a caller may
    have built by hand, and two mentions sharing a code point would otherwise
    overwrite one another on the way through. Every stage refuses the same input
    with the same diagnostic instead.
    """
    indexed: dict[tuple[int, int], tuple[str, Claim]] = {}
    for span, claim in events.items():
        if overlapping(span.range, indexed):
            raise RecordError("overlapping mention")
        indexed[span.range] = (span.kind, claim)
    return indexed


@dataclass(frozen=True)
class Prediction:
    span: Span
    had: bool
    score: float


def contradictions(predictions: Iterable[Prediction]) -> dict[tuple[int, int], Span]:
    """Mentions one pass asserted twice, each under the claim that names it.

    The range alone is the mention, so two claims differing in kind or in
    occurrence at identical offsets are the same mention asserted twice — in
    [gold](../docs/annotation.md#conflicts) invalid, from two windows merely
    reported, so a caller abstains rather than ranking one claim over the other.
    Each value is the lowest kind at that range, so the claim a review queue
    names cannot depend on the order the predictions arrived in.
    """
    claims: dict[tuple[int, int], set[tuple[str, bool]]] = {}
    for prediction in predictions:
        claims.setdefault(prediction.span.range, set()).add((prediction.span.kind, prediction.had))
    return {
        mention: Span(min(kind for kind, _ in asserted), *mention)
        for mention, asserted in claims.items()
        if len(asserted) > 1
    }


def merge(hits: Iterable[Prediction]) -> list[Prediction]:
    """Drop duplicates from overlapping windows, keeping one hit per claim.

    Only an identical `(kind, start, end, had)` claim collapses, to its best
    score. A phrase that repeats keeps one hit per occurrence, so overlapping a
    labeled absence is never treated as the same event as a later present
    mention. One claim reported twice is one claim wherever it came from, so the
    window path and the scorer's deduplication stage share this definition.

    Two windows can disagree about one mention, and merging is not where that is
    settled. A window that missed the negation context can be the confident one,
    but dropping either hit here would hand a consumer a different answer from
    the one the same hits give when supplied directly to the scorer. Both claims
    therefore survive, and `records.contradictions` resolves the conflict once
    for both paths. See
    [the window contract](../docs/tokenization.md#mapping-back-and-removing-duplicates).
    """
    best: dict[tuple[Span, bool], Prediction] = {}
    for hit in hits:
        current = best.get((hit.span, hit.had))
        if current is None or hit.score > current.score:
            best[hit.span, hit.had] = hit
    return sorted(
        best.values(),
        key=lambda hit: (hit.span.start, hit.span.end, hit.span.kind, not hit.had),
    )


def word(char: str) -> bool:
    """A character a mention may begin or end on. Shared with the window code."""
    return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")


def splits(text: str, start: int, end: int) -> bool:
    """Whether a span cuts a word at either edge, the reader's second span rule.

    `windows.locate` tightens a decoded edge onto a word character and enforces
    the first rule only, because the cut path starts a piece mid-word by
    construction. An adapter therefore checks this one itself, so a mention the
    reader would drop is reported as refused instead. See
    [the window contract](../docs/tokenization.md#mapping-back-and-removing-duplicates).
    """
    return bool(start and word(text[start - 1])) or (end < len(text) and word(text[end]))


def _claim(raw: dict[str, object]) -> Claim:
    """Build the claim, from the fields that carry it or from a v1 occurrence flag.

    A row carrying an assertion need not repeat `had`. Where it does, the two
    must agree, so no projection or score ever sees a contradiction. Only a real
    boolean stands in for an assertion, and a default applies to a field that is
    absent rather than to one holding a value the vocabularies do not contain.
    """
    subject, had = raw.get("subject", "writer"), raw.get("had")
    if "assertion" not in raw and type(had) is not bool:
        # An unavailable occurrence says which claim it came from or it says
        # nothing, so no absence is inferred from a missing or null flag.
        raise RecordError("a mention needs an assertion or a boolean occurrence flag")
    assertion = raw.get("assertion", "affirmed" if had else "absent")
    if "had" in raw and had is not None and type(had) is not bool:
        raise RecordError("invalid kind or had")
    if not isinstance(subject, str) or not isinstance(assertion, str):
        raise RecordError("invalid subject or assertion")
    claim = Claim(subject, assertion)
    if "had" in raw and had != claim.occurred:
        raise RecordError("the occurrence flag contradicts the claim")
    return claim


def _span(raw: object, text: str, *, scored: bool) -> tuple[Span, Claim]:
    core = {"kind", "start", "end"}
    required = core | {"had", "score"} if scored else core
    allowed = required if scored else required | {"had", "subject", "assertion"}
    if not isinstance(raw, dict) or not required <= raw.keys() <= allowed:
        raise RecordError("unexpected span fields")
    kind, start, end = raw["kind"], raw["start"], raw["end"]
    if not isinstance(kind, str) or kind not in KINDS:
        raise RecordError("invalid kind or had")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise RecordError("invalid start or end")
    if not word(text[start]) or not word(text[end - 1]):
        raise RecordError("span must start and end on word characters")
    if splits(text, start, end):
        raise RecordError("span splits a word")
    return Span(kind, start, end), _claim(raw)


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("repeated JSON field")
    return fields


def _rows(
    data: bytes, fields: set[str]
) -> Iterator[tuple[int, str, list[object], dict[str, object]]]:
    if not data:
        raise RecordError("empty input")
    seen: set[str] = set()
    for line, raw in enumerate(data.splitlines(), 1):
        try:
            row = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        except ValueError, RecursionError:
            raise RecordError(f"line {line}: expected UTF-8 JSON") from None
        if not isinstance(row, dict) or row.keys() != fields:
            raise RecordError(f"line {line}: unexpected record fields")
        key, spans = row["id"], row["spans"]
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise RecordError(f"line {line}: missing or duplicate id")
        if not isinstance(spans, list):
            raise RecordError(f"line {line}: expected a spans array")
        seen.add(key)
        yield line, key, spans, row


def read_notes(data: bytes) -> dict[str, Note]:
    notes = {}
    for line, key, spans, row in _rows(data, {"id", "category", "text", "spans"}):
        text, category = row["text"], row["category"]
        if not isinstance(category, str) or not category.strip():
            raise RecordError(f"line {line}: invalid category")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS:
            raise RecordError(f"line {line}: invalid text length")
        if any(unicodedata.category(c) == "Cs" for c in text):
            raise RecordError(f"line {line}: invalid Unicode text")
        events: dict[Span, Claim] = {}
        for index, raw in enumerate(spans):
            try:
                span, claim = _span(raw, text, scored=False)
            except RecordError as exc:
                raise RecordError(f"line {line}, spans[{index}]: {exc}") from None
            # Repeated, nested, crossing and same-offset mentions are unrepresentable
            # gold. Checked per row so the diagnostic can name the offending index.
            if overlapping(span.range, (other.range for other in events)):
                raise RecordError(f"line {line}, spans[{index}]: overlapping mention")
            events[span] = claim
        notes[key] = Note(category, text, events)
    return notes


def read_predictions(
    data: bytes, notes: dict[str, Note]
) -> tuple[dict[str, list[Prediction]], int]:
    predictions: dict[str, list[Prediction]] = {}
    dropped = 0
    for line, key, spans, _ in _rows(data, {"id", "spans"}):
        if key not in notes:
            raise RecordError(f"line {line}: unknown prediction id")
        predictions[key] = []
        for raw in spans:
            try:
                span, claim = _span(raw, notes[key].text, scored=True)
            except RecordError:
                dropped += 1
                continue
            assert isinstance(raw, dict)
            score = raw["score"]
            if type(score) not in (int, float) or not 0 <= score <= 1:
                dropped += 1
                continue
            predictions[key].append(Prediction(span, claim.occurred is True, score))
    if predictions.keys() != notes.keys():
        raise RecordError("missing prediction record, use an empty array for abstention")
    return predictions, dropped
