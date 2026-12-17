# Testing

How to verify the system, what was run, and what is not verified. Labels: **automated** (in the test suites),
**real stack** (real models / GPU on this server, scripted), **manual** (a person did it), **not verified**.

## 1. How to run

```bash
cd ~/projects/termproj/cuetube/backend
.venv/bin/python -m pytest                                   # unit tests (mocked LLM / STT / diarization)
.venv/bin/python -m pytest -m integration -s                 # real Ollama + GPU STT + GPU diarization (read the cards)
PROFILE_OLLAMA_BASE_URL=http://127.0.0.1:11435 .venv/bin/python -m pytest -m integration -s -k interest_profiler
                                                             # interest profiler on qwen3:8b (LLM_MODEL=qwen3:8b scripts/run_llm.sh)
.venv/bin/python ../scripts/term_golden.py replay --out DIR  # recommendation path: byte-identical prompts + outputs
.venv/bin/python -m app.voice.term_eval data/diar_eval/ko_conv_1.wav --base http://127.0.0.1:8001 \
    --bind A=profile:<slot id> --bind B=profile:<slot id>    # real audio end to end on a running server
CUETUBE_TOKEN=... .venv/bin/python ../scripts/bench_live.py --token-env CUETUBE_TOKEN \
    --url ws://localhost:8001/api/voice/ws data/diar_eval/ko_conv_2.wav   # voice pipeline latency + resources
.venv/bin/python ../scripts/profile_eval.py build --takeout "<시청 기록.html>" --out DIR/s1.json --cache DIR/cache
.venv/bin/python ../scripts/profile_eval.py score DIR/*.json   # profile quality, counts only (DIR private, delete after)
.venv/bin/python ../scripts/profile_eval.py pairs DIR/s2.json  # why each flagged pair was flagged (no names printed)
.venv/bin/pip-audit -r requirements.lock

cd ../frontend && npm test && npx tsc -b && npm run lint && npm run build && npm audit
```

* `term_golden.py record --endpoint http://127.0.0.1:11434 --out DIR` records real model exchanges once (shared-session
  API: two synthetic test personas (`tests/fixtures/personas.json`) seeded into a temporary profile directory and
  bound as ordinary profiles, a fixed conversation turn by turn, personalization off/on, refresh, the session as phone /
  operator, the live-voice append + background path). `replay` answers only from that recording: a changed prompt is a
  hard failure; `--ignore-keys` lists response fields removed on purpose. Recordings stay out of git.
* `term_eval` plays one WAV at real time as one phone microphone, enrolls both voices (B first by default, so voice
  order is not identity), and scores every session turn against the reference without label permutation.
* Evaluation audio (`ko_conv_1..4`: Zeroth-Korean read speech, two real speakers per file, arranged as 3-minute
  conversations; public CC BY 4.0) is fetched by `scripts/fetch_diar_eval.py` / `scripts/fetch_voice_fixtures.py` into
  git-ignored folders. Nothing recorded from people in this project.
* Use a test server on another port (`CUETUBE_PORT=8001`) for real-stack checks; a second full stack does not fit
  next to a running one on GPU 1/2 of this server.

## 2. Test inventory

