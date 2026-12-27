"""Rebuilding the search index from the stored originals.

Chroma is embedded: its index lives on the local disk, next to the process.
On a host that wipes the disk on restart (Render's free plan) the index is
gone after every restart, while the document records (in the database) and
the originals (in R2) survive. So the index is treated as a cache that can
always be rebuilt. With a database, `saved_index.py` first reads back the
copy kept there; this covers every document that has no usable copy:

- At startup, `start_in_background` re-embeds every ready document that has
  no vectors, from its stored file, in a background thread so the site opens
  at once. Health says "rebuilding" until it is done.
- The owner can run the same thing from Console → Documents.
- A ready document whose original is gone is marked failed ("upload it
  again"), so it never silently disappears from answers.
- Content-folder documents are rebuilt by the content sync at startup
  (`app/rag/content.py`); they are included here only for an on-demand run.

It never rebuilds into an index made with a different embedding model:
mixing vector spaces makes search meaningless. That case is the owner's full
re-index (Console → Provider & key).
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

from app.services.files import StorageError
from app.services.registry import is_ready

log = logging.getLogger("uvicorn.error")


@dataclass
class RecoveryState:
    running: bool = False
    total: int = 0
    done: int = 0
    rebuilt: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    finished_at: float | None = None


state = RecoveryState()
_lock = threading.Lock()


def missing_documents(ingestion) -> list[dict]:
    """Ready documents with no vectors in the index."""
    present = ingestion.vector_store.chunks_per_document()
    return [
        record
        for record in ingestion.registry.list_documents()
        if is_ready(record) and not present.get(record["id"])
    ]


def blocked_reason(ingestion) -> str | None:
    """Why a rebuild can't run now, or None."""
    from app.services.ai_config import local_embeddings_installed, resolve_ai_config

    if resolve_ai_config().embeddings_are_local and not local_embeddings_installed():
        return "No embedding model is available."
    if ingestion.reindex_required():
        return (
            "The index was built with a different embedding model; "
            "re-index everything from Console → Provider & key instead."
        )
    return None


def rebuild_missing(ingestion) -> RecoveryState:
    """Re-embed every ready document that has no vectors. One run at a time."""
    global state
    if not _lock.acquire(blocking=False):
        return state
    try:
        todo = missing_documents(ingestion)
        state = RecoveryState(running=True, total=len(todo))
        for record in todo:
            _rebuild_one(ingestion, record)
            state.done += 1
    finally:
        state.running = False
        state.finished_at = time.time()
        _lock.release()
    if state.total:
        log.info(
            "Search index rebuilt: %d of %d documents; %d originals missing; %d errors.",
            len(state.rebuilt), state.total, len(state.missing_files), len(state.errors),
        )
    return state


def _rebuild_one(ingestion, record: dict) -> None:
    name = record.get("display_name") or record.get("filename") or record["id"]
    try:
        with ingestion.source_file(record) as path:
            chunk_count, _ = ingestion._embed(
                record["id"], path, record["filename"], summarize=False
            )
    except FileNotFoundError:
        ingestion._fail(
            record["id"], "The original file is missing", None, hint="Upload it again."
        )
        state.missing_files.append(name)
        return
    except StorageError as exc:
        # Storage is unreachable: leave it ready, the next run tries again.
        state.errors.append(f"{name}: {exc}")
        return
    except Exception as exc:  # noqa: BLE001 - one document must not stop the rest
        ingestion.vector_store.delete_document(record["id"])
        ingestion._fail(record["id"], "Couldn't rebuild its index", exc)
        state.errors.append(name)
        return
    ingestion.registry.update(record["id"], chunk_count=chunk_count)
    state.rebuilt.append(name)


def start_in_background(ingestion) -> threading.Thread | None:
    """At startup: rebuild what's missing without holding up the port."""
    reason = blocked_reason(ingestion)
    todo = missing_documents(ingestion)
    if not todo:
        return None
    if reason:
        log.warning("%d document(s) have no search index and weren't rebuilt: %s", len(todo), reason)
        return None
    log.info("Rebuilding the search index for %d document(s) from stored files.", len(todo))
    thread = threading.Thread(
        target=rebuild_missing, args=(ingestion,), name="index-rebuild", daemon=True
    )
    thread.start()
    return thread


def status(ingestion) -> dict:
    """For health and the console: how complete the index is."""
    missing = [] if state.running else missing_documents(ingestion)
    return {
        "running": state.running,
        "total": state.total,
        "done": state.done,
        "missing": [record["id"] for record in missing],
        "rebuilt": list(state.rebuilt),
        "missing_files": list(state.missing_files),
        "errors": list(state.errors),
        "finished_at": state.finished_at,
    }
