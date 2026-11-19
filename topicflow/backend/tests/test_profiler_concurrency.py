"""Concurrent model calls in a profile build (pipeline.CountingLLM.map, PROFILE_LLM_CONCURRENCY): the profile is the
same as a sequential build, calls really overlap, and a stopped build writes nothing (the deletion-race guarantee)."""
import random
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.profiler.inputs import InputLimits
from app.profiler.llm import Cancelled
from app.profiler.models import WatchEvent
from app.profiler.pipeline import WriteGuard, infer_interests
from app.profiler.schema import (
    LLMAliases, LLMCandidate, LLMCandidateList, LLMCategory, LLMCulture, LLMDescription, LLMPersonKind, LLMSameEntity,
    LLMTopicSupport,
)

KST = ZoneInfo("Asia/Seoul")
TOPICS = [("러닝", "스포츠/운동"), ("캠핑", "스포츠/운동"), ("홈카페", "음식/요리"), ("일본 여행", "여행/장소"),
          ("주식 투자", "경제/재테크"), ("파이썬", "기술/IT"), ("요가", "건강/웰빙"), ("보드게임", "게임"),
          ("수채화", "예술/창작/취미"), ("베이킹", "음식/요리"), ("천문학", "과학/지식"), ("러닝화", "스포츠/운동")]
ARTISTS = ["aespa", "IU", "NewJeans", "DAY6"]


def _events() -> list[WatchEvent]:
    out = []
    for n, (topic, _) in enumerate(TOPICS):
        ch = f"{topic}채널"
        for d in range(1, 5):
            vid = f"{n:02d}v{d:02d}".ljust(11, "x")
            out.append(WatchEvent(title=f"{topic} 영상 {d}", video_id=vid, video_url=None, channel_name=ch,
                                  channel_url=f"https://www.youtube.com/channel/UC{n:02d}".ljust(46, "x"),
                                  watched_at=datetime(2026, 8, d + n, 20, tzinfo=KST), product="youtube"))
    for n, artist in enumerate(ARTISTS):
        for d in range(1, 4):
            out.append(WatchEvent(title=f"Song {n}", video_id=f"m{n:02d}{d:02d}".ljust(11, "y"), video_url=None,
                                  channel_name=f"{artist} - Topic", channel_url=f"https://www.youtube.com/channel/UCm{n:02d}".ljust(46, "y"),
                                  watched_at=datetime(2026, 9, d + n, 9, tzinfo=KST), product="youtube_music"))
    return out


class ConcurrentFake:
    """Deterministic answers (from the prompt only), random latency so calls finish out of order."""

    model_id = "fake-concurrent"

    def __init__(self, concurrency: int, seed: int = 0, gate: threading.Event | None = None,
                 cancel: threading.Event | None = None):
        self.concurrency = concurrency
        self.cancel = cancel  # like OllamaInterestLLM: a call that starts after the stop does not run
        self.rng = random.Random(seed)
        self.gate = gate
        self.lock = threading.Lock()
        self.in_flight = 0
        self.peak = 0
        self.calls = 0

    def infer(self, system, user, schema=None):
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled("cancelled")
        with self.lock:
            self.in_flight += 1
            self.peak = max(self.peak, self.in_flight)
            self.calls += 1
            delay = self.rng.uniform(0, 0.02)
        try:
            time.sleep(delay)
            if self.gate is not None:
                self.gate.wait(5)
            return self._answer(user, schema)
        finally:
            with self.lock:
                self.in_flight -= 1

    def _answer(self, user, schema):
        first = user.split("\n")[0].split(": ", 1)[-1].strip()
        if schema is LLMCandidateList:
            out = []
            for line in user.splitlines():
                if " | " not in line or line[:1] not in "cva":
                    continue
                rid, label = line.split(" | ")[:2]
                for topic, cat in TOPICS:
                    if label.startswith(topic) and not (topic == "러닝" and label.startswith("러닝화")):
                        out.append(LLMCandidate(name=topic, category=cat, evidence_ids=[rid]))
                for artist in ARTISTS:
                    if label.startswith(artist):
                        out.append(LLMCandidate(name=artist, category="음악", evidence_ids=[rid]))
            return LLMCandidateList(interests=out)
        if schema is LLMCategory:
            return LLMCategory(reason="r", category=dict(TOPICS).get(first.split(" (")[0], "기타"))
        if schema is LLMPersonKind:
            return LLMPersonKind(reason="r", kind="가수 또는 아이돌(그룹 멤버 포함)")
        if schema is LLMDescription:
            return LLMDescription(description=f"{first} 설명", rationale="여러 날 봤어요")
        if schema is LLMAliases:
            return LLMAliases(names=[])
        if schema is LLMSameEntity:
            return LLMSameEntity(reason="r", verdict="다른 대상")
        if schema is LLMCulture:
            return LLMCulture(reason="r", culture="K-pop" if first in ARTISTS else "해당 없음")
        if schema is LLMTopicSupport:
            return LLMTopicSupport(reason="r", verdict="근거 있음")
        raise AssertionError(schema)


