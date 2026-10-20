"""Explorer HTTP API (/api/explore). Researcher-driven exploration only: nothing here touches the Cue Engine,
its sessions or its statistics. Same access policy as the rest of the API (loopback + SSH tunnel; POSTs need an
allowed Origin). Scripts come from the built-in Scenario Library (synthetic, shipped with the code), from one
configured directory (EXPLORE_SCRIPT_DIR, git-ignored backend/data by default) by validated file name only, or from
an uploaded file / pasted text that the browser sends as text. All go through the same parser; nothing is written
to disk, and uploaded or pasted scripts live only in this process's memory (bounded)."""

import re
from collections import OrderedDict
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

from ..config import Settings
from ..voice.routes import origin_allowed
from .evolution import EvolutionService
from .schemas import (
    ICONS, PROMPT_VERSION, RELATIONAL_STRUCTURES, RUN_PATTERN, SOCIAL_ACTS, STRATEGY_PROMPT_VERSION, ConditionSuggestRequest,
    DensityRequest, DesignRequest, EvolutionRequest, ExplainRequest, ParseRequest, RepresentRequest, SuggestRequest, VerifyRequest,
)
from .design import DesignService
from .library import ScenarioLibrary
from .script import MAX_SCRIPT_BYTES, Script, ScriptError, detect_format, parse_script
from .service import CATEGORY_KO, ExploreService

_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,80}\.txt$")
_TRACE_ID = re.compile(r"^[0-9a-f]{16}$")
_RUN = re.compile(RUN_PATTERN)
MAX_SCRIPTS = 32


