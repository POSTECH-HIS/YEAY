"""Interest Universe data (usermodel/universe.py, GET /api/usermodel/universe): built only from the stored profile;
hidden / rejected interests absent; fixed categories untouched; every cited stored record once with its real play
count; related interests are neighbours; ids and counts only. The map itself is drawn in the browser (territory.ts)."""
import json

from fastapi.testclient import TestClient

from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.main import create_app
from app.profile.service import ProfileService
from app.profile.store import ProfileLibrary
from app.usermodel import universe
from app.usermodel.service import UserModelService
from app.usermodel.store import UserModelStore
from tests.conftest import make_settings
from tests.profiler_support import fake_engine
from tests.universe_support import profile

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _ev(evidence):
    return {e.evidence_id: e for e in evidence}


def test_nodes_keep_their_fixed_category_and_are_deterministic():
    model, evidence = profile("large")
    geo = universe.build(model, _ev(evidence))
    assert geo == universe.build(model, _ev(evidence))
    cat = {i.interest_id: i.categories[0] for i in model.interests}
    assert len(geo["nodes"]) == len(model.interests)
    assert all(n["category"] == cat[n["interest_id"]] for n in geo["nodes"])


def test_hidden_and_rejected_interests_are_not_in_the_universe():
    model, evidence = profile("large")
    ints = list(model.interests)
    ints[3] = ints[3].model_copy(update={"status": "disabled"})
    ints[4] = ints[4].model_copy(update={"validation": "rejected"})
    model = model.model_copy(update={"interests": ints})
    geo = universe.build(model, _ev(evidence))
    ids = {n["interest_id"] for n in geo["nodes"]}
    assert ints[3].interest_id not in ids and ints[4].interest_id not in ids
    assert all(r["interest_id"] in ids for r in geo["records"])
    assert not any(ints[3].interest_id in v or ints[4].interest_id in v for v in geo["neighbours"].values())
    visible_ev = {e for i in ints if i.interest_id in ids for e in i.evidence_ids}
    assert {r["evidence_id"] for r in geo["records"]} <= visible_ev


def test_every_record_once_with_its_real_play_count():
    model, evidence = profile("large")
    by = _ev(evidence)
    geo = universe.build(model, by)
    seen = [r["evidence_id"] for r in geo["records"]]
    assert len(seen) == len(set(seen))  # a record cited by a roll-up and its member appears once
    for r in geo["records"]:
        e = by[r["evidence_id"]]
        assert r["plays"] == e.plays and r["shown"] == min(e.plays, universe.MAX_DOTS_PER_RECORD)
        owner = next(i for i in model.interests if i.interest_id == r["interest_id"])
        assert r["evidence_id"] in owner.evidence_ids
    cited = {e for i in model.interests for e in i.evidence_ids}
    assert set(seen) == cited & set(by)


def test_related_interests_are_neighbours():
    model, evidence = profile("large")
    geo = universe.build(model, _ev(evidence))
    kpop = next(i for i in model.interests if i.canonical_name == "K-pop")
    taste = next(i for i in model.interests if i.canonical_name == "2010년대 걸그룹 노래")
    member = next(i for i in model.interests if i.canonical_name == taste.includes[0])
    assert {kpop.interest_id, taste.interest_id} & set(geo["neighbours"][member.interest_id])


def test_no_names_or_titles_and_the_old_layout_cache_is_removed(tmp_path):
    model, evidence = profile("large")
    (tmp_path / universe.CACHE_FILE).write_text("{}")
    text = json.dumps(universe.build(model, _ev(evidence), tmp_path), ensure_ascii=False)
    assert not (tmp_path / universe.CACHE_FILE).exists()
    for i in model.interests:
        assert f'"{i.canonical_name}"' not in text
    for e in evidence:
        assert e.title not in text
    gone = tmp_path / "deleted"
    universe.build(model, _ev(evidence), gone)
    assert not gone.exists()  # never creates a slot directory


def _app(tmp_path):
    settings = make_settings(profile_dir=tmp_path, access_token=TOKEN)
    lib = ProfileLibrary(tmp_path)
    um = UserModelService(lib, fake_engine())
    app = create_app(settings, ConversationService(SessionStore(5, 600), settings), None,
                     profiles=ProfileService(lib, enabled=True), usermodel=um)
    return TestClient(app), lib


def test_api_serves_the_profile_and_follows_edits(tmp_path):
    client, lib = _app(tmp_path)
    slot = lib.create("A")["id"]
    model, evidence = profile("small")
    UserModelStore(lib.store(slot).dir).save(model, evidence)
    client.post(f"/api/profiles/{slot}/activate", headers=AUTH)
    assert client.get("/api/usermodel/universe").status_code == 401
    r1 = client.get("/api/usermodel/universe", headers=AUTH).json()
    assert r1["algorithm"] == universe.ALGORITHM and r1["nodes"] and r1["records"]
    target = r1["nodes"][0]["interest_id"]
    client.patch(f"/api/usermodel/interests/{target}", json={"status": "disabled"}, headers=AUTH)
    r2 = client.get("/api/usermodel/universe", headers=AUTH).json()
    assert target not in {n["interest_id"] for n in r2["nodes"]} and r2["revision"] > r1["revision"]
    assert client.delete("/api/usermodel", headers=AUTH).status_code in (200, 204)
    assert client.get("/api/usermodel/universe", headers=AUTH).status_code == 404
