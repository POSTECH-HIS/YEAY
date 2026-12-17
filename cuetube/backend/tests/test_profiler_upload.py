"""Takeout upload (app/profiler/upload.py). Cases adapted from feat/interest-profiler tests/test_participants.py; the
raw file is never kept here, so the checks are about what is read, what is dropped, and what is left on disk."""

import io
import unicodedata
import zipfile
from pathlib import Path

import pytest

from app.profiler.filtering import FilterConfig
from app.profiler.upload import UploadError, read_takeout
from tests.profiler_support import takeout_html

FIXTURE = Path(__file__).parent / "fixtures" / "profiler" / "watch_history_ko.html"


def zip_bytes(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def read(tmp_path, data: bytes, cfg: FilterConfig = FilterConfig()):
    f = tmp_path / "upload.bin"
    f.write_bytes(data)
    return read_takeout(f, tmp_path, cfg)


def test_zip_with_nfd_names_extracts_only_the_history(tmp_path):
    # macOS-made zips can store Korean names decomposed (NFD)
    name = unicodedata.normalize("NFD", "Takeout/YouTube 및 YouTube Music/시청 기록/시청 기록.html")
    r = read(tmp_path, zip_bytes({name: takeout_html(), "Takeout/YouTube 및 YouTube Music/재생목록/a.csv": b"x"}))
    assert r.summary["kept"] == 19
    assert sorted(p.name for p in tmp_path.iterdir()) == ["upload.bin"]  # extracted member already deleted


def test_html_and_english_zip(tmp_path):
    assert read(tmp_path, takeout_html()).summary["kept"] == 19
    r = read(tmp_path, zip_bytes({"Takeout/YouTube and YouTube Music/history/watch-history.html": takeout_html()}))
    assert r.summary["kept"] == 19
    r = read(tmp_path, b"\xef\xbb\xbf" + takeout_html())  # UTF-8 BOM
    assert r.summary["parsed"] == 22


@pytest.mark.parametrize("data,code", [
    (zip_bytes({"Takeout/other.html": b"x"}), "no_watch_history"),
    (zip_bytes({"a/시청 기록.html": b"<html/>", "b/시청 기록.html": b"<html/>"}), "several_histories"),
    (b"PK\x03\x04 not really a zip", "bad_zip"),
    (b'{"format": "topicflow-youtube-extract"}', "unsupported_file"),
    (b"<html><body>nothing</body></html>", "no_records"),
])
def test_upload_errors_have_codes_and_korean_messages(tmp_path, data, code):
    with pytest.raises(UploadError) as exc:
        read(tmp_path, data)
    assert exc.value.code == code and exc.value.message and "<" not in exc.value.message
    assert sorted(p.name for p in tmp_path.iterdir()) == ["upload.bin"]


def test_period_ads_and_removed_videos_are_dropped_and_raw_text_cleared(tmp_path):
    r = read(tmp_path, FIXTURE.read_bytes())
    assert r.summary["parsed"] > r.summary["kept"] > 0 and r.summary["excluded"]["out_of_range"] >= 1
    assert all(not e.raw_text and not e.is_ad and not e.is_unavailable for e in r.events)
    narrow = FilterConfig(start=FilterConfig().end, end=FilterConfig().end)
    assert read(tmp_path, FIXTURE.read_bytes(), narrow).summary["period"] == ["2026-10-13", "2026-10-13"]
