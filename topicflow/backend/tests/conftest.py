import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.conversation_service import ConversationService
from app.main import create_app
from app.profile_service import ProfileService
from app.profile_store import ProfileLibrary
from app.session_store import SessionStore


def make_settings(**overrides) -> Settings:
    # Live Voice off by default in tests: never load a real model or touch backend/data
    # (profile_dir: a fresh temporary directory, so no test ever reads or writes real profiles)
    defaults = {"profile_dir": Path(tempfile.mkdtemp(prefix="topicflow-test-")), "max_sessions": 5, "max_turns_per_session": 10, "max_turn_chars": 50, "voice_enabled": False, "diar_enabled": False, "cue_enabled": False, "explore_enabled": False}
    return Settings(**{**defaults, **overrides})


def make_client(settings: Settings | None = None, recommender=None, llm_health=None, service=None, profiles=None) -> TestClient:
    settings = settings or make_settings()
    if service is None:
        store = SessionStore(settings.max_sessions, settings.session_ttl_s)
        service = ConversationService(store, settings, recommender)
    if profiles is None:
        profiles = ProfileService(ProfileLibrary(settings.profile_dir), enabled=False)  # profile features off
    return TestClient(create_app(settings, service, llm_health, profiles=profiles), raise_server_exceptions=False)


@pytest.fixture
def client() -> TestClient:
    return make_client()
