"""User Model lifecycle per profile slot: Takeout upload / account sync -> background build -> review -> rebuild.

The interests are built by the interest profiler (app/profiler, ported from feat/interest-profiler) from what the
slot holds: the Takeout watch history (minimal fields of the events in the analysis period; the uploaded file itself
is deleted right after parsing) and the records read through the YouTube account connection. One build at a time
(the local model serves one request at a time anyway). A build runs in a worker thread and can be cancelled between
two model calls. Every build and every edit is a new revision; earlier revisions stay readable (store.model_version).
The person's answers (맞아요 / 아니에요 / 잘 모르겠어요), hidden interests, sharing, renames and deletions survive rebuilds.
"""

import asyncio
import fcntl
import hashlib
import logging
import shutil
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


from ..profile.store import ProfileLibrary
from ..profiler.claude_llm import ClaudeBudgetExceeded, ClaudeInterestLLM
from ..profiler.adapter import ENGINE, apply_descriptions, build_user_model, event_rows
from ..profiler.filtering import FilterConfig
from ..profiler.llm import (Cancelled, InferenceError, InterestLLM, InvalidOutput, LLMUnavailable, OllamaInterestLLM,
                            OutputCapped, Preempted, PromptTooLong)
from ..profiler.pipeline import PendingDescription, WriteGuard, describe_pending
from ..profiler.upload import UploadError, read_takeout
from ..text import clean_name
from . import confidence as conf
from .jobs import JOB_FILE, Job, JobTracker, read_job, recover_interrupted
from .schemas import Evidence, Interest, InterestCreate, InterestPatch, UserModel
from .sources import SourceError
from .store import UserModelStore
from .taxonomy import canonical, engagement_for, interest_id_for, norm_key, sensitive_reason

log = logging.getLogger("topicflow.usermodel")

CACHE_DIR = "profiler_cache"
MAX_ACCOUNT_RECORDS = 30_000
ERRORS = {
    "claude_budget": "오늘 Claude 사용 한도에 도달해 분석을 멈췄어요. 마지막으로 완성된 프로필은 그대로예요. 내일 다시 하거나 분석 모델을 로컬로 바꿔 다시 분석해 주세요.",
    "claude_unavailable": "Claude 분석 모델에 연결하지 못했어요. API 키와 네트워크를 확인하거나 분석 모델을 로컬로 바꿔 주세요.",
    "llm_unavailable": "분석 모델(Ollama)에 연결하지 못했어요. 모델 서버가 켜져 있는지 확인한 뒤 다시 분석해 주세요.",
    "no_items": "분석할 기록이 없어요. 분석 기간 안의 시청 기록이 있는지 확인해 주세요.",
    "output_capped": "모델 답이 길이 한도를 넘었고, 나눠서 다시 물어도 끝나지 않았어요. 이미 받은 답은 저장돼 있어요.",
    "invalid_output": "모델이 형식에 맞지 않는 답을 냈고, 다시 물어도 같았어요. 이미 받은 답은 저장돼 있어요.",
    "prompt_too_long": "기록 하나가 모델 입력 한도보다 길어 분석하지 못했어요.",
    "inference": "관심사 분석 중 모델 응답에 문제가 있었어요. 다시 분석해 보세요.",
    "internal": "관심사 분석 중 오류가 발생했어요.",
}
WAIT_POLL_S = 1.0  # how often a paused build checks whether the conversation ended
CANCEL_WAIT_S = 10.0  # how long a cancel waits for the worker thread before returning (writes are blocked anyway)
CARRIED = ("user_confirmed", "validation", "validated_at", "status", "visibility")
class Busy(Exception):
    pass


class LiveConversation(Busy):
    """A conversation is being recorded: a build would compete with live recommendations for the server (both local
    models run partly on the CPU; measured: recommendation rounds hit their 60 s timeout during a build). A sync from
    the account connection waits like for any other Busy; an upload / rebuild is refused until the conversation ends."""


class NoModel(Exception):
    pass


class NoEvidence(Exception):
    pass


class NotFound(Exception):
    pass


