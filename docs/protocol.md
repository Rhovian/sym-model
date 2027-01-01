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
| `subject` | Notes only, optional. `writer` (the default), `other`, `nobody` or `unknown`. |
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

1. Count identical claims once — `records.merge`, the same collapse the window
   path applies, keeping the best score for an identical `(kind, start, end,
   had)` claim — then keep predictions with `score >= threshold` and `had=true`,
   in that order. A pass declared `raw` then goes through the project's own
   [context and kind rules](#the-rules-baseline); one declared `filtered`, the
   default, went through filtering upstream and is scored as handed over. The
   fixture intentionally includes a false event.
   [Stage accounting](#stage-accounting) records each step.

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
   [the evidence log](evidence.md#decision-log). Applying it at this
   stage ensures that merged window hits and
   directly supplied predictions yield the same drafts, misses and review
   reasons for the same evidence.
   [`merge()`](tokenization.md#mapping-back-and-removing-duplicates) therefore
   keeps both claims rather than resolving the conflict a second way.
2. Match positives by exact kind and offsets within a note. A wrong kind
   adds one wrong item and misses the expected item. An omission alone
   reduces recall without adding a wrong draft.
3. Divide notes with at least one wrong draft by all notes, and again by the
   notes that received any draft at all. Report `notes`, `notes_with_drafts` and
   `wrong_notes` beside both rates. The rate over all notes is the one the
   selection ceiling uses; the conditional rate says how often a note that got a
   suggestion got something wrong, and is JSON `null` on a run that suggested
   nothing, because abstaining everywhere must not read as a perfect rate.
   Compute recall from totals across mentions, then repeat on the ramble slice.
   Undefined recall is JSON `null`. Keep the supporting counts beside each ratio.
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

   What each filter contributed is reported by stage rather than by a second
   pass over every supplied span. Earlier versions repeated the item counts over
   the unfiltered predictions, which counted an accurate prediction of absence
   as an unfiltered wrong item and said nothing about evidence a context or kind
   filter had already removed. See [stage accounting](#stage-accounting).
5. Classify every wrong item into exactly one reason. Exact boundaries on a
   labeled negative mention of the writer's own count toward `false_events`,
   even when the kind differs. Exact boundaries on an item that was another
   person's or nobody's count toward `wrong_subjects`. Exact boundaries on a
   mention the writer hedged count toward `uncertain_items`. A wrong kind on an
   otherwise correct positive counts toward `wrong_kinds`. Partial overlap or
   containment needs review under `unresolved_overlaps`. A draft touching no
   label counts toward `unresolved_unlabeled`. A draft a reviewer examined and
   ruled a plain mistake, with no gold label missing, counts toward
   `reviewed_mistakes`. Reject overlapping gold before scoring. Those seven
   reasons are the partition, and they sum to `wrong_items`.

   `confirmed_false_events` sums `false_events` and `wrong_subjects`.
   [Issue 17](https://github.com/Rhovian/sym-model/issues/17) sets the
   selection limit at zero. `uncertain_items` is
   deliberately outside it: *Can't remember if I took cetirizine* is a different
   claim from *I did not take cetirizine*, so a draft there is a wrong item and
   reaches the wrong-note rate, but establishes no false event on its own.
   `wrong_kinds` is outside it too, because the event did reach the writer. An
   unresolved reason is outside it because it is not settled at all.

   A reviewer settles one by ruling on the **prediction**. `evaluate` takes
   `resolutions`, a verdict per note and predicted range, and applies each only
   to a draft it classified as unresolved; a verdict naming anything else, or
   naming no unresolved draft, is refused. Keep the gold fixed.
   Each verdict reclassifies one wrong item and updates its queue entry.
   Only `false_events` and `wrong_subjects` verdicts contribute to
   `confirmed_false_events`. See
   [adjudication](annotation.md#adjudicating-an-unresolved-draft). Keep a
   resolutions file outside the checkout: it names notes and offsets.

   A mention whose claim the policy has not settled — a subject the annotator
   could not identify — is counted per mention under `unresolved_annotations`
   and queued under `unknown_subject`. It is **not** a recall target and **not**
   a negative. A draft at its boundaries counts toward `unresolved_mentions` and
   stays out of `wrong_items`, `wrong_notes`, `drafts_on_empty_notes` and every
   stage's wrong-draft count, and a note holding one is not an exact match. The
   pending decision stays pending, and blocking the gate is a conservative
   computation rather than a ruling. A writer's hedge is **not** one of these
   under [policy 2.0.0](annotation.md#uncertainty): it is decided, so a draft on
   it is an ordinary wrong item and a note holding one with no draft can still
   be an exact match.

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
   annotation, contradicted mention or discarded malformed prediction remains.
   Otherwise a confirmed false event yields `pending_ruling`, and all other
   runs yield `undecided`. These labels describe the scorer's review state.
   Selection applies the [approved accuracy limits](https://github.com/Rhovian/sym-model/issues/17)
   separately. No scorer status establishes eligibility.

## Stage accounting

A wrong draft can come from the model, from a filter or from the final draft
decision, and the three are not the same defect. Every report carries an
`accounting` block beside `metrics` that says what each stage received, what it
emitted and what that cost, so the step responsible can be named. Final draft
quality is still what `metrics` reports and still the basis for selection; the
accounting explains it and replaces nothing in it.

### What each stage receives and emits

Stages are recorded in the order they run, and each is measured on what the
stage before it left standing. The **prediction stage** is declared with
`--stage`: `raw` means the supplied predictions are the model's own
observations, `filtered` that a context or kind filter has already pruned them.
That is separate from the **build** that ran inference, declared
with `--build` as `native`, `onnx-fp32` or `onnx-int8`: no scorer can tell an
exported or quantized artifact from the checkpoint, and a prefiltered native run
and a raw quantized one are different questions.

| Stage | Unit | Receives | Emits |
| --- | --- | --- | --- |
| `observations` | predicted spans | The note | Every span the model emitted |
| `validation` | predicted spans | Supplied spans | The well-formed ones, as claims |
| `deduplication` | claims | Admitted claims | One claim per kind, offsets and occurrence |
| `confidence` | claims | Distinct claims | Those scoring at or above the threshold |
| `conflicts` | claims | Confident claims | Those the pass does not contradict itself about |
| `occurrence` | claims | Settled claims | Those asserting the event reached the writer |
| `context` | claims | Positive claims still standing | Those the writer's own words support |
| `kinds` | claims | Claims the context kept | Those whose kind the note does not contradict |
| `drafts` | drafts | Claims the rules kept | The final unique drafts |

The context and kind rules are the project's own, in
[`sym_model/rules.py`](../sym_model/rules.py), and the scorer runs them. They
are applied last, to the claims every earlier stage left standing, and their
position in this order is what keeps them honest: a claim the threshold had
already dropped, or the conflict rule had already withheld, has left the
pipeline before a rule stage can be credited with removing it. Both stages only
ever remove a claim. Neither can add a draft, revive one an earlier stage
withheld, or relabel a kind, so the #31 rule on a contradicted mention is
settled, counted and queued before either runs.

The rules baseline and a raw pass of supplied model predictions execute the
same two functions, which is what makes a model's post-processing comparable
with the baseline's. An already filtered pass ran filtering upstream at a
version the scorer cannot see, so it reports both rows as unavailable rather
than rerunning them and claiming the result.

### What each counter counts

Each stage row carries its `unit` and the counts below, and `metrics` keeps its
own denominators. The first three count everything in the stage's unit; the two
consequences count mentions, and their denominator is narrower, because an
absent claim could not have become a draft whatever the stage did with it.

| Count | Unit | Out of | Meaning |
| --- | --- | --- | --- |
| `entered`, `left` | The stage's `unit` | — | What reached the stage and what survived it |
| `removed` | The stage's `unit` | `entered` | `entered - left`, the stage's own reason being its name |
| `wrong_drafts_prevented` | Mentions | Mentions entering with a draft still ahead | Removed here, and would have drafted wrongly |
| `correct_items_lost` | Mentions | The same | Removed here, so missed from the drafts |

Both consequences are counted over the mentions a draft could still come from,
which keeps four outcomes distinct. A **correct absence** is a claim that the
event did not reach the writer: it was never going to be a draft, so removing it
neither prevents an error nor costs an item. A **rejected** prediction is a
malformed span the reader never admitted, counted as `validation.removed` with
both consequences null, because what it would have drafted is unknowable. A
**discarded duplicate** is one claim reported twice, counted as
`deduplication.removed` and never as an item lost. A **missed positive** is an
expected mention no draft reached: `metrics.missed_items` counts it, and
`correct_items_lost` says which stage removed its last positive claim, where
there was one to remove.

Where there was not, no stage lost it, and the occurrence stage is where that
shows: it removes claims that were never draftable, so both its consequences are
zero by construction rather than because the absence happened to be correct. An
expected mention a confident claim called absent is a **model error, not a
stage's**, and `metrics.suppressed_expected_mentions` is the count that names
it, beside this accounting rather than inside it. The two are never added: the
same mention can be called absent by one claim and have a positive claim removed
at some stage, so a sum over both would count one missed item twice.

`evidence` says what the row is worth. `measured` means the counts were observed
on this run. `unavailable` means they cannot be: the row's counts are `null` and
are never filled with zeros. `not_run` means the stage did not run, so it removed
nothing and passed on what the stage before it left standing, which is what a
[replay](#replaying-the-same-predictions) stopped short of that stage records. A
`filtered` run reports `observations`, `context` and `kinds` as unavailable,
because the predictions it was handed are already the output of something it
cannot see.

Where the supplied pass is the model's own output, `understanding` grades it
against the note before any filter runs, in claims out of `observed`:
`correct_positive`, `correct_absence`, `wrong_claims` and `pending`, with
`recall` being `correct_positive` over `items`. This is what the model
understood, not what it drafted; an absent claim alone is never a draft and
never a found item. Where the observations are unavailable, `understanding` is
`null`.

### Tracing a case

Three invented cases on one note, scored with `--stage raw`, each at the
threshold its row names. The texts are invented and the predictions handwritten,
so these trace the scorer's own stages rather than the rules baseline.

`Tea, no toast.` labels the drink present and the toast absent.

| Case | What the stages say |
| --- | --- |
| At 0.50, the pass predicts both, calling the toast absent | `occurrence` removes 1 claim, preventing and losing nothing: a correct absence. One draft, one item found |
| At 0.70, two windows predict the drink at 0.90, a third drafts the toast at 0.60 | `deduplication` removes 1 claim, losing nothing: a duplicate of a surviving draft is no item. `confidence` removes the toast claim, preventing 1 wrong draft |
| The same pass one step up, at 0.95 | `confidence` removes 2 claims: 1 wrong draft prevented, 1 real item lost. The threshold that stopped the error took the drink too |

Raising the threshold removes a mistake and then removes a real item, exactly as
[the README](../README.md#try-the-scorer) shows, and the accounting now names
the step that did it. The [baseline](#the-rules-baseline) traces the same
pipeline with the real rules doing the removing.

**Reconciling with the scorer.** Every surviving draft is one of three things,
so `drafts.left` equals `found + wrong_items + unresolved_mentions`. Where the
observations are measured, `correct_positive` equals `found` plus the
`correct_items_lost` of every stage: a mention observed as a positive claim is
either drafted or removed at exactly one stage. The remaining `missed_items`
were never observed as a positive claim at those boundaries — never observed at
all, or observed as an absence, which `suppressed_expected_mentions` counts and
this sum deliberately does not. Where the evidence is unavailable the sums are a
lower bound, and the block says so rather than balancing itself with zeros.

The `drafts` row is the terminal one. Deduplication leaves one claim per span,
so its `entered` equals its `left` for every input; it is kept because the
column has to end at the published final draft count.

### The rules baseline

```sh
uv run --locked python -m sym_model baseline examples/baseline.jsonl \
  --threshold 0.70 --replay
```

The baseline needs no predictions file: the matcher reads note text and produces
them, so its prediction stage is `raw` by construction rather than by
declaration, and its run type is `rules`, with no flag to say otherwise. The
[lexicon](../sym_model/rules.py) is versioned on its own, independent of the
schema and of any model revision, and every term and cue in it is invented for
this public project. No dictionary is ever derived from a sealed input.

The matcher is case-insensitive **over the original text**, never a lowercased
copy: lowering is not length-preserving, so an offset taken from one can name a
different character in the note it came from. It prefers the longest term at a
given position and does not overlap, so `headache` wins over the `ache` inside
it and one mention yields one claim whatever order the dictionary is in. Both
edges are checked with the reader's own `word` definition, which counts a
combining mark as part of a word, so `tea` inside `Teaching` is not a mention. A
term the lexicon gives more than one kind is **abstained** on: nothing in these
rules can choose between them, so the matcher emits nothing, consumes the
mention and `accounting.matching.abstained` counts the cost, which shows up as a
missed item rather than a guess. Every
claim it emits is positive, because a dictionary observes a word and not an
absence; the context rules are what withhold one the note contradicts. That is
why the `occurrence` row of a baseline run removes nothing.

`accounting.matching` reports the lexicon version, how many terms it holds, how
many claims the matcher emitted and how many terms it abstained on. The
identities of what ran are in `lineage.rules`.

### Replaying the same predictions

`--replay` scores the same predictions again with the pipeline stopped after
each stage in turn, and reports `found`, `items`, `wrong_items` and
`wrong_notes` at every cut under `accounting.replay`. Nothing about the inputs,
the gold or the predictions changes between cuts: only the stage the pipeline
stops after. The stages past a cut report `not_run` and pass on what the cut
left standing, so an ablation's final counts can be read beside the per-stage
consequences that explain them rather than inferred from them.

On the nine invented notes in `examples/baseline.jsonl` at threshold 0.70:

| Stopped after | Items found | Wrong items | Notes with a wrong draft |
| --- | ---: | ---: | ---: |
| `occurrence` | 5 of 7 | 8 | 5 |
| `context` | 4 of 7 | 1 | 1 |
| `kinds` | 4 of 7 | 0 | 0 |

The dictionary alone drafts eight wrong items: a delayed porridge, a retracted
rice and the separate later mention of that rice, another person's coffee, a
pet's water, two items inside a quoted instruction, and a tea towel. The
context stage prevents seven of those and costs one real item, a tea the writer
did have in a clause that also says they skipped breakfast. The kind stage
removes the tea towel. The threshold costs one further real item, a vague
`ache` the lexicon is only 0.60 confident in, and the matcher
abstained on one `ginger`, which is why `found` is 4 of 7 rather than 6.

### Where no rule evidence exists

A run scored `--stage filtered` reports what the scorer's own stages did and
nothing about what preceded them: `observations` is unavailable, so no
`understanding` is reported, and so are `context` and `kinds`. An item a filter
removed upstream appears only as `missed_items`, with no `correct_items_lost`
anywhere to explain it. That gap is the honest reading. The stage is the
caller's declaration, and the scorer cannot test it: a pass already pruned
upstream and handed over as `raw` would be graded as though the model itself
had produced exactly those observations. Only the baseline, which produces its
own predictions, has a stage the scorer derives rather than takes on trust.

**Bindings and privacy.** The accounting is bound to the same inputs and rules as
the metrics beside it: the same notes and prediction digests, the same
`filters.threshold`, the same `rules.*` identities, and the same `fingerprint`
over the whole report. It is aggregate only. No identifier, no note text and no
per-note trace enters it; per-note stage outcomes stay in the private review
queue, which `--review` writes outside the checkout.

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
The report is `schema_version` 6 and includes aggregate counts with their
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

`--stage` declares what the predictions are, `raw` or `filtered`, and `--build`
declares what artifact produced them: `native`, `onnx-fp32` or `onnx-int8`. The
two are independent, and the build is what decides the extra export and
quantization provenance a decision run must carry, independently of any
prediction filtering. See [stage accounting](#stage-accounting).

### Evidence by run type

`lineage.run_type` identifies the source of the predictions.
`lineage.evidence_version` identifies the evidence requirements, currently
version 1. The scorer records only the rule steps it ran locally.

| Run | `lineage.rules` holds |
| --- | --- |
| `rules`, stage `raw` | `version`, `matcher`, `lexicon`, `context`, `kinds` |
| `trained`, stage `raw` | `context`, `kinds` — the scorer applied these two |
| `trained`, stage `filtered` | `{}` |

For each local step the scorer computes a digest and checks the corresponding
`rules.<step>` in the sidecar. It also reports the baseline's lexicon version
directly from the code. For prefiltered predictions the producer supplies
`filters.context` and `filters.kinds`. The scorer can check the format of
these digests but cannot verify which filters ran upstream.

| Evidence | `rules` | `trained` |
| --- | --- | --- |
| `data_manifest.*`, `outputs.predictions`, `hardware` | Required | Required |
| `filters.threshold`, `filters.post_processing` | Required | Required |
| `rules.label_schema`, `rules.rule_set` | Required | Required |
| `rules.<step>` for each step the run executed | Required | Required |
| `filters.context`, `filters.kinds` | Inapplicable | Required when `filtered`, inapplicable when `raw` |
| `configuration.sha256` | Optional | Required |
| `checkpoint.*`, `tokenizer.*` | Inapplicable | Required |
| `epochs`, `configuration.seed`, `training.*`, `training_command` | Inapplicable | Required |
| `export.*`, `quantization.*` | Inapplicable | Required for a converted build |

A run type the project has no producer for yet is not in this table. An untuned
reference belongs to [issue 4](https://github.com/Rhovian/sym-model/issues/4)
and gets its row when that experiment exists, rather than ahead of it.

A sidecar can omit an inapplicable field or mark it `inapplicable`. Marking
a group covers all its fields, as in `"checkpoint": "inapplicable"` for a
rules-only baseline. Marking a required field this way leaves a gap. Supplying
a value for an inapplicable field creates a conflict and the scorer omits
that value from the published summary.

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

Likewise `filters.post_processing` names only the filters the scorer applies
before the rules, in the order the accounting records them: `confidence`,
`conflicts`, `occurrence`. Which rule identities a run carries beside them, and
which upstream filtering it declares instead, is
[the table above](#evidence-by-run-type).

| Declared field | Checked against |
| --- | --- |
| `data_manifest.notes` | SHA-256 of the notes actually scored |
| `outputs.predictions` | SHA-256 of the predictions actually scored |
| `data_manifest.split` | `dev`, the only split a research comparison scores |
| `configuration.seed` | One of the predeclared seeds, by its shape |
| `filters.threshold` | The `--threshold` the run was scored at |
| `filters.post_processing` | The confidence, conflict and occurrence order the scorer applies |
| `rules.label_schema`, `rules.rule_set` | The digests computed above |
| `rules.<step>` | The identity this run computed for that step, where it ran one |
| `filters.context`, `filters.kinds` | Digest format only, for prefiltered predictions |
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
are required for a converted build.

## Schema 6 and earlier records

Schema 6 applies [annotation policy 2.0.0](annotation.md#compatibility-and-migration).
It adds reasons for uncertain items and reviewed mistakes, a total for
confirmed false events, the number of notes receiving a draft and the
wrong-note rate among those notes. Rescore older inputs after reviewing
their labels. Identical predictions can now yield different counts.

Schema 5 replaced the `unfiltered_found`, `unfiltered_recall`,
`unfiltered_wrong_items` and `unfiltered_wrong_notes` metrics with the
`accounting` block, split `--stage` into a prediction stage, a `--build` and a
run type, and added the `rules.*` identities the scorer computes for the steps a
run executed here, beside the `filters.context` and `filters.kinds` an already
filtered pass still declares.

`python -m sym_model lineage` requires both records to use schema 6.
Read older records with their original checkout. When updating an older
sidecar, set `filters.post_processing` to
`["confidence", "conflicts", "occurrence"]` and declare the build separately
as `native`, `onnx-fp32` or `onnx-int8`. Keep upstream filter digests only
for prefiltered predictions. For raw runs, use the local rule digests listed
under [evidence by run type](#evidence-by-run-type).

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
private; [`examples/lineage.json`](../examples/lineage.json),
[`examples/baseline-lineage.json`](../examples/baseline-lineage.json) and
[`examples/raw-lineage.json`](../examples/raw-lineage.json) are invented, and
their bound digests are real so each fixture decision run can be reproduced: one
per report path, each carrying only the evidence its own run has.

What the scorer still cannot verify: the sidecar remains a declaration. The
checkpoint, tokenizer, manifest, configuration, export and quantization digests
are recorded as given, `export.runtime` and `quantization.method` are short
labels no check can confirm, and nothing here proves a checkpoint was trained on
the data the manifest names. See
[the experiment matrix](experiments.md) for what a cell holds constant before
any of this is recorded.
