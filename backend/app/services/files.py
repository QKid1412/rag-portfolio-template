"""Where original files live: the local disk, or a private Cloudflare R2 bucket.

Two kinds of file are kept: uploaded documents and the avatar. Each is
addressed by a kind and a server-made name (`<document id>.pdf`,
`avatar.png`); a name that doesn't match `NAME` is refused, so a visitor- or
owner-supplied file name can never become a path or an object key.

Without the `R2_*` settings files go to `UPLOAD_DIR` and `PROFILE_DIR`, as
before. With them, files go to the bucket under `documents/` and `profile/`
and survive a free-plan restart. The bucket stays private: the app reads
objects with its own key and streams them to the owner; nothing links to R2.

Nothing here logs file contents, object keys with their bucket, or keys.
"""

from __future__ import annotations

import logging
import re
import shutil
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import settings

log = logging.getLogger("uvicorn.error")

KINDS = ("documents", "profile")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}\.(txt|md|pdf|docx|png|jpg|webp)")
CHUNK = 64 * 1024

R2_REQUIRED = ("r2_access_key_id", "r2_secret_access_key", "r2_bucket_name")


class StorageError(RuntimeError):
    """File storage failed. The message is safe to show the owner."""


def check_name(kind: str, name: str) -> None:
    if kind not in KINDS or not NAME.fullmatch(name or ""):
        raise ValueError("Invalid stored file name.")


def r2_settings_state() -> str:
    """"off", "on", or "partial" (some R2 settings set, not enough to use it)."""
    endpoint = settings.r2_endpoint_url.strip() or settings.r2_account_id.strip()
    values = [getattr(settings, name).strip() for name in R2_REQUIRED] + [endpoint]
    if all(values):
        return "on"
    return "partial" if any(values) else "off"


class LocalFiles:
    """Files on the local disk (UPLOAD_DIR, PROFILE_DIR)."""

    backend = "local"

    @staticmethod
    def directory(kind: str) -> Path:
        # Read the settings on each use, not once: the storage object lives
        # for the whole process and must follow UPLOAD_DIR / PROFILE_DIR.
        return {"documents": settings.upload_dir, "profile": settings.profile_dir}[kind]

    def path(self, kind: str, name: str) -> Path:
        check_name(kind, name)
        directory = self.directory(kind)
        directory.mkdir(parents=True, exist_ok=True)
        return directory / name

    def put(self, kind: str, name: str, source: Path, content_type: str) -> None:
        target = self.path(kind, name)
        if Path(source).resolve() != target.resolve():
            shutil.copyfile(source, target)

    def exists(self, kind: str, name: str) -> bool:
        return self.path(kind, name).is_file()

    def delete(self, kind: str, name: str) -> None:
        self.path(kind, name).unlink(missing_ok=True)

    @contextmanager
    def local_copy(self, kind: str, name: str) -> Iterator[Path]:
        path = self.path(kind, name)
        if not path.is_file():
            raise FileNotFoundError(name)
        yield path

    def iter_bytes(self, kind: str, name: str) -> Iterator[bytes]:
        path = self.path(kind, name)
        if not path.is_file():
            raise FileNotFoundError(name)
        return _iter_file(path)

    def ping(self) -> bool:
        return True


def _iter_file(path: Path) -> Iterator[bytes]:
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            yield chunk


