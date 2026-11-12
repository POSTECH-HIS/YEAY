"""Profile lifecycle: import -> background build -> view/edit/delete.

Several named profiles (e.g. one per person) can be stored; the active one is used for recommendations
and by the single-profile endpoints. Only one build runs at a time.
"""

import asyncio
import logging
import re

from .ollama_client import LLMError
from .profile_builder import ProfileBuilder
from .profile_schemas import ExtractIn, InterestUpdate, Profile, ProfileJob, ProfileOut, ProfileSlotOut
from .profile_store import ProfileLibrary, ProfileStore
from .session_store import utcnow

log = logging.getLogger("topicflow.profile")

STAGE_LABELS = {"queued": "대기 중", "labeling": "주제 분류 중", "grouping": "관심사 그룹화 중", "done": "완료"}
ERROR_MESSAGES = {
    "llm_unavailable": "추천 모델에 연결할 수 없어 프로필을 만들지 못했어요.",
    "llm_timeout": "모델 응답 시간이 초과되어 프로필을 만들지 못했어요.",
    "no_items": "분석할 기록이 없어요.",
    "no_labels": "기록에서 관심사를 찾지 못했어요.",
}


class ProfileBusy(Exception):
    pass


class NoExtract(Exception):
    pass


class InterestNotFound(Exception):
    pass


class NoProfile(Exception):
    pass


class ProfileSlotNotFound(Exception):
    pass


class TooManyProfiles(Exception):
    pass


def _clean(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", "", text)).strip()[:limit]


class ProfileService:
    def __init__(self, library: ProfileLibrary, builder: ProfileBuilder | None):
        self.library = library
        self.builder = builder
        self.job = ProfileJob(status="idle")
        self._job_slot: str | None = None  # profile the current/last job belongs to
        self._task: asyncio.Task | None = None

    @property
    def enabled(self) -> bool:
        return self.builder is not None

    def _building(self, slot_id: str) -> bool:
        return self.job.status == "running" and self._job_slot == slot_id

    def state(self) -> ProfileOut:
        if not self.enabled:
            return ProfileOut(enabled=False, has_extract=False, job=self.job, profile=None)
        active = self.library.active_id()
        slots = []
        for slot in self.library.slots():
            loaded = self.library.store(slot["id"]).load_profile()
            slots.append(
                ProfileSlotOut(
                    **slot,
                    has_profile=loaded is not None,
                    interest_count=len(loaded.interests) if loaded else 0,
                    building=self._building(slot["id"]),
                )
            )
        store = self.library.active_store()
        return ProfileOut(
            enabled=True,
            has_extract=store is not None and store.has_extract(),
            job=self.job if active is not None and self._job_slot == active else ProfileJob(status="idle"),
            profile=store.load_profile() if store else None,
            active_id=active,
            profiles=slots,
        )

    def profile(self) -> Profile | None:
        store = self.library.active_store() if self.enabled else None
        return store.load_profile() if store else None

    def _active_store(self) -> ProfileStore:
        store = self.library.active_store()
        if store is None:
            raise NoProfile()
        return store

    # ---- profile slots ----

    def create_slot(self, name: str) -> None:
        try:
            self.library.create(_clean(name, 20) or "프로필")
        except ValueError:
            raise TooManyProfiles() from None

    def activate_slot(self, slot_id: str) -> None:
        try:
            self.library.activate(slot_id)
        except KeyError:
            raise ProfileSlotNotFound() from None

    def rename_slot(self, slot_id: str, name: str) -> None:
        try:
            self.library.rename(slot_id, _clean(name, 20) or "프로필")
        except KeyError:
            raise ProfileSlotNotFound() from None

    async def delete_slot(self, slot_id: str) -> None:
        if slot_id not in {s["id"] for s in self.library.slots()}:
            raise ProfileSlotNotFound()
        if self._job_slot == slot_id:
            if self._task is not None and not self._task.done():
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)
            self.job, self._job_slot = ProfileJob(status="idle"), None
        self.library.remove(slot_id)

    # ---- build jobs ----

    def import_extract(self, extract: ExtractIn) -> None:
        if self.job.status == "running":
            raise ProfileBusy()
        if self.library.active_id() is None:
            self.library.create(f"프로필 {len(self.library.slots()) + 1}")
        store = self._active_store()
        store.save_extract(extract)
        self._start(store, extract)

    def refresh(self) -> None:
        if self.job.status == "running":
            raise ProfileBusy()
        store = self.library.active_store()
        extract = store.load_extract() if store else None
        if store is None or extract is None:
            raise NoExtract()
        self._start(store, extract)

    def _start(self, store: ProfileStore, extract: ExtractIn) -> None:
        self.job = ProfileJob(status="running", stage=STAGE_LABELS["queued"], progress=0.0)
        self._job_slot = store.dir.name
        self._task = asyncio.get_running_loop().create_task(self._run(store, extract))

    async def _run(self, store: ProfileStore, extract: ExtractIn) -> None:
        assert self.builder is not None

        def progress(stage: str, value: float) -> None:
            self.job = ProfileJob(status="running", stage=STAGE_LABELS.get(stage, stage), progress=round(value, 2))

        try:
            profile = await self.builder.build(extract, progress)
            store.save_profile(profile)  # the profile the job was started for, even if another is active now
            self.job = ProfileJob(status="done", stage=STAGE_LABELS["done"], progress=1.0)
            log.info("profile built: interests=%d chunks=%d failed=%d", len(profile.interests), profile.summary.llm_chunks, profile.summary.failed_chunks)
        except asyncio.CancelledError:
            self.job = ProfileJob(status="idle")
            raise
        except LLMError as exc:
            self.job = ProfileJob(status="error", error=ERROR_MESSAGES.get(exc.error_type, "프로필 생성 중 오류가 발생했어요."))
            log.warning("profile build failed: %s", exc.error_type)
        except Exception as exc:  # keep the server alive; never log record contents
            key = str(exc) if str(exc) in ERROR_MESSAGES else None
            self.job = ProfileJob(status="error", error=ERROR_MESSAGES.get(key or "", "프로필 생성 중 오류가 발생했어요."))
            log.warning("profile build failed: %s", type(exc).__name__)

    async def wait(self) -> None:
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    # ---- edits ----

    def update_interest(self, interest_id: str, update: InterestUpdate) -> Profile:
        store = self._active_store()
        profile = store.load_profile()
        if profile is None:
            raise NoProfile()
        for interest in profile.interests:
            if interest.id == interest_id:
                if update.name is not None:
                    interest.name = _clean(update.name, 30) or interest.name
                if update.category is not None:
                    interest.category = _clean(update.category, 30)
                if update.keywords is not None:
                    interest.keywords = [k for k in dict.fromkeys(_clean(k, 20) for k in update.keywords) if k][:10]
                interest.user_edited = True
                profile.updated_at = utcnow()
                store.save_profile(profile)
                return profile
        raise InterestNotFound()

    def delete_interest(self, interest_id: str) -> Profile:
        store = self._active_store()
        profile = store.load_profile()
        if profile is None:
            raise NoProfile()
        remaining = [i for i in profile.interests if i.id != interest_id]
        if len(remaining) == len(profile.interests):
            raise InterestNotFound()
        profile.interests = remaining
        profile.updated_at = utcnow()
        store.save_profile(profile)
        return profile

    async def delete_active(self) -> None:
        """Deletes the active profile together with its extract and its slot."""
        active = self.library.active_id()
        if active is not None:
            await self.delete_slot(active)
