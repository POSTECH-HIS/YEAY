"""Replay curated text scenarios through the real Cue Engine + local LLM (qualitative inspection + latency).

    cd backend
    .venv/bin/python -m app.cue.evaluate                                 # all scenarios, settings from .env
    .venv/bin/python -m app.cue.evaluate --endpoint http://127.0.0.1:11435 --gap 3 02_hci_nlp_researchers
    .venv/bin/python -m app.cue.evaluate --json > results.jsonl          # machine-readable

Turns are fed with the same engine path the simulator uses, `--gap` seconds apart (real time, so cooldown and
display duration behave as in a live conversation; shorten them with --cooldown/--display). Prints, per turn,
the decision, reason, cue (all three representations) and measured latencies; ends with a summary per scenario
against its stated expectation. Valid output is not the same as a useful cue: read the cues.
"""

import argparse
import asyncio
import json
import statistics
import sys

from ..config import Settings
from ..ollama_client import OllamaClient
from ..voice.protocol import UtteranceEvent
from .engine import CueEngine, CueTiming
from .llm import CueLLM
from .routes import load_scenarios
from .schemas import CueConfig


async def run(args) -> list[dict]:
    s = Settings.from_env()
    endpoint = args.endpoint or s.cue_ollama_base_url or s.ollama_base_url
    model = s.cue_model or s.ollama_model
    client = OllamaClient(endpoint, model, s.cue_timeout_s, max_concurrency=1)
    timing = CueTiming(min_utterances=s.cue_min_utterances, cooldown_s=args.cooldown, display_s=args.display,
                       duplicate_window_s=s.cue_duplicate_window_s, categories=s.cue_categories)
    engine = CueEngine(CueLLM(client), timing, window=s.cue_context_utterances)
    scenarios = [sc for sc in load_scenarios() if not args.only or sc["id"] in args.only]
    results = []
    try:
        for sc in scenarios:
            session = engine.open(f"eval_{sc['id']}", "text", None, CueConfig(assisted_speaker=sc.get("assisted_speaker", "A")))
            rows = []
            for i, turn in enumerate(sc["turns"]):
                ev = UtteranceEvent(session_id=session.sid, utterance_id=f"t{i + 1}", text=turn["text"], language=sc.get("language"),
                                    source="text", speaker=turn["speaker"], speaker_status="confirmed")
                req = engine.ingest(ev)
                d = await session.wait(req, 60) if req else None
                cue = session.current.model_dump() if (d and d.outcome == "displayed" and session.current) else None
                row = {"turn": i + 1, "speaker": turn["speaker"], "text": turn["text"], "decision": d.model_dump() if d else None, "cue": cue}
                rows.append(row)
                if not args.json:
                    print_row(row)
                await asyncio.sleep(args.gap)
            shown = [r["cue"] for r in rows if r["cue"]]
            llm_rows = [r["decision"] for r in rows if r["decision"] and r["decision"]["stage"] == "llm"]
            summary = {
                "scenario": sc["id"], "expect": sc.get("expect"), "cues": [(c["category"], c["keyword"]) for c in shown],
                "decisions": [r["decision"]["decision"] if r["decision"] else None for r in rows],
                "decision_ms_median": statistics.median([d["decision_ms"] for d in llm_rows if d.get("decision_ms")]) if llm_rows else None,
                "generation_ms": [d["generation_ms"] for d in llm_rows if d.get("generation_ms")],
                "event_to_display_ms": [d["event_to_display_ms"] for d in llm_rows if d.get("event_to_display_ms")],
                "prompt_tokens_max": max((d.get("prompt_tokens") or 0) for d in llm_rows) if llm_rows else None,
                "output_tokens_max": max((d.get("output_tokens") or 0) for d in llm_rows) if llm_rows else None,
            }
            results.append({"summary": summary, "rows": rows})
            print(json.dumps(summary, ensure_ascii=False) if args.json else f"== {json.dumps(summary, ensure_ascii=False)}\n", flush=True)
            engine.close(session.sid)
    finally:
        await client.aclose()
    return results


def print_row(row: dict) -> None:
    d = row["decision"] or {}
    head = f"[{row['turn']}] {row['speaker']}: {row['text'][:60]}"
    if not d:
        print(head, "\n     (no evaluation: manual mode/disabled)")
        return
    lat = f"decision {d.get('decision_ms')} ms, cue {d.get('generation_ms')} ms, to display {d.get('event_to_display_ms')} ms" if d["stage"] == "llm" else d["stage"]
    print(f"{head}\n     -> {d['decision']} ({d['outcome']}{'/' + d['suppression'] if d.get('suppression') else ''}) {lat}\n        reason: {d['reason']}")
    if row["cue"]:
        c = row["cue"]
        srcs = ", ".join(f"{n['label']}" for n in c["visual"]["nodes"] if n["role"] == "source")
        print(f"        CUE [{c['category']}] keyword=「{c['keyword']}」 brief=「{c['brief_text']}」 visual: {srcs} -> {c['keyword']} evidence={c['evidence_utterance_ids']}")
    sys.stdout.flush()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("only", nargs="*", help="scenario ids (default: all)")
    p.add_argument("--endpoint", help="Ollama base URL (default: CUE_OLLAMA_BASE_URL or OLLAMA_BASE_URL)")
    p.add_argument("--gap", type=float, default=2.0, help="seconds between turns")
    p.add_argument("--cooldown", type=float, default=6.0)
    p.add_argument("--display", type=float, default=6.0)
    p.add_argument("--json", action="store_true")
    args = p.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
