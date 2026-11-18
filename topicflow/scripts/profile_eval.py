"""Quality metrics of interest profiles, without printing any title, channel or interest name.

    # build a profile offline from a Takeout watch history (private files; nothing goes through the API)
    .venv/bin/python ../scripts/profile_eval.py build --takeout "<시청 기록.html>" --out DIR/s1.json \
        --cache DIR/cache --base-url http://127.0.0.1:11435 [--model qwen3:8b]
    # score one or more saved profiles (UserModel + evidence JSON written by `build`, or by the legacy tool)
    .venv/bin/python ../scripts/profile_eval.py score DIR/s1.json [DIR/s1_v2.json ...]

Metrics (all counts / ratios):
  interests, by_category, by_label
  redundancy      pairs of interests that are probably the same thing: one normalized name contains the other, an
                  alias equals the other's name, or >= 50% shared evidence (a roll-up and its own members are counted
                  separately as rollup_member_pairs: that hierarchy is intended)
  generic         names made only of category / filler words (profiler quality.is_generic)
  grounded        share of interests whose evidence mentions a specific word of the name (lexical proxy)
  single_source   interests resting on one channel / artist (independent sources = 1)
  weak            support < 3 days or a single evidence item
  evidence_valid  every evidence id resolves to a stored record
  llm_calls, seconds
Files written here contain real interest names: keep them in a private scratch directory (0600) and delete them after.
"""

import argparse
import itertools
import json
import os
import sys
import threading
import time
from collections import Counter
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from app.profiler.quality import grounding, is_generic, norm_name  # noqa: E402


def _private_write(path: Path, text: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def build(args) -> None:
    from app.profiler.adapter import build_user_model, event_rows
    from app.profiler.filtering import FilterConfig
    from app.profiler.llm import OllamaInterestLLM
    from app.profiler.upload import read_takeout

    cfg = FilterConfig()
    work = Path(args.out).parent
    events = read_takeout(Path(args.takeout), work, cfg).events
    llm = OllamaInterestLLM(args.base_url, args.model, timeout=1800, cancel=threading.Event())
    t0 = time.time()
    Path(args.cache).mkdir(mode=0o700, parents=True, exist_ok=True)
    model, evidence = build_user_model(event_rows(events), [], llm, cfg, Path(args.cache))
    doc = {"model": json.loads(model.model_dump_json()), "evidence": [json.loads(e.model_dump_json()) for e in evidence],
           "seconds": round(time.time() - t0), "llm_calls": llm.calls}
    _private_write(Path(args.out), json.dumps(doc, ensure_ascii=False))
    print(json.dumps({"built": Path(args.out).name, "seconds": doc["seconds"], "llm_calls": llm.calls,
                      "interests": len(model.interests), "calls_by_stage": model.build.llm_calls_by_stage,
                      "seconds_by_stage": model.build.llm_seconds_by_stage}))


def _sources(evs: list[dict]) -> int:
    keys = set()
    for e in evs:
        kind = e.get("kind")
        if kind in ("channel", "artist", "subscription"):
            keys.add((kind, (e.get("title") or "").lower()))
        else:  # a video / liked / saved item: its channel is the source
            keys.add(("channel", (e.get("channel_title") or e.get("title") or "").lower()))
    return len(keys)


def score(path: Path) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    model, evidence = doc["model"], {e["evidence_id"]: e for e in doc["evidence"]}
    interests = model["interests"]
    names = [i["canonical_name"] for i in interests]
    redundant = hierarchy = 0
    for a, b in itertools.combinations(interests, 2):
        inc_a = {norm_name(x) for x in a.get("includes") or []}
        inc_b = {norm_name(x) for x in b.get("includes") or []}
        if norm_name(b["canonical_name"]) in inc_a or norm_name(a["canonical_name"]) in inc_b:
            hierarchy += 1  # a Cultural-Affinity roll-up and one of its members: intended, not a duplicate
            continue
        ka, kb = norm_name(a["canonical_name"]), norm_name(b["canonical_name"])
        short, long_ = sorted((ka, kb), key=len)
        alias = {norm_name(x) for x in a.get("aliases") or []} & {kb} or {norm_name(x) for x in b.get("aliases") or []} & {ka}
        ea, eb = set(a["evidence_ids"]), set(b["evidence_ids"])
        overlap = bool(ea and eb) and len(ea & eb) / min(len(ea), len(eb)) >= 0.5
        if (len(short) >= 2 and short in long_) or alias or overlap:
            redundant += 1
    grounded = single = weak = valid = 0
    for i in interests:
        evs = [evidence[e] for e in i["evidence_ids"] if e in evidence]
        valid += len(evs) == len(i["evidence_ids"]) and bool(evs)
        texts = [f"{e.get('title') or ''} {e.get('detail') or e.get('channel_title') or ''}" for e in evs]
        g = grounding(i["canonical_name"], texts)
        grounded += bool(g)
        single += _sources(evs) <= 1
        days = i.get("support_days")
        if days is None:  # legacy model: distinct records stand in for days
            days = len(evs)
        weak += days < 3 or len(evs) <= 1
    n = len(interests) or 1
    return {
        "file": path.name, "engine": model["build"].get("engine") or "legacy", "model": model["build"].get("model"),
        "interests": len(interests),
        "by_category": dict(Counter(i["categories"][0] for i in interests)),
        "by_label": dict(Counter(i.get("confidence_label") or "-" for i in interests)),
        "redundant_pairs": redundant, "rollup_member_pairs": hierarchy, "generic": sum(is_generic(x) for x in names),
        "grounded_ratio": round(grounded / n, 2), "single_source_ratio": round(single / n, 2),
        "weak_ratio": round(weak / n, 2), "evidence_valid_ratio": round(valid / n, 2),
        "llm_calls": doc.get("llm_calls"), "seconds": doc.get("seconds"),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--takeout", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--cache", required=True)
    b.add_argument("--base-url", default="http://127.0.0.1:11435")
    b.add_argument("--model", default="qwen3:8b")
    s = sub.add_parser("score")
    s.add_argument("files", nargs="+")
    args = ap.parse_args()
    if args.cmd == "build":
        build(args)
    else:
        for f in args.files:
            print(json.dumps(score(Path(f)), ensure_ascii=False))


if __name__ == "__main__":
    main()
