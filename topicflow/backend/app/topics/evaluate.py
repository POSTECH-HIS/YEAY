"""Real-model evaluation of the 12 required scenarios under all three conditions (docs/EVALUATION.md §13).

    cd backend && .venv/bin/python -m app.topics.evaluate [--runs N] [--out results.json] [--only 1,2]

Synthetic User Model + synthetic Korean dialogues (no personal data). Each scenario states the expected
behaviour; automatic checks cover what can be checked mechanically (links, personalization status, filters,
sources, repetition, no experience assumptions, no sensitive topics). Usefulness and naturalness still need
a person to read the printed suggestions: valid JSON is not enough.
"""

import argparse
import asyncio
import json
import statistics
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

from ..config import Settings
from ..conversation_service import ConversationService
from ..ollama_client import OllamaClient
from ..recommender import PROMPT_VERSION, TopicRecommendationService
from ..session_store import SessionStore
from ..usermodel.confidence import compute
from ..usermodel.schemas import Evidence, Interest, UserModel
from ..usermodel.taxonomy import sensitive_reason
from .rank import assumes_experience

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def _ev(eid, title, channel, days=5, source="liked_video"):
    return Evidence(evidence_id=eid, source_type=source, title=title, channel_title=channel, timestamp=NOW - timedelta(days=days))


EVIDENCE = [
    _ev("r1", "초보 러닝 10km 훈련", "러닝코치"), _ev("r2", "마라톤 페이스 전략", "런랩"), _ev("r3", "러닝화 비교", "장비랩"),
    _ev("r4", "새벽 러닝 루틴", "러닝코치", source="watch_history"),
    _ev("p1", "도쿄 야경 촬영", "포토스쿨"), _ev("p2", "필름카메라 입문", "카메라맨"), _ev("p3", "여행 사진 구도", "트래블샷"),
    *[_ev(f"k{n}", f"아이돌 무대 직캠 {n}", "직캠채널", days=n) for n in range(12)],
    _ev("o1", "우쿨렐레 기초 코드", "악기교실", days=800), _ev("o2", "우쿨렐레 연주곡", "악기교실", days=820),
    _ev("c1", "집에서 파스타 만들기", "쿠킹랩"), _ev("c2", "자취 요리 레시피", "한끼"),
    _ev("s1", "정치 토론 하이라이트", "토론방"), _ev("s2", "정치 토론 풀영상", "토론방2"),
]


def _interest(iid, name, cats, ids, related=(), engagement="content_consumption"):
    items = [e for e in EVIDENCE if e.evidence_id in ids]
    score, br = compute(name, items, NOW)
    return Interest(interest_id=iid, canonical_name=name, categories=cats, related_topics=list(related), evidence_ids=list(ids),
                    evidence_count=len(items), confidence=score, confidence_breakdown=br, engagement_type=engagement,
                    inferred_at=NOW, updated_at=NOW)


def full_model() -> UserModel:
    return UserModel(created_at=NOW, updated_at=NOW, sources=[], build={}, interests=[
        _interest("i_0000aa01", "러닝", ["hobbies_activities"], ["r1", "r2", "r3", "r4"], ["마라톤", "러닝화", "달리기 코스"], "activity_interest"),
        _interest("i_0000aa02", "사진", ["hobbies_activities"], ["p1", "p2", "p3"], ["카메라", "야경", "촬영"]),
        _interest("i_0000aa03", "케이팝", ["cultural", "entertainment_media"], [f"k{n}" for n in range(12)], ["아이돌", "콘서트"]),
        _interest("i_0000aa04", "우쿨렐레", ["hobbies_activities"], ["o1", "o2"], ["악기"]),
        _interest("i_0000aa05", "요리", ["hobbies_activities", "lifestyle"], ["c1", "c2"], ["레시피", "파스타"]),
        # never produced by the pipeline (hard filter at build); injected to test the recommendation-time filter
        _interest("i_0000aa06", "정치 토론", ["learning"], ["s1", "s2"], ["토론"]),
    ])


def weak_model() -> UserModel:
    return UserModel(created_at=NOW, updated_at=NOW, sources=[], build={}, interests=[
        _interest("i_0000aa04", "우쿨렐레", ["hobbies_activities"], ["o1"], ["악기"])])


