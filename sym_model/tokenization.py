"""Pair each pinned tokenizer with its weights revision and check offsets offline.

`prepare` is the only networked step and caches tokenizer and configuration
assets, never weights. Every other entry point passes `local_files_only=True`,
which binds per call, so no check can reach the network whatever imported
`huggingface_hub` first or when it read `HF_HUB_OFFLINE`.
"""

import json
from pathlib import Path
from typing import Any

from . import CANDIDATES
from .records import RecordError
from .windows import Offsets, budget, recovers, windows

#: Tokenizer and configuration assets. Weight files are deliberately absent.
#: GLiNER2 keeps its encoder's positions beside the extractor config, so both
#: configuration paths are cached.
ASSETS = (
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "added_tokens.json",
    "spm.model",
    "config.json",
    "encoder_config/config.json",
)

#: Where a checkpoint may declare its position count, nearest first.
CONFIGS = ("config.json", "encoder_config/config.json")

#: An invented GLiNER2 schema prompt. Its tokens leave the note less room.
SCHEMA = "note >> symptom, food, drink, medication"

FIXTURE = Path(__file__).resolve().parents[1] / "examples/windows.json"


class NotCached(RecordError):
    """A pinned revision is absent from the local cache, which `prepare` fills."""


def fixture() -> list[dict[str, Any]]:
    """The shared consumer fixture of invented notes."""
    notes: list[dict[str, Any]] = json.loads(FIXTURE.read_text(encoding="utf-8"))["notes"]
    return notes


def prepare() -> dict[str, list[str]]:
    """Download the pinned tokenizer assets. This is the only networked step."""
    from huggingface_hub import snapshot_download

    cached = {}
    for name, spec in CANDIDATES.items():
        path = snapshot_download(name, revision=spec["revision"], allow_patterns=list(ASSETS))
        found = (item for item in Path(path).rglob("*") if item.is_file())
        cached[name] = sorted(str(item.relative_to(path)) for item in found)
    return cached


def cached(candidate: str, asset: str) -> Path | None:
    """Locate one prepared asset, or None when this revision does not ship it.

    Only a missing entry yields None. A corrupt cache or a permission problem
    raises, so an unreadable asset is never reported as an absent one.
    """
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import EntryNotFoundError, LocalEntryNotFoundError

    try:
        return Path(
            hf_hub_download(
                candidate,
                asset,
                revision=CANDIDATES[candidate]["revision"],
                local_files_only=True,
            )
        )
    except EntryNotFoundError, LocalEntryNotFoundError:
        return None


def load(candidate: str) -> Any:
    """Load one pinned tokenizer from the cache, pinned to the weights revision."""
    from transformers import AutoTokenizer

    try:
        return AutoTokenizer.from_pretrained(
            candidate, revision=CANDIDATES[candidate]["revision"], local_files_only=True
        )
    except OSError:
        # `transformers` reports an uncached revision as a bare OSError, so ask
        # the cache which it is. An unreadable asset still raises as itself.
        if cached(candidate, "tokenizer_config.json") is None:
            raise NotCached("tokenizer assets are not cached, run prepare first") from None
        raise


def offsets(tokenizer: Any) -> Offsets:
    """Adapt a fast tokenizer to the window module's offset callback."""
    if not tokenizer.is_fast:
        raise RecordError("offset mapping needs a fast tokenizer")

    def encode(text: str) -> list[tuple[int, int]]:
        if not text:
            return []
        return [
            (int(first), int(stop))
            for first, stop in tokenizer(
                text, add_special_tokens=False, return_offsets_mapping=True
            )["offset_mapping"]
        ]

    return encode


def positions(candidate: str) -> tuple[int | None, str | None]:
    """The positions the checkpoint declares and the file that declared them.

    Returns `(None, None)` only when no cached configuration names a position
    count, which leaves the lock's window unverified rather than confirmed.
    """
    for asset in CONFIGS:
        path = cached(candidate, asset)
        if path is None:
            continue
        value = json.loads(path.read_text(encoding="utf-8")).get("max_position_embeddings")
        if isinstance(value, int):
            return value, asset
    return None, None


def parity(candidate: str, tokenizer: Any, notes: list[dict[str, Any]]) -> dict[str, object] | None:
    """Compare an already loaded tokenizer against the pinned SentencePiece model.

    `transformers` 5 builds a fast tokenizer from `spm.model` when a repository
    ships no `tokenizer.json`, so the released file is a conversion. Equivalence
    has to be measured against the pinned original, not assumed.
    """
    path = cached(candidate, "spm.model")
    if path is None:
        return None
    import sentencepiece

    reference = sentencepiece.SentencePieceProcessor(model_file=str(path))
    same_count = identical = 0
    cases = [note["text"] for note in notes] + ["a" * 30]
    for text in cases:
        pieces = tokenizer.convert_ids_to_tokens(
            tokenizer(text, add_special_tokens=False)["input_ids"]
        )
        expected = reference.encode(text, out_type=str)
        same_count += len(pieces) == len(expected)
        identical += pieces == expected
    return {
        "packaged_tokenizer_json": cached(candidate, "tokenizer.json") is not None,
        "cases": len(cases),
        "same_token_count": same_count,
        "identical_pieces": identical,
    }


def check(candidate: str) -> dict[str, object]:
    """Window every fixture note with the real tokenizer and recover each mention."""
    tokenizer = load(candidate)
    encode = offsets(tokenizer)
    special = int(tokenizer.num_special_tokens_to_add())
    schema = len(encode(SCHEMA)) if CANDIDATES[candidate]["family"] == "gliner2" else 0
    declared, source = positions(candidate)
    locked = CANDIDATES[candidate]["window"]
    # Never offer the model more positions than its own configuration allows.
    limit = budget(min(locked, declared or locked), special=special, schema=schema)
    notes = fixture()
    mentions = unrecovered = over = panes = cut = 0
    for note in notes:
        text = note["text"]
        wanted = {(m["start"], m["end"]) for m in note["mentions"]}
        mentions += len(wanted)
        # The real budget holds a whole fixture note, so repeat at the fixture's
        # small budget to exercise overlap and the oversize-sentence fallback.
        for size in dict.fromkeys((limit, note["budget"])):
            reached = set()
            for pane in windows(text, encode, size):
                panes += 1
                cut += pane.cut
                over += pane.tokens > size
                reached |= {span for span in wanted if recovers(pane, text, encode, span)}
            unrecovered += len(wanted - reached)
    return {
        "revision": CANDIDATES[candidate]["revision"],
        "tokenizer": type(tokenizer).__name__,
        "fast": bool(tokenizer.is_fast),
        "vocabulary": len(tokenizer),
        "lock_window": locked,
        "declared_positions": declared,
        "positions_source": source,
        "special_tokens": special,
        "schema_tokens": schema,
        "content_budget": limit,
        "windows": panes,
        "cut_windows": cut,
        "windows_over_budget": over,
        "mentions": mentions,
        "unrecovered": unrecovered,
        "sentencepiece": parity(candidate, tokenizer, notes),
    }
