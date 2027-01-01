import json
import os
import re
import unittest
from importlib.util import find_spec
from typing import Any

from sym_model.adapters import (
    DESCRIPTIONS,
    MAX_DESCRIPTION,
    AdapterError,
    decide,
    decode_bio,
    read_descriptions,
    span_drafts,
    span_representation,
    tagger_drafts,
    tagger_representation,
)
from sym_model.projections import ORDERED_KINDS, TAGGER_LABELS, PendingDraft
from sym_model.records import AFFIRMED, Claim, Note, Prediction, RecordError, Span, read_notes
from sym_model.tokenization import FIXTURE, ROOT, fixture
from sym_model.windows import Window

#: The controlled decoder fixture. Its token ids, offsets, labels and scores are
#: invented: they fix what the decoding must do with a forward pass, and no
#: measurement is taken from them.
DECODER: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))["decoder"]
NOTES: dict[str, Any] = {note["id"]: note for note in fixture()}

HAS_GLINER2 = find_spec("gliner2") is not None

#: Boundaries this file supplies, so the representation arithmetic is testable
#: without the ml extra. `spaced` mimics a SentencePiece token carrying its
#: leading space; `chunked` lands on no word edge at all; `words` is what a
#: whitespace splitter yields, punctuation included as its own word.
TOKEN = re.compile(r"\s*\S+")


class FixtureCases(unittest.TestCase):
    def settled(self, case: dict[str, Any], drafts: Any) -> Any:
        """The tail both families share: what was placed, then what was decided."""
        self.assertEqual(rows(drafts.hits), case["placed"])
        self.assertEqual(drafts.unreachable, case["unreachable"])
        self.assertEqual(drafts.split, case["split"])
        chose = decide(drafts.hits, DECODER["threshold"])
        self.assertEqual(rows(chose.drafts), case["drafts"])
        return chose


def spaced(text: str) -> list[tuple[int, int]]:
    return [match.span() for match in TOKEN.finditer(text)]


def chunked(text: str) -> list[tuple[int, int]]:
    return [(index, min(index + 5, len(text))) for index in range(0, len(text), 5)]


def words(text: str) -> list[tuple[int, int]]:
    return [match.span() for match in re.finditer(r"\w+|[^\w\s]", text)]


def pane(window: dict[str, Any]) -> Window:
    return Window(window["start"], window["end"], window["tokens"], window["cut"])


def rows(hits: Any) -> list[dict[str, Any]]:
    return [
        {
            "kind": hit.span.kind,
            "start": hit.span.start,
            "end": hit.span.end,
            "had": hit.had,
            "score": hit.score,
        }
        for hit in hits
    ]


