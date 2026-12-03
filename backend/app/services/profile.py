from __future__ import annotations

import json
import tempfile
from pathlib import Path

from fastapi import UploadFile

from app.config import settings
from app.services.files import get_files
from app.services.upload_checks import check_image

ALLOWED_AVATAR_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
MEDIA_TYPES = {suffix: media for media, suffix in ALLOWED_AVATAR_TYPES.items()}
AVATAR_NAMES = tuple(f"avatar{suffix}" for suffix in ALLOWED_AVATAR_TYPES.values())


class ProfileService:
    """The single public avatar, kept in the file storage (disk or R2).

    `profile.json` remembers which avatar file is current. On a host that
    loses its disk it is gone after a restart while R2 still has the image,
    so the avatar is then found by looking for it, once.
    """

    def __init__(self) -> None:
        self.directory = settings.profile_dir
        self.directory.mkdir(parents=True, exist_ok=True)
        self.metadata_path = self.directory / "profile.json"
        # The avatar's stored name, "" for none, None for "not looked up yet".
        self._current: str | None = None

    @property
    def files(self):
        return get_files()

    def _load(self) -> dict:
        if self.metadata_path.exists():
            try:
                return json.loads(self.metadata_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
        return {}

    def _save(self, data: dict) -> None:
        self.metadata_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def avatar_name(self) -> str | None:
        if self._current is None:
            recorded = self._load().get("avatar_filename")
            candidates = [recorded] if recorded in AVATAR_NAMES else list(AVATAR_NAMES)
            self._current = next(
                (name for name in candidates if self.files.exists("profile", name)), ""
            )
        return self._current or None

    def public_profile(self) -> dict:
        return {"avatar_url": "/api/v1/profile/avatar" if self.avatar_name() else None}

    async def save_avatar(self, upload: UploadFile) -> dict:
        suffix = ALLOWED_AVATAR_TYPES.get(upload.content_type or "")
        if not suffix:
            raise ValueError("Avatar must be a PNG, JPEG, or WebP image.")

        content = await upload.read(settings.avatar_max_bytes + 1)
        if not content:
            raise ValueError("Avatar file is empty.")
        if len(content) > settings.avatar_max_bytes:
            raise ValueError("Avatar must be 2 MB or smaller.")
        check_image(content, suffix)

        name = f"avatar{suffix}"
        with tempfile.TemporaryDirectory(prefix="portfolio-avatar-") as directory:
            staged = Path(directory) / name
            staged.write_bytes(content)
            self.files.put("profile", name, staged, MEDIA_TYPES[suffix])
        for other in AVATAR_NAMES:
            if other != name:
                self.files.delete("profile", other)

        data = self._load()
        data["avatar_filename"] = name
        self._save(data)
        self._current = name
        return self.public_profile()

    def avatar_stream(self) -> tuple[object, str] | None:
        """The avatar's bytes and media type, or None."""
        name = self.avatar_name()
        if not name:
            return None
        try:
            stream = self.files.iter_bytes("profile", name)
        except FileNotFoundError:
            self._current = None
            return None
        return stream, MEDIA_TYPES[Path(name).suffix]

    def delete_avatar(self) -> None:
        for name in AVATAR_NAMES:
            self.files.delete("profile", name)
        data = self._load()
        data.pop("avatar_filename", None)
        self._save(data)
        self._current = ""
