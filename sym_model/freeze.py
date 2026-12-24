"""Freeze split snapshots once independent review and the duplicate audit are clean.

Runs as `python -m sym_model.freeze` so a split custodian can snapshot files a
training worktree never opens, separately from `python -m sym_model.audit`. The
manifest publishes a fixed aggregate schema: counts, digests, the review policy,
the resolution trail and provenance. It carries no note text and no ids.

A freeze binds to the reviewed labels, not only to the queue: the digest of the
frozen mentions on the queued notes must equal what the two passes agreed on, or
what an adjudication settled without reopening an agreed label.
"""

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .__main__ import source_revision
from .records import RecordError
from .review import (
    HEX,
    PASSES,
    SAMPLE_DENOMINATOR,
    SAMPLED,
    SPLITS,
    Queue,
    ReviewReport,
    bindings,
    digest,
    disagreements,
    load,
    outstanding,
    provenance,
    read_independence,
    read_resolution,
    read_review,
)

MANIFEST_VERSION = 2
AUDIT_ISSUE = 1
# Issue 1's forwarded contract: attestation_version 2, check cross_split_duplicates,
# both matched as literals below since a bare name in a pattern would capture.
CLEAN = "clean"
STATUSES = frozenset({CLEAN, "finding"})
FINDING_FIELDS = frozenset({"exact", "overlap", "grouped", "ambiguous", "findings"})
GROUPING_COUNTS = frozenset(
    {
        "declared_notes",
        "relations",
        "crossing_relations",
        "undeclared_notes",
        "missing_required",
        "unmatched_declarations",
        "unknown_relations",
        "inapplicable_relations",
        "clusters",
        "singleton_clusters",
    }
)
#: Issue 36's coverage verdict. Only complete evidence clears the gate.
COMPLETE = "complete"
# The audit parameters a freeze accepts. These are issue 1's working assumptions,
# not an owner decision; pinning them stops a rerun under looser settings passing.
AUDIT_PARAMETERS: dict[str, object] = {
    "normalization": "nfkc-casefold-word-runs",
    "shingle_words": 5,
    "denominator": "min_distinct_shingles",
    "threshold": 0.5,
}


@dataclass(frozen=True)
class Attestation:
    """Issue 1's cross-split duplicate result, bound to the files it covered."""

    status: str
    splits: dict[str, tuple[int, str]]
    findings: dict[str, int]
    parameters: dict[str, object]
    grouping: dict[str, int | str] | None


def _tally(raw: dict[object, object], fields: frozenset[str]) -> dict[str, int]:
    """Exactly these whole counters. A missing or extra one is absent evidence."""
    if raw.keys() != fields or not all(type(v) is int and v >= 0 for v in raw.values()):
        raise RecordError("audit counters are missing, negative or unrecognized")
    return {k: v for k, v in raw.items() if isinstance(k, str) and type(v) is int}


def _grouping(raw: dict[object, object]) -> dict[str, int | str]:
    """Grouping evidence, restricted to the aggregate fields a manifest may publish."""
    if raw.keys() != {"sha256", "coverage", *GROUPING_COUNTS}:
        raise RecordError("grouping evidence is missing a field or carries an extra one")
    sha, coverage = raw["sha256"], raw["coverage"]
    if not isinstance(sha, str) or not HEX.fullmatch(sha):
        raise RecordError("grouping evidence carries no digest of the group file")
    if not isinstance(coverage, str) or not coverage.strip():
        raise RecordError("grouping evidence carries no coverage verdict")
    return {
        "sha256": sha,
        "coverage": coverage,
        **_tally(
            {k: v for k, v in raw.items() if k not in ("sha256", "coverage")}, GROUPING_COUNTS
        ),
    }


def read_attestation(data: bytes) -> Attestation:
    """Parse an `attestation_version` 1 cross-split duplicate attestation.

    Missing grouping evidence is a gate blocker rather than a parse error: the
    audit writes it only when it was given a grouping report.
    """
    match load(data, "the duplicate audit attestation"):
        case {
            "attestation_version": 2,
            "check": "cross_split_duplicates",
            "status": str() as status,
            "splits": [*rows],
            "findings": {**findings},
            **rest,
        }:
            covered = {}
            for row in rows:
                match row:
                    case {"name": str() as name, "notes": int() as notes, "sha256": str() as sha}:
                        covered[name] = (notes, sha)
                    case _:
                        raise RecordError("attestation does not name the files it covered")
            if len(covered) != len(rows):
                raise RecordError("attestation repeats a split")
            if status not in STATUSES:
                raise RecordError("attestation carries an unrecognized status")
            parameters = {key: rest.get(key) for key in AUDIT_PARAMETERS}
            grouping = rest.get("grouping")
            if grouping is not None and not isinstance(grouping, dict):
                raise RecordError("attestation carries unreadable grouping evidence")
            return Attestation(
                status,
                covered,
                _tally(findings, FINDING_FIELDS),
                parameters,
                None if grouping is None else _grouping(grouping),
            )
    raise RecordError("attestation is not a version 2 cross-split duplicate report")


