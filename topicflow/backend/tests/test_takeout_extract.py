"""Takeout parser tests on SYNTHETIC data shaped like Google Takeout exports (not real user data)."""

import json
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import takeout_extract as tx  # noqa: E402

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def watch(title, channel, time, url="https://www.youtube.com/watch?v=abcdefghijk", **extra):
    e = {"header": "YouTube", "title": title, "titleUrl": url, "time": time, "products": ["YouTube"]}
    if channel:
        e["subtitles"] = [{"name": channel, "url": "https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx"}]
    e.update(extra)
    return e


def search(title, query, time):
    return {
        "header": "YouTube",
        "title": title,
        "titleUrl": "https://www.youtube.com/results?search_query=" + query.replace(" ", "+"),
        "time": time,
    }


WATCH_EN = [
    watch("Watched 10K running training for beginners", "Run Coach", "2026-09-20T10:00:00.123Z"),
    watch("Watched Best trail running shoes 2026", "Gear Lab", "2026-09-18T08:30:00Z"),
    watch("Watched https://www.youtube.com/watch?v=removed0001", None, "2026-09-10T08:30:00Z"),
    watch("Watched Buy now!", "Brand", "2026-09-11T08:30:00Z", details=[{"name": "From Google Ads"}]),
    {"header": "YouTube Music", "title": "Visited YouTube Music", "titleUrl": "https://music.youtube.com/", "time": "2026-09-01T00:00:00Z"},
]
WATCH_KO = [
    watch("제주 올레길 러닝 브이로그 을(를) 시청했습니다.", "달리는 여행자", "2026-09-25T12:00:00.5+09:00"),
    watch("서울 야경 출사 가이드을(를) 시청했습니다.", "사진 채널", "2023-01-01T00:00:00Z"),  # older than 730 days
]
SEARCH_EN = [search("Searched for marathon pace chart", "marathon pace chart", "2026-09-21T09:00:00Z")]
SEARCH_KO = [search("러닝 여행 을(를) 검색했습니다.", "러닝 여행", "2026-09-26T09:00:00Z")]
SUBS_EN = "Channel Id,Channel Url,Channel Title\nUCaaaaaaaaaaaaaaaaaaaaaa,http://www.youtube.com/channel/UCaaaaaaaaaaaaaaaaaaaaaa,Run Coach\n"
SUBS_KO = "채널 ID,채널 URL,채널 제목\nUCbbbbbbbbbbbbbbbbbbbbbb,http://www.youtube.com/channel/UCbbbbbbbbbbbbbbbbbbbbbb,달리는 여행자\n"


def write_takeout(root: Path, korean=False):
    base = root / ("Takeout/YouTube 및 YouTube Music" if korean else "Takeout/YouTube and YouTube Music")
    (base / "history").mkdir(parents=True)
    (base / "subscriptions").mkdir()
    (base / "history" / "watch-history.json").write_text(json.dumps(WATCH_KO if korean else WATCH_EN, ensure_ascii=False))
    (base / "history" / "search-history.json").write_text(json.dumps(SEARCH_KO if korean else SEARCH_EN, ensure_ascii=False))
    (base / "subscriptions" / "subscriptions.csv").write_text(SUBS_KO if korean else SUBS_EN, encoding="utf-8-sig")
    return root / "Takeout"


def test_english_directory_export(tmp_path):
    result, ex = tx.build_extract([write_takeout(tmp_path)], now=NOW)
    assert result["format"] == tx.FORMAT
    assert [w["title"] for w in result["watch"]] == ["10K running training for beginners", "Best trail running shoes 2026"]
    assert result["watch"][0] == {"title": "10K running training for beginners", "channel": "Run Coach", "time": "2026-09-20T10:00:00Z"}
    assert result["searches"] == [{"query": "marathon pace chart", "time": "2026-09-21T09:00:00Z"}]
    assert result["subscriptions"] == [{"channel": "Run Coach"}]
    assert ex.skipped == {"ads": 1, "removed_or_private": 1, "other_activity": 1}


def test_korean_names_and_titles_detected_by_content(tmp_path):
    result, _ = tx.build_extract([write_takeout(tmp_path, korean=True)], now=NOW)
    assert result["watch"] == [{"title": "제주 올레길 러닝 브이로그", "channel": "달리는 여행자", "time": "2026-09-25T03:00:00Z"}]
    assert result["searches"][0]["query"] == "러닝 여행"  # taken from the URL, locale independent
    assert result["subscriptions"] == [{"channel": "달리는 여행자"}]


