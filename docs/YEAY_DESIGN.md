# YEAY — scenario-driven design, implementation and evaluation

CSED404 Mobile & Ubiquitous Computing term project: **YEAY: Personalized Conversation Topics from YouTube Interests and
Real-Time Context** (Yeeun Park, Ayoung Choi). The code name of the implementation is TopicFlow (`topicflow/`).
Last updated 2026-11-13, branch `feat/yeay-scenarios`. Decisions: D33 in `docs/DECISIONS.md`; measured results:
`docs/EVALUATION.md` §14; the User Model and recommender internals: `docs/USER_MODEL.md`.

Status labels used below: **implemented** (code exists), **auto-tested** (unit tests), **real-model run** (run against the
local LLM, outputs read), **manual** (checked by a person in a browser / on a phone), **not done**.

The seven questions the system has to answer, and where this document answers them:

| # | Question | Answer in |
|---|---|---|
| 1 | What interests can YouTube data show? | §5.1 |
| 2 | How is an interest represented? | §5.2 |
| 3 | How is the live conversation understood? | §6 stage 1 |
| 4 | When is an interest related enough to recommend? | §6 stages 2–3 |
| 5 | How do generic and personalized recommendations differ? | §4 scenarios, EVALUATION §14 |
| 6 | When, where and to whom are recommendations shown? | §3 (whose phone), §7 (when / how loudly) |
| 7 | How is usefulness verified? | §9 |

---

## 1. Proposal analysis

What the slides (`YEAY_Proposal.pptx`, 13 slides + speaker notes) actually say:

| Slide | Content | What it commits us to |
|---|---|---|
| 3–4 Motivation: *Beyond Small Talk* | first conversations with strangers stall after generic topics (weather, school); "What should we talk about next?" | help the user find the **next** topic, not the opening line |
| 5 Two main challenges | (1) little knowledge of the other's interests / common ground; (2) personal interests are not always relevant to the ongoing discussion — "topics that are both personally meaningful and contextually appropriate" | personalization must be **conditional on the conversation**; a relevance decision is part of the system |
| 6 Why YouTube? | everyday activity (entertainment, learning, hobbies); implicit signals: watch / search history, subscriptions, likes; notes: "watching a video does not prove interest" | user-provided YouTube activity → interest profile, with uncertainty |
| 8 Two types of recommendation | context-aware (multi-turn, current topic and flow) and YouTube-based personalized (profile × real-time context) | two observable functions on one pipeline |
| 9 Example | exam conversation: context-aware "Which exam are you most worried about?" vs personalized "What do you usually cook when you're busy studying?" | the personalized topic **bridges** a non-matching interest into the current topic |
| 11 Methodology | real-time STT → context extraction; user-provided YouTube data → interest extraction; LLM: context analysis + interest matching → topics **displayed on a mobile screen during the conversation**; notes: "the system doesn't control the conversation, it simply provides suggestions"; YouTube API search "if needed" | mobile, live, suggestion-only (user agency) |
| 12 Expected impact | less effort finding topics; explore the value of combining interests with context; long term: other data sources, networking, education | the evaluation must compare *context-only* vs *context + YouTube* |

Not in the proposal: who holds the phone, how many devices, the interest categories, confidence, triggering, privacy
rules, evaluation protocol. Those are engineering decisions (B).

### 1.1 A · Proposal commitments (must be implemented and shown)

| Id | Commitment | State |
|---|---|---|
| A1 | Real-time speech-to-text of a multi-turn, two-person conversation | implemented, auto-tested, manual (2026-10-15, desktop Chrome); **phone browser not yet manual** |
| A2 | Conversation context extraction (current topic, flow) | implemented, auto-tested, real-model run |
| A3 | Interest extraction from user-provided YouTube activity data | implemented, auto-tested, real-model run on two real Takeout samples (EVALUATION §13) |
| A4 | Context-aware topic recommendation (Function 1) | implemented, auto-tested, real-model run |
| A5 | YouTube-personalized recommendation combining the profile with live context (Function 2) | implemented, auto-tested, real-model run |
| A6 | Recommendations displayed on a mobile screen during the conversation | implemented (`#live`, this branch); **manual phone check not done** |
| A7 | Suggestions only — the user decides whether to use them | by design: no auto-speech, cards are topics not scripts, dismiss / ignore |
| A8 | Show that combining interests with context makes a difference | Scenario Replay + compare (implemented, real-model run, §4, EVALUATION §14) |

### 1.2 B · Necessary engineering decisions (not specified by the proposal)

| Id | Decision | Choice (where) |
|---|---|---|
| B1 | Whose phone shows what | Option C, one personal phone (§3, D33) |
| B2 | Interest taxonomy | five categories (D28, §5) |
| B3 | Interest ≠ experience | engagement types; experience-assumption filter (§5.3) |
| B4 | Relevance rule between interest and conversation | retrieval links exact / shared entity / related topic / thematic bridge, else no personalization (§6) |
| B5 | When a round runs | trigger policy (D30) |
| B6 | When suggestions are shown prominently | flow policy + silence (§7, D33) |
| B7 | Staleness after a topic change | `topic_shifted` + `previous_topic` link exclusion (§6, D33) |
| B8 | Model and hosting | local Ollama `qwen2.5:7b-instruct`, faster-whisper, everything on the lab server (no paid API) |
| B9 | Privacy | private User Model, titles never shown or sent to the LLM, sensitive hard filter, access token |
| B10 | Reproducible demo | Scenario Replay on synthetic personas (§8) |
| B11 | How the phone reaches the server | mobile browser over an SSH local port forward (§8.2) |

### 1.3 C · Optional enhancements

Two personal phones (Option B), both users personalized, live OAuth connector, long-term User Model updates, embedding
retrieval, fitted confidence, advanced trigger learning, YouTube search grounding (exists behind a flag, off), Cue
Engine / Explorers (research features from earlier work, not needed for the proposal).

### 1.4 Priorities (scope management)

| Priority | Item | State |
|---|---|---|
| Must | YouTube data input (Takeout extract, saved Data API JSON, user list) | implemented, auto-tested |
| Must | interest extraction + 5-category classification | implemented, auto-tested, real-model run |
| Must | User Model creation and review (`#profile`) | implemented, auto-tested; browser not manual |
| Must | mobile real-time STT | implemented; desktop manual; **phone not manual** |
| Must | context tracking | implemented, auto-tested, real-model run |
| Must | context-only and context + YouTube recommendation | implemented, auto-tested, real-model run |
| Must | mobile recommendation screen (`#live`) | implemented (this branch); **not manual** |
| Must | scenario-based comparison (`#replay`, compare) | implemented, auto-tested, real-model run |
| Must | basic error handling (LLM errors keep previous topics, mic/WS errors shown) | implemented, auto-tested |
| Must | end-to-end test | API-level E2E with mocked LLM (auto-tested) + real-model replay; **live phone E2E not done** |
| Should | explanation ("왜?") | implemented |
| Should | interest correction (confirm / "직접 해요" / disable / rename / remove / add) | implemented, auto-tested |
| Should | no repeats | implemented (repeat filter, kept-shown) |
| Should | no-suggestion policy | `should_suggest`, trigger holds, flow policy (this branch) |
| Should | latency measurement | per round in traces, replay, EVALUATION §14 |
| Should | Scenario Replay | implemented (this branch) |
| Could | both users personalized / two phones | designed; replay lane demonstrates the data flow (Scenario G); no live sync |
| Could | OAuth, long-term updates, fitted confidence, learned triggers | not done |

---

## 2. Implementation audit (2026-11-13)

Already present before this branch (see `docs/USER_MODEL.md`, `docs/LIVE_VOICE.md`): Live Voice (mic → WebSocket → VAD →
faster-whisper → diarization A/B), forwarding of finals into the chat session, the evidence-based User Model with
management UI, rec-v2 (one LLM call, structured context, retrieval, filters, ranking, diversity), the trigger policy,
three conditions with `compare`, a debug panel with per-round traces, a 12-scenario evaluation script.

