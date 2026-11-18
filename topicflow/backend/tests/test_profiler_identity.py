"""Ported from feat/interest-profiler (tests/test_identity.py, e3bbdc2): the interest profiler engine (app/profiler)."""
from app.profiler.identity import candidate_pairs, merge_identities
from app.profiler.schema import Evidence, Interest


def mk(iid, name, sub="음악", days=5, source="youtube", cat="Entertainment & Media"):
    ev = Evidence(ref_id=iid, kind="channel", label=f"{name} 채널", plays=days, active_days=days)
    return Interest(id=iid, name=name, category=cat, sub_category=sub, source=source, description=f"{name} 설명",
                    rationale="r", confidence="low", evidence=[ev], support_days=days)


def yes(a, b):
    return True


def test_alias_in_one_direction_proposes_pair():
    items = [mk("y1", "아이유"), mk("m1", "IU", source="youtube_music"), mk("y2", "오버워치")]
    # the model only knew the alias one way ('IU' -> 아이유); that's enough to propose
    assert candidate_pairs(items, {"m1": ["아이유", "이지은"], "y1": []}) == [("y1", "m1", False)]
    assert candidate_pairs([mk("a", "에스파"), mk("b", "에스파 ")], {}) == [("a", "b", True)]


def test_confirmed_pair_merges_into_hangul_name():
    items = [mk("y1", "아이유", days=4), mk("y2", "오버워치", "게임", cat="Hobbies & Activities"),
             mk("m1", "IU", days=60, source="youtube_music")]
    out = merge_identities(items, {"m1": ["아이유"]}, yes)
    assert [i.id for i in out] == ["m1", "y2"]  # merged sits where its first member was; top id kept
    iu = out[0]
    assert (iu.name, iu.aliases, iu.source, iu.support_days) == ("아이유", ["IU"], "mixed", 64)
    assert iu.description == "IU 설명" and len(iu.evidence) == 2


def test_rejected_pair_stays_apart():
    items = [mk("y1", "블랙핑크 지수"), mk("m1", "BLACKPINK", source="youtube_music")]
    out = merge_identities(items, {"y1": ["BLACKPINK"]}, lambda a, b: False)  # member != group
    assert [i.name for i in out] == ["블랙핑크 지수", "BLACKPINK"]


def test_same_person_different_roles_split_by_role():
    items = [mk("y1", "아이유", "드라마/영화/애니메이션", 4), mk("y2", "아이유 노래", days=3),
             mk("m1", "IU", days=60, source="youtube_music")]
    out = merge_identities(items, {"m1": ["아이유"], "y2": ["IU"]}, yes)
    by_name = {i.name: i for i in out}
    assert set(by_name) == {"아이유 (배우)", "아이유 (가수)"}
    assert by_name["아이유 (가수)"].support_days == 63 and by_name["아이유 (가수)"].id == "m1"
    assert by_name["아이유 (배우)"].id == "y1" and "IU" in by_name["아이유 (배우)"].aliases


def test_non_media_untouched():
    items = [mk("y1", "요리", "음식/요리", cat="Lifestyle"), mk("y2", "요리", "음식/요리", cat="Lifestyle")]
    assert merge_identities(items, {}, yes) == items
