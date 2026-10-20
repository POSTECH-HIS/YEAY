"""Cue Engine: when (decision), what (content) and the lifecycle of conversational cues, per conversation.

Input is the shared UtteranceEvent schema, from live voice (bus) or from the text simulator (REST): both call
CueEngine.ingest, so there is one implementation. Evaluation runs after committed (final) utterances only;
partial transcripts never trigger it (a hook for early prediction can be added at `ingest_partial`).

Per evaluation:
  1. deterministic gates (cheap, no LLM): disabled / manual mode, minimum context, a cue is still visible,
     cooldown since the last cue -> NO_SUPPORT_NEEDED or HOLD_FOR_NEXT_TURN
  2. stage-1 LLM: state update + decision (+ candidate category)          [skipped for Force Generate]
  3. stage-2 LLM (SUPPORT_NOW only): cue content -> strict validation -> duplicate check -> display
Every step re-checks the context version; a result computed for an older version is discarded ("stale").

Concurrency: one evaluation per session at a time. Utterances arriving meanwhile only mark the session dirty;
when the running evaluation ends, one more runs on the newest context (coalescing). The LLM client has its own
small semaphore with a timeout, so enabling cues can never build an unbounded inference queue.
"""

import asyncio
import logging
import secrets
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from ..ollama_client import LLMError
from ..voice.protocol import SpeakerRevisionEvent, UtteranceEvent, utc_now_iso
from .llm import CueInvalid, CueLLM, build_context, build_visual, conversation_language, cue_messages, decision_messages, validate_cue
from .schemas import CATEGORIES, CueConfig, CueConfigUpdate, CueRecord, DecisionRecord, Trigger
from .state import ConversationState

log = logging.getLogger("topicflow.cue")

Sink = Callable[[str, dict[str, Any]], Awaitable[None]]


def _ms(since: float) -> int:
    return round((time.monotonic() - since) * 1000)


@dataclass
class CueTiming:
    min_utterances: int = 3  # meaningful utterances before any LLM evaluation
    cooldown_s: float = 20.0  # after a cue is displayed, automatic evaluation waits this long
    display_s: float = 20.0  # a displayed cue expires after this
    duplicate_window_s: float = 600.0  # same keyword is not shown again within this window
    categories: tuple[str, ...] = CATEGORIES
    allow_force: bool = False  # development-only "Force Generate"


@dataclass
class _Request:
    trigger: Trigger
    utterance_id: str | None
    event_mono: float  # when the triggering utterance was committed (or the button pressed)
    done: list[asyncio.Future] = field(default_factory=list)