def add_explore_routes(app: FastAPI, service: ExploreService | None, settings: Settings, info: dict,
                       library: ScenarioLibrary | None = None) -> None:
    library = library or ScenarioLibrary()
    evolution = EvolutionService(service) if service is not None else None
    design = DesignService(service) if service is not None else None
    scripts: OrderedDict[str, Script] = OrderedDict()  # parsed scripts by id (bounded)

    def remember(script: Script) -> Script:
        scripts[script.id] = script
        scripts.move_to_end(script.id)
        while len(scripts) > MAX_SCRIPTS:
            scripts.popitem(last=False)
        return script

    def require() -> ExploreService:
        if service is None:
            raise HTTPException(status_code=409, detail="explorer disabled (EXPLORE_ENABLED / CUE_ENABLED)")
        return service

    def check_origin(request: Request) -> None:
        if not origin_allowed(request, settings):
            raise HTTPException(status_code=403, detail="origin not allowed")

    def script_or_404(script_id: str, turn: int) -> Script:
        script = scripts.get(script_id) or next((x for x in library.scripts.values() if x.id == script_id), None)
        if script is None:
            raise HTTPException(status_code=404, detail="script not loaded (load or paste it again)")
        if turn > len(script.turns):
            raise HTTPException(status_code=422, detail="turn beyond the end of the script")
        return script

    script_dir: Path = settings.explore_script_dir

    @app.get("/api/explore/status")
    async def explore_status() -> dict:
        return {"available": service is not None, "model": info.get("model"), "endpoint": info.get("endpoint"),
                "prompt_version": PROMPT_VERSION, "script_dir_available": script_dir.is_dir(),
                "categories": CATEGORY_KO, "icons": {k: v[0] for k, v in ICONS.items()},
                "llm_calls": None if service is None else service.calls, "library_problems": len(library.problems),
                "generation": None if service is None else service.generation_config(),
                "evolution": None if evolution is None else evolution.config() | {"llm_calls": evolution.calls},
                "strategy_prompt_version": STRATEGY_PROMPT_VERSION, "social_acts": SOCIAL_ACTS,
                "relational_structures": {k: v["ko"] for k, v in RELATIONAL_STRUCTURES.items()},
                "design": None if design is None else design.config(),
                "traces": None if service is None else {"stored": len(service.traces), "limit": service.traces.limit,
                                                        "prompts_captured": service.capture_prompts}}

    @app.get("/api/explore/library")
    async def list_library() -> list[dict]:
        """Scenario metadata for the dashboard only (never sent to the model)."""
        return library.listing()

    @app.get("/api/explore/library/{scenario_id}")
    async def load_scenario(scenario_id: str) -> dict:
        script = library.get(scenario_id)
        if script is None:
            raise HTTPException(status_code=404, detail="scenario not found")
        return remember(script).view()

    @app.get("/api/explore/scripts")
    async def list_scripts() -> list[dict]:
        if not script_dir.is_dir():
            return []
        out = []
        for path in sorted(script_dir.glob("*.txt")):
            if _NAME.match(path.name) and path.is_file() and path.stat().st_size <= MAX_SCRIPT_BYTES:
                out.append({"name": path.name, "bytes": path.stat().st_size})
        return out

    @app.get("/api/explore/scripts/{name}")
    async def load_script(name: str) -> dict:
        if not _NAME.match(name):
            raise HTTPException(status_code=422, detail="invalid script name")
        path = (script_dir / name).resolve()
        if path.parent != script_dir.resolve() or not path.is_file():  # no traversal, no symlink escapes
            raise HTTPException(status_code=404, detail="script not found")
        if path.stat().st_size > MAX_SCRIPT_BYTES:
            raise HTTPException(status_code=413, detail="script too large")
        try:
            script = parse_script(path.read_text(encoding="utf-8"), name, "txt", "server")
        except (ScriptError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc) if isinstance(exc, ScriptError) else "not UTF-8 text") from None
        return remember(script).view()

    @app.post("/api/explore/parse")
    async def parse_text(request: Request, body: ParseRequest) -> dict:
        check_origin(request)
        fmt = detect_format(body.text, body.name) if body.format == "auto" else body.format
        try:
            return remember(parse_script(body.text, body.name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1], fmt, body.source)).view()
        except ScriptError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.post("/api/explore/suggestions")
    async def suggestions(request: Request, body: SuggestRequest) -> dict:
        """Exploration Mode, stage 1: up to three grounded social actions at `turn` (no intervention gate)."""
        check_origin(request)
        svc = require()
        script = script_or_404(body.script, body.turn)
        return await svc.suggest(script, body.turn, body.assisted_speaker, body.run)

    @app.post("/api/explore/representations")
    async def representations(request: Request, body: RepresentRequest) -> dict:
        """Stage 2: the one selected social action in every cue format."""
        check_origin(request)
        svc = require()
        script = script_or_404(body.script, body.turn)
        try:
            return await svc.represent(script, body.turn, body.assisted_speaker, body.suggestion, body.run)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.post("/api/explore/strategies")
    async def strategies(request: Request, body: RepresentRequest) -> dict:
        """Stage 2b: the same selected action in information-type strategies (anchor, action, relation, scaffold...)."""
        check_origin(request)
        svc = require()
        script = script_or_404(body.script, body.turn)
        try:
            return await svc.strategies(script, body.turn, body.assisted_speaker, body.suggestion, body.run)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.post("/api/explore/explain")
    async def explain(request: Request, body: ExplainRequest) -> dict:
        """Model-generated, post-hoc explanation of a suggestion or of one generated representation (on demand)."""
        check_origin(request)
        svc = require()
        script = script_or_404(body.script, body.turn)
        try:
            return await svc.explain(script, body.turn, body.assisted_speaker, body.suggestion, body.target, body.run)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        except LookupError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None

    @app.post("/api/explore/design/decompose")
    async def design_decompose(request: Request, body: RepresentRequest) -> dict:
        """Representation Design Lab stage 1: lock the suggestion and decompose its meaning (validated, traced)."""
        check_origin(request)
        require()
        script = script_or_404(body.script, body.turn)
        try:
            return await design.decompose(script, body.turn, body.assisted_speaker, body.suggestion, body.run)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.post("/api/explore/design/representations")
    async def design_representations(request: Request, body: DesignRequest) -> dict:
        """Stages 2–4 on a locked decomposition: deterministic plan, encodings, semantic-preservation checks."""
        check_origin(request)
        require()
        script = script_or_404(body.script, body.turn)
        try:
            return await design.design(script, body.turn, body.assisted_speaker, body.decomposition_id, body.rules, body.device, body.run)
        except LookupError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.post("/api/explore/design/verify")
    async def design_verify(request: Request, body: VerifyRequest) -> dict:
        """Optional model check of one representation against the decomposition (labelled model judgement)."""
        check_origin(request)
        require()
        script = script_or_404(body.script, body.turn)
        try:
            return await design.verify(script, body.turn, body.assisted_speaker, body.decomposition_id, body.family, body.run)
        except LookupError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.post("/api/explore/design/density")
    async def design_density(request: Request, body: DensityRequest) -> dict:
        """Encoding density (low/medium/high) × modality (text, icon only, icon + text, text-free pictographic flow) ×
        linguistic granularity, all from the locked decomposition; unsupported combinations come with their reason."""
        check_origin(request)
        require()
        script = script_or_404(body.script, body.turn)
        limits = body.limits.model_dump(exclude_none=True) if body.limits else None
        try:
            return await design.density(script, body.turn, body.assisted_speaker, body.decomposition_id, limits, body.run)
        except LookupError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.get("/api/explore/traces/{trace_id}")
    async def get_trace(request: Request, trace_id: str) -> dict:
        """Full generation trace (exact model requests, raw outputs, validation, stage timings). Memory only."""
        check_origin(request)
        svc = require()
        trace = svc.traces.get(trace_id) if _TRACE_ID.match(trace_id) else None
        if trace is None:
            raise HTTPException(status_code=404, detail="trace not retained (bounded in-memory store, or cleared)")
        return trace

    @app.delete("/api/explore/traces")
    async def clear_traces(request: Request) -> dict:
        check_origin(request)
        return {"cleared": require().traces.clear()}

    @app.post("/api/explore/runs/{run}/cancel")
    async def cancel_run(request: Request, run: str) -> dict:
        """Fresh Inference: no further model request is sent for this run (one already sent finishes on the server)."""
        check_origin(request)
        svc = require()
        if not _RUN.match(run):
            raise HTTPException(status_code=422, detail="invalid run id")
        svc.runs.cancel(run)
        return svc.runs.info(run)

    @app.get("/api/explore/runs/{run}")
    async def run_info(run: str) -> dict:
        svc = require()
        info = svc.runs.info(run) if _RUN.match(run) else None
        if info is None:
            raise HTTPException(status_code=404, detail="unknown run")
        return info

    @app.post("/api/explore/evolution")
    async def evolution_state(request: Request, body: EvolutionRequest) -> dict:
        """Layer A: the conversation evolution state after `turn` (computed incrementally from turns 1..turn only)."""
        check_origin(request)
        require()
        script = script_or_404(body.script, body.turn)
        return await evolution.snapshot(script, body.turn, body.run)

    @app.post("/api/explore/evolution/suggestions")
    async def evolution_suggestions(request: Request, body: ConditionSuggestRequest) -> dict:
        """Layer B under one documented input condition (current turn only / recent window / window + state)."""
        check_origin(request)
        require()
        script = script_or_404(body.script, body.turn)
        return await evolution.suggest(script, body.turn, body.assisted_speaker, body.condition, body.run)
