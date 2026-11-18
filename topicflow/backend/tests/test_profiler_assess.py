"""Quality assessment (app/profiler/assess.py) and category reservation in consolidation (app additions)."""

from app.profiler.assess import assess
from app.profiler.consolidate import RESERVED_PER_TOP, consolidate_detailed
from app.profiler.schema import Evidence, Interest, LLMCandidate


def ev(rid, kind, label, days, detail=None):
    return Evidence(ref_id=rid, kind=kind, label=label, detail=detail, plays=days, active_days=days)


def interest(name, evidence, conf="high", desc="여러 채널에서 장거리 달리기 훈련과 대회 준비 영상을 꾸준히 봐요", members=()):
    return Interest(id="y1", name=name, category="Hobbies & Activities", sub_category="스포츠/운동", source="youtube",
                    description=desc, rationale="r", confidence=conf, evidence=evidence,
                    support_days=sum(e.active_days for e in evidence), member_ids=list(members))


def test_many_independent_sources_keep_the_label():
    i = assess(interest("마라톤", [ev("c1", "channel", "마라톤TV", 6), ev("c2", "channel", "러닝랩 마라톤", 5),
                                   ev("v1", "video", "마라톤 완주 후기", 2, "다른채널")]))
    assert i.confidence == "high" and i.quality["sources"] == 3 and i.quality["flags"] == []
    assert i.quality["label_before"] == "high" and i.quality["grounded"] == 1.0


def test_one_channel_or_thin_support_is_capped_never_raised():
    one = assess(interest("마라톤", [ev("c1", "channel", "마라톤TV", 4)]))
    assert one.confidence == "low" and "single_source" in one.quality["flags"]  # one channel, < 5 days
    one_long = assess(interest("마라톤", [ev("c1", "channel", "마라톤TV", 20)]))
    assert one_long.confidence == "medium"  # many views of one channel: at most medium
    thin = assess(interest("마라톤", [ev("c1", "channel", "A 마라톤", 1), ev("c2", "channel", "B 마라톤", 1)]))
    assert thin.confidence == "low" and "thin" in thin.quality["flags"]
    low = assess(interest("마라톤", [ev("c1", "channel", "A 마라톤", 9), ev("c2", "channel", "B 마라톤", 9)], conf="low"))
    assert low.confidence == "low"  # strong evidence never raises the label


def test_one_record_dominating_is_at_most_medium():
    i = assess(interest("마라톤", [ev("c1", "channel", "마라톤TV", 40), ev("c2", "channel", "러닝 마라톤", 2)]))
    assert i.confidence == "medium" and "concentrated" in i.quality["flags"] and i.quality["top_share"] == 0.95


def test_artist_interest_and_rollups_are_not_single_source():
    artist = Interest(id="m1", name="IU", category="Entertainment & Media", sub_category="음악", source="youtube_music",
                      description="좋아하는 곡을 여러 날 반복해서 들어요 특히 발라드", rationale="r", confidence="high",
                      evidence=[ev("a1", "artist", "IU", 12)], support_days=12)
    assert assess(artist).confidence == "high"
    roll = interest("K-pop", [ev("a1", "artist", "IU", 3), ev("c1", "channel", "직캠채널", 4)], conf="medium", members=["m1", "y2"])
    assert assess(roll).confidence == "medium"


def test_description_that_only_echoes_the_name_is_replaced_by_evidence():
    i = assess(interest("마라톤", [ev("c1", "channel", "마라톤TV", 6), ev("c2", "channel", "B 마라톤", 5)], desc="마라톤 콘텐츠"))
    assert "description_echo" in i.quality["flags"] and i.description.startswith("채널 기록 2개(출처 2곳, 모두 11일)")
    assert "마라톤TV" not in i.description  # the summary names no record


def test_category_reservation_keeps_supported_minor_categories_without_growing_n():
    lookup = {f"m{n}": ev(f"m{n}", "channel", f"아이돌{n}", 10 + n) for n in range(6)}
    lookup |= {"k1": ev("k1", "channel", "자취요리", 3), "k2": ev("k2", "channel", "파이썬강의", 2),
               "k3": ev("k3", "channel", "베이킹", 2)}
    cands = [LLMCandidate(name=f"아이돌{n}", category="음악", evidence_ids=[f"m{n}"]) for n in range(6)]
    cands += [LLMCandidate(name="자취요리", category="음식/요리", evidence_ids=["k1"]),
              LLMCandidate(name="파이썬강의", category="학습/교육", evidence_ids=["k2"]),
              LLMCandidate(name="베이킹", category="음식/요리", evidence_ids=["k3"])]
    out = consolidate_detailed(cands, lookup, top_n=5)
    names = [c.name for c in out]
    assert len(out) == 5  # N unchanged: no extra model calls
    assert "자취요리" in names and "베이킹" in names and "파이썬강의" in names  # lifestyle x2, learning x1
    assert sum(n.startswith("아이돌") for n in names) == 2 >= RESERVED_PER_TOP  # the strongest media stay
    assert names[:2] == ["아이돌5", "아이돌4"]


def test_reservation_never_admits_unsupported_clusters_and_merges_keep_names():
    lookup = {"m1": ev("m1", "channel", "아이돌 무대", 9), "k1": ev("k1", "video", "요리 한 번", 1),
              "r1": ev("r1", "channel", "리센느 원이", 4)}
    cands = [LLMCandidate(name="아이돌 무대", category="음악", evidence_ids=["m1"]),
             LLMCandidate(name="요리 한 번", category="음식/요리", evidence_ids=["k1"]),
             LLMCandidate(name="리센느", category="음악", evidence_ids=["r1"]),
             LLMCandidate(name="리센느 원이", category="음악", evidence_ids=["r1"])]
    out = {c.name: c for c in consolidate_detailed(cands, lookup, top_n=1)}
    assert "요리 한 번" not in out  # support 1 < MIN_SUPPORT: never reserved in
    out = {c.name: c for c in consolidate_detailed(cands, lookup, top_n=5)}
    assert out["리센느"].merged == ["리센느 원이"]  # the merge is recorded, not lost


def test_music_taste_records_the_artist_interests_it_cites():
    from app.profiler.pipeline import _link_tastes
    a1 = Interest(id="m1", name="aespa", category="Entertainment & Media", sub_category="음악", source="youtube_music",
                  description="d", rationale="r", confidence="high", evidence=[ev("a1", "artist", "aespa", 5)], support_days=5)
    a2 = Interest(id="m2", name="IVE", category="Entertainment & Media", sub_category="음악", source="youtube_music",
                  description="d", rationale="r", confidence="high", evidence=[ev("a2", "artist", "IVE", 4)], support_days=4)
    taste = Interest(id="m3", name="2020년대 K-pop 걸그룹", category="Cultural Affinities", sub_category="음악 장르·시대",
                     source="youtube_music", description="d", rationale="r", confidence="medium",
                     evidence=[ev("a1", "artist", "aespa", 5), ev("a2", "artist", "IVE", 4), ev("a9", "artist", "Other", 2)], support_days=11)
    out = {i.id: i for i in _link_tastes([a1, a2, taste])}
    assert out["m3"].member_ids == ["m1", "m2"]  # only artists that are interests themselves; 'Other' is not
    flags = assess(out["m3"]).quality["flags"]
    assert out["m1"].member_ids == [] and "single_source" not in flags and "concentrated" not in flags  # a grouping
