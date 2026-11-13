# TopicFlow — progress

Last updated: 2026-11-13. Status labels: **implemented** (code exists), **auto-tested** (automated tests pass),
**manual** (verified by a person in the browser), **unverified**. Measurements: `docs/EVALUATION.md`.

## Current State

- `feat/term-refactor`, 2026-11-13 (later): **real YouTube accounts + automatic speakers** (D35, TERM_AUDIT Audit 2,
  EVALUATION §15). OAuth (`app/youtube/`, mocked-Google tests), LIVE/CACHED/IMPORTED kinds, Takeout from
  `topicflow/data/` imported (11 interests), voice bridge with enrollment and `U`, manual A/B controls removed,
  `term_eval` tool. Fixed: diarization worker venv path, GPU layout, turns waiting for/losing LLM rounds. Verified:
  backend + frontend suites, three real-server runs (74/74 named turns correct, 8/8 overlaps U, STT ~0.5 s, rounds
  ~30 s), real Takeout interest in a real-model card. **Not verified:** real Google sign-in, natural speech on the phone.
- `feat/term-refactor` (current branch, off `feat/yeay-scenarios` at `1e88021`): 2026-11-13 **term-project refactor**
  (D34, audit and plan in `docs/TERM_AUDIT.md`): participants A/B bound to imported / DEMO / no data (LIVE and CACHED
  reported unavailable: no OAuth), both people's interests in one round with owner-prefixed ids, deterministic A↔B
  connections, per-card **provenance** (model claims vs verified turns/interest/link/data source), `/api/shared`
  (join code, bindings, evidence per card, event stream), DEMO personas A/B, phone view `#phone` and operator view
  `#operator` (Interest Universe, Live Topic Radar, Dual-Person Reveal, evidence panel, scripted demo turns); research
  views unchanged behind "연구 도구". Implemented and auto-tested; real-model run of the demo script through the HTTP
  API with a second client on the event stream; **not yet checked in a browser or on a phone**.
  Verification 2026-11-13: backend 363 passed (21 deselected; +10 `tests/test_shared.py`), frontend 95 passed (+5
  `tests/termModel.test.ts`), `tsc -b` clean, lint only the 3 earlier warnings, build OK. Real model (qwen2.5:7b-instruct,
  system Ollama :11434, rec-v2): 8 scripted turns, rounds 17.5–25.6 s (n=7, GPU shared with other jobs); first personal
  cards at the travel question (turn 4: B:여행 same-interest card, A:러닝 via the 여행↔러닝 bridge); B:사진 and B:맛집
  bridge cards at turn 6; no unverified citations; the stream client received 16 updates and ended on the same version
  (21) as the operator. Observed limits: when A said "러닝" at turn 7 the model did not suggest a running card again (the
  earlier "여행지에서 달리기" was already in the suggestion history), and turn 8 repeated turn 7's cards; turning interests
  off first left an interest card on screen (fixed: interest cards are removed on "off" and on rebinding).
- `feat/yeay-scenarios` (current branch, off `feat/backend-structure` at `49ce832`): 2026-11-13 **YEAY term-project
  scenario layer** (D33, `docs/YEAY_DESIGN.md`): proposal analysis (commitments / engineering decisions / optional),
  mobile interaction decision (Option C MVP, B prepared, A not default), seven scenarios A–G with synthetic sample
  personas, **Scenario Replay** (`app/replay/`, `/api/replay`, `#replay`: real pipeline per lane, checks, JSON export,
  `python -m app.replay.evaluate`), mobile **Live Conversation** screen (`#live`), presentation policy
  `topics/flow.py` (+ 6 s silence), retrieval fixes (topic-change marker must open the turn; links matched only before
  the latest marker shift are excluded as `previous_topic`; bridge 시험 기간 ↔ 요리). Implemented, auto-tested
  (backend + frontend), real-model replay of all seven scenarios (EVALUATION §14), components server-rendered with the
  real results; **not yet checked in a browser or on a phone**. Verification 2026-11-13: backend 353 passed (21
  deselected), frontend 90 passed, `tsc -b` clean, lint only the 3 earlier warnings, build OK; real-model replay run 2
  25/25 checks, round latency median 8.9 s (n=97, test Ollama on GPU 1 partly on CPU); `app.topics.evaluate` 71/72 (known
  S8 label failure); details and failure cases in EVALUATION §14.
- `feat/backend-structure` (current branch, off `feat/youtube-user-model` at `3880b89`): 2026-11-12 **backend package
  layout** (D32): `app/chat/`, `app/profile/`, `app/topics/recommender.py`, shared text helpers in `app/text.py`,
  middlewares in `app/middleware.py`, chat routes out of `main.py` (448 → 247 lines). Behaviour unchanged (golden replay
  identical, see Verification 2026-11-12 backend structure). Golden normaliser now also maps rec-v2 suggestion ids.
