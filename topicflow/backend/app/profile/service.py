"""Profile slots: several named profiles (one per person), one of them active.

Each slot holds that person's User Model (app/usermodel, built by the interest profiler and edited through
/api/usermodel) and, if connected, the YouTube account token (app/youtube).
"""

import re
from collections.abc import Awaitable, Callable

from ..usermodel.store import UserModelStore
from .schemas import ProfileOut, ProfileSlotOut
from .store import ProfileLibrary


class ProfileSlotNotFound(Exception):
    pass


class TooManyProfiles(Exception):
    pass


def _clean(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", "", text)).strip()[:limit]


class ProfileService:
    def __init__(self, library: ProfileLibrary, enabled: bool, before_delete: Callable[[str], Awaitable[str | None]] | None = None):
        self.library = library
        self._enabled = enabled
        self.before_delete = before_delete  # e.g. cancel a User Model build of that slot

    @property
    def enabled(self) -> bool:
        return self._enabled

    def state(self) -> ProfileOut:
        if not self.enabled:
            return ProfileOut(enabled=False)
        slots = []
        for slot in self.library.slots():
            store = UserModelStore(self.library.store(slot["id"]).dir)
            model = store.load() if store.path.is_file() else None
            slots.append(ProfileSlotOut(**slot, has_profile=model is not None,
                                        interest_count=len(model.interests) if model else 0, building=False))
        return ProfileOut(enabled=True, active_id=self.library.active_id(), profiles=slots)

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

    async def delete_slot(self, slot_id: str) -> str | None:
        """Returns what before_delete reports (the Google revocation result), None without a hook."""
        if slot_id not in {s["id"] for s in self.library.slots()}:
            raise ProfileSlotNotFound()
        result = None
        if self.before_delete is not None:
            result = await self.before_delete(slot_id)
        self.library.remove(slot_id)
        return result