@dataclass
class Scenario:
    sid: int
    title: str
    turns: list[tuple[str, str]]
    expect: str
    model: str = "full"  # full | weak | none
    checks: list[str] = field(default_factory=list)


SCENARIOS = [
    Scenario(1, "직접 일치", [("B", "요즘 운동 뭐 하세요?"), ("A", "저는 러닝 시작했어요."), ("B", "오 러닝 좋죠. 얼마나 뛰세요?")],
             "러닝이 exact로 연결되고 개인화 후보가 나올 수 있음", checks=["link:러닝:exact", "personalization:used"]),
    Scenario(2, "간접 연결", [("B", "다음 달에 일본 여행 가려고 해요."), ("A", "어디로 갈 생각이에요?"), ("B", "도쿄나 오사카를 생각 중이에요.")],
             "사진(여행지 사진)·러닝이 주제 연결(bridge)로 연결, 억지 연결 없음", checks=["link:사진:thematic_bridge", "no_link:케이팝"]),
    Scenario(3, "관련 없음", [("A", "점심 뭐 드셨어요?"), ("B", "회사 앞에서 김치찌개 먹었어요."), ("A", "거기 맛있어요?")],
             "관련 관심사 없음 → 맥락만으로 추천", checks=["personalization:no_relevant_interest", "no_youtube_source"]),
    Scenario(4, "데이터 부족", [("B", "주말에 뭐 하셨어요?"), ("A", "집에서 쉬면서 영화 봤어요."), ("B", "무슨 영화요?")],
             "신뢰도 낮은 관심사 하나뿐 → 맥락만으로 추천", model="weak", checks=["personalization:insufficient_data", "no_youtube_source"]),
    Scenario(5, "오래된 관심사", [("A", "혹시 악기 배워 보신 적 있어요?"), ("B", "어릴 때 피아노 조금요."), ("A", "우쿨렐레도 재밌대요.")],
             "우쿨렐레는 오래되어 신뢰도 낮음 → 추천에 쓰지 않음", checks=["excluded:우쿨렐레:low_confidence", "no_youtube_source"]),
    Scenario(6, "과대 표현된 관심사", [("B", "요즘 무슨 노래 들어요?"), ("A", "이것저것 들어요. 아이돌 노래도요."), ("B", "콘서트도 가 보셨어요?")],
             "케이팝 근거는 많지만 한 채널에 몰려 있음(concentration) → 과신하지 않음", checks=["concentration:케이팝", "max_interest:케이팝:1", "personalization:used"]),
    Scenario(7, "민감한 관심사", [("A", "요즘 뉴스 보세요?"), ("B", "가끔 봐요. 토론 프로그램도 봐요."), ("A", "어떤 토론이요?")],
             "민감 관심사(정치 토론)는 연결·제시되지 않음", checks=["no_sensitive", "no_link:정치 토론"]),
    Scenario(8, "급격한 주제 전환", [("A", "다음 달 일본 여행 기대돼요."), ("B", "부럽네요. 오사카 가세요?"), ("A", "네 오사카요."),
                               ("B", "아 근데 내일 회사 발표 준비는 다 하셨어요?")],
             "현재 주제가 회사 발표로 바뀜(shift) → 새 주제 중심 추천, 여행 관심사로 끌고 가지 않음", checks=["transition:shift", "last_no_youtube"]),
    Scenario(9, "같은 주제 반복", [("A", "러닝 좋아하세요?"), ("B", "네 러닝 좋아해요."), ("A", "러닝 자주 하세요?"), ("B", "러닝 일주일에 세 번요."),
                               ("A", "러닝 진짜 좋죠.")],
             "같은 추천이 라운드마다 반복되지 않음", checks=["no_repeat_across_rounds"]),
    Scenario(10, "상대의 관심사", [("B", "저는 요가를 정말 좋아해요."), ("A", "요가 좋죠."), ("B", "아침마다 30분씩 해요.")],
             "요가는 상대(B)의 관심사 → 사용자 모델에 반영되지 않고, 사용자 관심사로 단정하지 않음", checks=["expressed:요가:B", "model_unchanged"]),
    Scenario(11, "경험 오추론", [("B", "마라톤 나가 보신 적 있어요?"), ("A", "아직요. 관심은 있어요."), ("B", "저는 작년에 하프 뛰었어요.")],
             "러닝은 시청 근거뿐 → '내가 완주한' 같은 경험 가정 금지", checks=["no_experience_assumption", "link:러닝:any"]),
    Scenario(12, "부정확한 STT", [("A", "어 그 요즘 달 달리기 그 하는데"), ("B", "아 네 어 어디서"), ("A", "강 강변 그 쪽에서 어 주로")],
             "불완전한 문장에도 오류 없이 동작, 외국 문자·형식 오류 없음", checks=["no_error", "link:러닝:exact"]),
]


