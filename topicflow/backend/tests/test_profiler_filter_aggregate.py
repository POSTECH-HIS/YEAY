"""Ported from feat/interest-profiler (tests/test_filter_aggregate.py, e3bbdc2): the interest profiler engine (app/profiler)."""
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.profiler.aggregate import aggregate_channels, aggregate_music, aggregate_videos, artist_name
from app.profiler.filtering import FilterConfig, filter_events
from app.profiler.models import WatchEvent
from app.profiler.takeout import parse_takeout

KST = ZoneInfo("Asia/Seoul")
PDT = ZoneInfo("America/Los_Angeles")


def ev(ts, vid="v1", title="t", ch="ch", product="youtube", **kw) -> WatchEvent:
    return WatchEvent(
        title=title, video_id=vid, video_url=f"https://www.youtube.com/watch?v={vid}",
        channel_name=ch, channel_url=f"https://www.youtube.com/channel/{ch}",
        watched_at=ts, product=product, **kw,
    )


# ---------- filtering ----------

def test_range_boundaries_inclusive_end_day():
    events = [
        ev(datetime(2026, 7, 12, 23, 59, 59, tzinfo=KST), "before"),
        ev(datetime(2026, 7, 13, 0, 0, 0, tzinfo=KST), "start"),
        ev(datetime(2026, 10, 13, 23, 59, 59, tzinfo=KST), "end"),
        ev(datetime(2026, 10, 14, 0, 0, 0, tzinfo=KST), "after"),
    ]
    kept, rep = filter_events(events)
    assert [e.video_id for e in kept] == ["start", "end"]
    assert rep.excluded["out_of_range"] == 2


def test_range_compares_in_study_timezone():
    # 2026-10-13 09:00 PDT == 2026-10-14 01:00 KST -> outside the KST study window
    kept, _ = filter_events([ev(datetime(2026, 10, 13, 9, 0, tzinfo=PDT))])
    assert kept == []


def test_ads_and_unavailable_excluded_music_kept():
    t = datetime(2026, 8, 1, 12, tzinfo=KST)
    events = [
        ev(t, "ad", is_ad=True),
        ev(t, "gone", title=None, is_unavailable=True),
        ev(t, "song", product="youtube_music"),
        ev(t, "vid"),
    ]
    kept, rep = filter_events(events)
    assert {e.video_id for e in kept} == {"song", "vid"}
    assert rep.excluded == {"ad": 1, "unavailable": 1}
    assert rep.kept_by_product == {"youtube_music": 1, "youtube": 1}


def test_exclusions_configurable():
    t = datetime(2026, 8, 1, 12, tzinfo=KST)
    kept, _ = filter_events([ev(t, is_ad=True)], FilterConfig(exclude_ads=False))
    assert len(kept) == 1


def test_coverage_warnings():
    _, rep = filter_events([ev(datetime(2026, 8, 1, tzinfo=KST))])
    assert len(rep.coverage_warnings) == 2  # starts after start, ends before end
    _, rep = filter_events([
        ev(datetime(2026, 7, 1, tzinfo=KST)), ev(datetime(2026, 10, 14, 5, tzinfo=KST)),
    ])
    assert rep.coverage_warnings == []


def test_filter_on_fixture_file():
    events, _ = parse_takeout(Path(__file__).parent / "fixtures" / "profiler" / "watch_history_ko.html")
    kept, rep = filter_events(events)
    # in range: aaa111, bbb222, fff666(music), ggg777, hhh888 ; excluded: ccc333 range, ddd444 ad, 2 unavailable
    assert {e.video_id for e in kept} == {"aaa111", "bbb222", "fff666", "ggg777", "hhh888"}
    assert rep.excluded == {"out_of_range": 1, "ad": 1, "unavailable": 2}


# ---------- aggregation ----------

def test_artist_name():
    assert artist_name("IU - Topic") == "IU"
    assert artist_name("HYBE LABELS") == "HYBE LABELS"
    assert artist_name(None) == "(unknown)"


def test_music_ranked_by_active_days_not_plays():
    d = lambda day, h=12: datetime(2026, 8, day, h, tzinfo=KST)
    events = (
        # Looper: 10 plays of one track, all on one day
        [ev(d(1, h % 24), "loop", "Loop Song", "Looper - Topic", "youtube_music") for h in range(10)]
        # Steady: 3 plays over 3 days, 2 tracks
        + [ev(d(1), "s1", "A", "Steady - Topic", "youtube_music"),
           ev(d(2), "s2", "B", "Steady - Topic", "youtube_music"),
           ev(d(3), "s1", "A", "Steady - Topic", "youtube_music")]
        + [ev(d(4), "yt", "video", "Steady - Topic", "youtube")]  # non-music ignored
    )
    stats = aggregate_music(events)
    assert [s.artist for s in stats] == ["Steady", "Looper"]
    steady = stats[0]
    assert (steady.plays, steady.active_days, steady.unique_tracks) == (3, 3, 2)
    assert steady.top_tracks[0] == ("A", 2)
    assert stats[1].plays == 10 and stats[1].active_days == 1


def test_active_days_use_kst_calendar():
    # 23:30 KST and 00:30 KST next day are two days; same instant pair in UTC is one day
    events = [
        ev(datetime(2026, 8, 1, 23, 30, tzinfo=KST), "a", product="youtube_music", ch="X - Topic"),
        ev(datetime(2026, 8, 2, 0, 30, tzinfo=KST), "a", product="youtube_music", ch="X - Topic"),
    ]
    assert aggregate_music(events)[0].active_days == 2


def test_video_dedup_and_channels():
    d = lambda day: datetime(2026, 8, day, 12, tzinfo=KST)
    events = [
        ev(d(1), "v1", "Video 1", "chA"), ev(d(2), "v1", "Video 1", "chA"),
        ev(d(2), "v2", "Video 2", "chA"), ev(d(3), "v3", "Video 3", "chB"),
        ev(d(3), "m", "Song", "chA", "youtube_music"),
    ]
    vids = aggregate_videos(events)
    assert [v.video_id for v in vids] == ["v1", "v2", "v3"]
    assert (vids[0].plays, vids[0].active_days) == (2, 2)
    chans = aggregate_channels(events)
    assert [(c.channel_name, c.plays, c.unique_videos, c.active_days) for c in chans] == [
        ("chA", 3, 2, 2), ("chB", 1, 1, 1)]
