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

The two unresolved reasons are provisional: the mapping from overlap to
verdict needs the annotation policy from
[issue 15](https://github.com/Rhovian/sym-model/issues/15), which the roadmap
table does not yet list. A run with no unresolved reason but a proven false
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
