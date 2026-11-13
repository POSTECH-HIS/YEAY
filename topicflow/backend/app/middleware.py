"""ASGI middleware for the whole API: request body size limits and the optional access token."""

import hmac

from .chat.devices import DeviceRegistry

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
    """When a token is configured, every /api route requires `Authorization: Bearer <token>`: the access token or a
    paired device's token (chat/devices.py). Public: health, the OAuth callback (protected by its single-use state)
    and pairing with a code (rate-limited)."""

    PUBLIC = frozenset({"/api/health", "/api/oauth/youtube/callback", "/api/devices/pair"})

    def __init__(self, app: ASGIApp, token: str | None, devices: DeviceRegistry | None = None):
        self.app = app
        self.token = token.encode() if token else None
        self.devices = devices

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            self.token is None
            or scope["type"] != "http"
            or scope["method"] == "OPTIONS"
            or not scope["path"].startswith("/api/")
            or scope["path"] in self.PUBLIC
        ):
            await self.app(scope, receive, send)
            return
        header = dict(scope["headers"]).get(b"authorization", b"")
        scheme, _, supplied = header.partition(b" ")
        supplied = supplied.strip()
        if scheme.lower() == b"bearer" and (hmac.compare_digest(supplied, self.token)
                                             or (self.devices is not None and self.devices.verify(supplied.decode("latin-1")))):
            await self.app(scope, receive, send)
            return
        response = JSONResponse({"detail": "unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
        await response(scope, receive, send)
