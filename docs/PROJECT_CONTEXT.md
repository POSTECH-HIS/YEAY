# TopicFlow — project context

Last reviewed: 2026-11-13 (YEAY scenario layer on `feat/yeay-scenarios`, D33, `docs/YEAY_DESIGN.md`). Previously 2026-11-12 (YouTube User Model on `feat/youtube-user-model`, off `feat/encoding-density` with
`feat/youtube-personalization` merged). Code is the source of truth. Design details: `docs/LIVE_VOICE.md`,
`docs/USER_MODEL.md`; measurements: `docs/EVALUATION.md`.

## Research goals

TopicFlow is part of an HCI research direction on **real-time, context-aware conversational cues that support
face-to-face communication while preserving the user's agency**. Interests: real-time conversational
assistance, just-in-time information, short textual cues, visual/pictorial cues, audience-aware communication,
cross-domain knowledge connections, user agency and conversational ownership, intervention timing, and
context-aware cue selection.

It started as a term project that recommends conversation topics (deepening / bridging / transition) from
Korean multi-turn text dialogue. That feature is one cue type, not the end goal. The system is being extended
towards live speech input (microphone → transcript → who-said-what) feeding a future **cue engine**.

## Architecture

```text
MacBook Chrome ──SSH -L 8000:127.0.0.1:8000──▶ GPU server, FastAPI on 127.0.0.1:8000 (also serves the built React app)
                                                │
  Chat tab: typed A/B turns ──HTTP /api/sessions──▶ ConversationService (in-memory sessions, condition, trigger policy)
                                                │       ├─▶ topics/retrieval (User Model × turns) ─▶ TopicRecommendationService (rec-v2)
                                                │       │      ─▶ Ollama qwen2.5:7b-instruct (local) ─▶ topics/context + topics/rank
                                                │       └─▶ UserModelService ─▶ SQLite PROFILE_DIR/profiles/<slot>/user_model.db
  User Model (#profile): Takeout extract / saved Data API JSON ─HTTP /api/usermodel/import─▶ usermodel/pipeline ─▶ same Ollama
  Live Voice Lab: mic ─AudioWorklet─ 16 kHz PCM16 ─WS /api/voice/ws─▶ LiveVoiceSession (one per connection)
                                                │       ├─▶ Silero VAD (CPU, ONNX) ─▶ utterance segmentation
                                                │       ├─▶ SttScheduler ─▶ faster-whisper large-v3-turbo (GPU 1)
                                                │       └─▶ SessionDiarizer ─▶ diarization worker process (GPU 2, own venv)
                                                │              Streaming Sortformer v2.1 + TitaNet voice similarity
                                                ├─▶ events back to the browser (partial / final / speaker.* / cue.*)
                                                ├─▶ SQLite backend/data/live_voice.db (finals, speakers, metrics; no audio)
                                                └─▶ UtteranceBus ─▶ Cue Engine (per session) ─▶ cue.* events on the same socket
  Cue Simulator: typed A/B turns ──HTTP /api/cue/sessions──▶ same Cue Engine (CueEngine.ingest, same UtteranceEvent)
  Cue Engine LLM: private Ollama 127.0.0.1:11435 on GPU 2 (scripts/run_cue_llm.sh), qwen2.5:7b-instruct
  Cue Explorer (#explore) / Evolution Explorer (#evolution): /api/explore ──▶ own client (single slot) on the same LLM
        └─ every model request captured into memory-only traces (Generation Inspector); optional `run` = Fresh Inference namespace
        └─ Representation Design Lab (#explore ⑦): locked suggestion → decomposition → rule plan → data-only specs → preservation checks
        └─ Encoding density (#explore ⑧): same decomposition → density low⊂medium⊂high × text/icon/icon+text/pictographic flow × granularity
```

### Main components (`topicflow/`)

