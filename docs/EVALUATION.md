# TopicFlow — measurements and evaluation

Every number here was measured on the lab server; conditions and sample sizes are stated. Small samples:
treat differences of a few percent (or ±100–200 ms for LLM calls) as noise unless stated otherwise.

**Hardware / software:** Debian GPU server, 3× RTX 3090 visible (GPU 0 mostly used by other jobs), NVIDIA driver
with CUDA 13.4. STT: faster-whisper `large-v3-turbo` float16 on GPU 1. Diarization: Streaming Sortformer v2.1 +
TitaNet-large on GPU 2 (worker venv: torch 2.11.0+cu128, nemo_toolkit 3.0.0). LLM: `qwen2.5:7b-instruct`
(Ollama 0.34.2, Q4_K_M) — system service on GPU 0 (mostly CPU offload) and a private instance on GPU 2.

**Reproduce:**

| What | Command (from `topicflow/backend`) |
|---|---|
| STT speed/accuracy per model | `.venv/bin/python -m app.voice.diagnose` |
| Diarization (model level / running server) | `.venv/bin/python -m app.voice.diar_eval [--e2e ws://…]` |
| Cue scenarios with the real model | `.venv/bin/python -m app.cue.evaluate --gap 3 --display 6 --cooldown 6` |
| Whole live pipeline at real time | `.venv/bin/python ../scripts/bench_live.py --url ws://localhost:8001/api/voice/ws --force-cue <wav>` |

Evaluation audio is fetched by `scripts/fetch_voice_fixtures.py` / `scripts/fetch_diar_eval.py` into git-ignored
folders (public CC BY 4.0 data; nothing recorded from people in this project).

## 1. Speech recognition (2026-10-14)

6 public clips (Korean FLEURS ×3, English LibriSpeech ×3, 5–12 s), GPU 1:

| Model | final avg | partial (greedy) avg | CER ko / en | language detection | VRAM |
|---|---|---|---|---|---|
| small | 176 ms | 144 ms | 3.7% / 5.3% | 6/6 | ~0.9 GB |
| medium | 324 ms | 275 ms | 2.9% / 4.3% | 6/6 | ~2.2 GB |
| **large-v3-turbo (default)** | **238 ms** | 225 ms | **2.9% / 4.3%** | 6/6 | ~2.4 GB |

Clean read speech; error rates on real conversation (noise, overlap) will be higher. Live: VAD 0.2–0.5 ms per
32 ms window (CPU); partials every ~0.7 s; "stopped speaking → final" ≈ 0.6 s silence decision + 0.3–0.9 s.

## 2. Speaker diarization (2026-10-15)

