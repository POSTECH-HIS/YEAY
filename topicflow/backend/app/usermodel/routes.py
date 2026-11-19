"""/api/usermodel: the active profile's User Model (behind the access token like every /api route; operator only).

Slots (create / activate / rename / delete a person's profile) stay under /api/profiles*.
The Takeout upload is the request body itself (a .zip or the watch-history .html, any content type), streamed to a
private temporary file in the slot directory, parsed, and deleted before the response; its size limit is
TAKEOUT_MAX_UPLOAD_BYTES (main.py: BodySizeLimitMiddleware override for this path).
"""

import asyncio
import logging
import os
import tempfile
from pathlib import Path as FsPath

from fastapi import FastAPI, Path, Request
from fastapi.responses import JSONResponse

from ..profiler.upload import UploadError
from .schemas import InterestCreate, InterestPatch
from .service import Busy, LiveConversation, NoEvidence, NoModel, NotFound, Rejected, UserModelService

log = logging.getLogger("topicflow.usermodel")
INTEREST_ID = Path(pattern=r"^i_[a-f0-9]{8}$")
TAKEOUT_PATH = "/api/usermodel/takeout"


def add_usermodel_routes(app: FastAPI, service: UserModelService) -> None:
    def err(detail: str, code: int) -> JSONResponse:
        return JSONResponse({"detail": detail}, status_code=code)

    @app.exception_handler(LiveConversation)
    async def _live(_: Request, __: LiveConversation):
        return err("live_conversation", 409)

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

    @app.post(TAKEOUT_PATH, status_code=202)
    async def upload_takeout(request: Request):
        if not service.enabled:
            return disabled()
        service._check_free()  # before reading a possibly large body
        try:
            slot = service.library.active_id() or service.library.create(f"프로필 {len(service.library.slots()) + 1}")["id"]
        except ValueError:
            return err("too_many_profiles", 409)
        work = service.library.store(slot).dir
        work.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".takeout-", suffix=".upload", dir=work)  # 0600, deleted below
        size = 0
        try:
            with os.fdopen(fd, "wb") as fh:
                async for chunk in request.stream():
                    size += len(chunk)
                    fh.write(chunk)
            if size == 0:
                return err("empty_upload", 422)
            summary = await service.import_takeout(FsPath(name))
        except UploadError as exc:
            return JSONResponse({"detail": exc.code, "message": exc.message}, status_code=422)  # never file content
        except (Busy, NoEvidence):
            raise
        except Exception as exc:  # e.g. an encrypted zip or a damaged file the parser cannot read
            log.warning("takeout upload unreadable: %s", type(exc).__name__)  # the type only, never content
            return JSONResponse({"detail": "unreadable_file", "message": "파일을 읽지 못했어요. Takeout에서 받은 zip(또는 시청 기록.html)을 그대로 올려 주세요."},
                                status_code=422)
        finally:
            FsPath(name).unlink(missing_ok=True)
        return {**service.state(), "takeout": summary}

    @app.delete(TAKEOUT_PATH)
    async def delete_takeout():
        if not service.enabled:
            return disabled()
        await service.delete_takeout()
        return service.state()

    @app.post("/api/usermodel/rebuild", status_code=202)
    async def rebuild():
        if not service.enabled:
            return disabled()
        service.rebuild()
        return service.state()

    @app.post("/api/usermodel/rebuild/cancel")
    async def cancel_build():
        """Stops the active profile's running analysis (e.g. before a live conversation); the previous version stays."""
        await service.cancel_active()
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

    @app.get("/api/usermodel/universe")
    async def universe():
        """Interest Universe geometry of the active profile: cached per revision, computed off the event loop (no model
        call). Ids and coordinates only; names come from GET /api/usermodel."""
        if not service.enabled:
            return disabled()
        return await asyncio.to_thread(service.universe)

    @app.get("/api/usermodel/versions")
    async def versions():
        if not service.enabled:
            return disabled()
        return {"versions": service.versions()}

    @app.get("/api/usermodel/versions/{revision}")
    async def version(revision: int = Path(ge=0, le=1_000_000)):
        if not service.enabled:
            return disabled()
        return service.version(revision).model_dump(mode="json")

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
