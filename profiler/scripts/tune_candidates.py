"""Compare candidate-step prompt variants on a few chunks (local model).

    python scripts/tune_candidates.py <html> --variant v2 --chunks 3 [--think]

Prints: specificity (share of non-generic names), lexical grounding of
evidence, duplicates, time. Results are cached, so re-running is free.
"""
from __future__ import annotations

import argparse
import statistics
import time
from pathlib import Path

from yeay_profiler.aggregate import aggregate_channels, aggregate_videos
from yeay_profiler.filtering import filter_events
from yeay_profiler.inference import prompts
from yeay_profiler.inference.client import OllamaInterestLLM
from yeay_profiler.inference.inputs import build_video_input
from yeay_profiler.inference.pipeline import DEFAULT_CACHE_DIR, _call_cached
from yeay_profiler.inference.quality import grounding, is_generic, norm_name
from yeay_profiler.inference.schema import LLMCandidateList
from yeay_profiler.parsing.takeout import parse_takeout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--variant", default="v2", choices=sorted(prompts.CANDIDATE_VARIANTS))
    ap.add_argument("--chunks", type=int, default=3)
    ap.add_argument("--think", action="store_true")
    ap.add_argument("--show", action="store_true", help="print candidate names")
    args = ap.parse_args()

    events, _ = parse_takeout(args.path)
    kept, _ = filter_events(events)
    vin = build_video_input(aggregate_channels(kept), aggregate_videos(kept))
    parts = vin.chunks(60)[: args.chunks]
    llm = OllamaInterestLLM(think=args.think)
    system = prompts.VIDEO_SYSTEM + prompts.CANDIDATE_VARIANTS[args.variant]

    cands, t0 = [], time.perf_counter()
    for part in parts:
        out, _ = _call_cached(llm, system, prompts.user_message(part.text), DEFAULT_CACHE_DIR,
                              schema=LLMCandidateList)
        for c in out.interests:
            texts = [f"{part.lookup[e].label} {part.lookup[e].detail or ''}" for e in c.evidence_ids
                     if e in part.lookup]
            cands.append((c.name, texts))
    elapsed = time.perf_counter() - t0

    names = [n for n, _ in cands]
    specific = [(n, t) for n, t in cands if not is_generic(n)]
    g = [x for x in (grounding(n, t) for n, t in specific) if x is not None]
    dup = len(names) - len({norm_name(n) for n in names})
    print(f"variant={args.variant} think={args.think} chunks={len(parts)} time={elapsed:.0f}s")
    print(f"candidates={len(names)} specific={len(specific)} ({len(specific) / max(len(names), 1):.0%}) "
          f"duplicates={dup} grounding(mean)={statistics.mean(g) if g else 0:.0%}")
    if args.show:
        for n, t in cands:
            gr = grounding(n, t)
            print(f"  {'G' if is_generic(n) else ' '} {n}  [{len(t)} ev{'' if gr is None else f', {gr:.0%} grounded'}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