def queues(splits: dict[str, bytes]) -> dict[str, Queue]:
    """Parse each split once. Every split is always frozen together."""
    if splits.keys() != set(SPLITS):
        raise RecordError("freeze every split together")
    return {name: Queue.of(name, splits[name]) for name in SPLITS}


def snapshot(parsed: dict[str, Queue]) -> dict[str, dict[str, int | str]]:
    """Note counts and digests for every split."""
    return {
        name: {"notes": len(parsed[name].notes), "sha256": parsed[name].sha256} for name in SPLITS
    }


def _audit_blockers(audit: Attestation, frozen: dict[str, dict[str, int | str]]) -> list[str]:
    """Gate on issues 1 and 36: a clean status, no findings, complete lineage
    evidence and these exact files."""
    reasons = []
    if audit.status != CLEAN or any(audit.findings.values()):
        reasons.append("duplicate_audit_not_clean")
    if audit.parameters != AUDIT_PARAMETERS:
        reasons.append("duplicate_audit_parameters_not_approved")
    if audit.grouping is None:
        reasons.append("duplicate_audit_without_grouping_evidence")
    else:
        declared = sum(int(split["notes"]) for split in frozen.values())
        if audit.grouping["declared_notes"] != declared:
            reasons.append("duplicate_audit_covers_other_notes")
        if audit.grouping["coverage"] != COMPLETE or audit.grouping["missing_required"]:
            reasons.append("relationship_coverage_incomplete")
        # Crossing relations are the grouped finding; declared notes carry relations.
        if audit.grouping["crossing_relations"] or (declared and not audit.grouping["relations"]):
            reasons.append("duplicate_audit_grouping_inconsistent")
    if audit.splits != {name: (int(s["notes"]), str(s["sha256"])) for name, s in frozen.items()}:
        reasons.append("duplicate_audit_not_bound_to_these_files")
    return reasons


def _independence_blockers(
    queue: Queue, review: ReviewReport, attested: bytes | None
) -> tuple[dict[str, object] | None, list[str]]:
    """Gate the evidence that two separate annotation acts produced these passes.

    Absent evidence blocks; `review.bindings` holds the rest of the contract.
    """
    if attested is None:
        return None, ["independence_not_attested"]
    record = read_independence(attested)
    return record.document(attested), list(bindings(record, queue, review.passes_sha256))


def _review_blockers(
    queue: Queue, report: bytes, settled: bytes | None, attested: bytes | None
) -> tuple[dict[str, object], list[str]]:
    """Gate one split's review and build its audit trail entry.

    The trail retains the pre-reconciliation counts and digests whether or not an
    adjudication followed, so a resolution can never replace what it resolved.
    """
    review = read_review(report)
    counts = review.counts
    reasons = [reason for reason in outstanding(counts) if reason != "unresolved_disagreements"]
    bound = (queue.split, queue.sha256, digest(queue.template))
    if (review.split, review.notes_sha256, review.queue_sha256) != bound:
        reasons.append("review_not_bound_to_these_files")
    if counts["queued"] != len(queue.ids) or counts["notes"] + counts["missing_rows"] != len(
        queue.ids
    ):
        reasons.append("review_coverage_inconsistent")
    resolution: dict[str, object] | None = None
    agreed = review.outcome_sha256
    if settled is None:
        if disagreements(counts):
            reasons.append("unresolved_disagreements")
    else:
        adjudication = read_resolution(settled)
        agreed = adjudication.outcome_sha256
        resolution = asdict(adjudication)
        if (adjudication.review_sha256, adjudication.agreed_sha256) != (
            digest(report),
            review.outcome_sha256,
        ):
            reasons.append("resolution_not_bound_to_this_review")
        if adjudication.resolved != disagreements(counts):
            reasons.append("resolution_leaves_disagreements")
        if adjudication.reopened:
            reasons.append("resolution_reopened_agreed_labels")
        if adjudication.added:
            reasons.append("resolution_added_unreviewed_mentions")
    # The frozen labels on the queued notes must be the labels review settled.
    if agreed != queue.labels:
        reasons.append("labels_not_reviewed")
    independence, independence_reasons = _independence_blockers(queue, review, attested)
    reasons += independence_reasons
    entry: dict[str, object] = {
        "counts": counts,
        "sha256": {
            "report": digest(report),
            "queue": review.queue_sha256,
            "agreed_outcome": review.outcome_sha256,
            "passes": list(review.passes_sha256),
        },
        "resolution": resolution,
        "independence": independence,
    }
    return entry, reasons


