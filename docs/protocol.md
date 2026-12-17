# Development evaluation protocol

This is the working contract for invented fixtures and dev predictions.
Final acceptance criteria require owner approval before training.

## Inputs

Use UTF-8 JSON Lines with one record per line. Each note has a unique
nonblank string `id`, a nonblank `category`, the original nonblank `text`
(up to 4,000 Unicode code points) and a `spans` array. Use `ramble` for the
long-note slice. Label every mention, including skipped and negated items.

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
4. Count drafts on notes with zero positives. Separately count wrong drafts
   at the exact boundaries of labeled negative mentions, even if the kind
   differs. That diagnostic misses partial overlaps and unlabeled events.
   Final review must account for every wrong item.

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
The report includes aggregate counts, timestamp, platform, Python version,
project seed, threshold, candidate revision and SHA-256 values of both inputs
and lockfiles. A dirty or unavailable checkout yields a null source revision.
Record comparisons from a clean commit. The candidate name declares the
source of supplied predictions. The scorer cannot verify training provenance.

For a model run, retain checkpoint, tokenizer, rules and data hashes, the
training command, hardware and per-epoch results alongside the report in
private storage. Follow [the evidence guide](evidence.md) for the public summary.
