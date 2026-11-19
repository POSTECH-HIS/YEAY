"""User Model lifecycle per profile slot: Takeout upload / account sync -> background build -> review -> rebuild.

The interests are built by the interest profiler (app/profiler, ported from feat/interest-profiler) from what the
slot holds: the Takeout watch history (minimal fields of the events in the analysis period; the uploaded file itself
is deleted right after parsing) and the records read through the YouTube account connection. One build at a time
(the local model serves one request at a time anyway). A build runs in a worker thread and can be cancelled between
two model calls. Every build and every edit is a new revision; earlier revisions stay readable (store.model_version).
The person's answers (맞아요 / 아니에요 / 잘 모르겠어요), hidden interests, sharing, renames and deletions survive rebuilds.
"""

import asyncio
import logging
import re
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from ..profile.store import ProfileLibrary
from ..profiler.adapter import ENGINE, build_user_model, event_rows
from ..profiler.filtering import FilterConfig
from ..profiler.pipeline import WriteGuard
from ..profiler.llm import Cancelled, InferenceError, InterestLLM, LLMUnavailable, OllamaInterestLLM
from ..profiler.upload import UploadError, read_takeout
from . import confidence as conf
from .schemas import Evidence, Interest, InterestCreate, InterestPatch, UserModel
from .sources import SourceError
from .store import UserModelStore
from .taxonomy import canonical, engagement_for, interest_id_for, norm_key, sensitive_reason

log = logging.getLogger("topicflow.usermodel")

CACHE_DIR = "profiler_cache"
MAX_ACCOUNT_RECORDS = 30_000
ERRORS = {
    "llm_unavailable": "모델에 연결할 수 없어 관심사를 분석하지 못했어요.",
    "no_items": "분석할 기록이 없어요. 분석 기간 안의 시청 기록이 있는지 확인해 주세요.",
    "inference": "관심사 분석 중 모델 응답에 문제가 있었어요. 다시 분석해 보세요.",
}
CARRIED = ("user_confirmed", "validation", "validated_at", "status", "visibility")
# profiler progress message prefix -> (stage shown to the person, start, end of the overall bar)
PHASES = [
    ("youtube: part", "영상 기록에서 관심사 후보 찾는 중", 0.0, 0.45),
    ("youtube: describing", "영상 관심사 정리 중", 0.45, 0.65),
    ("youtube_music", "음악 기록 분석 중", 0.65, 0.8),
    ("identity", "같은 대상 합치는 중", 0.8, 0.9),
    ("culture", "문화·장르 취향 묶는 중", 0.9, 0.99),
]
_FRACTION = re.compile(r"(\d+)/(\d+)")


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


class Job(BaseModel):
    status: str = "idle"  # idle | running | done | error | cancelled
    stage: str | None = None
    progress: float = 0.0
    error: str | None = None
    slot: str | None = None


@dataclass
class ProfileEngine:
    """How interest builds run: the local model (Ollama) and the analysis period of the watch history."""

    base_url: str
    model: str
    timeout_s: float = 900.0
    period: FilterConfig = field(default_factory=FilterConfig)
    concurrency: int = 1  # model calls in flight at once (config PROFILE_LLM_CONCURRENCY)
    llm_factory: Callable[[threading.Event], InterestLLM] | None = None  # tests inject a fake model

    @classmethod
    def from_settings(cls, settings) -> "ProfileEngine":
        return cls(base_url=settings.profile_ollama_base_url or settings.ollama_base_url, model=settings.profile_model,
                   timeout_s=settings.profile_llm_timeout_s, concurrency=settings.profile_llm_concurrency,
                   period=FilterConfig(start=date.fromisoformat(settings.profile_period_start),
                                       end=date.fromisoformat(settings.profile_period_end)))

    def llm(self, cancel: threading.Event) -> InterestLLM:
        if self.llm_factory is not None:
            return self.llm_factory(cancel)
        return OllamaInterestLLM(self.base_url, self.model, timeout=self.timeout_s, cancel=cancel,
                                 concurrency=self.concurrency)


