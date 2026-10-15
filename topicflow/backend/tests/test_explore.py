"""Social Cue Representation Explorer tests (Ollama mocked with httpx.MockTransport; no GPU, no network).

These check structure and safety: parsing, future-turn isolation, grounding/validation rules, caching, API access
rules and isolation from the production Cue Engine. Whether representations are faithful or useful is judged by
researchers looking at real-model output (see README / docs/EVALUATION.md), not by these tests.
"""

import asyncio
import json
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from app.conversation_service import ConversationService
from app.cue.engine import CueEngine, CueTiming
from app.explore.schemas import SuggestionIn
from app.explore.script import ScriptError, parse_script
from app.explore.service import ExploreService, fidelity, ungrounded_icons
from app.main import create_app
from app.ollama_client import OllamaClient
from app.session_store import SessionStore
from tests.conftest import make_settings

SCRIPT = """# 테스트용 가상 대화
A: 안녕하세요. 많이 기다리셨어요?
B: 아니요, 방금 왔어요. 여기 분위기 좋네요.
A: 쉬는 날에는 보통 뭐 하세요?
B: 요즘은 러닝해요. 지난달에 부산 바다 보면서 뛰었어요.
B：그런데 미래 발화는 모델이 보면 안 돼요.
"""


class FakeOllama:
    """Scripted /api/chat responses chosen by the requested schema; records every request."""

    def __init__(self, suggestions=None, representations=None):
        self.suggestions = suggestions if suggestions is not None else []
        self.representations = representations or []
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        props = body["format"].get("properties", {})
        script = self.suggestions if "suggestions" in props else self.representations
        item = script.pop(0) if script else {"suggestions": []}
        content = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        return httpx.Response(200, json={"message": {"content": content}, "eval_count": 20, "prompt_eval_count": 300})

    def service(self) -> ExploreService:
        return ExploreService(OllamaClient("http://o.test", "fake-qwen", 5, 1, transport=httpx.MockTransport(self.handler)))


def candidate(action="상대가 말한 부산 러닝 경험에 관심을 보이며 더 물어본다.", category="follow_up_question", terms=("부산", "러닝"), ev=("t4",)):
    return {"action": action, "category": category, "key_terms": list(terms), "evidence_utterance_ids": list(ev), "rationale": "상대가 경험을 꺼냄"}


def reps(**over):
    r = {
        "keyword": "부산 러닝", "short_text": "부산에서 뛴 경험 묻기", "full_sentence": "상대가 부산 바다에서 뛰었던 경험을 물어보세요.",
        "icon": {"icons": ["question", "running", "sea"], "label": "부산 러닝", "limitation": ""},
        "diagram": {"applicable": True, "nodes": [{"id": "u", "label": "나", "role": "user"}, {"id": "c", "label": "부산 러닝", "role": "concept"},
                                                   {"id": "p", "label": "상대", "role": "partner"}],
                    "edges": [{"source": "u", "target": "c", "label": "질문"}, {"source": "p", "target": "c", "label": "경험"}], "limitation": ""},
        "pictorial": {"applicable": True, "actor": "user", "bubble": "question", "icons": ["running", "sea"], "mood": "curious", "limitation": ""},
    }
    r.update(over)
    return r


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- 1-2: script loading and parsing


def test_parse_labels_ids_comments_and_consecutive_turns():
    s = parse_script(SCRIPT, "t")
    assert [(t.id, t.speaker) for t in s.turns] == [("t1", "A"), ("t2", "B"), ("t3", "A"), ("t4", "B"), ("t5", "B")]  # full-width colon ok
    assert s.turns[3].text.startswith("요즘은 러닝해요") and s.errors == []
    assert len(s.id) == 16 and parse_script(SCRIPT, "other").id == s.id  # id depends on content only


