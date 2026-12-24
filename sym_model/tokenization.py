"""Pair each pinned tokenizer with its weights revision and check offsets offline.

`prepare` is the only networked step and caches tokenizer and configuration
assets, never weights. Every other entry point passes `local_files_only=True`,
which binds per call, so no check can reach the network whatever imported
`huggingface_hub` first or when it read `HF_HUB_OFFLINE`.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import CANDIDATES
from .records import RecordError
from .windows import Offsets, budget, recovers, windows

#: Aggregate parity counts: how many cases agreed on each measure.
type ParityT = dict[str, int]

#: One case's token ids and the raw offsets beside them, position for position.
type Encoding = tuple[list[int], list[tuple[int, int]]]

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

#: The two assets that decide how a fast tokenizer is obtained. Each candidate
#: declares which of them its revision ships, as `tokenizer_assets` in the lock.
PACKAGING = ("tokenizer.json", "spm.model")

#: An invented GLiNER2 schema prompt. Its tokens leave the note less room.
SCHEMA = "note >> symptom, food, drink, medication"

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = ROOT / "examples/windows.json"

#: A run of one character long enough for the unigram's costs to tie. It is the
#: only case where a pinned tokenizer and its bundled model disagree on which
#: token carries which id, so it is compared beside the fixture notes.
TIE = "a" * 30


class NotCached(RecordError):
    """A pinned revision is absent from the local cache, which `prepare` fills."""


def fixture() -> list[dict[str, Any]]:
    """The shared consumer fixture of invented notes."""
    notes: list[dict[str, Any]] = json.loads(FIXTURE.read_text(encoding="utf-8"))["notes"]
    return notes


def cases(notes: list[dict[str, Any]]) -> list[str]:
    """Every fixture note plus the tie, built once so both comparisons share it."""
    return [note["text"] for note in notes] + [TIE]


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


@dataclass(frozen=True)
class Inventory:
    """Every asset path this check will consult, resolved once.

    One resolution bound to one load. Resolving an asset twice let a `prepare`
    land in between, so a report could call a file missing and still measure it,
    or call the shipped file present while it had measured the fallback.
    """

    candidate: str
    declared: tuple[str, ...]
    #: Asset name to resolved path, for every asset that resolved at all.
    found: dict[str, Path]

    @property
    def missing(self) -> list[str]:
        """Declared packaging the cache does not hold."""
        return [name for name in self.declared if name not in self.found]

    @property
    def undeclared(self) -> list[str]:
        """Packaging the cache holds that the lock does not declare."""
        return [name for name in PACKAGING if name in self.found and name not in self.declared]


def inventory(candidate: str) -> Inventory:
    """Resolve the packaging and configuration this revision's check will read.

    Offline an absent file cannot be told from a partial cache, so the packaging
    fact is declared as `tokenizer_assets` in [the lock](../models.lock.toml) and
    the cache is compared with it in both directions.
    """
    wanted = (*PACKAGING, *CONFIGS, "tokenizer_config.json")
    found = {name: path for name in wanted if (path := cached(candidate, name)) is not None}
    return Inventory(
        candidate=candidate,
        declared=tuple(CANDIDATES[candidate].get("tokenizer_assets", ())),
        found=found,
    )


def snapshot(held: Inventory) -> Path:
    """The cache directory holding this revision, verified to be that revision.

    A repository id is ambiguous: `transformers` resolves a matching local
    directory before the cache, so a checkout holding one would be loaded while
    the report still named the lock's revision. The hub stores a snapshot under
    the commit it came from, so the directory name is the identity check.
    """
    marker = held.found.get("tokenizer_config.json")
    if marker is None:
        raise NotCached("tokenizer assets are not cached, run prepare first")
    # Unreachable while `cached` resolves through the revision; a layout guard.
    if marker.parent.name != CANDIDATES[held.candidate]["revision"]:
        raise RecordError("cached tokenizer does not sit under the pinned revision")
    return marker.parent


def load(held: Inventory) -> Any:
    """Load one pinned tokenizer from the cache directory for its revision."""
    from transformers import AutoTokenizer

    return AutoTokenizer.from_pretrained(str(snapshot(held)), local_files_only=True)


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


def positions(held: Inventory) -> tuple[int | None, str | None]:
    """The positions the checkpoint declares and the file that declared them.

    Returns `(None, None)` only when no cached configuration names a position
    count, which leaves the lock's window unverified rather than confirmed.
    """
    for asset in CONFIGS:
        path = held.found.get(asset)
        if path is None:
            continue
        value = json.loads(path.read_text(encoding="utf-8")).get("max_position_embeddings")
        if isinstance(value, int):
            return value, asset
    return None, None


def encoded(tokenizer: Any, texts: list[str], *, bounded: bool) -> list[Encoding]:
    """Ids and offsets for every case, encoded once for this mode.

    Offsets are requested in both modes. A reload can return the same ids and
    specials while moving a span, and that only shows up where the offsets were
    asked for, so a bounded comparison without them proves nothing about them.
    """
    found = []
    for text in texts:
        call = tokenizer(text, add_special_tokens=bounded, return_offsets_mapping=True)
        found.append(
            (
                [int(value) for value in call["input_ids"]],
                [(int(first), int(stop)) for first, stop in call["offset_mapping"]],
            )
        )
    return found


def parity(source: Path, texts: list[str], plain: list[Encoding]) -> ParityT:
    """Compare the loaded tokenizer against the pinned SentencePiece model.

    `transformers` 5 builds a fast tokenizer from `spm.model` when a repository
    ships no `tokenizer.json`, so the released file is a conversion and has to
    be measured against the pinned original. The binding reports code point
    offsets directly, so both sides are already in these coordinates and the
    comparison is positionwise on ids and on raw offsets.
    """
    import sentencepiece

    reference = sentencepiece.SentencePieceProcessor(model_file=str(source))
    same_count = same_ids = same_offsets = 0
    for text, (ids, marks) in zip(texts, plain, strict=True):
        expected = reference.encode(text, return_type="offset_mapping")
        wanted = [(int(first), int(stop)) for first, stop in expected["offsets"]]
        same_count += len(ids) == len(expected["ids"])
        same_ids += ids == list(expected["ids"])
        same_offsets += marks == wanted
    return {
        "cases": len(texts),
        "same_token_count": same_count,
        "identical_ids": same_ids,
        "identical_offsets": same_offsets,
    }


def conversion(
    tokenizer: Any, held: Inventory, texts: list[str], encodings: tuple[list[Encoding], ...]
) -> dict[str, Any]:
    """Derive the converted `tokenizer.json` and reload that exact file.

    The whole tokenizer is written, because the configuration decides the
    special tokens that bound a model input, into a directory that lives only
    for this call. The reload reads that directory; nothing is published and no
    later run can see these bytes. See
    [the contract](../docs/tokenization.md#deriving-the-converted-file).
    """
    import tempfile

    from transformers import AutoTokenizer

    with tempfile.TemporaryDirectory(prefix="sym-tokenizer-") as staging:
        tokenizer.save_pretrained(staging)
        digest = hashlib.sha256((Path(staging) / "tokenizer.json").read_bytes()).hexdigest()
        back = AutoTokenizer.from_pretrained(staging, local_files_only=True)
        agreed = [
            sum(
                before == after
                for before, after in zip(mode, encoded(back, texts, bounded=bounded), strict=True)
            )
            for bounded, mode in zip((False, True), encodings, strict=True)
        ]
        specials = int(back.num_special_tokens_to_add())
    pinned = CANDIDATES[held.candidate].get("tokenizer_json_sha256")
    return {
        "source_sha256": hashlib.sha256(held.found["spm.model"].read_bytes()).hexdigest(),
        "derived_sha256": digest,
        "pinned_sha256": pinned,
        "reproduces_pinned": pinned is not None and digest == pinned,
        "cases": len(texts),
        "same_unbounded": agreed[0],
        "same_bounded": agreed[1],
        "special_tokens": int(tokenizer.num_special_tokens_to_add()),
        "reload_special_tokens": specials,
    }


def blockers(report: dict[str, Any]) -> list[str]:
    """Why this revision cannot be released yet. An empty list is the only pass.

    The gate is a verdict so [#27](https://github.com/Rhovian/sym-model/issues/27)
    does not re-derive one. It refuses on absent evidence as well as on a
    mismatch and never exits early on absence: a declared asset the cache does
    not hold is a fault in itself, since reading that absence as "ships none"
    let a partial cache skip the comparison it was meant to fail. An empty list
    means these checks found nothing, not that the build is releasable: it is
    fixture-scale, with no accuracy, export or device evidence, and no approval.
    """
    reasons: list[str] = []
    if report["declared_positions"] is None:
        reasons.append("window unverified: no cached configuration declares a position count")
    if report["windows_over_budget"]:
        reasons.append("a window exceeds its own budget, so inference would truncate it")
    if report["unrecovered"]:
        reasons.append("some fixture mention is recovered by no window")
    if not report["declared_assets"]:
        reasons.append("the lock declares no tokenizer assets for this revision")
    for name in report["missing_assets"]:
        reasons.append(f"the lock declares {name} and this cache does not hold it")
    for name in report["undeclared_assets"]:
        reasons.append(f"this cache holds {name} and the lock does not declare it")
    reasons += _parity_faults(report)
    reasons += _conversion_faults(report)
    return reasons


def _parity_faults(report: dict[str, Any]) -> list[str]:
    """Faults against the pinned SentencePiece model this revision bundles."""
    if "spm.model" not in report["declared_assets"]:
        return []
    spm = report["sentencepiece"]
    if spm is None:
        return ["no parity evidence against the pinned SentencePiece model"]
    reasons = []
    if spm["same_token_count"] != spm["cases"]:
        reasons.append("token counts differ from the pinned SentencePiece model")
    if spm["identical_ids"] != spm["cases"]:
        reasons.append("token ids differ from the pinned SentencePiece model")
    if spm["identical_offsets"] != spm["cases"]:
        reasons.append("token offsets differ from the pinned SentencePiece model")
    return reasons


def _conversion_faults(report: dict[str, Any]) -> list[str]:
    """Faults in the derived file's digest and its reload, in both modes.

    A conversion exists only where the revision ships the model and not the
    file. Declaring neither is a fault above, not a missing reload.
    """
    declared = report["declared_assets"]
    if "spm.model" not in declared or "tokenizer.json" in declared:
        return []
    derived = report["conversion"]
    if derived is None:
        return ["no reload evidence for a tokenizer.json that is derived on load"]
    reasons = []
    if not derived["reproduces_pinned"]:
        reasons.append("the derived tokenizer.json does not reproduce the digest in the lock")
    for mode in ("same_unbounded", "same_bounded"):
        if derived[mode] != derived["cases"]:
            reasons.append(f"reloading the derived tokenizer.json changes ids or offsets ({mode})")
    if derived["reload_special_tokens"] != derived["special_tokens"]:
        reasons.append("reloading the derived tokenizer.json changes the special tokens")
    # Reproduced and reloaded is still not shipped. Making a derived file the
    # release tokenizer is a roster and lock decision, not this check's.
    reasons.append("the release tokenizer would be a derived artifact, needing owner approval")
    return reasons


def check(candidate: str) -> dict[str, Any]:
    """Window every fixture note with the real tokenizer and recover each mention."""
    held = inventory(candidate)
    tokenizer = load(held)
    encode = offsets(tokenizer)
    special = int(tokenizer.num_special_tokens_to_add())
    schema = len(encode(SCHEMA)) if CANDIDATES[candidate]["family"] == "gliner2" else 0
    declared, declared_in = positions(held)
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
    texts = cases(notes)
    source = held.found.get("spm.model") if "spm.model" in held.declared else None
    converts = source is not None and "tokenizer.json" not in held.declared
    # One set of evaluation encodings per mode, shared by both comparisons, and
    # encoded only for a revision that has something to compare them against.
    plain = encoded(tokenizer, texts, bounded=False) if source is not None else []
    bounded = encoded(tokenizer, texts, bounded=True) if converts else []
    report: dict[str, Any] = {
        "revision": CANDIDATES[candidate]["revision"],
        "tokenizer": type(tokenizer).__name__,
        "fast": bool(tokenizer.is_fast),
        "vocabulary": len(tokenizer),
        "lock_window": locked,
        "declared_positions": declared,
        "positions_source": declared_in,
        "special_tokens": special,
        "schema_tokens": schema,
        "content_budget": limit,
        "windows": panes,
        "cut_windows": cut,
        "windows_over_budget": over,
        "mentions": mentions,
        "unrecovered": unrecovered,
        # Declared by the lock, not inferred from what this cache happens to
        # hold, so a partial cache is a fault instead of an exemption.
        "declared_assets": list(held.declared),
        "missing_assets": held.missing,
        "undeclared_assets": held.undeclared,
        "sentencepiece": parity(source, texts, plain) if source is not None else None,
        "conversion": conversion(tokenizer, held, texts, (plain, bounded)) if converts else None,
    }
    report["release_blocked"] = blockers(report)
    return report