def _clean(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f<>]", "", text)).strip()[:limit]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def stage_of(message: str) -> tuple[str, float] | None:
    """Profiler progress line -> (stage text without any interest name, overall fraction); None = not a phase line
    (e.g. 'youtube: 40 candidates -> 18 interests'), which keeps the current stage."""
    for prefix, stage, start, end in PHASES:
        if message.startswith(prefix):
            m = _FRACTION.search(message)
            frac = int(m.group(1)) / int(m.group(2)) if m and int(m.group(2)) else 0.0
            return stage, round(start + (end - start) * min(1.0, frac), 2)
    return None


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
        self.job = Job()
        self._task: asyncio.Task | None = None
        self._guard: WriteGuard | None = None  # the running build's cancel event + cache-write lock
        self._cache: dict[str, tuple[float, UserModel | None]] = {}  # slot -> (mtime, model)
        self.live_conversation: Callable[[], bool] = lambda: False  # main.py: is any microphone streaming now?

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

    def state(self) -> dict[str, Any]:
        active = self.library.active_id()
        slots = []
        for s in self.library.slots():
            m = self.model(s["id"])
            slots.append({**s, "has_model": m is not None, "interest_count": len(m.interests) if m else 0,
                          "building": self.job.status == "running" and self.job.slot == s["id"]})
        store = self.store(active) if active else None
        model = self.model(active) if active else None
        takeout = store.takeout_summary() if store else None
        return {
            "enabled": self.enabled, "active_id": active, "profiles": slots,
            "job": self.job.model_dump() if self.job.slot == active else Job().model_dump(),
            "model": model.model_dump(mode="json") if model else None,
            "legacy_model": model is not None and model.build.engine is None,
            "inputs": {
                "takeout": {**takeout, "stored_events": store.watch_event_count()} if takeout and store else None,
                "account_records": len(store.account_records()) if store else 0,
            },
            "live_conversation": self.live_conversation(),
            "engine": {"name": ENGINE, "model": self.engine.model if self.engine else None,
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
        if self.job.status == "running":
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
        self.job = Job(status="running", stage="대기 중", slot=slot)
        self._guard = WriteGuard()
        self._task = asyncio.get_running_loop().create_task(self._run(slot, self._guard))

    async def _run(self, slot: str, guard: WriteGuard) -> None:
        cancel = guard.cancel
        assert self.engine is not None
        store = self.store(slot)
        assert store is not None
        previous = store.load()

        def progress(message: str) -> None:  # called from the worker thread; never logs or shows interest names
            phase = stage_of(message)
            if phase is not None:
                self.job = Job(status="running", stage=phase[0], progress=phase[1], slot=slot)

        try:
            rows, accounts = store.watch_events(), store.account_records()
            takeout = store.takeout_summary() or {}
            takeout_at = datetime.fromisoformat(takeout["uploaded_at"]) if takeout.get("uploaded_at") else None
            llm = self.engine.llm(cancel)
            model, evidence = await asyncio.to_thread(
                build_user_model, rows, accounts, llm, self.engine.period, self.library.store(slot).dir / CACHE_DIR,
                progress, previous.rejected if previous else [], takeout_at, guard=guard)
            if cancel.is_set():
                raise Cancelled("cancelled")
            if previous is not None:
                model.interests = self._carry_edits(previous, model)
            revision = store.save(model, evidence)
            self._cache.pop(slot, None)
            self.job = Job(status="done", stage="완료", progress=1.0, slot=slot)
            log.info("user model built: engine=%s revision=%d interests=%d events=%d account=%d llm_calls=%d ms=%s",
                     ENGINE, revision, len(model.interests), len(rows), len(accounts), model.build.llm_calls,
                     model.build.duration_ms)
        except (asyncio.CancelledError, Cancelled):
            self.job = Job()
        except LLMUnavailable as exc:
            self.job = Job(status="error", error=ERRORS["llm_unavailable"], slot=slot)
            log.warning("user model build failed: llm unavailable (%s)", exc)
        except InferenceError:
            self.job = Job(status="error", error=ERRORS["inference"], slot=slot)
            log.warning("user model build failed: inference error")
        except Exception as exc:  # never log record contents
            self.job = Job(status="error", error=ERRORS.get(str(exc), "관심사 분석 중 오류가 발생했어요."), slot=slot)
            log.warning("user model build failed: %s", type(exc).__name__)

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
        if slot is not None and await self._cancel_build(slot):
            self.job = Job(status="cancelled", stage="취소됨", slot=slot)
            log.info("user model build cancelled")

    async def _cancel_build(self, slot: str) -> bool:
        if self.job.status == "running" and self.job.slot == slot and self._task is not None:
            if self._guard is not None:
                # the worker thread stops before its next model call, and a call still in flight can no longer
                # write its answer to the cache: after stop() returns, the caller may delete the slot's files
                self._guard.stop()
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self.job = Job()
            return True
        return False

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
            name = _clean(patch.canonical_name, 40)
            if not name or sensitive_reason(name):
                raise Rejected()
            interest.canonical_name = name
            edited.add("canonical_name")
        if patch.categories is not None:
            interest.categories = list(dict.fromkeys(patch.categories))
            edited.add("categories")
        if patch.related_topics is not None:
            interest.related_topics = [t for t in dict.fromkeys(_clean(t, 30) for t in patch.related_topics) if t and not sensitive_reason(t)][:12]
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
        name = canonical(_clean(body.canonical_name, 40))
        if not name or sensitive_reason(name):
            raise Rejected()
        if any(norm_key(i.canonical_name) == norm_key(name) for i in model.interests):
            raise Busy()  # duplicate -> 409
        now = _now()
        interest = Interest(
            interest_id=interest_id_for("manual:" + name), canonical_name=name, categories=list(dict.fromkeys(body.categories)),
            related_topics=[t for t in dict.fromkeys(_clean(t, 30) for t in body.related_topics) if t and not sensitive_reason(t)][:12],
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


__all__ = ["Busy", "Job", "LiveConversation", "NoEvidence", "NoModel", "NotFound", "ProfileEngine", "Rejected", "UploadError",
           "UserModelService", "stage_of"]
