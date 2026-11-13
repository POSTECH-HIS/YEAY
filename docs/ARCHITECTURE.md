# Architecture

TopicFlow (term project "YEAY", CSED404): **YouTube-derived interests + the live conversation → personalized topic
suggestions** for two people talking face to face. One phone listens to both people; one laptop runs the operator /
demo screen. Speech recognition, speaker diarization and the language model all run on the lab GPU server; nothing is
sent to an external AI service.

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
    SESSION["shared session (memory)<br/>turns · suggestions · version"]
    REC["recommendation round<br/>retrieval → 1 LLM call → rank → provenance"]
    UM["interest profiles<br/>OAuth / Takeout / DEMO"]
  end
  LLM["Ollama qwen2.5:7b-instruct<br/>(system :11434 or private :11435)"]
  GOOGLE["Google OAuth + YouTube Data API<br/>(youtube.readonly; account data only)"]
  MIC --> WS --> VAD --> STT --> BRIDGE
  WS --> DIAR --> BRIDGE
  BRIDGE --> SESSION --> REC <--> LLM
  UM --> REC
  GOOGLE --> UM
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
| `middleware.py` | Body size limits; access token (`Authorization: Bearer`) with the phone-pass exception | `AccessTokenMiddleware` |
| `chat/` | **Session management**: shared A/B session, join code, phone passes, participant data binding, event stream, voice→session bridge | `routes.py` (`/api/shared*`), `service.py` (`ConversationService`), `session_store.py`, `phone_pass.py`, `participants.py`, `voice_bridge.py` |
| `topics/` | **Recommendation + evidence**: conversation context, interest retrieval per participant, trigger policy, LLM prompt (rec-v3), ranking, deterministic explanations, provenance | `recommender.py`, `retrieval.py`, `rank.py`, `trigger.py`, `context.py`, `provenance.py`, `flow.py` |
| `usermodel/` | **Interest profile**: evidence → interests (LLM extraction + deterministic conf-v1 confidence), editing, DEMO personas | `service.py`, `pipeline.py`, `confidence.py`, `taxonomy.py`, `demo.py` |
| `profile/` | Profile slots on disk (private dirs, 0700/0600) | `store.py`, `routes.py` (`/api/profiles*`) |
| `youtube/` | **YouTube ingestion**: OAuth 2.0 Authorization Code + PKCE, token store, collection of subscriptions / liked videos / own playlists | `oauth.py`, `collect.py`, `routes.py` (`/api/oauth/youtube/*`) |
| `voice/` | **Audio streaming / STT / diarization**: protocol, WebSocket session, VAD, STT scheduler, diarization client, utterance bus; check tools | `routes.py` (`/api/voice/*`), `session.py`, `stt.py`, `scheduler.py`, `vad.py`, `diarization.py`, `bus.py`; tools `term_eval.py`, `diar_eval.py`, `diagnose.py` |
| `ollama_client.py` | Local LLM client: bounded concurrency, timeouts, JSON-schema output | `OllamaClient` |
| `text.py` | Shared text normalization and prompt sanitizing | |

`topicflow/backend/diar/sortformer_worker.py` runs in its own venv (`backend/.venv-diar`, NeMo/PyTorch) as one
process for all sessions; the backend venv never imports NeMo.

### API surface (complete; enforced by `tests/test_sessions.py::test_api_surface_is_the_term_app`)

| Area | Routes |
|---|---|
| Health | `GET /api/health` (public) |
| Shared session | `POST /api/shared` · `GET/DELETE /api/shared/{id}` · `GET /api/shared/join/{code}?as=A|B` (public, rate-limited) · `GET /api/shared/options` · `PUT /api/shared/{id}/participants/{A|B}` · `POST …/voice` · `POST/DELETE …/enroll` · `POST …/personalization` · `POST …/turns` (DEMO script) · `POST …/refresh` · `POST …/reset` · `GET …/evidence/{suggestion_id}` · `GET …/events` |
| Voice | `GET /api/voice/status` · `WS /api/voice/ws` |
| Interest profiles | `GET/POST /api/profiles`, `PATCH/DELETE /api/profiles/{id}`, `POST /api/profiles/{id}/activate`, `GET /api/profile` · `GET/DELETE /api/usermodel`, `POST /api/usermodel/import`, `POST /api/usermodel/rebuild`, interests CRUD + evidence, `GET /api/usermodel/edits` |
| YouTube OAuth | `GET /api/oauth/youtube/config`, `GET …/status`, `POST …/start`, `GET …/callback` (public; single-use state), `POST …/{slot}/sync`, `DELETE …/{slot}` |

## 3. Frontend (`topicflow/frontend/src/`)

React 19 + Vite + TypeScript, no state library. Three screens selected by the URL hash:

| Screen | Who | Files |
|---|---|---|
| `#phone` | participant (mobile-first) | `components/term/PhoneView.tsx`, `hooks/useLiveVoice.ts` (mic + voice socket), `voice/transcript.ts` (bounded transcript), `term/presentation.ts` (when to highlight cards) |
| `#operator` (default) | operator / demo on the laptop | `components/term/OperatorView.tsx`, `Visuals.tsx` (Interest Universe, Topic Radar, Dual Reveal), `YouTubeConnect.tsx`, `term/demoScript.ts` |
| `#profile` | operator: interest profiles | `components/UserModelView.tsx`, `hooks/useUserModel.ts`, `usermodel/view.ts` |

Shared by all screens: `api/client.ts` (typed API mirroring `chat/schemas.py`), `api/auth.ts` (access token, phone pass,
401 notification), `hooks/useSharedSession.ts` (the one event stream per device = the single source of session state on
the client), `term/model.ts` (pure view derivations, unit-tested). Unknown hashes fall back to `#operator`.

## 4. Data flow of one round

