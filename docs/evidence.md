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
