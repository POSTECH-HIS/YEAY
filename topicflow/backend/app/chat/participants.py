"""Participants A/B of a shared session and the User Model each one brings.

Each participant is bound independently to exactly one data source:
  imported  a profile slot built from the Takeout watch history the person uploaded
  none      no interest data: recommendations for this person use the conversation only
A profile slot's kind comes from how its records were collected (slot_kind): live = OAuth-collected records and the
account is still connected; cached = OAuth-collected records, account disconnected; imported = files only. There is
no silent fallback: an unbound participant is "none", not the app's active profile.

For one recommendation round the two models are merged into one UserModel whose interest and evidence ids are prefixed
with the owner ("A:" / "B:"), so the existing retrieval → prompt → ranking → explanation code works unchanged and the
two profiles can never be confused (the same interest name gives the same raw id in both slots).
"""

import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Protocol

from ..topics import semantic
from ..usermodel.confidence import MIN_CONFIDENCE_FOR_RECOMMENDATION
from ..usermodel.schemas import Evidence, Interest, UserModel
from ..usermodel.taxonomy import BRIDGES, aliases_of, norm_key

log = logging.getLogger("topicflow.participants")

DataSourceKind = Literal["live", "imported", "cached", "none"]
SPEAKERS = ("A", "B")

AVAILABILITY_NOTES: dict[str, str] = {
    "live": "본인 Google 계정으로 연결해 YouTube Data API로 읽은 데이터(구독·좋아요·내 재생목록)와, 올렸다면 Takeout 시청 기록으로 만든 프로필. 시청 기록은 API로 읽을 수 없어요.",
    "cached": "예전에 YouTube 계정 연결로 읽어 둔 데이터(와 Takeout 시청 기록)로 만든 프로필이에요. 지금은 연결이 끊겨 새로 읽지 않아요.",
    "imported": "본인이 올린 Google Takeout 시청 기록으로 만든 프로필.",
    "none": "관심사 데이터 없이 대화만으로 추천해요.",
}


class ModelSource(Protocol):
    def model(self, slot: str | None = None) -> UserModel | None: ...
    def evidence_by_ids(self, ids: list[str]) -> list[Evidence]: ...


class SlotSource:
    """One profile slot of the User Model service, regardless of which slot is active."""

    def __init__(self, service, slot: str, label: str):
        self.service, self.slot, self.label = service, slot, label

    def model(self, slot: str | None = None) -> UserModel | None:
        return self.service.model(self.slot)

    def evidence_by_ids(self, ids: list[str]) -> list[Evidence]:
        store = self.service.store(self.slot)
        return store.evidence(ids) if store and ids else []


@dataclass
class Participant:
    speaker: str
    kind: DataSourceKind = "none"
    ref: str | None = None  # profile slot id
    label: str | None = None
    source: ModelSource | None = None

    def public(self) -> dict:
        model = self.source.model() if self.source is not None else None
        return {"speaker": self.speaker, "kind": self.kind, "ref": self.ref, "label": self.label,
                "interest_count": len(model.interests) if model else 0, "has_model": model is not None,
                "note": AVAILABILITY_NOTES[self.kind]}


def slot_kind(usermodel, slot: str) -> tuple[DataSourceKind, dict[str, int]]:
    """(kind, record counts per collection path) of one profile slot."""
    from ..youtube.oauth import TokenStore

    store = usermodel.store(slot)
    via: dict[str, int] = {}
    if store is not None and store.path.is_file():
        accounts, events = len(store.account_records()), store.watch_event_count()
        if accounts:
            via["oauth"] = accounts
        if events:
            via["takeout"] = events
        if not via:  # a model of the retired pipeline (or inputs deleted): count its evidence rows by origin
            for e in store.evidence():
                k = e.collected_via or "file"
                via[k] = via.get(k, 0) + 1
    if via.get("oauth"):
        connected = TokenStore(usermodel.library.store(slot).dir).load() is not None
        return ("live" if connected else "cached"), via
    return "imported", via


def default_participants() -> dict[str, Participant]:
    return {s: Participant(speaker=s) for s in SPEAKERS}


def prefixed(speaker: str, raw_id: str) -> str:
    return f"{speaker}:{raw_id}"


def split_id(interest_id: str) -> tuple[str | None, str]:
    owner, sep, raw = interest_id.partition(":")
    return (owner, raw) if sep and owner in SPEAKERS else (None, interest_id)


