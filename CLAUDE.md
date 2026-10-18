# TopicFlow — instructions for Claude Code

Long-term HCI research prototype: real-time, context-aware conversational assistance for face-to-face
conversation (Korean first). Code lives in `topicflow/`; this file is at the git root (`~/projects/termproj`).

## Start of every session

1. Read `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/DECISIONS.md` (this file is already loaded);
   `docs/LIVE_VOICE.md` (design) and `docs/EVALUATION.md` (measurements) when the task touches them.
2. Run `git status`, `git branch -vv`, `git log --oneline -10`; note uncommitted work and which branch you are on.
3. Work out the current implementation state and known issues **from code, tests and git history**. The docs can
   be stale: if they disagree with the code, the code wins — then fix the docs.
4. Give the user a short summary (state, last completed work, outstanding task, relevant issues), then do what
   they asked. Do not restart work from scratch, do not re-ask documented decisions, and do not resume
   unrelated unfinished work on your own.
5. If the user's new instruction contradicts a recorded decision, follow the user and record the change in
   `docs/DECISIONS.md`.

## Working rules

- Inspect before modifying; reuse existing modules; minimal, backward-compatible changes; no unrelated refactors.
- Keep audio, STT, diarization and cue generation as separate modules (see `topicflow/backend/app/voice/`).
- Keep research metrics, debug views and GPU usage observable; never drop instrumentation to simplify code.
- Changes to model serving, audio or event handling must be checked on the real stack (test server on another
  port, `scripts/bench_live.py`, `app.cue.evaluate`), not only with mocks: mocks have missed real failures.
  Compare before/after with the same data; call differences within run-to-run spread "noise".
- New features get tests. Never fabricate measurements: report only what was run, and label results as
  *implemented / automatically tested / manually verified / not yet verified*.
- Preserve reproducibility: model names + versions, config values, datasets/fixtures, latency numbers go into
  `docs/PROGRESS.md` (results) or `docs/DECISIONS.md` (choices).
- The user-facing README (`topicflow/README.md`) is in Korean; keep it that way. These docs are in English.

## Git workflow

- One branch per feature off `main` (`feat/<name>`); `main` changes only through pull requests.
- Commit after each coherent, tested milestone; small, separated commits with prefixes
  `feat|fix|refactor|test|docs|perf|security|chore` (optional scope: `feat(voice): ...`).
- Before every commit: `git status`, stage explicit paths only, review `git diff --cached`, run relevant tests and
  **gate the commit on their result** (do not chain `pytest; git commit`), scan the staged diff for secrets. Never commit broken code without documenting it.
- Never: force-push, rewrite pushed history, `git reset --hard`, `git clean -fd`, discard others' changes,
  change remote/repo settings, or create a public repository — unless the user explicitly approves.
- Push tested milestones to the feature branch when the remote is reachable and the diff is clean. If a push
  fails, say so and keep local commits. Never claim a push that did not succeed.
- Remote: `origin` = github.com/POSTECH-HIS/YEAY (private). No `gh` CLI on the server; HTTPS auth comes from
  the VS Code askpass helper, so pushes only work while the VS Code remote session is connected.

## Security and privacy (non-negotiable)

- Never commit or print secrets (`.env`, API keys, tokens, passwords, SSH keys, cookies). Document config in
  `topicflow/.env.example`. If a secret is exposed: stop, report, ask for rotation.
- No user authentication exists: services bind to `127.0.0.1`; access is via SSH local port forwarding only.
  No `0.0.0.0`, no public tunnels, no exposing Vite/FastAPI/Ollama/WebSocket without explicit approval.
  Origin checks are not authentication. Keep WebSocket/audio resource limits.
- Explorer generation traces hold exact prompts (conversation text): keep them memory-only and bounded
  (`EXPLORE_TRACE_LIMIT`), never log or persist them, never put endpoint URLs or credentials in them; exports only on
  explicit request in the browser.
- Conversation data is sensitive: STT, diarization and LLM inference stay local (no external AI APIs for audio or
  transcripts); no raw audio stored by default; never log transcript text; speaker embeddings stay in memory,
  per session, never persisted or used across sessions; microphone starts only by explicit user action.
- Never commit recordings, transcripts, DB files or personal exports (`backend/data/`, `scripts/youtube_sample/`
  — real YouTube Takeout data of two different people).
- Dependencies: pin versions, prefer maintained packages, run `pip-audit` / `npm audit` (an audit is not a
  guarantee). Check before installing anything system-wide; never run untrusted install scripts.
- Destructive operations (deleting data/dirs, DB drops, schema replacement without migration) need explicit
  user approval.

## Practical notes for this server

- Backend venv `topicflow/backend/.venv`; diarization worker venv `topicflow/backend/.venv-diar` (NeMo/PyTorch
  must never be installed into `.venv`).
- GPUs (3 visible): 0 nearly full (other jobs, also the system Ollama service — leave it alone), 1 = STT
  (`STT_DEVICE_INDEX=1`), 2 = diarization (`DIAR_DEVICE_INDEX=2`) + the Cue Engine's private Ollama
  (`topicflow/scripts/run_cue_llm.sh`, 127.0.0.1:11435, `CUE_OLLAMA_BASE_URL`). Check `nvidia-smi` first.
- Explorer-only real-stack checks can run the test server with `VOICE_ENABLED=false` when GPU 2 is tight (cue model
  + other jobs); Live Voice changes still need the full stack.
- A backend on `:8000` is usually the user's own running instance — do not kill or restart it; run test servers
  on another port (e.g. `TOPICFLOW_PORT=8001`).
- The shell is zsh: unquoted `$VAR` is not word-split (use `${=VAR}`); avoid `pkill -f` patterns that match the
  running command itself. `grep` is aliased to ugrep, which rejects some complex regexes (and `|| echo ok` then
  hides the failure): use `command grep` or Python for secret scans.
- Tests: `cd topicflow/backend && .venv/bin/python -m pytest` (unit), `-m integration` (Ollama / GPU STT / GPU
  diarization / cue LLM), `python -m app.cue.evaluate` (real-model cue scenarios: read the cues, valid JSON is not
  enough), `cd topicflow/frontend && npm test && npx tsc -b && npm run lint && npm run build`.

## End of every task

Review changed files → run tests → security/secret check of the diff → update `docs/PROGRESS.md` (and
`docs/DECISIONS.md` / `docs/PROJECT_CONTEXT.md` if architecture or choices changed) → commit → push if safe →
report: what and why, tests and results, security checks, commit hash, push status, limitations, next task.
