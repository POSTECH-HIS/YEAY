"""Real-model Scenario Replay of all scripts (docs/EVALUATION.md §14).

    cd backend && .venv/bin/python -m app.replay.evaluate [--endpoint URL] [--only A_direct,E_ambiguous] [--runs N] [--out FILE]

Same code path as the replay screen (ReplayService → ConversationService → rec-v2 → filters/ranking), synthetic sample
personas only. Prints every lane's rounds and the mechanical checks; usefulness and naturalness must be read by a person.
"""

import argparse
import asyncio
import json
import statistics
import time
from dataclasses import replace

from ..chat.service import ConversationService
from ..chat.session_store import SessionStore
from ..config import Settings
from ..ollama_client import OllamaClient
from ..topics.recommender import PROMPT_VERSION, TopicRecommendationService
from .scenarios import scenarios
from .service import ReplayService


async def main(endpoint: str | None, only: set[str] | None, runs: int, out_path: str | None) -> None:
    settings = replace(Settings.from_env(), access_token=None, voice_enabled=False, cue_enabled=False, explore_enabled=False,
                       max_turn_chars=500, max_sessions=50, debug=True)
    client = OllamaClient(endpoint or settings.ollama_base_url, settings.ollama_model, 180, 1)
    conv = ConversationService(SessionStore(50, 3600), settings, TopicRecommendationService(client, settings.context_window_turns, settings.ollama_max_retries))
    replay = ReplayService(conv, None, debug=True)
    results, latencies = [], []
    started = time.perf_counter()
    try:
        for run_no in range(1, runs + 1):
            for sid, sc in scenarios().items():
                if only and sid not in only:
                    continue
                state = replay.create_run(sid)
                while not state["finished"]:
                    state = await replay.step(state["run_id"])
                print(f"\n=== [{run_no}] {sc.letter}. {sc.title}")
                for lane in state["lanes"]:
                    print(f"  [{lane['label']}]")
                    for st in state["steps"]:
                        x = next(r for r in st["lanes"] if r["lane_id"] == lane["id"])
                        if x["latency_ms"] is not None and x["ran"]:
                            latencies.append(x["latency_ms"])
                        if not x["ran"]:
                            continue
                        links = ", ".join(f"{li['name']}({li['connection_type']}{'' if li['eligible'] else ' ✗' + str(li['excluded_reason'])})" for li in x["links"])
                        sugg = " | ".join(f"{s['topic']}[{'Y' if s['source'] == 'youtube' else 'C'}]" for s in x["suggestions"])
                        rej = ", ".join(f"{c['topic']}:{c['rejected']}" for c in x.get("candidates", []) if c["rejected"] and c["rejected"] != "lower_rank")
                        print(f"    T{st['index'] + 1} {x['trigger']:<17} {x['latency_ms']}ms topic={x['current_topic']!r} ({x['transition']}) "
                              f"flow={x['flow']['state']} pers={x['personalization']}\n       links: {links or '-'}\n       -> {sugg or '-'}"
                              f"{'  [rejected: ' + rej + ']' if rej else ''}")
                    flows = [next(r for r in st["lanes"] if r["lane_id"] == lane["id"])["flow"]["state"] for st in state["steps"]]
                    print(f"    flow per turn: {' '.join(f[:4] for f in flows)}")
                failed = [c["check"] for c in state["checks"] if not c["passed"]]
                print(f"  checks: {'OK' if not failed else 'FAIL ' + ', '.join(failed)}")
                results.append({"run": run_no, "scenario": sid, "state": state})
                replay.delete_run(state["run_id"])
    finally:
        await client.aclose()
    checks = [c["passed"] for r in results for c in r["state"]["checks"]]
    print(f"\nprompt={PROMPT_VERSION} model={settings.ollama_model} checks {sum(checks)}/{len(checks)}; round latency ms median "
          f"{statistics.median(latencies) if latencies else '-'} (min {min(latencies, default='-')}, max {max(latencies, default='-')}, n={len(latencies)}); "
          f"wall {time.perf_counter() - started:.0f}s")
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump({"prompt_version": PROMPT_VERSION, "model": settings.ollama_model, "results": results, "latencies_ms": latencies},
                      fh, ensure_ascii=False, indent=1, default=str)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    asyncio.run(main(a.endpoint or None, {x for x in a.only.split(",") if x} or None, a.runs, a.out or None))
