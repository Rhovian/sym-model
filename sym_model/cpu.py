"""Run both adapter families on CPU from the pinned assets, native and as a graph.

Every model here is built from a cached configuration at the revision
[the lock](../models.lock.toml) pins, with **generated weights** under the
project seed. That fixes the architecture, the tensor shapes, the operators and
the score computation; it fixes nothing about extraction quality. No candidate
is scored, ranked or admitted by anything in this module, and no checkpoint is
downloaded: `python -m sym_model prepare` caches tokenizer and configuration
assets and is the only networked step.

The graph comparison runs the exported CPU graph against the same native model
on the same windows, through the same decoding, so a difference is the runtime's
rather than the adapter's. See [the adapter contract](../docs/adapters.md).
"""

import argparse
import hashlib
import json
import platform
import resource
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import CANDIDATES, SEED
from .adapters import (
    DESCRIPTIONS,
    DESCRIPTIONS_VERSION,
    FIXED_COUNT,
    decide,
    read_descriptions,
    span_representation,
    tagger_representation,
)
from .families import schema, schema_overhead, span, span_windows, tagger, tagger_windows
from .graphs import OPSET, session, span_agreement, span_graphs, tagger_agreement, tagger_graph
from .projections import POLICY_VERSION, TAGGER_LABELS
from .records import Note, Prediction, RecordError, read_notes
from .screening import coverage, gliner2_word_offsets
from .tokenization import ROOT, SCHEMA, fixture, inventory, load, offsets, positions
from .windows import budget

#: The confidence a hit needs to become a draft, the fixture threshold from
#: [the README](../README.md#try-the-scorer). It is not an approved target.
THRESHOLD = 0.70

#: The span grid's width in words at both pinned GLiNER2 revisions.
GRID_WIDTH = 8

#: How many times the long case repeats its invented sentence. At the small
#: budget beside it this makes every candidate pack several windows; at a
#: candidate's own full budget only the three 512-position ones do, because an
#: 8,000-token budget swallows the whole note in one window. It is deliberately
#: not a whole 8,192-position window: on generated weights about half of every
#: span grid clears the decode threshold, so the span family's decoding, not its
#: forward pass, is what a longer note would measure.
LONG_REPEATS = 120

#: An invented long note. One sentence, repeated, so the sentence packing and
#: the window overlap are exercised rather than the cut path.
LONG_SENTENCE = "I had tea and toast, then a mild headache, and skipped the rice. "


def peak_bytes() -> int:
    """This process's high-water resident set. A maximum, never a current size."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def digest(value: object) -> str:
    """Identify an input without carrying it: a digest, never the value itself."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class Case:
    """One invented note to run both paths over, with the budget to run it at."""

    name: str
    text: str
    #: A small budget beside the real one, so overlap and the oversize-sentence
    #: cut are exercised on a fixture-sized note.
    small: int


def fixture_cases() -> list[Case]:
    """The shared fixture notes plus one long invented note, in one order."""
    found = [Case(note["id"], note["text"], int(note["budget"])) for note in fixture()]
    return [*found, Case("long", LONG_SENTENCE * LONG_REPEATS, 256)]


#: An invented note whose dish name is wider than the span grid, so the loss is
#: measured rather than hidden. Nothing trims it: the mention stays in the
#: fixture, and what a candidate should do about it is unapproved.
_WIDE_DISH = "slow roasted lamb shoulder with garlic, rosemary and new potatoes"
WIDE_NOTE = f"Dinner was {_WIDE_DISH}."
WIDE_MENTION = (WIDE_NOTE.index(_WIDE_DISH), WIDE_NOTE.index(_WIDE_DISH) + len(_WIDE_DISH))

#: Widths swept beside the pinned 8, to show what widening would and would not
#: reach. Recommendation only; the roster and the lock are unchanged.
WIDTHS = (8, 12, 16)


def grid(text: str, mention: tuple[int, int]) -> dict[str, Any]:
    """What the pinned span grid can name of one mention, at several widths.

    The mention is gold. It is measured here and never removed, narrowed or
    re-cut: a mention the grid cannot name is a ceiling on recall that exists
    before training, and acting on it is an owner decision.
    """
    words = gliner2_word_offsets(text)
    counted = {
        str(width): coverage(words, [mention], width).__dict__ | {"width": width}
        for width in WIDTHS
    }
    return {"grid_words": len(words), "widths": counted, "policy": "unapproved"}


def label(hit: Prediction) -> str:
    """The tagger label a claim corresponds to, kind and occurrence state.

    The span family can only ever produce the present half, which is what makes
    the dropped-label column different from the dropped-kind column beside it.
    """
    return f"{hit.span.kind}-{'present' if hit.had else 'absent'}"


