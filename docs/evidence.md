# Research evidence and decisions

Keep enough information to reproduce a measurement after a worktree goes
away. The development scorer writes local aggregate JSON with `--record`.
The [protocol](protocol.md#save-evidence) lists the fields and their limits.

## Decision log

### 2026-12-17 · Python 3.14.11 for CPU experiments

Python 3.14.11 resolved the same ML dependency versions as 3.12.16 and passed
the local CPU export check on Apple silicon. Python 3.15.3 could not resolve
the pinned [ONNX Runtime 1.28.0 wheels](https://pypi.org/project/onnxruntime/1.28.0/#files).
Keep the runtime aligned with the intended deployment version and revisit
Python when the runtime target changes. Recheck with the commands in
[Contributing](../CONTRIBUTING.md#local-checks).

### 2026-12-17 · Measure both missed items and wrong drafts

The [scorer example](../README.md#try-the-scorer) shows that raising a
threshold can remove a false draft and then lose a real item. Keep the
wrong-note rate and item recall side by side, and report long notes separately.
The example exercises metric behavior. It supplies no model quality evidence.

### 2026-12-21 · An overlap is not proof of a false event

A draft inside a negated mention, such as the symptom in `Tea, no chest pain.`,
left exact-boundary diagnostics at zero while adding a wrong item. The scorer
now splits wrong items into false events, wrong kinds, unresolved overlaps and
unresolved unlabeled drafts, queues every error for private review and reports
`gate` as `blocked` while anything unresolved remains. Labels that disagree at
one boundary pair are unresolved too, in either label order, so no annotation
row order can produce a settled verdict.

The [annotation policy](annotation.md) still needs independent calibration.
A run with no unresolved reason but a proven false
event reports `gate: pending_ruling`, so its report is never byte-identical to
one with nothing to review. The bar itself is open: the owner decides whether a
proven false event blocks selection. Accuracy targets still need owner
approval, so the scorer has no pass value at all.

### 2026-12-24 · Two independent passes over the calibration batch

**Status and scope** · Fixture-scale calibration for
[issue 15](https://github.com/Rhovian/sym-model/issues/15) on the 13 invented
notes of [`examples/calibration/batch.jsonl`](../examples/calibration/batch.jsonl).
Not a dev measurement, no training, no held-out or real material. This closes
the independent-calibration gap named in the 2026-12-21 entry above.

**Provenance** · Source revision `1056d79`, policy version 1.1.0, macOS
Darwin 25.6.0, Python 3.14.11. Both passes were annotated from
[the guide](annotation.md) and the blank batch alone, in separate fresh
sessions, neither reading the other's output. The guide as read digested to
`eb4e4ad341030c2b2f6cad0a897aff558b597358071b35a7abc206dd42b37915`; review then
corrected its calibration instruction, offset example and open questions, so the
current file digests differently and these counts belong to the earlier text.
Batch `f2fda72244c3abb760fd01d9f983e39e37439ce7f58768714164055a6e6617d8`, first
pass `131d535361bf253462394965a49ac00aa5c63fe0586be92400097488f5e38c2a`, second
pass `a5b8b40c73fdf892cf8ca5a5b825bf9870fb6ac1bf184681550f997bf2154a5d`. Both
live outside the checkout. Commands, with private paths as placeholders:

```sh
uv run --locked python -m sym_model validate PASS_A
uv run --locked python -m sym_model.calibration PASS_A PASS_B
```

**Agreement, counted before any adjudication** · `notes: 13`, `agreed: 23`,
`kind_conflicts: 0`, `occurrence_conflicts: 0`, `boundary_conflicts: 2`,
`only_first: 0`, `only_second: 0`. The command compares its two inputs and never
reads the public template, and the three digests above identify separate files
without relating the labeled text to it, so that the batch is the one labeled
rests on the session provenance above and on the template check made against the
controlled passes before counting. Claims are compared on *identical* ranges
only, so `kind_conflicts: 0` and `occurrence_conflicts: 0` say that no pair of
exactly matching ranges carried a different kind, subject or assertion, while
unequal overlapping ranges count as boundary conflicts whatever they claim.
`boundary_conflicts: 2` is therefore one overlapping pair, not a count of
differing endpoints: which edge differs, and what each claimed, comes from
inspection kept in controlled storage, and the six fields are not one
denominator, as
[the guide explains](annotation.md#calibration-and-agreement).

**Decision** · The one disputed edge was resolved under the rules already in the
guide, keeping the wider of the two proposed spans. No answer in either pass was
edited, and resolving it added and changed no rule. Which note, which spans,
which pass proposed which edge, and the reasoning, stay in controlled storage
outside this repository with the resolution.

**Open question for the owner** · The dispute exposed a gap in the guide rather
than an annotator slip, now carried as
[an open question](annotation.md#open-questions-for-the-owner) about which class
of modifier a span keeps.

**Gaps** · Both passes came from the same model family, not human reviewers, so
nothing here bounds human agreement. Neither do they bound how the policy
generalizes: every note in this batch is close to an example the guide works
through, so these counts are reachable by following those examples. The
independence claim rests on the session setup recorded here, not on a custodian
attestation of the kind [a freeze](snapshots.md) consumes. A comparison against
the 1.0.0 fixture was also run and kept outside this repository.

### 2027-01-01 · Symptom boundaries and specific supplements

The [guide](annotation.md) now excludes severity alone and keeps words that
identify the symptom. Severity stays unknown until the user sets it. A
specific supplement type in use qualifies as medication without a brand or
ingredient list. These decisions complete the uncommitted #46 revision of
policy 2.0.0 on `8dc399d`. The checks used invented notes on macOS arm64,
Python 3.14.11. The December measurements below used earlier inputs.

#### Independent calibration before adjudication

Each round used two fresh GPT-6.3 Astra sessions at medium effort. Each
session received only its own copy of the guide and the blank batch and
validated all 27 rows. We checked fields and order against the batch and
verified offsets and disjointness. The unchanged batch SHA-256 was
`b043e930f224b5a09349051ba026e0bf5c44394aa80ae3003f2291ad362c026f`.

`uv run --locked python -m sym_model.calibration PASS_A PASS_B` counted
agreement before adjudication. The table uses guide SHA-256 prefixes.

| Guide | Agreed | Kind | Occurrence | Boundary | Only first | Only second |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `2dd2cee6` | 45 | 0 | 0 | 0 | 1 | 0 |
| `9eb3a5d4` | 45 | 0 | 0 | 0 | 0 | 0 |
| `50dd00f1` | 45 | 0 | 0 | 0 | 0 | 0 |

| Round | Input | SHA-256 |
| --- | --- | --- |
| Original | Guide | `2dd2cee6d79d450d74914ca894c382d9cdc6bf48196ace74252977b2cc258eed` |
| Original | First pass | `069d87fa7e8ca93464f5caaf8513e2a203727a5b941d524c64f6a47a061d4c88` |
| Original | Second pass | `3d905f78682098c0ea9e5a691644a5b52e01e9b5826d5d24fe80db1355b19ebe` |
| API update | Guide | `9eb3a5d454570fea25b498a0c1079cd07b47def36cd7e12b7ae0bb3fb53f704f` |
| Trim | Guide | `50dd00f1aefcbf51e2c323c7be1f06843cccf7e942cbbab392bb2880386fbb04` |
| API update and trim | All four passes | `3d905f78682098c0ea9e5a691644a5b52e01e9b5826d5d24fe80db1355b19ebe` |

Adjudication resolved the first round under its existing guide. The API
update and the shorter guide on top of tree `c051e9c` kept the same rules.
Neither round required adjudication. The original passes remain separate
and unchanged. Each pass matched all 11 expected items across six examples
covering symptom boundaries, specific supplements and generic exclusions.

Sessions of one model can share errors. Examples close to the guide cannot
establish human agreement, generalization or independence for a freeze.

#### Calibration after the API update

The second round accompanied a comparison with `bf26f4d`. Both
projections matched the earlier implementation on the 27 invented
notes in `policy.jsonl` and `events.jsonl`. On the decisions fixture,
metrics, stage counts and queue entries matched at all three review stages
and in six raw runs (full pipeline and five cutoffs). A separate check found
that changing the predicted kind or unresolved reason at fixed offsets
previously reused a verdict. Both changes now invalidate the ruling.

#### Drafts and projections

Run the same scorer and CPU commands as in the December entry on the current
fixtures. The [draft example](../README.md#which-suggestions-count-as-false-events)
now finds 10/10 items. Eight of 13 notes have a wrong suggestion, or 8/12
among notes with suggestions. The ten wrong items still include four
confirmed false events, three uncertain items and three awaiting review.
Reviewing the partial match and both generic references as in December
gives five confirmed events and two ordinary mistakes.

Changing only the headache prediction from [13,21) to [8,21) includes
`mild`. Hits fall to 9/10, wrong items rise to 11 and wrong notes to 9.
The additional overlap requires review. Confirmed false events stay at
four before review.

Both projections keep `headache` [13,21) and `multivitamin` [8,20) on
their respective notes. Drafting the latter earns one medication hit.
Drafting generic `supplement` [27,37) adds one unresolved unlabeled error.
The [representation check](adapters.md#measured-at-the-pinned-revisions)
covers 44 mentions. No candidate lost a boundary, exceeded the grid width
or refused a note. All five native and exported CPU runs with generated
weights agreed on claims and drafts. Maximum score difference was below
`8.7e-7`. This checks implementation agreement only.

### 2026-12-31 · Policy 2.0.0 on invented notes (historical draft)

[Issue 46](https://github.com/Rhovian/sym-model/issues/46) applies the
December 29 decisions on felt symptoms, uncertain consumption, named meals
and generic references. The question is whether both training projections
retain definite items and whether the scorer distinguishes an unsupported
suggestion from a confirmed false event.

**Scope.** These measurements use invented fixtures on macOS arm64 with
Python 3.14.11, from `8dc399d` plus the uncommitted #46 changes. No training,
development corpus or held-out evaluation was involved. See
[migration](annotation.md#compatibility-and-migration) before comparing
earlier labels or scores.

#### Calibration

Each round used two fresh Claude Opus 5 sessions at medium effort. Each
session received its own copy of the guide and the same blank batch of
25 notes, without access to the other session's answers. The labeled
passes and individual comparisons stay outside the repository.

The first 25 rows of the [batch](../examples/calibration/batch.jsonl) had SHA-256
`7401312b885ba7dd07dbb858fd0d07b736be6f225d08f0c380eee16d464d9112`.
We compared each pair before adjudication. The columns count matches on
range, kind, subject and assertion, followed by the separate disagreement
counts defined in [the guide](annotation.md#calibration-and-agreement).

| Guide SHA-256 prefix | Agreed | Kind | Occurrence | Boundary | Only first | Only second |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `9d649c13` | 39 | 0 | 0 | 0 | 0 | 0 |
| `e5f1ee18` | 38 | 0 | 0 | 0 | 0 | 0 |
| `78381671` | 39 | 0 | 0 | 0 | 0 | 0 |

The last pair used guide SHA-256
`78381671332eec946afc72a3c20ff7990ebbdf1df664410cc275c068df66c03a`.
We checked the input digests and matched every non-label field and the
row order to the blank batch. The command takes private paths.

```sh
uv run --locked python -m sym_model.calibration PASS_A PASS_B
```

Both passes in each round produced identical bytes, leaving no disagreements
to adjudicate within that pair. The totals varied across rounds. Both the
guide and the sessions changed, so these comparisons cannot isolate a cause.
The result measures repeatability within one model on examples close to
the guide. The sessions can share mistakes. Human agreement, independent
custodian verification and the reviews needed for a split freeze remain
unmeasured. Resolve the [open labeling questions](annotation.md#open-questions-for-the-owner)
and repeat calibration after any rule change before producing a corpus.

#### Final drafts and private review

```sh
uv run --locked python -m sym_model evaluate \
  examples/decisions.jsonl examples/decisions-predictions.jsonl \
  --candidate fixture --threshold 0.70
```

The handwritten predictions found all 8 eligible items. Of 12 notes, 11
received a draft and 8 had a wrong draft. The two rates are 8/12 overall
and 8/11 among notes with drafts. Three suggestions concerned uncertain
consumption. They count as wrong items without proving a false event.

The [adjudication test](../tests/test_evaluation.py) then supplies private
verdicts through `evaluate(resolutions=...)` on the same inputs. At every step
the scorer keeps ten wrong items, ten queue entries, the same gold spans
and both rate denominators. Each verdict changes the reason on one draft.

| Review stage | Confirmed false events | Reviewed ordinary mistakes | Unresolved | Gate |
| --- | ---: | ---: | ---: | --- |
| Before review | 4 | 0 | 3 | `blocked` |
| After the partial match | 5 | 0 | 2 | `blocked` |
| After the remaining verdicts | 5 | 2 | 0 | `pending_ruling` |

The [selection criteria](https://github.com/Rhovian/sym-model/issues/17)
allow zero confirmed false events. This exercise tests accounting only.
These predictions give no estimate of a trained candidate's accuracy.

#### Projection and CPU checks

```sh
uv run --locked --extra ml python -m sym_model.cpu --representation
uv run --locked --extra ml python -m sym_model.cpu
```

We withdraw the December representation counts. We could not tie the run
to a fixture revision or digest, and the base commit alone cannot reproduce
the uncommitted labels. Use the [January measurements](adapters.md#measured-at-the-pinned-revisions)
for the current fixtures.

All five pinned candidates produced identical claims and drafts on the
native and exported CPU paths with generated weights. The largest absolute
score difference was below `8.7e-7`. These checks establish agreement on
these cases only. They give no phone measurements.

### 2026-12-24 · Note identity, kinded relations and attested independence

**Status and scope** · Invented fixtures for
[issue 36](https://github.com/Rhovian/sym-model/issues/36) with
[issue 1](https://github.com/Rhovian/sym-model/issues/1) and
[issue 2](https://github.com/Rhovian/sym-model/issues/2). No corpus, held-out
file or dataset production was involved, so nothing here measures leakage,
agreement or coverage in real data. Every rule below is a working assumption
awaiting owner confirmation.

**Provenance** · Branch `36-dataset-audit-freeze`, based on `591fc38`; the work
is uncommitted, so that revision alone does not reproduce these commands and
both tools report a null source revision until the branch is committed clean.
Run `python -m sym_model.audit`, `python -m sym_model.review` and
`python -m sym_model.freeze` over `examples/audit/` and `examples/splits/`,
Python 3.14.11 offline. The commands and the full tables are in
[the duplicate audit](duplicates.md) and [the snapshots](snapshots.md).

**Decisions** · A note id is the identity; the row location, the split role and
the file revision are not. An id found in two audited splits is an `ambiguous`
finding that fails the audit and joins no relation, because the tool cannot tell
one note crossing a boundary from two notes issued one identity. A declaration
names a relation kind, so a `template` and an `author` sharing a local name are
two clusters; `author` and `template` are required of every note, by key or by a
state that says whether the value is `unknown` or the relation `inapplicable`.
The primary sampling cluster for
[issue 23](https://github.com/Rhovian/sym-model/issues/23) is the first known key
in the order `author`, `template`, `lineage`, `pair`, and a note with nothing
known stands alone; every relation is still checked for crossings. A freeze
blocks unless coverage is `complete`, so zero findings and complete evidence stay
distinct verdicts.

A note with no words after normalization has an **unavailable** overlap rather
than a measured zero, after two different punctuation-only notes compared equal
as an exact duplicate of nothing.

Independence is **attested, not computed**: two reviewers who agree submit
byte-identical files, so the custodian's record names two annotation acts, binds
to the issued queue and these two pass digests, and the tool refuses one act
named twice. Act and custodian references are opaque, and only their number
reaches a manifest.

**Not decided** · The required relations, the states, the cluster precedence,
whether relations should merge into connected components, who may hold the
custodian role, and the audit parameters carried over from 2026-12-22.

**Migration** · Grouping rows, the attestation and the manifest are all at a new
version; version 1 records are refused rather than upgraded. See
[the migration](duplicates.md#migrating-a-version-1-grouping-file). The committed
fixtures and `examples/splits/attestation.json` were regenerated, so the
published counts are reproducible rather than asserted.

### 2026-12-22 · Containment over the smaller note, with lineage required for a freeze

**Status and scope** · Invented fixtures for
[issue 1](https://github.com/Rhovian/sym-model/issues/1). No corpus, held-out
file or dataset production was involved, so nothing here measures leakage in
real data.

**Provenance** · Branch `1-audit-duplicates`, based on `2ead3d7`; the audit is
uncommitted, so `2ead3d7` alone does not reproduce these commands and the audit
reports a null source revision until the branch is committed clean. Run
`python -m sym_model.audit` against the files under `examples/audit/`, Python
3.14.11 offline. Commands and the full rule table are in
[the duplicate audit](duplicates.md).

**Decision** · Five-word shingles, as the issue requires. The denominator is the
smaller of the two notes' distinct shingle counts rather than the Jaccard union,
because leakage means a held-out note reappearing inside a training note and
containment stays 1.0 however much extra wording surrounds it. The inclusive
0.50 boundary is covered below, at and above. Notes under five words carry no
shingle and leak only on exact normalized text. Repetitive notes keep their
collapsed distinct set, so the rule is not uniformly conservative: on two notes
sharing a long repeated run with differing tails, measured distinct containment
is 0.500 where occurrence-weighted containment is 0.833. Repetitive notes are
compared and counted rather than excluded, and whether to weight occurrences
stays an owner choice. The audit is a standalone entry point, leaving the shared scorer CLI
to [#23](https://github.com/Rhovian/sym-model/issues/23).

**Gaps** · Overlap cannot see paraphrase. An attestation therefore requires a
declared grouping file for minimal pairs, template families and generator
lineage from [#18](https://github.com/Rhovian/sym-model/issues/18). That file
carries one row per membership rather than per note, so every relation on a note
is retained and each crossing relation is reported separately; precomputed
connected components were rejected as the default because merging a template
family with an author lineage hides which boundary was breached. The audit
reports `ungrouped_notes` so [#2](https://github.com/Rhovian/sym-model/issues/2)
can block an incompletely evidenced freeze. The normalization, denominator and
degenerate-note rules are working assumptions awaiting owner confirmation; the
comparison is quadratic in notes per split pair, which fixtures do not test at
corpus scale.

### 2026-12-21 · Screened three compact challengers, admitted one

**Status and scope** · Configuration audit and offline measurement for
[issue 21](https://github.com/Rhovian/sym-model/issues/21). No weights were
loaded for any candidate, so nothing here is a dev measurement or a release
result. Full evidence, measured values and the admission table:
[screening report](screening.md).

**Provenance** · Source revision `b4c01b9`; macOS Darwin 25.6.0 `arm64`, CPU
only, 4 torch threads; Python 3.14.11, torch 2.16.0, transformers 5.27.1,
gliner2 2.2.0. Commands are listed in the report's Reproducing section; the
coverage figures regenerate with
`uv run --locked --extra ml python -m unittest discover -s tests`.

**Decision** · Recorded before any candidate had a dev score. Ettin-68M admitted
as a scaling probe; EdgeCoder-31M excluded from the long-note role; GLiNER2.5
small admitted for export investigation only. All five original candidates
retained — no replacement, no lock edit, no roster approval. One lock
discrepancy referred to the owner: Ettin's window records the tokenizer's 8,192
while the checkpoint configures 7,999.

**Gaps** · No extraction quality, recall or pretrained-parity evidence exists for
any candidate. Span-grid coverage is fixture-scale, not a corpus estimate. The
Ettin-68M tokenizer digest is unconfirmed, and GLiNER2.5 cannot be built offline
or exported on the project's dynamo path. Follow-ups belong to issues 5 and 6.

### 2026-12-21 · Window budgets follow the checkpoint, not the lock

`python -m sym_model tokenizers` loaded all five pinned tokenizers offline as
fast tokenizers and recovered all 12 fixture mentions at both the real and a
small budget, for every revision.

Ettin 150M configures 7,999 positions where [the lock](../models.lock.toml)
records 8,192, so the window is clamped to the smaller of the two.
[#21](https://github.com/Rhovian/sym-model/issues/21) reconciled the pair: the
lock recorded `model_max_length` from the tokenizer, which Ettin ships
byte-identical from ModernBERT-base, while the model declares 7,999, as does
Ettin 68M. An upstream family choice, not a typo. The lock is unchanged;
recording 7,999 is the owner's call. The four others agree with the lock.

GLiNER2's 512 is inherited rather than declared: the extractor `config.json`
has no position field and the value comes from the bundled encoder config,
which #21 traced to the deberta-v3-base and mdeberta-v3-base backbones. Neither
backbone is pinned. Reading only the extractor config left both candidates
unverified until the encoder config was cached. The schema deduction is a
separate cost and the only one we control: 10 tokens of serialized prompt,
which the GLiNER2 rows pay and the taggers do not. That prompt is a placeholder,
not GLiNER2's real serialized schema, so both GLiNER2 note budgets are
provisional and will move when the real schema and label descriptions are
fixed. Choosing them, and whether the lock records 7,999, both stay open.

#21 also established that neither position number is enforced upstream — a
`sans_pos` ModernBERT has no absolute position table and both GLiNER2
tokenizers carry the `1e30` `model_max_length` sentinel — so over-length input
degrades silently. That makes this clamp the only guard, which is the argument
for reading the checkpoint instead of trusting the lock.

Sizing a cut piece by its in-context tokenization understated it, because a
piece beginning mid-word gains a `add_dummy_prefix` marker when encoded alone.
At a 6-token budget that produced a 7-token window on `gliner2-base-v1` and
`deberta-v3-base`, which would surface only as truncation at inference.
Boundaries are now chosen against each piece's own encoding and
`windows_over_budget` is asserted to be zero for every revision. DeBERTa v3's
pinned revision ships no `tokenizer.json`, so its fast tokenizer is converted
from `spm.model` at load time; the conversion matches the pinned SentencePiece
model on token counts everywhere but differs on piece identity for long runs of
a single repeated character. Budgets are therefore safe and identifiers are
not, so a release must pin the converted file. The alternative, treating the
conversion as equivalent, was rejected because the divergence is measurable.
`protobuf` and `sentencepiece` became direct `ml` dependencies rather than
transitive ones through `gliner2[train]`, since the tagger family needs the
converter too. Details and the per-candidate budgets are in
[the window contract](tokenization.md).

### 2026-12-24 · The DeBERTa conversion is reproducible, and still not approved

Placed beside the window budget entry above because it continues the same
measurement for [issue 3](https://github.com/Rhovian/sym-model/issues/3), not
the annotation work around it.

**Status and scope** · Tokenizer and configuration assets only, from the cache
`prepare` filled. No weights were downloaded, no candidate was trained and no
revision, window limit, roster entry or dependency changed. Nothing here is a
dev measurement and nothing here is an approval.

**Decision** · `deberta-v3-base` ships no `tokenizer.json`, so the file a
release would ship is derived on load. It is now derived offline from the
pinned `spm.model` into a directory that lives only for that call, with source
`c679fbf9…586fd` and derived `d3695f94…ca580`; the derived digest is pinned as
`tokenizer_json_sha256` beside that revision in [the lock](../models.lock.toml)
and reproduces byte for byte. Reloading that exact file matches the evaluation
path on token ids and raw code point offsets in all seven cases, in both modes,
with special tokens and without, and reports the same two specials to add.
Wrapping that reload so one span moves only where the special tokens are
present, every id untouched, drops the bounded agreement to 0 of 1 on a single
input and leaves the unbounded at 1 of 1; moving one id only where they are
absent does the reverse. Both halves of each pair are therefore compared, in
both modes, against the exact bytes that were digested. That is a one-input
control, not a seven-case result.
Nothing is published: a persistent bundle for consumers is
[issue 27](https://github.com/Rhovian/sym-model/issues/27), and publishing one
here let a failed verification overwrite bytes that had passed. Recording the
digest was chosen over committing the artifact, which would put an 8.7 MB
generated file in a public repository, and over leaving the conversion
unidentified, which is what made the mismatch unactionable. The revision is
untouched: a digest records which conversion was verified and is not approval
to ship it.

Which assets a revision ships is now declared as `tokenizer_assets` in the lock
rather than inferred from the cache. Offline the two cannot be told apart, and
inferring it meant a snapshot that merely lacked a cached `spm.model` skipped
the comparison it was meant to fail and the reference came back clean. The
alternative, treating absence as "ships none", was rejected for exactly that
reason.

**Evidence** · Parity compares token ids and code point offsets positionwise
through `encode(text, return_type="offset_mapping")`, whose offsets are code
point indices for a string input, verified against the pinned models. That
corrects the earlier figures: raw offsets agree on 4 of 7 cases, not 6, and the
repeated-character tie is **not** the only divergence. Two further cases differ
— a dummy prefix given the span of the token after it, and one of two leading
spaces attributed differently — and both were hidden by dropping empty positions
before comparing. Only the tie changes which token carries which id. Token ids
agree on 7 of 7 cases for `gliner2-multi-v1` and 6 of 7 for the other two, and
three of five revisions are blocked. A tightened second projection was tried and
removed: it could not separate a moved space from a marker covering a character,
so the gate reports one offset fault and this page records the cases. The gate
also refuses on absent evidence, on any over-budget window, and on a cache that
disagrees with the lock about packaging. Commands and per-candidate numbers are
in [the window contract](tokenization.md#release-gate).

**Gaps** · Whether a bundled `spm.model` is vestigial once a `tokenizer.json`
loads, whether marker and whitespace attribution should gate as hard as a
different segmentation, and whether a derived file may become the release
tokenizer are all open and belong to the owner. The tie case is synthetic. An
unreachable endpoint shows the check completes from the cache; it does not show
that nothing was attempted.

### 2026-12-24 · Both adapters run from original text to a CPU graph

**Status and scope** · Offline adapter evidence for
[issue 22](https://github.com/Rhovian/sym-model/issues/22). Every model was
built from a cached configuration at the revision [the lock](../models.lock.toml)
pins, with **weights generated under the project seed**. That fixes the
architecture, the tensor shapes, the operators, the score computation and the
decoding; it fixes nothing about extraction quality, recall or pretrained
parity. No candidate was scored, ranked, admitted or displaced, the roster and
the lock are unchanged, no checkpoint was downloaded and every note is invented.
The full contract is [the adapter page](adapters.md).

**Provenance** · Branch `22-offline-cpu-adapters` on base revision `aed2542`,
measured from the working tree of this change rather than from a commit, on
macOS Darwin 25.6.0 `arm64` with
Python 3.14.11, torch 2.16.0, transformers 5.27.1, gliner2 2.2.0 and ONNX
Runtime 1.28.0, CPU only, opset 18, `dynamo=True`. One fresh process per
candidate and per mode, so a peak is attributable rather than inherited. Every
command ran with `HF_ENDPOINT=http://127.0.0.1:1`. Commands and the aggregate
JSON are in the worker report; the per-candidate reports live in the ignored
`runs/` directory.

**Measured** · Five candidates, seven invented notes, two budgets each: the
revision's own measured budget and a small one, so one sweep covers a single
window, overlapping windows and the oversize-sentence cut. On every case the
exported CPU graph decoded the same claims as the native model, with no label
and no kind dropped on either family.

| Candidate | Family | Budget | Windows | Claims identical | Max score apart | Max tensor apart |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| fastino/gliner2-multi-v1 | span | 423 | 41 | yes | 3.6e-07 | 6.4e-06 |
| fastino/gliner2-base-v1 | span | 441 | 32 | yes | 3.0e-07 | 7.5e-06 |
| answerdotai/ModernBERT-base | tagger | 8,190 | 29 | yes | 5.7e-07 | 3.1e-06 |
| jhu-clsp/ettin-encoder-150m | tagger | 7,997 | 29 | yes | 8.6e-07 | 3.3e-06 |
| microsoft/deberta-v3-base | tagger | 510 | 31 | yes | 5.4e-07 | 3.3e-06 |

The real GLiNER2 schema costs 71 tokens on `gliner2-base-v1` and 89 on
`gliner2-multi-v1` against the contract's ten-token placeholder, and the
tokenizer adds no special tokens at all on that path, so the note budgets are
441 and 423 rather than 500. A supplied set of descriptions about a third longer
moved them to 418 and 393. The span grid cannot name an eleven-grid-word dish
name at either pinned `max_width` of 8; widening to 12 reaches it. The gold
mention is reported and left intact, and the policy is unapproved.

On `gliner2-multi-v1` the auxiliary count head predicted zero in 23 of 41
windows, and in all 42 with the longer descriptions, which in the library's own
path returns nothing for every label in those windows. Pinning the structural
count to one is what closes that, and the head's prediction is reported beside
every run rather than obeyed.

No hit anywhere cleared the 0.70 draft threshold, so every candidate drafted
nothing. On generated weights that is expected and is a signal in neither
direction. The exporter, not inference, dominates memory: it adds three to five
gigabytes above the model, while the whole case sweep adds 77 to 268 MB in a
native-only process. One comparison at a whole 8,192-position window reached
about 10.5 GB and agreed to 4.1e-06, which is why the default numeric
comparison stops at 2,048 tokens.

**Representation** · Asked separately from parity, because two runtimes
agreeing says nothing about whether a range was nameable. Over the 14 accepted
mentions of `examples/policy.jsonl` and the 8 claims of `examples/events.jsonl`,
against each candidate's own tokenizer boundaries or splitter words and grid
width, **no accepted annotation was lost to a boundary or to the grid**. All
loss is the policy loss the projections already report: the span family drops
5 of 14 and 5 of 8, and the taggers refuse two `events.jsonl` notes whole for an
unavailable occurrence, costing 3 mentions. Every eligible tagger range decoded
back to itself — 14 of 14 and 5 of 5 on all three taggers, 7 of them spanning
more than one token on ModernBERT and Ettin and 4 on DeBERTa — including a
repeated phrase returning both ranges with opposite flags. No weights were
loaded for this check. Zero boundary loss is a result about 22 invented
mentions, not a guarantee: no hyphen-joined inner mention and nothing wider than
eight grid words is among them, and screening already recorded both as lost.

**Decision** · Both adapters are implemented and both agree with their exported
CPU graph on every invented case. The decoding rules the contract named are
settled and tested: the frozen 17-label order, a boundary token closing a
mention, subwords inside one mention, a malformed continuation label opening one
and being counted, the lowest token confidence as the score, an absence never
becoming a draft, positive-only span targets, and the structural count pinned to
one for evaluation and export. The reader's second span rule is now a shared
predicate both adapters apply, so a decoded span that splits a word is reported
as refused instead of being dropped silently downstream.

**What this changes for #3 and #27** · The GLiNER2 schema placeholder in
[the window contract](tokenization.md#token-budget) was wrong in both
directions. GLiNER2 assembles its own model input, so the tokenizer adds no
special tokens on that path at all, and the real serialized schema with
versioned label descriptions costs far more than the ten-token placeholder. The
two GLiNER2 note budgets in that table, and `windows_over_budget` measured
against them, are therefore optimistic. Nothing was changed there: the release
rules and the roster are not this issue's to move.

**Review and currency** · An independent review of this change asked for ten
code fixes, applied here: the supplied-description path is now a usage error
rather than a traceback that would have printed a private path; the conversion
fixture's divergence check asserts the divergence it claims instead of a count
of distinct values; the opt-in check now asserts on every field of the
dynamic-shape probe, including `masked_apart`; a shape mismatch reports every
key; two probes that truncate to one length stay two probes; and a comparison
that shared no claim reports `null` rather than a zero that reads as agreement.
One reviewed finding does not apply: this project pins Python 3.14.11, where
[PEP 758](https://peps.python.org/pep-0758/) accepts an unparenthesized
`except A, B:`, so the file the review called unparseable imports. The figures
above were re-derived after the fixes on `microsoft/deberta-v3-base` and are
unchanged to the last digit; only the probe key names moved.

**Gaps** · No pretrained weights were loaded, so nothing here is quality
evidence. Agreement with the application team on byte, code point and UTF-16
conversion is still outstanding and nothing here records one. Whether to widen
the span grid, change the splitter or accept the width ceiling is unapproved,
and so is the wording a release would ship for the label descriptions. A
mention longer than the cut overlap can still straddle two pieces of an
oversize sentence; the adapter counts the windows, not the mentions.

### 2026-12-22 · Predeclared the matrix and made runs traceable

**Status and scope** · Fixture work for
[issue 23](https://github.com/Rhovian/sym-model/issues/23). No candidate was
trained and no weights were loaded, so nothing here is a dev measurement. The
matrix is a proposal: [the experiment protocol](experiments.md).

**Decision** · The comparison was written before any score exists. Primary seed
1729 with 2029 and 3511 held for finalists; nested subsets at 800, 2,000 and
5,000 with a declared ×2.5 rule for anything larger; data, dev criteria, tuning
budget and post-processing held constant; the positive-only against
absent-event supervision question answered within one tagger at matched error
budgets, because `span_targets` drops absent mentions and a cross-family
comparison would confound the two. Intervals come from a cluster bootstrap over
writers or template families, and zero observed errors report a rule-of-three
upper bound over clusters rather than zero.

**Provenance** · Base revision `2ead3d7`; macOS Darwin 25.6.0 `arm64`, Python
3.14.11, no ML extra. Reports are `schema_version` 3 and carry a `lineage` block
and a `fingerprint` over everything but the timestamp, so the new
`python -m sym_model lineage` command names the fields two records disagree on.
Two runs of one fixture reproduced identically, and editing a note category
reported `sha256.notes` with the three `ramble` metrics. A hand-edited record
fails the recomputed fingerprint, and two stray JSON objects are rejected rather
than called reproduced. Regenerate with the commands in
[Contributing](../CONTRIBUTING.md#local-checks) and
[the protocol](protocol.md#run-lineage).

**Publishing only safe summaries** · A first version copied the sidecar into the
aggregate record, which put invented note text, a writer identifier, a private
path and a credential straight into a public report. A later one still copied
`export.runtime` and `quantization.method` verbatim, so a credential or a
multiline value supplied as a build label reached stdout and the saved report;
both are now bounded single-line tokens, published as digests. The record now publishes
declared paths only, with free text and unlisted keys linked by digest, the
whole sidecar digested under `run.sha256`, and per-epoch losses reduced to a
count. Comparison reports declared field names only. An unexpected key is named
by its parent and never descended into, in one record or in both, and a record
whose fingerprint is free text rather than a digest is rejected outright, since
that field is printed back.

**Recording a finalist replicate** · Binding the seed to the lock's 1729
contradicted the two replicate seeds the matrix fixes, so a finalist run could
not be recorded at all. The seed is now checked against the declared set
`(1729, 2029, 3511)`, held in code rather than the lock: the replicates belong
to one sweep, not to the project's determinism. An undeclared seed is still a
gap, so a quietly reseeded result cannot enter a comparison. Model and tokenizer
revisions are now bound together as well, to the candidate's pinned revision or,
for a fixture run, to each other.

**Scorer provenance is not training provenance** · The record described only the
process that scored the predictions, so a checkpoint trained at another commit,
lock or ML version passed a decision run with no training declaration at all,
and `filters.post_processing` named only the scorer's own two filters while the
context and kind filters that actually produced the predictions went unnamed. A
decision run now declares `training.revision`, `training.uv_lock`,
`training.environment`, `filters.context` and `filters.kinds`. The scorer
verifies none of them; requiring the declaration is the whole of what it can do.

**Rule digests now cover the rule sources** · Digesting only the constants left a
changed word-boundary predicate, a changed classification predicate, or
annotation policy text edited without a version bump completely undetected, so a
sidecar from the old rules passed at the new revision. `rule_set` now digests
`records.py` and `evaluation.py`, `label_schema` digests `projections.py` and
the annotation policy. Any edit to those four files invalidates a recorded
sidecar, which is the conservative direction and keeps a change to the shared
reader or label format from passing silently through #1, #2 or #3.

**Refusing before any effect** · A refused decision run had already scored and
written the private review queue, so a corrected retry failed to create it at
the same path, contradicting the documented order. The check now runs after the
inputs are read and before anything is scored or written. Separately, `NaN`,
`Infinity`, `1e400` and oversized integer literals are all accepted by JSON
decoding and none can be digested; they now take the project's ordinary
diagnostic path instead of raising out of the fingerprint.

**Refusing incomplete evidence** · A first version accepted any truthy value, so
`"recorded"` satisfied every required field and an output hash naming different
predictions passed. Each field now has a declared shape, and the fields the
scorer can check are bound to the run actually scored: the notes and prediction
digests, the dev split, the seed, the threshold, the post-processing order, both
rule digests and a pinned candidate's revision. A decision run is refused while
anything is missing or contradicted, including a source revision made null by a
dirty checkout, while exploratory scoring records the gaps and keeps working.

**Clean-commit reproduction** · 2026-12-23, source revision
`d04098774ee802c6bf2e2aba6c2644646bbc69c5` on a clean checkout, macOS Darwin
25.6.0 `arm64`, Python 3.14.11, no ML extra. The exact pair, with the saved
files named, run from the checkout root into a directory outside it:

```sh
for name in one two; do
  uv run --locked python -m sym_model evaluate \
    examples/notes.jsonl examples/predictions.jsonl \
    --candidate fixture --threshold 0.70 \
    --mode decision --stage quantized --lineage examples/lineage.json \
    > "$TMP/$name.json"
done
uv run --locked python -m sym_model lineage "$TMP/one.json" "$TMP/two.json"
```

Both runs exited 0 with `lineage.missing` and `lineage.conflicts` empty. The
comparison reported `reproduced: true`, `verified: [true, true]`, `changed: []`
at fingerprint
`478c32c60557a6dd6d3b981c524a32c3f54d7595279b00e5706bddcce64eda13`, recomputed
independently over each saved record, while the two timestamps differed.
Aggregates: 3 notes, 0 wrong notes, 3 exact notes, 2 of 2 items found, recall
1.0, `ramble_recall` null, all four wrong-item reasons 0, 1 suppressed by
occurrence, 2 unfiltered wrong items, review queue 0, unresolved 0,
`gate: undecided`. The finalist replicate seeds recorded in the same mode at
fingerprints `f841256d…` (2029) and `0b3abcf0…` (3511), each differing from the
primary only in `lineage.run.configuration.seed` and `lineage.run.sha256`; an
undeclared seed was refused naming only that field. An earlier reproduction at
`deb35d37…` used the pre-review schema and is superseded.

This is dated historical evidence: fingerprints move with the source revision,
so a reproduction at any later commit reports its own. The clean-checkout test
`test_the_fixture_decision_run_reproduces_from_a_clean_commit` re-runs the same
pair wherever the checkout is clean and skips where it is not.

**Gaps** · The sidecar is still a declaration for everything the scorer cannot
recompute: the checkpoint, tokenizer, manifest, configuration, export and
quantization digests are recorded as given, `export.runtime` and
`quantization.method` are unverifiable labels, and nothing proves a checkpoint
was trained on the data its manifest names. Cluster resampling needs writer or
template metadata that no manifest carries yet.
Intervals, paired tests and the matched-budget threshold search are declared
here and implemented by issues 4 and 5. The tuning budget of twelve
configurations is unmeasured, and targets, the roster and the false-event
ruling remain owner decisions.

### 2026-12-22 · The writer's claim is separate from the model's labels

A plan and a retraction both produce a negative label. Two reviewers who
differ only on that distinction previously appeared to agree. Policy 1.1.0
keeps subject and assertion on each mention. The same example now produces
one conflict and distinct review digests. The tagger and span vocabularies
stay unchanged. See [projection limits](annotation.md#what-a-projection-cannot-express)
and [migration](annotation.md#compatibility-and-migration).

The [four invented examples](../examples/events.jsonl) cover a correction,
repeated words, uncertainty and another person's item. A writer's hedge
blocks the scoring gate whether or not a draft appears. A draft on an
explicitly labeled item belonging to someone else counts as a wrong subject.
[Open questions](annotation.md#open-questions-for-the-owner) include how
uncertainty should affect recall, dataset freezing and draft eligibility.

**Fixture evidence** · At `75aae4e`, Python 3.14.11 on macOS arm64, 45
focused tests passed without skips. The three legacy thresholds retained
their earlier results. To reproduce the decision-mode check from a clean
checkout, run

```sh
uv run --locked python -m sym_model evaluate examples/notes.jsonl examples/predictions.jsonl --candidate fixture --threshold 0.70 --mode decision --stage quantized --lineage examples/lineage.json
```

The schema 4 record reported 2 of 2 expected items, 0 wrong notes out of 3,
zero for all three new counts, no missing or conflicting evidence, and an
undecided gate. Six altered or incomplete sidecars were rejected before a
review file was written. The fixture uses handwritten predictions and
invented build metadata. These checks establish reporting behavior only.
The label digest changes with edits to the guide, so use the example
sidecar from the same revision.

### 2026-12-22 · Review coverage and the split freeze gate

**Status and scope** · Fixture-scale tooling for
[issue 2](https://github.com/Rhovian/sym-model/issues/2) on 16 invented notes.
No dataset production, no training, no held-out access. Nothing here is a dev
measurement. The policy and manifest are in [snapshots](snapshots.md).

**Provenance** · Source revision `2ead3d7`, worktree dirty so the manifest
records a null revision; macOS Darwin 25.6.0, Python 3.14.11. Commands:
`python -m sym_model.review SPLIT NOTES [--template PATH] [--first PATH --second PATH]`
and `python -m sym_model.freeze --split NAME=PATH --review NAME=PATH --attestation PATH`.

**Decision** · A queue is a seeded tenth of training and every dev and test
note, re-labeled twice from the guide alone, with agreement counted before
adjudication. A queue row omits `spans` entirely, so a template is not a valid
notes file and completion is structural: a queued note absent from a pass is
unreviewed, a note present with an empty `spans` array is a completed
annotation that found nothing. The first design made completion a byte
comparison against the issued template; it was rejected because a reserialized
template loses byte equality without anyone reviewing, and an honest all-empty
pass blocks. A freeze blocks while any pass is incomplete, any disagreement
stands unresolved, the reviewed queue is not this split's queue, the frozen
labels are not the labels review settled, or the issue 1 attestation is absent,
stale, leaking, parameterized differently or missing grouping evidence.
Blockers are recomputed from counts so a review report cannot clear itself. The
alternative, trusting a reported status, was rejected: it makes the gate a
formality.

**Binding to labels, not only to the queue** · Because the queue omits labels, a
relabeled split produces a byte-identical queue, so two annotators can agree
while the frozen file carries a different mention. The review report therefore
records a canonical digest of the mentions both passes marked identically over
the queued notes, and the freeze recomputes it from the frozen split. Measured:
changing one `kind` in `test.jsonl` left the queue bytes identical; with issue 1
re-attesting the changed bytes and the review re-run against that same file, so
that every binding matched and the reviewers were unanimous, the freeze still
blocked on `labels_not_reviewed` alone. A review also records the digest of the
split bytes it read, so any byte edit blocks as `review_not_bound_to_these_files`
— including whitespace or an unsampled training note, which the queue digest
alone accepted. Ids reach the outcome digest and never the manifest.

**Resolved disagreements** · A counted disagreement blocks until a resolution,
bound by digest to the review report it resolves, settles exactly what was
counted and declares an outcome digest matching the frozen labels. A resolution
is verified against the two passes the review compared, so the trail separates
what was independently agreed from what was adjudicated: a resolution for a
review with nothing to settle is refused, and so is an adjudicated pass that
changes a label both reviewers marked the same way. A settled total and a final
digest alone would have permitted either, which is how an adjudication could
have replaced unanimous labels wholesale. `reopened` is published and pinned at
zero so a ruling permitting that would be a recorded decision. The manifest
retains the pre-reconciliation counts and the review, queue, agreed and
unanimous digests beside the resolution. Who adjudicates and where the per-note
detail lives stay open; the `evidence` reference is restricted to an identifier
so a published trail cannot carry prose or note text.

**The mention is the protected unit** · Agreement was first recorded per note,
which left every mention on a disputed note open: an adjudication could settle
one kind and silently drop a mention both reviewers had marked identically, and
still report `reopened: 0`. Agreement is now recorded per mention, so the
protected set is exactly the mentions the two passes marked the same way and a
note may hold both a settled and a disputed one. That also removed the separate
unanimous digest and the disputed-note set: the agreed-mention digest is both.
Measured: settling a disputed wine kind while dropping the agreed rice mention
on the same note is refused; settling it alone is accepted with `resolved: 1`,
`reopened: 0`. No ruling permits reopening an agreed mention; where a difference
cannot be settled without disturbing one, a fresh independent review round is
required. Published strings are now constrained rather than trusted: report and
resolution digests must look like digests, counts refuse the booleans an `int`
pattern admits, the audit status must be an identifier, and audit parameters are
published only when they match the approved values — an unapproved value is
named by its blocker and shows as `null`.

**Two protections, both fail closed** · Protecting agreed mentions alone left a
second way in: on a note the passes agreed about completely, an adjudication
could add a mention neither reviewer had marked, keep every agreed mention and
still report `reopened: 0`. The common case is an agreed empty annotation, where
both reviewers decided a span is ignored text rather than a mention. An
adjudication may now only settle mentions a pass actually put forward, which
closes wholly agreed notes to additions while the per-mention rule keeps
disputed notes closed to removals. Neither is negotiable: a re-cut boundary or
an unrelated edit needs a fresh independent review round, and the published
`reopened` and `added` counts exist only so a future change of policy would be a
recorded decision.

**The queue digest binds the sample** · Dropping it as derived data was wrong.
It is derived from the seed and the sampling rule, which the report does not
pin, so a review issued under an earlier seed could pass as coverage of the
current sample whenever both samples carry no mentions and the agreed outcome is
empty either way — no forged pass digests or altered bytes required. The report
records the issued queue's digest again and the freeze compares it with the one
it reconstructs. The audit status is now restricted to the contract's own
`clean` or `leak` rather than any identifier, since a finite set needs no
general escape hatch.

**Absent evidence is not clean evidence** · The gate reads `leaks` and
`grouping` as exact field sets of whole non-negative counters with a real digest
of the group file, because an empty `leaks` object satisfies `any` and a
grouping object without a digest satisfies a presence check. A crossing relation
or no relation at all is refused rather than read as zero. A review report must
likewise declare its schema and annotation policy version, the split, both pass
digests and exactly the ten counters, and the freeze recomputes coverage instead
of believing it. `examples/splits/attestation.json` is now the output of issue
1's audit over the committed fixtures and `examples/splits/groups.jsonl`; the
earlier hand-written fixture claimed zero groups with every note declared, which
the distinct-relations semantics do not allow.

**Handoff check** · Issue 1's `python -m sym_model.audit` was run in its own
worktree on disposable invented splits with a grouping file declaring two
memberships per note. It exited 0 with `status: clean`, all four `leaks` zero,
`declared_notes: 7`, `groups: 10`, `crossing_groups: 0` and `ungrouped_notes: 0`.
Its `attestation_version` 1 output froze here with `gate: frozen`. The same
command over issue 1's own two-split example reported `declared_notes: 5` and
`groups: 7`, matching the sharpened semantics: distinct ids, distinct relations,
relations spanning more than one split. A first attempt reused one template
lineage across dev and test; the audit reported `crossing_groups: 1`,
`leaks.grouped: 1` and `status: leak`, and the freeze blocked on
`duplicate_audit_not_clean`. Two dev notes with no mentions reconciled as
completed empty annotations, `agreed: 0` with no blocker. On the final run one
reviewer read a `medication` as a `food`: the review reported
`kind_conflicts: 1` and the freeze blocked on `unresolved_disagreements` and
`labels_not_reviewed`; an adjudication of that note alone, recorded with
`resolved: 1`, `reopened: 0` and an opaque evidence reference, froze with
`gate: frozen` and an empty `blocked_by`, and the manifest still carried
`kind_conflicts: 1` in that split's trail. Adjudicating a unanimous review was
refused as `nothing to adjudicate`, and an adjudicated pass that relabeled an
undisputed note was refused as reopening an agreed label. A reviewer who
completed no row of a three-note queue produced `missing_rows: 3` and
`unreviewed_notes` rather than a reader error. Hand-stripping `leaks` to an
empty object, or `grouping` to its counters without a digest, was refused at
read time. Adding one byte to a
category value in one split — same notes, same labels — blocked on
`review_not_bound_to_these_files` and
`duplicate_audit_not_bound_to_these_files`. An attestation with `grouping`
removed by hand, and a real cross-split copy that the audit reported as
`status: leak` with `leaks.exact: 1`, both blocked. The audit refuses to write
an attestation without grouping evidence at all, so that blocker is a second
line of defence against a hand-edited document.

**The changed-label sequence** · When adjudication changes a label the split
itself changes, so every binding must be rebuilt over the final bytes: write the
final split, regenerate the review report over that file with the two original
passes, bind a resolution to the regenerated report, then re-attest. Measured
end to end against issue 1's audit, which reported `status: clean`,
`declared_notes: 16`, `groups: 19`, `crossing_groups: 0`, `ungrouped_notes: 0`
over the final bytes: the full sequence froze with an empty `blocked_by` and a
trail still carrying `kind_conflicts: 1`, while skipping the regeneration step
blocked on `review_not_bound_to_these_files`. A probe that mistakenly reviewed
all ten training notes instead of the queued one blocked on
`notes_outside_the_queue`, which is the coverage guarantee working.
Re-measured after the scope fixes on a split holding one disputed mention and one
note both passes agreed carries none: adding a mention to that agreed note was
refused as settling what no pass put forward; settling the disputed mention alone
gave `resolved: 1, reopened: 0, added: 0`; and the regenerate, rebind and
re-attest sequence froze with an empty `blocked_by` against a fresh
`status: clean` audit (`declared_notes: 15`, `groups: 18`, `crossing_groups: 0`,
`ungrouped_notes: 0`), while the stale report blocked on
`review_not_bound_to_these_files`. A first attempt at that probe reused
`The mug is clean.` from the training fixture and the audit reported
`leaks.exact: 1` — the cross-split check doing its job on the probe itself.

**Gaps** · The tenth, the audit parameters, and who adjudicates a disagreement
and where that trail is stored, are all open. The review binding covers the
queued notes only, which for training is the sampled tenth: labels on unsampled
training notes are frozen without independent review by construction. Counts
are from fixture-scale invented notes and say nothing about annotator agreement
on a real corpus.

### 2026-12-23 · One place settles a contradicted mention, by owner ruling

**Status and scope** · Fixture-scale scorer and window behavior for
[issue 31](https://github.com/Rhovian/sym-model/issues/31). Invented notes and
handwritten predictions only. No dataset production, no training, no
held-out access, and no model quality evidence.

**The question** · Two windows can disagree about one mention, and the two
paths into the scorer disagreed about what that means. `merge()` always
favored the positive claim, so a merged pass handed the scorer one claim.
Supplied predictions reached it unmerged, so the same mention landed in both
the drafted and the suppressed set. The same evidence therefore produced two
different reports.

**Reproduced** · One invented present drink scored 0.75 present and 0.99
absent, at threshold 0.70. Both paths counted the item found, and:

| Path | `suppressed_by_occurrence` | `suppressed_expected_mentions` | `review_queue` | `gate` |
| --- | ---: | ---: | ---: | --- |
| Supplied directly | 1 | 1 | 1 | `undecided` |
| Merged first | 0 | 0 | 0 | `undecided` |

On an explicitly absent drink with the same two scores, both paths counted one
`false_events`, and `suppressed_by_occurrence` was 1 directly against 0 merged.
Merging first could therefore hide a mention the writer would have had to
check, and neither report named the disagreement.

**Decision** · The conflict is resolved in the scorer, once, for both paths.
Two confident predictions at **identical offsets** that differ in `kind` or in
`had` are the same mention asserted twice, which is what the range-as-identity
rule already means everywhere else. The scorer **abstains** on such a mention:
nothing is drafted for it, nothing is suppressed for it, it is counted under
`contradicted_mentions` and queued under that reason for private review, and it
blocks selection. Scores never rank the claims, because the window that missed
the negation context can be the confident one. `merge()` now collapses only an
identical `(kind, start, end, had)` claim to its best score, so the
disagreement survives to the one place that settles it instead of being decided
a second way.

Three outcomes stay distinct in the report: a **discarded** prediction
(`dropped_predictions`, malformed and never admitted), a **suppressed** final
mention (`suppressed_by_occurrence`, a well-formed `had=false` removing a
draft) and a **withheld** mention (`contradicted_mentions`, neither drafted nor
suppressed). A withheld mention on an expected item still reduces recall and
`missed_items` counts it, but the queue names it once, under the conflict.

**Approval and its scope** · The owner approved this behavior on 2026-12-23:
where two predictions at identical offsets both meet the threshold but differ
in occurrence or in kind, withhold the draft, flag the conflict for private
review and block selection. The three alternatives — preferring recall,
preferring the negative claim, or ranking by score — would each change the
drafts a writer sees and are rejected for this case.

The ruling covers a contradicted mention and nothing else. It is not an
accuracy target, it does not settle whether a proven false event blocks
selection, and it does not settle how a pending annotation claim should affect
eligibility or recall; those remain
[open](annotation.md#open-questions-for-the-owner). A later ruling for recall
would have to restore a preference in `merge()` **and** apply the same
resolution to supplied predictions, or the two paths would diverge again, which
is the defect this entry records.

**Fixture evidence** · Source revision `f30ffa6`, worktree dirty so a decision
run records a null revision and refuses. Python 3.14.11, macOS Darwin 25.6.0,
`uv run --locked` throughout. At that revision the whole suite ran 64 tests, 61
passing and 3 skipped (the ML word splitter, the opt-in tokenizer check and the
clean-checkout decision run), with `ruff format --check`, `ruff check` and
`mypy` clean. Later rounds changed the scorer, the tests and the annotation
guide, and ran the focused modules instead — scorer, window, policy, reader,
lineage and CLI — 41 tests, 39 passing and 2 skipped. Each of the scorer's 20
fixture cases is asserted across four variants, supplied directly and merged
first in both input orders, against one metric vector and one review queue.

`rules.rule_set` digests the **bytes** of `records.py` and `evaluation.py`, and
`rules.label_schema` those of `projections.py` and
[the annotation policy](annotation.md); this decision log is an input to
neither, and a comment-only edit to any of the four still moves a digest. The
values in [`examples/lineage.json`](../examples/lineage.json) were recomputed on
the final tree and compared field by field: `rule_set` was found stale twice and
rebound to `3d843a88…`, `label_schema` held at `b5fdd367…` because its two
inputs went untouched, and both match on the final bytes.

The conflict cases cover a present item, an explicitly absent item, a tie at
equal scores, equality at the threshold, the step above it where only one claim
is confident, exact duplicates, a kind disagreement at one range, and a
repeated word whose two offsets are not one mention. The three
[README thresholds](../README.md#try-the-scorer) kept their earlier results, and
the example sidecar rebinds with an empty `conflicts` list and
`source_revision` as its only gap.

**Gaps** · The rule is approved but the measurements behind it are
fixture-scale. Nothing here measures how often real windows disagree, which is a
property of a trained candidate; issues 4 and 5 would report
`contradicted_mentions` for the first time on a real pass. A three-way
disagreement is withheld by the same rule but has no fixture. The rule digests
moved, so sidecars recorded before this revision are invalid by design.

### 2026-12-23 · A rules baseline, and every stage accounted for by run type

**Status and scope** · Fixture-scale behavior for
[issue 24](https://github.com/Rhovian/sym-model/issues/24),
[issue 32](https://github.com/Rhovian/sym-model/issues/32) and the rules-only
part of [issue 37](https://github.com/Rhovian/sym-model/issues/37). Invented
notes and an invented lexicon only. No dataset production, no training, no
held-out access, no model quality evidence.

**Decision** · Schema 5. A wrong draft can come from the model, from a filter or
from the final draft decision, and the report could not tell them apart: the
`unfiltered_*` counts were built from every supplied span, so an accurate
prediction of absence counted as an unfiltered wrong item. An `accounting` block
recording every stage in order replaces them. The project also owned no context
or kind filter to account for and no baseline to measure a model against, so
`sym_model/rules.py` now holds an independently versioned lexicon, a
deterministic matcher with explicit abstention and the real context and kind
rules, which the scorer runs on a raw pass: the baseline and a raw model pass
execute the same filtering. The run type and the prediction stage together
decide which evidence a decision run needs: a report identifies the rule steps
it executed here, computed rather than declared, and publishes nothing for a
step that ran upstream or not at all,
an already filtered pass declaring `filters.context` and `filters.kinds` instead
and those being checked for shape alone. Mechanics and counters are in
[stage accounting](protocol.md#stage-accounting) and
[evidence by run type](protocol.md#evidence-by-run-type). Final draft quality is
still what `metrics` reports and still the basis for selection.

**Measured** · Source revision `c413653`, a clean checkout, so each decision run
records its revision and succeeds. Python 3.14.11, macOS Darwin 25.6.0 `arm64`,
`uv run --locked`, no ML extra. Lexicon version 0.1.0, 16 terms. Inputs: nine
invented notes,
[`examples/baseline.jsonl`](../examples/baseline.jsonl), SHA-256 `519a7dc7…`,
covering a delayed occurrence, a correction, another person, a pet, a quoted
instruction, an object, an empty note, a vague term and an abstention.

```sh
uv run --locked python -m sym_model baseline examples/baseline.jsonl \
  --threshold 0.70 --replay
```

| Stage | Entered → left | Prevented | Lost | What it removed |
| --- | --- | ---: | ---: | --- |
| `observations` | — → 14 | — | — | Nothing; the matcher's own output |
| `validation` | 14 → 14 | null | null | Nothing; every span is well formed |
| `deduplication` | 14 → 14 | 0 | 0 | Nothing; one match per mention already |
| `confidence` | 14 → 13 | 0 | 1 | A vague `ache` the lexicon scores 0.60 |
| `conflicts` | 13 → 13 | 0 | 0 | Nothing; abstention leaves no contradiction |
| `occurrence` | 13 → 13 | 0 | 0 | Nothing; a dictionary asserts no absence |
| `context` | 13 → 5 | 7 | 1 | Seven wrong drafts, and one real tea |
| `kinds` | 5 → 4 | 1 | 0 | A tea towel |
| `drafts` | 4 → 4 | 0 | 0 | — |

`found` 4 of 7 items, `wrong_items` 0, `wrong_notes` 0, 6 of 9 notes exact, 14
observations with `correct_positive` 6, and 1 abstention. The two lost items are
charged once each, so `correct_positive` equals `found` plus those two; the
third missing item was never observed, which is the distinction the accounting
exists to make. The error prevented:
`The leaflet says "take ibuprofen with water".` is a quoted instruction, not the
writer's day, so two drafts on a note with no events are stopped. The item lost:
`I skipped breakfast but had tea.` holds a tea the writer did have, in a clause
that also says they skipped something — one rule catches both, and the second is
the cost of the first. `--replay` measures the ablation instead of inferring it:
5 of 7 found with 8 wrong items and 5 wrong notes after `occurrence`, 4 of 7
with 1 wrong item after `context`, 4 of 7 with none after `kinds`, no expected
output changing between cuts.
One sidecar per report path reaches a decision record carrying only the evidence
its own run has. Computed and bound in each: the input and output digests, plus
one rule identity per step that ran — all five in the
[baseline](../examples/baseline-lineage.json), `context` and `kinds` in the
[raw](../examples/raw-lineage.json) pass, neither in the
[filtered](../examples/lineage.json) pass, which declares `filters.context` and
`filters.kinds` instead and is checked on their shape alone. Invented
placeholders, in the two **trained** sidecars only: the checkpoint, tokenizer,
configuration and training digests, the epoch history, the training command,
`data_manifest.sha256`, and the filtered pass's export, quantization and
upstream filter digests. The baseline sidecar holds no placeholder. Each marks
the evidence its run type has none of inapplicable rather than filling it in.

**Checks** · All three decision paths at `c413653`, each run twice:

```sh
uv run --locked python -m sym_model baseline examples/baseline.jsonl \
  --threshold 0.70 --mode decision --lineage examples/baseline-lineage.json
uv run --locked python -m sym_model evaluate examples/notes.jsonl \
  examples/predictions.jsonl --candidate fixture --threshold 0.70 --stage raw \
  --mode decision --lineage examples/raw-lineage.json
uv run --locked python -m sym_model evaluate examples/notes.jsonl \
  examples/predictions.jsonl --candidate fixture --threshold 0.70 \
  --build onnx-int8 --mode decision --lineage examples/lineage.json
```

Each printed `source_revision` `c413653…`, `missing: []`, `conflicts: []` and
exactly the rule identities its run executed, and `python -m sym_model lineage`
on each repeated pair printed `reproduced: true`, `verified: [true, true]` and
`changed: []`. Evidence a build has no step for is refused: the same filtered
sidecar under the default `--build native` exits 2 naming `run.export.runtime`,
`run.export.sha256`, `run.quantization.method` and `run.quantization.sha256`,
and under `--build onnx-fp32` the two quantization paths, with no report
written. Formatting, lint, typing, the test suite and the CPU smoke check run in
CI on push and are not restated here.

**Compatibility** · A run scored `--stage filtered`, the default, is unaffected
by the rules now being implemented, so an existing prefiltered result holds on
unchanged inputs. A `--stage raw` run now executes the real context and kind
rules, so its drafts and every count derived from them can change; its earlier
numbers do not carry over. Every metric other than the four `unfiltered_*`
fields keeps its name and meaning. The rule digests moved, so a sidecar recorded
before this revision is invalid by design. A saved schema 4 record stays
readable as itself but is not compared: `python -m sym_model lineage` refuses a
pair unless both are schema 5, so an earlier result has to be rescored at this
revision. Within schema 5 a report stays comparable across a lexicon version,
which `changed` names as `lineage.rules.version` rather than refusing.

**Gaps** · With 16 invented terms and a handful of invented cue phrases, these
numbers are a property of these nine fixtures and claim no coverage of real
notes. A rule reads one clause and sees no further, quoting is detected by
counting straight quote marks, and observation grades compare exact boundaries,
so a long sentence, a typographic quote or a mention with the wrong edges each
defeat one. The prediction stage of a supplied pass is the caller's declaration
and the scorer cannot test it; only the baseline, which produces its own
predictions, has a stage derived rather than taken on trust. Accuracy targets,
whether a proven false event blocks selection, and the pending annotation
questions stay open.

## What to record for the next decision

Add a dated entry here or link a reviewed research note. Include the question,
alternatives, evidence and remaining uncertainty. Record a rejection or an
inconclusive result as carefully as a win.

| Field | What makes it useful |
| --- | --- |
| Status and scope | Distinguish a fixture, dev measurement, independent result and release |
| Provenance | Source commit, issue, command, runtime, device and run identifier |
| Inputs | Candidate revision, split, checkpoint, label and rule digests |
| Comparison | Same denominator and slice for both runs, exact counts and thresholds |
| Decision | Who chose what, why, the rejected options and what could reverse it |
| Gaps | Missing device results, unresolved explanations and follow-up issue |

## Niles and Content Forge

For a requested capture, load `niles agent skill content-capture` in the
development session. Set `NILES_CONTENT_REPO` to the separate Content Forge
checkout. Keep the subject under `sym-model` across sessions. Capture before
the worktree disappears, once a decision or measurement has evidence.

Use the skill's v1 format. Preserve the canonical repository and full source
commit, commands, aggregate results and authorized operator perspective.
Mark unknowns explicitly. Omit raw inputs, private issue excerpts, personal
information, credentials and per-note diagnostics. Keep captures outside
this repository. The skill normally commits and pushes a new capture when
requested. Drafting and editorial review happen in Content Forge.
