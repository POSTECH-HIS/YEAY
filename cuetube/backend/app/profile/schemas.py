"""Schemas of the profile slot API (one slot per person; the interests themselves are under /api/usermodel)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProfileSlotOut(BaseModel):
    id: str
    name: str
    created_at: datetime
    has_profile: bool
    interest_count: int
    building: bool


class ProfileOut(BaseModel):
    enabled: bool
    active_id: str | None = None
    profiles: list[ProfileSlotOut] = Field(default_factory=list)
    # only on DELETE: Google's answer to revoking the deleted profile's YouTube grant (the local token and data are
    # deleted regardless): none | revoked | already_invalid | failed
    google_revocation: str | None = None


class ProfileSlotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=20)
