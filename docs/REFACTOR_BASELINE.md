# Maintenance pass 2026-10-19/20 — baseline, method and before/after

Branch `feat/maintenance-refactor`, off `feat/cue-representation` at `c63b00f` (the newest stacked branch: every
feature exists only there). Earlier pass: D18 (2026-10-15). Decision: D25. Everything below was run on this server;
nothing is estimated.

## 1. Conditions

| Item | Value |
|---|---|
| Hardware | 3× RTX 3090. GPU 0: other jobs + system Ollama (untouched). GPU 1: STT. GPU 2: diarization |
| Test LLM | `qwen2.5:7b-instruct` Q4_K_M (digest `845dbda0ea48`), Ollama 0.34.2, **private test instance on GPU 1, :11436** (`CUE_GPU=1 CUE_PORT=11436 scripts/run_cue_llm.sh`), 4.5 GB VRAM, `num_ctx` 4096. GPU 2 had only ~4.4 GB free (other jobs), so the cue model could not sit next to diarization there — same setup as the D24 measurements |
| Test server | `TOPICFLOW_PORT=8001`, `STT_DEVICE_INDEX=1`, `DIAR_DEVICE_INDEX=2`, `CUE_OLLAMA_BASE_URL=http://127.0.0.1:11436`, `CUE_KEEP_ALIVE=-1`, `TOPICFLOW_DEBUG=true`, scratch `VOICE_DB_PATH`; the user's `backend/.env` otherwise. Nothing ran on :8000 |
| "Before" | a git worktree of `c63b00f` (same venvs, same `.env`); "after" = this branch |
| Models | faster-whisper `large-v3-turbo` float16 (faster-whisper 1.2.1, CTranslate2 4.8.3); Sortformer v2.1 + TitaNet (NeMo 3.0.0); FastAPI 0.143.0 |
| Prompt versions (unchanged) | explore-v5, strategy-v2, explain-v1, evo-v1, decompose-v2, encode-v2, verify-v1, plan-rules-v1; Cue Engine and recommender prompts unchanged |

## 2. Feature inventory (verified in code, 2026-10-19)

Status labels as in PROGRESS: implemented / auto-tested / manual (person, browser) / unverified.

| Area | Features found in code | Status |
|---|---|---|
| Conversation | two-speaker text chat, topic recommendations (deepening/bridging/transition), context window + remembered interests, in-memory session lifecycle (TTL, caps) | auto-tested; manual (user, 2026-10-15) |
| Live Voice Lab | mic capture (AudioWorklet), browser resampling to 16 kHz PCM16, `[seq][PCM16]` frames over WebSocket, Silero VAD, faster-whisper partial/final, Sortformer diarization + TitaNet merge, `speaker.revised`, manual corrections, metrics | auto-tested + real stack; manual (user, 2026-10-15) |
| Cue Engine | assisted speaker, conversation state, gates (context, visible cue, cooldown, awaiting answer), two-stage LLM decision, validation, evidence ids, duplicate suppression, lifecycle (display/expire/dismiss), keyword / brief text / visual graph | auto-tested + `app.cue.evaluate`; manual (user) |
| Cue Explorer | Scenario Library (6), txt/json/csv import, paste, step replay, Natural / Exploration Mode, ≤ 3 candidates, 7 formats, 6 information-type strategies, comparison table, annotations, batch analysis, JSON/CSV export | auto-tested + real model; browser unverified |
| Evolution Explorer | incremental state (stable T/R/I/Q/D ids, emergence, deepening, transitions, returns), speaker interests, shared interests, six views (trail, branches, interest map, river, action paths, adaptive single cue), three suggestion conditions, Cached Replay, Fresh Inference | auto-tested + real model; browser unverified |
| Representation Design Lab | locked suggestion → decompose-v2 → plan-rules-v1 (R1–R11) → encode-v2 → data-only specs → per-component preservation, verify-v1, participant preview, inspector A–E, generation traces, cache/fresh status | auto-tested + real model; browser unverified |