- `feat/youtube-user-model` (off `feat/encoding-density` at `5b4a1b6`, with `feat/youtube-personalization`
  merged, D27):
  - 2026-11-12 **YouTube User Model + context-aware personalized topic recommendation** (`docs/USER_MODEL.md`, D28–D31):
    evidence-based User Model (five multi-label categories, engagement types, explainable confidence conf-v1, sensitive
    hard filter, per-slot SQLite, confirm/participation/disable/share/rename/add/remove, rebuild keeps edits); sources:
    Takeout extract, saved Data API responses, user lists, fixtures (live OAuth not implemented); recommendation pipeline
    rec-v2 (structured conversation context, retrieval with exact/shared-entity/related/bridge links, one LLM call,
    hard filters, explainable ranking, diversity, repetition handling, trigger policy), three conditions + compare,
    feedback, debug traces; new UI (사용자 모델 screen, condition picker, explained cards, debug rounds). v1 profile
    builder and keyword personalization retired. Implemented, auto-tested, real-model checked (EVALUATION §13);
    **browser not verified**. Pushed 2026-11-12 (new remote branch, up to `070e0b1` + this note); no PR yet.
- `main` (pushed): text chat for two speakers, in-memory sessions, local Ollama topic recommendations, mobile UI.
- `feat/youtube-personalization` (pushed, 12 commits ahead of `main`, no PR yet): Takeout extractor, interest
  profiles, personalized mode, optional YouTube search, access token. Not reviewed recently.
- `feat/live-voice` (pushed; scenario-library commits pushed 2026-10-18 up to `cd25490`; no PR yet):
  - Live Voice Lab (mic → WebSocket → VAD → faster-whisper, partial/final), two-speaker diarization,
    Conversational Cue Engine (dashboard + Cue Simulator), topic-recommendation injection fix. Auto-tested.
  - **The user reported on 2026-10-15 that the full system was manually verified to work** (browser, microphone,
    cues). No quantitative evaluation with real participants yet.
  - 2026-10-15 **Social Cue Representation Explorer** (`#explore`): research tool comparing one social suggestion
    across 7 representation formats. Auto-tested; real model checked through the API on a scripted first date;
    not yet manually verified in a browser. Pushed (`8f2bc67`).
  - 2026-10-15 **Scenario Library + universal script import** for the Explorer: six built-in synthetic scenarios,
    upload/paste of txt/json/csv through one parser with preview, playback controls, batch "Analyze Scenario"
    (Exploration or Natural, cancellable, JSON/CSV export), explore-v5 prompt. Auto-tested; real model run on all
    six scenarios through the API (EVALUATION §7); browser UI not yet manually verified.
  - 2026-10-15 maintenance pass: behaviour-preserving refactoring and measured optimizations (below).
- `feat/conversation-evolution` (off `feat/live-voice` at `cd25490` because the Explorer exists only there; pushed
  2026-10-18):
  - 2026-10-17 **Conversation Evolution & Adaptive Cue Explorer** (`#evolution`, D21): incremental evolution state
    (topics with deepening/returns, connections, speaker interests, questions, possible directions; stable ids;
    observed / inferred / uncertain / suggested), three suggestion input conditions, six views over one state,
    comparison mode, diagnostics, single-cue lifecycle simulation, Natural Mode preview. Implemented, auto-tested
    (unit + real-model integration), real model run on three scenarios through the API (EVALUATION §8), all six
    views rendered from those real states (server-side rendering); **browser not verified** (no headless browser
    on this server, no person yet).
- `feat/generation-inspector` (current branch, off `feat/conversation-evolution` at `3b26b90`; pushed 2026-10-18):
  - 2026-10-18 **Generation Inspector, information-type strategies, Fresh Inference** (D22, D23): memory-only traces of
    every Explorer generation (exact request bodies captured before sending, attempts, validation, stage timings,
    cache hit/miss) shown in collapsible panels A–E in both Explorers; strategy-v1 (semantic anchor, social action,
    relational structures drawn per structure, scaffold, ready-to-say baseline, progressive disclosure) for the same
    suggestion; comparison table on design dimensions + annotations; on-demand model explanations (explain-v1,
    labelled); Fresh Inference / Live Scenario Replay (run namespaces, one utterance per step, manual/timed,
    pause/resume, cancel, run export); adaptive-cue redirect phase + per-transition evidence. Implemented,
    auto-tested, real-stack checked through the API on three scenarios (EVALUATION §9), components rendered with real
    results (SSR); **browser not verified**.

- `feat/cue-representation` (current branch, off `feat/generation-inspector` at `87c0d16`):
  - 2026-10-19 **Representation Design Lab** (Explorer ⑦, D24, `docs/CUE_REPRESENTATION_RATIONALE.md`): locked suggestion →
    semantic decomposition (decompose-v2, claims observed/inferred/hypothetical, grounding validation) → deterministic,
    configurable design-hypothesis rules (plan-rules-v1, nine families, unsupported instead of forced) → data-only specs
    (encode-v2 words + allowlisted vocabularies, one layout per relation type) → per-component preservation checks with
    basis, researcher corrections, optional labelled model check (verify-v1); inspector A–E per card; participant preview
    (simulated device frames, side-by-side, five delivery behaviours, reduced motion, measured area and latency); local
    export. Literature verified (Janaka CHI'23 and ISMAR-Adj'23, SocialMind, LlamaPIE, Rhema 2015, McCrickard IRC, Ofek
    et al. abstract). Implemented, auto-tested, real-model runs on four library scenarios (19 suggestions + 8 with v1,
    EVALUATION §10), components rendered with real results (SSR); **browser not verified**.

