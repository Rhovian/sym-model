# Sym model

Sym proposes items for a person to review from their own note. The extractor
must preserve the writer's words and distinguish an item they actually had
from one they merely mentioned. This repository contains the environment for
comparing two GLiNER2 span models and three token classifiers on CPU.

**Status** — Environment and model revisions pinned. Data tooling comes next.
There are no training runs, evaluation results or released weights here yet.

## Get started

Use [uv](https://docs.astral.sh/uv/) from the repo root. CI uses uv 0.13.17.
The lightweight checks need only the pinned Python interpreter.

```sh
uv run --locked python -m unittest discover -s tests -v
```

For the training environment and a CPU smoke test, run

```sh
uv sync --locked --extra ml
uv run --locked --extra ml python -m sym_model.smoke
```

The first sync downloads packages. The smoke test runs offline, imports the
trainer and both token classifier architectures, checks repeatable random
samples and compares a tiny PyTorch layer with its ONNX Runtime output.
It downloads no candidate weights and reads no notes.

## Reproduce an experiment

- [`.python-version`](.python-version) selects Python. [`uv.lock`](uv.lock)
  pins the package graph, including the CPU runtime used to check exports.
- [`models.lock.toml`](models.lock.toml) records the five Hugging Face
  revisions, token windows, reference and seed. Use the same revision for
  both weights and tokenizer. Keep the reference in the comparison.
- Call `sym_model.seed_training()` before model initialization and sampling.
  Pass `sym_model.SEED` to trainer settings and independently created random
  generators. Record hardware and software versions with results. Seeds alone
  cannot guarantee identical results across machines.

## Data boundaries

Use invented notes only, including examples, logs and reports. Keep local
training and development data under `data/` and generated files under
`artifacts/`. Keep sealed tests outside the repo and inaccessible to training.
Git ignore rules alone cannot enforce this separation.

The intended release boundary is a checked ONNX model, tokenizer, labels,
manifest and model card. Application integration lives separately.