def test_parse_reports_bad_lines_instead_of_guessing():
    s = parse_script("A: 안녕\n이건 라벨이 없음\nC: 세 번째 사람\nB: 네\n", "t")
    assert [t.text for t in s.turns] == ["안녕", "네"]
    assert s.errors == ["line 2: no 'A:' / 'B:' speaker label", "line 3: no 'A:' / 'B:' speaker label"]
    with pytest.raises(ScriptError):
        parse_script("그냥 텍스트\n", "t")


# ---------------------------------------------------------------- 3-4: replay and future-turn isolation


def test_model_never_sees_turns_after_the_selected_one():
    fake = FakeOllama(suggestions=[{"suggestions": [candidate()]}])
    svc = fake.service()
    script = parse_script(SCRIPT)
    res = run(svc.suggest(script, 4, "A"))
    sent = json.dumps(fake.requests, ensure_ascii=False)
    assert "미래 발화" not in sent and "부산 바다" in sent
    assert res["context_ids"] == ["t1", "t2", "t3", "t4"] and script.upto(2)[-1].id == "t2"


# ---------------------------------------------------------------- 5: candidate generation and grounding


def test_candidates_are_validated_against_the_visible_context():
    fake = FakeOllama(suggestions=[
        {"suggestions": [
            candidate(),
            candidate(action="상대가 말한 미래 이야기를 더 묻는다.", ev=("t5",)),  # cites a turn after the selected one
            candidate(action="상대의 여행 중 오르막길 걷기 경험을 묻는다.", terms=("오르막길",), ev=("t2",)),  # nobody said that
        ]},
        {"suggestions": [candidate(), candidate()]},  # the same action twice
    ])
    svc, script = fake.service(), parse_script(SCRIPT)
    res = run(svc.suggest(script, 4, "A"))
    assert [c["id"] for c in res["candidates"]] == ["s1"] and res["status"] == "ok"
    assert [d["reason"] for d in res["dropped"]] == ["evidence_not_in_visible_context", "key_terms_not_in_conversation"]
    dup = run(svc.suggest(script, 4, "B"))
    assert [c["id"] for c in dup["candidates"]] == ["s1"] and [d["reason"] for d in dup["dropped"]] == ["foreign_script_or_duplicate"]


def test_schema_caps_candidates_at_three():
    fake = FakeOllama(suggestions=[{"suggestions": [candidate()] * 4}, {"suggestions": [candidate()] * 4}])
    res = run(fake.service().suggest(parse_script(SCRIPT), 4, "A"))
    assert (res["status"], res["error"]) == ("error", "llm_invalid_output")  # rejected (and retried once), not truncated


def test_no_grounded_suggestion_is_a_valid_outcome_and_errors_are_reported():
    assert run(FakeOllama(suggestions=[{"suggestions": []}]).service().suggest(parse_script(SCRIPT), 2, "A"))["status"] == "none"
    broken = FakeOllama(suggestions=["not json", "still not json"])
    res = run(broken.service().suggest(parse_script(SCRIPT), 2, "A"))
    assert (res["status"], res["error"], res["candidates"]) == ("error", "llm_invalid_output", [])


# ---------------------------------------------------------------- 7-9: one suggestion -> every format, validation, limitations


def test_one_selected_suggestion_is_represented_in_every_format_with_checks():
    fake = FakeOllama(representations=[reps()])
    res = run(fake.service().represent(parse_script(SCRIPT), 4, "A", SuggestionIn(**candidate())))
    r = res["representations"]
    assert set(r) == {"keyword", "short_text", "full_sentence", "icon_only", "icon_label", "diagram", "pictorial"}
    assert all(r[k]["status"] == "ok" for k in r)
    assert res["suggestion"]["action"] == candidate()["action"]  # every format carries the same suggestion
    assert r["keyword"]["topic_kept"] is True and r["full_sentence"]["action_kept"] is True
    assert r["icon_only"]["action_kept"] is True and r["icon_only"]["warnings"] == []
    assert r["diagram"]["complexity"] == {"nodes": 3, "edges": 2, "chars": len("나부산러닝상대질문경험")}
    prompt = json.dumps(fake.requests[0], ensure_ascii=False)
    assert "미래 발화" not in prompt and candidate()["action"] in prompt


