"""Project gold mentions onto both candidate families under annotation guide v2.

Both vocabularies are fixed by the candidates, not by the policy, so a claim
either fits one or is reported as lost. Neither projection edits a claim to make
it fit, and a claim neither can carry costs that mention rather than the note it
sits in. See [the policy](../docs/annotation.md#what-a-projection-cannot-express).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .records import Claim, Note, RecordError, Span, disjoint

POLICY_VERSION = "2.0.0"
ORDERED_KINDS: tuple[str, ...] = ("symptom", "food", "drink", "medication")
OUTSIDE = "O"
TAGGER_LABELS: tuple[str, ...] = (
    OUTSIDE,
    *(
        f"{prefix}-{kind}-{state}"
        for kind in ORDERED_KINDS
        for state in ("present", "absent")
        for prefix in ("B", "I")
    ),
)


class PendingDraft(RecordError):
    """No approved policy says what a family should learn at this claim.

    Distinct from the error unrepresentable gold raises, so a caller can tell an
    unruled claim from gold it could not read without matching on a message. An
    adapter catching both alike reports invalid gold as a policy loss.
    """


@dataclass(frozen=True)
class SpanFamily:
    """What the span family learns from one note, beside what it could not carry.

    Reported together, so no caller reads the targets without the loss. Empty
    targets with nothing lost is a note with nothing to draft, and empty targets
    with a nonempty `lost` is a note this family cannot represent at all.
    """

    targets: dict[str, list[tuple[int, int]]]
    lost: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class TaggerFamily:
    """Code point labels, the occurrences they encode and the ranges they omit."""

    labels: list[str]
    targets: dict[Span, bool]
    lost: tuple[tuple[int, int], ...]


def _ordered(note: Note) -> list[tuple[Span, Claim]]:
    """Reject invalid gold before either family drops or refuses any claim."""
    disjoint(note.events)
    return sorted(note.events.items(), key=lambda item: item[0].start)


def tagger_targets(note: Note) -> TaggerFamily:
    """Only a pending decision refuses the whole note. Lost ranges stay outside."""
    labels = [OUTSIDE] * len(note.text)
    targets = {}
    lost = []
    for span, claim in _ordered(note):
        if not claim.settled:
            raise PendingDraft("the tagger labels cannot express a pending draft decision")
        had = claim.occurred
        if had is None:
            lost.append(span.range)
            continue
        targets[span] = had
        state = "present" if had else "absent"
        labels[span.start] = f"B-{span.kind}-{state}"
        labels[span.start + 1 : span.end] = [f"I-{span.kind}-{state}"] * (span.end - span.start - 1)
    return TaggerFamily(labels, targets, tuple(lost))


def decode_tagger(labels: Sequence[str]) -> dict[Span, bool]:
    """Decode tagger labels in original coordinates with an exclusive end.

    This is the round trip inverse only. Issue 3 owns decoding a model's tokens,
    including the lowest-confidence rule in docs/architecture.md.
    """
    mentions: dict[Span, bool] = {}
    open_tag, start = "", 0
    for index, label in enumerate([*labels, OUTSIDE]):
        if label not in TAGGER_LABELS:
            raise RecordError("unknown tagger label")
        tag = "" if label == OUTSIDE else label[2:]
        if tag != open_tag or label.startswith("B-"):
            if open_tag:
                kind, state = open_tag.rsplit("-", 1)
                mentions[Span(kind, start, index)] = state == "present"
            open_tag, start = tag, index
    return mentions


def span_targets(note: Note) -> SpanFamily:
    """Span models learn only eligible positive ranges grouped by kind."""
    targets: dict[str, list[tuple[int, int]]] = {kind: [] for kind in ORDERED_KINDS}
    lost = []
    for span, claim in _ordered(note):
        if claim.drafted:
            targets[span.kind].append(span.range)
        else:
            lost.append(span.range)
    return SpanFamily(targets, tuple(lost))