class TaggerDecodeTest(FixtureCases):
    """The 17 labels decode the same way in the fixture and in this module."""

    def test_label_order_is_frozen(self) -> None:
        # The count, `O` first, uniqueness and the kind set are already pinned
        # by tests/test_policy.py. Only the B/I pairing inside a kind is not.
        self.assertEqual(
            TAGGER_LABELS[1:5],
            ("B-symptom-present", "I-symptom-present", "B-symptom-absent", "I-symptom-absent"),
        )

    def test_fixture_cases_decode_place_and_decide(self) -> None:
        for case in DECODER["tagger"]:
            note = NOTES[case["note"]]
            text, window = note["text"], pane(case["window"])
            labels = [TAGGER_LABELS.index(token["label"]) for token in case["tokens"]]
            scores = [token["score"] for token in case["tokens"]]
            marks = [tuple(token["offsets"]) for token in case["tokens"]]
            with self.subTest(note=case["note"]):
                read = decode_bio(labels, scores, marks)
                self.assertEqual(
                    [
                        {
                            "kind": found.kind,
                            "state": found.state,
                            "start": found.start,
                            "end": found.end,
                            "score": found.score,
                        }
                        for found in read.mentions
                    ],
                    case["decoded"],
                )
                self.assertEqual(read.repaired, case["repaired"])
                self.assertEqual(read.boundaries, case["boundaries"])
                chose = self.settled(case, tagger_drafts(window, text, read))
                self.assertEqual([list(r) for r in chose.withheld], case["withheld"])

    def test_sequences_the_fixture_cases_do_not_carry(self) -> None:
        # Two label sequences the fixture's own cases cannot show: a kind that
        # switches mid-mention, and a boundary token between two runs of one
        # tag. Both would otherwise merge silently into a single mention.
        def labels(*names: str) -> list[int]:
            return [TAGGER_LABELS.index(name) for name in names]

        cases = (
            (
                "a kind that switches mid-mention",
                labels(
                    "I-food-present", "I-drink-present", "O", "B-drink-present", "I-drink-present"
                ),
                [0.9, 0.8, 1.0, 0.7, 0.6],
                [(0, 3), (4, 8), (0, 0), (9, 12), (13, 16)],
                (2, 1),
                [("food", 0, 3, 0.9), ("drink", 4, 8, 0.8), ("drink", 9, 16, 0.6)],
            ),
            (
                "a boundary inside one tag",
                labels("I-drink-present", "I-drink-present", "I-drink-present"),
                [0.9, 1.0, 0.8],
                [(0, 3), (0, 0), (4, 7)],
                (2, 1),
                [("drink", 0, 3, 0.9), ("drink", 4, 7, 0.8)],
            ),
        )
        for name, given, scores, marks, (repaired, boundaries), expected in cases:
            with self.subTest(case=name):
                read = decode_bio(given, scores, marks)
                self.assertEqual((read.repaired, read.boundaries), (repaired, boundaries))
                self.assertEqual(
                    [(m.kind, m.start, m.end, m.score) for m in read.mentions], expected
                )

    def test_positionwise_inputs_and_known_labels_are_required(self) -> None:
        with self.assertRaises(AdapterError):
            decode_bio([0], [1.0, 1.0], [(0, 1)])
        with self.assertRaises(AdapterError):
            decode_bio([len(TAGGER_LABELS)], [1.0], [(0, 1)])


class SpanFamilyTest(FixtureCases):
    def test_fixture_cases_place_and_decide(self) -> None:
        for case in DECODER["span"]:
            note = NOTES[case["note"]]
            with self.subTest(note=case["note"]):
                drafts = span_drafts(pane(case["window"]), note["text"], case["found"])
                self.settled(case, drafts)
                # The grid predicts a kind, never an occurrence, so this family
                # cannot report an absence at all, whatever it was handed.
                self.assertTrue(all(hit.had for hit in drafts.hits))

    @unittest.skipUnless(HAS_GLINER2, "needs the ml extra for the pinned word splitter")
    def test_a_mention_wider_than_the_grid_is_measured_not_trimmed(self) -> None:
        from sym_model.cpu import GRID_WIDTH, WIDE_MENTION, WIDE_NOTE, grid

        measured = grid(WIDE_NOTE, WIDE_MENTION)
        at_pinned = measured["widths"][str(GRID_WIDTH)]
        self.assertEqual(at_pinned["too_wide"], 1)
        self.assertEqual(at_pinned["representable"], 0)
        self.assertEqual(measured["policy"], "unapproved")
        # Widening reaches it, which is the recommendation and not a decision.
        self.assertEqual(measured["widths"]["12"]["representable"], 1)
        # The mention itself is untouched: the note still quotes it whole.
        self.assertEqual(WIDE_NOTE[WIDE_MENTION[0] : WIDE_MENTION[1]].split()[0], "slow")