def test_invalid_or_unfaithful_formats_are_reported_not_rewritten():
    bad = reps(
        keyword="부산에서 러닝한 경험을 물어보세요",  # a sentence, not a 1-3 word cue
        short_text="부산 러닝에 대해 물어보세요.",  # sentence ending
        full_sentence="~를 물어보세요",  # copied template placeholder
        icon={"icons": ["pet", "running"], "label": "", "limitation": "질문이라는 행동은 아이콘으로 전달되지 않음"},
        diagram={"applicable": False, "nodes": [], "edges": [], "limitation": "공감은 개념 관계도로 나타내기 어려움"},
        pictorial={"applicable": True, "actor": "user", "bubble": "question", "icons": ["spicy"], "mood": "curious", "limitation": ""},
    )
    r = run(FakeOllama(representations=[bad]).service().represent(parse_script(SCRIPT), 4, "A", SuggestionIn(**candidate())))["representations"]
    assert (r["keyword"]["status"], r["keyword"]["error"]) == ("invalid", "keyword_not_1_to_3_word_phrase")
    assert r["keyword"]["text"] == "부산에서 러닝한 경험을 물어보세요"  # kept as produced, never truncated
    assert r["short_text"]["error"] == "short_text_is_a_sentence"
    assert r["full_sentence"]["error"] == "template_placeholder"
    assert r["icon_label"]["status"] == "not_provided"
    assert any("pet" in w for w in r["icon_only"]["warnings"]) and r["icon_only"]["model_limitation"].startswith("질문")
    assert r["diagram"] == {"status": "not_applicable", "model_limitation": "공감은 개념 관계도로 나타내기 어려움",
                            "topic_kept": None, "action_kept": None, "warnings": []}
    assert any("spicy" in w for w in r["pictorial"]["warnings"])


def test_copied_utterances_and_lines_to_the_partner_are_flagged():
    r = run(FakeOllama(representations=[reps(short_text="방금 왔어요 여기 분위기", full_sentence="부산 바다는 어땠어요?")]).service().represent(
        parse_script(SCRIPT), 4, "A", SuggestionIn(**candidate())))["representations"]
    assert any("베낌" in w for w in r["short_text"]["warnings"])
    assert any("대사" in w for w in r["full_sentence"]["warnings"])


def test_diagram_structure_is_validated():
    broken = reps(diagram={"applicable": True, "nodes": [{"id": "a", "label": "나", "role": "user"}], "edges": [{"source": "a", "target": "zz", "label": ""}], "limitation": ""})
    r = run(FakeOllama(representations=[broken]).service().represent(parse_script(SCRIPT), 4, "A", SuggestionIn(**candidate())))["representations"]
    assert (r["diagram"]["status"], r["diagram"]["error"]) == ("invalid", "diagram_needs_2_to_5_unique_nodes")


def test_suggestion_citing_future_turns_is_rejected():
    with pytest.raises(ValueError):
        run(FakeOllama().service().represent(parse_script(SCRIPT), 3, "A", SuggestionIn(**candidate(ev=("t4",)))))


def test_results_are_cached_per_script_turn_speaker_and_suggestion():
    fake = FakeOllama(suggestions=[{"suggestions": [candidate()]}, {"suggestions": [candidate()]}], representations=[reps(), reps()])
    svc, script = fake.service(), parse_script(SCRIPT)
    first = run(svc.suggest(script, 4, "A"))
    again = run(svc.suggest(script, 4, "A"))
    assert again["cached"] is True and again["candidates"] == first["candidates"] and svc.calls == 1
    run(svc.suggest(script, 4, "B"))  # other perspective -> new call
    run(svc.represent(script, 4, "A", SuggestionIn(**candidate())))
    run(svc.represent(script, 4, "A", SuggestionIn(**candidate())))
    assert svc.calls == 3


