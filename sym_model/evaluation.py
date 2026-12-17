"""Dev evaluation with exact boundaries and one credit per mention."""

from .records import Note, Prediction, RecordError

type Metrics = dict[str, float | int | None]


def evaluate(
    notes: dict[str, Note], predictions: dict[str, list[Prediction]], threshold: float
) -> Metrics:
    if not 0 <= threshold <= 1:
        raise RecordError("threshold must be between 0 and 1")
    if not notes or notes.keys() != predictions.keys():
        raise RecordError("expected matching nonempty note and prediction sets")

    items = found = wrong_items = wrong_notes = empty_drafts = negative_hits = 0
    ramble_items = ramble_found = 0
    for key, note in notes.items():
        expected = {span for span, had in note.mentions.items() if had}
        drafts = {p.span for p in predictions[key] if p.had and p.score >= threshold}
        hits = len(expected & drafts)
        errors = drafts - expected
        items += len(expected)
        found += hits
        wrong_notes += bool(errors)
        wrong_items += len(errors)
        if not expected:
            empty_drafts += len(drafts)
        if note.category == "ramble":
            ramble_items += len(expected)
            ramble_found += hits
        # Count an explicitly absent mention even if its predicted kind is wrong.
        negatives = {(s.start, s.end) for s, had in note.mentions.items() if not had}
        negative_hits += sum((s.start, s.end) in negatives for s in errors)

    return {
        "notes": len(notes),
        "wrong_notes": wrong_notes,
        "wrong_note_rate": wrong_notes / len(notes),
        "wrong_items": wrong_items,
        "drafts_on_empty_notes": empty_drafts,
        "drafts_on_negative_mentions": negative_hits,
        "found": found,
        "items": items,
        "recall": found / items if items else None,
        "ramble_found": ramble_found,
        "ramble_items": ramble_items,
        "ramble_recall": ramble_found / ramble_items if ramble_items else None,
    }