def claims(hits: Iterable[Prediction]) -> dict[tuple[str, int, int, bool], float]:
    """One pass's claims, keyed by the claim and holding the score it carried.

    The claim and the score are kept apart on purpose. Two runtimes that decode
    the same mentions can still differ in the last bits of a float, and a
    comparison that folded the score into the identity would report that as a
    different mention.
    """
    return {(hit.span.kind, hit.span.start, hit.span.end, hit.had): hit.score for hit in hits}


#: The fields `apart` reports, so a native-only run leaves every one null
#: instead of comparing a pass with itself.
COMPARISON = (
    "identical_claims",
    "claims_only_native",
    "claims_only_graph",
    "max_score_difference",
)


def apart(native: Iterable[Prediction], graph: Iterable[Prediction]) -> dict[str, object]:
    """How two passes over one note differ, in claims first and scores second."""
    first, second = claims(native), claims(graph)
    shared = first.keys() & second.keys()
    return {
        "identical_claims": first.keys() == second.keys(),
        "claims_only_native": len(first.keys() - second.keys()),
        "claims_only_graph": len(second.keys() - first.keys()),
        "max_score_difference": (
            max(abs(first[key] - second[key]) for key in shared) if shared else None
        ),
    }


def timed(call: Callable[[], Any]) -> tuple[Any, float, int]:
    """Run once to warm, then once measured, reporting the warm call and the peak.

    `ru_maxrss` is a high-water mark for the whole process, so the delta is what
    this call added **above everything before it** and shrinks to zero once an
    earlier phase has already peaked higher. It is a floor on the cost, not a
    working-set measurement.
    """
    call()
    before = peak_bytes()
    start = time.perf_counter()
    found = call()
    return found, time.perf_counter() - start, peak_bytes() - before


def compare(
    note: Case, limits: Sequence[int], run: Any, *, graphs: bool = True
) -> list[dict[str, Any]]:
    """Run one note at each budget on both paths and compare what they decided.

    Without graphs only the native path runs and every comparison field stays
    null, rather than comparing one path with itself and calling that agreement.
    """
    rows = []
    for limit in dict.fromkeys(limits):

        def once(size: int = limit, *, graph: bool = False) -> Any:
            return run(note.text, size, graph=graph)

        (native, native_counts), native_seconds, native_peak = timed(once)
        graph: list[Prediction] = []
        graph_counts: dict[str, int] = dict.fromkeys(native_counts, 0)
        graph_seconds: float | None = None
        graph_peak: int | None = None
        if graphs:
            (graph, graph_counts), graph_seconds, graph_peak = timed(lambda: once(graph=True))
        chose, drafted = decide(native, THRESHOLD), decide(graph, THRESHOLD)
        hits_apart = apart(native, graph) if graphs else dict.fromkeys(COMPARISON)
        drafts_apart = apart(chose.drafts, drafted.drafts) if graphs else dict.fromkeys(COMPARISON)
        native_kinds = {hit.span.kind for hit in native}
        graph_kinds = {hit.span.kind for hit in graph} if graphs else native_kinds
        native_labels = {label(hit) for hit in native}
        graph_labels = {label(hit) for hit in graph} if graphs else native_labels
        rows.append(
            {
                "case": note.name,
                "budget": limit,
                "code_points": len(note.text),
                **{f"native_{key}": value for key, value in native_counts.items()},
                "graph_windows": graph_counts["windows"] if graphs else None,
                "native_hits": len(native),
                "graph_hits": len(graph) if graphs else None,
                **{f"hits_{key}": value for key, value in hits_apart.items()},
                "native_drafts": len(chose.drafts),
                "graph_drafts": len(drafted.drafts) if graphs else None,
                "withheld": len(chose.withheld),
                **{f"drafts_{key}": value for key, value in drafts_apart.items()},
                "kinds_native": sorted(native_kinds),
                "kinds_dropped_by_graph": sorted(native_kinds - graph_kinds),
                "labels_native": sorted(native_labels),
                "labels_dropped_by_graph": sorted(native_labels - graph_labels),
                "native_warm_seconds": round(native_seconds, 3),
                "graph_warm_seconds": (None if graph_seconds is None else round(graph_seconds, 3)),
                "native_peak_delta_bytes": native_peak,
                "graph_peak_delta_bytes": graph_peak,
            }
        )
    return rows


#: The accepted invented annotations this check reads. They are **gold**: no
#: model runs here and no claim from them ever becomes a prediction.
ANNOTATIONS = ("examples/policy.jsonl", "examples/events.jsonl")


def accepted() -> dict[str, dict[str, Note]]:
    """Every accepted annotation set, read through the reader that screens gold."""
    return {Path(name).stem: read_notes((ROOT / name).read_bytes()) for name in ANNOTATIONS}