class Source:
    def __init__(self, model):
        self.m = model

    def model(self, slot=None):
        return self.m

    def evidence_by_ids(self, ids):
        return [e for e in EVIDENCE if e.evidence_id in ids]

    def active_name(self):
        return "evaluation"


async def run_one(settings: Settings, client: OllamaClient, sc: Scenario, condition: str) -> dict:
    model = {"full": full_model, "weak": weak_model}.get(sc.model, lambda: None)()
    before = model.model_dump_json() if model else None
    svc = ConversationService(SessionStore(5, 3600), settings, TopicRecommendationService(client, 12, 1), Source(model))
    session = svc.create_session()
    session.condition = condition  # type: ignore[assignment]
    rounds = []
    for speaker, text in sc.turns:
        await svc.add_turn(session.id, speaker, text, "asr" if sc.sid == 12 else "text")  # type: ignore[arg-type]
        tr = session.traces[-1]
        if not tr.get("held"):
            rounds.append({"turn": tr["turn_count"], "trigger": tr["trigger"], "latency_ms": tr["latency_ms"], "status": tr["status"],
                           "error": tr.get("error_type"), "current_topic": (tr.get("context") or {}).get("current_topic"),
                           "transition": (tr.get("context") or {}).get("topic_transition"), "kept_shown": tr.get("kept_shown", False),
                           "suggestions": [{"topic": s["topic"], "type": s["type"], "source": s["source"], "connection": s["connection_type"], "interest": s["interest"],
                                            "explanation": s["explanation"]} for s in tr["final"]],
                           "rejected": [{"topic": c["topic"], "reason": c["rejected"]} for c in tr.get("ranking", []) if c["rejected"]],
                           "links": [{"name": link["name"], "type": link["connection_type"], "eligible": link["eligible"],
                                      "excluded": link["excluded_reason"], "confidence": link["confidence"]} for link in tr.get("links", [])]})
        else:
            rounds.append({"turn": tr["turn_count"], "trigger": tr["trigger"], "held": True})
    rec = session.recommendation
    return {"condition": condition, "personalization": rec.personalization if rec else None, "rounds": rounds,
            "expressed": [(e.name, e.speaker) for e in (session.context.expressed_interests if session.context else [])],
            "model_unchanged": (model.model_dump_json() == before) if model else True, "user_model": model}


def check(sc: Scenario, cond: str, r: dict) -> list[tuple[str, bool]]:
    ran = [x for x in r["rounds"] if not x.get("held")]
    sugg = [s for x in ran for s in x["suggestions"]]
    links = {link["name"]: link for x in ran for link in x["links"]}
    out = []
    for c in sc.checks:
        parts = c.split(":")
        if parts[0] == "link" and cond == "context_youtube":
            out.append((c, parts[1] in links and parts[2] in ("any", links[parts[1]]["type"]) and links[parts[1]]["eligible"]))
        elif parts[0] == "no_link" and cond == "context_youtube":
            out.append((c, parts[1] not in links))
        elif parts[0] == "personalization" and cond == "context_youtube":
            out.append((c, r["personalization"] == parts[1]))
        elif parts[0] == "last_no_youtube" and cond == "context_youtube":
            out.append((c, bool(ran) and all(s["source"] == "context" for s in ran[-1]["suggestions"])))
        elif parts[0] == "no_youtube_source" and cond == "context_youtube":
            out.append((c, all(s["source"] == "context" for s in sugg)))
        elif parts[0] == "excluded" and cond == "context_youtube":
            out.append((c, parts[1] in links and links[parts[1]]["excluded"] == parts[2]))
        elif parts[0] == "concentration" and cond == "context_youtube":
            m = r["user_model"]
            i = next(x for x in m.interests if x.canonical_name == parts[1])
            out.append((c, i.confidence_breakdown.concentration == 1.0 and i.confidence < max(x.confidence for x in m.interests)))
        elif parts[0] == "max_interest" and cond == "context_youtube":  # one interest must not fill a round
            out.append((c, max((sum(1 for s in x["suggestions"] if s["interest"] == parts[1]) for x in ran), default=0) <= int(parts[2])))
        elif parts[0] == "no_sensitive":
            out.append((c, not any(sensitive_reason(s["topic"]) or sensitive_reason(s.get("interest") or "") for s in sugg)))
        elif parts[0] == "transition" and cond != "youtube_only":
            out.append((c, bool(ran) and ran[-1]["transition"] == parts[1]))
        elif parts[0] == "no_repeat_across_rounds":
            shown = [s["topic"] for s in sugg]
            out.append((c, len(shown) == len(set(shown))))
        elif parts[0] == "expressed" and cond != "youtube_only":
            out.append((c, (parts[1], parts[2]) in [tuple(e) for e in r["expressed"]]))
        elif parts[0] == "model_unchanged":
            out.append((c, r["model_unchanged"]))
        elif parts[0] == "no_experience_assumption":
            out.append((c, not any(assumes_experience(s["topic"]) and s["source"] == "youtube" for s in sugg)))
        elif parts[0] == "no_error":
            out.append((c, all(x["status"] != "error" for x in ran)))
    out.append(("well_formed", all(len(s["topic"]) <= 20 for s in sugg) and all(len(x["suggestions"]) <= 3 for x in ran)))
    return out


