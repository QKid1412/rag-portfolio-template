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
from app.models.schemas import SkinColor, SkinInfo

SKINS_DIR = ROOT_DIR / "frontend" / "skins"
DEFAULT_SKIN = "classic"
SKIN_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
HEX = re.compile(r"^#[0-9a-fA-F]{3,8}$")
MAX_COLORS = 12
# Appearance options a skin may declare (motion applies to every skin).
SKIN_OPTIONS = ("density", "width", "sidebar", "background", "accent", "chat")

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


def _colors(manifest: dict) -> list[SkinColor]:
    """The colour schemes a manifest lists, skipping malformed entries.

    Ids end up in an HTML attribute and in a CSS selector, so they get the
    same strict pattern as skin ids; swatches must be plain hex.
    """
    found: list[SkinColor] = []
    seen: set[str] = set()
    for entry in manifest.get("colors") or []:
        if not isinstance(entry, dict):
            continue
        color_id = str(entry.get("id") or "")
        if not SKIN_ID.match(color_id) or color_id in seen:
            continue
        seen.add(color_id)

        def hex_or_blank(key: str) -> str:
            value = str(entry.get(key) or "")
            return value if HEX.match(value) else ""

        found.append(
            SkinColor(
                id=color_id,
                name=str(entry.get("name") or color_id.title())[:40],
                swatch=hex_or_blank("swatch"),
                background=hex_or_blank("background"),
                text=hex_or_blank("text"),
            )
        )
        if len(found) == MAX_COLORS:
            break
    return found


def skin_info(skin_id: str | None, directory: Path | None = None) -> SkinInfo | None:
    """One installed skin, or None."""
    if not skin_exists(skin_id, directory):
        return None
    folder = (directory or SKINS_DIR) / str(skin_id)
    manifest = _manifest(folder)
    declared = manifest.get("options") or []
    return SkinInfo(
        id=folder.name,
        name=str(manifest.get("name") or folder.name.title())[:40],
        description=str(manifest.get("description") or "")[:200],
        colors=_colors(manifest),
        options=[option for option in SKIN_OPTIONS if option in declared],
        thumbnail=(
            f"/static/skins/{folder.name}/thumbnail.svg"
            if (folder / "thumbnail.svg").is_file()
            else ""
        ),
    )


def resolve_color(skin: SkinInfo | None, configured: str | None) -> str:
    """The configured colour scheme if the skin offers it, else its first.

    Blank when the skin has a single look.
    """
    if skin is None or not skin.colors:
        return ""
    ids = [color.id for color in skin.colors]
    return configured if configured in ids else ids[0]


def list_skins(directory: Path | None = None) -> list[SkinInfo]:
    """Every installed skin, the default first, then by name."""
    root = directory or SKINS_DIR
    if not root.is_dir():
        return []
    skins: list[SkinInfo] = []
    for folder in root.iterdir():
        if not (folder.is_dir() and SKIN_ID.match(folder.name)):
            continue
        info = skin_info(folder.name, root)
        if info is not None:
            skins.append(info)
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