- `feat/encoding-density` (current branch, off `feat/maintenance-refactor` at `04b9dd4`):
  - 2026-10-20 **Encoding density × modality × granularity** (Design Lab ⑧, D26, rationale §10, EVALUATION §12): semantic
    density low ⊂ medium ⊂ high from one locked decomposition; text (act label / density-v3 phrase, one sentence, two
    sentences; full response as baseline), icon only and icon + text with the same allowlisted pictograms, text-free
    pictographic flows (picto-v2: 18 semantic pictograms, 8 operators); coverage contract and four-part inspector per
    cell; unsupported combinations listed with reasons. Implemented, auto-tested (unit + SSR of the real renderers: no
    visible text in text-free conditions), three real-model runs + a paired prompt comparison on four scenarios, panel
    rendered server-side with real data; **browser not verified**.
- `feat/maintenance-refactor` (pushed, off `feat/cue-representation` at `c63b00f`):
  - 2026-10-20 **Second maintenance pass** (D25, `docs/REFACTOR_BASELINE.md`): golden record/replay harness; 10 defects fixed
    (mic left open when stopped during the permission prompt, Natural Mode re-feeding after reset, Cue Simulator stuck
    "running", status error bodies, Fresh Inference condition suggestions served from the shared cache, evolution call
    counter, cue session close leaving its evaluation running, disconnect during the max-duration stop, VAD config race,
    unreferenced cue event tasks); resampler ~14× less CPU at 48 kHz (bit-identical); shared-interest matching ~4×; dead
    code removed. No prompt/option/rule/API/export change. Golden replay identical; live pipeline identical finals;
    browser unverified.

## Recently Completed

| Date | Work | Commits |
|---|---|---|
| 2026-10-15 | Repo `.gitignore`; persistent project docs | `cbf9ecf`, `cb8f3d4` |
| 2026-10-14/15 | Live Voice + two-speaker diarization (backend, tests, dashboard, docs) | `f522b36`, `171d597`, `cebf6f8`, `eff2318` |
| 2026-10-15 | Conversational Cue Engine (backend, tests, dashboard/simulator, launcher, docs) | `93186f9`, `ca4c14d`, `4bb6ce9`, `7aca652`, `dab1ec0`, `ca6d33c` |
| 2026-10-15 | **Maintenance pass** — fix: recommender followed injected instructions (port of `53e06e3`) | `83dae6d` |
| 2026-10-15 | fix: flaky long-session voice test (timing race) | `c1f7250` |
| 2026-10-15 | refactor: dead code, explicit diarizer event wiring, module-level imports | `b48bb7c` |
| 2026-10-15 | perf: input level meter no longer re-renders the whole Live Voice Lab | `a2f22bc` |
| 2026-10-15 | chore: repeatable real-time benchmark (`scripts/bench_live.py`) | `805d680` |
| 2026-10-15 | perf: cue LLM warm-up at startup + configurable residency (`CUE_KEEP_ALIVE`) | `d21044b` |
| 2026-10-15 | chore: pre-flight checks in `run_cue_llm.sh` | `a307d0b` |
| 2026-10-15 | refactor: SpeakerPanel and shared lab helpers extracted (markup byte-identical) | `401eec3` |
| 2026-10-15 | Cue Explorer backend + tests; icon-less prompt example (explore-v4); UI | `a893ee7`, `03ff0a3`, `8b9ffef`, `f134755` |
| 2026-10-15 | Explorer: scenario library + txt/json/csv import; chooser, preview, playback, batch analysis; six scenarios; explore-v5 | `0e4d9f8`, `134ffcf`, `d351961`, `70775ba` |
| 2026-10-15 | docs: README restructured; `docs/EVALUATION.md`, `docs/LIVE_VOICE.md` | see `git log` |
| 2026-10-17 | Evolution Explorer: candidate-validation refactor, evolution model + conditions, grounding fix, window tag, UI (six views), real-model integration test, docs | `abf0568`, `931f1df`, `9320fe2`, `fde3f80`, `2f37ae2`, `166ffa7`, docs commit |
| 2026-10-18 | Generation Inspector + strategies + Fresh Inference: backend (traces, runs, strategy-v1, explain-v1), UI, docs | `b529887`, `b5bcc6d`, docs commit |
| 2026-10-18 | strategy-v2: scaffold must end in a connective/particle; plain-ending check (invalid scaffolds 13–17 → 6–7 of 34) | see `git log` |
| 2026-11-12 | YouTube User Model + rec-v2: merge, user model, pipeline, UI, real-run fixes, docs | `a579681`, `4b31261`, `95bad97`, `b747120`, `8def4f4`, `fd46e77`, `485ed95`, `b271b8c`, `29f6cfd`, docs commit |
| 2026-11-13 | Phone joins with the 6-digit code (D36): session/participant-scoped pass, public join with failed-code rate limit, pass accepted by the Live Voice socket; phone never asks for the access token. *Automatically tested* (backend 389 + new `tests/test_phone_pass.py`, voice socket test; frontend 101, tsc, lint, build). *Real stack (:8000, real STT + diarization)*: join without token 200 + pass; own view 200; other participant / operator view / profile binding / options 403; voice status 200; voice socket with pass → `session.ready`, wrong pass → `unauthorized`; after session delete 401. *Phone browser: not yet verified* | this commit |
| 2026-11-13 | Term app token form: `#operator`/`#phone` had no access-token form, so a fresh phone browser on a token-protected server got 401 on join with no way to enter the token. Any 401 (API or shared-session stream) now shows `TokenGate` (with a "wrong token / not the 6-digit join code" hint); saving reloads the page. *Implemented, automatically tested* (`tests/auth.test.ts`, 100/100 frontend tests, tsc, lint, build); *real stack*: :8000 serves the new bundle, join → 401 without/with wrong token, 404 with the right token and a fake code; *phone browser: not yet verified* | this commit |
| 2026-10-20 | Encoding density: backend (pictograms, density, API), renderers, panel, three real runs → fixes, density-v3, docs | `56be595`, `fbdad0a`, `6179062`, `c424de8`, `e6eeed1`, `fe425dc`, `085f9e4`, `d558a19`, docs commit |
| 2026-10-20 | Maintenance pass 2: harness, fixes, resampler + interest matching perf, dead code, docs | `20e133b`…(see `git log feat/maintenance-refactor`) |
| 2026-10-19 | Representation Design Lab: backend (decomposition, rules, specs, preservation), v2 prompts after the first real run, UI, instruction-form check, docs | `5c19683`, `dd4951c`, `443d145`, `e993800`, docs commit |

