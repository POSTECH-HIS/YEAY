# TopicFlow — progress

Last updated: 2026-10-15. Status labels: **implemented** (code exists), **auto-tested** (automated tests pass),
**manual** (verified by a person in the browser), **unverified**.

## Current State

- `main` (pushed): text chat for two speakers (A/B) on one phone, in-memory sessions, local Ollama topic
  recommendations (deepening / bridging / transition), mobile UI, debug panel. Auto-tested + manually used.
- `feat/youtube-personalization` (pushed, 12 commits ahead of `main`, no PR yet): Google Takeout extractor (JSON
  and Korean HTML), local LLM interest profile, multiple stored profiles, personalized mode, optional YouTube
  Data API search behind a flag, access token. Not reviewed in this session; see that branch's README.
- `feat/live-voice` (current branch): Live Voice Lab + two-speaker diarization are implemented and auto-tested
  in the **working tree but not committed yet** (the branch still points at `main`'s `e1ade6b`).

## Recently Completed

| Date | Work | Commit |
|---|---|---|
| 2026-10-13 | Session management, Ollama recommendations, mobile UI, smoke test, setup/security docs | `6f43357`, `5677be1`, `aca74d9`, `6995af9`, `e1ade6b` (main) |
| 2026-10-14 | YouTube personalization (extractor, profiles, personalized mode, search) | `2ba1353` … `2eac915` (feat/youtube-personalization) |
| 2026-10-14 | Live Voice: AudioWorklet capture → WS → Silero VAD → faster-whisper, partial/final, metrics, SQLite, dashboard | uncommitted |
| 2026-10-15 | Fix: WebSocket close after client disconnect no longer logs a traceback | uncommitted |
| 2026-10-15 | Two-speaker diarization (Sortformer worker, A/B manager, revisions, corrections, auto chat forwarding, eval tool) | uncommitted |
| 2026-10-15 | Persistent project docs (`CLAUDE.md`, `docs/`), repo-wide `.gitignore` | see `git log` (this docs commit) |

## Work in Progress

1. **Commit the Live Voice + diarization work** on `feat/live-voice` as separate commits (suggested order:
   voice pipeline backend → voice frontend → tests/fixture scripts → diarization worker/env → diarization backend
   → diarization UI/forwarding → README). Waiting for the user's go-ahead (they were asked after the mic test).
2. **Manual browser verification** (user, MacBook Chrome): mic capture, then two people speaking Korean
   (procedure in `topicflow/README.md`, sections "Chrome에서 마이크 수동 확인 절차" and
   "두 사람 자동 화자 구분 확인").

## Known Issues

- No authentication anywhere; access control = loopback + SSH tunnel (see DECISIONS).
- Topic recommendation takes ~6–9 s: system Ollama is pinned to GPU 0, which is nearly full, so the model
  runs mostly on CPU. Service config intentionally not changed.
- Live Voice: real microphone capture in Chrome is **unverified** (no headless Chrome libraries on the server).
- Diarization accuracy on natural Korean conversation through one laptop microphone is **unverified**; the
  Korean evaluation set is read speech from two different microphones (constructed conversations).
- Fast turn-taking puts two speakers into one VAD utterance (12/26 finals in a real English conversation);
  these are marked `unknown` with per-speaker segments but the text is not split by speaker yet.
- Short acknowledgments (0.4–0.8 s, "네") are mostly `unknown`/`provisional`; one provisional one was wrong.
- A third voice is always `unknown`; labels restart on reconnect (A = first confident voice of the new session).
- Diarization delays final emission by ~0.15–0.5 s (finals wait for speaker coverage).
- Sortformer v2.1 was trained mainly on English (model card).
- Stray, git-ignored leftovers that could be deleted (needs user approval): `topicflow/frontend/backend/.venv`
  (accidental venv), `topicflow/tools/__pycache__` (from the YouTube branch).
- Diarization venv (`requirements-diar.lock`) has known advisories that cannot be fixed without breaking NeMo
  3.0.0's pins: fsspec 2025.12.0 (CVE-2026-104851), hydra-core 1.3.2 (PYSEC-2026-3850, CVE-2026-106441),
  lightning 2.4.0 (PYSEC-2026-3972, PYSEC-2026-3624); torch (cu128 index build) cannot be audited by pip-audit.
  Exposure is limited (worker reads only local audio over a pipe, no network surface, loads only NVIDIA
  checkpoints from the HF cache). Revisit when a NeMo release relaxes `hydra-core<=1.3.2` / `lightning<=2.4.0`.
- Lint: one pre-existing `react(set-state-in-effect)` warning in `useLiveVoice.ts` (initial status load).

## Next Steps

1. Commit Live Voice + diarization in logical commits; push `feat/live-voice` (needs a connected VS Code
   session for HTTPS credentials); open a PR to `main` when the user wants.
2. User runs the manual Chrome checks (single speaker, then two people in Korean); record results here.
3. With consented recordings and researcher corrections, measure real-room accuracy
   (`python -m app.voice.diar_eval`, `GET /api/voice/sessions/{sid}/utterances`).
4. Split mixed-speaker utterances using word timestamps + `speaker_segments`.
5. Design the cue engine on top of `UtteranceBus` (out of scope so far).
6. Plan the merge with `feat/youtube-personalization` (access token check in `session.start`).

## Verification

Run on 2026-10-15 unless noted.

| What | Result | Kind |
|---|---|---|
| Backend unit tests (`pytest`) | 82 passed (63 existing + 19 diarization) | auto |
| Frontend tests (`npm test`), `tsc -b`, `lint`, `build` | 28 passed; type-check and build OK; 1 pre-existing lint warning | auto |
| GPU STT integration (6 fixtures ko/en, real WS → VAD → STT) | 6 passed; final 218–250 ms, CER 0–7.5% (2026-10-14/15) | auto |
| GPU diarization integration | 2 passed: live chunking = NeMo offline streaming (max diff 0.0005); Korean 2-speaker attribution | auto |
| Diarization model eval (`diar_eval`, 4 Korean constructed conv. + 3 VoxConverse 2-speaker) | DER 4.8–9.5% (ko), 1.7–5.8% (vox); 78/78 Korean full turns correct; RTF 0.07, ~35 ms/0.48 s chunk, ~1.3 GB on GPU 2 | auto (scripted) |
| End-to-end real-time (running server, ko_conv_1 alone + 3 sessions concurrently) | 68/68 single-speaker finals correct; final latency avg 536–734 ms | auto (scripted) |
| STT latency with diarization on vs off | inference unchanged (~250 ms final); final emission ~250 → ~560 ms after end decision | auto (scripted) |
| Real microphone in Chrome; two real people in Korean | not yet done | **unverified** |
| Dependency audit (2026-10-15) | `pip-audit` backend lock: 0 known; `npm audit`: 0; diarization lock: 6 advisories in 3 NeMo-pinned packages (see Known Issues). Audits are not a guarantee | auto |
| Security scan (2026-10-15): secret patterns in all git history, tracked env/key/data files | none found; only `.env.example` tracked | auto |
