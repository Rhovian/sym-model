# Sym model

[![Checks](https://github.com/Rhovian/sym-model/actions/workflows/check.yml/badge.svg)](https://github.com/Rhovian/sym-model/actions/workflows/check.yml)
[Research protocol](docs/protocol.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md)

**How small can a language model get while reliably extracting health events
from personal notes, entirely offline on a phone?**

> Tea, no toast.

Sym should suggest **tea** and leave toast out. The writer can check each
suggestion against their own words. A missed drink takes a moment to add.
An invented breakfast can slip into the record.

## Why test on a CPU?

We want Sym to suggest entries without sending private notes to a server.
We start with the phone's CPU so we can compare models without relying on
a particular graphics chip or AI accelerator.

Parameters are the numbers a model learns during training. In our
[CPU experiment](docs/screening.md#edgecoder-31m--smaller-cpu-tagger),
the model with fewer parameters needed over five times as much *extra*
memory to process a long input. We tested on a Mac with random weights
and roughly 8,000 tokens (pieces of text) per input.

| Model | Parameters | Input tokens | Extra memory during processing |
| --- | ---: | ---: | ---: |
| EdgeCoder | 31 million | 8,192 | 6,975 MB |
| Ettin | 150 million | 7,999 | 1,328 MB |

Our [Android benchmark plan](https://github.com/Rhovian/sym-model/issues/25)
covers download size, peak memory, and how long people wait for suggestions
on short and long notes. Candidate training and phone tests are still ahead.

## Try the scorer

Try three invented notes and handwritten predictions with
[uv](https://docs.astral.sh/uv/) and Python 3.14.11. No model download required.

```sh
uv run --locked python -m sym_model validate examples/notes.jsonl
uv run --locked python -m sym_model evaluate \
  examples/notes.jsonl examples/predictions.jsonl \
  --candidate fixture --threshold 0.70
```

Raise the minimum score for a suggestion. First a mistake disappears.
Then a real item disappears too.

| Threshold | Items found | Notes with a wrong draft | What changed |
| --- | ---: | ---: | --- |
| 0.55 | 2 of 2 | 1 of 3 | A skipped lunch becomes a draft |
| 0.70 | 2 of 2 | 0 of 3 | Lunch drops out and rice stays |
| 0.71 | 1 of 2 | 0 of 3 | The scorer also loses rice |

Each report also says which step removed what, and where that evidence is
missing: [stage accounting](docs/protocol.md#stage-accounting).
The [scorer](docs/protocol.md#metrics) flags ambiguous errors for review.
It can't declare a model ready. Use `--review PATH` outside the checkout
for private per-note errors. Publish aggregate counts only.

## Which suggestions count as false events?

Try thirteen invented notes with handwritten predictions. The scorer counts
all wrong suggestions and flags cases for review. The
[selection criteria](https://github.com/Rhovian/sym-model/issues/17) allow
zero confirmed false events. The scorer itself cannot approve a build.

```sh
uv run --locked python -m sym_model evaluate \
  examples/decisions.jsonl examples/decisions-predictions.jsonl \
  --candidate fixture --threshold 0.70
```

| Suggestion on | Counted as | In `confirmed_false_events` |
| --- | --- | --- |
| A symptom felt but hedged (*felt a bit shaky, I think*) | A found item | — |
| `headache` in `Maybe a mild headache` | A found item | — |
| `multivitamin` beside `a supplement` | A found medication for the specific type | — |
| A meal with nothing said about it (*had supper*) | A found item | — |
| A symptom worried about for tomorrow | `false_events` | Yes |
| A meal the writer skipped | `false_events` | Yes |
| An item the writer cannot remember eating or taking | `uncertain_items` | No |
| Another person's soup, or a planted instruction | `wrong_subjects` | Yes |
| `my usual pills` or `a supplement`, naming no medicine | `unresolved_unlabeled` | Not until reviewed |

The fixture finds all ten eligible items and makes ten wrong suggestions.
Four are confirmed false events. Three concern uncertain consumption and
count toward the wrong-note rate. Three need
[adjudication](docs/annotation.md#adjudicating-an-unresolved-draft), so the
report stays `blocked`.

| Denominator | Notes | Wrong notes | Rate |
| --- | ---: | ---: | ---: |
| All notes | 13 | 8 | 0.62 |
| Notes that got a suggestion | 12 | 8 | 0.67 |

One note received no suggestion. If every note gets an empty result, the
second rate is undefined.

## What a dictionary already does

Before measuring a model, measure the rules a model has to beat. This runs a
versioned lexicon and real context rules over nine invented notes and replays
the same predictions with the pipeline stopped after each step.

```sh
uv run --locked python -m sym_model baseline examples/baseline.jsonl \
  --threshold 0.70 --replay
```

| Stopped after | Items found | Notes with a wrong draft |
| --- | ---: | ---: |
| The occurrence filter | 5 of 7 | 5 of 9 |
| The context rules | 4 of 7 | 1 of 9 |
| The kind rules | 4 of 7 | 0 of 9 |

The dictionary alone drafts a porridge put off to tomorrow, a pet's water and a
tea towel. The context rules stop seven wrong drafts and cost one real item: a
tea the writer did have, in a clause that also says they skipped breakfast.
That is the trade a model has to improve on, not a score to beat.

## What we're comparing

Span models suggest whole phrases. Token classifiers label individual
pieces of text. The window limits how much each model can read at once.

| Candidate | Method | Tokens | Question |
| --- | --- | ---: | --- |
| GLiNER2 multi | Span | 512 | Can the reference find unfamiliar items? |
| GLiNER2 base | Span | 512 | Does a smaller vocabulary lose items? |
| ModernBERT base | Token | 8,192 | Does reading a whole note help? |
| Ettin 150M | Token | 7,999 | How does it compare with ModernBERT? |
| DeBERTa v3 base | Token | 512 | What gets lost between windows? |

Ettin's [configured limit](docs/tokenization.md#token-budget) is lower than
the 8,192 in the [model lock](models.lock.toml).
See the [architecture](docs/architecture.md) for the full comparison.

## Audit splits for duplicates

```sh
uv run --locked python -m sym_model.audit \
  --split train=examples/audit/train.jsonl \
  --split dev=examples/audit/dev.jsonl \
  --groups examples/audit/groups.jsonl --rows
```

The [duplicate audit](docs/duplicates.md) compares five-word overlap and
declared relationships across splits. It exits 1 on any finding — an overlap, an
exact match, a template family or writer spanning two splits, or one note id
found in two of them — and reports counts, digests and line numbers, never note
text, ids or group keys. A clean exit is not complete coverage: the same report
says whether every note declared the relationships
[the identity contract](docs/duplicates.md#what-identifies-a-note) requires. A
separate custodian runs the real cross-boundary check; its attestation is what a
[freeze](docs/snapshots.md) consumes, alongside two independent label reviews
and the custodian's evidence that they were two annotation acts.

## Check the tokenizers

Preparation downloads tokenizer and configuration files only.

```sh
uv run --locked --extra ml python -m sym_model prepare
uv run --locked --extra ml python -m sym_model tokenizers
```

The offline check reports how much text fits, counts windows over budget,
and verifies that each example maps back to the original words. It also
lists why a revision is not releasable: three of the five are blocked today,
in [the release gate](docs/tokenization.md#release-gate). The three revisions
that bundle a SentencePiece model are also compared against it, on token ids
and on code point offsets. A clean list is not release readiness.
Set `SYM_TOKENIZER_CHECK=1` to include it in the test suite.

## Exercise the ML stack

```sh
uv run --locked --extra ml python -m sym_model.smoke
```

This [smoke test](CONTRIBUTING.md#local-checks) runs one training step
and exports a miniature classifier to ONNX using random initial weights.

## Run both adapters on a CPU

```sh
uv run --locked --extra ml python -m sym_model prepare
uv run --locked --extra ml python -m sym_model.cpu
```

This builds each pinned candidate from its own cached configuration, with
weights generated under the project seed, runs both adapter families over
invented notes, and compares the native model with the exported CPU graph.
It downloads no weights. See [the adapter contract](docs/adapters.md).

Generated weights fix the architecture, the operators and the decoding. They
fix nothing about whether a candidate can find a drink in a note.

## Work with us

Start with [cross-split duplicate detection](https://github.com/Rhovian/sym-model/issues/1)
or choose an independent task on the [roadmap](ROADMAP.md).
Use invented notes only. Keep real health information out of issues, tests,
logs, and reports. Keep held-out data outside this checkout.
