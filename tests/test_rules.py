import unittest

from sym_model.records import Prediction, Span
from sym_model.rules import LEXICON, context, kinds, observe

#: One invented note per rule, with the mentions that survive both rule stages
#: and the abstentions the matcher reported, as `kind text` pairs.
CASES: tuple[tuple[str, str, tuple[str, ...], int], ...] = (
    # Defect: a dictionary that drafts whatever it matches. Each case removes a
    # claim for a different reason, and the kept column is what stops a rule
    # from quietly removing everything.
    ("an absence in the same clause", "Tea, no toast.", ("drink Tea",), 0),
    ("a cue cannot cross a clause boundary", "No toast. Tea.", ("drink Tea",), 0),
    ("an occurrence put off to later", "Tea now, porridge tomorrow.", ("drink Tea",), 0),
    ("another person or a pet", "My mum had coffee. The cat had water.", (), 0),
    ("a quoted instruction", 'It says "take ibuprofen with water".', (), 0),
    ("a correction retracts the same kind earlier", "Rice. Actually soup.", ("food soup",), 0),
    # The correction rule reads kinds, not words: a drink is untouched by a
    # food correction, so it cannot retract the whole note.
    ("a correction spares another kind", "Tea. Actually soup.", ("drink Tea", "food soup"), 0),
    ("an object is not an event", "The tea towel, then ibuprofen.", ("medication ibuprofen",), 0),
    ("a note with nothing in the lexicon", "Quiet day.", (), 0),
    # A term inside a longer word is not a mention, which the overlap pass alone
    # would not catch: nothing here is nested inside a kept match.
    ("a term inside a longer word", "Teaching all day.", (), 0),
    # Lowercasing is not length-preserving, so an offset taken from a lowered
    # copy names a different character. U+0130 lowercases to two code points.
    ("an offset survives an expanding lowercase", "\u0130 tea.", ("drink tea",), 0),
    ("and the object rule still sees it", "\u0130 tea towel.", (), 0),
    # Longest match wins, so the `ache` inside `headache` is not a second
    # mention, and a term with two kinds is abstained on rather than guessed.
    ("the longest match wins", "A headache, then ginger.", ("symptom headache",), 1),
    # And the cost of the same decision: hedged *consumption* is not an absence,
    # so no cue in this lexicon withholds it and the draft survives as a wrong
    # item under `uncertain_items`. An uncertainty cue belongs to issue 24.
    (
        "a hedge is no absence cue, so the rules keep it",
        "Can't remember if I had tea.",
        ("drink tea",),
        0,
    ),
)


class RulesTest(unittest.TestCase):
    def test_the_guide_symptom_examples_survive_the_real_context_rules(self) -> None:
        # The guide's own worked text. `shaky` is not in the lexicon, so the
        # rules are given the claim a dictionary would hand them. Defect this
        # kills: a context rule reading a hedge as an absence and dropping the
        # one symptom the guide calls eligible. The third row is the one that
        # bites — in the guide's text the comma puts `I think` outside the
        # clause read for `shaky`, so an "I think" absence cue would survive the
        # first row while suppressing a hedge that shares the clause.
        for text, at, kept in (
            ("Felt a bit shaky, I think.", (11, 16), True),
            ("Worried I'll get shaky tomorrow.", (17, 22), False),
            ("I think I felt shaky.", (15, 20), True),
        ):
            claim = Prediction(Span("symptom", *at), True, 0.9)
            with self.subTest(text[:12]):
                self.assertEqual(text[at[0] : at[1]].lower(), "shaky")
                self.assertEqual(context(text, [claim]), [claim] if kept else [])

    def test_the_matcher_and_rules_draft_only_what_the_note_supports(self) -> None:
        for name, text, expected, abstentions in CASES:
            with self.subTest(name):
                claims, abstained = observe(text)
                kept = kinds(text, context(text, claims))
                self.assertEqual(
                    tuple(f"{c.span.kind} {text[c.span.start : c.span.end]}" for c in kept),
                    expected,
                )
                self.assertEqual(abstained, abstentions)
                # Every match is a whole mention the lexicon knows, scored by it,
                # and asserted present: the rules remove, they never relabel. The
                # lookup is also the offset check — a span taken from a lowered
                # copy slices something the lexicon does not hold.
                for claim in claims:
                    body = text[claim.span.start : claim.span.end].lower()
                    self.assertEqual(LEXICON[body][1], claim.score)
                    self.assertIn(claim.span.kind, LEXICON[body][0])
                    self.assertTrue(claim.had)
                self.assertEqual([c for c in claims if c in kept], list(kept))
