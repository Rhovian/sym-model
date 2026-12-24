import os
import re
import unittest

from sym_model.records import Prediction, RecordError, Span, word
from sym_model.tokenization import fixture
from sym_model.windows import (
    CUT_OVERLAP,
    Offsets,
    budget,
    locate,
    merge,
    recovers,
    sentences,
    windows,
)

# The fixture's declared rule: a token is a run of non-space characters with its
# leading space, the way a SentencePiece token carries the space before its word.
TOKEN = re.compile(r"\s*\S+")

RAMBLE = "I kept a long unpunctuated list of tea toast rice beans pears plums and more tea"


def spaced(text: str) -> list[tuple[int, int]]:
    return [match.span() for match in TOKEN.finditer(text)]


def chunked(text: str) -> list[tuple[int, int]]:
    """Fixed five-character tokens, so a sentence seam merges two partial tokens.

    Subword vocabularies behave this way: a window holds fewer tokens than the
    sum of its sentences, so a window's size must come from the assembled slice.
    """
    return [(index, min(index + 5, len(text))) for index in range(0, len(text), 5)]


def prefixed(text: str) -> list[tuple[int, int]]:
    """`chunked`, plus the marker SentencePiece prepends to a mid-word fragment.

    Subword vocabularies split words, so a cut taken from one tokenization of
    the whole sentence can start mid-word and `add_dummy_prefix` charges that
    fragment an extra token on its own. Word-aligned callbacks cannot show this,
    which is why the overflow first appeared only against the real tokenizers.
    """
    marks = chunked(text)
    if marks and text[:1].isalnum():
        marks.insert(0, (0, 0))
    return marks


def decoded(text: str, offsets: Offsets, limit: int, span: tuple[int, int]) -> bool:
    """Whether any window over this text can hand the span back."""
    return any(recovers(pane, text, offsets, span) for pane in windows(text, offsets, limit))


class SentenceTest(unittest.TestCase):
    def test_partition_covers_every_character_verbatim(self) -> None:
        for text in (
            "I made tea. I skipped the toast. No pain.",
            "\U0001f331 Tea!! 茶を飲んだ… Done",
            "no terminator at all",
            "\n\nLeading breaks.\nThen more\n",
            'She said "tea." Then nothing.',
        ):
            with self.subTest(length=len(text)):
                spans = sentences(text)
                self.assertEqual("".join(text[a:b] for a, b in spans), text)
                self.assertEqual([a for a, _ in spans[1:]], [b for _, b in spans[:-1]])
                self.assertTrue(all(a < b for a, b in spans))


class WindowTest(unittest.TestCase):
    def test_window_size_comes_from_the_assembled_slice(self) -> None:
        # A tokenizer that merges across the seam must not leave a stale sum.
        body = "I made tea. I skipped the toast. I drank the tea anyway. No pain."
        seamed = windows(body, chunked, 8)
        self.assertEqual([(p.start, p.end, p.tokens) for p in seamed[:1]], [(0, 33, 7)])
        for pane in seamed:
            self.assertEqual(pane.tokens, len(chunked(body[pane.start : pane.end])))
            self.assertLessEqual(pane.tokens, 8)

    def test_cut_pieces_fit_the_budget_standing_alone(self) -> None:
        # A piece after the first starts mid-word. Measured in context it looks
        # smaller than it encodes on its own, which is how a window overflows.
        # `prefixed` charges the marker, so a boundary taken from the whole
        # sentence's tokenization hands back a 7-token piece for a 6-token one.
        for offsets in (spaced, prefixed):
            panes = windows(RAMBLE, offsets, 6)
            with self.subTest(offsets=offsets.__name__):
                self.assertTrue(all(pane.cut for pane in panes))
                for pane in panes:
                    size = len(offsets(RAMBLE[pane.start : pane.end]))
                    self.assertLessEqual(size, 6)
                    self.assertEqual(pane.tokens, size)
                # The pieces still reach every character of the sentence.
                self.assertEqual(panes[0].start, 0)
                self.assertEqual(panes[-1].end, len(RAMBLE))
                for before, after in zip(panes, panes[1:], strict=False):
                    self.assertLessEqual(after.start, before.end)
        self.assertFalse(windows("one two three", spaced, 3)[0].cut)
        # A budget too small for one marked token raises instead of looping on
        # a zero-width mark. Offsets callbacks are not assumed to advance.
        with self.assertRaises(RecordError):
            windows(RAMBLE, prefixed, 1)

    def test_mention_across_a_cut_survives_only_within_the_overlap(self) -> None:
        # At a 6-token budget the cap leaves a 1-token repeat, so the
        # guarantee is CUT_OVERLAP + 1 = 2 tokens on either side of a cut.
        self.assertEqual(CUT_OVERLAP, 4)
        # `list of` and `list of tea` cross the boundary the pieces would take
        # without the repeat, and lie inside the piece the repeat creates. They
        # are the spans that tell the overlap apart from no overlap at all.
        for span in ((27, 34), (27, 38)):
            with self.subTest(span=span):
                self.assertTrue(decoded(RAMBLE, spaced, 6, span))
        self.assertEqual(RAMBLE[27:38], "list of tea")
        # Two tokens before the cut exceed the repeat, so no piece holds this
        # one. `cut` on the window is the only signal a consumer gets for it.
        self.assertFalse(decoded(RAMBLE, spaced, 6, (14, 34)))
        self.assertEqual(RAMBLE[14:34], "unpunctuated list of")

    def test_budget_subtracts_special_and_schema_tokens(self) -> None:
        self.assertEqual(budget(512, special=2), 510)
        self.assertEqual(budget(512, special=2, schema=10), 500)
        self.assertEqual(budget(7999, special=2), 7997)
        for kwargs in ({"special": 512}, {"special": 2, "schema": 510}, {"special": -1}):
            with self.subTest(**kwargs), self.assertRaises(RecordError):
                budget(512, **kwargs)
        with self.assertRaises(RecordError):
            windows("Tea.", spaced, 0)


