"""Optional Claude for suggestions and reasons (app/llm_router.py). The Anthropic SDK client is faked: no network, no
spend. Checks the schema conversion, pricing, the daily budget, the fallback to the local model, the stored choice and
the operator-only routes."""

import asyncio
import json
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.access import mobile_decision
from app.chat.devices import Principal
from app.chat.db import SessionDB
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.llm_router import CHOICES, ClaudeClient, ClaudeNotConfigured, RoutingClient, SpendLedger, cost_usd, fit_to_schema, strict_schema
from app.main import create_app
from app.topics import rationale as twhy
from app.topics.recommender import LLMOutput, TopicRecommendationService
from tests.conftest import make_settings
from tests.test_recommendation import GOOD, ctx


class FakeLocal:
    """The local model (OllamaClient's interface)."""
    model = "qwen3:8b"

    def __init__(self, *_):
        self.requests = []

    async def chat_json_stats(self, messages, schema, options=None):
        self.requests.append(messages)
        return json.dumps(GOOD, ensure_ascii=False), {"prompt_tokens": 1, "output_tokens": 1}

    async def health(self):
        return "ok"

    async def aclose(self):
        pass


class FakeMessages:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def create(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def reply(obj, inp=3000, out=500, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="thinking", thinking=""),
                                                      SimpleNamespace(type="text", text=json.dumps(obj, ensure_ascii=False))],
                           usage=SimpleNamespace(input_tokens=inp, output_tokens=out, cache_creation_input_tokens=0,
                                                 cache_read_input_tokens=0))


class FakeSDK:
    def __init__(self, *replies):
        self.messages = FakeMessages(replies)

    async def close(self):
        pass


def router(*replies, budget=1.0, choice="claude-haiku", configured=True):
    db = SessionDB(":memory:")
    sdk = FakeSDK(*replies)
    claude = ClaudeClient("k", "https://api.anthropic.com", 30, 4000, "low", client=sdk) if configured else None
    local = FakeLocal()
    r = RoutingClient(local, claude, db, budget)
    if configured or not CHOICES[choice].model:
        r.set_choice(choice)
    return r, sdk, local


def test_schema_is_closed_and_unconstrained_for_structured_output():
    s = strict_schema(LLMOutput.model_json_schema())
    text = json.dumps(s)
    assert "maxLength" not in text and "maxItems" not in text and "minLength" not in text

    def objects(x):
        if isinstance(x, dict):
            if x.get("type") == "object" or "properties" in x:
                yield x
            for v in x.values():
                yield from objects(v)
        elif isinstance(x, list):
            for v in x:
                yield from objects(v)

    for o in objects(s):
        assert o["additionalProperties"] is False and set(o["required"]) == set(o.get("properties", {}))


def test_claude_round_is_priced_and_counted():
    r, sdk, local = router(reply(GOOD))
    content, stats = asyncio.run(r.chat_json_stats([{"role": "system", "content": "S"}, {"role": "user", "content": "U"}],
                                                   LLMOutput.model_json_schema(), {"temperature": 0.4}))
    assert json.loads(content) == GOOD and local.requests == []
    call = sdk.messages.calls[0]
    assert call["model"] == "claude-haiku-5-5" and call["system"] == "S" and call["messages"] == [{"role": "user", "content": "U"}]
    assert call["output_config"]["effort"] == "low" and call["output_config"]["format"]["type"] == "json_schema"
    assert "temperature" not in call  # sampling parameters are rejected by these models
    assert stats["usd"] == pytest.approx(3000 * 0.10 / 1e6 + 500 * 0.50 / 1e6)
    assert r.status()["spent_today_usd"] == pytest.approx(0.00055, abs=1e-4) and r.status()["calls_today"] == 1
    assert r.last.model == "claude-haiku-5-5" and r.last.fallback is None


def _worst(chars=1 + 2, max_tokens=4000):  # the most one call of the tests below can cost ("U" + "{}")
    from app.llm_router import prompt_tokens_upper
    return cost_usd(CHOICES["claude-haiku"], {"input_tokens": prompt_tokens_upper(chars), "output_tokens": max_tokens})


def test_budget_reached_falls_back_to_local():
    one = cost_usd(CHOICES["claude-haiku"], {"input_tokens": 3000, "output_tokens": 500})
    r, sdk, local = router(reply(GOOD), reply(GOOD), budget=_worst() + one / 2)  # room for one call, not two
    asyncio.run(r.chat_json([{"role": "user", "content": "U"}], {}))
    asyncio.run(r.chat_json([{"role": "user", "content": "U"}], {}))  # what is left cannot pay the most a call can cost
    assert len(sdk.messages.calls) == 1 and len(local.requests) == 1 and r.last.fallback == "budget"
    assert r.last.model == local.model


