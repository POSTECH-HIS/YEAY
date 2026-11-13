# Term Project Audit & Refactoring Plan (CSED404)

Status date: 2026-11-13. Branch `feat/term-refactor` (from `feat/yeay-scenarios`).
The audit was done against the code, the running server (`/api/health`) and the local data folders, not the docs.
Labels: **implemented** (code exists), **tested** (automated tests), **verified** (checked by hand on the real stack),
**not available** (cannot be built with what we have).

Goal of the term project: *YouTube-derived personal interests of A and B + live conversation → personalized topic
recommendations whose provenance can be explained.*

---

## Phase 1 — Audit

### A. YouTube integration

| Question | Finding | Evidence |
|---|---|---|
| Where does YouTube data come from? | Only from **files the user imports**: a Takeout extract made by `tools/takeout_extract.py` on the user's own computer, saved YouTube Data API JSON responses (`subscriptions.list`, `videos.list(myRating=like)`, `playlistItems.list`), or a hand-written video list. The server never calls Google for the user model. | `backend/app/usermodel/sources.py` (module docstring, `parse_upload`) |
| Is OAuth implemented? | **No.** There is no OAuth client, no redirect handler, no token storage. The API-response parser expects JSON the user fetched elsewhere. | `grep oauth` → only comments/notes; no Google auth library in `requirements` |
| Why are recommendations produced without an access token? | Two different "tokens" exist: (1) `TOPICFLOW_ACCESS_TOKEN` is the *app's* own password, not a YouTube token. Profiles (and thus personalization) are **disabled** when it is unset (`main.py:121`). (2) There is no YouTube token at all. Recommendations without either come from **the conversation only** (`context_only`), and Scenario Replay uses **synthetic** sample models. Today's server reports `profile_enabled: false`. | `main.py:121-124`, `/api/health` |
| Are real, cached, fixture and mock data mixed? | Not in one model, but labels are incomplete: real imports live in profile slots (`PROFILE_DIR`, SQLite per slot); synthetic personas live in `app/replay/data/samples.json` and are flagged `synthetic` in the replay API only. The chat/live session does not say which kind of model it used. Test fixtures are in `tests/` only. | `profile/store.py`, `replay/samples.py`, `chat/schemas.py` (`SessionOut.profile_name` only) |
| Which YouTube endpoints are called? | Only `GET youtube/v3/search` with a server API key, for the optional "search grounding" (off by default: `YOUTUBE_SEARCH_ENABLED=false`, no key set). It searches public videos for a conversation-derived query; it reads **no user data**. | `chat/youtube_search.py` |
| Is API-accessible vs inaccessible data distinguished? | **Yes**, explicitly: watch history and search history are Takeout-only (the Data API returns nothing since 2016); liked videos have no "liked at" time; Watch Later is not readable. Shown to users via `SOURCE_NOTES`. | `usermodel/sources.py:SOURCE_NOTES`, `usermodel/schemas.py:SourceType` |
| How are interests inferred? | Evidence records → LLM labelling in chunks (only labels citing a valid item survive) → canonicalisation against a taxonomy → explainable confidence `conf-v1` (volume, channel diversity, concentration, specificity, recency, source reliability). Sensitive labels are dropped (counted only). | `usermodel/pipeline.py`, `usermodel/confidence.py`, `usermodel/taxonomy.py` |
| Do inferred interests reach the prompt? | **Yes, but only for one person.** `retrieval.retrieve` links interests of *one* model to the recent turns; linked interests go into `<user_interests>` with their connection. Titles never go into the prompt. | `chat/service.py:_context`, `topics/recommender.py:_interest_block` |

**Traceability today:** Source video → `Evidence` (id, title, channel, source type) → `Interest.evidence_ids` →
`InterestLink` (matched words/turns) → `Suggestion.related_interest_ids` + deterministic `explanation`. The chain exists in
the data but is **not exposed** end-to-end: the API returns interest ids, not the evidence behind them.

### B. Recommendation pipeline — what is really used

| Input | Used? | Where |
|---|---|---|
| A's YouTube interests | **Only if A is the `profile_speaker`** | `Session.profile_speaker`, one `UserModelSource` per session |
| B's YouTube interests | **No** (never at the same time as A's) | same |
| Live conversation | Yes: last turns (window + char budget) | `recommender.select_recent_turns` |
| Recent topic change | Yes: model `topic_history` in the prompt ("지난 주제 흐름"), deterministic shift marker excludes links from the previous topic | `topics/context.py`, `topics/retrieval.py:last_shift` |
| Previous recommendations | Yes: "이미 추천한 주제" in the prompt + `repeat` filter in ranking | `recommender.build_messages`, `topics/rank.py` |

Provenance on each `Suggestion` today: `id`, `type`, `source` (context/youtube), `connection_type`,
`related_interest_ids`, `context_turns`, deterministic `explanation`, `score/factors` (debug). **Missing:** whose interest
(A/B), the data source kind of that interest, the evidence records, the turn texts used, a timestamp, and a clear split
between model-generated text (the topic wording, the type) and data-verified facts (interest, link, evidence).

### C. Other findings

* **Multi-device:** none. A chat session is in-memory and polled by the one browser that made it; there is no push
  channel for session state and no way for a second device to join.
* **Research features** share the app shell: Cue Explorer, Evolution, cue simulator, Live Voice Lab, density/icon/
  encoding experiments (`app/explore`, `app/cue`, `frontend/src/explore`, `components/explore`). Backend: `app.cue` is
  imported by `app.voice` (`voice/service.py`, `voice/routes.py`, `voice/protocol.py`) — **Live Voice depends on the cue
  module**, so it cannot simply be deleted. `app.explore` is imported only by `main.py`. Both are already behind
  `CUE_ENABLED` / `EXPLORE_ENABLED`.
