"""A copy of the search index in the database, read back at startup.

Chroma keeps the index on the local disk, which free hosts wipe at every
restart. With a database configured, each uploaded document's chunks and
vectors are saved there too, so a restart reads them back in one go, before
the site opens, instead of downloading and re-embedding every original
(app/rag/recovery.py, which still covers whatever has no usable copy).

- Only a cache. Saving is best effort: if it fails, the document still works
  and is re-embedded at the next restart.
- A copy counts only while its `recipe` matches: the same embedding model,
  chunk settings and chunking code. Anything else is rebuilt.
- Searching is unchanged: it still runs in Chroma, with the same vectors.
- Deleting a document deletes its copy, which holds the document's text
  (a foreign key in the table does it).
- Content-folder documents aren't copied; their files ship with the code.
"""

from __future__ import annotations

import base64
import hashlib
import logging
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.config import settings
from app.db import get_database, sql_index
from app.db.connection import dumps, loads
from app.services import document_parser
from app.services.ai_config import resolve_ai_config

log = logging.getLogger("uvicorn.error")

# Documents read from the database at a time, to keep memory flat.
BATCH = 10


@lru_cache(maxsize=1)
def _chunking_code() -> str:
    """Changes when the chunking code does, so nobody has to bump a version."""
    source = Path(document_parser.__file__).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(source).hexdigest()


def recipe() -> str:
    """What the vectors depend on besides the document itself."""
    parts = (
        resolve_ai_config().embedding_signature,
        str(settings.chunk_size),
        str(settings.chunk_overlap),
        _chunking_code(),
    )
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def pack(chunks: list[dict]) -> str:
    return dumps([
        {
            **chunk,
            # Chroma keeps 32-bit floats, so this loses nothing.
            "vector": base64.b64encode(
                np.asarray(chunk["vector"], dtype="<f4").tobytes()
            ).decode("ascii"),
        }
        for chunk in chunks
    ])


def unpack(text: str) -> list[dict]:
    """The chunks of a copy. Raises ValueError when it can't be used."""
    chunks = loads(text)
    if not isinstance(chunks, list) or not chunks:
        raise ValueError("empty or unreadable copy")
    try:
        return [
            {
                "text": chunk["text"],
                "metadata": dict(chunk["metadata"]),
                "vector": np.frombuffer(
                    base64.b64decode(chunk["vector"], validate=True), dtype="<f4"
                ).tolist(),
            }
            for chunk in chunks
        ]
    except (KeyError, TypeError) as exc:
        raise ValueError("incomplete copy") from exc


def save(vector_store, document_id: str) -> bool:
    """Copy one document's index to the database, when there is one."""
    if get_database() is None:
        return False
    try:
        sql_index.save(document_id, recipe(), pack(vector_store.export_document(document_id)))
        return True
    except Exception as exc:  # noqa: BLE001 - the document works without a copy
        log.warning(
            "No copy of document %s's search index was saved (%s); it is rebuilt at the next restart.",
            document_id, exc.__class__.__name__,
        )
        return False


def restore(ingestion) -> int:
    """Read back every ready document that is missing from the index."""
    from app.rag.content import SOURCE
    from app.rag.recovery import missing_documents

    if get_database() is None or ingestion.reindex_required():
        return 0
    todo = [
        record["id"]
        for record in missing_documents(ingestion)
        if record.get("source") != SOURCE
    ]
    restored = 0
    wanted = recipe()
    for start in range(0, len(todo), BATCH):
        for document_id, text in sql_index.load(todo[start:start + BATCH], wanted).items():
            try:
                ingestion.vector_store.import_document(document_id, unpack(text))
            except Exception as exc:  # noqa: BLE001 - it is rebuilt from its file instead
                ingestion.vector_store.delete_document(document_id)
                log.warning(
                    "Document %s's saved search index can't be used (%s).",
                    document_id, exc.__class__.__name__,
                )
                continue
            restored += 1
    if restored:
        ingestion.record_signature()
    if todo:
        log.info("Search index: %d of %d documents read back from the database.", restored, len(todo))
    return restored
