# Contributing

Group related [roadmap issues](ROADMAP.md) on a branch when they deliver
one working result. Include a small invented case that exercises the behavior.
Explain how the change affects earlier measurements and link the checks
in the pull request.

## Local checks

Use uv with Python 3.14.11. CI uses uv 0.13.17. Run from the checkout root.

```sh
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked mypy
uv run --locked python -m unittest discover -s tests -v
```

Use `uv run --locked ruff format` to apply formatting. Strict type checking
covers repository code. ML imports remain optional for the lightweight
suite. CI also runs the CPU check with those libraries installed.

```sh
uv sync --locked --extra ml --no-build
uv pip check
uv run --locked --extra ml python -m sym_model.smoke
uv run --locked --extra ml python -m unittest discover -s tests -v
```

The smoke check exercises the trainer imports, seed, one synthetic token
classification step and exported logits. A passing miniature graph says
nothing about the accuracy or deployability of a trained candidate. Rerunning
the suite with the extra installed also covers the checks that skip without it.

## Changes that affect results

- Explain changes to Python or dependencies and commit the regenerated
  `uv.lock`. Verify CPU wheel availability and run the smoke check.
- Pair model weights and tokenizer revisions in `models.lock.toml`. Update
  tests and document any change to labels, decoding, offsets or filters.
  Tokenizer assets come from `python -m sym_model prepare`, the only networked
  step. Keep `python -m sym_model tokenizers` offline and out of the default
  suite, and follow [the window contract](docs/tokenization.md). After
  preparing, run the opt-in check with `SYM_TOKENIZER_CHECK=1`.
- Run the opt-in adapter check after changing either adapter, the window code
  or the label set: `python -m sym_model.cpu` builds both families from the
  pinned configurations with generated weights and compares the native run with
  the exported CPU graph. `python -m sym_model.cpu --representation` asks the
  cheaper question beside it: whether every accepted annotation has a
  representation on each candidate's own token or word boundaries, loading no
  weights. Set `SYM_CPU_CHECK=1` to include both in the test suite. They are
  heavyweight and stay out of the default suite.
- Keep the default test suite offline. Put temporary inputs in test-specific
  directories. Keep generated corpora in ignored `data/`, local reports in
  `runs/` and model outputs in `artifacts/`.
- Use the [evaluation protocol](docs/protocol.md) and record consequential
  decisions in [the evidence log](docs/evidence.md). Never tune on sealed data.

## Privacy

All examples must be invented. Keep raw data, per-note predictions, personal
health information, private source text and access tokens out of commits,
screenshots, issue reports and logs. Use row numbers and field names for
diagnostics. Inspect the staged diff, including any generated files, before
committing. Keep held-out inputs in a separately controlled environment.
