"""Parse a real Takeout file locally and print aggregate stats only.

Titles/channels are NOT printed unless --show-failures is passed (failure
samples include raw text, for debugging the parser on your own machine).

    python scripts/inspect_takeout.py "path/to/시청 기록.html"
"""
from __future__ import annotations

import argparse
import resource
import sys
import time
from collections import Counter
from pathlib import Path

from yeay_profiler.aggregate import aggregate_channels, aggregate_music, aggregate_videos
from yeay_profiler.filtering import FilterConfig, filter_events
from yeay_profiler.parsing.takeout import parse_takeout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--show-failures", action="store_true")
    args = ap.parse_args()

    size_mb = args.path.stat().st_size / 1e6
    t0 = time.perf_counter()
    events, report = parse_takeout(args.path)
    elapsed = time.perf_counter() - t0
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3)

    print(f"file: {size_mb:.1f} MB, parsed in {elapsed:.2f}s, peak RSS {peak_mb:.0f} MB")
    print(f"cells: {report.total_cells}  parsed: {report.parsed}  "
          f"skipped(non-watch): {report.skipped}  failed: {report.failed}")
    for k, v in sorted(report.counts.items()):
        print(f"  {k}: {v}")
    if report.tz_fallbacks:
        print(f"tz fallbacks (assumed Asia/Seoul): {dict(report.tz_fallbacks)}")

    if events:
        ts = sorted(e.watched_at for e in events)
        print(f"range: {ts[0].isoformat()} → {ts[-1].isoformat()}")
        by_month = Counter(e.watched_at.strftime("%Y-%m") for e in events)
        print("per month (last 8):")
        for m in sorted(by_month)[-8:]:
            print(f"  {m}: {by_month[m]}")
        print(f"unique videos: {len({e.video_id for e in events if e.video_id})}, "
              f"unique channels: {len({e.channel_url for e in events if e.channel_url})}, "
              f"no channel: {sum(e.channel_url is None for e in events)}")

    if args.show_failures:
        for f in report.failures:
            print(f"[{f.reason}] {f.raw_text}")

    # ---- stage 2: study-period filter + aggregation (counts only) ----
    kept, frep = filter_events(events)
    print(f"\n[study filter {FilterConfig().start} ~ {FilterConfig().end} KST]")
    print(f"kept {frep.kept}/{frep.total}  excluded: {dict(frep.excluded)}  by product: {dict(frep.kept_by_product)}")
    for w in frep.coverage_warnings:
        print(f"  WARNING: {w}")

    artists = aggregate_music(kept)
    videos = aggregate_videos(kept)
    channels = aggregate_channels(kept)

    def dist(stats, label):
        days = [s.active_days for s in stats]
        print(f"{label}: {len(stats)}  active_days>=3: {sum(d >= 3 for d in days)}  "
              f">=7: {sum(d >= 7 for d in days)}  top active_days: {days[:5]}")

    dist(artists, "music artists")
    dist(channels, "youtube channels")
    print(f"youtube unique videos: {len(videos)}  rewatched (>=2 days): {sum(v.active_days >= 2 for v in videos)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