## Work in Progress

0. `feat/encoding-density` (pushed 2026-10-20 at `ed18486`, new remote branch, stacked on `feat/maintenance-refactor`):
   browser check 11 by a person; pictogram recognition study before participant use.
0. `feat/maintenance-refactor` (pushed 2026-10-20, new remote branch, stacked on `feat/cue-representation`; PR after the
   stacked branches): browser checks 9–10 in README §8 by a person; decide on the Design Lab verify plan (REFACTOR_BASELINE §6).
0. `feat/cue-representation` (pushed 2026-10-19, stacked on `feat/generation-inspector`; PR order: live-voice →
   conversation-evolution → generation-inspector → cue-representation): browser check by a person (README §8 check 8).

1. **Pushed 2026-10-18** (secret/personal-data scan of all 16 unpushed commits clean): `feat/live-voice` (fast-forward
   to `cd25490`), `feat/conversation-evolution` and `feat/generation-inspector` (new remote branches, stacked in that
   order). A PR to `main` is waiting for the user's go-ahead (merge order: live-voice → conversation-evolution →
   generation-inspector).
2. Browser check by a person: the Explorer workflow (chooser, upload preview, batch cancel), the Evolution
   Explorer (README §8 manual check 6) and the Generation Inspector / Fresh Inference (README §8 manual check 7).
3. `feat/generation-inspector`: browser check by a person still open (README §8 check 7).

## Known Issues

- 2026-11-13: a Live Voice session closed before any audio makes the diarization worker log `step_failed` (`IndexError: index 0 is out of bounds for dimension 1 with size 0`); the worker stays `ready` (0 restarts). Seen during the D36 real-stack check; not investigated.
- YouTube User Model / rec-v2 (EVALUATION §13): rec-v2 rounds take ~11–18 s on the shared system Ollama (≈1.6× the old
  prompt: more output tokens for the structured context); User Model builds ~2.5 min per real sample; only ~255–290
  records per person are sampled, so evidence counts understate volume; Korean "러닝" is ambiguous (running /
  learning) and the model may label learning content as running; bridges, synonyms, sensitive lexicon, engagement cues
  and all weights are hand-made, unvalidated design values; condition 2 (YouTube only) mostly yields bare interest
  names; the model's search decision varies run to run (one integration failure, passed on re-run); a partner model
  (shared / complementary interests) is not implemented; no live OAuth connector; browser not verified.

- Encoding density (EVALUATION §12): the 7B model often misses sentence counts and writes medium/high texts addressed
  to the partner ("당신이 …") — flagged invalid, never repaired; medium phrases often drop the action word; coverage is
  lexical; pictogram meanings, person conventions (me left/filled, partner right/outlined) and operator conventions are
  untested; abstract referents leave flows ambiguous; the "alternative" operator depends on choice words in the
  decomposition and did not occur in the real runs; phrases ending in a particle copied from the referent are not
  flagged; the ⑦ first-person heuristic still misses "나는 … 다녀왔어요" (the ⑧ baseline check catches it).

- Design Lab `verify` re-plans with default rules and device, so with rules toggled it can judge a different
  representation than the one shown (or report none). Fix needs an API decision (REFACTOR_BASELINE §6).
