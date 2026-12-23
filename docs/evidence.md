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
