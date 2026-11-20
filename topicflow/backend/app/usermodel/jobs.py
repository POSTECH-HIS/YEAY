"""The interest-analysis job of a profile slot: explicit states, real stages, an activity heartbeat, kept on disk.

What the operator sees is derived only from what the build reports: the profiler's progress lines (stage + "i/n"
counts, never interest names), tokens arriving from the model (streamed), waiting while a conversation records, and
the outcome. There is no overall percentage: stages differ in cost by orders of magnitude, so a bar would be invented.

The job is written to `<slot>/job.json` (0600; states, counts and times only) on every state or stage change and at
most every HEARTBEAT_WRITE_S for activity, so a reloaded page, another browser or a restarted server reads the truth:
a job that was running when the server stopped is shown as `interrupted`, never as still running.
"""

import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

JOB_FILE = "job.json"
HEARTBEAT_WRITE_S = 5.0
ACTIVE = ("running", "cancelling")
# (key, label) in pipeline order; a stage the build never enters is marked "skipped" once a later one starts
STAGES = [
    ("prepare", "기록 불러오기"),
    ("candidates", "영상 기록에서 관심사 찾기"),
    ("describe", "영상 관심사 정리"),
    ("music", "음악 기록 분석"),
    ("identity", "같은 대상 합치기"),
    ("culture", "문화·장르 취향 묶기"),
    ("save", "프로필 저장"),
    # after the save the profile is already in use; the descriptions are written last (2026-11-20)
    ("explain", "관심사 설명 쓰기"),
]
LABEL = dict(STAGES)
ORDER = [k for k, _ in STAGES]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Stage(BaseModel):
    key: str
    label: str
    state: str = "pending"  # pending | active | done | skipped
    done: int | None = None  # "i of n" when the stage has countable steps (chunks, interests)
    total: int | None = None


class Job(BaseModel):
    status: str = "idle"  # idle | running | cancelling | cancelled | done | error | interrupted
    job_id: str | None = None
    slot: str | None = None
    stage: str | None = None  # label of the active stage (or of the outcome)
    progress: float = 0.0  # completed stages / all stages (kept for older clients; the UI shows the stages)
    stages: list[Stage] = Field(default_factory=list)
    waiting: str | None = None  # "live_conversation": paused between two model calls while a microphone streams
    started_at: str | None = None
    updated_at: str | None = None  # last real activity (stage change, model token, wait check)
    finished_at: str | None = None
    model_calls: int = 0  # model requests sent in this job (cached answers are not counted)
    model_tokens: int = 0  # tokens received for the request in flight
    error: str | None = None
    error_code: str | None = None


def parse_progress(message: str) -> tuple[str, int | None, int | None] | None:
    """Profiler progress line -> (stage key, done, total). Lines without a known prefix (or that carry names after
    the prefix, e.g. 'identity: checking A = B') only keep the stage; nothing after the prefix is ever stored."""
    prefix, _, rest = message.partition(":")
    words = rest.split()
    count = next((w for w in words if "/" in w and all(p.isdigit() for p in w.split("/", 1))), None)
    done, total = (int(count.split("/")[0]), int(count.split("/")[1])) if count else (None, None)
    if prefix == "youtube":
        if rest.strip().startswith("describing"):
            return "describe", done, total
        if "candidates ->" in rest:
            return "candidates", None, None
        return "candidates", done, total
    if prefix == "youtube_music":
        return "music", (done if count else None), (total if count else None)
    if prefix == "explain":
        return "explain", done, total
    if prefix in ("identity", "culture"):
        return prefix, (done if count and words[0] in ("aliases", "tagging") else None), (total if count and words[0] in ("aliases", "tagging") else None)
    return None


