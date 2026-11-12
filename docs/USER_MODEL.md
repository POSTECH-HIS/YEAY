# YouTube User Model and context-aware topic recommendation

Branch `feat/youtube-user-model` (off `feat/encoding-density`, with `feat/youtube-personalization` merged in).
Code is the source of truth; decisions D27–D31 in `docs/DECISIONS.md`; measurements in `docs/EVALUATION.md` §13.

Research question: *how can interests inferred from YouTube activity be combined with the live conversation to
recommend personalized, relevant and socially appropriate topics?* The system does not combine them blindly: it
first decides whether a connection exists, and falls back to conversation-only topics when it does not.

## 1. Architecture and data flow

```text
YouTube data (Takeout extract | saved Data API responses | user list | fixtures)
  └─ POST /api/usermodel/import ─▶ usermodel/sources ─▶ Evidence ─▶ usermodel/pipeline (local LLM, label-v3/group-v3)
                                     ─▶ interests + confidence (conf-v1) ─▶ SQLite profiles/<slot>/user_model.db
                                                                              ▲ user edits (confirm/disable/…)
Chat turns / Live Voice finals (forwarded as asr turns)
  └─ ConversationService.add_turn ─▶ topics/trigger (run a round or hold)
        ├─ topics/retrieval: User Model × recent turns × previous context ─▶ interest links (≤ 4 offered)
        ├─ recommender (rec-v2, ONE local LLM call): structured analysis + ≤ 4 candidates citing turns / interest id
        ├─ topics/context: update conversation context (topics, transitions, entities, who said what)
        └─ topics/rank: hard filters → scores → diversity → 0..3 suggestions + deterministic explanations
  ─▶ SessionOut (suggestions, context; traces + feedback only in debug mode)
```

Module boundaries (separate from audio / STT / diarization / Cue Engine, which are unchanged):

| Module | Responsibility |
|---|---|
| `backend/app/usermodel/taxonomy.py` | five categories, engagement types, synonym table, sensitive-topic lexicon, thematic bridges |
| `usermodel/schemas.py` | Evidence, Interest, ConfidenceBreakdown, UserModel, API inputs |
| `usermodel/sources.py` | Takeout extract / Data API JSON / user list → Evidence; source availability |
| `usermodel/pipeline.py` | selection → extraction → normalization → categorization → aggregation |
| `usermodel/confidence.py` | explainable confidence (conf-v1) |
| `usermodel/store.py`, `service.py`, `routes.py` | SQLite per slot, build jobs, edits, `/api/usermodel` |
| `backend/app/topics/context.py` | conversation context model |
| `topics/retrieval.py` | candidate interest retrieval |
| `topics/rank.py` | filtering, ranking, diversity, explanations |
| `topics/trigger.py` | when a round runs |
| `topics/evaluate.py` | 12-scenario real-model evaluation (all three conditions) |
| `recommender.py`, `conversation_service.py` | prompt + generation; orchestration, conditions, traces, feedback |
| `frontend/src/components/UserModelView.tsx`, `TopicPanel.tsx`, `ConditionControl.tsx`, `ComparePanel.tsx`, `DebugPanel.tsx`, `usermodel/view.ts` | UI |

What existed before (audit, 2026-11-12): the chat recommender (deepening / bridging / transition, one LLM call per
turn, in-memory sessions), Live Voice forwarding finals into chat (D12), the Cue Engine and the research Explorers
(separate), and on the unmerged YouTube branch a v1 profile (LLM labels → groups, keyword matching for
personalization, two modes). The v1 profile and keyword personalization are replaced; slots, the Takeout extractor,
the access token and the optional YouTube search are kept.

## 2. Interest taxonomy