class CueSession:
    MAX_LOG = 200

    def __init__(self, sid: str, source: str, llm: CueLLM | None, timing: CueTiming, sink: Sink | None, config: CueConfig | None = None, window: int = 10):
        self.sid = sid
        self.source = source  # "voice" | "text"
        self.llm = llm
        self.timing = timing
        self.config = config or CueConfig()
        self.state = ConversationState(window=window)
        self._sink = sink
        self.current: CueRecord | None = None
        self.cues: deque[CueRecord] = deque(maxlen=self.MAX_LOG)
        self.decisions: deque[DecisionRecord] = deque(maxlen=self.MAX_LOG)
        self.events: deque[dict] = deque(maxlen=self.MAX_LOG)  # for clients without a socket (text simulator)
        self.event_seq = 0
        self._pending: _Request | None = None
        self._runner: asyncio.Task | None = None
        self._expiry: asyncio.TimerHandle | None = None
        self._display_mono: float | None = None
        self._sink_tasks: set[asyncio.Task] = set()
        self.closed = False
        self.metrics = {"evaluations": 0, "llm_decisions": 0, "gated": 0, "support_now": 0, "displayed": 0, "suppressed": 0,
                        "stale_discarded": 0, "coalesced": 0, "errors": 0}

    # ---------------------------------------------------------------- input

    def add_utterance(self, ev: UtteranceEvent) -> _Request | None:
        """Adds a committed utterance; in auto mode schedules an evaluation (returns its request)."""
        utt = self.state.add(source_id=ev.utterance_id, speaker=ev.speaker, speaker_status=ev.speaker_status, text=ev.text,
                             language=ev.language, source=ev.source, audio_start_ms=ev.audio_start_ms, audio_end_ms=ev.audio_end_ms)
        self._emit("cue.context", {"utterance": self.state.utterance_view()[-1], "context_version": self.state.version})
        if self.config.enabled and self.config.mode == "auto":
            return self.request("utterance", utt.id, utt.received)
        return None

    def revise_speaker(self, ev: SpeakerRevisionEvent) -> bool:
        """A speaker revision/correction of an utterance in the context invalidates pending evaluations."""
        utt = self.state.revise_speaker(ev.utterance_id, ev.speaker, ev.status)
        if utt is None:
            return False
        self._emit("cue.context", {"revised": {"id": utt.id, "speaker": utt.speaker}, "context_version": self.state.version})
        return True

    def configure(self, update: CueConfigUpdate) -> CueConfig:
        changes = update.model_dump(exclude_none=True)
        if "assisted_speaker" in changes and changes["assisted_speaker"] != self.config.assisted_speaker:
            self.state.version += 1  # different perspective: pending results no longer apply
        self.config = self.config.model_copy(update=changes)
        if not self.config.enabled and self.current is not None:
            self._end_current("dismissed", "engine_disabled")
        self._emit("cue.config", self.config.model_dump())
        return self.config

    # ---------------------------------------------------------------- evaluation scheduling

    def request(self, trigger: Trigger, utterance_id: str | None = None, event_mono: float | None = None) -> _Request:
        req = _Request(trigger, utterance_id, event_mono if event_mono is not None else time.monotonic())
        if self._pending is not None:  # coalesce: newest context wins, earlier waiters get the newest result
            req.done = self._pending.done
            self.metrics["coalesced"] += 1
        self._pending = req
        if self._runner is None or self._runner.done():
            self._runner = asyncio.create_task(self._run())
        return req

    async def wait(self, req: _Request, timeout_s: float = 30) -> DecisionRecord | None:
        fut = asyncio.get_running_loop().create_future()
        req.done.append(fut)
        if self._runner is None or self._runner.done():  # finished before we started waiting
            return self.decisions[-1] if self.decisions else None
        try:
            return await asyncio.wait_for(fut, timeout_s)
        except TimeoutError:
            return None

    async def _run(self) -> None:
        while self._pending is not None and not self.closed:
            req, self._pending = self._pending, None
            try:
                record = await self._evaluate(req)
            except asyncio.CancelledError:  # session closed: waiters get "no decision" (as on their timeout)
                waiting = req.done + (self._pending.done if self._pending is not None else [])
                self._pending = None
                for fut in waiting:
                    if not fut.done():
                        fut.set_result(None)
                raise
            except Exception as exc:  # the engine must never take the conversation down
                log.error("cue evaluation failed: %s", type(exc).__name__)
                record = self._record(req, self.state.version, stage="error", decision="NO_SUPPORT_NEEDED", reason="internal_error", outcome="error")
            for fut in req.done:
                if not fut.done():
                    fut.set_result(record)

    # ---------------------------------------------------------------- the pipeline

    async def _evaluate(self, req: _Request) -> DecisionRecord:
        self.metrics["evaluations"] += 1
        version = self.state.version
        t = self.timing
        now = time.monotonic()
        force = req.trigger == "force"
        if force and not t.allow_force:
            return self._record(req, version, stage="gate", decision="NO_SUPPORT_NEEDED", reason="force_disabled", outcome="no_cue")
        if not self.config.enabled:
            return self._record(req, version, stage="gate", decision="NO_SUPPORT_NEEDED", reason="disabled", outcome="no_cue")
        if self.llm is None:
            return self._record(req, version, stage="gate", decision="NO_SUPPORT_NEEDED", reason="llm_unavailable", outcome="no_cue")
        if not force:
            if self.state.meaningful() < t.min_utterances:
                return self._gate(req, version, "NO_SUPPORT_NEEDED", "insufficient_context")
            if req.trigger == "utterance":
                if self.current is not None:
                    return self._gate(req, version, "HOLD_FOR_NEXT_TURN", "cue_visible")
                if self.state.last_cue_at is not None and now - self.state.last_cue_at < t.cooldown_s:
                    return self._gate(req, version, "HOLD_FOR_NEXT_TURN", "cooldown")
                last = self.state.utterances[-1] if self.state.utterances else None
                if last is not None and last.is_question and last.speaker == self.config.assisted_speaker:
                    # the user just asked something and is waiting for the partner's answer: not a moment to interrupt
                    return self._gate(req, version, "HOLD_FOR_NEXT_TURN", "user_awaiting_answer")

        context = build_context(self.state, self.config.assisted_speaker, [k for k, _ in self.state.shown_keywords])
        valid_ids = self.state.ids()
        n_ctx = len(self.state.recent())
        info: dict[str, Any] = {"context_utterances": n_ctx, "model": self.llm.model}
        queued = time.monotonic()

        # ---- stage 1: WHEN
        if force:
            decision, reason, category, evidence = "SUPPORT_NOW", "force_generate (development)", self._force_category(), sorted(valid_ids)[-3:]
        else:
            try:
                res = await self.llm.decide(decision_messages(context, t.categories))
            except LLMError as exc:
                self.metrics["errors"] += 1
                return self._record(req, version, stage="error", decision="NO_SUPPORT_NEEDED", reason=exc.error_type, outcome="error", **info)
            info |= {"decision_ms": res.ms, "queue_ms": max(0, _ms(queued) - res.ms), "prompt_tokens": res.stats.get("prompt_tokens"),
                     "output_tokens": res.stats.get("output_tokens"), "event_to_decision_ms": _ms(req.event_mono)}
            self.metrics["llm_decisions"] += 1
            if self.state.version != version:  # newer conversation state: do not apply anything from this result
                self.metrics["stale_discarded"] += 1
                return self._record(req, version, stage="llm", decision=res.value.decision, reason=res.value.reason, outcome="stale", **info)
            out = res.value
            dropped = self.state.apply_update(out.state)
            self._emit("cue.state", self.snapshot_state() | {"dropped_items": dropped})
            decision, reason, category = out.decision, out.reason.strip(), out.category
            evidence = [i for i in dict.fromkeys(out.evidence_utterance_ids) if i in valid_ids]
            if decision == "SUPPORT_NOW" and (category == "none" or category not in t.categories):
                decision, reason = "HOLD_FOR_NEXT_TURN", f"no allowed category ({category}); {reason}"
            if decision != "SUPPORT_NOW":
                return self._record(req, version, stage="llm", decision=decision, reason=reason, category=None if category == "none" else category,
                                    evidence=evidence, outcome="no_cue", **info)
        self.metrics["support_now"] += 1

        # ---- stage 2: WHAT
        try:
            gen = await self.llm.generate(cue_messages(context, category, reason, self.config.assisted_speaker, conversation_language(self.state)))
        except LLMError as exc:
            self.metrics["errors"] += 1
            return self._record(req, version, stage="error", decision="SUPPORT_NOW", reason=exc.error_type, category=category, evidence=evidence, outcome="error", **info)
        info |= {"generation_ms": gen.ms, "cue_prompt_tokens": gen.stats.get("prompt_tokens"), "cue_output_tokens": gen.stats.get("output_tokens")}
        if self.state.version != version:
            self.metrics["stale_discarded"] += 1
            return self._record(req, version, stage="llm", decision="SUPPORT_NOW", reason=reason, category=category, evidence=evidence, outcome="stale", **info)
        decision_id = "d_" + secrets.token_hex(4)
        try:
            cue = validate_cue(gen.value, valid_ids, category)
        except CueInvalid as exc:
            return self._suppress(req, version, decision_id, reason, category, evidence, exc.reason, info)
        redundant = self.state.is_redundant(cue.keyword, t.duplicate_window_s)
        if redundant and not force:
            return self._suppress(req, version, decision_id, reason, category, cue.evidence_utterance_ids, redundant, info,
                                  decision="SUPPRESS_AS_REDUNDANT", keyword=cue.keyword)
        record = CueRecord(
            id="c_" + secrets.token_hex(4), state="candidate", category=category, keyword=cue.keyword, brief_text=cue.brief_text,
            visual=build_visual(cue), evidence_utterance_ids=cue.evidence_utterance_ids, decision_id=decision_id, context_version=version,
            forced=force, created_at=utc_now_iso(), assisted_speaker=self.config.assisted_speaker,
        )
        self._display(record)
        info["event_to_display_ms"] = _ms(req.event_mono)
        return self._record(req, version, stage="llm", decision="SUPPORT_NOW", reason=reason, category=category,
                            evidence=cue.evidence_utterance_ids, outcome="displayed", cue_id=record.id, decision_id=decision_id, **info)

    def _force_category(self) -> str:
        return self.timing.categories[0]

    def _gate(self, req: _Request, version: int, decision: str, reason: str) -> DecisionRecord:
        self.metrics["gated"] += 1
        return self._record(req, version, stage="gate", decision=decision, reason=reason, outcome="no_cue", event_to_decision_ms=_ms(req.event_mono))

    def _suppress(self, req, version, decision_id, reason, category, evidence, why, info, decision="SUPPORT_NOW", keyword=None) -> DecisionRecord:
        self.metrics["suppressed"] += 1
        self._emit("cue.suppressed", {"decision_id": decision_id, "reason": why, "keyword": keyword, "category": category})
        return self._record(req, version, stage="llm", decision=decision, reason=reason, category=category, evidence=evidence,
                            outcome="suppressed", suppression=why, decision_id=decision_id, **info)

    def _record(self, req: _Request, version: int, *, stage: str, decision: str, reason: str, outcome: str, category: str | None = None,
                evidence: list[str] | None = None, suppression: str | None = None, cue_id: str | None = None, decision_id: str | None = None,
                **info: Any) -> DecisionRecord:
        rec = DecisionRecord(
            id=decision_id or "d_" + secrets.token_hex(4), trigger=req.trigger, trigger_utterance_id=req.utterance_id, context_version=version,
            stage=stage, decision=decision, reason=reason, category=category, evidence_utterance_ids=evidence or [], cue_id=cue_id,
            outcome=outcome, suppression=suppression, at=utc_now_iso(), **{k: v for k, v in info.items() if k in DecisionRecord.model_fields},
        )
        self.decisions.append(rec)
        self._emit("cue.decision", rec.model_dump())
        # metadata only in logs: never utterance or cue text
        log.info("cue decision %s %s/%s outcome=%s decision_ms=%s generation_ms=%s", rec.trigger, rec.stage, rec.decision, rec.outcome,
                 rec.decision_ms, rec.generation_ms)
        return rec

    # ---------------------------------------------------------------- lifecycle

    def _display(self, record: CueRecord) -> None:
        if self.current is not None:
            self._end_current("replaced", "newer_cue")
        record.state = "displayed"
        record.displayed_at = utc_now_iso()
        record.representation = self.config.representation
        self.current = record
        self._display_mono = time.monotonic()
        self.cues.append(record)
        self.state.remember_shown(record.keyword)
        self.metrics["displayed"] += 1
        self._emit("cue.update", record.model_dump())
        loop = asyncio.get_running_loop()
        self._expiry = loop.call_later(self.timing.display_s, self._expire, record.id)

    def _expire(self, cue_id: str) -> None:
        if self.current is not None and self.current.id == cue_id:
            self._end_current("expired", "display_time_elapsed")

    def _end_current(self, state: str, reason: str) -> None:
        cur = self.current
        if cur is None:
            return
        if self._expiry is not None:
            self._expiry.cancel()
            self._expiry = None
        cur.state = state  # type: ignore[assignment]
        cur.ended_at = utc_now_iso()
        cur.end_reason = reason
        cur.display_s = None if self._display_mono is None else round(time.monotonic() - self._display_mono, 2)
        self.current = None
        self._emit("cue.update", cur.model_dump())

    def dismiss(self) -> bool:
        if self.current is None:
            return False
        self._end_current("dismissed", "user_cleared")
        return True

    def reset(self) -> None:
        """New conversation: clears context, cues and history (in-flight results become stale)."""
        self._end_current("dismissed", "session_reset")
        version = self.state.version
        self.state.reset()
        self.state.version = version + 1
        self.cues.clear()
        self.decisions.clear()
        self._emit("cue.reset", {"context_version": self.state.version})

    def close(self) -> None:
        self.closed = True
        if self._expiry is not None:
            self._expiry.cancel()
        if self._runner is not None and not self._runner.done():
            # stop an evaluation still waiting for the model: no further request for a conversation that has ended
            # (the cue client allows one request at a time, so an orphan would delay the next session's cues)
            self._runner.cancel()
        self._sink = None

    # ---------------------------------------------------------------- output

    def _emit(self, type_: str, fields: dict) -> None:
        self.event_seq += 1
        event = {"type": type_, "cue_seq": self.event_seq, "server_time": utc_now_iso(), **fields}
        self.events.append(event)
        if self._sink is not None and not self.closed:
            task = asyncio.get_running_loop().create_task(self._sink(type_, {k: v for k, v in event.items() if k != "type"}))
            self._sink_tasks.add(task)  # strong reference until sent (the loop keeps only weak ones)
            task.add_done_callback(self._sink_done)

    def _sink_done(self, task: asyncio.Task) -> None:
        self._sink_tasks.discard(task)
        if not task.cancelled():
            task.exception()  # retrieved: a failed send to a closed socket is not an unhandled error

    def snapshot_state(self) -> dict:
        return {"context_version": self.state.version, "state": self.state.summary()}

    def snapshot(self) -> dict:
        return {
            "session_id": self.sid,
            "source": self.source,
            "config": self.config.model_dump(),
            "context_version": self.state.version,
            "utterances": self.state.utterance_view(),
            "state": self.state.summary(),
            "current_cue": None if self.current is None else self.current.model_dump(),
            "cues": [c.model_dump() for c in self.cues],
            "decisions": [d.model_dump() for d in self.decisions],
            "metrics": self.metrics | {"busy": self._runner is not None and not self._runner.done()},
            "timing": {"min_utterances": self.timing.min_utterances, "cooldown_s": self.timing.cooldown_s, "display_s": self.timing.display_s,
                       "duplicate_window_s": self.timing.duplicate_window_s, "categories": list(self.timing.categories),
                       "allow_force": self.timing.allow_force},
            "event_seq": self.event_seq,
        }