- Explorer `represent`/`strategies` cache hits echo the first request's evidence ids in `suggestion` (model input is
  identical, so the reuse itself is correct). Design Lab stores evict FIFO. One long evolution chain can evict most of
  the 600-trace store.
- The private Ollama instance logs a failed outbound request to `ollama.com` (cloud-model metadata, no conversation data).

- No authentication; access control = loopback + SSH tunnel.
- Topic recommendation on the system Ollama: median 6.9 s, 3.5–11.6 s over 14 calls (GPU 0 nearly full → mostly CPU). Measured: 0.95 s median
  on the private GPU 2 instance, but not switched — its `num_ctx` 8192 differs from the cue requests' 4096, so a
  shared single-slot instance would reload between them (D17).
- Speaker diarization: not quantitatively evaluated on natural Korean conversation through one laptop mic;
  mixed-speaker utterances are marked unknown, not split; short acknowledgments mostly unknown/provisional;
  labels restart on reconnect; Sortformer trained mainly on English.
- Cue Engine: quality limited by the 7B model (some generic/weak cues; brief text can disagree with the keyword);
  sensitive-topic avoidance is prompt-only; decisions/cues not persisted; the "user awaiting answer" gate is a
  question heuristic; no early intervention from partials.
- Operations: the private cue Ollama is started by hand; GPU 2 headroom ~1.8 GB with diarization + cue LLM.
- Diarization venv: 6 advisories (fsspec 2025.12.0, hydra-core 1.3.2, lightning 2.4.0) pinned by NeMo 3.0.0, the
  latest release on 2026-10-15; torch (cu128 index) not auditable by pip-audit. Worker has no network surface.
- Earlier commits contain the SSH host alias of the server in docs (not a credential; history not rewritten).
- Intermittent backend unit-test failure: one cause found and fixed on 2026-11-12 (evolution prefix test compared a
  latency field); one more failure was seen once in ~10 runs under load and could not be identified.
- Cue Explorer (v5, real model on six scenarios): categories are used loosely (collaboration in a blind date,
  clarification for "explain"); examples quoted inside a conversation can be taken as its topic (advisor
  meeting); a presenter can be told to share results that do not exist yet. Natural batch timing is wall-clock
  (cooldown/display holds most turns at a 2 s gap).
- Cue Explorer: representations are judged only by deterministic heuristics (keyword match), not by people;
  diagrams are mostly trivial (user, partner, concept); icons rarely convey the action type; some candidates are
  tone-deaf or pushy (EVALUATION §6). Browser behaviour not yet checked by a person.
- Evolution Explorer (real model, three scenarios, EVALUATION §8): topic labels/boundaries vary between runs; topics
  sometimes are question frames ("쉬는 날 하는 일"); "deepen" is used loosely (depth capped at 2); connection labels can
  mismatch their endpoints and connection "observed" only means an existing utterance was cited; directions are mostly
  generic; one model call per utterance (~1.5–1.9 s median) so a 500-turn script takes minutes to build; the single-cue
  lifecycle in Exploration Mode is a simulation, not an evaluated policy; no evidence yet that state-based suggestions
  are better than window-based ones.
- Information-type strategies (real model, EVALUATION §9): scaffolds still sometimes long or questions (6–7/34 invalid
  with strategy-v2, was 13–17/34 with v1; some valid openings are thin, e.g. "많이"); relational slot labels are often long (> 12 chars) or truncated by the schema limit (7/34 invalid);
  unused slots still filled; the social action mismatches the category in 9/34; only 4 of 7 structures occurred;
  ready-to-say responses can invent the user's experience; the model's `applicable` verdict is not informative.
  All of this is shown in the UI as invalid/warnings, not corrected.
- Fresh Inference: cancel cannot stop a request Ollama is already running (it finishes; nothing after it is sent);
  a step with representations takes ~5 s, so timed playback is slower than natural speech; traces are evicted after
  600 generations (LRU) — the inspector then says so.
- Model explanations (explain-v1) are post-hoc, plausible but shallow; not evidence of how outputs were produced.
- Representation Design Lab (real model, EVALUATION §10): output quality is bounded by the unchanged stage-1 suggestions
  (off-target or miscategorised suggestions are decomposed faithfully; no "acknowledge criticism / explain limitations"
  suggestion appeared at four Q&A turns); relation types collapse towards shared_interest and cross_domain_mapping never
  occurred; speaker codes in labels (4/8, 4/11), instruction-form "responses" (1/8, 3/11), sentence-form question topics;
  model constraint flags nearly constant; `uncertainty_essential` swung 5/8 → 0/19 with the v2 prompt; `fit_notes` always
  empty; preservation checks are heuristics (missed an invented user experience); icon/arrow/"?"/scene meanings untested;
  verify-v1 is more lenient than the deterministic checks and was wrong once. All shown, none corrected.
- Lint: one pre-existing `react(set-state-in-effect)` warning in `useLiveVoice.ts` (initial status load).
- Stray git-ignored leftovers (deletion needs approval): `topicflow/frontend/backend/.venv`, `topicflow/tools/__pycache__`.