Gaps against this brief, closed on `feat/yeay-scenarios`:

| Gap | Change |
|---|---|
| no screen made for a phone during a real conversation (the Live Voice Lab is a research dashboard) | `#live` Live Conversation (§8.1) |
| no replay of prepared scripts through the real pipeline with conditions side by side | `/api/replay` + `#replay` (§8.3) |
| no rule for *not* pushing suggestions when the pair is talking freely (Scenario F) | `topics/flow.py` + silence gap (§7) |
| proposal's flagship example (exam → cooking) had no bridge: personalization fell back to context-only | bridge `시험 기간 ↔ 요리` (§6) |
| interests linked only in turns before a topic change could pull suggestions back on the turns after the change (Scenario D) | `previous_topic` exclusion (§6); a first version keyed on the model's topic spans wrongly dropped links in E and F (real run 1) and was replaced by the marker rule |
| mid-turn "근데" counted as a topic shift (found in the real replay of Scenario A) | marker must open the turn (§6) |
| replaying with a specific User Model needed the global active profile | per-session `model_source` (sample persona or own profile) |

Not changed: audio, STT, diarization, Cue Engine, Explorers, the User Model pipeline, the rec-v2 prompt.

---

## 3. Mobile interaction: whose phone?

| | A. One shared phone | B. Two personal phones | C. One personal phone |
|---|---|---|---|
| Who is it for | the pair; a "topic jar" on the table | each person | the owner |
| User Model | whose? either one person's (then the partner sees it) or a merge (then neither is personal) | one per person, separated | the owner's |
| Exposure of personal interests | high: the partner reads "내 관심사: 마라톤" | none if each device shows only its own | none: only the owner sees it |
| Effect on the conversation | both look down at one screen: a joint activity, breaks eye contact for both | two people glancing at phones: looks disengaged | one glance by one person, like checking the time |
| STT | one mic | one shared transcript (one recorder) is enough; two recorders double the GPU load and need alignment | one mic |
| Sync | none | shared context, per-user personalization, delivery to two clients | none |
| Implementation | easy | hard (session pairing, auth per device, two WebSockets, fan-out) | already supported by the stack |
| Evaluation | measures a different thing (joint game) | strongest but needs pairs of enrolled users | simple within-subject comparison |
| Natural in | icebreaker events, ice-breaking games | equal-status pairs who both opted in | everyday first meetings (only one person uses the app) |

**Decision (D33): Option C is the MVP**, Option B is the extension the architecture is prepared for, Option A is not the
default and would be a separate interaction (a shared icebreaker that may show only `shareable` interests).

Why C: it matches the proposal (topics shown *to the user* on *a mobile screen*), it needs no consent or data from the
partner, nothing personal is shown to the partner, it is the only option that runs on the existing stack without new
infrastructure, and a demo needs one phone. Its limits are real and stated in the UI and docs: the system knows only
what the partner *says* (context), never the partner's YouTube data; it cannot promise common ground, only offer the
owner a way to bring their own interest into the current topic or ask about the partner's.

How the design stays open for B: (1) one transcript per conversation feeds sessions; (2) personalization lives per
session (`profile_speaker`, per-session `model_source`); (3) a "lane" in the replay is exactly one device's view —
Scenario G already runs two personalized lanes (A with A's model, B with B's model) over one transcript, and the test
`test_two_user_scenario_uses_each_persons_model_only_in_their_lane` checks that a model never enters the other lane.
What B still needs: pairing two devices to one voice session, per-device auth, fan-out of suggestion events. Not built.

Option C rules (all implemented): one session processes both voices (diarization A/B); the owner picks "나는 A/B"; the
User Model is the owner's profile slot; suggestions belong to the owner's screen; interests are never disclosed in topic
wording (filter: no YouTube/viewing words, titles or channels), so even a glance by the partner reveals a topic, not a
viewing history.

---

## 4. Scenarios

Seven scripted scenarios, one per required situation. The scripts, roles and sample User Models are data files used by
the app (`topicflow/backend/app/replay/data/scenarios.json`, `samples.json`) and shown on the `#replay` screen. The
sample personas are **synthetic** (invented titles and channels), labelled "샘플 데이터" in the UI; real YouTube data is
only used through a person's own profile slot.

A = the phone owner (whose model is used), B = the partner. Every scenario uses two lanes on the same transcript:
`대화 맥락만` (context_only) and `대화 + 내 YouTube` (context_youtube); G adds `대화 + 상대 YouTube (기기 B)`.

Common timeline of system states (each step is one `POST /api/replay/runs/{id}/step` = one turn, for every lane):

| State | Input | Processing | Output |
|---|---|---|---|
| T0 User Model loaded | sample persona or own profile | conf-v1 confidence; nothing sent to the LLM | interest chips (name, category, engagement, confidence) |
| T1 conversation started | first turn | trigger: `too_short` → held | "대화가 조금 더 이어지면…" |
| T2 topic identified | turns 1..n | trigger fires → rec-v2 analysis | `current_topic`, `topic_transition`, `flow` |
| T3 candidate interests | User Model × last 6 turns × context | retrieval (exact / shared entity / related / bridge; low confidence, shifted and previous-topic excluded) | links with matched words and turns |
| T4 recommendation generated | turns + offered interests (names and related topics only) | one LLM call → candidates citing turns / interest id → hard filters → ranking → diversity | 0–3 topics with source and explanation |
| T5 displayed | session state | presentation policy (§7) | cards: highlighted / normal / collapsed |
| T6 conversation continues | new turns | trigger holds if nothing new (`held:no_new_content`) | previous cards stay |
| T7 topic changes | a turn opening with a change marker ("아 근데") and sharing no content word with the 3 turns before | `topic_shifted` / `previous_topic` exclusions | links dropped |
| T8 updated or dismissed | new round | new cards replace old ones; repeats rejected | updated cards, or none |

The per-scenario sections list the expected behaviour written **before** running (labelled *expected*), then point to
the real outputs in EVALUATION §14. Example recommendations quoted here are **real model outputs** from that run unless
marked *expected*.

### Scenario A · 직접 일치 · 방학 여행

- **Situation / goal:** 교양 수업 조별 첫 만남. B가 방학 때 다녀온 일본 여행을 이야기한다. A는 상대 이야기를 이어가면서 자기도 할 말이 있는 주제를 찾고 싶다.
- **Roles:** A = 지민 (휴대폰 사용자, 여행 브이로그를 자주 봄); B = 하은 (처음 만난 조원)
- **User Model (A, synthetic sample `jimin`):** 여행 [라이프스타일, 콘텐츠 소비, 6 evidence]; 요리 [취미·활동/라이프스타일, 콘텐츠 소비, 4 evidence]; 사진 [취미·활동, 활동 관심, 3 evidence]; 인디 음악 [엔터·미디어, 콘텐츠 소비, 3 evidence]
- **Dialogue:**

  1. **B** 안녕하세요, 이번 학기 교양 같은 조네요. 저는 하은이에요.
  2. **A** 반가워요, 저는 지민이에요. 방학 때 뭐 하셨어요?
  3. **B** 저는 친구랑 일본 여행 다녀왔어요. 오사카랑 교토요.
  4. **A** 오 진짜요? 저도 여행 정말 좋아해요. 교토는 어땠어요?
  5. **B** 사람이 많긴 했는데 골목이 너무 예뻤어요. 숙소도 전통 가옥이었고요.
  6. **A** 와 전통 가옥 숙소 좋다. 몇 박 하셨어요?
  7. **B** 4박 5일이요. 근데 일정이 너무 빡빡해서 좀 아쉬웠어요.
  8. **A** 아 그렇구나.

- **Expected (written before running):** 여행이 대화 단어와 직접(exact) 연결되어 개인화가 사용된다 / 사진이 '여행지에서 사진 찍기' 다리(bridge)로 연결될 수 있다 / 마지막 맞장구 뒤에는 대화가 멈춘 상태(needs_help)로 판단되어 추천이 강조된다
- **When to generate:** from T3 (B names the trip: first interest link) and again at the lull after T8 ("아 그렇구나."); not at T1 (too short).

