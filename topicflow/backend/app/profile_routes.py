"""Personal profile API. Registered only behind the access-token check in main.py."""

from fastapi import FastAPI, Path, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .profile_schemas import ExtractIn, InterestUpdate, ProfileOut
from .profile_service import InterestNotFound, NoExtract, NoProfile, ProfileBusy, ProfileService

INTEREST_ID = Path(pattern=r"^[a-f0-9]{8}$")


def add_profile_routes(app: FastAPI, profiles: ProfileService) -> None:
    @app.exception_handler(ProfileBusy)
    async def _busy(_: Request, __: ProfileBusy):
        return JSONResponse({"detail": "profile_job_running"}, status_code=409)

    @app.exception_handler(NoExtract)
    async def _no_extract(_: Request, __: NoExtract):
        return JSONResponse({"detail": "no_extract"}, status_code=409)

    @app.exception_handler(NoProfile)
    async def _no_profile(_: Request, __: NoProfile):
        return JSONResponse({"detail": "no_profile"}, status_code=404)

    @app.exception_handler(InterestNotFound)
    async def _no_interest(_: Request, __: InterestNotFound):
        return JSONResponse({"detail": "interest_not_found"}, status_code=404)

    def disabled() -> JSONResponse:
        return JSONResponse({"detail": "profile_disabled"}, status_code=403)

    @app.get("/api/profile", response_model=ProfileOut)
    async def get_profile():
        return profiles.state()

    @app.post("/api/profile/import", response_model=ProfileOut, status_code=202)
    async def import_profile(request: Request):
        if not profiles.enabled:
            return disabled()
        try:
            extract = ExtractIn.model_validate_json(await request.body())
        except ValidationError:
            # Never echo the uploaded content back
            return JSONResponse({"detail": "invalid_extract"}, status_code=422)
        profiles.import_extract(extract)
        return profiles.state()

    @app.post("/api/profile/refresh", response_model=ProfileOut, status_code=202)
    async def refresh_profile():
        if not profiles.enabled:
            return disabled()
        profiles.refresh()
        return profiles.state()

    @app.patch("/api/profile/interests/{interest_id}", response_model=ProfileOut)
    async def update_interest(body: InterestUpdate, interest_id: str = INTEREST_ID):
        if not profiles.enabled:
            return disabled()
        profiles.update_interest(interest_id, body)
        return profiles.state()

    @app.delete("/api/profile/interests/{interest_id}", response_model=ProfileOut)
    async def delete_interest(interest_id: str = INTEREST_ID):
        if not profiles.enabled:
            return disabled()
        profiles.delete_interest(interest_id)
        return profiles.state()

    @app.delete("/api/profile", response_model=ProfileOut)
    async def delete_profile():
        if not profiles.enabled:
            return disabled()
        await profiles.delete_all()
        return profiles.state()
