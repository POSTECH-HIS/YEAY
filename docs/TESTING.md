# Testing

How to verify the system, what was run, and what is not verified. Labels: **automated** (in the test suites),
**real stack** (real models / GPU on this server, scripted), **manual** (a person did it), **not verified**.

## 1. How to run

```bash
cd ~/projects/termproj/topicflow/backend
.venv/bin/python -m pytest                                   # unit tests (mocked LLM / STT / diarization)
.venv/bin/python -m pytest -m integration -s                 # real Ollama + GPU STT + GPU diarization (read the cards)
.venv/bin/python ../scripts/term_golden.py replay --out DIR  # recommendation path: byte-identical prompts + outputs
.venv/bin/python -m app.voice.term_eval data/diar_eval/ko_conv_1.wav --base http://127.0.0.1:8001 \
    --bind A=demo:demo_a --bind B=demo:demo_b                # real audio end to end on a running server
TOPICFLOW_TOKEN=... .venv/bin/python ../scripts/bench_live.py --token-env TOPICFLOW_TOKEN \
    --url ws://localhost:8001/api/voice/ws data/diar_eval/ko_conv_2.wav   # voice pipeline latency + resources
.venv/bin/pip-audit -r requirements.lock

cd ../frontend && npm test && npx tsc -b && npm run lint && npm run build && npm audit
```

* `term_golden.py record --endpoint http://127.0.0.1:11434 --out DIR` records real model exchanges once (shared-session
  API: DEMO personas bound, the demo conversation turn by turn, personalization off/on, refresh, evidence as A / B /
  operator, the live-voice append + background path). `replay` answers only from that recording: a changed prompt is a
  hard failure; `--ignore-keys` lists response fields removed on purpose. Recordings stay out of git.
* `term_eval` plays one WAV at real time as one phone microphone, enrolls both voices (B first by default, so voice
  order is not identity), and scores every session turn against the reference without label permutation.
* Evaluation audio (`ko_conv_1..4`: Zeroth-Korean read speech, two real speakers per file, arranged as 3-minute
  conversations; public CC BY 4.0) is fetched by `scripts/fetch_diar_eval.py` / `scripts/fetch_voice_fixtures.py` into
  git-ignored folders. Nothing recorded from people in this project.
* Use a test server on another port (`TOPICFLOW_PORT=8001`) for real-stack checks; a second full stack does not fit
  next to a running one on GPU 1/2 of this server.

## 2. Test inventory

| Suite | Count | Covers |
|---|---|---|
| Backend unit (`pytest`) | 219 | sessions (active session, explicit new session, resume/end/archive/erase, history, restart restore from the database, monotonic version, read-only ended sessions), QR mobile join (expiry, reuse, invalid, rate limit, restart, schema-1 migration) + roles (every route walked for a mobile token, other session, operator view/stream refused) + revocation (API, event stream, voice socket), access token, limits, CORS, removed endpoints are gone + exact API surface, interest validation (stored, survives restart, rejected never in the prompt, model revision recorded), recommendation pipeline (prompt, retrieval per participant, ranking, provenance, trigger policy, personalization on/off), voice protocol/session/VAD/STT scheduler, diarization attribution + revisions, voice→session bridge (enrollment, U, revisions, slow rounds), User Model, profiles, OAuth (mocked Google), Takeout extractor |
| Backend integration (`-m integration`) | 18 | 9 real Ollama (Korean multi-turn, topic shift, short context, repetition, prompt injection, LLM down, User Model build, personalization on/off) + 9 GPU (STT fixtures, diarization, a voice session closed before any audio) |
| Frontend (`npm test`) | 42 | routes (no session in the URL), cards, stable card order, phone guide line, topic radar, demo steps, SSE parsing, reconnect, phone presentation policy, bounded transcript, auth (token gate), user-model view, mic capture, PCM, voice client |
| Golden replay | 13 model exchanges, 23 sections | recommendation path end to end with real model outputs |

## 3. Results of the 2026-11-14 QR mobile join + roles (branch `feat/term-refactor`, commits `838ac13`–`3667de9`)