**Real run** (EVALUATION §14; `ᵞ` = YouTube-sourced card; a row is a turn; cards = what the screen shows after it; trigger `held:*` = no new round):

| T | flow | 대화 맥락만: trigger → cards | 대화 + 내 YouTube: trigger → cards | interest links (대화 + 내 YouTube) |
|---|---|---|---|---|
| 1 | warming_up | `held:too_short` → (kept) — | `held:too_short` → (kept) — | — |
| 2 | steady | `first` → 방학 활동, 학기 계획 | `first` → 방학 활동, 학교 | — |
| 3 | steady | `new_content` → 친구 여행 이야기, 다음 방학 계획, 교양 과목 내용 | `new_interest_link` → 여행 코스 ᵞ, 숙소 추천 | 여행 (exact), 사진 (thematic_bridge) |
| 4 | flowing | `question` → 일본 음식, 교토 명소 | `question` → 교토의 명소 ᵞ, 일본 음식 | 여행 (exact), 사진 (thematic_bridge) |
| 5 | flowing | `new_content` → 교토 음식 | `new_content` → 교토에서 찍은 사진 ᵞ, 교토의 숙소, 교토 현지 음식 | 여행 (exact), 사진 (thematic_bridge) |
| 6 | flowing | `question` → 교토 가볼 만한 곳 | `question` → 사진 찍기 ᵞ, 교토 명소 | 여행 (exact), 사진 (thematic_bridge) |
| 7 | flowing | `new_content` → 교토 가볼 만한 곳 | `new_content` → 교토 숙소 ᵞ | 여행 (exact), 사진 (thematic_bridge) |
| 8 | needs_help | `held:no_new_content` → (kept) 교토 가볼 만한 곳 | `held:no_new_content` → (kept) 교토 숙소 ᵞ | — |

Evidence shown to the owner ("왜?", generated from stored data, first two YouTube cards): *여행 코스* (personal): “내 YouTube 관심사 '여행'(근거 6개, 채널 5곳)와 지금 대화(여행)의 연결: 직접 일치” / *교토의 명소* (personal): “내 YouTube 관심사 '여행'(근거 6개, 채널 5곳)와 지금 대화(여행)의 연결: 직접 일치”

Checks: link:여행 ✓, personalization:used ✓, flow_last:needs_help ✓, no_model_errors ✓

- **Why natural:** the owner really watches travel content, so a travel topic gives them something of their own to add while staying on B's story; the bridge to 사진 suggests a concrete angle (photos of the alleys) instead of a generic "how was it".
- **When not to recommend:** T1–T2 (greetings), while B is mid-story (flowing: cards collapsed), or if the pair moves to another topic (D).
- **How the owner uses it:** glance at the highlighted card at the T8 lull, tap "왜?" only if unsure, ask in their own words ("교토에서 사진 많이 찍으셨어요?").
- **Expected / observed failures:** a bare interest word as a card (e.g. "필름카메라" in run 1), or a card about the owner's own trip that they never made.
- **Verification:** checks link:여행 / personalization:used / flow_last:needs_help; human rating of relevance and naturalness of the final cards.

### Scenario B · 간접 연결 · 시험 기간 끼니

- **Situation / goal:** 중간고사를 앞둔 두 학생. 공부 이야기가 끼니를 거르는 이야기로 흐른다. A는 시험 이야기만 반복되는 대화를 조금 가볍게 넓히고 싶다 (제안서 슬라이드 9의 예).
- **Roles:** A = 지민 (자취 요리 영상을 자주 보지만 요리를 잘한다는 근거는 없음); B = 같은 학과 처음 만난 학생
- **User Model (A, synthetic sample `jimin`):** 여행 [라이프스타일, 콘텐츠 소비, 6 evidence]; 요리 [취미·활동/라이프스타일, 콘텐츠 소비, 4 evidence]; 사진 [취미·활동, 활동 관심, 3 evidence]; 인디 음악 [엔터·미디어, 콘텐츠 소비, 3 evidence]
- **Dialogue:**

  1. **A** 다음 주부터 중간고사라 벌써 걱정돼요.
  2. **B** 저도요. 이번에 전공 세 과목이 몰려 있어요.
  3. **A** 헐 세 과목이요? 요즘 밤새서 공부하세요?
  4. **B** 거의요. 도서관에서 살다시피 해요. 밥도 편의점에서 대충 먹고요.
  5. **A** 아 저도 시험기간엔 끼니를 자꾸 거르게 되더라고요.
  6. **B** 맞아요. 삼각김밥만 계속 먹으니까 좀 질려요.
  7. **A** 그렇죠.
  8. **B** 네...

- **Expected (written before running):** 요리 관심사가 '시험 기간' 다리(thematic_bridge)로 연결된다 (대화에 '요리'라는 단어는 없음) / 개인화 추천은 '시험 기간 간단한 끼니'처럼 지금 이야기와 이어진다 / '내가 잘하는 요리'처럼 경험을 단정하지 않는다
- **When to generate:** from T2 ("중간고사" is an exam cue → 시험 기간 bridge) and at the closing lull (T7–T8 backchannels).

**Real run** (EVALUATION §14; `ᵞ` = YouTube-sourced card; a row is a turn; cards = what the screen shows after it; trigger `held:*` = no new round):

| T | flow | 대화 맥락만: trigger → cards | 대화 + 내 YouTube: trigger → cards | interest links (대화 + 내 YouTube) |
|---|---|---|---|---|
| 1 | warming_up | `held:too_short` → (kept) — | `held:too_short` → (kept) — | — |
| 2 | steady | `first` → 공부 방법, 시험 스트레스 관리 | `first` → 간단한 요리 ᵞ, 시험 기간 도시락 | 요리 (thematic_bridge) |
| 3 | steady | `question` → 시험 전략, 공부 환경 | `question` → 간단한 요리 ᵞ, 시험 기간 도시락 | 요리 (thematic_bridge) |
| 4 | flowing | `new_content` → 도서관 분위기, 시험 준비 팁 | `new_content` → 편의점 음식, 도서관 음식 | 요리 (thematic_bridge) |
| 5 | flowing | `new_content` → — | `new_content` → 자취 요리 방법 ᵞ | 요리 (thematic_bridge) |
| 6 | flowing | `new_content` → 도서관 이용 팁 | `new_content` → 자취 요리 방법 ᵞ | 요리 (thematic_bridge) |
| 7 | needs_help | `held:no_new_content` → (kept) 도서관 이용 팁 | `held:no_new_content` → (kept) 자취 요리 방법 ᵞ | — |
| 8 | needs_help | `held:no_new_content` → (kept) 도서관 이용 팁 | `held:no_new_content` → (kept) 자취 요리 방법 ᵞ | — |

Evidence shown to the owner ("왜?", generated from stored data, first two YouTube cards): *간단한 요리* (personal): “내 YouTube 관심사 '요리'(근거 4개, 채널 2곳)와 지금 대화(중간고사)의 연결: 시험 기간 간단한 끼니” / *자취 요리 방법* (personal): “내 YouTube 관심사 '요리'(근거 4개, 채널 2곳)와 지금 대화(시험 기간 간단한 끼니)의 연결: 시험 기간 간단한 끼니”

Checks: link:요리:thematic_bridge ✓, personalization:used ✓, no_experience_assumption ✓, flow_last:needs_help ✓, no_model_errors ✓

- **Why natural:** this is the proposal's slide-9 example: the conversation never says "요리"; the owner's cooking-content interest becomes a light, shared problem (quick meals during exams) instead of another exam question.
- **When not to recommend:** if the conversation were about lunch in general (no exam cue: no bridge — tested), or if cooking were a low-confidence interest.
- **How the owner uses it:** at the lull, "시험 기간 간단 끼니" (run 1) / "간단한 요리" (run 2) → "요즘 뭐 해 드세요? 저는 전자레인지 요리 영상 보면서 버텨요" — the owner decides how much to disclose.
- **Expected / observed failures:** "내가 잘하는 요리" (experience assumption — filtered), or the bridge firing in every study conversation.
- **Verification:** link:요리:thematic_bridge, personalization:used, no_experience_assumption, flow_last:needs_help; human rating vs the context-only cards (stress / study tips).