class RepresentationTest(unittest.TestCase):
    """Every accepted annotation, against boundaries this test supplies itself.

    The pinned assets are exercised by the opt-in case below. Here the callbacks
    are chosen to make each loss reason fire, because a run that reported zero
    of all of them would be no evidence that any of them can.
    """

    def setUp(self) -> None:
        self.accepted = read_notes((ROOT / "examples/policy.jsonl").read_bytes())

    def test_the_reasons_partition_every_mention(self) -> None:
        claims = read_notes((ROOT / "examples/events.jsonl").read_bytes())
        for name, notes in (("policy", self.accepted), ("events", claims)):
            tagged = tagger_representation(notes, spaced)
            spanned = span_representation(notes, words, 8)
            lost = sum(len(n.events) - len(n.mentions) for n in notes.values())
            self.assertEqual(tagged.policy, lost)
            for found in (tagged, spanned):
                with self.subTest(set=name, tagger=found.decoded is not None):
                    self.assertEqual(found.refused, 0)
                    self.assertEqual(
                        found.representable + found.policy + found.boundary + found.width,
                        found.mentions,
                    )

    def test_only_a_pending_claim_costs_a_whole_note(self) -> None:
        note = self.accepted["pair-negation"]
        pending = {
            "n": Note(note.category, note.text, dict.fromkeys(note.events, Claim("unknown")))
        }
        refused = tagger_representation(pending, spaced)
        self.assertEqual((refused.refused, refused.policy), (1, len(note.events)))

    def test_unrepresentable_gold_is_not_absorbed_as_a_policy_loss(self) -> None:
        nested = dict.fromkeys((Span("drink", 0, 9), Span("drink", 6, 9)), AFFIRMED)
        invalid = {"n": Note("mixed", "Green tea.", nested)}
        with self.assertRaisesRegex(RecordError, "overlapping mention") as caught:
            tagger_representation(invalid, spaced)
        self.assertNotIsInstance(caught.exception, PendingDraft)
        with self.assertRaisesRegex(RecordError, "overlapping mention"):
            span_representation(invalid, words, 8)

    def test_a_repeated_pair_decodes_to_both_opposite_ranges(self) -> None:
        # One phrase, two occurrences, opposite claims. Projecting gold onto
        # tokens and decoding it back must return both ranges with their own
        # flags, which a decoder that collapsed them would fail.
        pair = {"pair-plan": self.accepted["pair-plan"]}
        found = tagger_representation(pair, spaced)
        self.assertEqual((found.mentions, found.representable, found.decoded), (2, 2, 2))

    def test_each_loss_reason_can_fire(self) -> None:
        # A tokenizer whose tokens are five characters wide cannot land on
        # "chest pain", and a splitter that keeps a whole sentence as one word
        # cannot land on anything. Width bites once the grid is narrower than
        # the mention.
        note = {"n": self.accepted["pair-negation"]}
        self.assertGreater(tagger_representation(note, chunked).boundary, 0)
        self.assertEqual(span_representation(note, lambda text: [(0, len(text))], 8).boundary, 1)
        # Width needs a drafted mention wider than the grid, and the only
        # drafted mention in that note is one word. `Green tea` is two.
        compound = {"n": self.accepted["compound-nested"]}
        self.assertEqual(span_representation(compound, words, 1).width, 1)
        self.assertEqual(span_representation(compound, words, 2).representable, 1)


class ContradictionTest(unittest.TestCase):
    def test_two_windows_that_disagree_withhold_the_mention(self) -> None:
        case = DECODER["decisions"]
        note = NOTES[case["note"]]
        hits = [
            Prediction(Span(h["kind"], h["start"], h["end"]), h["had"], h["score"])
            for h in note["window_hits"]
        ]
        chose = decide(hits, DECODER["threshold"])
        self.assertEqual(rows(chose.merged), note["merged"])
        self.assertEqual([list(r) for r in chose.withheld], case["withheld"])
        self.assertEqual(rows(chose.drafts), case["drafts"])


class DescriptionTest(unittest.TestCase):
    def test_the_public_descriptions_are_one_short_string_per_kind(self) -> None:
        self.assertEqual(read_descriptions(json.dumps(DESCRIPTIONS).encode()), dict(DESCRIPTIONS))
        self.assertEqual(
            list(read_descriptions(json.dumps(DESCRIPTIONS).encode())), list(ORDERED_KINDS)
        )

    def test_supplied_descriptions_are_refused_rather_than_repaired(self) -> None:
        good = dict(DESCRIPTIONS)
        for name, supplied in (
            ("not json", b"{"),
            ("not an object", b'["drink"]'),
            ("a missing kind", json.dumps({k: v for k, v in good.items() if k != "food"}).encode()),
            ("an extra key", json.dumps(good | {"mood": "no"}).encode()),
            ("a blank value", json.dumps(good | {"food": "  "}).encode()),
            ("a non-string value", json.dumps(good | {"food": 3}).encode()),
            (
                "an oversized value",
                json.dumps(good | {"food": "a" * (MAX_DESCRIPTION + 1)}).encode(),
            ),
        ):
            with self.subTest(case=name), self.assertRaises(AdapterError) as raised:
                read_descriptions(supplied)
            # A diagnostic names the rule, never the value that broke it.
            self.assertNotIn("a" * 20, str(raised.exception))


