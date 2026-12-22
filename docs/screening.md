# Compact challenger screening

Evidence for [issue 21](https://github.com/Rhovian/sym-model/issues/21): how much
smaller the eligible set could be, and whether the five pinned checkpoints hold up
against their own upstream configuration. Recommendations only. No candidate was
scored, no weights were trained, and [the lock](../models.lock.toml) is unchanged.

**Status** · Configuration audit and offline measurement. Every number below comes
from a config, a tokenizer asset, or a forward pass on **random** weights at the
exact configured shapes. Random weights fix tensor shapes, so memory transfers to
the real checkpoint; **extraction quality, recall and pretrained parity do not.**
Nothing here ranks candidates on accuracy.

## The five, against their pinned revisions

| Candidate | Revision | License | Weight files | Bare encoder | Published total | Positions | Lock window |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| `fastino/gliner2-multi-v1` | `ce747d79` | apache-2.0 | safetensors F32 | 277,536,768 | 307,098,645 | 512 | 512 |
| `fastino/gliner2-base-v1` | `f9634218` | apache-2.0 | safetensors F32 | 183,763,200 | 208,476,821 | 512 | 512 |
| `microsoft/deberta-v3-base` | `8ccc9b6f` | mit | **`.bin` only** | 183,831,552 | — | 512 | 512 |
| `answerdotai/ModernBERT-base` | `8949b909` | apache-2.0 | safetensors F32 | 149,014,272 | 149,655,232 | 8,192 | 8,192 |
| `jhu-clsp/ettin-encoder-150m` | `45d08642` | mit | **`.bin` only** | 149,014,272 | — | **7,999** | **8,192** |

**One basis for every parameter figure in this report: the bare encoder** — the
fine-tunable backbone with no task head — built on a meta device from the pinned
local config. "Published total" is the `safetensors` metadata for the released
artefact, which includes whatever head the publisher shipped; it is blank for
the three `.bin`-only repositories, which publish no such metadata. The two
columns are not interchangeable:

| Candidate | Published − bare encoder | What the difference is |
| --- | ---: | --- |
| `answerdotai/ModernBERT-base` | +640,960 | the `ForMaskedLM` head (768×768 + 768 + 50,368 decoder bias) |
| `fastino/gliner2-base-v1` | +24,713,621 | GLiNER2 span, counting and schema heads |
| `fastino/gliner2-multi-v1` | +29,561,877 | the same heads over a larger vocabulary |

The "Positions" column is the number the *checkpoint's own pinned assets*
declare, resolved below for both the GLiNER2 pair and Ettin.

All eight repositories screened here are ungated and permissively licensed
(apache-2.0 or mit). Three ship no safetensors, so loading them means
`torch.load` on a pickle — that already applies to two locked candidates, so it
is a standing risk rather than a new one.

Supported inputs: all five are text-only encoders. `AutoConfig` reads three of
them; **both GLiNER2 repositories raise** on their top-level config, because
`model_type: "extractor"` is unknown to the pinned transformers 5.27.1. Their
tokenizers load normally (`DebertaV2Tokenizer`, fast). This confirms #3's report.

**ModernBERT-base and Ettin-150M are shape-identical** — both 149,014,272
parameters as bare encoders, 768 hidden, 22 layers, 12 heads, ffn 1,152, vocab
50,368. Their pairing in the comparison is a *pretraining-recipe* question, not
a size question; they differ only in `local_rope_theta` (10,000 vs 160,000),
`position_embedding_type`, and training data. ModernBERT-base's larger
*published* figure is its MLM head, which fine-tuning discards, so it does not
disturb the identity.

### Tokenizer assets, measured

Ettin-150M reuses ModernBERT-base's tokenizer **byte for byte** — identical
sha256 for all three files:

| File | ModernBERT-base | Ettin-150M |
| --- | --- | --- |
| `tokenizer.json` | `9fd55248d51d3397…` | `9fd55248d51d3397…` |
| `tokenizer_config.json` | `3cd2017ff46d0a52…` | `3cd2017ff46d0a52…` |
| `special_tokens_map.json` | `ea97ecdbcc737130…` | `ea97ecdbcc737130…` |

`spm.model` is byte-identical (`c679fbf93643d19a…`) across
`microsoft/deberta-v3-base`, `microsoft/deberta-v3-xsmall` and
`fastino/gliner2-base-v1`, so #3's DeBERTa SentencePiece parity finding applies
unchanged wherever that tokenizer appears.

Both GLiNER2 tokenizers declare `model_max_length: 1e30` — the "no limit"
sentinel. **Nothing in the tokenizer will truncate at 512**; the window has to be
enforced by our own code.

### Reconciling Ettin's 7,999 with the lock's 8,192

The lock records 8,192; the pinned `config.json` configures 7,999.

**Root cause.** Ettin-150M ships ModernBERT-base's tokenizer verbatim, and that
file declares `model_max_length: 8192`. The lock recorded the *tokenizer's*
number; the *model* declares 7,999. Ettin-68M declares 7,999 too, so this is an
upstream family choice, not a per-checkpoint typo.

**Neither number is enforced.** ModernBERT is rotary. With
`position_embedding_type: "sans_pos"` the model holds no absolute position
table at all — its only embedding parameters are
`embeddings.tok_embeddings.weight` and `embeddings.norm.weight`. Measured: a
`ModernBertModel` configured with `max_position_embeddings=100` runs a
400-token input and returns shape `(1, 400, 64)` without error, under both
`sans_pos` and `absolute`.

**Consequence.** Exceeding the declared range degrades silently instead of
raising, which is exactly why #3's `budget() = min(lock, checkpoint)` is the
right conservative rule. Ettin's note budget is **7,997** (7,999 − 2 specials),
not 8,190.

**Recommendation (owner's call, not applied):** record 7,999 for Ettin in the
lock, so the lock states a model property rather than a tokenizer default.

The same declared-versus-trained gap recurs in both challengers: EdgeCoder
declares 2,048 against a card claiming 8,192, and GLiNER2.5 declares
`max_len: 4096` over a 512-position encoder. Treat every window number in this
project as a claim to verify against the checkpoint that will be shipped.

### Confirming the GLiNER2 512

#3 first reported `configured_positions: null` for both GLiNER2 repositories and
asked #21 to confirm it, then reported 512 after reading the bundled encoder
config. **512 is available from the pinned repositories themselves**, by two
routes:

- **Bundled, and the one to prefer.** Both pinned repositories also ship
  `encoder_config/config.json`, which *does* declare
  `max_position_embeddings: 512`, together with `vocab_size` 128,011 (base) and
  250,112 (multi) — the extended vocabularies that include the 11 schema
  tokens. This is the encoder actually bundled with the checkpoint, so 512 is
  **verifiable offline from pinned assets**.
- **Backbone.** `microsoft/deberta-v3-base` configures 512 (verified in cache)
  and `microsoft/mdeberta-v3-base` configures 512 (read at revision
  `a0484667`). This explains *why* the bundled value is what it is, but it
  depends on repositories the lock does not pin.

Only the *top-level* `config.json` of each repository lacks a position field,
which is what `AutoConfig` reads and rejects.

**Recommendation to #3, stated once:** read `encoder_config/config.json` for the
GLiNER2 pair and report **512** with that file as the source. Do not fall back
to `null`, which would discard a fact checkable offline from pinned assets.
Whether that matches #3's reader as written cannot be checked from here — that
code is unmerged at `5668ddb`.

Either way the value is **inherited, not independently trained**: the lock's 512
is correct, but it is only as stable as the bundled encoder config, because
neither backbone is pinned in the lock.

### Span coverage against the two original grids, `max_width` 8

Both pinned configs set `max_width: 8` and `token_pooling: "first"`, and neither
sets `word_splitter`, so both use gliner2 2.2.0's default `whitespace` splitter —
which `gliner2/models/base.py:710` documents as the one used to train the public
checkpoints. **The two grids are therefore identical.** They differ only in
`counting_layer` (`count_lstm_v2` vs `count_lstm`) and backbone.

The grid scores every run of at most 8 **words**, not subwords. That splitter
makes each punctuation mark its own word and merges hyphen/underscore runs into a
single word. A mention the grid cannot name is unreachable at any threshold, so
this is a ceiling on recall that exists before training.

Measured with [`sym_model.screening`](../sym_model/screening.py) over 12 invented
notes carrying 16 mentions:

| Outcome | Count |
| --- | ---: |
| Representable | 14 |
| Unaligned with word edges | 1 |
| Wider than 8 words | 1 |
| **Ceiling at `max_width` 8** | **0.875** |

**Reproducing this table.** The 12 notes and their mentions are committed as
`FIXTURE` in [`tests/test_screening.py`](../tests/test_screening.py), and
`test_reproduces_the_reported_grid_ceiling` regenerates every count above,
asserting `Coverage(16, 14, 1, 1, 0)` and the 0.875 ceiling. It derives word
offsets from the pinned splitter rather than from stored constants, so a gliner2
bump that changes `resolve_word_splitter`'s signature or its `(token, start,
end)` yield **fails** the test. Only an absent `ml` extra skips it, which keeps
the lightweight suite offline; the `smoke` job, which installs the extra, runs
the suite so the figures are regenerated in CI:

```sh
uv run --locked --extra ml python -m unittest discover -s tests -v
```

An inverted span is counted as `malformed` rather than `unaligned`. The reader
rejects `start >= end` upstream, so such a span indicts the input, not the grid —
keeping it out of the `unaligned` bucket is what lets that bucket carry the
splitter argument below.

| `max_width` | 4 | 6 | 8 | 10 | 12 | 16 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ceiling | 0.688 | 0.812 | 0.875 | 0.875 | 0.938 | 0.938 |

Two distinct failures, and widening the grid only fixes one:

- **Unaligned.** A mention inside a hyphen-joined run — `sugar` within
  `sugar-free` — has no grid slot at *any* width; the sweep stays at 15/16
  through width 16. Only a different splitter reaches it.
- **Too wide.** An 11-grid-word dish name needs width 12. Note that punctuation
  inside a mention spends width: `garlic, rosemary` costs three grid words, not
  two.

These are fixture-scale figures that characterise the failure modes. They are
**not** a corpus estimate, and the 0.875 should not be quoted as one.

Taggers have no such ceiling — they label each word independently — which is the
clearest structural argument for the tagger family on this task.

### What actually separates base from multi

The grid is identical, so the difference is the subword budget inside the 512
window. The multilingual vocabulary is *less* efficient on English despite being
larger (250,101 vs 128,000):

| Invented English text | Words | `gliner2-base-v1` | `gliner2-multi-v1` |
| --- | ---: | ---: | ---: |
| `Tea, no chest pain.` | 6 | 6 | 6 |
| Breakfast sentence | 14 | 14 | **21** |
| Dinner sentence | 14 | 14 | **22** |

So `gliner2-multi-v1`'s 512-token window holds roughly a third less English note
text than `gliner2-base-v1`'s, and it is also the largest candidate in the set at
307M parameters. The README asks "what does a smaller vocabulary cost in
recall?"; on English the cost runs the other way.

## Challengers

Revisions pinned at screening time. **None is proposed for the lock.**

| Challenger | Revision | License | Bare encoder | Published total | Stored dtype |
| --- | --- | --- | ---: | ---: | --- |
| `jhu-clsp/ettin-encoder-68m` | `ac19ae4bc51093b31c475665ac872a936d056cc2` | mit | 68,144,640 | — | F32 (`.bin` only) |
| `knowledgator/EdgeCoder-31M` | `7ca6725c36d460acb68df262e6b3aecb5dea4abe` | apache-2.0 | 31,036,416 | 31,036,416 | BF16 |
| `fastino/gliner2.5-small-v1` | `b5d42bf7dc7d01c40304ae4ed43c2f13c325a75b` | apache-2.0 | 70,647,936 | 73,881,879 | F32 |

### Label projections each family can express

[`architecture.md`](architecture.md) fixes the tagger scheme at **17 labels** —
4 kinds × 2 occurrence states × {B, I}, plus the outside label. The families
reach that target very differently, and this is the axis on which a "smaller
model" can quietly stop being able to do the job:

| Family | How the label set is expressed | Cost of the 17-label scheme |
| --- | --- | --- |
| Taggers (Ettin-68M, EdgeCoder, ModernBERT, Ettin-150M, DeBERTa) | one linear projection `hidden → 17`, after whatever pre-head the implementation inserts | Ettin-68M **271,377** total; EdgeCoder **6,545** |
| GLiNER2 pair (`span`) | labels are **text** in the schema prompt, scored against the span grid | no fixed projection; every label costs window tokens, and occurrence is **not** expressible as a span label |
| GLiNER2.5 (`boundary`) | the same label-text schema, plus record and relation heads | as above, with `enable_records`/`enable_relations` adding structure the task does not need |

Two consequences worth recording:

- **The two families price the head differently, and neither price matters.**
  `DebertaV2ForTokenClassification` puts the classifier straight on the encoder,
  so EdgeCoder's whole head is the 384×17 + 17 = **6,545**-parameter projection.
  `ModernBertForTokenClassification` inserts a `ModernBertPredictionHead` dense
  plus norm (512×512 + 512 = 262,656) in front of it, so Ettin-68M's head is
  262,656 + 8,721 = **271,377** — which is why the export row below reports
  68,416,017 against a 68,144,640 bare encoder. On a 68M backbone that is 0.4%,
  so head size separates nothing here; it is quoted only so the two figures in
  this report agree.
- **EdgeCoder's 128-dim embedding is input-side only.** `embedding_size: 128`
  factorises the *input* token table and projects up to 384 before layer 1; the
  classification head reads 384-dim hidden states like any other DeBERTa-v2, so
  the 17-label projection is unaffected by the factorisation.
- **The span family cannot carry occurrence in the label.** The 17-label scheme
  encodes "had it" versus "skipped it" in the label itself; GLiNER2's grid
  predicts *kind* for a span, so the occurrence decision has to come from a
  second head or a downstream filter. That is a structural difference between
  the two families on this task, not a tuning detail, and it is unresolved how
  either GLiNER2 variant would express the 8 kind × state combinations.

### Ettin 68M — model scaling

Same family as the locked Ettin-150M: `ModernBertForMaskedLM`, vocab 50,368,
`max_position_embeddings: 7999`, `sans_pos`. Smaller on every axis — 512 hidden,
19 layers, 8 heads, ffn 768.

| | Ettin-68M | Ettin-150M |
| --- | ---: | ---: |
| Parameters | 68,144,640 | 149,014,272 |
| Embedding table | 25.8M | 38.7M |
| Transformer body | 42.3M | 110.3M |
| Forward delta at 7,999 tokens | **1,154 MB** | 1,328 MB |

This is the cleanest size probe available. What is **measured** to match the
incumbent: the architecture (`ModernBertForMaskedLM`, `sans_pos`), the declared
positions (7,999), and the configured vocabulary size (50,368) — so the models
differ in capacity, not in window semantics, and #3's window code needs no
change. Its `.bin`-only packaging matches Ettin-150M's, so it introduces no new
offline risk, and the export path is measured OK above.

What is **not** measured: whether the 68M repository's `tokenizer.json` is
byte-identical to ModernBERT's. The 150M/ModernBERT identity is verified by
digest; the 68M file was never fetched, and this offline pass cannot fetch it
(Unresolved 3). The admission below therefore rests on vocabulary-size and
configuration agreement only — enough to call it the same tokenizer *family*,
not enough to call the asset identical. Confirming that digest is cheap and
should precede any training run.

Upstream's own GLUE table puts Ettin-Enc-68m (87.2 avg) above EdgeCoder-31M
(86.0) and above BERT-base.

### EdgeCoder 31M — smaller CPU tagger

A plain `DebertaV2Model` with `model_type: "deberta-v2"`, so unlike the GLiNER2
repositories it is fully `AutoConfig`/`AutoModel` readable with no custom code.
Its 31,036,416 parameters reproduce exactly from the config.

**Dtype.** `torch_dtype: "bfloat16"`, and the published safetensors are BF16
(62.1 MB; 124.1 MB if upcast to fp32). CPU training and ONNX export will want
fp32, so the download size is not the working size.

**Effective context — the card and the config disagree.** `config.json` declares
`max_position_embeddings: 2048`. The model card states 8,192 three times
(headline, specification table, and a length curriculum ending at 8,192).
Neither number is enforced: with `position_biased_input: false` there is no
absolute position table, and the only position parameter,
`encoder.rel_embeddings.weight`, is sized `2 × position_buckets` (1,024 rows) —
independent of both figures.

**The binding limit is memory.** HF's disentangled attention is quadratic.
Measured on EdgeCoder's exact configured shapes, one fresh process per length:

| Sequence length | 512 | 1,024 | 2,048 | 4,096 | 8,192 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Forward delta (MB) | 83 | 223 | 859 | 3,154 | **6,975** |

At its advertised 8,192 context EdgeCoder needs about **7 GB**, which is
**5.3× Ettin-150M's 1,328 MB at 7,999** — despite having 4.8× fewer parameters.
The card's own remedy, FlashDeBERTa, is a CUDA extension (its example calls
`.to("cuda")`) and is not a pinned dependency, so it does nothing for an offline
CPU target. A 62 MB download is not a working long-context extractor.

**Export risk, measured — and it is not the operator set.** `smoke.py` imports
`DebertaV2ForTokenClassification` but exports the ModernBERT classifier, so the
project's `dynamo=True` path had only ever been exercised for ModernBERT/Ettin.
That left DeBERTa-v2 disentangled attention untested for the one challenger
whose entire case is CPU deployability. Tested here with random weights at
EdgeCoder's exact configured shapes and a 17-label head:

| Graph | `dynamo=True`, opset 18 |
| --- | --- |
| `DebertaV2ForTokenClassification`, EdgeCoder shapes (31,042,961 params) | **OK** |
| `DebertaV2ForTokenClassification`, 768-hidden gliner2 backbone shape | **OK** |
| `ModernBertForTokenClassification`, Ettin-68M shapes (68,416,017 params) | **OK** |

So EdgeCoder carries **no graph-level export blocker**, and neither does the
768-hidden DeBERTa-v2 shape underlying the locked GLiNER2 backbones. Its export
risks are the BF16 → fp32 cast and the memory above, not a missing operator.
This also means "no new export risk" is now measured for Ettin-68M rather than
inferred from ModernBERT coverage. GLiNER2.5's own 384-hidden
deberta-v3-xsmall shape was not run; ONNX dispatch does not vary with hidden
size, so these rows still locate its export defect in the boundary head.

Other notes: 52.8% of its parameters (16,396,800) are the word embedding table,
leaving a 14.6M body. Tokenizer is DeBERTa-v3 SentencePiece (vocab 128,100),
shipping both `spm.model` and `tokenizer.json`, with only `[MASK]` added and the
same `model_max_length` sentinel. It is an RTD discriminator with no MLM head,
which the card states and which is fine for token classification.

### GLiNER2.5 small — boundary extraction

`model_type: "gliner2"`, not the locked pair's `"extractor"`. Still unknown to
transformers 5.27.1, so `AutoConfig` still fails — but **the pinned gliner2 2.2.0
parses it**: `config_version: 3`, `architecture: "boundary"`, and the registry
holds `{'span', 'boundary'}`.

**Graph construction verified.** `AutoExtractor.from_config` builds a
`BoundaryExtractor` with **73,881,879 parameters — exactly the published
safetensors total**, so the pinned library constructs the same graph as the
release:

| Component | Parameters |
| --- | ---: |
| encoder (`deberta-v3-xsmall`) | 70,647,936 (95.6%) |
| relation_scorer | 1,478,786 |
| boundary_head | 1,051,282 |
| record_decoder | 407,426 |
| classifier | 296,449 |

**No `max_width`.** `gliner2/configuration.py:747` warns that "max_width is
ignored by the boundary architecture". Candidates come from start/end top-k
(24/24, `ends_per_start` 12, `candidate_budget` 192, `boundary_top_k_max` 128),
so there is **no fixed width ceiling** — it could name both mentions the width-8
grid misses, bounded by top-k budget rather than span width. This is the one
genuine architectural gain over the locked span models, and the reason to keep
it in view even though it is not adoptable today.

**Export feasibility (separate test, head only, random weights).** The
`BoundaryHead` (1,051,282 parameters) builds and runs eagerly, and
`torch.export.export` traces it. ONNX conversion then fails:

```
DispatchError: No ONNX function found for aten.sort.stable
```

at opsets **18, 20 and 23** under the pinned torch 2.16.0. The deprecated legacy
TorchScript exporter succeeds. Because `sym_model/smoke.py:74` exports with
`dynamo=True`, **this fails on the project's own export path.** The head is also
full of data-dependent `nonzero` calls, so dynamic output shapes are a standing
export concern beyond this one missing operator.

**Offline path defect.** `AutoExtractor.from_config` builds its
`SchemaTransformer` from `config.model_name`, reaching for
`microsoft/deberta-v3-xsmall` instead of the repository's own bundled
`tokenizer.json`. Under `HF_HUB_OFFLINE=1` the build raises. Worse,
deberta-v3-xsmall ships `spm.model` with **no `tokenizer.json`**, and that
`spm.model` is byte-identical to deberta-v3-base's — so this candidate inherits
exactly the DeBERTa SentencePiece conversion gap #3 flagged, even though its own
repository ships a converted tokenizer that the loader ignores.

**Other risks.** `max_len: 4096` sits over an `encoder_config` configuring 512
positions, and the encoder is a 384-hidden DeBERTa with quadratic attention, so
4,096 is not a usable CPU window. Both `enable_abstention: true` (threshold 0.5)
and `enable_count_head: true` are set, so architecture.md's warning that an
auxiliary count prediction must not suppress every item applies to **two**
suppression paths here, not one.

## Admission table

Recorded **before** any dev score exists for any candidate. Screening evidence
only; no roster approval, no lock edit, no replacement of an original candidate.

| Model | Decision | Reason |
| --- | --- | --- |
| The five pinned candidates | **Retain all five** | No screening result displaces any of them. One lock discrepancy to fix (Ettin window 8,192 → 7,999); owner's call. |
| `jhu-clsp/ettin-encoder-68m` | **Admit — scaling probe** | Architecture, declared positions (7,999) and configured vocabulary (50,368) match the locked Ettin-150M, so it isolates capacity. 2.6× smaller body, lowest measured long-context memory (1,154 MB at 7,999), MIT, no change to shared window code, 17-label export measured OK. Tokenizer *asset* identity is asserted at family level only — the 68M digest is unfetched (Unresolved 3) — so confirm it before training. |
| `knowledgator/EdgeCoder-31M` | **Exclude from the long-note role.** Admit only as a 512-window tagger, if at all | Its advertised 8,192 context is unusable on CPU (~7 GB, 5.3× Ettin-150M); card and config disagree (8,192 vs 2,048) and neither is enforced; the only remedy is a CUDA-only kernel outside the pinned set. Cheap and clean at 512 (83 MB), but there it competes with deberta-v3-base rather than with the long-context taggers, and upstream's own GLUE table already places Ettin-68M ahead. |
| `fastino/gliner2.5-small-v1` | **Admit for export and boundary investigation only — not a drop-in candidate** | Real gain: no `max_width` ceiling, and the graph reproduces the published parameter count exactly. Blockers: ONNX export of **the boundary head** fails on the project's dynamo path (`aten.sort.stable`), while DeBERTa-v2 token classification exports fine at two other hidden sizes — its own deberta-v3-xsmall shape was not run, but ONNX dispatch does not turn on hidden size, so the defect is the head rather than the backbone family; the graph cannot be built offline; it inherits the DeBERTa tokenizer conversion gap through its backbone, and it adds a second suppression head. |

**How small could the eligible set get?** The smallest locked candidate is
~149M. Screening supports going to **68M** (Ettin-68M) with no new window,
offline or export risk, and no tokenizer change beyond an unconfirmed asset
digest (Unresolved 3). **31M** is reachable only by giving up the
long-note role that motivates the long-context family. Parameter count is the
wrong axis for the long-note question: at realistic lengths the 31M model costs
five times the memory of a 150M one.

## Unresolved

Separate from the measurements above; none is settled here.

1. EdgeCoder's body size measures 14.64M against the card's "14.2M without the
   embedding table". Probably the 128→384 projection, not confirmed.
2. GLiNER2.5's `encoder_config` declares `dtype: "float16"` while the published
   safetensors are F32.
3. Whether Ettin-68M's `tokenizer.json` is byte-identical to ModernBERT's. The
   150M/ModernBERT identity is verified by digest; the 68M file has not been
   fetched. Its admission rests on vocabulary and configuration agreement only,
   so confirm this digest before any training run.
4. Whether `aten::sort.stable` can be registered for the dynamo exporter, or
   whether #6 would accept the deprecated legacy exporter.
5. Whether gliner2 can be made to load a repository's bundled tokenizer instead
   of `config.model_name`, which is what blocks the offline build.
6. How either GLiNER2 variant would express the 8 kind × occurrence-state
   combinations that the 17-label tagger scheme encodes directly. The span grid
   predicts kind only, so occurrence needs a second head or a filter, and which
   is unmeasured.
7. **Everything about quality.** No pretrained weights were loaded for any
   candidate. Nothing here measures extraction quality, recall on real notes, or
   pretrained parity, and no result below the graph level should be read as a
   ranking.

## Reproducing

**Provenance.** Measured at source revision `b4c01b9` on macOS (Darwin 25.6.0,
`arm64`, Apple silicon) with Python 3.14.11, torch 2.16.0, transformers 5.27.1
and gliner2 2.2.0, `torch.get_num_threads() == 4`, CPU only. The forward-delta
tables are device-dependent in absolute terms; the ratios they are used for
(EdgeCoder 6,975 MB against Ettin-150M 1,328 MB) are not.

Configuration facts come from each pinned `config.json`,
`encoder_config/config.json`, `tokenizer_config.json` and `spm.model`. Parameter
counts are bare encoders built on a meta device from those configs; memory comes
from forward passes on random weights at the exact configured shapes, one fresh
process per length. Span coverage comes from `sym_model.screening` with word
offsets from the pinned `gliner2` whitespace splitter, over invented notes only,
and is regenerated by `test_reproduces_the_reported_grid_ceiling`. Checks run for
this change are listed in the worker report.

Two figures are **not** re-readable offline: Ettin-68M's and EdgeCoder's configs
are not in the local cache, so their parameter rows were rebuilt from the
configuration values recorded during the original screening pass on 2026-12-21
rather than re-read from pinned assets. Both reproduce their upstream-reported
totals exactly (68,144,640 and 31,036,416), which is the available cross-check.

One deviation to record: building the GLiNER2.5 graph caused gliner2 to download
`microsoft/deberta-v3-xsmall`'s pretrained weights (241 MB `.bin` plus 241 MB
safetensors) into the shared Hugging Face cache, because `from_config` loads the
backbone pretrained rather than initialising it randomly. All four files (two
snapshot links and two blobs) were deleted immediately and removal was verified.
No candidate weights were downloaded, and the export test above needs none.

The evidence that those four paths were **new to this experiment** is partial.
Strong at the repository level: the session's first command listed the cache
root, and `models--microsoft--deberta-v3-xsmall` was absent from it, so the
directory and its snapshot links were created by this work. Weaker at the blob
level: the two blobs are content-addressed in the shared `blobs/` tree, and no
link count or inode was captured before deletion, so the claim that nothing else
referenced them rests on the fact that no other cached repository holds
deberta-v3-xsmall weights. A pre-deletion `stat` would have settled it and was
not run.
