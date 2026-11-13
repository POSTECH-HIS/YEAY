"""User Model lifecycle per profile slot: import -> background build -> review/edit -> rebuild -> delete.

Slots (one per person) and the active slot come from ProfileLibrary, shared with the profile screen. All
imported evidence is kept in the slot's SQLite file so the model can be rebuilt; user decisions (confirm,
disable, visibility, rename, category edits, removal) survive rebuilds.
"""

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel

from ..ollama_client import LLMError
from ..profile.store import ProfileLibrary
from . import confidence as conf
from .pipeline import UserModelBuilder, engagement_for, interest_id_for
from .schemas import Evidence, Interest, InterestCreate, InterestPatch, UserModel
from .sources import SourceError, from_takeout, parse_upload, source_status
from .store import UserModelStore
from .taxonomy import canonical, norm_key, sensitive_reason

log = logging.getLogger("topicflow.usermodel")

MAX_EVIDENCE = 30_000
STAGES = {"queued": "대기 중", "labeling": "주제 추출 중", "grouping": "관심사 정리 중", "done": "완료"}
ERRORS = {
    "llm_unavailable": "모델에 연결할 수 없어 사용자 모델을 만들지 못했어요.",
    "llm_timeout": "모델 응답 시간이 초과되어 사용자 모델을 만들지 못했어요.",
    "no_items": "분석할 기록이 없어요.",
    "no_labels": "기록에서 관심사를 찾지 못했어요.",
}
CARRIED = ("user_confirmed", "validation", "validated_at", "status", "visibility")


class Busy(Exception):
    pass


class NoModel(Exception):
    pass


class NoEvidence(Exception):
    pass


class NotFound(Exception):
    pass


class Rejected(Exception):
    """A manual interest that the sensitive-topic filter does not allow."""


class Job(BaseModel):
    status: str = "idle"  # idle | running | done | error
    stage: str | None = None
    progress: float = 0.0
    error: str | None = None
    slot: str | None = None


