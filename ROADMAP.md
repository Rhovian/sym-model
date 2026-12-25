# Research roadmap

The [outcome tracker](https://github.com/Rhovian/sym-model/issues/8) groups
related issues by the result they need to demonstrate. No candidate has been
selected.

The [annotation policy](docs/annotation.md) defines the labels this work
assumes and how they project onto both model families. The
[experiment matrix](docs/experiments.md) fixes the comparison before any
candidate has a score, and [the protocol](docs/protocol.md#run-lineage) records
the lineage behind each run.

The first experiment uses fictional notes in English. We use generated
notes for training and development and reserve all volunteer writing for
independent evaluation. Development can proceed while the custodian prepares
the human evaluation. See the [related studies](docs/related-work.md) and
the [draft writer instructions](docs/writer-prompt.txt).

## First comparison

Build the [rules baseline](https://github.com/Rhovian/sym-model/issues/24)
and [measure each step](https://github.com/Rhovian/sym-model/issues/32) together.
Run the actual matcher and filters on invented notes. Show which step prevented
a wrong draft or lost a correct item. Record the matcher, lexicon and rules
used for that run under [#37](https://github.com/Rhovian/sym-model/issues/37).
Add evidence for other run types as those experiments come online.

## Work that can proceed alongside the baseline

| Result | Issues | Evidence |
| --- | --- | --- |
| Calibrated labels and corpus plan | [15](https://github.com/Rhovian/sym-model/issues/15), [18](https://github.com/Rhovian/sym-model/issues/18) | Independent agreement, sources, rights and split design |
| Reproducible split freeze | [36](https://github.com/Rhovian/sym-model/issues/36), [1](https://github.com/Rhovian/sym-model/issues/1), [2](https://github.com/Rhovian/sym-model/issues/2) | Note identity and relationship coverage checked from duplicate audit through review and freeze |
| Offline adapters | [3](https://github.com/Rhovian/sym-model/issues/3), [22](https://github.com/Rhovian/sym-model/issues/22) | Tokenizer parity, original offsets, window boundaries, decoded output and the native-against-graph comparison on generated weights |
| Selection criteria | [17](https://github.com/Rhovian/sym-model/issues/17) | Owner-approved targets and no-go rule before tuning |

## From data to a release decision

1. Produce [development snapshots](https://github.com/Rhovian/sym-model/issues/19)
   under the approved corpus plan. The [independent custodian](https://github.com/Rhovian/sym-model/issues/20)
   prepares the sealed sets separately.
2. Compare the baseline and [untuned reference](https://github.com/Rhovian/sym-model/issues/4)
   on the same frozen dev notes. With approved targets, [compare trained candidates](https://github.com/Rhovian/sym-model/issues/5)
   and record the shortlist and rejected alternatives.
3. Measure [export and quantization](https://github.com/Rhovian/sym-model/issues/6),
   [device costs](https://github.com/Rhovian/sym-model/issues/25) and
   [consumer compatibility](https://github.com/Rhovian/sym-model/issues/27)
   on the same builds. Tooling can start on adapter fixtures.
4. [Freeze a decision](https://github.com/Rhovian/sym-model/issues/26).
   If no build qualifies, [record the no-go](https://github.com/Rhovian/sym-model/issues/28)
   without opening the tests. Otherwise, obtain authorization for
   [independent evaluation](https://github.com/Rhovian/sym-model/issues/7)
   before seeking release approval.

## Decisions still open

- Before generating notes, settle permitted sources and reuse rights.
  Before collecting volunteer writing, agree on oversight, consent, reuse,
  withdrawal and how contributors can return notes privately. Releasing
  material requires separate permission.
- Before training, approve the accuracy and resource targets, including
  the rule for improving on the reference, and the candidate roster and tuning
  budget the [matrix](docs/experiments.md) proposes.
- Before final evaluation, record the build and the rationale for choosing it.
- Before distribution, agree on hosting, license terms and release approval.

Keep training and evaluation separate. An issue describing a future release
does not authorize opening held-out files or publishing weights.
