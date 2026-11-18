"""Ported from feat/interest-profiler (tests/test_culture.py, e3bbdc2): the interest profiler engine (app/profiler)."""
from app.profiler.culture import assign_top, roll_up
from app.profiler.schema import Evidence, Interest


def mk(iid, name, days, culture=None, source="youtube", kind="channel", label=None, cat="Entertainment & Media"):
    ev = Evidence(ref_id=f"x{iid}", kind=kind, label=label or f"{name} 채널", plays=days, active_days=days)
    return Interest(id=iid, name=name, category=cat, sub_category="음악", culture=culture, source=source,
                    description="d", rationale="r", confidence="low", evidence=[ev], support_days=days)


def describe(name, sub, lines):
    return f"{name} desc", " / ".join(lines)


def test_roll_up_groups_shared_culture_only():
    items = [
        mk("y1", "에스파", 5, "K-pop"),
        mk("y2", "제니", 9, "K-pop"),
        mk("m1", "IU", 7, "K-pop", source="youtube_music", kind="artist", label="IU"),
        mk("y3", "아리아나그란데", 8, "팝송(영미권 음악)"),     # alone -> no roll-up
        mk("y4", "양띵", 30, None),                              # no culture
        mk("y5", "오버워치", 20, "K-pop", cat="Hobbies & Activities"),  # not media -> ignored
    ]
    out = roll_up(items, describe)
    assert len(out) == 1
    kpop = out[0]
    assert (kpop.id, kpop.name, kpop.category, kpop.sub_category) == ("c1", "K-pop", "Cultural Affinities", "K-pop")
    assert kpop.member_ids == ["y2", "m1", "y1"]  # strongest first
    assert kpop.source == "mixed" and kpop.support_days == 21 and kpop.confidence == "medium"
    assert [e.label for e in kpop.evidence] == ["제니 채널", "IU", "에스파 채널"]
    assert "관심사 '제니' (9일)" in kpop.rationale  # describe saw the members


def test_music_artist_vs_taste():
    artist = mk("m1", "IU", 7, source="youtube_music", kind="artist", label="IU")
    taste = mk("m2", "2010년대 K-pop 걸그룹", 7, source="youtube_music", kind="artist", label="TWICE")
    assert assign_top(artist, "음악").category == "Entertainment & Media"
    t = assign_top(taste, "음악")
    assert (t.category, t.sub_category) == ("Cultural Affinities", "음악 장르·시대")
    v = assign_top(mk("y1", "오사카 여행", 3), "여행/장소")
    assert (v.category, v.sub_category) == ("Lifestyle", "여행/장소")


def test_check_culture_fixes_contradictions():
    from app.profiler.culture import check_culture
    from app.profiler.schema import Evidence, Interest

    def mk(name, sub, labels):
        ev = [Evidence(ref_id=f"c{n}", kind="channel", label=l, plays=1, active_days=1) for n, l in enumerate(labels)]
        return Interest(id="y1", name=name, category="Entertainment & Media", sub_category=sub, source="youtube",
                        description="d", rationale="r", confidence="low", evidence=ev, support_days=1)

    assert check_culture(mk("예능 프로젝트 그룹", "음악", ["예능 무대 모음"]), "한국 드라마·예능") == "K-pop"  # a singer
    assert check_culture(mk("리얼리티 출연자", "예능/엔터테인먼트", ["연애 리얼리티 명장면"]), "일본 대중문화(J-pop·일드)") == "한국 드라마·예능"
    assert check_culture(mk("요아소비", "음악", ["YOASOBI「アイドル」"]), "일본 대중문화(J-pop·일드)") == "일본 대중문화(J-pop·일드)"
    assert check_culture(mk("스파이더맨", "드라마/영화/애니메이션", ["어바웃마블"]), "할리우드·미국 드라마") == "할리우드·미국 드라마"