def test_since_days_zero_keeps_everything(tmp_path):
    result, _ = tx.build_extract([write_takeout(tmp_path, korean=True)], since_days=None, now=NOW)
    assert len(result["watch"]) == 2


def test_output_contains_no_urls_or_ids(tmp_path):
    result, _ = tx.build_extract([write_takeout(tmp_path)], now=NOW)
    dumped = json.dumps(result)
    assert "youtube.com" not in dumped and "UCaaaa" not in dumped and "abcdefghijk" not in dumped


def test_zip_input_and_dedupe(tmp_path):
    zpath = tmp_path / "takeout.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Takeout/YouTube/history/watch-history.json", json.dumps(WATCH_EN))
        z.writestr("Takeout/YouTube/history/copy.json", json.dumps(WATCH_EN))  # duplicate entries
        z.writestr("Takeout/YouTube/subscriptions/subscriptions.csv", SUBS_EN)
        z.writestr("Takeout/YouTube/channels/channel.png", b"\x89PNG")
    result, _ = tx.build_extract([zpath], now=NOW)
    assert len(result["watch"]) == 2
    assert result["subscriptions"] == [{"channel": "Run Coach"}]


def test_zip_path_traversal_entries_are_ignored(tmp_path):
    zpath = tmp_path / "evil.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("../../etc/watch-history.json", json.dumps(WATCH_EN))
        z.writestr("/abs/search.json", json.dumps(SEARCH_EN))
        z.writestr("Takeout/ok/search.json", json.dumps(SEARCH_EN))
    result, _ = tx.build_extract([zpath], now=NOW)
    assert result["watch"] == [] and len(result["searches"]) == 1
    assert not (tmp_path.parent / "etc").exists()


def test_zip_bomb_rejected(tmp_path):
    zpath = tmp_path / "bomb.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Takeout/a.json", b"[" + b" " * (20 * 1024 * 1024) + b"]")
    with pytest.raises(tx.TakeoutError, match="압축 폭탄"):
        tx.build_extract([zpath], now=NOW)


def test_oversized_entry_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(tx, "MAX_FILE_BYTES", 1000)
    zpath = tmp_path / "big.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED) as z:
        z.writestr("Takeout/a.json", json.dumps(WATCH_EN * 20))
    with pytest.raises(tx.TakeoutError, match="너무 큽니다"):
        tx.build_extract([zpath], now=NOW)


def test_html_only_export_gives_clear_error(tmp_path):
    d = tmp_path / "Takeout" / "history"
    d.mkdir(parents=True)
    (d / "watch-history.html").write_text('<a href="https://www.youtube.com/watch?v=abc">x</a>')
    with pytest.raises(tx.TakeoutError, match="HTML 형식"):
        tx.build_extract([tmp_path / "Takeout"], now=NOW)


def html_cell(body, header="YouTube", details=None):
    caption = "<b>제품:</b><br>&emsp;YouTube<br>"
    if details:
        caption += f"<b>세부정보:</b><br>&emsp;{details}<br>"
    return (
        '<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp"><div class="mdl-grid">'
        f'<div class="header-cell mdl-cell mdl-cell--12-col"><p class="mdl-typography--title">{header}<br></p></div>'
        f'<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">{body}</div>'
        '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1 mdl-typography--text-right"></div>'
        f'<div class="content-cell mdl-cell mdl-cell--12-col mdl-typography--caption">{caption}</div></div></div>'
    )


