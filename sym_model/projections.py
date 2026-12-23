"""Project gold mentions onto both candidate families under annotation guide v1.

Both vocabularies are fixed by the candidates, not by the policy, so a claim
either fits one or is reported as lost. Neither projection edits a claim to make
it fit.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .records import Claim, Note, RecordError, Span, disjoint

POLICY_VERSION = "1.1.0"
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


FAMILIES = ("tagger", "span")


@dataclass(frozen=True)
class SpanFamily:
    """What the span family learns from one note, beside what it could not carry.

    Reported together, so no caller reads the targets without the loss. Empty
    targets with nothing lost is a note with nothing to draft, and empty targets
    with a nonempty `lost` is a note this family cannot represent at all.
    """

    targets: dict[str, list[tuple[int, int]]]
    lost: tuple[tuple[int, int], ...]


def unexpressible(note: Note, family: str) -> tuple[tuple[int, int], ...]:
    """Mention ranges a family's vocabulary cannot carry at all, in offset order.

    A tagger has no label for an occurrence the note leaves unavailable. The span
    family keeps positives only, so every other claim is dropped. Either way the
    loss is reported from the gold, which still holds the claim, rather than
    taken by overwriting it. Collapsing the reason behind an absence is lossy
    too, but the mention survives as absent, so it is not listed here. See
    [the policy](../docs/annotation.md#what-a-projection-cannot-express).

    Gold two mentions of which share a code point is refused here as the reader
    refuses it, so neither family can be asked what it would do with input the
    other family's adapter rejects.
    """
    if family not in FAMILIES:
        raise RecordError("unknown model family")
    disjoint(note.events)

    def lost(claim: Claim) -> bool:
        return claim.occurred is None if family == "tagger" else claim.drafted is not True

    return tuple(sorted(span.range for span, claim in note.events.items() if lost(claim)))


def tagger_labels(note: Note) -> list[str]:
    """One label per original code point.

    Disjoint gold keeps this total, and a hand-built Note that overlaps is
    refused here exactly as the reader refuses it, rather than one mention
    overwriting another's labels. A claim the 17 labels cannot express is
    refused too, rather than labeled `absent` for a writer who never said so.
    """
    if unexpressible(note, "tagger"):
        raise RecordError("the tagger labels cannot express an unavailable occurrence")
    labels = [OUTSIDE] * len(note.text)
    for span, had in note.mentions.items():
        state = "present" if had else "absent"
        labels[span.start] = f"B-{span.kind}-{state}"
        labels[span.start + 1 : span.end] = [f"I-{span.kind}-{state}"] * (span.end - span.start - 1)
    return labels


def decode_tagger(labels: Sequence[str]) -> dict[Span, bool]:
    """Invert tagger_labels in original coordinates with an exclusive end.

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
    """Span models learn drafted mentions, so nothing else survives this family.

    The loss is by design and travels with the targets rather than waiting for a
    caller to ask for it separately. Overlapping gold is refused here as the
    reader and the tagger adapter refuse it. Targets are ordered by start so a
    training run does not inherit gold file order.
    """
    lost = unexpressible(note, "span")
    targets: dict[str, list[tuple[int, int]]] = {kind: [] for kind in ORDERED_KINDS}
    for span in sorted(note.events, key=lambda span: span.start):
        if note.events[span].drafted:
            targets[span.kind].append(span.range)
    return SpanFamily(targets, lost)
