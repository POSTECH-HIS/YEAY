import os
import tempfile
from pathlib import Path

# Settings.from_env() (integration tests) must never open the real history database (backend/data/topicflow.db)
os.environ["SESSION_DB_PATH"] = str(Path(tempfile.mkdtemp(prefix="topicflow-test-db-")) / "topicflow.db")

import pytest
from fastapi.testclient import TestClient

from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.config import Settings
from app.main import create_app
from app.profile.service import ProfileService
from app.profile.store import ProfileLibrary


def make_settings(**overrides) -> Settings:
    # Live Voice off by default in tests: never load a real model or touch backend/data
    # (profile_dir: a fresh temporary directory, so no test ever reads or writes real profiles)
    defaults = {"profile_dir": Path(tempfile.mkdtemp(prefix="topicflow-test-")), "max_sessions": 5, "max_turns_per_session": 10, "max_turn_chars": 50, "voice_enabled": False, "diar_enabled": False, "semantic_links": False, "debug": True}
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
