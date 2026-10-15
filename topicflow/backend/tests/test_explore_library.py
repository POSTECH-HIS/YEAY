"""Scenario Library and universal script import (Ollama mocked; no GPU, no network).

Covers: the built-in scenarios (dialogue-only files, metadata separate and never sent to the model), one parser
for txt / json / csv with line-numbered errors, limits, untrusted names, the API (library, upload/paste body
limit, origin) and future-context isolation on every built-in scenario.
"""

import json
import re

import pytest

from app.explore.library import LIBRARY_DIR, ScenarioLibrary
from app.explore.script import MAX_SCRIPT_BYTES, MAX_TURNS, ScriptError, detect_format, parse_script
from tests.test_explore import FakeOllama, candidate, make_client, reps, run

EXPECTED_SCENARIOS = 1  # becomes 6 when the remaining synthetic scripts are added
DIALOGUE_LINE = re.compile(r"^[AB]: \S")


# ---------------------------------------------------------------- built-in library


def test_all_built_in_scenarios_load_with_metadata_kept_separate():
    lib = ScenarioLibrary()
    assert lib.problems == []
    assert len(lib.meta) == EXPECTED_SCENARIOS
    catalog = json.loads((LIBRARY_DIR / "catalog.json").read_text(encoding="utf-8"))
    assert {s["id"] for s in catalog["scenarios"]} == set(lib.meta)
    for entry in lib.listing():
        script = lib.get(entry["id"])
        assert script is not None and script.errors == [] and script.source == "library"
        assert entry["turns"] == len(script.turns) >= 10 and entry["checksum"] == script.id
        assert entry["title"] and entry["category"] and entry["language"] == "ko" and entry["file"].endswith(".txt")
        assert entry["speakers"]["A"] > 0 and entry["speakers"]["B"] > 0
        # the files hold dialogue only: no stage directions, comments, annotations or expected cues
        lines = (LIBRARY_DIR / entry["file"]).read_text(encoding="utf-8").splitlines()
        assert all(DIALOGUE_LINE.match(line) for line in lines if line.strip()), entry["file"]


def test_library_rejects_unknown_or_malformed_ids():
    lib = ScenarioLibrary()
    for bad in ("../catalog", "nope", "", "A" * 80, "blind_date/../x"):
        assert lib.get(bad) is None


def test_library_reports_broken_entries_instead_of_failing(tmp_path):
    (tmp_path / "ok.txt").write_text("A: 안녕\nB: 반가워요\n", encoding="utf-8")
    (tmp_path / "bad.txt").write_text("A: 안녕\n지문: 두 사람이 웃는다\n", encoding="utf-8")
    entries = [{"id": "ok", "title": "OK", "category": "c", "file": "ok.txt"},
               {"id": "bad", "title": "Bad", "category": "c", "file": "bad.txt"},
               {"id": "gone", "title": "Gone", "category": "c", "file": "missing.txt"},
               {"id": "esc", "title": "Esc", "category": "c", "file": "../ok.txt"}]
    (tmp_path / "catalog.json").write_text(json.dumps({"scenarios": entries}), encoding="utf-8")
    lib = ScenarioLibrary(tmp_path)
    assert list(lib.meta) == ["ok"]
    assert len(lib.problems) == 3


# ---------------------------------------------------------------- parsing: one pipeline, three formats


def test_txt_handles_crlf_blank_lines_whitespace_bom_fullwidth_colon_and_runs():
    text = "\ufeffA: 안녕하세요.\r\n\r\n   B ： Hello, nice to meet you.  \r\nB: 오래 기다리셨죠?\r\n\r\nB: 저도 방금 왔어요.\r\na: 좋네요\r\n"
    s = parse_script(text, "x.txt")
    assert [(t.id, t.speaker) for t in s.turns] == [("t1", "A"), ("t2", "B"), ("t3", "B"), ("t4", "B"), ("t5", "A")]
    assert s.turns[1].text == "Hello, nice to meet you."
    assert s.errors == []


def test_txt_reports_every_malformed_line_with_its_number():
    s = parse_script("A: 하나\n두 사람이 웃는다\nB:\nC: 셋\nB: 넷\n", "x.txt")
    assert [t.text for t in s.turns] == ["하나", "넷"]  # parsed lines are kept, but the client refuses to load (errors)
    assert s.errors == ["line 2: no 'A:' / 'B:' speaker label", "line 3: empty utterance", "line 4: no 'A:' / 'B:' speaker label"]


