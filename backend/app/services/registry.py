from __future__ import annotations

import json
from pathlib import Path

from app.config import settings
from app.services.document_parser import utc_now_iso

REGISTRY_FILE = "registry.json"


# Fields `update` may set back to None, by passing "".
CLEARABLE = {"invitation_id", "error"}

# An upload's life: the record exists (pending), the file is being stored
# (uploading), text is being extracted and embedded (processing), then it is
# searchable (ready) or not (failed, with `error`; the stored file is kept so
# the owner can retry). Only ready documents are ever shown to visitors.
STATUSES = ("pending", "uploading", "processing", "ready", "failed")
UNFINISHED = ("pending", "uploading", "processing")


def normalize(record: dict) -> dict:
    """Records written before upload states said "indexed" for ready."""
    if record.get("status") in (None, "indexed"):
        record["status"] = "ready"
    return record


def is_ready(record: dict) -> bool:
    return record.get("status", "ready") in ("ready", "indexed")


class DocumentRegistry:
    """Document metadata, including which level each document belongs to.

    Level assignment lives here rather than in the vector store's chunk
    metadata, so re-assigning a document is a metadata edit and never requires
    re-embedding it.
    """

    def __init__(self, upload_dir: Path | None = None) -> None:
        self.upload_dir = upload_dir or settings.upload_dir
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.upload_dir / REGISTRY_FILE
        self._data = self._load()

    def _load(self) -> dict:
        if self.registry_path.exists():
            try:
                data = json.loads(self.registry_path.read_text(encoding="utf-8"))
                data.setdefault("documents", {})
                for record in data["documents"].values():
                    normalize(record)
                return data
            except (json.JSONDecodeError, OSError):
                return {"documents": {}}
        return {"documents": {}}

    def _save(self) -> None:
        self.registry_path.write_text(
            json.dumps(self._data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def reload(self) -> None:
        self._data = self._load()

    # -- reads -----------------------------------------------------------

    def list_documents(self) -> list[dict]:
        """All documents, ordered by explicit order then upload time."""
        documents = list(self._data["documents"].values())
        return sorted(
            documents,
            key=lambda d: (d.get("order", 0), d.get("uploaded_at", "")),
        )

    def get(self, document_id: str) -> dict | None:
        return self._data["documents"].get(document_id)

    def total_chunks(self) -> int:
        return sum(doc.get("chunk_count", 0) for doc in self.list_documents())

    # -- writes ----------------------------------------------------------

    def add(
        self,
        document_id: str,
        filename: str,
        stored_filename: str,
        size_bytes: int,
        chunk_count: int,
        summary: str | None = None,
        level_id: str | None = None,
        display_name: str | None = None,
        invitation_id: str | None = None,
        status: str = "ready",
    ) -> dict:
        record = {
            "id": document_id,
            "filename": filename,
            "display_name": display_name or filename,
            "stored_filename": stored_filename,
            "size_bytes": size_bytes,
            "chunk_count": chunk_count,
            "summary": summary,
            "level_id": level_id,
            # Set when only one invitation's holders may read this document.
            "invitation_id": invitation_id,
            "order": len(self._data["documents"]),
            "status": status,
            "uploaded_at": utc_now_iso(),
        }
        self._data["documents"][document_id] = record
        self._save()
        return record

    def update(self, document_id: str, **fields) -> dict:
        """Patch a record with the provided fields. Unknown ids raise KeyError.

        None leaves a field alone; for the fields that may be cleared, an
        empty string clears it.
        """
        record = self._data["documents"].get(document_id)
        if record is None:
            raise KeyError(f"Document '{document_id}' not found.")
        for key, value in fields.items():
            if value is None:
                continue
            record[key] = None if (key in CLEARABLE and value == "") else value
        self._save()
        return record

    def reorder(self, ordered_ids: list[str]) -> None:
        """Apply an explicit display order; unlisted documents keep their place."""
        for position, document_id in enumerate(ordered_ids):
            record = self._data["documents"].get(document_id)
            if record is not None:
                record["order"] = position
        self._save()

    def remove(self, document_id: str) -> dict | None:
        record = self._data["documents"].pop(document_id, None)
        if record:
            self._save()
        return record


def make_registry() -> DocumentRegistry:
    """The database-backed registry when DATABASE_URL is set, else the file."""
    from app.db import get_database

    if get_database() is not None:
        from app.db.sql_documents import SqlDocumentRegistry

        return SqlDocumentRegistry()
    return DocumentRegistry()
