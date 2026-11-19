"""Ported from feat/interest-profiler (tests/test_inference.py, e3bbdc2): the interest profiler engine (app/profiler)."""
from datetime import datetime
from zoneinfo import ZoneInfo

from app.profiler.aggregate import aggregate_channels, aggregate_music, aggregate_videos
from app.profiler.inputs import InputLimits, build_music_input, build_video_input
from app.profiler.pipeline import infer_interests
from app.profiler.schema import (
    LLMAliases, LLMCandidate, LLMCandidateList, LLMCategory, LLMCulture, LLMDescription, LLMPersonKind, LLMInterest, LLMInterestList,
    LLMTopicSupport,
)
from app.profiler.models import WatchEvent

KST = ZoneInfo("Asia/Seoul")


def ev(day, vid, title, ch, product="youtube"):
    return WatchEvent(
        title=title, video_id=vid, video_url=f"https://www.youtube.com/watch?v={vid}",
        channel_name=ch, channel_url=f"https://www.youtube.com/channel/{ch}",
        watched_at=datetime(2026, 8, day, 12, tzinfo=KST), product=product,
    )


EVENTS = (
    # cooking channel on 4 days -> channel item
    [ev(d, f"cook{d}", f"요리 {d}", "CookCh") for d in (1, 2, 3, 4)]
    # one-off videos -> extra video items
    + [ev(5, "g1", "게임 공략", "GameCh"), ev(6, "t1", "여행 브이로그", "TravelCh")]
    # music: artist on 3 days
    + [ev(d, "s1", "Song", "Artist - Topic", "youtube_music") for d in (1, 2, 3)]
)


class FakeLLM:
    model_id = "fake"

    def __init__(self, video_out, music_out):
        self.outs = {"video": video_out, "music": music_out}
        self.calls = []
        self.topic_verdict = "근거 부족"

    def infer(self, system, user, schema=None):
        if schema is LLMCulture:
            self.calls.append("culture")
            return LLMCulture(reason="r", culture="해당 없음")
        if schema is LLMAliases:
            self.calls.append("aliases")
            return LLMAliases(names=[])
        if schema is LLMTopicSupport:
            self.calls.append("topic")
            return LLMTopicSupport(reason="r", verdict=self.topic_verdict)
        kind = "music" if "YouTube Music" in system else "video"
        self.calls.append(kind)
        return self.outs[kind]


def li(name, ids, category="음식/요리"):
    return LLMInterest(name=name, category=category, description="d", rationale="r",
                       evidence_ids=ids, confidence="high")


def test_inputs_assign_ids_and_lookup():
    limits = InputLimits(min_channel_days=3)
    vin = build_video_input(aggregate_channels(EVENTS), aggregate_videos(EVENTS), limits)
    assert vin.lookup["c1"].label == "CookCh" and vin.lookup["c1"].active_days == 4
    assert {vin.lookup["v1"].label, vin.lookup["v2"].label} == {"게임 공략", "여행 브이로그"}
    assert "c1 | CookCh | 4일" in vin.text
    # privacy: no URLs or timestamps in the prompt text
    assert "http" not in vin.text and "2026" not in vin.text
    min_ = build_music_input(aggregate_music(EVENTS))
    assert min_.lookup["a1"].label == "Artist"


def test_fingerprint_stable():
    a = build_music_input(aggregate_music(EVENTS))
    b = build_music_input(aggregate_music(EVENTS))
    assert a.fingerprint == b.fingerprint


