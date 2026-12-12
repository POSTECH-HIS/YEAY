"""Common ground by meaning between two profiles (chat/participants.pair_connections "related", topics/semantic.related_pairs).
A fake embedder stands in for the model; the real model is measured by scripts/pair_eval.py."""

import json

import numpy as np
import pytest

from app.chat.participants import PairSource, Participant, pair_connections, pair_state
from app.chat import participants as parts
from app.topics import semantic
from app.usermodel.schemas import Interest, UserModel
from app.chat.schemas import Suggestion
from app.topics import rationale as twhy
from tests.test_common_ground import llm, pair_service, run
from tests.test_rationale import _ctx
from tests.test_topics import NOW, FakeSource

GROUPS = {"outdoor": ["캠핑", "등산"], "money": ["재테크", "주식"], "music": ["k-pop"], "food": ["요리"],
          "tech": ["파이썬"], "beauty": ["메이크업"], "chess": ["바둑"]}


class GroupEmbedder:
    """Texts that name a word of the same group get the same direction."""

    def __init__(self):
        self.texts = 0

    def encode(self, texts):
        self.texts += len(texts)
        out = []
        for t in texts:
            v = np.full(len(GROUPS), 0.05)
            for k, words in enumerate(GROUPS.values()):
                v[k] += sum(w in t.lower() for w in words)
            out.append(v / np.linalg.norm(v))
        return np.stack(out) if out else np.zeros((0, len(GROUPS)))


@pytest.fixture
def emb():
    parts._PAIR_CACHE.clear()
    e = GroupEmbedder()
    semantic.set_embedder(e)
    yield e
    semantic.set_embedder(None)
    parts._PAIR_CACHE.clear()


CATS = {"travel": "lifestyle", "music": "entertainment_media", "food": "cultural", "sports": "hobbies_activities",
        "tech": "learning", "beauty": "lifestyle", "games": "entertainment_media"}


def it(iid, name, cat="sports", confidence=0.8, **kw):
    return Interest(interest_id=iid, canonical_name=name, categories=[CATS[cat]], related_topics=[], confidence=confidence,
                    inferred_at=NOW, updated_at=NOW, **kw)


def model(*interests) -> UserModel:
    return UserModel(created_at=NOW, updated_at=NOW, sources=[], build={}, interests=list(interests))


A = model(it("i_0000000a", "캠핑", "travel"), it("i_0000000b", "K-pop", "music"), it("i_0000000c", "요리", "food"))
B = model(it("i_0000001a", "등산", "sports"), it("i_0000001b", "파이썬", "tech"), it("i_0000001c", "메이크업", "beauty"))
B_UNRELATED = model(it("i_0000002a", "파이썬", "tech"), it("i_0000002b", "메이크업", "beauty"), it("i_0000002c", "바둑", "games"))


def kinds(a, b):
    return {(c["a_name"], c["b_name"]): c["kind"] for c in pair_connections(a, b)}


def test_a_pair_close_in_meaning_is_common_ground_and_marked_as_such(emb):
    conns = pair_connections(A, B)
    rel = [c for c in conns if c["kind"] == "related"]
    assert [(c["a_name"], c["b_name"]) for c in rel] == [("캠핑", "등산")]
    assert rel[0]["bridge"] is None and rel[0]["similarity"] >= semantic.PAIR_MIN_SIMILARITY
    assert rel[0]["strength"] == round(0.8 * 0.5, 3)
    assert pair_state({"A": A, "B": B}, conns) == "shared"


def test_unrelated_profiles_stay_without_common_ground(emb):
    conns = pair_connections(A, B_UNRELATED)
    assert not any(c["kind"] == "related" for c in conns)
    assert pair_state({"A": A, "B": B_UNRELATED}, conns) == "none"


def test_without_the_embedding_model_nothing_changes():
    semantic.set_embedder(None)
    parts._PAIR_CACHE.clear()
    conns = pair_connections(A, B)
    assert not any(c["kind"] == "related" for c in conns) and "similarity" not in json.dumps(conns)
    assert pair_state({"A": A, "B": B}, conns) == "none"


def test_only_usable_interests_are_paired(emb):
    for hike in (it("i_0000001a", "등산", "sports", confidence=0.2),            # capped low, not confirmed
                 it("i_0000001a", "등산", "sports", validation="rejected"),      # "아니에요"
                 it("i_0000001a", "등산", "sports", status="disabled")):         # 숨기기
        b = model(hike, *B.interests[1:])
        assert kinds(A, b).get(("캠핑", "등산")) != "related"


def test_small_profiles_get_no_meaning_pairs(emb):
    a = model(*A.interests[:2])  # two usable interests: nothing to compare a closest one with
    assert "related" not in kinds(a, B).values()


def test_listed_links_win_over_meaning(emb):
    a = model(it("i_0000000a", "여행", "travel"), *A.interests[1:])
    b = model(it("i_0000001a", "러닝", "sports"), *B.interests[1:])
    assert kinds(a, b)[("여행", "러닝")] == "bridge"  # the bridge table entry, with its label