Material: `ko_conv_1..4` — two different real speakers per file from Zeroth-Korean, read sentences arranged as
3-minute conversations (alternation, consecutive turns, 0.4–0.8 s fragments, fast transitions, overlap, a 10 s
silence; **not natural conversation, different microphones**). `vox_1..3` — first 5 minutes of real
two-speaker VoxConverse test recordings (mostly English; VoxConverse is listed in the model's training data).

Model level (40 ms streaming, collar 0.25 s, overlap scored):

| File | DER | Full turns correct | Overlap turns | Short fragments |
|---|---|---|---|---|
| ko_conv_1 | 9.5% | 19/19 | 1/1 | 0/7 attributed (unknown) |
| ko_conv_2 | 4.8% | 18/18 | 1/1 | 3 right, 1 wrong (provisional) |
| ko_conv_3 | 7.2% | 17/17 | 2/2 | 2 right, 2 unknown |
| ko_conv_4 | 7.7% | 24/24 | 2/2 | 1 right, 2 unknown |
| vox_1 | 1.7% | 44/52 (35/39 confirmed), 14 `multiple_speakers` | — | — |
| vox_2 | 5.8% | 49/49 | — | — |
| vox_3 | 2.3% | 37/40 (35/36 confirmed) | — | — |

Running server, real time (single-speaker finals): ko_conv_1 19/19, ko_conv_2 16/16, ko_conv_3 19/19, vox_1 14/14;
mixed-speaker finals marked unknown (vox_1: 12 of 26 finals contained both speakers). Sortformer 34–43 ms per
0.48 s chunk; ~1.3 GB on GPU 2. TitaNet similarity: same voice 0.88–0.92, different voices −0.01–0.42.

## 3. Cue Engine (2026-10-15)

8 hand-written scenarios (`backend/app/cue/scenarios`, 7 Korean + 1 English), real model on the private GPU 2
instance, turn gap 3 s, display/cooldown shortened to 6 s. Prompt revisions (D16):

| Scenario | prompt v1 | v3 (current) |
|---|---|---|
| 01 small talk | no cue | no cue |
| 02 HCI × NLP | "대화 모델 관련 연구" (generic) | **"Human-AI Interaction"** |
| 03 recruitment | "참가자 모집 경험" | "참가자 모집 경험", after the partner's answer |
| 07 repetition | "캠핑 요리" | "캠핑 요리", later duplicates suppressed |
| 08 English | brief text in Korean → rejected | English cue ("indoor navigation challenges") |
| 04 / 05 / 06 | weak or none | vary between runs ("운동 계획", "AI 피드백 시스템", "대조 학습처럼"…) |

Latency (v3): decision 0.6–1.25 s median per scenario, generation 0.55–1.1 s, final utterance → displayed cue
1.45–2.2 s. Judged by reading 8 scenarios — valid JSON is not usefulness; real-conversation usefulness and timing
are not evaluated.

## 4. LLM serving (2026-10-15)

| Measurement | Result |
|---|---|
| Cue-style request (~400 prompt tokens), system service :11434 | 69% CPU / 31% GPU 0, ~18 tok/s, ~1.8 s warm |
| Same on the private instance :11435 (GPU 2) | 100% GPU, ~100 tok/s, 0.34–0.42 s warm |
| Request after the model was unloaded (private) | 3.8–5.2 s (load 3.3–4.7 s); first load after an Ollama start ~67 s |
| Topic recommender, system vs private (14 calls each) | median 6.9 s vs 0.95 s — not switched: its `num_ctx` 8192 ≠ cue 4096 makes one shared instance reload (see D17) |

## 5. Refactoring before / after (2026-10-15)

Same server, models, configuration and data. "Before" = `c1f7250` (after the baseline fixes, before
refactoring); "after" = `401eec3` + warm-up/residency (`d21044b`). Live: `bench_live.py` on ko_conv_2 (193 s)
and ko_conv_3 (182 s), one run each. Cue: `app.cue.evaluate`, 8 scenarios, one run each.

| Metric | Before | After | Change |
|---|---|---|---|
| Finals / speaker labels (A/B/unknown) | 19: 10/6/3 · 20: 9/10/1 | identical | none |
| Event counts per event type (both runs) | — | identical | none (sequencing preserved) |
| STT final median (ms) | 257 · 248 | 253 · 247 | noise |
| Final transcript latency median / p95 (ms) | 597/1811 · 516/1734 | 598/1813 · 517/1735 | none |
| Diarization compute per chunk (ms) | 37.9 · 43.2 | 37.0 · 41.7 | noise |
| Cue LLM decision median, live (ms) | 822 · 816 | 1002 · 745 | noise (±) |
| Cue final → display, scenarios (ms) | 1492–2110 | 1637–2197 | within run-to-run spread |
| Same cue in scenario replay | — | 5/8 identical; 3 vary (also varied between earlier runs) | stochastic |
| **First cue decision after backend start** (scenario 03, 2–3 trials) | **4533–4661** | **1179–1319** | **−3.3 s (warm-up)** |
| Cue model after 15 min idle | unloaded (next decision +3.3–4.7 s) | resident (`CUE_KEEP_ALIVE=-1`) | reload avoided |
| GPU memory GPU0/1/2 (MiB, peak) | 23159/9548/22742 | 23179/9548/22742 | none (GPU 0: other users' load) |
| Backend RSS peak (MB) | 853 · 860 | 853 · 865 | noise |
| Diarization worker RSS peak (MB) | 1905 · 1906 | 1918 · 1919 | noise |
| Frontend JS bundle (kB, gzip) | 290.76 (91.22) | 291.20 (91.51) | +0.44 kB |
| Frontend CSS bundle | 16.13 kB | 16.13 kB, same hash | none |
| Server-rendered markup (Live Voice Lab + Cue Simulator, initial state) | 11,977 bytes | byte-identical | none |
| Full-lab React re-renders while recording | ~29/s | ~4/s | by construction (code analysis; not profiled in a browser) |
| Backend unit suite flakiness (long-session test) | ~1 failure in 6 runs | 12/12 | fixed |

Not changed on purpose (measured as negligible): per-message buffer concatenation in the diarization worker
(0.56 ms CPU per second of audio) and the speaker-timeline append (0.025 ms/s at 30 min).

## 6. Cue Explorer on a scripted first date (2026-10-15)

Fictional 39-turn café first date (git-ignored `backend/data/`), real model (`qwen2.5:7b-instruct`, private GPU 2
instance) through the API, 7 selected suggestions at turns 2–34 (prompt explore-v3; explore-v4 only changed the
prompt example, re-probed at turns 16/26/34). All 49 cells were rendered server-side through the real React
components without unexpected output. Judged by reading — no participants.

**Latency:** suggestions 0.7–2.0 s, representations 2.0–2.6 s (cached repeats ≈ 0).

**Format status (7 sets):** keyword 6 ok / 1 invalid; short text 4 / 3 (complete sentences instead of a
fragment); full sentence 7 / 0; icons 7 / 0; diagram 5 / 2 (only A and B, no concept node); pictorial 7 / 0.
The validators flagged every rule violation we found by reading.

| Turn | Suggestion (selected) | What held / what was lost |
|---|---|---|
| 16 (B) | ask more about travelling alone | consistent: 「혼자 여행」 in keyword, short text, label, diagram and picture |
| 22 | continue about pasta | formats coherent, but the candidate asked for a restaurant recommendation right after the partner had forgotten the name (tone-deaf) |
| 26 | share **my own** way of relieving stress | full sentence turned self-disclosure into a question to the partner (action lost); short text lost the concept; v3 icons showed a pet (example leak, fixed in v4) |
| 6 | change the topic | short text / full sentence were lines to say to the partner, not guidance (warning raised) |
| 2, 12 | agree / follow-up | diagram invalid (A–B only) |

**Patterns:**
- The action type (ask vs. share vs. change topic) survives in full sentences only; keyword and icon formats
  keep the topic and drop the action (flagged in almost every set).
- Diagrams are almost always the trivial user–partner–concept triangle; they add little over the keyword.
- Icons-only cues are ambiguous without the label; pictorial cues carry the actor and bubble type (question vs.
  statement) but depend on a small icon vocabulary.
- Candidate quality is the bigger risk: at t36 all candidates were duplicates (none left), at t17 one proposed a
  trip together (pushy). Earlier prompt versions copied the example (v1) or the format template (v2).

## 7. Scenario Library: six scenarios with the real model (2026-10-15)

Six built-in synthetic scripts, real `qwen2.5:7b-instruct` on the private GPU 2 instance, test backend on :8001
(voice disabled). Exploration batch = suggestions at every turn right after the partner spoke (91 turns per
run), representations for the first candidate at every 4th of those turns (20–23 sets). Driver scripts call the
same endpoints as the UI batch. One run per prompt version: treat small differences as noise.

**v4 → v5 (explore prompt, D20)**

| | v4 | v5 | v5 + 2 rules (not kept) |
|---|---|---|---|
| turns with ≥ 1 candidate / none | 82 / 9 | 84 / 7 | 83 / 8 |
| candidates / dropped as ungrounded | 120 / 17 | 110 / 10 | 110 / 14 |
| suggestion latency median (range) | 1.12 s (0.65–2.5) | 1.04 s (0.64–2.1) | 1.04 s (0.52–2.0) |
| representation latency median | 2.49 s | 2.61 s | 2.56 s |
| valid keyword / short text / full sentence | 18 / 9 / 20 of 20 | 21 / 16 / 23 of 23 | 20 / 11 / 20 of 20 |
| `shared_interest` candidates per academic scenario | 4–9 (catch-all) | 1–4 | 0–6 |

**Do suggestions differ across contexts? (v5)** Yes, by category and content:
- Blind date (A): follow-up questions and interest in what the partner said (running, travel, pasta, cake).
- Professor–student interview (A = student): clarification, sharing one's own research, interest in the lab's
  experiments; at t20 "확인하면서도 설명의 정확도를 유지하는 방법을 제안" grounded in the professor's remark.
- Conference poster (A = presenter): interest in the visitor's robot path-planning work, connecting
  "개입 시점의 불확실성"; academic icons (research, collaborate) appear.
- Conference Q&A (B = presenter): with the user/partner line, the presenter gets presenter actions (explain,
  acknowledge the concern, share the current state); in v4 it was told to ask about "the system the partner
  described" (its own system).
- Interdisciplinary collaboration (A): collaboration opportunities (de-identified scenarios, discussing cue
  formats with clinicians).

**Failures seen (not fixed; 7B limits)**
- Categories are used loosely: `collaboration_opportunity` in the blind date ("다음에 여행 가서 같이 뛸 수 있으면
  좋겠다고 제안" — pushy), `clarification` for "explain more" in academic talk.
- Meta-level confusion: in the advisor meeting, the example phrase "부산 러닝" and "상대방의 경험을 더 구체적으로
  물어보기" (quoted as examples by the speakers) were proposed as the actual topic/action.
- Invented resources: "실험 결과를 공유한다" when the dialogue says no experiment has been run.
- Representation loss as before (§6): action type survives mainly in full sentences; short texts often become
  questions to the partner (flagged); diagrams are mostly user–partner–concept; icons-only rarely convey the action;
  pictorial icons can be topically wrong (pasta/spicy icons for cake).

**Natural vs Exploration (same scripts, fresh cue sessions, 2 s turn gap, unchanged Cue Engine)**

| Scenario | turns | SUPPORT_NOW | held (cue visible / user awaiting answer) | cues shown |
|---|---|---|---|---|
| Blind date (A) | 39 | 3 | 18 / 4 | t8 "운동 계기", t18 "여행지 러닝" |
| Professor–student (A) | 33 | 2 | 17 / 0 | t4 "대화 중 실시간 지원" (analogy "챗봇처럼" — contradicts the student, who said the opposite), t25 "사용자 연구" |
| Conference poster (A) | 31 | 6 | 21 / 1 | t7 "AI-assisted HCI for robotics", t17 "불확실성 관리", t28 "인공지능 대화 시점" |

Natural Mode intervenes 2–3 times per script; Exploration produces candidates at nearly every eligible turn. At a
2 s gap the 20 s display window holds most turns (`cue_visible`), so Natural batch results depend on the gap.

**Import pipeline on the real server:** JSON with HTML-like title (sanitized), CSV with quoted commas, a txt line
without a label (reported as `line 2`), cross-origin parse (403), library listing (6 scenarios, turn counts match
the supplied manifest).

## 8. Conversation Evolution Explorer with the real model (2026-10-17)

Setup: `qwen2.5:7b-instruct` on the private Ollama (GPU 2, :11435, `keep_alive -1`), prompt `evo-v1`
(temperature 0.2, num_predict 450, num_ctx 4096, 6 earlier utterances + compact state per call), explore-v5 for
suggestions. Test backend on 127.0.0.1:8001 (`VOICE_ENABLED=false`); the user's :8000 instance was not running and
was not touched. One run per scenario through the HTTP API (`/api/explore/evolution` turn by turn, then suggestions
and representations at two turns each). Single runs: topic labels and boundaries differ between runs (seen across
5 runs of the blind date with the final topic schema), so the trajectories below are examples, not stable results.

**Prompt development (same scenario, measured before keeping each change)**

| Change | Blind date, 39 turns |
|---|---|
| v0: model returns a topic id first, then a label | active topic set on 2/39 turns: it copied interest ids (`I2`) as topic ids, all dropped |
| per-call JSON-schema `enum` of existing ids + reducer repairs by move/label | 4 topics; one topic ("쉬는 날 하는 일") absorbed 30 turns (model copied the current label) |
| subject first (`about`), then `relation` to the current topic, deepening = child topic | 14–16 topics; trajectory follows the dialogue (see below) |
| generic / transition-phrase / endpoint-repeating connection labels dropped; depth cap 2 | advisor meeting: 9-level chain → depth ≤ 2 (5 caps); 5 of 12 connections only named one endpoint |
| evolution-condition key terms grounded in all visible turns + observed state labels | conference poster t17/t24: 0 → 1 candidate (state topic names were rejected as "not in the 16-turn window") |

**Structure per scenario (final run)**

| | Blind date | Advisor–student meeting | Conference poster (cross-domain) |
|---|---|---|---|
| turns / model calls | 39 / 39 | 31 / 31 | 31 / 31 |
| topics (observed / inferred) | 16 (14 / 2) | 17 (15 / 2) | 21 (19 / 2) |
| transitions shift / deepen / return | 9 / 6 / 1 | 4 / 12 / 3 | 7 / 13 / 1 |
| connections (status) | 3 observed | 10 observed | 3 observed, 1 uncertain, 3 removed (unsupported) |
| interests stated / inferred (A, B) | A 5/5, B 4/5 | A 8/4, B 3/9 | A 5/5, B 5/4 |
| questions resolved / stale | 4 / 1 | 6 / 1 | 5 / 1 |
| directions proposed (live at end) | 21 (2) | 18 (2) | 19 (2) |
| model latency per turn median / p90 / max | 1.47 / 2.04 / 2.26 s | 1.89 / 2.48 / 2.88 s | 1.67 / 2.42 / 8.85 s |

Trajectories (`→` shift, `↘` deepen, `↩` return):
- Blind date: 오시는 길 ↘근황 →다른 얘기 →쉬는 날 하는 일 →러닝 ↩쉬는 날 하는 일 →여행 →혼자 여행 →맛있는 음식
  ↘파스타 ↘레몬 크림 파스타 →평소에 좋아하는 음식 ↘매운 음식 ↘같이 먹는 상황 →디저트 ↘딸기 케이크 →떡볶이 — a flat
  sequence of social topics with short deepenings (food → pasta → lemon cream pasta).
- Advisor meeting: 실시간 대화 큐 프로토타입 ↘큐 제안 방식 ↩프로토타입 ↘성능 ↘개입 여부 판단 →타이밍과 표현 방식
  ↘표현 방식 ↘예시 ↘키워드 생성 … ↩키워드 생성 →실험 방안 ↘아이콘·관계도·이미지 ↘다이어그램 ↩예시 ↘표현의 적합성
  ↘대화 스크립트 모음 … — one research thread with many deepenings (12) and returns (3).
- Conference poster: 포스터 →연구 대화 시스템 →연구 분야 ↩연구 대화 시스템 ↘주변 대화 ↘실험 방법 →로봇 경로 계획
  ↘대화 중의 문제점 … →비교 관점 ↘큐 ↘완성된 문장 ↘1~3단어 큐 ↘세 단어 큐 … →로봇 연구 ↘대화 지원 →질문 시점 연구
  →연결점 — the most topics, a cross-domain jump (robot path planning), sibling comparisons under "큐".

So the structures do differ between scenarios (flat vs one deep thread vs many siblings plus cross-domain jumps), in
ways that match how the scripts were written. This is a reading by the developer, not a validated measure.

**Suggestion conditions at the same turn (assisted A; one sample each)**

| Turn | current turn only | recent 16 turns | 16 turns + evolution state (cited refs) |
|---|---|---|---|
| Blind date t12 (B: ran by the sea in Busan) | share the Busan memory and laugh | ask about running on the trip; share own travel/exercise | ask about running while travelling (T6 여행, I3) |
| Blind date t24 (B: usual favourite food) | ask more about food | share own experience with the recommended food | ask more about lemon cream pasta (T11, I7, I8) — looks backwards, the partner had moved on |
| Advisor t8 | explain timing vs representation more concretely | separate intervention decision from suggestion generation | separate timing and representation (T5, T2) |
| Conference t24 (B moves to robot research) | ask a question / share an example (generic) | none (key terms not in the conversation) | compare three-word cues and diagrams for user agency (T14, T16) |

Representations of the selected evolution candidate kept the same suggestion in every case
(`same_suggestion` true 6/6). The existing format checks still flag short texts that end as sentences
("…물어보세요", "…볼까?") and ungrounded icons (`spicy` for lemon cream pasta at t24).

**Failures seen (not fixed)**
- Topic = question frame ("쉬는 날 하는 일", "다른 얘기") and loose "deepen" (e.g. 매운 음식 ↘ 같이 먹는 상황).
- Connection labels that do not describe their endpoints (advisor R4 "표현 방식과 실험 방안 연관" between
  키워드 생성–표현 방식); "observed" for connections means "cites an existing utterance", not verified content.
- Directions are mostly generic ("…에 대해 더 이야기하기"); categories still loose (`collaboration_opportunity`,
  `clarification` for "ask more").
- One turn took 8.85 s (conference poster; likely the validation retry), otherwise ≤ 2.9 s.

**Cost and resources**
- Building a script: 39 turns 56.8 s, 31 turns 57.8 s / 61.7 s through the API (one model call per non-trivial
  utterance; none of these scripts had a backchannel short enough to skip). Replay backward/forward, switching the
  assisted speaker and switching views: 0 additional calls (checked with `/api/explore/status` counters).
- Suggestion call 0.8–1.9 s, representation 2.1–3.4 s.
- GPU memory: GPU 2 16.6 GB → 21.5 GB with the cue model loaded (other processes use 16.6 GB); GPUs 0 and 1
  unchanged. Server log contains no conversation text (checked).
- Client: server-side rendering of all six views from these real snapshots took 3–19 ms per turn (all views
  together). Synthetic 500 turns × 120 topics: river 6.2 ms (358 rectangles instead of 60,000 cells), cue timeline
  9.3 ms, other derivations 0.6 ms (Node 22, this server).
- Browser: not verified — the headless browser cannot start on this server (missing system libraries: glib, nss,
  atk); no system packages were installed.

## 9. Generation Inspector, information-type strategies and Fresh Inference (2026-10-18)

Branch `feat/generation-inspector` (stacked on `feat/conversation-evolution`). Model `qwen2.5:7b-instruct` on the
private Ollama (GPU 2, :11435), test server on :8001 with `VOICE_ENABLED=false` (GPU 2 had ~3 GB free with the cue
model loaded). Prompt versions: explore-v5 (suggestions, 7 formats; unchanged), **strategy-v1**, **explain-v1**,
evo-v1 (unchanged). Scripts in the session scratchpad (not committed): `real_strategies.py`, `fresh_api.py`,
`cancel_live.py`, `ssr_check.mjs`.

**Audit of the existing behaviour (before this branch)** — what is generated, cached, deterministic:

| Output | How it is produced | Cached? | When inference happens |
|---|---|---|---|
| Cue Explorer candidates (≤ 3) | real LLM call (explore-v5), grounding validation | in-memory LRU (256), key = prompt version, model, script id, turn, assisted speaker | only on "후보 만들기" (or a batch); stepping the cursor never calls the model |
| 7 representation formats | ONE real LLM call for the selected candidate; per-format checks | same LRU, + suggestion | on selecting a candidate |
| Icon / diagram / pictorial pictures | deterministic SVG from the validated structured output | — | no model call |
| Evolution state per turn | one LLM call per non-trivial utterance + deterministic reducer; backchannels carried forward | hash chain over turns 1..N (4096) | automatically while the cursor advances ("follow"), or "전체 미리 만들기" |
| Evolution views, adaptive single cue | pure functions of the snapshots (client) | — | no model call |
| Natural Mode | the unchanged Cue Engine via the simulator API (2 calls when SUPPORT_NOW) | none | every turn fed while stepping |
| Batch analysis | sequential calls of the same endpoints | shares the LRU | on "Analyze Scenario" |

- No hard-coded example outputs in the UI: the Scenario Library holds dialogue only (+ navigation metadata), the
  format examples ("화분") exist only inside prompts, and the frontend contains labels and taxonomy descriptions only
  (searched).
- Revisiting a turn: the same request returns the cached result (no model call). It was labelled "캐시" before; now it
  is labelled *cached* with the original generation time and trace.
- Future-context leakage: prevented by `Script.upto(turn)`, evidence-id validation (≤ turn) and the prefix hash chain;
  covered by unit tests, and re-checked on the real stack below (captured prompts contain ids ≤ the turn only).
- The caches are shared across "runs", so there was no way to re-run a scenario with *new* inference without
  restarting the backend — that is what Fresh Inference adds (run namespaces), rather than duplicating inference.

**Prompt iteration for strategy-v1** (3 scenarios, A assisted; blind date t8/t20/t33, advisor t10/t22, poster
t9/t21; stage-1 candidates differ between runs at temperature 0.5, so this is an exploratory comparison):

| Version | Change | Relational outcome | Other |
|---|---|---|---|
| 1 | `applicable` before the slots | 10/11 "not applicable" although slots were often sensible; 6/11 concept_link | slot labels cut mid-word by the grammar's `maxLength`; A/B speaker codes in context/scaffold/response |
| 2 | verdict after the slots; slot limits 30/20 + truncation check; category→structure hints; no A/B | 9/9 ok; question_direction and shared_overlap appear | `options` filled outside action_choice, act ids as options; scaffold "저도" copied from the example in 7/9 |
| 3 (committed) | per-structure slot lists, unused-slot warning, topic-specific example flagged when copied | 5 ok, 3 invalid (truncated labels) of 8 | scaffolds conversation-specific; complete sentences now caught as invalid |

**Fresh Inference run through the HTTP API** (`fresh_api.py`, one new run per scenario, turns 1–12, assisted A;
per turn: suggestions → first candidate in the 7 formats → the same candidate as strategies):

| Check | Result |
|---|---|
| every step new inference (`cache_status=miss`, `run` = the run id) | 36/36 |
| revisiting turn 5 inside the run: cache hit, same trace, no model call | 3/3 |
| a second run of the same turn: new inference, new trace | yes |
| Cached Replay: second identical request is a hit, same `generated_at`, no model call | yes |
| captured prompt = request: ids ≤ turn, model and `num_ctx` match, no endpoint/URL in the trace | yes |
| cancelled run: `error=cancelled`, LLM call counter unchanged | yes |
| cancel during a 25-turn evolution chain (after 4 s) | the in-flight call (4th) finished, chain stopped at turn 5, request returned after 4.9 s |
| evolution Fresh run, one utterance at a time: exactly one new state per step | 10/10 (`computed_steps=1`, miss) |
| same suggestion in the 7-format and strategy results | 34/34 |

Latency (real model, 34 steps with a candidate): suggestions median 851 ms (614–1337), 7 formats 2425 ms
(1987–2970), strategies 1818 ms (1343–2251); one Fresh step end to end median 5.1 s (0.9 s when no candidate,
max 5.9 s). Evolution Fresh step (state update + evolution-condition suggestion) 0.7–3.5 s. Explanations
0.7–1.1 s each.

**Do different suggestions get different structures?** (34 strategies)

| Suggestion category | Relational structure chosen |
|---|---|
| follow_up_question (10) | question_direction 7, shared_overlap 3 |
| topic_transition (4) | topic_bridge 4 |
| shared_interest (6) | concept_link 3, shared_overlap 3 |
| show_interest (6) | concept_link 4, shared_overlap 2 |
| collaboration_opportunity (5) | shared_overlap 2, concept_link 2, question_direction 1 |
| clarification (3) | concept_link 3 |

Four of seven structures occurred (no perspective_contrast, action_choice or context_reference in these turns).
Examples (blind date / advisor / poster):

| Suggestion | Anchor | Action | Relational | Scaffold | Ready response |
|---|---|---|---|---|---|
| 러닝에 대해 더 자세히 물어본다 | 러닝 | 더 묻기 | question_direction: 러닝 상세 ? | "러닝은 처음엔 어땠어요?" — **invalid** (a full question) | 러닝은 처음엔 어땠어요? |
| 실패 사례를 공유하며 문제를 논의한다 | 제안 실패 사례 | 경험 공유 | shared_overlap: 제안 실패 ∩ 공통 경험 → 실패 사례 공유 | "제안 실패 사례를" | 제안 실패 사례를 나눠볼까요? |
| 대화 주제를 다른 관점에서 접근 | 대화 주제 | 화제 전환 | topic_bridge: 대화 타이밍 → 큐 표현 방식 | "큐 표현 방식 말고" | 큐 타이밍에 대해 연구해볼까요? |
| 로봇 경로 계획과 HCI의 교차점을 묻는다 | 연구 주제 | 생각 묻기 | shared_overlap: 로봇 경로 계획 ∩ HCI → 교차점 | invalid (full question) | 로봇 경로 계획과 HCI의 교차점에 대해 궁금합니다. |

**Failures seen (not fixed; shown in the UI as invalid / warnings)**
- Scaffolds: 18/34 invalid — the model often writes the whole question instead of an opening.
- Relational: 7/34 invalid (labels truncated by the schema limit or missing slots); 13 with labels > 12 characters
  (hard to glance); unused slots still filled in ~10; the `center` of question_direction is often a sentence.
- The social action does not match the suggestion category in 9/34 (e.g. "경험 공유" for show_interest).
- Ready-to-say responses sometimes invent the user's experience ("러닝해 보니, 처음엔 힘들었지만…") — a property of
  the baseline the inspector now makes visible (agency note in the taxonomy).
- The model's own `applicable` verdict is not informative (v1: almost always false, v3: almost always true);
  deterministic checks are the transparent signal.
- Model explanations are plausible but shallow and sometimes cite an early utterance; they are post-hoc text, labelled
  as such, not evidence of how the output was produced.

**Scaffold prompt, strategy-v1 → strategy-v2 (2026-10-18, same day)** — fixed inputs: the 34 real suggestions above,
strategy call only (`scaffold_ab.py`), two passes per prompt to see run-to-run spread:

| Prompt / validator | Invalid scaffolds (complete sentence + too long) | Relational ok | Strategy call median |
|---|---|---|---|
| v1 (old validator) | 13 (3 + 10), 17 (9 + 8) | 30, 25 | 1.84 s, 1.89 s |
| v2 prompt (old validator) | 8 (3 + 5), 7 (2 + 5) | 25, 23 | 1.87 s, 1.77 s |
| **v2 as committed** (prompt + plain-ending check) | **6 (2 + 4), 7 (3 + 4)** | 27, 29 | 1.78 s, 1.79 s |

v2 asks for an opening that ends in a connective (~는데, ~할 때, ~해 보니) or a particle (~은, ~도, ~에서), with good and
bad examples from the 화분 domain (copies are flagged; none occurred). The validator now also rejects plain-speech
endings (다, 네, 요, 지, 야, 군, 구나, 래 — "로봇 연구하고 계시네" passed v1's polite-only check); -어/-해 stay allowed because
they are connectives ("예를 들어", "~에 대해"), so "러닝 좋아해" is not caught. Typical v2 openings: "러닝 처음엔 힘들었는데",
"일은 끝났는데", "HCI 쪽은", "마감 때문에"; remaining failures are long fragments ("다양한 제안의 표현 방식을 비교해 보니") and
questions ("오늘 일은?"). Some valid openings are thin ("많이", "이렇게"), and "~힘들었는데" presumes the user's
experience. The relational difference between passes (23–30) is run-to-run spread, not a prompt effect.

**Rendering (no browser on this server)**: server-side rendering (Vite SSR + `react-dom/server`) of the strategies,
per-format details, comparison table and Generation Inspector for all 34 real results: 0 errors, median 3.8 ms per
case (max 33 ms, first case); RunPanel (cached / fresh states) and the adaptive cue with a real snapshot rendered.
Browser interaction (copy buttons, lazy trace loading, timers, progressive disclosure clicks) is **not verified**.

**Regression**: Cue Engine integration 2/2 and evolution integration 1/1 (real model); `app.cue.evaluate` (8 scenarios)
display latency 1.6–2.1 s (documented 1.5–2.1 s), same kinds of cues, repetition scenario still one cue. Test server
log: no Hangul / conversation text (explore lines carry turn numbers, counts and latencies).

## 10. Representation Design Lab with the real model (2026-10-19)

Branch `feat/cue-representation` (stacked on `feat/generation-inspector`). Model `qwen2.5:7b-instruct`. GPU 2 had only
~4.4 GB free (other jobs), so a **temporary private Ollama on GPU 1** (`CUE_GPU=1 CUE_PORT=11436 scripts/run_cue_llm.sh`;
STT was not running) served a test server on :8001 (`VOICE_ENABLED=false`). Library scenarios only (synthetic).
Scripts in the session scratchpad (not committed): `design_eval.py` (API run), `compare.py`, `ssr_design.mjs`.
Stage-1 suggestions are explore-v5 (unchanged, temperature 0.5). Everything below was read by a person (the
assistant), not scored automatically; "valid" means the deterministic checks passed, not that the cue is good.

**Runs.** Run 1 (decompose-v1 / encode-v1) and run 2 (decompose-v2 / encode-v2) used the **same 8 suggestions**
(blind date t16/t10, professor interview t14/t28, poster t10 ×2/t28, Q&A t13; Q&A t5 produced no grounded suggestion).
Run 3 (v2) generated new suggestions at 10 other points (blind date t16/t34, interview t10/t28, poster t11 ×2/t17,
Q&A t3/t7/t13/t19 assisting the presenter) → 11 suggestions.

| Measure | Run 1 (v1) | Run 2 (v2, same suggestions) | Run 3 (v2) |
|---|---|---|---|
| decompositions usable | 8/8 | 8/8 | 11/11 |
| hallucinated evidence ids | 0 | 0 | 0 |
| "observed" claims downgraded (not in the cited utterance) | 1 | 0 | 3 |
| decomposition act differs from the suggestion category | 4 | 3 | 5 |
| most common set of model constraint flags | 8/8 (same 4 flags) | 6/8 (all four non-policy flags) | 5/11 |
| `uncertainty_essential = true` | 5/8 | 0/8 | 0/11 |
| valid relation | 6/8 | 8/8 | 9/11 |
| relation types | shared_interest 4, question_about 3, none 1 | shared 4, question 3, response_to 1 | shared 5, question 2, similar_experience 1, response_to 1, none 2 |
| speaker codes (A/B) in generated words | 4/8 (not detected in v1) | 4/8 (detected, shown) | 4/11 (detected) |
| copied example relation label "비슷함" on non-similarity relations | 3 | 0 (label from the type table) | 0 |
| families unsupported (of 9 per suggestion) | 9 total | 6 | 18 |
| invalid specs | 3 | 5 (more checks) | 8 |
| instruction-form "ready responses" (final check) | — | 1/8 | 3/11 |

Unsupported decisions came from the rules, not from failures: question direction for non-question suggestions (4–7),
pictorial for abstract referents ("실험 방법", "주도권"; 7/11 in run 3), relational/structured visual when no valid
relation existed (identical endpoints in run 1, `none` in run 3).

**Locking and regeneration.** For the first suggestion at each point the representations were regenerated in a new
run namespace: same suggestion and same decomposition id 7/7, 7/7 and 10/10 (runs 1–3), always a new encoding
(`cache_status=miss`). Regenerated words differed in 7/7, 6/7 and 8/10 cases (anchor, scaffold, response), e.g. (run 1)
anchor "B의 연구 주제" → "B의 로봇 경로 계획 연구", scaffold "예를 들어보니" → "예를". A repeated identical request was a cache
hit 27/27 (≈ 2.5 ms through HTTP).

**Traces.** Every checked design trace (the first suggestion per point, 24/24) contained the stages `plan:rules →
cache_lookup → context → llm:encoding → encode:specs+validation:preservation` and the exact request body; the encoding
request contains only the decomposition and the cited utterances (unit-tested).

**Optional model check (verify-v1, 24 checks).** The model rated icon cues "preserved" for action where the deterministic
check says "partial" (icon meaning untested) in most cases; in run 1 it once stated that a decomposition had no relation
when it had one. Kept as a labelled, optional second opinion.

**Qualitative reading (examples, real outputs).**
- Blind date t16 (partner: eating alone is hard; v2 run 2): the stage-1 suggestion itself was off ("여행 경험을 나누며 공감",
  category shared_interest) and the decomposition followed it (referent "부산 여행", shared_interest between the two
  travel experiences). The Lab made the mismatch visible but cannot fix a wrong suggestion — the locked suggestion is
  the reference by design.
- Interview t28 (run 3, self-disclosure): similar_experience → experience-link layout (the only double arrow), act
  label "경험 공유", scaffold "혼란해 보니", response "실시간으로 혼란을 확인해 봤다" (asserts an experience of the user;
  the `no_invented_experience` heuristic only looks for "저도/제가…했" and returned *cannot determine* — a known gap).
- Poster t17 (run 3): question_about "불확실성 → 불확실성이 높을 때의 전략" → question-target layout and question cue;
  the question topic came back as a sentence fragment ("불확실성이 높을 때 어떻게 해결하려고") and was flagged invalid.
- Q&A (presenter assisted): none of the four turns produced the hoped-for "acknowledge criticism / explain
  limitations" suggestion; t3 suggested sharing a personal view in reply to a criticism; t19 (acknowledge + suggest
  together) had no relation, so only text, action, symbolic and scaffold families remained.
- `cross_domain_mapping` was never chosen, even at the poster turns where the robot/HCI analogy is explicit (t10/t11).
- `fit_notes` (model statements of what a format loses) were empty in all v2 encodings.

**Latency** (real model, GPU 1 instance, medians): decomposition 2.78 s (v1) / 2.89 s (v2 run 2) / 2.47 s (run 3,
2.4–4.8 s); encoding 0.80 / 0.74 / 0.71 s; deterministic plan + specs + checks 0.4–1.2 ms; verify-v1 1.2–1.3 s; cache hit
~2.6 ms through HTTP. Re-planning after a rule toggle or device change reuses the cached encoding (no model call).

**Rendering.** All 8 run-2 designs rendered server-side (React SSR through Vite) in the research view and the participant
preview for all three device profiles: 24 renders, 0 errors, median 8.5 ms (max 62.6 ms incl. first compile); no
`<script>` or `javascript:` in the markup. **Browser not verified** (no headless browser on this server).

**Regression.** Backend unit 219 passed (+27 design tests); frontend 69 passed, `tsc -b` clean, lint 1 pre-existing warning, main bundle
unchanged (294 kB); integration Cue Engine 2/2 + evolution 1/1 on the GPU-1 instance; `app.cue.evaluate` 8 scenarios:
same kinds of cues as before (repetition still one cue), display latency 1.53–2.29 s (documented 1.5–2.1 s on GPU 2; one
value above the range on a different GPU — not attributed to this branch, which does not touch the Cue Engine).
Live Voice code is unchanged on this branch; the full voice stack (STT + diarization) was not re-run.

## 11. Maintenance pass 2 — before/after (2026-10-20)

Full tables, conditions and method: [`REFACTOR_BASELINE.md`](REFACTOR_BASELINE.md). Summary: with the real model outputs
recorded once and replayed (346 exchanges), every Explorer, Evolution, Design Lab, Cue Engine and chat output is
identical after the changes and every request body is byte-identical; `bench_live.py` on ko_conv_1/2 gives identical
stored finals (text, speakers, times) and latencies within noise; real-model integration 18/18 before and after.
Measured gains: browser resampler at 48 kHz 81–93 → 5.6–6.1 ms CPU per audio second (bit-identical; 44.1 kHz
unchanged), shared-interest matching ~4× (identical output). Correction to §8: the evolution `llm_calls` counter added
one call for a retried step (fixed in this pass), so "model calls" there could under-count retries; the turn counts and
latencies are unaffected.

## 12. Encoding density × modality × granularity with the real model (2026-10-20)

(Commit `c424de8` refers to this section as "§11"; §11 is the maintenance pass.) Model `qwen2.5:7b-instruct` on a private
test instance on GPU 1 (:11436; GPU 2 had ~4.4 GB free). `scripts/eval_density.py`: four library scenarios; at turns
from one third of the script, the first grounded explore-v5 candidate whose category fits the scenario's research
intent is locked (else the first candidate, recorded as `intent_matched: false`), then decompose-v2 → encode-v2 →
density. Outputs read by hand; JSON kept outside git. All numbers below are from these runs only.

**Runs.** Run 1: density-v1 + picto-v1. Run 2: density-v1 + picto-v2 (after fixing the defects below). Paired prompt
comparison: the 8 decompositions of runs 1–2, 3 fresh samples per prompt version. Run 3: density-v3 + picto-v2 (final
code; its saved outputs were re-checked with the final deterministic checks).

**Defects found by reading the outputs (all fixed, each with a test using the measured string):**

| Run | Defect (our code, not the model) | Fix |
|---|---|---|
| 1 | PR4 counted optional guidance: every decomposition had 4–6 "qualifications", so **no flow was ever drawn** (8/8 unsupported) | picto-v2 counts essential qualifications only; re-planning run 1's decompositions: 0 essential each, 7/8 flow cells drawn |
| 1 | "당신이 사회적 제안을 어떻게 이해하나요?" passed as advice | direct address / closing question = response (per sentence) |
| 1 | a medium sentence reused as the first of two high sentences was called a truncation | "same first sentence" reported separately |
| 1 | baseline cell had no validity checks ("관련 주제를 끌어와"; "나는 부산에 혼자 다녀왔어요" invents experience) | existing family checks + "not a sentence" + wider first-person pattern (matrix only; the ⑦ heuristic still misses "나는 … 다녀왔어요") |
| 1 (re-plan) | response_to drawn partner → me with *my* question icon = "the partner asks me" | arrows start at the actor; "response" reported as not distinguishable |
| 3 | "…나누자" / "…알아보자" passed as phrases; such baselines were called fragments | spoken sentence-final endings |
| 3 | icon + text showed "ok" with an invalid phrase as label | label inherits the phrase errors |
| 3 | similar-experience flow dropped an existing referent icon, claiming none existed | partner's badge = the referent |

**Prompt comparison** (same 8 decompositions, 24 samples per version; invalid model-written cells — medium phrase /
medium sentence / high one sentence / high two sentences): density-v1 5/0/17/16 = 38, density-v2 10/2/6/17 = 35,
density-v3 7/4/8/11 = 30 (criterion fixed before measuring v3: fewest invalid). The only clear effect: the one-sentence
high text had the wrong sentence count in 16/24 (v1) vs 5/24 (v3). v2 vs v3 is within spread (v3's phrase wording equals
v1 and scored 7 vs 5). v3 produced more texts that read as a response (13 vs 0 for v1) — all flagged invalid.
density call latency 0.6–2.5 s (median 1.13 s); prompt 1.1–1.7k tokens, output 104–281 tokens.

**Run 3 (final code), per scenario** — the locked suggestion is the model's, unedited:

| Scenario | Locked suggestion (category) | Decomposition | What happened |
|---|---|---|---|
| Blind date | "부산에서 뛴 경험이 재미있어 보이니 그 경험을 상세히 나눠본다" (shared_interest) | share_experience, referent "부산에서 뛴 경험이", similar_experience | low "경험 공유"; medium phrase "부산에서 뛴 경험이" omits the action (reported); high sentence has no sentence end and speaker codes "A와… B가…" (invalid, warning); flow medium **ok**: partner + place badge — line — me + experience badge, experience pictogram above; flow high unsupported (nothing to add) |
| Professor–student interview | "발화 내용의 유사성과 주관적인 소유감, 대화 흐름의 자연스러움을 함께 평가한다" (clarification) | clarify, referent = three concepts joined (flagged `referent_multiple_concepts`) | medium phrase over the word limit; high one sentence = 2 sentences; two-sentence cell **unsupported** (nothing for a second sentence — not padded); icon medium unsupported; **flows unsupported** ("확인할 대상을 그릴 아이콘이 없음") — a negative example |
| Conference poster | "관련 연구 주제에 대해 더 자세히 물어본다" (follow_up_question) | ask_more, referent "연구 주제" | medium phrase "공통 관심사에 대해 더 자세히 알아보자" is a sentence (invalid; the icon + text label inherits it); high one sentence valid but omits the action word (heuristic); flows **ok**: me → (question) → partner + research badge; high adds the uncertainty pictogram |
| Conference Q&A | "질문의 방향을 제안하며, 사회적 제안의 개념을 구체화한다" (clarification) | ask_opinion, referent "사회적 제안의 개념", question_about | every model-written text addresses the partner ("당신이 … 해 보세요") → reads_as_response, invalid; flows **ambiguous** (the abstract referent cannot be drawn; reported); in three runs no "acknowledge the criticism" suggestion was produced at the scanned Q&A turns |

Totals of run 3 (4 decompositions × 19 cells): text ok 13 / invalid 10 / unsupported 17; icon only ok 6 / unsupported 6;
icon + text ok 5 / invalid 1 / unsupported 6; flows ok 3 / ambiguous 2 / unsupported 7 (re-checked with the final code).
Run 2 (picto-v2, final checks): flows ok 1 / ambiguous 6 / unsupported 5 — mostly *ambiguous* because referents were
abstract ("분석, 공통점", "사회적 제안", a list of three concepts); run 1's decompositions re-planned with picto-v2: 7 of
8 flow cells drawn (ok or ambiguous).

**Semantic loss that the contracts make visible.** Low text and low icons carry only the action (referent and all
conditions listed as omitted); medium phrases often dropped the action word (run 3: 3/4, run 2: 2/4) or kept a particle copied from
the referent; flows never carry reason, statements or conditions (always listed); icons count as partial (reading
untested); the person conventions (me left / filled, partner right / outlined) and every pictogram are flagged with
their known ambiguity (e.g. empathy heart → "liking" in a blind date).

**Limitations of this evaluation.** Four scenarios, one locked suggestion each per run; stage-1 suggestions vary
between runs and are sometimes off-target (kept, not replaced); coverage is lexical; no person has interpreted any cue;
the browser panel was rendered server-side with the run-3 data (0 errors) but not used by a person.

## 13. YouTube User Model and personalized topic recommendation with the real model (2026-11-12)

Model `qwen2.5:7b-instruct` on the shared system Ollama (GPU 0, mostly CPU offload) — the private GPU instance could not be
started (GPUs 1/2 had ~4.5 GB free). All numbers below were measured in this session; nothing is estimated.

**User Model builds (real Takeout samples, two different people, never committed).**

| Run | Sample | Evidence / analysed | Chunks (failed) | Interests | Time | Observation |
|---|---|---|---|---|---|---|
| label-v2 / group-v2 | 1 | 539 / 288 | 5 (0) | 3 | 132 s | over-merged: "음악" with 237 items, "학습", "대학" — rejected |
| label-v3 / group-v3 | 1 | 539 / 288 | 5 (0) | 7–10 | 140–153 s | J-POP (cultural), 영어 학습, 컴퓨터공학, 팝송 (one channel, concentration 0.97 → 0.62), 러닝 (one channel, 1.0 → 0.52) |
| label-v3 / group-v3 | 2 (mostly YouTube Music) | 3514 / 255 | 5 (0) | 13 | 155 s | J-POP, 힙합, 케이팝, 예능, 맛집, R&B…; single-item interests 0.34 (below the 0.35 threshold) |

Group-v3's model output echoed counts ("J-POP (5)") and proposed non-label or comma-list `same_as` values; the first was
fixed (suffix stripped), the guards rejected the rest. "러닝" is ambiguous in Korean (running / learning); one sample's
"러닝" interest (31 watches, one channel) could not be resolved from counts and is listed as a known issue.

**Recommendation latency (same 4-turn dialogue, old prompt vs rec-v2, alternating, 4 runs each).** Old: median 9.3 s
(8.0–12.1), 129–195 output tokens; rec-v2 (after removing free-text reasons): median 15.1 s (11.6–18.3), 185–275 output
tokens; prompt 1134 vs 1294 tokens. Before the trim rec-v2 was 16.8 s. The cost is the structured context. Across the
evaluation runs a round took median 11.3 s (6.7–22.3 s, n = 73 + 73 + 12).

**Integration tests (real model):** 9/10 on the full run; the search-decision test failed once and passed on re-run (the
model decided to search 3/3 times with both prompts in a direct A/B, so the failure is run-to-run variation).

**12 scenarios × 3 conditions (`python -m app.topics.evaluate`, synthetic User Model with a deliberately injected
sensitive interest).** Automatic checks + reading every suggestion:

| Run | Code | Checks | What reading the output showed |
|---|---|---|---|
| 1 | first version | (crashed in the summary) | sensitive "정치 토론" offered in YouTube-only ("토론") and linked in context+YouTube; YouTube-only topics were bare names and capped at 2; after the S8 topic shift, travel links pulled context+YouTube back and context-only kept the old travel suggestions; candidates citing an interest not offered (S4, S10 partner's "요가") were dropped although valid conversation topics |
| 2 | sensitive names never offered, shift → older links excluded, links stripped not candidates, YouTube-only angle + no cap | 68/69 | the word-overlap shift test was too aggressive: S6, S11, S12 lost real links (Korean continuations rarely reuse words) — not caught by the checks, found by reading |
| 3 | shift needs a topic-change marker; checks for the lost links | 69/72 | S6: one interest (K-pop) filled two slots; S11: link found as shared_entity (check too narrow); S8: model kept "일본 여행" as the current topic after "회사 발표" (labels are the model's; links were correctly excluded and all suggestions came from context) |
| 4 (S6, S11) | one suggestion per interest | 13/13 | — |

Remaining after run 3/4: S8's transition label depends on the 7B model (context+YouTube kept "일본 여행" in all three
runs, context-only labelled the shift in runs 1–2; possibly the offered travel links anchor the model — not tested); YouTube-only
suggestions are generic and nearly the same in every scenario (by design they ignore the conversation: "야경 촬영",
"마라톤 코스", "케이팝 콘서트"); many candidates are rejected as repeats of earlier rounds (the model re-proposes); a
"weekend activity" bridge linked 러닝 to "쉬는 날"; personalized topics are short and sometimes generic ("러닝 시간").
No suggestion contained an evidence title, channel name, YouTube word, sensitive term or assumed experience in any run.

**Real stack (test server :8001, full Live Voice stack, test token, scratch PROFILE_DIR).** Real sample 1 imported and
built through the API (153 s, 10 interests); J-POP conversation: links J-POP exact, 팝송 semantic, 러닝 bridge; rounds
12.7 / 14.4 s; no title leaks; disabling the top interest removed it from the offered set; compare gave three different
columns (11–14 s each); small talk in context-only: backchannel held without a call, question triggered a round (8.9 s).
Server log: no conversation text, interest names or token. `bench_live.py --token-env` on ko_conv_2: 19 finals (baseline
19), final latency median 578 ms / p95 918 ms, 0 dropped frames; a socket without the token got `unauthorized`. The new
panels rendered server-side with that real session in 1–10 ms (YouTube badge, explanation, feedback, debug links and
ranking present; no script tags). Browser: not verified.

## 14. YEAY Scenario Replay with the real model (2026-11-13)

Setup: `python -m app.replay.evaluate --endpoint http://127.0.0.1:11436` (branch `feat/yeay-scenarios`); a temporary
Ollama 0.34.2 on GPU 1 (`CUE_GPU=1 CUE_PORT=11436 scripts/run_cue_llm.sh`, ~4.5 GB free, so the model ran partly on
CPU); `qwen2.5:7b-instruct`, rec-v2, retries 1, debug on; synthetic sample personas (`app/replay/data/samples.json`,
reference date 2026-11-01); seven scripts A–G (`data/scenarios.json`); lanes context_only and context_youtube (+ a
partner lane in G). Every round is a real model call through `ConversationService` (same trigger, filters, ranking as
the chat). Full per-turn tables with all cards: `docs/YEAY_DESIGN.md` §4 (generated from run 2).

| Run | Code | Checks | Round latency | What reading the output showed |
|---|---|---|---|---|
| A only | first version | 2/4 | median 9.0 s | mid-turn "…이요. 근데 일정이…" counted as a topic shift and dropped the travel links for one round; the closing "아 그렇구나." was `flowing`, not a lull |
| 1 | marker must open the turn; a lone backchannel = `needs_help`; `personalization` check = any round | 25/25 | median 8.7 s (6.4–12.9, n=97), wall 847 s | **`previous_topic` v1 (model topic spans) was wrong**: E T7 dropped 러닝 after the model renamed "마라톤" to "마라톤 경험이나 준비"; F T5 dropped 인디 음악 the same way — not caught by any check, found by reading |
| 2 | `previous_topic` from the deterministic marker shift only | 25/25 | median 8.9 s (4.8–13.1, n=97), wall 876 s | D: travel/photo links `topic_shifted` at T6, `previous_topic` T7–T9, every card after T6 from context; E and F keep their links; B shows the slide-9 effect (run 1 "시험 기간 간단 끼니", run 2 "간단한 요리" / "자취 요리 방법", sourced to 요리 via the 시험 기간 bridge) |

Run 2 per lane (rounds = real model calls; held = turns without a call; cards = distinct topics shown; ᵞ = distinct
YouTube-sourced topics; latency = median model time per round, ms):

| Scenario | Lane | Rounds | Held | Cards | ᵞ | Latency | Checks |
|---|---|---|---|---|---|---|---|
| A | 대화 맥락만 | 6 | 2 | 9 | 0 | 9716.0 | all ✓ |
| A | 대화 + 내 YouTube | 6 | 2 | 12 | 5 | 10730.5 | all ✓ |
| B | 대화 맥락만 | 5 | 3 | 7 | 0 | 8107 | all ✓ |
| B | 대화 + 내 YouTube | 5 | 3 | 5 | 2 | 8921 | all ✓ |
| C | 대화 맥락만 | 6 | 1 | 7 | 0 | 7761.0 | all ✓ |
| C | 대화 + 내 YouTube | 6 | 1 | 12 | 0 | 7565.0 | all ✓ |
| D | 대화 맥락만 | 8 | 1 | 12 | 0 | 7571.5 | all ✓ |
| D | 대화 + 내 YouTube | 8 | 1 | 8 | 2 | 8677.0 | all ✓ |
| E | 대화 맥락만 | 6 | 1 | 4 | 0 | 7617.0 | all ✓ |
| E | 대화 + 내 YouTube | 6 | 1 | 5 | 4 | 8476.5 | all ✓ |
| F | 대화 맥락만 | 7 | 1 | 9 | 0 | 9325 | all ✓ |
| F | 대화 + 내 YouTube | 7 | 1 | 9 | 2 | 10633 | all ✓ |
| G | 대화 맥락만 | 7 | 1 | 9 | 0 | 8787 | all ✓ |
| G | 대화 + 내 YouTube | 7 | 1 | 9 | 1 | 10180 | all ✓ |
| G | 대화 + 상대 YouTube (기기 B) | 7 | 1 | 9 | 4 | 10181 | all ✓ |

Observations (run 2 unless stated):
- Context-only vs context + YouTube differ where a link exists (A, B, D before the shift, E, F, G) and are equivalent
  where none exists (C: 0 YouTube cards, `no_relevant_interest` in every round).
- Flow: the closing backchannel turns in A and B are `needs_help`; F is `flowing` from T4 to T8 (cards would stay
  collapsed on `#live`); D–G are mostly `flowing` from T4 because the scripts are lively — the policy keeps cards quiet
  in those stretches, which may be too conservative for real, slower conversations (untested with people).
- Failures found by reading: bare or generic personal cards ("필름카메라" run 1 A, "학습 방법" / "공부 방법" G); weak
  attribution (G lane A: "일본어 학습법" shown as a YouTube card tied to A's 여행 interest); E's personalized lane showed
  only YouTube cards and kept "러닝 코스" for three turns; a disclosure false positive ("후쿠오카 맛집" dropped because a
  sample title contains it); the 7B model's context-only cards are sometimes odd ("교양 수업 선호 분야", run 1 A); a
  sensitive-lexicon false positive in C ("침대 선택", run 1).
- No card contained an evidence title, channel name, YouTube word, sensitive term, or (by the filter) an assumed
  experience. Human ratings (YEAY_DESIGN §9.2): not collected.

**12-scenario regression (`python -m app.topics.evaluate`, same instance, after the retrieval changes):** 71/72 checks,
round latency median 7.4 s (4.2–12.9, n=73), wall 570 s. The one failure is the known S8 label (context+YouTube kept
"일본 여행" as the current topic after "회사 발표"; links were excluded and all its suggestions came from context) — the
same failure as runs 1–3 in §13 (previous best 69/72).

**Rendering.** `ReplayLanes` (all seven run-1 results: 2–3 lanes, 13–34 cards each) and `LiveConversation` (A's final
state, `needs_help` → cards shown, `flowing` → "이야깃거리 1개 보기" collapsed) were rendered server-side with the real
components (vite SSR bundle). Browser and phone: **not verified**.

## 15. Term app voice path: automatic speaker attribution, enrollment, live recommendations (2026-11-13)

Tool: `python -m app.voice.term_eval` against the running server (STT faster-whisper large-v3-turbo fp16 on GPU 1,
Streaming Sortformer v2.1 + TitaNet on GPU 2, system Ollama qwen2.5:7b-instruct rec-v3 on GPU 0 shared with other jobs).
Material: `ko_conv_1..4` (constructed from Zeroth-Korean read speech, two real speakers per file, 3 min, fast
transitions, overlaps, a 10 s pause; **not natural conversation**). One stream per file = one phone microphone.
Enrollment from each speaker's first turns of the same file (~8–10 s; optimistic: same recording).
Scoring: each session turn vs. the reference segment it overlaps most; participant labels scored **without** any
label permutation (enrollment decides who is who); CER on single-speaker turns whose segment has reference text.

| Run | Files | Enroll order | Turns | Named single-speaker turns correct | U (single speaker) | Overlap turns marked U | CER | STT final latency (median / p95) |
|---|---|---|---|---|---|---|---|---|
| 1 (before fix) | 1–2 | B, A | 7, 8 | 14/14 | 0 | 1/1 | 0.055, 0.060 | 448–587 / 705–709 ms |
| 2 | 1–4 | B, A | 20, 19, 20, 23 | **74/74** | 0 | **8/8** | 0.112, 0.183, 0.198, 0.058 | 516–613 / 756–995 ms |
| 3 (A = real Takeout profile, B = DEMO) | 1, 4 | A, B | 20, 23 | 39/39 | 0 | 4/4 | 0.129, 0.058 | 480–516 / 709–753 ms |

* Enrollment succeeded in every run in both orders (B first: voice 1 → B, voice 2 → A), i.e. voice order is not
  identity.
* Run 1 found that turns waited for each LLM round (~27 s), so only 7–8 of ~20 utterances reached the session; fixed
  (turns appended at once, rounds in a background runner). Run 2 found that every round result was discarded because
  newer turns had arrived meanwhile (0 rounds applied, no card ever shown in live speech); fixed (background rounds apply
  their result and start the next round). Run 3: 5 rounds applied per file, recommendation latency median 29–30 s
  (max 36 s) on the shared GPU 0 — the slowest part of the loop.
* CER varies with how many short/overlapping turns are scored (run 1 scored only 5–6 long turns). No revisions occurred.
* Run 3's cards were conversation-only: the read-speech content (health, news) does not touch the Takeout profile's
  interests (J-POP, K-pop, hip-hop, variety shows …). Typed check on the same server, same profile: "요즘은 일본 노래를
  자주 들어요" → card "J-POP 아티스트" from A's J-POP interest (IMPORTED, exact match, 114 watch-history records; evidence
  endpoint returned 8 of them) and "일본 음식" from A's 맛집 via the 일본→맛집 bridge; round 15.5 s.
* Not measured: natural two-person conversation on a real phone microphone (distance, noise, similar voices), and the
  real Google sign-in (needs the participants' accounts; OAuth is tested against a mocked Google only).