def test_pipeline_resolves_evidence_and_drops_hallucinated(tmp_path):
    llm = FakeLLM(
        LLMInterestList(interests=[
            li("CookCh 홈쿠킹", ["c1", "c1", "v999"]),   # dup + one fake ID
            li("유령 관심사", ["v999"]),                  # only fake IDs -> dropped
            li("CookCh 홈쿠킹", ["c1"]),                  # duplicate name -> dropped
            li("주말 브런치", ["c1"]),                    # no evidence mentions it -> dropped
        ]),
        LLMInterestList(interests=[li("Artist", ["a1"], category="기타")]),
    )
    res = infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path)
    names = [i.name for i in res.interests]
    assert names == ["CookCh 홈쿠킹", "Artist"]
    cook = res.interests[0]
    assert [e.ref_id for e in cook.evidence] == ["c1"]
    assert cook.dropped_evidence_ids == ["v999"]
    assert cook.support_days == 4 and cook.source == "youtube"
    assert (cook.category, cook.sub_category) == ("Lifestyle", "음식/요리")
    music = res.interests[1]  # named after its artist -> an artist interest, whatever the LLM said
    assert (music.category, music.sub_category, music.source) == ("Entertainment & Media", "음악", "youtube_music")
    # only media interests get a culture call; aliases are asked only when media interests come from both tracks
    # (app change 2026-11-18: here the only media interest is the music one)
    # '주말 브런치' (a topic, 음식/요리) fails the lexical gate -> one topic-support question (app change 2026-11-18)
    assert llm.calls == ["video", "topic", "music", "culture"]
    assert res.topic_checks == {False: 1}
    assert res.dropped_interests == ["유령 관심사", "CookCh 홈쿠킹", "주말 브런치"]


def test_cache_prevents_second_call(tmp_path):
    out = LLMInterestList(interests=[li("홈쿠킹", ["c1"])])
    llm = FakeLLM(out, LLMInterestList(interests=[]))
    infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path)
    assert llm.calls == ["video", "topic", "music"]  # '홈쿠킹' is not in the titles ('요리 1'): asked, not silently dropped
    res = infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path)
    assert llm.calls == ["video", "topic", "music"]  # no new calls
    assert res.from_cache == {"youtube": True, "youtube_music": True}


def test_music_can_be_excluded(tmp_path):
    llm = FakeLLM(LLMInterestList(interests=[]), None)
    infer_interests(EVENTS, llm, cache_dir=tmp_path, include_music=False)
    assert llm.calls == ["video"]


# ---------- local Ollama client (httpx; the hosted providers of the original were removed) ----------
import json as _json

import httpx
import pytest

from app.profiler.llm import Cancelled, InferenceError, LLMUnavailable, OllamaInterestLLM


def _ollama(content, prompt_eval_count=100, done_reason="stop", status=200):
    calls = []

    def handler(request):
        calls.append(_json.loads(request.content))
        if status != 200:
            return httpx.Response(status, json={"error": "x"})
        return httpx.Response(200, json={"message": {"role": "assistant", "content": content},
                                         "prompt_eval_count": prompt_eval_count, "eval_count": 10,
                                         "done_reason": done_reason})
    return httpx.MockTransport(handler), calls


def test_ollama_parses_and_sets_context():
    out = LLMInterestList(interests=[li("홈쿠킹", ["c1"])])
    tr, calls = _ollama(out.model_dump_json())
    llm = OllamaInterestLLM("http://ollama", model="q", transport=tr)
    assert llm.infer("s", "u") == out
    assert calls[0]["options"]["num_ctx"] == 12288 and calls[0]["options"]["num_predict"] == 6144
    assert calls[0]["think"] is False and calls[0]["stream"] is True and calls[0]["options"]["temperature"] == 0
    cand = LLMCandidateList(interests=[LLMCandidate(name="x", category="게임", evidence_ids=["c1"])])
    tr, calls = _ollama(cand.model_dump_json())
    assert OllamaInterestLLM("http://ollama", model="q", transport=tr).infer("s", "u", schema=LLMCandidateList) == cand
    assert calls[0]["options"]["num_ctx"] == 8192 and "confidence" not in str(calls[0]["format"])
    fmt = calls[0]["format"]  # candidate call
    assert fmt["properties"]["interests"]["maxItems"] == 10
    assert fmt["$defs"]["LLMCandidate"]["properties"]["evidence_ids"]["maxItems"] == 6


def test_ollama_detects_truncation_bad_json_and_outage():
    tr, _ = _ollama("{}", prompt_eval_count=9000)
    with pytest.raises(InferenceError, match="too long"):
        OllamaInterestLLM("http://o", model="q", transport=tr).infer("s", "u")
    tr, _ = _ollama("{}", done_reason="length")
    with pytest.raises(InferenceError, match="cap"):
        OllamaInterestLLM("http://o", model="q", transport=tr).infer("s", "u")
    tr, _ = _ollama("not json")
    with pytest.raises(InferenceError, match="invalid JSON") as exc:
        OllamaInterestLLM("http://o", model="q", transport=tr).infer("s", "u")
    assert "not json" not in str(exc.value)  # model output (derived from titles) never goes into errors / logs
    tr, _ = _ollama("{}", status=500)
    with pytest.raises(LLMUnavailable):
        OllamaInterestLLM("http://o", model="q", transport=tr).infer("s", "u")


