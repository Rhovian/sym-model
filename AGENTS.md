# Working in sym-model

Read [README](README.md), [the roadmap](ROADMAP.md) and the relevant issue.
The lead should also read `.local/HANDOFF.md` when available in the main
checkout. Ignored files stay behind when Niles creates a worktree.

- Scope work to one issue. Issues 1, 2 and 3 can start independently with
  fixtures. Coordinate changes to the reader and shared formats.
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
  Run content capture only when requested.
