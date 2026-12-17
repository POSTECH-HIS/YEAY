#!/usr/bin/env python3
"""One-time move after the rename TopicFlow -> CueTube (2026-12-17): the code moved from topicflow/ to cuetube/.

`git pull` moves only the files git tracks. What it does not track stays in topicflow/: backend/.env, the venvs
(backend/.venv, backend/.venv-diar), the session database and profiles (backend/data/), the OAuth client (data/),
frontend/node_modules and frontend/dist. This script moves them to the same place under cuetube/:

    cd ~/projects/termproj && python3 cuetube/scripts/move_from_topicflow.py --dry-run   # shows what it would do
    cd ~/projects/termproj && python3 cuetube/scripts/move_from_topicflow.py

Stop the server first. It only renames (same disk: nothing is copied), never overwrites: an entry that exists on both
sides is left in topicflow/ and listed. Python caches (__pycache__, .pytest_cache) are deleted instead of moved: they
are rebuilt. Empty folders left behind are removed; topicflow/ disappears once nothing is left in it.
A moved venv works with `.venv/bin/python -m ...` (how the server, tests and docs start it); its other bin/ scripts
(pip, pytest) still name the old path: use `.venv/bin/python -m pip`.
"""

import argparse
import os
import shutil
import sys
from pathlib import Path

CACHES = {"__pycache__", ".pytest_cache"}


def move(src: Path, dst: Path, dry_run: bool) -> tuple[list[Path], list[Path]]:
    """Moves everything under src into dst. Returns (moved, left behind because dst already has it)."""
    moved: list[Path] = []
    left: list[Path] = []

    def merge(s: Path, d: Path) -> None:
        for entry in sorted(s.iterdir()):
            target = d / entry.name
            if entry.name in CACHES and entry.is_dir() and not entry.is_symlink():
                if not dry_run:
                    shutil.rmtree(entry)
                continue
            if not target.exists() and not target.is_symlink():
                moved.append(entry)
                if not dry_run:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.rename(entry, target)
            elif entry.is_dir() and not entry.is_symlink() and target.is_dir() and not target.is_symlink():
                merge(entry, target)
            else:
                left.append(entry)

    merge(src, dst)
    if not dry_run:
        for folder in sorted((p for p in src.rglob("*") if p.is_dir() and not p.is_symlink()), key=lambda p: len(p.parts), reverse=True):
            if not any(folder.iterdir()):
                folder.rmdir()
        if not any(src.iterdir()):
            src.rmdir()
    return moved, left


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="only list what would move")
    root = Path(__file__).resolve().parents[2]
    parser.add_argument("--root", type=Path, default=root, help=f"the git checkout (default {root})")
    args = parser.parse_args()
    src, dst = args.root / "topicflow", args.root / "cuetube"
    if not src.is_dir():
        print("topicflow/ is not there: nothing to move.")
        return 0
    if not dst.is_dir():
        print("cuetube/ is missing: run `git pull` first.", file=sys.stderr)
        return 1
    moved, left = move(src, dst, args.dry_run)
    verb = "would move" if args.dry_run else "moved"
    for p in moved:
        print(f"{verb}: {p.relative_to(args.root)} -> cuetube/{p.relative_to(src)}")
    for p in left:
        print(f"left (cuetube/ has it already): {p.relative_to(args.root)}")
    if not moved and not left:
        print("nothing to move.")
    if not args.dry_run:
        print("topicflow/ removed." if not src.exists() else "topicflow/ still holds the entries listed as left.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