def test_ollama_cancel_stops_before_the_next_call():
    import threading

    tr, calls = _ollama("{}")
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        OllamaInterestLLM("http://o", model="q", transport=tr, cancel=cancel).infer("s", "u")
    assert calls == []

    cancel.clear()

    def cancel_during_call(request):  # the slot is deleted while the model is answering
        cancel.set()
        return httpx.Response(200, json={"message": {"content": "{}"}, "prompt_eval_count": 1})
    with pytest.raises(Cancelled):
        OllamaInterestLLM("http://o", model="q", transport=httpx.MockTransport(cancel_during_call), cancel=cancel).infer("s", "u")


def test_ollama_streams_reports_activity_and_retries_short_answers_once():
    import threading

    from app.profiler.schema import LLMDescription

    good = LLMDescription(description="d", rationale="r").model_dump_json()
    lines = [{"message": {"content": good[:5]}}, {"message": {"content": good[5:]}},
             {"done": True, "done_reason": "stop", "prompt_eval_count": 10, "eval_count": 2}]
    tr = httpx.MockTransport(lambda r: httpx.Response(200, text="\n".join(_json.dumps(x) for x in lines)))
    seen = []
    out = OllamaInterestLLM("http://o", model="q", transport=tr, activity=seen.append).infer("s", "u", schema=LLMDescription)
    assert out.description == "d" and seen == [1, 2]  # one heartbeat per streamed piece, never the content

    bodies = []

    def flaky(request):  # first answer is broken, the retry (other sampling) is fine
        bodies.append(_json.loads(request.content))
        content = "{broken" if len(bodies) == 1 else good
        return httpx.Response(200, json={"message": {"content": content}, "prompt_eval_count": 1, "done_reason": "stop"})
    llm = OllamaInterestLLM("http://o", model="q", transport=httpx.MockTransport(flaky))
    assert llm.infer("s", "u", schema=LLMDescription).description == "d"
    assert len(bodies) == 2 and bodies[1]["options"]["temperature"] > 0 and llm.retries["InvalidOutput"] == 1
    bodies.clear()  # a whole-track list is not retried here: the pipeline splits it instead
    with pytest.raises(InferenceError):
        OllamaInterestLLM("http://o", model="q", transport=httpx.MockTransport(flaky)).infer("s", "u")
    assert len(bodies) == 1

    cancel = threading.Event()

    def stream_then_cancel(request):  # cancelled while tokens arrive: the stream is dropped, nothing returned
        def gen():
            yield b'{"message": {"content": "{"}}\n'
            cancel.set()
            yield b'{"message": {"content": "x"}}\n'
        return httpx.Response(200, content=gen())
    with pytest.raises(Cancelled):
        OllamaInterestLLM("http://o", model="q", transport=httpx.MockTransport(stream_then_cancel), cancel=cancel).infer("s", "u")


def test_chunks_keep_ids_headers_and_lookup():
    limits = InputLimits(min_channel_days=3)
    vin = build_video_input(aggregate_channels(EVENTS), aggregate_videos(EVENTS), limits)
    parts = vin.chunks(2)  # c1, v1 | v2
    assert [sorted(p.lookup) for p in parts] == [["c1", "v1"], ["v2"]]
    assert "반복 시청 채널" in parts[0].text and "기타 시청 영상" in parts[0].text
    assert "반복 시청 채널" not in parts[1].text and "v2 |" in parts[1].text
    assert vin.chunks(None) == [vin] and vin.chunks(99) == [vin]


