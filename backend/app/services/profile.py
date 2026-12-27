from __future__ import annotations

import json
import tempfile
from pathlib import Path

from fastapi import UploadFile

from app.config import settings
from app.services.files import get_files
from app.services.upload_checks import check_image

IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
MEDIA_TYPES = {suffix: media for media, suffix in IMAGE_TYPES.items()}


class PublicImage:
    """One public image of the owner's, kept in the file storage (disk or R2):
    the avatar ("avatar") or the picture in link previews ("share").

    `profile.json` remembers which file is current. On a host that loses its
    disk it is gone after a restart while R2 still has the image, so it is
    then found by looking for it, once.
    """

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.names = tuple(f"{kind}{suffix}" for suffix in IMAGE_TYPES.values())
        self.directory = settings.profile_dir
        self.directory.mkdir(parents=True, exist_ok=True)
        self.metadata_path = self.directory / "profile.json"
        # The stored name, "" for none, None for "not looked up yet".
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

    def _write(self, data: dict) -> None:
        self.metadata_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def name(self) -> str | None:
        if self._current is None:
            recorded = self._load().get(f"{self.kind}_filename")
            candidates = [recorded] if recorded in self.names else list(self.names)
            self._current = next(
                (name for name in candidates if self.files.exists("profile", name)), ""
            )
        return self._current or None

    @property
    def url(self) -> str | None:
        return f"/api/v1/profile/{self.kind}" if self.name() else None

    async def save(self, upload: UploadFile) -> str | None:
        """Replace the image. Returns its address."""
        suffix = IMAGE_TYPES.get(upload.content_type or "")
        if not suffix:
            raise ValueError("The image must be a PNG, JPEG, or WebP image.")

        content = await upload.read(settings.avatar_max_bytes + 1)
        if not content:
            raise ValueError("The image file is empty.")
        if len(content) > settings.avatar_max_bytes:
            raise ValueError("The image must be 2 MB or smaller.")
        check_image(content, suffix)

        name = f"{self.kind}{suffix}"
        with tempfile.TemporaryDirectory(prefix="portfolio-image-") as directory:
            staged = Path(directory) / name
            staged.write_bytes(content)
            self.files.put("profile", name, staged, MEDIA_TYPES[suffix])
        for other in self.names:
            if other != name:
                self.files.delete("profile", other)

        data = self._load()
        data[f"{self.kind}_filename"] = name
        self._write(data)
        self._current = name
        return self.url

    def stream(self) -> tuple[object, str] | None:
        """The image's bytes and media type, or None."""
        name = self.name()
        if not name:
            return None
        try:
            stream = self.files.iter_bytes("profile", name)
        except FileNotFoundError:
            self._current = None
            return None
        return stream, MEDIA_TYPES[Path(name).suffix]

    def delete(self) -> None:
        for name in self.names:
            self.files.delete("profile", name)
        data = self._load()
        data.pop(f"{self.kind}_filename", None)
        self._write(data)
        self._current = ""
