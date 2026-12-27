"""Checks on an uploaded file before anything stores or parses it.

- The size limit is enforced while the file is received, so an oversized
  upload never fills the disk.
- The content must match the extension (a PDF starts `%PDF-`, a DOCX is a
  Word zip, text has no NUL bytes); a renamed binary is refused.
- The owner's file name is display text only. It is cleaned here, and the
  stored name is always made by the server (see `app.services.files`).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
import zipfile
from pathlib import Path
from typing import BinaryIO

CHUNK = 64 * 1024
# A DOCX expands when unzipped; refuse one that expands absurdly (a zip bomb).
DOCX_MAX_EXPANSION = 40
DOCX_MAX_ENTRIES = 2000
# And never more than this, however large the file: the server has 512 MB.
DOCX_MAX_UNPACKED = 100 * 1024 * 1024

CONTENT_TYPES = {
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

IMAGE_SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
}


def megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):g} MB"


def receive(stream: BinaryIO, target: Path, max_bytes: int) -> tuple[int, str]:
    """Copy `stream` to `target`, refusing more than `max_bytes`.

    Returns the size and the SHA-256 of what was written.
    """
    digest = hashlib.sha256()
    size = 0
    with target.open("wb") as handle:
        while chunk := stream.read(CHUNK):
            size += len(chunk)
            if size > max_bytes:
                raise ValueError(f"The file is larger than {megabytes(max_bytes)}.")
            digest.update(chunk)
            handle.write(chunk)
    if size == 0:
        raise ValueError("The file is empty.")
    return size, digest.hexdigest()


def check_document(path: Path, suffix: str) -> None:
    """Refuse a file whose content doesn't match its extension."""
    with path.open("rb") as handle:
        head = handle.read(8192)
    if suffix == ".pdf":
        if not head.startswith(b"%PDF-"):
            raise ValueError("This isn't a PDF file.")
    elif suffix == ".docx":
        _check_docx(path)
    elif suffix in {".txt", ".md"}:
        if b"\x00" in head:
            raise ValueError("This looks like a binary file, not text.")
    else:
        raise ValueError(f"Unsupported file type '{suffix}'.")


def _check_docx(path: Path) -> None:
    if not zipfile.is_zipfile(path):
        raise ValueError("This isn't a Word (.docx) file.")
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > DOCX_MAX_ENTRIES:
            raise ValueError("This Word file has too many parts.")
        if "word/document.xml" not in {entry.filename for entry in entries}:
            raise ValueError("This isn't a Word (.docx) file.")
        expanded = sum(entry.file_size for entry in entries)
        if expanded > min(DOCX_MAX_UNPACKED, DOCX_MAX_EXPANSION * max(1, path.stat().st_size)):
            raise ValueError("This Word file expands to an unreasonable size.")


def check_image(content: bytes, suffix: str) -> None:
    """Refuse a public image whose bytes aren't the image type it claims."""
    if suffix == ".webp":
        ok = content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    else:
        ok = any(content.startswith(sig) for sig in IMAGE_SIGNATURES.get(suffix, ()))
    if not ok:
        raise ValueError("The image doesn't match its type.")


_UNSAFE = re.compile(r"[\x00-\x1f\x7f<>:\"|?*]")


def clean_filename(name: str | None, limit: int = 120) -> str:
    """A display name: no directories, control characters, or extreme length."""
    name = unicodedata.normalize("NFC", name or "")
    name = re.split(r"[\\/]", name)[-1]
    name = _UNSAFE.sub("", name)
    name = " ".join(name.split()).strip(". ")
    if len(name) > limit:
        stem, dot, suffix = name.rpartition(".")
        name = (stem[: limit - len(suffix) - 1] + dot + suffix) if dot and len(suffix) <= 8 else name[:limit]
    return name or "document"
