"""Background analysis jobs.

Local inference takes 15-20 minutes, longer than a Streamlit script run lives
(every widget interaction or page refresh restarts it), so analysis runs in a
separate process (`python -m yeay_profiler.worker`) that reports progress to the
participant's status.json. The app only starts jobs and reads that file.

One job at a time: a local Ollama model serves one request at a time anyway,
and parallel jobs would just slow each other down.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from yeay_profiler.participants import DEFAULT_ROOT, Participant, list_participants

_PROGRESS = re.compile(r"(\d+)/(\d+)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_status(p: Participant, **fields) -> dict:
    status = {**(read_status_raw(p) or {}), **fields, "updated": _now()}
    tmp = p.status_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p.status_path)
    return status


def read_status_raw(p: Participant) -> dict | None:
    try:
        return json.loads(p.status_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # exists, owned by someone else
        return True
    # a finished child we never waited on is a zombie: kill(0) succeeds but it's done
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:  # not our child (app restarted): kill(0) succeeding means alive
        return True


def read_status(p: Participant) -> dict | None:
    """Status with crash detection: a 'running' job whose process is gone failed."""
    s = read_status_raw(p)
    if s and s.get("state") == "running" and not _alive(s.get("pid")):
        s = write_status(p, state="failed", error="분석 프로세스가 중간에 종료되었습니다. 다시 시도해 주세요.")
    return s


def progress_fraction(message: str | None) -> float | None:
    m = _PROGRESS.search(message or "")
    return int(m.group(1)) / int(m.group(2)) if m and int(m.group(2)) else None


def running_job(root: Path = DEFAULT_ROOT) -> str | None:
    for pid in list_participants(root):
        s = read_status(Participant(pid, root))
        if s and s.get("state") == "running":
            return pid
    return None


def start_job(p: Participant, provider: str | None = None) -> None:
    other = running_job(p.root)
    if other:
        raise RuntimeError(f"참여자 {other}의 분석이 진행 중이에요. 끝난 뒤에 시작해 주세요.")
    if not p.raw.exists():
        raise RuntimeError("시청 기록 파일이 없어요.")
    env = dict(os.environ)
    if provider:
        env["LLM_PROVIDER"] = provider
    log = p.log_path.open("ab")
    proc = subprocess.Popen(
        [sys.executable, "-m", "yeay_profiler.worker", "--root", str(p.root), p.pid],
        stdout=log, stderr=subprocess.STDOUT, env=env,
        start_new_session=True,  # survives the Streamlit rerun / its own process group for cancel
    )
    log.close()
    write_status(p, state="running", pid=proc.pid, started=_now(), message="시작하는 중", error=None)


def cancel_job(p: Participant) -> None:
    s = read_status_raw(p)
    if s and s.get("state") == "running" and _alive(s.get("pid")):
        try:
            os.killpg(s["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass
    write_status(p, state="cancelled")