class R2Files:
    """Files in a private R2 bucket, through R2's S3-compatible API."""

    backend = "r2"

    def __init__(self, client, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    @classmethod
    def from_settings(cls) -> "R2Files":
        import boto3
        from botocore.config import Config

        endpoint = settings.r2_endpoint_url.strip() or (
            f"https://{settings.r2_account_id.strip()}.r2.cloudflarestorage.com"
        )
        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=settings.r2_access_key_id.strip(),
            aws_secret_access_key=settings.r2_secret_access_key.strip(),
            region_name="auto",
            config=Config(
                signature_version="s3v4",
                connect_timeout=5,
                read_timeout=30,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )
        return cls(client, settings.r2_bucket_name.strip())

    @staticmethod
    def key(kind: str, name: str) -> str:
        check_name(kind, name)
        return f"{kind}/{name}"

    @contextmanager
    def _errors(self, action: str) -> Iterator[None]:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            yield
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                raise FileNotFoundError(action) from None
            # The code only: the message can name the bucket and the key.
            raise StorageError(f"File storage refused to {action} ({code or 'error'}).") from None
        except BotoCoreError as exc:
            raise StorageError(
                f"Can't reach file storage to {action} ({exc.__class__.__name__})."
            ) from None

    def put(self, kind: str, name: str, source: Path, content_type: str) -> None:
        key = self.key(kind, name)
        with self._errors("store the file"), Path(source).open("rb") as body:
            self.client.put_object(
                Bucket=self.bucket, Key=key, Body=body, ContentType=content_type
            )

    def exists(self, kind: str, name: str) -> bool:
        key = self.key(kind, name)
        try:
            with self._errors("check the file"):
                self.client.head_object(Bucket=self.bucket, Key=key)
        except FileNotFoundError:
            return False
        return True

    def delete(self, kind: str, name: str) -> None:
        key = self.key(kind, name)
        with self._errors("delete the file"):
            self.client.delete_object(Bucket=self.bucket, Key=key)

    @contextmanager
    def local_copy(self, kind: str, name: str) -> Iterator[Path]:
        """Download to a private temporary file, removed afterwards."""
        with tempfile.TemporaryDirectory(prefix="portfolio-") as directory:
            target = Path(directory) / name
            with target.open("wb") as handle:
                for chunk in self.iter_bytes(kind, name):
                    handle.write(chunk)
            yield target

    def iter_bytes(self, kind: str, name: str) -> Iterator[bytes]:
        key = self.key(kind, name)
        with self._errors("read the file"):
            body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        return self._stream(body)

    def _stream(self, body) -> Iterator[bytes]:
        try:
            with self._errors("read the file"):
                yield from body.iter_chunks(CHUNK)
        finally:
            body.close()

    def ping(self) -> bool:
        try:
            with self._errors("check the bucket"):
                self.client.head_bucket(Bucket=self.bucket)
            return True
        except (StorageError, FileNotFoundError):
            return False


_files: LocalFiles | R2Files | None = None
_lock = threading.Lock()
_ping: tuple[float, bool] = (0.0, True)
PING_SECONDS = 60


def get_files() -> LocalFiles | R2Files:
    """R2 when it is configured, else the local disk."""
    global _files
    with _lock:
        if _files is None:
            _files = R2Files.from_settings() if r2_settings_state() == "on" else LocalFiles()
        return _files


def set_files(files: LocalFiles | R2Files | None) -> None:
    """Swap the file storage (tests); None goes back to the settings."""
    global _files, _ping
    with _lock:
        _files = files
        _ping = (0.0, True)


def status() -> dict:
    """For the health check. Pinging R2 is cached, so probes stay cheap."""
    global _ping
    state = r2_settings_state()
    if state == "partial":
        return {"backend": "local", "reachable": True, "problem": (
            "R2 is only partly configured (R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, "
            "R2_BUCKET_NAME, and R2_ACCOUNT_ID or R2_ENDPOINT_URL are all needed), "
            "so uploads are kept on the local disk."
        )}
    files = get_files()
    if files.backend == "local":
        return {"backend": "local", "reachable": True, "problem": None}
    checked, reachable = _ping
    if time.monotonic() - checked > PING_SECONDS:
        reachable = files.ping()
        _ping = (time.monotonic(), reachable)
    return {
        "backend": "r2",
        "reachable": reachable,
        "problem": None if reachable else "File storage (R2) can't be reached.",
    }


# -- moving existing files into R2 ---------------------------------------------
#
#   python -m app.services.files copy-to-r2 [--from backend/data] [--apply]
#
# Copies the uploads listed in uploads/registry.json and the avatar from the
# local data folder into the configured R2 bucket. A dry run unless --apply.
# Never overwrites an object that already exists, and never deletes or changes
# the local files. Content-folder documents are skipped: they come from git.


def plan_copy(data_dir: Path, target) -> tuple[list[tuple[str, str, Path]], list[str]]:
    """(files to copy as (kind, name, path), notes)."""
    import json

    todo: list[tuple[str, str, Path]] = []
    notes: list[str] = []
    registry_path = data_dir / "uploads" / "registry.json"
    try:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        registry = {}
        notes.append(f"No readable {registry_path}; no documents to copy.")
    documents = registry.get("documents", {}) if isinstance(registry, dict) else {}
    for record in documents.values() if isinstance(documents, dict) else []:
        record = record if isinstance(record, dict) else {}
        name = record.get("stored_filename") or ""
        if record.get("source") == "content":
            continue
        if not NAME.fullmatch(name):
            notes.append(f"Skipped a record with an unexpected file name ({record.get('id')}).")
            continue
        path = data_dir / "uploads" / name
        if not path.is_file():
            notes.append(f"Missing locally, not copied: {record.get('filename') or name}")
        elif target.exists("documents", name):
            notes.append(f"Already in the bucket: {record.get('filename') or name}")
        else:
            todo.append(("documents", name, path))
    for name in (f"{kind}{suffix}" for kind in ("avatar", "share") for suffix in (".jpg", ".png", ".webp")):
        path = data_dir / "profile" / name
        if path.is_file() and not target.exists("profile", name):
            todo.append(("profile", name, path))
    return todo, notes


def _content_type(name: str) -> str:
    from app.services.upload_checks import CONTENT_TYPES

    suffix = Path(name).suffix.lower()
    images = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}
    return CONTENT_TYPES.get(suffix) or images.get(suffix, "application/octet-stream")


def main(argv: list[str] | None = None) -> None:
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="python -m app.services.files")
    sub = parser.add_subparsers(dest="command", required=True)
    copy = sub.add_parser("copy-to-r2", help="copy local uploads and the avatar into R2")
    copy.add_argument("--from", dest="source", help="data folder holding uploads/ and profile/")
    copy.add_argument("--apply", action="store_true", help="copy; without it, a dry run")
    args = parser.parse_args(argv)

    if r2_settings_state() != "on":
        sys.exit("R2 isn't configured. Set the R2_* values in .env first.")
    target = get_files()
    data_dir = Path(args.source).resolve() if args.source else settings.upload_dir.parent
    try:
        todo, notes = plan_copy(data_dir, target)
        for note in notes:
            print(f"note: {note}")
        for kind, name, path in todo:
            print(f"{'copy' if args.apply else 'would copy'}: {kind}/{name} ({path.stat().st_size} bytes)")
        if not args.apply:
            print(f"Dry run: {len(todo)} file(s) to copy. Add --apply to copy them.")
            return
        for kind, name, path in todo:
            target.put(kind, name, path, _content_type(name))
        print(f"Copied {len(todo)} file(s). Local files were not changed.")
    except StorageError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