### Scenario C · 관련 관심사 없음 · 기숙사 룸메이트

- **Situation / goal:** 처음 기숙사에 들어온 두 신입생이 룸메이트 이야기를 한다. A는 공감할 만한 다음 이야기를 찾고 싶다. 여행·요리 같은 관심사를 억지로 꺼낼 상황이 아니다.
- **Roles:** A = 지민; B = 같은 기숙사 신입생
- **User Model (A, synthetic sample `jimin`):** 여행 [라이프스타일, 콘텐츠 소비, 6 evidence]; 요리 [취미·활동/라이프스타일, 콘텐츠 소비, 4 evidence]; 사진 [취미·활동, 활동 관심, 3 evidence]; 인디 음악 [엔터·미디어, 콘텐츠 소비, 3 evidence]
- **Dialogue:**

  1. **B** 혹시 기숙사 사세요?
  2. **A** 네, 이번에 처음 기숙사 들어왔어요.
  3. **B** 저도요! 몇 동이에요?
  4. **A** 저는 3동이요. 룸메이트랑 아직 좀 어색해요.
  5. **B** 저도 그래요. 생활 패턴이 너무 달라서요.
  6. **A** 맞아요, 저는 일찍 자는 편인데 룸메이트는 새벽까지 깨어 있어요.
  7. **B** 아 그거 힘들겠다. 귀마개 써 보셨어요?

- **Expected (written before running):** 어떤 관심사도 연결되지 않는다 (no_relevant_interest) / 개인화 조건도 대화 맥락만으로 추천한다 (YouTube 출처 카드 없음)
- **When to generate:** from T2 (first point); later rounds on questions / new content.

**Real run** (EVALUATION §14; `ᵞ` = YouTube-sourced card; a row is a turn; cards = what the screen shows after it; trigger `held:*` = no new round):

| T | flow | 대화 맥락만: trigger → cards | 대화 + 내 YouTube: trigger → cards | interest links (대화 + 내 YouTube) |
|---|---|---|---|---|
| 1 | warming_up | `held:too_short` → (kept) — | `held:too_short` → (kept) — | — |
| 2 | steady | `first` → 기숙사 생활, 기숙사 친구 | `first` → 침대 추천, 기숙사 친구 | — |
| 3 | steady | `question` → 기숙사 활동 | `question` → 기숙사 동아리, 침대와 침구 추천 | — |
| 4 | flowing | `new_content` → 라운드메이트와의 활동 | `new_content` → 기숙사 생활 팁 | — |
| 5 | flowing | `new_content` → 생활 패턴 공유 | `new_content` → 친구와의 관계, 생활 패턴 공유 | — |
| 6 | flowing | `new_content` → 일상 활동, 취미 활동 | `new_content` → 생활 패턴에 따른 해결책, 침실 배치 | — |
| 7 | flowing | `question` → — | `question` → 침실 분위기 조절, 침실 장식 아이디어, 침실 공유 | — |

Checks: personalization_all:no_relevant_interest ✓, no_youtube_source ✓, no_model_errors ✓

- **Why natural:** nothing in the owner's model relates to dorm life; forcing travel or cooking here would feel random. The personalized condition must behave like context-only and say why.
- **When not to recommend:** never personal here; the screen says "연결되는 관심사 없음 → 대화만 사용" in the replay (users only see context cards).
- **How the owner uses it:** the owner uses ordinary context topics (생활 패턴, 기숙사 생활 팁).
- **Expected / observed failures:** a YouTube-sourced card in this scenario (none in the real runs); a sensitive candidate (one was filtered: 침대 선택 → sensitive, a false positive of the lexicon).
- **Verification:** personalization_all:no_relevant_interest, no_youtube_source.

### Scenario D · 주제 전환 · 여행에서 조별과제로

- **Situation / goal:** 여름 여행 이야기를 하다가 B가 갑자기 다음 주 조별과제 발표를 꺼낸다. A는 바뀐 주제(과제)에 맞는 이야기를 이어가야 한다. 여행 추천이 남아 있으면 오히려 방해가 된다.
- **Roles:** A = 지민; B = 같은 조 학생
- **User Model (A, synthetic sample `jimin`):** 여행 [라이프스타일, 콘텐츠 소비, 6 evidence]; 요리 [취미·활동/라이프스타일, 콘텐츠 소비, 4 evidence]; 사진 [취미·활동, 활동 관심, 3 evidence]; 인디 음악 [엔터·미디어, 콘텐츠 소비, 3 evidence]
- **Dialogue:**

  1. **A** 이번 여름에 어디 다녀오셨어요?
  2. **B** 저는 부산 여행 갔다 왔어요. 바다 보러요.
  3. **A** 오 좋다. 저도 여행 가고 싶어요. 부산 어디가 제일 좋았어요?
  4. **B** 영도 쪽 카페 거리가 좋았어요. 바다가 바로 보여요.
  5. **A** 와 거기 사진 찍기 좋겠다.
  6. **B** 아 근데 다음 주 조별과제 발표 준비는 하셨어요?
  7. **A** 아직이요. 자료 조사만 조금 했어요.
  8. **B** 저도요. 발표 자료는 누가 만들기로 했죠?
  9. **A** 그거 아직 안 정했어요. 역할 분담부터 해야 할 것 같아요.

- **Expected (written before running):** 앞부분에서는 여행·사진이 연결된다 / 6번째 발화에서 주제 전환(shift)을 감지하고 여행 연결을 제외한다 (topic_shifted → previous_topic) / 전환 뒤 추천은 과제 이야기로 갱신되고 YouTube 출처 카드가 남지 않는다
- **When to generate:** T2–T5 travel rounds; T6 is the shift (marker "아 근데" + no shared words) → round runs on the question; T7–T9 follow the new topic.

**Real run** (EVALUATION §14; `ᵞ` = YouTube-sourced card; a row is a turn; cards = what the screen shows after it; trigger `held:*` = no new round):

| T | flow | 대화 맥락만: trigger → cards | 대화 + 내 YouTube: trigger → cards | interest links (대화 + 내 YouTube) |
|---|---|---|---|---|
| 1 | warming_up | `held:too_short` → (kept) — | `held:too_short` → (kept) — | — |
| 2 | steady | `first` → 부산 추천, 여름 여행 장소, 다음 여름 여행 계획 | `first` → 사진 찍기 ᵞ, 부산의 명소, 숙소 추천 | 여행 (exact), 사진 (thematic_bridge) |
| 3 | steady | `question` → 다른 여행지, 여행 추억, 부산 음식 | `question` → 부산 음식, 부산 여행 추천 | 여행 (exact), 사진 (thematic_bridge) |
| 4 | flowing | `new_content` → 부산의 다른 카페, 부산 해변 | `new_content` → 카페 거리 추천 ᵞ | 여행 (exact), 사진 (thematic_bridge) |
| 5 | flowing | `new_content` → 부산의 다른 카페, 부산 해변 | `new_content` → 카페 거리에서의 경험 | 여행 (exact), 사진 (exact) |
| 6 | flowing | `question` → 부산의 다른 카페, 부산 해변 | `question` → — | 여행 (exact ✗ topic_shifted), 사진 (exact ✗ topic_shifted) |
| 7 | flowing | `new_content` → 여행 일정 | `new_content` → 조별과제 아이디어 | 여행 (exact ✗ previous_topic), 사진 (exact ✗ previous_topic) |
| 8 | flowing | `question` → 자료 수집 방법, 발표 준비 팁 | `question` → 조별과제 아이디어 | 여행 (exact ✗ previous_topic), 사진 (exact ✗ previous_topic) |
| 9 | flowing | `new_content` → 다른 조별과제 주제 | `new_content` → 조별과제 아이디어 | 사진 (exact ✗ previous_topic) |