| Area | Files | Role |
|---|---|---|
| App / config | `backend/app/main.py`, `middleware.py`, `config.py`, `__main__.py`, `ollama_client.py`, `text.py` | App factory (builds services, mounts each feature's routes), body-size + access-token middleware, CORS, static frontend; settings from env / `backend/.env`; shared text helpers (prompt sanitising, topic cleaning) |
| Chat + topics | `chat/` (`service.py`, `session_store.py`, `schemas.py`, `routes.py`), `topics/` (`recommender.py`, `context.py`, `retrieval.py`, `rank.py`, `trigger.py`, `evaluate.py`) | Text and forwarded voice turns, in-memory sessions (TTL), three conditions, trigger policy, retrieval → one LLM call (rec-v2) → filters/ranking, traces, feedback |
| User Model | `usermodel/` (`taxonomy.py`, `schemas.py`, `sources.py`, `pipeline.py`, `confidence.py`, `store.py`, `service.py`, `routes.py`), `profile/` (`service.py`, `store.py`, `schemas.py`, `routes.py`), `tools/takeout_extract.py` | Evidence from Takeout / Data API responses / user lists → categorized interests with explainable confidence; per-slot SQLite; edits; profile slots |
| YEAY scenario layer | `replay/` (`data/scenarios.json`, `data/samples.json`, `samples.py`, `scenarios.py`, `service.py`, `routes.py`, `evaluate.py`), `topics/flow.py`, frontend `components/LiveConversation.tsx`, `components/ReplayView.tsx`, `hooks/useReplay.ts`, `yeay/view.ts` | Scenario Replay of seven scripts A–G through the real chat pipeline (synthetic personas or own profile), presentation policy (flow), mobile Live Conversation screen (`#live`); design in `docs/YEAY_DESIGN.md` (D33) |
| Optional YouTube search | `chat/youtube_search.py` | Data API search behind a flag (off by default), grounded regeneration |
| Live Voice | `backend/app/voice/` | `protocol.py` (WS protocol v1, `UtteranceEvent`), `routes.py`, `session.py`, `vad.py`, `stt.py`, `scheduler.py`, `store.py`, `bus.py`, `service.py`, `diagnose.py` |
| Diarization | `backend/app/voice/diarization.py`, `backend/diar/sortformer_worker.py`, `app/voice/diar_eval.py` | Worker process manager, speaker timeline, A/B identity manager, evaluation tool |
| Cue Engine | `backend/app/cue/` | `state.py` (conversation state + evidence), `llm.py` (prompts, validation, visual graph), `engine.py` (gates, two-stage decision, lifecycle, staleness), `routes.py` (status, simulator, controls), `evaluate.py` (real-model scenario replay), `scenarios/` |
| Explorer | `backend/app/explore/` | `script.py` (one parser), `library.py` + `scenarios/`, `service.py` (suggestions, representations, information-type strategies, explanations), `evolution.py` (evolution state reducer, condition suggestions), `trace.py` (execution traces, bounded trace store, run registry), `routes.py`; Representation Design Lab: `semantics.py` (decomposition schema + grounding validation, relation-type table, policy constraints), `planner.py` (families, design-hypothesis rules R1–R11, act→icon map, device profiles), `encoding.py` (encode-v2 words, deterministic specs, per-component preservation, properties, verify-v1), `design.py` (service: lock/decompose, plan+encode+validate, verify, density); encoding density: `density.py` (components, density selection, density-v3 texts, checks, coverage contract, matrix), `pictograms.py` (picto-v2 vocabulary, icon sets, flow grammar) |
| Frontend | `frontend/src/` | `hooks/useConversation.ts`, `hooks/useLiveVoice.ts`, `audio/` (resampler, worklet, mic), `voice/liveVoiceClient.ts`, `voice/chatForwarder.ts`, `voice/cueModel.ts`, `voice/cueLayout.ts`, `components/LiveVoiceLab.tsx`, `components/CuePanel.tsx`, `components/CueView.tsx`, `components/CueSimulator.tsx`, `hooks/useCueSimulator.ts`, `components/explore/` (`ExplorerView`, `EvolutionView`, `EvolutionViews`, `Inspector`, `StrategyFormats`, `Comparison`, `RunPanel`), `explore/evolution.ts` (pure view derivations), `explore/taxonomy.ts` (cue design space), `explore/relationalLayout.ts`, `explore/inspect.ts`, `explore/runner.ts` (Fresh Inference state machine), `explore/runRecord.ts` (run export), `explore/design.ts` + `components/explore/DesignLab.tsx` + `DesignCues.tsx` + `hooks/useDesignLab.ts` (Representation Design Lab), `explore/density.ts` + `explore/pictograms.ts` + `components/explore/DensityLab.tsx` + `Pictographs.ts` (encoding density, text-free renderers), `hooks/useExplorer.ts`, `hooks/useEvolution.ts`, `hooks/useRunner.ts` |
| Scripts | `scripts/` | `fetch_voice_fixtures.py` (STT test audio), `fetch_diar_eval.py` (diarization eval set), `ui_smoke.py`, `bench_live.py` (real-time pipeline benchmark), `golden_regression.py` (record/replay behaviour gate for refactoring, D25), `run_cue_llm.sh` |

### Data flow and time bases (Live Voice)

- Browser resamples to 16 kHz mono PCM16, sends 40 ms frames `[uint32 LE seq][PCM16]`.
- Server timeline: sample 0 = first accepted frame. VAD, STT and diarization all use this sample timeline
  (`*_ms` fields = audio time). Latencies use monotonic clocks; `server_time` is wall clock for logging.
- Utterances: VAD segments → periodic partials (provisional, ~0.7 s, never stored) → one final per utterance
  (stored once, published once on the bus).
- Speakers: diarization frames (80 ms) → per-utterance attribution `A | B | unknown` with
  `confirmed | provisional | unknown` status; later evidence emits `speaker.revised` for the same utterance id.

## Models (local only)

| Purpose | Model | Where | Notes |
|---|---|---|---|
| Topic recommendation | `qwen2.5:7b-instruct` (Ollama, Q4_K_M) | system Ollama, GPU 0 (mostly CPU offload) | rec-v2: median 15.1 s vs 9.3 s for the old prompt on the same dialogue (4 runs each, 2026-11-12); old prompt median 6.9 s in 2026-10-15 |
| User Model build | same | same | label-v3 + group-v3, ~140–155 s per real Takeout sample (5 chunks) |
| STT | faster-whisper `large-v3-turbo`, float16, CTranslate2 | GPU 1 | finals beam 5, partials greedy; whisper `vad_filter` off |
| VAD | Silero VAD v6 (ONNX, bundled with faster-whisper) | CPU | 32 ms windows, streaming state per session |
| Diarization | `nvidia/diar_streaming_sortformer_4spk-v2.1` (NeMo 3.0.0) | GPU 2, worker venv | chunk 6 + right context 7 frames (1.04 s input latency) |
| Voice similarity | `nvidia/speakerverification_en_titanet_large` | same worker | centroids per model speaker; only similarities leave the worker |
| Explorer (suggestions, 7 formats, strategies, explanations, evolution) | `qwen2.5:7b-instruct` | same private instance, own client | explore-v5, strategy-v2, explain-v1, evo-v1; median 0.85 / 2.4 / 1.8 / ~0.9 s per call (EVALUATION §9) |
| Encoding density (⑧) | `qwen2.5:7b-instruct` | same client | density-v3 (one call, 0.6–2.5 s, median ~1.1 s); icons/flows deterministic (picto-v2) (EVALUATION §12) |
| Representation Design Lab | `qwen2.5:7b-instruct` | same client | decompose-v2 (~2.5–2.9 s), encode-v2 (~0.7 s), verify-v1 (~1.2 s, optional); plan-rules-v1 deterministic (EVALUATION §10, measured on a GPU-1 instance) |
| Conversational cues | `qwen2.5:7b-instruct` (same model files) | private Ollama on GPU 2 (:11435) | two calls per cue (decision ~0.6–1.2 s, content ~0.6–1.1 s); warmed at backend start, kept resident with `CUE_KEEP_ALIVE=-1`; falls back to the system service if `CUE_OLLAMA_BASE_URL` is unset |

## Development environment

- Remote Debian GPU server, 3× RTX 3090 visible (GPU 0 mostly used by other jobs), NVIDIA driver supports CUDA
  13.4; no system CUDA toolkit (CUDA libs come from pip wheels). Python 3.11, Node 20+.
- Local MacBook + Chrome via SSH local port forwarding (`ssh -N -L 8000:127.0.0.1:8000 <user>@<gpu-server>`).
- Venvs: `topicflow/backend/.venv` (FastAPI, faster-whisper, onnxruntime), `topicflow/backend/.venv-diar`
  (torch 2.11.0+cu128, nemo_toolkit[asr] 3.0.0). Local config: `topicflow/backend/.env` (git-ignored).

## Running locally

```bash
cd ~/projects/termproj/topicflow
(cd frontend && npm run build)            # dashboard served by the backend at :8000
cd backend && .venv/bin/python -m app     # logs "stt ready" and "diarization ready ... cuda:2"
# laptop: ssh -N -L 8000:127.0.0.1:8000 <user>@<gpu-server>  →  http://localhost:8000  (Live Voice Lab: #voice)
```

Full setup (venvs, CUDA wheels, diarization env, eval data) is in `topicflow/README.md` (Korean).

## API contracts (summary)

- HTTP chat: `GET /api/health`; `POST /api/sessions`; `GET|DELETE /api/sessions/{id}`;
  `POST /api/sessions/{id}/reset`; `POST /api/sessions/{id}/turns` with `{speaker: "A"|"B", text, source: "text"|"asr"}`.
- Chat API details: LLM failures (unreachable, timeout, invalid output) still return `200` for a turn (the turn is
  stored) with `recommendation.status="error"`, `error_type` and a user message; the previous suggestions stay.
  With `TOPICFLOW_DEBUG=true` OpenAPI docs are at `/api/docs`.
- Topic recommender (`topics/recommender.py`): last 12 turns within a 4,000-character budget plus remembered interests
  (≤ 12) and already-suggested topics (last 15); instructions only in the system message; turns as JSON inside
  `<conversation_data>` with `<`/`>` replaced, plus a do-not-follow reminder after the data; structured output
  (`interests → current_topic → should_suggest → suggestions[≤3]`) validated with Pydantic, one retry; filters:
  ≤ 4 words / 20 chars, Hangul required, no CJK leakage, no reordered duplicates, not the current topic, a topic
  at most 3 times per session; no LLM call for a single turn.
- Scenario Replay (`/api/replay`, D33): `GET /scenarios`, `GET /scenarios/{id}`, `POST /runs` (`{scenario_id, model:
  sample|profile}`), `POST /runs/{id}/step` (next scripted turn into every lane; per-lane trigger, latency, context, flow,
  links, cards; candidates in debug mode), `GET|DELETE /runs/{id}`. `SessionOut.flow` = `{state, reason}`.
- Voice: `GET /api/voice/status`; WebSocket `/api/voice/ws` (protocol v1, documented in
  `backend/app/voice/protocol.py`): first message `session.start` (language, VAD overrides, `diarization`),
  then binary frames, `session.config`, `session.stop`. Server events: `session.ready`, `audio.status`,
  `vad.speech_start|end`, `transcript.partial|final|empty`, `speaker.registered|change|revised`,
  `diarization.status`, `session.error`, `session.stopped`. Changes must be additive (backward compatible).
- Research data: `GET /api/voice/sessions/{sid}/utterances` (predicted / revised / corrected speakers + history),
  `POST /api/voice/sessions/{sid}/utterances/{uid}/speaker` (manual correction, same Origin only).
- Cue Engine: `GET /api/cue/status`, `GET /api/cue/scenarios`; simulator sessions `POST /api/cue/sessions`,
  `POST /api/cue/sessions/{id}/utterances` (`{speaker, text, wait}` → decision), `…/config`, `…/trigger`
  (`force` = development only), `…/dismiss`, `…/reset`, `GET …/{id}` (snapshot + events), `DELETE`. Voice
  sessions: `session.start.cue` config and WebSocket messages `cue.config|trigger|force|dismiss|reset`; server
  events `cue.context|state|decision|update|suppressed|config|reset`.
- Cue Explorer (`/api/explore`, research tool, enabled only with the cue LLM): `GET /status`, `GET /library`
  (built-in scenario metadata: id, title, description, category, language, roles, file, turns, checksum; never
  sent to the model), `GET /library/{id}`, `GET /scripts`,
  `GET /scripts/{name}` (`[A-Za-z0-9_.-]+\.txt` inside `EXPLORE_SCRIPT_DIR`, ≤ 64 KB, no traversal or symlink
  escape), `POST /parse` (`{text, name, format: auto|txt|json|csv, source: upload|paste}` → turns `t1…`, `errors`
  with line numbers / JSON indices, id = hash of the parsed turns, the same for every format and source; body
  limit 160 KB on this path only), `POST /suggestions`
  (`{script, turn, assisted_speaker}` → ≤ 3 grounded candidate social actions), `POST /representations`
  (`+ suggestion` → keyword, short_text, full_sentence, icon_only, icon_label, diagram, pictorial, each with
  status, complexity, heuristic fidelity flags and the model's stated limitation; 422 if evidence is after
  `turn`). Results carry `context_hash` (exactly the visible turns), `script_id` and `config` (model, prompt
  version, temperature, num_predict, num_ctx, context window). POSTs require an allowed Origin. Only turns `≤ turn`
  reach the model; scenario metadata and file names never do. A script with parse errors is not loaded by the UI.
  Batch analysis ("Analyze Scenario") is client-driven: sequential calls to these endpoints (or, for Natural
  Mode, a separate cue simulator session that is deleted afterwards); the explore client allows one LLM call at a
  time. Separate from the Cue Engine
  (its own client and LRU cache; no effect on cue state or statistics).
- Evolution Explorer (same router, same access rules, cue LLM required): `POST /api/explore/evolution`
  (`{script, turn}` → state after `turn`: topics with parent/status/support/mentions/returns, transitions, connections,
  interests, threads, directions, shared interests, `events` of this turn, `update` diagnostics; computed from turns
  1..turn only, missing prefixes computed in order, cached by a hash chain over the turns + model config; a transport
  error is returned uncached with `status: "error"`), `POST /api/explore/evolution/suggestions`
  (`{script, turn, assisted_speaker, condition: current_turn|window|evolution}` → candidates with the condition's
  `input` description; evolution candidates carry `state_refs`; `insufficient_context` without a model call).
  `GET /api/explore/status` adds `evolution` (config + call counter).
- Generation Inspector / strategies / Fresh Inference (same router and access rules): every explore and evolution
  request accepts an optional `run` (`[A-Za-z0-9_-]{1,40}`): an isolated cache namespace (evolution chains start from
  the empty state). Results carry `trace_id`, `trace` (executed stages with ms/status, per-call attempt counts),
  `cache_status` (`hit|miss`), `generated_at`, `run`; a hit adds `request_trace` (the lookup) and keeps the original
  trace; evolution snapshots carry these inside `update` plus top-level `cache_status`/`run`.
  `POST /api/explore/strategies` (body as representations → `strategies`: semantic_anchor, social_action, relational
  {structure, slots, structure_reason}, scaffold, ready_response, progressive {levels}); `POST /api/explore/explain`
  (`+ target`: `suggestion` or a format key; 409 until that format was generated; result `kind:
  model_generated_explanation` + disclaimer); `GET /api/explore/traces/{id}` (full trace: exact request bodies, raw
  outputs, validation; 404 when evicted), `DELETE /api/explore/traces`; `POST /api/explore/runs/{run}/cancel`,
  `GET /api/explore/runs/{run}`. Status adds `traces`, `social_acts`, `relational_structures`,
  `strategy_prompt_version`.
- Representation Design Lab (same router and access rules, cue LLM required): `POST /api/explore/design/decompose`
  (body as representations → `decomposition_id` (locked, memory-only LRU 256), `decomposition` (claims with observed /
  inferred / hypothetical, action, referent, target, relation with type-table direction/layout, essential/optional,
  constraint flags with policy/model source, uncertainty, does_not_prescribe), `events`, `evidence`; 422 for evidence after
  `turn`); `POST /api/explore/design/representations` (`{script, turn, assisted_speaker, decomposition_id, rules: {R…: bool},
  device: phone_overlay|near_eye|minimal, run?}` → `plan` (rules with enabled flags, features, per-family status / rules /
  reasons / expected loss / requirements / variant), `encoding` (model words), `representations` (per family: status, error,
  data-only `spec`, issues, `properties`, `preservation`), trace fields; 409 if the decomposition was evicted, 422 if it
  belongs to another script/turn/speaker); `POST /api/explore/design/verify` (`+ family` → `kind: model_judgement`
  verdicts; 409 before representations). Status adds `design` (prompt versions, families, rules, devices, relation types).
  `POST /api/explore/design/density` (`{script, turn, assisted_speaker, decomposition_id, limits?: {phrase_max_words,
  sentence_max_words, two_sentences_max_words}, run?}` → `components`, `selection` (low/medium/high component ids,
  sentence split), `coverage_plan`, `cells` (one per modality × density × granularity: status ok / invalid / ambiguous /
  unsupported / unavailable / error, reason, errors, warnings, data-only `spec`, `coverage`, `properties`, `rules`,
  `generator`, `baseline`), `generated` (raw model words), `config` (rules with kind, vocabulary, limits), trace fields;
  409 without a retained decomposition, 422 for another script/turn/speaker; limits clamped).
- Chat recommendation (rec-v2, D29–D31): `POST /api/sessions/{id}/condition` (`{condition: context_only|youtube_only|
  context_youtube, profile_speaker}`), `…/refresh` (round now), `…/feedback` (`{suggestion_id, action: used|helpful|
  not_helpful|dismissed}`, memory only), `…/compare` (all three conditions, identical inputs, `conditions` map; old
  `conversation`/`personalized` keys kept), `…/mode` kept (mapped). `SessionOut` adds `condition`, `profile_name`,
  `context` (topics, transition, entities, expressed interests with speaker, questions, direction, opportunities);
  debug only: `traces` (last 20 rounds: trigger/held, links, offered ids, raw candidates, ranking factors, rejections,
  stage ms, final) and `feedback`. Suggestions add `id`, `source` (context|youtube), `explanation`; debug only:
  `connection_type`, `context_turns`, `score`, `factors`, `engagement`. `RecommendationInfo` adds `condition`, `trigger`,
  `held`; `personalization` ∈ used|no_profile|no_relevant_interest|insufficient_data|not_applicable.
- User Model (`/api/usermodel`, access token; slots under `/api/profiles*`): `GET` (slots, job, model, legacy extract,
  threshold), `POST /import` (Takeout extract | Data API subscription/video/playlistItem list response | user list; 5 MB),
  `POST /rebuild`, `PATCH /interests/{i_xxxxxxxx}` (name, categories, related topics, confirm, participation, status,
  visibility), `POST /interests` (manual), `DELETE /interests/{id}` (remembered as rejected), `GET /interests/{id}/evidence`,
  `GET /edits`, `DELETE` (data of the active slot). Voice `session.start` accepts `token` (required when the server has one).
- Downstream (cue engine) interface: `app.state.voice.bus.subscribe(async handler(UtteranceEvent))` and
  `bus.subscribe_revisions(...)`. `UtteranceEvent` = session_id, utterance_id, text, language, source
  (`asr`|`text`), speaker, speaker_status, speaker_confidence, audio_start_ms, audio_end_ms, event_time.
  A text chat simulator can publish the same schema (`bus.text_utterance`).

## Privacy and security assumptions

- No authentication: loopback binding + SSH tunnel is the access control. WebSocket and correction endpoint
  require a same-origin (or configured CORS) Origin header — a browser-isolation measure, not authentication.
- All inference is local; no audio or transcript leaves the server. Raw audio is never stored. Chat sessions are
  in memory only. Live Voice finals, speaker labels and metrics go to `backend/data/live_voice.db`
  (dir 0700, file 0600). Logs contain codes and numbers, never transcript text.
- Cue Explorer: built-in scenarios are synthetic and committed (`backend/app/explore/scenarios`); uploaded and
  pasted scripts are untrusted data, parsed only, held in memory (≤ 32) and never written to disk; exports (JSON,
  CSV with formula-like cells neutralized) are browser downloads only and contain conversation text — keep them
  out of git.
- Evolution Explorer: states and condition suggestions are in-memory caches only (never written to disk); logs carry
  turn numbers and latencies, no text.
- Generation traces (Explorer): the exact prompts (conversation text) and raw outputs, in a bounded in-memory LRU only
  (default 600 traces; `EXPLORE_TRACE_PROMPTS=false` drops prompts), never on disk or in logs; no endpoint URL or
  credentials in them; clearable from the API. Run exports (with prompts only when ticked) are browser downloads.
- Speaker embeddings exist only inside the diarization worker's memory for one session.
- User Model (D28): evidence and interests in `PROFILE_DIR/profiles/<slot>/user_model.db` (0700/0600) behind the access
  token; prompts get interest names / related topics / connection only (no titles); suggestions cannot contain evidence
  titles, channel names or YouTube words (filtered); recommendation traces and feedback are session memory only; logs
  carry counts and ids. Interests heard in conversation are never written into a User Model.
- Limits: 1 s per frame, 5 s inbound queue, 4 voice sessions, 2 h per session, 8 s diarization backlog;
  chat: 500 chars/turn, 16 KB bodies, 100 sessions.

## Architectural constraints

- One GPU worker thread serializes STT for all sessions (finals before partials, partials coalesced).
- One diarization worker process serves all sessions sequentially; its environment is isolated from the backend.
- faster-whisper has no native streaming decoder: "live" text is re-transcription of the growing utterance.
- Diarization adds ~0.15–0.5 s to final emission (finals wait up to `DIAR_FINAL_WAIT_MS` for speaker coverage).
- Cue Engine: one evaluation per session at a time, one LLM request at a time (bounded wait, no queue); cue
  state is in memory per session; utterance → displayed cue ≈ 1.5–2.1 s on GPU 2.
- `feat/youtube-personalization` is merged into `feat/youtube-user-model` (D27); the WebSocket checks the access token
  inside `session.start`, never in the URL.
- Recommendation rounds share the system Ollama with User Model builds; one round ≈ 11–18 s there (CPU offload).
