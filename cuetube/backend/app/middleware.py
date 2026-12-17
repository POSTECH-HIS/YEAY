"""ASGI middleware for the whole API: request body size limits and the optional access token."""

import hmac

from .access import force_phone_view, is_mobile, mobile_decision
from .chat.devices import OPERATOR_PRINCIPAL, DeviceRegistry

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class BodySizeLimitMiddleware:
    """Rejects request bodies larger than the limit (by header and by actual bytes read).
    `overrides` maps exact paths to a different limit (the profile upload)."""

    def __init__(self, app: ASGIApp, max_bytes: int, overrides: dict[str, int] | None = None):
        self.app = app
        self.default_max = max_bytes
        self.overrides = overrides or {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        max_bytes = self.overrides.get(scope.get("path", ""), self.default_max)
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None and (not length.isdigit() or int(length) > max_bytes):
            response = JSONResponse({"detail": "request_too_large"}, status_code=413)
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_bytes:
                    raise HTTPException(status_code=413, detail="request_too_large")
            return message

        await self.app(scope, limited_receive, send)


class AccessTokenMiddleware:
    """When a token is configured, every /api route requires `Authorization: Bearer <token>`: the access token
    (operator) or a phone's device token (mobile, bound to one session; chat/devices.py). The caller's principal is put
    in `scope["state"]["principal"]`; a mobile principal is limited to app/access.py's routes for its own session and
    always gets the phone view. An operator login session (ID + password, app/login.py) is a device token with the
operator role. Public: health, logging in (rate-limited), the OAuth callback (protected by its single-use state) and joining with
    a QR join token / code (rate-limited)."""

    PUBLIC = frozenset({"/api/health", "/api/oauth/youtube/callback", "/api/mobile/join", "/api/auth/login"})

    def __init__(self, app: ASGIApp, token: str | None, devices: DeviceRegistry | None = None):
        self.app = app
        self.token = token.encode() if token else None
        self.devices = devices

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        if self.token is None or scope["method"] == "OPTIONS" or scope["path"] in self.PUBLIC:
            # no access token configured: nobody is authenticated, so there are no roles to tell apart
            state["principal"] = OPERATOR_PRINCIPAL if self.token is None else None
            await self.app(scope, receive, send)
            return
        header = dict(scope["headers"]).get(b"authorization", b"")
        scheme, _, supplied = header.partition(b" ")
        supplied = supplied.strip()
        principal = None
        if scheme.lower() == b"bearer" and supplied:
            if hmac.compare_digest(supplied, self.token):
                principal = OPERATOR_PRINCIPAL
            elif self.devices is not None:
                principal = self.devices.verify(supplied.decode("latin-1"))
        if principal is None:
            response = JSONResponse({"detail": "unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
            await response(scope, receive, send)
            return
        if is_mobile(principal):
            decision = mobile_decision(principal, scope["method"], scope["path"])
            query = force_phone_view(scope.get("query_string", b"")) if decision == "allow" else None
            if decision != "allow" or query is None:
                detail = {"allow": "forbidden_view", "no_session": "rejoin_required", "other_session": "other_session"}.get(decision, "forbidden")
                await JSONResponse({"detail": detail}, status_code=403)(scope, receive, send)
                return
            scope = {**scope, "query_string": query}
        state["principal"] = principal
        await self.app(scope, receive, send)
