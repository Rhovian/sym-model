import json
import unittest

from sym_model.records import ABSENT, Claim, RecordError, Span, read_notes, read_predictions


def note(text: str, *spans: object) -> bytes:
    return json.dumps({"id": "n", "category": "mixed", "text": text, "spans": spans}).encode()


TEA = {"kind": "drink", "start": 0, "end": 3, "had": True}
TEA_SPAN = Span("drink", 0, 3)


class NotesTest(unittest.TestCase):
    def test_unicode_offsets_and_repeated_mentions(self) -> None:
        data = note(
            "🌱 Tea, no Tea.", dict(TEA, start=2, end=5), dict(TEA, start=10, end=13, had=False)
        )
        record = read_notes(data)["n"]
        self.assertEqual(record.mentions, {Span("drink", 2, 5): True, Span("drink", 10, 13): False})
        for mention in record.mentions:
            self.assertEqual(record.text[mention.start : mention.end], "Tea")

    def test_preserve_combining_marks(self) -> None:
        text = "Cafe\u0301"
        with self.assertRaises(RecordError):
            read_notes(note(text, dict(TEA, end=4)))
        self.assertEqual(read_notes(note(text, dict(TEA, end=5)))["n"].text, text)

    def test_text_limits_and_jsonl(self) -> None:
        valid = note("a" * 4000)
        self.assertIn("n", read_notes(valid))
        for data in (
            b"",
            b"\xff",
            b"{}",
            b'{"id":"first","id":"second","category":"empty","text":"Hi","spans":[]}',
            note(" "),
            note("a" * 4001),
            note("\ud800"),
            valid + b"\n" + valid,
            valid + b"\n\n",
        ):
            with self.subTest(length=len(data)), self.assertRaises(RecordError):
                read_notes(data)

    def test_invalid_annotations_do_not_disclose_text(self) -> None:
        variants = [
            None,
            TEA | {"kind": "object"},
            TEA | {"had": 1},
            TEA | {"end": True},
            TEA | {"start": -1},
            TEA | {"end": 100},
            TEA | {"end": 0},
            TEA | {"end": 2},
            TEA | {"end": 4},
            TEA | {"score": 1},
            # The claim is authoritative, so a flag that disagrees with it is
            # refused rather than one side winning.
            TEA | {"assertion": "skipped"},
            TEA | {"subject": "other"},
            TEA | {"assertion": "elsewhere"},
            # An explicit null is a value, not a request for the default subject.
            TEA | {"subject": None},
            {key: value for key, value in TEA.items() if key != "had"},
            # A null flag names no claim, so no absence is inferred from it,
            # whoever the subject is.
            TEA | {"had": None},
            TEA | {"had": None, "subject": "other"},
            TEA | {"had": None, "subject": "unknown"},
        ]
        for span in variants:
            with self.subTest(span=span), self.assertRaises(RecordError) as error:
                read_notes(note("Tea PRIVATE", span))
            self.assertNotIn("PRIVATE", str(error.exception))
            self.assertIn("line 1, spans[0]", str(error.exception))

    def test_unrepresentable_gold_is_rejected(self) -> None:
        # Crossing spans are neither equal nor contained, so containment alone is not enough.
        crossing, green = "chest pain medication", "Green tea, no toast."
        conflicts = {
            "same offsets, kind": ("Tea", [TEA, TEA | {"kind": "food"}]),
            "same offsets, flag": ("Tea", [TEA, TEA | {"had": False}]),
            "nested compound": (green, [dict(TEA, end=9), dict(TEA, start=6, end=9)]),
            "nested compound, inner first": (green, [dict(TEA, start=6, end=9), dict(TEA, end=9)]),
            "crossing": (
                crossing,
                [dict(TEA, kind="symptom", end=10), dict(TEA, kind="medication", start=6, end=21)],
            ),
        }
        for name, (text, spans) in conflicts.items():
            with self.subTest(name=name), self.assertRaises(RecordError) as error:
                read_notes(note(text, *spans))
            self.assertEqual(str(error.exception), "line 1, spans[1]: overlapping mention")

    def test_claims_are_read_and_derived(self) -> None:
        rich = {"kind": "food", "start": 10, "end": 14, "assertion": "uncertain"}
        hedged = read_notes(note("Maybe ate rice.", rich))["n"].events[Span("food", 10, 14)]
        # A row carrying a claim need not repeat the flag, and nothing is guessed.
        # The hedge decides the draft without deciding the occurrence: no
        # suggestion, but `occurred` stays unavailable rather than becoming a denial.
        self.assertEqual((hedged.subject, hedged.occurred, hedged.drafted), ("writer", None, False))
        # A v1 negative records no reason, and the reader does not invent one.
        self.assertEqual(
            read_notes(note("Tea", TEA | {"had": False}))["n"].events[TEA_SPAN], ABSENT
        )
        # An item that was not the writer's is decisive either way, whoever it
        # belonged to and whatever the assertion says about them.
        for claim in (Claim("other", "uncertain"), Claim("nobody"), Claim("nobody", "skipped")):
            with self.subTest(subject=claim.subject, assertion=claim.assertion):
                self.assertEqual(
                    (claim.occurred, claim.drafted, claim.settled), (None, False, True)
                )
        # An unknown subject settles nothing, so its draft decision stays pending.
        unknown = Claim("unknown")
        self.assertEqual((unknown.occurred, unknown.drafted, unknown.settled), (None, None, False))
        # A flag can stand in for neither, so neither can be read back as one.
        for contradiction in ({"had": True, "assertion": "uncertain"}, {"had": False}):
            row = {"kind": "food", "start": 10, "end": 14, **contradiction, "subject": "nobody"}
            with self.subTest(row=sorted(contradiction)), self.assertRaises(RecordError):
                read_notes(note("Maybe ate rice.", row))

    def test_invalid_predictions_are_dropped(self) -> None:
        valid = TEA | {"score": 0.8}
        unsafe = [valid | {"score": value} for value in (-1, 1.01, True, float("nan"), "1")]
        unsafe += [valid | {"had": 1}, valid | {"kind": []}, valid | {"end": 4}]
        # A prediction carries no claim fields, and none of its own may be missing.
        unsafe += [
            {k: v for k, v in valid.items() if k != "score"},
            valid | {"assertion": "skipped"},
        ]
        data = json.dumps({"id": "n", "spans": [valid, *unsafe]}).encode()
        preds, dropped = read_predictions(data, read_notes(note("Tea", TEA)))
        self.assertEqual(dropped, len(unsafe))
        self.assertEqual(len(preds["n"]), 1)

    def test_explicit_abstention_required(self) -> None:
        notes = read_notes(
            note("Tea", TEA) + b"\n" + b'{"id":"b","category":"empty","text":"Hi","spans":[]}'
        )
        for data in (b'{"id":"n","spans":[]}', b'{"id":"extra","spans":[]}'):
            with self.assertRaises(RecordError):
                read_predictions(data, notes)