CH = '<a href="https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx">{}</a>'
HTML_KO = "<html><body>" + "".join([
    html_cell('<a href="https://www.youtube.com/watch?v=abcdefghijk">러닝 &amp; 여행</a> 을(를) 시청했습니다.<br>'
              + CH.format("달리는 여행자") + "<br>2026. 9. 25. 오후 9:05:00 KST<br>"),
    html_cell('<a href="https://music.youtube.com/watch?v=abcdefghijk">Morning Song</a> 을(를) 시청했습니다.<br>'
              + CH.format("노래채널") + "<br>2026. 9. 24. 오전 12:30:00 KST<br>", header="YouTube Music"),
    html_cell('<a href="https://www.youtube.com/watch?v=adadadadada">Buy now</a> 을(를) 시청했습니다.<br>'
              "시청한 시간: 오전 5:37<br>2026. 9. 23. 오후 2:37:59 KST<br>", details="출처: Google 광고"),
    html_cell('<a href="https://www.youtube.com/watch?v=removed0001">https://www.youtube.com/watch?v=removed0001</a>'
              " 을(를) 시청했습니다.<br>2026. 9. 22. 오후 1:00:00 KST<br>"),
    html_cell('<a href="https://www.youtube.com/results?search_query=%EB%9F%AC%EB%8B%9D+%EC%97%AC%ED%96%89">러닝 여행</a>'
              " 을(를) 검색했습니다.<br>2026. 9. 26. 오전 9:00:00 KST<br>"),
    html_cell("YouTube 홈페이지에서 본 광고<br>2026. 9. 21. 오후 2:51:29 KST<br>"),
]) + "</body></html>"
HTML_EN = html_cell(
    'Watched <a href="https://www.youtube.com/watch?v=abcdefghijk">10K training</a><br>'
    + CH.format("Run Coach") + "<br>Sep 20, 2026, 7:00:00\u202fAM PDT<br>"
)


def test_html_history_korean(tmp_path):
    d = tmp_path / "Takeout" / "YouTube 및 YouTube Music" / "시청 기록"
    d.mkdir(parents=True)
    (d / "시청 기록.html").write_text(HTML_KO, encoding="utf-8")
    result, ex = tx.build_extract([tmp_path / "Takeout"], now=NOW)
    assert result["watch"] == [
        {"title": "러닝 & 여행", "channel": "달리는 여행자", "time": "2026-09-25T12:05:00Z"},
        {"title": "Morning Song", "channel": "노래채널", "time": "2026-09-23T15:30:00Z"},  # 오전 12시 = 0시
    ]
    assert result["searches"] == [{"query": "러닝 여행", "time": "2026-09-26T00:00:00Z"}]
    assert ex.skipped == {"ads": 1, "removed_or_private": 1, "other_activity": 1}
    assert not ex.html_files


def test_html_history_english(tmp_path):
    (tmp_path / "watch-history.html").write_text(HTML_EN, encoding="utf-8")
    result, _ = tx.build_extract([tmp_path / "watch-history.html"], now=NOW)
    assert result["watch"] == [{"title": "10K training", "channel": "Run Coach", "time": "2026-09-20T14:00:00Z"}]


def test_html_unknown_date_locale_gives_clear_error(tmp_path):
    (tmp_path / "h.html").write_text(HTML_KO.replace("KST", "XYZ"), encoding="utf-8")
    with pytest.raises(tx.TakeoutError, match="HTML 형식"):
        tx.build_extract([tmp_path], now=NOW)


def test_no_youtube_data_gives_clear_error(tmp_path):
    (tmp_path / "other.json").write_text(json.dumps({"not": "takeout"}))
    with pytest.raises(tx.TakeoutError, match="찾지 못했습니다"):
        tx.build_extract([tmp_path], now=NOW)


def test_missing_path_and_unsupported_file(tmp_path):
    with pytest.raises(tx.TakeoutError, match="찾을 수 없습니다"):
        tx.build_extract([tmp_path / "nope.zip"], now=NOW)
    (tmp_path / "a.txt").write_text("hi")
    with pytest.raises(tx.TakeoutError, match="지원하지 않는"):
        tx.build_extract([tmp_path / "a.txt"], now=NOW)


def test_symlinks_are_not_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "watch.json").write_text(json.dumps(WATCH_EN))
    root = tmp_path / "Takeout"
    root.mkdir()
    (root / "search.json").write_text(json.dumps(SEARCH_EN))
    (root / "link.json").symlink_to(outside / "watch.json")
    (root / "linkdir").symlink_to(outside)
    result, _ = tx.build_extract([root], now=NOW)
    assert result["watch"] == [] and len(result["searches"]) == 1


def test_cli_writes_private_file_and_prints_no_records(tmp_path, capsys):
    out = tmp_path / "extract.json"
    assert tx.main([str(write_takeout(tmp_path)), "-o", str(out)]) == 0
    assert oct(out.stat().st_mode & 0o777) == "0o600"
    printed = capsys.readouterr().out
    assert "running" not in printed and "marathon" not in printed
    assert "시청 2" in printed
    assert tx.main([str(tmp_path / "missing")]) == 2
