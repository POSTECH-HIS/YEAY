"""Google OAuth 2.0 (Authorization Code + PKCE) for reading a person's own YouTube data (youtube.readonly).

* The client JSON (downloaded from Google Cloud, "installed"/Desktop or "web" type) is read on the server only; the
  client secret and every token stay in this process and in the profile slot's token file (mode 0600). Nothing here is
  ever logged or returned to the browser except the authorization URL and non-secret status.
* One token per profile slot (= one person). State values are random, single-use, bound to the slot and expire after
  10 minutes; PKCE (S256) protects the code exchange.
* Refresh: the access token is refreshed with the refresh token when it expires. Google keeps refresh tokens of apps
  in "Testing" publishing status for 7 days only; after that the person must connect again.
* Disconnect deletes the token file and revokes the grant at Google; the result of each is reported separately
  (`revoke` returns Google's outcome: a deleted local token never claims a revoked grant). Data already collected
  stays (it becomes CACHED).
"""

import base64
import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx

SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
STATE_TTL_S = 600
MAX_PENDING = 20
TOKEN_FILE = "youtube_oauth.json"


class OAuthError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ClientConfig:
    client_id: str
    client_secret: str
    client_type: str  # installed | web
    project_id: str | None
    registered_redirects: tuple[str, ...]

    @classmethod
    def load(cls, path: Path) -> "ClientConfig":
        data = json.loads(path.read_text(encoding="utf-8"))
        kind = "installed" if "installed" in data else "web" if "web" in data else None
        if kind is None:
            raise OAuthError("invalid_client_file")
        c = data[kind]
        if not c.get("client_id") or not c.get("client_secret"):
            raise OAuthError("invalid_client_file")
        return cls(c["client_id"], c["client_secret"], kind, c.get("project_id"), tuple(c.get("redirect_uris") or ()))

    def redirect_allowed(self, redirect_uri: str) -> bool:
        """Desktop ("installed") clients accept any loopback redirect; web clients only the registered ones."""
        if self.client_type == "installed":
            return redirect_uri.startswith(("http://localhost", "http://127.0.0.1"))
        return redirect_uri in self.registered_redirects


@dataclass
class Pending:
    slot: str
    verifier: str
    created: float
    return_to: str


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TokenStore:
    """Per-slot token file (0600). Holds secrets: never returned by the API, never logged."""

    def __init__(self, slot_dir: Path):
        self.path = slot_dir / TOKEN_FILE

    def load(self) -> dict | None:
        if not self.path.is_file():
            return None
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError:
            return None

    def save(self, token: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(token, f)
        os.replace(tmp, self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


class OAuthService:
    def __init__(self, client: ClientConfig | None, redirect_uri: str, transport: httpx.AsyncBaseTransport | None = None,
                 clock=time.monotonic):
        self.client = client
        self.redirect_uri = redirect_uri
        self._pending: dict[str, Pending] = {}
        self._transport = transport
        self._clock = clock

    @property
    def configured(self) -> bool:
        return self.client is not None

    def http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=20, transport=self._transport)

    # ---- authorization ----

    def start(self, slot: str, return_to: str) -> str:
        if self.client is None:
            raise OAuthError("oauth_not_configured")
        if not self.client.redirect_allowed(self.redirect_uri):
            raise OAuthError("redirect_uri_not_allowed")
        self._purge()
        if len(self._pending) >= MAX_PENDING:
            raise OAuthError("too_many_pending")
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        self._pending[state] = Pending(slot, verifier, self._clock(), return_to)
        return AUTH_URL + "?" + urlencode({
            "client_id": self.client.client_id, "redirect_uri": self.redirect_uri, "response_type": "code", "scope": SCOPE,
            "access_type": "offline", "prompt": "consent select_account",  # no include_granted_scopes: only this scope
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        })

    def take_state(self, state: str) -> Pending:
        self._purge()
        pending = self._pending.pop(state, None)
        if pending is None:
            raise OAuthError("invalid_state")
        return pending

    def _purge(self) -> None:
        cutoff = self._clock() - STATE_TTL_S
        for k in [k for k, p in self._pending.items() if p.created < cutoff]:
            del self._pending[k]

    async def exchange(self, code: str, pending: Pending) -> dict:
        assert self.client is not None
        async with self.http() as http:
            r = await http.post(TOKEN_URL, data={
                "code": code, "client_id": self.client.client_id, "client_secret": self.client.client_secret,
                "redirect_uri": self.redirect_uri, "grant_type": "authorization_code", "code_verifier": pending.verifier,
            })
        if r.status_code != 200:
            raise OAuthError("token_exchange_failed")
        return self._token(r.json())

    def _token(self, body: dict, previous: dict | None = None) -> dict:
        scopes = set((body.get("scope") or "").split())
        if SCOPE not in scopes:
            raise OAuthError("scope_not_granted")  # the person unticked the YouTube permission on the consent screen
        return {
            "access_token": body["access_token"],
            "refresh_token": body.get("refresh_token") or (previous or {}).get("refresh_token"),
            "expires_at": time.time() + int(body.get("expires_in", 3600)) - 60,
            "scope": " ".join(sorted(scopes)),
            "connected_at": (previous or {}).get("connected_at") or _now().isoformat(),
        }

    async def access_token(self, store: TokenStore) -> str:
        """A valid access token for the slot, refreshed when needed."""
        token = store.load()
        if token is None:
            raise OAuthError("not_connected")
        if token.get("expires_at", 0) > time.time():
            return token["access_token"]
        if not token.get("refresh_token") or self.client is None:
            raise OAuthError("reconnect_required")
        async with self.http() as http:
            r = await http.post(TOKEN_URL, data={
                "client_id": self.client.client_id, "client_secret": self.client.client_secret,
                "refresh_token": token["refresh_token"], "grant_type": "refresh_token",
            })
        if r.status_code != 200:
            # invalid_grant: revoked, or the 7-day limit of apps in Testing status
            raise OAuthError("reconnect_required")
        new = {**token, **self._token(r.json(), token)}
        store.save(new)
        return new["access_token"]

    async def revoke(self, store: TokenStore) -> str:
        """Deletes the local token, then revokes the grant at Google. The two are separate results: the local token
        is always gone afterwards, but only Google's answer says whether the grant is gone too.

        Returns "none" (no token was stored), "revoked" (Google answered 200), "already_invalid" (400: the token was
        already revoked or expired, so no grant remains for it) or "failed" (network error / other answer: the grant
        may still exist; the person can remove it under the Google account's third-party access)."""
        token = store.load()
        store.delete()
        if not token:
            return "none"
        try:
            async with self.http() as http:
                r = await http.post(REVOKE_URL, data={"token": token.get("refresh_token") or token.get("access_token")})
        except httpx.HTTPError:
            return "failed"
        if r.status_code == 200:
            return "revoked"
        if r.status_code == 400:
            return "already_invalid"
        return "failed"


def public_status(store: TokenStore) -> dict:
    """Non-secret connection status."""
    token = store.load()
    if not token:
        return {"connected": False}
    return {"connected": True, "connected_at": token.get("connected_at"), "scope": token.get("scope"),
            "channel_title": token.get("channel_title"), "channel_id": token.get("channel_id"),
            "last_sync": token.get("last_sync"), "refreshable": bool(token.get("refresh_token"))}
