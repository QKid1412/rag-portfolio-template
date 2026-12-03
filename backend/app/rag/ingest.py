from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import UploadFile

from app.config import settings
from app.llm.factory import get_provider
from app.rag.vector_store import VectorStore
from app.services.ai_config import resolve_ai_config
from app.services.document_parser import (
    SUPPORTED_EXTENSIONS,
    chunk_sections,
    extract_text,
    new_document_id,
    normalize_text,
)
from app.services.registry import DocumentRegistry

SIGNATURE_FILE = "embedding_signature.txt"


class IngestionService:
    """Parses, chunks, embeds, and registers uploaded documents."""

    def __init__(self) -> None:
        self.registry = DocumentRegistry()
        self.vector_store = VectorStore()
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

    def ingest_upload(
        self, upload: UploadFile, level_id: str | None = None
    ) -> dict:
        original_name = upload.filename or "document"
        suffix = Path(original_name).suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Unsupported file type '{suffix}'. "
                f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
            )

        document_id = new_document_id()
        stored_filename = f"{document_id}{suffix}"
        stored_path = settings.upload_dir / stored_filename

        with stored_path.open("wb") as f:
            shutil.copyfileobj(upload.file, f)

        try:
            record = self._index_file(
                document_id=document_id,
                stored_path=stored_path,
                stored_filename=stored_filename,
                original_name=original_name,
                level_id=level_id,
            )
        except Exception:
            stored_path.unlink(missing_ok=True)
            raise
        return record

    def _index_file(
        self,
        document_id: str,
        stored_path: Path,
        stored_filename: str,
        original_name: str,
        level_id: str | None,
        summarize: bool = True,
    ) -> dict:
        raw_text = normalize_text(extract_text(stored_path))
        chunks = chunk_sections(
            raw_text,
            chunk_size=settings.chunk_size,
            overlap=settings.chunk_overlap,
        )
        if not chunks:
            raise ValueError("No readable text found in the uploaded document.")

        chunk_count = self.vector_store.add_chunks(
            document_id=document_id,
            filename=original_name,
            chunks=chunks,
        )
        summary = get_provider().summarize(raw_text) if summarize else None
        self.record_signature()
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
        """Rebuild every vector from the stored source files.

        Needed after switching embedding model, since the old and new vector
        spaces are incompatible. Registry metadata (level, name, order) is
        preserved.
        """
        rebuilt = 0
        for record in self.registry.list_documents():
            stored_path = settings.upload_dir / record["stored_filename"]
            if not stored_path.exists():
                continue

            self.vector_store.delete_document(record["id"])
            raw_text = normalize_text(extract_text(stored_path))
            chunks = chunk_sections(
                raw_text,
                chunk_size=settings.chunk_size,
                overlap=settings.chunk_overlap,
            )
            chunk_count = self.vector_store.add_chunks(
                document_id=record["id"],
                filename=record["filename"],
                chunks=chunks,
            )
            self.registry.update(record["id"], chunk_count=chunk_count)
            rebuilt += 1

        self.record_signature()
        return rebuilt

    def delete_document(self, document_id: str) -> dict:
        record = self.registry.get(document_id)
        if not record:
            raise KeyError(f"Document '{document_id}' not found.")

        stored_path = settings.upload_dir / record["stored_filename"]
        stored_path.unlink(missing_ok=True)
        self.vector_store.delete_document(document_id)
        self.registry.remove(document_id)
        return record

    def list_documents(self) -> tuple[list[dict], int]:
        return self.registry.list_documents(), self.registry.total_chunks()

    def documents_by_id(self) -> dict[str, dict]:
        return {doc["id"]: doc for doc in self.registry.list_documents()}
