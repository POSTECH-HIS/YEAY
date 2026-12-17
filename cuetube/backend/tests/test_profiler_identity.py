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


# ---------- app additions (2026-11-18): core-name pairs ----------

from app.profiler.identity import core_key, decorated  # noqa: E402


def _iv(id_, name, sub, days, source="youtube"):
    from app.profiler.schema import Evidence, Interest
    return Interest(id=id_, name=name, category="Entertainment & Media", sub_category=sub, source=source, description="d",
                    rationale="r", confidence="medium", support_days=days,
                    evidence=[Evidence(ref_id=f"e{id_}", kind="artist" if source == "youtube_music" else "channel",
                                       label=name, plays=days, active_days=days)])


def test_core_name_proposes_a_checked_pair_and_keeps_one_role():
    from app.profiler.identity import candidate_pairs, merge_identities
    cam = _iv("y1", "에스파 직캠", "예능/엔터테인먼트", 3)
    art = _iv("m1", "aespa", "음악", 3, "youtube_music")
    assert core_key("에스파 직캠") == "에스파" and decorated("에스파 직캠") and not decorated("aespa")
    assert candidate_pairs([cam, art], {"m1": ["에스파"]}) == [("y1", "m1", False)]  # proposed, not exact
    asked = []
    out = merge_identities([cam, art], {"m1": ["에스파"]}, lambda a, b: asked.append((a.id, b.id)) or True)
    assert asked == [("y1", "m1")] and len(out) == 1
    assert out[0].name == "aespa" and "에스파 직캠" in out[0].aliases and "(" not in out[0].name  # no '(방송인)' split
    kept = merge_identities([cam, art], {"m1": ["에스파"]}, lambda a, b: False)  # the model says different: kept apart
    assert len(kept) == 2


def test_core_name_does_not_pair_unrelated_or_generic_names():
    from app.profiler.identity import candidate_pairs
    assert core_key("직캠 모음") == ""  # nothing specific left
    a, b = _iv("y1", "직캠 모음", "음악", 3), _iv("y2", "리센느 무대", "음악", 3)
    c = _iv("y3", "르세라핌", "음악", 3)
    assert candidate_pairs([a, b, c], {}) == []
