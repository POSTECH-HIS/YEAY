import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.conversation_service import ConversationService
from app.main import create_app
from app.session_store import SessionStore


def make_settings(**overrides) -> Settings:
    # Live Voice off by default in tests: never load a real model or touch backend/data
    defaults = {"max_sessions": 5, "max_turns_per_session": 10, "max_turn_chars": 50, "voice_enabled": False, "diar_enabled": False, "cue_enabled": False, "explore_enabled": False}
    return Settings(**{**defaults, **overrides})


def make_client(settings: Settings | None = None, recommender=None, llm_health=None) -> TestClient:
    settings = settings or make_settings()
    store = SessionStore(settings.max_sessions, settings.session_ttl_s)
    service = ConversationService(store, settings, recommender)
    return TestClient(create_app(settings, service, llm_health), raise_server_exceptions=False)


@pytest.fixture
def client() -> TestClient:
    return make_client()
