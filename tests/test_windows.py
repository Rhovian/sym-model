import hashlib
import json
import os
import re
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sym_model import Candidate
from sym_model.records import Prediction, RecordError, Span, merge, word
from sym_model.tokenization import FIXTURE, blockers, fixture
from sym_model.windows import (
    CUT_OVERLAP,
    Offsets,
    budget,
    locate,
    recovers,
    sentences,
    windows,
)

# The fixture's declared rule: a token is a run of non-space characters with its
# leading space, the way a SentencePiece token carries the space before its word.
TOKEN = re.compile(r"\s*\S+")

#: The shape `blockers` reads: measurement fields beside declared packaging.
type Report = dict[str, Any]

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


def joined(text: str) -> list[tuple[int, int]]:
    """Words, punctuation and inner spaces apart, with trailing space dropped.

    A sentence stops paying for the space after it once another follows, so
    assembling costs more than the parts. That is a counterexample to the
    callback contract, not an encoder we have observed.
    """
    return [m.span() for m in re.finditer(r"\w+|[^\w\s]|\s+", text.rstrip())]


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

    def test_a_pack_costing_more_than_its_parts_is_shortened(self) -> None:
        # Summing units bounds the pack only when assembling cannot cost more
        # than the parts: a sentence's trailing space costs nothing while it is
        # last and a token once another sentence follows it. Five sentences cost
        # 14 together and 11 after dropping one, so a single shrink step still
        # overflows a 10-token budget and an `if` for the loop fails here.
        body = "Tea. " * 4 + "Tea."
        # The spans, not just their sizes: returning nothing, or stopping after
        # the first shortened pack, would satisfy a size-only check.
        self.assertEqual(
            [(p.start, p.end, p.tokens) for p in windows(body, joined, 10)],
            [(0, 15, 8), (10, 24, 8)],
        )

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

    def test_the_fallback_advances_and_takes_a_shorter_affordable_piece(self) -> None:
        # `stalling` puts three zero-width marks before its first real one, so
        # the resume point used to land at or before the piece just taken and
        # the sentence was never consumed; a regression hangs rather than fails.
        # `shared` ends two marks on the emoji, so the mark at the budget is
        # unaffordable where a shorter prefix is not: walking backwards finds
        # it. `late` can only be cut at its last mark, past the budget, with a
        # trailing space belonging to no token, which backwards never reaches.
        def stalling(text: str) -> list[tuple[int, int]]:
            return [(0, 0), (0, 0), (0, 0), (0, 1), (1, 2)][: 4 + (len(text) > 1)]

        def shared(text: str) -> list[tuple[int, int]]:
            return [m for m in ((0, 1), (1, 2), (1, 2), (2, 3)) if m[1] <= len(text)]

        def late(text: str) -> list[tuple[int, int]]:
            fixed = {"abc ": [(0, 2), (2, 3)], "ab": [(0, 1), (1, 2)], "abc": [(0, 3)], " ": []}
            return fixed.get(text, [(0, len(text))])

        self.assertEqual(
            [(p.start, p.end, p.cut) for p in windows("ab", stalling, 4)],
            [(0, 1, True), (1, 2, True)],
        )
        self.assertEqual(
            [(p.start, p.end, p.tokens) for p in windows("A\U0001f331B", shared, 2)],
            [(0, 1, 1), (1, 2, 1), (2, 3, 1)],
        )
        # The last mark is a boundary even though its end leaves the trailing
        # space uncovered, which is the case a backwards-only search refuses.
        self.assertEqual(
            [(p.start, p.end, p.tokens) for p in windows("abc ", late, 1)],
            [(0, 3, 1), (3, 4, 0)],
        )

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

    def test_the_fixture_carries_what_consumers_are_promised(self) -> None:
        # The documented budget example is a real subtraction, not prose, and
        # the pinned check compares its own measurement against it.
        example = json.loads(FIXTURE.read_text(encoding="utf-8"))["budget_example"]
        # The placeholder prompt and the measured one are both real
        # subtractions, and they are kept apart: the first is what #3 reported,
        # the second what the real schema costs. A measured budget that matched
        # the placeholder would mean one of them had been copied.
        for overhead in (example, example["measured"]):
            self.assertEqual(
                budget(
                    example["window"],
                    special=overhead["special_tokens"],
                    schema=overhead["schema_tokens"],
                ),
                overhead["content_budget"],
            )
        self.assertNotEqual(example["content_budget"], example["measured"]["content_budget"])
        # One repeated word and one repeated phrase, each quoted at two
        # distinct ranges with opposite claims, both notes required present.
        # Recovery ignores the claim, so nothing else sees a flipped flag, a
        # label shrunk to its last word, a reused range or a dropped note.
        notes = {note["id"]: note for note in fixture()}
        for note_id, words in (("repeat", 1), ("leading", 2)):
            note = notes[note_id]
            quoted = {note["text"][m["start"] : m["end"]] for m in note["mentions"]}
            with self.subTest(id=note_id):
                self.assertEqual(len(quoted), 1)
                self.assertEqual(len(quoted.pop().split()), words)
                self.assertEqual(len({(m["start"], m["end"]) for m in note["mentions"]}), 2)
                self.assertEqual({m["had"] for m in note["mentions"]}, {True, False})
        self.assertTrue(notes["leading"]["text"].startswith("  "))

    def test_every_conversion_case_states_all_three_coordinates(self) -> None:
        # Three coordinate systems over the same mention, so an app indexing
        # bytes or UTF-16 units checks its conversion instead of inferring one.
        # Each case moves a different pair apart; none is normalized here.
        shown = (published := json.loads(FIXTURE.read_text(encoding="utf-8")))["conversions"]
        self.assertTrue(shown)
        for case in shown:
            text = case["text"]
            with self.subTest(id=case["id"]):
                self.assertEqual(len(text), case["code_points"])
                self.assertEqual(len(text.encode("utf-16-le")) // 2, case["utf16"])
                self.assertEqual(len(text.encode("utf-8")), case["utf8"])
                for mention in case["mentions"]:
                    edges = (mention["start"], mention["end"])
                    self.assertTrue(word(text[edges[0]]) and word(text[edges[1] - 1]))
                    self.assertEqual(
                        [len(text[:i].encode("utf-16-le")) // 2 for i in edges], mention["utf16"]
                    )
                    self.assertEqual(
                        [len(text[:i].encode("utf-8")) for i in edges], mention["utf8"]
                    )
        # A consumer that conflated a pair has to find a case here that moves
        # them apart: the conversions carry bytes above code points, and the
        # published notes carry a non-BMP text with all three apart. Both are
        # existence claims, so an extra ASCII case stays legal.
        self.assertTrue(any(case["utf8"] > case["code_points"] for case in shown))
        self.assertTrue(
            any(
                case["utf16"] > case["code_points"] and case["utf8"] > case["utf16"]
                for case in (*shown, *published["notes"])
            )
        )

    def test_consumer_fixture_matches_this_module(self) -> None:
        for note in fixture():
            text, limit = note["text"], note["budget"]
            with self.subTest(id=note["id"]):
                panes = windows(text, spaced, limit)
                self.assertEqual([list(s) for s in sentences(text)], note["sentences"])
                self.assertEqual(
                    [
                        {"start": p.start, "end": p.end, "tokens": p.tokens, "cut": p.cut}
                        for p in panes
                    ],
                    note["windows"],
                )
                self.assertEqual(len(text), note["code_points"])
                self.assertEqual(len(text.encode("utf-16-le")) // 2, note["utf16"])
                self.assertEqual(len(text.encode("utf-8")), note["utf8"])
                for mention in note["mentions"]:
                    start, end = mention["start"], mention["end"]
                    # Both edges sit on word characters, the rule the reader
                    # enforces, so a consumer can quote the span directly.
                    self.assertTrue(word(text[start]) and word(text[end - 1]))
                    self.assertEqual(
                        [len(text[:i].encode("utf-16-le")) // 2 for i in (start, end)],
                        mention["utf16"],
                    )
                    self.assertEqual(
                        [len(text[:i].encode("utf-8")) for i in (start, end)], mention["utf8"]
                    )
                    # Some window hands every declared mention back, the
                    # guarantee #22 relies on before trusting a window.
                    self.assertTrue(decoded(text, spaced, limit, (start, end)))
                # A declared gap must really be unreachable. Only a run of
                # leading spaces makes one: the first token starts inside it,
                # and tightening pulls its edge past the whole run.
                gap = note.get("unreachable")
                if gap is not None:
                    # Both ends: the run starts where the note does and the
                    # first token's tightened edge lands just past it.
                    self.assertEqual(gap[0], 0)
                    self.assertLess(gap[0], gap[1])
                    self.assertEqual(locate(panes[0], *spaced(text)[0], text), (gap[1], gap[1] + 1))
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


#: What a revision's lock entry can declare, abbreviated for the table below.
JSON = ("tokenizer.json",)
MODEL = ("spm.model",)
BOTH = ("tokenizer.json", "spm.model")


class ReleaseGateTest(unittest.TestCase):
    """#27 reads a verdict, so an unverified revision must come back blocked.

    The gate is the one piece of this module with no cache behind it, so its
    branches are driven from reports here. Everything those reports claim is
    checked against the real producers in `PinnedTokenizerTest`.
    """

    #: Evidence with every measure agreeing, for a revision bundling a model.
    SPM: dict[str, Any] = {
        "cases": 7,
        "same_token_count": 7,
        "identical_ids": 7,
        "identical_offsets": 7,
    }
    CONV: dict[str, Any] = {
        "cases": 7,
        "reproduces_pinned": True,
        "same_unbounded": 7,
        "same_bounded": 7,
        "special_tokens": 2,
        "reload_special_tokens": 2,
    }

    def report(self, ships: tuple[str, ...], **changes: Any) -> Report:
        """A report with nothing outstanding, for a revision shipping `ships`."""
        base: Report = {
            "declared_positions": 8192,
            "windows_over_budget": 0,
            "unrecovered": 0,
            "declared_assets": list(ships),
            "missing_assets": [],
            "undeclared_assets": [],
            "sentencepiece": dict(self.SPM) if "spm.model" in ships else None,
            "conversion": dict(self.CONV) if ships == MODEL else None,
        }
        return base | changes

    def test_a_clean_verdict_needs_every_expected_measurement(self) -> None:
        # A tagger with no bundled model, and a revision whose packaged file
        # agrees with the model beside it, have nothing outstanding.
        self.assertEqual(blockers(self.report(JSON)), [])
        self.assertEqual(blockers(self.report(BOTH)), [])
        # A derived file that reproduces its digest and reloads unchanged, down
        # to the special tokens, is still not the release tokenizer.
        approval = blockers(self.report(MODEL))
        self.assertEqual(len(approval), 1)
        self.assertIn("needing owner approval", approval[0])

    def test_a_mismatch_or_missing_evidence_blocks_a_release(self) -> None:
        spm, conv = self.SPM, self.CONV
        # Each row removes one measurement or one agreement and names the
        # reason only it produces. The count is asserted too, so a gate that
        # blocks everything fails these rows as surely as one that blocks
        # nothing. Derived rows carry the owner-approval reason as well.
        for ships, changes, faults, reason in (
            (JSON, {"declared_positions": None}, 1, "window unverified"),
            # An over-budget window is truncated at inference, so a report
            # carrying one can never be clean whatever else it measured.
            (JSON, {"windows_over_budget": 1}, 1, "exceeds its own budget"),
            (JSON, {"unrecovered": 1}, 1, "recovered by no window"),
            ((), {}, 1, "declares no tokenizer assets"),
            (BOTH, {"missing_assets": ["spm.model"], "sentencepiece": None}, 2, "not hold it"),
            (JSON, {"undeclared_assets": ["spm.model"]}, 1, "lock does not declare it"),
            (BOTH, {"sentencepiece": None}, 1, "no parity evidence"),
            (BOTH, {"sentencepiece": spm | {"same_token_count": 6}}, 1, "token counts differ"),
            (BOTH, {"sentencepiece": spm | {"identical_ids": 6}}, 1, "token ids differ"),
            (BOTH, {"sentencepiece": spm | {"identical_offsets": 6}}, 1, "token offsets differ"),
            (MODEL, {"conversion": None}, 1, "no reload evidence"),
            (MODEL, {"conversion": conv | {"reproduces_pinned": False}}, 2, "reproduce the digest"),
            (MODEL, {"conversion": conv | {"same_unbounded": 6}}, 2, "offsets (same_unbounded)"),
            # Only the bounded call carries CLS and SEP, so a span that moves
            # only there is invisible to the unbounded comparison.
            (MODEL, {"conversion": conv | {"same_bounded": 6}}, 2, "offsets (same_bounded)"),
            (MODEL, {"conversion": conv | {"reload_special_tokens": 1}}, 2, "the special tokens"),
        ):
            with self.subTest(reason=reason):
                found = blockers(self.report(ships, **changes))
                self.assertTrue(any(reason in fault for fault in found), found)
                self.assertEqual(len(found), faults, found)


#: Each reason the pinned revisions earn, written once.
IDS = "token ids differ from the pinned"
OFFSETS = "token offsets differ from the pinned"
APPROVAL = "needing owner approval"


@unittest.skipUnless(
    os.environ.get("SYM_TOKENIZER_CHECK", "0") not in ("", "0"),
    "set SYM_TOKENIZER_CHECK=1 after prepare",
)
class PinnedTokenizerTest(unittest.TestCase):
    """Opt-in, outside the default suite: needs `python -m sym_model prepare`."""

    #: Per revision: the cases whose ids agree, and the reasons it earns. A
    #: count alone let one fault stand in for another, and deriving the id
    #: expectation from the reason text made one assertion out of two.
    EXPECTED = {
        "fastino/gliner2-multi-v1": (7, (OFFSETS,)),
        "fastino/gliner2-base-v1": (6, (IDS, OFFSETS)),
        "microsoft/deberta-v3-base": (6, (IDS, OFFSETS, APPROVAL)),
    }

    def reported(self, name: str) -> Report:
        """`check` for one candidate, skipping only this candidate's subtest."""
        from sym_model.tokenization import NotCached, check

        try:
            return check(name)
        except NotCached as error:
            self.skipTest(str(error))

    def test_every_pinned_tokenizer_windows_and_recovers_offline(self) -> None:
        from sym_model import CANDIDATES
        from sym_model.tokenization import cases, fixture, inventory

        texts = cases(fixture())
        # Distinct here, not merely in the fixture: duplicating an agreeing note
        # inside `cases` would otherwise leave every total below unchanged.
        self.assertEqual(len(set(texts)), len(texts))
        example = json.loads(FIXTURE.read_text(encoding="utf-8"))["budget_example"]
        for name, spec in CANDIDATES.items():
            with self.subTest(name=name):
                report = self.reported(name)
                self.assertTrue(report["fast"])
                self.assertEqual(report["revision"], spec["revision"])
                # Assert the overflow guard over a path that actually ran.
                self.assertNotEqual(report["cut_windows"], 0)
                # A window over its own budget is truncated at inference.
                self.assertEqual(report["windows_over_budget"], 0)
                self.assertEqual(report["unrecovered"], 0)
                self.assertEqual(report["mentions"], sum(len(n["mentions"]) for n in fixture()))
                # The positions come from the checkpoint, read here straight out
                # of the cached configuration rather than through `positions`,
                # so substituting the lock's number on both sides fails.
                config = inventory(name).found[report["positions_source"]]
                declared = json.loads(config.read_text(encoding="utf-8"))
                self.assertEqual(report["declared_positions"], declared["max_position_embeddings"])
                # The schema is charged to the extractors only. Every fixture
                # note fits any real budget, so only this ties the arithmetic
                # to the numbers `check` used.
                self.assertEqual(
                    report["content_budget"],
                    min(spec["window"], report["declared_positions"])
                    - report["special_tokens"]
                    - report["schema_tokens"],
                )
                self.assertEqual(report["schema_tokens"] > 0, spec["family"] == "gliner2")
                self.assertEqual(report["declared_assets"], list(spec["tokenizer_assets"]))
                self.assertEqual((report["missing_assets"], report["undeclared_assets"]), ([], []))
                if name == example["candidate"]:
                    self.assertEqual(report["content_budget"], example["content_budget"])
                    self.assertEqual(report["schema_tokens"], example["schema_tokens"])
                self.verdict(report, spec, *self.EXPECTED.get(name, (7, ())), len(texts))

    def verdict(
        self, report: Report, spec: Candidate, ids: int, due: tuple[str, ...], wanted: int
    ) -> None:
        """Check the evidence behind the verdict, not only the verdict."""
        found = report["release_blocked"]
        self.assertEqual(len(found), len(due), found)
        for reason, phrase in zip(found, due, strict=True):
            self.assertIn(phrase, reason)
        spm, derived = report["sentencepiece"], report["conversion"]
        # Evidence exists exactly where the lock says the revision bundles a
        # model, and a conversion only where it ships no file of its own.
        ships = spec["tokenizer_assets"]
        self.assertEqual(spm is None, "spm.model" not in ships)
        self.assertEqual(derived is None, "spm.model" not in ships or "tokenizer.json" in ships)
        if spm is None:
            return
        self.assertEqual(spm["cases"], wanted)
        self.assertEqual(spm["same_token_count"], wanted)
        self.assertEqual(spm["identical_ids"], ids)
        # Four of the seven agree raw, pinned so a disagreeing case cannot be
        # swapped out and the distinctness above keeps one from being copied in.
        self.assertEqual(spm["identical_offsets"], 4)
        if derived is None:
            return
        self.assertEqual(derived["derived_sha256"], spec["tokenizer_json_sha256"])
        self.assertTrue(derived["reproduces_pinned"])
        self.assertEqual(derived["cases"], wanted)
        for field in ("same_unbounded", "same_bounded"):
            self.assertEqual(derived[field], wanted, field)
        self.assertEqual(derived["reload_special_tokens"], report["special_tokens"])

    def test_the_producer_computes_packaging_and_loads_the_pinned_path(self) -> None:
        import transformers

        from sym_model.tokenization import cached, inventory

        name = "fastino/gliner2-multi-v1"
        seen: list[str] = []

        def partial(candidate: str, asset: str) -> Path | None:
            seen.append(asset)
            return None if (candidate, asset) == (name, "spm.model") else cached(candidate, asset)

        # Packaging is computed by `inventory`, so hide a declared asset from
        # resolution rather than handing the gate a report that says so.
        resolve = transformers.AutoTokenizer.from_pretrained
        with (
            mock.patch("sym_model.tokenization.cached", partial),
            mock.patch.object(
                transformers.AutoTokenizer, "from_pretrained", wraps=resolve
            ) as loader,
        ):
            report = self.reported(name)
        # Resolved once: a second lookup could straddle a `prepare` and leave
        # the report describing a load it did not measure.
        self.assertEqual(seen.count("spm.model"), 1)
        # The loader is given the resolved snapshot directory, not the
        # repository id, which a same-named local directory would shadow.
        self.assertEqual(
            loader.call_args_list[0].args[0],
            str(inventory(name).found["tokenizer_config.json"].parent),
        )
        self.assertEqual(report["missing_assets"], ["spm.model"])
        self.assertIsNone(report["sentencepiece"])
        self.assertEqual(len(report["release_blocked"]), 2)
        self.assertIn("does not hold it", report["release_blocked"][0])
        self.assertIn("no parity evidence", report["release_blocked"][1])

    def test_the_reload_and_the_digest_are_really_measured(self) -> None:
        """The reload reads the staged bytes, and both halves of a pair count."""
        import transformers

        from sym_model import CANDIDATES
        from sym_model.tokenization import conversion, encoded, inventory, load

        name = "microsoft/deberta-v3-base"
        # The digest is compared against bytes, so a hard-wired True fails.
        spec = CANDIDATES[name] | {"tokenizer_json_sha256": "0" * 64}
        with mock.patch.dict(CANDIDATES, {name: spec}):
            report = self.reported(name)
        derived = report["conversion"]
        self.assertEqual(derived["derived_sha256"], CANDIDATES[name]["tokenizer_json_sha256"])
        self.assertFalse(derived["reproduces_pinned"])
        self.assertIn("does not reproduce the digest", str(report["release_blocked"]))

        held = inventory(name)
        tokenizer = load(held)
        texts = ["I made tea."]
        modes = (encoded(tokenizer, texts, bounded=False), encoded(tokenizer, texts, bounded=True))

        class Shifted:
            """The reload, with one component of one mode left disagreeing."""

            def __init__(self, inner: Any, specials: bool) -> None:
                self.inner, self.specials = inner, specials

            def __call__(self, text: str, **kwargs: Any) -> Any:
                out = self.inner(text, **kwargs)
                if bool(kwargs.get("add_special_tokens")) != self.specials:
                    return out
                if self.specials:  # a span moves, every id intact
                    marks = list(out["offset_mapping"])
                    marks[-2] = (0, 0)
                    out["offset_mapping"] = marks
                else:  # an id changes, every span intact
                    out["input_ids"] = [out["input_ids"][0] + 1, *out["input_ids"][1:]]
                return out

            def num_special_tokens_to_add(self) -> int:
                return int(self.inner.num_special_tokens_to_add())

        resolve = transformers.AutoTokenizer.from_pretrained
        for specials, expected in ((True, (1, 0)), (False, (0, 1))):
            staged: list[str] = []

            def reload(
                *args: Any, specials: bool = specials, seen: list[str] = staged, **kwargs: Any
            ) -> Any:
                # Digest the file handed to this reload while its directory
                # still exists, so a load of the cache cannot pass for it.
                seen.append(
                    hashlib.sha256((Path(args[0]) / "tokenizer.json").read_bytes()).hexdigest()
                )
                return Shifted(resolve(*args, **kwargs), specials)

            with self.subTest(specials=specials):
                with mock.patch.object(transformers.AutoTokenizer, "from_pretrained", reload):
                    shifted = conversion(tokenizer, held, texts, modes)
                self.assertEqual((shifted["same_unbounded"], shifted["same_bounded"]), expected)
                self.assertEqual(staged, [shifted["derived_sha256"]])
                self.assertEqual(shifted["reload_special_tokens"], 2)
