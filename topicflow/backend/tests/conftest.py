import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.conversation_service import ConversationService
from app.main import create_app
from app.profile_service import ProfileService
from app.profile_store import ProfileLibrary
from app.session_store import SessionStore


def make_settings(**overrides) -> Settings:
    return Settings(**{"max_sessions": 5, "max_turns_per_session": 10, "max_turn_chars": 50, **overrides})


def make_client(settings: Settings | None = None, recommender=None, llm_health=None, service=None, profiles=None) -> TestClient:
    settings = settings or make_settings()
    if service is None:
        store = SessionStore(settings.max_sessions, settings.session_ttl_s)
        service = ConversationService(store, settings, recommender)
    if profiles is None:
        profiles = ProfileService(ProfileLibrary(settings.profile_dir), None)  # profile features off
    return TestClient(create_app(settings, service, llm_health, profiles), raise_server_exceptions=False)


@pytest.fixture
def client() -> TestClient:
    return make_client()