| Category | Meaning | Caveat enforced |
|---|---|---|
| `hobbies_activities` | activities a person may do or want to do (running, hiking, cooking, photography, gaming) | watching ≠ doing: engagement is never "participation" unless the user confirms it |
| `entertainment_media` | content, creators, works, genres consumed | — |
| `learning` | knowledge or skills explored (languages, programming, AI, history) | no expertise or occupation is inferred |
| `cultural` | content domains shown by repeated consumption (K-pop, anime, J-POP, K-drama) | a content taste, never nationality / ethnicity / religion / politics |
| `lifestyle` | everyday tastes (travel, fashion, interiors, reading, food, cafés) | no habits or identity asserted; diet / life stage / family status are never stored |

Rationale: these are the interests YouTube data shows most directly (Criterion A, inferability) and that are easy to
bring up with a stranger (Criterion B, appropriateness); they separate doing, consuming, learning, cultural taste and
everyday life; they avoid relationships, psychometric traits, sensitive identity and personal goals. Categories are
multi-label (an interest has 1–3). Health, politics, religion, sexuality, personal finance, relationships and life
stage are a **hard filter** at build time (labels dropped and only counted) and again at recommendation time.

## 3. Interest representation

`Interest`: `interest_id` (stable hash of the inferred name, survives renames and rebuilds), `canonical_name`,
`categories`, `related_topics`, `evidence_ids`, `evidence_count`, `evidence_sources` (counts per source type),
`confidence` + `confidence_breakdown`, `engagement_type`, `first_seen`, `last_seen`, `recency_days`,
`user_confirmed`, `status` (active / disabled), `visibility` (private / shareable), `origin` (inferred / manual),
`user_edited_fields`, `inferred_at`, `updated_at`.

`Evidence`: `evidence_id`, `source_type`, `source_id` (video/channel id only when the source provides one),
`title`, `channel_id`, `channel_title`, `timestamp`, `description`, `tags`, `topic_categories` (API topicDetails),
`weight` (rewatches / repeated searches collapse into one record), `extracted_topics`. A title says what the
content was about, never what the user experienced.

Engagement (deterministic): `unknown` (only channel subscriptions), `learning_exploration` (primary category learning
or ≥ 30 % of titles with learning cues), `activity_interest` (hobby/activity with ≥ 20 % gear/training/planning cues),
otherwise `content_consumption`. `confirmed_participation` is set only by the user ("직접 해요").

### 3.3 Confidence (conf-v1)

```
confidence = 0.30·volume + 0.25·diversity + 0.20·reliability + 0.15·recency + 0.10·specificity
             × (1 − 0.5·max(0, concentration − 0.6))         ; one channel dominating
             user-confirmed → max(·, 0.9)
volume      = log(1+distinct items)/log(21), ≤ 1               ; distinct records, not raw counts
diversity   = 0.7·min(1,(channels−1)/3) + 0.3·min(1,(source types−1)/2)
reliability = mean source reliability: like 1.0, user list 1.0, playlist 0.9, subscription 0.8, search 0.7, watch 0.5
recency     = 0.5^(age/180 days) of the newest evidence vs the newest record in the data (undated: 0.5)
specificity = 0.6 for broad names (음악, 영화, 게임, 여행, …), else 1.0
```

All weights are **design values chosen for explainability, not fitted or validated**; the number is a ranking signal,
not a probability. Interests below **0.35** are shown but never offered to the recommender. Every factor is stored.

### 3.4 Management

Create (import → background build), review by category, confirm ("맞아요"), mark participation ("직접 해요"),
disable for recommendations, share with a partner's session (visibility), rename / edit categories / related topics,
add manually (sensitive names rejected), remove (name remembered in `rejected`, rebuilds skip it), rebuild (user
decisions carried over by `interest_id`; manual interests kept), delete data, delete the profile slot. Every edit is
written to an `edit_log` table.

## 4. YouTube data: availability and processing

