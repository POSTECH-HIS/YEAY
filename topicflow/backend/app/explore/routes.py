"""Explorer HTTP API (/api/explore). Researcher-driven exploration only: nothing here touches the Cue Engine,
its sessions or its statistics. Same access policy as the rest of the API (loopback + SSH tunnel; POSTs need an
allowed Origin). Scripts are read from one configured directory (EXPLORE_SCRIPT_DIR, git-ignored backend/data
by default) by validated file name only, or parsed from pasted text; nothing is written to disk."""

import re
from collections import OrderedDict
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

from ..config import Settings
from ..voice.routes import origin_allowed
from .schemas import ICONS, PROMPT_VERSION, ParseRequest, RepresentRequest, SuggestRequest
from .script import Script, ScriptError, parse_script
from .service import CATEGORY_KO, ExploreService

_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,80}\.txt$")
MAX_SCRIPT_BYTES = 64 * 1024
MAX_SCRIPTS = 32


def add_explore_routes(app: FastAPI, service: ExploreService | None, settings: Settings, info: dict) -> None:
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
        script = scripts.get(script_id)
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
                "llm_calls": None if service is None else service.calls}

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
            script = parse_script(path.read_text(encoding="utf-8"), name)
        except (ScriptError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc) if isinstance(exc, ScriptError) else "not UTF-8 text") from None
        return remember(script).view()

    @app.post("/api/explore/parse")
    async def parse_text(request: Request, body: ParseRequest) -> dict:
        check_origin(request)
        try:
            return remember(parse_script(body.text, body.name)).view()
        except ScriptError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.post("/api/explore/suggestions")
    async def suggestions(request: Request, body: SuggestRequest) -> dict:
        """Exploration Mode, stage 1: up to three grounded social actions at `turn` (no intervention gate)."""
        check_origin(request)
        svc = require()
        script = script_or_404(body.script, body.turn)
        return await svc.suggest(script, body.turn, body.assisted_speaker)

    @app.post("/api/explore/representations")
    async def representations(request: Request, body: RepresentRequest) -> dict:
        """Stage 2: the one selected social action in every cue format."""
        check_origin(request)
        svc = require()
        script = script_or_404(body.script, body.turn)
        try:
            return await svc.represent(script, body.turn, body.assisted_speaker, body.suggestion)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
