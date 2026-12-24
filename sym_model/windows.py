"""Split a note into token windows and map decoded positions back to the original.

Offsets everywhere are zero-based Python code point indices with an exclusive
end, matching `docs/protocol.md`. Nothing in this module normalizes, trims or
re-encodes the note: every window is a verbatim slice of the text it was given.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from itertools import chain

from .records import RecordError, word

# Offsets of each token in a string, as a fast tokenizer's `offset_mapping`
# reports them with `add_special_tokens=False`.
type Offsets = Callable[[str], list[tuple[int, int]]]

# A sentence ends at a terminator with its trailing quotes and spaces, or at a
# line break. Every character stays inside exactly one sentence.
_END = re.compile(r"[.!?…]+[\"'”’)\]]*[^\S\n]*|\n+")

#: Tokens repeated from the previous piece when an oversize sentence is cut. A
#: mention crossing a cut keeps at most this many tokens on the near side, so
#: one of at most `CUT_OVERLAP + 1` tokens stays whole inside a single piece.
#: Capped at a quarter of the window: at a 6-token budget the repeat is 1.
CUT_OVERLAP = 4


@dataclass(frozen=True)
class Window:
    """A verbatim `text[start:end]` slice that fits one forward pass."""

    start: int
    end: int
    tokens: int
    #: True when an oversize sentence was cut. A mention longer than
    #: `CUT_OVERLAP` tokens can still straddle two pieces of such a sentence.
    cut: bool


def budget(window: int, *, special: int, schema: int = 0) -> int:
    """Content tokens left in `window` positions after fixed overhead."""
    if special < 0 or schema < 0 or window - special - schema < 1:
        raise RecordError("overhead leaves no room for note tokens")
    return window - special - schema


def sentences(text: str) -> list[tuple[int, int]]:
    """Partition the text into consecutive sentence spans covering every character."""
    spans, start = [], 0
    for match in _END.finditer(text):
        if match.end() > start:
            spans.append((start, match.end()))
            start = match.end()
    if start < len(text):
        spans.append((start, len(text)))
    return spans


def _cut(
    text: str, offsets: Offsets, limit: int, start: int, end: int
) -> list[tuple[int, int, int]]:
    """Cut one oversize sentence into pieces that each fit `limit` on their own.

    A piece after the first begins mid-word, and a SentencePiece model with
    `add_dummy_prefix` prepends a marker to such a fragment, so a piece costs
    more tokens standing alone than it did inside the sentence. Boundaries are
    therefore taken from the remaining text's own encoding rather than from one
    tokenization of the whole sentence, which is what overflowed the budget.
    The raise is a backstop for a budget too small for one marked token; raising
    beats handing back a window that inference would quietly truncate.
    """
    pieces, first = [], start
    while first < end:
        marks = offsets(text[first:end])
        if len(marks) <= limit:
            pieces.append((first, end, len(marks)))
            break
        # Look for a token boundary whose prefix fits standing alone. Nothing
        # requires a callback to charge a longer prefix more: two marks can
        # share a character, and encoding a longer prefix can merge tokens the
        # shorter one split. Try the mark at the budget first, then shorter
        # prefixes, then longer ones up to and including the last mark, whose
        # end need not reach the end of the text: trailing whitespace belongs to
        # no token under this contract. Raise only when no boundary works.
        for take in chain(range(limit, 0, -1), range(limit + 1, len(marks) + 1)):
            # A zero-width marker must not stall the cut, so a piece spans a character.
            stop = first + max(marks[take - 1][1], 1)
            size = len(offsets(text[first:stop]))
            if size <= limit:
                break
        else:
            raise RecordError("no token boundary splits this sentence within the budget")
        pieces.append((first, stop, size))
        # Step back so a mention across the cut stays whole once, then insist the
        # cut moves: repeated or zero-width ends can leave `back` pointing at or
        # before `first`, and the sentence would never be consumed.
        back = max(1, take - min(CUT_OVERLAP, limit // 4))
        resume = first + marks[back - 1][1] if back < take else stop
        first = resume if resume > first else stop
    return pieces


def _units(text: str, offsets: Offsets, limit: int) -> list[tuple[int, int, int, bool]]:
    """Sentences, with any sentence longer than a whole window cut into pieces.

    Each unit carries the cost of encoding it on its own, which is what the
    packing starts from. For the vocabularies here a unit costs no more in
    company than alone, so the sum is usually an upper bound, but nothing
    requires that of a callback and `windows` does not rely on it.
    """
    units = []
    for start, end in sentences(text):
        tokens = len(offsets(text[start:end]))
        if tokens <= limit:
            units.append((start, end, tokens, False))
        else:
            units += [(a, b, size, True) for a, b, size in _cut(text, offsets, limit, start, end)]
    return units


def windows(text: str, offsets: Offsets, limit: int) -> list[Window]:
    """Pack sentences into windows of at most `limit` tokens, sharing one sentence.

    Consecutive windows overlap by their boundary sentence so a mention near a
    break is seen whole at least once. Callers must merge the duplicate hits.
    Every returned window is sized by its own slice and holds at most `limit`.

    Summing the units only bounds the pack when assembling text cannot cost more
    than its parts. A callback that charges a separator, or that drops trailing
    whitespace a unit was paying for, breaks that, so the assembled slice is
    measured and the pack is shortened until the measurement itself fits. A pack
    of one unit always fits, because `_units` sized every unit on its own.
    """
    if limit < 1:
        raise RecordError("window limit must be positive")
    units = _units(text, offsets, limit)
    packed: list[Window] = []
    first = 0
    while first < len(units):
        last, total = first, 0
        while last < len(units) and (last == first or total + units[last][2] <= limit):
            total += units[last][2]
            last += 1
        tokens = len(offsets(text[units[first][0] : units[last - 1][1]]))
        while tokens > limit and last - 1 > first:
            last -= 1
            tokens = len(offsets(text[units[first][0] : units[last - 1][1]]))
        if tokens > limit:
            raise RecordError("a window does not fit the budget on its own")
        cut = any(unit[3] for unit in units[first:last])
        packed.append(Window(units[first][0], units[last - 1][1], tokens, cut))
        if last >= len(units):
            break
        first = last - 1 if last - 1 > first else last
    return packed


def locate(window: Window, start: int, end: int, text: str) -> tuple[int, int]:
    """Translate a window-relative character span into original note coordinates.

    SentencePiece tokens carry their leading space and a token may trail into
    punctuation, so both decoded edges are tightened onto word characters, the
    rule the reader enforces. The note is never normalized, trimmed or folded.
    """
    first, stop = window.start + start, window.start + end
    if not 0 <= start < end or stop > window.end:
        raise RecordError("decoded span falls outside its window")
    while first < stop and not word(text[first]):
        first += 1
    while stop > first and not word(text[stop - 1]):
        stop -= 1
    if first == stop:
        raise RecordError("decoded span covers no word characters")
    return first, stop


def recovers(window: Window, text: str, offsets: Offsets, span: tuple[int, int]) -> bool:
    """Whether some run of this window's tokens decodes back to exactly `span`.

    This is the question a consumer asks of a window before trusting it to hold
    a mention: a span straddling a cut answers False from every window.
    """
    marks = offsets(text[window.start : window.end])
    for first, (opens, _) in enumerate(marks):
        if window.start + opens > span[0]:
            break  # Later tokens begin past the mention and can only overshoot.
        for last in range(first, len(marks)):
            try:
                found = locate(window, marks[first][0], marks[last][1], text)
            except RecordError:
                break
            if found == span:
                return True
            if found[1] >= span[1]:
                break  # Widening the run further only overshoots the end.
    return False
