"""Paired devices: a phone is connected once with a short-lived 6-digit pairing code shown on the operator screen, and
keeps a device token from then on (stored in the browser; only its SHA-256 hash is stored in chat/db.py).

Why: typing the long TOPICFLOW_ACCESS_TOKEN on a phone is impractical, and the phone needs the session, its history,
the interest profiles (validation, YouTube connection) and the microphone — not just one session. Access is local
only (127.0.0.1 + port forwarding); a device token has the same API access as the access token and can be revoked from
the operator screen. Pairing codes: single use, valid PAIRING_TTL_S, kept in memory; wrong codes are rate-limited.
"""

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from .db import SessionDB

PAIRING_TTL_S = 600.0
FAILED_LIMIT = 20  # wrong codes per window, all clients together (10^6 codes, a few valid at a time)
FAILED_WINDOW_S = 60.0
CACHE_S = 30.0  # token -> device lookups are cached briefly (every API request checks the token)


@dataclass(frozen=True)
class Device:
    id: str
    label: str


class DeviceRegistry:
    def __init__(self, db: SessionDB, clock: Callable[[], float] = time.monotonic):
        self.db = db
        self._clock = clock
        self._codes: dict[str, float] = {}  # code -> expiry
        self._failures: list[float] = []
        self._cache: dict[str, tuple[float, Device | None]] = {}

    # ---- pairing ----

    def pairing_code(self) -> tuple[str, float]:
        now = self._clock()
        self._codes = {c: t for c, t in self._codes.items() if t > now}
        code = f"{secrets.randbelow(1_000_000):06d}"
        while code in self._codes:
            code = f"{secrets.randbelow(1_000_000):06d}"
        self._codes[code] = now + PAIRING_TTL_S
        return code, PAIRING_TTL_S

    def pair_allowed(self) -> bool:
        cutoff = self._clock() - FAILED_WINDOW_S
        self._failures = [t for t in self._failures if t >= cutoff]
        return len(self._failures) < FAILED_LIMIT

    def pair(self, code: str, label: str) -> tuple[Device, str] | None:
        """A valid unexpired code -> a new device and its token (shown once). The code is used up."""
        expiry = None
        for c in list(self._codes):
            if secrets.compare_digest(c, code):
                expiry = self._codes.pop(c)
        if expiry is None or expiry < self._clock():
            self._failures.append(self._clock())
            return None
        device = Device(id=secrets.token_hex(6), label=label or "휴대폰")
        token = secrets.token_urlsafe(32)
        self.db.add_device(device.id, token, device.label)
        return device, token

    # ---- checks ----

    def verify(self, token: str) -> Device | None:
        if not token:
            return None
        now = self._clock()
        hit = self._cache.get(token)
        if hit is not None and hit[0] > now:
            return hit[1]
        row = self.db.device_by_token(token)
        device = Device(id=row["id"], label=row["label"]) if row else None
        if device is not None:
            self.db.touch_device(device.id)
        if len(self._cache) > 256:
            self._cache.clear()
        self._cache[token] = (now + CACHE_S, device)
        return device

    def list(self) -> list[dict]:
        return self.db.devices()

    def revoke(self, device_id: str) -> bool:
        self._cache.clear()  # takes effect at once
        return self.db.revoke_device(device_id)
