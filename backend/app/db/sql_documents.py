"""Document metadata in the `documents` table.

Same records as `DocumentRegistry` (dicts with `level_id`, `order`, ...), so
callers don't know which one they have. Keys without a column are kept in
`extra`.
"""

from __future__ import annotations

from app.config import settings
from app.db import require
from app.db.connection import Cursor, dumps, loads
from app.services.document_parser import utc_now_iso
from app.services.registry import CLEARABLE, DocumentRegistry, normalize

_COLUMNS = {
    "id", "filename", "display_name", "stored_filename", "size_bytes", "chunk_count",
    "summary", "level_id", "invitation_id", "order", "status", "uploaded_at",
}


def to_record(row: dict) -> dict:
    return normalize({
        **loads(row["extra"], {}),
        "id": row["id"],
        "filename": row["filename"],
        "display_name": row["display_name"],
        "stored_filename": row["stored_filename"],
        "size_bytes": row["size_bytes"],
        "chunk_count": row["chunk_count"],
        "summary": row["summary"],
        "level_id": row["tier_id"],
        "invitation_id": row["invitation_id"],
        "order": row["position"],
        "status": row["status"],
        "uploaded_at": row["uploaded_at"],
    })


def upsert_document(cursor: Cursor, record: dict) -> None:
    extra = {k: v for k, v in record.items() if k not in _COLUMNS}
    cursor.execute(
        "INSERT INTO documents (id, filename, display_name, stored_filename, size_bytes,"
        " chunk_count, summary, tier_id, invitation_id, position, status, uploaded_at, extra)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (id) DO UPDATE SET filename = excluded.filename,"
        " display_name = excluded.display_name, stored_filename = excluded.stored_filename,"
        " size_bytes = excluded.size_bytes, chunk_count = excluded.chunk_count,"
        " summary = excluded.summary, tier_id = excluded.tier_id,"
        " invitation_id = excluded.invitation_id, position = excluded.position,"
        " status = excluded.status, uploaded_at = excluded.uploaded_at, extra = excluded.extra",
        (
            record["id"],
            record.get("filename") or "",
            record.get("display_name") or record.get("filename") or "",
            record.get("stored_filename") or "",
            int(record.get("size_bytes") or 0),
            int(record.get("chunk_count") or 0),
            record.get("summary"),
            record.get("level_id"),
            record.get("invitation_id"),
            int(record.get("order") or 0),
            record.get("status") or "ready",
            record.get("uploaded_at") or utc_now_iso(),
            dumps(extra),
        ),
    )


class SqlDocumentRegistry(DocumentRegistry):
    def __init__(self) -> None:  # noqa: D107 - no file to load
        self.upload_dir = settings.upload_dir
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    def reload(self) -> None:
        return None

    def list_documents(self) -> list[dict]:
        rows = require().fetchall("SELECT * FROM documents ORDER BY position, uploaded_at, id")
        return [to_record(row) for row in rows]

    def get(self, document_id: str) -> dict | None:
        row = require().fetchone("SELECT * FROM documents WHERE id = %s", (document_id,))
        return to_record(row) if row else None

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
        with require().transaction() as cursor:
            count = cursor.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"]
            existing = cursor.execute(
                "SELECT * FROM documents WHERE id = %s", (document_id,)
            ).fetchone()
            record = {
                # Re-adding an id (a changed content-folder file) keeps the
                # owner's extra fields until the caller updates them.
                **(loads(existing["extra"], {}) if existing else {}),
                "id": document_id,
                "filename": filename,
                "display_name": display_name or filename,
                "stored_filename": stored_filename,
                "size_bytes": size_bytes,
                "chunk_count": chunk_count,
                "summary": summary,
                "level_id": level_id,
                "invitation_id": invitation_id,
                "order": int(count),
                "status": status,
                "uploaded_at": utc_now_iso(),
            }
            upsert_document(cursor, record)
        return record

    def update(self, document_id: str, **fields) -> dict:
        with require().transaction() as cursor:
            row = cursor.execute(
                "SELECT * FROM documents WHERE id = %s", (document_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Document '{document_id}' not found.")
            record = to_record(row)
            for key, value in fields.items():
                if value is None:
                    continue
                record[key] = None if (key in CLEARABLE and value == "") else value
            upsert_document(cursor, record)
        return record

    def reorder(self, ordered_ids: list[str]) -> None:
        with require().transaction() as cursor:
            for position, document_id in enumerate(ordered_ids):
                cursor.execute(
                    "UPDATE documents SET position = %s WHERE id = %s", (position, document_id)
                )

    def remove(self, document_id: str) -> dict | None:
        with require().transaction() as cursor:
            row = cursor.execute(
                "SELECT * FROM documents WHERE id = %s", (document_id,)
            ).fetchone()
            if row is None:
                return None
            cursor.execute("DELETE FROM documents WHERE id = %s", (document_id,))
        return to_record(row)