* **Real data on this server:** two real Takeout exports in `scripts/youtube_sample/` (git-ignored, two different people);
  no profile slot has been built from them yet (`backend/data` holds only transcripts/diarization fixtures). So
  "real personal data in recommendations" has **not** been demonstrated yet.

---

## Phase 2 — Scope decision (keep / split / remove)

Nothing is deleted: the research prototype shares voice, STT and session code. The term-project app gets its **own
shell**; research views move behind a "연구 도구" entry and stay working.

| Feature | Decision |
|---|---|
| Chat pipeline, User Model, profiles, retrieval/ranking, Live Voice STT, Scenario Replay | **Keep** (core) |
| Cue Explorer, Evolution, cue simulator, Live Voice Lab, density/icon/encoding/AR-placement experiments | **Split**: reachable only from the research menu (`#research`), lazy-loaded, untouched code; `EXPLORE_ENABLED=false` hides the backend routes for term demos |
| Condition compare panel (evaluation UI) | **Replace** in the term app by an Evidence/Diagnostics panel built from real traces; keep in research chat view |

## Target architecture

```
                 ┌────────── shared session (in memory, id + 6-digit join code) ──────────┐
 Phone (A)  ──►  turns (ASR or typed) ──► ConversationService ──► Recommender (local LLM)  │
 #phone          participants: A → profile slot | demo persona | none                      │
                               B → profile slot | demo persona | none                      │
                 retrieval per participant → links tagged A/B → prompt (both) → ranking    │
                 provenance per suggestion (data-verified vs model-generated)              │
 Operator  ◄──  SSE /api/sessions/{id}/events (version bump on every change)  ◄────────────┘
 #operator      Interest Universe · Live Topic Radar · Dual-Person Reveal · Evidence panel
```

Data source kinds (shown everywhere a profile is shown):

| Kind | Meaning | Available now |
|---|---|---|
| LIVE | fetched with the user's OAuth consent in this session | **not available**: no OAuth client (needs a Google Cloud project, consent screen and test users); not faked |
| IMPORTED | built from a file the user provided (Takeout extract, saved API JSON, own list) | yes (profile slots; needs `TOPICFLOW_ACCESS_TOKEN`) |
| CACHED | earlier LIVE data stored locally | **not available** (no LIVE) |
| DEMO | synthetic persona, invented titles | yes (`replay/data/samples.json`), always labelled DEMO |

No silent fallback: a participant with no model is shown as "관심사 데이터 없음"; recommendations then run on the
conversation alone.

## Implementation order (each step regression-checked)

1. Audit + plan (this file).
2. Participant bindings A/B on a session (profile slot / demo persona / none), per-participant retrieval, links and
   interest ids namespaced by participant, prompt with both people, deterministic A↔B connections (same interest,
   bridge table).
3. Provenance object on each suggestion; evidence endpoint per suggestion (titles only for the operator view).
4. Session event stream (SSE) + join code; phone/operator join the same session.
5. Term app shell: phone view, operator view (3 visualizations + evidence), research menu.
6. Demo personas (Running/Travel/Fitness, Photography/Travel/Food) and the school → travel → running scenario.
7. Verification tests (§8 of the brief) + real-model run + real-device check by the user.

## Risks

* **Privacy:** A's evidence titles are personal. The participant view shows only *own* evidence; partner interests are
  named only when the partner marked them `shareable` or they are DEMO. The operator view shows everything and is
  meant for a consented demo on a local screen.
* **Prompt growth / latency:** two people's interests enlarge the prompt (≈ +300 tokens); 7B on a busy GPU already takes
  ~9 s per round. Links stay capped (`MAX_LINKS` per person).
* **Model attribution errors:** the 7B model sometimes attaches the wrong interest id (seen in replay G). Provenance
  marks the *link* as verified only when the cited interest was actually retrieved for this round; otherwise the
  candidate is stripped of its link (existing `link_stripped`).
* **GPU memory:** diarization does not start on this server today (GPU full); speaker labels come from the phone owner's
  A/B choice.
* **OAuth:** a real LIVE path needs Google Cloud credentials and app verification; out of scope until the user provides
  a client id. Documented, not simulated.
* **Research regressions:** research code is not edited; its tests run unchanged.

---

## Status after implementation (2026-11-13)

| Brief §8 check | How it is verified | Result |
|---|---|---|
| Not shown as real YouTube data without auth | options report LIVE/CACHED unavailable; imported needs the access token (`test_options_…`) | auto-tested |
| DEMO not mistaken for real data | DEMO label on persona, participant, card explanation, evidence note (`test_demo_pair_…`) | auto-tested |
| A/B profiles not mixed | prefixed ids, owner per link, evidence only from the owner's store (`test_demo_pair_…`, `test_imported_profiles_…`) | auto-tested |
| Changing a profile changes recommendations | rebinding re-runs at once, prompt loses B's interests, B's cards removed (`test_changing_a_profile_…`) | auto-tested |
| Changing the conversation is reflected | new turn text in the next prompt (`test_conversation_change_…`) | auto-tested |
| Works without interest data | unbound participants → conversation-only cards (`test_unbound_…`) | auto-tested |
| Phone and laptop share state | join code + event stream (`test_join_code_…`); real server: second client saw the same final version | auto-tested + real stack |
| Mobile UI works | layout built for phones (safe areas, ≥48 px targets) | **not yet verified on a device** |
| Research code not damaged | research views/routes untouched; full backend + frontend suites pass | auto-tested |
