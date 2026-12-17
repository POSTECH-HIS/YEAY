"""Ported from feat/interest-profiler (tests/test_consolidate.py, e3bbdc2): the interest profiler engine (app/profiler)."""
from app.profiler.consolidate import consolidate_detailed, trim_evidence
from app.profiler.quality import grounding, is_generic, norm_name
from app.profiler.schema import Evidence, LLMCandidate


def consolidate(candidates, lookup, top_n=20):
    """[(name, category, evidence_ids, confidence)], strongest first."""
    return [(c.name, c.category, c.evidence_ids, c.confidence) for c in consolidate_detailed(candidates, lookup, top_n)]


def ev(rid, label, days, detail=None):
    return Evidence(ref_id=rid, kind="channel", label=label, detail=detail, plays=days, active_days=days)


LOOKUP = {
    "c1": ev("c1", "리센느 공식", 10, "리센느 원이 직캠"),
    "c2": ev("c2", "아이돌 직캠 모음", 5, "리센느 무대 / 아이브 무대"),
    "c3": ev("c3", "예능 클립", 4, "아는 형님 하이라이트"),
    "c4": ev("c4", "마블링", 6, "스파이더맨 비하인드"),
    "c5": ev("c5", "게으른보노보노", 3, "어벤져스 명장면"),
    "c6": ev("c6", "슈기님", 7, "닭발 먹방"),
    "v1": ev("v1", "대학생 브이로그", 1),
    "v2": ev("v2", "무빙 1화 리뷰", 1),
}


def cand(name, ids, cat="음악"):
    return LLMCandidate(name=name, category=cat, evidence_ids=ids)


def test_generic_names():
    for n in ["게임 콘텐츠", "예능/오락 프로그램", "영화/드라마 리뷰", "K-POP 루틴", "먹방 유튜버", "인물/크리에이터 팬"]:
        assert is_generic(n), n
    for n in ["리그 오브 레전드", "리센느", "마블 영화 비하인드", "자취 요리"]:
        assert not is_generic(n), n
    assert norm_name("리센느 팬덤 활동") == norm_name("리센느") == "리센느"


def test_grounding():
    assert grounding("리센느", ["리센느 공식", "예능 클립"]) == 0.5
    assert grounding("게임 콘텐츠", ["x"]) is None


def test_trim_evidence_when_any_grounded():
    assert trim_evidence("리센느", ["c1", "c2", "c3"], LOOKUP) == ["c1", "c2"]  # c3 dropped
    assert trim_evidence("아는 형님", ["c3", "c6"], LOOKUP) == ["c3"]  # one grounded is enough
    assert trim_evidence("IU", ["c5", "c6"], LOOKUP) == ["c5", "c6"]  # none grounded -> can't judge, keep
    assert trim_evidence(["어벤져스", "스파이더맨"], ["c4", "c5", "c6"], LOOKUP) == ["c4", "c5"]  # any of several names
    assert trim_evidence("리센느", ["zz", "c1"], LOOKUP) == ["c1"]  # unknown IDs removed


def test_single_one_off_view_is_not_an_interest():
    out = consolidate([cand("무빙", ["v1", "v2"], "드라마/영화/애니메이션")], LOOKUP)
    assert out == []  # trimmed to v2 (1 day) -> below MIN_SUPPORT


def test_consolidate_merges_drops_and_ranks():
    out = consolidate([
        cand("리센느", ["c1", "c3"]),                 # c3 doesn't mention 리센느 -> trimmed
        cand("리센느 원이", ["c1", "c2"]),           # contains '리센느' -> merged
        cand("리센느 팬덤", ["c2"]),                   # same normalised name -> merged
        cand("예능 프로그램", ["c3"], "예능/엔터테인먼트"),  # generic -> dropped
        cand("스파이더맨", ["c4", "c5"], "드라마/영화/애니메이션"),
        cand("마블 영화", ["c4", "c5"], "드라마/영화/애니메이션"),  # same evidence -> merged; c5 names neither
        cand("닭발 먹방", ["c6"], "음식/요리"),
    ], LOOKUP)
    names = [o[0] for o in out]
    assert names == ["리센느", "닭발 먹방", "마블 영화"]  # by support days: 15, 7, 6; tie name -> shorter/가나다
    resene = out[0]
    assert resene[2] == ["c1", "c2"] and resene[3] == "high"   # 3 mentions, 15 days
    assert out[2][2] == ["c4"] and out[2][3] == "medium"        # merged evidence re-trimmed; 2 mentions
    assert out[1][3] == "low"                                    # 1 mention, 7 days


def test_consolidate_top_n():
    cands = [cand(f"아티스트{i}", ["c1"]) for i in range(5)]
    assert len(consolidate(cands, LOOKUP, top_n=2)) <= 2


def test_prompt_example_names_are_in_the_prompt():
    from app.profiler import prompts
    assert all(f"'{n}'" in prompts.CANDIDATE_SUFFIX for n in prompts.EXAMPLE_NAMES)
