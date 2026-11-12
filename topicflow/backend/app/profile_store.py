"""Private on-disk storage for extracts and profiles (dirs 0700, files 0600)."""

import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

from .profile_schemas import ExtractIn, Profile


class ProfileStore:
    def __init__(self, directory: Path):
        self.dir = directory
        self.profile_path = directory / "profile.json"
        self.extract_path = directory / "youtube_extract.json"

    def _ensure_dir(self) -> None:
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)

    def _write_private(self, path: Path, text: str) -> None:
        self._ensure_dir()
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)  # atomic

    def save_extract(self, extract: ExtractIn) -> None:
        self._write_private(self.extract_path, extract.model_dump_json())

    def load_extract(self) -> ExtractIn | None:
        if not self.extract_path.is_file():
            return None
        return ExtractIn.model_validate_json(self.extract_path.read_text(encoding="utf-8"))

    def has_extract(self) -> bool:
        return self.extract_path.is_file()

    def save_profile(self, profile: Profile) -> None:
        self._write_private(self.profile_path, profile.model_dump_json(indent=1))

    def load_profile(self) -> Profile | None:
        if not self.profile_path.is_file():
            return None
        try:
            return Profile.model_validate(json.loads(self.profile_path.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            return None

    def delete_all(self) -> None:
        from .usermodel.store import UserModelStore  # the slot's User Model database goes with it

        UserModelStore(self.dir).delete()
        for path in (self.profile_path, self.extract_path, self.profile_path.with_suffix(".tmp"), self.extract_path.with_suffix(".tmp")):
            path.unlink(missing_ok=True)


class ProfileLibrary:
    """Several named profiles (one per person), each in its own ProfileStore under profiles/<id>/.

    profiles.json holds the slot list and which one is active. Files from the single-profile layout
    (PROFILE_DIR/profile.json, youtube_extract.json) are moved into a first slot on first use.
    """

    MAX_PROFILES = 10

    def __init__(self, directory: Path):
        self.dir = directory
        self.index_path = directory / "profiles.json"
        self._legacy = ProfileStore(directory)

    # ---- index ----

    def _load(self) -> dict:
        if self.index_path.is_file():
            try:
                index = json.loads(self.index_path.read_text(encoding="utf-8"))
                if isinstance(index.get("profiles"), list):
                    return index
            except (ValueError, OSError):
                pass
        index = {"active": None, "profiles": []}
        if self._legacy.profile_path.is_file() or self._legacy.extract_path.is_file():
            slot = self._new_slot(index, "기본 프로필")
            target = self.store(slot["id"])
            for src, dst in ((self._legacy.profile_path, target.profile_path), (self._legacy.extract_path, target.extract_path)):
                if src.is_file():
                    os.replace(src, dst)
            self._save(index)
        return index

    def _save(self, index: dict) -> None:
        self._legacy._write_private(self.index_path, json.dumps(index, ensure_ascii=False, indent=1))

    def _new_slot(self, index: dict, name: str) -> dict:
        taken = {p["id"] for p in index["profiles"]}
        slot_id = next(i for i in iter(lambda: secrets.token_hex(4), None) if i not in taken)
        slot = {"id": slot_id, "name": name, "created_at": datetime.now(timezone.utc).isoformat()}
        parent = self.dir / "profiles"
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(parent, 0o700)
        self.store(slot_id)._ensure_dir()
        index["profiles"].append(slot)
        index["active"] = slot_id
        return slot

    # ---- slots ----

    def slots(self) -> list[dict]:
        return self._load()["profiles"]

    def active_id(self) -> str | None:
        return self._load()["active"]

    def store(self, slot_id: str) -> ProfileStore:
        return ProfileStore(self.dir / "profiles" / slot_id)

    def active_store(self) -> ProfileStore | None:
        active = self.active_id()
        return self.store(active) if active else None

    def create(self, name: str) -> dict:
        index = self._load()
        if len(index["profiles"]) >= self.MAX_PROFILES:
            raise ValueError("too_many_profiles")
        slot = self._new_slot(index, name)
        self._save(index)
        return slot

    def _find(self, index: dict, slot_id: str) -> dict:
        slot = next((p for p in index["profiles"] if p["id"] == slot_id), None)
        if slot is None:
            raise KeyError(slot_id)
        return slot

    def activate(self, slot_id: str) -> None:
        index = self._load()
        self._find(index, slot_id)
        index["active"] = slot_id
        self._save(index)

    def rename(self, slot_id: str, name: str) -> None:
        index = self._load()
        self._find(index, slot_id)["name"] = name
        self._save(index)

    def remove(self, slot_id: str) -> None:
        index = self._load()
        index["profiles"].remove(self._find(index, slot_id))
        if index["active"] == slot_id:
            index["active"] = index["profiles"][0]["id"] if index["profiles"] else None
        store = self.store(slot_id)
        store.delete_all()
        if store.dir.is_dir():
            store.dir.rmdir()
        self._save(index)