def test_pairs_are_computed_once_per_profile_version(emb):
    pair_connections(A, B)
    used = emb.texts
    for _ in range(3):
        pair_connections(A, B)
    assert emb.texts == used  # cached
    renamed = model(it("i_0000001a", "등산 브이로그", "sports"), *B.interests[1:])
    assert kinds(A, renamed)[("캠핑", "등산 브이로그")] == "related" and emb.texts > used  # a new profile version


def test_related_pairs_rule():
    def unit(rows):
        m = np.array(rows, dtype=float)
        return m / np.linalg.norm(m, axis=1, keepdims=True)

    zero = np.zeros(3)
    a = unit([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]])
    b = unit([[1, 0.1, 0, 0], [0, 0, 0, 1], [0, 0.1, 0, 1]])
    assert semantic.related_pairs(a, b, zero, zero) == [(0, 0, pytest.approx(0.995, abs=0.01))]
    # an interest close to anything (high baseline, e.g. a "how-to" hub) does not pair just by being close
    assert semantic.related_pairs(a, b, np.array([0.97, 0, 0]), np.array([0.97, 0, 0])) == []
    # two of A's interests equally close to one of B's: no clear closest one (runner-up gap)
    a2 = unit([[1, 0, 0, 0], [1, 0.01, 0, 0], [0, 0, 1, 0]])
    assert semantic.related_pairs(a2, unit([[1, 0, 0, 0], [0, 0, 0, 1], [0, 0.1, 0, 1]]), zero, zero) == []
    # closest, but not close in absolute terms
    b3 = unit([[0.3, 0, 0, 1], [0, 0, 0, 1], [0, 0, 0.2, 1]])
    assert semantic.related_pairs(a, b3, zero, zero) == []
    # fewer than PAIR_MIN_INTERESTS on a side
    assert semantic.related_pairs(a[:2], b, zero[:2], zero) == []


def test_prompt_and_reason_say_related_without_naming_the_partners_interest(emb):
    svc, session, fake = pair_service(A, B, llm([("주말 캠핑 준비물", "bridging", [1], "A:i_0000000a")]))
    run(svc, session, [("A", "다음 달에 캠핑 가요."), ("B", "어디로 가세요?"), ("A", "가평 쪽 캠핑장이요.")])
    assert session.recommendation.pair_state == "shared"
    user = fake.requests[0]["messages"][1]["content"]
    block = user[user.index("<user_interests>"): user.index("</user_interests>")]
    item = next(json.loads(line) for line in block.splitlines() if line.startswith("{") and "캠핑" in line)
    assert item["partner"] == {"kind": "related"} and "등산" not in json.dumps(item, ensure_ascii=False)
    card = session.suggestions[0]
    assert card.provenance["verified"]["interest"]["partner_link"]["kind"] == "related"  # operator provenance names it
    assert card.provenance["verified"]["interest"]["partner_link"]["partner_interest"] == "등산"


def test_reason_prompt_says_related_without_naming_the_partners_interest():
    ctx = _ctx()
    ctx.pair_connections = [{"kind": "related", "a": "A:run", "b": "B:run2", "a_name": "러닝 크루", "b_name": "등산", "bridge": None}]
    s = Suggestion(topic="여행지 러닝", type="bridging", id="s1", context_turns=[2, 4], related_interest_ids=["A:run"])
    user = twhy.build(ctx, [s])[0][1]["content"]
    assert "상대(B)에게 같은 관심사는 없음; 상대의 다른 관심사와 이어짐" in user and "등산" not in user


def test_pair_source_state_uses_meaning_pairs(emb):
    src = PairSource({s: Participant(speaker=s, kind="imported", ref=s, label=s, source=FakeSource(m)) for s, m in (("A", A), ("B", B))})
    assert src.state() == "none"  # not computed yet: screens never wait for the model
    src.prepare()
    assert src.state() == "shared"



def test_deleting_profile_data_drops_the_in_memory_caches_of_interest_names(emb, tmp_path):
    # cached meaning pairs and text vectors hold interest names: they go with the profile's data (the data, or the slot)
    from tests.test_recommendation import GOOD, FakeOllama
    from tests.test_shared import AUTH, app_with

    client, lib = app_with(FakeOllama(GOOD), tmp_path, "t" * 32)
    a, b = lib.create("A")["id"], lib.create("B")["id"]
    lib.activate(a)
    for delete in (lambda: client.delete("/api/usermodel", headers=AUTH), lambda: client.delete(f"/api/profiles/{b}", headers=AUTH)):
        parts._PAIR_CACHE[("A:i_0000000a", "캠핑")] = []  # as a computed pair would leave it
        r = delete()
        assert r.status_code in (200, 204), r.text
        assert not parts._PAIR_CACHE
