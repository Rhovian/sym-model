"""Project gold mentions onto both candidate families under annotation guide v1."""

from collections.abc import Sequence

from .records import Note, RecordError, Span

POLICY_VERSION = "1.0.0"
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


def tagger_labels(note: Note) -> list[str]:
    """One label per original code point.

    Disjoint gold keeps this total. A hand-built Note that overlaps is silently
    flattened here, so build gold through read_notes, which rejects overlap.
    """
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


def span_targets(note: Note) -> dict[str, list[tuple[int, int]]]:
    """Span models learn positive mentions, so absent mentions do not survive this family.

    Targets are ordered by start so a training run does not inherit gold file order.
    """
    targets: dict[str, list[tuple[int, int]]] = {kind: [] for kind in ORDERED_KINDS}
    for span in sorted(note.mentions, key=lambda span: span.start):
        if note.mentions[span]:
            targets[span.kind].append((span.start, span.end))
    return targets
