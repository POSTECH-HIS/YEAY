"""Who is calling, and phones joining a session with a QR code.

Roles (app/access.py enforces what each may do, on every API request and on the voice socket):
  operator  the MacBook dashboard: TOPICFLOW_ACCESS_TOKEN, or an operator login session (ID + password, app/login.py):
            a `devices` row with role operator and no session, valid for TOPICFLOW_LOGIN_TTL_H, ended by logging out
  mobile    a phone that joined ONE session by scanning its QR code (MOBILE_PARTICIPANT): a device token bound to
            that session, valid for MOBILE_ACCESS_TTL_S, revocable from the dashboard

Join flow: the dashboard asks for a join token for an open session -> QR code `<base>/#join=<token>` (+ a 6-digit
fallback code for typing) -> the phone posts the token once to /api/mobile/join -> a session-bound device token (kept
in the phone's browser) -> the URL no longer carries the join token.
Join tokens: 32 random bytes (secrets), single use, valid MOBILE_JOIN_TTL_S, only SHA-256 hashes stored (chat/db.py),
a new QR code for the session cancels the previous unused one, wrong attempts are rate-limited. Joining never creates
or switches a session.
"""

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from .db import SessionDB, token_hash

OPERATOR = "operator"
MOBILE = "mobile"

FAILED_LIMIT = 20  # wrong tokens/codes per window, all clients together (a few valid codes among 10^6 at a time)
FAILED_WINDOW_S = 60.0
LOGIN_FAILED_LIMIT = 10  # wrong ID/password attempts per window, all clients together
CACHE_S = 30.0  # token -> device lookups are cached briefly (every API request checks the token); revoke clears it


@dataclass(frozen=True)
class Principal:
    role: str  # operator | mobile
    device_id: str | None = None
    label: str | None = None
    session_id: str | None = None  # mobile: the one session it may use (None: joined before roles -> no access)
    expires_at: float | None = None


OPERATOR_PRINCIPAL = Principal(role=OPERATOR)


