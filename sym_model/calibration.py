"""Aggregate agreement between two independent passes over one calibration batch.

Runs as `python -m sym_model.calibration first.jsonl second.jsonl` so that counting
agreement never depends on the shared command line entry point.
"""

import argparse
import hashlib
import json
import platform
from datetime import UTC, datetime
from pathlib import Path

from .projections import POLICY_VERSION
from .records import Claim, Note, RecordError, disjoint, read_notes

type Counts = dict[str, int]
FIELDS = (
    "notes",
    "agreed",
    "kind_conflicts",
    "occurrence_conflicts",
    "boundary_conflicts",
    "only_first",
    "only_second",
)


def _claims(note: Note) -> dict[tuple[int, int], tuple[str, Claim]]:
    """Keyed on the range, which is the mention's identity in every stage.

    Two kinds on one range would collapse into a single entry, so this refuses
    the same invalid gold the reader does rather than counting one of them.
    """
    return disjoint(note.events)


def _touching(start: int, end: int, other: dict[tuple[int, int], tuple[str, Claim]]) -> bool:
    """Both passes report their own disputed edges, so the counts do not depend on order."""
    return any(start < right and left < end for left, right in other)


def agreement(first: dict[str, Note], second: dict[str, Note]) -> Counts:
    """Count matches and disagreement classes only. Adjudication detail stays out of reports."""
    if not first or first.keys() != second.keys():
        raise RecordError("calibration passes must cover the same nonempty note ids")
    counts = dict.fromkeys(FIELDS, 0)
    counts["notes"] = len(first)
    for key, note in first.items():
        if note.text != second[key].text:
            raise RecordError("calibration passes must share the original note text")
        mine, theirs = _claims(note), _claims(second[key])
        for (start, end), (kind, claim) in mine.items():
            other = theirs.get((start, end))
            if other is None:
                counts["boundary_conflicts" if _touching(start, end, theirs) else "only_first"] += 1
            elif other[0] != kind:
                counts["kind_conflicts"] += 1
            elif other[1] != claim:
                # The whole claim, so one pass hedging where the other did not is
                # a disagreement rather than a mention the other never marked.
                counts["occurrence_conflicts"] += 1
            else:
                counts["agreed"] += 1
        for start, end in theirs:
            if (start, end) not in mine:
                counts["boundary_conflicts" if _touching(start, end, mine) else "only_second"] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path, help="one labeled pass over the batch")
    parser.add_argument("second", type=Path, help="the independent pass over the same batch")
    args = parser.parse_args()
    try:
        data = [path.read_bytes() for path in (args.first, args.second)]
        counts = agreement(*(read_notes(raw) for raw in data))
    except RecordError as exc:
        parser.error(str(exc))
    except OSError:
        parser.error("could not read a calibration pass")
    digests = (hashlib.sha256(raw).hexdigest() for raw in data)
    report = {
        "schema_version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "policy_version": POLICY_VERSION,
        "python": platform.python_version(),
        "platform": platform.system(),
        "sha256": dict(zip(("first", "second"), digests, strict=True)),
        "counts": counts,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
