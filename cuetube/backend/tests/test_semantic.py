"""Meaning links between the talk and interests (topics/semantic.py, 2026-11-22), with a fake embedder: words map to
fixed directions, so the tests check the linking rules, not the model."""
from datetime import datetime, timezone

import numpy as np
import pytest

from app.chat.schemas import Turn
from app.topics import rationale as twhy
from app.topics import retrieval, semantic
from app.usermodel.schemas import BuildInfo, Interest, UserModel

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)
DIMS = {
    "run": ["러닝", "마라톤", "jog", "5k"],
    "cat": ["고양이", "cat", "kitten"],
    "cook": ["요리", "레시피", "pasta", "bake"],
    "travel": ["여행", "도쿄", "osaka", "trip"],
    "game": ["게임", "rpg", "pokemon"],
    "music": ["음악", "팝", "spotify", "radio"],
    "chat": ["good morning", "see you", "usual", "long day", "만날까요", "지냈어요", "피곤", "맞아요", "nice to meet", "what you mean"],
    "health": ["우울증", "치료", "diagnosis"],
}


class FakeEmbedder:
    def __init__(self):
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        out = []
        for t in texts:
            low = t.lower()
            v = np.full(len(DIMS), 0.05)
            for k, (_, words) in enumerate(DIMS.items()):
                v[k] += sum(w in low for w in words)
            out.append(v / np.linalg.norm(v))
        return np.stack(out)


@pytest.fixture
def fake():
    emb = FakeEmbedder()
    semantic.set_embedder(emb)
    yield emb
    semantic.set_embedder(None)


def _model(extra=()):
    rows = [("러닝 크루", ["마라톤"]), ("고양이 브이로그", ["고양이"]), ("홈쿡 레시피", ["요리"]), ("일본 여행", ["도쿄"]),
            ("판타지 RPG 공략", ["게임"]), ("팝송", ["음악"]), *extra]
    interests = [Interest(interest_id=f"i{k}", canonical_name=n, categories=["hobbies_activities"], related_topics=r,
                          confidence=0.8, inferred_at=NOW, updated_at=NOW) for k, (n, r) in enumerate(rows)]
    return UserModel(created_at=NOW, updated_at=NOW, sources=[], build=BuildInfo(engine="profiler-v1"), interests=interests)


def _turns(*texts):
    return [Turn(speaker="AB"[i % 2], text=t, timestamp=NOW, source="text") for i, t in enumerate(texts)]


def test_a_talk_with_no_shared_word_links_by_meaning(fake):
    links, _ = retrieval.retrieve(_model(), _turns("I jog every morning before work.", "How far do you go?"), None)
    assert [(lk.name, lk.connection_type) for lk in links] == [("러닝 크루", "meaning")]
    assert links[0].matched_terms == [] and links[0].matched_turns and links[0].similarity is not None
    assert links[0].strength == retrieval.STRENGTH["meaning"] < retrieval.STRENGTH["semantic"]


def test_a_word_link_stays_a_word_link_and_each_window_links_one_interest(fake):
    links, _ = retrieval.retrieve(_model(), _turns("저는 마라톤 준비해요.", "My cat sleeps all day."), None)
    kinds = {lk.name: lk.connection_type for lk in links}
    assert kinds["러닝 크루"] == "semantic"  # '마라톤' is a related word: matched as before
    assert kinds.get("고양이 브이로그") == "meaning"
    assert sum(lk.connection_type == "meaning" for lk in links) == 1


def test_small_talk_links_nothing(fake):
    links, _ = retrieval.retrieve(_model(), _turns("Good morning, nice to meet you.", "Not much, just the usual."), None)
    assert links == []


def test_off_without_a_model(fake):
    semantic.set_embedder(None)
    links, _ = retrieval.retrieve(_model(), _turns("I jog every morning before work.", "How far do you go?"), None)
    assert links == []


def test_a_sensitive_interest_is_never_linked_by_meaning(fake):
    model = _model(extra=[("우울증 치료", ["diagnosis"])])
    links, considered = retrieval.retrieve(model, _turns("I got my diagnosis today.", "Oh, how did it go?"), None)
    assert all(lk.name != "우울증 치료" for lk in [*links, *considered])


def test_interest_vectors_are_cached(fake):
    model = _model()
    retrieval.retrieve(model, _turns("I jog every morning.", "Nice."), None)
    first = fake.calls
    retrieval.retrieve(model, _turns("I jog every morning.", "Nice.", "Do you bake?"), None)
    assert fake.calls == first + 3  # windows, interests, small talk: one encode call each (cache hits are inside)


def test_the_embedder_cache_is_bounded():
    class Tiny(semantic.Embedder):
        def __init__(self):  # no model: exercise the cache with a stub session
            import threading
            from collections import OrderedDict
            self._np, self._cache, self._lock, self._inputs = np, OrderedDict(), threading.Lock(), set()

            class Tok:
                def encode_batch(self, texts):
                    return [type("E", (), {"ids": [1, 2], "attention_mask": [1, 1]})() for _ in texts]

            class Sess:
                def run(self, _, feed):
                    return [np.ones((feed["input_ids"].shape[0], 2, 4))]

            self._tok, self._session = Tok(), Sess()

    emb = Tiny()
    old = semantic.CACHE_SIZE
    semantic.CACHE_SIZE = 3
    try:
        emb.encode(["a", "b", "c", "d"])
        assert len(emb._cache) == 3 and emb.encode(["d"]).shape == (1, 4)
    finally:
        semantic.CACHE_SIZE = old


def test_the_reason_prompt_points_at_the_turns_a_meaning_link_is_close_to(fake):
    from types import SimpleNamespace

    from app.chat.schemas import Suggestion
    model = _model()
    turns = _turns("I jog every morning before work.", "How far do you go?")
    links, _ = retrieval.retrieve(model, turns, None)
    link = links[0]
    link.interest_id, link.owner = "A:" + link.interest_id, "A"
    ctx = SimpleNamespace(turns=turns, user_model=SimpleNamespace(interests=[i.model_copy(update={"interest_id": "A:" + i.interest_id}) for i in model.interests]),
                          links=[link], evidence=[], pair_connections=[], trace_id="t")
    s = Suggestion(topic="Morning running routes", type="deepening", id="s1", context_turns=[1], related_interest_ids=[link.interest_id])
    user = twhy.build(ctx, [s])[0][1]["content"]
    assert "발화와 뜻이 가까움 (meaning)" in user and "{T1}" in user


def test_configure_turns_it_on_and_off(monkeypatch):
    semantic.configure(False)
    assert semantic.get_embedder() is None and semantic.status() == "off"
    monkeypatch.setattr(semantic, "model_dir", lambda: None)
    semantic.configure(True)
    assert semantic.get_embedder() is None and semantic.status() == "off"  # not fetched: stays off, no error
