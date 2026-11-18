"""Analysis worker: one participant, stages 1-3, progress to status.json.

    python -m yeay_profiler.worker P01            (started by the app via jobs.start_job)
"""
from __future__ import annotations

import argparse
import time
import traceback
from pathlib import Path

from dotenv import load_dotenv

from yeay_profiler.filtering import filter_events
from yeay_profiler.jobs import write_status
from yeay_profiler.parsing.takeout import parse_takeout
from yeay_profiler.participants import DEFAULT_ROOT, Participant


def run(p: Participant, llm=None, chunk_size: int | None = None, cache_dir: Path | None = None) -> int:
    from yeay_profiler.inference.client import make_llm
    from yeay_profiler.inference.pipeline import DEFAULT_CACHE_DIR, infer_interests, save_interests

    t0 = time.perf_counter()

    def progress(msg: str) -> None:
        print(f"[{time.perf_counter() - t0:6.0f}s] {msg}", flush=True)
        write_status(p, message=msg)

    try:
        progress("시청 기록 읽는 중")
        events, _ = parse_takeout(p.raw)
        kept, _ = filter_events(events)
        if llm is None:
            llm, chunk_size = make_llm()
        write_status(p, model=getattr(llm, "model_id", None))
        res = infer_interests(kept, llm, chunk_size=chunk_size, progress=progress,
                              cache_dir=cache_dir if cache_dir is not None else DEFAULT_CACHE_DIR)
        save_interests(res.interests, p.interests_path)
        write_status(p, state="done", message=f"관심사 {len(res.interests)}개",
                     seconds=round(time.perf_counter() - t0), llm_calls=res.llm_calls)
        print(f"done: {len(res.interests)} interests, {res.llm_calls} llm calls", flush=True)
        return 0
    except Exception as exc:  # report to the app instead of dying silently
        traceback.print_exc()
        write_status(p, state="failed", error=f"{type(exc).__name__}: {exc}")
        return 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pid")
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = ap.parse_args()
    load_dotenv()
    return run(Participant(args.pid, args.root))


if __name__ == "__main__":
    raise SystemExit(main())