Design Lab families in code: semantic_anchor, action_cue, symbolic (icon/pictogram), relational, question_direction,
scaffold, full_response, structured_visual, pictorial. **Not present (pre-existing, not a regression):** an "Adaptive
Cue" representation family — adaptivity exists only as the Evolution Explorer's client-side single-cue simulation.
"Icon + Label", "Short Text", "Full Sentence", "Progressive Disclosure" are Explorer formats/strategies (explore-v5,
strategy-v2), not Design Lab families.

## 3. Baseline (before any change)

| Check | Result | Time |
|---|---|---|
| Backend unit tests | 219 passed, 18 integration deselected | 46 s |
| Backend integration (real models) | 18/18 (Ollama recommender, Cue Engine, evolution, STT 6, diarization 2) | 2:15 + 1:29 |
| Frontend tests / `tsc -b` / lint / build | 69 passed / clean / 1 pre-existing warning (`set-state-in-effect`, useLiveVoice) / OK | 1.4 s / 5.3 s / – / 5.5 s |
| Bundle | main 294.25 kB (92.68 gzip), CSS 38.73 kB, Explorer 76.55, StrategyFormats 90.64, Evolution 50.60, worklet 2.59 kB | |
| `npm audit` / `pip-audit -r requirements.lock` | 0 / none known (diarization venv: the 6 documented NeMo-pinned advisories, not re-run) | |
| `app.cue.evaluate` (8 scenarios) | same kinds of cues as documented; repetition → one cue; display 1.67–2.20 s | 2:05 |
| Explorer model latency (Ollama `total_duration`, from the golden recording, median) | evolution step 1.60 s (187 calls), suggestions 1.04 s, 7 formats 2.70 s, strategies 2.16 s, decompose 2.58 s, encode 0.78 s, verify 1.19 s, explain 1.18–1.35 s | |

## 4. Method: golden record/replay (`scripts/golden_regression.py`)

`record` drives the real HTTP routes in-process for the six library scenarios (two turns each, speakers A and B:
suggestions, 7 formats, strategies, two explanations, decompose, design with two rule/device settings, verify, cache
hits, evolution state, three conditions, a Fresh Inference run) plus the eight Cue Engine scenarios (virtual clock)
and two chat conversations; every model exchange is stored under its exact request body (346 exchanges, 537 s).
`replay` answers only from that store: a changed prompt/schema/option is a hard miss; given identical model outputs,
all deterministic code (validation, grounding, reducer, planner, specs, preservation, caches, trace stage
structure, cue gates) must produce identical normalized output (timings, timestamps, random ids removed; ids mapped
to ordered placeholders). Self-check: two replays of unchanged code identical; a one-character prompt edit → misses;
a one-character label-limit change → 6/6 scenarios differ. Recordings live in a scratch directory (synthetic
scenarios, but kept out of git); re-record after any intended prompt change.

## 5. Before / after

| Metric | Before (`c63b00f`) | After (this branch) | Change |
|---|---|---|---|
| Backend unit tests | 219 passed | 224 passed (+5 new) | no failures |
| Frontend tests | 69 passed | 73 passed (+4 new) | no failures |
| Type-check / lint | clean / 1 warning | clean / same 1 warning | – |
| Integration (real models) | 18/18 | 18/18 | – |
| Golden replay (all Explorer/Evolution/Design Lab/Cue Engine/chat outputs) | reference | 0 differing sections, 0 misses, 0 unused answers | identical |
| Live pipeline, ko_conv_1 / ko_conv_2 (`bench_live.py`, real time) | finals 20 / 19 | 20 / 19; **text, speaker, status, audio times, end reasons identical** (stored finals compared) | identical |
| Final latency median / p95 | 583 / 1729 ms; 598 / 2018 ms | 578 / 1726; 598 / 1999 | noise |
| STT final median | 241 / 256 ms | 242 / 255 ms | noise |
| Diarization compute / label latency | 39.1, 37.5 ms; 908, 978 ms | 41.0, 37.5 ms; 908, 982 ms | noise |
| Cue decision median (live) | 755 / 832 ms | 716 / 890 ms | noise (LLM decisions vary per run) |
| `app.cue.evaluate` display latency | 1.67–2.20 s | 1.56–2.07 s | noise; cue texts vary as documented (D16) |
| GPU memory (our processes, from bench) | GPU 1 15.0 GB incl. test LLM; diar worker 932 MB on GPU 2 | same | – |
| Backend RSS / diar worker RSS | 851–859 / 1918 MB | 853–860 / 1917–1918 MB | noise |
| Browser resampler CPU per audio second (node 22, 128-frame blocks, 3 runs) | 48 kHz 81–93 ms; 44.1 kHz 78–92 ms | 48 kHz 5.6–6.1 ms; 44.1 kHz 81–84 ms | **48 kHz ~14× less**, bit-identical output; 44.1 kHz unchanged |
| `shared_interests` per evolution step (synthetic 20 / 100 / 250 interests per speaker) | 0.6 / 15 / 82 ms | 0.2 / 3.3 / 19 ms | ~4×, identical output; matters only for long scripts |
| Evolution step end-to-end with the real model | 1.60 s median | not re-measured (model-bound; the only code change on that path is above) | unavailable |
| Bundle (main / worklet / CSS) | 294.25 / 2.59 / 38.73 kB | 294.69 / 2.89 / 38.73 kB (same CSS hash) | +0.44 / +0.30 kB (new guards) |
| Simulator request waiting when its session is deleted mid-evaluation (real LLM, 3 trials) | 35 s (route timeout) | 0.3 s | fixed |

