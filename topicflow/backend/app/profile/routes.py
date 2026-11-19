"""Profile slot API (one slot per person; the active slot's User Model is used for recommendations).

The User Model itself (import, interests, evidence, edits) is under /api/usermodel (app/usermodel/routes.py).
"""

from fastapi import FastAPI, Path, Request
from fastapi.responses import JSONResponse

from .schemas import ProfileOut, ProfileSlotIn
from .service import ProfileService, ProfileSlotNotFound, TooManyProfiles

PROFILE_ID = Path(pattern=r"^[a-f0-9]{8}$")


def add_profile_routes(app: FastAPI, profiles: ProfileService) -> None:
    @app.exception_handler(ProfileSlotNotFound)
    async def _no_slot(_: Request, __: ProfileSlotNotFound):
        return JSONResponse({"detail": "profile_not_found"}, status_code=404)

    @app.exception_handler(TooManyProfiles)
    async def _too_many(_: Request, __: TooManyProfiles):
        return JSONResponse({"detail": "too_many_profiles"}, status_code=409)

    def disabled() -> JSONResponse:
        return JSONResponse({"detail": "profile_disabled"}, status_code=403)

    @app.get("/api/profile", response_model=ProfileOut)
    async def get_profile():
        return profiles.state()

    @app.post("/api/profiles", response_model=ProfileOut, status_code=201)
    async def create_profile_slot(body: ProfileSlotIn):
        if not profiles.enabled:
            return disabled()
        profiles.create_slot(body.name)
        return profiles.state()

    @app.post("/api/profiles/{profile_id}/activate", response_model=ProfileOut)
    async def activate_profile_slot(profile_id: str = PROFILE_ID):
        if not profiles.enabled:
            return disabled()
        profiles.activate_slot(profile_id)
        return profiles.state()

    @app.patch("/api/profiles/{profile_id}", response_model=ProfileOut)
    async def rename_profile_slot(body: ProfileSlotIn, profile_id: str = PROFILE_ID):
        if not profiles.enabled:
            return disabled()
        profiles.rename_slot(profile_id, body.name)
        return profiles.state()

    @app.delete("/api/profiles/{profile_id}", response_model=ProfileOut)
    async def delete_profile_slot(profile_id: str = PROFILE_ID):
        if not profiles.enabled:
            return disabled()
        revocation = await profiles.delete_slot(profile_id)
        return {**profiles.state().model_dump(), "google_revocation": revocation}
