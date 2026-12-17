# Working in sym-model

- Read README.md for setup and checks. The lead should also read
  `.local/HANDOFF.md` when present in the main checkout. Ignored files do
  not travel to worker worktrees.
- Keep this public codebase free of private issue text, chat transcripts,
  credentials, notes from real people, sealed inputs and model binaries.
  Use small invented examples in tests. Report validation failures by ID
  and field without echoing the note.
- Keep model and tokenizer revisions paired. Changes to seeds, labels, data,
  rules or thresholds change the experiment. Record the change and rerun the
  affected checks. Use dev for selection and tuning. Freeze the decision
  before any access to sealed tests.
- Keep the default unit suite independent of ML packages, model downloads and
  local corpora. Run the smoke test for training or export environment changes.
- For a requested content capture, preserve the source revision, commands,
  aggregate measurements, decisions and open questions. Separate pilot
  evidence from current runs. Exclude private material and all test inputs.
