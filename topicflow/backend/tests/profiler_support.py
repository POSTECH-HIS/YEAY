"""Test helpers for the interest profiler: a synthetic Takeout watch history (same HTML structure as Google's export,
invented titles) and a deterministic fake of the local model that answers every profiler schema."""

import io
import re
import threading
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

from app.profiler.llm import LLMUnavailable
from app.profiler.schema import (
    LLMAliases, LLMCandidateList, LLMCategory, LLMCulture, LLMDescription, LLMInterest, LLMInterestList, LLMPersonKind,
    LLMSameEntity,
)

KST = ZoneInfo("Asia/Seoul")

# (channel, channel id suffix, titles on different days)
VIDEO_CHANNELS = [
    ("러닝코치", "run", ["초보 러닝 10km 훈련법", "마라톤 페이스 조절", "러닝화 고르는 법", "러닝 대회 후기"]),
    ("여행가", "trip", ["일본 오사카 여행 브이로그", "일본 도쿄 3박4일 코스", "일본 교토 여행 코스"]),
    ("마음채널", "mind", ["우울증 극복 이야기", "우울증 상담 후기", "우울증 이겨낸 하루"]),
    ("직캠채널", "cam", ["에스파 직캠 1", "에스파 직캠 2", "에스파 직캠 3"]),
]
MUSIC_ARTISTS = [("aespa", "Supernova"), ("IU", "Blueming")]


def _cell(product: str, vid: str | None, title: str, channel: str | None, channel_url: str | None, when: datetime,
          ad: bool = False) -> str:
    hour = when.hour % 12 or 12
    stamp = f"{when.year}. {when.month}. {when.day}. {'오후' if when.hour >= 12 else '오전'} {hour}:{when.minute:02d}:00 KST"
    host = "music.youtube.com" if product == "YouTube Music" else "www.youtube.com"
    video = f'<a href="https://{host}/watch?v={vid}">{title}</a>&nbsp;을(를) 시청했습니다.<br>' if vid else f"{title}<br>"
    chan = f'<a href="{channel_url}">{channel}</a><br>' if channel else ""
    caption = "<b>제품:</b><br>&emsp;YouTube<br>" + ("<b>세부정보:</b><br>&emsp;Google 광고에서<br>" if ad else "")
    return ('<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp"><div class="mdl-grid">'
            f'<div class="header-cell mdl-cell mdl-cell--12-col"><p class="mdl-typography--title">{product}<br></p></div>'
            f'<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">{video}{chan}{stamp}<br></div>'
            '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1 mdl-typography--text-right"></div>'
            f'<div class="content-cell mdl-cell mdl-cell--12-col mdl-typography--caption">{caption}</div></div></div>')


def takeout_html(extra_days: int = 0, only: set[str] | None = None, music: bool = True) -> bytes:
    """Watch history inside the default analysis period (2026-07-13..10-13), plus one ad, one entry outside the
    period and one removed video, which must all be dropped."""
    cells = []
    n = 0
    for channel, cid, titles in VIDEO_CHANNELS:
        if only is not None and channel not in only:
            continue
        url = f"https://www.youtube.com/channel/UC{cid.ljust(22, 'x')}"
        for d, title in enumerate(titles, start=1):
            n += 1
            cells.append(_cell("YouTube", f"v{n:010d}", title, channel, url, datetime(2026, 8, d + extra_days, 20, 0, tzinfo=KST)))
    for artist, track in (MUSIC_ARTISTS if music else []):
        url = f"https://www.youtube.com/channel/UC{artist.lower().ljust(22, 'm')}"
        for d in range(1, 4):
            n += 1
            cells.append(_cell("YouTube Music", f"m{n:010d}", track, f"{artist} - Topic", url, datetime(2026, 9, d, 9, 0, tzinfo=KST)))
    cells.append(_cell("YouTube", "adadadadada", "광고 영상", "광고주", "https://www.youtube.com/channel/UCad", datetime(2026, 8, 5, 10, tzinfo=KST), ad=True))
    cells.append(_cell("YouTube", "oldoldoldol", "기간 밖 영상", "옛날채널", "https://www.youtube.com/channel/UCold", datetime(2026, 1, 5, 10, tzinfo=KST)))
    cells.append(_cell("YouTube", "rmrmrmrmrmr", "https://www.youtube.com/watch?v=rmrmrmrmrmr", None, None, datetime(2026, 8, 6, 10, tzinfo=KST)))
    return ('<html><head><meta charset="utf-8"><title>시청 기록</title></head><body><div class="mdl-grid">'
            + "".join(cells) + "</div></body></html>").encode("utf-8")


def takeout_zip(html: bytes | None = None, name: str = "Takeout/YouTube 및 YouTube Music/시청 기록/시청 기록.html") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, html or takeout_html())
        zf.writestr("Takeout/YouTube 및 YouTube Music/재생목록/재생목록.csv", "not kept")
    return buf.getvalue()