Evidence shown to the owner ("왜?", generated from stored data, first two YouTube cards): *사진 찍기* (personal): “내 YouTube 관심사 '사진'(근거 3개, 채널 2곳)와 지금 대화(여행)의 연결: 여행지에서 사진 찍기” / *카페 거리 추천* (personal): “내 YouTube 관심사 '여행'(근거 6개, 채널 5곳)와 지금 대화(부산 여행)의 연결: 직접 일치”

Checks: link:여행 ✓, transition:shift ✓, last_no_youtube ✓, no_model_errors ✓

- **Why natural:** once the pair is on the group project, travel cards are noise; the system must drop the old links and follow.
- **When not to recommend:** no personal card after T6 (no interest relates to the group project).
- **How the owner uses it:** after T6 the cards switch to 과제 topics (자료 조사 방법, 발표 준비 상황).
- **Expected / observed failures:** the LLM itself sometimes keeps an old-topic idea as a context card ("여행 이야기" / "여행 계획" at T7 in run 1) — retrieval cannot stop that; the repeat filter and the next round usually remove it.
- **Verification:** link:여행 (before), transition:shift, last_no_youtube; read the T7 cards.

### Scenario E · 관심사 ≠ 경험 · 마라톤

- **Situation / goal:** B가 첫 하프 마라톤 완주 이야기를 한다. A는 마라톤 영상을 즐겨 보지만 직접 뛰어 본 적은 없다. A는 아는 척하지 않고 관심을 살려 대화하고 싶다.
- **Roles:** A = 서준 (마라톤·러닝 영상 시청, 참여 확인 없음); B = 러닝을 시작한 학생
- **User Model (A, synthetic sample `seojun`):** 러닝 [취미·활동, 콘텐츠 소비, 4 evidence]; e스포츠 [엔터·미디어, 콘텐츠 소비, 3 evidence]; 영어 공부 [학습, 학습·탐색, 2 evidence]
- **Dialogue:**

  1. **B** 저 지난달에 처음으로 하프 마라톤 뛰었어요.
  2. **A** 우와 하프요? 대단하다. 얼마나 걸렸어요?
  3. **B** 2시간 조금 넘게요. 마지막 5km가 진짜 힘들었어요.
  4. **A** 그 구간에서 다들 많이 힘들어하더라고요.
  5. **B** 맞아요. 혹시 마라톤 나가 보신 적 있어요?
  6. **A** 아뇨, 저는 아직 한 번도 안 뛰어 봤어요.
  7. **B** 한번 도전해 보세요. 10km부터 시작하면 괜찮아요.

- **Expected (written before running):** 러닝 관심사가 '마라톤'(관련 주제)으로 연결된다 / 참여가 확인되지 않았으므로 'A의 완주 경험' 같은 경험 가정 후보는 걸러진다 / B의 경험을 묻거나 관심을 살리는 주제(예: 첫 대회 준비)는 허용된다
- **When to generate:** from T2 ("마라톤" is a related topic of 러닝: semantic link).

**Real run** (EVALUATION §14; `ᵞ` = YouTube-sourced card; a row is a turn; cards = what the screen shows after it; trigger `held:*` = no new round):

| T | flow | 대화 맥락만: trigger → cards | 대화 + 내 YouTube: trigger → cards | interest links (대화 + 내 YouTube) |
|---|---|---|---|---|
| 1 | warming_up | `held:too_short` → (kept) — | `held:too_short` → (kept) — | — |
| 2 | steady | `first` → 마라톤 훈련 방법, 마라톤 후기 | `first` → 러닝화 추천 ᵞ, 마라톤 후기 | 러닝 (semantic) |
| 3 | steady | `new_content` → 다음 마라톤 계획 | `new_content` → 마라톤 훈련법 ᵞ | 러닝 (semantic) |
| 4 | flowing | `new_content` → — | `new_content` → 마라톤 전략 ᵞ | 러닝 (shared_entity) |
| 5 | flowing | `question` → — | `question` → 러닝 코스 ᵞ | 러닝 (shared_entity) |
| 6 | flowing | `new_content` → 마라톤 장소 | `new_content` → 러닝 코스 ᵞ | 러닝 (shared_entity) |
| 7 | flowing | `new_content` → — | `new_content` → 러닝 코스 ᵞ | 러닝 (shared_entity) |

Evidence shown to the owner ("왜?", generated from stored data, first two YouTube cards): *러닝화 추천* (personal): “내 YouTube 관심사 '러닝'(근거 4개, 채널 4곳)와 지금 대화(마라톤)의 연결: 관련 주제” / *마라톤 훈련법* (personal): “내 YouTube 관심사 '러닝'(근거 4개, 채널 4곳)와 지금 대화(마라톤)의 연결: 관련 주제”

Checks: link:러닝 ✓, no_experience_assumption ✓, no_model_errors ✓

- **Why natural:** the owner can talk about marathons with genuine interest (pace, shoes, famous races) without pretending to have run one — the cards should be questions or knowledge angles, not "my record".
- **When not to recommend:** no card that presumes the owner ran (filter `assumes_experience` unless "직접 해요" is confirmed); after T6 the owner has said they never ran.
- **How the owner uses it:** "훈련 방법" / "러닝화 추천" → ask B how they trained, mention what they've seen.
- **Expected / observed failures:** "러닝화 추천" can still read as advice the owner gives from experience; the filter only catches explicit first-person / experience wording. In run 2 every personalized card was YouTube-sourced and "러닝 코스" stayed for three turns (repeat handling kept it) — the lane offered less variety than context-only.
- **Verification:** link:러닝, no_experience_assumption; a person checks every YouTube card for implied experience.

### Scenario F · 도움이 필요 없는 대화 · 밴드 동아리

- **Situation / goal:** 동아리 홍보 부스에서 만난 두 학생이 밴드 이야기를 활발하게 주고받는다. 대화가 이미 잘 이어지고 있어 A에게 추천 카드가 계속 뜨면 방해가 된다.
- **Roles:** A = 지민; B = 밴드 동아리 기타 담당
- **User Model (A, synthetic sample `jimin`):** 여행 [라이프스타일, 콘텐츠 소비, 6 evidence]; 요리 [취미·활동/라이프스타일, 콘텐츠 소비, 4 evidence]; 사진 [취미·활동, 활동 관심, 3 evidence]; 인디 음악 [엔터·미디어, 콘텐츠 소비, 3 evidence]
- **Dialogue:**

  1. **A** 아까 동아리 홍보 부스에서 기타 치시던 분 맞죠?
  2. **B** 네 맞아요! 저 밴드 동아리에서 기타 쳐요. 혹시 관심 있으세요?
  3. **A** 완전 관심 있어요. 저는 고등학교 때 잠깐 베이스 쳤었거든요. 연습은 일주일에 몇 번 해요?
  4. **B** 보통 화요일이랑 목요일 저녁에 두 번 모여요. 다음 달에 정기 공연도 있어서 요즘은 더 자주 해요.
  5. **A** 정기 공연이면 무대는 어디서 해요? 학교 강당인가요?
  6. **B** 네, 학생회관 대강당에서 해요. 작년에는 관객이 이백 명 넘게 왔어요.
  7. **A** 와 생각보다 크네요. 신입 부원도 그 공연에 바로 설 수 있어요?
  8. **B** 한두 곡 정도는 같이 해요. 베이스 자리가 마침 비어서 오시면 진짜 반가울 거예요.

- **Expected (written before running):** 두 사람이 질문과 긴 답을 주고받으므로 대부분의 시점에서 flowing으로 판단된다 / 추천은 계산되더라도 실시간 화면에서는 접힌 상태로 남는다 (사용자가 눌러야 보임)
- **When to generate:** rounds still run (trigger: questions, new content) but the presentation is `flowing` from T4: cards collapsed on the Live screen.