def manifest(
    splits: dict[str, bytes],
    reviews: dict[str, bytes],
    attestation: bytes,
    *,
    resolutions: dict[str, bytes] | None = None,
    independence: dict[str, bytes] | None = None,
    revision: str | None = None,
) -> dict[str, object]:
    """Build the versioned snapshot manifest and its gate."""
    parsed = queues(splits)
    frozen = snapshot(parsed)
    if reviews.keys() != splits.keys():
        raise RecordError("every split needs a review report")
    settled = resolutions or {}
    if not settled.keys() <= splits.keys():
        raise RecordError("a resolution must name a split being frozen")
    attested = independence or {}
    if not attested.keys() <= splits.keys():
        raise RecordError("an independence record must name a split being frozen")
    audit = read_attestation(attestation)
    reasons: list[str] = []
    review: dict[str, object] = {}
    for name in SPLITS:
        review[name], split_reasons = _review_blockers(
            parsed[name], reviews[name], settled.get(name), attested.get(name)
        )
        reasons += split_reasons
    reasons += _audit_blockers(audit, frozen)
    blocked = tuple(dict.fromkeys(reasons))
    return {
        "schema_version": MANIFEST_VERSION,
        **provenance(),
        "source_revision": revision,
        "review_policy": {
            "sampled_split": SAMPLED,
            "sample_denominator": SAMPLE_DENOMINATOR,
            "reviewed_in_full": [name for name in SPLITS if name != SAMPLED],
            "independent_passes": PASSES,
        },
        "splits": frozen,
        "review": review,
        "duplicate_audit": {
            "issue": AUDIT_ISSUE,
            "status": audit.status,
            # Only the approved values are ever published; a mismatch is a blocker.
            "parameters": audit.parameters if audit.parameters == AUDIT_PARAMETERS else None,
            "findings": audit.findings,
            "grouping": audit.grouping,
            "sha256": digest(attestation),
        },
        "gate": "blocked" if blocked else "frozen",
        "blocked_by": list(blocked),
    }


def verify(frozen: dict[str, object], splits: dict[str, bytes]) -> bool:
    """A frozen manifest describes exactly these bytes. One changed byte fails."""
    return frozen.get("gate") == "frozen" and frozen.get("splits") == snapshot(queues(splits))


def _pairs(values: list[str], option: str, *, whole: bool = True) -> dict[str, bytes]:
    paths = dict(value.split("=", 1) for value in values if "=" in value)
    if len(paths) != len(values) or (whole and paths.keys() != set(SPLITS)):
        raise RecordError(f"name every split exactly once as {option} NAME=PATH")
    return {name: Path(path).read_bytes() for name, path in paths.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", action="append", default=[], metavar="NAME=PATH", required=True)
    parser.add_argument("--review", action="append", default=[], metavar="NAME=PATH", required=True)
    parser.add_argument("--resolution", action="append", default=[], metavar="NAME=PATH")
    parser.add_argument(
        "--independence", action="append", default=[], metavar="NAME=PATH", required=True
    )
    parser.add_argument("--attestation", type=Path, required=True, metavar="PATH")
    parser.add_argument(
        "--output", type=Path, metavar="PATH", help="write the manifest to a new PATH"
    )
    args = parser.parse_args()
    report: dict[str, object] = {}
    try:
        report = manifest(
            _pairs(args.split, "--split"),
            _pairs(args.review, "--review"),
            args.attestation.read_bytes(),
            resolutions=_pairs(args.resolution, "--resolution", whole=False),
            independence=_pairs(args.independence, "--independence"),
            revision=source_revision(),
        )
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                json.dump(report, file, indent=2)
                file.write("\n")
    except RecordError as exc:
        parser.error(str(exc))
    except FileExistsError:
        parser.error("manifest already exists, choose another path")
    except OSError:
        parser.error("could not read a split, review, resolution, independence record or audit")
    print(json.dumps(report, indent=2))
    raise SystemExit(report["gate"] != "frozen")


if __name__ == "__main__":
    main()
