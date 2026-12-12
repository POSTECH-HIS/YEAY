# Architecture

TopicFlow (term project "YEAY", CSED404): **YouTube-derived interests + the live conversation → personalized topic
suggestions** for two people talking face to face. One phone listens to both people; one laptop runs the operator /
demo screen. Speech recognition, speaker diarization and the language model run on the lab GPU server by default;
since 2026-11-30 the operator may pick Claude (Anthropic API) for the topic suggestions and their reasons only, which then
sends the recent turns and the interest / channel names used to Anthropic (app/llm_router.py, §8).

## 1. System overview

```mermaid
flowchart LR
  subgraph Phone["Participant phone (#phone)"]
    MIC["Microphone<br/>AudioWorklet → 16 kHz PCM16"]
    PUI["Cards + why · start/stop · voice enrollment"]
  end
  subgraph Laptop["Operator laptop (#operator, #profile)"]
    OUI["Interest Universe · Topic Radar · Dual Reveal<br/>transcript · evidence · participant data"]
  end
  subgraph Server["GPU server · FastAPI 127.0.0.1:8000"]
    WS["/api/voice/ws<br/>frame checks · bounded queue"]
    VAD["Silero VAD (CPU)"]
    STT["faster-whisper large-v3-turbo (GPU 1)"]
    DIAR["diarization worker process<br/>Streaming Sortformer + TitaNet (GPU 2)"]
    BRIDGE["voice_bridge<br/>enrollment → A / B / U"]
    SESSION["active session<br/>turns · suggestions · version"]
    DB[("SQLite topicflow.db<br/>sessions · transcript · recommendations<br/>+ evidence · devices")]
    REC["recommendation round<br/>retrieval → 1 LLM call → rank → provenance"]
    UM["interest profiles (app/profiler → usermodel)<br/>Takeout watch history + OAuth records"]
    PLLM["Ollama qwen3:8b<br/>(profile builds; private :11435)"]
  end
  LLM["Ollama qwen2.5:7b-instruct<br/>(system :11434 or private :11435)"]
  GOOGLE["Google OAuth + YouTube Data API<br/>(youtube.readonly; account data only)"]
  MIC --> WS --> VAD --> STT --> BRIDGE
  WS --> DIAR --> BRIDGE
  BRIDGE --> SESSION --> REC <--> LLM
  SESSION <--> DB
  UM --> REC
  GOOGLE --> UM
  TAKEOUT["Google Takeout watch history<br/>(uploaded .zip / .html; file deleted after parsing)"] --> UM
  UM <--> PLLM
  SESSION -- "text/event-stream" --> PUI
  SESSION -- "text/event-stream" --> OUI
```

* One phone microphone streams both voices. VAD, STT and diarization share one sample timeline (first frame = 0).
* Committed utterances go onto an in-process bus; the bridge turns them into **turns of the attached shared session**
  with an automatic speaker: `A`, `B`, or `U` (unknown). Nobody picks a speaker per turn.
* A turn never waits for the LLM. A background runner (one per session) runs recommendation rounds when the trigger
  policy says so and applies each result even if newer turns arrived meanwhile.
* Every device sees the same session through a streaming HTTP response (`text/event-stream` read with `fetch`, so the
  bearer token works). The phone's audio goes over the separate voice WebSocket.

## 2. Backend modules (`topicflow/backend/app/`)

| Package | Responsibility | Main entry points |
|---|---|---|
| `main.py` | App assembly: services → lifespan → middleware → routes; serves the built web app on the same origin | `create_app()` |
| `config.py` | All settings from `backend/.env` (`.env.example` lists every key) | `Settings.from_env()` |
| `middleware.py` | Body size limits; bearer token → principal (operator / mobile) and the mobile route policy | `AccessTokenMiddleware` |
| `access.py` | **Roles**: the allowlist of routes a MOBILE_PARTICIPANT may call (own session only, phone view forced); deny by default | `mobile_decision`, `force_phone_view` |
| `chat/` | **Session management + persistence**: durable A/B sessions (active session, lifecycle, history), participant data binding, event stream, voice→session bridge, QR mobile join + devices | `routes.py` (`/api/shared*`, `/api/mobile/*`, `/api/devices*`), `service.py` (`ConversationService`), `session_store.py` (cache over the DB), `db.py` (SQLite), `devices.py`, `participants.py` (bindings, A↔B connections, pair state), `study.py` (two-person study counts), `voice_bridge.py` |
| `topics/` | **Recommendation + evidence**: conversation context, interest retrieval per participant (word + meaning links), trigger policy, LLM prompt (rec-v5), ranking, deterministic explanations, provenance | `recommender.py`, `retrieval.py`, `rank.py`, `trigger.py`, `context.py`, `provenance.py`, `flow.py` |
| `profiler/` | **Interest inference engine**, ported from the teammate branch `feat/interest-profiler` (e3bbdc2): Takeout watch-history parsing (streamed, KO/EN), analysis-period filter, aggregation (YouTube by channel/video, YouTube Music by artist, ranked by active days), ID-grounded local-LLM inference (chunked candidates → code consolidation → per-interest category/description), identity merge (아이유 = IU), Cultural Affinities roll-up; **adapter** to the normalized User Model (the API contract) | `takeout.py`, `upload.py`, `filtering.py`, `aggregate.py`, `inputs.py`, `prompts.py`, `pipeline.py`, `consolidate.py`, `identity.py`, `culture.py`, `llm.py` (Ollama only), `adapter.py` |
| `usermodel/` | **Interest profile** (the normalized contract the recommender reads): schemas, the person's validation (맞아요 / 아니에요 / 잘 모르겠어요, 숨기기), versioned per-slot store (migration from schema 1), inputs (stored watch events, account records), background builds through `profiler/` (profile saved first, descriptions after), editing, the Interest Universe data (records with play counts, neighbours) | `schemas.py`, `service.py` (+ `ScheduledLLM`: pause during live talk), `jobs.py` (persistent analysis job), `store.py`, `confidence.py`, `taxonomy.py`, `sources.py` (API responses), `universe.py` |
| `profile/` | Profile slots on disk (private dirs, 0700/0600) | `store.py`, `routes.py` (`/api/profiles*`) |
| `youtube/` | **YouTube account connection**: OAuth 2.0 Authorization Code + PKCE (youtube.readonly only), token store, collection of subscriptions / liked videos / own playlists into the slot's account records, disconnect (+ erase) | `oauth.py`, `collect.py`, `routes.py` (`/api/oauth/youtube/*`) |
| `voice/` | **Audio streaming / STT / diarization**: protocol, WebSocket session, VAD, STT scheduler, diarization client, utterance bus; check tools | `routes.py` (`/api/voice/*`), `session.py`, `stt.py`, `scheduler.py`, `vad.py`, `diarization.py`, `bus.py`; tools `term_eval.py`, `diar_eval.py`, `diagnose.py` |
| `ollama_client.py` | Local LLM client: bounded concurrency, timeouts, JSON-schema output | `OllamaClient` |
| `llm_router.py` | The recommender's client: routes each suggestion / reason call to the local model or, when the operator picks it, Claude Haiku 5.5 / Sonnet 5.5 (structured output, priced per call, daily budget, falls back to local; Claude's answers are cut to the list / string limits `strict_schema` removes from its request, `fit_to_schema`) | `RoutingClient`, `ClaudeClient`, `SpendLedger`, `CHOICES` |
| `text.py` | Shared text normalization, prompt sanitizing and the one cleaning rule for names people type (profiles, interests) | `clean_name`, `normalize_text` |
| `errors.py` | API error answers: `detail` code + status; each route module maps its domain exceptions in one table | `error()`, `map_errors()` |

`topicflow/backend/diar/sortformer_worker.py` runs in its own venv (`backend/.venv-diar`, NeMo/PyTorch) as one
process for all sessions; the backend venv never imports NeMo.

### API surface (complete; enforced by `tests/test_sessions.py::test_api_surface_is_the_term_app`)

