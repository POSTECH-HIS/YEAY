# TopicFlow — decision log

Newest last. Each entry: decision, rationale, alternatives, consequences, revisit when. Dates are when the
decision was made; code is the source of truth if this log and the code disagree.

---

### D1 · 2026-10-13 · All inference is local; no external AI APIs
- **Decision:** LLM (Ollama `qwen2.5:7b-instruct`), STT, VAD and diarization run on the lab GPU server.
- **Rationale:** conversations are sensitive research data; no data-processing agreements for cloud APIs.
- **Alternatives:** hosted LLM/STT APIs (better quality/latency, but data leaves the server).
- **Consequences:** model choice is limited to what fits 3090s next to other jobs; recommendation latency
  ~6–9 s because GPU 0 is busy.
- **Revisit:** only with explicit participant consent and a documented data-handling plan.

### D2 · 2026-10-13 · Loopback binding + SSH tunnel instead of authentication
- **Decision:** FastAPI/Vite/Ollama bind to `127.0.0.1`; the researcher connects via `ssh -L`. No login.
- **Rationale:** single-researcher prototype; a tunnel gives authenticated access without building auth.
- **Alternatives:** app-level auth (cost, risk of a weak home-made scheme); VPN/tailnet (used for phones, see README).
- **Consequences:** anyone with a shell on the server can reach the services; Origin checks only stop other
  browser pages. `feat/youtube-personalization` adds a shared access token.
- **Revisit:** before any non-loopback exposure, multiple users, or participant devices on other networks.

### D3 · 2026-10-13 · Chat sessions in memory only
- **Decision:** text conversations live in an in-memory store (TTL 1 h, caps), lost on restart.
- **Rationale:** minimise stored personal data for the term-project scope.
- **Consequences:** no study data from the chat tab; Live Voice keeps its own SQLite (D8).
- **Revisit:** when a study protocol needs persisted chat logs.

### D4 · 2026-10-14 · One branch per feature; `main` only via pull requests; no force-push
- **Decision:** `feat/live-voice`, `feat/youtube-personalization`, … off `main`.
- **Rationale:** chat, YouTube personalization and microphone input are developed and evaluated independently.
- **Consequences:** branches diverge (e.g. access token exists only on the YouTube branch); merges need care.

### D5 · 2026-10-14 · Backend serves the built frontend on the same origin (:8000)
- **Rationale:** one SSH tunnel, same-origin WebSocket (Origin check works, no CORS needed), `localhost` is a
  secure context so `getUserMedia` works.
- **Alternatives:** Vite dev server + proxy (still supported for development on :5173).

### D6 · 2026-10-14 · STT = faster-whisper `large-v3-turbo` on GPU 1, chunked re-transcription
- **Decision:** model loaded once and reused; partials re-transcribe the growing utterance every ~0.7 s
  (greedy), finals once per utterance (beam 5). Whisper's internal `vad_filter` is off; Silero VAD segments.
- **Rationale (measured on 6 ko/en fixtures):** turbo had medium-level CER (2.9% ko / 4.3% en) at ~238 ms per
  final vs 324 ms for medium; small was faster but less accurate.
- **Alternatives:** small / medium / large-v3; token-level streaming decoders (not available in faster-whisper).
- **Consequences:** this is buffered re-inference, not native streaming; one GPU worker serialises all sessions
  (finals before partials, partials coalesced).
- **Revisit:** if latency/accuracy on real conversational audio is poor, or a native streaming ASR is adopted.

### D7 · 2026-10-14 · Browser-side resampling to 16 kHz PCM16; WebSocket protocol v1, additive changes only
- **Decision:** AudioWorklet captures, resamples (anti-aliased) and sends 40 ms frames `[uint32 seq][PCM16]`;
  JSON control/events with `protocol`, `event_seq`, audio-time `*_ms`, monotonic latencies.
- **Rationale:** smallest upload, exact sample timeline on the server, measurable drops via sequence gaps.
- **Consequences:** new fields/events must be optional so older clients keep working.

### D8 · 2026-10-14 · Privacy defaults for voice data
- **Decision:** never store raw audio; store only finals, speaker metadata, configuration and metrics in
  `backend/data/live_voice.db` (0700/0600, git-ignored); never log transcript text; mic starts only on click.
- **Revisit:** an optional consented recording mode would need explicit study approval and a retention plan.

### D9 · 2026-10-14 · `UtteranceBus` + `UtteranceEvent` as the cue-engine interface
- **Decision:** committed utterances are published in one schema (`source: "asr" | "text"`), so a future cue
  engine can be driven by the microphone or by a text chat simulator; handlers run as isolated tasks.
- **Consequences:** cue logic stays out of the STT/diarization pipeline.

### D10 · 2026-10-15 · Diarization = Streaming Sortformer v2.1 in an isolated worker process
- **Decision:** `nvidia/diar_streaming_sortformer_4spk-v2.1` (NeMo 3.0.0, torch 2.11.0+cu128) runs in
  `backend/.venv-diar` as one worker process (stdin/stdout binary protocol), pinned to GPU 2 with
  `CUDA_VISIBLE_DEVICES`. Low-latency streaming config: chunk 6 + right context 7 frames (1.04 s).
- **Rationale:** designed for streaming with a persistent speaker cache; not gated; measured RTF 0.07 and
  ~1.3 GB. Isolation keeps PyTorch/NeMo from destabilising the FastAPI/CTranslate2 environment.