## Next Steps

0. YouTube User Model: browser check by a person (README §8 check 12); ask the two sample owners to review their own
   models (wrong / missing interests, confidence plausibility) before any study; move recommendation to a GPU Ollama
   instance when memory allows (latency); decide whether a partner model and an OAuth connector are needed for the
   study; pilot the three conditions with the feedback chips and the EVALUATION §13 rubric.

0. Encoding density: browser check by a person (README §8 check 11); pictogram recognition test before any icon-only or
   flow condition is shown to participants (rationale §10); consider a larger model for density texts (sentence counts,
   advice voice).

0. Representation Design Lab: browser check by a person; then an interpretation study (rationale §9: what action /
   referent / relation people recover from each family) before any use with participants; consider a larger model for
   decomposition (relation-type collapse) and whether stage-1 suggestion quality must improve first.

0. Generation Inspector: browser check by a person (copy buttons, lazy trace loading, timed Fresh playback, cancel,
    progressive disclosure); then decide which strategies to take into a participant study (and whether scaffolds
    need a larger model or a stricter prompt).

0. Evolution Explorer: browser check by a person; then decide which views are worth keeping, and whether topic
   stability across runs matters (temperature 0 or a merge pass) before using it for study material.
1. Open a PR (`feat/live-voice` → `main`) when the user wants; plan the merge with `feat/youtube-personalization`
   (access token checked in `session.start`, recommender files touched on both branches).
2. Real-conversation evaluation with consent: researcher corrections (`corrected_speaker`) for diarization,
   cue usefulness/timing ratings; persist cue decisions for studies (privacy review first).
3. Cue Engine: deterministic sensitive-topic filter; keyword/brief-text consistency check; measure a larger model
   (e.g. qwen2.5:14b on GPU 1 — check STT contention); partial-transcript early intervention.
4. Optional: dedicated recommender instance (or aligned `num_ctx`) with quality re-check; split mixed-speaker
   utterances with word timestamps.

## Verification (2026-11-12, backend structure refactor, D32)

| What | Result | Kind |
|---|---|---|
| Backend unit tests | 342 passed, 21 integration deselected — same count before and after (no tests added or removed; imports rewritten) | auto |
| Frontend tests / `tsc -b` | 87 passed / clean (only a comment changed in `api/client.ts`) | auto |
| Golden record (pre-refactor `3880b89`, git worktree) | 340 model exchanges, 2519 s, private test Ollama on GPU 1 :11436 (`qwen2.5:7b-instruct`, Ollama 0.34.2; ~4 GB free → partly CPU, ~22 tok/s) | scripted |
| Golden replay, refactored code | 18/18 sections identical, 0 misses, 0 unused answers (two runs). First replay showed the two `chat/*` sections differing **also for the unchanged base code**: rec-v2 suggestion ids (`uuid4().hex[:10]`) were not normalised. Fixed in the script; with the same normaliser base and refactored outputs are identical | scripted |
| Real stack (STT, diarization, live cue) | not re-run: no voice/cue/model-serving code changed, only import paths; prompts byte-identical per golden replay | unverified on real stack |
| Integration tests (`-m integration`) | not run (GPU 1/2 had ~4 GB free each) | unverified |
| Security | secret scan of every staged diff clean; no new dependencies; no data/DB/`.env` files staged | auto |

## Verification (2026-11-12, YouTube User Model + rec-v2; details EVALUATION §13)

| What | Result | Kind |
|---|---|---|
| Merge of `feat/youtube-personalization` | 11 conflicts resolved; token added to the voice socket and every frontend fetch; 309 backend tests passed after the merge | auto |
| Backend unit tests | 342 passed (+20 user model, +27 pipeline/context/retrieval/rank/trigger, ported recommendation/search/profile tests, +6 regressions from real runs); a flaky evolution test (timing field) fixed; one further intermittent failure seen once in ~10 runs, not identified | auto |
| Frontend tests, `tsc -b`, lint, build | 87 passed (+4 user-model view); clean; same `set-state-in-effect` warning pattern; main bundle 330 kB | auto |
| Integration (real model, system Ollama) | 9/10, search-decision test passed on re-run | auto |
| User Model on both real Takeout samples | 140–155 s, 0 failed chunks; v2 prompts over-merged → v3 | scripted + human reading |
| 12 scenarios × 3 conditions | runs 1–4; 69/72 then 13/13 on the fixed scenarios; defects found and fixed listed in EVALUATION §13 | scripted + human reading |
| Latency A/B (old prompt vs rec-v2) | median 9.3 s vs 15.1 s (4 runs each) | measured |
| Real stack (:8001) | API build from a real sample, conditions, disable, compare, log clean; Live Voice bench with token: 19 finals as baseline | scripted |
| Components with real data (SSR) | 4 panels, 1–10 ms | scripted |
| Security | secret scan of every staged diff clean; no new dependencies; no titles/names/text/token in logs (tested + real log); test settings never touch real profiles | auto |
| Browser | not verified | unverified |

