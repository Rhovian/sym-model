# Cross-split duplicate audit

`python -m sym_model.audit` compares labeled splits for duplication. It is a
separate entry point from the scorer, so an independent custodian can audit a
boundary without the development command line. The audit reads notes only
through `sym_model.records`, never predictions, and never prints note text.

The rules below are **working assumptions** for fixture work, not approved
policy. The five-word threshold comes from
[issue 1](https://github.com/Rhovian/sym-model/issues/1); the denominator,
normalization and degenerate-note rules still need owner confirmation.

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

### Grouping evidence

Overlap alone cannot find paraphrase leakage, so `--groups PATH` declares the
relations from [issue 18](https://github.com/Rhovian/sym-model/issues/18):
minimal pairs, template families, and author or generator lineage.

**Input convention.** One JSONL row per *membership*, not per note:

```json
{"id":"train-1","group":"template:breakfast"}
{"id":"train-1","group":"author:wren"}
{"id":"dev-1","group":"template:plain-rice"}
{"id":"dev-1","group":"author:lark"}
```

A note joins every group it is declared in, so **repeating an id is how a second
relation is declared** and all applicable relationships are retained. A note with
a template family, an author and a generator lineage gets three rows and all
three are checked independently. Repeating the same `(id, group)` pair is a
mistake and stops the audit. Both fields are required and nonblank.

Namespacing the key by relation kind (`template:`, `author:`, `pair:`,
`lineage:`) keeps a report readable. That prefix is a **convention only**: the
audit treats the whole key as an opaque string and never parses or requires it.

**Every relation is reported separately.** A group whose notes appear in more
than one split leaks as `grouped`, with overlap `null`. One note that crosses on
two different relations produces two leaks. Given `train-1` sharing
`template:breakfast` with a dev note and `author:wren` with a third split:

```json
{"id":"train-1","group":"template:breakfast"}
{"id":"train-1","group":"author:wren"}
{"id":"dev-1","group":"template:breakfast"}
{"id":"held-1","group":"author:wren"}
```

```json
"leaks": {"exact": 0, "overlap": 0, "grouped": 2, "pairs": 2},
"pairs": [
  {"kind": "grouped", "overlap": null,
   "rows": [{"split": "train", "line": 1}, {"split": "dev", "line": 1}]},
  {"kind": "grouped", "overlap": null,
   "rows": [{"split": "train", "line": 1}, {"split": "held", "line": 1}]}
]
```

The template crossing and the author crossing are both counted, even though the
three notes share no wording at all. `crossing_groups` counts relations, not
notes, so collapsing the two into one finding would hide that two independent
boundaries were breached.

**Precomputed connected components** are an accepted alternative: emit one row
per note whose key names the component. It is lossier and should be declared as
such, because merging a template family with an author lineage reports a single
crossing and no longer says which relation crossed. Prefer one row per relation.

**Limitations.**

- The audit checks only what is declared. `ungrouped_notes` counts audited notes
  with no declared lineage; it is freeze-blocking rather than audit-failing, so a
  grouping file that silently omits authors yields a clean-looking audit.
- Group keys may themselves identify a writer or generator, so **no key appears
  in any output**, including the attestation. Findings are split names and line
  numbers only, which means a reviewer needs the grouping file in hand to see
  which relation a `grouped` finding came from.
- Groups are matched by note `id`. An id that changes between the grouping file
  and the split is counted as ungrouped, not as an error.
- Relations are not transitive here. Two notes in different template families by
  the same author cross only if that author is declared on both.
- Nothing infers a relation. Paraphrase with no declared grouping and under
  0.50 containment stays invisible to this check.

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

- Exit status is **1 while any leak remains** and 0 on a clean audit. Unreadable
  input exits 2 with a safe message.
- Standard output is the aggregate report: per-split note, short and repetitive
  counts, raw-byte SHA-256 digests, grouping evidence and leak counts.
- `--rows` adds a `pairs` array of split names and **line numbers only**. A line
  number names no writer, id or text. Keep row references for diagnostics; they
  are not part of a freeze record.
- `--attest PATH` writes the freeze record described below. It refuses to
  overwrite an existing file. It requires `--groups`, because a freeze needs
  lineage evidence rather than an overlap heuristic alone.

Keep held-out splits in a separately controlled environment. Running the audit
there means the training process never opens those files; publish the
attestation and aggregate report, not the inputs or row references.

## The attestation a freeze consumes

[Issue 2](https://github.com/Rhovian/sym-model/issues/2) blocks a freeze on this
record. It is `attestation_version` 1 and holds no ids, paths, text or row
references:

```json
{
  "attestation_version": 1,
  "check": "cross_split_duplicates",
  "created_at": "2026-12-22T00:00:00+00:00",
  "source_revision": null,
  "normalization": "nfkc-casefold-word-runs",
  "shingle_words": 5,
  "denominator": "min_distinct_shingles",
  "threshold": 0.5,
  "splits": [{"name": "train", "notes": 3, "sha256": "..."},
             {"name": "dev", "notes": 2, "sha256": "..."}],
  "grouping": {"sha256": "...", "declared_notes": 5, "groups": 7,
               "crossing_groups": 0, "ungrouped_notes": 0},
  "leaks": {"exact": 0, "overlap": 0, "grouped": 0, "pairs": 0},
  "status": "clean"
}
```

`declared_notes` counts distinct note ids, `groups` counts distinct relations
present in the audited splits and `crossing_groups` counts those that span more
than one split; the five invented example notes above carry seven relations.
`splits[].sha256` is the SHA-256 of the raw split bytes as read, so a snapshot
can bind the audit to the exact files it covered. A dirty or unavailable
checkout yields a null `source_revision`, as elsewhere in the project.

A freeze should block while any of these hold:

- `status` is not `"clean"`, or any `leaks` count is above zero.
- `grouping` is absent, or `grouping.ungrouped_notes` is above zero.
- A `splits[].sha256` disagrees with the manifest digest for that split.
- `splits` omits any split the freeze covers. A clean record proves only that the
  splits it names were compared with each other; two of three intended splits
  attesting clean says nothing about the third. Check coverage and count, not
  just status.
- `shingle_words`, `denominator`, `threshold` or `normalization` differ from the
  values the owner approved.