class JobTracker:
    """Owns one slot's job while it runs (thread-safe: the build reports from a worker thread)."""

    def __init__(self, slot: str, slot_dir: Path):
        self.slot_dir = slot_dir
        self._lock = threading.Lock()
        self._written = 0.0
        now = _now()
        self.job = Job(status="running", job_id=uuid.uuid4().hex[:12], slot=slot, started_at=now, updated_at=now,
                       stages=[Stage(key=k, label=lbl) for k, lbl in STAGES])
        self._enter("prepare")
        self._persist(force=True)

    # ---- stage bookkeeping ----

    def _enter(self, key: str, done: int | None = None, total: int | None = None) -> bool:
        """Marks `key` active (earlier active stages done, earlier untouched ones skipped). True if the stage changed."""
        idx = ORDER.index(key)
        changed = False
        for n, st in enumerate(self.job.stages):
            if n < idx and st.state in ("pending", "active"):
                st.state = "done" if st.state == "active" else "skipped"
                changed = True
        cur = self.job.stages[idx]
        if cur.state != "active":
            cur.state, changed = "active", True
        if done is not None:
            cur.done, cur.total = done, total
        self.job.stage = cur.label
        self.job.progress = round(sum(s.state in ("done", "skipped") for s in self.job.stages) / len(STAGES), 2)
        return changed

    def progress(self, message: str) -> None:
        parsed = parse_progress(message)
        if parsed is None:
            return
        with self._lock:
            if self.job.status != "running":
                return
            changed = self._enter(*parsed)
            self.job.updated_at = _now()
        self._persist(force=changed)

    def stage(self, key: str) -> None:
        with self._lock:
            self._enter(key)
            self.job.updated_at = _now()
        self._persist(force=True)

    # ---- activity ----

    def call_started(self) -> None:
        with self._lock:
            self.job.model_calls += 1
            self.job.model_tokens = 0
            self.job.waiting = None
            self.job.updated_at = _now()
        self._persist(force=True)  # calls are seconds apart; the count must survive a crash

    def tokens(self, n: int) -> None:
        with self._lock:
            self.job.model_tokens = n
            self.job.updated_at = _now()
        self._persist()

    def waiting(self, reason: str | None) -> None:
        with self._lock:
            changed = self.job.waiting != reason
            self.job.waiting = reason
            self.job.updated_at = _now()
        self._persist(force=changed)

    # ---- outcome ----

    def cancelling(self) -> None:
        with self._lock:
            if self.job.status == "running":
                self.job.status = "cancelling"
                self.job.updated_at = _now()
        self._persist(force=True)

    def finish(self, status: str, error: str | None = None, error_code: str | None = None) -> Job:
        with self._lock:
            now = _now()
            if status == "done":
                self._enter("save")
                save = ORDER.index("save")
                for n, st in enumerate(self.job.stages):
                    if n == save or st.state == "active":
                        st.state = "done"
                    elif n > save and st.state == "pending":
                        st.state = "skipped"  # nothing was left to describe
                self.job.progress = 1.0
                self.job.stage = "완료"
            else:
                for st in self.job.stages:
                    if st.state == "active":
                        st.state = "stopped"
                self.job.stage = {"cancelled": "취소됨", "error": "실패", "interrupted": "중단됨"}.get(status, status)
            self.job.status, self.job.error, self.job.error_code = status, error, error_code
            self.job.waiting, self.job.model_tokens = None, 0
            self.job.updated_at = self.job.finished_at = now
        self._persist(force=True)
        return self.job

    # ---- persistence ----

    def _persist(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._written < HEARTBEAT_WRITE_S:
            return
        self._written = now
        with self._lock:
            text = self.job.model_dump_json()
        write_job(self.slot_dir, text)


def write_job(slot_dir: Path, text: str) -> None:
    """Atomic 0600 write; never creates the slot directory (a deleted profile stays deleted)."""
    if not slot_dir.is_dir():
        return
    path = slot_dir / JOB_FILE
    tmp = path.with_suffix(".tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except FileNotFoundError:  # the slot was deleted between the check and the write
        tmp.unlink(missing_ok=True)


def read_job(slot_dir: Path) -> Job | None:
    path = slot_dir / JOB_FILE
    if not path.is_file():
        return None
    try:
        return Job.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError):
        return None


def recover_interrupted(slot_dir: Path) -> Job | None:
    """At server start: a job file that says running / cancelling belongs to a process that no longer exists."""
    job = read_job(slot_dir)
    if job is None or job.status not in ACTIVE:
        return job
    for st in job.stages:
        if st.state == "active":
            st.state = "stopped"
    last = job.updated_at or job.started_at  # the last activity the dead process recorded: when it really stopped
    job = job.model_copy(update={
        "status": "interrupted" if job.status == "running" else "cancelled", "stage": "중단됨", "waiting": None,
        "model_tokens": 0, "finished_at": last, "error_code": "interrupted",
        "error": "서버가 다시 시작되어 분석이 중단됐어요. 이미 받은 모델 답은 저장돼 있어 다시 분석하면 그 부분은 바로 지나가요."
        if job.status == "running" else None})
    write_job(slot_dir, job.model_dump_json())
    return job