## Verification (2026-10-20, encoding density)

| What | Result | Kind |
|---|---|---|
| Backend unit tests | 251 passed (+27 density: nested selection, rule labels, combination matrix, granularity validity, act label vs truncation, sentence counts, advice vs response, omissions, same icons in both icon conditions, allowlist, operators and arrows, optional/alternative, unsupported/ambiguous flows, uncertainty pictogram, locking/cache/limits, trace, partial failure, API, plus 8 regressions from real runs) | auto |
| Frontend tests, `tsc -b`, lint, build | 83 passed (+10: real renderers via react-dom/server — no text nodes, no `<text>/<title>/<desc>`, no CSS-generated content; mutation with a "?" `<text>` caught; asset allowlist = backend; arrows only for directed operators; filters, coverage rows, encoding rows, stale guard); clean; same 1 warning; main bundle unchanged (294.69 kB), Explorer chunk 76 → 102 kB (lazy) | auto |
| Golden replay (existing outputs) | 0 differing sections, 0 misses — existing prompts, plans, specs and Cue Engine unchanged | auto |
| Real model (GPU-1 test instance) | 3 runs × 4 scenarios + paired comparison 24 samples × 3 prompt versions; read by hand; 8 defects in our code found and fixed (EVALUATION §12) | scripted + human reading |
| Panel with real data | DensityPanel server-rendered with the run-3 responses: 4/4, 0 errors, 20–50 ms | scripted |
| Live paths | Cue Engine / voice code untouched; density only on request | by construction + golden |
| Security | secret scan of every staged diff clean; no new dependencies; specs are data only; no conversation text in logs (tested); density prompt contains no turns | auto |
| Browser | not verified | unverified |

## Verification (2026-10-20, maintenance pass 2; details and numbers: `docs/REFACTOR_BASELINE.md`)

| What | Result | Kind |
|---|---|---|
| Backend unit tests | 224 passed (was 219; +5: fresh-run condition cache, retry counting, cue close with pending request, sink tasks, second stop waits) | auto |
| Frontend tests, `tsc -b`, lint, build | 73 passed (was 69; +4: resampler bit-identical to the old algorithm, mic stop during permission prompt / worklet load, natural cue helper); clean; same 1 warning; main bundle 294.69 kB (+0.44) | auto |
| Golden replay (346 recorded exchanges; Explorer, Evolution, Design Lab, Cue Engine, chat) | 0 differing sections, 0 misses; harness self-check: 2 identical replays, prompt and rule mutations detected | auto |
| Integration (real models: STT, diarization, cue, evolution, recommender) | 18/18 before and after | auto |
| `bench_live.py` ko_conv_1/2, before vs after (test server :8001) | stored finals identical (text, speaker, status, times, end reasons); latency and RSS within noise | scripted |
| Real-stack edge cases | disconnect during max-duration stop: last utterance committed, no errors; cue session deleted mid-evaluation: waiting request 35 s → 0.3 s (3 trials) | scripted |
| `app.cue.evaluate` | display 1.56–2.07 s (before 1.67–2.20 s); cue texts vary as documented; repetition still one cue | scripted + human reading |
| Security | secret scan of every staged diff and of all tracked files clean; no tracked data/.env; no new dependencies; `npm audit` 0, `pip-audit` none known | auto |
| Browser | not verified (no headless browser; mic changes covered by unit tests only) | unverified |

## Verification (2026-10-19, Representation Design Lab)

| What | Result | Kind |
|---|---|---|
| Backend unit tests | 219 passed (+27 design: hallucinated/future evidence ids, no future turns in prompts, type-table relation direction, policy flags + slip events, unusable decomposition, unsupported families, rule toggles, imageable pictorial + relation layouts, icon allowlist + stable mappings, data-only specs, preservation statuses incl. contradicted, uncertainty only when essential, locking + regeneration + cache, trace completeness + encoding input limited to decomposition and cited utterances, device budget, labelled verification, no text in logs, instruction-form responses, API incl. Origin/409/422) | auto |
| Frontend tests, `tsc -b`, lint, build | 69 passed (+7: layouts per relation type with arrows only where directed, reduced-motion schedules, delivery times, progressive levels, corrections, stale responses, encoding map, export); type-check clean; 1 pre-existing lint warning; main bundle unchanged (294 kB); `npm audit` 0 | auto |
| Integration (real model, GPU-1 instance) | Cue Engine 2/2, evolution 1/1 | auto |
| `app.cue.evaluate` (8 scenarios) | same kinds of cues, repetition still one cue; display latency 1.53–2.29 s (one value above the documented 1.5–2.1 s, different GPU; Cue Engine untouched) | scripted + human reading |
| Real-stack API runs (:8001) | 3 runs, 27 suggestions (8 v1 + 19 v2): decomposition usable 27/27, locked regeneration keeps suggestion + decomposition 24/24, cache hit 27/27, traces complete 24/24; outputs read by hand (EVALUATION §10) | scripted + human reading |
| Components with real results (SSR) | 24 renders (8 designs × 3 devices), 0 errors, median 8.5 ms | scripted |
| Security | secret scan of staged diffs clean; no new dependencies; no `innerHTML`/`dangerouslySetInnerHTML`; specs are data only; no conversation text in logs (tested); everything local | auto |
| Live Voice | voice code unchanged; unit tests pass; full STT + diarization stack not re-run | unverified on real stack |
| Browser | not verified | unverified |