def _build(concurrency, tmp_path, seed=0):
    llm = ConcurrentFake(concurrency, seed)
    res = infer_interests(_events(), llm, InputLimits(min_channel_days=3, min_artist_days=2), cache_dir=tmp_path,
                          chunk_size=3)
    return res, llm


def test_concurrent_build_gives_the_sequential_profile(tmp_path):
    seq, seq_llm = _build(1, tmp_path / "seq")
    assert seq_llm.peak == 1 and len(seq.interests) >= 10  # the fixture is big enough to have many chunks/clusters
    for seed in (1, 2, 3):
        par, par_llm = _build(3, tmp_path / f"par{seed}", seed)
        assert par_llm.peak > 1 and par_llm.peak <= 3  # calls did overlap, never more than configured
        assert [i.model_dump() for i in par.interests] == [i.model_dump() for i in seq.interests]
        assert par.llm_calls == seq.llm_calls == seq_llm.calls == par_llm.calls  # counters are exact under threads
        assert par.calls_by_schema == seq.calls_by_schema and par.dropped_interests == seq.dropped_interests
    # the cache written by a concurrent build serves a sequential rebuild completely
    again, again_llm = _build(1, tmp_path / "par1")
    assert again_llm.calls == 0 and [i.model_dump() for i in again.interests] == [i.model_dump() for i in seq.interests]


def test_stopping_a_concurrent_build_writes_nothing_afterwards(tmp_path):
    """Several calls in flight when the profile is deleted: none of their answers reaches the cache (WriteGuard)."""
    gate = threading.Event()
    guard = WriteGuard()
    llm = ConcurrentFake(3, gate=gate, cancel=guard.cancel)  # the service gives the client the guard's cancel event
    cache = tmp_path / "cache"
    cache.mkdir()
    errors = []

    def run():
        try:
            infer_interests(_events(), llm, InputLimits(min_channel_days=3, min_artist_days=2), cache_dir=cache,
                            chunk_size=3, guard=guard)
        except Cancelled as exc:
            errors.append(exc)

    t = threading.Thread(target=run)
    t.start()
    for _ in range(200):
        if llm.in_flight == 3:
            break
        time.sleep(0.01)
    assert llm.in_flight == 3  # three calls are past their cancel check
    guard.stop()
    before = sorted(p.name for p in cache.iterdir())
    gate.set()  # the in-flight calls now return
    t.join(10)
    assert not t.is_alive() and errors
    assert sorted(p.name for p in cache.iterdir()) == before == []
    assert llm.calls == 3  # queued calls were not started after the stop


@pytest.mark.parametrize("value,expected", [("", 1), ("2", 2), ("9", 4), ("0", 1)])
def test_concurrency_setting_is_clamped(monkeypatch, value, expected):
    from app.config import Settings
    monkeypatch.setenv("PROFILE_LLM_CONCURRENCY", value) if value else monkeypatch.delenv("PROFILE_LLM_CONCURRENCY", raising=False)
    assert Settings.from_env().profile_llm_concurrency == expected