- **Alternatives:** pyannote community-1 (gated, offline-oriented; possible offline baseline); NeMo inside the
  backend venv (dependency conflicts, crash risk in the API process); newer Nemotron-3-Diarization (not evaluated).
- **Consequences:** live chunking reproduces NeMo's offline streaming exactly (verified, max diff 0.0005).
  NeMo creates tensors on the *current* CUDA device, so the model must run as `cuda:0` inside a pinned process
  (other indices crash with "illegal memory access").
- **Revisit:** if accuracy on real Korean room audio is poor, or a better streaming diarizer appears.

### D11 · 2026-10-15 · Speaker identity: A/B by evidence, unknown instead of guessing, explicit revisions
- **Decision:** a model speaker gets a label after 1.2 s of clean speech (first = A, second = B, max two);
  TitaNet voice similarity (≥ 0.6) merges a model speaker into an existing label when Sortformer splits one
  voice; third voices stay `unknown`. Utterances: one speaker ≥ 75% of activity → that label (`confirmed` if
  ≥ 0.8 s and confidence ≥ 0.6, else `provisional`); otherwise `unknown` (`multiple_speakers`) with segments.
  Finals wait ≤ 1.5 s for speaker coverage; later changes are `speaker.revised` events (same utterance id).
  Manual corrections are stored separately and never change the model state. Embeddings never leave the worker,
  are not persisted and not shared across sessions.
- **Rationale:** stable labels over aggressive guesses; turn order is never used; evaluation needs model
  predictions and researcher corrections side by side.
- **Measured:** similarity same voice 0.88–0.92 vs different voices −0.01–0.42; the merge fixed a session in
  which B's first turn appeared on a separate model speaker (9/19 → 19/19 turns).
- **Consequences:** finals appear ~0.15–0.5 s later; mixed-speaker utterances are not split yet; labels
  restart after reconnecting.

### D12 · 2026-10-15 · Forwarding voice finals to the chat engine is append-only
- **Decision:** finals only, in order, at most once, serialized behind the conversation's in-flight turn.
  Speaker = researcher correction > model A/B; `unknown` waits 4 s for a revision, then is held (never an
  invented label). Revisions after sending do not change the sent turn or its recommendation; they are shown and
  published via `bus.subscribe_revisions`.
- **Alternatives:** editing past chat turns and regenerating recommendations (changes what the user saw).
- **Revisit:** when the cue engine defines its own consistency rules.

### D13 · 2026-10-15 · Project memory lives in the repository
- **Decision:** `CLAUDE.md` (rules) + `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/DECISIONS.md` at the
  git root, updated at the end of each task; code/tests/history override the docs when they disagree.
- **Rationale:** sessions restart often; the researcher should not have to re-explain goals and decisions.

### D14 · 2026-10-15 · Cue Engine: deterministic gates + two-stage local LLM (when, then what)
- **Decision:** after each committed utterance, cheap gates first (minimum context, a cue is visible, cooldown,
  the assisted user just asked a question); then stage 1 (state update + NO_SUPPORT / HOLD / SUPPORT_NOW /
  SUPPRESS + one-sentence reason); only for SUPPORT_NOW stage 2 (one suggestion: keyword + brief text + source
  concepts). Strict validation (reject, never truncate; evidence ids must exist), (near-)duplicate suppression,
  one visible cue, coalesced evaluation per session, context-version staleness, timed lifecycle.
- **Rationale:** not every turn needs a cue; separating WHEN from WHAT makes decisions observable and avoids
  generating content that is then thrown away; gates save LLM calls at moments that are clearly wrong.
- **Alternatives:** one combined call (fewer round trips, but WHEN/WHAT not separable for analysis); a fixed
  rule like "every 3 turns" (rejected by design); evaluating on partials (too frequent; left as a hook).
- **Consequences:** ~1.5–2.1 s from a final utterance to a displayed cue; cues are delayed when people speak
  quickly (stale results are discarded). The visual graph is built deterministically from the same suggestion,
  so representation comparisons are not confounded.
- **Revisit:** after real-conversation studies (timing, usefulness), or if a faster/larger model is adopted.

### D15 · 2026-10-15 · Cue LLM on a private Ollama instance on GPU 2
- **Decision:** `scripts/run_cue_llm.sh` runs a second Ollama (127.0.0.1:11435, `CUDA_VISIBLE_DEVICES=2`, same
  model files) and the backend points `CUE_OLLAMA_BASE_URL` at it; the system service (GPU 0) is untouched.
- **Rationale (measured):** the system service runs the model 69% on CPU (~18 tok/s, ~1.8 s warm per cue-style
  call) because GPU 0 is nearly full; the private instance runs 100% on GPU 2 (~100 tok/s, 0.34 s warm).
  Diarization on the same GPU was not slowed (37.5 ms/chunk with and without); STT stays alone on GPU 1.
- **Alternatives:** change the system service's GPU (affects other users/jobs); put the LLM on GPU 1 with STT
  (more memory, but compute contention with STT); bigger model (not installed, not measured).
- **Consequences:** one more process to start by hand; GPU 2 headroom ~1.8 GB with both loaded.
- **Revisit:** if GPU 2 fills up, or when a larger cue model is evaluated.

