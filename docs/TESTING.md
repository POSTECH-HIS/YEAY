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
| Backend unit (`pytest`) | 200 | shared session API, join codes + phone passes, access token, limits, CORS, removed endpoints are gone + exact API surface, recommendation pipeline (prompt, retrieval per participant, ranking, provenance, trigger policy, personalization on/off), voice protocol/session/VAD/STT scheduler, diarization attribution + revisions, voice→session bridge (enrollment, U, revisions, slow rounds), User Model, profiles, OAuth (mocked Google), Takeout extractor |
| Backend integration (`-m integration`) | 17 | 9 real Ollama (Korean multi-turn, topic shift, short context, repetition, prompt injection, LLM down, User Model build, personalization on/off) + 8 GPU (STT fixtures, diarization) |
| Frontend (`npm test`) | 41 | term view model (routes, cards, universe, radar, demo steps, SSE parsing, reconnect), phone presentation policy, bounded transcript, auth (token gate, phone pass selection), user-model view, mic capture, PCM, voice client |
| Golden replay | 13 model exchanges, 23 sections | recommendation path end to end with real model outputs |

## 3. Results of the 2026-11-13 cleanup (branch `feature/term-cleanup`)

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

## 4. Earlier measurements still valid (unchanged code paths)

| What | Result | Date |
|---|---|---|
| STT on 6 public clips (Korean FLEURS ×3, English LibriSpeech ×3), GPU 1 | large-v3-turbo: final 238 ms avg, CER ko 2.9% / en 4.3%, language 6/6, ~2.4 GB VRAM (small: 176 ms, 3.7/5.3%; medium: 324 ms, 2.9/4.3%) | 2026-10-14 |
| Diarization, model level (ko_conv_1..4, 40 ms streaming, collar 0.25 s) | DER 9.5 / 4.8 / 7.2 / 7.7%; full turns 19/19, 18/18, 17/17, 24/24; overlap turns 1/1, 1/1, 2/2, 2/2; short fragments mostly unknown | 2026-10-15 |
| Diarization compute | 34–43 ms per 0.48 s chunk; ~1.3 GB on GPU 2; TitaNet similarity same voice 0.88–0.92, different −0.01–0.42 | 2026-10-15 |
| Term app voice path, files 1–4 | named single-speaker turns 74/74, overlap turns marked U 8/8, enrollment worked in both orders | 2026-11-13 (pre-cleanup) |
| Typed check with a real Takeout profile | "요즘은 일본 노래를 자주 들어요" → "J-POP 아티스트" from A's J-POP interest (exact match, evidence endpoint returned 8 records) | 2026-11-13 (pre-cleanup) |

## 5. Functional checklist (term project)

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
| Phone join with the 6-digit code; pass scope | automated; real stack before the cleanup (2026-11-13); phone browser **not verified** |
| Session end (`DELETE /api/shared/{id}`, phone returns to the code screen) | automated (API); phone UI **not verified** |
| Mobile layout | **not verified** (no headless browser on this server; check by hand on the phone) |

## 6. Known issues

* `pip-audit`: `certifi` and `filelock` pins have known advisories (fixes available); bump `requirements.lock` and
  re-run the suites.
* A voice session closed before any audio makes the diarization worker log `step_failed` once (`IndexError ... size 0`);
  the worker stays ready (0 restarts). Seen 2026-11-13; not investigated.
* The diarization venv (NeMo 3.0.0 pinned) has dependency advisories that cannot be patched there (fsspec, hydra-core,
  lightning); the worker receives local audio only and is not network-exposed.
* Recommendation rounds take 15–30 s on the shared system Ollama; `scripts/run_llm.sh` (private instance on GPU 2) is
  faster when GPU 2 has ~6 GB free.
* Speaker attribution on natural speech from one phone microphone (distance, noise, similar voices) is not measured;
  fast turn-taking and overlap become U by design.
* OAuth apps in testing mode: refresh tokens expire after 7 days.
* Old `backend/.env` files may still contain removed keys (`CUE_*`, `EXPLORE_*`, `YOUTUBE_SEARCH_*`,
  `VOICE_STORE_TRANSCRIPTS`, `RECOMMEND_TRIGGER`); they are ignored. A transcript database written by the old code
  (`backend/data/live_voice.db`) is no longer used; it is not deleted automatically.
