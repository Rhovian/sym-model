# Development evaluation protocol

This is the working contract for invented fixtures and dev predictions.
Final acceptance criteria require owner approval before training.

## Inputs

Use UTF-8 JSON Lines with one record per line. Each note has a unique
nonblank string `id`, a nonblank `category`, the original nonblank `text`
(up to 4,000 Unicode code points) and a `spans` array. Use `ramble` for the
long-note slice. Follow the [annotation guide](annotation.md) for skipped,
negated and ignored items. Gold mentions must have disjoint spans.

| Span field | Contract |
| --- | --- |
| `kind` | `symptom`, `food`, `drink` or `medication` |
| `start`, `end` | Zero-based Python string indices. The end is exclusive. |
| `had` | Boolean, or `null` where unavailable. True when the event happened to the writer. Required on a prediction, and on a note row carrying no `assertion`. |
| `subject` | Notes only, optional. `writer` (the default), `other` or `unknown`. |
| `assertion` | Notes only, optional. `affirmed`, `absent`, `negated`, `skipped`, `planned`, `retracted` or `uncertain`. |
| `score` | Predictions only. A finite number from 0 through 1. |

A note row states the claim as a range, a kind, a subject and an assertion.
`had` is derived from the last two and need not be repeated. Where a row carries
both they must agree, and an unknown value or an explicit `null` subject is
refused rather than defaulted. A `null` occurrence is available only to a row
whose `assertion` names the unavailable claim behind it. A prediction row is
unchanged from policy 1.0.0, carries neither claim field, and keeps a strictly
boolean `had`, because the model vocabularies are unchanged. See
[the annotation policy](annotation.md#the-writers-claim).

The reader preserves whitespace and Unicode normalization. Letters, numbers,
underscores and combining marks count as word characters. Both edges must
align with words. In `🍚 Ate rice.` the substring `text[6:10]` is `rice`.
A consumer using UTF-16 must explicitly translate indices. Check that mapping
against the app before freezing the interchange format.

Prediction records contain only `id` and `spans`. Use an empty array for
abstention. Unknown, repeated or missing IDs invalidate the comparison.
Invalid annotations stop the run. Malformed predicted spans are discarded
and counted. Investigate any drops before relying on a report.

## Metrics

1. Keep predictions with `had=true` and `score >= threshold`. Count identical
   drafts once. The CLI expects any context and kind filters to have already
   run. The fixture intentionally includes a false event.

   Before the occurrence filter, and so among the predictions the threshold
   already admitted, settle any mention the pass contradicts itself about.
   Two confident predictions at **identical offsets** that differ in `kind` or
   in `had` are the same mention asserted twice: the range alone is the
   mention's identity, so this is the prediction-side form of the gold conflict
   [the policy](annotation.md#conflicts) refuses. The scorer **abstains** on
   such a mention. It is withheld from the drafts and from the suppressed set
   alike, counted under `contradicted_mentions` and queued under that reason for
   private review. Scores never break the tie, because a window that missed the
   negation context can be the confident one. Equality at the threshold admits a
   claim here as everywhere, so a conflict exists only while **both** claims
   meet the threshold; raising it past one of them leaves an ordinary single
   claim. Exact duplicates agreeing on kind and occurrence are not a conflict,
   and neither is a repeated word at two distinct offsets.

   Withholding the draft, flagging the conflict for private review and blocking
   selection is the **owner's approved rule**, recorded in
   [the evidence log](evidence.md#decision-log). The approval covers a
   contradicted mention and nothing else: it settles neither the accuracy
   targets nor whether a proven false event blocks selection, both of which stay
   open. The rule is applied in this one place so that merged window hits and
   directly supplied predictions yield the same drafts, misses and review
   reasons for the same evidence.
   [`merge()`](tokenization.md#mapping-back-and-removing-duplicates) therefore
   keeps both claims rather than resolving the conflict a second way.
2. Match positives by exact kind and offsets within a note. A wrong kind
   adds one wrong item and misses the expected item. An omission alone
   reduces recall without adding a wrong draft.
3. Divide notes with at least one wrong draft by all notes. Compute recall
   from totals across mentions, then repeat on the ramble slice. Undefined
   recall is JSON `null`. Keep the supporting counts beside each ratio.
4. Count drafts on notes with zero positives, whole-note exact matches and
   predictions the occurrence flag suppressed, separating those that sit on an
   expected mention. Three outcomes stay distinct and are never folded
   together: a **discarded** prediction is a malformed span the reader never
   admitted, counted under `dropped_predictions`; a **suppressed** final
   mention is a well-formed confident prediction whose `had=false` removed a
   draft, counted under `suppressed_by_occurrence`; a **withheld** mention is
   one the pass contradicted itself about, counted under
   `contradicted_mentions` and neither drafted nor suppressed. A note holding
   one is not an exact match.

   Repeat the item counts over the unfiltered predictions,
   meaning every predicted span before the occurrence and confidence filters.
   The `unfiltered_*` counts therefore include drafts the filters correctly
   removed, including a prediction that rightly asserts absence; they measure
   what the filters contribute, not only the errors they removed.
5. Classify every wrong item into exactly one reason. Exact boundaries on a
   labeled negative mention of the writer's own count toward `false_events`,
   even when the kind differs. Exact boundaries on another person's item count
   toward `wrong_subjects`. A wrong kind on an otherwise correct positive
   counts toward `wrong_kinds`. Partial overlap or containment needs review
   under `unresolved_overlaps`. A draft touching no label counts toward
   `unresolved_unlabeled`. Reject overlapping gold before scoring. Those five
   reasons are the partition, and they sum to `wrong_items`.

   A mention whose claim the policy has not settled — the writer's own hedge,
   or a subject the annotator could not identify — is counted per mention under
   `unresolved_annotations` and queued under `writer_uncertainty` or
   `unknown_subject`. It is **not** a recall target and **not** a negative. A
   draft at its boundaries counts toward `unresolved_mentions` and stays out of
   `wrong_items`, `wrong_notes`, `drafts_on_empty_notes` and the `unfiltered_*`
   error counts, and a note holding one is not an exact match. The pending
   decision stays pending, and blocking the gate is a conservative computation
   rather than a ruling.

   `unresolved_mentions`, `unresolved_annotations` and `contradicted_mentions`
   are therefore **outside** the wrong-item partition and are reported beside it
   rather than within it. All three still count toward `unresolved` and so
   toward a blocked gate, but for different reasons: the first two because the
   annotation decision behind them is open, the third because the owner ruled
   that a contradicted mention blocks selection. A draft on an unsettled
   mention is pending rather than wrong, so adding it to a reason total would
   contradict the sum above. A
   withheld mention produced no draft at all, so it can be no wrong item; where
   it sits on an expected mention it still reduces recall, and `missed_items`
   counts it, but the queue names it once under the conflict that withheld it
   rather than twice.
6. Queue every error once for private review: wrong items by reason, missed
   mentions, suppressed expected mentions, and contradicted mentions, each under
   that reason rather than twice. A contradicted mention is queued once under
   its lowest-ordered competing claim; the range locates it and the reviewer
   re-reads the clause, which is also what a kind disagreement needs.
   The queue names notes and offsets, so keep it out of public reports
   and out of the checkout. Publish its size only.
7. Report `gate` as `blocked` while any unresolved reason, unsettled
   annotation, contradicted mention or discarded malformed prediction remains,
   and as
   `pending_ruling` when the run is otherwise clean but holds a proven wrong
   draft on the writer's own absence or another person's item. A clean run is
   `undecided`.
   The scorer never reports a pass: accuracy targets need owner approval, and
   whether a proven false event blocks selection is an open owner decision.

## Selection and evaluation boundaries

- Separate training, development and independent held-out sources. Use
  invented text even when people write examples. Review labels independently,
  audit leakage and freeze hashes before training.
- Score the untuned reference with the same filters. Train each candidate
  on the same split. Use development loss for checkpoint selection and dev
  predictions for tuning. Record criteria for beating the reference before
  comparing candidates.
- Exclude candidates missing approved accuracy targets. Among qualifying
  builds prefer the smallest measured int8 download, then fewer wrong notes.
  Leave the choice open if none qualify. Verify score parity on dev.
- Record the selected build, reference, thresholds and hashes before a
  separate evaluator opens the sealed tests. Report each split separately.
  If a failure prompts changes, retire the exposed set and use a fresh test.
  Training processes must have no access to those files.

## Save evidence

```sh
uv run --locked python -m sym_model evaluate examples/notes.jsonl examples/predictions.jsonl --candidate fixture --threshold 0.70 --record demo-070
```

This creates `runs/demo-070.json` exclusively. Pick a new name to repeat it.
The report is `schema_version` 4 and includes aggregate counts with their
numerators and denominators, wrong items by reason, the review queue size,
the gate, timestamp, platform, Python version, project seed, threshold,
candidate revision and SHA-256 values of both inputs and lockfiles. Add
`--review PATH` to write the private queue to a path outside the checkout.
A dirty or unavailable checkout yields a null source revision. Record
comparisons from a clean commit. The candidate name declares the
source of supplied predictions. The scorer cannot verify training provenance.

For a model run, retain checkpoint, tokenizer, rules and data hashes, the
training command, hardware and per-epoch results alongside the report in
private storage. Follow [the evidence guide](evidence.md) for the public summary.

## Run lineage

Every report also carries a `lineage` block and a `fingerprint`, so a result can
be traced to the code, inputs and rules behind it. The fingerprint digests the
whole report except its timestamp, so two runs of the same inputs at the same
revision produce the same value.

```sh
uv run --locked python -m sym_model lineage runs/first.json runs/second.json
```

This reports `reproduced` and names every field the two records disagree on, so
a changed input shows up as `sha256.notes` and a changed rule set as
`lineage.rule_set` or `lineage.label_schema`. Those two digests cover the reader
contract, the error reasons, the annotation policy version and the label set,
**and the files that implement them**: `rule_set` digests `records.py` and
`evaluation.py`, `label_schema` digests `projections.py` and
[the annotation policy](annotation.md). A changed word-boundary predicate, a
changed classification predicate, or policy text edited without a version bump
all move a digest, which constants alone would not catch. The cost is that any
edit to those four files, comment or not, invalidates a recorded sidecar — the
conservative direction, and the one that keeps #1, #2 and #3 coordinated with
this record: a change to the shared reader or label format is meant to show up
here.

It takes two aggregate run records and nothing else, so two stray JSON objects
are rejected rather than called reproduced. The fingerprint is printed back, so
a record whose fingerprint is not a digest is not a record either. Each
record's own fingerprint is recomputed into `verified`, and a hand-edited record
keeps its stored value and fails that check.

Only declared provenance field names are ever echoed, and values never are. The
comparison walks the input digests and the lineage block, which is what
changed-input and changed-rule detection needs, and reports the **metrics as one
block**: a scorer output that moved is `metrics`, with the numbers themselves in
the records. An unexpected key is reported as its enclosing block and never
descended into, whether it appears in one record or in both with different
values, because the key name could itself be private.

A result exists at four points, and `--stage` declares which one a report
describes: `raw`, `filtered`, `exported` or `quantized`. The metrics separate
raw from filtered counts on their own; no scorer can tell an exported or
quantized artifact from the checkpoint, so the caller states it.

`--mode exploratory` is the default. It records whatever provenance exists and
lists the rest under `lineage.missing`, which keeps dev scoring usable while a
candidate is still being explored. `--mode decision` refuses to score while
anything remains in `lineage.missing` or `lineage.conflicts`, so an incomplete
or contradicted record can never stand in for a decision. Only field names reach
that refusal, never a supplied value.

Supply what the scorer cannot observe with `--lineage PATH`. Each required field
has a declared shape, so a truthy placeholder is a gap rather than evidence: a
digest must be 64 hex characters, a revision 40, `epochs` a nonempty history of
`epoch` and `dev_loss`, `configuration.seed` an integer, `hardware` an object
naming device, platform and machine, and `training_command` an argument list of
at least two tokens. A build label such as `export.runtime` is a bounded
single-line token, so a path, a credential, a newline or a control character is
malformed rather than evidence.

**Scorer provenance is not training provenance.** The source revision, Python
version and lockfile digests in a report all describe the process that scored
the predictions. A checkpoint trained at another commit, against another lock
or another installed ML version, can be scored at today's clean checkout, so a
decision run declares the training side separately: `training.revision`,
`training.uv_lock` and `training.environment`. The scorer cannot verify any of
them and does not pretend to; it requires them to be stated.

Likewise `filters.post_processing` names only the two filters the scorer
assumes. The context and kind filters ran upstream, before the CLI saw a
prediction, so `filters.context` and `filters.kinds` carry their rule digests.
Without those a record cannot say which filtering produced its numbers.

| Declared field | Checked against |
| --- | --- |
| `data_manifest.notes` | SHA-256 of the notes actually scored |
| `outputs.predictions` | SHA-256 of the predictions actually scored |
| `data_manifest.split` | `dev`, the only split a research comparison scores |
| `configuration.seed` | One of the predeclared seeds, by its shape |
| `filters.threshold` | The `--threshold` the run was scored at |
| `filters.post_processing` | The occurrence then confidence order the scorer assumes |
| `rules.label_schema`, `rules.rule_set` | The digests computed above |
| `checkpoint.revision`, `tokenizer.revision` | The candidate's pinned revision, or each other |

The seed is checked against the set the
[matrix](experiments.md#seeds-and-variability) declares, not against one value,
so a finalist replicate at 2029 or 3511 records in decision mode while an
undeclared seed stays a gap. The lock keeps the primary seed alone; the
replicates belong to one sweep, not to the project's own determinism, and
`project_seed` in the report is still the lock's.

[The lock](../models.lock.toml) pairs each model revision with its tokenizer
revision, so both fields must name it. Without a pinned candidate they still
have to agree with each other, which keeps the pair intact for a fixture run.

Those bindings are what tie a record to its own run: an output hash naming
different predictions, a threshold the filters never used or a rule digest from
another policy version is a conflict, not a pass. `export` and `quantization`
are required for a built artifact.

**Refusal comes before any effect.** A decision run is checked after the inputs
are read and before anything is scored or written, so a refused run leaves no
report and no review queue behind and a corrected retry still finds its
`--review` path free.

Every JSON entry point is read through one guard. JSON decoding accepts `NaN`,
`Infinity`, a literal that overflows to infinity such as `1e400`, and integers
too long to convert; none of those can be digested, so they are refused with the
project's ordinary diagnostic instead of surfacing as a traceback later.

**The record publishes safe values only.** The sidecar is never copied into the
report. Keys are the declared paths, so an unlisted key cannot reach a report
even as a name, and the whole sidecar is digested under `run.sha256` so private
storage can be matched back. `hardware`, `training_command` and the build
labels are required but published as digests alone, because a device name can
identify a machine and a command line or a runtime label can hold a private path
or a credential; `epochs` is published as a count, with per-epoch losses left in
private storage. Keep real manifests
private; [`examples/lineage.json`](../examples/lineage.json) is invented, and
its bound digests are real so the fixture decision run can be reproduced.

What the scorer still cannot verify: the sidecar remains a declaration. The
checkpoint, tokenizer, manifest, configuration, export and quantization digests
are recorded as given, `export.runtime` and `quantization.method` are short
labels no check can confirm, and nothing here proves a checkpoint was trained on
the data the manifest names. See
[the experiment matrix](experiments.md) for what a cell holds constant before
any of this is recorded.
