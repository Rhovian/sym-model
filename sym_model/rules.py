"""A deterministic lexicon, matcher and context rules, versioned apart from any model.

Nothing here reads gold, a model or a sealed input. The matcher sees note text
only, and every term and cue is invented for this public project, so no
dictionary is derived from held-out material. The rules baseline runs all of
this end to end; a raw pass of model predictions runs the same `context` and
`kinds` stages, so one implementation stands behind both sets of numbers.

The division of labour is deliberate. A dictionary knows presence and nothing
else, so `observe` asserts every match happened and the context rules are what
withhold a match the note's own words contradict. Both rule stages only ever
remove a claim: neither can add a draft, revive one an earlier stage withheld,
or change the kind of one that survives.
"""

import re
from collections.abc import Iterable

from .records import Prediction, Span, word

#: The lexicon version, moved by hand whenever a term, kind or confidence below
#: changes. It is independent of the schema and of any model revision.
LEXICON_VERSION = "0.1.0"
# Term, lowercase, mapped to the kinds it can carry and the dictionary's
# confidence in it. A term carrying more than one kind is an abstention: no rule
# here can choose between them, so the matcher emits nothing for it rather than
# guessing, and the cost shows as a missed item. A low confidence is a term that
# names an event vaguely, so the threshold can trade it away.
LEXICON: dict[str, tuple[tuple[str, ...], float]] = {
    "tea": (("drink",), 0.95),
    "coffee": (("drink",), 0.95),
    "water": (("drink",), 0.90),
    "juice": (("drink",), 0.90),
    "toast": (("food",), 0.95),
    "rice": (("food",), 0.95),
    "soup": (("food",), 0.90),
    "porridge": (("food",), 0.90),
    "ibuprofen": (("medication",), 0.95),
    "paracetamol": (("medication",), 0.95),
    "vitamin d": (("medication",), 0.85),
    "headache": (("symptom",), 0.95),
    "nausea": (("symptom",), 0.90),
    "cramp": (("symptom",), 0.85),
    # Vague on its own: "ache" names a symptom without saying which, so a run at
    # a higher threshold trades it away. The longest match wins, so the "ache"
    # inside "headache" is never a second mention.
    "ache": (("symptom",), 0.60),
    # Both kinds are real for this word, which is what an abstention is for.
    "ginger": (("food", "medication"), 0.80),
}
# Cues that show an item did not reach the writer, read over the clause the
# mention sits in. Each tuple is data the context digest covers.
ABSENCE_CUES = ("no", "not", "without", "skipped", "skip", "skipping", "didn't", "never")
DELAY_CUES = ("tomorrow", "later", "tonight", "planning", "plan", "will have", "going to")
#: Another person or a pet had it, so it was never the writer's event.
SUBJECT_CUES = ("she", "he", "they", "her", "his", "mum", "dad", "the cat", "the dog")
#: A clause that retracts what an earlier clause of the same kind claimed.
CORRECTION_CUES = ("actually", "correction", "scratch that", "i meant")
#: An object, not an event: a lexicon term inside one of these names a thing.
OBJECT_PHRASES = ("tea towel", "medicine cabinet", "food diary", "water bottle")
#: Where one clause ends and the next begins.
_CLAUSE = re.compile(r"[.,;:!?\n]")


