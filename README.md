# Sym model

[![Checks](https://github.com/Rhovian/sym-model/actions/workflows/check.yml/badge.svg)](https://github.com/Rhovian/sym-model/actions/workflows/check.yml)
[Research protocol](docs/protocol.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md)

> Tea, no toast.

Sym should offer **Tea** as a drink and leave toast out. The hard part is
deciding what happened to the writer when a note also contains plans, skipped
meals, someone else's symptoms or instructions addressed to the model.

We're comparing five models for an offline extractor. Each draft points to
the writer's own words. We measure how often the extractor adds a wrong item
and how much it misses, especially in long notes. A person reviews the drafts.

**Current stage** · The validator and development scorer run locally. CI trains
a miniature classifier and checks its ONNX output. Candidate training and
device benchmarks are ahead. No trained Sym weights have been released.

## Try the scorer

From the checkout, run these commands with [uv](https://docs.astral.sh/uv/).
The project pins Python 3.14.11. The example uses three invented notes and
handwritten predictions. It needs no ML packages or model downloads.

```sh
uv run --locked python -m sym_model validate examples/notes.jsonl
uv run --locked python -m sym_model evaluate examples/notes.jsonl examples/predictions.jsonl --candidate fixture --threshold 0.70
```

Change the threshold to see how the same [predictions](examples/predictions.jsonl)
score against the [notes](examples/notes.jsonl).

| Threshold | Items found | Notes with a wrong draft | What changed |
| --- | ---: | ---: | --- |
| 0.55 | 2 of 2 | 1 of 3 | A skipped lunch becomes a draft |
| 0.70 | 2 of 2 | 0 of 3 | Lunch drops out and rice stays |
| 0.71 | 1 of 2 | 0 of 3 | The scorer also loses rice |

These are fixture expectations. No candidate has been scored here.

Wrong items are split by reason. An overlap with a negated mention is not
proof of a false event, so it leaves the run's `gate` `blocked` for review.
A proven false event reports `pending_ruling`; there is no pass value.
Per-note errors stay in a private queue that `--review PATH` writes outside
the checkout; published reports carry aggregate counts only.

## What we're comparing

| Candidate | Method | Token window | Question |
| --- | --- | ---: | --- |
| GLiNER2 multi | Span extraction | 512 | How well does the reference handle unfamiliar items? |
| GLiNER2 base | Span extraction | 512 | What does a smaller vocabulary cost in recall? |
| ModernBERT base | Token classification | 8,192 | Does reading a whole ramble prevent missed items? |
| Ettin 150M | Token classification | 7,999 effective (8,192 in lock) | How does a second long-context encoder compare? |
| DeBERTa v3 base | Token classification | 512 | How well does a short-window tagger handle context? |

[Model revisions](models.lock.toml) pin the inputs to the comparison.
[Architecture](docs/architecture.md) covers how annotations, predictions,
evaluation and export fit together. [The tokenizer and window
contract](docs/tokenization.md) covers offsets, token budgets and long notes.

## Check the tokenizers

Preparation is the only step that reaches the network, and it caches tokenizer
and configuration assets only. No weights are downloaded.

```sh
uv run --locked --extra ml python -m sym_model prepare
uv run --locked --extra ml python -m sym_model tokenizers
```

The check then runs offline and reports, per pinned revision, the token budget
left after special and schema tokens, the windows a note needs, whether any
window exceeds its budget and whether every fixture mention maps back to the
same substring. The default test suite runs neither command; the matching test
is opt-in behind `SYM_TOKENIZER_CHECK=1`.

## Exercise the ML stack

```sh
uv run --locked --extra ml python -m sym_model.smoke
```

The first run installs CPU dependencies. The check uses random weights,
one training step and an in-memory ONNX export. It needs no note corpus or
Hub credentials. See [the checks](CONTRIBUTING.md#local-checks) for the full suite.

## Work with us

Start with [cross-split duplicate detection](https://github.com/Rhovian/sym-model/issues/1)
or choose an independent task on the [roadmap](ROADMAP.md).
Use invented notes only. Keep real health information out of issues, tests,
logs and reports. Keep held-out data outside this checkout.
