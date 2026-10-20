"""Real-model run of the encoding-density matrix on library scenarios (research inspection, not a benchmark).

    cd backend
    .venv/bin/python ../scripts/eval_density.py --endpoint http://127.0.0.1:11435 --out /path/to/density_eval.json

For each scenario the script scans turns from the middle of the script, asks for grounded candidates (explore-v5,
unchanged) and locks the FIRST candidate whose category matches the scenario's research intent — or, if none at the
scanned turns, the first candidate (recorded as `intent_matched: false`, never replaced by a hand-written one). It
then runs decomposition, representations (for the full-response baseline) and the density matrix through the real
HTTP routes in-process. Output: every response as returned (traces stay in memory; the JSON contains the synthetic
scenario text and model outputs — keep it out of git). A short per-cell summary is printed for reading by hand.
"""

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.conversation_service import ConversationService  # noqa: E402
from app.explore.service import ExploreService  # noqa: E402
from app.main import create_app  # noqa: E402
from app.ollama_client import OllamaClient  # noqa: E402
from app.session_store import SessionStore  # noqa: E402

MODEL = "qwen2.5:7b-instruct"
ORIGIN = "http://127.0.0.1:5173"
# scenario -> (assisted speaker, categories that match the research intent of the evaluation)
PLAN = {
    "blind_date": ("A", ["empathetic_acknowledgment", "self_disclosure", "shared_interest"]),
    "professor_student_interview": ("B", ["clarification", "follow_up_question"]),
    "conference_poster": ("B", ["shared_interest", "collaboration_opportunity", "follow_up_question"]),
    "conference_qa": ("A", ["empathetic_acknowledgment", "clarification", "repair"]),
}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--endpoint", required=True)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--max-turns", type=int, default=6, help="turns scanned per scenario")
    a = p.parse_args()
    settings = Settings(voice_enabled=False, diar_enabled=False, cue_enabled=False, explore_enabled=False, debug=True,
                        explore_script_dir=Path("/nonexistent"))
    explore = ExploreService(OllamaClient(a.endpoint, MODEL, 120, max_concurrency=1, keep_alive="-1"))
    app = create_app(settings, ConversationService(SessionStore(5, 60), settings, None), None, explore=explore)
    results = []
    with TestClient(app) as c:
        def post(path: str, body: dict) -> dict:
            r = c.post(f"/api/explore/{path}", json=body, headers={"Origin": ORIGIN})
            return r.json() | {"_http": r.status_code}

        for sid, (spk, cats) in PLAN.items():
            view = c.get(f"/api/explore/library/{sid}").json()
            n = len(view["turns"])
            start = max(4, n // 3)
            chosen, fallback, scanned = None, None, []
            for turn in range(start, min(n, start + a.max_turns)):
                if view["turns"][turn - 1]["speaker"] == spk:  # suggest right after the partner spoke
                    continue
                s = post("suggestions", {"script": view["id"], "turn": turn, "assisted_speaker": spk})
                cands = s.get("candidates") or []
                scanned.append({"turn": turn, "categories": [x["category"] for x in cands]})
                fallback = fallback or next(((turn, x) for x in cands), None)
                hit = next((x for x in cands if x["category"] in cats), None)
                if hit:
                    chosen = (turn, hit)
                    break
            matched = chosen is not None
            chosen = chosen or fallback
            if chosen is None:
                results.append({"scenario": sid, "error": "no candidates", "scanned": scanned})
                continue
            turn, cand = chosen
            sug = {k: cand[k] for k in ("action", "category", "key_terms", "evidence_utterance_ids", "rationale")}
            base = {"script": view["id"], "turn": turn, "assisted_speaker": spk}
            dec = post("design/decompose", base | {"suggestion": sug})
            row = {"scenario": sid, "turn": turn, "assisted": spk, "intent_matched": matched, "scanned": scanned,
                   "suggestion": sug, "decomposition": dec}
            if dec.get("status") == "ok":
                did = dec["decomposition_id"]
                row["design"] = post("design/representations", base | {"decomposition_id": did})
                row["density"] = post("design/density", base | {"decomposition_id": did})
                row["density_2w"] = post("design/density", base | {"decomposition_id": did, "limits": {"phrase_max_words": 3}})
            results.append(row)
            print_row(row)
    a.out.write_text(json.dumps(results, ensure_ascii=False, indent=1))


def print_row(row: dict) -> None:
    d = (row["decomposition"].get("decomposition") or {})
    print(f"\n=== {row['scenario']} t{row['turn']} ({row['assisted']}) intent_matched={row['intent_matched']}")
    print(f"suggestion [{row['suggestion']['category']}]: {row['suggestion']['action']}")
    print(f"decomposition: action={d.get('action')} secondary={d.get('secondary_action')} referent={d.get('referent')} "
          f"relation={d.get('relation', {}).get('type')} valid={d.get('relation', {}).get('valid')} uncertainty_essential={d.get('uncertainty_essential')}")
    dens = row.get("density") or {}
    print(f"density: status={dens.get('status')} latency={dens.get('latency_ms')} ms text_error={dens.get('text_error')}")
    for cell in dens.get("cells", []):
        spec = cell.get("spec") or {}
        what = spec.get("text") or (",".join(i["id"] for i in spec.get("icons", [])) + (f" | {spec.get('label')}" if spec.get("label") else "")) \
            or (f"{spec.get('operator')}: " + " ".join(n["glyph"]["id"] + (f"+{n['badge']['id']}" if n.get("badge") else "") for n in spec.get("nodes", [])) if spec.get("operator") else "")
        cov = cell.get("coverage") or {}
        print(f"  {cell['id']:34} {cell['status']:11} {what[:90]}")
        if cell["status"] in ("unsupported", "ambiguous", "unavailable", "error") and cell.get("reason"):
            print(f"  {'':34} reason: {cell['reason']}")
        if cell.get("errors") or [w for w in cell.get("warnings", []) if w != "icon_familiarity_untested"]:
            print(f"  {'':34} checks: {cell.get('errors')} {[w for w in cell.get('warnings', []) if w != 'icon_familiarity_untested']}")
        if cov:
            print(f"  {'':34} included={cov.get('included_components')} partial={cov.get('partially_included')} "
                  f"omitted={[o['component'] for o in cov.get('omitted_components', [])]} contradicted={cov.get('contradicted_components')}")


if __name__ == "__main__":
    main()