class PairSource:
    """The merged model of both participants for one round (what ConversationService reads)."""

    def __init__(self, participants: dict[str, Participant]):
        self.participants = participants
        self.models: dict[str, UserModel] = {}
        for s, p in participants.items():
            m = p.source.model() if p.source is not None else None
            if m is not None:
                self.models[s] = validated(m)
        self._merged = merge(self.models) if self.models else None

    def model(self, slot: str | None = None) -> UserModel | None:
        return self._merged

    def evidence_by_ids(self, ids: list[str]) -> list[Evidence]:
        by_owner: dict[str, list[str]] = {}
        for i in ids:
            owner, raw = split_id(i)
            if owner in self.participants:
                by_owner.setdefault(owner, []).append(raw)
        out = []
        for owner, raws in by_owner.items():
            src = self.participants[owner].source
            for e in (src.evidence_by_ids(raws) if src else []):
                out.append(e.model_copy(update={"evidence_id": prefixed(owner, e.evidence_id)}))
        return out

    def connections(self) -> list[dict]:
        """Meaning pairs only as far as prepare() has computed them: this runs on the event loop (screens, rounds)."""
        return pair_connections(self.models.get("A"), self.models.get("B"), meaning="cached")

    def prepare(self) -> None:
        """Compute and cache the meaning pairs of the two profiles (seconds for large profiles: call in a thread)."""
        pair_connections(self.models.get("A"), self.models.get("B"), meaning="compute")

    def state(self, connections: list[dict] | None = None) -> str:
        """What the two profiles have in common (pair_state)."""
        return pair_state(self.models, self.connections() if connections is None else connections)

    def versions(self) -> dict[str, dict]:
        """Which data each participant contributed to a round (stored with every recommendation)."""
        out = {}
        for s, p in self.participants.items():
            m = self.models.get(s)
            out[s] = {"kind": p.kind, "ref": p.ref, "label": p.label, "revision": m.revision if m is not None else None}
        return out

    def owner_kind(self, speaker: str | None) -> str | None:
        p = self.participants.get(speaker or "")
        return p.kind if p else None


def validated(m: UserModel) -> UserModel:
    """The model a session may use: interests the person rejected ("아니에요") are removed (never retrieved, connected or
    offered); hidden ones (status disabled, "숨기기") stay but retrieval skips them. The names and spellings of both
    are also removed from the other interests' related topics / includes, so they cannot reach the prompt through a
    Cultural Affinities roll-up ('K-pop' includes '에스파', 'IU')."""
    excluded = [i for i in m.interests if i.validation == "rejected" or i.status != "active"]
    if not excluded:
        return m
    drop = {norm_key(n) for i in excluded for n in [i.canonical_name, *i.aliases]}
    keep = lambda names: [n for n in names if norm_key(n) not in drop]  # noqa: E731
    return m.model_copy(update={"interests": [
        i.model_copy(update={"related_topics": keep(i.related_topics), "includes": keep(i.includes)})
        for i in m.interests if i.validation != "rejected"]})


def merge(models: dict[str, UserModel]) -> UserModel:
    now = datetime.now(timezone.utc)
    interests: list[Interest] = []
    for s, m in models.items():
        for i in m.interests:
            interests.append(i.model_copy(update={"interest_id": prefixed(s, i.interest_id),
                                                  "evidence_ids": [prefixed(s, e) for e in i.evidence_ids]}))
    return UserModel(created_at=now, updated_at=now, sources=[], build={}, interests=interests)


# ---------- deterministic A <-> B connections (Dual-Person Reveal) ----------


def _keys(name: str) -> set[str]:
    return {norm_key(n) for n in [name, *aliases_of(name)] if norm_key(n)}


COMMON_KINDS = ("same", "bridge", "related")  # connections that are common ground (pair_state, prompt partner, provenance)
_KIND_WEIGHT = {"same": 1.0, "bridge": 0.6, "related": 0.5, "category": 0.3}
_PAIR_CACHE: OrderedDict[tuple, list[tuple[str, str, float]]] = OrderedDict()
_PAIR_CACHE_SIZE = 64
_pair_lock = threading.Lock()


def forget_pairs() -> None:
    """Drops the cached meaning pairs (they hold interest names), e.g. after a profile was deleted."""
    with _pair_lock:
        _PAIR_CACHE.clear()


def _usable(i: Interest) -> bool:
    """An interest that may be common ground by meaning: what retrieval could recommend (active, not rejected, not a
    capped low-confidence one the person has not confirmed)."""
    return i.status == "active" and i.validation != "rejected" and i.confidence >= MIN_CONFIDENCE_FOR_RECOMMENDATION


def _related_by_meaning(a: list[Interest], b: list[Interest], compute: bool) -> dict[tuple[str, str], float]:
    """{(A interest id, B interest id): similarity} for pairs close in meaning (topics/semantic.related_pairs), or {}
    without the embedding model. Cached by the interests' ids, names and related topics, i.e. per profile version;
    compute=False only reads the cache (not computed yet: {})."""
    emb = semantic.get_embedder() if compute else (semantic.get_embedder() if semantic.status() == "ready" else None)
    if emb is None:
        return {}
    a, b = [i for i in a if _usable(i)], [i for i in b if _usable(i)]
    key = (tuple((i.interest_id, i.canonical_name, tuple(i.related_topics[:4])) for i in a),
           tuple((i.interest_id, i.canonical_name, tuple(i.related_topics[:4])) for i in b))
    with _pair_lock:
        hit = _PAIR_CACHE.get(key)
        if hit is not None:
            _PAIR_CACHE.move_to_end(key)
    if hit is None and not compute:
        return {}
    if hit is None:
        t0 = time.perf_counter()
        try:
            av = semantic.pair_vectors(emb, [(i.canonical_name, i.related_topics) for i in a]) if a else None
            bv = semantic.pair_vectors(emb, [(i.canonical_name, i.related_topics) for i in b]) if b else None
            found = semantic.related_pairs(av, bv, semantic.pool_baseline(emb, av), semantic.pool_baseline(emb, bv)) \
                if a and b else []
        except Exception as e:  # noqa: BLE001 - meaning pairs are an addition; without them the pair works as before
            log.warning("meaning pairs skipped (%s)", type(e).__name__)
            return {}
        hit = [(a[i].interest_id, b[j].interest_id, sim) for i, j, sim in found]
        log.info("meaning pairs: %d of %dx%d interests, %.0f ms", len(hit), len(a), len(b), (time.perf_counter() - t0) * 1000)
        with _pair_lock:
            _PAIR_CACHE[key] = hit
            while len(_PAIR_CACHE) > _PAIR_CACHE_SIZE:
                _PAIR_CACHE.popitem(last=False)
    return {(x, y): sim for x, y, sim in hit}


