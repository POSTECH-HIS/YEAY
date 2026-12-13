# TopicFlow — instructions for Claude Code

CSED404 term project "YEAY": YouTube-derived interests of two people + their live face-to-face conversation (one phone
microphone, Korean first) → personalized topic suggestions, with a laptop operator/demo screen. Code lives in
`topicflow/`; this file is at the git root (`~/projects/termproj`). The earlier research prototype (cue engine,
explorers, labs) and its `archive/*` tags were deleted on 2026-11-20 (user decision); do not bring its features back
unless the user asks.

## Start of every session

1. Read `README.md`, `docs/ARCHITECTURE.md` (structure + design decisions, §8) and `docs/TESTING.md` (how to verify,
   results, known issues); `docs/SETUP.md` / `docs/DEMO.md` when the task touches setup or the demo.
2. Run `git status`, `git branch -vv`, `git log --oneline -10`; note uncommitted work and which branch you are on.
3. Work out the current implementation state and known issues **from code, tests and git history**. The docs can
   be stale: if they disagree with the code, the code wins — then fix the docs.
4. Give the user a short summary (state, last completed work, outstanding task, relevant issues), then do what
   they asked. Do not restart work from scratch, do not re-ask documented decisions, and do not resume
   unrelated unfinished work on your own.
5. If the user's new instruction contradicts a recorded decision, follow the user and record the change in
   `docs/ARCHITECTURE.md` §8 (design decisions).

## Working rules

- Inspect before modifying; reuse existing modules; minimal, backward-compatible changes; no unrelated refactors.
- Keep audio/STT, diarization, session management and recommendation as separate modules (`voice/`, `diar/`,
  `chat/`, `topics/`); keep latency metrics, recommendation traces and GPU usage observable.
- Changes to model serving, audio or event handling must be checked on the real stack (test server on another
  port, `app.voice.term_eval`, `scripts/bench_live.py`), not only with mocks: mocks have missed real failures.
  Changes to the recommendation path: `scripts/term_golden.py replay` must stay byte-identical (or explain the
  difference). Compare before/after with the same data; call differences within run-to-run spread "noise".
- New features get tests. Never fabricate measurements: report only what was run, and label results as
  *implemented / automatically tested / manually verified / not yet verified*.
- Preserve reproducibility: model names + versions, config values, datasets/fixtures, latency numbers go into
  `docs/TESTING.md` (results) or `docs/ARCHITECTURE.md` §8 (choices).
- Documentation is exactly five files: `README.md`, `docs/SETUP.md`, `docs/DEMO.md` (Korean, user-facing) and
  `docs/ARCHITECTURE.md`, `docs/TESTING.md` (English). Do not add other docs; keep them in sync with the code.

## Git workflow

- `main` = stable; `feat/term-refactor` = the one integration/work branch, merged into `main` by pull request when
  verified (no `develop`, no long-lived feature branches; features are modules, not branches).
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
- Authentication is minimal, not a reason to expose anything: without `TOPICFLOW_ACCESS_TOKEN` the API has none (and
  personal-data features are off); with it, every request needs the token, an operator login (on top of the token)
  or a paired phone. Either way services bind to `127.0.0.1` and access is via SSH local port forwarding only.
  No `0.0.0.0`, no public tunnels, no exposing Vite/FastAPI/Ollama/WebSocket without explicit approval.
  Origin checks are not authentication. Keep WebSocket/audio resource limits.
- A Claude API key requires authentication on: `python -m app` refuses to start with a key but no access token
  (`config.startup_refusal`, user decision 2026-12-13); do not weaken this.
- Phones are paired once with a short-lived 6-digit code (`chat/devices.py`): only a hash of the device token is
  stored, tokens are revocable, wrong codes are rate-limited; the laptop logs in with an ID + password (`app/login.py`, operator session tokens) or uses the access token.
- Conversation data is sensitive: STT, diarization and the profile build stay local (no external AI APIs for audio);
  the only exceptions are the operator's opt-in Claude choices, each local by default and under one daily budget:
  suggestions and reasons (user decision 2026-11-30, `app/llm_router.py`) and the interest-profile build (user decision
  2026-12-02, `profile_choice`, `profiler/claude_llm.py`: watch-history titles / channel names go to Anthropic);
  never widen it without the user; no raw audio stored; committed transcripts and recommendations live only in the private session
  database (`backend/data/topicflow.db`, 0600; erasable per session); never log transcript text; speaker embeddings stay in memory,
  per session, never persisted or used across sessions; microphone starts only by explicit user action.
- Sessions are durable and created only by the explicit "새 세션"; never create a session implicitly (page load,
  reconnect, retry). Test servers use their own `SESSION_DB_PATH` so evaluation runs do not enter the real history.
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
  (`STT_DEVICE_INDEX=1`), 2 = diarization (`DIAR_DEVICE_INDEX=2`) + optionally a private Ollama for the recommender
  (`topicflow/scripts/run_llm.sh`, 127.0.0.1:11435, `OLLAMA_BASE_URL`). Check `nvidia-smi` first. A second full
  stack (test server) does not fit next to a running one on GPU 1/2; recommendation-only checks can use
  `VOICE_ENABLED=false`.
- A backend on `:8000` is usually the user's own running instance — do not kill or restart it; run test servers
  on another port (e.g. `TOPICFLOW_PORT=8001`).
- The shell is zsh: unquoted `$VAR` is not word-split (use `${=VAR}`); avoid `pkill -f` patterns that match the
  running command itself. `grep` is aliased to ugrep, which rejects some complex regexes (and `|| echo ok` then
  hides the failure): use `command grep` or Python for secret scans.
- Tests (details in `docs/TESTING.md`): `cd topicflow/backend && .venv/bin/python -m pytest` (unit), `-m integration`
  (Ollama / GPU STT / GPU diarization: read the printed cards, valid JSON is not enough), `../scripts/term_golden.py`,
  `python -m app.voice.term_eval` (real audio end to end), `cd topicflow/frontend && npm test && npx tsc -b &&
  npm run lint && npm run build`.

## End of every task

Review changed files → run tests → security/secret check of the diff → update `docs/TESTING.md` (and
`docs/ARCHITECTURE.md` if structure or choices changed) → commit → push if safe →
report: what and why, tests and results, security checks, commit hash, push status, limitations, next task.
