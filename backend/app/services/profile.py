from __future__ import annotations

import json
from pathlib import Path

from fastapi import UploadFile

from app.config import settings

ALLOWED_AVATAR_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


class ProfileService:
    """Stores the single public avatar used by this self-hosted instance."""

    def __init__(self) -> None:
        self.directory = settings.profile_dir
        self.directory.mkdir(parents=True, exist_ok=True)
        self.metadata_path = self.directory / "profile.json"

    def _load(self) -> dict:
        if self.metadata_path.exists():
            return json.loads(self.metadata_path.read_text(encoding="utf-8"))
        return {}

    def _save(self, data: dict) -> None:
        self.metadata_path.write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

    def public_profile(self) -> dict:
        data = self._load()
        filename = data.get("avatar_filename")
        avatar_url = (
            "/api/v1/profile/avatar"
            if filename and (self.directory / filename).exists()
            else None
        )
        return {
            "avatar_url": avatar_url,
            "title": data.get("title"),
            "brief": data.get("brief"),
        }

    def save_settings(self, title: str, brief: str) -> dict:
        """Persist the public chat page title and intro text."""
        data = self._load()
        data["title"] = title.strip() or None
        data["brief"] = brief.strip() or None
        self._save(data)
        return self.public_profile()

    async def save_avatar(self, upload: UploadFile) -> dict:
        suffix = ALLOWED_AVATAR_TYPES.get(upload.content_type or "")
        if not suffix:
            raise ValueError("Avatar must be a PNG, JPEG, or WebP image.")

        content = await upload.read()
        if not content:
            raise ValueError("Avatar file is empty.")
        if len(content) > settings.avatar_max_bytes:
            raise ValueError("Avatar must be 2 MB or smaller.")

        data = self._load()
        previous = data.get("avatar_filename")
        if previous:
            (self.directory / previous).unlink(missing_ok=True)

        filename = f"avatar{suffix}"
        (self.directory / filename).write_bytes(content)
        data["avatar_filename"] = filename
        self._save(data)
        return self.public_profile()

    def avatar_path(self) -> Path | None:
        data = self._load()
        filename = data.get("avatar_filename")
        if not filename:
            return None
        path = self.directory / filename
        return path if path.exists() else None

    def delete_avatar(self) -> None:
        data = self._load()
        filename = data.get("avatar_filename")
        if filename:
            (self.directory / filename).unlink(missing_ok=True)
        data.pop("avatar_filename", None)
        self._save(data)