### D16 · 2026-10-15 · Prompt changes are measured on the curated scenarios
- **Decision:** prompt/validation changes are compared on `backend/app/cue/scenarios` with `app.cue.evaluate`
  (real model) before being kept. v1 → v3 changes: compact one-line JSON (output tokens −45%, decision 1.8 → 1.1 s
  median), category guidance with the research examples, keyword forms per category, explicit user perspective
  and output language, a ban on generic keywords, rejection of symbol-joined keywords and of "connections" that
  just repeat one source concept.
- **Consequences:** better cues on 02/08, faster; still model-limited on analogies and transitions. 8 scenarios
  are a small, hand-written set: avoid overfitting to them.

### D17 · 2026-10-15 · Cue model residency and warm-up; recommender stays on the system service
- **Decision:** the backend warms the cue model at startup when a dedicated `CUE_OLLAMA_BASE_URL` is set (same
  `num_ctx` as cue requests), and `CUE_KEEP_ALIVE` (default `15m`, unchanged) is sent with cue requests; the
  local deployment uses `-1` on the private instance. The topic recommender keeps using the system service.
- **Rationale (measured):** after an unload a decision costs 3.8–5.2 s instead of ~0.4 s; first decision after a
  backend start went 4.5 → 1.2 s. Warming with a different `num_ctx` was useless (Ollama reloads), and the string
  `"-1"` is rejected by Ollama (sent as a number). Moving the recommender to the private instance would cut its
  latency 6.9 → 0.95 s, but its `num_ctx` 8192 vs cue 4096 would make one single-slot instance reload between
  the two; aligning them changes a model parameter of the recommender (out of scope for maintenance).
- **Revisit:** if the recommender is used live together with cues (consider a second dedicated instance or an
  evaluated `num_ctx` change).

### D18 · 2026-10-15 · Maintenance pass: change only what is measured or clearly safer
- **Decision:** refactoring kept prompts, model options, thresholds and policies; optimizations were applied only
  with a measurement or a verifiable equivalence (event counts, SSR markup, CSS hash). Rejected after measuring:
  ring buffers in the diarization worker (0.56 ms CPU per second of audio) and the speaker timeline. Detailed
  measurements moved from the README to `docs/EVALUATION.md`; design notes to `docs/LIVE_VOICE.md`.
- **Consequences:** steady-state latency and memory are unchanged (and not claimed to be better); improvements are
  start-up latency, model residency, UI render scope, test reliability and documentation.

### D19 · 2026-10-15 · Cue Explorer: suggestion first, then representations; isolated from the Cue Engine
- **Decision:** the Social Cue Representation Explorer separates *what* to suggest from *how* to show it. Stage 1
  asks the local model for ≤ 3 candidate social actions at a turn (no intervention decision); the researcher picks
  one; stage 2 renders that one action in 7 formats (keyword, short text, full sentence, icons only, icons + short
  label, diagram, pictorial). Visuals are deterministic SVG from validated structured output and a fixed icon
  vocabulary (lucide-react 1.48.0, pinned, ISC); a format the model cannot express faithfully is shown as a
  limitation, never silently replaced. It uses its own Ollama client and cache, so it does not change Cue Engine
  prompts, state or statistics; Natural Mode feeds the unchanged engine through the simulator API.
- **Rationale:** comparing formats is only meaningful when every format carries the same suggestion. Candidates
  are grounded (evidence ids within visible turns, key terms present in the conversation) because the model
  otherwise invents topics; prompt examples use a concept with no icon (explore-v4) after a dog example leaked a pet
  icon into unrelated turns.
- **Consequences:** fidelity flags are keyword heuristics and are labelled as such; there is no automatic scoring
  or ranking of formats (that needs people). The view is lazy-loaded (separate 43 kB chunk) so the main bundle is
  unaffected. Exports are local JSON downloads; nothing is persisted on the server.

### D20 · 2026-10-15 · Scenario Library and one import pipeline; batch analysis in the browser
- **Decision:** built-in scenarios live with the backend code (`app/explore/scenarios/*.txt`, dialogue only, plus a
  separate `catalog.json`), not in `frontend/public`, so the server owns turn slicing for every source. Library,
  server folder, upload and paste all go through one parser (txt/json/csv); the script id is the hash of the parsed
  turns, so the same dialogue behaves identically whatever its source or format. Scripts with parse errors are
  shown with line numbers but never loaded (a dropped line would shift every later turn). Uploads are read by the
  browser (type, size, strict UTF-8) and sent as text; nothing is written to disk. "Analyze Scenario" runs in the
  browser as sequential calls to the existing endpoints (cancellable, one call at a time; the explore client also
  serializes), instead of a server job queue. explore-v5 adds `show_interest` and `collaboration_opportunity`, names
  the assisted user in the context and replaces the café scene and date-specific example.
- **Rationale:** the user asked for arbitrary future scripts without code changes and for identical behaviour after
  loading. A client-driven batch needs no new server state, reuses the per-turn cache (a batch row opens instantly
  in the main view) and stops when the tab closes. The v5 changes were measured on all six scenarios (EVALUATION §7);
  two more rules showed no effect and were left out (D16).
- **Consequences:** `/api/explore/parse` alone accepts 160 KB bodies (64 KB of script text); other routes keep 16 KB.
  Scenario metadata is navigation-only and never reaches the model (tested). A cancelled batch can leave one
  in-flight LLM call finishing on the server. Natural batches depend on the wall-clock turn gap.