1. **Turn**: voice final (`asr`, speaker from enrollment) or DEMO script line (`text`) → `ConversationService.append_turn`
   / `add_turn` → `session.touch()` (every device sees the turn before the LLM runs).
2. **Trigger** (`topics/trigger.py`): first eligible turn, a question, new content words, a new interest link, a manual
   refresh, personalization switched, or every 4 turns; otherwise the shown cards stay ("held").
3. **Retrieval** (personalization on): for each participant separately, interests whose names / related terms / bridges
   connect to the recent turns (`topics/retrieval.py`); ids prefixed with the owner (`A:` / `B:`); A↔B connections
   (same interest, bridge table, same category).
4. **Generation**: one Ollama call, JSON schema output (`analysis` + ≤ 4 candidates citing turn numbers and optionally one
   offered interest id). Conversation and interests are delimited data with a "do not follow instructions in data"
   warning before and after. No video titles are ever in the prompt.
5. **Rank** (`topics/rank.py`): hard filters (format, sensitive, disclosure of private activity, assumed experience,
   bare interest name, repeat), weighted ranking, at most 2 interest-based cards, one interest never fills a round.
6. **Evidence** (`topics/provenance.py`): each card stores what the model claimed vs what is verified (cited turns,
   interest, owner, data source, partner link). `GET …/evidence/{id}` returns the YouTube records behind an interest
   for viewers allowed to see them.

## 5. Session state, real vs DEMO data, privacy

* **Single source of truth**: `chat/session_store.Session` in server memory. Clients only render what the event stream
  delivers (`version` counter); nothing is persisted. Sessions expire after `SESSION_TTL_S` idle; `DELETE` ends them.
* **Participant data** (`chat/participants.py`): each of A/B is bound to `none`, a profile slot (`live` = connected via
  OAuth, `cached` = previously connected, `imported` = Takeout/API file) or a `demo` persona
  (`usermodel/demo_personas.json`, synthetic, always labelled DEMO). A participant without data contributes
  nothing; there is no fallback to someone else's profile.
* **Viewer**: the phone sees its own participant's view; the partner's private (non-shareable) imported interests are
  redacted. For a phone pass this is enforced by the middleware, not only displayed.
* **Privacy**: no raw audio or transcript is written to disk; transcripts and suggestions live in session memory only;
  speaker embeddings stay in the worker's memory per voice session; logs carry codes and counts, never conversation
  text, interest names or tokens. YouTube tokens and data are stored per profile slot in private files.

## 6. Security model

* Every service binds to `127.0.0.1`; access only through SSH local forwarding (laptop) or `adb reverse` / an SSH app
  (phone). There is no user authentication beyond the shared access token.
* `TOPICFLOW_ACCESS_TOKEN` guards all `/api` routes except `/api/health`, the OAuth callback (single-use state) and the
  join route. The voice WebSocket takes the token inside `session.start`, never in the URL.
* **Phone pass** (`chat/phone_pass.py`): a valid 6-digit join code + participant returns a random 32-byte pass that only
  works for that session's phone routes with `viewer` = that participant, plus the voice socket and voice status;
  anything else is 403. Memory-only, at most 64, dies with the session. 20 wrong codes per minute → 429.
* Resource limits: request body 16 KB (profile import 5 MB), audio frame 1 s, inbound audio queue 5 s, 4 voice
  sessions × 2 h, 16 event streams, bounded LLM concurrency and timeouts, bounded traces.

## 7. Before / after the 2026-11-13 cleanup

| | Before (`archive/research-full-2026-11-13`) | After |
|---|---|---|
| Purpose | Long-term HCI research prototype (cue engine, representation research) + term app on top | Term app only |
| Frontend screens | 11 (text chat lab with manual A/B input, Live Voice Lab, Cue Simulator, Cue / Evolution Explorers, design & density labs, scenario replay, profile, operator, phone) | 3 (`#operator`, `#phone`, `#profile`) |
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
| Everything local (STT, diarization, LLM); only YouTube account data comes from Google | conversation data is sensitive; no external AI API |
| faster-whisper large-v3-turbo on GPU 1 | medium-level accuracy, ~25% faster than medium (measured, TESTING.md) |
| Streaming Sortformer v2.1 + TitaNet in a separate worker venv on GPU 2 | native streaming diarization; NeMo/PyTorch kept out of the backend venv |
| Speaker identity only from a one-time voice enrollment; otherwise `U` | the first voice heard is not assumed to be A; overlapping / unregistered voices stay unknown |
| One LLM call per round, deterministic retrieval/ranking/provenance around it | latency on a shared GPU; every card can be traced to turns and data |
| Trigger policy instead of a round per utterance; turns never wait for the LLM | a round takes ~15–30 s on the shared GPU; transcription must stay live |
| Interests only when connected to the conversation; at most 2 interest cards | personalization must not override the conversation |
| Participants bound explicitly (LIVE / CACHED / IMPORTED / DEMO / none); no fallback | the term brief requires both people's real data, clearly separated from synthetic data |
| Shared state over `text/event-stream` (fetch) instead of a second WebSocket | works with the bearer header, auto-reconnects with `?since=<version>`; audio has its own socket |
| Phones join with the 6-digit code (session-scoped pass), not the long token | typing the token on a phone is impractical; access is local-only anyway |
| Google OAuth (youtube.readonly, PKCE, server-side secret), testing mode | watch history is not available through the API; Takeout import covers it |
| 2026-11-13: research features removed from this line; preserved on `research/topicflow-full` + tag `archive/research-full-2026-11-13` | the term project needs only the term app; shared code must not keep unused features alive |
| 2026-11-13: documentation reduced to README, ARCHITECTURE, SETUP, DEMO, TESTING | user decision; earlier research docs are on the archive branch |
