"""The content folder: documents that ship with the code.

Files in `content/` are indexed at startup, so a host that wipes its disk on
every restart (Render's free plan) still has something to answer from. They
are ordinary documents once indexed: listed in the console, searchable, and
gated by level like an upload.

Layout:

    content/
      about.md              -> the entry level
      work/experience.md    -> the level whose id (or name) is "work"
      _drafts/notes.md      -> ignored: names starting with _ or .
      README.md             -> ignored

Syncing is idempotent. A file is re-indexed only when its bytes change; a
file removed from the folder is removed from the index; uploads made in the
console are never touched. Each file keeps a stable id derived from its path,
so a level or name the owner changed in the console survives a restart on a
host with a persistent disk.
"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from app.config import settings
from app.services.document_parser import SUPPORTED_EXTENSIONS

log = logging.getLogger("uvicorn.error")

SOURCE = "content"
ID_PREFIX = "content-"
IGNORED_NAMES = {"readme.md", "readme.txt"}


@dataclass
class SyncResult:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: int = 0
    failed: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"{len(self.added)} added, {len(self.updated)} updated, "
            f"{len(self.removed)} removed, {self.unchanged} unchanged, "
            f"{len(self.failed)} failed"
        )


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _ignored(name: str) -> bool:
    return name.startswith(("_", ".")) or name.lower() in IGNORED_NAMES


def content_files(root: Path) -> list[tuple[str, Path, str | None]]:
    """(relative path, file, level folder) for every file to index.

    Files directly in `root` have no level folder; files one folder down use
    that folder's name. Deeper nesting is not read: a level is one folder.
    """
    found: list[tuple[str, Path, str | None]] = []
    if not root.is_dir():
        return found
    for entry in sorted(root.iterdir()):
        if _ignored(entry.name):
            continue
        if entry.is_file() and entry.suffix.lower() in SUPPORTED_EXTENSIONS:
            found.append((entry.name, entry, None))
        elif entry.is_dir():
            for child in sorted(entry.iterdir()):
                if (
                    child.is_file()
                    and not _ignored(child.name)
                    and child.suffix.lower() in SUPPORTED_EXTENSIONS
                ):
                    found.append((f"{entry.name}/{child.name}", child, entry.name))
    return found


def match_level(folder: str | None, levels) -> str | None:
    """The level a folder names: by id, or by the level's name as a slug."""
    if not folder:
        return None
    for level in levels:
        if folder == level.id:
            return level.id
    wanted = _slug(folder)
    for level in levels:
        if wanted and wanted == _slug(level.name):
            return level.id
    return None


def document_id_for(relative_path: str) -> str:
    return ID_PREFIX + hashlib.sha1(relative_path.encode("utf-8")).hexdigest()[:16]


def sync_content(ingestion, root: Path, levels) -> SyncResult:
    """Bring the index in line with the content folder. See module docstring."""
    result = SyncResult()
    registry = ingestion.registry
    registry.reload()
    existing = {
        record["content_path"]: record
        for record in registry.list_documents()
        if record.get("source") == SOURCE and record.get("content_path")
    }
    # With a database the records outlive the index (a wiped disk), so an
    # unchanged file still needs indexing when its vectors are gone.
    indexed = ingestion.vector_store.chunks_per_document()

    for relative, path, folder in content_files(root):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        record = existing.pop(relative, None)
        stored_ok = record and (settings.upload_dir / record["stored_filename"]).exists()
        in_index = record and indexed.get(record["id"])
        if record and stored_ok and in_index and record.get("content_hash") == digest:
            result.unchanged += 1
            continue

        level_id = match_level(folder, levels)
        if folder and level_id is None:
            log.warning(
                "content/%s/ matches no level id or name; its files go to the entry level.",
                folder,
            )
        keep: dict = {}
        if record:
            # Changed on disk: re-index, but keep what the owner set in the console.
            keep = {
                "level_id": record.get("level_id"),
                "display_name": record.get("display_name"),
                "order": record.get("order"),
            }
            level_id = keep["level_id"]
            ingestion.vector_store.delete_document(record["id"])
            (settings.upload_dir / record["stored_filename"]).unlink(missing_ok=True)

        document_id = document_id_for(relative)
        stored_filename = f"{document_id}{path.suffix.lower()}"
        stored_path = settings.upload_dir / stored_filename
        shutil.copyfile(path, stored_path)
        try:
            ingestion._index_file(
                document_id=document_id,
                stored_path=stored_path,
                stored_filename=stored_filename,
                original_name=path.name,
                level_id=level_id,
                # A summary costs a model call per file per restart; the
                # console shows the file name instead.
                summarize=False,
            )
            registry.update(
                document_id, source=SOURCE, content_path=relative, content_hash=digest, **keep
            )
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the rest
            stored_path.unlink(missing_ok=True)
            registry.remove(document_id)
            # The reason only: an exception's text could quote the file.
            reason = str(exc) if isinstance(exc, ValueError) else exc.__class__.__name__
            log.warning("Could not index content/%s: %s", relative, reason)
            result.failed.append(relative)
            continue
        (result.updated if record else result.added).append(relative)

    for relative, record in existing.items():
        ingestion.delete_document(record["id"])
        result.removed.append(relative)

    return result
