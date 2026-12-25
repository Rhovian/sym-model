# Review queues and split snapshots

Issue 2 turns validated files into auditable snapshots. Two steps: measure
independent re-labeling of a queue, then freeze the split bytes behind a
manifest once nothing is outstanding. Both run as their own module entry
points, so a split custodian needs neither the scorer nor
`python -m sym_model.audit`.

All examples below are invented. `examples/splits/` holds placeholder files, not
data: a real held-out split never enters this checkout, and dataset production
waits on the source and permission decisions in [the roadmap](../ROADMAP.md).

## Review policy

| Split | Queued for independent re-labeling |
| --- | --- |
| `train` | A seeded tenth, rounded up |
| `dev` | Every note |
| `test` | Every note |

Two annotators label the queue from [the policy](annotation.md) alone and save
their passes without reading each other's, exactly as the calibration section
there requires. Agreement is counted before any adjudication.

The sample is a tenth rounded up, stable for one split, seed and note set, and
returned in sorted order so nothing downstream inherits a draw order. A
different note set draws a different sample, which is why the freeze recomputes
the queue from the split being frozen rather than trusting the split's name.

```sh
uv run --locked python -m sym_model.review train examples/splits/train.jsonl \
  --template /outside/the/checkout/train-queue.jsonl
uv run --locked python -m sym_model.review train examples/splits/train.jsonl \
  --first /outside/the/checkout/pass-a.jsonl --second /outside/the/checkout/pass-b.jsonl
```