@unittest.skipUnless(
    os.environ.get("SYM_CPU_CHECK", "0") not in ("", "0"),
    "set SYM_CPU_CHECK=1 after prepare",
)
class PinnedModelTest(unittest.TestCase):
    """Opt-in, outside the default suite: builds real models from pinned assets."""

    def test_both_families_agree_between_native_and_the_cpu_graph(self) -> None:
        from sym_model.cpu import Case, fixture_cases, measure, represented

        note = next(case for case in fixture_cases() if case.name == "repeat")
        self.assertIsInstance(note, Case)
        for candidate in ("microsoft/deberta-v3-base", "fastino/gliner2-base-v1"):
            with self.subTest(candidate=candidate):
                report = measure(candidate, dict(DESCRIPTIONS), [note])
                # The exported graph decoded the same claims, lost no label and
                # no kind, and differs only in the last bits of a float.
                self.assertTrue(report["identical_claims"])
                self.assertTrue(report["identical_drafts"])
                self.assertEqual(report["kinds_dropped_by_graph"], [])
                self.assertEqual(report["labels_dropped_by_graph"], [])
                self.assertLess(report["max_score_difference"], 1e-4)
                self.assertEqual(report["labels"], 17)
                # The dynamic-shape probe is the only thing comparing the raw
                # tensors, past the lengths the sweep reaches. An empty probe
                # set, or a stage that masked a different span, has to fail here.
                probes = report["numeric_agreement"]
                self.assertEqual(len(probes), 3 if report["family"] == "tagger" else 4)
                sizes: dict[str, list[int]] = {}
                for name, probe in probes.items():
                    with self.subTest(probe=name):
                        self.assertEqual((probe["shapes_agree"], probe["masked_apart"]), (True, 0))
                        self.assertGreater(probe["positions"], 0)
                        self.assertLess(probe["max_abs_difference"], 1e-4)
                    stage = name.rpartition("_at_")[0].rstrip("_0123456789")
                    sizes.setdefault(stage, []).append(int(name.rsplit("_at_", 1)[1].split("_")[0]))
                # Every stage is compared at more than one input length, which
                # is what the dynamic axis is for. No literal here can drift.
                self.assertTrue(all(max(seen) > min(seen) for seen in sizes.values()))
                # Every accepted annotation, against this revision's own
                # boundaries. Nothing here loads weights.
                shown = represented(candidate)
                for name, counts in shown["sets"].items():
                    with self.subTest(annotations=name):
                        self.assertEqual(
                            counts["representable"]
                            + counts["policy"]
                            + counts["boundary"]
                            + counts["width"],
                            counts["mentions"],
                        )
                        # No accepted annotation is lost to this candidate's
                        # token or word boundaries, or to the grid width.
                        self.assertEqual((counts["boundary"], counts["width"]), (0, 0))
                        if counts["decoded"] is not None:
                            # Every eligible range decodes back, and some of
                            # them had to be carried across subwords.
                            self.assertEqual(counts["decoded"], counts["representable"])
                if shown["family"] == "tagger":
                    self.assertGreater(shown["sets"]["policy"]["spanning"], 0)
                if report["family"] == "gliner2":
                    # The count head is measured and never obeyed, so no
                    # auxiliary prediction can suppress every item.
                    self.assertEqual(report["fixed_count"], 1)
                    self.assertGreater(report["schema"]["real_prompt_tokens"], 0)


if __name__ == "__main__":
    unittest.main()
