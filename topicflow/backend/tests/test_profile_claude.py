"""Optional Claude for the interest-profile build (profiler/claude_llm.py, router profile_choice, ProfileEngine).
The Anthropic SDK client is faked: no network, no spend."""

import threading
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.llm_router import CHOICES, ClaudeNotConfigured
from app.main import create_app
from app.profiler.claude_llm import ClaudeBudgetExceeded, ClaudeInterestLLM
from app.profiler.llm import Cancelled, InvalidOutput, LLMUnavailable, OllamaInterestLLM, OutputCapped
from app.topics.recommender import TopicRecommendationService
from app.usermodel.service import ProfileEngine, _error_code
from tests.conftest import make_settings
from tests.test_llm_router import reply, router


class Pick(BaseModel):
    reason: str
    name: str


class SyncMessages:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def client(*replies):
    return SimpleNamespace(messages=SyncMessages(*replies))


def test_answers_are_parsed_priced_and_counted():
    charged = []
    sdk = client(reply({"reason": "러닝 영상이 많음", "name": "러닝"}, inp=2000, out=300))
    llm = ClaudeInterestLLM(sdk, "claude-haiku-5-5", charge=lambda u: charged.append(u) or 0.01)
    out = llm.infer("sys", "user", Pick)
    assert out == Pick(reason="러닝 영상이 많음", name="러닝")
    call = sdk.messages.calls[0]
    assert call["model"] == "claude-haiku-5-5" and call["system"] == "sys"
    assert call["messages"] == [{"role": "user", "content": "user"}]
    fmt = call["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"]["additionalProperties"] is False
    assert charged[0]["input_tokens"] == 2000 and llm.calls == 1 and llm.usd == pytest.approx(0.01)
    assert llm.usage["Pick"]["output_tokens"] == 300
    assert llm.cache_id == "claude-haiku-5-5" and llm.concurrency > 1


def test_failures_map_to_the_pipelines_errors():
    ok = {"reason": "r", "name": "n"}
    assert isinstance(_raises(client(reply(ok, stop="max_tokens"))), OutputCapped)
    assert isinstance(_raises(client(reply(ok, stop="refusal"))), InvalidOutput)
    assert isinstance(_raises(client(reply({"reason": "r"}))), InvalidOutput)  # does not fit the schema
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.APIConnectionError(request=req)
    exc = _raises(client(err))
    assert isinstance(exc, LLMUnavailable) and str(exc).startswith("claude") and _error_code(exc) == "claude_unavailable"


def test_budget_stops_the_build_instead_of_switching_models():
    sdk = client()
    llm = ClaudeInterestLLM(sdk, "claude-haiku-5-5", over_budget=lambda: True)
    with pytest.raises(ClaudeBudgetExceeded) as e:
        llm.infer("s", "u", Pick)
    assert sdk.messages.calls == [] and _error_code(e.value) == "claude_budget"


def test_cancel_is_checked_before_a_call():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        ClaudeInterestLLM(client(), "claude-haiku-5-5", cancel=cancel).infer("s", "u", Pick)


def _raises(sdk):
    with pytest.raises(Exception) as e:
        ClaudeInterestLLM(sdk, "claude-haiku-5-5").infer("s", "u", Pick)
    return e.value


def test_profile_choice_is_separate_and_local_by_default():
    r, _, _ = router(choice="claude-sonnet")
    assert r.profile_choice() == "local" and r.profile_model() is None
    r.set_profile_choice("claude-haiku")
    assert r.profile_model() == "claude-haiku-5-5" and r.choice() == "claude-sonnet"
    assert r.status()["profile_choice"] == "claude-haiku"
    usd = r.charge_model("claude-haiku-5-5", {"input_tokens": 1_000_000, "output_tokens": 0})
    assert usd == pytest.approx(CHOICES["claude-haiku"].price_in) and r.ledger.spent()["calls"] == 1
    unconfigured, _, _ = router(choice="local", configured=False)
    with pytest.raises(ClaudeNotConfigured):
        unconfigured.set_profile_choice("claude-haiku")