class ScriptedLLM:
    """Answers per-chunk calls by echoing the IDs it saw; records merge input."""
    model_id = "scripted"

    def __init__(self):
        self.calls = []

    def infer(self, system, user, schema=LLMInterestList):
        self.calls.append((system, user, schema))
        if schema is LLMDescription:
            return LLMDescription(description="desc", rationale="because " + user.splitlines()[0])
        if schema is LLMCategory:  # overrides the candidate step's guess
            if "여행" in user:
                return LLMCategory(reason="r", category="여행/장소")
            return LLMCategory(reason="r", category="인물/크리에이터")  # person catch-all...
        if schema is LLMCulture:
            return LLMCulture(reason="r", culture="K-pop")
        if schema is LLMAliases:
            return LLMAliases(names=[])
        if schema is LLMPersonKind:  # ...refined by a second narrow question
            return LLMPersonKind(reason="r", kind="가수 또는 아이돌(그룹 멤버 포함)")
        ids = [tok.split(" |")[0] for tok in user.splitlines() if tok[:1] in "cva" and " | " in tok]
        assert schema is LLMCandidateList
        names = {"c1": "CookCh 요리", "v2": "TravelCh 여행"}
        return LLMCandidateList(interests=[LLMCandidate(name=names[ids[0]], category="음식/요리",
                                                        evidence_ids=ids + ["zz9"])])  # same guess for both


def test_chunked_pipeline_consolidates_in_code(tmp_path, monkeypatch):
    from app.profiler import consolidate as cons
    monkeypatch.setattr(cons, "MIN_SUPPORT", 1)  # fixture's travel item is a one-off view (tested in test_consolidate)
    llm = ScriptedLLM()
    res = infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path,
                          include_music=False, chunk_size=2)
    # chunks [c1, v1] -> "CookCh 요리", [v2] -> "TravelCh 여행"; merge is code, then categorize + describe per interest
    assert [c[2] for c in llm.calls] == [LLMCandidateList, LLMCandidateList,
                                         LLMCategory, LLMPersonKind, LLMPersonKind,  # person -> kind asked twice
                                         LLMDescription,
                                         LLMCategory, LLMDescription,
                                         # no LLMAliases: one track only (app change 2026-11-18)
                                         LLMCulture]  # only the media interest (음악) gets a culture tag
    assert [i.name for i in res.interests] == ["CookCh 요리", "TravelCh 여행"]  # ranked by support days
    cook = res.interests[0]
    assert [e.ref_id for e in cook.evidence] == ["c1"]  # zz9 (unknown) and v1 (unrelated game video) dropped
    assert "관심사: CookCh 요리 (음악)" in llm.calls[5][1] and "CookCh" in llm.calls[5][1]
    assert [i.sub_category for i in res.interests] == ["음악", "여행/장소"]
    assert [i.category for i in res.interests] == ["Entertainment & Media", "Lifestyle"]
    assert res.interests[0].culture == "K-pop"  # one K-pop item: no roll-up (needs 2)
    assert "(여행/장소)" in llm.calls[7][1]  # describe sees the corrected category
    # "desc" says nothing beyond the name: assess.py replaces it with an evidence summary (app change 2026-11-18)
    assert cook.description.startswith("채널 기록 1개") and "description_echo" in cook.quality["flags"]
    assert res.llm_calls == 9 and res.calls_by_schema["LLMAliases"] == 0
    res2 = infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path,
                           include_music=False, chunk_size=2)
    assert res2.llm_calls == 0 and res2.from_cache["youtube"] is True


def test_cache_invalidated_by_prompt_change(tmp_path, monkeypatch):
    from app.profiler import prompts
    out = LLMInterestList(interests=[li("홈쿠킹", ["c1"])])
    llm = FakeLLM(out, LLMInterestList(interests=[]))
    infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path, include_music=False)
    monkeypatch.setattr(prompts, "VIDEO_SYSTEM", prompts.VIDEO_SYSTEM + "\n추가 규칙")
    infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path, include_music=False)
    # the video prompt changed -> asked again; the topic-support question is unchanged -> served from the cache
    assert llm.calls == ["video", "topic", "video"]


def test_chunk_too_long_is_halved(tmp_path, monkeypatch):
    from app.profiler import consolidate as cons
    from app.profiler.llm import PromptTooLong
    monkeypatch.setattr(cons, "MIN_SUPPORT", 1)
    llm = ScriptedLLM()
    real = llm.infer

    def infer(system, user, schema=None):
        n_items = sum(1 for line in user.splitlines() if line[:1] in "cva" and " | " in line)
        if schema is LLMCandidateList and n_items > 1:
            raise PromptTooLong("prompt too long")
        if schema is LLMCandidateList and "\nv1 |" in "\n" + user:  # the video-only half: nothing found
            return LLMCandidateList(interests=[])
        return real(system, user, schema)

    monkeypatch.setattr(llm, "infer", infer)
    res = infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path,
                          include_music=False, chunk_size=2)
    assert {i.name for i in res.interests} == {"CookCh 요리", "TravelCh 여행"}  # same result from 1-item chunks



