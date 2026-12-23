"""Audit invented notes for duplication across dataset splits without revealing text.

Runs as `python -m sym_model.audit --split train=a.jsonl --split dev=b.jsonl` so
that a custodian can audit a boundary without the shared scorer entry point.

Nothing here reads predictions, opens held-out files or writes note text. Reports
carry aggregate counts, optional line numbers and SHA-256 digests of the raw split
bytes, so a custodian can hand the attestation to the freeze in `docs/protocol.md`.

The normalization, denominator and degenerate-note rules below are working
assumptions recorded in `docs/duplicates.md`, not approved policy.
"""

import argparse
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path

from .records import RecordError, _unique_fields, read_notes, word

#: Words per shingle. The five-word threshold comes from the issue.
SHINGLE_WORDS = 5
#: A pair at or above this containment leaks. The boundary is inclusive.
THRESHOLD = 0.5
NORMALIZATION = "nfkc-casefold-word-runs"
ATTESTED = ("name", "notes", "sha256")
DENOMINATOR = "min_distinct_shingles"

type Shingle = tuple[str, ...]


@dataclass(frozen=True)
class Row:
    """Where a note sits. A line number names no writer, id or text."""

    split: str
    line: int


@dataclass(frozen=True)
class Pair:
    """One leaking relation. `overlap` is null for a grouping match."""

    kind: str
    overlap: float | None
    rows: tuple[Row, ...]


@dataclass(frozen=True)
class Split:
    name: str
    notes: int
    short_notes: int
    repetitive_notes: int
    sha256: str


@dataclass(frozen=True)
class Audit:
    splits: tuple[Split, ...]
    leaks: dict[str, int]
    pairs: tuple[Pair, ...]
    grouping: dict[str, object] | None

    @property
    def status(self) -> str:
        return "leak" if self.pairs else "clean"

    def _aggregate(self, *, attested: bool) -> dict[str, object]:
        """The one representation both projections restrict. No text, ids or keys."""
        splits = [vars(split) for split in self.splits]
        if attested:
            # A freeze record keeps the binding fields; diagnostics stay in the report.
            splits = [{key: row[key] for key in ATTESTED} for row in splits]
        return {
            "normalization": NORMALIZATION,
            "shingle_words": SHINGLE_WORDS,
            "denominator": DENOMINATOR,
            "threshold": THRESHOLD,
            "splits": splits,
            "grouping": self.grouping,
            "leaks": self.leaks,
        }

    def report(self, *, rows: bool) -> dict[str, object]:
        report: dict[str, object] = {
            "schema_version": 1,
            "status": self.status,
            **self._aggregate(attested=False),
        }
        if rows:
            report["pairs"] = [
                {
                    "kind": pair.kind,
                    "overlap": pair.overlap,
                    "rows": [vars(row) for row in pair.rows],
                }
                for pair in self.pairs
            ]
        return report

    def attestation(self, *, created_at: str, source_revision: str | None) -> dict[str, object]:
        """The minimal record a freeze consumes. No ids, paths, text or rows."""
        if self.grouping is None:
            raise RecordError("an attestation needs grouping evidence, supply the group file")
        return {
            "attestation_version": 1,
            "check": "cross_split_duplicates",
            "created_at": created_at,
            "source_revision": source_revision,
            **self._aggregate(attested=True),
            "status": self.status,
        }


@dataclass(frozen=True)
class _Print:
    line: int
    text: str
    shingles: frozenset[Shingle]
    positions: int

    @property
    def repetitive(self) -> bool:
        """Repeated wording collapses the distinct set. See `docs/duplicates.md`."""
        return len(self.shingles) * 2 < self.positions


def terms(text: str) -> list[str]:
    """Casefolded word runs of NFKC `text`, using the reader's word characters."""
    runs = groupby(unicodedata.normalize("NFKC", text), key=word)
    return ["".join(run).casefold() for keep, run in runs if keep]


def _fingerprint(line: int, text: str) -> _Print:
    found = terms(text)
    # Fewer than SHINGLE_WORDS words leaves no shingle: exact match only.
    positions = max(len(found) - SHINGLE_WORDS + 1, 0)
    shingles = (tuple(found[at : at + SHINGLE_WORDS]) for at in range(positions))
    return _Print(line, " ".join(found), frozenset(shingles), positions)


def _containment(left: _Print, right: _Print) -> float:
    if not left.shingles or not right.shingles:
        return 0.0
    return len(left.shingles & right.shingles) / min(len(left.shingles), len(right.shingles))