### D21 · 2026-10-17 · Conversation Evolution Explorer: incremental model deltas, deterministic state, one state for all views
- **Decision:** a research page (`#evolution`) separates three layers. (A) *Conversation evolution state*: after each
  utterance the local model returns only a delta (what the new utterance is about, its relation to the current
  topic — same / detail / different —, interests, connections, questions, possible directions); a deterministic
  reducer (`app/explore/evolution.py`) assigns stable ids (T/R/I/Q/D), merges repeated concepts by label, nests
  deepening as child topics (max depth 2), labels items observed / inferred / uncertain / suggested, removes
  unsupported speculative connections after 8 turns and records the events behind every change. (B) *Social
  suggestions* under three independently generated input conditions (current turn only / recent 16 turns = the
  existing request / 16 turns + state with validated `state_refs`). (C) *Representations* of one selected suggestion
  (existing endpoint) and a client-side single-cue lifecycle simulation. Six views (trail, branches, interest map,
  river, action paths, adaptive single cue) are pure functions of the same snapshots, in SVG without new dependencies.
- **Rationale:** the model only interprets one utterance at a time, so the state evolves incrementally instead of being
  regenerated per turn (stable layout, inspectable changes, no future context by construction: snapshot N is keyed
  by a hash chain over turns 1..N). Ids and merging live in code because the 7B model is unreliable at them (it used
  interest ids as topic ids; with an id-first schema it copied the current topic label for 30 turns — measured,
  EVALUATION §8). The state is speaker-neutral, so switching the assisted speaker or the view never calls the model.
  Conditions are generated separately because their inputs differ; pretending otherwise would confound comparisons.
- **Alternatives:** regenerate a whole topic graph per turn (unstable ids and layout, more tokens); embedding
  clustering for topics (another model and GPU memory; labels still needed); React Flow / a graph library (not
  installed; fixed lanes and columns in SVG are enough and keep layout deterministic); one combined
  state+suggestion call (would make the layers inseparable).
- **Consequences:** one model call per non-trivial utterance (~1.5–1.9 s median, a 39-turn script ≈ 1 min, cached
  afterwards, in memory only). Observed/inferred is a lexical heuristic for topics and interests; for connections
  "observed" only means the model cited an existing utterance. The single-cue lifecycle in Exploration Mode is a
  design simulation (pins, or directions proposed on 2+ consecutive model turns); the production intervention gate
  is unchanged and is what Natural Mode shows. Evolution-condition key terms are grounded in all visible turns plus
  observed state labels (the state summarises turns outside the 16-turn window).
- **Revisit:** if topic boundaries need to be stable across runs (temperature 0, or a two-pass merge), when a larger
  model is evaluated, or before any participant-facing use of the visualizations.

### D22 · 2026-10-18 · Generation Inspector from captured requests; Fresh Inference as cache namespaces, not a second pipeline
- **Decision:** every Explorer generation records a trace: the stages that actually ran (cache lookup, context
  selection, model call(s) with attempts and retries, validation, deterministic merge/composition) with durations, and
  each model request exactly as sent — captured by `OllamaClient.chat_json_stats(on_request=…)` just before the POST,
  plus the raw output and schema-validation result per attempt. Traces live in a bounded in-memory LRU
  (`EXPLORE_TRACE_LIMIT`, default 600) and are fetched by id (`GET /api/explore/traces/{id}`, Origin-checked);
  `EXPLORE_TRACE_PROMPTS=false` keeps stages and timings without prompts. Results carry `trace_id`, a stage summary,
  `cache_status`, `generated_at` and `run`; a cache hit keeps the original trace and adds `request_trace`.
  **Fresh Inference** is an optional `run` id on every explore/evolution request: it namespaces the server caches
  (evolution chains start from the empty state), and `POST /api/explore/runs/{run}/cancel` stops further model calls
  (checked before every attempt and between evolution chain steps). The browser runner reveals one utterance per step
  (manual or timed; the interval starts after a step finishes; no queue), aborts the in-flight fetch on cancel and drops
  late results. Cached Replay is the unchanged default.
- **Rationale:** showing a reconstructed prompt would misrepresent what the model saw; capturing the body at the
  client boundary guarantees correspondence. The existing pipeline already did genuine incremental inference (audit in
  EVALUATION §9); the only missing piece for "new inference on the same script" was cache isolation, so a run id is the
  minimal, honest change (no duplicate pipeline, no fake re-generation).
- **Alternatives:** disabling caches globally (slows ordinary exploration, changes behaviour for everyone); persisting
  traces to disk or SQLite (conversation text at rest; not needed for in-session inspection); streaming traces over a
  WebSocket (more surface, same information).
- **Consequences:** traces contain conversation text in memory (bounded, cleared on restart or `DELETE
  /api/explore/traces`); exports with prompts happen only on explicit request in the browser. Cancel cannot interrupt
  a request Ollama is already running (it finishes; nothing after it is sent). Each fresh run adds cache entries (LRU
  bounded). Live microphone input stays in the Live Voice Lab (UtteranceBus → Cue Engine already runs in real time);
  the Explorer only links to it.
- **Revisit:** if studies need persisted traces (consent + retention plan first), or if Ollama request cancellation
  becomes available.

