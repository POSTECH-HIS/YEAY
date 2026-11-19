"""Interest Universe (usermodel/universe.py, GET /api/usermodel/universe): deterministic, cached per revision, built
only from the stored profile; hidden / rejected interests absent; fixed categories untouched; every dot is a real
recorded play of a stored record (each record drawn once); regions never overlap; no names or titles in the cache."""
import json
import time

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


def _inside(pt, ring) -> bool:
    x, y = pt
    inside = False
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


def test_layout_is_deterministic_and_keeps_the_fixed_categories():
    model, evidence = profile("large")
    a, cached_a = universe.build(model, _ev(evidence), None)
    b, _ = universe.build(model, _ev(evidence), None)
    assert not cached_a and json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    cat = {i.interest_id: i.categories[0] for i in model.interests}
    assert {n["interest_id"] for n in a["nodes"]} == set(cat)
    assert all(n["category"] == cat[n["interest_id"]] for n in a["nodes"])  # never reassigned by the layout
    assert set(a["regions"]) == {"hobbies_activities", "entertainment_media", "cultural"}  # no region for empty ones


def test_hidden_and_rejected_interests_are_not_in_the_universe():
    model, evidence = profile("large")
    ints = list(model.interests)
    ints[3] = ints[3].model_copy(update={"status": "disabled"})
    ints[4] = ints[4].model_copy(update={"validation": "rejected"})
    model = model.model_copy(update={"interests": ints})
    geo, _ = universe.build(model, _ev(evidence), None)
    ids = {n["interest_id"] for n in geo["nodes"]}
    assert ints[3].interest_id not in ids and ints[4].interest_id not in ids
    assert all(r["interest_id"] in ids for r in geo["records"])
    assert not any(ints[3].interest_id in v or ints[4].interest_id in v for v in geo["neighbours"].values())
    # their own records are not drawn either (unless a visible interest cites the same record)
    visible_ev = {e for i in ints if i.interest_id in ids for e in i.evidence_ids}
    assert {r["evidence_id"] for r in geo["records"]} <= visible_ev


def test_every_dot_is_a_recorded_play_of_a_stored_record_drawn_once():
    model, evidence = profile("large")
    by = _ev(evidence)
    geo, _ = universe.build(model, by, None)
    seen = [r["evidence_id"] for r in geo["records"]]
    assert len(seen) == len(set(seen))  # a record cited by a roll-up and its member is drawn once
    for r in geo["records"]:
        e = by[r["evidence_id"]]
        assert r["plays"] == e.plays and len(r["dots"]) == min(e.plays, universe.MAX_DOTS_PER_RECORD)
        assert r["evidence_id"] in next(i for i in model.interests if i.interest_id == r["interest_id"]).evidence_ids
    cited = {e for i in model.interests for e in i.evidence_ids}
    assert set(seen) == cited & set(by)  # every cited stored record appears, nothing else


def test_nodes_sit_in_their_own_region_and_regions_do_not_overlap():
    for size in ("small", "large"):
        model, evidence = profile(size)
        geo, _ = universe.build(model, _ev(evidence), None)
        for n in geo["nodes"]:
            mine = any(_inside((n["x"], n["y"]), ring) for ring in geo["regions"][n["category"]])
            others = [c for c, rings in geo["regions"].items() if c != n["category"] and any(_inside((n["x"], n["y"]), r) for r in rings)]
            assert mine and not others, (size, n["category"], others)


def test_related_interests_are_neighbours():
    model, evidence = profile("large")
    geo, _ = universe.build(model, _ev(evidence), None)
    kpop = next(i for i in model.interests if i.canonical_name == "K-pop")
    taste = next(i for i in model.interests if i.canonical_name == "2010년대 걸그룹 노래")
    # a member of both roll-ups lists them among its nearest interests
    member = next(i for i in model.interests if i.canonical_name == taste.includes[0])
    assert {kpop.interest_id, taste.interest_id} & set(geo["neighbours"][member.interest_id])


def test_cache_per_revision_warm_start_and_no_names_in_the_file(tmp_path):
    model, evidence = profile("large")
    by = _ev(evidence)
    t0 = time.perf_counter()
    first, cached = universe.build(model, by, tmp_path)
    cold_ms = (time.perf_counter() - t0) * 1000
    assert not cached and cold_ms < 3000
    again, cached = universe.build(model, by, tmp_path)
    assert cached and again == first
    text = (tmp_path / universe.CACHE_FILE).read_text(encoding="utf-8")
    assert oct((tmp_path / universe.CACHE_FILE).stat().st_mode & 0o777) == "0o600"
    for i in model.interests:
        assert i.canonical_name not in text
    for e in evidence:
        assert e.title not in text
    # a new revision (one interest confirmed): recomputed, starting from the previous layout -> little movement
    ints = list(model.interests)
    ints[0] = ints[0].model_copy(update={"validation": "confirmed"})
    m2 = model.model_copy(update={"interests": ints, "revision": model.revision + 1})
    second, cached = universe.build(m2, by, tmp_path)
    assert not cached
    before = {n["interest_id"]: (n["x"], n["y"]) for n in first["nodes"]}
    moved = [((n["x"] - before[n["interest_id"]][0]) ** 2 + (n["y"] - before[n["interest_id"]][1]) ** 2) ** 0.5 for n in second["nodes"]]
    span = max(n["x"] for n in first["nodes"]) - min(n["x"] for n in first["nodes"])
    assert sorted(moved)[len(moved) // 2] < 0.05 * span  # median movement under 5 % of the map
    # never recreates a deleted slot directory
    gone = tmp_path / "deleted"
    universe.build(m2, by, gone)
    assert not gone.exists()


def _app(tmp_path):
    settings = make_settings(profile_dir=tmp_path, access_token=TOKEN)
    lib = ProfileLibrary(tmp_path)
    um = UserModelService(lib, fake_engine())
    app = create_app(settings, ConversationService(SessionStore(5, 600), settings), None,
                     profiles=ProfileService(lib, enabled=True), usermodel=um)
    return TestClient(app), lib


def test_api_serves_cached_geometry_and_deletion_removes_it(tmp_path):
    client, lib = _app(tmp_path)
    slot = lib.create("A")["id"]
    model, evidence = profile("small")
    UserModelStore(lib.store(slot).dir).save(model, evidence)
    client.post(f"/api/profiles/{slot}/activate", headers=AUTH)
    assert client.get("/api/usermodel/universe").status_code == 401
    r1 = client.get("/api/usermodel/universe", headers=AUTH).json()
    r2 = client.get("/api/usermodel/universe", headers=AUTH).json()
    assert not r1["from_cache"] and r2["from_cache"] and r1["nodes"] == r2["nodes"] and r1["algorithm"] == universe.ALGORITHM
    cache = lib.store(slot).dir / universe.CACHE_FILE
    assert cache.is_file()
    # hiding an interest: a new revision, the interest leaves the universe
    target = r1["nodes"][0]["interest_id"]
    client.patch(f"/api/usermodel/interests/{target}", json={"status": "disabled"}, headers=AUTH)
    r3 = client.get("/api/usermodel/universe", headers=AUTH).json()
    assert target not in {n["interest_id"] for n in r3["nodes"]} and r3["revision"] > r1["revision"]
    # "데이터 삭제" removes the cache with the rest of the profile data
    assert client.delete("/api/usermodel", headers=AUTH).status_code in (200, 204)
    assert not cache.exists()
    assert client.get("/api/usermodel/universe", headers=AUTH).status_code == 404
