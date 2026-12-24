"""Turn an original note into drafts with either candidate family, offline.

Both adapters take the note exactly as written, window it with
[the shared contract](../docs/tokenization.md), run one forward pass per window
and report mentions back in the note's own code point coordinates. Nothing here
normalizes, trims or case-folds, and nothing here reads a label: a fixture's
gold never reaches a prediction.

This module holds the family-neutral decoding, which is why it imports no ML
library at all. [`sym_model.cpu`](cpu.py) builds the real models from the
pinned assets and feeds this module their output.
"""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from .projections import (
    ORDERED_KINDS,
    OUTSIDE,
    TAGGER_LABELS,
    span_targets,
    tagger_labels,
    unexpressible,
)
from .records import (
    KINDS,
    Note,
    Prediction,
    RecordError,
    Span,
    contradictions,
    merge,
    splits,
)
from .screening import coverage
from .windows import Offsets, Window, locate, recovers

#: Version of the invented label descriptions below. Descriptions are part of
#: the span family's prompt, so a checkpoint is only comparable with the version
#: it was scored under. See docs/adapters.md#label-descriptions.
DESCRIPTIONS_VERSION = "1.0.0"

#: Public, invented label descriptions for the span family's schema prompt.
#: They are deliberately plain: the real wording a release would ship is an
#: owner decision, and measuring the schema cost needs the real text, which
#: `read_descriptions` accepts from outside the checkout.
DESCRIPTIONS: dict[str, str] = {
    "symptom": "what the writer's body did, such as pain, nausea or poor sleep",
    "food": "anything the writer ate, including a named meal",
    "drink": "anything the writer drank, including water and alcohol",
    "medication": "a drug or supplement the writer took for an effect",
}

#: The structural count the span family is evaluated and exported with. The
#: count head's own prediction is measured and reported, never obeyed: at count
#: zero the library returns no spans at all for the task, so an untrained
#: auxiliary head would suppress every item.
FIXED_COUNT = 1


#: An upper bound on one supplied description, so a prompt cannot silently
#: consume the whole window. The limit is this project's, not GLiNER2's.
MAX_DESCRIPTION = 400


class AdapterError(RecordError):
    """Safe to display. Never interpolate a note, a label or a description."""


@dataclass(frozen=True)
class Tagged:
    """One mention a tagger decoded, with the lowest token confidence in it."""

    kind: str
    state: str
    #: Window-relative code point offsets, before `locate` tightens them.
    start: int
    end: int
    score: float


@dataclass(frozen=True)
class Decode:
    """Decoded mentions beside what the label sequence cost to read.

    `repaired` counts positions where a continuation label did not continue
    anything, which a trained tagger can emit and which this decoder opens a
    mention on rather than dropping. `boundaries` counts the token positions
    that carry no text at all, the special tokens among them. Both are reported
    because a silent repair is a measurement a consumer cannot see.
    """

    mentions: tuple[Tagged, ...]
    repaired: int
    boundaries: int


def read_descriptions(data: bytes) -> dict[str, str]:
    """Read supplied label descriptions: one non-empty string per kind.

    The file is private input. Nothing read here is echoed, and a fault names
    the rule it broke rather than the value that broke it.
    """
    try:
        supplied = json.loads(data.decode("utf-8"))
    except ValueError, RecursionError:
        raise AdapterError("expected a UTF-8 JSON object of label descriptions") from None
    if not isinstance(supplied, dict) or supplied.keys() != KINDS:
        raise AdapterError("expected one description per kind, keyed by kind")
    for value in supplied.values():
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_DESCRIPTION:
            raise AdapterError("each description must be a short non-empty string")
    return {kind: supplied[kind] for kind in ORDERED_KINDS}


