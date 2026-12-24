import unittest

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
    # Longest match wins, so the `ache` inside `headache` is not a second
    # mention, and a term with two kinds is abstained on rather than guessed.
    ("the longest match wins", "A headache, then ginger.", ("symptom headache",), 1),
)


class RulesTest(unittest.TestCase):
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
                # and asserted present: the rules remove, they never relabel.
                for claim in claims:
                    body = text[claim.span.start : claim.span.end].lower()
                    self.assertEqual(LEXICON[body][1], claim.score)
                    self.assertIn(claim.span.kind, LEXICON[body][0])
                    self.assertTrue(claim.had)
                self.assertEqual([c for c in claims if c in kept], list(kept))