## 6. Issues found and what was done

Fixed (each its own commit with a test that fails on the old code, unless noted):
1. Microphone left open when stopped during the permission prompt (frontend; privacy).
2. Natural Mode kept re-feeding the old script after Reset / script / speaker change (wasted GPU calls).
3. Cue Simulator could stay "running" on a failed session creation and kept posting after unmount (no test: hook).
4. `/api/voice/status` error bodies were used as status (no test: hook).
5. Fresh Inference condition suggestions were served from the shared cache (violated D22).
6. Evolution call counter under-counted retries (instrumentation).
7. Closing a cue session left its evaluation running (held the single cue-model slot; waiting requests hung). The
   first fix missed a coalesced pending request — found by the real-stack check, fixed, test strengthened.
8. A disconnect during the max-duration stop did not wait for it (cue session closed under the flush).
9. VAD settings sent while a batch was processed could be lost (thread race).
10. Cue events sent from unreferenced tasks.

Performance: browser resampler (bit-identical), shared-interest matching (identical). Refactoring: one helper for
Natural Mode cue records; dead code (two unused imports, an unused constant, an unused method, a never-awaited Event,
a write-only dict) and a duplicate timestamp helper removed.

Reported, **not changed** (need a decision or have no measured benefit):
- Design Lab `verify` re-plans with default rules and device (`design.py`): with rules toggled, it can judge a
  different representation than the one shown (or report "no representation"). Fixing needs `rules`/`device` on the
  verify request (API change) or storing the effective plan.
- `represent`/`strategies` cache keys exclude evidence ids and rationale (not in the prompt, so the model output is
  correctly reused), but the echoed `suggestion` field then shows the first request's evidence ids.
- Design Lab stores evict FIFO (reads do not refresh recency); an active decomposition is evicted after 256 newer ones.
- One long evolution chain writes one trace per turn and can evict most of the 600-trace store.
- `MeasuredFrame` (Design Lab preview) re-measures and re-creates a ResizeObserver on every render; plausible cost,
  not profiled (no browser here).
- Lock pruning in `EvolutionService.snapshot` may let two chains for the same script/run interleave (theoretical).
- The private Ollama logs a failed outbound request to `ollama.com` ("cloud model show cache"). It carries no
  conversation data (model metadata), but it is outbound traffic; an Ollama setting to disable it was not evaluated.

## 7. Intentionally avoided

- No prompt, schema, model option, threshold, gate, rule or timing change; no API path/field change; no export format
  change; no GPU reassignment; no change to the system Ollama.
- No merge of the seven Explorer generation flows into one helper: their trace stage orders and result key orders
  differ, so a shared helper would change trace output or need many callbacks.
- No changes to the diarization worker buffers, speaker timeline, PCM decode or partial scheduling: measured
  earlier (D18) and again by review as negligible next to VAD/STT.
- No merge of the three frontend fetch helpers (user-visible error texts differ); no shared SVG marker component
  (changes markup bytes for no visible gain).
- No dependency removed: all runtime and dev dependencies are used (checked by import/usage).