The report carries counts and digests. **Keep the passes themselves outside this
repository**: they name notes and offsets, like the private review queue in
[the protocol](protocol.md#metrics).

### A template is not a completed record

A queue row carries `id`, `category` and `text` and **no `spans` field at all**,
so a template is not a valid notes file. The reader refuses it. A reviewer
completes a row by adding `"spans": [...]`, empty or not.

Completion is therefore structural, not a digest comparison, and two cases
separate cleanly:

- A queued note **absent** from a pass is unreviewed and counts in
  `missing_rows`. A pass with no rows at all is a reviewer who completed none,
  and still produces a coverage report.
- A queued note **present** with an empty `spans` array is a completed
  annotation that found no mention. An all-empty pass is a real review result
  and does not block.

Reserializing a template changes its bytes but not its shape, so it is still
refused. Nothing here depends on bytes arriving intact.

### Evidence that two passes were two annotation acts

Two reviewers who agree on every mention submit **byte-identical files**. That
is what genuine agreement looks like, so neither a digest comparison nor a
difference count can tell it from one submission handed in twice. File hashes
cannot establish independence, and nothing the tool computes from the passes
alone can either.

A freeze therefore requires an **independence record** per split, supplied by the
split custodian:

```json
{
  "independence_version": 1,
  "split": "dev",
  "queue_sha256": "...",
  "custodian": "custodian-7",
  "acts": [{"act": "store/act-a", "pass_sha256": "..."},
           {"act": "store/act-b", "pass_sha256": "..."}],
  "attests": ["separate_annotators", "queue_issued_to_each_act", "no_shared_drafts"]
}
```

| Who | What they are responsible for |
| --- | --- |
| The tool | The record is version 1, names this split, carries exactly two acts with references and pass digests, binds to the **issued queue digest** and to the **digests of these two passes** in either order, names **two different acts**, and makes every required claim. The review command and the freeze run the same checks, as refusals and as gate blockers |
| The custodian | That those claims are *true*: that two annotators worked separately from the issued queue, saw no draft of each other's pass, and that each act reference resolves to a separate annotation act in the controlled store |

The custodian verifies and signs **before** the freeze, and can check the record
on its own first. That check runs the **same binding and reuse checks the freeze
does**, and refuses the record rather than printing it, so an exit 0 there is not
a shape check mistaken for a binding one. Pass digests are compared only when
both passes are supplied, since otherwise the command has none in hand:

```sh
uv run --locked python -m sym_model.review dev examples/splits/dev.jsonl \
  --first /outside/pass-a.jsonl --second /outside/pass-b.jsonl \
  --independence /outside/dev-acts.json
```

This separates the two rehearsals the issue asks for:

- **A reused submission.** One pass handed in twice carries one annotation act.
  The record can only name that act twice, and the freeze blocks as
  `reused_submission`. Fabricating a second reference is a false attestation by a
  named custodian, which is the point: the claim is now someone's signed
  statement rather than an inference from bytes.
- **Two independent submissions with identical labels.** Two acts, two
  references, the same pass digest twice. Nothing blocks, the agreement counts
  stand, and the trail records that two acts produced them. The committed
  `examples/splits/` fixtures are exactly this case.
- **Missing evidence.** No record for a split blocks as
  `independence_not_attested`, however clean the counts are. Absent evidence of
  independence is not evidence of independence.

**Reviewer identities stay private.** An act reference and a custodian reference
are opaque identifiers matching `[A-Za-z0-9][A-Za-z0-9._/-]{0,127}`, never names
and never prose. The manifest publishes the **number** of acts, the custodian
reference, the claims made and the digest of the record — never the act
references themselves, and never which annotator did what.

### What a review report carries

Six count fields come from
[the calibration report](annotation.md#calibration-and-agreement) and keep their
meaning, including the warning that they are **not a single denominator**. Three
more describe coverage of the queue: `queued`, `missing_rows` and `extra_rows`.

A report also declares its `schema_version` and `policy_version`, the split, and
digests of the split bytes, the issued queue, the agreed outcome and both
passes, each of which must look like a digest. The queue digest is recorded
rather than recomputed: it depends on the seed and the sampling rule, which the
report does not otherwise pin, so a review issued under an earlier seed would
otherwise pass as coverage of a different sample — most easily when both samples
carry no mentions and the agreed outcome is empty either way. The freeze
refuses a report on another schema or annotation policy, one whose counts
are not exactly those ten whole non-negative numbers, or one whose digests are
missing or malformed, and recomputes coverage rather than believing it:
`queued` must be the real queue size and `notes + missing_rows` must account for
it. A report cannot certify a comparison whose provenance it does not carry.

### The freeze binds to the reviewed labels

The queue omits labels, so two annotators can agree on a mention while the
frozen file carries a different one. The review report therefore also records
an **agreed outcome digest**: a canonical digest of every mention both passes
marked identically, over the queued notes. The freeze recomputes the same
digest from the frozen split and refuses a mismatch as `labels_not_reviewed`.
Note ids reach that digest and never the manifest.

A relabeled file whose `id`, `category` and `text` are untouched produces a
byte-identical queue, so this digest is the only thing that catches it. A review
also records the digest of the split bytes it read — the same bytes the queue
came from — so any byte edit, including whitespace or an unsampled training
note, blocks as `review_not_bound_to_these_files`. The outcome digest is what
still blocks when a reviewer re-ran against the changed file and the binding
therefore matches.

### Resolving a disagreement

A counted disagreement blocks until an adjudication settles it. The
adjudication is a completed pass over the whole queue, recorded as a resolution
**verified against the two passes the review compared**, so the trail
distinguishes what was independently agreed from what was actually adjudicated:

```sh
uv run --locked python -m sym_model.review test examples/splits/test.jsonl \
  --first /outside/pass-a.jsonl --second /outside/pass-b.jsonl \
  --resolve /outside/adjudicated.jsonl --report /outside/test-review.json \
  --evidence "controlled-store/adjudication-7"
```

The two original passes are required: the resolution is only trustworthy because
it recomputes the comparison the report claims.

An adjudication may decide any **mention** the two passes differed on, and
nothing else. Two protections hold it to that scope, both fail closed:

- It may **not** reopen a mention both passes already marked the same way, even
  on a note they also differed about — the mention, not the note, is the unit.
- It may **not** introduce a mention neither pass put forward. This keeps a
  wholly agreed note closed, including the common case where both reviewers
  agreed that a span is ignored text rather than a mention — see
  [annotation outcomes](annotation.md#what-a-passage-can-be) — so
  the note carries an agreed empty annotation.

### Counted disagreements are not adjudication decisions

The two numbers answer different questions and are published side by side: the
review report's counts describe **what the passes differed on**, and the
resolution's `resolved` describes **how many of those differences an adjudication
settled**. They are equal before the gate clears, and they are not the same
quantity.

The counts are per **mention**, from
[the calibration fields](annotation.md#calibration-and-agreement), and they are
**not a single denominator**:

| Case | Counted as | Why |
| --- | --- | --- |
| One disputed boundary, each pass cutting one span | `boundary_conflicts: 2` | Each pass contributes its own affected span; one dispute, two spans |
| One pass splits a mention the other kept whole | `boundary_conflicts: 3` | One span on one side, two on the other |
| Same range, one pass `drink` and the other `food`, and one `affirmed` where the other says `skipped` | `kind_conflicts: 1` | A kind mismatch takes precedence, so a simultaneous kind and occurrence dispute is **one** conflict, not two |
| Same range and kind, `planned` against `retracted` | `occurrence_conflicts: 1` | The whole claim is compared, so two different absences disagree |

A single boundary dispute therefore contributes two to a total that an
adjudication settles with **one** ruling, which is why `resolved` is compared
against the counted total rather than against a count of rulings, and why no
ratio should be computed from these fields. The per-mention detail — which spans
each reviewer cut where — stays in controlled storage; the manifest keeps the
counts, the pass digests and the agreed-outcome digest, which is enough to
reconcile the published totals against that private trail without reopening it.

`resolve` also refuses a resolution for a review with nothing to settle. An
adjudication that cannot settle a difference within that scope — re-cutting a
boundary across an agreed mention, for instance — needs a fresh independent
review round rather than a unilateral change. `reopened` and `added` are
published and pinned at zero: no ruling permits either, and the fields exist so
that any future change of policy is a recorded decision, not a silent one.

### When adjudication changes the split's labels

This is the ordinary case, and it needs a fixed order. The adjudicated labels
become the split, so every binding must be rebuilt over the final bytes:

1. Adjudicate, producing the final labels for the queued notes.
2. Write the final split file.
3. Regenerate the review report over **that file** with the two original
   passes. The queue is unchanged, so the counts and the agreed digest are the
   same; only the split-bytes digest moves.
4. Generate the resolution bound to that regenerated report.
5. Re-run `python -m sym_model.audit` over the final bytes for a fresh
   attestation.

Skipping step 3 leaves the old report bound to the pre-adjudication bytes, which
the freeze refuses as `review_not_bound_to_these_files`.

`evidence` is an opaque reference matching `[A-Za-z0-9][A-Za-z0-9._/-]{0,127}`,
so a published reference cannot carry prose or note text. **Who adjudicates, and
where the per-note adjudication detail lives, are deliberately not decided
here**; the resolution records only that a reference exists.

The manifest keeps the pre-reconciliation counts and the review, queue and
agreed digests beside the resolution, so a resolution can never replace what it
resolved. The resolution's `agreed_sha256` must equal the review's agreed
outcome, which is the digest of exactly the mentions it may not touch.

Annotation policy 1.1.0 digests the **claim**, meaning the subject and the
assertion, rather than the derived occurrence flag, so two passes differing only
in why an item was absent can no longer share an outcome. An outcome digest over
any mention at all changes, while one over an empty set of mentions stays as it
was and is therefore no evidence that a recorded report is current. A report or
resolution carrying the older `policy_version` is refused outright. Recompute a
review, a resolution and any manifest from the split and the passes they were
built from, because a frozen `agreed_outcome` from before this change cannot be
matched against a recomputation.

## Freezing

```sh
uv run --locked python -m sym_model.freeze \
  --split train=examples/splits/train.jsonl \
  --split dev=examples/splits/dev.jsonl \
  --split test=examples/splits/test.jsonl \
  --review train=/outside/train-review.json \
  --review dev=/outside/dev-review.json \
  --review test=/outside/test-review.json \
  --independence train=/outside/train-acts.json \
  --independence dev=/outside/dev-acts.json \
  --independence test=/outside/test-acts.json \
  --resolution test=/outside/test-resolution.json \
  --attestation examples/splits/attestation.json
```

Every split freezes together. `--review` and `--independence` name every split;
`--resolution` is optional and names only the splits that needed one. The
command exits 1 while the gate is `blocked` and prints the reasons. Blockers are
recomputed from the counts in each review report, so a report cannot assert its
own clearance.

| Blocked by | Meaning |
| --- | --- |
| `unreviewed_notes` | A queued note is missing from a pass |
| `notes_outside_the_queue` | A pass labeled a note the queue never asked for |
| `unresolved_disagreements` | A difference remains and no resolution settles it |
| `review_coverage_inconsistent` | The report's own counts do not account for the queue |
| `review_not_bound_to_these_files` | The review read other bytes than these |
| `labels_not_reviewed` | The frozen labels are not the labels review settled |
| `resolution_not_bound_to_this_review` | The resolution resolves another report |
| `resolution_leaves_disagreements` | It settles a different number than was counted |
| `resolution_reopened_agreed_labels` | It changed a mention both reviewers agreed on |
| `resolution_added_unreviewed_mentions` | It introduced a mention neither pass put forward |
| `independence_not_attested` | No custodian record ties these passes to two annotation acts |
| `independence_not_bound_to_this_queue` | The record names another split or another issued queue |
| `independence_not_bound_to_these_passes` | The record attests to other submissions than these |
| `reused_submission` | The record names one annotation act twice |
| `independence_claims_incomplete` | The custodian did not make every required claim |
| `duplicate_audit_not_clean` | Issue 1 reported a finding, including an ambiguous note id |
| `duplicate_audit_without_grouping_evidence` | The attestation carries no `grouping` object |
| `relationship_coverage_incomplete` | Issue 36's coverage is not `complete`, or a required relation is missing |
| `duplicate_audit_grouping_inconsistent` | A relation crosses splits, or none was found |
| `duplicate_audit_covers_other_notes` | `declared_notes` is not the frozen note total |
| `duplicate_audit_parameters_not_approved` | The audit ran under other settings |
| `duplicate_audit_not_bound_to_these_files` | A `splits[].sha256` is not the frozen digest |

### The duplicate audit attestation

The freeze requires a completed, clean `attestation_version` 2
`cross_split_duplicates` attestation from
[issue 1](https://github.com/Rhovian/sym-model/issues/1), bound to the exact
files being frozen by `splits[].sha256` and carrying the relationship evidence of
[issue 36](https://github.com/Rhovian/sym-model/issues/36). Its
normalization, shingle width, denominator and threshold are pinned in
`sym_model/freeze.py`; a rerun under other settings blocks rather than passes.

Absent evidence is not clean evidence. `findings` must carry exactly `exact`,
`overlap`, `grouped`, `ambiguous` and `findings`, and `grouping` exactly its
`sha256`, its `coverage` verdict and the ten counters
[the audit publishes](duplicates.md#the-attestation-a-freeze-consumes), all
whole and non-negative, with a real digest of the group file. A missing counter,
an extra one, an empty object, a crossing relation or a coverage verdict short of
`complete` is refused rather than read as zero.
`examples/splits/attestation.json` is the output of that audit over the committed
fixtures and `examples/splits/groups.jsonl`, so its counts are reproducible
rather than asserted. The audit status must be one of the contract's own values,
`clean` or `finding`, and the manifest republishes the audit parameters only when
they match the approved values, so an unapproved value is named by its blocker
and never echoed.

A version 1 attestation is refused outright rather than upgraded: it carried no
ambiguous-id finding and no coverage verdict, so nothing in it says whether the
notes it covered had sound identities or complete relationship evidence. Re-run
the audit over the final bytes and a version 2 grouping file, as
[the migration](duplicates.md#migrating-a-version-1-grouping-file) describes, and
rebuild any manifest that quoted the old record.

### The manifest

`--output PATH` writes the manifest to a new file. It is `schema_version` 2 and
carries per-split note counts and SHA-256 values, the review trail, the review
policy, the audit status, parameters, finding counts, relationship evidence and
attestation digest, the policy version, project seed, source revision, Python
and platform, the gate and its reasons. Each split's review trail holds the
pre-reconciliation counts, the review report, template and agreed outcome
digests, the independence summary, and the resolution if there was one. The
manifest carries **no note text, no ids, no group keys and no act references**,
so it is safe to publish.

Schema 1 manifests do not upgrade. They were built from a version 1 attestation
and without independence evidence, so rebuilding them means re-running the audit
and collecting the custodian's record for each split.

`sym_model.freeze.verify` recomputes the snapshot from supplied bytes. One
changed byte in any split invalidates it, even when the note count and the
labels are unchanged.

## Open, not decided here

1. **A tenth of training.** The fraction is the issue's proposal and has no
   owner approval. Review cost and the confidence the sample buys both move
   with it.
2. **Audit parameters.** The pinned normalization, five-word shingle,
   containment denominator and 0.5 threshold are issue 1's working
   assumptions, recorded as such in its own documentation.
3. **Who adjudicates, and where the trail lives.** The freeze requires that a
   resolution exist, is bound to its review and settles exactly what was
   counted. It deliberately does not name an adjudicator or a storage location.
   The independence record does name a custodian reference, and what that
   reference must resolve to — a person, a role, or a signing key — is equally
   open. What the custodian attests to is fixed; who may hold the role is not.
4. **Reopening an agreed mention, or adding an unreviewed one, stays refused.**
   No ruling permits either. The published `reopened` and `added` fields exist so
   that a future change of policy would be a recorded decision; permitting one
   would need a fresh independent review of whatever changed.
5. **Required relations and the primary cluster.** Issue 36's required relations,
   its `unknown` and `inapplicable` states and the cluster precedence are working
   assumptions. [The audit document](duplicates.md#the-primary-sampling-cluster)
   records what is provisional about each.
