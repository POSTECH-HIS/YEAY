"""Duplicate handling (2026-11-19): what is merged, what is kept apart, and how a broad / narrow pair is linked.

Rules under test (app/profiler/consolidate.py, culture.py, identity.py):
- one name containing the other merges only when the longer name adds decoration / generic words, or when the two
  cite largely the same records; otherwise the narrower interest is kept ('러닝' / '러닝화');
- a music taste whose artists mostly belong to a culture roll-up is nested in it (both kept, same category);
- a roll-up keeps the link to every member (includes up to 40; the real sample 2's K-pop roll-up has 24);
- the fixed categories never change and a merge keeps every valid evidence item;
- a hidden / rejected narrower interest does not reach the prompt through its new parent link.
The two structures found in the real sample 2 (no names: synthetic stand-ins) are `test_sample2_*`."""
from datetime import datetime, timezone

import pytest

from app.chat.participants import validated
from app.profiler import culture as cult
from app.profiler import identity
from app.profiler.adapter import to_interest
from app.profiler.consolidate import consolidate_detailed
from app.profiler.quality import norm_name
from app.profiler.schema import CATEGORIES, TOP_OF, Evidence, Interest, LLMCandidate
from app.usermodel.schemas import BuildInfo, Interest as UInterest, UserModel

NOW = datetime(2026, 11, 19, tzinfo=timezone.utc)


def lookup(*rows: tuple[str, str, int]) -> dict[str, Evidence]:
    """(id, label, active days) -> evidence lookup (channel items)."""
    return {rid: Evidence(ref_id=rid, kind="channel", label=label, plays=days, active_days=days) for rid, label, days in rows}


def cand(name: str, category: str, *ids: str) -> LLMCandidate:
    return LLMCandidate(name=name, category=category, evidence_ids=list(ids))


def names(clusters) -> list[str]:
    return sorted(c.name for c in clusters)


# ---------- consolidation: merge vs keep ----------

@pytest.mark.parametrize("a,b,label_a,label_b", [
    ("에스파", "에스파 직캠", "에스파 무대 모음", "에스파 직캠 카리나"),  # decoration word only
    ("아이유", "아이유 노래", "아이유 콘서트 클립", "아이유 노래 모음"),
    ("리센느", "리센느 팬덤", "리센느 컴백", "리센느 팬미팅"),  # filler word (norm_name)
    ("러닝크루", "러닝 크루", "러닝크루 모집", "주말 러닝크루"),  # spacing only
])
def test_same_interest_under_two_names_is_merged(a, b, label_a, label_b):
    lk = lookup(("c1", label_a, 3), ("c2", label_b, 3))
    out = consolidate_detailed([cand(a, "음악", "c1"), cand(b, "음악", "c2")], lk)
    assert len(out) == 1 and set(out[0].evidence_ids) == {"c1", "c2"}  # every valid record kept
    if norm_name(a) != norm_name(b):  # a different spelling stays (becomes an alias): the merge is explainable
        assert out[0].merged == [b]


@pytest.mark.parametrize("broad,narrow,cat_b,cat_n,label_b,label_n", [
    ("러닝", "러닝화", "스포츠/운동", "뷰티/패션", "러닝 10km 기록", "러닝화 리뷰 비교"),
    ("커피", "커피 브루잉", "음식/요리", "음식/요리", "커피 맛집 탐방", "커피 브루잉 핸드드립"),
    ("마라톤", "마라톤 훈련", "스포츠/운동", "스포츠/운동", "마라톤 대회 후기", "마라톤 훈련 루틴 일지"),
])
def test_broad_and_narrower_interests_with_their_own_records_are_kept(broad, narrow, cat_b, cat_n, label_b, label_n):
    lk = lookup(("c1", label_b, 4), ("c2", label_n, 4))
    out = consolidate_detailed([cand(broad, cat_b, "c1"), cand(narrow, cat_n, "c2")], lk)
    assert names(out) == sorted([broad, narrow])
    by = {c.name: c for c in out}
    assert by[broad].category == cat_b and by[narrow].category == cat_n  # each keeps its own fixed category
    assert by[broad].evidence_ids == ["c1"] and by[narrow].evidence_ids == ["c2"]


def test_related_but_distinct_names_stay_apart():
    # no containment at all: never merged by name ('머신러닝' / '딥러닝', '러닝' / '마라톤 훈련')
    lk = lookup(("c1", "머신러닝 강의", 3), ("c2", "딥러닝 논문 리뷰", 3), ("c3", "러닝 기록", 3), ("c4", "마라톤 훈련 일지", 3))
    out = consolidate_detailed([cand("머신러닝", "학습/교육", "c1"), cand("딥러닝", "학습/교육", "c2"),
                                cand("러닝", "스포츠/운동", "c3"), cand("마라톤 훈련", "스포츠/운동", "c4")], lk)
    assert names(out) == sorted(["머신러닝", "딥러닝", "러닝", "마라톤 훈련"])


