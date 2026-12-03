"""Installed themes ("skins"): whole visitor interfaces, found on disk.

A skin is a folder `frontend/skins/<id>/` holding `skin.js` (the interface),
`skin.css` (its styles), and `skin.json` (its name and description). Adding
one means adding a folder; nothing here or in the console needs to change.
See skins-guide.md.

The id doubles as a URL path segment, so it is checked against a strict
pattern and against the folder actually existing before it is ever used.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from app.config import ROOT_DIR
from app.models.schemas import SkinInfo

SKINS_DIR = ROOT_DIR / "frontend" / "skins"
DEFAULT_SKIN = "classic"
SKIN_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")

log = logging.getLogger("uvicorn.error")


def _manifest(folder: Path) -> dict:
    path = folder / "skin.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        log.warning("%s is not valid JSON; using the folder name.", path)
        return {}


def list_skins(directory: Path | None = None) -> list[SkinInfo]:
    """Every installed skin, the default first, then by name."""
    root = directory or SKINS_DIR
    if not root.is_dir():
        return []
    skins: list[SkinInfo] = []
    for folder in root.iterdir():
        if not (folder.is_dir() and SKIN_ID.match(folder.name)):
            continue
        if not (folder / "skin.js").is_file():
            continue
        manifest = _manifest(folder)
        skins.append(
            SkinInfo(
                id=folder.name,
                name=str(manifest.get("name") or folder.name.title())[:40],
                description=str(manifest.get("description") or "")[:200],
                palettes=bool(manifest.get("palettes", False)),
            )
        )
    return sorted(skins, key=lambda s: (s.id != DEFAULT_SKIN, s.name.lower()))


def skin_exists(skin_id: str | None, directory: Path | None = None) -> bool:
    if not skin_id or not SKIN_ID.match(skin_id):
        return False
    return ((directory or SKINS_DIR) / skin_id / "skin.js").is_file()


def resolve_skin(configured: str | None, directory: Path | None = None) -> str:
    """The configured skin if it is installed, else the default.

    A skin folder deleted after it was chosen must not leave visitors with
    a blank page.
    """
    return configured if skin_exists(configured, directory) else DEFAULT_SKIN
