# Research roadmap

The current checkout can validate invented notes, score supplied predictions
and exercise a tiny CPU classifier. The linked issues define the next work
and its acceptance tests. No candidate has been selected.

The [annotation policy](docs/annotation.md) defines the labels this work
assumes and how they project onto both model families. The
[experiment matrix](docs/experiments.md) fixes the comparison before any
candidate has a score, and [the protocol](docs/protocol.md#run-lineage) records
the lineage behind each run.

| Work | Start when | Evidence to keep |
| --- | --- | --- |
| [1 · Audit duplicates](https://github.com/Rhovian/sym-model/issues/1) | Now, with fixtures | Overlap definition, boundary tests and audit counts |
| [2 · Review labels and freeze splits](https://github.com/Rhovian/sym-model/issues/2) | Queue logic can start now. Freezing needs 1. | Review coverage, resolved differences and split hashes |
| [3 · Check tokenizers and windows](https://github.com/Rhovian/sym-model/issues/3) | Now, with fixtures | Offset round trips, overlap cases and runtime compatibility |
| [4 · Establish the reference](https://github.com/Rhovian/sym-model/issues/4) | Reviewed dev data and 3 | Untuned report with and without filters |
| [5 · Compare candidates](https://github.com/Rhovian/sym-model/issues/5) | Frozen data, 4 and approved targets | Dev results and rejected alternatives |
| [6 · Test export and quantization](https://github.com/Rhovian/sym-model/issues/6) | Start after 3, measure builds from 5 | Size, score differences, operator lists and accuracy changes |
| [7 · Evaluate and package](https://github.com/Rhovian/sym-model/issues/7) | Frozen decision from 5 and 6 | Independent results, device timings, manifest and model card |

## Decisions still open

- Before dataset production, agree on language coverage, permitted sources
  and the rights to use generated material.
- Before training, approve the accuracy and resource targets, including
  the rule for improving on the reference, and the candidate roster and tuning
  budget the [matrix](docs/experiments.md) proposes.
- Before final evaluation, record the build and the rationale for choosing it.
- Before distribution, agree on hosting, license terms and release approval.

Keep training and evaluation separate. An issue describing a future release
does not authorize opening held-out files or publishing weights.