| Source | Available how | Limits |
|---|---|---|
| Subscriptions | Data API `subscriptions.list(mine=true)` (OAuth), Takeout `subscriptions.csv` | channel level; subscription date may be old |
| Liked videos | Data API `videos.list(myRating=like)` (OAuth; documented by Google, not verified here without credentials) | like time not exposed (publish date only) |
| Own playlists | Data API `playlists.list(mine=true)` + `playlistItems.list` | Watch Later (WL) not readable |
| Watch history | **Takeout only** | not readable through the Data API since Sept 2016 (HL returns empty) |
| Search history | **Takeout only** | — |
| User-provided list | `{"format": "topicflow-user-videos", "items": [...]}` | — |
| Fixtures | synthetic, in tests and `topics/evaluate.py` | — |

The server never calls Google for the user model. A live OAuth connector is **designed but not implemented** (needs a
Google Cloud OAuth client the user creates; tokens would stay in memory; loopback redirect). Today the user saves the
API responses (e.g. from the API Explorer with their own consent) and imports the JSON; fields the source lacks stay
empty.

Pipeline (`usermodel/pipeline.py`): (1) bounded selection — every explicit signal up to a cap, 150 recent unique
searches, 220 recent watches + 3 titles of each of the 30 most watched channels; (2) **extraction** (label-v3): chunks of
60 numbered items → short topic labels citing item numbers (an item may support two labels; numbers outside the chunk
ignored; labels citing none counted as unsupported); (3) **normalization**: synonym table (러닝/달리기/조깅 → 러닝;
related topics are not merged), then **group-v3** per label: a `same_as` synonym (only another input label, never a
broad label absorbing a specific one: J-POP stays separate from 음악), categories, related topics; (4) hard filter;
(5) **aggregation** over real evidence ids; (6) engagement + confidence. A model answer that no evidence supports is
never stored. Real runs: label-v2/group-v2 merged everything into "음악"; v3 keeps J-POP, 팝송, 영어 학습, 컴퓨터공학
apart (EVALUATION §13).

## 5. Conversation context

`ConversationContext` per session, updated once per round: `current_topic`, `recent_topics`, `topic_history`
(topic spans with turn ranges), `topic_transition` (start / continue / shift / return), `mentioned_entities`,
`expressed_interests` (name + speaker A/B/unknown), `recent_questions` (deterministic: "?" or Korean question
endings), `conversation_direction`, `opportunities`. The model writes topics/entities/interests/direction from the
recent turns; history, transitions and questions are deterministic. No emotion, personality or hidden intention is
inferred. **Speaker attribution:** interests mentioned in conversation are never written into any User Model; a
partner's mention only makes a link "shared" (`mentioned_by`), and unknown speakers stay `unknown`.

## 6–7. Recommendation

**Retrieval** (`topics/retrieval.py`): for each active interest, the strongest link to the last 6 turns (+ context
entities): exact (name or synonym) 1.00, shared_entity 0.85, semantic (a related topic) 0.75, thematic_bridge (domain
in the bridge table, e.g. 여행 ↔ 사진) 0.60. A category alone is never a link; false friends are excluded (머신러닝 is not
러닝). Score = strength × confidence; ≤ 4 eligible links are offered. No embedding model is installed locally; adding
one would be a new downloaded dependency (not done).

**Generation** (rec-v2, one call): numbered turns, meta (omitted turns, remembered interests, already suggested, topic
history), and only the offered interests (name, related topics, the connection: type, matched words, turns, bridge —
**no titles**). Output: `analysis` + `should_suggest` + ≤ 4 `candidates` {topic, type, interest_id, context_turns}.
No free-text reason (output tokens dominate latency here); explanations are built from stored data.

**Filtering** (hard, reason recorded): format; sensitive; disclosure (YouTube/viewing words, an evidence title or channel
name); experience assumption (first-person words or experience verbs) unless participation is confirmed; unsupported
interest link; repeat (near-equal to the last 9 suggestions or the current topic); duplicate within the round.

