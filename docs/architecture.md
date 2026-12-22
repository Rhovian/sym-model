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
| [Record reader](../sym_model/records.py) | Validate labels, check IDs and drop malformed model spans |
| [Scorer](../sym_model/evaluation.py) | Filter, match spans, classify each error and queue it for private review |
| [Command line](../sym_model/__main__.py) | Read input bytes, hash them, run evaluation and optionally save a record |
| [ML smoke test](../sym_model/smoke.py) | Exercise training and CPU export with generated token IDs |
| [Model lock](../models.lock.toml) | Bind the seed, reference, windows and base revisions |

## Planned adapters

Preserve the original string and map tokens back to it. Include special tokens
and any schema prompt in the token budget. Long notes need sentence windows
with one shared sentence. Merge overlaps in original coordinates. Test tokens
that include a leading space and record the fallback for an oversize sentence.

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
size before loading. Tokenizer conversion still needs parity evidence for
DeBERTa, whose pinned revision provides a SentencePiece model.

Application UI, downloads and on-device draft review belong to the consumer.