def test_json_formats_titles_and_errors():
    obj = {"title": "  예시 <b>대화</b>\n", "turns": [{"speaker": "A", "text": "안녕하세요."}, {"speaker": "b", "text": "반갑습니다."},
                                                   {"speaker": "B", "text": "또 B"}]}
    s = parse_script(json.dumps(obj, ensure_ascii=False), "x.json", "json", "upload")
    assert [t.speaker for t in s.turns] == ["A", "B", "B"] and s.title == "예시 b 대화 /b" and s.source == "upload"
    assert parse_script(json.dumps(obj["turns"]), "x.json", "json").errors == []  # a bare list of turns
    bad = parse_script(json.dumps({"turns": [{"speaker": "A", "text": "ok"}, {"speaker": "C", "text": "x"}, "str", {"speaker": "B", "text": 3}]}), "x", "json")
    assert bad.errors == ["turns[1]: speaker must be A or B", 'turns[2]: expected {"speaker": ..., "text": ...}', "turns[3]: text must be a string"]
    with pytest.raises(ScriptError, match=r"invalid JSON \(line 2"):
        parse_script('{"turns": [\n  oops]}', "x", "json")
    with pytest.raises(ScriptError, match="JSON must be"):
        parse_script('{"utterances": []}', "x", "json")


def test_csv_with_header_quotes_and_errors():
    text = 'speaker,text\nA,"안녕하세요, 반가워요."\nB,네 반갑습니다\nB,"그는 ""좋다""고 했어요"\n'
    s = parse_script(text, "x.csv", "csv")
    assert [t.text for t in s.turns] == ["안녕하세요, 반가워요.", "네 반갑습니다", '그는 "좋다"고 했어요'] and s.errors == []
    bad = parse_script("A,하나\nB,둘,셋\nX,넷\nB\n", "x.csv", "csv")
    assert bad.errors == ["line 2: more than two columns (quote text that contains commas)", "line 3: speaker must be A or B",
                          "line 4: expected two columns: speaker,text"]


def test_same_dialogue_gets_the_same_id_from_every_format_and_source():
    turns = [("A", "안녕하세요."), ("B", "반갑습니다."), ("B", "Nice to meet you.")]
    txt = parse_script("\n".join(f"{s}: {t}" for s, t in turns), "a.txt", "txt", "paste")
    js = parse_script(json.dumps([{"speaker": s, "text": t} for s, t in turns]), "b.json", "json", "upload")
    cs = parse_script("\n".join(f'{s},"{t}"' for s, t in turns), "c.csv", "csv", "upload")
    assert txt.id == js.id == cs.id
    assert [t.__dict__ for t in txt.turns] == [t.__dict__ for t in js.turns] == [t.__dict__ for t in cs.turns]


