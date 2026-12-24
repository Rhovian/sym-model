"""Independent label review: seeded queues, structural templates and reconciliation.

Runs as `python -m sym_model.review` so a reviewer or a split custodian never
needs the scoring entry point. Reports carry counts and digests only. Which
spans a reviewer disputed stays in controlled storage, as
[the policy](../docs/annotation.md#calibration-and-agreement) requires.

A queue row omits `spans`, so a template is not a valid notes file and can never
be handed back as a completed pass. Completion is structural, not a digest
comparison, so an all-empty pass is unambiguous.
"""

import argparse
import json
import platform
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from random import Random

from . import SEED
from .calibration import FIELDS, Counts, agreement
from .projections import POLICY_VERSION
from .records import Claim, Note, RecordError, Span, _unique_fields, read_notes

SCHEMA_VERSION = 1
INDEPENDENCE_VERSION = 1
SPLITS: tuple[str, ...] = ("train", "dev", "test")
# Every evaluation note is re-labeled, so review cost scales with the training
# corpus only through the sample.
SAMPLED = "train"
SAMPLE_DENOMINATOR = 10
PASSES = 2
#: What a custodian attests about two annotation acts. The tool checks that the
#: record makes every claim and binds to these passes; the custodian verifies the
#: claims themselves against the controlled store. See `docs/snapshots.md`.
ATTESTS = ("separate_annotators", "queue_issued_to_each_act", "no_shared_drafts")
QUEUE_FIELDS = ("queued", "missing_rows", "extra_rows")
COUNT_FIELDS = frozenset({*FIELDS, *QUEUE_FIELDS})
DISAGREEMENTS = (
    "kind_conflicts",
    "occurrence_conflicts",
    "boundary_conflicts",
    "only_first",
    "only_second",
)
#: A public-safe string: an identifier, never prose and never note text.
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}")
HEX = re.compile(r"[0-9a-f]{64}")

type Mentions = dict[str, dict[Span, Claim]]
type Proposed = dict[str, set[tuple[Span, Claim]]]


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def identifier(value: str, what: str) -> str:
    """Refuse a string a manifest could not publish. Shared by every such field."""
    if not IDENTIFIER.fullmatch(value):
        raise RecordError(f"use an identifier with no whitespace for {what}")
    return value


def hexes(*values: str) -> bool:
    """Every digest a document claims must look like one."""
    return all(HEX.fullmatch(value) for value in values)


def whole(*values: object) -> bool:
    """A whole count, refusing the booleans an `int` pattern would admit."""
    return all(type(value) is int and value >= 0 for value in values)


def load(data: bytes, what: str) -> object:
    """Parse one evidence document the way the record reader parses a note.

    Repeated fields and runaway nesting are refused rather than resolved, so an
    ambiguous document never reads as a clean one.
    """
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)
    except ValueError, RecursionError, UnicodeDecodeError:
        raise RecordError(f"expected unambiguous UTF-8 JSON for {what}") from None


def provenance() -> dict[str, object]:
    """The fields every review report, resolution and manifest repeats."""
    return {
        "created_at": datetime.now(UTC).isoformat(),
        "policy_version": POLICY_VERSION,
        "python": platform.python_version(),
        "platform": platform.system(),
        "project_seed": SEED,
    }


@dataclass(frozen=True)
class Independence:
    """Evidence that two annotation acts, not one, produced these two passes.

    Identical bytes are what genuine agreement looks like, so a digest can
    neither prove nor refute independence. Each act is an opaque reference into
    the controlled store, never a reviewer's name, and only their number reaches
    a manifest.
    """

    split: str
    queue_sha256: str
    custodian: str
    acts: tuple[str, ...]
    passes_sha256: tuple[str, ...]
    attests: tuple[str, ...]

    def document(self, data: bytes) -> dict[str, object]:
        """The publishable part: how many acts, who attested, and to what."""
        return {
            "acts": len(self.acts),
            "custodian": self.custodian,
            "attests": list(self.attests),
            "sha256": digest(data),
        }


def read_independence(data: bytes) -> Independence:
    """Validate one independence record. Binding and reuse are gate blockers."""
    match load(data, "an independence record"):
        case {
            "independence_version": int() as version,
            "split": str() as split,
            "queue_sha256": str() as queue,
            "custodian": str() as custodian,
            "acts": [*acts],
            "attests": [*attests],
        } if hexes(queue) and split in SPLITS and len(acts) == PASSES:
            if version != INDEPENDENCE_VERSION:
                raise RecordError("independence record is not a supported version")
            named, digests = [], []
            for entry in acts:
                match entry:
                    case {"act": str() as act, "pass_sha256": str() as sha} if hexes(sha):
                        named.append(identifier(act, "an annotation act"))
                        digests.append(sha)
                    case _:
                        raise RecordError("an act needs a reference and the digest of its pass")
            if not all(isinstance(claim, str) for claim in attests):
                raise RecordError("independence claims must be identifiers")
            return Independence(
                split,
                queue,
                identifier(custodian, "the custodian"),
                tuple(named),
                tuple(digests),
                tuple(identifier(claim, "an independence claim") for claim in attests),
            )
    raise RecordError("independence record carries no version, queue digest and two acts")


