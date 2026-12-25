# Working in sym-model

Read [README](README.md), [the roadmap](ROADMAP.md) and the relevant issues.
Coordinate changes to the reader and shared formats.
The lead should also read `.local/HANDOFF.md` when available in the main
checkout. Ignored files stay behind when Niles creates a worktree.

- Treat a workaround as a signal to revisit the implementation plan. Reorder
  the work or combine related issues on one branch when that eliminates the
  workaround.
- When a PR completes an issue, put `Closes #123` in the PR description
  with the actual issue number so GitHub closes it automatically on merge
  into `main`. Repeat the keyword for each completed issue. Use `Refs #123`
  for partial work and put the closing keyword in the final PR to `main`.
- Follow [Contributing](CONTRIBUTING.md) for local checks and privacy.
  Keep unit tests offline and lightweight. Run the CPU smoke check after
  changes to ML dependencies or export behavior.
- Keep real health data, private issue text, sealed inputs, chat transcripts,
  credentials and weights out of this public project and its logs.
- Preserve model and tokenizer revisions together. Use the
  [protocol](docs/protocol.md) for evaluation. The dev scorer never needs
  access to sealed tests. Keep them outside all training worktrees.
- Record commands, source revision and aggregate results with the worker
  report. Follow [the evidence guide](docs/evidence.md) for decisions.
- The lead automatically runs content capture after each substantive merge
  into `main`. At session start, check Content Forge for missed merges and
  capture any substantive work still missing.
