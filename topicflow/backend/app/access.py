"""Role-based access: what a MOBILE_PARTICIPANT (a phone that joined one session by QR code) may call.

The operator (TOPICFLOW_ACCESS_TOKEN) may call every route. A mobile principal may call only the routes below, and only
for the session it joined; everything else is 403 — including routes added later (deny by default). Responses for a
phone are always the `phone` view: a request asking for another view is refused, a request without one gets it.

Mobile may: see its session (state, event stream, its own session's history), start / pause the microphone (attach its
voice session, voice enrollment), ask "왜?" (explain focus), check voice availability, see and end its own connection.
Mobile may not: list / create / resume / end / archive / erase sessions, see other sessions, bind participants' data,
change personalization, add typed turns, trigger rounds, read YouTube evidence records or the Interest Map, profiles,
the User Model, OAuth, devices, debug data. (The voice WebSocket checks its token in voice/routes.py.)
"""

import re
from urllib.parse import parse_qsl, urlencode

from .chat.devices import MOBILE, Principal

_SID = r"(?P<sid>[A-Za-z0-9_-]{8,64})"

# (method, path pattern, needs the joined session in the path)
MOBILE_ROUTES: tuple[tuple[str, re.Pattern[str]], ...] = tuple((m, re.compile(p)) for m, p in (
    ("GET", r"/api/mobile/me"),
    ("POST", r"/api/mobile/leave"),
    ("GET", r"/api/voice/status"),
    ("GET", rf"/api/shared/{_SID}"),
    ("GET", rf"/api/shared/{_SID}/events"),
    ("GET", rf"/api/shared/{_SID}/history"),
    ("POST", rf"/api/shared/{_SID}/voice"),
    ("POST", rf"/api/shared/{_SID}/enroll"),
    ("DELETE", rf"/api/shared/{_SID}/enroll"),
    ("POST", rf"/api/shared/{_SID}/explain"),
))


def mobile_decision(p: Principal, method: str, path: str) -> str:
    """'allow' | 'forbidden' (route not for phones) | 'other_session' | 'no_session' (joined before roles: scan again)."""
    for m, pattern in MOBILE_ROUTES:
        match = pattern.fullmatch(path)
        if match is None or m != method:
            continue
        sid = match.groupdict().get("sid")
        if sid is None:
            return "allow"
        if p.session_id is None:
            return "no_session"
        return "allow" if sid == p.session_id else "other_session"
    return "forbidden"


def force_phone_view(query_string: bytes) -> bytes | None:
    """The phone always gets the phone view. None = it asked for another view (refuse)."""
    pairs = parse_qsl(query_string.decode("latin-1"), keep_blank_values=True)
    if any(k == "viewer" and v != "phone" for k, v in pairs):
        return None
    return urlencode([(k, v) for k, v in pairs if k != "viewer"] + [("viewer", "phone")]).encode("latin-1")


def is_mobile(p: Principal | None) -> bool:
    return p is not None and p.role == MOBILE
