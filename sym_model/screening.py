"""Measure whether a candidate's span grid can represent a labelled mention at all.

Screening-only. A span-extraction candidate scores a fixed grid of candidate
spans: every run of at most ``max_width`` *words* starting at each word. A
mention the grid cannot name is unreachable at any threshold, so grid coverage
bounds recall before any training. Taggers label each word independently and
have no such bound.

The word boundaries come from the candidate's own splitter; this module never
splits text. Pass offsets from :func:`gliner2_word_offsets` to reproduce the
pinned GLiNER2 checkpoints, whose ``whitespace`` splitter trained the public
weights (``gliner2.models.base.set_word_splitter``). Keeping the split out of
here is what lets the arithmetic be tested without the optional ML extra.
``max_width`` goes unvalidated: it only ever arrives from a gliner2 config, and
``gliner2.configuration`` already rejects a non-positive ``span_head`` width.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

__all__ = ["Coverage", "coverage", "gliner2_word_offsets"]


@dataclass(frozen=True)
class Coverage:
    """Counts of mentions a grid can and cannot name. Reasons never overlap."""

    total: int
    representable: int
    unaligned: int
    too_wide: int
    malformed: int

    @property
    def ceiling(self) -> float | None:
        """Best recall the grid permits, or ``None`` when nothing was counted."""
        if self.total == 0:
            return None
        return self.representable / self.total


def coverage(
    words: Sequence[tuple[int, int]],
    spans: Iterable[tuple[int, int]],
    max_width: int,
) -> Coverage:
    """Count which ``spans`` a width-``max_width`` word grid over ``words`` names.

    ``words`` are ``(start, end)`` character offsets with exclusive ends, in
    order. ``spans`` are mention offsets in the same coordinates. A span is
    representable when both edges fall on word edges and it covers at most
    ``max_width`` words; a span failing both is counted as ``unaligned`` only,
    because aligning it is the prerequisite for widening the grid. An inverted
    span is ``malformed``, kept out of the grid's tallies: the reader rejects
    ``start >= end`` upstream, so it indicts the input, not the grid.
    """
    starts = {start: index for index, (start, _) in enumerate(words)}
    ends = {end: index for index, (_, end) in enumerate(words)}
    total = representable = unaligned = too_wide = malformed = 0
    for start, end in spans:
        total += 1
        if start >= end:
            malformed += 1
            continue
        first, last = starts.get(start), ends.get(end)
        if first is None or last is None or last < first:
            unaligned += 1
        elif last - first + 1 > max_width:
            too_wide += 1
        else:
            representable += 1
    return Coverage(total, representable, unaligned, too_wide, malformed)


def gliner2_word_offsets(text: str, splitter: str = "whitespace") -> list[tuple[int, int]]:
    """Word offsets from the pinned ``gliner2`` splitter. Needs the ``ml`` extra."""
    from gliner2.processing.word_splitter import resolve_word_splitter

    split = resolve_word_splitter(splitter)
    return [(start, end) for _, start, end in split(text, False)]