### D23 · 2026-10-18 · Information-type strategies: one suggestion, a separate call, deterministic rendering per structure
- **Decision:** a second representation call (`strategy-v1`, `POST /api/explore/strategies`) renders the SAME selected
  suggestion as strategies that differ in the kind of information they carry: semantic anchor (concept only), social
  action (1–2 acts from a fixed vocabulary, no topic), relational structure (the model picks one of seven typed
  structures — concept link, shared overlap, question direction, perspective contrast, action choice, topic bridge,
  context reference — and fills that structure's slots; the frontend draws each structure with its own SVG layout),
  utterance scaffold (an unfinished opening, validated not to be a sentence), ready-to-say response (comparison
  baseline, marked as such) and progressive disclosure (an interaction strategy composed deterministically: anchor →
  context line + action → the suggestion). The original seven formats (explore-v5) are unchanged. The design space is
  described in `frontend/src/explore/taxonomy.ts` (cue-taxonomy-v1) as categorical design dimensions, never scores.
  Model explanations (`explain-v1`) are on demand and labelled as post-hoc text, separate from the trace.
- **Rationale:** the short-text formats were mostly shorter versions of the same sentence; the research question needs
  formats that change the *type* of information (concept vs action vs relation vs words). A separate call keeps
  explore-v5 results reproducible and both calls receive the identical `<suggestion>` block (tested), so differences are
  representational. Structure choice by the model + deterministic layout separates meaning, structure and rendering.
- **Alternatives:** extending the explore-v5 schema (longer output, changes existing results); a fixed category →
  structure mapping (simpler, but a category does not determine the relation; used only as a prompt hint); a graph
  library or image model (heavier; generic graphs were the problem).
- **Consequences:** one extra call per selected suggestion (~1.8 s median). The 7B model produced many invalid
  scaffolds (complete questions; 13–17/34 with strategy-v1, 6–7/34 after strategy-v2 asked for a connective/particle
  ending with examples, EVALUATION §9) and long or truncated slot labels; these are shown as invalid / warnings, never
  rewritten (EVALUATION §9). Whether any strategy is more usable or agency-preserving is untested (needs participants).
- **Revisit:** after participant studies, or with a larger model (scaffold and slot-length compliance).

### D24 · 2026-10-19 · Representation Design Lab: locked semantic decomposition, rule-based planning, data-only specs, per-component preservation
- **Decision:** a third Explorer layer (`#explore` section ⑦) separates *meaning* from *representation*. One selected
  suggestion is **locked** by decomposing it (decompose-v2) into action (fixed 18-act vocabulary), referent, target, a
  typed relation, essential vs optional meaning, constraints, uncertainty and what it does not prescribe, plus claims
  labelled observed / inferred / hypothetical with utterance ids. Code validates (hallucinated or future ids dropped and
  reported, "observed" claims without lexical support downgraded, endpoints grounded, speaker codes / copied fields /
  multi-concept referents reported) and stores it by id (memory, bounded). Planning is **deterministic** (plan-rules-v1):
  eleven rules R1–R11, each a documented design hypothesis that the researcher can switch off, decide per family
  candidate / caution / unsupported with reasons and expected loss. The model (encode-v2) writes only short words from
  the decomposition and the cited utterances; symbols, relations, layouts and scenes are built by code from allowlisted
  vocabularies (act→icon map, imageable icons, relation-type table that fixes direction and layout). Validation compares
  each representation with the decomposition per component (preserved / partial / omitted / contradicted /
  cannot_determine + basis); researcher corrections and an optional model check (verify-v1) are separate and labelled.
  Project policy constraints (no exact wording, no invented experience) are applied by code to every decomposition.
- **Rationale:** the existing galleries produced shorter versions of the same sentence and generic diagrams, and their
  suitability was implicit. A locked decomposition gives every format the same meaning reference (no re-interpretation
  per format), makes "what was lost" checkable, and lets "unsupported" be an explicit outcome. Deterministic rules keep
  the selection inspectable and configurable; model words are limited to what needs language. Measured with decompose-v1
  / encode-v1: the model ticked the same constraint flags in 8/8 decompositions and copied the example relation label
  onto unrelated relations — so policy flags and relation labels moved into code (EVALUATION §10).
- **Alternatives:** an LLM planner that chooses formats (not inspectable, and the 7B model is unreliable at meta-judgements
  — its `applicable` verdicts were uninformative in D23); one call producing decomposition and encodings together (no
  stable reference; regenerating would change the meaning); image generation (heavy, unstable semantics, GPU);
  extending explore-v5/strategy-v2 (changes reproducible earlier results).
- **Consequences:** two model calls per locked suggestion (decomposition ~2.5–2.9 s, encoding ~0.7–0.8 s median on the GPU-1
  test instance); re-planning (rule toggles, device profile) costs no model call. Preservation verdicts are heuristics and
  icon meanings are marked untested; nothing ranks families. The suggestion layer (explore-v5) is unchanged, so wrong or
  miscategorised suggestions stay visible rather than corrected. Live Cue Engine untouched; the Lab never runs during a
  live session.
- **Revisit:** after an interpretation study (rationale §9), with a larger model (relation types collapsed towards
  shared_interest; mapping never chosen), or before any participant-facing use of the icon/scene vocabulary.

### D25 · 2026-10-20 · Second maintenance pass: golden record/replay as the behaviour gate; bugs fixed only with a failing test
- **Decision:** behaviour preservation is checked with `scripts/golden_regression.py`: real model exchanges are recorded
  once per pass (exact request bodies) and replayed through changed code; any prompt/option drift is a hard miss and all
  deterministic outputs (Explorer, Evolution, Design Lab, Cue Engine gates on a virtual clock, chat) must be identical
  after normalization. Live-voice changes are compared with `bench_live.py` on the same recordings plus the stored
  finals (text, speakers, times). Defects found during review were fixed one per commit, each with a test that fails
  on the old code; API-visible or research-semantic questions were reported, not changed (`docs/REFACTOR_BASELINE.md` §6).
- **Rationale:** the LLM is non-deterministic, so comparing live outputs cannot separate code effects from sampling;
  replaying recorded outputs isolates the code. A unit-test-only check missed a real failure in this pass too (a
  coalesced cue request hung on session close; found on the real stack).
- **Alternatives:** exact-text comparison of fresh model runs (fails on sampling noise); mocks only (missed real
  failures before, see CLAUDE.md); committing recordings as fixtures (MB-sized, must be re-recorded after every
  intended prompt change — kept in a scratch directory instead).
- **Consequences:** no prompt, model option, rule, gate, API field or export changed. Measured gains are local: browser
  resampler at 48 kHz ~14× less CPU (bit-identical), shared-interest matching ~4× (identical); steady-state voice and cue
  latency unchanged within noise. Open items needing a decision: Design Lab verify ignores the active rules/device.
- **Revisit:** re-record the golden run whenever prompts change on purpose; consider committing a small recording as a
  CI fixture if the harness is used regularly.

### D26 · 2026-10-20 · Encoding density as nested semantic coverage; three separate pictographic conditions; deterministic pictogram grammar
- **Decision:** the Design Lab gains a matrix (⑧, `POST /api/explore/design/density`) of one locked decomposition along
  independent fields: semantic density low ⊂ medium ⊂ high (component sets chosen by documented rules, not text length),
  encoding modality (text, icon only, icon + text, text-free pictographic flow), linguistic granularity (phrase, one
  sentence, two sentences; full response as a separate baseline). Low text = the fixed act label; medium/high texts by one
  density-v3 call from per-field component lists (decomposition only, no turns); icons and flows deterministic from a
  documented allowlist (picto-v2) and an eight-operator grammar (arrows only where direction is meaning). Every cell has a
  coverage contract (intended / included / partial / omitted with reason / contradicted) and measured properties;
  invalid combinations carry a reason and no output. Rules are labelled empirical / design hypothesis / constraint.
- **Rationale:** "shorter" formats of the earlier galleries differed in length, not in information; nested component sets
  make density a manipulable variable and omissions inspectable. Re-reading Janaka et al. (CHI 2023): their "encoding
  density" is words per icon, they studied icons *with* text (icon-only untested), found advantages only with high
  familiarity and density > 1, and did not test conversation — hence separate icon-only / icon + text conditions,
  untested familiarity everywhere, and no substitution of missing pictograms.
- **Alternatives:** truncating the high-density text (rejected: a cut sentence is not a lower density); one model call per
  cell (more latency, more variance, no shared plan); model-chosen icons or layouts (unvalidated meanings, the 7B model
  copied example icons before, D19); reusing `ICONS` for social meanings (it is part of explore-v5).
- **Consequences:** one extra model call per request (0.6–2.5 s), never automatic, never during live sessions; the
  production Cue Engine and every existing prompt unchanged (golden replay identical). Real runs (EVALUATION §12) found and
  fixed eight defects in our deterministic layer; the 7B model often misses sentence counts and writes lines addressed
  to the partner (flagged invalid, not repaired). Revisit after a pictogram recognition study or with a larger model.

### D27 · 2026-11-12 · One branch for YouTube + live voice; access token checked inside `session.start`
- **Decision:** `feat/youtube-user-model` branches from `feat/encoding-density` (live voice, Cue Engine, Explorers) and
  merges `feat/youtube-personalization` (Takeout extractor, profile slots, access token, optional YouTube search) — the
  user chose this over porting pieces or extending the old branch. With `TOPICFLOW_ACCESS_TOKEN` set, the Live Voice
  WebSocket requires the token as `session.start.token` (additive protocol field, never in the URL); every frontend
  fetch adds the Bearer header (`frontend/src/api/auth.ts`).
- **Rationale:** the research question needs real-time STT and the YouTube model in one system; D4 kept them apart only
  while they were developed independently.
- **Consequences:** PR order must put this branch after the stacked live-voice branches (or replace
  `feat/youtube-personalization`). Integration tests drop the token from the real `.env` settings (they call the API
  directly).

### D28 · 2026-11-12 · Evidence-based User Model (v2) replaces the v1 profile
- **Decision:** a new `app/usermodel` package: five multi-label categories (hobbies & activities, entertainment & media,
  learning, cultural affinities, lifestyle), Evidence records, engagement types, explainable confidence (conf-v1), a
  sensitive-topic hard filter, per-slot SQLite storage with an edit log, management API and UI. The v1 builder,
  `personalization.py` and the v1 import/refresh/interest endpoints are removed; slots stay.
- **Rationale:** v1 had one free-text category, raw signal counts, keywords for matching and no evidence ids, so a
  recommendation could not be traced to records, confidence over-counted one channel, and watching was not separated
  from doing. SQLite (stdlib, already used by Live Voice) holds thousands of evidence rows and small edits.
- **Alternatives:** keep v1 and add fields (no evidence ids, two profile systems); JSON files (rewrite on every edit,
  no edit log); an LLM-decided confidence (not explainable).
- **Consequences:** a model is built by two LLM passes (label-v3 per 60-item chunk, group-v3 per 30 labels), ~140–155 s on
  the shared system Ollama for the real samples. The first real run (label-v2/group-v2) over-merged everything into
  "음악"; group-v3 only names synonyms and never folds a specific label into a broad one. Confidence weights are
  unvalidated design values. Revisit after participants review their own models.

### D29 · 2026-11-12 · Recommendation = deterministic retrieval and ranking around one LLM call (rec-v2)
- **Decision:** retrieval (exact / shared entity / related topic / bridge table with fixed strengths) decides which ≤ 4
  interests the model may see; one call returns a structured conversation analysis and ≤ 4 candidates citing turn
  numbers and at most one offered interest id; deterministic hard filters (sensitive, disclosure, assumed experience,
  unsupported link, repeats), additive ranking with a personal *bonus*, diversity and ≤ 2 personal results; explanations
  are generated from stored counts, not by the model.
- **Rationale:** the spec asks for traceable candidates and no forced personalization; letting the model see the whole
  profile invites forced links, and model-written reasons are post-hoc. One call keeps latency bearable on this server.
- **Alternatives:** a second LLM call for ranking/judging (doubles latency); embedding retrieval (no local embedding
  model; would be a new download); model-written explanations (unverifiable).
- **Consequences:** rec-v2 emits ~1.6–2× the output tokens of the old prompt: median 15.1 s vs 9.3 s on the same dialogue
  (4 runs each, system Ollama with CPU offload). Free-text reasons were dropped to recover some of it. The private GPU
  instance (0.95 s median for the old prompt, D17) is the fix once GPU memory allows. Bridges and lexicon are hand-made.

### D30 · 2026-11-12 · Trigger policy instead of a round per turn
- **Decision:** a round runs on: forced, first, question, changed interest links, ≥ 2 new content words, or 4 turns since
  the last round; otherwise it is held and the shown suggestions stay. `RECOMMEND_TRIGGER=every_turn` keeps the old
  behaviour for comparisons.
- **Rationale:** every STT final used to cost a ~10–15 s call even for "응"; the spec asks for no fixed-interval or
  per-utterance regeneration and allows a "no recommendation" state.
- **Consequences:** fewer, later rounds; the max-gap fallback prevents long silences. Thresholds are untested with
  people.

### D31 · 2026-11-12 · Three experimental conditions on one pipeline
- **Decision:** `context_only`, `youtube_only` (no conversation text in the prompt; same timing), `context_youtube`; per
  session (`POST .../condition`, `/mode` kept and mapped); `compare` runs all three with identical inputs. Feedback
  (used / helpful / not helpful) per suggestion in session memory.
- **Rationale:** comparisons must differ only in the information given to the model (same model, options, schema,
  ranking, timing); the main comparison is 1 vs 3.
- **Consequences:** condition 2's topics are mostly bare interest names with the 7B model; acceptance is measured only
  through the feedback chips until a study protocol exists.

### D32 · 2026-11-12 · Backend package layout: one package per feature, main.py only assembles
- **Decision:** the loose top-level backend modules are grouped by feature: `app/chat/` (`service.py` = former
  `conversation_service.py`, `session_store.py`, `schemas.py`, `youtube_search.py`, new `routes.py` with the
  `/api/sessions` routes that lived in `main.py`), `app/profile/` (former `profile_{routes,schemas,service,store}.py`),
  `app/topics/recommender.py` (former `app/recommender.py`). Shared text helpers (`clean_topic`, `normalize_topic`,
  `sanitize_for_prompt`, `FOREIGN_SCRIPT`, `HANGUL`, `normalize_text`) move to `app/text.py`; the two ASGI middlewares to
  `app/middleware.py`; `main.py` keeps `create_app` with `_build_cue` / `_build_explore` helpers. No shim modules: every
  importer (app, tests, scripts) was rewritten. Requested by the user ("전체적으로 리팩토링", scope chosen: backend structure).
- **Rationale:** the Cue Engine and every Explorer module imported private helpers from the topic recommender, and
  `main.py` mixed app assembly with one feature's routes; every other feature already registered its own routes.
- **Consequences:** old import paths (`app.conversation_service`, `app.recommender`, `app.profile_*`, ...) no longer
  exist; behaviour unchanged (unit tests + golden replay, PROGRESS 2026-11-12). Frontend and large-module splits
  (`explore/service.py`, `voice/diarization.py`) were deliberately left out of scope.

### D33 · 2026-11-13 · YEAY scenario layer: one personal phone, Scenario Replay, flow-based presentation
- **Decision:** following the user's term-project brief (`docs/YEAY_DESIGN.md`): (1) **Option C** (one personal phone)
  is the MVP; Option B (two phones) is the prepared extension (per-session personalization, replay lanes), Option A is
  not the default. (2) New mobile screen `#live` (Live Conversation) on the existing Live Voice client + chat session.
  (3) **Scenario Replay** (`app/replay/`, `/api/replay`, `#replay`): seven scripts A–G with synthetic sample personas,
  one chat session per lane in the same `ConversationService` (real pipeline), per-session `Session.model_source`
  instead of the global active profile; `model=profile` only behind the access token; mechanical checks; real-model
  runner `python -m app.replay.evaluate`. (4) **Presentation policy** `topics/flow.py` (warming_up / needs_help /
  flowing / steady, exposed as `SessionOut.flow`), plus a 6 s silence rule on `#live`; generation timing (D30) is
  unchanged. (5) Retrieval: a topic-shift marker must open the turn (first 8 characters); links matched only before the latest
  such marker shift (within the relevance window) are excluded on later turns (`previous_topic`) — the model's topic
  spans are not used because their names drift ("마라톤" → "마라톤 경험이나 준비"; real run 1 dropped valid links in E and F); bridge `시험 기간 ↔ 요리` with exam-specific cues.
- **Rationale:** the proposal promises suggestions on *a* mobile screen for *the user* and never names the partner as a
  user; C needs no partner consent, exposes nothing to the partner and runs on the existing stack. Replay makes the
  comparison reproducible without hand-written "results". Scenario F needs a rule for staying quiet, which the trigger
  policy (when to compute) does not give. The real replay of Scenario A showed mid-turn "근데" dropping valid links;
  the proposal's own example (exam → cooking) had no link at all.
- **Consequences:** behaviour change for retrieval (golden replay would differ on rounds with mid-turn markers or
  earlier topic spans — this is a feature change, not a refactor). Flow and silence thresholds are unvalidated. Phone
  use requires an SSH-app port forward to `localhost` for the microphone (no public exposure).

### D34 · 2026-11-13 · Term app: shared A/B session, provenance, research tools split (not deleted)
- **Context:** the term brief (CSED404) asks that recommendations combine *both* participants' YouTube-derived interests
  with the live conversation, that every card can be traced to its data, and that phone and laptop share one session.
  The audit (`docs/TERM_AUDIT.md`) found: no OAuth (data only from user-imported files), one profile per session (B's
  interests never reached the prompt), no provenance beyond interest ids, no multi-device state.
- **Decision:** (1) participants A/B each bound to `imported | demo | none`; LIVE/CACHED reported unavailable, never
  simulated; no fallback to the app's active profile. (2) Per round the two models are merged with `A:`/`B:` id prefixes;
  retrieval runs per person (up to 4 links each, 6 total); deterministic A↔B connections (same / bridge table / same
  category — the last one shown only). (3) Every suggestion carries `provenance`: model-generated text and claims vs
  verified turns, interest, link, owner and data source; invalid citations listed as unverified. (4) `/api/shared`:
  join code, binding, event stream (fetch + text/event-stream so the bearer token works; version counter; 10-minute
  streams, client reconnects). (5) `viewer` hides a partner's private imported interests on phones — a display rule,
  not access control. (6) Frontend: `#operator` (default) and `#phone`; research views unchanged behind "연구 도구";
  the `cue`/`explore` code is not deleted because `app.voice` imports `app.cue`.
- **Consequences:** rebinding a participant or turning interests off removes cards backed by the old data at once (a
  repeat round would otherwise keep them). Prompt grows by both people's links; real-model round ≈ 20 s on the busy
  system Ollama (see PROGRESS). LIVE needs a Google Cloud OAuth client and is a separate decision.

### D35 · 2026-11-13 · Real YouTube accounts (OAuth) and automatic speakers with one-time enrollment
- **Context:** the term app must use each participant's real YouTube data and must not ask anyone to press A/B per
  utterance. Audit 2 (`docs/TERM_AUDIT.md`): no OAuth, profiles disabled, the diarization worker not starting, manual
  speaker controls in `#phone` / `#live`.
- **Decision:** Google OAuth Authorization Code + PKCE with `youtube.readonly` only, server-side client secret and
  tokens (per-slot 0600 file), callback protected by a single-use state; subscriptions, liked videos, own playlists via
  Data API v3 into the existing Evidence model (`collected_via`). Slot kind LIVE / CACHED / IMPORTED from its records.
  Keep Streaming Sortformer (native streaming, measured) rather than pyannote (offline windows; not measured here).
  Diarization voices are mapped to participants only by a one-time enrollment; otherwise `U`. Turns may be `U`;
  prompt rec-v3. Voice turns are appended immediately; one background recommendation runner per session applies results
  even when newer turns arrived. `#live` removed.
- **Consequences:** enrollment must be repeated after a voice reconnect. Recommendation latency (~30 s on the shared
  GPU) now only delays cards, never transcription. Testing-mode OAuth tokens last 7 days.

### D36 · 2026-11-13 · Phones join with the 6-digit code (session-scoped pass), not the access token
- **Context:** typing the 24-character `TOPICFLOW_ACCESS_TOKEN` on a phone is impractical; the user asked for the
  per-session number instead, since access is local anyway (127.0.0.1 + SSH/adb port forwarding).
- **Decision:** `GET /api/shared/join/{code}?as=A|B` is public; a valid code returns a random pass (32 bytes) bound to
  that session and participant (`app/chat/phone_pass.py`). The middleware accepts a pass only for that session's phone
  routes (view, events, evidence, voice attach, enroll) with `viewer` = its participant, plus `/api/voice/status` and
  the Live Voice WebSocket; anything else is 403. Passes are memory-only, bounded (64), die with the session, never
  logged. Failed codes: 20 per minute (all clients), then 429. The access token still guards the operator screen,
  YouTube data, profile binding and research tools. Frontend: the phone stores the pass separately and prefers it on
  `#phone` only; a refused pass returns the phone to the code screen; `#phone` never shows the token form.
- **Consequences:** the join code is now a (narrow) credential: anyone who can reach the forwarded port and sees the
  code can view that participant's phone screen and stream audio into the session. `viewer` on the phone is now
  enforced, not only a display rule (refines D34 (5)). Server restart = phones re-enter a new code.