def test_similar_names_with_different_meanings_stay_apart():
    # '애플' (the company's products) vs '애플파이' (baking): containment, different records
    lk = lookup(("c1", "애플 아이폰 리뷰", 3), ("c2", "애플파이 굽기", 3))
    out = consolidate_detailed([cand("애플", "기술/IT", "c1"), cand("애플파이", "음식/요리", "c2")], lk)
    assert names(out) == ["애플", "애플파이"]


def test_sample2_merge1_names_used_for_the_same_records_are_one_interest():
    """Real sample 2: a 3-character name and the same name + a 2-character word, citing different records, but the
    short name's records mostly carry that word and the long name's records carry the short name. Same thing."""
    lk = lookup(("c1", "가나다 라마 1화", 3), ("c2", "가나다라마 2화 리뷰", 3), ("c3", "가나다 예고", 3),
                ("c4", "가나다 라마 4화", 3), ("c5", "가나다 라마 5화", 3))
    out = consolidate_detailed([cand("가나다", "드라마/영화/애니메이션", "c1", "c2", "c3"),
                                cand("가나다 라마", "드라마/영화/애니메이션", "c4", "c5")], lk)
    assert len(out) == 1 and set(out[0].evidence_ids) == {"c1", "c2", "c3", "c4", "c5"}


def test_sample2_merge2_narrower_interest_with_unrelated_records_is_kept():
    """Real sample 2: the longer name adds a 6-character word; neither side's records mention the other. Kept apart
    (the old rule merged them on name containment alone; the local-model check calls the longer one narrower)."""
    lk = lookup(("v1", "가나다 브이로그 하루", 1), ("v2", "가나다 일상 기록", 1), ("v3", "바사아자차카 탐방 1", 1),
                ("v4", "바사아자차카 탐방 2", 1))
    out = consolidate_detailed([cand("가나다", "일상/라이프스타일", "v1", "v2"),
                                cand("가나다 바사아자차카", "여행/장소", "v3", "v4")], lk)
    assert names(out) == ["가나다", "가나다 바사아자차카"]


def test_a_one_character_extra_never_counts_as_used_together():
    # '러닝' records mention '영화' ('화' inside another word): not a reason to merge '러닝' and '러닝화'
    lk = lookup(("c1", "러닝 영화 추천", 3), ("c2", "러닝 다큐 영화", 3), ("c3", "러닝화 리뷰", 3))
    out = consolidate_detailed([cand("러닝", "스포츠/운동", "c1", "c2"), cand("러닝화", "뷰티/패션", "c3")], lk)
    assert names(out) == ["러닝", "러닝화"]


def test_two_names_citing_the_same_records_are_one_interest():
    # containment AND the narrower name cites mostly the same records: the model named one interest two ways
    lk = lookup(("c1", "커피 핸드드립 브루잉", 3), ("c2", "커피 브루잉 레시피", 3), ("c3", "커피 원두 브루잉", 3))
    out = consolidate_detailed([cand("커피", "음식/요리", "c1", "c2", "c3"), cand("커피 브루잉", "음식/요리", "c2", "c3")], lk)
    assert len(out) == 1 and set(out[0].evidence_ids) == {"c1", "c2", "c3"}


def test_overlapping_but_not_identical_evidence_without_a_name_link_stays_apart():
    # 2 of 4 records shared (50%): below the 75% needed without a name link
    lk = lookup(*[(f"c{n}", f"주말 캠핑 차박 {n}", 3) for n in range(1, 7)])
    out = consolidate_detailed([cand("캠핑", "스포츠/운동", "c1", "c2", "c3", "c4"),
                                cand("차박", "여행/장소", "c3", "c4", "c5", "c6")], lk)
    assert names(out) == ["차박", "캠핑"]


def test_merge_keeps_a_fixed_category_and_never_invents_one():
    lk = lookup(("c1", "에스파 무대", 3), ("c2", "에스파 직캠", 3), ("c3", "에스파 직캠 2", 3))
    out = consolidate_detailed([cand("에스파", "음악", "c1"), cand("에스파 직캠", "음악", "c2"),
                                cand("에스파 직캠", "예능/엔터테인먼트", "c3")], lk)
    assert len(out) == 1 and out[0].category == "음악"  # majority of the fixed fine labels
    assert out[0].category in CATEGORIES and TOP_OF[out[0].category] == "Entertainment & Media"


# ---------- different names, same meaning (cross-track identity) ----------

def _media(iid, name, source, label, kind="artist"):
    ev = Evidence(ref_id=iid, kind=kind, label=label, plays=3, active_days=3)
    return Interest(id=iid, name=name, category="Entertainment & Media", sub_category="음악", source=source,
                    description="d", rationale="r", confidence="medium", evidence=[ev], support_days=3)