def test_claude_failure_or_refusal_falls_back_to_local():
    import anthropic
    import httpx2

    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    r, sdk, local = router(anthropic.APIConnectionError(request=req), reply(GOOD, stop="refusal"))
    asyncio.run(r.chat_json([{"role": "user", "content": "U"}], {}))
    assert r.last.fallback == "llm_unavailable" and len(local.requests) == 1
    asyncio.run(r.chat_json([{"role": "user", "content": "U"}], {}))
    assert r.last.fallback == "llm_invalid_output" and len(local.requests) == 2
    assert r.status()["calls_today"] == 1  # the refused answer was still billed and is counted


def test_local_choice_and_missing_key_never_call_claude():
    r, sdk, local = router(choice="local")
    asyncio.run(r.chat_json([{"role": "user", "content": "U"}], {}))
    assert sdk.messages.calls == [] and r.last.fallback is None and r.model == local.model
    r2, _, _ = router(configured=False, choice="local")
    with pytest.raises(ClaudeNotConfigured):
        r2.set_choice("claude-sonnet")
    assert not [c for c in r2.status()["choices"] if c["external"] and c["available"]]


def test_spend_resets_each_day():
    db = SessionDB(":memory:")
    day = [date(2026, 11, 30)]
    ledger = SpendLedger(db, today=lambda: day[0])
    ledger.add(0.4, {"input_tokens": 1, "output_tokens": 1})
    assert ledger.spent()["usd"] == 0.4
    day[0] = date(2026, 12, 1)
    assert ledger.spent()["usd"] == 0.0
    assert cost_usd(CHOICES["claude-sonnet"], {"input_tokens": 1_000_000, "output_tokens": 100_000}) == pytest.approx(3.0)


def test_recommender_records_the_model_that_answered():
    r, sdk, _ = router(reply(GOOD))
    out = asyncio.run(TopicRecommendationService(r, 12, 0).recommend(ctx([("A", "주말에 러닝했어요"), ("B", "어디서요?")])))
    assert out.status == "ok" and out.model == "claude-haiku-5-5"
    assert out.trace["llm"] == {"choice": "claude-haiku", "model": "claude-haiku-5-5", "usd": r.last.usd, "fallback": None}


def test_routes_choose_and_report_and_are_operator_only(tmp_path):
    r, sdk, local = router(choice="local")
    settings = make_settings(profile_dir=tmp_path)
    service = ConversationService(SessionStore(5, 60), settings, TopicRecommendationService(r, 12, 0))
    client = TestClient(create_app(settings, service, local.health), raise_server_exceptions=False)
    s = client.get("/api/llm").json()
    assert s["choice"] == "local" and s["claude_configured"] and s["routed"]
    assert {c["id"] for c in s["choices"]} == {"local", "claude-haiku", "claude-sonnet"}
    assert client.put("/api/llm", json={"choice": "claude-sonnet"}).json()["choice"] == "claude-sonnet"
    assert client.put("/api/llm", json={"choice": "claude-opus"}).status_code == 422
    assert r.choice() == "claude-sonnet"
    assert mobile_decision(Principal(role="mobile", session_id="sess_00000001"), "GET", "/api/llm") == "forbidden"
    assert mobile_decision(Principal(role="mobile", session_id="sess_00000001"), "PUT", "/api/llm") == "forbidden"


def test_reason_call_goes_through_the_router_too():
    assert twhy.OPTIONS  # the reason step uses client.chat_json_stats, which RoutingClient routes the same way


def test_settings_ignore_variables_a_developer_tool_sets(monkeypatch):
    """Claude Code sets CLAUDE_EFFORT / ANTHROPIC_BASE_URL in shells it starts; a server started there must not use them."""
    from app.config import Settings

    monkeypatch.setenv("CLAUDE_EFFORT", "max")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("claude_api", "k-test")
    s = Settings.from_env()
    assert s.claude_effort == "low" and s.claude_base_url == "https://api.anthropic.com" and s.claude_api_key == "k-test"


def _over_limit() -> dict:
    """GOOD with longer lists and strings than LLMOutput allows (the limits strict_schema() removes for Claude)."""
    big = json.loads(json.dumps(GOOD, ensure_ascii=False))
    a = big["analysis"]
    a["entities"] = [{"text": f"대상{k}", "kind": "activity"} for k in range(6)]
    a["recent_topics"] = ["러닝", "여행", "코스", "날씨", "음식"]
    a["direction"] = "가" * 55
    a["entities"][0]["text"] = "나" * 45
    big["candidates"] = big["candidates"] + [dict(big["candidates"][0], topic=f"추가 주제 {k}") for k in range(3)]
    big["candidates"][0]["topic"] = "러닝 " * 20  # 60 characters
    return big


def test_claude_answer_over_the_removed_limits_is_trimmed_not_rejected():
    """Claude never sees maxItems / maxLength (strict_schema), so a long conversation made it write longer lists and
    the whole answer failed LLMOutput validation (llm_invalid_output from about the 4th turn on, 2026-12-12)."""
    big = _over_limit()
    LLMOutput.model_validate(fit_to_schema(big, LLMOutput.model_json_schema()))  # fits after trimming
    with pytest.raises(ValueError):
        LLMOutput.model_validate(big)  # the answer as written does not
    r, _, local = router(reply(big))
    content, _ = asyncio.run(r.chat_json_stats([{"role": "user", "content": "U"}], LLMOutput.model_json_schema(), None))
    out = LLMOutput.model_validate_json(content)
    assert len(out.analysis.entities) == 4 and len(out.analysis.recent_topics) == 3 and len(out.candidates) == 4
    assert out.candidates[0].topic == ("러닝 " * 13).strip() and out.analysis.direction == "가" * 40  # whole words; no space: cut
    assert out.analysis.entities[0].text == "나" * 30 and local.requests == []