def _cues(terms: Iterable[str]) -> re.Pattern[str]:
    """Match any cue on word boundaries, so `skip` never fires inside `skipper`.

    Case-insensitive against the original text, never a lowercased copy, which is
    not length-preserving and would shift every offset taken from it.
    """
    longest = "|".join(sorted(terms, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{longest})(?!\w)", re.IGNORECASE)


_ABSENCE, _DELAY, _SUBJECT = _cues(ABSENCE_CUES), _cues(DELAY_CUES), _cues(SUBJECT_CUES)
_CORRECTION, _OBJECTS = _cues(CORRECTION_CUES), _cues(OBJECT_PHRASES)
#: Longest first, so ordered alternation prefers `headache` over `ache`, and one
#: group each, so a match names its term without case-mapping the matched text.
_TERMS = tuple(sorted(LEXICON, key=len, reverse=True))
_MATCH = re.compile("|".join(f"({re.escape(term)})" for term in _TERMS), re.IGNORECASE)


def observe(text: str) -> tuple[list[Prediction], int]:
    """Every lexicon term in one note, by offsets, beside the abstention count.

    Case-insensitive over the original text, so every offset names the character
    it was found at; ordered alternation and non-overlapping `finditer` give
    longest-match-wins, so `headache` beats the `ache` inside it. Both edges use
    `records.word`, the reader's own definition, which counts a combining mark
    as part of a word: `tea` inside `Teaching` is no mention. A term with more
    than one kind is abstained on and consumes its mention in doing so.

    Every claim is positive: a dictionary observes a word, not an absence. The
    context rules below withhold one the note contradicts.
    """
    claims: list[Prediction] = []
    abstained = 0
    for found in _MATCH.finditer(text):
        start, end = found.span()
        before, after = start and word(text[start - 1]), end < len(text) and word(text[end])
        if before or after:
            continue
        assert found.lastindex is not None
        kinds, score = LEXICON[_TERMS[found.lastindex - 1]]
        if len(kinds) > 1:
            abstained += 1
        else:
            claims.append(Prediction(Span(kinds[0], start, end), True, score))
    return claims, abstained


def _clauses(text: str) -> list[tuple[int, int]]:
    """The note's clauses, as half-open ranges over the original coordinates."""
    cuts = [0, *(found.end() for found in _CLAUSE.finditer(text)), len(text)]
    return [(left, right) for left, right in zip(cuts, cuts[1:], strict=False) if left < right]


def _within(text: str, claims: Iterable[Prediction]) -> list[tuple[Prediction, int]]:
    """Each claim beside the ordinal of the clause its mention starts in."""
    bounds = _clauses(text)

    def holds(claim: Prediction) -> int:
        # The first clause starts at 0, so every mention sits in exactly one.
        return max(i for i, (left, _) in enumerate(bounds) if left <= claim.span.start)

    return [(claim, holds(claim)) for claim in claims]


def context(text: str, claims: Iterable[Prediction]) -> list[Prediction]:
    """Withhold a claim the note's own words say did not reach the writer.

    Four rules, each read over the clause holding the mention, so a cue in a
    neighbouring clause cannot reach across a comma or a full stop: an absence
    or a skip, an occurrence the writer put off to later, an item another person
    or a pet had, and a mention inside a quoted instruction, which is text the
    writer copied rather than a report of their own day. A fifth reads the note
    as a whole: a later clause that corrects itself retracts the claims of the
    same kind the clauses before it made.
    """
    placed = _within(text, claims)
    bounds = _clauses(text)
    corrections = {
        index: {claim.span.kind for claim, where in placed if where == index}
        for index, (left, right) in enumerate(bounds)
        if _CORRECTION.search(text[left:right])
    }
    kept: list[Prediction] = []
    for claim, index in placed:
        left, right = bounds[index]
        clause = text[left:right]
        # An odd number of quote marks before the mention puts it inside a quote.
        if text.count('"', 0, claim.span.start) % 2:
            continue
        if _ABSENCE.search(clause) or _DELAY.search(clause) or _SUBJECT.search(clause):
            continue
        if any(later > index and claim.span.kind in kinds for later, kinds in corrections.items()):
            continue
        kept.append(claim)
    return kept


def kinds(text: str, claims: Iterable[Prediction]) -> list[Prediction]:
    """Withhold a claim whose kind the surrounding words contradict.

    A lexicon term inside an object phrase names a thing rather than an event,
    so the kind it was matched under cannot be right at those offsets. The rule
    removes the claim rather than relabelling it: nothing here knows what the
    writer meant instead.
    """
    objects = [found.span() for found in _OBJECTS.finditer(text)]

    def inside(claim: Prediction) -> bool:
        span = claim.span
        return any(left <= span.start and span.end <= right for left, right in objects)

    return [claim for claim in claims if not inside(claim)]
