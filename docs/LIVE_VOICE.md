# Live Voice, speaker diarization and Cue Engine — design reference

Engineering reference for `topicflow/backend/app/voice/`, `backend/diar/` and `backend/app/cue/`. User-facing
instructions are in `topicflow/README.md` (Korean); measurements in `docs/EVALUATION.md`; decisions in
`docs/DECISIONS.md`. Source code wins if this file disagrees with it.

## WebSocket protocol v1 (`/api/voice/ws`, details in `backend/app/voice/protocol.py`)

- Client → server: first message `session.start` (`language` auto|ko|en, VAD overrides, `diarization`, `cue`
  settings), then binary frames `[uint32 LE seq][PCM16 LE mono 16 kHz]` (40 ms in the browser), text
  messages `session.config`, `cue.config|trigger|force|dismiss|reset`, `session.stop`.
- Server → client: every event has `protocol`, `session_id`, `event_seq` (per session, increasing),
  `server_time` (wall clock). `*_ms` without prefix = **audio time** (samples since the first accepted frame);
  `stt_ms` / `queue_ms` / `latency_ms` / `decision_ms` = server monotonic clock; `audio_seq` / `trigger_seq` let
  the browser measure latency on its own clock.
- Events: `session.ready`, `audio.status` (2/s), `vad.speech_start|end`, `transcript.partial` (provisional,
  replaced by higher `revision` of the same `utterance_id`), `transcript.final` (exactly once per utterance),
  `transcript.empty`, `speaker.registered|change|revised`, `diarization.status`, `cue.context|state|decision|
  update|suppressed|config|reset`, `session.error`, `session.stopped`.
- Changes must stay additive (new optional fields / events only).

## Audio pipeline (one session = one WebSocket)

receiver (validates frames: size, sequence, bounded 5 s inbound queue; overruns counted, never blocks) →
processor task (VAD in a worker thread, 32 ms Silero windows, utterance segmentation; the same frames, in the
same order, go to the diarization worker) → shared `SttScheduler` (one GPU thread for all sessions: finals before
partials, one pending partial per session, stale partials skipped) → events. Partials re-transcribe the growing
utterance every ~0.7 s (greedy); faster-whisper has no native streaming decoder. Its own `vad_filter` is off.

## Speaker diarization

Pipeline: accepted PCM → worker process (`backend/diar/sortformer_worker.py`, own venv, pinned with
`CUDA_VISIBLE_DEVICES`) → Streaming Sortformer v2.1 (80 ms frames × 4 model speakers, chunk 0.48 s + right
context 0.56 s) + TitaNet voice similarity → `SpeakerTimeline` on the session's sample timeline →
`SpeakerManager` → A / B / unknown.

- **Registration:** a model speaker gets a label after `DIAR_REGISTER_MIN_MS` (1.2 s) of clean (non-overlapped)
  speech: first confident voice = A, second = B. Labels never change within a session.
- **Split voices:** Sortformer sometimes gives a new speaker's first turn a separate model index. The worker
  keeps a TitaNet centroid per model speaker (clean runs ≥ 1 s); a model speaker whose voice matches an existing
  label (cosine ≥ 0.6) is aliased to it. A third voice never gets a label (`unknown`, `extra_speaker`). Only
  similarities leave the worker; embeddings stay in its memory for the session and are never stored.
- **Utterance attribution:** frames inside the VAD utterance; one speaker ≥ 75% of speaker activity → that
  label; `confirmed` if ≥ 0.8 s and confidence (share × mean probability) ≥ 0.6, else `provisional`. Two
  substantial speakers → `unknown` (`multiple_speakers`) with `speaker_segments`. Turn order is never used.
- **Finals** wait up to `DIAR_FINAL_WAIT_MS` (1.5 s) for speaker coverage; later evidence emits
  `speaker.revised` (same `utterance_id`). The DB keeps the commit-time prediction (`speaker_id`), the latest
  model value (`speaker_current`) and every revision (`voice_speaker_revisions`).
- **Reconnect** = new session = fresh speaker cache (A = first confident voice of the new session).
- **Manual corrections** (`POST /api/voice/sessions/{sid}/utterances/{uid}/speaker`, same Origin only) are stored
  as `corrected_speaker` and never change the model state.
- NeMo creates tensors on the *current* CUDA device: the model must run as `cuda:0` inside a pinned process
  (another index crashes with "illegal memory access" at the first speaker-cache compression).

## Forwarding finals to the chat tab

Finals only, in order, at most once, serialized behind the conversation's in-flight turn. Speaker = researcher
correction > model A/B; `unknown` waits 4 s for a revision, then is held (sendable by hand, appended at the end).
Turns already sent are never edited (append-only); later revisions are shown and published on the bus.

## Cue Engine (`backend/app/cue/`)

Input: `UtteranceEvent` from the voice bus or the simulator REST API — both call `CueEngine.ingest`.

1. **State** (`state.py`): last 10 utterances in the prompt; older context survives as evidence-linked topics,
   interests (must cite an utterance of that person), concepts; observed questions; shown keywords. A version
   number increases on every relevant change (new utterance, speaker revision, assisted-speaker change, reset).
2. **Gates** (no LLM): `insufficient_context` (< 3 meaningful utterances), `cue_visible`, `cooldown` (20 s),
   `user_awaiting_answer` (the assisted user's last utterance was a question).
3. **Stage 1 (WHEN):** state update + `NO_SUPPORT_NEEDED | HOLD_FOR_NEXT_TURN | SUPPORT_NOW |
   SUPPRESS_AS_REDUNDANT`, one-sentence reason, candidate category. Compact one-line JSON.
4. **Stage 2 (WHAT, SUPPORT_NOW only):** one suggestion = keyword + brief text + source concepts (+ evidence).
5. **Validation:** rejected, never truncated (length, sentence/command endings, symbols, generic connections
   that repeat a source, evidence ids must exist); exact and near-duplicate suppression; the visual graph is
   built deterministically from the same suggestion.
6. **Lifecycle:** one visible cue; `displayed → expired (20 s) | replaced | dismissed`; `suppressed`
   candidates are logged. Results computed for an older version are discarded (`stale`); one evaluation per
   session at a time, newer utterances coalesce; one LLM request at a time with a bounded wait.

Categories (provisional research constructs, `CUE_CATEGORIES`): concept_connection, analogy, interest_alignment,
question_direction, topic_transition. The cue LLM can run on a private Ollama instance (`scripts/run_cue_llm.sh`);
the backend warms it at startup (same `num_ctx` as the requests) and `CUE_KEEP_ALIVE` controls residency.
