"""Profile lifecycle: import -> background build -> view/edit/delete. Single user, single profile."""

import asyncio
import logging
import re

from .ollama_client import LLMError
from .profile_builder import ProfileBuilder
from .profile_schemas import ExtractIn, InterestUpdate, Profile, ProfileJob, ProfileOut
from .profile_store import ProfileStore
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


def _clean(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", "", text)).strip()[:limit]


class ProfileService:
    def __init__(self, store: ProfileStore, builder: ProfileBuilder | None):
        self.store = store
        self.builder = builder
        self.job = ProfileJob(status="idle")
        self._task: asyncio.Task | None = None

    @property
    def enabled(self) -> bool:
        return self.builder is not None

    def state(self) -> ProfileOut:
        profile = self.store.load_profile() if self.enabled else None
        return ProfileOut(enabled=self.enabled, has_extract=self.enabled and self.store.has_extract(), job=self.job, profile=profile)

    def profile(self) -> Profile | None:
        return self.store.load_profile() if self.enabled else None

    # ---- build jobs ----

    def import_extract(self, extract: ExtractIn) -> None:
        if self.job.status == "running":
            raise ProfileBusy()
        self.store.save_extract(extract)
        self._start(extract)

    def refresh(self) -> None:
        if self.job.status == "running":
            raise ProfileBusy()
        extract = self.store.load_extract()
        if extract is None:
            raise NoExtract()
        self._start(extract)

    def _start(self, extract: ExtractIn) -> None:
        self.job = ProfileJob(status="running", stage=STAGE_LABELS["queued"], progress=0.0)
        self._task = asyncio.get_running_loop().create_task(self._run(extract))

    async def _run(self, extract: ExtractIn) -> None:
        assert self.builder is not None

        def progress(stage: str, value: float) -> None:
            self.job = ProfileJob(status="running", stage=STAGE_LABELS.get(stage, stage), progress=round(value, 2))

        try:
            profile = await self.builder.build(extract, progress)
            self.store.save_profile(profile)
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
        profile = self.store.load_profile()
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
                self.store.save_profile(profile)
                return profile
        raise InterestNotFound()

    def delete_interest(self, interest_id: str) -> Profile:
        profile = self.store.load_profile()
        if profile is None:
            raise NoProfile()
        remaining = [i for i in profile.interests if i.id != interest_id]
        if len(remaining) == len(profile.interests):
            raise InterestNotFound()
        profile.interests = remaining
        profile.updated_at = utcnow()
        self.store.save_profile(profile)
        return profile

    async def delete_all(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self.store.delete_all()
        self.job = ProfileJob(status="idle")
