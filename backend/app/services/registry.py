from __future__ import annotations

import json
from pathlib import Path

from app.config import settings
from app.services.document_parser import utc_now_iso

REGISTRY_FILE = "registry.json"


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

    def documents_for_levels(
        self, level_ids: set[str], fallback_level_id: str | None
    ) -> list[str]:
        """IDs of documents whose effective level is in `level_ids`.

        A document with no assignment — or one pointing at a level the owner
        has since deleted — is treated as belonging to `fallback_level_id`.
        """
        allowed: list[str] = []
        for doc in self.list_documents():
            level_id = doc.get("level_id") or fallback_level_id
            if level_id in level_ids:
                allowed.append(doc["id"])
        return allowed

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
            "order": len(self._data["documents"]),
            "status": "indexed",
            "uploaded_at": utc_now_iso(),
        }
        self._data["documents"][document_id] = record
        self._save()
        return record

    def update(self, document_id: str, **fields) -> dict:
        """Patch a record with the provided fields. Unknown ids raise KeyError."""
        record = self._data["documents"].get(document_id)
        if record is None:
            raise KeyError(f"Document '{document_id}' not found.")
        record.update({k: v for k, v in fields.items() if v is not None})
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
