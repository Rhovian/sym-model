# Adapter contract

An adapter is everything between the note the writer typed and the claims the
scorer reads. It owns the schema or the label set, the windows, the forward
pass, the decoding and the mapping back into the note's own coordinates. The
scorer owns nothing above that line, and the application owns nothing below it.

This page is the contract for [#22](https://github.com/Rhovian/sym-model/issues/22).
It extends [the tokenizer and window contract](tokenization.md), which still
owns coordinates, budgets, packing, the oversize-sentence cut and duplicate
removal. [`sym_model/adapters.py`](../sym_model/adapters.py) holds the decoding,
with no ML import at all; [`sym_model/cpu.py`](../sym_model/cpu.py) builds the
real models from the pinned assets and runs them.

**Status · generated weights.** Every model measured here is built from a cached
configuration at the revision [the lock](../models.lock.toml) pins, with weights
generated under the project seed. That fixes the architecture, the tensor
shapes, the operators, the score computation and the decoding. It fixes nothing
about extraction quality, recall or pretrained parity. No candidate is scored,
ranked, admitted or displaced by anything on this page, the roster is unchanged,
and no checkpoint was downloaded.

## Preparation, and the offline path beside it

```sh
uv run --locked --extra ml python -m sym_model prepare
uv run --locked --extra ml python -m sym_model.cpu
```

`prepare` is the only networked step and caches tokenizer and configuration
assets at the pinned revisions. It fetches no weights, and neither does the
second command: GLiNER2 is handed the bundled `encoder_config/config.json`, so
its encoder is initialized rather than loaded, and the taggers are built with
`from_config`. Left to itself the library resolves `config.model_name` and
reaches for a backbone the lock does not pin, which is both a network call and
the wrong identity; passing the pinned tokenizer and the bundled encoder
configuration is what avoids it.

Running the check behind an unreachable host leaves every number below
unchanged. That is evidence for the cached path rather than proof that nothing
was attempted — a request that fails and falls back to the cache looks the same
from outside — and `prepare` still needs the network on a cold cache.

Running it before `prepare` says so, because the shared inventory raises
`NotCached` rather than reporting a read error.

## What both families share

| Stage | Where | What the adapter must not do |
| --- | --- | --- |
| Windows | [`windows`](../sym_model/windows.py) | Normalize, trim or case-fold the note |
| Forward pass | the candidate's own graph | Substitute a miniature model for the family's |
| Decoding | [`adapters`](../sym_model/adapters.py) | Invent a boundary the model did not give |
| Mapping back | `locate`, then the reader's word rules | Hand back a span the reader would drop |
| Deduplication | `records.merge` | Collapse two occurrences of one phrase |
| Decision | `adapters.decide` | Rank two windows that disagree |

`decide` runs the scorer's own stages in the scorer's own order —
deduplication, confidence, conflicts, occurrence — so an adapter's drafts are
the drafts the scorer reports for the same hits. A mention two windows
contradict is withheld and queued, never ranked:
[the owner's ruling](annotation.md#a-models-own-pass).

### Two reader rules, and only one of them is `locate`'s

`locate` tightens both decoded edges onto word characters. It does **not**
refuse a span that splits a word, because the cut path starts a piece mid-word
by construction, so each adapter checks that rule itself through
`records.splits` and reports the mention as refused. Without it a draft over
`punctuated` inside `unpunctuated` has word-character edges, reaches the
scorer, and is dropped there and merely counted.

A leading run of spaces is reachable from no token once both edges are
tightened, so a note's first characters can carry no mention at all. The shared
fixture records that gap for the `leading` note.

## The span family

### Label descriptions

GLiNER2 scores label **text**, not a projection, so the four descriptions are
part of the model input and a checkpoint is only comparable with the
descriptions it was scored under. `DESCRIPTIONS_VERSION` moves with them.
[`sym_model/adapters.py`](../sym_model/adapters.py) carries invented public
descriptions; the wording a release would ship is an owner decision, and
`--descriptions PATH` reads the real four from outside the checkout so the
schema cost can be measured without them entering this repository. The command
refuses a path inside the checkout, and reports counts and a digest only. A
file that breaks a description rule is a usage error naming the rule, and any
file the run cannot read at all is one usage error for the whole command: the
supplied path is never printed, because the path is itself private input, and
naming one file would blame it for a fault in another.

### The schema really costs more than the placeholder said

[The token budget](tokenization.md#token-budget) carried a placeholder: a
ten-token prompt and two special tokens, giving a 500-token note budget for both
GLiNER2 rows. Measured against the real serialized schema, both halves of that
were wrong, in opposite directions.

GLiNER2 assembles its own model input — schema tokens, `[SEP_TEXT]`, then the
note's words — and converts that list to ids directly, so the tokenizer adds no
`CLS` or `SEP` on this path at all. The special-token cost is **zero**. The
schema cost is every position the batch maps to something other than the text,
which is what `schema_overhead` counts.

| Candidate | Placeholder prompt | Real prompt | Specials | Placeholder budget | Real budget |
| --- | ---: | ---: | ---: | ---: | ---: |
| fastino/gliner2-base-v1 | 10 | 71 | 0 | 500 | **441** |
| fastino/gliner2-multi-v1 | 10 | 89 | 0 | 500 | **423** |

Measured with this repository's invented descriptions at
`DESCRIPTIONS_VERSION` 1.0.0. The multilingual vocabulary is less efficient on
the same English descriptions, which is the same asymmetry
[screening](screening.md#what-actually-separates-base-from-multi) found on note
text. Longer descriptions cost more again: a supplied set roughly a third longer
moved the prompts to 94 and 119 tokens and the budgets to 418 and 393. The
wording a release would ship is an owner decision, so neither figure is final —
but the order of magnitude is, and 500 is not it.

### Only positive mentions, and the count pinned at one

`span_targets` keeps drafted mentions and reports the rest as lost. The grid
predicts a kind for a candidate span and has no cell for an occurrence, so every
hit this family produces is a positive: an absence it predicted would be an
absence it could not represent. That is the structural difference
[screening](screening.md) recorded, and it is unchanged here.

The library's auxiliary count head gates the whole task: at a predicted count of
zero it returns no spans at all, for every label. Evaluation and export
therefore pin the structural count to one, which is
[the architecture's](architecture.md#adapters) requirement that an
auxiliary count prediction must not suppress every item. The head's own
prediction is measured and reported beside the run; it is never obeyed.

Measured over every window of this run, the risk is not hypothetical. On
`gliner2-multi-v1` the count head predicted zero in 23 of 41 windows with this
repository's descriptions, and in all 42 with a supplied set — the library would
have returned nothing at all for those windows, for every label. On
`gliner2-base-v1` it never predicted zero and never predicted one either. These
are generated weights, so the numbers say nothing about a trained head; they
show that the gate exists and that pinning the count is what closes it.

### A mention wider than the grid

Both pinned revisions set `max_width: 8` over the `whitespace` splitter, so the
grid names every run of at most eight **words** — punctuation included as words.
A wider mention has no slot at any threshold.

`grid()` measures that loss over an invented note whose dish name spans eleven
grid words. It never trims the mention, narrows it or drops it from the
fixture: the loss is reported and **the policy is unapproved**. Widening the
grid reaches this case and does not reach a mention inside a hyphen-joined run,
which is the same split screening recorded. Which, if either, to adopt is an
owner decision and is kept out of the rest of this work.

## The tagger family

The 17 labels and their order are frozen in
[`projections.TAGGER_LABELS`](../sym_model/projections.py): the outside label
first, then beginning and continuation for each kind and occurrence state, in
the policy's kind order. The adapter reports a digest of that order with every
run, so a reordering is visible rather than silently rescoring an export.

`decode_bio` reads one window's per-token labels back into mentions and fixes
four things the contract named:

| Case | What the decoder does |
| --- | --- |
| A token covering no characters | Treated as a boundary: it closes an open mention and is counted under `boundaries`. A mention cannot span the model input's own frame. |
| Leading spaces inside a token | Left alone here; `locate` tightens the edge afterwards. The decoder never edits an offset. |
| Subwords | A mention spans every subword between its first and last, because each position carries its own label. |
| A malformed BIO sequence | A continuation label that continues nothing — first, or after another kind or state — opens a mention and increments `repaired`. |

Repairing rather than dropping is deliberate: dropping would lose a mention a
trained tagger really predicted, and relabeling the run would invent a boundary
the model did not give. Neither is silent, which is the point of the count.

A mention's score is the **lowest token confidence** inside it, as the
architecture fixes, so one unconvinced subword lowers the whole claim.

An absent mention stays absent. It is reported so the scorer can see what the
model asserted, and `had: false` is never draft eligible, so no absence the
tagger found can become a suggestion.

## Does every accepted annotation have a representation?

The issue opens by asking the label guide and the tokenizer contract to prove
that **every accepted annotation has a representation**. Native-against-graph
parity cannot answer that: two runtimes agreeing says nothing about whether a
range was nameable in the first place. This is the separate check that does.

```sh
uv run --locked --extra ml python -m sym_model.cpu --representation
```

It loads tokenizers and configurations only — no weights, no graph, no forward
pass — and asks, for every accepted invented annotation in
[`examples/policy.jsonl`](../examples/policy.jsonl) and
[`examples/events.jsonl`](../examples/events.jsonl), whether the candidate could
name that range at all. The annotations are **gold**. They are read through the
reader that screens gold, projected by
[the existing projections](../sym_model/projections.py), and the decoded claims
are counted and discarded: nothing from them becomes a prediction, and no model
sees them.

Each mention lands in exactly one bucket, so the reasons partition the total:

| Reason | What it means |
| --- | --- |
| **Representable** | Some run of this tokenizer's tokens decodes back to exactly that range, or both edges sit on this splitter's words and it fits the grid |
| **Policy** | The projection drops the claim before any boundary question: an unavailable occurrence for a tagger, anything but a drafted mention for the span family. The mention is lost, not the note it sits in |
| **Boundary** | No token run names the range, or neither edge sits on a word the splitter yields |
| **Width** | Wider than the span grid, unreachable at any threshold |

### Measured at the pinned revisions

`policy.jsonl` holds 21 mentions over 11 notes, all with known occurrence.
The 2027-01-01 fixtures keep `headache` [13,21) and the site in `chest pain`
[21,31). Both families retain the four specific supplement types. Generic
references and severity words lie outside the labels and add no policy loss.
`events.jsonl` holds 23 mentions over 16 notes and covers the contrasts
[the policy](annotation.md) decides, including hedged consumption, a hedge
beside a definite item, another person's item and a planted instruction recorded
as nobody's.

| Candidate | Set | Mentions | Representable | Policy | Boundary | Width | Notes refused |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| answerdotai/ModernBERT-base | policy | 21 | **21** | 0 | 0 | — | 0 |
| jhu-clsp/ettin-encoder-150m | policy | 21 | **21** | 0 | 0 | — | 0 |
| microsoft/deberta-v3-base | policy | 21 | **21** | 0 | 0 | — | 0 |
| fastino/gliner2-base-v1 | policy | 21 | 17 | 4 | 0 | 0 | 0 |
| fastino/gliner2-multi-v1 | policy | 21 | 17 | 4 | 0 | 0 | 0 |
| answerdotai/ModernBERT-base | events | 23 | **15** | 8 | 0 | — | 0 |
| jhu-clsp/ettin-encoder-150m | events | 23 | **15** | 8 | 0 | — | 0 |
| microsoft/deberta-v3-base | events | 23 | **15** | 8 | 0 | — | 0 |
| fastino/gliner2-base-v1 | events | 23 | 10 | 13 | 0 | 0 | 0 |
| fastino/gliner2-multi-v1 | events | 23 | 10 | 13 | 0 | 0 | 0 |

**No accepted annotation anywhere was lost to a token boundary, a word edge or
the grid width.** Every loss on these fixtures is the policy loss the projections
already report: the span family keeps eligible positives only, and the taggers
drop the eight `events.jsonl` claims that leave the occurrence unavailable — six
hedges, one other subject and one nobody's.

**No note is refused by either family.** Under policy 1.1.0 the taggers refused
two `events.jsonl` notes whole, costing three mentions rather than the one or two
carrying the hedge. Policy 2.0.0 charges the mention instead, so a note mixing a
hedge with a definite item still trains both families on the definite item, and
this adapter asks `tagger_labels` rather than restating the rule. A pending draft
decision is the one claim that still takes a note with it, and no fixture here
holds one.

Every eligible tagger range also **decoded back to itself**: 21 of 21 on
`policy.jsonl` and 15 of 15 on `events.jsonl`, for all three taggers, after
projecting gold onto the real token boundaries and reading it back through the
same `decode_bio` and placement an adapter uses. Of the 21, 9 spanned more than
one token on ModernBERT and Ettin and 5 on DeBERTa, so the round trip genuinely
carried mentions across subwords rather than naming each with a single token.
`pair-plan` — one phrase at two ranges with opposite claims — came back as both
ranges with their own flags.

**Scope.** Zero boundary loss is a result about these 44 invented mentions, not
a guarantee. The checked-in cases cover compounds, a multi-word symptom, a
multi-word mental symptom, spelling variants, a repeated opposite pair and a
planted instruction, but no mention inside a hyphen-joined run and none wider
than eight grid words — screening already recorded that both of those are lost, and the
grid-width case is measured separately above. A corpus will contain some.

**Roster implications.** None are claimed and nothing is changed. The two
GLiNER2 revisions score identically here because their grids are identical,
which reproduces [screening](screening.md#span-coverage-against-the-two-original-grids-max_width-8)
rather than adding to it. The span family's larger loss is the structural one
already recorded — it carries no occurrence — and it is a reason to keep asking
the question in [the open list](annotation.md#open-questions-for-the-owner), not
a reason to move a candidate. No policy, release gate or roster entry changes
here.

## Native against the CPU graph

Both families export on the project's own `dynamo=True` path at opset 18, with
dynamic axes so one graph serves every window length. The comparison runs the
same windows through the same decoding on both paths, so a difference is the
runtime's and not the adapter's.

The tagger exports as one graph. The span family exports as two, because the
library exposes exactly that seam: `encode_tokens` accepts an engine's own
encoder output, so an encoder graph and a span-scorer graph substitute for the
two tensor stages while the schema assembly, the pooling and the span decoding
stay where they are.

### What was run

Seven invented notes, each at two budgets: the revision's own measured budget
and a small one, so one sweep exercises a single window, several overlapping
windows and the oversize-sentence cut. Six are
[the shared fixture's](../examples/windows.json) — Unicode, a repeated word, a
repeated phrase behind two leading spaces, two mentions that overlap without
being the same mention, an unpunctuated sentence longer than its window, and a
four-sentence note — and the seventh is a long invented note of 7,800 code
points.

How far that note stretches a candidate depends on the candidate. At its own
full budget it took 7 windows on `gliner2-multi-v1`, 5 on `gliner2-base-v1` and
4 on `deberta-v3-base`, but **one** window on `ModernBERT-base` and Ettin, whose
8,190 and 7,997-token budgets swallow it whole. The second, small budget of 256
is what makes every candidate pack several windows: 8 to 12 there, and 9 for
each tagger.

The note stops short of filling an 8,192-position window on purpose. On
generated weights about half of every span grid clears the decode threshold, so
a longer note would measure the span family's **decoding** rather than its
forward pass. The numeric comparison below reaches further without decoding
anything, and one separate experiment reached the full window.

### Measured

Every candidate, every case, every budget: the exported graph decoded **the same
claims** as the native model, with no label and no kind lost on either family.

| Candidate | Family | Budget | Windows | Claims identical | Max score apart | Max tensor apart | Operators | Export s |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| fastino/gliner2-multi-v1 | span | 423 | 41 | yes | 3.6e-07 | 6.4e-06 | 32 / 18 | 4.9 / 0.9 |
| fastino/gliner2-base-v1 | span | 441 | 32 | yes | 3.0e-07 | 7.5e-06 | 32 / 18 | 4.7 / 0.6 |
| answerdotai/ModernBERT-base | tagger | 8,190 | 29 | yes | 5.7e-07 | 3.1e-06 | 31 | 6.1 |
| jhu-clsp/ettin-encoder-150m | tagger | 7,997 | 29 | yes | 8.6e-07 | 3.3e-06 | 31 | 6.0 |
| microsoft/deberta-v3-base | tagger | 510 | 31 | yes | 5.4e-07 | 3.3e-06 | 32 | 4.5 |

Both GLiNER2 budgets are the ones this repository's own descriptions produce;
a supplied set gives 418 and 393, and the window counts move with them.

"Claims identical" compares the mention set — kind, both offsets and the
occurrence flag. "Max score apart" is how far the two runtimes' confidences
differ on a claim they both made; "max tensor apart" is the largest absolute
difference in the raw logits or span scores. The probes differ by family: a
tagger is compared at **three** sequence lengths, the last capped at
`AGREEMENT_LIMIT` of 2,048 tokens, and the span family at **two** lengths for
each of its two stages, so its pair of figures is the encoder graph and the
scorer graph. Only `deberta-v3-base`, whose budget is 510, reaches a whole
window inside that cap; for the two 8,000-token taggers the sweep's deepest
probe is 2,048 of their 8,190 and 7,997. Every output is `FLOAT`; no dtype
changed across the boundary. Each probe is reported with `shapes_agree`,
`positions`, `masked_positions`, `masked_apart` and `max_abs_difference`,
including the case where the shapes disagree, and the opt-in check asserts on
all of them: `masked_apart` is the only signal that catches a runtime masking a
different span set, which plain arithmetic hides behind a `nan`. Where two
passes shared no claim at all, "max score apart" is reported as `null` rather
than `0`, which would read as agreement to the last bit. The
score difference is small enough that a comparison folding the score into the
mention's identity would have reported a different mention; it is reported
separately for exactly that reason.

**Time and memory**, one fresh process per candidate and per mode. `ru_maxrss`
is a process high-water mark that never comes back down, so a native-only run
is the only place an inference peak is attributable:

| Candidate | Model MB | Export adds MB | Cases add MB (with graphs) | Cases add MB (native only) | Warm native s | Warm graph s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| fastino/gliner2-multi-v1 | 1,903 | 3,195 | 0 | 268 | 4.4 | 3.6 |
| fastino/gliner2-base-v1 | 1,366 | 4,776 | 163 | 241 | 2.9 | 2.4 |
| answerdotai/ModernBERT-base | 1,600 | 3,697 | 119 | 77 | 1.7 | 2.5 |
| jhu-clsp/ettin-encoder-150m | 1,600 | 3,695 | 120 | 77 | 1.7 | 2.4 |
| microsoft/deberta-v3-base | 1,210 | 4,501 | 0 | 148 | 1.9 | 1.3 |

Warm seconds are the sum over every case and budget, each timed after a warm-up
call. **The exporter, not inference, is what costs memory here**: it holds the
native model, the graph's own copy of the weights and the optimizer's
intermediates at once, three to five times the model itself. A whole
8,192-position window makes that worse. That was measured **once**, as a
separate one-off experiment on `ModernBERT-base` over a single fixture case
rather than as part of the sweep: it reached about 10.5 GB, and the graph
agreed with the native model to 4.1e-06 at the full 8,192 tokens. It is the only
full-window numeric result on this page, and its cost is why `AGREEMENT_LIMIT`
caps the sweep's probe at 2,048. Every tagger export still declares its dynamic
axis to the full budget, so the graph is built for a length the sweep does not
drive it to.

### What each adapter refused, and why

Aggregates over every window of the run. Generated weights produce far more of
all of these than a trained checkpoint would; the point is that each is counted
rather than silently dropped.

| Candidate | Windows | Hits | Repaired BIO | Boundary tokens | Reached no word | Split a word |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| fastino/gliner2-multi-v1 | 41 | 874 | — | — | 0 | 0 |
| fastino/gliner2-base-v1 | 32 | 5,286 | — | — | 1,054 | 8 |
| answerdotai/ModernBERT-base | 29 | 3,060 | 1,052 | 58 | 541 | 18 |
| jhu-clsp/ettin-encoder-150m | 29 | 3,059 | 1,051 | 58 | 541 | 18 |
| microsoft/deberta-v3-base | 31 | 2,836 | 1,586 | 62 | 276 | 6 |

No hit anywhere cleared the 0.70 draft threshold, so **every candidate drafted
nothing**. On generated weights that is the expected result and it is not a
quality signal in either direction: a tagger's softmax over 17 labels rarely
exceeds 0.7 by chance, and a span score sits near a half. What the run shows is
that the path from original text to a draft decision is complete and that both
runtimes walk it identically.

## The shared consumer fixture

[`examples/windows.json`](../examples/windows.json) is the one fixture both this
issue and [#27](https://github.com/Rhovian/sym-model/issues/27) read. At schema
version 3 it carries, beside the windows and mentions it already had:

- `utf8` beside `utf16` on every note and every mention, so an application
  indexing bytes or UTF-16 units checks its own conversion instead of inferring
  one;
- `conversions`, two further invented strings that move a different pair of
  coordinates apart — a three-byte BMP character, and an accent written as its
  own combining code point;
- `decoder`, a **controlled decoder fixture**: invented token ids, offsets,
  labels and scores with the mentions, repairs, placements and drafts they must
  produce. Nothing measured on this page comes from it. It exists so the
  decoding can be checked with no model at all, and it is deliberately separate
  from the model runs.

### Coordinates, and what is still the app's to confirm

Offsets are zero-based code point indices into the original note with an
exclusive end, unchanged from [the protocol](protocol.md#inputs) and
[the policy](annotation.md#offsets). The fixture states the same ranges in
UTF-16 units and UTF-8 bytes so a consumer can verify a conversion rather than
derive one.

**This is not consumer sign-off.** Agreement with the application team on byte,
code point and UTF-16 conversion is still outstanding, and nothing here records
one.

## Effect on recorded lineage

Both adapters needed the reader's second span rule as a predicate rather than a
raised error, so `records.splits` was extracted from the reader and the reader
now calls it. The semantics are unchanged — the same spans are refused, with
the same diagnostic — but `rules.rule_set` digests
[`sym_model/records.py`](../sym_model/records.py) and `rules.matcher` digests it
beside the matcher, so **both digests move**. That is
[the protocol's](protocol.md#run-lineage) intent: a sidecar binds to the code
that ran, not to the behaviour someone believes it had.

| Identity | Moves | Why |
| --- | --- | --- |
| `rules.rule_set` | yes | digests the reader source |
| `rules.matcher` | yes | digests the reader source beside the matcher |
| `rules.label_schema` | no | the policy, the kinds and the 17 labels are untouched |
| `rules.lexicon`, `rules.context`, `rules.kinds` | no | the tables are untouched |

The three example sidecars in [`examples/`](../examples) are rebound here and
verified against the digests this revision computes. A private sidecar recorded
before this change has to be re-derived at this revision before a decision run;
scores themselves are unaffected, because no span's acceptance changed.

## Unresolved

Separate from the measurements above. None is settled here.

1. **Wide mentions.** Whether to widen the span grid, change the splitter, or
   accept the ceiling. The loss is measured; the policy is unapproved.
2. **Label descriptions.** The wording a release would ship, and whether the
   note budget the real schema leaves is acceptable for the span family at all.
3. **Occurrence in the span family.** The grid predicts kind only, so the
   occurrence decision needs a second head or a downstream filter. Unmeasured,
   and carried over from [screening](screening.md).
4. **Quality.** Nothing here loaded a pretrained checkpoint. No number on this
   page is evidence about extraction quality.
