# How the extractor fits together

A note is the unit of review. A mention is a span in the original note.
The model adapter owns tokenization and decoding. The scorer needs only
labels and predictions in a shared coordinate system.

```mermaid
flowchart LR
    N[Invented notes] --> V[Validate JSONL]
    V --> G[Dev labels]
    V -. training split .-> M[Candidate adapters]
    M -. dev inference .-> R[Context and kind filters]
    R -.-> P[Predictions]
    F[Handwritten fixtures] --> P
    G --> E[Exact span scorer]
    P --> E
    E --> A[Aggregate run record]
```

Solid lines work today. Dotted lines show planned training and inference.
The evaluator must receive predictions from the same notes as its labels.
Held-out evaluation runs separately, after the primary build is frozen.

| Boundary | Responsibility |
| --- | --- |
| [Record reader](../sym_model/records.py) | Validate labels, check IDs, drop malformed model spans and collapse identical claims |
| [Rules](../sym_model/rules.py) | Match the versioned lexicon and withhold a claim the context or the kind contradicts |
| [Label projections](../sym_model/projections.py) | Map the [annotation policy](annotation.md) to span targets and tagger labels |
| [Calibration](../sym_model/calibration.py) | Measure agreement between independent annotation passes |
| [Review](../sym_model/review.py) | Issue seeded queues and reconcile two independent passes |
| [Freeze](../sym_model/freeze.py) | Gate on review and the duplicate audit, then write the split manifest |
| [Windows](../sym_model/windows.py) | Split sentences, budget tokens and map offsets back |
| [Adapters](../sym_model/adapters.py) | Decode either family's output into claims, then run the scorer's own stages |
| [CPU runs](../sym_model/cpu.py) | Build both families from the pinned assets and compare native with the exported graph |
| [Tokenizers](../sym_model/tokenization.py) | Prepare pinned assets and check offsets offline against them |
| [Scorer](../sym_model/evaluation.py) | Account for each stage, match spans, classify each error and queue it privately |
| [Command line](../sym_model/__main__.py) | Read input bytes, hash them, run the baseline or score a pass, and optionally save a record |
| [ML smoke test](../sym_model/smoke.py) | Exercise training and CPU export with generated token IDs |
| [Model lock](../models.lock.toml) | Bind the seed, reference, windows and base revisions |

## Adapters

[The adapter contract](adapters.md) covers both families end to end: the
offline build from the pinned assets, versioned label descriptions and the real
schema cost, the frozen label order and its decoding rules, the fixed
structural count, the span grid's width ceiling, and the comparison between the
native model and the exported CPU graph. Every model measured there runs on
generated weights, so none of it is quality evidence.

[The tokenizer and window contract](tokenization.md) covers the shared part:
code point coordinates with no normalization, special tokens and the schema
prompt inside the budget, sentence windows sharing one sentence, the fallback
that cuts an oversize sentence, leading-space offsets and duplicate removal in
original coordinates. It records the measured budget per candidate and the
unresolved Ettin window and DeBERTa packaging questions.

Span models learn from positive mentions. Keep label descriptions versioned
with the checkpoint. Exercise the same fixed count during evaluation and
export so an auxiliary count prediction cannot suppress every item.

Taggers learn beginning and continuation labels for each kind and occurrence
state, plus the outside label. That gives 17 labels. Decode a mention using
the lowest token confidence in the span. Carry the occurrence flag through
the filters. For both families retain separate hashes of raw and filtered
predictions so a change in the filters can be measured independently.

## Release boundary

Compare the exported CPU graph with the training runtime before testing
weight-only quantization. Inventory the operators and verify them on each
target. Package the selected graph, tokenizer, ordered labels, manifest and
model card together. Pin the manifest and verify each artifact's digest and
size before loading. DeBERTa's pinned revision ships no `tokenizer.json`, so a
release must pin the converted file and the
[measured parity gap](tokenization.md#unresolved) must be closed first.

Application UI, downloads and on-device draft review belong to the consumer.