**Ranking:** `base = 0.40·relevance + 0.25·naturalness + 0.20·novelty + 0.15·potential`, `score = base +
0.15·support·reliability` (support = confidence × strength; reliability 1.0 if confidence ≥ 0.6 else 0.6; weak bridges
lose naturalness). Relevance: cited the last two turns 1.0, older turns 0.7, none 0.4 (YouTube-only: 0). Naturalness
by type (deepening 0.9, bridging 0.75, transition 0.65). Personal support is a bonus, so a context topic can win.
**Diversity:** greedy; a candidate sharing an interest or most words with a picked one loses 0.2; ≤ 2 personal; 0–3
results. **Repetition:** if a round produces nothing new and the model repeated what is shown, the shown suggestions
stay and are not counted again. Weights are unvalidated design values.

**Function A / B and conditions.** `context_only` (condition 1: no interest block), `youtube_only` (condition 2: only
the most confident interests, one per primary category first; **no conversation text sent**), `context_youtube`
(condition 3: only interests retrieval linked; none → same prompt as condition 1, `personalization` explains why:
`no_profile`, `insufficient_data`, `no_relevant_interest`). Same model, options, schema and ranking for all three;
`POST /compare` runs all three with identical inputs (empty suggestion history).

## 8. Triggering

A round runs on: forced (condition change, "새 추천"), first eligible point (2 turns), a question, a changed set of
interest links, ≥ 2 new content words, or 4 turns since the last round (fallback). Backchannels never count. Otherwise
the round is **held** (previous suggestions stay; `trigger = held:<reason>`). `RECOMMEND_TRIGGER=every_turn` restores one
round per turn for comparisons. YouTube-only uses the same timing (comparable exposure), never the turn text.

## 9. Multi-user

One profile slot per person; the session names whose model is used (`profile_speaker`, the active slot). Three kinds of
information are kept apart: the user's private interests (User Model, `visibility=private`), interests said aloud in the
conversation (context, with speaker), and interests a partner allowed to share (`visibility=shareable`). **Implemented:**
the data structures and the visibility flag. **Not yet implemented:** using a second (partner) model in the same
session for shared / complementary interests; it would read only `shareable` interests of the partner's slot.

## 10. Explainability

User view: topic, type, source (대화 / YouTube) and an explanation built from stored data ("내 YouTube 관심사 '러닝'
(근거 4개, 채널 3곳)와 지금 대화(일본 여행)의 연결: 여행지에서 달리기"). Debug view (`TOPICFLOW_DEBUG=true`): per
round — condition, trigger or hold reason, context, every interest link (type, strength × confidence, matched words and
turns, who said them, why excluded), what was offered, raw candidates, every ranking factor, rejection reasons, stage
timings, attempts, errors; plus feedback. Traces live in session memory (last 20), never on disk or in logs.

## 11. Privacy

Evidence and models stay in `PROFILE_DIR/profiles/<slot>/user_model.db` (dir 0700, file 0600), behind the access token;
all inference is local; prompts carry interest names and related topics, never titles; logs carry counts and ids only
(tested); recommendations never show titles/channels (filtered); the partner's private model is never used.

## 12. Implemented vs not

| Item | State |
|---|---|
| User Model (taxonomy, evidence, confidence, store, management API + UI) | implemented, auto-tested, real-model built on both Takeout samples |
| Sources: Takeout, saved Data API responses, user list, fixtures | implemented, auto-tested (API JSON with synthetic responses) |
| Live OAuth connector | not implemented (designed, needs user credentials) |
| Context model, retrieval, rec-v2, filters, ranking, diversity, repetition, triggers, three conditions, compare, feedback, traces | implemented, auto-tested, real-model evaluated (EVALUATION §13) |
| Partner model (shared / complementary interests) | not implemented (structure only) |
| Semantic retrieval with embeddings | not implemented (no local embedding model) |
| Browser check of the new screens | not verified |
| User study | not run |
