"""Private on-disk storage for the single user's extract and profile (dir 0700, files 0600)."""

import json
import os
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
        for path in (self.profile_path, self.extract_path, self.profile_path.with_suffix(".tmp"), self.extract_path.with_suffix(".tmp")):
            path.unlink(missing_ok=True)
