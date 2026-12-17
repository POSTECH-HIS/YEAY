"""Operator login with an ID and password (instead of typing CUETUBE_ACCESS_TOKEN into the browser).

The server keeps one operator account: CUETUBE_LOGIN_USERNAME + CUETUBE_LOGIN_PASSWORD_HASH (never the password
itself). A successful login gets an operator session token (chat/devices.py: a `devices` row with role operator, only a
SHA-256 hash stored, expires after CUETUBE_LOGIN_TTL_H hours, revoked by logging out). CUETUBE_ACCESS_TOKEN stays
the switch that turns authentication on and still works for scripts.

Hash format: scrypt$<n>$<r>$<p>$<salt b64>$<hash b64> (stdlib hashlib.scrypt, no extra dependency).

Set the account (prompts; the password is never echoed or printed):
    .venv/bin/python -m app.login            # writes both keys into backend/.env
"""

import base64
import getpass
import hashlib
import hmac
import secrets
import sys
from pathlib import Path

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
MIN_PASSWORD_CHARS = 10


def hash_password(password: str, *, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${n}${r}${p}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected)


class OperatorLogin:
    """Checks the one configured operator account. Always runs scrypt, so an unknown ID takes as long as a wrong
    password."""

    _DUMMY = hash_password(secrets.token_urlsafe(16))

    def __init__(self, username: str | None, password_hash: str | None):
        self.username = username or None
        self.password_hash = password_hash or None

    @property
    def enabled(self) -> bool:
        return bool(self.username and self.password_hash)

    def check(self, username: str, password: str) -> bool:
        if not self.enabled:
            return False
        ok_password = verify_password(password, self.password_hash or self._DUMMY)
        ok_user = hmac.compare_digest(username.strip().encode(), (self.username or "").encode())
        return ok_user and ok_password


def _set_env_keys(path: Path, values: dict[str, str]) -> None:
    """Sets KEY=value lines (CUETUBE_ names); a line with the name of before the rename (TOPICFLOW_) is rewritten under
    the new name, so the file never holds two values for one key."""
    from .config import LEGACY_ENV_PREFIX

    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    done = set()
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key.startswith(LEGACY_ENV_PREFIX):
            key = "CUETUBE_" + key[len(LEGACY_ENV_PREFIX):]
        if key in values and not line.lstrip().startswith("#") and key not in done:
            lines[i] = f"{key}={values[key]}"
            done.add(key)
        elif key in values and key in done and not line.lstrip().startswith("#"):
            lines[i] = None  # a second line for the same key (old and new name): dropped
    lines = [x for x in lines if x is not None] + [f"{k}={v}" for k, v in values.items() if k not in done]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)


def main() -> int:
    from .config import ENV_FILE

    username = input("관리자 아이디: ").strip()
    if not username or any(c.isspace() for c in username):
        print("아이디는 공백 없이 입력하세요.", file=sys.stderr)
        return 1
    password = getpass.getpass(f"비밀번호 ({MIN_PASSWORD_CHARS}자 이상): ")
    if len(password) < MIN_PASSWORD_CHARS:
        print(f"비밀번호는 {MIN_PASSWORD_CHARS}자 이상이어야 해요.", file=sys.stderr)
        return 1
    if getpass.getpass("비밀번호 확인: ") != password:
        print("두 비밀번호가 달라요.", file=sys.stderr)
        return 1
    _set_env_keys(ENV_FILE, {"CUETUBE_LOGIN_USERNAME": username,
                             "CUETUBE_LOGIN_PASSWORD_HASH": hash_password(password)})
    print(f"저장했어요: {ENV_FILE.name} (CUETUBE_LOGIN_USERNAME, CUETUBE_LOGIN_PASSWORD_HASH). 서버를 재시작하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
