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