def _lineage(data: bytes) -> dict[str, list[str]]:
    """Read `{"id": ..., "group": ...}` memberships, one row per relation.

    A note joins every group it is declared in, so a minimal pair, template
    family and author or generator lineage on one note are all retained and all
    checked. Repeating an id is how a second relation is declared; repeating the
    same pair is a mistake and stops the audit.
    """
    if not data:
        raise RecordError("empty group input")
    declared: dict[str, list[str]] = {}
    for line, raw in enumerate(data.splitlines(), 1):
        try:
            # The note reader's contract: repeated JSON fields and runaway nesting
            # are rejected, so a second "group" field cannot silently win.
            row = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        except ValueError, RecursionError:
            raise RecordError(f"group line {line}: expected UTF-8 JSON") from None
        if not isinstance(row, dict) or row.keys() != {"id", "group"}:
            raise RecordError(f"group line {line}: unexpected group fields")
        key, group = row["id"], row["group"]
        if not isinstance(key, str) or not key.strip():
            raise RecordError(f"group line {line}: missing id")
        if not isinstance(group, str) or not group.strip():
            raise RecordError(f"group line {line}: invalid group")
        memberships = declared.setdefault(key, [])
        if group in memberships:
            raise RecordError(f"group line {line}: repeated membership")
        memberships.append(group)
    return declared


def audit(splits: dict[str, bytes], *, groups: bytes | None = None) -> Audit:
    """Compare every pair of splits. Raises `RecordError` on unreadable input."""
    if len(splits) < 2:
        raise RecordError("compare at least two splits")
    # read_notes stops on any blank or malformed line, so position implies line.
    prints = {
        name: {
            key: _fingerprint(line, note.text)
            for line, (key, note) in enumerate(read_notes(data).items(), 1)
        }
        for name, data in splits.items()
    }
    names = list(splits)
    leaks = {"exact": 0, "overlap": 0, "grouped": 0}
    pairs: list[Pair] = []
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            for one in prints[left].values():
                for other in prints[right].values():
                    if one.text == other.text:
                        kind, value = "exact", 1.0
                    else:
                        value = _containment(one, other)
                        if value < THRESHOLD:
                            continue
                        kind = "overlap"
                    leaks[kind] += 1
                    pairs.append(Pair(kind, value, (Row(left, one.line), Row(right, other.line))))

    grouping: dict[str, object] | None = None
    if groups is not None:
        declared = _lineage(groups)
        held: dict[str, list[Row]] = {}
        ungrouped = 0
        for name in names:
            for key, one in prints[name].items():
                memberships = declared.get(key, ())
                if not memberships:
                    ungrouped += 1
                for group in memberships:
                    held.setdefault(group, []).append(Row(name, one.line))
        # One pair per crossing relation, so a note that crosses on both its
        # template and its author is reported twice, once for each.
        for rows in held.values():
            if len({row.split for row in rows}) > 1:
                leaks["grouped"] += 1
                pairs.append(Pair("grouped", None, tuple(rows)))
        grouping = {
            "sha256": hashlib.sha256(groups).hexdigest(),
            "declared_notes": len(declared),
            # Distinct relations present in the audited splits, not row count.
            "groups": len(held),
            "crossing_groups": leaks["grouped"],
            # Freeze-blocking for #2: undeclared notes carry no lineage evidence.
            "ungrouped_notes": ungrouped,
        }

    return Audit(
        tuple(
            Split(
                name,
                len(prints[name]),
                sum(1 for one in prints[name].values() if not one.positions),
                sum(1 for one in prints[name].values() if one.repetitive),
                hashlib.sha256(splits[name]).hexdigest(),
            )
            for name in names
        ),
        {**leaks, "pairs": len(pairs)},
        tuple(pairs),
        grouping,
    )


def _named(value: str) -> tuple[str, Path]:
    name, found, path = value.partition("=")
    if not found or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", name):
        raise argparse.ArgumentTypeError("use NAME=PATH with a short lowercase split name")
    return name, Path(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split",
        type=_named,
        action="append",
        required=True,
        metavar="NAME=PATH",
        help="a labeled split to compare, given at least twice",
    )
    parser.add_argument("--groups", type=Path, help="lineage rows, required for an attestation")
    parser.add_argument("--rows", action="store_true", help="include split and line references")
    parser.add_argument("--attest", type=Path, metavar="PATH", help="write a new attestation")
    args = parser.parse_args()
    named: list[tuple[str, Path]] = args.split
    splits = dict(named)
    if len(splits) != len(named):
        parser.error("name each split once")
    try:
        groups = args.groups.read_bytes() if args.groups else None
        checked = audit({name: path.read_bytes() for name, path in splits.items()}, groups=groups)
        report = checked.report(rows=args.rows)
        if args.attest:
            # Read-only reuse, so an attestation records provenance like every report.
            from .__main__ import source_revision

            attestation = checked.attestation(
                created_at=datetime.now(UTC).isoformat(), source_revision=source_revision()
            )
            with args.attest.open("x", encoding="utf-8") as file:
                json.dump(attestation, file, indent=2)
                file.write("\n")
    except RecordError as exc:
        parser.error(str(exc))
    except FileExistsError:
        parser.error("attestation file already exists, choose another name")
    except OSError:
        parser.error("could not read a split or create the attestation")
    print(json.dumps(report, indent=2, allow_nan=False))
    if checked.status != "clean":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
