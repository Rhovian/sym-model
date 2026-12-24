# Tokenizer and window contract

Every adapter turns an original note into windows, runs one forward pass per
window and reports mentions back in the note's own coordinates. This page is
the contract for [#22](https://github.com/Rhovian/sym-model/issues/22) and
[#27](https://github.com/Rhovian/sym-model/issues/27). The
[window module](../sym_model/windows.py) implements it and
[`examples/windows.json`](../examples/windows.json) is the shared fixture.

## Coordinates

Offsets are zero-based Python code point indices with an exclusive end, the
same system as [the protocol](protocol.md). Nothing is normalized, trimmed or
case-folded before offsets are computed: a window is a verbatim slice, and
`text[start:end]` is the quoted mention.

A consumer counting UTF-16 units must translate explicitly. The fixture carries
`code_points` and `utf16` lengths per note and a `utf16` pair per mention so the
app can check its own conversion. In `🌱 Tea, no Tea.` the first drink is
`[2, 5)` in code points and `[3, 6)` in UTF-16, because the seedling is one code
point and two UTF-16 units.

## Token budget

A window never spends its whole configured length on the note:

Two different things shrink a window, and they must not be conflated. The
**position limit** is inherited from the backbone and bounds the whole
sequence. The **schema size** is what this project spends inside that limit on
a serialized prompt, and it is ours to change.

| Candidate | Lock window | Declared positions | Declared in | Special | Schema | Note budget |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| fastino/gliner2-multi-v1 | 512 | 512 † | `encoder_config/config.json` | 2 | 10 ◊ | 500 ◊ |
| fastino/gliner2-base-v1 | 512 | 512 † | `encoder_config/config.json` | 2 | 10 ◊ | 500 ◊ |
| answerdotai/ModernBERT-base | 8,192 | 8,192 | `config.json` | 2 | 0 | 8,190 |
| jhu-clsp/ettin-encoder-150m | 8,192 | 7,999 ‡ | `config.json` | 2 | 0 | 7,997 |
| microsoft/deberta-v3-base | 512 | 512 | `config.json` | 2 | 0 | 510 |

Measured with `python -m sym_model tokenizers` at the pinned revisions.

◊ **Placeholder, and now measured against the real schema.** The schema column
is a placeholder prompt, `note >> symptom, food, drink, medication`, not
GLiNER2's real serialized schema. The 10 tokens and the 500-token note budget
beside them are this check's own placeholder and are left here unchanged, so
the figure #3 reported stays readable.

[#22](https://github.com/Rhovian/sym-model/issues/22) has since assembled the
real prompt with [versioned label descriptions](adapters.md#label-descriptions)
and measured what it costs. Both halves of the placeholder were wrong, in
opposite directions. GLiNER2 builds its own model input and converts that token
list to ids directly, so the tokenizer adds **no** `CLS` or `SEP` on that path
and the special-token cost is zero, not two. The prompt itself costs **71
tokens** on `gliner2-base-v1` and **89** on `gliner2-multi-v1` — the
multilingual vocabulary is less efficient on the same English descriptions —
leaving note budgets of **441** and **423** against the 500 above.

The two GLiNER2 rows in this table are therefore optimistic by 59 and 77
tokens, and so is `windows_over_budget` for those revisions, which is measured
against 500. Nothing is changed here: the release rules and the roster are not
this issue's to move, and the correction is recorded in
[the adapter contract](adapters.md#the-schema-really-costs-more-than-the-placeholder-said)
and [the evidence log](evidence.md) for #27 to act on. The taggers pay no schema
cost and add two specials, so their budgets are unaffected.

† **Inherited, not declared by GLiNER2.** Neither extractor `config.json` has a
position field. The 512 comes from the bundled `encoder_config/config.json`,
the backbone's own encoder config, which
[#21](https://github.com/Rhovian/sym-model/issues/21) agrees is the right
source. Neither backbone is pinned in [the lock](../models.lock.toml).

‡ The window is clamped to the smaller of the lock and the declared positions,
and nothing upstream enforces either number, so this clamp is the only thing
that truncates. See [the evidence log](evidence.md) for the reconciliation and
the measurements behind both footnotes. When no cached configuration declares a
count the lock is used and the report leaves `declared_positions` null, so an
unverified window is never reported as a confirmed one. A cached asset that
exists but cannot be read raises instead of being reported as absent.

## Windows

Sentences are packed greedily up to the budget. Consecutive windows repeat
their boundary sentence, so a mention near a break is seen whole at least once.
A window records the token count of the assembled slice, not the sum of its
sentences, because subword vocabularies merge across the seam.

**Fallback for an oversize sentence.** When one sentence alone exceeds the
budget, no sentence boundary can help. The sentence is cut on token boundaries
into pieces that together reach every character, and every piece is marked
`cut`. No text is dropped or truncated.

A piece after the first begins mid-word, and a SentencePiece model with
`add_dummy_prefix` prepends a marker to such a fragment, so a piece costs more
standing alone than it did inside the sentence. Slicing one tokenization of the
whole sentence therefore understates the pieces after the first: at a 6-token
budget that handed back a 7-token window on `gliner2-base-v1` and
`deberta-v3-base`. Boundaries now come from the remaining text's own encoding,
and `windows_over_budget` in the check pins this at zero for every revision. The
packing does not rely on a unit costing no more in company than alone: it
measures the assembled slice and shortens the pack until that measurement fits.

Consecutive pieces repeat up to `CUT_OVERLAP` tokens, capped at a quarter of
the window. A mention crossing a cut keeps at most that many tokens on the near
side, so one of at most `CUT_OVERLAP + 1` tokens is still seen whole inside a
single piece. The cap is what applies at a small budget: with `cut_overlap: 4`
in the fixture but a 6-token budget the repeat is 1 and the guarantee is 2.

**A longer mention can still straddle two pieces, and then no window contains
it.** `cut` on the window is the only signal a
consumer gets; [#22](https://github.com/Rhovian/sym-model/issues/22) must count
those windows rather than expect a per-mention report, which this module cannot
produce because it never sees the labels.

## Mapping back and removing duplicates

SentencePiece tokens carry the space before their word: ` tea` spans `[9, 13)`
in `I planned tea, …` while the word is `[10, 13)`. A token can equally trail
into punctuation, as ` Tea,` does. `locate()` therefore tightens both decoded
edges onto word characters — letters, digits, underscores and combining marks,
`records.word` — instead of normalizing the text. Without that, a span like
`Tea,` is rejected by the reader and silently dropped and counted by
`read_predictions`. That is only the first of the reader's two span rules: it
also rejects a span that splits a word, which `locate` does **not** enforce,
because the cut path starts pieces mid-word by construction. A draft over
`punctuated` inside `unpunctuated` has word-character edges and is still
dropped and counted, so #22 must check that rule itself. A leading run of
spaces can leave the first character unreachable from any token, so never
assume token offsets cover the whole note.

Overlapping windows report the same mention twice. `records.merge` collapses
only identical `(kind, start, end, had)` claims, keeping the best score among
them. It sits beside the other mention-identity rules, and
[the scorer's deduplication stage](protocol.md#stage-accounting) calls the same
function, so one claim reported twice is one claim on either path.
Two windows can also *disagree* about one mention, and merging is not where that
is settled: a window that missed the negation context can be the confident one,
so neither confidence nor a preference for the positive claim is evidence.
Discarding either hit here would also make a note score differently from the way
the same hits score when they are supplied straight to the scorer. Both claims
therefore survive merging, and
[the scorer](protocol.md#metrics) resolves the conflict once, for both paths,
by withholding the mention and queueing it.

Occurrences stay separate: in `I planned tea, skipped it, then had tea` the
drink at `[10, 13)` is absent and the one at `[36, 39)` is present, and they
must survive as two items. A conflict is about identical offsets only, so a
repeated word at two offsets is never one.

Overlap alone does not prove a false event — in
`Tea, no chest pain.` a draft at `[14, 18)` overlaps the absent symptom at
`[8, 18)` without being the same mention, so it needs safety classification
rather than silent removal.

## Preparation and the offline path

```sh
uv run --locked --extra ml python -m sym_model prepare
uv run --locked --extra ml python -m sym_model tokenizers
```

`prepare` is the only networked step and caches tokenizer and configuration
assets at the pinned revisions. It fetches no weights. Every load resolves the
cache directory for the pinned revision and loads from that path: a repository
id is ambiguous, because `transformers` resolves a matching local directory
before the cache, so a checkout holding `answerdotai/ModernBERT-base/` could be
loaded while the report still named the lock's revision. The hub stores a
snapshot under the commit it came from, so the directory name is checked
against the lock. Every other call passes
`local_files_only=True`, which binds per call rather than at import, so the
offline path holds whatever imported `huggingface_hub` first — an
`HF_HUB_OFFLINE` environment variable would not, because the library reads it
into a module constant on import. Running `tokenizers` before `prepare` says
so instead of reporting a read error.

Pointing the library at an unreachable host is evidence for the cached path
rather than an assertion about it: `HF_ENDPOINT=http://127.0.0.1:1` in front of
`tokenizers` leaves every number below unchanged, so the check completes from
the cache alone. It does not prove nothing was attempted — a request that fails
and falls back to the cache looks the same from outside — and `prepare` still
needs the network on a cold cache. The per-call `local_files_only=True` flags
are the mechanism; this is the end-to-end check on top of them.

All five pinned tokenizers load offline as fast tokenizers. The fixture holds
14 mentions; each is recovered at both the real budget and the fixture's small
budget, so `unrecovered` is 0 per revision. The default test suite runs neither
command: the check is opt-in behind `SYM_TOKENIZER_CHECK=1`.

The fixture notes cover the inputs this contract was built for: a seedling and
`Tea` twice for Unicode and case, `tea` absent then present for a repeated word,
`green tea` absent then present behind two leading spaces for a repeated
*phrase*, two mentions that overlap without being the same mention, a
punctuated sentence sequence for window overlap, and one unpunctuated sentence
longer than its window for the cut path. The `leading` note also carries
`unreachable`, the half-open span of code points no token reaches once both
edges are tightened, which is `[0, 2)` there: its two leading spaces.

## Release gate

`check` returns `release_blocked`, a list of reasons this revision cannot ship.
An empty list is the only pass, so
[#27](https://github.com/Rhovian/sym-model/issues/27) reads a verdict instead of
re-deriving one from the fields beside it. **An empty list is not release
readiness and not approval of any kind.** It means these checks found nothing
over the six invented notes; a revision with nothing to compare against never
reaches the synthetic tie case at all. There is no accuracy, export or device
evidence behind any of it.

The gate refuses on absent evidence as well as on a mismatch, and it never exits
early on absence. A revision is blocked when no cached configuration declares a
position count, when any window exceeds its own budget, when a fixture mention
is recovered by no window, when the cache and the lock disagree about which
assets the revision ships, when a revision shipping `spm.model` has no parity
measured against it or disagrees with it, and when a revision shipping no
`tokenizer.json` has no reload measured, fails to reproduce the digest pinned
beside its revision, or changes ids, offsets or model input boundaries on
reload. A derived file that reproduces and reloads cleanly is still blocked on
the last reason: making it the release tokenizer is an owner decision.

### What the lock declares

Offline, an absent file cannot be told from a partial cache. Reading absence as
"this revision ships none" meant a snapshot holding the fast JSON and configs
but no cached `spm.model` skipped the comparison it was meant to fail, and the
reference came back clean. The packaging fact is therefore declared as
`tokenizer_assets` beside each revision in [the lock](../models.lock.toml), and
the check compares the cache with that declaration in both directions: a
declared asset the cache lacks and a cached asset the lock does not declare are
each a fault. Every path is resolved once, into one inventory, before the
tokenizer is loaded, and that inventory is what the report describes. Resolving
an asset twice let a `prepare` land in between, so a report could call a file
missing and still measure it.

The binding stops there. The loader is given the snapshot *directory*, not the
captured file list, so a `prepare` that adds a file between the resolution and
the load can leave the loader using it while the report calls it missing. That
inconsistency is conservative — the missing asset blocks the revision either
way — but it is not excluded.

### Comparing two tokenizations

Both sides are already in this project's coordinates:
`SentencePieceProcessor.encode(text, return_type="offset_mapping")` returns
`ids`, `pieces` and `offsets`, and those offsets are code point indices for a
string input, verified against the pinned models.

The comparison is positionwise on ids and on **raw** offsets. An earlier version
of this page reported a second, tightened projection beside the raw one, meant
to separate a span that moved around the same word from one that quotes a
different word. It could not actually tell those apart — a marker covering the
seedling and a marker covering nothing both tighten away, and so do two
different punctuation spans — so it is gone, and the gate reports one offset
fault. The concrete classes are described below, where they can be read against
the cases that produced them.

### Deriving the converted file

A revision shipping `spm.model` and no `tokenizer.json` has one built on every
load, so the file a release would ship does not exist until it is saved.
`tokenizers` writes the whole tokenizer — the configuration decides the special
tokens that bound a model input — into a directory that lives only for that
call, takes the digest there and reloads from there. The pinned inputs give the
same bytes every time, so the digest records the conversion and not one run of
it. For `deberta-v3-base` at the pinned revision:

| Bytes | sha256 |
| --- | --- |
| source `spm.model` | `c679fbf93643d19aab7ee10c0b99e460bdbc02fedf34b92b05af343b4af586fd` |
| derived `tokenizer.json` | `d3695f9463e53c746f18ac0595aa67a74db7b6468f717744fb6e4bedd4dca580` |

The derived digest is pinned as `tokenizer_json_sha256` beside that revision in
the lock. It records which conversion was verified; it is not approval to ship
it, and the revision itself is unchanged.

**Nothing is published.** #3 needs a reproducible conversion, a pinned digest
and a comparison against the exact reloaded files. Handing consumers a
persistent bundle is [#27](https://github.com/Rhovian/sym-model/issues/27), and
an earlier version of this check wrote one into `artifacts/` before the digest
and reload had been compared, so a failed verification could overwrite bytes
that had passed. A temporary directory removes the publication, the overwrite
and every question about two calls sharing a path.

### Measured at the pinned revisions

`uv run --locked --extra ml python -m sym_model tokenizers`. Every row reports
`windows_over_budget` 0 and `unrecovered` 0 over the six fixture notes at two
budgets each. The parity columns cover seven cases — those six notes plus 30
repeated `a`s — and apply only to the three revisions that bundle a
SentencePiece model. The two tagger rows have nothing to compare against, so
they encode no parity cases at all, the tie included; they are window and
offset evidence over the six notes and nothing more.

| Candidate | Ships | Same count | Same ids | Same offsets | Blocked |
| --- | --- | ---: | ---: | ---: | --- |
| fastino/gliner2-multi-v1 | JSON + model | 7 | 7 | 4 | offsets |
| fastino/gliner2-base-v1 | JSON + model | 7 | 6 | 4 | ids, offsets |
| answerdotai/ModernBERT-base | JSON | — | — | — | — |
| jhu-clsp/ettin-encoder-150m | JSON | — | — | — | — |
| microsoft/deberta-v3-base | model | 7 | 6 | 4 | ids, offsets, owner approval |

Three of the seven cases differ, for all three of those rows:

- `🌱 Tea, no Tea.` — the fast tokenizer gives the dummy prefix `[0, 1)`, the
  span the following token also covers, where the model reports it zero width.
  Nothing about whitespace moves here; the marker simply covers a character.
- `  I skipped green tea, …` — the first token starts at `1` against the model's
  `2`, so one of the two leading spaces is attributed differently.
- the 30 repeated `a`s, where the unigram costs tie. `gliner2-base-v1` and
  `deberta-v3-base` segment it differently: the fast tokenizer gives
  `▁a aa aaaaaaaaa aaaaaaaaa aaaaaaaaa` where the model gives
  `▁a aaaaaaaaa aaaaaaaaa aa aaaaaaaaa`, five tokens and the same coverage
  either way, so budgets are safe but the ids and offsets differ.
  `gliner2-multi-v1` segments it identically and agrees on every id; its
  divergence is the marker again, at position 0.

Only the third changes which token carries which id. An earlier version of this
page claimed the tie was the only divergence anywhere, which came from dropping
empty positions before comparing and hid the first two.

For `deberta-v3-base` the derived file reproduces the pinned digest and reloads
with the same ids and raw offsets on all seven cases, **in both modes**: with
special tokens and without. Offsets are requested in both, because a reload can
return the same CLS, token and SEP ids while moving a span only where the
specials are present. It reports the same two specials to add.

That the reload really reads the derived file is structural — the call is made
with the temporary directory — and an earlier version of this check tried to
prove it by comparing two directory names, which observed nothing about the
tokenizer that was loaded. What is shown instead is that the comparison has
power, on one input and in each direction in turn. Wrapping the reload so a
single span moves **only** where the special tokens are present, every id left
alone, drops the bounded agreement to 0 of 1 while the unbounded stays at 1 of
1; wrapping it so a single id changes **only** where they are absent, every span
left alone, does the reverse. Comparing ids alone, comparing offsets alone,
encoding without specials in both modes, or handing back the original tokenizer
each score full agreement in one of those runs and so fail it. The digest of the
file the reload was built from is taken while that directory still exists and
compared with the digest reported, so a second load of the cache is not the
same measurement. That is what "the conversion is reproducible" means here and no more:
not an accuracy, export or device result, and not approval to ship.

## Unresolved

- **Ettin positions.** Lock 8,192, checkpoint 7,999; the window code uses
  7,999 and the budget is 7,997. Reconciled with
  [#21](https://github.com/Rhovian/sym-model/issues/21) and recorded with its
  root cause in [the evidence log](evidence.md). The lock is unchanged and
  changing it is the owner's call.
- **GLiNER2 schema size.** The 10-token prompt above is a placeholder, so both
  GLiNER2 note budgets are provisional until the real schema is fixed.
- **DeBERTa tokenizer packaging.** The pinned revision ships `spm.model` and
  `tokenizer_config.json` but no `tokenizer.json` or `special_tokens_map.json`.
  The technical half is settled: the conversion is derived offline from the
  pinned `spm.model`, reproduces the digest pinned beside its revision, and
  reloads with the same ids, raw offsets and special-token boundaries as the
  evaluation path on all seven cases. What remains is a decision. Shipping a
  derived file as the release tokenizer, and digesting it in the lock as the
  file a candidate is scored with, is the owner's call, and
  [#27](https://github.com/Rhovian/sym-model/issues/27) cannot accept a DeBERTa
  build before it. The tie divergence against `spm.model` also still stands.
- **Where the bundled `spm.model` is authoritative.** All three revisions that
  ship one disagree with it, and the shipped or derived `tokenizer.json` is what
  actually loads and what a release would digest. Whether a bundled `spm.model`
  should be treated as vestigial once a `tokenizer.json` loads, and whether a
  marker or leading-space span should gate as hard as a different segmentation,
  are both open and belong to the owner. The gate does not grade them; the
  three divergent cases are recorded above so the decision can rest on them.
- **Sentence splitting** is punctuation and newline based. Abbreviations and
  writing systems without spacing punctuation are untested beyond the fixture.