## Verification (2026-10-18, Generation Inspector / strategies / Fresh Inference)

| What | Result | Kind |
|---|---|---|
| Backend unit tests | 182 passed (+19 inspector: exact request capture, prompt/input correspondence, retries, prompt capture off, bounded store, cache-hit labelling, fresh-run isolation, fresh evolution from a clean state, cancellation before and during a chain, same suggestion block in both representation calls, strategy validation, relational slot rules, explanations on demand, no text in logs, API) | auto |
| Frontend tests, `tsc -b`, lint, build | 62 passed (+11: scheduler no-backlog / pacing / pause / cancel / stale results, run ids, status labels, pipeline rows, evidence without future turns, relational layouts per structure, taxonomy, run export, adaptive-cue redirect + evidence); type-check clean; 1 pre-existing lint warning; main bundle unchanged (294 kB), Explorer chunks lazy | auto |
| Integration (real model) | Cue Engine 2/2, evolution 1/1 | auto |
| `app.cue.evaluate` (8 scenarios) | display latency 1.6–2.1 s (documented 1.5–2.1 s), same kinds of cues, repetition still one cue | scripted + human reading |
| Real-stack API run (:8001, three scenarios, 36 Fresh steps + 10 evolution steps) | all isolation / cache-label / cancel / prompt-range checks passed (EVALUATION §9); step median 5.1 s | scripted |
| Strategies on the real model | 34 suggestions read by hand; structures follow meaning (follow-up → question direction 7/10, transition → topic bridge 4/4); failures listed under Known Issues | human reading |
| Components with real results (SSR) | 34 cases, 0 errors, median 3.8 ms | scripted |
| Security | secret scan of staged diffs clean; no conversation text in the test server log; traces contain no endpoint URL; no `innerHTML`; no new dependencies | auto |
| Browser | not verified (headless Chromium still lacks system libraries; none installed) | unverified |

## Verification (2026-10-17, Evolution Explorer)

| What | Result | Kind |
|---|---|---|
| Backend unit tests | 163 passed (+22 evolution: continuity, deepening, transitions, returns, stable ids, interests, uncertainty, expiry, threads, directions, no future context, replay/speaker switch without calls, conditions, grounding, API) | auto |
| Frontend tests, `tsc -b`, lint, build | 51 passed (+8 evolution derivations: trail, river, branches, interest map + speaker switch, action options, cue lifecycle, diff, suggestion consistency); type-check clean; 1 pre-existing lint warning; build OK, Evolution page is its own 43 kB chunk | auto |
| Integration (real model) | evolution invariants 1/1 (12 turns of the blind date), Cue Engine 2/2 (engine unchanged) | auto |
| Real-model API run on a test server (:8001) | three scenarios built (39/31/31 calls, 57–62 s), replay and speaker switch 0 extra calls, conditions + representations at two turns each (same suggestion 6/6) | scripted + human reading |
| Views with real states | all six views rendered (SSR) at 4 turns of each scenario, 3–19 ms; 500-turn synthetic derivations ≤ 10 ms | scripted |
| Security | secret scan of staged diffs clean; no conversation text in the test server log; `npm audit` 0; no new dependencies | auto |
| Browser | not verified (headless Chromium needs system libraries not installed; no system packages installed) | unverified |

## Verification (2026-10-15, after the maintenance pass)

| What | Result | Kind |
|---|---|---|
| Backend unit tests | 111 passed (was 105; +2 recommender, +4 cue warm-up/keep-alive); suite 6/6 and long-session test 12/12 | auto |
| Frontend tests, `tsc -b`, lint, build | 34 passed (+2 level store); type-check clean; 1 pre-existing lint warning; build OK | auto |
| Integration (real models) | STT 6/6, diarization 2/2, cue 2/2, topic recommendation 7/7 (injection test 3/3 after the fix; failed 3/3 before) | auto |
| Live pipeline before/after (`bench_live.py`, 2 recordings) | identical finals, speaker labels and per-type event counts; latency and memory unchanged within noise | auto (scripted) |
| Cue scenarios before/after (`app.cue.evaluate`, 8) | 5/8 identical cues, 3 vary as in earlier runs; display latency within spread | scripted + human reading |
| First cue decision after backend start | 4.53–4.66 s → 1.18–1.32 s | measured |
| UI markup (SSR of Live Voice Lab + Cue Simulator, initial state) | byte-identical to baseline; CSS hash unchanged | auto |
| Security | no secrets in history (Python scan), no tracked recordings/DBs, no conversation text in server logs, pip-audit/npm audit clean except the known diarization-venv advisories | auto |
| Browser (mic, two people, cues) | reported working by the user on 2026-10-15 | manual (user) |
