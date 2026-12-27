from __future__ import annotations

import logging
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from fastapi import UploadFile

from app.config import settings
from app.llm.factory import get_provider, scrub
from app.rag import saved_index
from app.rag.vector_store import VectorStore
from app.services.ai_config import resolve_ai_config
from app.services.document_parser import (
    SUPPORTED_EXTENSIONS,
    chunk_sections,
    extract_text,
    new_document_id,
    normalize_text,
)
from app.services.files import StorageError, get_files
from app.services.registry import UNFINISHED, is_ready, make_registry
from app.services.upload_checks import CONTENT_TYPES, check_document, clean_filename, receive

log = logging.getLogger("uvicorn.error")

SIGNATURE_FILE = "embedding_signature.txt"
# `source` of documents synced from the content folder (app/rag/content.py).
SOURCE_CONTENT = "content"
CONTENT_ID_PREFIX = "content-"


def _describe(exc: BaseException | None) -> str:
    """A failure reason safe to store and show: never content or secrets."""
    if exc is None:
        return ""
    if isinstance(exc, (ValueError, StorageError)):
        return scrub(str(exc))
    if isinstance(exc, FileNotFoundError):
        return "the stored file is missing"
    return exc.__class__.__name__


class IngestionService:
    """Checks, stores, embeds, and registers uploaded documents."""

    def __init__(self) -> None:
        self.registry = make_registry()
        self.vector_store = VectorStore()
        self.files = get_files()
        settings.upload_dir.mkdir(parents=True, exist_ok=True)
        settings.portfolio_dir.mkdir(parents=True, exist_ok=True)

    # -- embedding-space bookkeeping -------------------------------------

    @property
    def _signature_path(self) -> Path:
        return settings.portfolio_dir / SIGNATURE_FILE

    def index_signature(self) -> str | None:
        """Which embedding model produced the current index, if anything has."""
        path = self._signature_path
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8").strip() or None

    def record_signature(self) -> None:
        self._signature_path.write_text(
            resolve_ai_config().embedding_signature, encoding="utf-8"
        )

    def reindex_required(self) -> bool:
        """True when the index was built with a different embedding model.

        Vectors from different models are not comparable, so retrieval would be
        meaningless (or error on a dimension mismatch) until documents are
        re-indexed.
        """
        existing = self.index_signature()
        if not existing or not self.registry.list_documents():
            return False
        return existing != resolve_ai_config().embedding_signature

    # -- ingestion -------------------------------------------------------

    def ingest_upload(self, upload: UploadFile, level_id: str | None = None) -> dict:
        """Check, store, then index an upload. See `registry.UNFINISHED`.

        A file that fails the checks (type, size, content) raises ValueError
        and leaves nothing behind. Once it passes, the record exists: if
        storing or indexing then fails, the record says so (`failed`, with
        `error`) and the owner can retry or delete it.
        """
        original_name = clean_filename(upload.filename)
        suffix = Path(original_name).suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Unsupported file type '{suffix}'. "
                f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
            )

        with tempfile.TemporaryDirectory(prefix="portfolio-upload-") as directory:
            staged = Path(directory) / f"upload{suffix}"
            size, digest = receive(upload.file, staged, settings.upload_max_bytes)
            check_document(staged, suffix)

            document_id = new_document_id()
            stored_filename = f"{document_id}{suffix}"
            self.registry.add(
                document_id=document_id,
                filename=original_name,
                stored_filename=stored_filename,
                size_bytes=size,
                chunk_count=0,
                level_id=level_id,
                status="pending",
            )
            self.registry.update(
                document_id,
                status="uploading",
                sha256=digest,
                content_type=CONTENT_TYPES[suffix],
            )
            try:
                self.files.put("documents", stored_filename, staged, CONTENT_TYPES[suffix])
            except Exception as exc:  # noqa: BLE001 - recorded on the document
                return self._fail(document_id, "Couldn't store the file", exc)
        return self.process(document_id)

    def process(self, document_id: str) -> dict:
        """Extract, embed and summarize a stored upload: ready or failed."""
        record = self.registry.update(document_id, status="processing", error="")
        try:
            with self.source_file(record) as path:
                chunk_count, summary = self._embed(document_id, path, record["filename"])
        except Exception as exc:  # noqa: BLE001 - recorded on the document
            # Never leave half a document searchable.
            self.vector_store.delete_document(document_id)
            return self._fail(document_id, "Couldn't index it", exc)
        return self.registry.update(
            document_id, status="ready", chunk_count=chunk_count, summary=summary
        )

    def retry(self, document_id: str) -> dict:
        """Index a failed upload again from its stored file."""
        record = self.registry.get(document_id)
        if not record:
            raise KeyError(f"Document '{document_id}' not found.")
        if record.get("status") != "failed":
            raise ValueError("Only a failed document can be retried.")
        if record.get("source") != SOURCE_CONTENT and not self.files.exists(
            "documents", record["stored_filename"]
        ):
            return self._fail(
                document_id,
                "The file never reached storage",
                None,
                hint="Delete it and upload it again.",
            )
        return self.process(document_id)

    def recover_interrupted(self) -> int:
        """At startup: an upload a restart left half-way is marked failed."""
        count = 0
        for record in self.registry.list_documents():
            if record.get("status") in UNFINISHED:
                self.registry.update(
                    record["id"],
                    status="failed",
                    error="Interrupted by a restart. Retry it.",
                )
                count += 1
        return count

    def _fail(
        self, document_id: str, what: str, exc: BaseException | None, hint: str = ""
    ) -> dict:
        detail = _describe(exc)
        message = f"{what}: {detail}" if detail else what
        if hint:
            message = f"{message}. {hint}"
        log.warning("Document %s failed: %s", document_id, message)
        return self.registry.update(
            document_id, status="failed", error=message[:300], chunk_count=0
        )

    @contextmanager
    def source_file(self, record: dict) -> Iterator[Path]:
        """A readable local path for a document's original file.

        Content-folder documents keep a local copy (re-copied at every
        start); uploads come from the file storage.
        """
        if record.get("source") == SOURCE_CONTENT:
            path = settings.upload_dir / record["stored_filename"]
            if not path.is_file():
                raise FileNotFoundError(record["stored_filename"])
            yield path
            return
        with self.files.local_copy("documents", record["stored_filename"]) as path:
            yield path

    def _embed(
        self, document_id: str, path: Path, filename: str, summarize: bool = True
    ) -> tuple[int, str | None]:
        raw_text = normalize_text(extract_text(path))
        chunks = chunk_sections(
            raw_text,
            chunk_size=settings.chunk_size,
            overlap=settings.chunk_overlap,
        )
        if not chunks:
            raise ValueError("No readable text found in the document.")
        # Summarize first, so the vectors appear only once the rest is done.
        summary = get_provider().summarize(raw_text) if summarize else None
        self.vector_store.delete_document(document_id)
        chunk_count = self.vector_store.add_chunks(
            document_id=document_id,
            filename=filename,
            chunks=chunks,
        )
        self.record_signature()
        if not document_id.startswith(CONTENT_ID_PREFIX):
            saved_index.save(self.vector_store, document_id)
        return chunk_count, summary

    def _index_file(
        self,
        document_id: str,
        stored_path: Path,
        stored_filename: str,
        original_name: str,
        level_id: str | None,
        summarize: bool = True,
    ) -> dict:
        """Index a file already on the local disk (the content folder)."""
        chunk_count, summary = self._embed(document_id, stored_path, original_name, summarize)
        return self.registry.add(
            document_id=document_id,
            filename=original_name,
            stored_filename=stored_filename,
            size_bytes=stored_path.stat().st_size,
            chunk_count=chunk_count,
            summary=summary,
            level_id=level_id,
        )

    def reindex_all(self) -> int:
        """Rebuild every ready document's vectors from its stored file.

        Needed after switching embedding model, since the old and new vector
        spaces are incompatible. Registry metadata (tier, name, order) is
        preserved. A document whose file can't be read is marked failed.
        """
        rebuilt = 0
        for record in self.registry.list_documents():
            if not is_ready(record):
                continue
            try:
                with self.source_file(record) as path:
                    chunk_count, _ = self._embed(
                        record["id"], path, record["filename"], summarize=False
                    )
            except Exception as exc:  # noqa: BLE001 - one file must not stop the rest
                self.vector_store.delete_document(record["id"])
                self._fail(record["id"], "Couldn't re-index it", exc)
                continue
            self.registry.update(record["id"], chunk_count=chunk_count)
            rebuilt += 1

        self.record_signature()
        return rebuilt

    def delete_document(self, document_id: str) -> dict:
        """Remove the original file, its vectors (and their copy), and its record.

        The file goes first: if storage can't delete it, nothing else is
        removed and the owner can try again.
        """
        record = self.registry.get(document_id)
        if not record:
            raise KeyError(f"Document '{document_id}' not found.")

        if record.get("source") == SOURCE_CONTENT:
            (settings.upload_dir / record["stored_filename"]).unlink(missing_ok=True)
        else:
            self.files.delete("documents", record["stored_filename"])
        self.vector_store.delete_document(document_id)
        self.registry.remove(document_id)
        return record

    def list_documents(self) -> tuple[list[dict], int]:
        return self.registry.list_documents(), self.registry.total_chunks()

    def documents_by_id(self) -> dict[str, dict]:
        return {doc["id"]: doc for doc in self.registry.list_documents()}
