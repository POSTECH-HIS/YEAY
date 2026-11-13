"""/api/replay: Scenario Replay (research / demo screen). Sample personas are synthetic; `model=profile` uses the
user's own active User Model and is available only when the profile feature is enabled (access token)."""

from fastapi import FastAPI, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .service import ReplayError, ReplayService

RUN_ID = Path(pattern=r"^[0-9a-f]{12}$")
SCENARIO_ID = Path(pattern=r"^[A-Za-z0-9_]{1,40}$")


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_id: str = Field(pattern=r"^[A-Za-z0-9_]{1,40}$")
    model: str = Field(default="sample", pattern=r"^(sample|profile)$")


def add_replay_routes(app: FastAPI, replay: ReplayService) -> None:
    @app.exception_handler(ReplayError)
    async def _replay_error(_: Request, exc: ReplayError):
        return JSONResponse({"detail": exc.code}, status_code=exc.status)

    @app.get("/api/replay/scenarios")
    async def library() -> dict:
        return {"scenarios": replay.library(), "profile_available": replay.profile_source is not None}

    @app.get("/api/replay/scenarios/{scenario_id}")
    async def scenario(scenario_id: str = SCENARIO_ID) -> dict:
        return replay.scenario(scenario_id)

    @app.post("/api/replay/runs", status_code=201)
    async def create_run(body: RunCreate) -> dict:
        return replay.create_run(body.scenario_id, body.model)

    @app.get("/api/replay/runs/{run_id}")
    async def run_state(run_id: str = RUN_ID) -> dict:
        return replay.run_state(run_id)

    @app.post("/api/replay/runs/{run_id}/step")
    async def step(run_id: str = RUN_ID) -> dict:
        return await replay.step(run_id)

    @app.delete("/api/replay/runs/{run_id}", status_code=204)
    async def delete_run(run_id: str = RUN_ID) -> None:
        replay.delete_run(run_id)