def test_different_spellings_of_one_artist_merge_only_when_confirmed():
    a = _media("y1", "에스파", "youtube", "에스파 무대", kind="channel")
    b = _media("m1", "aespa", "youtube_music", "aespa")
    c = _media("m2", "Jennie", "youtube_music", "Jennie")
    d = _media("y2", "정채연", "youtube", "정채연 드라마", kind="channel")
    aliases = {"y1": ["aespa"], "m2": ["정채연"]}  # the second alias is an invention of the model
    same = lambda x, y: {x.name, y.name} == {"에스파", "aespa"}  # noqa: E731 - the same-entity check's verdicts
    out = identity.merge_identities([a, b, c, d], aliases, same)
    by = {i.name: i for i in out}
    assert set(by) == {"에스파", "Jennie", "정채연"}
    assert by["에스파"].aliases == ["aespa"] and by["에스파"].source == "mixed" and len(by["에스파"].evidence) == 2


# ---------- the two structures of the real sample 2 ----------

def _artist(n: int, culture: str | None = "K-pop", days: int = 10) -> Interest:
    i = _media(f"m{n}", f"가수{n}", "youtube_music", f"가수{n}")
    return i.model_copy(update={"culture": culture, "support_days": days})


def _taste(members: list[Interest]) -> Interest:
    ev = [e for m in members for e in m.evidence]
    return Interest(id="t1", name="2010년대 K-pop 걸그룹", category="Cultural Affinities", sub_category="음악 장르·시대",
                    source="youtube_music", description="d", rationale="r", confidence="medium", evidence=ev,
                    support_days=sum(m.support_days for m in members), member_ids=[m.id for m in members])


def _describe(name, sub, lines):
    return "d", "r"


def test_sample2_pair1_a_music_taste_inside_kpop_is_nested_not_merged():
    """Real sample 2, pair 1: the K-pop roll-up and a music-era taste whose 4 artists include 3 K-pop members."""
    artists = [_artist(n) for n in range(1, 6)] + [_artist(6, culture=None)]
    taste = _taste([artists[0], artists[1], artists[2], artists[5]])  # 3 K-pop + 1 untagged
    interests = artists + [taste]
    rollups = cult.nest_tastes(interests, cult.roll_up(interests, _describe))
    kpop = next(r for r in rollups if r.name == "K-pop")
    assert "t1" in kpop.member_ids  # the narrower leaning is linked under the broad one
    assert kpop.category == taste.category == "Cultural Affinities"  # both kept, categories unchanged
    assert kpop.evidence == cult.roll_up(interests, _describe)[0].evidence  # no evidence moved
    # a taste that is mostly something else is not nested
    other = _taste([artists[5], _artist(7, culture=None), artists[0]]).model_copy(update={"id": "t2"})
    rollups = cult.nest_tastes(interests + [other], cult.roll_up(interests, _describe))
    assert "t2" not in next(r for r in rollups if r.name == "K-pop").member_ids


def test_sample2_pair2_every_member_of_a_large_rollup_keeps_its_link():
    """Real sample 2, pair 2: the K-pop roll-up has 24 members; the 24th (weakest) lost its link when includes was
    clipped at 20 and then looked like a duplicate of the roll-up."""
    members = [_artist(n, days=50 - n) for n in range(1, 25)]
    kpop = cult.roll_up(members, _describe)[0]
    names_by_id = {m.id: m.name for m in members}
    ui = to_interest(kpop, [], [], names_by_id, NOW)
    assert len(kpop.member_ids) == 24 and len(ui.includes) == 24 and "가수24" in ui.includes


# ---------- hidden / rejected narrower interests through the new link ----------

def _u(name, category, includes=(), status="active", validation=None, aliases=()):
    return UInterest(interest_id=f"i_{abs(hash(name)) % 10**8:08d}", canonical_name=name, categories=[category],
                     includes=list(includes), related_topics=list(includes)[:12], aliases=list(aliases), status=status,
                     validation=validation, inferred_at=NOW, updated_at=NOW)


@pytest.mark.parametrize("hide", [{"status": "disabled"}, {"validation": "rejected"}])
def test_a_hidden_nested_taste_never_reaches_the_prompt_through_its_rollup(hide):
    taste = _u("2010년대 K-pop 걸그룹", "cultural", includes=["가수1", "가수2"], aliases=["10년대 걸그룹"], **hide)
    kpop = _u("K-pop", "cultural", includes=["가수1", "가수2", "2010년대 K-pop 걸그룹", "10년대 걸그룹"])
    model = UserModel(created_at=NOW, updated_at=NOW, sources=[], build=BuildInfo(), interests=[kpop, taste])
    v = validated(model)
    rollup = next(i for i in v.interests if i.canonical_name == "K-pop")
    assert "2010년대 K-pop 걸그룹" not in rollup.includes + rollup.related_topics
    assert "10년대 걸그룹" not in rollup.includes + rollup.related_topics
    assert rollup.includes == ["가수1", "가수2"]