class Rejected(Exception):
    """A manual interest that the sensitive-topic filter does not allow."""


@dataclass
class ProfileEngine:
    """How interest builds run: the local model (Ollama) and the analysis period of the watch history."""

    base_url: str
    model: str
    timeout_s: float = 900.0
    period: FilterConfig = field(default_factory=FilterConfig)
    concurrency: int = 1  # model calls in flight at once (config PROFILE_LLM_CONCURRENCY)
    llm_factory: Callable[[threading.Event], InterestLLM] | None = None  # tests inject a fake model
    # Optional Claude (app/llm_router.py profile_choice): external_model() -> the Claude model a build should use now
    # (None = local); external_factory(model, cancel, activity) -> its client (profiler/claude_llm.py)
    external_model: Callable[[], str | None] | None = None
    external_factory: Callable[..., InterestLLM] | None = None

    def current_model(self) -> str:
        return (self.external_model() if self.external_model else None) or self.model

    @classmethod
    def from_settings(cls, settings) -> "ProfileEngine":
        return cls(base_url=settings.profile_ollama_base_url or settings.ollama_base_url, model=settings.profile_model,
                   timeout_s=settings.profile_llm_timeout_s, concurrency=settings.profile_llm_concurrency,
                   period=FilterConfig(start=date.fromisoformat(settings.profile_period_start),
                                       end=date.fromisoformat(settings.profile_period_end)))

    def llm(self, cancel: threading.Event, activity: Callable[[int], None] | None = None) -> InterestLLM:
        if self.llm_factory is not None:
            return self.llm_factory(cancel)
        external = self.external_model() if self.external_model else None
        if external and self.external_factory is not None:
            return self.external_factory(external, cancel, activity)
        return OllamaInterestLLM(self.base_url, self.model, timeout=self.timeout_s, cancel=cancel,
                                 concurrency=self.concurrency, activity=activity)


class EndpointLock:
    """One profile build at a time per analysis model server, across processes (the user's instance and a test
    server on the same machine share the Ollama endpoint by default). Two builds on one Ollama slow each other down
    and make it switch runners between context sizes (seen 2026-11-19: an operator build and a test build overlapped
    for 25 minutes). An advisory file lock in the system temp directory, keyed by the endpoint URL; released when
    the build ends or the process dies."""

    def __init__(self, base_url: str):
        key = hashlib.sha1(base_url.rstrip("/").encode()).hexdigest()[:10]
        self.path = Path(tempfile.gettempdir()) / f"topicflow-analysis-{key}.lock"
        self._fh = None
        self._guard = threading.Lock()

    def try_acquire(self) -> bool:
        with self._guard:
            if self._fh is not None:
                return True
            fh = open(self.path, "a")
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                fh.close()
                return False
            self._fh = fh
            return True

    def release(self) -> None:
        with self._guard:
            if self._fh is not None:
                fcntl.flock(self._fh, fcntl.LOCK_UN)
                self._fh.close()
                self._fh = None


class ScheduledLLM:
    """The build's model, with the resource policy in front of every call: while a conversation is being recorded
    the build pauses between two calls (live recommendations and transcription come first; measured 2026-11-18:
    rounds hit their 60 s timeout during a build) and says so; it continues when the conversation stops. A call
    already streaming finishes. Reports each call to the job (heartbeat)."""

    def __init__(self, llm: InterestLLM, tracker: JobTracker, live: Callable[[], bool], cancel: threading.Event,
                 lock: EndpointLock | None = None):
        self._llm, self._tracker, self._live, self._cancel, self._lock = llm, tracker, live, cancel, lock
        self.preemptions = 0
        if hasattr(llm, "yield_to"):
            llm.yield_to = live  # a recording that starts mid-call drops the call at its next tokens

    def __getattr__(self, name):  # model_id, cache_id, concurrency, retries, usage ...
        return getattr(self._llm, name)

    def infer(self, system, user, schema=None, **kw):
        while True:
            # the endpoint lock is taken at the first real model call (a rebuild from cached answers never waits)
            while self._lock is not None and not self._lock.try_acquire() and not self._cancel.is_set():
                self._tracker.waiting("model_busy")
                self._cancel.wait(WAIT_POLL_S)
            unloaded = False
            while self._live() and not self._cancel.is_set():
                self._tracker.waiting("live_conversation")
                if not unloaded and hasattr(self._llm, "unload"):
                    self._llm.unload()  # give the GPU memory back to the voice stack while the conversation runs
                    unloaded = True
                self._cancel.wait(WAIT_POLL_S)
            if self._cancel.is_set():
                raise Cancelled("cancelled")
            self._tracker.call_started()
            try:
                return self._llm.infer(system, user, schema=schema, **kw) if schema is not None else self._llm.infer(system, user, **kw)
            except Preempted:
                self.preemptions += 1  # asked again once the conversation stops; nothing of the dropped answer is kept


