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
`lengths` per note and a `utf16` pair per mention so the app can check its own
conversion. In `🌱 Tea, no Tea.` the first drink is `[2, 5)` in code points and
`[3, 6)` in UTF-16, because the seedling is one code point and two UTF-16 units.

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

◊ **Provisional.** The schema column is a placeholder prompt, `note >> symptom,
food, drink, medication`, not GLiNER2's real serialized schema, which is not
available here. The 10 tokens and therefore the 500-token note budget are
provisional for both GLiNER2 rows and will move when the real schema and label
descriptions are fixed. The taggers pay no schema cost, so their budgets are
not provisional. Choosing the actual schema stays open.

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
and `windows_over_budget` in the check pins this at zero for every revision.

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
assets at the pinned revisions. It fetches no weights. Every other call passes
`local_files_only=True`, which binds per call rather than at import, so the
offline path holds whatever imported `huggingface_hub` first — an
`HF_HUB_OFFLINE` environment variable would not, because the library reads it
into a module constant on import. Running `tokenizers` before `prepare` says
so instead of reporting a read error.

All five pinned tokenizers load offline as fast tokenizers. The fixture holds
12 mentions; each is recovered at both the real budget and the fixture's small
budget, so `unrecovered` is 0 per revision. The default test suite runs neither
command: the check is opt-in behind `SYM_TOKENIZER_CHECK=1`.

## Unresolved

- **Ettin positions.** Lock 8,192, checkpoint 7,999; the window code uses
  7,999 and the budget is 7,997. Reconciled with
  [#21](https://github.com/Rhovian/sym-model/issues/21) and recorded with its
  root cause in [the evidence log](evidence.md). The lock is unchanged and
  changing it is the owner's call.
- **GLiNER2 schema size.** The 10-token prompt above is a placeholder, so both
  GLiNER2 note budgets are provisional until the real schema is fixed.
- **DeBERTa tokenizer packaging.** The pinned revision ships `spm.model` and
  `tokenizer_config.json` but no `tokenizer.json` or `special_tokens_map.json`,
  so `transformers` converts the SentencePiece model at load time. Against the
  pinned `spm.model` the conversion agrees on token counts in every case but
  differs on piece identity for long runs of one repeated character, where the
  unigram costs tie. Counts match, so budgets are safe; identifiers do not, so
  a release must ship the converted `tokenizer.json` and be scored with that
  exact file. [#27](https://github.com/Rhovian/sym-model/issues/27) should not
  accept a DeBERTa build until that file is pinned and digested.
- **Sentence splitting** is punctuation and newline based. Abbreviations and
  writing systems without spacing punctuation are untested beyond the fixture.
