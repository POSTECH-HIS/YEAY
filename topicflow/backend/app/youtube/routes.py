"""/api/oauth/youtube: connect a person's YouTube account to a profile slot, sync their data, disconnect.

Flow: POST /start {slot_id | name} -> {auth_url}; the browser goes to Google, signs in with *that person's* account and
consents to youtube.readonly; Google redirects to GET /callback?code&state; the server exchanges the code, stores the
token in the slot (0600), reads the data (youtube/collect.py) into the slot's account records and rebuilds that slot's
interests with the interest profiler (together with the slot's Takeout watch history, if any). Each slot is one
person, so A and B connect separately and their data never shares a store. Disconnecting revokes the token at Google
and deletes it; with ?erase=true the records read through the connection are deleted too.
"""

import asyncio
import logging
import re
from datetime import datetime, timezone

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from ..usermodel.service import Busy, UserModelService
from ..usermodel.sources import SourceError
from .collect import CollectError, collect
from .oauth import SCOPE, OAuthError, OAuthService, TokenStore, public_status

log = logging.getLogger("topicflow.youtube")
RETURN_TO = re.compile(r"^#(?:operator(?:/[A-Za-z0-9_-]{8,64})?|profile)$")  # app pages only (no open redirect)


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    name: str | None = Field(default=None, max_length=20)  # creates a new slot when slot_id is not given
    return_to: str = Field(default="#profile", max_length=80)


def add_youtube_routes(app: FastAPI, oauth: OAuthService, usermodel: UserModelService) -> None:
    lib = usermodel.library
    syncing: set[str] = set()

    def err(code: str, status: int = 409) -> JSONResponse:
        return JSONResponse({"detail": code}, status_code=status)

    def slot_ids() -> set[str]:
        return {s["id"] for s in lib.slots()}

    def tokens(slot: str) -> TokenStore:
        return TokenStore(lib.store(slot).dir)

    def status(slot: str) -> dict:
        return {"slot_id": slot, **public_status(tokens(slot)), "syncing": slot in syncing}

    async def sync(slot: str) -> dict:
        store = tokens(slot)
        syncing.add(slot)
        result: dict = {"at": datetime.now(timezone.utc).isoformat()}
        try:
            access = await oauth.access_token(store)
            async with oauth.http() as http:
                channel, evidence, counts = await collect(http, access, app.state.youtube_max_items)
            result.update(status="ok", counts=counts, records=len(evidence))
            token = store.load() or {}
            token.update(channel)
            token["last_sync"] = result
            store.save(token)
            if evidence:
                await _import_when_free(slot, evidence)
            else:
                result["status"] = "empty"
        except (OAuthError, CollectError) as exc:
            result.update(status="error", error=exc.code)
            token = store.load()
            if token is not None:
                token["last_sync"] = result
                store.save(token)
        finally:
            syncing.discard(slot)
        log.info("youtube sync %s: %s", result.get("status"), result.get("counts") or result.get("error"))  # counts only
        return result

    async def _import_when_free(slot: str, evidence) -> None:
        for _ in range(1800):  # one model build at a time (UserModelService); wait up to ~30 min
            try:
                usermodel.import_evidence(slot, evidence)
                return
            except Busy:
                await asyncio.sleep(1)
            except SourceError as exc:
                raise CollectError(str(exc)) from None
        raise CollectError("build_busy")

    @app.get("/api/oauth/youtube/config")
    async def config() -> dict:
        c = oauth.client
        return {
            "configured": oauth.configured and usermodel.enabled, "client_present": c is not None,
            "profiles_enabled": usermodel.enabled, "client_type": c.client_type if c else None,
            "project_id": c.project_id if c else None, "redirect_uri": oauth.redirect_uri,
            "redirect_ok": bool(c and c.redirect_allowed(oauth.redirect_uri)), "scope": SCOPE,
            "available": ["subscription", "liked_video", "playlist_item"],
            "not_available": {"watch_history": "API로 읽을 수 없음 (Takeout 가져오기 사용)", "search_history": "API로 읽을 수 없음 (Takeout)",
                              "watch_later": "API로 읽을 수 없음"},
        }

    @app.get("/api/oauth/youtube/status")
    async def all_status() -> dict:
        return {"slots": [{**status(s["id"]), "name": s["name"]} for s in lib.slots()] if usermodel.enabled else []}

    @app.post("/api/oauth/youtube/start")
    async def start(body: StartIn) -> dict:
        if not usermodel.enabled:
            return err("profile_disabled", 403)
        slot = body.slot_id
        if slot is None:
            try:
                slot = lib.create((body.name or "").strip() or f"프로필 {len(lib.slots()) + 1}")["id"]
            except ValueError:
                return err("too_many_profiles")
        elif slot not in slot_ids():
            return err("profile_not_found", 404)
        try:
            url = oauth.start(slot, body.return_to if RETURN_TO.match(body.return_to) else "#profile")
        except OAuthError as exc:
            return err(exc.code)
        return {"auth_url": url, "slot_id": slot}

    @app.get("/api/oauth/youtube/callback", include_in_schema=False)
    async def callback(state: str = Query("", max_length=200), code: str = Query("", max_length=2000),
                       error: str = Query("", max_length=200)):
        # A browser redirect from Google: answer with a redirect back into the app, never with token data.
        try:
            pending = oauth.take_state(state)
        except OAuthError:
            return RedirectResponse("/#profile?oauth=invalid_state", status_code=303)
        back = pending.return_to
        if error or not code:
            return RedirectResponse(f"/{back}?oauth={'denied' if error == 'access_denied' else 'failed'}", status_code=303)
        if pending.slot not in slot_ids():
            return RedirectResponse(f"/{back}?oauth=profile_not_found", status_code=303)
        try:
            token = await oauth.exchange(code, pending)
        except OAuthError as exc:
            return RedirectResponse(f"/{back}?oauth={exc.code}", status_code=303)
        tokens(pending.slot).save(token)
        task = asyncio.get_running_loop().create_task(sync(pending.slot))
        app.state.youtube_tasks.add(task)
        task.add_done_callback(app.state.youtube_tasks.discard)
        return RedirectResponse(f"/{back}?oauth=connected", status_code=303)

    @app.post("/api/oauth/youtube/{slot_id}/sync")
    async def resync(slot_id: str) -> dict:
        if not usermodel.enabled:
            return err("profile_disabled", 403)
        if slot_id not in slot_ids():
            return err("profile_not_found", 404)
        if slot_id in syncing:
            return err("sync_in_progress")
        result = await sync(slot_id)
        return {**status(slot_id), "result": result}

    @app.delete("/api/oauth/youtube/{slot_id}")
    async def disconnect(slot_id: str, erase: bool = Query(False)) -> dict:
        """Revokes the grant at Google and deletes the token. erase=true also deletes the records read through the
        connection (the interests are rebuilt from the Takeout history if there is one, otherwise deleted)."""
        if not usermodel.enabled:
            return err("profile_disabled", 403)
        if slot_id not in slot_ids():
            return err("profile_not_found", 404)
        revocation = await oauth.revoke(tokens(slot_id))
        erased = await usermodel.erase_account_records(slot_id) if erase else None
        log.info("youtube disconnect: google=%s erase=%s result=%s", revocation, erase, erased)
        return {**status(slot_id), "erased": erased, "local_token_deleted": True, "google_revocation": revocation}

    app.state.youtube_tasks = set()
