"""Run stages 1-3 on a Takeout file and save interests to data/processed.

    python scripts/run_inference.py data/raw/takeout/watch-history.html --dry-run
    python scripts/run_inference.py data/raw/takeout/watch-history.html
"""
from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from yeay_profiler.aggregate import aggregate_channels, aggregate_music, aggregate_videos
from yeay_profiler.filtering import filter_events
from yeay_profiler.inference import prompts
from yeay_profiler.inference.inputs import InputLimits, build_music_input, build_video_input
from yeay_profiler.parsing.takeout import parse_takeout

OUT = Path("data/processed/interests.json")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--dry-run", action="store_true", help="build inputs and count tokens only")
    ap.add_argument("--no-music", action="store_true")
    args = ap.parse_args()
    load_dotenv()

    events, _ = parse_takeout(args.path)
    kept, _ = filter_events(events)
    limits = InputLimits()

    if args.dry_run:
        vin = build_video_input(aggregate_channels(kept), aggregate_videos(kept), limits)
        min_ = build_music_input(aggregate_music(kept), limits)
        for name, p, sysp in (("youtube", vin, prompts.VIDEO_SYSTEM), ("music", min_, prompts.MUSIC_SYSTEM)):
            kinds = {}
            for e in p.lookup.values():
                kinds[e.kind] = kinds.get(e.kind, 0) + 1
            msg = f"{name}: items={kinds} chars={len(p.text) + len(sysp)}"
            try:
                import anthropic
                n = anthropic.Anthropic().messages.count_tokens(
                    model="claude-opus-5-5", system=sysp,
                    messages=[{"role": "user", "content": prompts.user_message(p.text)}],
                ).input_tokens
                msg += f" input_tokens={n}"
            except Exception as exc:  # no key yet -> chars only
                msg += f" (token count unavailable: {type(exc).__name__})"
            print(msg)
        return 0

    from yeay_profiler.inference.client import make_llm
    from yeay_profiler.inference.pipeline import infer_interests, save_interests

    import time

    llm, chunk_size = make_llm()
    print(f"model: {llm.model_id}  chunk_size: {chunk_size}")
    t0 = time.perf_counter()
    res = infer_interests(
        kept, llm, limits, include_music=not args.no_music, chunk_size=chunk_size,
        progress=lambda m: print(f"  [{time.perf_counter() - t0:6.0f}s] {m}", flush=True),
    )
    print(f"done in {time.perf_counter() - t0:.0f}s, llm calls: {res.llm_calls}")
    save_interests(res.interests, OUT)
    print(f"cache hits: {res.from_cache}  inputs: {res.input_sizes}")
    if llm.last_usage:
        u = llm.last_usage
        print(f"last call usage: {u}")
    if res.dropped_interests:
        print(f"dropped (no valid evidence / duplicate): {res.dropped_interests}")
    for i in res.interests:
        bad = f"  !bad ids {i.dropped_evidence_ids}" if i.dropped_evidence_ids else ""
        print(f"[{"music" if i.source == "youtube_music" else "video"}] {i.category:<12} {i.name:<28} {i.confidence:<6} "
              f"evidence={len(i.evidence)} days={i.support_days}{bad}")
    print(f"saved {len(res.interests)} interests -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
