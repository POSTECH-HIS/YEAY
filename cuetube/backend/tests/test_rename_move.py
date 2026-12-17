"""scripts/move_from_topicflow.py: after the rename TopicFlow -> CueTube, the files git does not track move across."""

import importlib.util
import os
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "move_from_topicflow.py"


def _load():
    spec = importlib.util.spec_from_file_location("move_from_topicflow", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_untracked_files_move_and_nothing_is_overwritten(tmp_path):
    mod = _load()
    old, new = tmp_path / "topicflow", tmp_path / "cuetube"
    _write(old / "backend/.env", "SECRET=1")
    _write(old / "backend/.venv/bin/marker", "venv")
    os.symlink("marker", old / "backend/.venv/bin/python")
    _write(old / "backend/data/topicflow.db", "db")
    _write(old / "backend/app/__pycache__/x.pyc", "cache")
    _write(old / "frontend/node_modules/a/index.js", "js")
    _write(old / "frontend/dist/index.html", "old build")
    _write(new / "backend/app/main.py", "code")  # what git pull put there
    _write(new / "frontend/dist/index.html", "new build")  # exists on both sides: kept, listed

    moved, left = mod.move(old, new, dry_run=True)
    assert (old / "backend/.env").exists() and not (new / "backend/.env").exists()  # a dry run changes nothing

    moved, left = mod.move(old, new, dry_run=False)
    assert (new / "backend/.env").read_text() == "SECRET=1"
    assert os.readlink(new / "backend/.venv/bin/python") == "marker" and (new / "backend/.venv/bin/python").read_text() == "venv"
    assert (new / "backend/data/topicflow.db").read_text() == "db"
    assert (new / "frontend/node_modules/a/index.js").exists()
    assert (new / "frontend/dist/index.html").read_text() == "new build"
    assert left == [old / "frontend/dist/index.html"] and (old / "frontend/dist/index.html").read_text() == "old build"
    assert not (old / "backend").exists()  # emptied folders and caches are gone
    assert sorted(p.name for p in old.iterdir()) == ["frontend"]


def test_topicflow_disappears_when_everything_moved(tmp_path):
    mod = _load()
    old, new = tmp_path / "topicflow", tmp_path / "cuetube"
    _write(old / "backend/.env", "x")
    new.mkdir()
    moved, left = mod.move(old, new, dry_run=False)
    assert not old.exists() and left == [] and (new / "backend/.env").exists()