class MappingTest(unittest.TestCase):
    def test_decoded_edges_tighten_onto_word_characters(self) -> None:
        text = "\U0001f331 Tea, no Tea."
        (pane,) = windows(text, spaced, 8)
        marks = spaced(text)
        # The second token is " Tea," : a leading space a SentencePiece model
        # absorbs and a trailing comma. Both edges must come back to the word,
        # or the reader rejects the span and the scorer silently drops it.
        self.assertEqual(text[marks[1][0] : marks[1][1]], " Tea,")
        self.assertEqual(locate(pane, marks[1][0], marks[1][1], text), (2, 5))
        self.assertEqual(locate(pane, marks[3][0], marks[3][1], text), (10, 13))
        for first, stop in ((0, 0), (0, 400), (1, 2)):
            with self.subTest(first=first), self.assertRaises(RecordError):
                locate(pane, first, stop, text)

    def test_window_edges_land_on_note_characters(self) -> None:
        # A window ends on a sentence boundary, so its last characters are the
        # terminator and the space after it. Both decoded edges are tightened.
        body = "I made tea. I skipped the toast. I drank the tea anyway. No pain."
        pane = windows(body, spaced, 10)[0]
        self.assertEqual(body[pane.start : pane.end], "I made tea. I skipped the toast. ")
        self.assertEqual(locate(pane, 0, pane.end - pane.start, body), (0, 31))
        self.assertEqual(body[0:31], "I made tea. I skipped the toast")

    def test_repeats_stay_distinct_and_a_contradiction_survives_merging(self) -> None:
        tea = Span("drink", 45, 48)
        hits = [
            Prediction(Span("drink", 7, 10), True, 0.9),
            Prediction(tea, True, 0.72),
            Prediction(tea, True, 0.81),
            # A window that missed the negation is the confident one. Merging
            # settles neither claim: dropping either would make this note score
            # differently from the same hits supplied straight to the scorer.
            Prediction(tea, False, 0.93),
            Prediction(Span("drink", 44, 48), True, 0.99),
            Prediction(Span("food", 7, 10), True, 0.5),
        ]
        expected = [
            ("drink", 7, 10, True, 0.9),
            ("food", 7, 10, True, 0.5),
            ("drink", 44, 48, True, 0.99),
            ("drink", 45, 48, True, 0.81),
            ("drink", 45, 48, False, 0.93),
        ]
        for order in (hits, hits[::-1]):
            with self.subTest(reversed=order is not hits):
                merged = merge(order)
                self.assertEqual(
                    [(p.span.kind, p.span.start, p.span.end, p.had, p.score) for p in merged],
                    expected,
                )


class FixtureTest(unittest.TestCase):
    """The checked-in fixture is what #22 and #27 consume, so it cannot drift."""

    def test_consumer_fixture_matches_this_module(self) -> None:
        for note in fixture():
            text, limit = note["text"], note["budget"]
            with self.subTest(id=note["id"]):
                self.assertEqual([list(s) for s in sentences(text)], note["sentences"])
                self.assertEqual(
                    [
                        {"start": p.start, "end": p.end, "tokens": p.tokens, "cut": p.cut}
                        for p in windows(text, spaced, limit)
                    ],
                    note["windows"],
                )
                self.assertEqual(len(text), note["code_points"])
                self.assertEqual(len(text.encode("utf-16-le")) // 2, note["utf16"])
                for mention in note["mentions"]:
                    start, end = mention["start"], mention["end"]
                    # Both edges sit on word characters, the rule the reader
                    # enforces, so a consumer can quote the span directly.
                    self.assertTrue(word(text[start]) and word(text[end - 1]))
                    self.assertEqual(
                        [len(text[:i].encode("utf-16-le")) // 2 for i in (start, end)],
                        mention["utf16"],
                    )
                raw = note.get("window_hits")
                if raw is not None:
                    hits = [
                        Prediction(Span(h["kind"], h["start"], h["end"]), h["had"], h["score"])
                        for h in raw
                    ]
                    self.assertEqual(
                        [
                            {
                                "kind": p.span.kind,
                                "start": p.span.start,
                                "end": p.span.end,
                                "had": p.had,
                                "score": p.score,
                            }
                            for p in merge(hits)
                        ],
                        note["merged"],
                    )


@unittest.skipUnless(
    os.environ.get("SYM_TOKENIZER_CHECK", "0") not in ("", "0"),
    "set SYM_TOKENIZER_CHECK=1 after prepare",
)
class PinnedTokenizerTest(unittest.TestCase):
    """Opt-in, outside the default suite: needs `python -m sym_model prepare`."""

    def test_every_pinned_tokenizer_windows_and_recovers_offline(self) -> None:
        from sym_model import CANDIDATES
        from sym_model.tokenization import NotCached, check

        for name in CANDIDATES:
            with self.subTest(name=name):
                try:
                    report = check(name)
                except NotCached as error:
                    # Only an unprepared cache skips. An unreadable asset raises
                    # OSError, and a tokenizer fault raises RecordError, so both
                    # fail here rather than passing for want of a cache.
                    self.skipTest(str(error))
                self.assertTrue(report["fast"])
                # Assert the overflow guard over a path that actually ran.
                self.assertNotEqual(report["cut_windows"], 0)
                # A window over its own budget is truncated at inference.
                self.assertEqual(report["windows_over_budget"], 0)
                self.assertEqual(report["unrecovered"], 0)