def decode_bio(
    labels: Sequence[int], scores: Sequence[float], marks: Sequence[tuple[int, int]]
) -> Decode:
    """Read one window's per-token labels back into window-relative mentions.

    `labels` index [the frozen 17](projections.py), `scores` hold each token's
    confidence in the label it was given, and `marks` are the offsets a fast
    tokenizer reported for that token. The three are positionwise.

    A token covering no characters is a boundary: a special token, or a piece a
    vocabulary emitted for nothing. It closes an open mention rather than being
    labeled, because a mention cannot span the model input's own frame, and it
    is counted so a consumer can see how many positions carried no text.

    A subword inherits the label of its own position, so a mention spans every
    subword between its first and last, whatever the word boundaries were.

    A continuation label that continues nothing — `I-` first, or after another
    kind or state — opens a mention and increments `repaired`. Dropping it
    instead would lose a mention a trained tagger really predicted, and
    relabeling the run would invent a boundary the model did not give.

    The score is the lowest token confidence inside the mention, as
    [the architecture](../docs/architecture.md#adapters) fixes.
    """
    if not len(labels) == len(scores) == len(marks):
        raise AdapterError("labels, scores and offsets must be positionwise")
    found: list[Tagged] = []
    repaired = boundaries = 0
    tag, start, stop, least = "", 0, 0, 1.0
    for label, score, (opens, closes) in zip(labels, scores, marks, strict=True):
        if not 0 <= label < len(TAGGER_LABELS):
            raise AdapterError("unknown tagger label")
        name = TAGGER_LABELS[label]
        empty = opens >= closes
        boundaries += empty
        current = "" if empty or name == OUTSIDE else name[2:]
        opening = name.startswith("B-") and not empty
        if current != tag or opening:
            if tag:
                kind, state = tag.rsplit("-", 1)
                found.append(Tagged(kind, state, start, stop, least))
            repaired += bool(current) and not opening
            tag, start, least = current, opens, 1.0
        if current:
            stop, least = closes, min(least, float(score))
    if tag:
        kind, state = tag.rsplit("-", 1)
        found.append(Tagged(kind, state, start, stop, least))
    return Decode(tuple(found), repaired, boundaries)


@dataclass(frozen=True)
class Drafts:
    """Window hits in original coordinates, beside the hits a reader refuses.

    `unreachable` counts decoded mentions that reach no word character at all,
    and `split` counts those whose edges cut a word. Both are rules
    [the reader](records.py) applies to a supplied pass, so an adapter that let
    them through would hand a consumer mentions the scorer silently drops.
    """

    hits: tuple[Prediction, ...]
    unreachable: int
    split: int


def place(window: Window, text: str, found: Iterable[tuple[Span, bool, float]]) -> Drafts:
    """Map window-relative mentions into the note, applying both reader rules.

    `locate` tightens each edge onto a word character, which is the first rule.
    The second — a span may not split a word — is not `locate`'s to enforce,
    because the cut path starts a piece mid-word by construction, so it is
    checked here and the mention is reported as refused rather than dropped.
    """
    hits: list[Prediction] = []
    unreachable = split = 0
    for span, had, score in found:
        try:
            start, end = locate(window, span.start, span.end, text)
        except RecordError:
            unreachable += 1
            continue
        if splits(text, start, end):
            split += 1
            continue
        hits.append(Prediction(Span(span.kind, start, end), had, score))
    return Drafts(tuple(hits), unreachable, split)


def tagger_drafts(window: Window, text: str, decode: Decode) -> Drafts:
    """Place one window's decoded tagger mentions, carrying the occurrence flag.

    An absent mention stays an absent mention. It is reported so the scorer can
    see what the model asserted, and `had=False` is never draft eligible, so an
    absence the tagger found cannot become a suggestion.
    """
    return place(
        window,
        text,
        (
            (Span(found.kind, found.start, found.end), found.state == "present", found.score)
            for found in decode.mentions
        ),
    )


def span_drafts(window: Window, text: str, found: Mapping[str, Sequence[object]]) -> Drafts:
    """Place one window's span-family entities, every one of them a positive.

    The span grid predicts a kind for a candidate span and has no cell for an
    occurrence, so this family can only ever assert that a mention is present.
    That is the structural loss [screening](../docs/screening.md) records, and
    it is why `span_targets` trains on positive mentions alone: an absence this
    family predicted would be an absence it had no way to represent.
    """
    return place(
        window,
        text,
        (
            (
                Span(kind, int(entity["start"]), int(entity["end"])),
                True,
                float(entity["confidence"]),
            )
            for kind, entities in found.items()
            if kind in KINDS
            for entity in entities
            if isinstance(entity, dict)
        ),
    )


@dataclass(frozen=True)
class Decision:
    """What one note's window hits become, stage by stage, in the adapter.

    The stages and their order are [the scorer's](../docs/protocol.md#stage-accounting):
    deduplication, confidence, conflicts, occurrence. Running them here means a
    consumer reading an adapter's output sees the same drafts the scorer would
    report for the same hits, and the fixture can record both.
    """

    merged: tuple[Prediction, ...]
    #: Ranges one pass asserted twice. The adapter drafts and suppresses
    #: nothing for them; the scorer queues them for private review.
    withheld: tuple[tuple[int, int], ...]
    drafts: tuple[Prediction, ...]


def decide(hits: Iterable[Prediction], threshold: float) -> Decision:
    """Collapse duplicate window hits, then apply the threshold and the claim.

    A phrase repeated with opposite meanings keeps one hit per occurrence,
    because a claim's identity is its range: `merge` collapses only an identical
    `(kind, start, end, had)`. A mention two windows disagree about survives
    merging and is withheld here instead of ranked, which is
    [the owner's approved rule](../docs/annotation.md#a-models-own-pass).
    """
    merged = merge(hits)
    confident = [hit for hit in merged if hit.score >= threshold]
    conflicted = contradictions(confident)
    drafts = [hit for hit in confident if hit.had and hit.span.range not in conflicted]
    return Decision(tuple(merged), tuple(sorted(conflicted)), tuple(drafts))


