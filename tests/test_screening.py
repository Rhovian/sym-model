import unittest
from dataclasses import fields
from importlib.util import find_spec

from sym_model.screening import Coverage, coverage, gliner2_word_offsets

# Only a missing ml extra may disable the reproduction test. Anything else the
# pinned splitter does -- a changed signature or yield shape -- must surface as
# a failure, so the probe tests for the package and nothing more.
HAS_GLINER2 = find_spec("gliner2") is not None

# Invented cases from the shared fixture contract. Offsets are Python string
# indices with an exclusive end. Word offsets are what the pinned GLiNER2
# whitespace splitter yields: punctuation is its own word, so "Tea" and
# "chest pain" both land on word edges.
PLAIN_WORDS = [(0, 3), (3, 4), (5, 7), (8, 13), (14, 18), (18, 19)]
SKIPPED_WORDS = [
    (0, 1),
    (2, 9),
    (10, 13),
    (13, 14),
    (15, 22),
    (23, 25),
    (25, 26),
    (27, 31),
    (32, 35),
    (36, 39),
]
# A hyphen-joined run is one word to that splitter, so an inner mention has no
# grid slot even though it is a character substring: "sugar-free yoghurt".
JOINED_WORDS = [(0, 10), (11, 18)]

# The two notes carrying the distinct failure modes, named so the assertions
# below do not depend on their position in FIXTURE.
HYPHEN_NOTE = "Only the sugar-free part agreed with me."
WIDE_MENTION = "slow roasted lamb shoulder with garlic, rosemary and new potatoes"
WIDE_NOTE = f"Dinner was {WIDE_MENTION}."

# The notes behind the coverage figures in docs/screening.md. Mentions are
# (substring, nth occurrence) so the offsets are computed, not hand-counted.
FIXTURE: list[tuple[str, list[tuple[str, int]]]] = [
    ("Tea, no chest pain.", [("Tea", 0), ("chest pain", 0)]),
    ("I planned tea, skipped it, then had tea", [("tea", 0), ("tea", 1)]),
    ("Had the sugar-free yoghurt.", [("sugar-free yoghurt", 0)]),
    (HYPHEN_NOTE, [("sugar", 0)]),
    ("\U0001f35a Ate rice.", [("rice", 0)]),
    ("Took 500mg paracetamol at noon.", [("paracetamol", 0)]),
    (
        "Dull ache behind my right shoulder blade that would not settle all evening.",
        [("Dull ache behind my right shoulder blade", 0)],
    ),
    (
        "Breakfast was scrambled eggs with smoked salmon, sourdough toast and black coffee.",
        [("scrambled eggs with smoked salmon", 0), ("sourdough toast", 0), ("black coffee", 0)],
    ),
    ("No nausea.", [("nausea", 0)]),
    ("She said her migraine was bad; mine was fine.", [("migraine", 0)]),
    (WIDE_NOTE, [(WIDE_MENTION, 0)]),
    (
        "Drank a litre of sparkling elderflower and lime cordial over the afternoon.",
        [("sparkling elderflower and lime cordial", 0)],
    ),
]


def _offsets(text: str, substring: str, nth: int) -> tuple[int, int]:
    start = -1
    for _ in range(nth + 1):
        start = text.index(substring, start + 1)
    return start, start + len(substring)


class CoverageTest(unittest.TestCase):
    def test_counts_each_reason_without_overlap(self) -> None:
        cases: list[tuple[str, list[tuple[int, int]], list[tuple[int, int]], int, Coverage]] = [
            # Both labelled mentions of the canonical note sit on the grid.
            ("aligned", PLAIN_WORDS, [(0, 3), (8, 18)], 8, Coverage(2, 2, 0, 0, 0)),
            # An edge inside a word is unreachable: a substring test would pass it.
            ("edge inside word", JOINED_WORDS, [(6, 10)], 8, Coverage(1, 0, 1, 0, 0)),
            ("end inside word", PLAIN_WORDS, [(8, 17)], 8, Coverage(1, 0, 1, 0, 0)),
            # Aligned but wider than the grid; same span passes at a wider grid.
            ("over width", SKIPPED_WORDS, [(0, 39)], 8, Coverage(1, 0, 0, 1, 0)),
            ("within wider grid", SKIPPED_WORDS, [(0, 39)], 10, Coverage(1, 1, 0, 0, 0)),
            # Unaligned *and* too wide counts once, as unaligned.
            ("unaligned wins", SKIPPED_WORDS, [(1, 38)], 2, Coverage(1, 0, 1, 0, 0)),
            # An inverted span is malformed input, not a coarse grid.
            ("inverted", PLAIN_WORDS, [(14, 3)], 8, Coverage(1, 0, 0, 0, 1)),
        ]
        for name, words, spans, width, expected in cases:
            with self.subTest(name):
                result = coverage(words, spans, width)
                self.assertEqual(result, expected)
                self.assertEqual(
                    result.total,
                    result.representable + result.unaligned + result.too_wide + result.malformed,
                )

    def test_ceiling_reports_none_only_without_mentions(self) -> None:
        self.assertIsNone(coverage(PLAIN_WORDS, [], 8).ceiling)
        self.assertEqual(coverage(PLAIN_WORDS, [(0, 3), (8, 17)], 8).ceiling, 0.5)

    @unittest.skipUnless(HAS_GLINER2, "needs the ml extra for the pinned word splitter")
    def test_reproduces_the_reported_grid_ceiling(self) -> None:
        """Regenerate the figures docs/screening.md reports for max_width 8."""
        results = [
            coverage(gliner2_word_offsets(text), [_offsets(text, s, n) for s, n in mentions], 8)
            for text, mentions in FIXTURE
        ]
        totals = Coverage(*(sum(getattr(r, f.name) for r in results) for f in fields(Coverage)))
        self.assertEqual(totals, Coverage(16, 14, 1, 1, 0))
        self.assertEqual(totals.ceiling, 0.875)
        # The two failures are distinct: widening the grid fixes only the second.
        hyphen = [_offsets(HYPHEN_NOTE, "sugar", 0)]
        wide = [_offsets(WIDE_NOTE, WIDE_MENTION, 0)]
        self.assertEqual(coverage(gliner2_word_offsets(HYPHEN_NOTE), hyphen, 16).unaligned, 1)
        self.assertEqual(coverage(gliner2_word_offsets(WIDE_NOTE), wide, 12).ceiling, 1.0)


if __name__ == "__main__":
    unittest.main()
