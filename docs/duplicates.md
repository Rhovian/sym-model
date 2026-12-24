# Cross-split duplicate audit

`python -m sym_model.audit` compares labeled splits for duplication. It is a
separate entry point from the scorer, so an independent custodian can audit a
boundary without the development command line. The audit reads notes only
through `sym_model.records`, never predictions, and never prints note text.

The rules below are **working assumptions** for fixture work, not approved
policy. The five-word threshold comes from
[issue 1](https://github.com/Rhovian/sym-model/issues/1); the denominator,
normalization, degenerate-note rules and the identity and relationship
semantics of [issue 36](https://github.com/Rhovian/sym-model/issues/36) still
need owner confirmation.

## What identifies a note

Four things are routinely confused, and the audit keeps them apart.

| Term | What it is | Where it appears |
| --- | --- | --- |
| **Note id** | The note's identity, issued once by the corpus plan and never reused | The `id` field; never published |
| **Row location** | `(split name, line)`: where the note was found in one file | `--rows` diagnostics only |
| **Split role** | The role a snapshot assigns a file: `train`, `dev`, `test` | Split names in every report |
| **File revision** | The SHA-256 of the raw split bytes as read | `splits[].sha256`, the freeze binding |

- A note id is unique **within one file** by the reader's own contract, and must
  be unique **across the whole dataset** under this audit. Re-sorting a file
  moves every row location and renames nothing; re-saving it changes the
  revision and renames nothing; promoting a file from `dev` to `train` changes a
  role and renames nothing.
- A **membership names the intended note by id alone**, which is sound only
  while ids are dataset-unique. The reader cannot check that, because it sees
  one file at a time, so the audit checks it across the splits it is given.
- An id found in more than one audited split is reported as an `ambiguous`
  finding, with both row locations. It is either one note on both sides of a
  boundary or two notes issued one identity, and **nothing here can tell those
  apart**: the texts may differ, match, or paraphrase. Either way every join
  through that id names more than one note, so the audit refuses the join. The
  note joins no relation, counts as carrying no lineage, and the audit fails.
  Without that check, the invented case in issue 36 recurs: two unrelated notes
  sharing an id inherit one membership and manufacture a crossing.
- Identity is **not** derived from the text. Two notes with the same wording and
  different ids are two notes that leak; one note saved under two ids is two
  identities the audit cannot merge, and the exact-match check is what catches
  it.

## What counts as a duplicate

| Step | Rule |
| --- | --- |
| Normalization | NFKC, then casefold each run of word characters. Runs are joined with single spaces, so case, spacing and punctuation never decide a match. |
| Word character | `sym_model.records.word`: letters, digits, underscores and combining marks. The reader and the window code share it. |
| Shingle | Five consecutive normalized words. A note of `n` words has `n - 4` shingle positions. |
| Denominator | The **smaller** of the two notes' distinct shingle counts. Containment, not Jaccard: a held-out note copied inside a long training note scores 1.0 however much extra the training note carries. |
| Boundary | Containment **at or above 0.50** leaks. The boundary is inclusive. |
| Exact | Equal normalized text leaks as `exact` with overlap 1.0, whatever its length. |

### Short and repetitive notes

- A note with fewer than five normalized words has no shingle. It can only leak
  by exact match, and is counted in `short_notes` for its split.
- A note with **no words at all** after normalization — punctuation or symbols
  only — has no comparable content. Its overlap is **unavailable, not zero**: the
  audit skips every pair involving it rather than measuring one, because two
  different punctuation-only notes both normalize to the empty string and
  comparing them would report an exact duplicate of nothing. They are counted in
  `empty_notes`, a subset of `short_notes`, so a reviewer can see that the
  text-pair check covered neither note and that only declared relations do.
  A measured zero means both notes had words and shared none.
- Repeated wording collapses the distinct shingle set, so this rule is **not
  uniformly conservative**: it does not always read at or above an
  occurrence-weighted figure. Two notes sharing a long identical repeated run and
  diverging afterwards share most of their shingle *occurrences* but few
  *distinct* shingles. Measured on `"tea " * 9` plus differing one-word tails,
  distinct containment is 0.500 where occurrence-weighted containment is 0.833 —
  the pair still leaks at the 0.50 boundary, but only just. Whether to weight
  occurrences is an owner policy choice.
- Repetitive notes are still compared, not excluded. A note whose distinct
  shingles number fewer than half its shingle positions is counted in
  `repetitive_notes` so a reviewer can see why a pair matched or failed to.

### Relationship evidence

Overlap alone cannot find paraphrase leakage, so `--groups PATH` declares the
relations from [issue 18](https://github.com/Rhovian/sym-model/issues/18).

**Input convention.** One JSONL row per *declaration*, not per note. A row names
the note, the relation kind, and either the cluster `key` or the `state` that
says which information is absent:

```json
{"id":"train-1","relation":"author","key":"wren"}
{"id":"train-1","relation":"template","key":"breakfast"}
{"id":"train-2","relation":"author","state":"unknown"}
{"id":"train-2","relation":"template","key":"ginger"}
{"id":"train-2","relation":"pair","key":"ginger-tea"}
```

`sym_model/audit.py` holds this table as one mapping, in this order, and reads
required, repeatable and refused states from it; nothing else there carries the
vocabulary.

| Relation | Means | Required | Repeatable | States allowed |
| --- | --- | --- | --- | --- |
| `author` | The writer, human or otherwise | Yes | No | `unknown` |
| `template` | The template family a note was generated from | Yes | No | `unknown`, `inapplicable` |
| `lineage` | The generator and its configuration | No | No | `unknown`, `inapplicable` |
| `pair` | A minimal pair this note belongs to | No | Yes | `unknown`, `inapplicable` |

- **Required** means every audited note declares it, by key or by state. A note
  that declares neither is counted in `missing_required`, which keeps the gap
  visible to [issue 2](https://github.com/Rhovian/sym-model/issues/2) rather
  than failing the audit: missing evidence is not leakage.
- `unknown` says the relation applies and its value is not known. `inapplicable`
  says it does not apply: a hand-written note has no template family and no
  generator. **`author` refuses `inapplicable`**, because every note has an
  origin; at worst the writer is unknown.
- **Repeatable** relations may be declared more than once, because one note can
  pivot two minimal pairs. Declaring a single-valued relation twice, repeating a
  key within a repeatable one, or mixing a key and a state for one relation is a
  mistake and stops the audit.
- The **cluster is the pair `(relation, key)`**, so a `template` and an `author`
  sharing the local name `breakfast` are two clusters and never one. Nothing is
  parsed out of the key, and no prefix convention is needed any more.
- A declaration naming an id that no audited split carries is counted in
  `unmatched_declarations`. It is not an error — a grouping file may legitimately
  cover splits this run did not audit — but it is never clean evidence either,
  because an id typo looks exactly the same.

**Every relation is reported separately.** A cluster whose notes appear in more
than one split crosses as a `grouped` finding, with overlap `null`. Given
`train-1` sharing a template family with a dev note and an author with a third
split:

```json
{"id":"train-1","relation":"template","key":"breakfast"}
{"id":"train-1","relation":"author","key":"wren"}
{"id":"dev-1","relation":"template","key":"breakfast"}
{"id":"held-1","relation":"author","key":"wren"}
```

```json
"grouping": {"declared_notes": 3, "relations": 2, "crossing_relations": 2,
             "undeclared_notes": 0, "missing_required": 2,
             "unmatched_declarations": 0, "unknown_relations": 0,
             "inapplicable_relations": 0, "clusters": 2,
             "singleton_clusters": 0, "coverage": "partial", "sha256": "..."},
"findings": {"exact": 0, "overlap": 0, "grouped": 2, "ambiguous": 0, "findings": 2},
"locations": [
  {"kind": "grouped", "overlap": null,
   "rows": [{"split": "train", "line": 1}, {"split": "dev", "line": 1}]},
  {"kind": "grouped", "overlap": null,
   "rows": [{"split": "train", "line": 1}, {"split": "held", "line": 1}]}
]
```

The template crossing and the author crossing are both counted, even though the
three notes share no wording at all. `crossing_relations` counts relations, not
notes, so collapsing the two into one finding would hide that two independent
boundaries were breached. The same run reports `missing_required: 2`, because
the dev note declared no author and the held note no template: a crossing count
and a coverage count answer different questions, and both are published.

### Findings, coverage and what a clean audit does not prove

`findings` counts text pairs and crossings **separately** and labels the
combined total as `findings`, never as leaks:

| Counter | What one unit is |
| --- | --- |
| `exact` | One pair of notes with identical normalized text |
| `overlap` | One pair at or above the containment boundary |
| `grouped` | One declared relation present in more than one split |
| `ambiguous` | One note id found in more than one split |
| `findings` | The combined total of the above |

One `grouped` finding can span three rows: a template family with notes in
train, dev and test is one crossing with three row locations, not three
findings. Two relations spanning the same two rows are two findings with
identical row lists, because two boundaries were breached. Neither total is an
estimate of how many notes leaked.

`coverage` is the verdict issue 2 reads, and it is deliberately not derived from
the finding counts:

| `coverage` | When | Freeze |
| --- | --- | --- |
| absent | No `--groups` file at all: `grouping` is `null` | Blocked |
| `partial` | A required relation is missing, a declaration is unmatched, or an id is ambiguous | Blocked |
| `complete` | Every audited note declares every required relation, every declaration matched, and no id is ambiguous | Allowed |

**Zero findings is not complete coverage.** An audit over a grouping file that
declares nothing at all reports no crossings, because there was nothing to
cross. The three cases separate: absent declarations leave `grouping` null;
partial declarations report `missing_required` and `unmatched_declarations`
above zero with `coverage: partial`; complete declarations report both at zero.
A freeze therefore refuses a clean-looking audit whose evidence is merely
missing, and says which of the two it refused.

### The primary sampling cluster

[Issue 23](https://github.com/Rhovian/sym-model/issues/23) resamples **whole
clusters** for its intervals, so it needs one reproducible cluster per note,
while issue 1 keeps checking every relation a note declares. Both are served
from the same declarations: nothing is merged or discarded.

The primary cluster is the **first relation with a known key** in a fixed
precedence: `author`, then `template`, then `lineage`, then `pair`. A repeatable
relation contributes its lowest key, so no row or file order can change the
answer.

| Case | Declarations | Primary cluster |
| --- | --- | --- |
| Known writer | `author: wren`, `template: breakfast` | `author/wren` |
| Unknown writer, known template | `author: unknown`, `template: breakfast` | `template/breakfast` |
| Missing for both | `author: unknown`, `template: inapplicable` | The note alone |

This matches [the experiment matrix](experiments.md#uncertainty-and-correlated-notes):
the writer where the writer is known, otherwise the template family. A note with
nothing known is its own cluster, counted in `singleton_clusters`, which is the
honest reading — it shares no declared dependency with anything — and also the
most optimistic one, since an undeclared shared writer would widen the interval.
`clusters` is the effective sample size a bootstrap should report: the committed
`examples/splits/` fixtures carry sixteen notes in **three** clusters, because
each split declares one author.

Precedence is a **choice, not a derivation**, and two parts of it are provisional:
a note's primary cluster need not contain every note it is correlated with — a
minimal pair by two different writers clusters by writer, and its partner sits in
another cluster — and the audit deliberately does not merge relations into
connected components, which would be wider and would no longer say which relation
crossed. Both remain owner decisions.

### Migrating a version 1 grouping file

Version 1 rows were `{"id", "group"}` with the relation kind carried by a naming
convention inside the key. They are **refused**, not reinterpreted:
`group line 1: version 1 membership row`. Migrate mechanically:

| Version 1 | Version 2 |
| --- | --- |
| `{"id":"t1","group":"template:breakfast"}` | `{"id":"t1","relation":"template","key":"breakfast"}` |
| `{"id":"t1","group":"author:wren"}` | `{"id":"t1","relation":"author","key":"wren"}` |
| `{"id":"t1","group":"pair-tea"}` with no prefix | Assign the relation deliberately; nothing infers it |
| A note with no row at all | Declare `author` and `template`, by key or state |

Precomputed connected components were an accepted version 1 alternative. They no
longer round-trip, because a component is not one of the four relation kinds.
Split them back into the relations they were built from, or declare the
component under the relation it actually tracks and say so in the evidence log.

`examples/audit/groups.jsonl` and `examples/splits/groups.jsonl` are the migrated
fixtures; `examples/splits/attestation.json` was regenerated from them, so its
counts are reproducible rather than asserted. Any manifest built from a version 1
attestation must be rebuilt: version 1 carried no identity finding and no
coverage verdict, so it cannot be read as evidence under this contract.

**What stays private.** Group keys can name a writer or a generator, and the
per-note mapping is the private part of the dataset. **No key and no id appears
in any output**, including the attestation and the manifest: those publish
counts, a coverage verdict and the SHA-256 of the grouping file as the versioned
reference. A reviewer needs the grouping file in hand to see which relation a
`grouped` finding came from.

**Limitations.**

- The audit checks only what is declared. A grouping file that silently omits
  authors declares them `unknown` or omits the rows: the first is honest and the
  second is counted, but neither recovers the missing relation.
- Relations are not transitive here. Two notes in different template families by
  the same author cross only if that author is declared on both.
- Nothing infers a relation. Paraphrase with no declared relation and under 0.50
  containment stays invisible to this check.
- An ambiguous id counts once however many splits carry it, because the count is
  over identities and the audit cannot say how many notes that id names.

## How a separate evaluator runs the check

Pass each split as `--split NAME=PATH`, at least twice. Names are short and
lowercase and appear in the output in place of paths.

```sh
uv run --locked python -m sym_model.audit \
  --split train=examples/audit/train.jsonl \
  --split dev=examples/audit/dev.jsonl \
  --groups examples/audit/groups.jsonl \
  --rows --attest /tmp/sym-audit.json
```

The invented example above is clean and exits 0. Every unordered pair of splits
is compared, so a third `--split held=...` also checks it against both others.

- Exit status is **1 while any finding remains**, including an ambiguous id, and
  0 on a clean audit. Unreadable input exits 2 with a safe message. A clean exit
  is not a complete-coverage verdict: read `grouping.coverage` for that.
- Standard output is the aggregate report: per-split note, short, empty and
  repetitive counts, raw-byte SHA-256 digests, relationship evidence and finding
  counts.
- `--rows` adds a `locations` array of split names and **line numbers only**, one
  entry per finding rather than per pair of rows, since one crossing relation can
  span three splits. A line number names no writer, id or text. Keep row
  references for diagnostics; they are not part of a freeze record.
- `--attest PATH` writes the freeze record described below. It refuses to
  overwrite an existing file. It requires `--groups`, because a freeze needs
  relationship evidence rather than an overlap heuristic alone.

Keep held-out splits in a separately controlled environment. Running the audit
there means the training process never opens those files; publish the
attestation and aggregate report, not the inputs or row references.

## The attestation a freeze consumes

[Issue 2](https://github.com/Rhovian/sym-model/issues/2) blocks a freeze on this
record. It is `attestation_version` 2 and holds no ids, keys, paths, text or row
references:

```json
{
  "attestation_version": 2,
  "check": "cross_split_duplicates",
  "created_at": "2026-12-24T00:00:00+00:00",
  "source_revision": null,
  "normalization": "nfkc-casefold-word-runs",
  "shingle_words": 5,
  "denominator": "min_distinct_shingles",
  "threshold": 0.5,
  "splits": [{"name": "train", "notes": 3, "sha256": "..."},
             {"name": "dev", "notes": 2, "sha256": "..."}],
  "grouping": {"sha256": "...", "declared_notes": 5, "relations": 7,
               "crossing_relations": 0, "undeclared_notes": 0,
               "missing_required": 0, "unmatched_declarations": 0,
               "unknown_relations": 2, "inapplicable_relations": 1,
               "clusters": 4, "singleton_clusters": 1, "coverage": "complete"},
  "findings": {"exact": 0, "overlap": 0, "grouped": 0, "ambiguous": 0, "findings": 0},
  "status": "clean"
}
```

Those grouping counts are the output over `examples/audit/`: five notes, seven
relations, four primary clusters of which one is a lone note whose writer is
unknown and whose template is inapplicable. `declared_notes` counts distinct
note ids in the grouping file, `relations` counts distinct `(relation, key)`
clusters present in the audited splits, and `crossing_relations` counts those
spanning more than one split. `splits[].sha256` is the SHA-256 of the raw split
bytes as read, so a snapshot can bind the audit to the exact files it covered. A
dirty or unavailable checkout yields a null `source_revision`, as elsewhere in
the project.

A freeze should block while any of these hold:

- `status` is not `"clean"`, or any `findings` count is above zero, which
  includes an `ambiguous` note id.
- `grouping` is absent, `grouping.coverage` is not `"complete"`, or
  `grouping.missing_required` is above zero.
- A `splits[].sha256` disagrees with the manifest digest for that split.
- `splits` omits any split the freeze covers. A clean record proves only that the
  splits it names were compared with each other; two of three intended splits
  attesting clean says nothing about the third. Check coverage and count, not
  just status.
- `shingle_words`, `denominator`, `threshold` or `normalization` differ from the
  values the owner approved.

`sym_model/freeze.py` holds those checks, and
[the snapshot document](snapshots.md#the-duplicate-audit-attestation) names each
blocker they produce.