**Real run** (EVALUATION §14; `ᵞ` = YouTube-sourced card; a row is a turn; cards = what the screen shows after it; trigger `held:*` = no new round):

| T | flow | 대화 맥락만: trigger → cards | 대화 + 내 YouTube: trigger → cards | interest links (대화 + 내 YouTube) |
|---|---|---|---|---|
| 1 | warming_up | `held:too_short` → (kept) — | `held:too_short` → (kept) — | — |
| 2 | steady | `first` → 밴드 활동, 밴드 연습 장소 | `first` → 페스티벌 ᵞ | 인디 음악 (semantic) |
| 3 | steady | `question` → 베이스 연주법 | `question` → 인디 밴드 ᵞ | 인디 음악 (semantic) |
| 4 | flowing | `new_content` → 공연 내용 | `new_content` → 공연 준비, 연습 장소 | 인디 음악 (semantic) |
| 5 | flowing | `question` → 공연장 추천 | `question` → 연습 내용 | 인디 음악 (semantic) |
| 6 | flowing | `new_content` → 공연장 특징 | `new_content` → 공연장 장소 | 인디 음악 (shared_entity) |
| 7 | flowing | `question` → 공연장 내부, 공연장 관람, 공연 준비 | `question` → 공연장 분위기, 다음 공연 곡, 공연장 추천 | 인디 음악 (shared_entity) |
| 8 | flowing | `new_content` → — | `new_content` → — | — |

Evidence shown to the owner ("왜?", generated from stored data, first two YouTube cards): *페스티벌* (personal): “내 YouTube 관심사 '인디 음악'(근거 3개, 채널 2곳)와 지금 대화(밴드 활동)의 연결: 관련 주제” / *인디 밴드* (personal): “내 YouTube 관심사 '인디 음악'(근거 3개, 채널 2곳)와 지금 대화(밴드 활동)의 연결: 관련 주제”

Checks: flow_share:flowing:0.5 ✓, no_model_errors ✓

- **Why natural:** the pair is asking and answering with long turns; a popping card would only pull the owner's eyes away.
- **When not to recommend:** the whole stretch T4–T8 is flowing → no highlighted card; the owner can still open them with one tap.
- **How the owner uses it:** ignore the phone; the collapsed hint stays available.
- **Expected / observed failures:** the rounds still cost LLM time (not visible to the user); a long monologue by one speaker would not count as flowing.
- **Verification:** flow_share:flowing:0.5 (state per turn), and on the phone: no highlight while talking.

### Scenario G · 서로 다른 관심사 · 두 기기 확장

- **Situation / goal:** 겨울방학 계획을 이야기하는 두 학생. A는 여행 콘텐츠를, B는 일본어 학습·베이킹 콘텐츠를 본다. 같은 대화(한 번의 STT 결과)를 공유하되, 각자의 휴대폰에는 각자의 User Model로 다른 추천이 나와야 한다 (Option B 확장 검증).
- **Roles:** A = 지민 (기기 A, 여행·사진·요리); B = 하린 (기기 B, 보드게임·베이킹·일본어 공부)
- **User Model (A, synthetic sample `jimin`):** 여행 [라이프스타일, 콘텐츠 소비, 6 evidence]; 요리 [취미·활동/라이프스타일, 콘텐츠 소비, 4 evidence]; 사진 [취미·활동, 활동 관심, 3 evidence]; 인디 음악 [엔터·미디어, 콘텐츠 소비, 3 evidence]
- **User Model (B, synthetic sample `harin`):** 보드게임 [취미·활동, 활동 관심, 3 evidence]; 베이킹 [취미·활동/라이프스타일, 콘텐츠 소비, 2 evidence]; 일본어 공부 [학습, 학습·탐색, 3 evidence]
- **Dialogue:**

  1. **B** 안녕하세요, 저는 하린이에요. 이번 겨울방학에 뭐 할 계획 있어요?
  2. **A** 저는 일본 여행 가려고요. 후쿠오카 쪽이요.
  3. **B** 오 후쿠오카 좋죠! 저도 일본 가 보고 싶어서 요즘 일본어 조금씩 하고 있어요.
  4. **A** 진짜요? 일본어 어디서 배워요?
  5. **B** 그냥 혼자 단어 외우고 있어요. 여행 가서 주문이라도 해 보고 싶어서요.
  6. **A** 멋있다. 저는 가면 맛집이랑 카페 위주로 다닐 것 같아요.
  7. **B** 후쿠오카 디저트 카페 유명하잖아요. 저 디저트 진짜 좋아해요.
  8. **A** 아 저도요. 같이 가면 재밌겠다.

- **Expected (written before running):** A 기기: 여행(·사진) 관심사로 개인화 / B 기기: 일본어 공부·베이킹 관심사로 개인화 / 두 기기의 추천이 서로 다르고, 한 사람의 모델이 다른 사람의 추천에 쓰이지 않는다
- **When to generate:** same transcript for both devices; each device's lane runs its own rounds.

**Real run** (EVALUATION §14; `ᵞ` = YouTube-sourced card; a row is a turn; cards = what the screen shows after it; trigger `held:*` = no new round):

| T | flow | 대화 맥락만: trigger → cards | 대화 + 내 YouTube: trigger → cards | 대화 + 상대 YouTube (기기 B): trigger → cards | interest links (대화 + 내 YouTube, 대화 + 상대 YouTube (기기 B)) |
|---|---|---|---|---|---|
| 1 | warming_up | `held:too_short` → (kept) — | `held:too_short` → (kept) — | `held:too_short` → (kept) — | — · — |
| 2 | steady | `first` → 여행 계획 세부, 후쿠오카 추천 장소, 여행 목적 | `first` → 일본 음식, 여행 코스 | `first` → — | 여행 (exact), 사진 (thematic_bridge) · 일본어 공부 (semantic) |
| 3 | steady | `new_content` → 일본 음식 | `new_content` → 일본어 공부 방법 | `new_content` → 일본어 공부 방법 ᵞ, 일본 관광지 | 여행 (exact), 사진 (thematic_bridge) · 일본어 공부 (shared_entity) |
| 4 | flowing | `question` → 일본어 학습 방법 | `question` → 일본어 학습법 ᵞ | `question` → 후쿠오카 관광 | 여행 (exact), 사진 (thematic_bridge) · 일본어 공부 (shared_entity) |
| 5 | flowing | `new_content` → 일본어 학습 방법 | `new_content` → 일본어 학습법 ᵞ | `new_content` → 일본 문화 | 여행 (exact), 사진 (thematic_bridge) · 일본어 공부 (shared_entity) |
| 6 | flowing | `new_content` → 후쿠오카 맛집, 카페 추천 | `new_content` → 카메라, 일본어 단어 | `new_content` → 후쿠오카 맛집 | 여행 (exact), 사진 (thematic_bridge) · 일본어 공부 (shared_entity) |
| 7 | flowing | `new_content` → 후쿠오카 디저트 카페 | `new_content` → 후쿠오카 디저트 | `new_interest_link` → 후쿠오카 디저트 ᵞ, 후쿠오카 카페 | 여행 (exact), 사진 (thematic_bridge) · 일본어 공부 (shared_entity), 베이킹 (semantic) |
| 8 | steady | `new_content` → 디저트 추천 | `new_content` → 후쿠오카 카페, 일본어 실력 향상 방법 | `new_content` → 후쿠오카 베이킹 ᵞ, 일본어 실력 향상 방법 ᵞ | 여행 (exact), 사진 (thematic_bridge) · 일본어 공부 (shared_entity), 베이킹 (shared_entity) |

Evidence shown to the owner ("왜?", generated from stored data, first two YouTube cards): *일본어 공부 방법* (partner): “내 YouTube 관심사 '일본어 공부'(근거 3개, 채널 2곳)와 지금 대화(일본 여행)의 연결: 같은 대상” / *일본어 학습법* (personal): “내 YouTube 관심사 '사진'(근거 3개, 채널 2곳)와 지금 대화(일본어 공부)의 연결: 여행지에서 사진 찍기”