def test_fidelity_heuristics():
    assert fidelity("follow_up_question", ["부산 러닝"], text="부산에서 뛴 경험을 물어보세요") == {"topic_kept": True, "action_kept": True, "warnings": []}
    f = fidelity("empathetic_acknowledgment", ["혼자 식당"], icons=["food"])
    assert f["topic_kept"] is True and f["action_kept"] is False
    assert ungrounded_icons(["food", "pet", "question", "people"], "혼자 식당에 갔어요") == ["pet"]


# ---------------------------------------------------------------- API: loading, access rules, isolation from the Cue Engine


def make_client(tmp_path, fake: FakeOllama, cue: CueEngine | None = None):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "date.txt").write_text(SCRIPT, encoding="utf-8")
    (tmp_path / "secret.txt").write_text("A: 밖에 있는 파일\n", encoding="utf-8")
    os.symlink(tmp_path / "secret.txt", tmp_path / "scripts" / "link.txt")
    settings = make_settings(explore_enabled=True, explore_script_dir=tmp_path / "scripts")
    app = create_app(settings, ConversationService(SessionStore(5, 60), settings), None, cue=cue, explore=fake.service())
    return TestClient(app)


def test_api_loads_scripts_safely_and_enforces_turn_and_origin_rules(tmp_path):
    fake = FakeOllama(suggestions=[{"suggestions": [candidate()]}], representations=[reps()])
    with make_client(tmp_path, fake) as client:
        assert [s["name"] for s in client.get("/api/explore/scripts").json()] == ["date.txt", "link.txt"]
        script = client.get("/api/explore/scripts/date.txt").json()
        assert len(script["turns"]) == 5
        assert client.get("/api/explore/scripts/link.txt").status_code == 404  # symlink out of the directory
        for bad in ("..%2Fsecret.txt", "secret", "%2Fetc%2Fpasswd"):
            assert client.get(f"/api/explore/scripts/{bad}").status_code in (404, 422)
        pasted = client.post("/api/explore/parse", json={"text": "A: 안녕\nB: 반가워요\n"}).json()
        assert pasted["turns"][1]["speaker"] == "B"
        assert client.post("/api/explore/parse", json={"text": "A: x"}, headers={"origin": "http://evil.example"}).status_code == 403
        body = {"script": script["id"], "turn": 4, "assisted_speaker": "A"}
        res = client.post("/api/explore/suggestions", json=body).json()
        assert res["candidates"][0]["key_terms"] == ["부산", "러닝"]
        assert client.post("/api/explore/suggestions", json=body | {"turn": 9}).status_code == 422
        assert client.post("/api/explore/suggestions", json=body | {"script": "0" * 16}).status_code == 404
        rep = client.post("/api/explore/representations", json=body | {"suggestion": res["candidates"][0]}).json()
        assert rep["representations"]["keyword"]["text"] == "부산 러닝"
        future = res["candidates"][0] | {"evidence_utterance_ids": ["t5"]}
        assert client.post("/api/explore/representations", json=body | {"suggestion": future}).status_code == 422
        assert client.get("/api/explore/status").json()["available"] is True


def test_exploration_does_not_touch_the_cue_engine(tmp_path):
    engine = CueEngine(None, CueTiming())
    fake = FakeOllama(suggestions=[{"suggestions": [candidate()]}], representations=[reps()])
    with make_client(tmp_path, fake, cue=engine) as client:
        sid = client.get("/api/explore/scripts/date.txt").json()["id"]
        res = client.post("/api/explore/suggestions", json={"script": sid, "turn": 4}).json()
        client.post("/api/explore/representations", json={"script": sid, "turn": 4, "suggestion": res["candidates"][0]})
    assert engine.sessions == {}  # no cue session, so no production cue decisions or statistics


def test_explorer_disabled_keeps_everything_else_working():
    settings = make_settings(explore_enabled=False)
    with TestClient(create_app(settings, ConversationService(SessionStore(5, 60), settings), None)) as client:
        assert client.get("/api/explore/status").json()["available"] is False
        assert client.post("/api/explore/suggestions", json={"script": "0" * 16, "turn": 1}).status_code in (404, 409)
        assert client.post("/api/sessions").status_code == 201
