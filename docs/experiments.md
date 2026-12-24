# Predeclared experiment matrix

**Status and scope** · Proposed research choices for
[issue 23](https://github.com/Rhovian/sym-model/issues/23), written on invented
fixtures before any candidate has a development score. Nothing here is a
measurement. Accuracy targets, the candidate roster and the product threshold
stay unapproved, and every comparison below runs on development data only.

Two questions get confused when a matrix is drawn after the scores arrive.

1. **Is an extractor useful at all?** The untuned reference answers this, with
   the same filters and the same slices, before any candidate is trained.
2. **Why does one configuration win?** Only a matrix fixed in advance answers
   this, because a factor added afterwards explains the winner by construction.

This document fixes the second. It is written against fixtures so the choices
cannot be fitted to a score that does not exist yet.

## Seeds and variability

| Role | Seed | Where it is used |
| --- | ---: | --- |
| Primary | 1729 | Every cell in the matrix. The project seed in [the lock](../models.lock.toml). |
| Finalist replicate | 2029 | Finalists only, after the primary sweep |
| Finalist replicate | 3511 | Finalists only, after the primary sweep |

The two replicate seeds are fixed here, before any score, and are never
reselected. A finalist is a configuration still in contention after the primary
sweep; which ones those are is a consequence of the sweep, not a choice.

All three are declared in code as `lineage.SEEDS`, so a decision run at 2029 or
3511 records without editing [the lock](../models.lock.toml), which keeps the
primary seed alone. A run declaring any other seed is refused, which is what
stops a quietly reseeded result from entering a comparison.

Reporting rules follow from the seeds:

- Report the **median and the full range** across the three seeds. A best-seed
  number is not reportable, and neither is a mean that hides the range.
- A gap smaller than the replicate range of either configuration is **not a
  difference**. Say so rather than ranking inside the noise.
- A cell measured at one seed is labelled single-seed. It may order a shortlist
  and may not support a decision.

## Training subsets

Nested subsets at **800, 2,000 and 5,000** examples, drawn once from the frozen
training split with the primary seed. Nesting is the point: the 800 are a prefix
of the 2,000 and the 2,000 of the 5,000, so a change along the curve is a change
in quantity and not in which examples were sampled. The subset identity is
recorded as a manifest digest, so a redrawn subset is a different experiment.

Rule for any larger run: it extends the same nested sequence at ×2.5, so the
next point is **12,500**; it is declared before it runs; and it reports the 5,000
point rebuilt from the same code at the same time. A larger run that cannot show
its matched 5,000 point does not enter a comparison, because otherwise a scaling
claim absorbs every code change made in between.

## Held constant

| Factor | Held constant across every cell |
| --- | --- |
| Data | Same frozen split, same nested subsets, same manifest digests |
| Dev criteria | Checkpoint by development loss; no checkpoint chosen on a metric |
| Tuning budget | Twelve configurations per cell, identical search space |
| Thresholds | The same declared grid on development predictions |
| Post-processing | Occurrence filter then confidence filter, in that order |
| Windows | Each candidate's own clamped budget from [the window contract](tokenization.md) |
| Labels | One annotation policy version and one label schema per sweep |
| Hardware | CPU only, recorded per run |

Varying only what the matrix names is what makes a cell comparable. A factor
that has to move mid-sweep ends the sweep and starts a new one.

## The matrix

| Factor | Levels |
| --- | --- |
| Candidate | The five pinned candidates, plus any admitted probe |
| Supervision | Positive-only, explicit absent-event (taggers only) |
| Subset | 800, 2,000, 5,000 |

Span models cannot represent an absent mention at all, so `span_targets` drops
them by construction and reports the dropped ranges beside the targets it kept. The supervision factor therefore has one level for the
GLiNER2 family and two for taggers: 3 taggers × 2 × 3 subsets plus 2 span models
× 1 × 3 subsets is 24 cells at the primary seed. A probe adds cells by its own
family, not a flat number: a tagger probe adds 2 arms × 3 subsets = 6 cells, a
span probe adds 3.

### Matched within-tagger supervision comparison

The supervision question is answered **inside one tagger**, never across
families. The pair shares the tagger, revision, subset, seed, tuning budget,
post-processing and label projection; the only difference is whether absent
mentions are supervised as `absent` states or dropped to `O`.

Both arms are compared at **matched error budgets**, not at each arm's own best
threshold:

- Choose thresholds on development predictions so both arms sit at the same
  wrong-note rate, then compare item recall.
- Repeat in the other direction: match item recall, then compare wrong-note
  rate.

Comparing each arm at its own operating point would report the thresholds, not
the supervision.

**The grid and the matching rule are fixed here, before any score**, because
dev counts are discrete and choosing the match afterwards can hand the
comparison to either arm.

The grid is `0.50` to `0.95` in steps of `0.01`, the same for every cell and
every arm. A threshold outside it is not reportable. Each arm's grid induces a
set of **achievable** dev operating points; matching happens on the realized
rate, never on the target, so both arms always sit at the *same* realized value.

One rule, stated once and applied in both directions. Let `A` and `B` be the
realized values one metric takes across the grid for the two arms, and
`C = A ∩ B` the values both arms can actually realize.

| Direction | Matched on | Pick from `C` |
| --- | --- | --- |
| Error budget | Wrong-note rate, then compare recall | The **largest** value at or below the target |
| Matched recall | Item recall, then compare wrong-note rate | The **smallest** value at or above the target |

- **Ties within an arm.** Where several thresholds realize the chosen value,
  take the lowest threshold. Lowest, not best, so the choice never depends on
  the metric being compared.
- **No match.** If `C` holds no non-trivial value on the required side of the
  target, the comparison at that budget is reported as **no match**, with each
  arm's nearest achievable values, and the arms are compared on their full
  trade-off curves instead. A nearest-achievable substitution is not permitted:
  it reintroduces the choice this rule exists to remove.
- Trivial operating points, where an arm abstains or drafts on everything, are
  excluded from `C` and reported separately.

Matching on `C` is what makes the two arms comparable. Selecting per arm against
the target alone would let one arm sit at 4 per cent and the other at 3 under a
5 per cent budget, which is two different experiments reported as one.

The numeric accuracy targets these budgets are eventually read against still
need owner approval. The grid and the rule do not.

## Metrics and comparisons

**Primary** · Wrong-note rate and item recall, always reported together and
never combined into one number. The
[threshold example](../README.md#try-the-scorer) is the reason: raising a
threshold removes a wrong draft and then removes a real item, and a single
scalar hides that trade.

**Secondary** · Long-note recall on the `ramble` slice, exact-note rate, the
four wrong-item reasons, and the
[stage accounting](protocol.md#stage-accounting) that says what each filter
prevented and what it cost. The scorer has no pass value and this document does
not add one.

**Understanding is not draft quality.** Every cell declares its prediction stage,
and a cell scored on the model's own observations reports what the model
understood before any rule ran, beside what each rule stage then prevented and
cost. A candidate that observes an item and loses it to a threshold is a
different result from one that never observed it, and only the first is a
filtering question. Selection still reads final draft quality.

Because the baseline and a raw model pass run the same context and kind rules,
the difference between those two cells is the model, not the post-processing.

**Paired comparisons** · Two configurations are compared on the same notes with
the same denominators, note by note. Report the **difference with its
interval**; two overlapping one-sample intervals are not a comparison.

Both primary metrics are tested **at the cluster level**. A note-level McNemar
test assumes independent pairs, which the clustering below says these notes are
not: one writer contributing many near-identical discordant notes would count
each as independent evidence and manufacture significance. So the wrong-note
difference is tested by a paired cluster bootstrap or a cluster-level
permutation test over the per-cluster discordance, exactly as the recall
difference is, and the number of clusters, not notes, is the effective sample
size that gets reported beside it.

### Challenge slices

Declared now, reported separately with their sizes, and never used for tuning.

| Slice | What it stresses |
| --- | --- |
| `ramble` | Long notes, window boundaries and cross-window mentions |
| Absent mentions | Negated and skipped items the writer did not have |
| Zero-positive notes | Notes where any confident draft is a wrong draft |
| Unfamiliar items | Items outside the reference's vocabulary |
| Boundary-adjacent | Emoji, combining marks and the reader's word-edge rule |
| Over-budget notes | Notes that exceed a candidate's clamped window |

### Uncertainty and correlated notes

Notes are not independent. Notes from one writer, or generated from one
template, share their errors, so resampling notes alone reports an interval that
is too narrow.

- Report **95% intervals from a cluster bootstrap**, resampling whole clusters
  with replacement, not individual notes.
- A cluster is the **writer** where the writer is known, otherwise the
  **template family**, and a note with neither known stands alone.
  [The primary sampling cluster](duplicates.md#the-primary-sampling-cluster)
  derives it from the declared relationships under
  [issue 36](https://github.com/Rhovian/sym-model/issues/36), so two runs cannot
  silently cluster differently: the number of clusters, the number of lone notes
  and the digest of the declarations are all published with the snapshot, and the
  per-note mapping stays private. A note standing alone is the optimistic
  reading, so report the lone-note count beside the interval.
- The paired bootstrap resamples the same clusters for both arms.

**Zero observed errors still carry risk.** Report a nonzero upper bound over
**clusters**, not notes. Forty clusters holding two hundred notes with no wrong
note are bounded at 7.2 per cent, not the 1.5 per cent that counting notes would
suggest, and never zero.

The reported bound is the **exact** one-sided 95 per cent binomial upper bound,
`1 - 0.05^(1/n)`, which solves `(1-p)^n = 0.05` and is finite and below 1 for
every positive cluster count. `3/n` is its large-`n` approximation and is quoted
only as that; at 40 clusters the two read 7.2 and 7.5 per cent, while at one or
two clusters `3/n` exceeds 100 per cent and the exact bound does not.

| Clusters | Exact bound | `3/n` |
| ---: | ---: | ---: |
| 1 | 95.0% | — |
| 2 | 77.6% | — |
| 10 | 25.9% | 30.0% |
| 40 | 7.2% | 7.5% |

An **uninformative** bound is not an **undefined** one, and the two are reported
differently. One cluster with no errors genuinely bounds the rate at 95 per
cent: report that number, flagged as uninformative, not a dash. Only an empty
slice has nothing to bound; report `null` there alongside the slice size, the
same way the scorer reports undefined recall. Treat anything under roughly ten
clusters as indicative.

Be exact about what that bounds. The 7.2 per cent above is a 95 per cent upper
bound on the **per-cluster rate**: the share of writers or template families
that would produce at least one wrong note, which is also the risk a *new*
writer from the
same population sees at least one. It is **not** a bound on the per-note wrong
draft rate, and it cannot be divided by the notes per cluster to get one. A
per-note bound needs the per-note denominator and the within-cluster
correlation, which forty clusters of zeros do not supply. A run reporting zero
wrong notes without the cluster bound, or reporting the cluster bound as if it
were a per-note rate, is incomplete evidence either way.

## Recording a cell

Every cell is an aggregate run record carrying its full lineage, so a result can
be traced to the exact code, inputs and rules behind it. The fields, the two
modes, the two prediction stages, the three builds and the run types are in
[the protocol](protocol.md#run-lineage). Exploratory cells may carry gaps and
say which. A cell that informs a decision runs with `--mode decision` from a
clean commit, which refuses to score at all while any required provenance is
missing or while the declared filters, rules, seed or output hashes contradict
the run actually being scored. The record publishes safe values only: free text
and unlisted keys are linked by digest, so the held-constant factors above are
checkable without any sidecar material reaching a public summary.

## Still open

- Accuracy and resource targets, the rule for beating the reference, and the
  roster. All owner decisions, unchanged by this document.
- Whether a proven false event blocks selection.
- Writer and template-family metadata has to exist in the data manifest before
  cluster resampling can run; without it only template clustering is available.
- Twelve tuning configurations is a declared budget, not a measured sufficient
  one. Revisit it once one cell has a dev score, and revise it for the whole
  sweep or not at all.