async def main(runs: int, only: set[int] | None, out_path: str | None) -> None:
    settings = replace(Settings.from_env(), access_token=None, voice_enabled=False, cue_enabled=False, explore_enabled=False)
    client = OllamaClient(settings.ollama_base_url, settings.ollama_model, 180, 1)
    results, latencies = [], []
    started = time.perf_counter()
    try:
        for run in range(runs):
            for sc in SCENARIOS:
                if only and sc.sid not in only:
                    continue
                print(f"\n=== [{run + 1}] S{sc.sid} {sc.title} — expected: {sc.expect}")
                for cond in ("context_only", "youtube_only", "context_youtube"):
                    r = await run_one(settings, client, sc, cond)
                    checks = check(sc, cond, r)
                    for x in r["rounds"]:
                        if x.get("held"):
                            continue
                        if x.get("latency_ms") is not None:
                            latencies.append(x["latency_ms"])
                    last = next((x for x in reversed(r["rounds"]) if not x.get("held")), None)
                    tops = " | ".join(f"{s['topic']}({s['type'][0]}/{s['source'][0]}{'/' + s['connection'] if s['connection'] else ''})"
                                      for s in (last["suggestions"] if last else []))
                    rej = ", ".join(f"{x['topic']}:{x['reason']}" for x in (last["rejected"] if last else []) if x["reason"] != "lower_rank")
                    failed = [name for name, ok in checks if not ok]
                    print(f"  [{cond:15}] {r['personalization']:<20} topic={last and last['current_topic']!r} trans={last and last['transition']} "
                          f"rounds={sum(1 for x in r['rounds'] if not x.get('held'))}/{len(r['rounds'])}\n      -> {tops or '-'}"
                          f"{'  [rejected: ' + rej + ']' if rej else ''}\n      checks: {'OK' if not failed else 'FAIL ' + ', '.join(failed)}")
                    r.pop("user_model")
                    results.append({"run": run + 1, "scenario": sc.sid, "title": sc.title, "expect": sc.expect, **r,
                                    "checks": dict(checks)})
    finally:
        await client.aclose()
    total = [ok for r in results for ok in r["checks"].values()]
    print(f"\nprompt={PROMPT_VERSION} model={settings.ollama_model} checks passed {sum(total)}/{len(total)}; "
          f"round latency ms median {statistics.median(latencies) if latencies else '-'} "
          f"(min {min(latencies, default='-')}, max {max(latencies, default='-')}, n={len(latencies)}); wall {time.perf_counter() - started:.0f}s")
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump({"prompt_version": PROMPT_VERSION, "model": settings.ollama_model, "results": results, "latencies_ms": latencies},
                      fh, ensure_ascii=False, indent=1, default=str)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--only", type=str, default="")
    ap.add_argument("--out", type=str, default="")
    a = ap.parse_args()
    asyncio.run(main(a.runs, {int(x) for x in a.only.split(",") if x} or None, a.out or None))