def represented(candidate: str) -> dict[str, Any]:
    """Whether every accepted annotation has a representation on this candidate.

    No weights, no graph and no forward pass: this asks the label guide and the
    candidate's own boundaries whether the range could be named at all. A
    tagger is asked about its tokenizer's token boundaries, the span family
    about its splitter's words and its configured grid width, both read from the
    pinned assets rather than assumed.
    """
    held = inventory(candidate)
    tokenizer = load(held)
    sets = accepted()
    if CANDIDATES[candidate]["family"] == "tagger":
        marks = offsets(tokenizer)
        basis: dict[str, Any] = {
            "boundaries": "token offsets",
            "tokenizer": type(tokenizer).__name__,
        }
        counted = {name: tagger_representation(notes, marks) for name, notes in sets.items()}
    else:
        config = json.loads(held.found["config.json"].read_text(encoding="utf-8"))
        splitter = config.get("word_splitter") or "whitespace"
        width = int(config["max_width"])
        basis = {"boundaries": f"{splitter} words", "max_width": width}
        counted = {
            name: span_representation(
                notes, lambda text: gliner2_word_offsets(text, splitter), width
            )
            for name, notes in sets.items()
        }
    return {
        "candidate": candidate,
        "family": CANDIDATES[candidate]["family"],
        "revision": CANDIDATES[candidate]["revision"],
        **basis,
        "sets": {name: asdict(found) for name, found in counted.items()},
    }


def limits(candidate: str, special: int, prompt: int) -> dict[str, Any]:
    """The note budget this revision offers, and where every term came from."""
    held = inventory(candidate)
    declared, source = positions(held)
    locked = CANDIDATES[candidate]["window"]
    return {
        "lock_window": locked,
        "declared_positions": declared,
        "positions_source": source,
        "special_tokens": special,
        "schema_tokens": prompt,
        "content_budget": budget(min(locked, declared or locked), special=special, schema=prompt),
    }


