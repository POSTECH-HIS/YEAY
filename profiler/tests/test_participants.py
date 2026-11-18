import io
import re
import json
import os
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path

import pytest

from yeay_profiler import jobs
from yeay_profiler.inference.schema import LLMInterest, LLMInterestList
from yeay_profiler.participants import Participant, UploadError, list_participants, save_upload, summarize
from yeay_profiler.worker import run

FIXTURE = Path(__file__).parent / "fixtures" / "watch_history_ko.html"
HTML = FIXTURE.read_bytes()


def make_zip(members: dict[str, bytes]) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    buf.seek(0)
    return buf


@pytest.fixture
def p(tmp_path):
    return Participant("P01", tmp_path)


def test_participant_id_rejects_paths(tmp_path):
    for bad in ["../x", "a/b", "", "이름", "x" * 33]:
        with pytest.raises(ValueError):
            Participant(bad, tmp_path)


def test_upload_zip_extracts_only_history(p):
    # macOS-made zips can store Korean names decomposed (NFD)
    name = unicodedata.normalize("NFD", "Takeout/YouTube 및 YouTube Music/시청 기록/시청 기록.html")
    save_upload(p, "takeout.zip", make_zip({name: HTML, "Takeout/YouTube 및 YouTube Music/재생목록/a.csv": b"x"}))
    assert p.raw.read_bytes() == HTML
    assert sorted(f.name for f in p.dir.iterdir()) == ["watch-history.html"]
    assert list_participants(p.root) == ["P01"]


def test_upload_html_and_english_zip(p):
    save_upload(p, "시청 기록.html", io.BytesIO(HTML))
    assert p.raw.read_bytes() == HTML
    save_upload(p, "t.ZIP", make_zip({"Takeout/YouTube and YouTube Music/history/watch-history.html": HTML}))
    assert p.raw.read_bytes() == HTML


@pytest.mark.parametrize("filename,data,msg", [
    ("t.zip", make_zip({"Takeout/other.html": b"x"}), "찾지 못했어요"),
    ("t.zip", make_zip({"a/시청 기록.html": HTML, "b/시청 기록.html": HTML}), "여러 개"),
    ("t.zip", io.BytesIO(b"not a zip"), "열 수 없어요"),
    ("t.json", io.BytesIO(b"{}"), "올려 주세요"),
])
def test_upload_errors_keep_previous_file(p, filename, data, msg):
    save_upload(p, "h.html", io.BytesIO(HTML))
    with pytest.raises(UploadError, match=msg):
        save_upload(p, filename, data)
    assert p.raw.read_bytes() == HTML  # failed upload doesn't clobber the stored history
    assert not p.raw.with_suffix(".part").exists()


def test_new_upload_invalidates_results(p):
    save_upload(p, "h.html", io.BytesIO(HTML))
    for path in (p.summary_path, p.status_path, p.interests_path, p.review_path):
        path.write_text("{}")
    save_upload(p, "h.html", io.BytesIO(HTML))
    assert not p.summary_path.exists() and not p.interests_path.exists() and not p.status_path.exists()
    assert p.review_path.exists()  # decisions are research data: never deleted implicitly


def test_summarize(p):
    save_upload(p, "h.html", io.BytesIO(HTML))
    s = summarize(p)
    assert s["parsed"] > 0 and 0 < s["kept"] < s["parsed"]  # 7/12 is outside the study period
    assert p.summary() == s
    p.raw.write_bytes(b"<html><body>nothing</body></html>")
    with pytest.raises(UploadError, match="하나도"):
        summarize(p)


# ---------- jobs ----------

def test_status_and_crash_detection(p):
    p.dir.mkdir(parents=True)
    jobs.write_status(p, state="running", pid=os.getpid(), message="youtube: part 3/12")
    assert jobs.read_status(p)["state"] == "running"
    assert jobs.running_job(p.root) == "P01"
    assert jobs.progress_fraction("youtube: describing 5/20") == 0.25
    assert jobs.progress_fraction("시작하는 중") is None

    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    jobs.write_status(p, state="running", pid=dead.pid)
    s = jobs.read_status(p)
    assert s["state"] == "failed" and "종료" in s["error"]
    assert jobs.running_job(p.root) is None


def test_one_job_at_a_time(tmp_path):
    a, b = Participant("A", tmp_path), Participant("B", tmp_path)
    a.dir.mkdir(parents=True)
    b.dir.mkdir(parents=True)
    b.raw.write_bytes(HTML)
    jobs.write_status(a, state="running", pid=os.getpid())
    with pytest.raises(RuntimeError, match="A의 분석"):
        jobs.start_job(b)


class EchoLLM:
    """Cites the first ID it sees, so the result is valid for any input."""
    model_id = "echo"

    def __init__(self, fail=False):
        self.fail = fail

    def infer(self, system, user, schema=LLMInterestList):
        if self.fail:
            raise RuntimeError("model down")
        first, label = next(m.groups() for line in user.splitlines()
                            if (m := re.match(r"([cva]\d+) \| ([^|]+?) \|", line)))
        return LLMInterestList(interests=[LLMInterest(
            name=f"{label} 테스트", category="학습/교육", description="d", rationale="r",
            evidence_ids=[first], confidence="low")])


def test_worker_run_success_and_failure(p, tmp_path):
    save_upload(p, "h.html", io.BytesIO(HTML))
    jobs.write_status(p, state="running", pid=os.getpid())
    assert run(p, llm=EchoLLM(), chunk_size=None, cache_dir=tmp_path / "cache") == 0
    s = jobs.read_status(p)
    assert s["state"] == "done" and s["model"] == "echo"
    assert json.loads(p.interests_path.read_text())[0]["name"].endswith(" 테스트")

    p.interests_path.unlink()
    assert run(p, llm=EchoLLM(fail=True), cache_dir=None) == 1
    s = jobs.read_status(p)
    assert s["state"] == "failed" and "model down" in s["error"]
    assert not p.interests_path.exists()