def _clean(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f<>]", "", text)).strip()[:limit]


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UserModelService:
    def __init__(self, library: ProfileLibrary, builder: UserModelBuilder | None):
        self.library = library
        self.builder = builder
        self.job = Job()
        self._task: asyncio.Task | None = None
        self._cache: dict[str, tuple[float, UserModel | None]] = {}  # slot -> (mtime, model)

    @property
    def enabled(self) -> bool:
        return self.builder is not None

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
        cached = self._cache.get(slot)
        if cached and cached[0] == mtime:
            return cached[1]
        model = store.load()
        self._cache[slot] = (mtime, model)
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
        legacy = active is not None and self.library.store(active).has_extract()
        return {
            "enabled": self.enabled, "active_id": active, "profiles": slots,
            "job": self.job.model_dump() if self.job.slot == active else Job().model_dump(),
            "model": self.model(active).model_dump(mode="json") if active and self.model(active) else None,
            "legacy_extract": legacy,
            "min_confidence": conf.MIN_CONFIDENCE_FOR_RECOMMENDATION,
        }

    def evidence_for(self, interest_id: str) -> list[Evidence]:
        model, store = self._require()
        interest = self._find(model, interest_id)
        ev = store.evidence(interest.evidence_ids)
        return sorted(ev, key=lambda e: e.timestamp.timestamp() if e.timestamp else 0, reverse=True)

    def edit_log(self) -> list[dict]:
        store = self.store()
        return store.edit_log() if store else []

    # ---- import / build ----

    def import_upload(self, data: Any) -> str:
        if self.job.status == "running":
            raise Busy()
        kind, evidence = parse_upload(data)  # raises SourceError
        if not evidence:
            raise SourceError("no_records")
        if self.library.active_id() is None:
            self.library.create(f"프로필 {len(self.library.slots()) + 1}")
        via = "takeout" if kind == "takeout" else "user_list" if kind == "user_provided" else "api_file"
        now = _now()
        for e in evidence:
            e.collected_via, e.collected_at = via, now
        self.import_evidence(self.library.active_id(), evidence)  # type: ignore[arg-type]
        return kind

    def import_evidence(self, slot: str, evidence: list[Evidence]) -> None:
        """Merges new records into a slot's evidence and rebuilds that slot's model (upload or OAuth sync)."""
        if self.job.status == "running":
            raise Busy()
        store = self.store(slot)
        assert store is not None
        merged = {e.evidence_id: e for e in store.evidence()}
        for e in evidence:
            if e.evidence_id in merged:
                merged[e.evidence_id].weight = max(merged[e.evidence_id].weight, e.weight)
            else:
                merged[e.evidence_id] = e
        if len(merged) > MAX_EVIDENCE:
            raise SourceError("too_many_records")
        self._start(slot, list(merged.values()))

    def rebuild(self) -> None:
        if self.job.status == "running":
            raise Busy()
        slot = self.library.active_id()
        store = self.store(slot)
        evidence = store.evidence() if store else []
        if not evidence and slot and self.library.store(slot).has_extract():
            evidence = from_takeout(self.library.store(slot).load_extract())  # type: ignore[arg-type]  # v1 profile data
        if not slot or not evidence:
            raise NoEvidence()
        self._start(slot, evidence)

    def _start(self, slot: str, evidence: list[Evidence]) -> None:
        self.job = Job(status="running", stage=STAGES["queued"], slot=slot)
        self._task = asyncio.get_running_loop().create_task(self._run(slot, evidence))

    async def _run(self, slot: str, evidence: list[Evidence]) -> None:
        assert self.builder is not None
        store = self.store(slot)
        assert store is not None
        previous = store.load()

        def progress(stage: str, value: float) -> None:
            self.job = Job(status="running", stage=STAGES.get(stage, stage), progress=round(value, 2), slot=slot)

        try:
            for e in evidence:
                e.extracted_topics = []
            model = await self.builder.build(evidence, progress, rejected=previous.rejected if previous else [])
            if previous is not None:
                model.interests = self._carry_edits(previous, model, evidence)
            store.save(model, evidence)
            self.job = Job(status="done", stage=STAGES["done"], progress=1.0, slot=slot)
            log.info("user model built: interests=%d evidence=%d chunks=%d failed=%d ms=%s", len(model.interests),
                     len(evidence), model.build.llm_chunks, model.build.failed_chunks, model.build.duration_ms)
        except asyncio.CancelledError:
            self.job = Job()
            raise
        except LLMError as exc:
            self.job = Job(status="error", error=ERRORS.get(exc.error_type, "사용자 모델 생성 중 오류가 발생했어요."), slot=slot)
            log.warning("user model build failed: %s", exc.error_type)
        except Exception as exc:  # never log record contents
            self.job = Job(status="error", error=ERRORS.get(str(exc), "사용자 모델 생성 중 오류가 발생했어요."), slot=slot)
            log.warning("user model build failed: %s", type(exc).__name__)

    @staticmethod
    def _carry_edits(previous: UserModel, model: UserModel, evidence: list[Evidence]) -> list[Interest]:
        old = {i.interest_id: i for i in previous.interests}
        out: list[Interest] = []
        by_id = {e.evidence_id: e for e in evidence}
        reference = max((e.timestamp for e in evidence if e.timestamp), default=None)
        for new in model.interests:
            prev = old.pop(new.interest_id, None)
            if prev is not None:
                update: dict[str, Any] = {k: getattr(prev, k) for k in CARRIED}
                update |= {f: getattr(prev, f) for f in prev.user_edited_fields}
                update["user_edited_fields"] = prev.user_edited_fields
                if prev.engagement_type == "confirmed_participation":
                    update["engagement_type"] = "confirmed_participation"
                new = new.model_copy(update=update)
                if new.user_confirmed:
                    ev = [by_id[i] for i in new.evidence_ids if i in by_id]
                    score, br = conf.compute(new.canonical_name, ev, reference, True)
                    new = new.model_copy(update={"confidence": score, "confidence_breakdown": br})
            out.append(new)
        out += [i for i in old.values() if i.origin == "manual"]  # hand-added interests are never dropped
        return out

    async def wait(self) -> None:
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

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
        if patch.status is not None:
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
            ev = store.evidence(interest.evidence_ids)
            reference = model.build.data_last
            score, br = conf.compute(interest.canonical_name, ev, reference, interest.user_confirmed)
            interest.confidence, interest.confidence_breakdown = score, br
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

    async def cancel_slot(self, slot: str) -> None:
        """Before a slot is deleted: stop a build that would write into it."""
        if self.job.status == "running" and self.job.slot == slot and self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self.job = Job()
        self._cache.pop(slot, None)

    async def delete_data(self) -> None:
        """Deletes the active slot's User Model, its evidence and any v1 extract/profile (the slot stays)."""
        slot = self.library.active_id()
        if slot is None:
            return
        if self.job.status == "running" and self.job.slot == slot and self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self.job = Job()
        self.library.store(slot).delete_all()
        self._cache.pop(slot, None)


def sources_overview(evidence: list[Evidence]) -> list[dict]:
    return [s.model_dump() for s in source_status(evidence)]