| Check | Result | Label |
|---|---|---|
| Backend unit | 219 passed (18 new in `test_mobile_join.py`, 2 in `test_voice.py`; old pairing tests replaced) | automated |
| Frontend | 49 tests (7 new: join hash, QR address, secure context, roles, phone routes, countdown, QR matrix finder patterns); `tsc -b` clean; lint 1 pre-existing warning; build JS 338.0 kB (gzip 106.8 kB; +qrcode-generator 2.0.4); `npm audit` 0 | automated |
| QR symbol decodes | matrix for `http://localhost:8000/#join=<43-char token>` decoded by OpenCV 4.10 `QRCodeDetector` (scratch venv) to the exact URL | automated, one-off |
| Real stack (test server `:8001`, own `SESSION_DB_PATH`, test-only access token, STT on CPU, diarization off, `MOBILE_JOIN_TTL_S=8`) | 21/21: QR issued without changing the active session; joined the scanned session; used / invalid / expired (410) QR refused; 8 operator APIs 403 for the phone; phone view only; operator stream 403; phone stream online on the dashboard; a new turn reached the phone stream; voice socket opened with the phone token; revoke closed the voice socket (`revoked`) and ended the event stream at once, token 401; fallback code joined; after a **real restart** the phone token restored the same session with the full transcript, active session unchanged, no session created | real stack, scripted |
| Golden replay (recorded on `841da17` in a temporary worktree, replayed on this branch) | 0 misses (13 prompts byte-identical), 0 unused answers, 21/21 sections identical after ignoring the added field `mobile` | real model outputs, deterministic replay |
| Test server logs | no tokens or transcript text; DB file 0600 | real stack |
| Scanning with a real phone camera, phone browser UI, QR readability on a projector | **not verified** (no phone on this server) | — |

## 4. Results of the 2026-11-13 persistence / UX refactor (branch `feature/term-cleanup`, commits `83eb4d7`, `16aa1d2`)

