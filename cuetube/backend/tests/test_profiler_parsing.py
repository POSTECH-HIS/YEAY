"""Ported from feat/interest-profiler (tests/test_parsing.py, e3bbdc2): the interest profiler engine (app/profiler)."""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.profiler.takeout import extract_video_id, parse_takeout, parse_timestamp

FIXTURE = Path(__file__).parent / "fixtures" / "profiler" / "watch_history_ko.html"
KST = ZoneInfo("Asia/Seoul")


@pytest.fixture(scope="module")
def parsed():
    events, report = parse_takeout(FIXTURE)
    return {e.video_id or f"none-{i}": e for i, e in enumerate(events)}, report


def test_report_counts(parsed):
    events, report = parsed
    assert report.total_cells == 12
    assert report.parsed == 9
    assert report.skipped == 2
    assert report.failed == 1
    assert report.counts["skipped:community_post"] == 1
    assert report.counts["skipped:shorts_tool"] == 1
    assert report.counts["failed:no_timestamp"] == 1
    assert report.counts["ad"] == 1
    assert report.counts["unavailable"] == 2
    assert report.counts["product:youtube_music"] == 1


def test_basic_korean_entry(parsed):
    e = parsed[0]["aaa111"]
    assert e.title == "파이썬 비동기 프로그래밍 입문"
    assert e.channel_name == "개발채널"
    assert e.channel_url.endswith("/channel/UCdev")
    assert e.watched_at == datetime(2026, 10, 13, 23, 59, 59, tzinfo=KST)
    assert not e.is_ad and not e.is_unavailable


def test_midnight_ojeon_12(parsed):
    assert parsed[0]["bbb222"].watched_at == datetime(2026, 7, 13, 0, 0, 0, tzinfo=KST)


def test_ad_flag(parsed):
    assert parsed[0]["ddd444"].is_ad


def test_removed_title_is_url(parsed):
    e = parsed[0]["eee555"]
    assert e.is_unavailable and e.title is None


def test_removed_without_link(parsed):
    removed = [e for e in parsed[0].values() if e.video_id is None]
    assert len(removed) == 1 and removed[0].is_unavailable


def test_music(parsed):
    assert parsed[0]["fff666"].product == "youtube_music"


def test_missing_channel(parsed):
    e = parsed[0]["ggg777"]
    assert e.channel_name is None and e.title == "No channel link"


def test_english_format_with_nnbsp(parsed):
    e = parsed[0]["hhh888"]
    assert e.title == "English entry & more"
    assert e.channel_url.endswith("/@engch")
    assert e.watched_at == datetime(2026, 10, 1, 15, 21, 5, tzinfo=KST)


@pytest.mark.parametrize("text,expected", [
    ("2026. 1. 5. 오후 12:01:00 KST", datetime(2026, 1, 5, 12, 1, tzinfo=KST)),
    ("2026. 1. 5. 오전 12:01:00 KST", datetime(2026, 1, 5, 0, 1, tzinfo=KST)),
    ("Jan 5, 2026, 12:01:00 AM KST", datetime(2026, 1, 5, 0, 1, tzinfo=KST)),
])
def test_timestamps(text, expected):
    assert parse_timestamp(text) == expected


def test_foreign_timezone_is_respected():
    ts = parse_timestamp("2026. 8. 1. 오전 9:00:00 PDT")
    assert ts.utcoffset().total_seconds() == -7 * 3600


@pytest.mark.parametrize("url,vid", [
    ("https://www.youtube.com/watch?v=abc&t=10s", "abc"),
    ("https://youtu.be/xyz", "xyz"),
    ("https://www.youtube.com/shorts/sh1", "sh1"),
    ("https://music.youtube.com/watch?v=m1", "m1"),
    ("https://www.youtube.com/channel/UC1", None),
])
def test_extract_video_id(url, vid):
    assert extract_video_id(url) == vid