def test_limits_and_unsupported_input():
    with pytest.raises(ScriptError, match="larger than 64 KB"):
        parse_script("A: " + "가" * (MAX_SCRIPT_BYTES // 3), "big.txt")
    with pytest.raises(ScriptError, match=f"more than {MAX_TURNS} turns"):
        parse_script("A: 네\n" * (MAX_TURNS + 1), "many.txt")
    with pytest.raises(ScriptError, match="unsupported format"):
        parse_script("A: x", "x.exe", "exe")
    with pytest.raises(ScriptError, match="binary"):
        parse_script("A: x\x00", "x.txt")
    with pytest.raises(ScriptError, match="no speaker-labelled turns"):
        parse_script("\n\n# only a comment\n", "x.txt")
    assert parse_script("A: 네\nB: " + "가" * 501, "x").errors == ["line 2: longer than 500 characters"]  # reported, not truncated


def test_untrusted_names_are_display_text_only():
    s = parse_script("A: 안녕", "../../etc/<script>alert(1)</script>\x00.txt")
    assert "<" not in s.name and "\x00" not in s.name and len(s.name) <= 60
    assert detect_format("A: x", "talk.CSV") == "csv"
    assert detect_format('  {"turns": []}', "pasted") == "json"
    assert detect_format("A: x", "notes") == "txt"


# ---------------------------------------------------------------- API


def test_api_library_upload_and_paste_behave_identically(tmp_path):
    fake = FakeOllama()
    with make_client(tmp_path, fake) as client:
        listing = client.get("/api/explore/library").json()
        assert len(listing) == EXPECTED_SCENARIOS and all("description" in m and "turns" in m for m in listing)
        first = listing[0]
        loaded = client.get(f"/api/explore/library/{first['id']}").json()
        assert loaded["scenario_id"] == first["id"] and loaded["source"] == "library" and len(loaded["turns"]) == first["turns"]
        assert client.get("/api/explore/library/..%2Fcatalog").status_code == 404
        assert client.get("/api/explore/library/missing").status_code == 404
        # the same dialogue uploaded as JSON parses to the same script id and turns
        as_json = json.dumps({"title": "copy", "turns": [{"speaker": t["speaker"], "text": t["text"]} for t in loaded["turns"]]}, ensure_ascii=False)
        up = client.post("/api/explore/parse", json={"text": as_json, "name": "C:\\Users\\me\\copy.json", "source": "upload"}).json()
        assert up["id"] == loaded["id"] and up["turns"] == loaded["turns"] and up["format"] == "json" and up["name"] == "copy.json"
        bad = client.post("/api/explore/parse", json={"text": "A: 하나\n지문\n", "format": "txt"}).json()
        assert bad["errors"] == ["line 2: no 'A:' / 'B:' speaker label"]
        assert client.post("/api/explore/parse", json={"text": "A: x", "format": "xml"}).status_code == 422
        assert client.post("/api/explore/parse", json={"text": "A: x"}, headers={"origin": "http://evil.example"}).status_code == 403


def test_script_import_accepts_full_scripts_but_keeps_other_body_limits(tmp_path):
    big = "\n".join(f"{'AB'[i % 2]}: 이것은 업로드 크기 제한을 확인하기 위한 꽤 긴 테스트 발화 {i}번입니다." for i in range(420))
    assert 16 * 1024 < len(big.encode()) < MAX_SCRIPT_BYTES
    with make_client(tmp_path, FakeOllama()) as client:
        res = client.post("/api/explore/parse", json={"text": big, "name": "big.txt"})
        assert res.status_code == 200 and len(res.json()["turns"]) == 420
        too_big = "A: " + "가" * (MAX_SCRIPT_BYTES // 3 + 10)
        assert client.post("/api/explore/parse", json={"text": too_big}).status_code in (413, 422)
        assert client.post("/api/explore/parse", content=b"{" + b" " * (170 * 1024) + b"}", headers={"content-type": "application/json"}).status_code == 413
        # every other route keeps the global 16 KB request limit
        assert client.post("/api/sessions/x/turns", json={"speaker": "A", "text": "x" * 20000}).status_code == 413


def test_model_sees_only_turns_up_to_n_and_no_scenario_metadata_for_every_scenario(tmp_path):
    lib = ScenarioLibrary()
    for sid, script in lib.scripts.items():
        meta = lib.meta[sid]
        n = max(3, len(script.turns) // 2)
        fake = FakeOllama(suggestions=[{"suggestions": [candidate(terms=(), ev=(f"t{n}",))]}], representations=[reps()])
        svc = fake.service()
        res = run(svc.suggest(script, n, "A"))
        assert res["status"] == "ok" and res["context_ids"][-1] == f"t{n}"
        from app.explore.schemas import SuggestionIn

        run(svc.represent(script, n, "A", SuggestionIn.model_validate(res["candidates"][0])))
        sent = "\n".join(m["content"] for r in fake.requests for m in r["messages"])
        for later in script.turns[n:]:
            assert f'"id": "{later.id}"' not in sent, (sid, later.id)
            if len(later.text) >= 12 and not any(later.text in t.text for t in script.turns[:n]):
                assert later.text not in sent, (sid, later.id)
        for secret in [meta.title, meta.description, *meta.roles.values(), meta.file, meta.category]:
            if len(secret) >= 4:  # very short strings (e.g. "교수") can legitimately occur in the dialogue itself
                assert secret not in sent, (sid, secret)
        assert res["context_hash"] and res["config"]["prompt_version"] == res["prompt_version"]


def test_going_back_reconstructs_the_earlier_state_from_earlier_turns_only():
    lib = ScenarioLibrary()
    script = next(iter(lib.scripts.values()))
    fake = FakeOllama(suggestions=[{"suggestions": []}, {"suggestions": []}])
    svc = fake.service()
    late, early = run(svc.suggest(script, 10, "B")), run(svc.suggest(script, 4, "B"))
    assert early["context_ids"] == ["t1", "t2", "t3", "t4"] and late["context_ids"][-1] == "t10"
    assert early["context_hash"] != late["context_hash"]
    second = "\n".join(m["content"] for m in fake.requests[1]["messages"])  # turn 4, requested after turn 10
    assert '"id": "t5"' not in second and '"id": "t4"' in second