class CueEngine:
    """Owns all cue sessions (voice sessions by their session id, simulator sessions by their own id)."""

    def __init__(self, llm: CueLLM | None, timing: CueTiming, window: int = 10, max_text_sessions: int = 8):
        self.llm = llm
        self.timing = timing
        self.window = window
        self.max_text_sessions = max_text_sessions
        self.sessions: dict[str, CueSession] = {}

    def open(self, sid: str, source: str, sink: Sink | None = None, config: CueConfig | None = None) -> CueSession:
        if source == "text" and sum(1 for s in self.sessions.values() if s.source == "text") >= self.max_text_sessions:
            oldest = next(s for s in self.sessions.values() if s.source == "text")
            self.close(oldest.sid)  # bounded: the oldest simulator session goes
        session = CueSession(sid, source, self.llm, self.timing, sink, config, self.window)
        self.sessions[sid] = session
        return session

    def close(self, sid: str) -> None:
        session = self.sessions.pop(sid, None)
        if session is not None:
            session.close()

    def get(self, sid: str) -> CueSession | None:
        return self.sessions.get(sid)

    # ---- the single input path for both voice (bus) and text (simulator) ----

    def ingest(self, ev: UtteranceEvent) -> _Request | None:
        session = self.sessions.get(ev.session_id)
        if session is None or not ev.text.strip():
            return None
        return session.add_utterance(ev)

    async def on_final_utterance(self, ev: UtteranceEvent) -> None:  # UtteranceBus subscriber
        self.ingest(ev)

    async def on_revision(self, ev: SpeakerRevisionEvent) -> None:  # UtteranceBus revision subscriber
        session = self.sessions.get(ev.session_id)
        if session is not None:
            session.revise_speaker(ev)
