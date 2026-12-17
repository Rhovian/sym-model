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
