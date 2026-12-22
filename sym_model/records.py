"""Read invented notes and scored mentions in the original Unicode coordinates."""

import hashlib
import json
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass

KINDS = frozenset({"symptom", "food", "drink", "medication"})
MAX_CHARS = 4000


class RecordError(ValueError):
    """Safe to display. Never interpolate input values into these errors."""


def digest(data: bytes) -> str:
    """Shared by every aggregate report so input hashes are comparable."""
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Span:
    kind: str
    start: int
    end: int


@dataclass(frozen=True)
class Note:
    category: str
    text: str
    mentions: dict[Span, bool]


@dataclass(frozen=True)
class Prediction:
    span: Span
    had: bool
    score: float


def _word(char: str) -> bool:
    return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")


def _span(raw: object, text: str, *, scored: bool) -> tuple[Span, bool]:
    fields = {"kind", "start", "end", "had"}
    if scored:
        fields.add("score")
    if not isinstance(raw, dict) or raw.keys() != fields:
        raise RecordError("unexpected span fields")
    kind, start, end, had = raw["kind"], raw["start"], raw["end"], raw["had"]
    if not isinstance(kind, str) or kind not in KINDS or type(had) is not bool:
        raise RecordError("invalid kind or had")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise RecordError("invalid start or end")
    if not _word(text[start]) or not _word(text[end - 1]):
        raise RecordError("span must start and end on word characters")
    if (start and _word(text[start - 1])) or (end < len(text) and _word(text[end])):
        raise RecordError("span splits a word")
    return Span(kind, start, end), had


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("repeated JSON field")
    return fields


def _rows(
    data: bytes, fields: set[str]
) -> Iterator[tuple[int, str, list[object], dict[str, object]]]:
    if not data:
        raise RecordError("empty input")
    seen: set[str] = set()
    for line, raw in enumerate(data.splitlines(), 1):
        try:
            row = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        except ValueError, RecursionError:
            raise RecordError(f"line {line}: expected UTF-8 JSON") from None
        if not isinstance(row, dict) or row.keys() != fields:
            raise RecordError(f"line {line}: unexpected record fields")
        key, spans = row["id"], row["spans"]
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise RecordError(f"line {line}: missing or duplicate id")
        if not isinstance(spans, list):
            raise RecordError(f"line {line}: expected a spans array")
        seen.add(key)
        yield line, key, spans, row


def read_notes(data: bytes) -> dict[str, Note]:
    notes = {}
    for line, key, spans, row in _rows(data, {"id", "category", "text", "spans"}):
        text, category = row["text"], row["category"]
        if not isinstance(category, str) or not category.strip():
            raise RecordError(f"line {line}: invalid category")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS:
            raise RecordError(f"line {line}: invalid text length")
        if any(unicodedata.category(c) == "Cs" for c in text):
            raise RecordError(f"line {line}: invalid Unicode text")
        mentions: dict[Span, bool] = {}
        for index, raw in enumerate(spans):
            try:
                span, had = _span(raw, text, scored=False)
            except RecordError as exc:
                raise RecordError(f"line {line}, spans[{index}]: {exc}") from None
            # Repeated, nested, crossing and same-offset mentions are unrepresentable gold.
            if any(span.start < other.end and other.start < span.end for other in mentions):
                raise RecordError(f"line {line}, spans[{index}]: overlapping mention")
            mentions[span] = had
        notes[key] = Note(category, text, mentions)
    return notes


def read_predictions(
    data: bytes, notes: dict[str, Note]
) -> tuple[dict[str, list[Prediction]], int]:
    predictions: dict[str, list[Prediction]] = {}
    dropped = 0
    for line, key, spans, _ in _rows(data, {"id", "spans"}):
        if key not in notes:
            raise RecordError(f"line {line}: unknown prediction id")
        predictions[key] = []
        for raw in spans:
            try:
                span, had = _span(raw, notes[key].text, scored=True)
            except RecordError:
                dropped += 1
                continue
            assert isinstance(raw, dict)
            score = raw["score"]
            if type(score) not in (int, float) or not 0 <= score <= 1:
                dropped += 1
                continue
            predictions[key].append(Prediction(span, had, score))
    if predictions.keys() != notes.keys():
        raise RecordError("missing prediction record, use an empty array for abstention")
    return predictions, dropped
