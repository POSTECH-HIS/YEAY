"""Phone passes: the 6-digit join code lets a phone into ONE shared session as ONE participant without typing
the long TOPICFLOW_ACCESS_TOKEN.

Access to the server is already limited to SSH local port forwarding (127.0.0.1 only); the access token guards the
YouTube data, the operator screen and profile binding. A pass is the narrow alternative for a participant's phone:

* issued by `GET /api/shared/join/{code}?as=A|B` (public, failed attempts rate-limited), random 32 bytes;
* valid only for its session's phone routes (`PHONE_ROUTES`) with `viewer` equal to its own participant, plus the
  Live Voice WebSocket and `/api/voice/status`; everything else answers 403;
* memory-only and bounded (`MAX_PASSES`, oldest dropped); dead once its session is gone; never logged.
"""

import hmac
import re
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs

MAX_PASSES = 64
FAILED_JOIN_LIMIT = 20  # failed join codes per window (all clients together; 10^6 codes)
FAILED_JOIN_WINDOW_S = 60.0

JOIN_PATH = re.compile(r"^/api/shared/join/[0-9]{6}$")
_SHARED_PATH = re.compile(r"^/api/shared/([A-Za-z0-9_-]{8,64})(/events|/evidence/[a-f0-9]{10}|/voice|/enroll)?$")
# (sub-path, method) a participant's phone uses (frontend PhoneView / useSharedSession / useLiveVoice)
PHONE_ROUTES = frozenset({("", "GET"), ("/events", "GET"), ("/evidence", "GET"), ("/voice", "POST"),
                          ("/enroll", "POST"), ("/enroll", "DELETE")})
PHONE_EXTRA = frozenset({("/api/voice/status", "GET")})


@dataclass(frozen=True)
class PhonePass:
    session_id: str
    speaker: str  # "A" | "B"


def phone_allowed(p: PhonePass, method: str, path: str, query: str) -> bool:
    """Whether a phone pass may call this route: only its own session, only phone routes, only as its participant."""
    if (path, method) in PHONE_EXTRA:
        return True
    m = _SHARED_PATH.match(path)
    if m is None or m.group(1) != p.session_id:
        return False
    sub = m.group(2) or ""
    if sub.startswith("/evidence/"):
        sub = "/evidence"
    if (sub, method) not in PHONE_ROUTES:
        return False
    return parse_qs(query).get("viewer") == [p.speaker]


class PhonePasses:
    def __init__(self, alive: Callable[[str], bool], max_passes: int = MAX_PASSES,
                 clock: Callable[[], float] = time.monotonic):
        self._alive = alive  # session still exists (SessionStore.has)
        self._passes: OrderedDict[str, PhonePass] = OrderedDict()
        self._max = max_passes
        self._clock = clock
        self._failures: list[float] = []

    def __len__(self) -> int:
        return len(self._passes)

    def issue(self, session_id: str, speaker: str) -> str:
        token = secrets.token_urlsafe(32)
        self._passes[token] = PhonePass(session_id, speaker)
        while len(self._passes) > self._max:
            self._passes.popitem(last=False)
        return token

    def get(self, token: str) -> PhonePass | None:
        if not token:
            return None
        found = None
        for key, p in self._passes.items():  # constant-time compare, not a dict lookup on the secret
            if hmac.compare_digest(key.encode(), token.encode()):
                found = (key, p)
        if found is None:
            return None
        key, p = found
        if not self._alive(p.session_id):
            self._passes.pop(key, None)
            return None
        return p

    def join_allowed(self) -> bool:
        cutoff = self._clock() - FAILED_JOIN_WINDOW_S
        self._failures = [t for t in self._failures if t >= cutoff]
        return len(self._failures) < FAILED_JOIN_LIMIT

    def join_failed(self) -> None:
        self._failures.append(self._clock())