| Check | Result | Label |
|---|---|---|
| Backend unit | 202 passed | automated |
| Backend integration | 18 passed: Ollama 9/9 (cards read: travel + interest → "일본의 야경"; unrelated lunch talk stays conversation-only), GPU 9/9 | real stack + manual reading |
| New GPU test: voice session closed before any audio | fails on the old worker (`step_failed` → `diarization_failed`), passes with the fix | real stack |
| Golden replay (recording from `f22f2ad`) | 0 misses: all 13 prompts byte-identical; outputs equal apart from added fields and the removed per-person viewers `A`/`B` (now 422 on purpose) | real model outputs, deterministic replay |
| Frontend | 42 tests; `tsc -b` clean; lint 1 pre-existing warning; build JS 313.7 kB (gzip 97.1 kB) | automated |
| Real audio end to end (`term_eval --keep`, ko_conv_1, test server `:8001` with its own database) | 20 turns, named 19/19, overlap 1/1 U, CER 0.112, STT final 580 / 806 ms, 10 rounds applied, recommendation median 15.1 s (max 20.0 s) — same as before the refactor | real stack |
| Recovery after a **real backend restart** (process stopped and started on the same database) | same active session; transcript, cards (incl. one from B's interest), current topic identical; version 11 → 11 (never back); live status `paused` (not "recording"); reconnect with the last version gets nothing stale; paired device token still accepted, also by the voice socket; history: evaluation sessions 20 turns, unique segment ids with start/end ms, recommendations with model versions, events created → participant → recording → ended | real stack, scripted |
| Database files | dir 0700; `topicflow.db`, `-wal`, `-shm` 0600 | real stack |
| Test server logs | no transcript text (no Korean in logs); only warnings were the empty-session diarization error, now fixed | real stack |

What is kept and what restarts:

| Situation | Kept (server) | Restarts |
|---|---|---|
| Phone or MacBook reload, tab switch, closing the browser | session, transcript, cards, history, device pairing | event stream (reconnects with `since`); microphone if it was on |
| Phone screen locked / network drop | same | microphone stream (shown as "일시정지"; "대화 이어가기"), voice enrollment |
| WebSocket / event stream reconnect | same; nothing re-sent, nothing missed (`since=<version>`) | — |
| Backend restart | same (database); version continues | microphone, voice enrollment (embeddings are memory-only by design) |
| "새 세션" | previous session ended and kept as history | the conversation (new session) |

## 5. Results of the 2026-11-13 cleanup (branch `feature/term-cleanup`)

Environment: RTX 3090 server; STT faster-whisper large-v3-turbo fp16 on GPU 1; Streaming Sortformer v2.1 + TitaNet
on GPU 2; system Ollama `qwen2.5:7b-instruct` (prompt `rec-v3`) on GPU 0, shared with other jobs.

| Check | Result | Label |
|---|---|---|
| Backend unit tests | 200 passed | automated |
| Backend integration: Ollama | 9 passed (274 s); printed cards read: follow the conversation (running → running places; shift → travel), injection produced no card, personalization on gave an interest card ("야경") that is gone with it off | real stack + manual reading |
| Backend integration: GPU STT + diarization | 8 passed (91 s) | real stack |
| Golden replay (recorded before the cleanup on the pre-cleanup commit `f22f2ad`, replayed after) | 0 misses (all 13 prompts byte-identical), 0 unused answers, 23/23 sections identical after ignoring the removed fields `mode, profile_speaker, search, profile_name, feedback, video_id` | real model outputs, deterministic replay |
| Real audio end to end (`term_eval`, `:8001`, DEMO personas, enrollment B → A) | see table below | real stack |
| Frontend | 41 tests passed; `tsc -b` clean; lint: 1 warning (pre-existing, `useUserModel.ts`); build ok | automated |
| Bundle | JS 383.3 kB → 290.5 kB (gzip 119.0 → 91.4 kB); CSS rules 1083 → 330 lines | measured (same `npm run build`) |
| Test server log during the real-audio run | no warnings/errors; no Korean text (no transcript in logs) | real stack |
| `npm audit` | 0 vulnerabilities | automated |
| `pip-audit -r requirements.lock` | 19 advisories in 2 transitive pins: `certifi 2026.7.22` (fix 2026.10.18), `filelock 4.1.1` (fix 4.2.1); unchanged by this cleanup | automated, **open** |

Real audio, after the cleanup vs the last run before it (same files, same tool; "before" = 2026-11-13 run on the
pre-cleanup code, files 1–4, published in the archived evaluation notes):

| File | Turns (before → after) | Named single-speaker turns correct | Overlap turns marked U | CER (before → after) | STT final median / p95 (after) | Rounds applied | Recommendation latency median (max) |
|---|---|---|---|---|---|---|---|
| ko_conv_1 | 20 → 20 | 19/19 | 1/1 | 0.112 → 0.112 | 586 / 839 ms | 10 | 15.2 s (21.0 s) |
| ko_conv_2 | 19 → 19 | 16/16 | 3/3 | 0.183 → 0.183 | 625 / 977 ms | 10 | 16.8 s (20.5 s) |

* Before the cleanup, STT final latency was 516–613 ms median / 756–995 ms p95 over files 1–4: the after values are
  within that spread (noise).
* Recommendation latency was 29–30 s median in the earlier run with a real profile; it is 15–17 s now. Before, every
  committed utterance also triggered a cue-engine decision on the same system Ollama; that call no longer exists. GPU 0
  is shared with other jobs, so this difference is **observed, not attributed**.
* Cards shown in these runs were conversation-only (the read-speech content — news, real estate — does not touch the
  DEMO personas' interests), as in earlier runs.

## 6. Earlier measurements still valid (unchanged code paths)

| What | Result | Date |
|---|---|---|
| STT on 6 public clips (Korean FLEURS ×3, English LibriSpeech ×3), GPU 1 | large-v3-turbo: final 238 ms avg, CER ko 2.9% / en 4.3%, language 6/6, ~2.4 GB VRAM (small: 176 ms, 3.7/5.3%; medium: 324 ms, 2.9/4.3%) | 2026-10-14 |
| Diarization, model level (ko_conv_1..4, 40 ms streaming, collar 0.25 s) | DER 9.5 / 4.8 / 7.2 / 7.7%; full turns 19/19, 18/18, 17/17, 24/24; overlap turns 1/1, 1/1, 2/2, 2/2; short fragments mostly unknown | 2026-10-15 |
| Diarization compute | 34–43 ms per 0.48 s chunk; ~1.3 GB on GPU 2; TitaNet similarity same voice 0.88–0.92, different −0.01–0.42 | 2026-10-15 |
| Term app voice path, files 1–4 | named single-speaker turns 74/74, overlap turns marked U 8/8, enrollment worked in both orders | 2026-11-13 (pre-cleanup) |
| Typed check with a real Takeout profile | "요즘은 일본 노래를 자주 들어요" → "J-POP 아티스트" from A's J-POP interest (exact match, evidence endpoint returned 8 records) | 2026-11-13 (pre-cleanup) |

## 7. Functional checklist (term project)

| Function | Status |
|---|---|
| Google OAuth sign-in with a real participant account | **not verified** on this branch (OAuth is tested against a mocked Google; needs the participants' accounts) |
| Real YouTube collection (subscriptions, likes, playlists) | **not verified** on this branch (collection code unchanged; mocked in tests) |
| Interest inference per participant | real stack (integration: User Model build on synthetic history) |
| Source tracking (evidence per card) | automated + golden replay (evidence as A / B / operator identical) |
| Live audio → STT → automatic diarization → turns | real stack (`term_eval`, recorded audio streamed as one microphone) |
| Live phone microphone in a real conversation | **not verified** (no phone in this session; needs two people and a phone) |
| Conversation context / current topic | real stack (integration, `term_eval`) |
| Personalized recommendations | real stack (integration personalization on/off; golden replay with DEMO personas) |
| Phone ↔ laptop state sync (event stream) | automated (`test_shared` streams) |
| QR mobile join (single-use 5-min token → session-bound device token, revocation, survives restart) | automated + real stack (incl. voice socket and event stream); phone camera / browser **not verified** |
| Mobile role limited server-side (allowlist, own session, phone view) | automated (every route) + real stack |
| Session persistence / restore after reload and backend restart | automated + real stack (real restart) |
| User Model validation stored, rejected excluded, revisions recorded | automated (incl. restart); real Google data **not verified** |
| Interest Map explanation from stored data | automated (API data); visual check in a browser **not verified** |
| No manual speaker selection anywhere | automated (API: no per-person viewer; typed turns only from the DEMO script); UI by code review |
| Mobile layout | **not verified** (no headless browser on this server; check by hand on the phone) |

## 8. Known issues

* `pip-audit`: `certifi` and `filelock` pins have known advisories (fixes available); bump `requirements.lock` and
  re-run the suites.
* Voice enrollment has to be repeated whenever the microphone stream restarts (speaker embeddings are never stored).
* The phone and dashboard UIs were checked by tests and code review only on this server (no headless browser); the
  small-screen layout, bottom sheet and safe areas need a look on a real phone.
* The diarization venv (NeMo 3.0.0 pinned) has dependency advisories that cannot be patched there (fsspec, hydra-core,
  lightning); the worker receives local audio only and is not network-exposed.
* Recommendation rounds take 15–30 s on the shared system Ollama; `scripts/run_llm.sh` (private instance on GPU 2) is
  faster when GPU 2 has ~6 GB free.
* Speaker attribution on natural speech from one phone microphone (distance, noise, similar voices) is not measured;
  fast turn-taking and overlap become U by design.
* OAuth apps in testing mode: refresh tokens expire after 7 days.
* QR address defaults to `http://localhost:8000`: the phone needs `adb reverse` (Android USB) or an SSH app. A LAN/HTTPS
  setup (`MOBILE_BASE_URL`) needs approval and a certificate the phone trusts; not set up.
* A phone stays bound to the session it scanned: after "새 세션" on the dashboard it must scan the new QR.
* `term_eval` creates a session ("새 세션"), which ends the server's active session: run it against a test server with
  its own `SESSION_DB_PATH`.
* Old `backend/.env` files may still contain removed keys (`CUE_*`, `EXPLORE_*`, `YOUTUBE_SEARCH_*`,
  `VOICE_STORE_TRANSCRIPTS`, `RECOMMEND_TRIGGER`); they are ignored. A transcript database written by the old code
  (`backend/data/live_voice.db`) is no longer used; it is not deleted automatically.