def test_topic_named_unlike_its_titles_is_kept_when_the_evidence_shows_it(tmp_path):
    """App change 2026-11-18: the lexical gate dropped nearly every non-media interest of the real samples."""
    llm = FakeLLM(LLMInterestList(interests=[li("홈쿠킹", ["c1"]), li("주말 예능", ["v1"], category="예능/엔터테인먼트")]),
                  LLMInterestList(interests=[]))
    llm.topic_verdict = "근거 있음"
    res = infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path)
    names = [i.name for i in res.interests]
    assert "홈쿠킹" in names  # topic: confirmed from its real evidence
    assert "주말 예능" not in names  # entity-like media: the strict lexical rule stays, no question asked
    assert llm.calls.count("topic") == 1 and res.topic_checks == {True: 1}
    cook = next(i for i in res.interests if i.name == "홈쿠킹")
    assert [e.ref_id for e in cook.evidence] == ["c1"] and cook.category == "Lifestyle"  # evidence stays the real record


def test_clusters_that_will_be_dropped_get_no_description_call(tmp_path, monkeypatch):
    """App change 2026-11-18 (cost): resolve's drop rules are applied before the description call. An ungrounded
    entity and a generic name cost no description; the kept interest is asked exactly as before."""
    from app.profiler import consolidate as cons
    monkeypatch.setattr(cons, "MIN_SUPPORT", 1)

    class Fake:
        model_id = "fake"

        def __init__(self):
            self.calls = []

        def infer(self, system, user, schema=None):
            self.calls.append((schema.__name__, user.splitlines()[0]))
            if schema is LLMCandidateList:
                ids = {tok.split(" |")[0] for tok in user.splitlines() if tok[:1] in "cv" and " | " in tok}
                guesses = {"c1": ("CookCh 요리", "음식/요리"), "v1": ("게임 콘텐츠", "게임"), "v2": ("주말 브런치", "예능/엔터테인먼트")}
                return LLMCandidateList(interests=[LLMCandidate(name=guesses[i][0], category=guesses[i][1], evidence_ids=[i])
                                                   for i in sorted(ids)])
            if schema is LLMCategory:
                return LLMCategory(reason="r", category="예능/엔터테인먼트" if "브런치" in user else "음식/요리")
            if schema is LLMDescription:
                return LLMDescription(description="집에서 요리하는 영상을 여러 날 봤어요", rationale="r")
            if schema is LLMCulture:
                return LLMCulture(reason="r", culture="해당 없음")
            raise AssertionError(schema)

    llm = Fake()
    res = infer_interests(EVENTS, llm, InputLimits(min_channel_days=3), cache_dir=tmp_path, include_music=False, chunk_size=2)
    assert [i.name for i in res.interests] == ["CookCh 요리"]
    assert "주말 브런치" in res.dropped_interests  # ("게임 콘텐츠" is already removed as generic by consolidation)
    described = [first for name, first in llm.calls if name == "LLMDescription"]
    assert described == ["관심사: CookCh 요리 (음식/요리)"]  # only the kept interest
    assert [first for name, first in llm.calls if name == "LLMCategory"] == ["관심사: CookCh 요리", "관심사: 주말 브런치"]


def test_ollama_yields_mid_stream_and_unloads():
    from app.profiler.llm import Preempted

    sent = []

    def handler(request):
        sent.append((request.url.path, _json.loads(request.content)))
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={})
        return httpx.Response(200, text="\n".join(_json.dumps({"message": {"content": "x"}}) for _ in range(40)))
    llm = OllamaInterestLLM("http://o", model="q", transport=httpx.MockTransport(handler))
    llm.yield_to = lambda: True
    with pytest.raises(Preempted):
        llm.infer("s", "u")
    assert llm.calls == 0  # a dropped answer is not counted or used
    llm.unload()
    assert sent[-1] == ("/api/generate", {"model": "q", "keep_alive": 0})
