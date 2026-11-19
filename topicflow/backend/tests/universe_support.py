"""Synthetic profiles shaped like the two real samples (category counts, roll-up sizes, evidence and day counts from
docs/TESTING.md §3-5), with invented names: for Interest Universe tests and screenshots without personal data."""
from datetime import datetime, timezone

from app.usermodel.schemas import BuildInfo, Evidence, Interest, UserModel

NOW = datetime(2026, 11, 19, tzinfo=timezone.utc)

ARTISTS = ["노을별", "스텔라웨이", "파란시간", "Moonwave", "하이루미", "Velvet Nine", "새벽정원", "코랄", "NOVA:9", "은하수다방",
           "Lumen Kids", "봄의서랍", "Echo Park", "다온", "Silverline", "하늘타래", "Prism Seven", "루미너스", "Tidal Bloom",
           "별빛소년", "Mint Arcade", "구름편지", "Aurora Twin", "해솔"]
DRAMAS = ["푸른 계절 드라마", "검은 정원 시리즈", "도시의 밤 영화"]
GAMES = ["판타지 RPG 공략", "러닝 크루", "고양이 브이로그"]


def _ev(eid: str, kind: str, title: str, days: int, source: str = "watch_history") -> Evidence:
    return Evidence(evidence_id=eid, source_type=source, title=title, channel_title=title, kind=kind,
                    active_days=days, plays=days * 2, collected_via="takeout")


def _interest(n: int, name: str, cat: str, sub: str, ev: list[Evidence], *, culture=None, includes=(), source="youtube",
              label="medium", **extra) -> Interest:
    return Interest(interest_id=f"i_{n:08x}", canonical_name=name, categories=[cat], sub_category=sub, culture=culture,
                    includes=list(includes), related_topics=list(includes)[:12], evidence_ids=[e.evidence_id for e in ev],
                    evidence_count=len(ev), support_days=sum(e.active_days or 0 for e in ev), source=source,
                    confidence_label=label, description=f"{name} 관련 영상을 여러 날 봤어요.", inferred_at=NOW,
                    updated_at=NOW, **extra)


def profile(size: str = "large") -> tuple[UserModel, list[Evidence]]:
    """'large': 41 interests like real sample 2 (34 media, 4 cultural incl. a 24-member K-pop roll-up, 3 hobbies);
    'small': 16 like real sample 1 (13 media, 2 cultural, 1 learning)."""
    evidence: list[Evidence] = []
    interests: list[Interest] = []
    n_artists = 24 if size == "large" else 12
    days = [63, 56, 48, 41, 37, 30, 26, 22, 19, 17, 15, 13, 12, 10, 9, 8, 7, 6, 6, 5, 5, 4, 4, 3]
    k = 0
    for a in range(n_artists):
        recs = []
        for j in range(1 + (a % 3 == 0) + (a % 5 == 0)):
            k += 1
            e = _ev(f"e{k:05d}", "artist", f"{ARTISTS[a]} track {j}", max(2, days[a] // (j + 1)), "music_history")
            recs.append(e)
        evidence += recs
        interests.append(_interest(len(interests) + 1, ARTISTS[a], "entertainment_media", "음악", recs, culture="K-pop",
                                   source="youtube_music"))
    extra_media = (DRAMAS + [f"뮤직 클립 {x}" for x in range(7)]) if size == "large" else DRAMAS[:1]
    for m in extra_media:
        k += 1
        e = _ev(f"e{k:05d}", "channel", f"{m} 채널", 4 + len(m) % 9)
        evidence.append(e)
        interests.append(_interest(len(interests) + 1, m, "entertainment_media", "드라마/영화/애니메이션" if m in DRAMAS else "음악",
                                   [e], culture="한국 드라마·예능" if m in DRAMAS else "K-pop"))
    kpop_members = [i.canonical_name for i in interests if i.culture == "K-pop"]
    kpop_ev = [evidence[0], evidence[1]]
    interests.append(_interest(len(interests) + 1, "K-pop", "cultural", "K-pop", kpop_ev, culture="K-pop",
                               includes=kpop_members[:40], source="mixed", label="high"))
    interests.append(_interest(len(interests) + 1, "팝송", "cultural", "팝송(영미권 음악)", [evidence[5]],
                               culture="팝송(영미권 음악)", includes=[ARTISTS[3], ARTISTS[5]]))
    if size == "large":
        interests.append(_interest(len(interests) + 1, "2010년대 걸그룹 노래", "cultural", "음악 장르·시대", [evidence[2], evidence[3]],
                                   includes=ARTISTS[:4], source="youtube_music"))
        interests.append(_interest(len(interests) + 1, "할리우드 영화", "cultural", "할리우드·미국 드라마", [evidence[-1]],
                                   includes=[DRAMAS[2]]))
        for g, sub in zip(GAMES, ["게임", "스포츠/운동", "동물/반려동물"]):
            k += 1
            e = _ev(f"e{k:05d}", "channel", f"{g} 채널", 6)
            evidence.append(e)
            interests.append(_interest(len(interests) + 1, g, "hobbies_activities", sub, [e], label="low"))
    else:
        k += 1
        e = _ev(f"e{k:05d}", "channel", "선형대수 강의", 5)
        evidence.append(e)
        interests.append(_interest(len(interests) + 1, "선형대수 강의", "learning", "학습/교육", [e], label="low"))
    model = UserModel(created_at=NOW, updated_at=NOW, sources=[], build=BuildInfo(engine="profiler-v1"),
                      interests=interests, revision=3)
    return model, evidence
