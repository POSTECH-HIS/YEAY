"""Profile slots: several named profiles (one per person), one of them active.

Each slot holds that person's User Model (app/usermodel, built and edited through /api/usermodel). The v1
profile builder (one LLM-built profile.json per slot) was retired in favour of the evidence-based User Model
(docs/DECISIONS.md D27); a v1 extract left in a slot can still be rebuilt into a User Model.
"""

import re
from collections.abc import Awaitable, Callable

from .profile_schemas import ProfileJob, ProfileOut, ProfileSlotOut
from .profile_store import ProfileLibrary
from .usermodel.store import UserModelStore


class ProfileSlotNotFound(Exception):
    pass


class TooManyProfiles(Exception):
    pass


def _clean(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", "", text)).strip()[:limit]


class ProfileService:
    def __init__(self, library: ProfileLibrary, enabled: bool, before_delete: Callable[[str], Awaitable[None]] | None = None):
        self.library = library
        self._enabled = enabled
        self.before_delete = before_delete  # e.g. cancel a User Model build of that slot

    @property
    def enabled(self) -> bool:
        return self._enabled

    def state(self) -> ProfileOut:
        if not self.enabled:
            return ProfileOut(enabled=False, has_extract=False, job=ProfileJob(status="idle"), profile=None)
        slots = []
        for slot in self.library.slots():
            store = UserModelStore(self.library.store(slot["id"]).dir)
            model = store.load() if store.path.is_file() else None
            slots.append(ProfileSlotOut(**slot, has_profile=model is not None,
                                        interest_count=len(model.interests) if model else 0, building=False))
        active = self.library.active_store()
        return ProfileOut(enabled=True, has_extract=active is not None and active.has_extract(), job=ProfileJob(status="idle"),
                          profile=None, active_id=self.library.active_id(), profiles=slots)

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
        if self.before_delete is not None:
            await self.before_delete(slot_id)
        self.library.remove(slot_id)