def test_engine_builds_with_the_chosen_model():
    made = []
    engine = ProfileEngine(base_url="http://127.0.0.1:11434", model="qwen3:8b")
    cancel = threading.Event()
    assert isinstance(engine.llm(cancel), OllamaInterestLLM) and engine.current_model() == "qwen3:8b"
    choice = {"m": "claude-haiku-5-5"}
    engine.external_model = lambda: choice["m"]
    engine.external_factory = lambda model, c, a: made.append(model) or ClaudeInterestLLM(client(), model, cancel=c)
    assert isinstance(engine.llm(cancel), ClaudeInterestLLM) and made == ["claude-haiku-5-5"]
    assert engine.current_model() == "claude-haiku-5-5"
    choice["m"] = None
    assert isinstance(engine.llm(cancel), OllamaInterestLLM)


def test_route_sets_the_profile_choice(tmp_path):
    r, _, local = router(choice="local")
    settings = make_settings(profile_dir=tmp_path)
    service = ConversationService(SessionStore(5, 60), settings, TopicRecommendationService(r, 12, 0))
    api = TestClient(create_app(settings, service, local.health), raise_server_exceptions=False)
    s = api.put("/api/llm", json={"profile_choice": "claude-sonnet"}).json()
    assert s["profile_choice"] == "claude-sonnet" and s["choice"] == "local"
    assert api.put("/api/llm", json={"profile_choice": "gpt"}).status_code == 422


def test_parallel_build_calls_reserve_budget_before_they_start():
    from app.chat.db import SessionDB
    from app.llm_router import SpendLedger

    ledger = SpendLedger(SessionDB(":memory:"))
    held = []

    def reserve(chars, max_tokens):
        usd = 0.02
        if ledger.reserve(usd, 0.03):  # room for one call in flight
            held.append(usd)
            return usd
        return None

    sdk = client(reply({"reason": "r", "name": "러닝"}))
    first = ClaudeInterestLLM(sdk, "claude-haiku-5-5", reserve=reserve, release=ledger.release, charge=lambda u: 0.0)
    ledger.reserve(0.02, 0.03)  # another call of the build is in flight
    with pytest.raises(ClaudeBudgetExceeded):
        first.infer("s", "u", Pick)
    assert sdk.messages.calls == []
    ledger.release(0.02)
    assert first.infer("s", "u", Pick).name == "러닝" and ledger.spent()["reserved_usd"] == 0


def test_profile_build_answers_have_their_own_cap(tmp_path, monkeypatch):
    from app.config import Settings
    from app.profile.store import ProfileLibrary
    from app.usermodel.service import UserModelService

    monkeypatch.setenv("TOPICFLOW_CLAUDE_PROFILE_MAX_TOKENS", "100")
    with pytest.raises(ValueError, match="TOPICFLOW_CLAUDE_PROFILE_MAX_TOKENS"):
        Settings.from_env()
    monkeypatch.setenv("TOPICFLOW_CLAUDE_PROFILE_MAX_TOKENS", "6000")
    assert Settings.from_env().claude_profile_max_tokens == 6000
    monkeypatch.delenv("TOPICFLOW_CLAUDE_PROFILE_MAX_TOKENS")
    assert Settings.from_env().claude_profile_max_tokens == 8192

    r, _, local = router(choice="local")
    settings = make_settings(profile_dir=tmp_path, claude_api_key="k", claude_profile_max_tokens=6000, claude_max_tokens=4000)
    engine = ProfileEngine(base_url="http://127.0.0.1:11434", model="qwen3:8b")
    um = UserModelService(ProfileLibrary(tmp_path), engine)
    service = ConversationService(SessionStore(5, 60), settings, TopicRecommendationService(r, 12, 0))
    create_app(settings, service, local.health, usermodel=um)
    made = engine.external_factory("claude-haiku-5-5", threading.Event(), None)
    assert made.max_tokens == 6000  # not the suggestion cap, not a fixed 16,000