| Suite | Count | Covers |
|---|---|---|
| Backend unit (`pytest`) | 458 | profile-first session flow (`test_session_flow.py`, 7; §3p); budget reservation, profile-build cap, device pruning, unshown-turn sentences (§3o); common ground by meaning (`test_semantic_pairs.py`, 11: related pairs, usable interests only, unchanged without the model, cached per profile version, no partner name in prompts); typed-client contract (`test_client_schemas.py`, 19: `api/client.ts` field names / literal unions = Pydantic models); common ground / flow fit / bare interest names / card answers + study (`test_common_ground.py`, 10); interest profiler engine (55 ported from `feat/interest-profiler`: Takeout parsing KO/EN, period filter, aggregation, consolidation, identity, culture, chunked inference with a fake model; + local Ollama client, cancellation, upload: zip/NFD/English/errors), profile service (Takeout → profile, evidence provenance, minimal storage, cache, answers carried across rebuilds and renames, 숨기기, versions, schema 1→2 migration, cancel (operator cancel keeps the last version), deletion incl. a model call in flight during deletion (no cache / slot recreated), no description call for dropped clusters, unreadable files, size limit, no titles in logs), profile → recommendation end to end (aliases, rejected/hidden never in the prompt incl. roll-up members, revision recorded, no-profile fallback), sessions (active session, explicit new session, resume/end/archive/erase, history, restart restore from the database, monotonic version, read-only ended sessions), QR mobile join (expiry, reuse, invalid, rate limit, restart, schema-1 migration) + roles (every route walked for a mobile token, other session, operator view/stream refused) + revocation (API, event stream, voice socket), access token, limits, CORS, removed endpoints are gone + exact API surface, interest validation (stored, survives restart, rejected never in the prompt, model revision recorded), recommendation pipeline (prompt, retrieval per participant, ranking, provenance, trigger policy, personalization on/off), voice protocol/session/VAD/STT scheduler, diarization attribution + revisions, voice→session bridge (enrollment, U, revisions, slow rounds), profiles, OAuth (mocked Google: PKCE, minimal scope, refresh, quota, empty data, disconnect + erase, slot delete revokes, Google's revocation answer reported separately from local deletion, no tokens in app logs), duplicate handling (containment merges vs broad/narrow, taste nesting, roll-up member links, hidden nested taste), concurrent builds (same profile, exact counts, stop writes nothing), analysis reliability (a whole-list answer that does not fit is split instead of failing, persisted job with real stages and no names, restart reads as interrupted, a live conversation pauses the build between calls, cancel / failure keep the last profile with an error code, duplicate start refused, job endpoint operator-only), streamed model calls (heartbeat, one retry for short answers, cancel mid-stream) |
| Backend integration (`-m integration`) | 18 | 9 real Ollama (Korean multi-turn, topic shift, short context, repetition, prompt injection, LLM down, interest profiler build on qwen3:8b, personalization on/off) + 9 GPU (STT fixtures, diarization, a voice session closed before any audio) |
| Frontend (`npm test`) | 72 | conversation flow rows, readable diarizer reasons, profile-first pair and names (§3p), routes (no session in the URL), cards, stable card order, phone guide line, progress steps, Interest Universe geometry (fit / zoom / label placement / hit-tests / roll-up links), SSE parsing, reconnect, phone presentation policy, bounded transcript, auth (token gate), user-model view, analysis job wording (reading vs writing vs silent, live-conversation pause), Google revocation notice, mic capture, PCM, voice client |
| Golden replay | 25 model exchanges, 19 sections (re-recorded 2026-12-12 after rec-v5 / why-v4 on qwen3:8b, system Ollama, fixture personas as profiles) | recommendation path end to end with real model outputs |

## 3. Results of the 2026-11-19 GPU / Ollama audit and analysis benchmarks

**Environment (confirmed from processes, logs, `nvidia-smi`).** Three RTX 3090s, each with ~20 GB held by processes
outside this container (not visible to `fuser`), so free VRAM was ~2.7–3.0 GB on GPU 0, ~1.5–1.8 GB on GPU 1 and
~2.6–2.9 GB on GPU 2, and moved during the day. Our own GPU users: the :8000 voice stack (STT GPU 1, diarization
worker GPU 2, ~0.9 GB). The system Ollama (`ollama.service`) is pinned to GPU 0 by
`/etc/systemd/system/ollama.service.d/override.conf` (`CUDA_VISIBLE_DEVICES=0`, "Research Cue Phase 1"); :8000 sends
profile builds there because `PROFILE_OLLAMA_BASE_URL` is unset. Installed models: qwen3:8b (5.2 GB) and
qwen2.5:7b-instruct (4.7 GB) only; nothing loaded when idle (default 5 min keep-alive). Ollama log at load: "CUDA0 2690
MiB free … offloaded 8/37 layers", KV cache 928 MiB on CPU / 224 MiB on GPU.

**Benchmarks** (real sample 1, 858 events; fresh model-answer cache per run; one run at a time, nothing else calling
a model; qwen3:8b Q4_K_M, same prompts; resources sampled every 2 s):

| Config | Layers on GPU | Total | Calls | Generation | Prompt eval | Loads | Per call |
|---|---|---|---|---|---|---|---|
| A system Ollama, GPU 0 (current) | 8/37 | 526 s | 49 | 6,747 tok @ 14.0 tok/s (482 s, 92 %) | 34.8k tok @ 1,461 tok/s | 15 s | 10.7 s |
| B private, GPU 1+2, voice stack loaded | 9–10/37 | 558 s | 57 | 7,599 tok @ 14.9 | 38.6k @ 1,533 | 15 s | 9.8 s |
| E private, GPU 0+1+2 | 19–22/37 | **336 s** | 49 | 6,825 tok @ 23.1 | 34.8k @ 2,261 | 19 s | 6.8 s |
| F = E + flash attention + q8_0 KV + one num_ctx | 21/37 | 396 s | 55 | 7,339 tok @ 20.0 | 37.1k @ 2,208 | 8 s | 7.2 s |
| G = E + one num_ctx (8192) | 16/37 | 390 s | 42 | 6,171 tok @ 18.3 | 31.3k @ 991 | 9 s | 9.3 s |
| E, real sample 2 (23,520 events) | 11–17/37 | 1,485 s | 137 | 20,804 tok @ 15.9 (1,306 s, 88 %) | 113k @ 997 | 34 s | 10.8 s |

llama-server ran at ~1,500 % CPU in every configuration (GPU utilization median 0–5 %): the CPU-resident layers set
the speed. Time to first token ≈ load + prompt evaluation ≈ 0.5–1.1 s per call (prompts are 300–4,600 tokens).
*Not run:* GPU 1+2 with the voice stack stopped (needs the user's :8000 stopped); earlier the same day that setup had
34/37 layers on GPU and gave 91 s / 400 s (sample 1 / 2, §7) — it needs ~6.5 GB free on GPU 1+2, which was not
available now. *Not measured:* voice latency while analysing (the benchmark would have streamed audio into the user's
:8000; not done without approval).

**Quality.** All runs: evidence valid 100 %, grounded 81–93 %, 0–1 redundant pairs, 14–18 interests (sample 1); 40
for sample 2 (grounded 90 %). The same prompt at temperature 0 gives a different profile under a different GPU/CPU
split: only 31–79 % of interest names are shared between any two runs (categories agree for every shared one).
Configurations can only be compared on these aggregate metrics, and on them they are equivalent.

**Rejected after measurement.** One num_ctx for all short calls (to avoid runner reloads): reloads went 19 → 9 s but
the 8192-token KV cache left fewer layers on the GPU (16 vs 22) — slower. Flash attention + 8-bit KV: no more layers
fit at this free memory and generation was slower. Both kept off (`run_llm.sh` has `LLM_FLASH` / `LLM_KV` to re-test
when more VRAM is free).

**Model calls (why each exists, sample 2 numbers).** Candidates per 60-item chunk (12 calls, 37 % of output tokens:
the semantic grouping), whole-list call for a track that fits one call (music: 1 call, 3,705 tokens, 22 % of the time),
category per cluster (20) and person kind for creator clusters (16, the taxonomy step), description + rationale per
kept cluster (18, 21 % of tokens, shown in the evidence panel), topic support for lexically ungrounded topics (2),
aliases (34 × ~18 tokens) and same-entity checks (2) for identity merging, culture tagging per media interest (32).
None is a repeat: every call is cached by (schema, prompt, model) and a rebuild of unchanged data makes 0 calls
(45 ms, §4); unchanged clusters are cache hits after new data, changed candidate chunks are not. Merging stages
(e.g. category + description) would save prompt evaluation (< 10 % of the time) at a quality risk that needs its own
evaluation; not done. The time is in generated tokens on CPU-resident layers.

**Resource policy implemented and checked.** One analysis per model server across processes (advisory file lock keyed
by the endpoint: a second build waits as "queued"; automated test with two services). A recording that starts
mid-call drops the call at its next tokens and the model is unloaded until the recording ends (real Ollama: unload frees
1.9 / 0.75 / 1.8 GB on GPU 0 / 1 / 2 within 2 s; the next call reloads in ~10 s extra — 13.5 s vs 3.2 s warm); the
dropped call is asked again (automated test). Backend 342 passed; golden replay 19/19 identical.

## 3b. Results of the 2026-11-20 UI round (redesign, bilingual text, Interest Universe)

| Check | Result | Label |
|---|---|---|
| Frontend unit | 64 passed (+ `i18n`, `serverEn` (102 server sentences + 9 patterns, each key still in the backend source), bilingual label tables in `term/model`, `usermodel/view`, `job`) | automated |
| `tsc -b`, lint, production build, `npm audit` | clean; 1 pre-existing warning; ok (JS 430.5 kB / gzip 137.1 kB, CSS 58.0 kB); 0 | automated |
| Korean without English | source sweep: none in UI strings; left on purpose: `deviceLabel()` (stored device name = data), the default `참가자 N` profile name (editable data), the file name `시청 기록.html` | automated (grep) |
| Screens | 진행, 기록, 프로필 (board, Interest Universe, data & analysis), 기기, phone at 390 px, light and dark, synthetic profiles (`tests/universe_support.py` 41 interests + the fake-model profile), test server `:8001` with its own data, no page errors | headless Chromium |
| Real phone, real Mac browser, real profiles, live recording | **not verified** | — |

Later the same day (alignment pass + orbit chart): one content width and gutter for all four operator tabs (left edge
measured identical on 진행 / 기록 / 프로필 / 기기), a heading on 기록, status lines as single rows, section hints under their
headings; Interest Universe as an orbit chart (`tests/orbit.test.ts`, 3: every interest in its own sector and ring, no
two stars on top of each other, one satellite per record, sectors ordered with gaps and a 34-interest category under
60 % of the circle, ring names at the clearest angle). Frontend 67 passed; `tsc -b` clean; lint 1 pre-existing
warning. Screens re-checked at 1440 px and 390 px, light and dark (titles inside the canvas, labels not over titles).

Then (territory map, replacing the orbit chart): `tests/territory.test.ts` (3: the treemap fills the land exactly with
areas in proportion; every interest inside its own category tile and apart from the others; the same number of real
dots, each next to its own interest; the land belongs to the nearest interest, sea beyond the coast, label anchors and
extents per category). Frontend 67 passed (orbit tests removed with the orbit chart); `tsc -b` clean; lint 1
pre-existing warning. Screens at 1440 px and 390 px, light and dark, overview + a searched interest; real profiles
**not yet** viewed on it.

Backend and golden replay unchanged by this round (no backend file changed).

## 3r. Results of the 2026-12-17 round (foreign letters, one-line reasons, people's view, rename to CueTube)

Commits `0ad7ab2` (foreign letters), `6a7f0d6` (people's view, one-line reasons), then the rename and these docs.

| Check | Result | Label |
|---|---|---|
| Foreign letters (`tests/test_recommendation.py::test_any_script_other_than_hangul_or_latin_is_rejected`): Cyrillic, CJK, Thai, kana, Greek rejected by `clean_topic` and `format_ok`; Hangul + Latin + digits + jamo + accented Latin kept; the card "여행지에서 러ня" is dropped and the next one shown | passed | automated |
| Golden (`golden7`, recorded 2026-12-14 at `3dab7c5`) replayed after the fix | the one round that showed "여행지에서 러ня" (turn 8) now rejects it (`format`) and shows "오사카 여행 준비" / "사진 찍는 팁"; from there the prompts list other earlier suggestions, so 3 later exchanges are not in the recording (misses → those rounds fail as `llm_unavailable` in the replay). Everything before that round is identical (ids shift by one where the sections are numbered). Explained difference, not re-recorded | real data replay |
| Golden after the rename, against the replay just before it | identical except wall-clock timestamps in `progress` (ignored by the comparison) | real data replay |
| One-line reasons (`termModel.test.ts`): conversation (quoted turn, trimmed), both share, two interests meet, word just said + interest, private interest never named, lull | 77 passed (with the rename tests); tsc, lint (1 existing warning), build | automated |
| Rename compatibility: `TOPICFLOW_*` still configures the server and `CUETUBE_*` wins (`test_login.py`); `app.login` rewrites an old line under the new name; `topicflow.db` used while no `cuetube.db` exists; `scripts/move_from_topicflow.py` moves untracked files (`.env`, a venv with its symlink, data, node_modules), never overwrites, deletes only caches and empty folders, dry run changes nothing (`test_rename_move.py`); a browser token under `topicflow.*` moves to `cuetube.*` (`auth.test.ts`) | backend 475 passed (18 deselected) | automated |
| Screens: headless Chromium on a `:8001` test server started **with the old names** (`TOPICFLOW_PORT`, `TOPICFLOW_ACCESS_TOKEN`; synthetic personas, stand-in model, `VOICE_ENABLED=false`) and a browser holding only `topicflow.access_token` | server on 8001 with auth (401 without token); the browser stayed signed in and now holds only `cuetube.access_token`; page title "CueTube"; 진행 opens on 참가자 화면 (current topic + 3 cards with reasons, no side panel, transcript or round steps), 운영자 화면 shows everything and is remembered after a reload; phone cards show the reason line; 390 px no overflow; no page errors. Test server, its DB, profiles and token deleted | manual (headless, synthetic) |
| The move script on the user's `:8000` checkout; real people looking at the people's view | not verified (the user runs the update, SETUP.md §6-1) | not verified |

## 3q. Results of the 2026-12-14 midterm-feedback round (items 1–4 the user approved)

What changed (ARCHITECTURE §4 steps 4, 5, 8, 9 and §8): the phone's card display chosen with the session (주제 카드 /
키워드만 / 알림만), a common interest linked to the talk gets a card (`COMMON_RULES` + ranking slot), a lull with an empty
screen gets one fallback card without a model call (`topics/fallback.py`), and each round's stages and times are on the
진행 tab (`session.progress`).

| Check | Result | Label |
|---|---|---|
| Unit tests (`tests/test_midterm_feedback.py`, 7): slot moves a common card in only when it lost on score and passed every filter; `COMMON_RULES` only with a common interest offered; fallback order (same interest on both sides > bridged > most confident), never a private interest, icebreaker without personalization, no repeats; a lull with no card gets one card and no extra model call; progress stages and times, held turns, a dropped result ends as `dropped`; display chosen, remembered, stored, invalid value 422 | backend 470 passed (18 integration deselected) | automated |
| Frontend (`termModel.test.ts`, `presentation.test.ts`): source labels (대화에서 / A의 관심사 / 두 사람 공통 관심사 / 이어지는 관심사 / lull topic), round pipeline states and timers, notice rule of 알림만 | 75 passed; tsc, lint (1 existing warning in `useUserModel.ts`), build | automated |
| Golden, recommendation path: the old baseline (`6decd47`, golden6) replayed with `COMMON_RULES` switched off in-process | 0 misses; every card, state and phone / operator view identical; only the new debug trace key `common_slot` and the new response fields `display` / `progress` differ. So the ranking slot and the fallback changed nothing in that run | real data replay |
| Golden with the prompt change: re-recorded on system Ollama qwen3:8b (24 exchanges, 557 s), then replayed on the final tree | 0 misses, identical when `progress` (wall-clock timings) is ignored | real stack |
| Before / after on the real model (same synthetic personas and conversation; one recording each) | personalization-on rounds with a common interest offered: a common-interest card shown in 6 of 7 after (the 7th kept its shown cards: every candidate was a repeat); before, the same personas also got one in each of those rounds. Cards 20 → 19, interest cards 12 → 10: within run-to-run spread (noise). The slot never had to move a card up here. Not measured: a pair where the model ignores the common interest (the TA's case) | real stack, one run |
| Screens: headless Chromium on a `:8001` test server (synthetic personas with shareable interests, a stand-in model answering after 4 s, `VOICE_ENABLED=false`) | new-session dialog picker; 진행 tab pipeline while running ("2.5초 경과") and done (4.0 s / 4.0 s, "발화가 끝나고 카드가 뜨기까지 4.1초"); phone 알림만: notice "두 사람의 공통 관심사가 대화에 나왔어요", cards after a tap; 키워드만: topic words only; a lull with an empty screen: "여행의 매력" labelled "대화가 멈췄을 때 · 두 사람 공통 관심사", pipeline "모델 호출 없음"; 390 px: no overflow; no page errors; the server log has no Korean text. Test server, its DB, profiles and token deleted afterwards | manual (headless, synthetic) |
| Vibration of 알림만 on a real phone; the display styles with real people | not verified (no phone here; iOS Safari has no vibration API) | not verified |

## 3p. Results of the 2026-12-12 profile-first and review-fix round (commits `30bd894`–)

* **Review fixes** (independent review of `e06b269..feat/term-refactor`):
  * M1/M2 (`30bd894`): on the phone the pair list leaves out every row with a private interest on either side (it sent
    bridge labels built from them and "same" rows), a card linked to the partner's private interest carries no
    `partner_link`, and the reason prompt mentions a partner link only when the partner's interest is shareable.
    `test_shared` / `test_rationale` assertions fail on the previous commit. Golden: only reason requests changed (the
    personas' partner interests are private); baseline re-recorded (25 exchanges), replay identical since.
  * L1 (`bf2e0fb`): `debug` off by default (Settings, `.env.example`); tests set it on explicitly; `/api/docs` 404 by default.
  * Note (`c714334`): deleting a profile or its data clears the in-memory meaning-pair and text-vector caches.
  * M3 was covered by `3cdbd97` / `0e42078` (§3o). L2 (CLAUDE.md wording about authentication) is left to the user.
* **Profile first, then talk** (user decision 2026-12-12; tests `test_session_flow.py`, 7):
  * "새 세션" binds the pair bound most recently (`app_state` `last_pair`), also after a restart (second app on the same
    database); the pair can be changed or a side set to talk-only in the same step; an unknown slot is refused (404)
    before anything changes; one profile still starts; a deleted profile is not bound again.
  * Enrollment messages use the profile names ("AY님, 몇 초 동안 편하게 말해 주세요."); the duplicate-voice message names
    both causes and points to "다시 등록"; a heard voice can be named later (`POST …/voices/{1|2}`), which relabels its
    earlier `not_enrolled` turns; voice 1 is never assumed to be A; without diarization naming is refused.
  * All-`U` turns (nobody enrolled) still give a round with both profiles in the prompt (`pair_state` shared).
  * (Superseded 2026-12-13, see the model-per-session item in §16.) Changing the suggestion model mid-session used to
    start one round with the new model.
  * Frontend tests (70): starting pair (remembered, else first two analysed, one profile), names and "A·AY" tags,
    unassigned voices, the phone guide no longer asks for enrollment first.
* **Browser check** (headless Chromium 1440×900 and 390×844, test server `:8001` with its own `PROFILE_DIR` /
  `SESSION_DB_PATH`, `VOICE_ENABLED=false`, no Claude key, two synthetic profiles named "AY" and "YE"; typed turns via the
  API): first "새 세션" dialog preselects AY / YE; the new session opens as "대화 준비 완료" with both bound and named; the
  transcript shows "A·YE / B·AY" after a swap; the next dialog preselects the swapped pair; the phone shows "A·YE 관심사
  사용" chips and named turns, no interest names. No page errors, no horizontal overflow, server log without Korean
  text. Screenshots read. **Not covered in the browser**: the voice naming buttons and enrollment (no microphone / GPU
  on the test server; unit-tested), the model-change round (no Claude used; unit-tested).
* Results: backend 458 passed, frontend 70 passed, `tsc -b` / build OK, lint: the one existing warning, golden replay
  identical against the re-recorded baseline.
* **Second review of `af1bcc4..b00b520`** (independent; M1 / M2 / M3, the new routes, the reservation, pruning, debug
  default and cache clearing confirmed): one more path of M2: the suggestion prompt gave the bridge label of a link to
  the partner's **private** interest (`"bridge": "여행지 러닝"`), and a topic reaches the phone as written. The prompt now
  gives the kind of link only (`{"kind": "bridge"}`) and the label only when the partner's interest is shareable
  (`test_common_ground.py`, fails on the previous commit). Golden: the personas' partner interests are private, so the
  suggestion prompts with a bridge changed; baseline re-recorded on qwen3:8b (26 exchanges, 590 s), replay identical;
  the phone view in it has no bridge label. Backend 459 passed. Retries and repeated
  model changes: recorded in §16 (bounded, not changed).
* **Unused-code removal** (`bc61b0f`, `b05e956`; ARCHITECTURE §8): tools vulture 2.14 and pyflakes 3.4.0 (scratch venv,
  not in the project venv), an export scan of `frontend/src`, `tsc` with noUnusedLocals / noUnusedParameters, a CSS
  class scan, a route-vs-client scan, a settings / `.env.example` key scan, a fixture and script reference scan. After
  removal: backend 458 passed (integration tests still collect: 18), golden replay identical, pyflakes clean;
  frontend 70 passed, tsc / lint (one existing warning) / build OK. No dependency was unused, so nothing was re-locked;
  pip-audit / npm audit as in §3o.

## 3o. Results of the 2026-12-12 robustness round and the simulated study (commits `3cdbd97`–)

* **Budget reservation** (`3cdbd97`, item c): every Claude call reserves its worst case (prompt ≤ 2 tokens per
  character + 200, plus `max_tokens` out, priced) in `SpendLedger` before it starts; the reservation is released after
  the charge or the failure. Tests: a call that could pass the cap does not start (local fallback); 4 parallel calls
  against a cap of 2 worst cases start only 2; a failed call gives its reservation back; the profile build's parallel
  calls reserve too. The 4 new tests fail on the previous commit. **Automatically tested** (fakes); no real Claude call.
* **Profile-build cap** (`0e42078`, item b): `CUETUBE_CLAUDE_PROFILE_MAX_TOKENS` (default 8192, 1024–64000; was a
  fixed 16,000). Sized from the longest measured answer (25-interest whole-track list, ~7.2k characters / ~4.1k qwen
  tokens, §3). An answer cut at the cap (`stop_reason` max_tokens) fails as `OutputCapped`; when even the smallest call
  is cut the job ends `output_capped` and the stored model and its versions are unchanged (tested). **Automatically
  tested**; the cap was not hit with real Claude.
* **Device housekeeping** (`4ef5042`, item e): erasing a session deletes its device rows; expired / revoked phone and
  login rows and expired join tokens are deleted after `DEVICE_RETENTION_DAYS` (30), at start and at each operator
  login. Test: with a fake clock, rows 1 day past the window are deleted (2), a live login stays and still verifies.
* **Reasons about turns that did not happen** (`00a3076`, item d): counted with the "다음 발화" rewording (the old
  clean-up's marker for a turn token that was not offered): golden recording of 2026-12-12 with why-v3: 2 in 21
  reasons; re-recorded with why-v4: 0 in 25; simulated study below, why-v4: 0 in 272 reasons. Still, a sentence that
  cites a turn token not offered is now dropped instead of reworded (test). Golden replay identical.
* **Reason call overlap** (item a, not changed): `$SP/overlap_bench.py` (scratch): the golden 6-turn context's
  suggestion request and reason request, recorded once, sent to the system Ollama (qwen3:8b, `think: false`) 3 times
  serial and 3 times at once. Cycle: serial median 39.9 s (suggestion 18.2 s), overlapped 38.8 s, but the suggestion
  then took 38.8 s (it waited behind the reason; the service has no `OLLAMA_NUM_PARALLEL`). Within noise, and the next
  cards would come later, so the round stays serial (§16).
* **Audits** (item f): `pip-audit -r requirements.lock`: no known vulnerabilities; `pip check`: OK; `npm audit`:
  0 vulnerabilities.
* **Voice path on ko_conv_1–4** (addition 2): **skipped**: GPUs 0/1/2 at 23.2 / 22.4 / 21.3 GB of 24 GB used by other
  jobs (`nvidia-smi`, 2026-12-12); nothing was evicted.
* **Simulated two-person study** (`scripts/study_sim.py`; a **simulation with proxy measures, not a user study**): the
  real recommendation path (`ConversationService`, trigger policy, ranking, reasons why-v4) on qwen3:8b (system
  Ollama), dialogues replayed turn by turn (first 10 turns): the Korean golden dialogue, Topical-Chat `test_freq`
  conversations 1–3 (sorted ids; English; agent_1 = A), and the ko_conv_1–2 transcripts (Zeroth read-news sentences,
  not real dialogue). Conditions: `context_only` once per dialogue; `context_youtube` with three synthetic profile
  pairs: `personas` (test personas, common ground by the bridge table), `related` (common ground only by meaning),
  `none` (no common ground). 24 runs, 208 rounds, ~100 min.

  | condition / pair | rounds (ok) | rounds with an interest link | cards | interest cards | on-flow ≥ 0.45 | next-turn sim. median | reasons citing an unshown turn |
  |---|---|---|---|---|---|---|---|
  | context_only | 52 (46) | 0 | 66 | 0 | 0.25 | 0.30 | 0/66 |
  | context_youtube / personas | 52 (44) | 19 | 70 | 17 | 0.24 | 0.28 | 0/70 |
  | context_youtube / related | 52 (41) | 14 | 67 | 7 | 0.24 | 0.28 | 0/67 |
  | context_youtube / none | 52 (41) | 6 | 69 | 0 | 0.20 | 0.27 | 0/69 |

  On-flow = cosine similarity (MiniLM) of the card topic to the best of the next 1–3 real turns, a proxy for "이 얘기
  했어요"; it is low everywhere because the replayed people did not see the cards. By dialogue set (share ≥ 0.45, all
  context_youtube pairs vs context_only): golden 0.44 vs 0.56, Topical-Chat 0.21 vs 0.29, ko_conv 0.04 vs 0.00. Interest
  cards 0.29 vs conversation cards 0.22 (17 vs 165 cards; too few to compare). Rejections are mostly `repeat` (358 of
  397): the model offers the same topics again and the previous cards stay (new cards per round 0.94–1.17), as in
  §3n's live check. With no common ground the interest links are found (6 rounds) but no interest card is made: the
  no-common-ground rules hold. **Open**: all 36 `skipped` rounds are ko_conv rounds (context_only 6 of 14,
  context_youtube 30 of 42); in each the model returned no candidate at all (empty ranking; errors would be `error`). Why it
  declines more often with an interest block on read-news sentences is not known (not investigated further). Not judged by an LLM (the optional local judge was not run).
* Results: backend 448 passed, frontend 68 passed (unchanged), golden replay identical after every commit.
* **Same simulation with the two consented real samples** (`scripts/youtube_sample`; profiles built with the local
  model only, nothing left the server, scratch copies deleted afterwards; **counts only**, no names): build 557 s
  (858 kept views → 16 interests) and 2,463 s (23,520 kept → 34 interests). Pair: 1 same interest, 334 category pairs, no
  meaning pair → `shared`. Same 6 dialogues: 52 rounds (39 ok; the 13 others are ko_conv rounds where the model returned
  no candidate), 18 with an interest link, 59 cards, 3 interest cards, on-flow ≥ 0.45 0.26 (median 0.27), rejections
  `repeat` 77 / `off_flow` 5 / `format` 5 / `lower_rank` 1, reasons citing an unshown turn 0/59. Cards were not read.

## 3n. Results of the 2026-12-12 common-ground-by-meaning round (commits `74ec40c`–)

* **Privacy fix** (`74ec40c`): a card built on a shareable interest carried `provenance.partner_link` with the partner's
  interest name (and the bridge label built from it) even when that interest was private; the phone showed "B의 '여행'와
  연결돼요". The phone now gets the kind of link only. **automated** (`test_shared.py`, failed before the fix; frontend
  wording test).
* **Meaning pairs** (`chat/participants.pair_connections` kind `related`, `topics/semantic.related_pairs`). Rule: each
  interest is embedded as three short Korean first-person sentences (averaged); the pair score is the cosine similarity
  minus the mean of both interests' **baseline** (their mean similarity to the 5 closest of 36 generic interests,
  `semantic.PAIR_POOL`); accepted when the two are each other's best by score with a gap ≥ 0.05 to the runner-up on both
  sides, score ≥ 0.05 and cosine ≥ 0.45; ≥ 3 usable interests per side. Synthetic, hand-labelled
  `tests/fixtures/semantic_pairs.json` (`scripts/pair_eval.py`; 18 profile pairs of 3–5 interests, Korean, English and
  mixed):

  | Half | Accepted | Correct | Precision | Recall | Pairs without common ground made "shared" |
  |---|---|---|---|---|---|
  | dev (rule chosen here) | 6 | 6 | 1.00 | 0.75 | 0/2 |
  | test (held out) | 4 | 4 | 1.00 | 0.50 | 0/3 |
  | live (the two pairs of the first real-model check, added after it) | 1 | 1 | 1.00 | 1.00 | 0/1 |

  How the rule was found (all automated, real embedding model): bare names / "name. related" texts gave unrelated short
  Korean names up to 0.86 (축구 하이라이트 / 한국 드라마 리뷰) and "X/Y/Z" fine labels up to 0.97, so neither is used; the
  sentence template raised the AUC over all pairs from 0.85 to 0.93 (chosen on all 16 cases, so the held-out row is
  slightly optimistic). A first rule (cosine ≥ 0.50, margin ≥ 0.15 over the medians, gap ≥ 0.10) scored dev 1.00 / 0.88
  and test 0.80 / 0.50, but in the **first real-model check it paired 메이크업 튜토리얼 with 파이썬 프로그래밍 (0.64)** in a
  profile pair meant to have nothing in common, which made the pair "shared": an interest that is close to everything
  (a hub) beat the median and runner-up checks in a 3-interest profile. The baseline correction removes that (score
  −0.01); the best unrelated pair of the set now scores 0.03, every accepted related pair ≥ 0.055; the same results
  for baselines over the 3 or 8 closest pool interests. Missed (recall): 고양이 / 강아지 훈련, 홈카페 / 베이킹, 사진 / 영상 편집,
  e스포츠 / RPG 공략, 영화 리뷰 / 넷플릭스 드라마, 헬스 / 홈트레이닝.
* Cost: embedding one profile takes ~1.2 s for 41 interests and ~0.35 s for 15 (2 CPU threads, warm model; 3 sentences
  per interest), matching < 1 ms. Done once per profile version in a worker thread at the start of a round
  (`PairSource.prepare`), cached by ids, names and related topics; screens and the event stream read only the cache, so
  nothing waits for the model on the event loop. Added time per later round: one cache lookup. **automated**.
* Tests: `tests/test_semantic_pairs.py` (11, fake embedder): the rule (hub baseline, runner-up gap, floors, small profiles); a related pair is `shared` and marked `related` with its
  similarity; unrelated profiles stay `none`; without the model the connections are unchanged; rejected / hidden /
  low-confidence interests are not paired; profiles with < 3 usable interests get none; listed bridges win; computed once
  per profile version; screens do not compute; the suggestion prompt says `{"kind": "related"}` without the partner's
  interest name; the reason prompt says "같은 관심사는 없음; 상대의 다른 관심사와 이어짐" without it; operator provenance
  names it.
* Golden replay (with the embedding model on): 0 differing sections, 0 misses: the fixture personas have no related pair
  (their common ground is already same / bridge).
* **Real-model check** (qwen3:8b on the system Ollama, `think: false`; reasons why-v4; two synthetic profile pairs of 3
  interests each; the same 5-turn Korean talk about weekend outdoor plans, rounds as the trigger policy runs them plus
  one forced refresh): **manually read**.
  * Related, not in the bridge table (A 캠핑 · K-pop · 경제 뉴스, B 등산 · 파이썬 · 메이크업): pair `캠핑 ↔ 등산` related
    (0.68), state `shared` (before: `none`). Cards built on B's 등산 with the related partner link: 산행 계획, 산행 장소, 등산
    장소, 가을 자연 경관, 야간 산행 (first run); none claims that A also likes 등산; reasons cite 등산 and its channel only.
    The last forced refresh had only repeats left (`repeat` rejections) and showed a conversation card (야간 별 관측).
  * Unrelated (A K-pop · 메이크업 · 드라마, B 파이썬 · 우주 다큐 · 바다낚시): with the first rule `메이크업 ↔ 파이썬` was
    paired (0.64) and the pair counted as `shared`: a real error, fixed by the baseline correction above. Rerun: state
    `none`, no related pair, the no-common-ground rules on; card from the talk (가을 경치 좋은 장소).
  * Pair computation: 1.9–2.6 s the first time for these profiles in the worker thread (includes the generic pool the
    first time), 0.1 ms cached; rounds 31–37 s as before.
* Results: backend 441 passed, frontend 68 passed, `tsc -b` / build OK, lint: the one existing warning.

## 3m. Results of the 2026-12-12 evaluation-driven round (quality, latency, security; commits `c9f12d2`–)

Every model check used synthetic data only (`tests/fixtures/personas.json`, `tests/universe_support`, hand-written
Korean turns), in-process or on scratch copies; no test server was needed, nothing under `backend/data/` was read.

**Security** (review of the changes since 2026-11-30 + audits):

| Check | Result | Label |
|---|---|---|
| `pip-audit` (`requirements.lock`) | 30 advisories in `filelock 4.2.1` (local-account attacks on lock files) → `4.3.3` (`c9f12d2`): no known vulnerabilities; `pip check` clean | automated |
| `npm audit` | 0 | automated |
| Login rate limit under parallel requests (`7ec8139`) | before: 25 parallel wrong logins all reached the password check (the attempt was recorded after it); now an attempt is reserved first: 10 checks, 10 × 401, 15 × 429; a success gives its attempt back | automated (`test_login.py`, fails on the old code) |
| Claude spend ledger (`6e27d7b`) | `SpendLedger.add` was read-modify-write without a lock: parallel charges could be lost (test: 4 threads × 20 charges); now locked | automated (fails on the old code) |
| Non-finite settings (`6e27d7b`) | `CUETUBE_CLAUDE_DAILY_BUDGET_USD=nan` disabled the budget check (every comparison false); `config._float` now refuses nan / inf | automated |
| Logs, mobile-token route walk, scrypt + constant-time compare, erase completeness, frontend auth | no finding | review (read-only) |

**Recommendation quality on real model output:**

* Cut topics (`3de7644`): `fit_to_schema` cut over-long strings mid-word; now back to the last space in the second half
  of the limit, trailing `,·-` removed. **automated** (`test_long_strings_are_cut_at_a_word_boundary`).
* Reasons over-claiming the partner (`2d828e5`, why-v4): the prompt asked to mention the partner's connected interest,
  and its example used '여러 날' and was copied. why-v4 states per interest whether the partner has the same one
  ("상대(B)에게도 같은 관심사가 있음" / "같은 관심사는 없음; 상대의 다른 관심사와 이어짐", without naming the partner's
  interest), gives day counts exactly, and moves the example to another domain. Reason calls live, suggestion calls
  replayed from the golden recording, 13 interest cards per pass, counted by script and read:

  | Model | Prompt | Partner over-claims | "여러 날" with 1-day evidence | Example copied | Output tokens / time |
  |---|---|---|---|---|---|
  | qwen3:8b (2 passes each) | why-v3 | 5, 7 | 11, 11 | 4, 6 | ~285 / ~21.5 s |
  | qwen3:8b (2 passes each) | why-v4 | 0, 0 | 0, 0 | 0, 0 | ~285 / ~21.5 s |
  | Claude Haiku 5.5 (1 run each) | why-v3 → v4 | 6/9 → 0/7 | 1 → 0 | — | median 436 → 368 |

  Every interest card still cites its interest and evidence tokens. **automated count + manually read.**
  Seen but not changed: an occasional invented future turn ("이어 다음 발화") in a reason (§16).
* Flow fit (`off_flow`, threshold 0.30): 8 synthetic scenarios × 3 on-flow + 3 stale topics. On-flow similarity min
  0.31 / median 0.64, stale median 0.22 / max 0.45. At 0.30: 24/24 on-flow kept, 19/24 stale dropped; at 0.35: 21/24
  kept, 19/24 dropped. **Kept at 0.30** (a higher value loses on-flow topics without dropping more stale ones).
* Ollama integration suite (`-m integration tests/test_integration_ollama.py -s`, qwen3:8b, system Ollama): 9 passed in
  853 s (rounds 15–24 s; profiler build 9 calls, 134 s); printed cards read and sensible. **automated + read.**
  GPU STT / diarization suites **not run** (GPU 1 and 2 full with another account's stack).

**Latency / cost** (golden recording, 23 qwen3:8b exchanges, before the change):

* Suggestion call: median prompt 2,293 tokens evaluated in 0.8 s, 409 output tokens, 34.4 s; ~97 % of the time is
  generation at ~12 tokens/s; no hidden thinking (`think: false`). At least 11 % of the output tokens were the
  newline + indent of pretty-printed JSON. Reason call: median ~22.6 s.
* rec-v5 (`aa76506`): the prompt asks for the JSON on one line. A/B, two runs each on the golden dialogue: median output
  409 / 409 → 296 / 291 tokens, median call 34.4 / 33.5 → 25.3 / 24.0 s, total suggestion time 431 / 420 → 342 / 326 s;
  cards shown 14 / 16 → 15 / 16, candidates kept 14 / 15 → 12 / 14, same rejection mix (within run-to-run spread).
  **automated** (timings from Ollama's own counters).
* Embedding (`topics/semantic.py`): 1.11 s over the whole golden conversation (~0.1 s per round), 84 % cache hits,
  3.39 s one-time load. Not changed.
* Claude Haiku 5.5 with rec-v5 + why-v4 (synthetic 9-turn talk, effort low): 8 rounds, 14 calls, 0 fallbacks, median
  3,232 input / 398 output tokens per call, $0.0078. Claude spend this round in total: **$0.0222** (three runs, each
  with a $0.05 budget in a temporary database). **manually verified.**

**Golden recording redone** after rec-v5 / why-v4 (system Ollama, qwen3:8b): 25 exchanges, 19 sections, 531 s (637 s for
the previous recording); suggestion median 313 output tokens / 25.5 s, reason median 193 / 14.4 s. Replay on HEAD: 0
differing sections, 0 misses. It replaces the recording of §3l as the reference (kept outside git).

Results: backend 430 passed (+5), frontend 68 passed (unchanged), `tsc -b` / build OK.

## 3l. Results of the 2026-12-12 refactor round 2 and the Claude answer-limit fix (commits `fd7a6f0`–)

* Golden recording redone (`term_golden.py record --endpoint http://127.0.0.1:11434`, qwen3:8b on the system Ollama,
  23 exchanges, 19 sections, 637 s): the 2026-11-19 recording predated the 2026-11-30 fields (pair state, card
  condition / feedback, flow fit). Replaying it on the committed code and on each change of this round: 0 differing
  sections, 0 misses, `replay.json` byte-identical before and after. Recording kept outside git (scratch directory).
* Frontend splits (code moved unchanged, compared line by line): `Dashboard.tsx` 469 → 149 lines (+ `Overview.tsx`,
  `LiveConversation.tsx`, `DevicesPanel.tsx`), `PhoneApp.tsx` 362 → 55 (+ `PhoneJoin.tsx`, `PhoneLive.tsx`).
* Backend: `chat/routes.add_mobile_routes` (QR join, `/api/mobile/*`, `/api/devices*`) split out of `add_shared_routes`
  (route order and generated OpenAPI byte-identical); `rank.clean_topic` reuses `text.clean_topic` (rank keeps its
  Thai check); `recommend()` split into `_read_analysis` / `_pick`; `append_turn` / `add_turn` share `_push_turn`.
* **Fix** (`caeedda`): Claude Haiku suggestion rounds failed with `llm_invalid_output` from about the 4th turn (seen on
  a test server with synthetic data). Cause confirmed: `strict_schema()` removes `maxItems` / `maxLength` from the
  schema Claude gets (17 constraints in `LLMOutput`, 6 in `LLMReasons`), while the answer is still validated against them;
  Ollama's grammar enforces them, so local rounds never failed. `ClaudeClient` now cuts lists / strings to those limits
  (`llm_router.fit_to_schema`); a validation failure logs the failing field paths and error types only
  (`llm_invalid_fields`). The profiler's Claude path has no such limits. **automated**: an over-limit answer
  (6 entities, a 60-character topic, 6 candidates) is trimmed and the round succeeds, and the test fails without the fix;
  in-limit answers unchanged. **manually verified** (2026-12-12, real API, the key in `backend/.env`; the round-2
  session had looked for another variable name): a synthetic 8-turn Korean talk (Busan trip, running, film camera,
  food; no profiles), Claude Haiku 5.5, effort low, one round at each of turns 4–8 plus the reasons of the last
  round: 5/5 rounds `ok` with 2–3 cards and no fallback, reasons 2 of 2, 6 calls $0.0046.
* Results: backend 425 passed, frontend 68 passed, `tsc -b` / build OK, lint: the one existing warning.

## 3k. Results of the 2026-12-12 refactor round (no behaviour change; commits `15b190d`–)

* `UserModelView.tsx` (587 lines) split into the page (header, tabs; 155) and its panels `InterestBoard.tsx`,
  `InterestDetail.tsx`, `ProfileData.tsx`, `ProfileVersions.tsx` + `profileShared.ts`; every code line compared with
  the original (only section comments became file headers). **automated** (tsc, lint, tests, build).
* New `tests/test_client_schemas.py` (19): `api/client.ts` interface field names and literal unions = the Pydantic
  models (`chat/schemas.py`, `usermodel/schemas.py`); a renamed field was checked to fail it. **automated**.
* Unreferenced definitions removed (`usermodel/jobs.LABEL`, `profiler/schema.TOP_CATEGORIES`, `PhoneTab` /
  `OperatorTab`, `PermissionStatus`); pyflakes clean. `hooks/useCheckOnReturn.ts` replaces the identical
  foreground / online re-check in `useActiveSession` and `useMobileSession`; `components/ModelChoiceButtons.tsx`
  replaces the identical model radio group of the suggestion and analysis model pickers (`usd()` moved to `i18n.ts`).
* Results after every commit: backend 421 passed (402 before the new contract test), frontend 68 passed, `tsc -b`,
  build OK, lint: the one existing warning (`useUserModel.ts` set-state-in-effect). Golden replay: `replay.json`
  byte-identical before and after the round (the recording from 2026-11-19 already differs from today's code in 17 of 19
  sections with 0 replay misses: prompts changed after it was recorded; re-record with `term_golden.py record` before
  using it as a reference for prompt work).
* Not changed on purpose (ARCHITECTURE.md §8, 2026-11-19): package names `profile/` · `usermodel/` · `profiler/`,
  generating the client from OpenAPI. Not merged: the slot summaries in `chat/routes.profiles`, `usermodel/service.state`
  and `chat/participants` (different "building" rules), and the `cer()` / `read_wav()` pairs in `voice/term_eval.py` and
  `voice/diagnose.py` (different normalization and return values: merging would change measured numbers).

## 3j. Results of the 2026-12-02 round (delete sessions from the list, optional Claude for the profile build)

* Implemented: history list checkboxes + per-row / selected delete (`SessionHistory.tsx`, operator only, confirmed);
  `profiler/claude_llm.py` (`ClaudeInterestLLM`, structured output, priced into the shared daily ledger, budget stop),
  router `profile_choice` + `PUT /api/llm {profile_choice}`, `ProfileEngine.external_model/external_factory`, profile
  screen "분석 모델" chooser with the data-sharing notice; `engine.external` in `/api/usermodel`.
* Automatically tested: `tests/test_profile_claude.py` (8: parsing / pricing, error mapping incl. `claude_budget` /
  `claude_unavailable`, budget stops before a call, cancel, separate choice, engine selection, route);
  `test_usermodel` updated for `engine.external`. Backend unit suite 402 passed; frontend 68 passed, `tsc -b`, lint
  (one existing warning), build OK.
* Manually verified: real Anthropic API, Claude Haiku 5.5, effort low, synthetic titles only: all 9 profiler output
  schemas accepted and parsed (`LLMInterestList`, `LLMCandidateList`, `LLMDescription`, `LLMCategory`,
  `LLMPersonKind`, `LLMCulture`, `LLMAliases`, `LLMTopicSupport`, `LLMSameEntity`), 1.9-4.0 s per call, 9 calls
  $0.0017. Test server :8001 (own DB): ending + erasing an ended and the active session → 204, list empty, no active
  session; `profile_choice=claude-haiku` → `/api/usermodel` engine `claude-haiku-5-5`, `external: true`.
* Not yet verified: a full profile build on Claude with real data (needs the two people's consent; quality vs.
  qwen3:8b not compared), the list delete in a browser.

## 3i. Results of the 2026-12-01 operator login (ID + password instead of the access token)

* Implemented: `app/login.py` (scrypt hash, `python -m app.login`), `POST /api/auth/login|logout`, operator sessions in
  `chat/devices.py`, `health.login_enabled`, login form + logout button (`TokenGate.tsx`, `Dashboard.tsx`).
* Automatically tested: `tests/test_login.py` (8: hash, health flag, login → operator, wrong login + 429 lockout,
  logout revokes, disabled without account, voice socket opens with a login and refuses it after logout, `.env`
  writer); `test_mobile_join` / `test_sessions` updated for the new public route; frontend `tests/auth.test.ts`
  (`loginFailure`). Backend unit suite 395 passed; frontend `npm test` 68 passed, `tsc -b`, lint (one existing
  warning in `useUserModel.ts`), build OK.
* Manually verified (test server on :8001, `VOICE_ENABLED=false`, own `SESSION_DB_PATH`, curl): health
  `login_enabled=true`; no auth 401; wrong password 401; login 200 → `/api/shared` 200; logout 204 → 401; the server
  log has no password or token.
* Not yet verified: the browser login form through the user's Caddy proxy (needs the account set and a restart).

## 3h. Results of the 2026-11-30 optional-Claude round (app/llm_router.py)

| Check | Result | Label |
|---|---|---|
| `tests/test_llm_router.py` (9, fake SDK client: no network, no spend) | schema closed and without length limits; a Claude round priced from usage and counted; budget reached → local; connection error and refusal → local (refused answer still billed); local choice and a missing key never call Claude, a Claude choice without a key is refused; spend resets each day; the recommender records the model that answered; `GET/PUT /api/llm` (unknown choice 422), phones forbidden | automated |
| Backend unit | 386 passed (377 + 9) | automated |
| Golden replay | 0 misses; outputs identical to §3g (the golden harness builds its own Ollama client, so it covers the unchanged local path) | automated |
| Frontend | 67 passed; `tsc -b` clean; lint: the existing warning only; build ok | automated |
| `pip-audit -r requirements.lock` (with `anthropic==2.9.0` and its new dependencies) | no known vulnerabilities | automated |
| Real API, one suggestion round + reason per model (synthetic 6-turn Korean talk, no profiles, temp DB, the user's key) | **Haiku 5.5**: 4.3 s + 3.8 s, $0.00062 + $0.00047; cards "달리기 시작한 계기", "한강 산책 코스", "새로 생긴 식당". **Sonnet 5.5**: 3.6 s + 4.7 s, $0.0123 + $0.0091; "러닝 시작 방법", "가벼운 운동 추천", "러닝 후 맛집". Valid JSON first try on both, no fallback. Total $0.0225, 4 calls. For comparison, the local qwen3:8b took 67–112 s per round + reason today (§3g, mostly on the CPU) | manually verified (real API, synthetic talk) |

Not verified: Claude with real profiles (interest prompts are longer), a full live session, the dashboard selector on
screen (built and type-checked only); whether Claude's cards are better is read from one talk, not measured.

## 3g. Results of the 2026-11-30 common-ground round (no shared interests, flow fit, names, card answers)

Changes: pair state (`shared` / `none` / `one_profile` / `no_profiles`); with `none`, `NO_COMMON_RULES` in the suggestion
prompt, a `<pair>` note in the reason prompt and `owner_limit` in ranking; live-round filters `names_interest` and
`off_flow`; per-card answers (talked / skip) and `GET …/study` (ARCHITECTURE.md §4, §8).

| Check | Result | Label |
|---|---|---|
| `tests/test_common_ground.py` (10) | pair state for same / none / category-only / one / no profiles; rules in the prompt only for `none`, a shared pair's prompt unchanged; `<pair>` note only for `none`; `owner_limit`; `names_interest` (bare name and filler words rejected; a topic with words of its own, a name someone said in any spelling, a shareable interest kept); `off_flow` (old link far in meaning rejected, close or fresh kept, kept without the model, conversation transitions exempt); `topic_fit` with a fake embedder; feedback set / clear / 404 for a card not shown / 422; study counts and no topic text; phone may answer only for its own session and cannot read the study | automated |
| Backend unit | 377 passed (367 + 10) | automated |
| Golden replay (recording of 2026-11-20, with the embedding model) | 19 sections, **0 misses** (every prompt byte-identical); outputs differ only by the new fields (`pair_state`, card `condition` / `feedback`, factor `fit`): with those removed, 0 differences, so no card was added, removed or reordered | automated |
| Frontend | 67 passed (+1: "공통 관심사 없음" in the progress steps, a card carries its answer); `tsc -b` clean; lint: the existing warning only; build ok | automated |
| Real model, pair with nothing in common vs with common ground | In-process app, system Ollama qwen3:8b (1.7 of 6.5 GB on the GPU, the rest on the CPU: 67–112 s per round incl. reasons), embedding model on; synthetic personas with 여행 removed from both (A 러닝·헬스, B 사진·맛집: same top category only → `none`) vs the unchanged personas (same + bridge → `shared`); one 6-turn Korean talk (weekend, a new restaurant, A runs, B "운동은 잘 못해서요"), 4 forced rounds each. **none**: common ground from the talk ("주말 활동", "식사 경험", "운동"); at most one card from A's interests per round, also when two of A's interests were linked; 2 of 7 cards from interests; every reason with an interest says how B can join ("B가 … 코스에 대해 물어볼 수 있는", "둘 간의 운동 습관 차이") and none claims B shares it. **shared**: 4 of 6 cards from interests, prompts without the new rules. No `names_interest` / `off_flow` rejections in either run (rejections were repeats only); one pair, one talk, read by eye | manually verified (real model, synthetic data) |

A first `names_interest` rejected any topic containing a private interest's word; the unit suite caught that it removed
"여행지 아침 러닝" (travel talk → A's running), the bridge the product is built around, so it was narrowed to a bare name.

Not verified: a real phone (buttons, touch sizes); real pairs of people (whether the answers are given, whether
`NO_COMMON_RULES` makes the cards easier to join); the 0.30 fit threshold is the meaning-link bar, not tuned for
topic-vs-turn similarity.

## 3f. Results of the 2026-11-22 meaning-links round (topics/semantic.py)

**Model choice** (CPU, onnxruntime, synthetic examples): `intfloat/multilingual-e5-small` put every pair at cosine
0.70–0.87 and scored "I'm good, how about you?" closer to K-pop (0.77) than a real music turn; `paraphrase-multilingual-
MiniLM-L12-v2` spread unrelated pairs at ~0.0–0.2 and related ones at 0.3–0.7 → chosen. Encoding ~10–20 short texts:
~0.1 s on 2 threads; interest vectors are cached.

**Labelled set** (`tests/fixtures/semantic_links.json`, synthetic: 24 interests shaped like profiler output, 38 two-turn
talks, 18 Korean + 20 English, 9 of them small talk; `scripts/semantic_eval.py`):

| | links | precision | recall (talks wanting a link) | links in small talk |
|---|---|---|---|---|
| word matching only (before) | 12 | 0.75 | 0.31 (9 / 29) | 1 |
| + meaning, first try (sim ≥ 0.30, margin ≥ 0.15) | 51 | 0.55 | 0.83 | 5 |
| + meaning, closest interest per window + small-talk lines (chosen) | 29 | 0.83 | 0.76 (22 / 29) | 2 |

Thresholds were tuned and measured on the same 38 talks, so these numbers are optimistic. Misses that remain: "뉴진스"
(an unknown name) linked to 포켓몬 instead of K-pop; "soccer / Premier League" to 야구 instead of 축구; one small-talk link
(a meeting time → 사진 촬영).

**Real stack** (test server `:8001`, `VOICE_ENABLED=false`, copies of the two real profiles deleted afterwards, system
Ollama qwen3:8b, the same Topical-Chat dialogue as §3e, 14 turns as text):

| | word only (§3e, after the language fix) | word + meaning |
|---|---|---|
| rounds with interests in the prompt | 6 of 13 (from round 8) | 11 of 13 (from round 3) |
| latency per round | 20–38 s | 27–37 s |
| distinct cards tied to an interest | 2 seen at the end ("Other media platforms", "Interesting facts about radio") | 6 of 17 ("Pokémon episode count", "Comparing Bart and Ash", "Other anime or games", "More about Pokémon", "Radio and music", "Streaming platforms") |

The round that first used interests came through a meaning link; later rounds also matched related words as the talk
went on. Still open: whether an interest fits the current flow is not scored, a reason can name an interest's category
("A's interest in movies"), and none of this is measured with people yet.

Automatically tested: `test_semantic.py` (9: a talk with no shared word links by meaning, word links stay word links, one
link per window, small talk links nothing, off without the model, sensitive interests never linked, interest vectors
cached, bounded cache (a batch larger than the cache used to raise KeyError), the reason prompt points at the close
turns, configure on/off); `test_rationale.py` repeated hidden records joined by ", and" named once. Unit 367 passed;
golden replay byte-identical with the model loaded (19 sections, 0 misses; 2.4 s instead of 0.3 s).

## 3e. Results of the 2026-11-22 English-conversation round (language of topics and reasons)

Setup: test server `:8001` (`VOICE_ENABLED=false`, own `SESSION_DB_PATH`, copies of the two real profile slots, deleted
afterwards), system Ollama qwen3:8b; one public English dialogue (Topical-Chat `test_freq.json`,
`t_b0735d9b-ef1d-4c2b-9d9c-703891f01ea8`, turns 4–17: TV shows → Pokémon → streaming → radio) posted turn by turn as
text; the phone page (390 px) captured every 5 s in headless Chromium (no transcript text logged).

| | before (rec-v4 prompt as is) | after (English note) |
|---|---|---|
| rounds / turns | 13 / 14 | 13 / 14 |
| latency per round | 21–43 s | 20–38 s |
| topics in English | no: every card Korean or mixed (e.g. "Pokémon 에피소드 수"), except the interest name "K-pop" | all |
| reasons in English | no | yes (token phrases in English) |
| rounds with interests in the prompt | 6 of 13 (after the talk reached music / radio) | 6 of 13 |
| cards tied to an interest | last round: "K-pop" (topic = the interest's own name) | "Other media platforms", "Interesting facts about radio" (generic) |

Automatically tested: `test_rationale.py` +2 (English note only for English talk, Korean prompt unchanged; English
rendering, hidden records named once, a bare `{B}` written by the model becomes "B"). Unit 356 → 358 passed; golden replay
byte-identical (19 sections, 0 misses).

What this shows (not solved): interests reach the prompt only through word overlap and a hand-written bridge table, so an
English talk rarely touches Korean interest names, and when it does the model attaches the interest to a generic topic
or uses the interest name as the topic (which names a private interest on the shared phone).

## 3d. Results of the 2026-11-20 suggestion-quality round (rec-v4, reasons, model choice, Korean/English STT)

**Model comparison** (golden conversations: Korean turn by turn, topic shift, personalization off / on, refresh, phone /
operator views, the voice path; system Ollama `:11434`, nothing else calling it; `GOLDEN_MODEL=… term_golden.py record`):

| Model | Suggestion call median (max) | Output tokens median | Reason call median (max) | Valid JSON |
|---|---|---|---|---|
| qwen2.5:7b-instruct | 17.8 s (23.6 s) | 258 | 13.8 s (22.0 s) | 24 / 24 |
| qwen3:8b (think off) | 35.1 s (38.7 s) | 419 | 12.9 s (21.8 s); 21.2 s after why-v2/v3 (longer reasons) | 24 / 24 |

Read side by side (synthetic personas, the same turns): qwen3:8b's topics were specific to what was said ("오사카에서
러닝할 만한 장소", "사진 동아리에서 배운 기술", "학업과 여가 균형") where qwen2.5's were generic ("동아리 활동", "주말 활동",
"과제 관리 팁"); qwen3's why-now lines named the actual connection, qwen2.5 repeated "자연스럽게 이어지는 대화가 될 수
있습니다". Both stretched once on the voice conversation (Japanese city pop → an unrelated interest). Chosen: qwen3:8b
(ARCHITECTURE.md §8). Judged by reading, not by a metric: **no quantitative quality score**.

**Reason step** (why-v1 → v3, found by reading real outputs): v1 echoed the data notation ("A의 관심사 'A의 관심사 ‘러닝’'"),
copied turn texts after their tokens and replaced a word people had said ('러닝') inside quotes; v2 changed the data
format, added a worked example and the clean-up (copied turn text removed, interest names scrubbed only when nobody said
them); v3 merges records of one channel, collapses "A의 A의", turns an invented turn token into "다음 발화" and forbids
describing turns that have not happened (one v2 reason claimed a request nobody made). Remaining, seen in v2 output: a
reason can still over-claim the partner's interest ("B에게도 … 관심이 있어요") when only a bridge exists.

| Check | Result | Label |
|---|---|---|
| Reason unit tests (`tests/test_rationale.py`, 6) | tokens offered for turns / interests / evidence (+ partner link); copied names → tokens, invented tokens dropped; operator sees names, phone sees "A의 YouTube 관심사" / "A의 시청 기록"; cards first, reasons follow; history never exposes the token table; a failed reason call keeps the cards | automated |
| Korean / English STT (`tests/test_stt_language.py`, 3) | another detected language decoded again as ko / en; mostly-other-script text dropped; a session language outside the two treated as auto | automated (fake Whisper) |
| English topics | allowed (≤ 5 words / 36 chars) only when the last 6 turns are ≥ 25 % Latin; 'HACKED' in a Korean conversation still rejected | automated |
| Backend unit / lint | 356 passed / clean | automated |
| Real audio (GPU STT) with the language rule | **not verified** (GPU 1/2 in use by the running `:8000`) | — |

## 3c. Results of the 2026-11-20 cleanup round (tile map, server universe reduced, stylesheet, git)

| Check | Result | Label |
|---|---|---|
| Interest Universe data endpoint (41-interest synthetic profile, same machine) | payload 95 KB → **10.7 KB**, compute 147 ms → **3.4 ms** (no layout, no cache) | automated measurement (old module from git vs new) |
| Server universe tests (`tests/test_universe.py`, 6) | fixed categories, deterministic; hidden / rejected absent; every cited record once with its real `plays` / `shown`; related interests are neighbours; no names or titles, the old cache file removed, no slot directory created; API follows edits and deletion | automated |
| Tile map (`tests/territory.test.ts`, 3) | treemap fills the land with areas in proportion; sub-tiles inside their category tile, never overlapping; exactly the shown plays as dots, each inside its own sub-tile (+4 % spill); area grows as plays^0.6; picking by sub-tile; even low-discrepancy fill | automated |
| Stylesheet | 1,075 → 988 lines, `!important` 69 → 39; five Interest Universe layers → one block; 10 unused classes removed. 14 screens (진행 / 기록 / 프로필 board, map, data / 기기 / phone, light and dark) **byte-identical** before / after; the map unchanged; chips under the map now use the common button caption | headless Chromium |
| Backend unit / golden replay / ruff F,E9 | 345 passed / 19 of 19 identical / clean | automated |
| Frontend | 64 passed; `tsc -b` clean; lint 1 pre-existing warning; build JS 427.9 kB (gzip 135.9 kB), CSS 58.1 kB | automated |
| Git | the 10 local `archive/*` tags deleted (user decision); on GitHub they remain until a push with `--delete` (no credentials in this session). `origin/feat/interest-profiler` kept (user decision). Local junk removed: a stray `frontend/backend/.venv`, caches, the retired `live_voice.db` | manual |

## 3a. Results of the 2026-11-20 build-time round (descriptions after the save, commit `bab7f3f`)

**Change.** A build saves the profile before the per-interest description calls and asks them afterwards in the same
job (stage `explain`, one more version `describe`); ARCHITECTURE.md §8.

**Real stack** (real sample 1, 858 events; system Ollama `:11434`, qwen3:8b, GPU 0 shared as in §3; fresh model-answer
cache per run; one run at a time, holding the server's endpoint lock; `scripts/profile_eval.py build` without / with
`--defer`):

| Run | Profile saved (usable) | Total incl. descriptions | Calls | Description calls | Interests |
|---|---|---|---|---|---|
| before (inline) | 532 s | 532 s | 49 | 16 · 243 s (46 % of the build) | 16 |
| after (`--defer`) | **294 s (−45 %)** | 549 s (+3 %, noise) | 49 | 16 · 255 s, after the save | 16 |

Same profile in both runs: 16/16 interests with the same id, category, evidence and label; all 16 described; score
metrics identical (labels 3/6/7, grounded 0.88, evidence valid 1.0, 0 redundant pairs). Total model work is unchanged
by design: what moves is when the profile can be used. Sample 2 (descriptions ~16 % of its build) **not run** this
round.

**Automated** (`tests/test_profiler_deferred.py`, 4): a deferred build gives field-for-field the inline build's profile
once descriptions are applied (chunked path, identity merge, culture roll-up, echo and non-echo descriptions; a
mutation of the apply step is caught), the inline cache answers every deferred description; through the service the
saved profile is readable and answerable while descriptions are written (job stage `explain`), answers given meanwhile
survive, versions read build → patch → describe; a model failure while describing keeps the saved profile (job done);
a cancel while describing keeps it (job cancelled). Four version-count tests updated (a build is two versions now).

| Suite | Result |
|---|---|
| Backend unit | 346 passed |
| Frontend | 57 passed; `tsc -b` clean; lint 1 pre-existing warning; build ok |
| Golden replay | 19/19 identical, 0 misses (recommendation path untouched) |
| Real browser / real phone | **not verified** for the new `explain` stage wording |

## 4. Results of the 2026-11-19 reliability + redesign round (commits `20e3943`, `9e9426d`, `2c13c40`, and after)

**Why builds failed or looked stuck** (user's :8000, real sample 2, 23,520 events, system Ollama, qwen3:8b with 1.6 of
6.3 GB on GPU 0, `llama-server` at ~1,500 % CPU):

| Failure mode | Evidence | Fix |
|---|---|---|
| Build fails with "inference error" | 2 of 3 attempts (06:36, 10:56) failed; a probe that replays the slot's model-answer cache found the first uncached call = the whole music-list call (55 artists). The third attempt succeeded: its answer is 25 interests (schema cap), 7.2k chars of Korean JSON — right at `num_predict` 4,096. Failing attempts wrote no cache, so "다시 분석" repeated the same marginal call | list budget 6,144; an answer that still does not fit → chunked path (all steps kept); short calls 1 retry with other sampling; error codes say which (`output_capped`, `invalid_output`, `llm_unavailable` …). Earlier conclusion "deterministic at temperature 0" was wrong: CPU/GPU-split numerics vary between runs |
| Looks frozen | the job only changed at chunk boundaries; one call = ~55 s reading the prompt (0 tokens) + generation at ~11.5 tok/s on this placement, so minutes without visible change | streamed calls; job shows call number, "reading input" vs "writing (n tokens)", last activity, GPU share; a silence > 150 s is said plainly |
| "Lost" after restart / reload | job in memory only | `job.json` per slot; restart → `interrupted` (never "running"); any browser reads `GET /api/usermodel/job` |
| Cancel left GPU/CPU work running | non-streamed request kept generating up to `num_predict` | stream closed at next token (measured below) |
| Not a cause here | no reverse proxy (SSH tunnel), upload is one short request (8.4 s for the 23,520-event file incl. parsing), no WebSocket in the analysis path, SQLite writes once per build, one build at a time (duplicate start → 409) | — |

**Real-stack checks** (test server :8001, own data dir; the shared system Ollama for the build, a slow fake `/api/chat`
for cancel / restart / delete so the shared GPU was not used):

| Check | Result |
|---|---|
| Sample 1 full build, new code | done, 42 calls (candidates 3 · category 14 · description 14 · culture 11), 0 retries, 0 splits, 14 interests, 1,345 s; first stage count after 45 s. **Not comparable** with the 432 s baseline: different placement (27 % on GPU 0 vs 15/37 layers on GPU 2) and the user's own :8000 build ran on the same Ollama for the whole run. Even 256-token category calls took ~29 s each (prompt reading on the CPU) |
| Rebuild with unchanged data | 100 % cached answers: 0 model calls, 45 ms, same 14 interests |
| Duplicate start while running | 409 `usermodel_conflict` (twice) |
| Browser reload / offline 5 s | same job after reload; offline shows "서버 응답을 받지 못하고 있어요 … 분석은 서버에서 계속" (not a failure), recovers when online |
| Cancel while tokens stream | API answered `cancelled` in 0.14 s; the model server logged the stream dropped at the same moment (24 tokens) |
| Server SIGKILL mid-build → restart | job file said `running`; after restart `interrupted`, stage marked "여기서 멈춤", plain message |
| Delete data mid-build | 0.16 s; stream dropped; slot directory empty 8 s later (nothing recreated) |
| Model server unreachable | `error` / `llm_unavailable` after ~1 s, last profile untouched |
| Live conversation during a build | build pauses between calls and resumes (automated test with a fake model); **not verified with a real microphone** |
| GPU contention with the voice stack | **not measured** this round (no free GPU; the analysis model was on GPU 0/CPU) |

**UI checks** (headless Chromium, 1440×900 and 390×844, synthetic and real-sample profiles): before / after screenshots
of 진행, 기록, 프로필 (board, Interest Universe, data & privacy), 기기, phone join + conversation; analysis running /
offline / reloaded / cancel dialog / done / failed / interrupted. No page errors, no horizontal overflow. A real phone
was **not** used.

| Suite | Result |
|---|---|
| Backend unit | 339 passed |
| Frontend | 56 passed; `tsc -b` clean; lint 1 pre-existing warning; build ok; `npm audit` 0 |
| Golden replay | 19/19 identical, 0 misses |

## 5. Results of the 2026-11-19 cleanup (commits `f9fa917`, `3abc43f`, `56f54f4`)

Goal: remove duplication and dead code without changing behaviour. Baseline taken before any change (backend 331
passed, frontend 58, golden replay 19/19 identical) and re-checked after every stage.

| Check | Before | After |
|---|---|---|
| Backend unit | 331 passed | 332 passed (+1: `clean_name`) |
| Frontend unit | 58 passed | 55 passed (−4 tests of removed dead helpers, +1 roll-up links / node and record picking) |
| `tsc -b`, lint, production build | clean, 1 warning (`useUserModel.ts`, pre-existing), ok | same |
| Golden replay (recommendation path) | 19/19 identical, 0 misses | 19/19 identical, 0 misses |
| Interest Universe screens (41-interest synthetic profile: overview, zoomed, selected, filtered, phone width) | reference screenshots | **pixel-identical**; pan median frame 16.7 ms (p95 16.8 ms), first frame ~380 ms incl. 300 ms settle |
| `ruff check --select F,E9` (unused imports / undefined names; ruff 0.14.5 from a scratch venv, not a project dependency) | 7 findings | 0 |
| `pip-audit` (backend lock) / `npm audit` | clean / 0 | clean / 0 |
| Source lines: `backend/app` / `frontend/src` / `backend/tests` | 12,682 / 5,619 / 6,274 | 12,631 / 5,525 / 6,279 |

What changed: 3 duplicated implementations consolidated (12 exception handlers + 3 `err()` helpers → `errors.py`;
two name-cleaning functions → `text.clean_name`; two token-storage copies in `api/auth.ts`), 2 in-component duplicates
in the Universe input handlers (node / record hit tests) moved to tested helpers, 1 duplicated code path in
`evidenceSummary`. Removed as unreferenced: 11 frontend exports, 58 CSS rules, 6 backend constants / functions /
methods, unused imports. No file deleted except by moving (3 profile components into `components/profile/`, one test
renamed). Dependencies: none removed (every pinned package is imported); numpy declared directly (same pinned version).
Behaviour change: profile names drop `<` and `>` like interest names already did.

## 6. Results of the 2026-11-19 Interest Universe round and the removal of the explanation tab / DEMO data

Interest Universe (operator profile map; `usermodel/universe.py`, `components/profile/InterestUniverse.tsx`). Measured
on a test server `:8001` (own `PROFILE_DIR` / `SESSION_DB_PATH`, voice off) with synthetic profiles shaped like the real
samples (`tests/universe_support.py`: 41 interests with a 24-member K-pop roll-up, and 16), headless Chromium 1440 x 960:

| Check | Result | Label |
|---|---|---|
| Layout + regions, server (uncached) | 16 interests ~90 ms, 41 interests ~190 ms (numpy, no model call); API 127 ms cold, 28 ms cached (server compute 2.8 ms) | real stack |
| Map open → first frame | ~0.7–0.8 s (incl. a 300 ms settle in the script); target < 2 s | headless browser |
| Pan (60 drag steps) | frame time median 16.7 ms (60 fps), p95 33 ms (software rendering, no GPU in the headless browser) | headless browser |
| Search → centred, detail panel open | ~0.23 s; target < 0.3 s | headless browser |
| Correctness | deterministic; fixed categories never reassigned; hidden / rejected absent (nodes, records, neighbours); every dot a recorded play of a cited stored record, each record once; every node inside its own region and no other; no names / titles in the cache file (0600); warm start moves the median node < 5 % of the map after an edit; never recreates a deleted slot; deletion removes the cache | automated (7 backend, 4 frontend tests) |
| Screens | overview, zoomed, selected (centred, halo, its records highlighted, roll-up links), filtered (fit to the remaining category), phone width (no overflow, minimap hidden) reviewed by eye | headless browser |

Removed on the user's request: the 추천 설명 tab (Interest Map of one suggestion), the phone's "노트북에서 근거 지도 보기",
"왜 이 주제?" in 기록, the DEMO personas (`usermodel/demo.py`, `demo_personas.json`), the operator's DEMO script, the
`demo` participant kind, and `POST …/explain`, `GET …/evidence/{id}`, `GET …/explanation/{id}`. Tests that used the
personas now seed the same synthetic data (moved to `tests/fixtures/personas.json`) into ordinary profile slots.
Golden replay: the old recording bound the DEMO personas, so it cannot replay any more; re-recorded on the system Ollama
(qwen2.5:7b-instruct, 13 exchanges, 212 s) with the personas bound as profiles: replay 0 misses, 19/19 identical. Model
outputs differ from the old recording in 15 of 19 sections (new inputs: no DEMO wording, other labels): a new baseline,
not a regression signal. For sessions bound to real profiles the only code change on the path is the removed DEMO
wording branch in `topics/rank.py`.

| Suite | Result |
|---|---|
| Backend unit | 331 passed (incl. a session stored with a DEMO binding restores without data) |
| Frontend | 58 passed; `tsc -b` clean; lint 1 pre-existing warning; build ok |

## 7. Results of the 2026-11-19 round (duplicates, build performance, dependencies, OAuth revocation)

Environment: private Ollama 0.34.2, qwen3:8b Q4_K_M (GPU 2 had ~4.1–4.5 GB free: **15 of 37 layers** on the GPU, the
rest on 32 CPU cores), real samples 1 (858 events) and 2 (23,520 events), period 2026-07-13…10-13, fresh model-output
cache per run, counts only (no names printed; the pair analysis writes names only to a private 0600 file).

**Duplicates.** The 3 pairs reported in the previous round came from a profile file deleted after that round; a fresh
baseline of sample 2 (same model, same data) flags **2** pairs (run-to-run spread, see the 2-GPU run below: 72–73 % of
interests shared between two runs of the same model). `profile_eval.py pairs` shows, for each pair, why it was flagged
and its structure:

| Pair (sample 2) | Structure | Decision |
|---|---|---|
| K-pop roll-up ↔ a music-era taste ("…K-pop…", 4 words) | both Cultural Affinities; the taste's 4 artists: 3 are K-pop roll-up members; 2 of 8 evidence shared; local-model check: "narrower interest inside the other" | **broad / narrow (B)**: both kept, the taste is now nested in the roll-up (`culture.nest_tastes`) |
| K-pop roll-up ↔ a video-track K-pop music interest (5 days, 1 record) | culture K-pop, but missing from the roll-up's `includes`: the roll-up has **24 members and `includes` was clipped at 20** (the weakest member lost its link: no map edge, looked like a duplicate) | **member of the broad one (B)**: `includes` cap 20 → 40 |
| (consolidation, not in the metric) a name and the same name + a 2-character word | different records, but 3 of 5 records of the short name carry the extra word and 3 of 4 of the long name's carry the short name; local-model check: same thing | **same (A)**: stays merged (new co-mention rule) |
| (consolidation) a name and the same name + a 6-character word | neither side's records mention the other; local-model check: narrower | **kept apart (B)** (the old rule merged them on name containment alone); the split-off cluster has support 2 and ranks below the top 20 |

| Same data, previous vs new code (cache replay, 0 model calls) | Result |
|---|---|
| Sample 1 | **identical** (16 interests; no containment merge happens on it) |
| Sample 2 | same 41 interest ids, evidence ids and categories; only the K-pop roll-up's `includes` 20 → 25 (24 members + the nested taste); pairs flagged by the old metric 2 → **0**; roll-up ↔ member links 30 → 35; grounded 90 %, evidence valid 100 % |
| Missed duplicates (audit) | no two non-roll-up interests share a record or a channel. The product's same-entity question on all 264 video-track × music-track pairs said "same" 15 times, but mostly many-to-many (one interest "same" as 6 artists): **unreliable when asked about arbitrary pairs** (it is only used on alias-proposed pairs). One one-to-one pair remains, judged "same" twice: a Hangul name vs an English-word artist name (the alias step returned no other spelling; romanization similarity 0.27 — below 6 unrelated pairs, so no deterministic rule catches it). **Open**: one likely cross-script duplicate on sample 2 |

**Build performance (where the time goes).** Sample 2 baseline 1,428 s / 135 calls; sample 1 432 s / 52 calls.

| Part (sample 2) | Seconds | Share |
|---|---|---|
| Takeout HTML parsing | 6.3 | 0.4 % |
| all deterministic pipeline code (aggregation, consolidation, identity, culture, assessment) | 0.4 | <0.1 % |
| model **generation**: 20,733 output tokens at ~12–16 tok/s (CPU-bound layers) | 1,318 | **92 %** |
| model prompt evaluation: 113 k prompt tokens at ~1,460 tok/s | 67 | 5 % |
| model (re)loads: 4, one per `num_ctx` change | 27 | 2 % |
| by stage | candidates 12 calls 596 s (7,363 tokens out) · music list (one call) 301 s (3,685 out) · descriptions 21 / 245 s · culture 34 / 122 s · categories 20 / 77 s · aliases 37 / 49 s · person kind 6 / 25 s · same-entity 3 / 9 s · topic 1 / 4 s | |

GPU 2 utilization stayed ~0–5 % during the baseline (the GPU layers wait for the CPU layers); `llama-server` used
~12–15 cores.

| Experiment (same data, fresh cache) | Sample 2 | Sample 1 | Quality |
|---|---|---|---|
| baseline: qwen3:8b, GPU 2, 15/37 layers on GPU, 1 request at a time | 1,428 s, 135 calls | 432 s, 52 calls | 41 / 16 interests |
| concurrency 2 (`PROFILE_LLM_CONCURRENCY=2`, `LLM_PARALLEL=2`): 13/37 layers on GPU (KV cache doubles) | 1,396 s, 132 calls (**−2 %: noise**) | – | 40 interests |
| qwen3:4b (smaller model), GPU 2, 28/37 layers on GPU, ~40 tok/s | **failed** after 17 answers (category question: repetition hit the 256-token cap) | **failed** after 3 answers | not usable with these prompts |
| qwen3:8b split over GPU 1 + 2 (what more VRAM buys): 34/37 layers on GPU, 65–102 tok/s | **400 s**, 142 calls (**3.6× faster**) | **91 s**, 46 calls (**4.7×**) | 44 / 15 interests; 0 duplicates, grounded 89 / 87 %, evidence valid 100 %; 73 / 72 % of interests shared with the baseline (run-to-run spread of the model) |

Decision: keep qwen3:8b; concurrency stays available but off (default 1); no further prompt-side savings were found
(the prose outputs are what the evidence panel shows, the `reason` fields carry the 8B model's accuracy). The time is
VRAM-bound: ~6–7 GB for the build model makes a 23,520-event build ~7 min instead of ~24. On this server that is
possible today without new hardware by splitting the build model over GPU 1 + 2 (`LLM_GPU=1,2 scripts/run_llm.sh`)
while the voice stack is not running; otherwise build profiles ahead of the demo (rebuilds from cache are instant).

| Check | Result | Label |
|---|---|---|
| Containment merges (consolidation) | new tests: same core / shared records / co-mention merge; '러닝'/'러닝화', '커피'/'커피 브루잉', '마라톤'/'마라톤 훈련', '애플'/'애플파이', '머신러닝'/'러닝' kept apart; the two sample-2 structures as fixtures; **9 of them fail on the previous code** | automated |
| Taste nesting, `includes` cap, hidden nested taste never in the prompt via its roll-up | new tests (the cap and nesting tests fail on the previous code) | automated |
| Concurrent builds | same profile as sequential with 3 random latency seeds, exact call counts, cache reusable, a stop with 3 calls in flight writes nothing and starts no queued call | automated |
| Google revocation reported separately from local deletion | `revoke` returns `revoked` (200) / `already_invalid` (400) / `failed` (other or network) / `none`; disconnect and profile delete return it; 8 new tests; the real Google endpoint answers `400 invalid_token` to an invalid token (matches `already_invalid`); UI journey on a test server: deleting a profile holding a fake token showed "이미 만료되었거나 취소된 상태" from Google's real answer, the profile directory was gone, server log `google revocation=already_invalid` only | automated + real Google endpoint (fake token) + headless browser |
| Dependencies | backend: certifi 2026.7.22 → 2026.10.18, filelock 4.1.1 → 4.2.1, opentelemetry-api 1.45.1 → 1.45.2 (patch releases, `pip check` clean); venv setuptools 65.5 → 84.1 (not in the lock: venv bootstrap); `pip-audit` backend lock + venv: **0**. Diarization venv: certifi, filelock 3.32.3 → 4.2.1, opentelemetry 1.45.2 / 0.66b2 group, pillow 12.3.0 → 13.0.0; GPU diarization integration after the upgrade: 3 passed (worker on cuda:2, DER 4.8 %, 18/18 turns). Frontend: picomatch is 4.0.7 (vite / tinyglobby, dev tooling, not in the bundle), `npm audit` 0 | automated + real stack |
| Remaining advisories (diarization venv only) | fsspec 2025.12.0, hydra-core 1.3.2, lightning 2.4.0: NeMo 3.0.0 pins `lightning<=2.4.0` and `hydra-core<=1.3.2`, lightning 2.4 pins `fsspec<2026`. The advisories need untrusted checkpoints / configs (lightning, hydra) or fsspec's ReferenceFileSystem; the worker loads two fixed NVIDIA checkpoints and PCM audio only. Remedy: a NeMo release that allows lightning ≥ 2.6.6 | **open**, not reachable |
| UI | headless Chromium (desktop 1440, phone 390 with touch): validation buttons now 40 px on touch screens (were ~18–26 px), no horizontal overflow, the phone without pairing sees no operator / profile page; the Interest Map's labels are too small at 390 px (operator view, laptop) | headless browser |
| Backend unit / integration / frontend | 324 passed / diarization 3 passed / 56 passed; `tsc -b` clean; lint 1 pre-existing warning; build ok | automated + real stack |
| Golden replay | 0 misses, 21/21 identical | real model outputs, deterministic replay |

## 8. Results of the 2026-11-18 follow-up round (deletion race, cancel, build cost; commits `9101990`–)

Environment: qwen3:8b on the private Ollama (GPU 2 had ~4.1 GB free: 2.9 of 7.2 GB on the GPU, the rest on the CPU;
load average ~17–19 from other jobs), real samples 1 and 2, analysis period 2026-07-13…10-13, counts only.

| Check | Result | Label |
|---|---|---|
| Deletion while a model call is in flight (`delete_data`, `delete_takeout`, slot delete) | new regression test **failed on the previous code** (`profiler_cache` recreated after "데이터 삭제"), passes with `WriteGuard` | automated |
| Operator cancel (`POST /api/usermodel/rebuild/cancel`) | unit test (status `cancelled`, no new version, same model) + headless Chromium on a test server `:8001` (synthetic profiles, real qwen3 queue): 6/6 — rebuild running → "분석 취소" shown → cancelled message → API `cancelled`, version count and revision unchanged; desktop 1440 and narrow 760 px screenshots reviewed; server log: no Korean text, no token | automated + real stack, scripted browser |
| Where a build's time goes (sample 1, before this round's change) | 55 calls, 462 s: candidates 3 calls 120 s · categories 17 / 59 s · **descriptions 19 / 228 s** · culture 13 / 46 s · person kind 2 / 6 s · topic check 1 / 3 s | real stack |
| Drops decided before the description call (sample 1, cache-only replay of the same cache with the previous and the new code) | profile **identical** (no cache miss, so every kept prompt is byte-identical); calls 55 → 52 (3 descriptions ≈ 36 s at ~12 s each); the previous code's replay reproduces the real run exactly | real model outputs, deterministic replay |
| Sample 2, same check | sample 2 (23,520 events): new code 136 calls, 1,517 s — candidates 12 calls 682 s · music list 1 / 302 s · descriptions 21 / 247 s · culture 34 / 121 s · categories 20 / 73 s · aliases 37 / 49 s · person kind 6 / 25 s · same-entity 4 / 13 s · topic 1 / 4 s. Previous code replayed on the same cache (its 2 extra descriptions asked the real model): **identical profile**, 138 calls → 136. Profile: 41 interests (34 media, 4 culture, 3 hobbies), 3 likely-duplicate pairs, 30 roll-up ↔ member links, grounded 90%, labels 5/31/5, evidence valid 100%. Total time 1,517 s vs 2,284–3,155 s in §9–10: different machine load, **not attributed** to code | real stack |
| Golden replay (recording of `6a0c10e`) | 0 misses, 21/21 identical | real model outputs, deterministic replay |
| Backend unit / frontend | 292 passed / 55 passed; `tsc -b` clean; lint 1 pre-existing warning; build JS 356.9 kB (gzip 112.3 kB) | automated |
| `npm audit` / `pip-audit` | 0 / the known transitive pins (certifi, filelock, opentelemetry-api; fixes available, not bumped this round) | automated, **open** |

Sample 1 profile (baseline run of this round, same model and data as §9's v2 run): 16 interests (13 media — all of
them music artists — 2 culture roll-ups, 1 learning), 0 redundant pairs, 13 roll-up ↔ member links, 1 generic name,
grounded 88%, labels high 4 / medium 5 / low 7 (the low ones rest on one channel or thin support and are used only
after 맞아요), evidence valid 100%. 13 → 16 interests vs §9's v2 run with unchanged code: run-to-run spread of the model.

## 9. Results of the 2026-11-18 quality round (audit, profiler quality, workspace UI; commits `87feb2e`–)

**Audit.** One profiling pipeline is active (`app/profiler` via `usermodel/service.py`; the label/group pipeline,
extract import and extractor are gone, `grep` finds no caller). But the running instance's only profile was a model
of the retired pipeline (`engine` None, migrated unchanged, 11 interests) — no Takeout had been uploaded there, so
the dashboard showed the old pipeline's output. Now labelled "예전 방식" (profile header, session participant card).

**Same-data comparison** (real samples 1 and 2, analysis period 2026-07-13…10-13, `scripts/profile_eval.py`, counts
only; legacy = retired pipeline at `6a0c10e` with its own extractor and qwen2.5:7b-instruct; v1 = profiler as ported
(`fe7b00f`); v2 = this round; v1/v2 on qwen3:8b, shared cache so identical prompts are reused):

| | S1 legacy | S1 v1 | S1 v2 | S2 legacy¹ | S2 v1 | S2 v2 |
|---|---|---|---|---|---|---|
| interests | 8 | 12 | 13 | 14 | 42 | 43 |
| outside Entertainment & Media / Cultural | 2 learning | 0 | 1 learning | 4 | 1 | 2 |
| generic names (category / filler words only) | 2 | 1 | 1 | **7** | 1 | 1 |
| grounded (evidence mentions the name) | 50% | 92% | 85% | **0%** | 88% | 86% |
| likely duplicate pairs (roll-up ↔ own member excluded) | 0 | 0 | 0 | 5 | 6 | **2** |
| roll-up / taste ↔ member links (explicit hierarchy) | 0 | 10 | 10 | 0 | 27 | 31 |
| labels high / medium / low | – | 4/6/2 | 4/5/4 | – | 6/32/4 | 6/32/5 |
| evidence ids resolving to stored records | 100% | 100% | 100% | 100% | 100% | 100% |
| usable for recommendations (value ≥ 0.35, not rejected/hidden) | 5 | 10 | 9 | 12 | 38 | 38 |
| model calls · time | 6 · 135 s | 51 · 552 s | +1 call | 6 · 156 s | 139 · 2,284 s | +3 calls |
| 12 everyday Korean snippets with ≥ 1 retrieval link (links) | 2 (2) | 2 (2) | 2 (5) | 9 (14) | 6 (11) | 6 (14) |

¹ the retired import accepted at most 20,000 watch records: the 20,000 newest of the 23,520 in the period.
* The earlier v1 run of sample 1 through the API gave 15 interests / 67 calls, this one 12 / 51 with the same model
  and data: run-to-run spread of the model (noise), not a code difference.
* Root causes measured by a cache-only replay: (1) the lexical grounding gate removed 4 of the 5 non-media clusters
  that survived consolidation (sample 1: 27 media / 3 other candidates → 1 non-media cluster → dropped; sample 2:
  29 clusters incl. 5 hobby + 4 lifestyle → 1 survived) — fixed by the topic check, which kept 1 of 1 (S1) and 1 of
  3 (S2); (2) consolidation's top-20 cut was **not** the cause on these samples (S1 had 13 clusters; S2's selection
  already held 5 non-media), so the category reservation changed nothing here (it applies to larger histories);
  (3) four of S2's six "duplicates" were music tastes nested over their artists, now explicit members; one true
  duplicate (two video drama/film interests) remains because the model's same-entity check said "different".
* Trade-off: the retired pipeline's broad labels match more small talk (S2 9/12 snippets) than the profiler's
  specific interests (6/12); its labels were mostly generic and ungrounded. The synonym bridge raised the links per
  hit (S1 2 → 5, S2 11 → 14) but not the snippet count.

| Check | Result | Label |
|---|---|---|
| Backend unit | 287 passed (new: assessment, category reservation, taste members, core-name identity, topic check, live-conversation guard, legacy labelling) | automated |
| Golden replay (recorded on `6a0c10e`) | 0 misses, 0 unused, 21/21 identical after every backend commit | real model outputs, deterministic replay |
| Frontend | 55 tests (map layout: five fixed clusters, no overlap / inside the view for a 41-interest profile, edges only from real roll-up members; states; strength reasons; coverage text; dots); `tsc -b` clean; lint 1 pre-existing warning; build JS ~355 kB | automated |
| Browser journeys (headless Chromium 1187 with user-level libs from conda-forge; test server `:8001`, synthetic Takeout, real qwen3:8b for the build, qwen2.5 for recommendations) | 19/19 checks, 0 browser errors: empty state → profile created → Takeout zip uploaded through the file input (counts shown) → build 130 s / 9 calls → board lists all 7, detail shows real evidence → one-click 맞아요 stored as a new version → map draws all, node opens evidence → session + "지금 추천" → 3 cards in 18.4 s, 1 from A's profile ("IU 노래", linked by the synonym "노래") → explanation records profile v2 → reload keeps session and profile → phone shows "A 관심사 사용" and the card as "A의 관심사 (비공개)" → profile deleted, its directory gone | real stack, scripted browser |
| Screens at 1440 / 1180 / 760 px and phone 390 px | screenshots reviewed by eye (profile board, detail, map, data, live, explanation, phone); fixes made from them: map spacing / bounds, Korean coverage warnings, no % in the explanation | manual (screenshots) |
| Recommendation during a CPU-offloaded profile build | 60 s timeouts again (2/2 rounds) even with the build's Ollama at nice 10 (memory bandwidth) → builds now refused while a microphone streams into a session | real stack |
| Google OAuth with a real account; real phone camera / touch; dark mode screenshots | **not verified** | — |

## 10. Results of the 2026-11-18 interest-profiler replacement (branch `feat/term-refactor`, commits `a3d4da3`–)

Source: teammate branch `origin/feat/interest-profiler` (e3bbdc2, standalone `profiler/`, based on the old `main`);
its own suite: 74 passed in a scratch venv before porting. Environment: profile builds on `qwen3:8b` (Ollama 0.34.2,
private instance `scripts/run_llm.sh` on GPU 2, 127.0.0.1:11435; GPU 2 had ~4.1 GB free, so 2.6 of 5.5 GiB ran on the
GPU and the rest on the CPU); recommendations unchanged on the system Ollama `qwen2.5:7b-instruct`.

| Check | Result | Label |
|---|---|---|
| Backend unit | 274 passed (engine 55 ported + 8 upload; service/API 22; end to end 2; OAuth 11 incl. 5 new; profile slots 7) | automated |
| Golden replay (recorded on `6a0c10e` before any change, replayed after each backend commit) | 0 misses (13 prompts byte-identical), 0 unused answers, 21/21 sections identical — no ignored keys | real model outputs, deterministic replay |
| Ollama integration suite (9) | interest profiler test passed twice (152.6 s alone; 240.7 s while a real-data build shared the instance). Recommendation tests: first run 3 failed with `llm_timeout` (60 s) — it overlapped the CPU-offloaded profile build (load average ~34); on a quiet machine 3 more runs: 1/3 (load still ~14), 3/3, 3/3; prompt injection, LLM down, personalization on/off passed | real stack |
| Profiler integration on the real model (synthetic Takeout: 4 channels incl. a sensitive one, 2 music artists) | 9 model calls, 152.6 s; 7 interests (러닝, 일본 여행, K-pop roll-up, 2010년대 K-pop taste, IU, aespa, 에스파 직캠); the sensitive one dropped and counted; every interest's evidence resolves to stored records. Not merged: '에스파 직캠' (video) and 'aespa' (music) — the identity step only proposes a pair when an alias equals the other's full name (known limitation in the profiler's NOTES) | real stack + manual reading |
| Real data, sample 1 (real Takeout of person 1, through `POST /api/usermodel/takeout` on a test server `:8001` with its own `PROFILE_DIR` / `SESSION_DB_PATH`; counts only) | upload + parse 0.39 s: 1,891 cells, 1,873 read, 17 unreadable, 1 skipped; in the period 858 (YouTube 858, Music 0); dropped 434 ads, 581 out of period; stored events 858; build 480 s, 67 model calls; 15 interests (13 Entertainment & Media, 2 Cultural Affinities; labels high 4 / medium 7 / low 4; 2 roll-ups, 1 with aliases); evidence 28 channel + 19 video records, every interest has evidence and every id resolves | real stack |
| Real data, sample 2 (real Takeout of person 2, mostly YouTube Music; same test server; counts only) | upload + parse 6.6 s: 33,000 cells, 32,918 read, 0 unreadable, 82 skipped; in the period 23,520 (Music 16,678, YouTube 6,842); dropped 9,091 out of period, 307 removed videos; build 3,155 s (52.6 min), 142 model calls (700 video items in 12 chunks + 50 artists), while the integration suite shared the private instance; 41 interests (36 Entertainment & Media, 4 Cultural Affinities, 1 Hobbies; labels high 8 / medium 27 / low 6; sources music 20, video 16, both 5 = merged across tracks; 3 roll-ups, 4 with aliases); evidence 47 channel + 37 artist + 9 video records, every interest has evidence and every id resolves | real stack |
| Real data, validation + session (A = sample 1, B = sample 2, personalization on, typed Korean turns through the shared-session API) | A: one interest rejected, one hidden, one confirmed → revisions 1 → 4 (`patch` ×3), version 1 unchanged; neither excluded interest was listed or used. Session 1 (6 turns ending with "아 근데 … 일본 여행"): B had 2 links (exact + semantic) but both before the topic shift → `previous_topic`, so 1 conversation-only card (by design). Session 2 (4 turns on music): 1 card from **B's real, unanswered interest** (validation null, data source imported), refresh 13.7 s; evidence endpoint 8 records (music_history + watch_history); Interest Map with the used interest, 2 cited turns and revisions used A 4 / B 1; phone view of the evidence **redacted** (not marked shareable) | real stack |
| Frontend | 50 tests (1 new: profiler labels/summary); `tsc -b` clean; lint 1 pre-existing warning; build JS 345.9 kB (gzip 109.1 kB) | automated |
| Mobile role on the new routes | `POST/DELETE /api/usermodel/takeout`, `GET /api/usermodel/versions[/{n}]`, `DELETE /api/oauth/youtube/{slot}` → `forbidden` for a phone token (deny by default; the every-route test walks them) | automated |
| Secrets | no `.env`, client secret, token or Takeout file in any commit of any branch (incl. the teammate's); staged diffs scanned before each commit | automated (scan) |
| Dependencies | `lxml==6.1.3` added: no advisories. `pip-audit -r requirements.lock`: 20 advisories in 3 transitive pins (certifi, filelock — already known; opentelemetry-api 1.45.1 → 1.45.2, newly published) | automated, **open** |
| Google OAuth with a real participant account, real YouTube collection | **not verified** (no participant account in this session; mocked Google in tests) | — |
| Dashboard 프로필 tab in a browser (upload, evidence, versions, disconnect options) | **not verified** visually (no browser on this server); typed, unit-tested, built | — |

## 11. Results of the 2026-11-14 QR mobile join + roles (branch `feat/term-refactor`, commits `838ac13`–`3667de9`)

| Check | Result | Label |
|---|---|---|
| Backend unit | 219 passed (18 new in `test_mobile_join.py`, 2 in `test_voice.py`; old pairing tests replaced) | automated |
| Frontend | 49 tests (7 new: join hash, QR address, secure context, roles, phone routes, countdown, QR matrix finder patterns); `tsc -b` clean; lint 1 pre-existing warning; build JS 338.0 kB (gzip 106.8 kB; +qrcode-generator 2.0.4); `npm audit` 0 | automated |
| QR symbol decodes | matrix for `http://localhost:8000/#join=<43-char token>` decoded by OpenCV 4.10 `QRCodeDetector` (scratch venv) to the exact URL | automated, one-off |
| Real stack (test server `:8001`, own `SESSION_DB_PATH`, test-only access token, STT on CPU, diarization off, `MOBILE_JOIN_TTL_S=8`) | 21/21: QR issued without changing the active session; joined the scanned session; used / invalid / expired (410) QR refused; 8 operator APIs 403 for the phone; phone view only; operator stream 403; phone stream online on the dashboard; a new turn reached the phone stream; voice socket opened with the phone token; revoke closed the voice socket (`revoked`) and ended the event stream at once, token 401; fallback code joined; after a **real restart** the phone token restored the same session with the full transcript, active session unchanged, no session created | real stack, scripted |
| Golden replay (recorded on `841da17` in a temporary worktree, replayed on this branch) | 0 misses (13 prompts byte-identical), 0 unused answers, 21/21 sections identical after ignoring the added field `mobile` | real model outputs, deterministic replay |
| Test server logs | no tokens or transcript text; DB file 0600 | real stack |
| Scanning with a real phone camera, phone browser UI, QR readability on a projector | **not verified** (no phone on this server) | — |

## 12. Results of the 2026-11-13 persistence / UX refactor (branch `feature/term-cleanup`, commits `83eb4d7`, `16aa1d2`)

| Check | Result | Label |
|---|---|---|
| Backend unit | 202 passed | automated |
| Backend integration | 18 passed: Ollama 9/9 (cards read: travel + interest → "일본의 야경"; unrelated lunch talk stays conversation-only), GPU 9/9 | real stack + manual reading |
| New GPU test: voice session closed before any audio | fails on the old worker (`step_failed` → `diarization_failed`), passes with the fix | real stack |
| Golden replay (recording from `f22f2ad`) | 0 misses: all 13 prompts byte-identical; outputs equal apart from added fields and the removed per-person viewers `A`/`B` (now 422 on purpose) | real model outputs, deterministic replay |
| Frontend | 42 tests; `tsc -b` clean; lint 1 pre-existing warning; build JS 313.7 kB (gzip 97.1 kB) | automated |
| Real audio end to end (`term_eval --keep`, ko_conv_1, test server `:8001` with its own database) | 20 turns, named 19/19, overlap 1/1 U, CER 0.112, STT final 580 / 806 ms, 10 rounds applied, recommendation median 15.1 s (max 20.0 s) — same as before the refactor | real stack |
| Recovery after a **real backend restart** (process stopped and started on the same database) | same active session; transcript, cards (incl. one from B's interest), current topic identical; version 11 → 11 (never back); live status `paused` (not "recording"); reconnect with the last version gets nothing stale; paired device token still accepted, also by the voice socket; history: evaluation sessions 20 turns, unique segment ids with start/end ms, recommendations with model versions, events created → participant → recording → ended | real stack, scripted |
| Database files | dir 0700; `cuetube.db`, `-wal`, `-shm` 0600 | real stack |
| Test server logs | no transcript text (no Korean in logs); only warnings were the empty-session diarization error, now fixed | real stack |

What is kept and what restarts:

| Situation | Kept (server) | Restarts |
|---|---|---|
| Phone or MacBook reload, tab switch, closing the browser | session, transcript, cards, history, device pairing | event stream (reconnects with `since`); microphone if it was on |
| Phone screen locked / network drop | same | microphone stream (shown as "일시정지"; "대화 이어가기"), voice enrollment |
| WebSocket / event stream reconnect | same; nothing re-sent, nothing missed (`since=<version>`) | — |
| Backend restart | same (database); version continues | microphone, voice enrollment (embeddings are memory-only by design) |
| "새 세션" | previous session ended and kept as history | the conversation (new session) |

## 13. Results of the 2026-11-13 cleanup (branch `feature/term-cleanup`)

Environment: RTX 3090 server; STT faster-whisper large-v3-turbo fp16 on GPU 1; Streaming Sortformer v2.1 + TitaNet
on GPU 2; system Ollama `qwen2.5:7b-instruct` (prompt `rec-v3`) on GPU 0, shared with other jobs.

| Check | Result | Label |
|---|---|---|
| Backend unit tests | 200 passed | automated |
| Backend integration: Ollama | 9 passed (274 s); printed cards read: follow the conversation (running → running places; shift → travel), injection produced no card, personalization on gave an interest card ("야경") that is gone with it off | real stack + manual reading |
| Backend integration: GPU STT + diarization | 8 passed (91 s) | real stack |
| Golden replay (recorded before the cleanup on the pre-cleanup commit `f22f2ad`, replayed after) | 0 misses (all 13 prompts byte-identical), 0 unused answers, 23/23 sections identical after ignoring the removed fields `mode, profile_speaker, search, profile_name, feedback, video_id` | real model outputs, deterministic replay |
| Real audio end to end (`term_eval`, `:8001`, DEMO personas, enrollment B → A) | see table below | real stack |
| Frontend | 41 tests passed; `tsc -b` clean; lint: 1 warning (pre-existing, `useUserModel.ts`); build ok | automated |
| Bundle | JS 383.3 kB → 290.5 kB (gzip 119.0 → 91.4 kB); CSS rules 1083 → 330 lines | measured (same `npm run build`) |
| Test server log during the real-audio run | no warnings/errors; no Korean text (no transcript in logs) | real stack |
| `npm audit` | 0 vulnerabilities | automated |
| `pip-audit -r requirements.lock` | 19 advisories in 2 transitive pins: `certifi 2026.7.22` (fix 2026.10.18), `filelock 4.1.1` (fix 4.2.1); unchanged by this cleanup | automated, **open** |

Real audio, after the cleanup vs the last run before it (same files, same tool; "before" = 2026-11-13 run on the
pre-cleanup code, files 1–4, published in the archived evaluation notes):

| File | Turns (before → after) | Named single-speaker turns correct | Overlap turns marked U | CER (before → after) | STT final median / p95 (after) | Rounds applied | Recommendation latency median (max) |
|---|---|---|---|---|---|---|---|
| ko_conv_1 | 20 → 20 | 19/19 | 1/1 | 0.112 → 0.112 | 586 / 839 ms | 10 | 15.2 s (21.0 s) |
| ko_conv_2 | 19 → 19 | 16/16 | 3/3 | 0.183 → 0.183 | 625 / 977 ms | 10 | 16.8 s (20.5 s) |

* Before the cleanup, STT final latency was 516–613 ms median / 756–995 ms p95 over files 1–4: the after values are
  within that spread (noise).
* Recommendation latency was 29–30 s median in the earlier run with a real profile; it is 15–17 s now. Before, every
  committed utterance also triggered a cue-engine decision on the same system Ollama; that call no longer exists. GPU 0
  is shared with other jobs, so this difference is **observed, not attributed**.
* Cards shown in these runs were conversation-only (the read-speech content — news, real estate — does not touch the
  DEMO personas' interests), as in earlier runs.

## 14. Earlier measurements still valid (unchanged code paths)

| What | Result | Date |
|---|---|---|
| STT on 6 public clips (Korean FLEURS ×3, English LibriSpeech ×3), GPU 1 | large-v3-turbo: final 238 ms avg, CER ko 2.9% / en 4.3%, language 6/6, ~2.4 GB VRAM (small: 176 ms, 3.7/5.3%; medium: 324 ms, 2.9/4.3%) | 2026-10-14 |
| Diarization, model level (ko_conv_1..4, 40 ms streaming, collar 0.25 s) | DER 9.5 / 4.8 / 7.2 / 7.7%; full turns 19/19, 18/18, 17/17, 24/24; overlap turns 1/1, 1/1, 2/2, 2/2; short fragments mostly unknown | 2026-10-15 |
| Diarization compute | 34–43 ms per 0.48 s chunk; ~1.3 GB on GPU 2; TitaNet similarity same voice 0.88–0.92, different −0.01–0.42 | 2026-10-15 |
| Term app voice path, files 1–4 | named single-speaker turns 74/74, overlap turns marked U 8/8, enrollment worked in both orders | 2026-11-13 (pre-cleanup) |
| Typed check with a real Takeout profile (retired label/group pipeline) | "요즘은 일본 노래를 자주 들어요" → "J-POP 아티스트" from A's J-POP interest (exact match, evidence endpoint returned 8 records) | 2026-11-13 (pre-cleanup) |

## 15. Functional checklist (term project)

| Function | Status |
|---|---|
| Takeout watch history → interest profile (interest profiler) | real stack (two real Takeout samples through the upload API; qwen3:8b) |
| Google OAuth sign-in with a real participant account | **not verified** (mocked Google; needs a dedicated test account added as a test user, steps below). Revocation result handling verified against Google's real endpoint with an invalid token only |
| Real YouTube collection (subscriptions, likes, playlists) → same pipeline | **not verified** with Google (mocked in tests, incl. records feeding the profiler) |
| Evidence inspection (real records behind each interest, versions) | automated + real stack (API) + headless browser journey (synthetic data) |
| Source tracking (evidence per card) | automated + golden replay (evidence as A / B / operator identical) |
| Live audio → STT → automatic diarization → turns | real stack (`term_eval`, recorded audio streamed as one microphone) |
| Live phone microphone in a real conversation | **not verified** (no phone in this session; needs two people and a phone) |
| Conversation context / current topic | real stack (integration, `term_eval`) |
| Personalized recommendations | real stack (integration personalization on/off; golden replay with fixture personas bound as profiles) |
| Phone ↔ laptop state sync (event stream) | automated (`test_shared` streams) |
| QR mobile join (single-use 5-min token → session-bound device token, revocation, survives restart) | automated + real stack (incl. voice socket and event stream); phone camera / browser **not verified** |
| Mobile role limited server-side (allowlist, own session, phone view) | automated (every route) + real stack |
| Session persistence / restore after reload and backend restart | automated + real stack (real restart) |
| Validation (맞아요/아니에요/잘 모르겠어요, 숨기기) stored, rejected/hidden excluded (also as roll-up members), versions kept, revisions recorded | automated (incl. restart) + real stack (real Takeout profiles) |
| Interest Universe (profile map) from stored data | automated (layout, cache, privacy, geometry) + headless browser on synthetic profiles shaped like the real samples (screenshots reviewed); real profiles **not yet** (no completed real profile on the server this round) |
| No manual speaker selection anywhere | automated (API: no per-person viewer); no screen sends typed turns (the route is for tests / tools); UI by code review |
| Mobile layout | headless Chromium at 390 px (screenshots); a real phone (camera, touch, safe areas) **not verified** |

### Manual checks that need a person (not done by Claude: no account, no phone)

**Real Google OAuth + revocation** (dedicated Google test account, never a participant's without their consent):
1. Google Cloud console → OAuth consent screen: the account is listed under *Test users*; scope list shows only
   `.../auth/youtube.readonly`; the client file is in `cuetube/data/` (or `YOUTUBE_OAUTH_CLIENT_FILE`).
2. Test server: `CUETUBE_PORT=8000` is the redirect registered by default (`YOUTUBE_OAUTH_REDIRECT_URI`); use a
   separate `PROFILE_DIR` / `SESSION_DB_PATH`. Laptop: `ssh -L 8000:127.0.0.1:8000 <server>`.
3. Dashboard → 프로필 → "YouTube 계정 연결" → the consent screen must list only "YouTube 계정 보기" (read-only). Approve.
4. Back in the app: "YouTube 연결됨", counts of subscriptions / likes / playlist items; `ls -l <slot>/youtube_oauth.json`
   shows `-rw-------`; `grep -c ya29 server.log` and `grep -c 1// server.log` are 0 (no access / refresh token logged).
5. "연결 해제" → the notice must say "Google 계정의 YouTube 읽기 권한도 취소했어요" (`revoked`). Check
   myaccount.google.com/permissions: the app is gone. Then reconnect, delete the whole profile (프로필 삭제): same notice,
   profile directory gone. A revoked refresh token must fail: re-sync is impossible (no token) and the old token, if
   copied beforehand for the test, gets `invalid_grant` at `oauth2.googleapis.com/token`.
6. Network failure case: block outbound HTTPS briefly (or unplug) before "연결 해제": the notice must be the warning
   ("확인하지 못했어요 … 직접 해제") and the local token must still be gone.

**Physical phone** (Android Chrome + `adb reverse tcp:8000 tcp:8000`, or iOS Safari through an SSH app's port
forwarding; the server is never exposed):
1. Laptop: start the stack, 새 세션 → 📱 휴대폰 연결 (QR). Phone: scan → the session's conversation screen opens.
2. On the phone, open `http://localhost:8000/#operator` and `/api/usermodel`: must be refused (401/403, QR screen).
3. 대화 시작 → allow the microphone → A, B voice enrollment → talk 2–3 minutes: transcript lines appear with A / B,
   topic cards update on phone and laptop.
4. Lock the phone 10 s, unlock: the phone must show "일시정지" (no claim of background recording); 대화 이어가기 resumes
   (re-enroll voices).
5. Airplane mode 10 s, back: "연결 끊김 → 다시 연결됨"; refresh the page: same session and history.
6. End the session on the laptop: the phone shows "이 대화는 노트북에서 끝났어요"; the session is in 기록 with its turns.
7. Check readability: safe areas (notch, home bar), the keyboard does not cover the input, buttons ≥ 44 px, cards readable.

## 16. Known issues

* Voice enrollment has to be repeated whenever the microphone stream restarts (speaker embeddings are never stored).
* The phone and dashboard UIs were checked in a headless Chromium (user-level libraries and CJK fonts from conda-forge in
  a scratch directory, not installed system-wide) and by tests; a real phone (camera, touch, bottom sheet, safe areas)
  is not verified.
* The diarization venv (NeMo 3.0.0 pinned) has dependency advisories that cannot be patched there (fsspec, hydra-core,
  lightning); the worker receives local audio only and is not network-exposed.
* Recommendation rounds take 15–30 s on the shared system Ollama; `scripts/run_llm.sh` (private instance on GPU 2) is
  faster when GPU 2 has ~6 GB free.
* Speaker attribution on natural speech from one phone microphone (distance, noise, similar voices) is not measured;
  fast turn-taking and overlap become U by design.
* OAuth apps in testing mode: refresh tokens expire after 7 days.
* Combining the live talk with YouTube interests (§3e, §3f, §3g): meaning links raised linked rounds from 6 to 11 of 13 in
  one replayed dialogue. Flow fit is now a filter (`off_flow`), not a score, with a threshold borrowed from meaning links;
  a bare interest name is no longer shown as a topic, but a topic that builds on a private interest still shows its field
  on the shared phone (by design). Thresholds are tuned on a small synthetic set.
* No common ground (§3g): handled by prompt rules and an owner cap. Besides the hand-written bridge table, pairs close in
  meaning now count (§3n), but conservatively: on the held-out synthetic half recall is 0.50 (e.g. 사진 / 영상 편집,
  헬스 / 홈트레이닝 are still "none"); the rule comes from 18 small synthetic profile pairs, not real profiles (real ones have 14–40 interests, where mutual best is harder to reach). The talk ↔ interest
  meaning links (§3f) still embed the fine label ("드라마/영화/애니메이션"), which pulled unrelated texts together in this
  model; not re-measured.
* Card answers (talked / skip) are collected, but no two-person study has been run yet.
* Midterm-feedback round (§3q): the common-interest slot only helps when the model wrote a candidate on the common
  interest; when it writes none, `COMMON_RULES` asks for one but nothing forces it. The fallback card appears only when
  the screen is empty in a lull (old cards stay otherwise). The stray foreign letters in topics ("여행지에서 러ня") are
  fixed (§3r).
* Rename (§3r): a venv moved by `scripts/move_from_topicflow.py` keeps the old path in its bin/ scripts (`pip`, `pytest`
  shebangs) and in `pyvenv.cfg`'s `command` line; `.venv/bin/python -m ...` works. The data format marker
  `topicflow-youtube-extract` in old extract files (retired import, test fixtures) keeps its old name on purpose.
* Optional Claude (§3h): the running server picks up the key and the SDK only after a restart; the spend ledger uses the
  server's local date and prices from 2026-11 (update `app/llm_router.CHOICES` if prices change). Every call reserves the
  most it can cost before it starts (§3o), so parallel calls cannot pass the daily cap; the reservation is pessimistic
  (prompt ≤ 2 tokens per character, full `max_tokens` out), so near the cap calls fall back to the local model a little
  early. Answers over the removed list / string limits are cut to them (§3l), not rejected; strings are cut at a word
  boundary (§3m). Profile-build answers have their own cap, `CUETUBE_CLAUDE_PROFILE_MAX_TOKENS` (8192; §3o). Checked
  with real Claude Haiku calls (§3l, §3m); the reservation and the profile cap only with fakes.
  The SDK retries a failed attempt itself (suggestions 1 retry, profile build 2) and only the final answer is charged:
  an attempt that timed out after Anthropic finished it may be billed without reaching the ledger, so the real spend can
  exceed the ledger by at most one (suggestions) or two (profile build) attempts per call (5xx / overload failures are
  not billed). The suggestion model is chosen in the "새 세션" step and kept for the session (user decision
  2026-12-13; tests in `test_session_flow.py`: chosen with the session and remembered for the next, unknown / unconfigured
  choice refused before anything changes, "이어가기" restores the session's model, a mid-session API change starts no round).
  Golden: a baseline recorded at `6decd47` (system Ollama qwen3:8b, 26 exchanges) replays identically with this change
  (0 misses); the older scratch baseline predates `8b79ef6`, which changed prompts with a bridge.
* The reason call runs before the next suggestion round can start (cards first, reasons ~15–20 s later). Measured
  (§3o): starting the next suggestion call while the reason call runs gives no gain on the shared Ollama, which serves
  one request at a time (cycle 39.9 s serial vs 38.8 s overlapped, the suggestion then waits behind the reason); kept
  serial. Revisit with a private Ollama that serves requests in parallel (`OLLAMA_NUM_PARALLEL`) or with Claude.
* The wrong-code and wrong-login limits (`chat/devices.py`: 20 wrong join codes / tokens and 10 wrong logins per window,
  all clients together) also work as a lockout: anyone who can reach the port can keep the operator from logging in
  or a phone from joining for the rest of the window. Not changed: the server is reached only through an SSH tunnel,
  and a per-client limit cannot tell clients apart behind it (review finding L3, 2026-12-12).
* Dashboard layout fix (2026-12-13, from a user screenshot): the voices row no longer squeezes its sentence to one
  character per line, and the conversation flow is a readable list. Headless Chromium at 1440×900, 1100×800 and 390×844 on a
  `:8001` test server with typed synthetic turns; the events stream was answered with that session's state plus an attached
  voice link (no microphone there). Checked: no horizontal overflow, no page errors, no raw reason codes. Screenshots read.
* A Claude key without `CUETUBE_ACCESS_TOKEN` stops `python -m app` before it binds (exit code 2, one log line):
  review finding L2, user decision 2026-12-13; test `test_a_claude_key_without_authentication_refuses_to_start`
  (fails on the previous commit). CLAUDE.md's security section now says what authentication exists.
* In-memory copies of interest names (cached meaning pairs, embedded texts) are dropped when a profile or its data is
  deleted (review note, 2026-12-12; test `test_deleting_profile_data_drops_the_in_memory_caches_of_interest_names`);
  the running sessions' own copies of profiles stay until the session is erased or the server restarts.
* `GET /api/usermodel/interests/{id}/evidence` answers 422 for the test personas' interest ids (`s_<persona>_<n>`,
  `tests/persona_support.py`): the route accepts only real ids (`i_` + 8 hex). Not changed: widening the pattern
  loosens input validation, and renaming the fixture ids changes the golden recording's prompts.
* Interest profiling is slow when qwen3:8b does not fit on a free GPU: 92 % of a build is token generation on the
  CPU-resident layers (§7; 432 s for 858 events, 1,428 s for 23,520 with 15/37 layers on GPU 2). Split over GPU 1 + 2
  (`LLM_GPU=1,2`, only while the voice stack is off) it takes 91 s / 400 s. qwen3:4b fails on the current prompts.
  Otherwise build profiles the day before a demo, one at a time. Two builds on the same Ollama (e.g. a test server and
  :8000) slow each other down and make Ollama restart its runner between context sizes: run one at a time. The CPU-offloaded build also slows the recommender on the system Ollama (60 s timeouts seen during a build):
  do not build profiles during a live session.
* One likely cross-script duplicate on sample 2 (a Hangul name and an English-word artist name) is not merged: the
  8B model's alias step does not know the other spelling, and its same-entity check is unreliable on arbitrary pairs
  (§7). The person can hide one of the two.
* Interest Universe: checked on synthetic profiles shaped like the real samples; not yet on a real profile. Labels show
  progressively with zoom (8 at the overview); on a phone-width screen the minimap is hidden.
* Profiler quality limits (measured on the real samples, §7–9): media-heavy histories still give few non-media
  interests (most non-media candidates have one day of support); the model's same-entity check sometimes keeps two
  spellings apart ('에스파 직캠' / 'aespa' on synthetic data, one drama pair on sample 2); evidence trimming is lexical;
  specific interests match casual talk less often than broad labels did. Capped interests (`low`) are used only
  after 맞아요.
* Models built by the retired pipeline (before 2026-11-18) stay readable and their answers carry over by name, but they
  cannot be rebuilt: upload the Takeout file again. Old slots keep a one-time backup `user_model.v1.bak` (0600) until
  their data is deleted.
* QR address defaults to `http://localhost:8000`: the phone needs `adb reverse` (Android, USB or Wi-Fi adb after one USB connection — not yet verified on a real phone) or an SSH app. A LAN/HTTPS
  setup (`MOBILE_BASE_URL`) needs approval and a certificate the phone trusts; not set up.
* A phone stays bound to the session it scanned: after "새 세션" on the dashboard it must scan the new QR.
* `term_eval` creates a session ("새 세션"), which ends the server's active session: run it against a test server with
  its own `SESSION_DB_PATH`.
* Old `backend/.env` files may still contain removed keys (`CUE_*`, `EXPLORE_*`, `YOUTUBE_SEARCH_*`,
  `VOICE_STORE_TRANSCRIPTS`, `RECOMMEND_TRIGGER`, `PROFILE_MAX_UPLOAD_BYTES`); they are ignored. A transcript database written by the old code
  (`backend/data/live_voice.db`) is no longer used; it is not deleted automatically.
* Remaining technical debt (2026-11-19 cleanup, ARCHITECTURE.md §8): `api/client.ts` mirrors the backend schemas by
  hand (a schema change needs both sides; `test_client_schemas.py` checks the field names and literal unions of the
  Pydantic models, but responses built as plain dicts - usermodel state, jobs, devices, universe - are not checked); the retired-pipeline
  confidence formula stays for old models and the test personas; `profile/` · `usermodel/` · `profiler/` have similar
  names for different jobs (slots · profile contract and service · inference engine); this file keeps every round's results, so it is long.
* An untracked, git-ignored virtualenv `cuetube/frontend/backend/.venv` (17 MB, dated 2026-10-14, origin unknown) is not
  used by anything; it can be deleted by hand (not deleted here: deleting needs the user's approval).