# channel / artist / liked-video channel -> (interest name, fine category)
INTEREST_OF = {"러닝코치": ("러닝", "스포츠/운동"), "여행가": ("일본 여행", "여행/장소"),
               "마음채널": ("우울증 극복", "건강/웰빙"), "직캠채널": ("에스파", "음악"), "카페TV": ("홈카페", "음식/요리")}
# topic words recognised only in account-connection lines (l# / s#): the mocked Google data of test_youtube_oauth
EXPLICIT_INTEREST = {"러닝": ("러닝", "스포츠/운동"), "사진": ("사진", "예술/창작/취미")}
ALIASES = {"에스파": ["aespa"], "aespa": ["에스파"], "IU": ["아이유"]}
CULTURE = {"에스파": "K-pop", "aespa": "K-pop", "IU": "K-pop"}
_LINE = re.compile(r"^([cvals]\d+) \| ([^|]+?)(?: \| ([^|]*?))?(?: \||$)", re.M)


class FakeProfilerLLM:
    """Answers each profiler schema deterministically. Video track: one interest per known channel name found in the
    input lines (citing every line that mentions it) + one hallucinated interest citing an id that does not exist.
    Music track: one interest per artist."""

    def __init__(self, model_id: str = "fake-8b", fail: bool = False, gate: threading.Event | None = None,
                 cancel: threading.Event | None = None):
        self.model_id = model_id
        self.fail = fail
        self.gate = gate  # when set, every call waits for it (cancellation tests)
        self.cancel = cancel
        self.calls: list[str] = []
        self.prompts: list[tuple[str, str, str]] = []  # (schema, system, user) of every call

    def infer(self, system, user, schema=LLMInterestList):
        if self.gate is not None:
            self.gate.wait(5)
        if self.cancel is not None and self.cancel.is_set():
            from app.profiler.llm import Cancelled
            raise Cancelled("cancelled")
        if self.fail:
            raise LLMUnavailable("ConnectError")
        self.calls.append(schema.__name__)
        self.prompts.append((schema.__name__, system, user))
        if schema is LLMInterestList:
            if "YouTube Music" in system:
                out = [LLMInterest(name=m.group(2).strip(), category="음악", description="자주 들어요", rationale="여러 날",
                                   evidence_ids=[m.group(1)], confidence="medium")
                       for m in _LINE.finditer(user) if m.group(1).startswith("a")]
                return LLMInterestList(interests=out)
            cited: dict[str, list[str]] = {}
            for m in _LINE.finditer(user):
                text = f"{m.group(2)} {m.group(3) or ''}"
                table = {**INTEREST_OF, **(EXPLICIT_INTEREST if m.group(1)[0] in "ls" else {})}
                for key in table:
                    if key in text and m.group(1) not in cited.get(key, []):
                        cited.setdefault(key, []).append(m.group(1))
            known = {**INTEREST_OF, **EXPLICIT_INTEREST}
            out = [LLMInterest(name=known[k][0], category=known[k][1], description=f"{known[k][0]} 영상을 봐요",
                               rationale="여러 날 반복해서 봤어요", evidence_ids=ids, confidence="high")
                   for k, ids in cited.items()]
            out.append(LLMInterest(name="요트", category="스포츠/운동", description="d", rationale="r", evidence_ids=["c999"],
                                   confidence="high"))
            return LLMInterestList(interests=out)
        first = user.split("\n")[0].split(": ", 1)[-1].strip()  # '관심사: X' / '대상: X'
        if schema is LLMAliases:
            return LLMAliases(names=ALIASES.get(first, []))
        if schema is LLMSameEntity:
            same = ("에스파" in user and "aespa" in user)
            return LLMSameEntity(reason="r", verdict="같은 대상" if same else "다른 대상")
        if schema is LLMCulture:
            return LLMCulture(reason="r", culture=CULTURE.get(first, "해당 없음"))
        if schema is LLMDescription:
            return LLMDescription(description="여러 가수를 즐겨 들어요", rationale="같은 문화권 관심사가 여럿이에요")
        if schema is LLMCategory:
            return LLMCategory(reason="r", category="기타")
        if schema is LLMPersonKind:
            return LLMPersonKind(reason="r", kind="가수 또는 아이돌(그룹 멤버 포함)")
        if schema is LLMCandidateList:
            return LLMCandidateList(interests=[])
        raise AssertionError(f"unexpected schema {schema.__name__}")


def fake_engine(**fake):
    """A ProfileEngine whose builds use FakeProfilerLLM (no Ollama)."""
    from app.usermodel.service import ProfileEngine

    return ProfileEngine(base_url="http://unused", model="fake-8b", llm_factory=lambda cancel: FakeProfilerLLM(cancel=cancel, **fake))
