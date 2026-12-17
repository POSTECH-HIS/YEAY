"""Quality metrics of interest profiles, without printing any title, channel or interest name.

    # build a profile offline from a Takeout watch history (private files; nothing goes through the API)
    .venv/bin/python ../scripts/profile_eval.py build --takeout "<시청 기록.html>" --out DIR/s1.json \
        --cache DIR/cache --base-url http://127.0.0.1:11435 [--model qwen3:8b]
    # score one or more saved profiles (UserModel + evidence JSON written by `build`, or by the legacy tool)
    .venv/bin/python ../scripts/profile_eval.py score DIR/s1.json [DIR/s1_v2.json ...]
    # structure of the pairs counted as redundant (no names; --names-out DIR/pairs.json writes them privately)
    .venv/bin/python ../scripts/profile_eval.py pairs DIR/s2.json

Metrics (all counts / ratios):
  interests, by_category, by_label
  redundancy      pairs of interests that are probably the same thing: an alias equals the other's name, >= 50% shared
                  evidence, or one name contains the other and only decoration words differ (same core name).
                  narrower_pairs: one name contains the other and adds a specific word, with their own records
                  ('러닝' / '러닝화'): kept on purpose. flagged_pairs_old_metric = both (the count reported before
                  2026-11-19). A roll-up and its own members are rollup_member_pairs: that hierarchy is intended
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
    from app.profiler.adapter import apply_descriptions, build_user_model, event_rows
    from app.profiler.filtering import FilterConfig
    from app.profiler.llm import OllamaInterestLLM
    from app.profiler.pipeline import describe_pending
    from app.profiler.upload import read_takeout
    from app.usermodel.service import EndpointLock

    cfg = FilterConfig()
    work = Path(args.out).parent
    t_parse = time.time()
    events = read_takeout(Path(args.takeout), work, cfg).events
    rows = event_rows(events)
    parse_s = time.time() - t_parse
    llm = OllamaInterestLLM(args.base_url, args.model, timeout=1800, cancel=threading.Event(), concurrency=args.concurrency)
    # the server's lock: never overlap a build of the running instance on the same model server (it waits as queued)
    lock = EndpointLock(args.base_url)
    while not lock.try_acquire():
        time.sleep(5)
    t0 = time.time()
    Path(args.cache).mkdir(mode=0o700, parents=True, exist_ok=True)
    pending: dict | None = {} if args.defer else None
    model, evidence = build_user_model(rows, [], llm, cfg, Path(args.cache), pending=pending)
    saved_s = time.time() - t0  # when the service saves the profile (usable from here on)
    llm_s = sum(model.build.llm_seconds_by_stage.values())
    if pending:  # what the service does after the save (UserModelService._describe)
        seconds: Counter = Counter()
        texts = describe_pending(llm, pending, Path(args.cache), seconds=seconds)
        model.interests, _ = apply_descriptions(model.interests, pending, texts)
        llm_s += sum(seconds.values())
    total_s = time.time() - t0
    lock.release()
    usage = {k: {f: round(v, 1) for f, v in c.items()} for k, c in llm.usage.items()}
    doc = {"model": json.loads(model.model_dump_json()), "evidence": [json.loads(e.model_dump_json()) for e in evidence],
           "seconds": round(total_s), "saved_seconds": round(saved_s), "deferred": len(pending or {}), "llm_calls": llm.calls, "concurrency": args.concurrency, "parse_seconds": round(parse_s, 1),
           "non_llm_seconds": round(total_s - llm_s, 1), "usage": usage}
    _private_write(Path(args.out), json.dumps(doc, ensure_ascii=False))
    print(json.dumps({"built": Path(args.out).name, "events": len(rows), "parse_seconds": doc["parse_seconds"],
                      "seconds": doc["seconds"], "saved_seconds": doc["saved_seconds"], "deferred": doc["deferred"],
                      "non_llm_seconds": doc["non_llm_seconds"], "llm_calls": llm.calls,
                      "interests": len(model.interests), "calls_by_stage": model.build.llm_calls_by_stage,
                      "seconds_by_stage": model.build.llm_seconds_by_stage, "usage": usage}))


def _sources(evs: list[dict]) -> int:
    keys = set()
    for e in evs:
        kind = e.get("kind")
        if kind in ("channel", "artist", "subscription"):
            keys.add((kind, (e.get("title") or "").lower()))
        else:  # a video / liked / saved item: its channel is the source
            keys.add(("channel", (e.get("channel_title") or e.get("title") or "").lower()))
    return len(keys)


def pair_flags(a: dict, b: dict) -> list[str]:
    """Why the redundancy metric counts a pair: substring / alias / evidence_overlap; ['rollup_member'] for a roll-up
    and its own member (intended hierarchy); [] when the pair is not flagged."""
    inc_a = {norm_name(x) for x in a.get("includes") or []}
    inc_b = {norm_name(x) for x in b.get("includes") or []}
    if norm_name(b["canonical_name"]) in inc_a or norm_name(a["canonical_name"]) in inc_b:
        return ["rollup_member"]
    ka, kb = norm_name(a["canonical_name"]), norm_name(b["canonical_name"])
    short, long_ = sorted((ka, kb), key=len)
    why = []
    if len(short) >= 2 and short in long_:
        why.append("substring")
    if {norm_name(x) for x in a.get("aliases") or []} & {kb} or {norm_name(x) for x in b.get("aliases") or []} & {ka}:
        why.append("alias")
    ea, eb = set(a["evidence_ids"]), set(b["evidence_ids"])
    if ea and eb and len(ea & eb) / min(len(ea), len(eb)) >= 0.5:
        why.append("evidence_overlap")
    return why


def pair_kind(a: dict, b: dict, why: list[str]) -> str:
    """'duplicate': same core name (only decoration words differ), an alias, or largely shared records - probably one
    interest twice. 'narrower': only one name contains the other and the longer one adds a specific word, with their
    own records ('러닝' / '러닝화'): a broad and a narrower interest, kept on purpose (consolidate._same)."""
    from app.profiler.identity import core_key
    if why != ["substring"]:
        return "duplicate"
    ca, cb = core_key(a["canonical_name"]), core_key(b["canonical_name"])
    return "duplicate" if ca and ca == cb else "narrower"


def _script(name: str) -> str:
    hangul = any("가" <= ch <= "힣" for ch in name)
    latin = any(ch.isascii() and ch.isalpha() for ch in name)
    return "mixed" if hangul and latin else "hangul" if hangul else "latin" if latin else "other"


def pairs(path: Path, names_out: Path | None) -> list[dict]:
    """Structure of every flagged pair, without any name: which rule flagged it, categories, sources, how the names
    relate (extra words of the longer name: generic/decoration words are shown, specific words only counted),
    evidence overlap. With names_out the names go to a private file (0600) for a person to read locally."""
    from app.profiler.identity import DECORATION
    from app.profiler.quality import GENERIC_WORDS, name_words

    doc = json.loads(path.read_text(encoding="utf-8"))
    interests = doc["model"]["interests"]
    evidence = {e["evidence_id"]: e for e in doc["evidence"]}
    out, private = [], []
    for a, b in itertools.combinations(interests, 2):
        why = pair_flags(a, b)
        if not why or why == ["rollup_member"]:
            continue
        short, long_ = sorted((a, b), key=lambda i: len(norm_name(i["canonical_name"])))
        extra = [w for w in name_words(long_["canonical_name"]) if w not in set(name_words(short["canonical_name"]))]
        ea, eb = set(a["evidence_ids"]), set(b["evidence_ids"])
        out.append({
            "pair": len(out) + 1, "flags": why, "kind": pair_kind(a, b, why),
            "categories": [a["categories"][0], b["categories"][0]],
            "sub_categories": [a.get("sub_category"), b.get("sub_category")],
            "sources": [a.get("source"), b.get("source")],
            "scripts": [_script(a["canonical_name"]), _script(b["canonical_name"])],
            "support_days": [a.get("support_days"), b.get("support_days")],
            "evidence": [len(ea), len(eb)], "shared_evidence": len(ea & eb),
            "longer_name_extra_words": [w if w in GENERIC_WORDS or w in DECORATION else "<specific>" for w in extra],
            "has_role_suffix": ["(" in a["canonical_name"], "(" in b["canonical_name"]],
            "rollup": [bool(a.get("includes")), bool(b.get("includes"))],
            "name_words": [len(name_words(a["canonical_name"])), len(name_words(b["canonical_name"]))],
            "culture": [a.get("culture"), b.get("culture")],
            # members of roll-ups: sizes and shared (subset = one leaning is a narrower part of the other)
            "includes": [len(a.get("includes") or []), len(b.get("includes") or []),
                         len({norm_name(x) for x in a.get("includes") or []} & {norm_name(x) for x in b.get("includes") or []})],
            "evidence_kinds": [dict(Counter(evidence[e]["source_type"] for e in a["evidence_ids"] if e in evidence)),
                               dict(Counter(evidence[e]["source_type"] for e in b["evidence_ids"] if e in evidence))],
        })
        private.append({"pair": len(out), "a": a["canonical_name"], "b": b["canonical_name"],
                        "a_aliases": a.get("aliases"), "b_aliases": b.get("aliases")})
    if names_out is not None:
        _private_write(names_out, json.dumps(private, ensure_ascii=False, indent=1))
    return out


def score(path: Path) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    model, evidence = doc["model"], {e["evidence_id"]: e for e in doc["evidence"]}
    interests = model["interests"]
    names = [i["canonical_name"] for i in interests]
    redundant = hierarchy = narrower = flagged = 0
    for a, b in itertools.combinations(interests, 2):
        why = pair_flags(a, b)
        if why == ["rollup_member"]:
            hierarchy += 1  # a Cultural-Affinity roll-up and one of its members: intended, not a duplicate
        elif why:
            flagged += 1  # the metric before 2026-11-19 counted all of these as redundant
            if pair_kind(a, b, why) == "narrower":
                narrower += 1
            else:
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
        "redundant_pairs": redundant, "narrower_pairs": narrower, "flagged_pairs_old_metric": flagged,
        "rollup_member_pairs": hierarchy, "generic": sum(is_generic(x) for x in names),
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
    b.add_argument("--concurrency", type=int, default=1, help="model calls in flight (needs OLLAMA_NUM_PARALLEL >= it)")
    b.add_argument("--defer", action="store_true", help="descriptions after the save, as the server does (2026-11-20)")
    s = sub.add_parser("score")
    s.add_argument("files", nargs="+")
    pp = sub.add_parser("pairs")
    pp.add_argument("file")
    pp.add_argument("--names-out", help="private file (0600) that also gets the names, for a person to read")
    args = ap.parse_args()
    if args.cmd == "build":
        build(args)
    elif args.cmd == "pairs":
        for row in pairs(Path(args.file), Path(args.names_out) if args.names_out else None):
            print(json.dumps(row, ensure_ascii=False))
    else:
        for f in args.files:
            print(json.dumps(score(Path(f)), ensure_ascii=False))


if __name__ == "__main__":
    main()