def bindings(record: Independence, queue: Queue, passes: tuple[str, ...] = ()) -> tuple[str, ...]:
    """Reasons a record does not describe this queue, these passes or two acts.

    Two reviewers who agree submit identical bytes, so independence is attested
    rather than computed; these are the parts of that attestation a tool can
    check. One list for both consumers: the custodian's pre-freeze check refuses
    them and the freeze reports them as blockers, so the two cannot disagree. The
    acts may be listed in either order, and omitted passes leave the rest checked.
    """
    reasons = []
    if (record.split, record.queue_sha256) != (queue.split, digest(queue.template)):
        reasons.append("independence_not_bound_to_this_queue")
    if passes and sorted(record.passes_sha256) != sorted(passes):
        reasons.append("independence_not_bound_to_these_passes")
    if len(set(record.acts)) != PASSES:
        reasons.append("reused_submission")
    if not set(ATTESTS) <= set(record.attests):
        reasons.append("independence_claims_incomplete")
    return tuple(reasons)


def review_sample(split: str, notes: dict[str, Note], *, seed: int = SEED) -> tuple[str, ...]:
    """Ids to re-label: every evaluation note, a seeded tenth of training, rounded up.

    Stable for one split, seed and note set, so reissuing a queue cannot quietly
    move the sample. A different note set draws a different sample, which is why
    a freeze recomputes the queue from the split being frozen.
    """
    if split not in SPLITS:
        raise RecordError("unknown split")
    ids = sorted(notes)
    if split != SAMPLED:
        return tuple(ids)
    return tuple(sorted(Random(f"{seed}:{split}").sample(ids, -(-len(ids) // SAMPLE_DENOMINATOR))))


def review_template(notes: dict[str, Note], ids: tuple[str, ...]) -> bytes:
    """The queue, as reader rows without `spans`. A reviewer adds that field."""
    rows = ({"id": key, "category": notes[key].category, "text": notes[key].text} for key in ids)
    return "".join(json.dumps(row) + "\n" for row in rows).encode()


def outcome(mentions: Mentions) -> str:
    """Digest of the labels on a set of notes, in a canonical order.

    Ids reach the digest and never the manifest, so a frozen file can be checked
    against what was reviewed without publishing either. It digests the claim
    rather than the derived occurrence, so two passes that differ only in why an
    item was absent cannot share an outcome. Every digest recorded under policy
    1.0.0 over a nonempty mention set therefore has to be recomputed. See the
    policy's migration notes.
    """
    rows = [
        [key, span.kind, span.start, span.end, claim.subject, claim.assertion]
        for key in sorted(mentions)
        for span, claim in sorted(mentions[key].items(), key=lambda m: m[0].range)
    ]
    return digest(json.dumps(rows, separators=(",", ":")).encode())


@dataclass(frozen=True)
class Queue:
    """One parse of one split: its notes, the sampled ids and the canonical queue."""

    split: str
    sha256: str
    notes: dict[str, Note]
    ids: tuple[str, ...]
    template: bytes

    @classmethod
    def of(cls, split: str, data: bytes) -> Queue:
        notes = read_notes(data)
        ids = review_sample(split, notes)
        return cls(split, digest(data), notes, ids, review_template(notes, ids))

    @property
    def labels(self) -> str:
        """Digest of this file's own labels on the queued notes."""
        return outcome({key: self.notes[key].events for key in self.ids})


@dataclass(frozen=True)
class ReviewReport:
    """One validated review report, however it arrived."""

    split: str
    notes_sha256: str
    queue_sha256: str
    outcome_sha256: str
    passes_sha256: tuple[str, ...]
    counts: Counts
    #: The mentions both passes marked identically, and every mention either pass
    #: put forward. Never serialized, because they name notes; only a freshly
    #: computed review carries them, so a report and a recomputation compare on
    #: digests alone. `outcome_sha256` is the digest of `agreed`.
    agreed: Mentions = field(default_factory=dict, compare=False)
    proposed: Proposed = field(default_factory=dict, compare=False)

    def document(self) -> dict[str, object]:
        # Not asdict: it would deep-convert the Span keys of `agreed`, which never
        # leave this process anyway.
        return {
            "schema_version": SCHEMA_VERSION,
            **provenance(),
            "split": self.split,
            "notes_sha256": self.notes_sha256,
            "queue_sha256": self.queue_sha256,
            "outcome_sha256": self.outcome_sha256,
            "passes_sha256": list(self.passes_sha256),
            "counts": self.counts,
            "blockers": list(outstanding(self.counts)),
        }


@dataclass(frozen=True)
class Resolution:
    """One adjudication over a review report. It never names who adjudicated."""

    review_sha256: str
    agreed_sha256: str
    outcome_sha256: str
    resolved: int
    reopened: int
    added: int
    evidence: str | None

    def document(self) -> dict[str, object]:
        return {"schema_version": SCHEMA_VERSION, **provenance(), **asdict(self)}


def disagreements(counts: Counts) -> int:
    """Differences adjudication must settle. Not a denominator, see the policy."""
    return sum(counts[field] for field in DISAGREEMENTS)


def outstanding(counts: Counts) -> tuple[str, ...]:
    """Reasons a freeze must wait, derived from the counts.

    A review report therefore cannot assert its own clearance.
    """
    reasons = []
    if counts["missing_rows"]:
        reasons.append("unreviewed_notes")
    if counts["extra_rows"]:
        reasons.append("notes_outside_the_queue")
    if disagreements(counts):
        reasons.append("unresolved_disagreements")
    return tuple(reasons)


def _pass(data: bytes) -> dict[str, Note]:
    """One submitted pass. A file with no rows is a reviewer who completed none."""
    return read_notes(data) if data.strip() else {}


def reconcile(queue: Queue, first: bytes, second: bytes) -> ReviewReport:
    """Compare two independent passes over one queue by id, kind, offsets and flag.

    A queued row absent from a pass is unreviewed, including every row of an
    empty pass. A row present carrying an empty `spans` array is a completed
    annotation that found no mention, since a template has no such array at all.
    """
    queued = set(queue.ids)
    passes = [_pass(raw) for raw in (first, second)]
    reviewed = passes[0].keys() & passes[1].keys()
    shared = sorted(queued & reviewed)
    if any(queue.notes[key].text != given[key].text for key in shared for given in passes):
        raise RecordError("a review pass must preserve the original note text")
    counts: Counts = dict.fromkeys(FIELDS, 0)
    if shared:
        counts |= agreement(*({key: given[key] for key in shared} for given in passes))
    counts |= {
        "notes": len(shared),
        "queued": len(queued),
        "missing_rows": len(queued - reviewed),
        "extra_rows": len((passes[0].keys() | passes[1].keys()) - queued),
    }
    # The mention is the annotation unit, so agreement is recorded per mention
    # rather than per note: a note may hold both a settled and a disputed one.
    agreed: Mentions = {key: {} for key in queued}
    proposed: Proposed = {
        key: {item for given in passes if key in given for item in given[key].events.items()}
        for key in queued
    }
    for key in shared:
        mine, theirs = passes[0][key].events, passes[1][key].events
        agreed[key] = {span: claim for span, claim in mine.items() if theirs.get(span) == claim}
    return ReviewReport(
        queue.split,
        queue.sha256,
        digest(queue.template),
        outcome(agreed),
        tuple(digest(raw) for raw in (first, second)),
        counts,
        agreed,
        proposed,
    )


def read_review(data: bytes) -> ReviewReport:
    """Validate one review report. Blockers are recomputed from counts, never read."""
    match load(data, "a review report"):
        case {
            "schema_version": int() as schema,
            "policy_version": str() as policy,
            "split": str() as split,
            "notes_sha256": str() as notes,
            "queue_sha256": str() as queue,
            "outcome_sha256": str() as agreed,
            "passes_sha256": [str() as one, str() as two],
            "counts": {**counts},
        } if (
            hexes(notes, queue, agreed, one, two)
            and counts.keys() == COUNT_FIELDS
            and whole(*counts.values())
        ):
            if (schema, policy) != (SCHEMA_VERSION, POLICY_VERSION):
                raise RecordError("review report is not a supported schema and policy version")
            # The guard fixed the key set and refused negative or non-integer counts.
            tallies = {k: v for k, v in counts.items() if isinstance(k, str) and type(v) is int}
            return ReviewReport(split, notes, queue, agreed, (one, two), tallies)
    raise RecordError("review report carries no versions, real digests and whole counts")


def read_resolution(data: bytes) -> Resolution:
    match load(data, "a resolution"):
        case {
            "schema_version": int() as schema,
            "policy_version": str() as policy,
            "review_sha256": str() as review,
            "agreed_sha256": str() as protected,
            "outcome_sha256": str() as settled,
            "resolved": int() as resolved,
            "reopened": int() as reopened,
            "added": int() as added,
            "evidence": str() | None as evidence,
        } if (
            hexes(review, protected, settled) and whole(resolved, reopened, added) and resolved > 0
        ):
            if (schema, policy) != (SCHEMA_VERSION, POLICY_VERSION):
                raise RecordError("resolution is not a supported schema and policy version")
            if evidence is not None:
                identifier(evidence, "the evidence reference")
            return Resolution(review, protected, settled, resolved, reopened, added, evidence)
    raise RecordError("resolution carries no versions, real digests and settled count")


def resolve(
    queue: Queue,
    report: bytes,
    first: bytes,
    second: bytes,
    adjudicated: bytes,
    *,
    evidence: str | None = None,
) -> Resolution:
    """Record one adjudication, verified against the passes the review compared.

    Two protections, both fail closed. An adjudication may not reopen a mention
    both reviewers marked the same way, even on a note they also differed about:
    the mention, not the note, is the annotation unit. Nor may it introduce a
    mention neither pass put forward, which keeps a wholly agreed note — including
    an agreed decision that a span is ignored rather than a mention — closed to
    silent additions. Either change, and a re-cut boundary nobody proposed, needs
    a fresh independent review round rather than a unilateral edit.
    """
    review = reconcile(queue, first, second)
    if read_review(report) != review:
        raise RecordError("that review report does not describe these passes")
    if not disagreements(review.counts):
        raise RecordError("nothing to adjudicate, both passes already agree")
    settled = read_notes(adjudicated)
    if settled.keys() != set(queue.ids):
        raise RecordError("an adjudicated pass must cover every queued note")
    if any(queue.notes[key].text != settled[key].text for key in settled):
        raise RecordError("a review pass must preserve the original note text")
    reopened = sum(
        settled[key].events.get(span) != claim
        for key, mentions in review.agreed.items()
        for span, claim in mentions.items()
    )
    if reopened:
        raise RecordError("an adjudication may not reopen a mention both reviewers agreed on")
    added = sum(
        item not in review.proposed[key]
        for key in queue.ids
        for item in settled[key].events.items()
    )
    if added:
        raise RecordError("an adjudication may only settle mentions a pass put forward")
    if evidence is not None:
        identifier(evidence, "the evidence reference")
    return Resolution(
        digest(report),
        review.outcome_sha256,
        outcome({key: note.events for key, note in settled.items()}),
        disagreements(review.counts),
        reopened,
        added,
        evidence,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=SPLITS)
    parser.add_argument("notes", type=Path, help="the split being reviewed")
    parser.add_argument(
        "--template", type=Path, metavar="PATH", help="write the queue to a new PATH"
    )
    parser.add_argument("--first", type=Path, metavar="PATH", help="one independent pass")
    parser.add_argument("--second", type=Path, metavar="PATH", help="the other independent pass")
    parser.add_argument("--resolve", type=Path, metavar="PATH", help="an adjudicated pass")
    parser.add_argument("--report", type=Path, metavar="PATH", help="the review report it resolves")
    parser.add_argument("--evidence", metavar="REF", help="opaque reference to the adjudication")
    parser.add_argument(
        "--independence", type=Path, metavar="PATH", help="check an independence record"
    )
    args = parser.parse_args()
    if (args.first is None) != (args.second is None):
        parser.error("reconciliation needs both independent passes")
    if (args.resolve is None) != (args.report is None):
        parser.error("a resolution needs the adjudicated pass and the review report it resolves")
    if args.resolve and args.first is None:
        parser.error("a resolution needs the two passes the review compared")
    document: dict[str, object] = {}
    try:
        queue = Queue.of(args.split, args.notes.read_bytes())
        if args.template:
            with args.template.open("xb") as file:
                file.write(queue.template)
        passes = [path.read_bytes() for path in (args.first, args.second)] if args.first else []
        if args.resolve:
            document = resolve(
                queue,
                args.report.read_bytes(),
                passes[0],
                passes[1],
                args.resolve.read_bytes(),
                evidence=args.evidence,
            ).document()
        elif passes:
            document = reconcile(queue, passes[0], passes[1]).document()
        else:
            document = {
                "schema_version": SCHEMA_VERSION,
                **provenance(),
                "split": args.split,
                "notes": len(queue.notes),
                "queued": len(queue.ids),
                "sha256": {"notes": queue.sha256, "template": digest(queue.template)},
            }
        if args.independence:
            # The custodian's pre-freeze check: every binding this command can
            # check, which is all of them once both passes are supplied. The
            # freeze repeats them over the review report it is given.
            attested = args.independence.read_bytes()
            record = read_independence(attested)
            refused = bindings(record, queue, tuple(digest(raw) for raw in passes))
            if refused:
                raise RecordError(f"independence record refused: {', '.join(refused)}")
            document["independence"] = record.document(attested)
    except RecordError as exc:
        parser.error(str(exc))
    except FileExistsError:
        parser.error("template already exists, choose another path")
    except OSError:
        parser.error("could not read a split, review pass or report")
    print(json.dumps(document, indent=2))


if __name__ == "__main__":
    main()