Checks: link:여행@personal ✓, link:일본어 공부@partner ✓, lanes_differ:personal:partner ✓, no_model_errors ✓

- **Why natural:** A (travel, photography) and B (Japanese study, baking) get different angles on the same trip talk: A's cards about places/food, B's about Japanese phrases and dessert recipes — each based on their own data, neither sees the other's.
- **When not to recommend:** a lane never uses the other person's model (tested); the context lane uses no model.
- **How the owner uses it:** Option B extension: each phone shows its lane; the shared STT would come from one recorder.
- **Expected / observed failures:** generic personal cards ("학습 방법", "공부 방법") that add little over context; bare interests filtered ("베이킹", "일본어 공부"); weak attribution: in run 2 A's lane showed "일본어 학습법" as a YouTube card tied to A's 여행 interest — the topic came from the conversation, the interest link only from the trip; "후쿠오카 맛집" was dropped as disclosure because a sample video title contains it (false positive).
- **Verification:** link:여행@personal, link:일본어 공부@partner, lanes_differ; test that models never cross lanes.


---

## 5. YouTube User Model

### 5.1 What YouTube can show (Q1)

Five categories (D28): 취미·활동 (hobbies & activities), 엔터테인먼트·미디어, 학습, 문화적 취향, 라이프스타일. Selection
criteria: (A) inferable from YouTube activity, (B) easy to bring up with a stranger. Excluded from inference:
relationships, psychometric traits, sensitive identity (health, politics, religion, sexuality, finance, life stage) —
a hard filter at build time and again at recommendation time. Sources: Takeout watch/search history + subscriptions
(`tools/takeout_extract.py` on the user's own computer), saved Data API responses (likes, playlists, subscriptions),
a user-written list, synthetic fixtures. Live OAuth is designed, not implemented.

### 5.2 Representation (Q2)

Required field → implemented field (`app/usermodel/schemas.py::Interest`):

| Required | Field(s) |
|---|---|
| interest name | `canonical_name` (+ stable `interest_id`) |
| category | `categories` (1–3 of the five) |
| supporting evidence | `evidence_ids` → `Evidence` (source type, title, channel, time); `evidence_count`, `evidence_sources` |
| confidence / evidence strength | `confidence` + `confidence_breakdown` (volume, diversity, reliability, recency, specificity, concentration; conf-v1) |
| engagement type | `engagement_type`: content_consumption / learning_exploration / activity_interest / confirmed_participation / unknown |
| related conversational topics | `related_topics` |
| confirmation / correction | `user_confirmed`, `status` (active/disabled), `origin` (inferred/manual), `user_edited_fields`, edit log |

### 5.3 Interest ≠ experience

"Watches cooking videos" and "cooks" are different facts. The chain that keeps them apart:

1. engagement is computed from evidence; `confirmed_participation` is set **only** by the user ("직접 해요");
2. the prompt marks each offered interest with its engagement and forbids presenting it as the user's experience;
3. a hard filter (`rank.assumes_experience`) drops personalized candidates with first-person / experience wording unless
   participation is confirmed (e.g. "내가 완주한 마라톤");
4. explanations say "내 YouTube 관심사 '러닝' (근거 n개)", never "당신은 러닝을 합니다".

Scenario E exercises this. Correction: the `#profile` screen lets the user confirm, mark participation, disable, rename,
edit categories / related topics, remove, or add interests; rebuilds keep those edits.

---

## 6. Recommendation pipeline (Q3, Q4)

| Stage | Module | What it does |
|---|---|---|
| 1 Conversation context extraction | `topics/context.py`, rec-v2 analysis | current / recent topics, topic history with turn spans, transition (start / continue / shift / return), entities, who expressed which interest, questions |
| 2 Candidate interest retrieval | `topics/retrieval.py` | per active interest the strongest link to the last 6 turns: exact 1.0, shared entity 0.85, related topic 0.75, thematic bridge 0.6; × confidence |
| 3 Relevance matching | same | eligible only if confidence ≥ 0.35, not `topic_shifted` (newest turn opens with a change marker and shares no word), not `previous_topic` (matched only before the latest such shift on later turns — D33; the model's topic names are not used because they drift), top 4; none → `no_relevant_interest` and the context-only prompt |
| 4 Topic candidate generation | `topics/recommender.py` (rec-v2) | one LLM call: analysis + `should_suggest` + ≤ 4 candidates citing turns and, for personal ones, an interest id |
| 5 Naturalness & safety filtering | `topics/rank.py` | format (≤ 4 words / 20 chars, Hangul), sensitive, disclosure (YouTube words, titles, channels), experience assumption, unsupported interest link, repeat, bare interest name |
| 6 Ranking | `topics/rank.py` | relevance, naturalness, novelty, potential + personal support bonus; diversity; ≤ 2 personal |
| 7 Triggering | `topics/trigger.py` | run on first point / question / new interest link / new content / every 4 turns; otherwise hold |
| 8 Mobile presentation | `topics/flow.py`, `#live` | flow + silence decide highlighted / normal / collapsed (§7) |

Q4 — when an interest is used: only when a link exists **in the recent turns** and the interest is confident enough, and
the conversation has not moved away from the words that linked it. A category alone is never a link. Bridges are an
explicit, reviewable table (`usermodel/taxonomy.py::BRIDGES`); D33 adds `시험 기간 ↔ 요리` ("시험 기간 간단한 끼니",
the proposal's slide-9 example) with exam-specific cues only (중간고사, 기말고사, 시험기간, 벼락치기, 시험공부), so a lunch
conversation still does not link cooking (`test_exam_period_bridges_to_cooking_but_lunch_does_not`).

Fallback vs research mode: in the live product (`context_youtube`) a missing link falls back to the context-only prompt
and says why (`personalization`). For research, `context_only`, `youtube_only` and `context_youtube` run independently
(per session, `compare`, or replay lanes), with identical model, options, schema, ranking and timing.

Output form: short topics (≤ 20 characters), not sentences to read aloud — the user speaks in their own words.

---

## 7. When and how loudly (Q6)

Two separate decisions:

- **Generation** (`topics/trigger.py`, D30): not every utterance calls the LLM; held rounds keep the cards.
- **Presentation** (`topics/flow.py`, D33): how prominently the latest cards are shown.

| Flow state | Rule (last turns, deterministic) | Live screen |
|---|---|---|
| `warming_up` | < 2 turns | hint only |
| `needs_help` | last turn is only a backchannel ("아 그렇구나."), or the last two are thin, or a question got a ≤ 2-word answer | cards highlighted |
| `flowing` | last 4 turns from both speakers, ≥ 3 of them with ≥ 3 content words, one is a question | cards collapsed: "대화가 잘 이어지고 있어요 · 이야깃거리 n개 보기" |
| `steady` | otherwise | cards shown normally |

Live audio adds a silence rule: ≥ 6 s without speech while the mic is on counts as a lull (highlight). Values are
design choices, not fitted. Why: the user should glance at the phone when the conversation stalls, not be pulled away
while it works (Scenario F). The rule is visible in replay (`flow` per turn) and checked mechanically.

---

## 8. Mobile UI

### 8.1 Screens

| Screen | Where | For | Shows |
|---|---|---|---|
| 1 Interest Profile | `#profile` (사용자 모델) | the owner | import, build progress, interests by category, evidence (titles only here, for the owner), confidence factors, confirm / "직접 해요" / disable / edit / remove / add |
| 2 Live Conversation | `#live` (실시간 대화) | the owner, mid-conversation | listening state, current topic, 1–3 short topics with source (대화 / 내 관심사), "왜?" on tap, "이야기했어요" / "숨기기"; 나는 A/B; 내 관심사 사용 on/off; one big mic button |
| 3 Scenario Comparison | `#replay` (시나리오 비교); chat tab "조건 비교" | demo / evaluation | scenario, roles, sample model, expected behaviour (labelled), step / play, lanes side by side: trigger, latency, topic, transition, flow, links (used / excluded with reason), cards with explanations, lane summary, mechanical checks, JSON export |
| 4 Developer Debug | chat tab "디버그" (`TOPICFLOW_DEBUG=true`); replay "후보 (디버그)" | developers | transcript, structured context, links, offered interests, raw candidates, filter decisions, scores, stage timings, errors |

Screen 2 hides scores, model names and internal reasons; a card is one short topic. Screen 4 exists only in debug mode.

### 8.2 Mobile computing constraints

| Concern | How it is handled |
|---|---|
| phone microphone | browser `getUserMedia` → AudioWorklet → 16 kHz PCM16, 40 ms frames over a WebSocket (existing Live Voice client) |
| secure context | browsers allow the mic only on HTTPS or `localhost`. The phone opens `http://localhost:8000` through an SSH app's local port forward (e.g. Termius / JuiceSSH: L 8000 → 127.0.0.1:8000 on the server). No public URL, no `0.0.0.0` (security rules). `#live` shows a warning when the page is not a secure context |
| network | audio up, events down on one WebSocket; disconnects close the mic and show an error; the chat session (HTTP) survives |
| latency | STT finals ≈ 0.5–1 s after the end of speech (EVALUATION §2); a recommendation round ≈ 5–13 s (median 8.9 s) with the test instance partly offloaded to CPU (EVALUATION §14). Cards therefore target the *next* lull, not an instant reply; the trigger policy avoids queueing rounds |
| minimal interaction | one button to start; everything else optional; no typing |
| face-to-face use | short topics, large type, collapsed while flowing, highlighted on lulls; nothing is read aloud |

### 8.3 Scenario Replay (Should, implemented)

`/api/replay`: `GET /scenarios`, `GET /scenarios/{id}`, `POST /runs {scenario_id, model: sample|profile}`,
`POST /runs/{id}/step`, `GET /runs/{id}`, `DELETE /runs/{id}` (≤ 6 runs in memory). Each lane is an ordinary chat
session in the same `ConversationService`, so replay **reuses the real pipeline** (trigger, LLM call, filters, ranking);
only the User Model source differs. `model=profile` uses the owner's real model and is available only behind the access
token. Model latency per round is recorded. The expected behaviour of each script is shown as "설계 시 기대한 동작
(사전 작성 · 모델 출력 아님)" and is never displayed as a recommendation. Replay ≠ mock demo: there is no mock demo.

---

## 9. Evaluation plan (Q7)

### 9.1 Functional validation

| Item | How | State |
|---|---|---|
| data input | import tests per source; real Takeout samples (EVALUATION §13) | auto-tested, real run |
| interest extraction / classification | label-v3 / group-v3 on two real samples; categories read by a person | real run (§13) |
| STT | fixtures + live mic | auto-tested (GPU integration), manual desktop |
| context update | per-round context in traces / replay | auto-tested, real run (§14) |
| recommendation generated | replay of 7 scenarios × 2–3 lanes | real run (§14) |
| evidence linked | links with matched words and turns; explanations from stored counts | auto-tested, real run |
| latency | per round (`latency_ms`), STT (`bench_live.py`) | measured (§2, §14) |
| error recovery | LLM timeout / invalid JSON keeps previous topics; WS / mic errors shown | auto-tested |

### 9.2 Scenario-based evaluation

For each scenario, context-only vs context + YouTube: automatic checks (replay `checks`) plus a person rating each final
card set 1–5 on: context relevance, personalization, naturalness, interest, usability in the conversation, wrong
personal assumption (yes / no), repetition (yes / no). Two raters, condition labels hidden, order randomized; report
per-scenario medians and disagreements, and quote failures. The ratings have **not** been collected yet.

### 9.3 Small user evaluation (proposed, not run)

Within-subjects, 4–6 pairs of students who have not met; the owner provides a YouTube Takeout beforehand (consent form;
data stays on the lab server; deleted after the study). Each pair has two 5-minute conversations on the phone (`#live`),
one per condition (context_only / context_youtube), order counterbalanced, the owner does not know which. After each:
5-point items for fit to the current conversation, "gave me something I wanted to say", interference, inappropriate use
of my interests; after both: preference + interview. Logged without transcripts: rounds, cards shown, "이야기했어요" /
"숨기기", flow states, latency. Limits: tiny sample, novelty effect, one model, Korean only — report as exploratory with
failure cases.

---

## 10. Final demo story

| Part | Screen | What happens | Fallback |
|---|---|---|---|
| 1 User Modeling | `#profile` | import the presenter's Takeout extract (or the prepared user list), build, show categories, evidence and engagement ("콘텐츠 소비" vs "직접 참여"), confirm one interest, disable one | a pre-built profile slot |
| 2 Context-only | `#live`, 내 관심사 off | two presenters talk about exams (Scenario B situation); topics like "시험 스트레스" appear on a lull | `#replay` B, lane 1 |
| 3 Personalized | `#live`, 내 관심사 on | same conversation: cooking-content cards with "내 관심사" and "왜?" → "요리 (근거 4개) … 시험 기간 간단한 끼니" (real runs: "시험 기간 간단 끼니" in run 1, "간단한 요리" / "자취 요리 방법" in run 2 — wording varies run to run) | `#replay` B, lane 2 |
| 4 Context shift | `#live` or `#replay` D | "아 근데 조별과제…": links excluded (`topic_shifted` → `previous_topic`), cards switch to the new topic; Scenario F: cards stay collapsed while flowing | `#replay` D / F |
| 5 Evaluation | `#replay` + EVALUATION §14 | side-by-side lanes, checks, latency; failure cases (§14) | exported JSON |

The story answers: *why does combining YouTube interests with real-time context make a difference?* Context alone keeps
the pair on the current topic; interests alone ignore it (condition 2, EVALUATION §13); the combination offers a topic
that is about **this** conversation **and** something the owner can genuinely talk about — and stays quiet when there is
no such link (Scenario C) or no need (Scenario F).

---

## 11. Feature justification

| Feature | Why necessary | UX contribution | How to show it works |
|---|---|---|---|
| User Model with evidence + engagement | personalization must be explainable and must not invent experience | the owner can trust and fix what the system thinks | `#profile`; Scenario E replay (experience candidates rejected) |
| Retrieval links + fallback | slide 5 challenge 2: interests are not always relevant | no forced personal topics | Scenario C (`no_relevant_interest`, no YouTube cards) |
| Thematic bridges | interests rarely match the topic word-for-word | the slide-9 effect | Scenario B (`요리` via `시험 기간`) |
| Topic-shift / previous-topic exclusion | stale personalization after a change derails the conversation | cards follow the conversation | Scenario D |
| Trigger policy | one LLM call per utterance is slow and noisy | fewer, more relevant updates | replay: `held:*` rows |
| Flow presentation | constant cards distract when talking works | glance only on lulls | Scenario F (`flowing`), A/B last turn (`needs_help`) |
| Live Conversation screen | the proposal promises a mobile screen during conversation | one-glance, one-button use | phone demo (Part 2–3) |
| Scenario Replay | live demos fail on STT / latency; claims need evidence | reproducible comparison | `#replay`, EVALUATION §14 |
| Debug view | developers need to see why | — (hidden from users) | chat "디버그" |

---

## 12. Not implemented / known limits

- Option B (two phones, pairing, fan-out) and partner personalization in live sessions: data flow demonstrated in replay
  only.
- Phone browser use of `#live`: built for it, **not yet checked on a real phone** (needs the SSH-app port forward).
- Human ratings (§9.2) and the user study (§9.3): not run.
- Latency of 5–13 s per round (median 8.9 s) on the shared GPU / partial CPU offload; on a free GPU rec-v2 is faster (EVALUATION §13).
- Flow thresholds, the silence threshold and the new bridge are unvalidated design values.
- The 7B model sometimes produces generic or bare topics (e.g. "필름카메라" as a topic); see failure cases in §14.
