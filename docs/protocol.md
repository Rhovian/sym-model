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
| `had` | Boolean. True when the event happened to the writer. |
| `score` | Predictions only. A finite number from 0 through 1. |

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
2. Match positives by exact kind and offsets within a note. A wrong kind
   adds one wrong item and misses the expected item. An omission alone
   reduces recall without adding a wrong draft.
3. Divide notes with at least one wrong draft by all notes. Compute recall
   from totals across mentions, then repeat on the ramble slice. Undefined
   recall is JSON `null`. Keep the supporting counts beside each ratio.
4. Count drafts on notes with zero positives, whole-note exact matches and
   predictions the occurrence flag suppressed, separating those that sit on an
   expected mention. Repeat the item counts over the unfiltered predictions,
   meaning every predicted span before the occurrence and confidence filters.
   The `unfiltered_*` counts therefore include drafts the filters correctly
   removed, including a prediction that rightly asserts absence; they measure
   what the filters contribute, not only the errors they removed.
5. Classify every wrong item into exactly one reason. Exact boundaries on a
   labeled negative mention count toward `false_events`, even when the kind
   differs. Exact boundaries on a labeled positive under another kind count
   toward `wrong_kinds`. Partial overlaps and containment count toward
   `unresolved_overlaps`. A draft touching no labeled mention counts toward
   `unresolved_unlabeled`. Classification never depends on
   the order of labels in a note. An overlap alone never proves a false event:
   those two reasons wait for the annotation policy or private adjudication.
6. Queue every error once for private review: wrong items by reason, missed
   mentions, and suppressed expected mentions under that reason rather than
   twice. The queue names notes and offsets, so keep it out of public reports
   and out of the checkout. Publish its size only.
7. Report `gate` as `blocked` while any unresolved reason or discarded
   malformed prediction remains, and as `pending_ruling` when the run is
   otherwise clean but holds a proven false event. A clean run is `undecided`.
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
The report is `schema_version` 3 and includes aggregate counts with their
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
contract, the error reasons, the annotation policy version and the label set.

It takes two aggregate run records and nothing else, so two stray JSON objects
are rejected rather than called reproduced. The fingerprint is printed back, so
a record whose fingerprint is not a digest is not a record either. Each
record's own fingerprint is recomputed into `verified`, and a hand-edited record
keeps its stored value and fails that check.

Only declared field names are ever echoed, and values never are. An unexpected
key is reported as its parent path and never descended into, whether it appears
in one record or in both with different values, because the key name could
itself be private. The declared names are the report's own fields, including
`METRIC_FIELDS`, which a test pins against the scorer's real output so a new
metric cannot quietly become unnameable.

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
at least two tokens.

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

**The record publishes safe values only.** The sidecar is never copied into the
report. Keys are the declared paths, so an unlisted key cannot reach a report
even as a name, and the whole sidecar is digested under `run.sha256` so private
storage can be matched back. `hardware` and `training_command` are required but
published as digests alone, because a device name can identify a machine and a
command line can hold a private path or a credential; `epochs` is published as a
count, with per-epoch losses left in private storage. Keep real manifests
private; [`examples/lineage.json`](../examples/lineage.json) is invented, and
its bound digests are real so the fixture decision run can be reproduced.

What the scorer still cannot verify: the sidecar remains a declaration. The
checkpoint, tokenizer, manifest, configuration, export and quantization digests
are recorded as given, `export.runtime` and `quantization.method` are short
labels no check can confirm, and nothing here proves a checkpoint was trained on
the data the manifest names. See
[the experiment matrix](experiments.md) for what a cell holds constant before
any of this is recorded.
