"""frontend/src/api/client.ts mirrors the backend schemas by hand: field names and literal unions must match.

The API-surface test (test_sessions.py) checks routes; this one checks the shapes the typed client declares for the
Pydantic response / request models, so a renamed or added field fails here instead of reading as `undefined` in the UI.
Responses built as plain dicts (usermodel state, jobs, devices, ...) have no Pydantic model and are not covered.
"""

from __future__ import annotations

import re
import typing
from pathlib import Path

import pytest

from app.chat import schemas as chat
from app.usermodel import schemas as usermodel

CLIENT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "api" / "client.ts"

# TypeScript interface(s) → the Pydantic model they mirror (several interfaces: their fields together).
INTERFACES = [
    (("Turn",), chat.Turn),
    (("Suggestion",), chat.Suggestion),
    (("RecommendationInfo",), chat.RecommendationInfo),
    (("Session", "SharedSession"), chat.SessionOut),  # SharedSession extends Session
    (("Health",), chat.HealthOut),
    (("Evidence",), usermodel.Evidence),
    (("ConfidenceBreakdown",), usermodel.ConfidenceBreakdown),
    (("UserInterest",), usermodel.Interest),
    (("UserModel",), usermodel.UserModel),
    (("InterestPatch",), usermodel.InterestPatch),
    (("InterestCreate",), usermodel.InterestCreate),
]

# String-literal unions declared under the same name on both sides.
UNIONS = [
    ("Speaker", chat.Speaker),
    ("TurnSpeaker", chat.TurnSpeaker),
    ("TurnSource", chat.TurnSource),
    ("SuggestionType", chat.SuggestionType),
    ("SuggestionBasis", chat.SuggestionBasis),
    ("Condition", chat.Condition),
    ("SourceType", usermodel.SourceType),
    ("Validation", usermodel.Validation),
]


@pytest.fixture(scope="module")
def source() -> str:
    return CLIENT.read_text(encoding="utf-8")


def _interface_fields(src: str, name: str) -> set[str]:
    """Top-level field names of `export interface <name> ... { ... }` (nested object types are skipped)."""
    m = re.search(rf"export interface {name}\b[^{{]*\{{", src)
    assert m, f"interface {name} not found in client.ts"
    depth, i = 1, m.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        i += 1
    body = src[m.end():i - 1]
    fields, level = set(), 0
    for part in re.split(r"[\n;]", body):
        if level == 0 and (f := re.match(r"\s*(\w+)\??\s*:", part)):
            fields.add(f.group(1))
        level += part.count("{") - part.count("}")
    return fields


def _union_members(src: str, name: str) -> set[str]:
    m = re.search(rf"export type {name} = ([^\n]+)", src)
    assert m, f"type {name} not found in client.ts"
    rhs = m.group(1).split("//")[0]
    members = set(re.findall(r"'([^']*)'", rhs))
    for ref in re.findall(r"\b([A-Z]\w*)\b", re.sub(r"'[^']*'", "", rhs)):  # e.g. `Speaker | 'U'`
        members |= _union_members(src, ref)
    return members


@pytest.mark.parametrize("names,model", INTERFACES, ids=lambda x: "+".join(x) if isinstance(x, tuple) else x.__name__)
def test_client_interface_fields_match_the_backend_model(source, names, model):
    ts = set().union(*(_interface_fields(source, n) for n in names))
    py = set(model.model_fields)
    assert ts == py, f"client.ts only: {sorted(ts - py)}; backend only: {sorted(py - ts)}"


@pytest.mark.parametrize("name,literal", UNIONS, ids=[u[0] for u in UNIONS])
def test_client_literal_unions_match_the_backend(source, name, literal):
    assert _union_members(source, name) == set(typing.get_args(literal))