def pair_connections(a: UserModel | None, b: UserModel | None, meaning: Literal["compute", "cached"] = "compute") -> list[dict]:
    """Connections between A's and B's active interests, from stored data only:
      same    the same interest (name or a taxonomy alias) in both models
      bridge  the pair is in the bridge table (e.g. 여행 ↔ 러닝 → 여행지 러닝)
      related close in meaning (local embedding model, topics/semantic.related_pairs; e.g. 캠핑 ↔ 등산); only between
              usable interests, only when neither is same/bridge with the other; carries the similarity
      category  same primary category only (weak; shown, never used as a recommendation link)
    Without the embedding model there is no "related" and the result is what it was before meaning pairs.
    meaning="cached": only pairs already computed (no model call; for the event loop).
    """
    if a is None or b is None:
        return []
    out: list[dict] = []
    act = lambda m: [i for i in m.interests if i.status == "active" and i.validation != "rejected"]  # noqa: E731
    close = _related_by_meaning(act(a), act(b), compute=meaning == "compute")
    for ia in act(a):
        for ib in act(b):
            kind, label, sim = None, None, None
            if _keys(ia.canonical_name) & _keys(ib.canonical_name):
                kind = "same"
            else:
                label = BRIDGES.get((ia.canonical_name, ib.canonical_name)) or BRIDGES.get((ib.canonical_name, ia.canonical_name))
                if label:
                    kind = "bridge"
                elif (ia.interest_id, ib.interest_id) in close:
                    kind, sim = "related", close[(ia.interest_id, ib.interest_id)]
                elif ia.categories[0] == ib.categories[0]:
                    kind = "category"
            if kind:
                c = {"a": prefixed("A", ia.interest_id), "b": prefixed("B", ib.interest_id), "a_name": ia.canonical_name,
                     "b_name": ib.canonical_name, "kind": kind, "bridge": label,
                     "strength": round(min(ia.confidence, ib.confidence) * _KIND_WEIGHT[kind], 3)}
                if sim is not None:
                    c["similarity"] = sim
                out.append(c)
    out.sort(key=lambda c: -c["strength"])
    return out


PairState = str  # shared | none | one_profile | no_profiles


def pair_state(models: dict[str, UserModel], connections: list[dict]) -> PairState:
    """shared       A and B have the same interest, a bridged pair or a pair close in meaning (a usable common ground)
    none         both have a profile but nothing usable in common (a same top category alone does not count)
    one_profile  only one person has interest data
    no_profiles  nobody has
    With "none" the recommender looks for common ground in the conversation instead and keeps one person's interests
    from filling a round (topics/recommender.NO_COMMON_RULES, topics/rank.py owner_limit)."""
    have = [s for s in ("A", "B") if models.get(s) is not None]
    if not have:
        return "no_profiles"
    if len(have) == 1:
        return "one_profile"
    return "shared" if any(c["kind"] in COMMON_KINDS for c in connections) else "none"


# ---------- stored bindings (chat/db.py keeps kind / ref / label only; data sources are reattached on load) ----------


def binding_spec(participants: dict[str, Participant]) -> dict[str, dict]:
    return {s: {"kind": p.kind, "ref": p.ref, "label": p.label} for s, p in participants.items()}


def restore_bindings(spec: dict[str, dict], usermodel) -> dict[str, Participant]:
    """Participants of a stored session. A deleted profile slot leaves the binding visible but without data. Sessions
    stored with the retired DEMO personas (removed 2026-11-19) come back without data."""
    out = default_participants()
    for s, b in spec.items():
        kind, ref, label = b.get("kind", "none"), b.get("ref"), b.get("label")
        if s not in out or kind == "none" or not ref or kind == "demo":
            continue
        if usermodel is not None and usermodel.enabled and any(x["id"] == ref for x in usermodel.library.slots()):
            current, _ = slot_kind(usermodel, ref)
            out[s] = Participant(speaker=s, kind=current, ref=ref, label=label, source=SlotSource(usermodel, ref, label or ref))
        else:
            out[s] = Participant(speaker=s, kind=kind, ref=ref, label=label, source=None)
    return out
