"""/api/usermodel: the active profile's User Model (behind the access token like every /api route).

Slots (create / activate / rename / delete a person's profile) stay under /api/profiles*.
"""

import json

from fastapi import FastAPI, Path, Request
from fastapi.responses import JSONResponse

from .schemas import InterestCreate, InterestPatch
from .service import Busy, NoEvidence, NoModel, NotFound, Rejected, UserModelService
from .sources import SourceError

INTEREST_ID = Path(pattern=r"^i_[a-f0-9]{8}$")
IMPORT_PATH = "/api/usermodel/import"


def add_usermodel_routes(app: FastAPI, service: UserModelService) -> None:
    def err(detail: str, code: int) -> JSONResponse:
        return JSONResponse({"detail": detail}, status_code=code)

    @app.exception_handler(Busy)
    async def _busy(_: Request, __: Busy):
        return err("usermodel_conflict", 409)

    @app.exception_handler(NoModel)
    async def _no_model(_: Request, __: NoModel):
        return err("no_user_model", 404)

    @app.exception_handler(NoEvidence)
    async def _no_ev(_: Request, __: NoEvidence):
        return err("no_evidence", 409)

    @app.exception_handler(NotFound)
    async def _nf(_: Request, __: NotFound):
        return err("interest_not_found", 404)

    @app.exception_handler(Rejected)
    async def _rej(_: Request, __: Rejected):
        return err("interest_not_allowed", 422)

    def disabled() -> JSONResponse:
        return err("profile_disabled", 403)

    @app.get("/api/usermodel")
    async def get_state():
        return service.state()

    @app.post(IMPORT_PATH, status_code=202)
    async def import_data(request: Request):
        if not service.enabled:
            return disabled()
        try:
            data = json.loads(await request.body())
        except ValueError:
            return err("invalid_json", 422)
        try:
            kind = service.import_upload(data)
        except SourceError as exc:
            return err(str(exc), 422)  # a code, never the uploaded content
        return {**service.state(), "imported": kind}

    @app.post("/api/usermodel/rebuild", status_code=202)
    async def rebuild():
        if not service.enabled:
            return disabled()
        service.rebuild()
        return service.state()

    @app.patch("/api/usermodel/interests/{interest_id}")
    async def patch_interest(body: InterestPatch, interest_id: str = INTEREST_ID):
        if not service.enabled:
            return disabled()
        service.patch_interest(interest_id, body)
        return service.state()

    @app.post("/api/usermodel/interests", status_code=201)
    async def add_interest(body: InterestCreate):
        if not service.enabled:
            return disabled()
        service.add_interest(body)
        return service.state()

    @app.delete("/api/usermodel/interests/{interest_id}")
    async def remove_interest(interest_id: str = INTEREST_ID):
        if not service.enabled:
            return disabled()
        service.remove_interest(interest_id)
        return service.state()

    @app.get("/api/usermodel/interests/{interest_id}/evidence")
    async def interest_evidence(interest_id: str = INTEREST_ID):
        if not service.enabled:
            return disabled()
        return {"interest_id": interest_id, "evidence": [e.model_dump(mode="json") for e in service.evidence_for(interest_id)]}

    @app.get("/api/usermodel/edits")
    async def edits():
        if not service.enabled:
            return disabled()
        return {"edits": service.edit_log()}

    @app.delete("/api/usermodel")
    async def delete_data():
        if not service.enabled:
            return disabled()
        await service.delete_data()
        return service.state()