@dataclass(frozen=True)
class Representation:
    """Whether every accepted annotation has a representation, and what lost it.

    This is a question about **gold**, asked before any model exists. Nothing
    here is a prediction: the counts come from the projections in
    [`projections`](projections.py) and from the candidate's own token or word
    boundaries, and no claim object leaves this module. The four loss reasons
    partition the mentions that are not representable, so
    `representable + policy + boundary + width == mentions`.
    """

    notes: int
    #: Notes the 17 labels refuse whole, because one claim leaves the
    #: occurrence unavailable. Every mention in such a note counts under
    #: `policy`, which is what refusing the note means.
    refused: int
    mentions: int
    representable: int
    #: The projection drops the claim: an unavailable occurrence for a tagger,
    #: anything but a drafted mention for the span family.
    policy: int
    #: The vocabulary cannot name the range: no run of this tokenizer's tokens
    #: decodes back to it, or neither edge sits on a word the splitter yields.
    boundary: int
    #: Wider than the span grid, which has no slot for it at any threshold.
    width: int
    #: Tagger only: eligible ranges recovered from the projected labels.
    decoded: int | None = None
    #: Tagger only: representable ranges that cover more than one token, so the
    #: decoding had to carry a mention across subwords rather than name it with
    #: a single token.
    spanning: int | None = None


def _token_label(labels: Sequence[str], first: int, stop: int) -> str:
    """The label one token carries, from the code point labels underneath it.

    A token keeps a mention's beginning only where the mention begins inside
    it, so a token that merely carries the space before a word continues
    nothing. A subword inherits the continuation label of its own positions,
    which is what lets a mention span several of them.
    """
    inside = [label for label in labels[first:stop] if label != OUTSIDE]
    for label in inside:
        if label.startswith("B-"):
            return label
    return inside[0] if inside else OUTSIDE


def tagger_representation(notes: Mapping[str, Note], marks: Offsets) -> Representation:
    """Can the 17 labels, on this tokenizer's boundaries, carry every claim?

    `marks` is the candidate's own offset callback. For each note the claims are
    projected to code point labels, pushed onto the tokens those offsets
    describe, decoded back and placed in the note's coordinates — the whole
    round trip an adapter would run, with gold standing in for a forward pass.
    The confidence is a constant one because gold carries none, and the decoded
    claims are counted and discarded rather than returned.
    """
    notes_seen = refused = mentions = representable = policy = boundary = 0
    decoded = spanning = 0
    for note in notes.values():
        notes_seen += 1
        mentions += len(note.events)
        if unexpressible(note, "tagger"):
            # The tagger rejects the whole note, so no mention in it survives.
            refused += 1
            policy += len(note.events)
            continue
        found = marks(note.text)
        pane = Window(0, len(note.text), len(found), False)
        labels = tagger_labels(note)
        read = decode_bio(
            [TAGGER_LABELS.index(_token_label(labels, first, stop)) for first, stop in found],
            [1.0] * len(found),
            found,
        )
        back = {
            (hit.span.kind, hit.span.range, hit.had)
            for hit in tagger_drafts(pane, note.text, read).hits
        }
        decoded += len(back & {(span.kind, span.range, had) for span, had in note.mentions.items()})
        named = sum(recovers(pane, note.text, marks, span.range) for span in note.mentions)
        representable += named
        boundary += len(note.events) - named
        spanning += sum(
            sum(first < span.end and span.start < stop for first, stop in found) > 1
            for span in note.mentions
        )
    return Representation(
        notes_seen, refused, mentions, representable, policy, boundary, 0, decoded, spanning
    )


def span_representation(
    notes: Mapping[str, Note], words: Callable[[str], list[tuple[int, int]]], max_width: int
) -> Representation:
    """Can the span grid, on this splitter's words, carry every drafted mention?

    The grid scores runs of at most `max_width` words, so a mention has to sit
    on word edges and fit the width. Everything the family drops first is
    reported as policy loss, which for this family is every claim that is not a
    drafted mention.
    """
    notes_seen = mentions = representable = policy = boundary = width = 0
    for note in notes.values():
        notes_seen += 1
        mentions += len(note.events)
        family = span_targets(note)
        policy += len(family.lost)
        counted = coverage(
            words(note.text),
            [span for kind in ORDERED_KINDS for span in family.targets[kind]],
            max_width,
        )
        representable += counted.representable
        boundary += counted.unaligned
        width += counted.too_wide
    return Representation(notes_seen, 0, mentions, representable, policy, boundary, width)