class JoinError(Exception):
    """invalid (unknown token or code) | expired | used | session_ended"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class DeviceRegistry:
    def __init__(self, db: SessionDB, join_ttl_s: float = 300, access_ttl_s: float = 12 * 3600,
                 clock: Callable[[], float] = time.time, retention_s: float = 30 * 86400):
        self.db = db
        self.retention_s = retention_s  # expired / revoked device rows and old join tokens are deleted after this
        self.join_ttl_s = join_ttl_s
        self.access_ttl_s = access_ttl_s
        self._clock = clock  # wall clock: expiries are stored in the database and survive a restart
        self._failures: list[float] = []
        self._login_failures: list[float] = []
        self._cache: dict[str, tuple[float, Principal | None]] = {}
        self._online: dict[str, int] = {}  # device id -> open event streams (presence on the dashboard)
        self.on_change: list[Callable[[str | None, str], None]] = []  # (session_id, device_id) after join/revoke/presence
        self.on_revoke: list[Callable[[str], object]] = []  # device_id -> e.g. close its voice socket

    # ---- join tokens ----

    def issue_join(self, session_id: str) -> tuple[str, str, float]:
        """A new QR join token + fallback code for this session (the previous unused ones stop working).
        Returns (token, code, expires_at epoch seconds)."""
        token = secrets.token_urlsafe(32)
        code = f"{secrets.randbelow(1_000_000):06d}"
        expires_at = self._clock() + self.join_ttl_s
        self.db.add_join_token(token, code, session_id, expires_at)
        return token, code, expires_at

    def join_allowed(self) -> bool:
        cutoff = self._clock() - FAILED_WINDOW_S
        self._failures = [t for t in self._failures if t >= cutoff]
        return len(self._failures) < FAILED_LIMIT

    def join(self, *, token: str | None = None, code: str | None = None, label: str = "휴대폰",
             session_open: Callable[[str], bool] = lambda _: True) -> tuple[Principal, str]:
        """Exchange a join token (QR) or the fallback code for a session-bound mobile device token (returned once).
        Raises JoinError. The token is used up atomically, so two phones racing for one QR code get one device."""
        row = self.db.join_token(token=token) if token else self.db.join_token(code=code) if code else None
        if row is None or row["revoked_at"] is not None:
            self._failures.append(self._clock())
            raise JoinError("invalid")
        if row["used_at"] is not None:
            self._failures.append(self._clock())
            raise JoinError("used")
        if row["expires_at"] <= self._clock():
            raise JoinError("expired")
        if not session_open(row["session_id"]):
            raise JoinError("session_ended")
        device_id = secrets.token_hex(6)
        device_token = secrets.token_urlsafe(32)
        expires_at = self._clock() + self.access_ttl_s
        label = (label or "휴대폰").strip()[:40] or "휴대폰"
        if not self.db.use_join_token(row["token_hash"], device_id, device_token, label, row["session_id"], expires_at):
            raise JoinError("used")
        self._changed(row["session_id"], device_id)
        return Principal(MOBILE, device_id, label, row["session_id"], expires_at), device_token

    # ---- operator login (ID + password; app/login.py checks the password) ----

    def login_allowed(self) -> bool:
        cutoff = self._clock() - FAILED_WINDOW_S
        self._login_failures = [t for t in self._login_failures if t >= cutoff]
        return len(self._login_failures) < LOGIN_FAILED_LIMIT

    def login_attempt(self) -> float | None:
        """Counts an attempt as failed before the (slow) password check, so parallel requests cannot all pass the
        limit; None when the limit is reached. A successful login takes its attempt back (login_succeeded)."""
        if not self.login_allowed():
            return None
        stamp = self._clock()
        self._login_failures.append(stamp)
        return stamp

    def login_succeeded(self, stamp: float) -> None:
        try:
            self._login_failures.remove(stamp)
        except ValueError:
            pass  # already outside the window

    def prune(self) -> int:
        """Delete device rows that expired or were revoked more than retention_s ago (content-free housekeeping; run at
        start and at every login)."""
        n = self.db.prune_devices(self._clock() - self.retention_s)
        if n:
            self._cache.clear()
        return n

    def operator_login(self, ttl_s: float, label: str = "관리자 로그인") -> tuple[Principal, str]:
        """A new operator session token (returned once; only its hash is stored)."""
        self.prune()
        device_id = secrets.token_hex(6)
        token = secrets.token_urlsafe(32)
        expires_at = self._clock() + ttl_s
        self.db.add_device(device_id, token, label, role=OPERATOR, session_id=None, expires_at=expires_at)
        return Principal(OPERATOR, device_id, label, None, expires_at), token

    def cancel_joins(self, session_id: str) -> None:
        self.db.revoke_join_tokens(session_id)

    # ---- checks ----

    def verify(self, token: str) -> Principal | None:
        """A device token -> its principal, or None (unknown, revoked or expired)."""
        if not token:
            return None
        now = self._clock()
        key = token_hash(token)  # the cache never holds the token itself
        hit = self._cache.get(key)
        if hit is not None and hit[0] > now:
            p = hit[1]
            return p if p is None or p.expires_at is None or p.expires_at > now else None
        row = self.db.device_by_token(token)
        p = None
        if row is not None and (row["expires_at"] is None or row["expires_at"] > now):
            p = Principal(role=row["role"] or MOBILE, device_id=row["id"], label=row["label"], session_id=row["session_id"],
                          expires_at=row["expires_at"])
            self.db.touch_device(row["id"])
        if len(self._cache) > 256:
            self._cache.clear()
        self._cache[key] = (now + CACHE_S, p)
        return p

    def still_valid(self, p: Principal) -> bool:
        """For long-lived connections (event stream): is this device still allowed (not revoked, not expired)?"""
        if p.device_id is None:  # the access token itself
            return True
        row = self.db.device(p.device_id)
        return bool(row and row["revoked_at"] is None and (row["expires_at"] is None or row["expires_at"] > self._clock()))

    # ---- listing, presence, revocation ----

    def view(self, row: dict) -> dict:
        now = self._clock()
        state = "revoked" if row["revoked_at"] else "expired" if row["expires_at"] and row["expires_at"] <= now else \
            "no_session" if row["session_id"] is None else "active"
        return {"id": row["id"], "label": row["label"], "role": row["role"], "session_id": row["session_id"],
                "created_at": row["created_at"], "last_seen": row["last_seen"], "revoked_at": row["revoked_at"],
                "expires_at": row["expires_at"], "state": state, "online": self._online.get(row["id"], 0) > 0}

    def listing(self, session_id: str | None = None) -> list[dict]:
        return [self.view(r) for r in self.db.devices(session_id) if r["role"] != OPERATOR]  # phones only

    def for_session(self, session_id: str) -> list[dict]:
        """The phones that can use this session now (dashboard: connection state)."""
        return [d for d in self.listing(session_id) if d["state"] == "active"]

    def stream_opened(self, p: Principal) -> None:
        if p.device_id:
            self._online[p.device_id] = self._online.get(p.device_id, 0) + 1
            if self._online[p.device_id] == 1:
                self._changed(p.session_id, p.device_id)

    def stream_closed(self, p: Principal) -> None:
        if p.device_id and p.device_id in self._online:
            self._online[p.device_id] -= 1
            if self._online[p.device_id] <= 0:
                del self._online[p.device_id]
                self._changed(p.session_id, p.device_id)

    def forget(self) -> None:
        """Drop cached token checks (after something revoked devices directly in the database, e.g. an erased session)."""
        self._cache.clear()

    def revoke(self, device_id: str) -> bool:
        row = self.db.device(device_id)
        ok = self.db.revoke_device(device_id)
        self._cache.clear()  # takes effect at once
        if ok:
            for fn in list(self.on_revoke):
                fn(device_id)
            self._changed(row["session_id"] if row else None, device_id)
        return ok

    def _changed(self, session_id: str | None, device_id: str) -> None:
        for fn in list(self.on_change):
            fn(session_id, device_id)