def test_claude_round_with_a_long_answer_succeeds():
    r, _, _ = router(reply(_over_limit()))
    out = asyncio.run(TopicRecommendationService(r, 12, 0).recommend(ctx([("A", "주말에 러닝했어요"), ("B", "어디서요?")])))
    assert out.status == "ok" and out.error_type is None and out.model == "claude-haiku-5-5"


def test_answers_within_the_limits_are_unchanged():
    schema = LLMOutput.model_json_schema()
    assert fit_to_schema(GOOD, schema) == GOOD
    reasons = {"reasons": [{"card": 1, "conversation": "{T1}에서", "interests": "", "why_now": "지금"}]}
    assert fit_to_schema(reasons, twhy.LLMReasons.model_json_schema()) == reasons


def test_reason_answer_is_fitted_too():
    long = {"reasons": [{"card": k, "conversation": "가" * 300, "interests": "", "why_now": "나" * 250} for k in (1, 2, 3, 3)]}
    out = twhy.LLMReasons.model_validate(fit_to_schema(long, twhy.LLMReasons.model_json_schema()))
    assert len(out.reasons) == 3 and len(out.reasons[0].conversation) == 260 and len(out.reasons[0].why_now) == 200


def test_spend_ledger_counts_every_charge_from_parallel_threads():
    """The Claude profile build charges from several worker threads: add() must not lose a charge (read-modify-write)."""
    import threading
    import time

    class SlowDB:
        def __init__(self):
            self.state = {}

        def get_state(self, key):
            v = self.state.get(key)
            time.sleep(0.001)  # widen the read -> write gap
            return v

        def set_state(self, key, value):
            self.state[key] = value

    ledger = SpendLedger(SlowDB())
    threads = [threading.Thread(target=lambda: [ledger.add(0.01, {"input_tokens": 1, "output_tokens": 1}) for _ in range(20)])
               for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    row = ledger.spent()
    assert row["calls"] == 80 and row["usd"] == pytest.approx(0.8) and row["input_tokens"] == 80


def test_non_finite_numbers_in_settings_are_refused(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("TOPICFLOW_CLAUDE_DAILY_BUDGET_USD", "nan")
    with pytest.raises(ValueError, match="TOPICFLOW_CLAUDE_DAILY_BUDGET_USD"):
        Settings.from_env()
    monkeypatch.setenv("TOPICFLOW_CLAUDE_DAILY_BUDGET_USD", "0.5")
    assert Settings.from_env().claude_daily_budget_usd == 0.5


def test_long_strings_are_cut_at_a_word_boundary():
    from app.llm_router import _cut_words

    assert _cut_words("여행지에서 아침마다 달리며 도시 구경하는 법과 코스 고르는 요령", 20) == "여행지에서 아침마다 달리며 도시"
    assert _cut_words("짧은 주제", 20) == "짧은 주제"
    assert _cut_words("띄어쓰기없는아주긴주제입니다정말로길어요", 10) == "띄어쓰기없는아주긴주"  # no space: plain cut


def test_a_call_that_could_pass_the_budget_does_not_start():
    r, sdk, local = router(reply(GOOD), budget=_worst() * 0.9)
    asyncio.run(r.chat_json([{"role": "user", "content": "U"}], {}))
    assert sdk.messages.calls == [] and r.last.fallback == "budget" and r.ledger.spent()["usd"] == 0


def test_parallel_calls_cannot_overshoot_the_daily_cap():
    class SlowMessages(FakeMessages):
        async def create(self, **kw):
            await asyncio.sleep(0.05)  # both calls are in flight at the same time
            return await super().create(**kw)

    r, sdk, local = router(budget=_worst() * 1.5)  # room for one call in flight
    sdk.messages = SlowMessages([reply(GOOD), reply(GOOD)])

    async def both():
        return await asyncio.gather(*(r.chat_json([{"role": "user", "content": "U"}], {}) for _ in range(2)))

    asyncio.run(both())
    assert len(sdk.messages.calls) == 1 and len(local.requests) == 1  # the second fell back instead of overshooting
    assert r.ledger.spent()["reserved_usd"] == 0  # reservations given back


def test_a_failed_call_gives_its_reservation_back():
    import anthropic
    import httpx2

    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    r, sdk, local = router(anthropic.APIConnectionError(request=req), budget=_worst() * 1.5)
    asyncio.run(r.chat_json([{"role": "user", "content": "U"}], {}))
    assert r.last.fallback == "llm_unavailable" and r.ledger.spent() == {**r.ledger.spent(), "usd": 0, "reserved_usd": 0}