def measure(
    candidate: str,
    descriptions: dict[str, str],
    notes: Sequence[Case],
    *,
    graphs: bool = True,
) -> dict[str, Any]:
    """Exercise one candidate end to end: preparation, native CPU, CPU graph.

    With `graphs=False` nothing is exported and only the native path runs, which
    is the only way a peak can be attributed to inference: the exporter's own
    high-water mark is several times a forward pass and `ru_maxrss` never comes
    back down.
    """
    family = CANDIDATES[candidate]["family"]
    if family == "tagger":
        model, tokenizer = tagger(candidate)
        special = int(tokenizer.num_special_tokens_to_add())
        window = limits(candidate, special, 0)
        built_model_peak = peak_bytes()
        live = None
        facts: dict[str, Any] | None = None
        if graphs:
            graph, facts = tagger_graph(model, tokenizer, window["content_budget"] + special)
            live = session(graph)

        def run(text: str, limit: int, *, graph: bool = False) -> Any:
            return tagger_windows(model, tokenizer, text, limit, live if graph else None)

        agreement: dict[str, Any] = (
            tagger_agreement(model, tokenizer, live, window["content_budget"] + special)
            if live
            else {}
        )
        extra: dict[str, Any] = {"graphs": {"classifier": facts} if graphs else None}
    else:
        model, tokenizer = span(candidate)
        built = schema(model, descriptions)
        overhead, note_tokens = schema_overhead(model, built, notes[0].text)
        placeholder = len(offsets(tokenizer)(SCHEMA))
        # GLiNER2 converts its own assembled token list to ids, so the tokenizer
        # adds no CLS or SEP at all on this path. The two specials the contract
        # reserved for it are measured here as zero.
        window = limits(candidate, 0, overhead)
        built_model_peak = peak_bytes()
        live_graphs = None
        facts = None
        if graphs:
            exports, facts = span_graphs(model, tokenizer)
            live_graphs = (session(exports[0]), session(exports[1]))

        def run(text: str, limit: int, *, graph: bool = False) -> Any:
            return span_windows(model, built, text, limit, live_graphs if graph else None)

        agreement = span_agreement(model, built, live_graphs) if live_graphs else {}
        extra = {
            "graphs": facts,
            "schema": {
                # Only the descriptions this repository carries have a version
                # here. A supplied set is identified by its digest alone.
                "descriptions_version": (
                    DESCRIPTIONS_VERSION if descriptions == DESCRIPTIONS else None
                ),
                "real_prompt_tokens": overhead,
                "placeholder_prompt_tokens": placeholder,
                "note_tokens_measured_on": notes[0].name,
                "note_tokens": note_tokens,
                "placeholder_special_tokens": 2,
                "schema_digest": digest(sorted(descriptions.items())),
            },
            "grid": grid(WIDE_NOTE, WIDE_MENTION),
            "fixed_count": FIXED_COUNT,
        }
    # The process high-water mark once the model and its graphs exist, so the
    # case sweep below is attributable above the cost of building them. Each
    # candidate runs in its own process, which is what keeps that attribution
    # meaningful: `ru_maxrss` never comes back down.
    built_peak = peak_bytes()
    rows = [
        row
        for note in notes
        for row in compare(note, (window["content_budget"], note.small), run, graphs=graphs)
    ]
    return {
        "candidate": candidate,
        "family": family,
        "numeric_agreement": agreement,
        "revision": CANDIDATES[candidate]["revision"],
        "tokenizer": type(tokenizer).__name__,
        "parameters": sum(parameter.numel() for parameter in model.parameters()),
        "label_order_digest": digest(list(TAGGER_LABELS)),
        "labels": len(TAGGER_LABELS),
        "graphs_exported": graphs,
        "peak_bytes_after_model": built_model_peak,
        "peak_bytes_after_graphs": built_peak,
        "peak_bytes_after_cases": peak_bytes(),
        **window,
        **extra,
        "cases": rows,
        "identical_claims": (all(row["hits_identical_claims"] for row in rows) if graphs else None),
        "identical_drafts": (
            all(row["drafts_identical_claims"] for row in rows) if graphs else None
        ),
        # `None` where no two passes shared a claim, which is not agreement to zero.
        "max_score_difference": (
            max(
                (d for row in rows if (d := row["hits_max_score_difference"]) is not None),
                default=None,
            )
            if graphs
            else None
        ),
        "kinds_dropped_by_graph": sorted(
            {kind for row in rows for kind in row["kinds_dropped_by_graph"]}
        ),
        "labels_dropped_by_graph": sorted(
            {name for row in rows for name in row["labels_dropped_by_graph"]}
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", choices=list(CANDIDATES), action="append")
    parser.add_argument(
        "--descriptions",
        type=Path,
        metavar="PATH",
        help="JSON object of one label description per kind, read from outside the checkout",
    )
    parser.add_argument("--case", action="append", help="limit the run to these fixture cases")
    parser.add_argument(
        "--representation",
        action="store_true",
        help="ask only whether every accepted annotation has a representation",
    )
    parser.add_argument(
        "--native-only",
        action="store_true",
        help="skip every export, so a peak can be attributed to inference",
    )
    arguments = parser.parse_args()
    if arguments.descriptions is not None and arguments.descriptions.resolve().is_relative_to(
        Path(__file__).resolve().parents[1]
    ):
        parser.error("read label descriptions from outside the checkout")
    notes = fixture_cases()
    if arguments.case:
        notes = [note for note in notes if note.name in set(arguments.case)]
    if not notes:
        parser.error("no fixture case by that name")
    try:
        descriptions = (
            DESCRIPTIONS
            if arguments.descriptions is None
            else read_descriptions(arguments.descriptions.read_bytes())
        )
        if arguments.representation:
            # Gold only: no model is built and nothing is exported.
            report = {
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "policy_version": POLICY_VERSION,
                "labels": len(TAGGER_LABELS),
                "label_order_digest": digest(list(TAGGER_LABELS)),
                "annotations": list(ANNOTATIONS),
                "weights": "none loaded; this asks about representation, not accuracy",
                "candidates": [
                    represented(name) for name in (arguments.candidate or list(CANDIDATES))
                ],
            }
        else:
            report = build(arguments, descriptions, notes)
    except OSError:
        # Broad on purpose: this guards every cached asset read as well as a
        # supplied description file, whose path is private and never logged.
        parser.error("could not read an input file")
    except RecordError as exc:
        # Running before `prepare`, or with a description file the rules refuse,
        # says which rule was broken. Never a supplied value, never a path.
        parser.error(str(exc))
    # Aggregates and digests only. No note text, no description, no token id.
    print(json.dumps(report, indent=2, allow_nan=False))


def build(
    arguments: argparse.Namespace, descriptions: dict[str, str], notes: Sequence[Case]
) -> dict[str, Any]:
    """The aggregate report for one invocation, candidate by candidate."""
    return {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": platform.python_version(),
        "platform": platform.system(),
        "machine": platform.machine(),
        "project_seed": SEED,
        "weights": "generated under the project seed, never a published checkpoint",
        "opset": OPSET,
        "threshold": THRESHOLD,
        "descriptions": "supplied" if arguments.descriptions is not None else "public fixture",
        "descriptions_version": None
        if arguments.descriptions is not None
        else DESCRIPTIONS_VERSION,
        "graphs_exported": not arguments.native_only,
        "candidates": [
            measure(name, descriptions, notes, graphs=not arguments.native_only)
            for name in (arguments.candidate or list(CANDIDATES))
        ],
    }


if __name__ == "__main__":
    main()