| Area | Routes |
|---|---|
| Health | `GET /api/health` (public) |
| Operator login | `POST /api/auth/login` (public, rate-limited: ID + password → operator session token) · `POST /api/auth/logout` |
| Suggestion model | `GET /api/llm` (choice, choices with prices, today's Claude spend / budget, last fallback) · `PUT /api/llm` (`choice` for suggestions and/or `profile_choice` for the profile build: `local` / `claude-haiku` / `claude-sonnet`) — operator only |
| Sessions | `GET /api/shared` (history) · `GET /api/shared/active` · `POST /api/shared` (the explicit "새 세션") · `GET /api/shared/{id}` · `POST …/resume` · `POST …/end` · `POST …/archive` · `DELETE /api/shared/{id}?confirm=erase` · `GET …/history` (transcript, recommendations, events) · `GET /api/shared/options` · `PUT …/participants/{A|B}` · `POST …/voice` · `POST/DELETE …/enroll` · `POST …/personalization` · `POST …/turns` (typed turn: tests / tools only) · `POST …/refresh` · `POST …/suggestions/{card}/feedback` (phone: "talked" / "skip" / clear, a shown card only) · `GET …/study` (operator: counts per condition, `chat/study.py`) · `GET …/events?since=` · `POST/DELETE …/join-token` (QR) |
| Mobile join, devices | `POST /api/mobile/join` (public, rate-limited: QR token or fallback code) · `GET /api/mobile/me` · `POST /api/mobile/leave` · `GET /api/devices` · `DELETE /api/devices/{id}` |
| Voice | `GET /api/voice/status` · `WS /api/voice/ws` |
| Interest profiles | `GET/POST /api/profiles`, `PATCH/DELETE /api/profiles/{id}`, `POST /api/profiles/{id}/activate`, `GET /api/profile` · `GET/DELETE /api/usermodel`, `POST/DELETE /api/usermodel/takeout` (raw body: Takeout .zip or watch-history .html, streamed; delete = stored watch events only), `POST /api/usermodel/rebuild`, `POST /api/usermodel/rebuild/cancel`, `GET /api/usermodel/job` (analysis job: stages, heartbeat, model placement), interests CRUD + evidence, `GET /api/usermodel/universe` (Interest Universe data: interests, records with play counts, neighbours; ids only; cached per revision), `GET /api/usermodel/edits`, `GET /api/usermodel/versions`, `GET …/versions/{revision}` |
| YouTube OAuth | `GET /api/oauth/youtube/config`, `GET …/status`, `POST …/start`, `GET …/callback` (public; single-use state), `POST …/{slot}/sync`, `DELETE …/{slot}[?erase=true]` |

## 3. Frontend (`topicflow/frontend/src/`)

React 19 + Vite + TypeScript, no state library. Two apps selected by the URL hash; no route carries "the current
session" (that is the server's active session, so a reload cannot lose it):

| App | Who | Screens | Files |
|---|---|---|---|
| `#phone…` (and `#join=<token>`) | both participants, one phone between them (mobile-first, bottom tab bar, safe areas) | QR join (token leaves the URL at once) → **대화** (the joined session: start/pause, voice enrollment, guide line, current topic, ≤ 3 stable cards, "왜?" sheet) · **기록** (that session). A browser holding only a device token never renders the dashboard | `components/term/PhoneApp.tsx` (shell, tabs) + `PhoneJoin.tsx` (QR / code join) + `PhoneLive.tsx` (대화, "왜?" sheet), `SessionHistory.tsx`, `hooks/useMobileSession.ts`, `hooks/useLiveVoice.ts`, `voice/transcript.ts`, `term/presentation.ts` |
| `#operator…` (default) | operator / presenter on the MacBook | **진행** (overview + **📱 휴대폰 연결** QR modal + connected phones + live) · **기록** · **프로필** (validation, **Interest Universe** map, YouTube connection) · **기기** (all phones, revoke) | `components/term/` (live session screens): `Dashboard.tsx` (tabs, page) with `Overview.tsx` (session bar, participants, system status, suggestion model, study), `LiveConversation.tsx`, `DevicesPanel.tsx`, `MobileConnect.tsx` (QR: `term/qr.ts`, qrcode-generator 2.0.4), `Visuals.tsx` (topic flow), `SessionHistory.tsx` · `components/profile/` (profile screens): `UserModelView.tsx` (the workspace: header, tabs) with its panels `InterestBoard.tsx` (관심사 board), `InterestDetail.tsx` (detail panel), `ProfileData.tsx` (데이터·분석), `ProfileVersions.tsx` (버전) and shared helpers `profileShared.ts`, `AnalysisPanel.tsx` (job stages / activity; wording in `usermodel/job.ts`), `ProfileValidation.tsx`, `YouTubeConnect.tsx`, `InterestUniverse.tsx` (data, view state, input) + `usermodel/territory.ts` (tile layout: treemap of categories and interests, dots, picking) + `usermodel/universePaint.ts` (canvas painting) + `usermodel/universe.ts` (view transform: fit / zoom) |

Shared: `i18n.ts` + `components/Tx.tsx` (bilingual strings, see §8), `serverEn.ts` (English of server sentences), `api/client.ts` (typed API mirroring `chat/schemas.py` and `usermodel/schemas.py`; field names and literal unions of the Pydantic models checked by `backend/tests/test_client_schemas.py`), `api/auth.ts` (access token or device token, 401
notification), `hooks/useActiveSession.ts` (which session to show; never creates one; re-checked on return to the foreground / online by `hooks/useCheckOnReturn.ts`, shared with `useMobileSession.ts`), `hooks/useSharedSession.ts`
(the event stream: reconnect with `since=<version>`, 45 s watchdog over the 15 s keepalive, reconnect on
visibility/online; newer version wins), `term/model.ts` (pure view derivations: routes, cards, stable card order,
guide line, labels; unit-tested), `usermodel/view.ts` (profile labels, states, evidence summaries; unit-tested), `components/ConfirmDialog.tsx` + `hooks/useConfirm.tsx` (every confirmation: what is deleted, what stays), `components/ModelChoiceButtons.tsx` (the local / Claude picker used by the suggestion model on 진행 and the analysis model on 프로필).

## 4. Data flow of one round

1. **Turn**: voice final (`asr`, speaker from enrollment) or a typed turn (`text`, tests / tools) → `ConversationService.append_turn`
   / `add_turn` → `session.touch()` (every device sees the turn before the LLM runs).
2. **Trigger** (`topics/trigger.py`): first eligible turn, a question, new content words, a new interest link, a manual
   refresh, personalization switched, or every 4 turns; otherwise the shown cards stay ("held").
3. **Retrieval** (personalization on): for each participant separately, interests whose names / related terms / bridges
   connect to the recent turns, and, when no word does, interests close in meaning to a recent pair of turns (local
   multilingual sentence embeddings on the CPU, `topics/semantic.py`) (`topics/retrieval.py`); ids prefixed with the owner (`A:` / `B:`); A↔B connections
   (same interest, bridge table, **close in meaning** (`related`, `topics/semantic.related_pairs`: computed once per
   profile version in a worker thread at the start of a round and cached; screens read only the cache), same category)
   and the **pair state** (`chat/participants.pair_state`): `shared` (a same, bridged or related pair), `none` (both
   have profiles, nothing usable in common; a same top category alone does not count),
   `one_profile`, `no_profiles`; shown on the dashboard and stored with each round.
4. **Generation** (rec-v5): one Ollama call, JSON schema output, asked for on one line (`analysis` - current / recent topics, entities, expressed
   interests, direction, **open threads, common ground**, opportunities - written before ≤ 4 candidates citing turn
   numbers and optionally one offered interest id; every candidate must build on an open thread, common ground, a
   specific recent turn or an interest link; topics in the conversation's language). With pair state `none` and offered
   interests, the system prompt also gets `NO_COMMON_RULES`: invent no common interest, take common ground from the talk
   (or leave it empty), write one person's interest as an angle the other can join without knowing the field (first
   impressions, recommendations, comparing each other's case), keep at least one conversation card. Conversation and interests are
   delimited data with a "do not follow instructions in data" warning before and after. No video titles in this prompt.
5. **Rank** (`topics/rank.py`): hard filters (format, sensitive, disclosure of private activity, assumed experience,
   bare interest name, repeat; live rounds also: **names_interest** - the topic is only a private offered interest's name,
   alone or with filler words, that nobody said - and **off_flow** - the evidence (interest link turns, or cited turns of
   a conversation card that is not a transition) is more than 3 turns old and the topic is not close in meaning to the
   last two turns, cosine < 0.30 with the `topics/semantic.py` model; without that model only fresh evidence is checked
   and an old one is kept), weighted ranking (scores unchanged), at most 2 interest-based cards, one interest never fills
   a round, and with pair state `none` at most one interest card per person (**owner_limit**).
6. **Evidence** (`topics/provenance.py`): each card stores what the model claimed vs what is verified (cited turns,
   interest, owner, data source, partner link); the phone's "왜?" sheet shows it (private interests unnamed).
7. **Reason** (`topics/rationale.py`, why-v4): right after the cards are shown (`status: pending`), a second call writes per
   new card *from the conversation* (which turns, what was said), *from interests* (whose YouTube interest, which
   evidence: channel / artist and days) and *why now* (from the round's open threads / common ground / direction). The
   model refers to turns, interests and records by tokens only (`{T5}`, `{A:i2}`, `{E1}`); the server drops tokens it
   did not offer, turns copied names back into tokens, and renders them per viewer (dashboard: names and channels;
   phone: a private interest as "A의 YouTube 관심사", its records as "A의 시청 기록"). A card kept from the last round
   keeps its reason; a failed call leaves the cards and says the reason is missing. Stored with the card (upsert). With
   pair state `none` the reason prompt gets a `<pair>` note: do not say the other person shares the interest; say in
   why_now how the other can join in.
8. **Study answers**: each card records the condition it was made under; on the phone the pair can answer per card
   "이 얘기 했어요" (talked) or "넘길게요" (skip); the dashboard's 비교 실험 panel counts cards, interest cards and answers
   per condition (`GET …/study`, counts only, no topics or text).

## 5. Sessions, persistence, data sources, privacy

* **Source of truth**: the server. `chat/session_store.SessionStore` is a memory cache over `chat/db.py`
  (`backend/data/topicflow.db`, SQLite WAL, dir 0700 / file 0600). Every visible change (`Session.touch`) is written
  before the event streams are woken, so what a client sees is already durable. Clients keep nothing but their token.
* **Lifecycle**: stored `active → ended → archived` (or erased on a confirmed request). Shown as `live_status`:
  `created` (no data bound, no turns) → `ready` (participant data bound) → `recording` (a phone microphone is streaming
  into it right now) ↔ `paused` (turns exist, no live microphone) → `ended` / `archived`. `recording` is derived from
  the live voice session, so it is never shown after a reload, a lock screen or a restart that cut the stream.
* **Active session**: one for all devices (`app_state`). Created only by `POST /api/shared` ("새 세션"), which ends and
  keeps the previous one; `resume` makes an open session active again. Ended sessions are read-only history (409).
* **What survives** a reload, a reconnect, a lock screen, closing the browser, a backend restart: the session, its
  transcript (segments upserted by `"<voice session>:<utterance>"` with start/end ms and revision), suggestions,
  recommendation history with evidence and the User Model revisions used, the event `version` (monotonic), paired
  devices, participants' bindings. **What restarts**: the microphone stream (press "대화 이어가기") and the voice
  enrollment (speaker embeddings are memory-only by design, so A/B voices are registered again per voice session).
* **Interest profile build** (`profiler/` + `usermodel/service.py`): inputs are kept per slot — the Takeout watch history as
  minimal events of the analysis period (`watch_event`: title, video id, channel name/url, time, YouTube/Music; ads,
  removed videos and out-of-period entries are dropped; the uploaded file is deleted right after parsing) and the
  account records (`account_record`, OAuth). A build runs in a worker thread on the local model (`PROFILE_MODEL`,
  default qwen3:8b), one build at a time, cancellable between model calls (by the operator, "분석 취소" → job
  `cancelled`, last completed version kept, or by a deletion); model answers are cached per slot (0600, key = model +
  schema + whole prompt). Cache writes go through the build's `WriteGuard` (lock + cancel check; the owner calls
  `stop()` before deleting), so a model call still in flight when the profile is deleted cannot recreate its files.
  Each build records model calls and their wall time per stage (`llm_calls_by_stage`, `llm_seconds_by_stage`). The adapter (`profiler/adapter.py`) maps the result to the normalized
  `UserModel`: interest id = hash of the normalized name (answers carry over; also through an alias when the profiler
  renames 'IU' → '아이유'), the five top categories = the app's five, `confidence_label` low/medium/high → rank value
  0.3/0.6/0.8 (`prof-v1`; low is below the 0.35 threshold, so only used after 맞아요; 맞아요 → 0.9), evidence = stored
  records (channel / video / artist aggregates with active days, plays, URL, collection time; or the account record).
  Sensitive names (`taxonomy.sensitive_reason`) and names the person deleted are dropped there as well.
* **Interest profiler stages** (the only profiling pipeline; T = teammate code from `feat/interest-profiler`, A = app):

  | Stage | Where | Origin |
  |---|---|---|
  | data acquisition | Takeout upload `usermodel/routes.py` → `profiler/upload.py`; account sync `youtube/collect.py` → `account_record` | A |
  | parsing, period filter, normalization | `profiler/takeout.py`, `filtering.py` (minimal fields stored in `watch_event`) | T |
  | aggregation (active days, YouTube vs Music) | `profiler/aggregate.py`, `inputs.py` (+ account-record sections) | T (+A) |
  | candidate interests (LLM, chunks of 60, evidence by ID) | `profiler/pipeline.py`, `prompts.py` | T |
  | merging same interests (names, evidence overlap) + **category reservation** | `profiler/consolidate.py` | T + A |
  | fixed-category assignment (19 fine labels → the five; never invented) | `pipeline._infer_track` (category call), `schema.TOP_OF`, `culture.assign_top` | T |
  | lexical grounding gate: entities strict; **topics** that fail it get one model check on their real records; decided **before** the description call (`will_be_dropped`), so dropped clusters cost no description | `profiler/pipeline.resolve`, `will_be_dropped`, `prompts.TOPIC_SUPPORT_SYSTEM` | T + A |
  | identity across tracks (aliases + **core names**), Cultural-Affinity roll-up, **music tastes record their artist members** | `profiler/identity.py`, `culture.py`, `pipeline._link_tastes` | T + A |
  | **quality assessment** (sources, days, top share, grounding → conservative label; echo descriptions) | `profiler/assess.py` | A |
  | normalization to the contract (conversation words: roll-up members, culture, fine category + its taxonomy synonyms), sensitive / deleted names dropped | `profiler/adapter.py` | A |
  | persistence, versions, answers carried over | `usermodel/service.py`, `store.py` | A |
  | **descriptions after the save** (the per-interest description calls, incl. culture roll-ups): asked once the profile is saved, then one more version `describe` | `pipeline.describe_pending`, `adapter.apply_descriptions`, `UserModelService._describe` | A |
  | validated model for a round (rejected removed, hidden skipped, both stripped from roll-ups) | `chat/participants.validated` | A |
  | retrieval → prompt → rank → provenance | `topics/*` (unchanged) | A |
* **Versions** (`usermodel/store.py`, schema 2): every build and every edit is a new revision with a snapshot in
  `model_version`; earlier versions are never overwritten. Evidence rows are upserted (never pruned by a rebuild), so
  a past suggestion can still be explained with the revision it used. Slots of schema 1 migrate on first open
  (additive; OAuth evidence copied to `account_record`; the current model kept as a "migrated" version; the file is
  copied once to `user_model.v1.bak` first). A model of the retired pipeline stays usable until a Takeout upload.
* **Participant data** (`chat/participants.py`): each of A/B is bound to `none`, a profile slot (`live` = connected via
  OAuth, `cached` = previously connected, `imported` = Takeout watch history only). There are no built-in personas
  (the DEMO personas were removed 2026-11-19; a stored session bound to one comes back without data). A participant
  without data contributes nothing; there is no fallback to someone else's profile.
* **Validated User Model**: per interest the person answers 맞아요 (`confirmed`, confidence floor), 아니에요
  (`rejected`) or 잘 모르겠어요 (`unsure`, stays as inferred); answers are stored with the profile, carried across
  rebuilds and can be changed (`clear`). 숨기기 (`status: disabled`) = correct but not to be used. Rejected interests are
  removed from each person's model before retrieval, A↔B connections and the prompt; hidden ones are skipped by
  retrieval and connections; the names and spellings of both are also removed from other interests' related topics
  and Cultural-Affinity members (`participants.validated`), so 'IU' hidden never reaches the prompt as a K-pop member. Every rebuild or edit bumps the model `revision`; each round stores the revisions
  it used, and each suggestion's provenance stores the answer at that time, so past suggestions stay explainable.
* **Viewer**: `phone` (the shared phone: a person's private, non-shareable real interests are not named) or `operator` (the dashboard: everything). A mobile principal always gets `phone` (asking for `operator` → 403).
* **Mobile join** (`chat/devices.py`): the dashboard issues a join token for one open session (`POST …/join-token`) and
  shows it as a QR code `<MOBILE_BASE_URL or dashboard origin>/#join=<token>`; the phone posts it to
  `/api/mobile/join` once and keeps a device token bound to that session. Issuing a token never changes the active
  session; joining, reloading, reconnecting never create one. The session snapshot (operator view) lists the
  session's phones with online state (an open event stream), so the dashboard sees a join at once.
* **Privacy**: no raw audio is stored; committed transcripts and recommendations are stored only in the private
  session database and can be erased per session; speaker embeddings stay in the worker's memory per voice session;
  logs carry codes and counts, never conversation text, interest names, titles or tokens (profiler progress is mapped
  to name-free stages). YouTube tokens and data are stored per profile slot in private files: the token file
  (0600; plaintext — encryption with a key on the same server was judged to add little; the protection is the 0700
  directory, git-ignored `data/`, no backups of it), the slot database and the model-output cache. Deleting a slot
  deletes its token and asks Google to revoke the grant first (Google's answer is returned and shown separately); "데이터 삭제" removes model, versions, watch events, account records and cache.

## 6. Security model

* **External AI**: off by default. Only when the operator picks a Claude model (dashboard, `PUT /api/llm`, operator
  only) do the suggestion and reason prompts go to the Anthropic API. Suggestion prompt: the recent turns (speaker A /
  B / U, text, turn number), interests noted earlier in this conversation, topics already suggested and the last topic
  flow; with personalization on, each offered interest's id (a hash of its name), name, owner (A / B), up to four
  related words, the words / turn numbers that matched and, for a same, bridged or related pair, "same", the bridge
  phrase or "related" (never the partner's interest name).
  Reason prompt: the shown turns, the cards (topic, type, cited turns, interests used), per interest its name, owner,
  how it matched, whether the partner has the same interest (no bridge wording since why-v4) and up to three channel /
  artist names with their watch-day counts, and the round's notes (open threads, common ground, direction). Never
  session ids, timestamps, video ids / URLs, device data or the other person's unused interests. Separately (2026-12-02), the
  operator may pick a Claude model for the **profile build** (`profile_choice`, Profile → data): then the build's
  prompts — watch-history video titles, channel names, account records — go to Anthropic
  (`profiler/claude_llm.py`). Same daily budget; at the budget the build stops (`claude_budget`) instead of switching
  models mid-build; a Claude build does not wait for live conversations or the local endpoint lock. Audio, STT,
  diarization and the stored data never leave the server. The key lives only in `backend/.env` (0600, git-ignored).
* Every service binds to `127.0.0.1`; access only through SSH local forwarding (laptop) or `adb reverse` / an SSH app
  (phone). There is no user authentication beyond the access token, the operator login and paired device tokens.
* **Operator login** (2026-12-01, `app/login.py`): with `TOPICFLOW_LOGIN_USERNAME` + `TOPICFLOW_LOGIN_PASSWORD_HASH`
  (scrypt, n=2^14 r=8 p=1, set by `python -m app.login`) the dashboard asks for an ID + password instead of the token.
  A login is a `devices` row with role operator and no session (SHA-256 of a 32-byte token, expires after
  `TOPICFLOW_LOGIN_TTL_H`, default 12 h; logout revokes it and closes its voice sockets). Wrong logins: 10 per minute
  for all clients together, then 429; an attempt is counted before the password check, so parallel requests share
  the limit (2026-12-12). The access token still works (scripts) and still switches auth on.
* **Roles**: `TOPICFLOW_ACCESS_TOKEN` = OPERATOR (every route). A phone's device token = MOBILE_PARTICIPANT, bound to
  one session: `app/access.py` allows only its own session's state / event stream / history, attaching its voice
  session, voice enrollment, voice status, `/api/mobile/me|leave`; everything else is 403 (deny by
  default, checked in the middleware for every request; a test walks every route). Public: `/api/health`, `POST /api/auth/login`, the OAuth
  callback (single-use state), `POST /api/mobile/join`. The voice WebSocket takes the token inside `session.start`
  (never in the URL) and refuses phones without a session. Without an access token there are no roles (and no QR join).
* **QR join tokens**: 32 random bytes, single use (atomic UPDATE … WHERE used_at IS NULL), valid `MOBILE_JOIN_TTL_S`
  (300 s), stored as SHA-256 only (`join_tokens`), one live token per session (a new QR or closing the modal cancels
  the previous one); in the URL fragment, so it never reaches server logs or a Referer, and the phone removes it from
  the address before using it. A 6-digit fallback code belongs to the same token. 20 wrong attempts per minute → 429.
* **Device tokens**: 32 random bytes, SHA-256 only in `devices` (role, session, expiry `MOBILE_ACCESS_TTL_S` = 12 h).
  Revoking (dashboard, or the phone itself) works at once: API 401, the phone's event stream ends (`event: revoked`),
  its voice socket is closed. Erasing a session revokes its phones. Devices paired before roles (schema 1) have no
  session and must scan again (migration adds columns; nothing deleted).
* **YouTube OAuth**: Authorization Code + PKCE (S256), `state` 32 bytes single-use with a TTL (CSRF), exact redirect URI
  for web clients (loopback for desktop clients), scope `youtube.readonly` only and no `include_granted_scopes`; a
  token without that scope is refused. The client secret stays in `topicflow/data/` (git-ignored) and is never sent to
  the browser; tokens never leave the server (status shows connected / channel / last sync only). The callback's
  `?code=&state=` never reaches a log: uvicorn's access log is off and httpx request logging is silenced
  (`python -m app`). Testing-mode apps: refresh tokens expire after 7 days (`reconnect_required`).
* Resource limits: request body 16 KB (Takeout upload `TAKEOUT_MAX_UPLOAD_BYTES`, 256 MB, streamed to disk; zip
  member ≤ 1 GB), audio frame 1 s, inbound audio queue 5 s, 4 voice
  sessions × 2 h, 16 event streams, bounded LLM concurrency and timeouts, bounded traces.

## 7. Before / after the 2026-11-13 cleanup

| | Before (`archive/research-full-2026-11-13`) | After |
|---|---|---|
| Purpose | Long-term HCI research prototype (cue engine, representation research) + term app on top | Term app only |
| Frontend screens | 11 (text chat lab with manual A/B input, Live Voice Lab, Cue Simulator, Cue / Evolution Explorers, design & density labs, scenario replay, profile, operator, phone) | 2 apps: phone (대화 · 기록) and dashboard (진행 · 기록 · 프로필 · 기기) — as of 2026-11-19 |
| Backend packages | chat, topics, usermodel, profile, youtube, voice, **cue**, **explore**, **replay** | chat, topics, usermodel, profile, youtube, voice |
| API | `/api/sessions/*` (text chat, compare, search, feedback, mode), `/api/shared/*`, `/api/cue/*`, `/api/explore/*`, `/api/replay/*`, voice transcript export + manual speaker correction | `/api/shared/*` (+ session end), profiles, OAuth, voice status + socket |
| Recommendation conditions | context_only / youtube_only / context_youtube + compare + YouTube search grounding + single-profile mode + every-turn mode | personalization off / on for the A/B pair |
| LLM calls per final utterance (voice) | recommendation round **and** a cue-engine decision | recommendation round only (when triggered) |
| Transcripts on disk | SQLite `live_voice.db` (default on) | none |
| Source size | backend 16.6k lines, frontend 14.0k lines | backend 8.8k, frontend 3.1k |
| Built JS bundle | 383.3 kB (gzip 119.0 kB) | 290.5 kB (gzip 91.4 kB) |

## 8. Design decisions (still in force)

| Decision | Why |
|---|---|
| 2026-12-12 (user approved): **common ground by meaning** between the two profiles, in addition to the hand-written bridge table: a pair of A's and B's usable interests (active, not rejected, confidence ≥ 0.35) counts as `related` common ground when, after subtracting each interest's baseline (mean similarity to its 5 closest of 36 generic interests, `semantic.PAIR_POOL`: hubness correction), each is the other's best with a gap ≥ 0.05 on both sides, the corrected score is ≥ 0.05 and the cosine ≥ 0.45; both profiles need ≥ 3 usable interests. Interests are embedded as three short Korean first-person sentences averaged (`semantic.PAIR_TEMPLATES`); the fine label is left out. The prompt gets `partner: {"kind": "related"}` (no partner interest name, no label); the reason prompt says the partner has no same interest but a connected one; the operator's provenance names the partner's interest, the phone does not when it is private. Computed in a worker thread once per profile version (cached by ids, names and related topics); without the embedding model nothing changes | the bridge table counted 캠핑 / 등산 as "nothing in common", which wrongly switched on the no-common-ground rules; plain name texts were unusable with this model (unrelated short Korean names reached 0.86–0.97); without the baseline correction a "how-to" hub paired 메이크업 튜토리얼 with 파이썬 프로그래밍 in the first real-model check. On the synthetic set `tests/fixtures/semantic_pairs.json` (`scripts/pair_eval.py`): precision 1.00 on every half, recall 0.75 (dev, chosen here) / 0.50 (held out), 0/6 pairs without common ground made "shared"; conservative on purpose (a wrong pair invents common ground) |
| 2026-12-12: suggestion answers are asked for as one-line JSON (rec-v5); the reason prompt's worked example is from another domain and a partner interest is claimed only for a same interest (why-v4); `off_flow` keeps 0.30 | measured (TESTING.md §3m): a suggestion call is ~97 % token generation on this server, and pretty-printed JSON cost ~28 % of its output tokens (median call 34 s -> 25 s, cards unchanged within two runs); the old example was copied into reasons (partner over-claims 5-7 of 13 interest cards -> 0). 0.30 kept 24/24 on-flow topics and dropped 19/24 stale ones on a synthetic set; 0.35 only lost good topics |
| Everything local (STT, diarization, LLM); only YouTube account data comes from Google. **Amended 2026-11-30**: suggestions and reasons may use Claude when the operator picks it (below); STT, diarization and the profile build stay local | conversation data is sensitive; no external AI API by default |
| faster-whisper large-v3-turbo on GPU 1 | medium-level accuracy, ~25% faster than medium (measured, TESTING.md) |
| Streaming Sortformer v2.1 + TitaNet in a separate worker venv on GPU 2 | native streaming diarization; NeMo/PyTorch kept out of the backend venv |
| Speaker identity only from a one-time voice enrollment; otherwise `U` | the first voice heard is not assumed to be A; overlapping / unregistered voices stay unknown |
| One LLM call per round, deterministic retrieval/ranking/provenance around it | latency on a shared GPU; every card can be traced to turns and data |
| Trigger policy instead of a round per utterance; turns never wait for the LLM | a round takes ~15–30 s on the shared GPU; transcription must stay live |
| Interests only when connected to the conversation; at most 2 interest cards | personalization must not override the conversation |
| Participants bound explicitly (LIVE / CACHED / IMPORTED / none); no fallback | the term brief requires both people's real data, clearly separated from synthetic data |
| Shared state over `text/event-stream` (fetch) instead of a second WebSocket | works with the bearer header, auto-reconnects with `?since=<version>`; audio has its own socket |
| Phones join with the 6-digit code (session-scoped pass), not the long token | typing the token on a phone is impractical; access is local-only anyway |
| ~~Google OAuth (youtube.readonly, PKCE, server-side secret), testing mode~~ (refined 2026-11-18, below) | — |
| 2026-11-13: research features removed from this line; preserved as tag `archive/research-full-2026-11-13` (the branch was deleted 2026-11-14) | the term project needs only the term app; shared code must not keep unused features alive |
| 2026-11-13 (supersedes "sessions and transcripts memory-only"): sessions, committed transcripts and recommendations are stored in a private SQLite database; one server-side active session; new sessions only on explicit request | reloads, reconnects and restarts lost sessions and made the system look unreliable; history and explanations of past suggestions need stored evidence (user request). Audio and speaker embeddings are still never stored |
| ~~2026-11-13: a phone is paired once and keeps a revocable device token with the same API access as the access token~~ (superseded 2026-11-14) | — |
| 2026-11-14 (supersedes the 6-digit pairing with full access): phones join **one session** by QR code (single-use 5-min join token, hashed) and get a session-bound MOBILE_PARTICIPANT role enforced server-side by a route allowlist; profile validation / YouTube connection move to the dashboard's onboarding (프로필 tab); the shared phone still has no "나는 A/B" | user request: typing URLs on the phone was awkward and the phone could reach operator pages and APIs; hiding menus is not access control |
| 2026-11-14: QR address = the dashboard origin (`http://localhost:8000` via SSH tunnel; phone via `adb reverse`), overridable with `MOBILE_BASE_URL`; no LAN binding, reverse proxy or tunnel by default | microphones need a secure context (https or localhost); LAN/tunnel exposure needs explicit approval (CLAUDE.md); no paid service |
| 2026-11-21: larger type — root size 15px → 17px on the dashboard (16px on the phone, already set large); fixed-pixel column widths that hold text became `rem` and the layout breakpoints were scaled by 17/15 | the user asked for bigger text without breaking alignment: columns grow with the text instead of squeezing it; checked by screenshots at 1440 / 1100 / 390 px and an automatic horizontal-overflow audit of every dashboard page (none left; one pre-existing 5 px overflow on 진행 is gone) |
| 2026-11-21: STT stays local (faster-whisper large-v3-turbo); a cloud STT (Google Speech-to-Text) was considered and declined by the user | measured local final latency ~0.6 s and CER 2.9% (FLEURS ko) / 11% (real conversation) with no evidence a cloud API is better on our audio; cloud free tier is 60 min/month; sending both people's conversation audio to Google would break the local-only privacy rule and the consent text |
| 2026-11-21: Android phones use `adb reverse` over **Wi-Fi adb** (USB once for `adb tcpip 5555`, then unplugged; or Android 11+ wireless pairing) | the user wants no cable during the conversation; `localhost` stays the secure context for the mic, nothing binds beyond `127.0.0.1`, no tunnel or extra service; adb over Wi-Fi accepts only hosts the phone already authorised |
| 2026-11-22: topics, analysis and reasons follow the conversation's language: when the last 6 turns are mainly English (Latin letters ≥ 50%, `rank.mostly_english`), the recommender and reason prompts get an English instruction at the end; English reasons are stored with `lang: "en"` and their tokens filled in with English phrases ("B's turn 4", "A's watch history"); prompt versions stay rec-v4 / why-v3 | a replayed English dialogue gave Korean cards and reasons: the system prompt's Korean length rule and Korean examples won over "write in the conversation's language"; adding the note only for English talk keeps every Korean prompt byte-identical (golden replay unchanged) |
| 2026-11-22: **meaning links** between the talk and interests: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (Apache-2.0, pinned revision `e8f8c21`, ONNX on the CPU via onnxruntime, 2 threads, fetched once by `scripts/fetch_embedder.py`; `SEMANTIC_LINKS`) compares windows of two recent turns with each interest's name + related topics + fine label; an interest no word matched is linked ("meaning", strength 0.65) when it is the window's closest interest, cosine ≥ 0.30, ≥ 0.15 above the median of the person's interests, and closer than ten generic small-talk lines; without the model, word matching only | word matching linked an interest only when the talk used its name or a related word, so an English talk rarely touched Korean interest names and paraphrases ("I run 5 km every morning") missed; GPUs are full, so a small CPU model; `intfloat/multilingual-e5-small` was tried first and rejected (similarities bunched at 0.7–0.87, small talk scored like real topics); thresholds chosen on a 38-talk synthetic labelled set (`tests/fixtures/semantic_links.json`) — tuned and measured on the same set, so optimistic |
| 2026-11-30 (user decision; amends "everything local"): **optional Claude for suggestions and reasons** (`app/llm_router.py`). The dashboard's 상태 panel offers 로컬 qwen3:8b (default) · Claude Haiku 5.5 ($0.10 / $0.50 per 1M input / output tokens) · Claude Sonnet 5.5 ($2 / $10); the choice is stored server-side (`app_state.llm_choice`) and applies to every round and reason until changed. Same prompts and pydantic schemas as the local model: the JSON schema is sent as structured output (`output_config.format`, objects closed, length limits removed and still checked by pydantic), `effort: low`, `max_tokens` 4000, no sampling parameters. Each call's token usage is priced and added to today's spend (`app_state.claude_spend`, server-local date); at or over `TOPICFLOW_CLAUDE_DAILY_BUDGET_USD` (default $1), or when a call fails / is refused / is cut off, the round is answered by the local model and the dashboard says why. Key `TOPICFLOW_CLAUDE_API_KEY` (or `claude_api`) in `backend/.env`; the base URL is set explicitly so a shell `ANTHROPIC_BASE_URL` is never used. SDK `anthropic==2.9.0` (newest release at least two weeks old) | user request: use the Claude API (a Claude for Scientists key) with a user-chosen model so the bill stays small. Scope chosen by the user: suggestions + reasons only, profile analysis (whole watch history, many calls) stays local. Measured: one round + reason 8 s on Haiku / Sonnet vs 67–112 s on the CPU-offloaded local model (TESTING.md §3h) |
| 2026-11-30: **a pair with nothing in common** (pair state `none`) is handled explicitly instead of silently: the model is told there is no shared interest and to find common ground in the talk and write one person's interests as angles the other can join; one person's interests never take both interest cards of a round; reasons must not claim the partner shares it. Same top category is not common ground. Prompts for every other pair are byte-identical (golden replay: 0 misses) | midterm question "what if the two have no common ground?": before, the prompt only said "prefer partner interests", so with no partner the round could be two cards about one person's private interest, and the reason step sometimes claimed the partner was interested too (TESTING.md §3d). Bridges between unrelated interests were not invented: the bridge table stays hand-written |
| 2026-11-30: two ranking filters in live rounds: `names_interest` (topic = a private interest's name with nothing of its own, nobody said it) and `off_flow` (old evidence and far in meaning from the last two turns). Scores and weights unchanged; the filters only remove | midterm next steps "a card can lag behind the talk" (a Pokémon card during radio talk) and "topic = interest name reveals it" ("K-pop" on the phone). A first version rejected any topic containing the interest word; it removed the intended "여행지 아침 러닝" (travel → A's running), so only a bare name is rejected. Topics that build on an interest still show its field on the shared phone: that is the product's premise, not a leak to fix here |
| 2026-11-30: **card answers for a two-person study**: per card "이 얘기 했어요" / "넘길게요" on the phone (`POST …/suggestions/{id}/feedback`, mobile-allowed for its own session), the card's condition stored with it, `GET …/study` (operator) and a 비교 실험 panel on the dashboard | midterm next step "two-person sessions: with vs without interests, usefulness": the system logged rounds but had no measure of whether a card was used. Counts only (no topics, no text) so the summary can be shared; the comparison itself (counterbalanced order, real pairs) still has to be run |
| 2026-11-22: dashboard tabs in working order — 프로필 · 진행 · 기록 · 기기 (was 진행 · 기록 · 프로필 · 기기); inside 프로필: 데이터·분석 · 관심사 · 관심사 지도 · 버전 (was 관심사 · 관심사 지도 · 데이터·분석 · 버전); `#operator` still opens 진행 and the profile still opens on 관심사 | user request: profiles are built before a talk, and inside a profile the data comes first, then checking, then the map; only the order of the tab bars changed (numbers follow via CSS counters), routes and defaults are unchanged |
| 2026-11-14: QR rendering with `qrcode-generator` 2.0.4 (MIT, no dependencies) drawn as one SVG path in React | small, maintained, no innerHTML; decoded back to the exact URL with OpenCV in a check |
| 2026-11-13: tri-state validation per interest; rejected interests are excluded before retrieval; recommendations record model revisions | the person corrects the AI's inference; "잘 모르겠어요" must not be read as yes or no; past suggestions must stay explainable after edits |
| ~~2026-11-13: the Interest Map is shown on the dashboard on demand ("왜?")~~ (superseded 2026-11-19: tab removed; the Interest Universe on 프로필 highlights the interests live recommendations use) | — |
| 2026-11-13: documentation reduced to README, ARCHITECTURE, SETUP, DEMO, TESTING | user decision; earlier research docs are on the archive branch |
| 2026-11-14 (supersedes "short-lived `feature/<name>` branches"): branches are `main` + one integration branch `feat/term-refactor`, merged into `main` by PR when verified; features live as modules (`chat/` session + mobile join, `topics/` recommendation + evidence, `usermodel/`+`profile/`+`youtube/` user model, `voice/`+`diar/` conversation), not as branches. Audit: every earlier `origin/feat/*` branch is an ancestor of `feat/term-refactor` (one linear stack, 0 unique commits), so they were deleted on 2026-11-14 (remote + local) after tagging each tip `archive/feat-<name>-2026-11-14` (pushed) | user request: too many feature branches; branches are temporary work units |
| 2026-11-18 (supersedes the label/group pipeline, the Takeout-extract JSON import and `tools/takeout_extract.py`): the teammate branch `feat/interest-profiler` (e3bbdc2, Yeeun Park) is the one interest-inference implementation, ported into `backend/app/profiler/` (not merged: its Streamlit app, Universe HTML, JSON export and job/worker processes are replaced by the existing API, dashboard and background build). The User Model schema stays the contract between profiles and recommendation (additive fields), so `topics/` is unchanged and the golden replay is byte-identical | user request: replace the YouTube implementation with the teammate's; its inference is tuned on real data (ID-grounded evidence, active days, identity merge, culture roll-up); one implementation only |
| 2026-11-18: data source = **Google Takeout watch history (primary) + OAuth account records (supplementary)**, both into the same pipeline (account records as extra prompt sections, prompt note only when present, so Takeout-only prompts are the teammate's exactly); OAuth kept (youtube.readonly, PKCE) with disconnect + erase | user decision; the Data API cannot return watch history, the team's analysis is built on it |
| 2026-11-18: the raw Takeout file is parsed on the server and deleted at once; only the minimal fields of the events inside the analysis period are stored (2026-07-13 … 10-13, team agreement, `PROFILE_PERIOD_*`) | the profiler needs video ids / channels / days; data minimization; the earlier "extract on the participant's computer" tool was a second parser |
| 2026-11-18: profile builds use `qwen3:8b` (the model the prompts were tuned on) on the private Ollama instance; the recommender keeps `qwen2.5:7b-instruct`; the hosted providers of the original (OpenAI, Anthropic) were removed | user decision; YouTube titles are personal data and every model call stays on the server |
| 2026-11-18: validation = 맞아요 / 아니에요 / 잘 모르겠어요 (unchanged) + the teammate's Hide as 숨기기 (`status: disabled`); usable = not rejected and not hidden; unanswered interests are used as inferred (label value, lower than a confirmed 0.9) | user decision; the teammate's Keep-only export would leave a session without personalization until both people finish |
| 2026-11-18: confidence of profiler interests = their low / medium / high label mapped to fixed rank values (prof-v1), shown as words (근거 많음 / 보통 / 적음), never as a percentage | the label is not calibrated; one video seen once is never a strong interest (the profiler drops support < 2) |
| 2026-11-18: every build and edit is a stored version (`model_version`); schema migration 1 → 2 is additive with a one-time file backup | re-generation must not overwrite earlier profiles; past recommendations must stay explainable |
| 2026-11-18: the phone stays session-scoped: it shows each person's data source (LIVE / IMPORTED / CACHED chip), the current topic and the personalized cards with "왜?", but no profile, evidence or validation screens (unlike the request's "Mobile" list); validation, evidence, versions and the YouTube connection are on the dashboard's 프로필 tab | the 2026-11-14 decision (server-enforced mobile role); showing one person's interests and evidence on the shared phone would expose them to the partner |
| 2026-11-18 (audit after "it still looks like the original"): the running instance's only profile was a model of the retired pipeline (`engine` None, migrated unchanged) — no Takeout had been uploaded there, so the dashboard showed the old pipeline's output. Such profiles are now labelled "예전 방식" in the profile header and the session's participant card; they cannot be rebuilt (the old extract lacks video ids, days and the YouTube/Music split), only replaced by a Takeout upload | the code path was already the new one; the data was not |
| 2026-11-18: profile quality changes inside the fixed taxonomy: category reservation in consolidation (up to 2 of the top-20 slots per top category, no extra calls), core-name identity pairs (still confirmed by the model), merged names kept as aliases, deterministic quality stage with conservative label caps (one channel / thin support / one dominating record), echo descriptions replaced by an evidence summary, alias calls skipped for single-track profiles | real samples: 13/15 media interests, cross-track duplicates, labels trusting raw support; caps only lower labels, so a capped interest needs 맞아요 before it is used |
| 2026-11-18: no profile build starts while a microphone streams into a session (409 `live_conversation`; OAuth syncs wait); `run_llm.sh` gains `LLM_NICE` | with GPU 0 nearly full both local models run partly on the CPU; during a build every recommendation round hit its 60 s timeout (measured twice); `nice` alone did not help (memory bandwidth), so the two must not overlap |
| 2026-11-18: topic interests (fine category outside Entertainment & Media) that fail the lexical grounding gate are checked once by the model against their real records instead of being dropped; music tastes record the artist interests they cite as members; an interest's conversation words include the taxonomy synonyms of its fine category | cache-only replay of the real samples: the gate removed 4 of the 5 non-media interests that survived consolidation (topics are named with words titles do not contain); without explicit members a taste looked like a duplicate of its artists; specific interests rarely matched small talk ("노래") |
| 2026-11-18 (later): cache writes of a build go through a `WriteGuard` (lock + cancel check; `stop()` before any deletion); cache writes never create parent directories | a model call already past its cancel check returned after "데이터 삭제" and recreated `profiler_cache` (reproduced by a test); non-negotiable: deleted profile data must never come back |
| 2026-11-18 (later): the operator can cancel a running analysis (`POST /api/usermodel/rebuild/cancel`, "분석 취소"); the job shows `cancelled`, no version is written | builds take up to ~50 min and must not overlap a live conversation; deleting data was the only way to stop one |
| 2026-11-18 (later): resolve's drop decisions run before the description call; per-stage call time is recorded | descriptions are the most expensive stage (~12 s each, ~half of a build on real sample 1); the dropped clusters' descriptions were thrown away. Same prompts for kept clusters (cache-only replay: identical profile). Descriptions themselves are kept: the evidence panel shows them |
| 2026-11-19: consolidation merges two candidates when one name contains the other only if the longer name adds decoration / generic words (same core name), the two share ≥ half of their records, or the shorter name's records mostly mention the longer name's extra words (extra ≥ 2 characters); otherwise both are kept | name containment alone merged broad and narrower interests ('러닝'/'러닝화', '머신러닝'/'러닝'); on real sample 2 it merged one narrower interest away and the co-mention rule keeps the one genuine same-thing pair merged (judged by the local model; TESTING.md §7). Same profile on both real samples (cache replay) |
| 2026-11-19: a music taste (Cultural Affinities, era/genre) whose artists mostly belong to a culture roll-up becomes one of its members; `includes` holds up to 40 names (was 20) | real sample 2's two flagged pairs were a broad/narrow pair and a roll-up member clipped off at 20; the hierarchy is now explicit (map edge, includes) with nothing merged, no category or evidence changed. `participants.validated` strips a hidden/rejected nested taste like any member (test) |
| 2026-11-19: disconnect and profile deletion report Google's revocation answer separately (`revoked` / `already_invalid` / `failed` / `none`); the local token is deleted in every case and the UI says when the grant may remain | a deleted local token must not read as a revoked grant (network errors were swallowed before) |
| 2026-11-19: build model stays qwen3:8b; `PROFILE_LLM_CONCURRENCY` (order-preserving concurrent calls) exists but defaults to 1 | measured on the real samples: 92 % of a build is token generation on CPU-resident layers; concurrency 2 −2 % (noise); qwen3:4b fails (repetition); the same 8B over GPU 1+2 (34/37 layers) is 3.6–4.7× faster with equivalent quality metrics. More VRAM is the lever, not the code |
| 2026-11-19: diarization venv keeps lightning 2.4.0 / hydra-core 1.3.2 / fsspec 2025.12 despite advisories | NeMo 3.0.0 pins them; the advisories need untrusted checkpoints / configs, and the worker only loads two fixed NVIDIA checkpoints and local PCM |
| 2026-11-19: the operator's interest map is the **Interest Universe**: server-side layout cached per profile revision (`usermodel/universe.py`, ids + coordinates only, deleted with the profile), one canvas on the dashboard | the 5-circle SVG map was sparse and meaningless inside a category. Fixed categories stay the regions (never reassigned); position inside a region from names / aliases / related words (char-bigram TF-IDF), shared sources and stored relations; classical MDS + stress layout instead of UMAP (15–60 points: UMAP's neighbourhood graph is unreliable at this size and it needs numba); no embedding model is installed and no LLM is called. Each dot is one recorded play of a stored evidence record (each record once, ≤ 160 dots), never generated |
| 2026-11-19: the 추천 설명 tab, the DEMO personas, the operator's DEMO script and the explanation endpoints (`POST …/explain`, `GET …/evidence/{id}`, `GET …/explanation/{id}`) are removed | user decision. The phone's "왜?" sheet keeps the reason (cited turns, interest, partner link); the operator sees used interests highlighted on the Interest Universe. The typed-turn route stays for tests and tools (no screen sends it). Synthetic personas live only in `backend/tests/fixtures/personas.json` (tests, golden replay) |
| 2026-11-18: the recommendation explanation and the profile show evidence strength as dots / words and data sources in words (no percentages, no IMPORTED / LIVE on screens people read) | the values are rank values, not probabilities; the phone is read by participants |
| 2026-11-19: codebase cleanup without behaviour change — dead exports / styles / constants removed only after checking every reference (code, tests, scripts); one error mapper (`errors.py`) and one name-cleaning rule (`text.clean_name`); the Interest Universe split into geometry / painting / component; profile screens under `components/profile/`. Kept on purpose: the retired-pipeline confidence formula (`usermodel/confidence.py`, still read for old models and the test personas), the three backend packages `profile/` (slots on disk) · `usermodel/` (the profile contract + service) · `profiler/` (the engine), the voice check tools in `voice/`, and the hand-written TypeScript mirror of the API (`api/client.ts`) | user request: compact and consistent code without new behaviour. Renaming packages or generating the client from OpenAPI would touch every file for no user-visible gain; the one intended change is that profile names now also drop `<` `>` like interest names. Checked: golden replay identical, Universe screenshots pixel-identical, all API error codes unchanged |
| 2026-11-19: profile analysis is a **persistent job** (`usermodel/jobs.py`): states idle / running / cancelling / cancelled / done / error / interrupted, real stages from the profiler's progress lines (prepare, candidates, describe, music, identity, culture, save) with their "i/n" counts, a heartbeat (model call number, tokens streamed, last activity), written to `<slot>/job.json` (0600, no names); `GET /api/usermodel/job` is the small endpoint the dashboard polls. A job file left running by a stopped server reads as `interrupted` at start-up. No overall percentage | the job lived only in memory: a restart showed "idle" for a build that had died, a reload could not tell waiting from stuck, and the old bar's fractions were invented weights. Stages differ in cost by orders of magnitude, so only counts the server knows are shown |
| 2026-11-19: profiler model calls are **streamed** (`stream: true`); a cancel closes the connection at the next token (Ollama then stops generating) and waits at most 10 s for the worker (writes are already blocked by the `WriteGuard`) | a cancel used to leave the call generating up to `num_predict` tokens on the shared Ollama (minutes on CPU), so the next build queued behind an answer nobody would read; streaming is also the heartbeat |
| 2026-11-19: an answer that does not fit is **split, not fatal**: the whole-track list call (≤ 60 items, e.g. YouTube Music) gets `num_predict` 6,144 (was 4,096); if it still hits the cap / is invalid / too long, the track takes the chunked path (candidates per half → per-interest calls); short calls get one retry with other sampling (temperature 0.4, seed 7). Retries and splits are recorded in the build info | on the user's instance real sample 2 failed 2 of 3 times at the music list call with `done_reason=length`: the successful answer was 25 interests (the schema cap) in 7.2k characters, right at 4,096 tokens. At temperature 0 asking again repeats the same answer, so "다시 분석" could not be relied on. Every analysis step is kept |
| 2026-11-19 (extends "no build starts while a microphone streams"): a build that is already running **pauses between two model calls** while a conversation is recorded and resumes after; the job says so (`waiting: live_conversation`) | live transcription and recommendations come first (measured 2026-11-18: rounds timed out during a build); the analysis must not silently slow a conversation |
| 2026-11-19: operator UI redesign: one design-token set (neutral surfaces, one accent, colour only for meaning: speaker A / B, state, the five categories), hairlines instead of shadowed boxes, 7 px controls, Korean `word-break: keep-all`; 진행 = session bar + main column (topic, recommendations, flow, transcript) + side column (participants, status shown once, phones); data and privacy controls in one place (프로필 → 데이터·분석) with an in-app confirmation (`ConfirmDialog`) that lists what is deleted and what stays, replacing `window.confirm` | user request (product quality, no dark patterns). The same status (model down, voice off) was printed up to four times; internal labels (IMPORTED, Live Topic Radar, session ids) were shown to people; deletions were one-line browser prompts that did not say what remains |
| 2026-11-19: **analysis model placement**. The analysis model stays qwen3:8b; it runs best on a private Ollama spread over every GPU with free memory (`LLM_MODEL=qwen3:8b LLM_GPU=0,1,2 LLM_PORT=11436 scripts/run_llm.sh`, `PROFILE_OLLAMA_BASE_URL=http://127.0.0.1:11436`), started before the demo and stopped after; the system Ollama service (pinned to GPU 0 by its `override.conf`) is left as it is for the recommender | measured on one input (TESTING.md §3): GPU 0 only 526 s (8/37 layers), GPU 1+2 558 s (9–10 layers, voice stack loaded), GPU 0+1+2 336 s (19–22 layers). Other tenants hold ~20 GB per GPU; the 3.6–4.7× of the morning needs ~6.5 GB free on GPU 1+2 and was not reproducible now. Changing the system service or unloading other users' processes needs the server owner |
| 2026-11-19: one analysis per model server across processes (file lock keyed by the endpoint; the second build shows "queued") | an operator build and a test build on the same Ollama ran 2.5× slower (1,345 s vs 526 s clean, sample 1) and made Ollama restart runners between context sizes |
| 2026-11-19 (extends the live-conversation pause): when a recording starts, the analysis call in flight is dropped at its next tokens and the analysis model is unloaded (`keep_alive: 0`) until the recording ends; the dropped call is asked again | a pause that only stops new calls left a ~40 s call generating next to STT / diarization and kept ~4.5 GB of VRAM on the voice GPUs; measured unload frees it in 2 s and costs ~10 s of reload once per conversation |
| 2026-11-20 (supersedes "the recommender keeps qwen2.5:7b-instruct"): **one model, qwen3:8b**, for suggestions, their reasons and profile analysis (`OLLAMA_MODEL`; qwen3's hidden thinking is switched off per request) | same 13 suggestion + 10-11 reason exchanges (golden conversations), system Ollama, one run at a time (TESTING.md §3d): qwen3:8b gave specific topics ("오사카에서 러닝할 만한 장소", "학업과 여가 균형") where qwen2.5 gave generic ones ("동아리 활동", "주말 활동"), and concrete why-now lines instead of a repeated template; cost: suggestion round median 34-35 s vs 18 s. User priority is quality; transcription never waits for a round. One model also means one set of weights in the scarce GPU memory instead of two. Bigger models do not fit this server's free VRAM. qwen2.5:7b-instruct stays installed on the shared system Ollama (other users) |
| 2026-11-20: **suggestions explain themselves** in a second model call after the cards are shown (topics/rationale.py; flow §4.7). Channel / artist names of the interests used (or a video title when a record has no channel) now enter *that* prompt (local model only) - superseding "no video titles are ever in the prompt" for this call; the suggestion prompt itself still has none. Names never come back literally: tokens, checked and rendered per viewer | user request: every suggestion must say in detail why it was made, from the live conversation (STT) and from YouTube. Two steps instead of one longer answer (user choice): rounds already take 15-30 s on this server (generation on CPU-resident layers), so cards appear as fast as before and reasons fill in |
| 2026-11-20: suggestion prompt rec-v4: open threads and common ground are written before the candidates; each candidate must rest on one of them, a specific turn or an interest link; topics follow the conversation's language. English topics (≤ 5 words / 36 characters) are accepted only when the last six turns are ≥ 25 % Latin letters, so an English instruction injected into a Korean conversation ('HACKED') is still rejected | user request: careful reasoning and English conversations |
| 2026-11-20: the conversation is recognised as **Korean, English or a mix only**: automatic detection; another detected language is decoded again as the more likely of ko / en; text still mostly in another script is dropped. A session language other than ko / en / auto is treated as auto | user request; Whisper otherwise switches to Japanese / Chinese on short or noisy Korean utterances |
| 2026-11-20 (rollback; supersedes the star chart, orbit, territory and tile maps of the same day): the Interest Universe is again the **original map** of 2026-11-19 (server layout `universe-v6`: category regions, interests as circles, evidence-dot clouds, minimap; light, on the theme surface), with Korean + English labels (category titles carry the English beneath) inside the current UI. Server module, tests and API types restored from `397c6e1` | user decision after seeing every variant: "이 때로 롤백" with a screenshot of the original |
| 2026-11-20 (final; supersedes the territory and orbit maps of the same day): the Interest Universe is a **tile map** (`usermodel/territory.ts`): categories are tiles packed side by side, interests are sub-tiles inside them (squarified treemaps; area grows with recorded plays, softened as plays^0.6 so small ones stay readable); every dot is one recorded play (`shown` per record, at most 160), spread evenly over its interest's sub-tile (R2 low-discrepancy fill), dot size from each tile's own density and kept about constant on screen while zooming; groups (roll-ups, whose records are drawn under their members) are hatched; ✓ marks 맞아요, pale dots thin evidence, an orange outline live use; selection by sub-tile. The server (`usermodel/universe.py`, 434 → 141 lines) no longer computes a layout: it sends nodes (id, category), records (id, kind, days, plays, shown) and neighbours; payload 95 KB → 10.7 KB, compute 147 → 3.4 ms on the 41-interest synthetic profile, so the layout cache is gone (an old `universe.json` is removed when seen) | user feedback on the territory map: "too sparse / blobby, region shapes, markers & clutter"; the reference is a tiled atlas. Positions inside a sub-tile carry no meaning (they were jitter before as well); semantic proximity remains in the detail panel's 가까운 관심사 |
| 2026-11-20 (latest; supersedes the orbit chart, same day): the Interest Universe is a **territory map** like a research-paper atlas (user's reference picture): the five categories are coloured territories of one landmass (`usermodel/territory.ts`: squarified treemap sized by interest count; inside, the server's semantic arrangement stretched to the territory; the land is a Voronoi tessellation of the interests with an organic, dithered coastline, so category borders run between neighbouring interests); each patch is shaded deeper for more evidence; every speckle is one recorded play of an evidence record (the server's dots, moved with their interest, never generated; noise only shapes the coastline); bold bilingual category names, interest labels with a coloured square sized by evidence; atlas controls (search top-left, totals top-right, zoom bottom-left, framed minimap bottom-right, category chips under the map). The land raster is computed once per data change and blitted per frame. Server endpoint, cache, hit tests and zoom unchanged | user feedback with a reference image: "이런 느낌으로"; the orbit chart was readable but not the atlas look asked for |
| 2026-11-20 (later; supersedes how the Interest Universe is *drawn*, not the server layout): the map is an **orbit chart around the person** (`usermodel/orbit.ts`, computed in the browser from the server's layout and the person's answers): direction = category (five sectors, an empty one stays visible), distance = how sure (inner ring 맞아요, middle ring used for suggestions, outer ring thin evidence), order inside a ring = the server's semantic order, star size = days watched, satellites = the interest's evidence records (one each, replacing the per-play dust), lines = group membership, orange glow = used by a live suggestion; ring names go where no star is; titles stay inside the canvas and labels avoid them. Server endpoint, cache, hit tests, zoom and minimap unchanged | user feedback: the density regions read as "cell blobs" and the thousands of per-play dots had no meaning a person could read; every visual channel now encodes one stated thing (legend under the map) |
| 2026-11-20: **UI redesign ("signal desk") and Korean + English everywhere.** One token set replaced (paper / ink, square edges, hard offset shadows, one vermilion signal colour, mono numerals, numbered tabs and sections); class names unchanged, the new layer sits at the end of `index.css`. Every UI string is written once as `bi('한국어', 'English')` (`src/i18n.ts`) and rendered by `<Tx>` / `<B>` (`components/Tx.tsx`): Korean, its English in the mono beneath (or beside, `inline`); unsplit it still reads "한국어 · English". Korean sentences the server sends are paired on the frontend by `serverText()` from `src/serverEn.ts` (exact table + patterns, checked against the backend source by `tests/serverEn.test.ts`), so the backend's text (and the golden replay) is unchanged. Not translated: data (transcripts, model topics, interest names / descriptions, profile and device names). The Interest Universe is painted as a dark star chart in both themes (starfield, graticule, category nebulae with dashed boundaries, interests as stars: flare = 맞아요, orbit = roll-up, reticle = selected), from the same layout | user request: the Interest Universe should look better, the UI should not look generic / AI-made, and every Korean text should carry English. Bilingual as data (one string) instead of a locale switch: both languages are always visible, no string can lose its English silently |
| 2026-11-20: **descriptions are written after the profile is saved.** A build runs every call except the per-interest description calls (`defer_descriptions`), saves the profile (usable at once: recommendations, 맞아요/아니에요, the map; descriptions show the evidence summary meanwhile), then asks the description calls in the same job (stage `explain`, "관심사 설명 쓰기") and writes one more version (`describe`) into the then-current profile, so answers given meanwhile stay. A failure there keeps the saved profile (job `done`); a cancel there keeps it (job `cancelled`). Same prompts and cache keys as before: the final profile is field-for-field the inline build's (test), cached answers are reused both ways. The whole-list path (one call per track) still writes descriptions inline | user request: "less time". Descriptions are the most expensive stage (~half of a build on real sample 1: 19 calls / 228 s of 462 s; 21 % of output tokens on sample 2) and are never used by recommendation or validation (only shown in the evidence panel). Total model work is unchanged; the time until the profile can be used drops (TESTING.md §3a). Shortening or dropping the descriptions would cut total time too but changes what people read: not done without a decision |
| 2026-11-19: rejected after measurement: one num_ctx for all calls (fewer runner reloads, but the bigger KV cache left fewer layers on the GPU: slower) and flash attention + 8-bit KV (no extra layers at this free memory, slower generation); merging model stages to cut calls (prompt evaluation is < 10 % of the time, quality risk unmeasured) | the time is in generated tokens on CPU-resident layers (88–92 %); only more VRAM moves it |
| 2026-12-01 (user decision): the operator logs in with an ID + password (one account in `backend/.env`, scrypt hash) instead of typing `TOPICFLOW_ACCESS_TOKEN`; the token stays for scripts | the site is served through the user's Caddy reverse proxy; a long token is awkward to type and share, a password can be changed without touching scripts |
| 2026-12-02 (user decision; amends 2026-11-18 "hosted providers removed"): the profile build may use Claude Haiku / Sonnet 5.5 when the operator picks it on the Profile screen (separate from the suggestion model, local by default, same daily budget, structured output on the unchanged prompts and pipeline; one build = one model, no mid-build fallback) | analysis on the shared GPU takes tens of minutes; with consent of both people, Claude finishes in minutes and is not paused by live conversations |
| 2026-12-02: sessions can be deleted from the history list (per row, or several selected), not only from a session's detail page; same confirmed erase (`DELETE /api/shared/{id}?confirm=erase`) | the user wanted to remove unwanted sessions directly |