def _error_code(exc: BaseException) -> str:
    if isinstance(exc, ClaudeBudgetExceeded):
        return "claude_budget"
    if isinstance(exc, LLMUnavailable):
        return "claude_unavailable" if str(exc).startswith("claude") else "llm_unavailable"
    if isinstance(exc, OutputCapped):
        return "output_capped"
    if isinstance(exc, InvalidOutput):
        return "invalid_output"
    if isinstance(exc, PromptTooLong):
        return "prompt_too_long"
    if isinstance(exc, InferenceError):
        return "inference"
    return str(exc) if str(exc) in ERRORS else "internal"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def score(interest: Interest, evidence: list[Evidence], reference: datetime | None) -> tuple[float, Any]:
    """Confidence after a change of the person's answer: profiler label (prof-v1) or the retired formula (conf-v1)."""
    if interest.confidence_label:
        return conf.label_score(interest.confidence_label, interest.user_confirmed), None
    if interest.origin == "manual":
        return conf.CONFIRMED_FLOOR, None
    return conf.compute(interest.canonical_name, evidence, reference, interest.user_confirmed)


class UserModelService:
    def __init__(self, library: ProfileLibrary, engine: ProfileEngine | None):
        self.library = library
        self.engine = engine
        self.job = Job()  # the running build's job, or the last one of this process
        self._tracker: JobTracker | None = None
        self._placement: tuple[float, dict | None] | None = None
        self._task: asyncio.Task | None = None
        self._guard: WriteGuard | None = None  # the running build's cancel event + cache-write lock
        self._cache: dict[str, tuple[float, UserModel | None]] = {}  # slot -> (mtime, model)
        self.after_delete: Callable[[], None] | None = None  # e.g. drop in-memory caches that hold interest names
        self.live_conversation: Callable[[], bool] = lambda: False  # main.py: is any microphone streaming now?
        for slot in library.slots():  # a job file left "running" by a stopped server is shown as interrupted
            recover_interrupted(library.store(slot["id"]).dir)

    @property
    def enabled(self) -> bool:
        return self.engine is not None

    # ---- access ----

    def store(self, slot: str | None = None) -> UserModelStore | None:
        slot = slot or self.library.active_id()
        return UserModelStore(self.library.store(slot).dir) if slot else None

    def model(self, slot: str | None = None) -> UserModel | None:
        """Cached by file mtime: the recommender reads this on every turn."""
        slot = slot or self.library.active_id()
        store = self.store(slot)
        if store is None or not store.path.is_file():
            return None
        mtime = store.path.stat().st_mtime
        cached = self._cache.get(slot)  # type: ignore[arg-type]
        if cached and cached[0] == mtime:
            return cached[1]
        model = store.load()
        self._cache[slot] = (mtime, model)  # type: ignore[index]
        return model

    def evidence_by_ids(self, ids: list[str]) -> list[Evidence]:
        store = self.store()
        return store.evidence(ids) if store and ids else []

    def active_name(self) -> str | None:
        active = self.library.active_id()
        return self.slot_name(active) if active else None

    def slot_name(self, slot: str) -> str | None:
        return next((s["name"] for s in self.library.slots() if s["id"] == slot), None)

    def running(self) -> bool:
        return self.job.status in ("running", "cancelling")

    def job_of(self, slot: str | None) -> Job:
        """The authoritative job of a slot: the running one, else the last one written to its job file."""
        if slot is None:
            return Job()
        if self.job.slot == slot and (self.running() or self.job.status != "idle"):
            return self.job
        return read_job(self.library.store(slot).dir) or Job()

    def job_state(self) -> dict[str, Any]:
        """Small, pollable: the active slot's job, plus which slot is building if it is another one, and where the
        analysis model runs while a build is active."""
        active = self.library.active_id()
        return {"active_id": active, "job": self.job_of(active).model_dump(),
                "building_slot": self.job.slot if self.running() else None,
                "live_conversation": self.live_conversation(),
                "placement": self.placement() if self.running() else None}

    def placement(self) -> dict[str, Any] | None:
        """How much of the analysis model Ollama holds in GPU memory (its /api/ps; cached 15 s). A model that does not
        fit runs its other layers on the CPU, which is what makes a build slow on this server (TESTING.md)."""
        if self.engine is None or self.engine.llm_factory is not None:
            return None
        now = time.monotonic()
        if self._placement and now - self._placement[0] < 15:
            return self._placement[1]
        info = None
        try:
            import httpx

            r = httpx.get(f"{self.engine.base_url.rstrip('/')}/api/ps", timeout=1.0)
            for m in r.json().get("models", []):
                if m.get("name") == self.engine.model or m.get("model") == self.engine.model:
                    size, vram = m.get("size") or 0, m.get("size_vram") or 0
                    info = {"model": self.engine.model, "gpu_share": round(vram / size, 2) if size else None,
                            "size_mb": size // 2**20, "vram_mb": vram // 2**20}
        except Exception:  # Ollama busy or unreachable: unknown, not an error of the build
            info = None
        self._placement = (now, info)
        return info

    def state(self) -> dict[str, Any]:
        active = self.library.active_id()
        slots = []
        for s in self.library.slots():
            m = self.model(s["id"])
            slots.append({**s, "has_model": m is not None, "interest_count": len(m.interests) if m else 0,
                          "building": self.running() and self.job.slot == s["id"]})
        store = self.store(active) if active else None
        model = self.model(active) if active else None
        takeout = store.takeout_summary() if store else None
        return {
            "enabled": self.enabled, "active_id": active, "profiles": slots,
            "job": self.job_of(active).model_dump(),
            "model": model.model_dump(mode="json") if model else None,
            "legacy_model": model is not None and model.build.engine is None,
            "inputs": {
                "takeout": {**takeout, "stored_events": store.watch_event_count()} if takeout and store else None,
                "account_records": len(store.account_records()) if store else 0,
            },
            "live_conversation": self.live_conversation(),
            "engine": {"name": ENGINE, "model": self.engine.current_model() if self.engine else None,
                       "external": bool(self.engine and self.engine.current_model() != self.engine.model),
                       "period": [str(self.engine.period.start), str(self.engine.period.end)] if self.engine else None},
            "min_confidence": conf.MIN_CONFIDENCE_FOR_RECOMMENDATION,
        }

    def universe(self) -> dict[str, Any]:
        """Interest Universe geometry of the active profile (cached per revision; ids and coordinates only)."""
        from . import universe

        model, store = self._require()
        ids = sorted({e for i in universe.visible(model) for e in i.evidence_ids})
        evidence = {e.evidence_id: e for e in store.evidence(ids)} if ids else {}
        t0 = time.perf_counter()
        geometry, cached = universe.build(model, evidence, store.dir)
        return {"revision": model.revision, "algorithm": universe.ALGORITHM, "from_cache": cached,
                "compute_ms": round((time.perf_counter() - t0) * 1000, 1), **geometry}

    def evidence_for(self, interest_id: str) -> list[Evidence]:
        model, store = self._require()
        interest = self._find(model, interest_id)
        ev = store.evidence(interest.evidence_ids)
        order = {e: n for n, e in enumerate(interest.evidence_ids)}  # the profiler orders evidence strongest first
        return sorted(ev, key=lambda e: order.get(e.evidence_id, len(order)))

    def edit_log(self) -> list[dict]:
        store = self.store()
        return store.edit_log() if store else []

    def versions(self) -> list[dict]:
        store = self.store()
        return store.versions() if store else []

    def version(self, revision: int) -> UserModel:
        store = self.store()
        model = store.version(revision) if store else None
        if model is None:
            raise NotFound()
        return model

    # ---- inputs / build ----

    def _check_free(self) -> None:
        if self.running():
            raise Busy()
        if self.live_conversation():
            raise LiveConversation()

    def _ensure_slot(self) -> str:
        if self.library.active_id() is None:
            self.library.create(f"프로필 {len(self.library.slots()) + 1}")
        return self.library.active_id()  # type: ignore[return-value]

    async def import_takeout(self, upload: Path) -> dict:
        """A Takeout .zip / watch-history .html (already streamed to `upload`, deleted by the caller) -> stored
        events of the analysis period -> build. Returns the parse summary (counts only). Raises UploadError."""
        self._check_free()
        assert self.engine is not None
        slot = self._ensure_slot()
        store = self.store(slot)
        assert store is not None
        result = await asyncio.to_thread(read_takeout, upload, upload.parent, self.engine.period)
        self._check_free()
        summary = {**result.summary, "uploaded_at": _now().isoformat()}
        store.replace_watch_events(event_rows(result.events), summary)
        log.info("takeout stored: parsed=%d kept=%d failed=%d", summary["parsed"], summary["kept"], summary["failed"])  # counts only
        if result.events:
            self._start(slot)
        return summary

    def import_evidence(self, slot: str, evidence: list[Evidence]) -> None:
        """Records of a YouTube account sync (OAuth) -> merged into the slot's account records -> build."""
        self._check_free()
        store = self.store(slot)
        assert store is not None
        if store.merge_account_records(evidence) > MAX_ACCOUNT_RECORDS:
            raise SourceError("too_many_records")
        self._start(slot)

    def rebuild(self) -> None:
        self._check_free()
        slot = self.library.active_id()
        store = self.store(slot)
        if not slot or store is None or (store.watch_event_count() == 0 and not store.account_records()):
            raise NoEvidence()  # e.g. a model of the retired pipeline: upload the Takeout file again
        self._start(slot)

    def _start(self, slot: str) -> None:
        self._tracker = JobTracker(slot, self.library.store(slot).dir)
        self.job = self._tracker.job
        self._guard = WriteGuard()
        self._task = asyncio.get_running_loop().create_task(self._run(slot, self._guard, self._tracker))

    async def _run(self, slot: str, guard: WriteGuard, tracker: JobTracker) -> None:
        """One build. The stored profile is replaced only after a complete build; a cancelled or failed build leaves
        the last completed profile (and its versions) as it was."""
        cancel = guard.cancel
        assert self.engine is not None
        store = self.store(slot)
        assert store is not None
        previous = store.load()
        lock = EndpointLock(self.engine.base_url)
        try:
            rows, accounts = store.watch_events(), store.account_records()
            takeout = store.takeout_summary() or {}
            takeout_at = datetime.fromisoformat(takeout["uploaded_at"]) if takeout.get("uploaded_at") else None
            inner = self.engine.llm(cancel, activity=tracker.tokens)
            if isinstance(inner, ClaudeInterestLLM):
                # Claude runs off this server: no GPU to share with a live conversation, no local endpoint to lock
                llm = ScheduledLLM(inner, tracker, lambda: False, cancel, None)
            else:
                llm = ScheduledLLM(inner, tracker, self.live_conversation, cancel, lock)
            cache_dir = self.library.store(slot).dir / CACHE_DIR
            pending: dict[str, PendingDescription] = {}
            model, evidence = await asyncio.to_thread(
                build_user_model, rows, accounts, llm, self.engine.period, cache_dir,
                tracker.progress, previous.rejected if previous else [], takeout_at, guard=guard, pending=pending)
            if cancel.is_set():
                raise Cancelled("cancelled")
            tracker.stage("save")
            if previous is not None:
                model.interests = self._carry_edits(previous, model)
            revision = store.save(model, evidence)
            self._cache.pop(slot, None)
            # the profile is usable from here on (recommendations, validation, the map); the descriptions shown in
            # the evidence panel are written now, the most expensive calls of a build
            if pending:
                await self._describe(slot, llm, pending, cache_dir, guard, tracker)
            self.job = tracker.finish("done")
            log.info("user model built: engine=%s revision=%d interests=%d events=%d account=%d llm_calls=%d "
                     "retries=%d splits=%d preempted=%d ms=%s", ENGINE, revision, len(model.interests), len(rows), len(accounts),
                     model.build.llm_calls, model.build.llm_retries, model.build.split_calls, llm.preemptions,
                     model.build.duration_ms)
        except (asyncio.CancelledError, Cancelled):
            # `_cancel_build` writes the final state; a cancel by deletion leaves no job file behind
            pass
        except Exception as exc:  # never log record contents
            code = _error_code(exc)
            self.job = tracker.finish("error", ERRORS[code], code)
            log.warning("user model build failed: %s (%s, stage=%s, calls=%d)", code, type(exc).__name__,
                        next((st.key for st in tracker.job.stages if st.state == "stopped"), "-"), tracker.job.model_calls)
        finally:
            lock.release()

    async def _describe(self, slot: str, llm, pending: dict[str, PendingDescription], cache_dir: Path,
                        guard: WriteGuard, tracker: JobTracker) -> None:
        """Second part of a build (2026-11-20): the description calls left out of the saved profile, then one new
        revision with them. The profile is read again when they are ready, so answers and edits made meanwhile stay.
        If the model fails here the build still counts as done: the evidence summaries stay as descriptions."""
        tracker.stage("explain")
        counts, seconds = Counter(), Counter()
        t0 = time.perf_counter()
        try:
            texts = await asyncio.to_thread(describe_pending, llm, pending, cache_dir, tracker.progress, guard, counts, seconds)
        except Cancelled:
            raise
        except InferenceError as exc:
            log.warning("user model descriptions skipped: %s (%s)", _error_code(exc), type(exc).__name__)
            return
        if guard.cancel.is_set():
            raise Cancelled("cancelled")
        store = self.store(slot)
        current = store.load() if store else None
        if store is None or current is None:
            return
        interests, changed = apply_descriptions(current.interests, pending, texts)
        if changed:
            store.put_interests(interests, current.rejected, "describe", None,
                                {"described": changed, "llm_calls": sum(counts.values()),
                                 "llm_seconds": round(sum(seconds.values()), 1)})
            self._cache.pop(slot, None)
        log.info("user model descriptions: described=%d llm_calls=%d ms=%d", changed, sum(counts.values()),
                 round((time.perf_counter() - t0) * 1000))

    @staticmethod
    def _carry_edits(previous: UserModel, model: UserModel) -> list[Interest]:
        """The person's answers and edits move to the new build's interest with the same id, or else with a matching
        spelling (the profiler may now name '아이유' what it called 'IU' before). Hand-added interests always stay."""
        old = {i.interest_id: i for i in previous.interests}
        by_key = {norm_key(i.canonical_name): i for i in previous.interests}
        out: list[Interest] = []
        for new in model.interests:
            prev = old.pop(new.interest_id, None)
            if prev is None:
                for name in new.aliases:
                    cand = by_key.get(norm_key(name))
                    if cand is not None and cand.interest_id in old:
                        prev = old.pop(cand.interest_id)
                        break
            if prev is not None:
                update: dict[str, Any] = {k: getattr(prev, k) for k in CARRIED}
                update |= {f: getattr(prev, f) for f in prev.user_edited_fields if f != "canonical_name" or prev.interest_id == new.interest_id}
                update["user_edited_fields"] = prev.user_edited_fields
                if prev.engagement_type == "confirmed_participation":
                    update["engagement_type"] = "confirmed_participation"
                new = new.model_copy(update=update)
                if new.user_confirmed and new.confidence_label:
                    new = new.model_copy(update={"confidence": conf.label_score(new.confidence_label, True)})
            out.append(new)
        taken = {i.interest_id for i in out}
        out += [i for i in old.values() if i.origin == "manual" and i.interest_id not in taken]
        return out

    async def wait(self) -> None:
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    async def cancel_active(self) -> None:
        """The person stopped the analysis: shown as cancelled; the stored profile and its versions are unchanged."""
        slot = self.library.active_id()
        if slot is not None and await self._cancel_build(slot, deleting=False):
            log.info("user model build cancelled")

    async def _cancel_build(self, slot: str, deleting: bool = True) -> bool:
        """Stops the slot's running build and waits until its worker has returned: no new model call starts, the
        call streaming now is dropped (Ollama stops generating when the connection closes), and no cache write can
        happen afterwards, so the caller may delete the slot's files."""
        if not (self.running() and self.job.slot == slot and self._task is not None):
            return False
        tracker = self._tracker
        if tracker is not None:
            tracker.cancelling()
        if self._guard is not None:
            self._guard.stop()
        task = self._task
        try:  # the worker sees the cancel at its next streamed token, or before its next call
            await asyncio.wait_for(asyncio.shield(asyncio.gather(task, return_exceptions=True)), CANCEL_WAIT_S)
        except asyncio.TimeoutError:
            # the model is still reading a long prompt (no token yet); the write guard already blocks every write,
            # and the worker drops the connection at the first token, which stops the generation in Ollama
            log.info("user model build: cancelled while the model reads its prompt; the call ends at its first token")
        if tracker is not None and not deleting:
            self.job = tracker.finish("cancelled")
        else:  # data is being deleted: no job record is kept for it
            self.job = Job()
            (self.library.store(slot).dir / JOB_FILE).unlink(missing_ok=True)
        return True

    # ---- edits ----

    def _require(self) -> tuple[UserModel, UserModelStore]:
        store = self.store()
        model = store.load() if store else None
        if model is None or store is None:
            raise NoModel()
        return model, store

    @staticmethod
    def _find(model: UserModel, interest_id: str) -> Interest:
        for i in model.interests:
            if i.interest_id == interest_id:
                return i
        raise NotFound()

    def patch_interest(self, interest_id: str, patch: InterestPatch) -> UserModel:
        model, store = self._require()
        interest = self._find(model, interest_id)
        fields = patch.model_dump(exclude_none=True)
        edited = set(interest.user_edited_fields)
        if patch.canonical_name is not None:
            name = clean_name(patch.canonical_name, 40)
            if not name or sensitive_reason(name):
                raise Rejected()
            interest.canonical_name = name
            edited.add("canonical_name")
        if patch.categories is not None:
            interest.categories = list(dict.fromkeys(patch.categories))
            edited.add("categories")
        if patch.related_topics is not None:
            interest.related_topics = [t for t in dict.fromkeys(clean_name(t, 30) for t in patch.related_topics) if t and not sensitive_reason(t)][:12]
            edited.add("related_topics")
        if patch.status is not None:  # "disabled" = 숨기기: correct, but not to be used for recommendations
            interest.status = patch.status
        if patch.visibility is not None:
            interest.visibility = patch.visibility
        if patch.validation is not None:
            # 맞아요 = the person confirms it (confidence floor applies); 아니에요 / 잘 모르겠어요 / cleared = not confirmed
            interest.validation = None if patch.validation == "clear" else patch.validation  # type: ignore[assignment]
            interest.validated_at = None if patch.validation == "clear" else _now()
            interest.user_confirmed = patch.validation == "confirmed" or interest.engagement_type == "confirmed_participation"
        if patch.user_confirmed is not None or patch.participation_confirmed is not None or patch.validation is not None:
            if patch.user_confirmed is not None:
                interest.user_confirmed = patch.user_confirmed
            if patch.participation_confirmed is True:
                interest.engagement_type = "confirmed_participation"
                interest.user_confirmed = True
            elif patch.participation_confirmed is False and interest.engagement_type == "confirmed_participation":
                ev = store.evidence(interest.evidence_ids)
                interest.engagement_type = engagement_for(list(interest.categories), ev) if ev else "unknown"  # type: ignore[assignment]
            ev = [] if interest.confidence_label else store.evidence(interest.evidence_ids)
            interest.confidence, br = score(interest, ev, model.build.data_last)
            if br is not None:
                interest.confidence_breakdown = br
        interest.user_edited_fields = sorted(edited)
        interest.updated_at = _now()
        store.put_interests(model.interests, model.rejected, "patch", interest_id, fields)
        return store.load()  # type: ignore[return-value]

    def add_interest(self, body: InterestCreate) -> UserModel:
        model, store = self._require()
        name = canonical(clean_name(body.canonical_name, 40))
        if not name or sensitive_reason(name):
            raise Rejected()
        if any(norm_key(i.canonical_name) == norm_key(name) for i in model.interests):
            raise Busy()  # duplicate -> 409
        now = _now()
        interest = Interest(
            interest_id=interest_id_for("manual:" + name), canonical_name=name, categories=list(dict.fromkeys(body.categories)),
            related_topics=[t for t in dict.fromkeys(clean_name(t, 30) for t in body.related_topics) if t and not sensitive_reason(t)][:12],
            confidence=conf.CONFIRMED_FLOOR, user_confirmed=True, validation="confirmed", validated_at=now, origin="manual",
            engagement_type="confirmed_participation" if body.participation_confirmed else "unknown",
            inferred_at=now, updated_at=now,
        )
        rejected = [r for r in model.rejected if norm_key(r) != norm_key(name)]
        store.put_interests([interest, *model.interests], rejected, "add", interest.interest_id, body.model_dump())
        return store.load()  # type: ignore[return-value]

    def remove_interest(self, interest_id: str) -> UserModel:
        """Removes a wrong inference; its name is remembered so a rebuild does not bring it back."""
        model, store = self._require()
        interest = self._find(model, interest_id)
        remaining = [i for i in model.interests if i.interest_id != interest_id]
        rejected = model.rejected if interest.origin == "manual" else list(dict.fromkeys([*model.rejected, interest.canonical_name]))
        store.put_interests(remaining, rejected, "remove", interest_id, {"origin": interest.origin})
        return store.load()  # type: ignore[return-value]

    # ---- deletion ----

    async def cancel_slot(self, slot: str) -> None:
        """Before a slot is deleted: stop a build that would write into it."""
        await self._cancel_build(slot)
        self._cache.pop(slot, None)

    def _drop_cache(self, slot: str) -> None:
        shutil.rmtree(self.library.store(slot).dir / CACHE_DIR, ignore_errors=True)

    async def delete_takeout(self) -> None:
        """Deletes the stored watch history of the active slot (and the model-output cache); the interests, their
        evidence aggregates and the person's answers stay. A new analysis then needs a new upload."""
        slot = self.library.active_id()
        store = self.store(slot)
        if slot is None or store is None:
            return
        await self._cancel_build(slot)
        store.delete_watch_events()
        self._drop_cache(slot)

    async def erase_account_records(self, slot: str) -> str:
        """After the account is disconnected with "삭제": its records are deleted. If a watch history remains, the
        interests are rebuilt from it (answers carry over); otherwise the slot's model and evidence are deleted.
        Returns "rebuilt" | "deleted" | "none"."""
        store = self.store(slot)
        if store is None or not store.path.is_file():
            return "none"
        await self._cancel_build(slot)
        store.delete_account_records()
        self._cache.pop(slot, None)
        if store.watch_event_count() > 0:
            self._start(slot)
            return "rebuilt"
        self.library.store(slot).delete_all()
        self._drop_cache(slot)
        return "deleted"

    async def delete_data(self) -> None:
        """Deletes the active slot's User Model, its versions, evidence, stored watch history, account records and
        cache (the slot stays)."""
        slot = self.library.active_id()
        if slot is None:
            return
        await self._cancel_build(slot)
        self.library.store(slot).delete_all()
        self._drop_cache(slot)
        self._cache.pop(slot, None)
        if self.after_delete is not None:
            self.after_delete()


__all__ = ["Busy", "Job", "LiveConversation", "NoEvidence", "NoModel", "NotFound", "ProfileEngine", "Rejected", "UploadError",
           "UserModelService"]
