"""Merge interests that are the same person/work under different spellings.

The video track names things the way Korean titles do ('아이유', '에스파'); the
music track uses the artist name ('IU', 'aespa'). Without this step the
participant reviews the same idol two or three times.

Two LLM steps, because an 8B model is unreliable at either alone:
  1. aliases(i): other spellings of each media interest. Only used to *propose*
     pairs (an alias of A equals B's name, or vice versa). The model invents
     aliases ('Jennie' -> '정채연'), but an invented alias only matters if it
     happens to be another interest's name, and then step 2 checks it.
  2. same(a, b): yes/no on each proposed pair.

Same entity, different role (아이유 the singer vs 아이유 the actor) stays two
interests, since a participant may care about one and not the other; both get
the role in their name so they read as intentionally distinct.
"""
from __future__ import annotations

import re
from typing import Callable

from yeay_profiler.inference.quality import is_generic, norm_name
from yeay_profiler.inference.schema import Interest

# fine category -> role shown when one entity appears in several roles
ROLE_OF = {
    "음악": "가수",
    "드라마/영화/애니메이션": "배우",
    "예능/엔터테인먼트": "방송인",
    "인물/크리에이터": "크리에이터",
}
CONF_RANK = {"low": 0, "medium": 1, "high": 2}
HANGUL = re.compile(r"[가-힣]")


def needs_identity(i: Interest) -> bool:
    return i.category == "Entertainment & Media"


def _key(s: str) -> str:
    return norm_name(s).replace("-", "").replace("·", "")


def candidate_pairs(interests: list[Interest], aliases: dict[str, list[str]]) -> list[tuple[str, str, bool]]:
    """(id_a, id_b, exact): pairs worth checking. exact = same name after normalization."""
    keys = {i.id: _key(i.name) for i in interests}
    alias_keys = {
        i.id: {_key(a) for a in aliases.get(i.id, []) if a.strip() and not is_generic(a)} - {keys[i.id]}
        for i in interests
    }
    out = []
    for n, a in enumerate(interests):
        for b in interests[n + 1:]:
            if keys[a.id] == keys[b.id]:
                out.append((a.id, b.id, True))
            elif keys[b.id] in alias_keys[a.id] or keys[a.id] in alias_keys[b.id]:
                out.append((a.id, b.id, False))
    return out


def merge_identities(
    interests: list[Interest],
    aliases: dict[str, list[str]],
    same: Callable[[Interest, Interest], bool],
) -> list[Interest]:
    """Merge confirmed same-entity interests (per role); interests not in scope pass through."""
    scope = [i for i in interests if needs_identity(i)]
    by_id = {i.id: i for i in scope}
    parent = {i.id: i.id for i in scope}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b, exact in candidate_pairs(scope, aliases):
        if find(a) != find(b) and (exact or same(by_id[a], by_id[b])):
            parent[find(b)] = find(a)

    groups: dict[str, list[Interest]] = {}
    for i in scope:
        groups.setdefault(find(i.id), []).append(i)

    replaced: dict[str, Interest | None] = {}  # member id -> merged interest (first member) or None
    for members in groups.values():
        if len(members) == 1:
            continue
        members.sort(key=lambda m: -m.support_days)
        base = next((m.name for m in members if HANGUL.search(m.name)), members[0].name)
        roles: dict[str, list[Interest]] = {}
        for m in members:
            roles.setdefault(ROLE_OF.get(m.sub_category, m.sub_category), []).append(m)
        all_names = [m.name for m in members]
        for role, rm in roles.items():
            name = f"{base} ({role})" if len(roles) > 1 else base
            merged = _merge(rm, name, base, all_names)
            first = min(rm, key=lambda m: interests.index(m))
            for m in rm:
                replaced[m.id] = merged if m is first else None

    out = []
    for i in interests:
        if i.id not in replaced:
            out.append(i)
        elif replaced[i.id] is not None:
            out.append(replaced[i.id])
    return out


def _merge(members: list[Interest], name: str, base: str, all_names: list[str]) -> Interest:
    top = members[0]  # highest support: keeps its id, category and description
    evidence, seen = [], set()
    for m in members:
        for e in m.evidence:
            if (e.kind, e.label) not in seen:
                seen.add((e.kind, e.label))
                evidence.append(e)
    sources = {m.source for m in members}
    aliases = []
    for n in all_names + [a for m in members for a in m.aliases]:
        if _key(n) != _key(base) and n not in aliases and _key(n) not in {_key(a) for a in aliases}:
            aliases.append(n)
    return top.model_copy(update={
        "name": name,
        "aliases": aliases,
        "source": sources.pop() if len(sources) == 1 else "mixed",
        "evidence": evidence,
        "support_days": sum(m.support_days for m in members),
        "confidence": max((m.confidence for m in members), key=CONF_RANK.__getitem__),
        "dropped_evidence_ids": [d for m in members for d in m.dropped_evidence_ids],
    })
