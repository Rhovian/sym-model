"""Audit invented notes for duplication across dataset splits without revealing text.

Runs as `python -m sym_model.audit --split train=a.jsonl --split dev=b.jsonl` so
that a custodian can audit a boundary without the shared scorer entry point.

Nothing here reads predictions, opens held-out files or writes note text. Reports
carry aggregate counts, optional line numbers and SHA-256 digests of the raw split
bytes, so a custodian can hand the attestation to the freeze in `docs/protocol.md`.

Note identity, the relation vocabulary, the normalization, the denominator and the
degenerate-note rules below are working assumptions recorded in
`docs/duplicates.md`, not approved policy.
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
from typing import NamedTuple

from .records import RecordError, _unique_fields, read_notes, word

#: Words per shingle. The five-word threshold comes from the issue.
SHINGLE_WORDS = 5
#: A pair at or above this containment leaks. The boundary is inclusive.
THRESHOLD = 0.5
NORMALIZATION = "nfkc-casefold-word-runs"
ATTESTED = ("name", "notes", "sha256")
DENOMINATOR = "min_distinct_shingles"
#: A relation may be declared without a key, saying which absence it is.
STATES = ("unknown", "inapplicable")


class Relation(NamedTuple):
    """One row of the relation table published in `docs/duplicates.md`."""

    required: bool
    repeatable: bool = False
    refused: tuple[str, ...] = ()


#: Issue 18's relation vocabulary, in issue 23's primary-cluster precedence: the
#: first relation with a known key wins, so a known writer outranks a known
#: template family. Required relations, order and refused states are provisional,
#: published in `docs/duplicates.md`, and carried nowhere else here.
TABLE: dict[str, Relation] = {
    "author": Relation(required=True, refused=("inapplicable",)),
    "template": Relation(required=True),
    "lineage": Relation(required=False),
    "pair": Relation(required=False, repeatable=True),
}
#: Issue 36's coverage verdict over the audited notes. A freeze needs COMPLETE,
#: and an audit with no grouping file at all publishes no verdict at all.
PARTIAL, COMPLETE = "partial", "complete"

type Shingle = tuple[str, ...]
#: Relation kind to declared keys. An empty list is a declared absence.
type Declared = dict[str, dict[str, list[str]]]


@dataclass(frozen=True)
class Row:
    """Where a note was found. A line number names no writer, id or text.

    A row location is not an identity: re-sorting a file moves every row and
    renames nothing. See `docs/duplicates.md#what-identifies-a-note`.
    """

    split: str
    line: int


@dataclass(frozen=True)
class Finding:
    """One finding. `overlap` is null wherever no containment was measured."""

    kind: str
    overlap: float | None
    rows: tuple[Row, ...]


@dataclass(frozen=True)
class Split:
    name: str
    notes: int
    short_notes: int
    empty_notes: int
    repetitive_notes: int
    sha256: str


@dataclass(frozen=True)
class Audit:
    """`counts` is the published tally; `findings` carries each finding's rows,
    one entry per finding, because a crossing relation can span three splits."""

    splits: tuple[Split, ...]
    counts: dict[str, int]
    findings: tuple[Finding, ...]
    grouping: dict[str, object] | None

    @property
    def status(self) -> str:
        return "finding" if self.findings else "clean"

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
            "findings": self.counts,
        }

    def report(self, *, rows: bool) -> dict[str, object]:
        report: dict[str, object] = {
            "schema_version": 2,
            "status": self.status,
            **self._aggregate(attested=False),
        }
        if rows:
            report["locations"] = [
                {
                    "kind": finding.kind,
                    "overlap": finding.overlap,
                    "rows": [vars(row) for row in finding.rows],
                }
                for finding in self.findings
            ]
        return report

    def attestation(self, *, created_at: str, source_revision: str | None) -> dict[str, object]:
        """The minimal record a freeze consumes. No ids, paths, text or rows."""
        if self.grouping is None:
            raise RecordError("an attestation needs grouping evidence, supply the group file")
        return {
            "attestation_version": 2,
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
    words: int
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
    return _Print(line, " ".join(found), len(found), frozenset(shingles), positions)


def _containment(left: _Print, right: _Print) -> float:
    if not left.shingles or not right.shingles:
        return 0.0
    return len(left.shingles & right.shingles) / min(len(left.shingles), len(right.shingles))


def _declaration(line: int, row: object) -> tuple[str, str, str | None, str | None]:
    """One `{"id", "relation", "key" | "state"}` row, validated against the vocabularies."""
    if not isinstance(row, dict):
        raise RecordError(f"group line {line}: expected a declaration object")
    if "group" in row:
        raise RecordError(f"group line {line}: version 1 membership row, see docs/duplicates.md")
    if row.keys() not in ({"id", "relation", "key"}, {"id", "relation", "state"}):
        raise RecordError(f"group line {line}: unexpected group fields")
    key, relation = row["id"], row["relation"]
    if not isinstance(key, str) or not key.strip():
        raise RecordError(f"group line {line}: missing id")
    if not isinstance(relation, str) or relation not in TABLE:
        raise RecordError(f"group line {line}: unknown relation")
    if "state" in row:
        state = row["state"]
        if not isinstance(state, str) or state not in STATES:
            raise RecordError(f"group line {line}: unknown relation state")
        if state in TABLE[relation].refused:
            raise RecordError(f"group line {line}: that relation cannot be {state}")
        return key, relation, None, state
    value = row["key"]
    if not isinstance(value, str) or not value.strip():
        raise RecordError(f"group line {line}: invalid key")
    return key, relation, value, None


def _lineage(data: bytes) -> tuple[Declared, dict[str, int]]:
    """Read one declaration per row, keeping every relation a note declares.

    A note joins every cluster it is declared in, so a minimal pair, a template
    family and an author or generator lineage on one note are all retained and
    all checked. The relation kind is part of the cluster, so a template and an
    author sharing a local name are two clusters and never one. Repeating a
    single-valued relation, or a key within a repeatable one, is a mistake and
    stops the audit.
    """
    if not data:
        raise RecordError("empty group input")
    declared: Declared = {}
    absences = dict.fromkeys(STATES, 0)
    for line, raw in enumerate(data.splitlines(), 1):
        try:
            # The note reader's contract: repeated JSON fields and runaway nesting
            # are rejected, so a second "relation" field cannot silently win.
            row = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        except ValueError, RecursionError:
            raise RecordError(f"group line {line}: expected UTF-8 JSON") from None
        key, relation, value, state = _declaration(line, row)
        if state is not None:
            absences[state] += 1
        relations = declared.setdefault(key, {})
        if relation not in relations:
            relations[relation] = [] if value is None else [value]
            continue
        prior = relations[relation]
        if value is None or not prior or not TABLE[relation].repeatable:
            raise RecordError(f"group line {line}: repeated relation")
        if value in prior:
            raise RecordError(f"group line {line}: repeated membership")
        prior.append(value)
    return declared, absences


def cluster(relations: dict[str, list[str]]) -> tuple[str, str] | None:
    """The primary sampling cluster for issue 23, or None where nothing is known.

    The first relation of `TABLE` with a known key, so the choice depends on the
    declaration and never on row or file order. A repeatable relation contributes
    its lowest key, for the same reason.
    """
    for relation in TABLE:
        keys = relations.get(relation)
        if keys:
            return relation, min(keys)
    return None


def _grouping(
    data: bytes,
    declared: Declared,
    absences: dict[str, int],
    found: dict[str, list[Row]],
    ambiguous: set[str],
) -> tuple[dict[str, object], list[Finding]]:
    """Check declared relations over the audited notes and summarize the coverage.

    A note whose id is ambiguous joins nothing: every membership through that id
    names more than one note, so the audit refuses the join rather than letting
    one declaration cross a boundary it was never about. Such a note therefore
    counts as carrying no usable lineage, which is what it has.
    """
    held: dict[tuple[str, str], list[Row]] = {}
    clusters: set[tuple[str, str] | str] = set()
    missing = undeclared = 0
    for key, rows in found.items():
        relations = {} if key in ambiguous else declared.get(key, {})
        if not relations:
            undeclared += 1
        if any(name not in relations for name, row in TABLE.items() if row.required):
            missing += 1
        clusters.add(cluster(relations) or key)
        for relation, keys in relations.items():
            for value in keys:
                held.setdefault((relation, value), []).extend(rows)
    crossing = [
        Finding("grouped", None, tuple(rows))
        for rows in held.values()
        if len({row.split for row in rows}) > 1
    ]
    unmatched = len(declared.keys() - found.keys())
    singletons = sum(1 for key in clusters if isinstance(key, str))
    coverage = PARTIAL if missing or unmatched or ambiguous else COMPLETE
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        # Distinct ids declared, whether or not the audited splits carry them.
        "declared_notes": len(declared),
        # Distinct relations present in the audited splits, not row count.
        "relations": len(held),
        "crossing_relations": len(crossing),
        # Freeze-blocking for issue 2: these notes carry incomplete lineage evidence.
        "undeclared_notes": undeclared,
        "missing_required": missing,
        "unmatched_declarations": unmatched,
        "unknown_relations": absences["unknown"],
        "inapplicable_relations": absences["inapplicable"],
        # The sampling clusters of issue 23, counted and never named.
        "clusters": len(clusters),
        "singleton_clusters": singletons,
        "coverage": coverage,
    }, crossing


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
    found: dict[str, list[Row]] = {}
    for name in names:
        for key, one in prints[name].items():
            found.setdefault(key, []).append(Row(name, one.line))
    # An id is unique in one file by the reader's contract, so a second row for
    # it is a second split: either one note on both sides of a boundary or two
    # notes issued one identity. Nothing here can tell those apart.
    ambiguous = {key for key, rows in found.items() if len(rows) > 1}
    counts = {"exact": 0, "overlap": 0, "grouped": 0, "ambiguous": len(ambiguous)}
    findings = [Finding("ambiguous", None, tuple(found[key])) for key in sorted(ambiguous)]
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            for one in prints[left].values():
                for other in prints[right].values():
                    # No words, no comparable content: unavailable, not measured zero.
                    if not one.words or not other.words:
                        continue
                    if one.text == other.text:
                        kind, value = "exact", 1.0
                    else:
                        value = _containment(one, other)
                        if value < THRESHOLD:
                            continue
                        kind = "overlap"
                    counts[kind] += 1
                    findings.append(
                        Finding(kind, value, (Row(left, one.line), Row(right, other.line)))
                    )

    grouping: dict[str, object] | None = None
    if groups is not None:
        declared, absences = _lineage(groups)
        grouping, crossing = _grouping(groups, declared, absences, found, ambiguous)
        counts["grouped"] = len(crossing)
        findings += crossing

    return Audit(
        tuple(
            Split(
                name,
                len(prints[name]),
                sum(1 for one in prints[name].values() if not one.positions),
                sum(1 for one in prints[name].values() if not one.words),
                sum(1 for one in prints[name].values() if one.repetitive),
                hashlib.sha256(splits[name]).hexdigest(),
            )
            for name in names
        ),
        {**counts, "findings": len(findings)},
        tuple(findings),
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
