"""Optional database storage (Neon Postgres in production).

Unset `DATABASE_URL` and the site keeps its data in JSON files under
`backend/data/`, exactly as before. Set it and the portfolio configuration,
tiers and questions, invitations, document metadata, visitor progress and
the visitor-question log live in the database instead, with a copy of the
search index to start from. Original document files are not stored here.

`get_database()` returns the shared handle (or None); `ensure_ready()` runs
pending migrations once. Both are cheap to call repeatedly.
"""

from __future__ import annotations

import logging
import threading

from app.config import settings
from app.db.connection import Database, DatabaseUnavailable, redact

log = logging.getLogger("uvicorn.error")

_db: Database | None = None
_lock = threading.Lock()
_last_error: str | None = None


def get_database() -> Database | None:
    global _db
    url = settings.database_url.strip()
    if not url:
        return None
    if _db is None:
        with _lock:
            if _db is None:
                _db = Database(
                    url,
                    pool_size=settings.database_pool_size,
                    timeout=settings.database_timeout,
                )
    return _db


def ensure_ready() -> Database | None:
    """The database with every migration applied, or None without one.

    Raises DatabaseUnavailable when it can't be reached; the next call tries
    again, so a database that wakes up late doesn't need a restart.
    """
    global _last_error
    db = get_database()
    if db is None or db.migrated:
        return db
    from app.db.migrate import apply_migrations

    with _lock:
        if db.migrated:
            return db
        try:
            ran = apply_migrations(db)
        except DatabaseUnavailable as exc:
            _last_error = str(exc)
            raise
        _last_error = None
        if ran:
            log.info("Database %s: applied %s.", redact(db.url), ", ".join(ran))
    return db


def require() -> Database:
    db = ensure_ready()
    if db is None:  # pragma: no cover - callers check get_database() first
        raise RuntimeError("No database is configured.")
    return db


def status() -> dict:
    """For the readiness check: configured, reachable, migrated."""
    db = get_database()
    if db is None:
        return {"configured": False}
    try:
        ensure_ready()
        ok = db.ping()
    except DatabaseUnavailable:
        ok = False
    return {
        "configured": True,
        "dialect": db.dialect,
        "reachable": ok,
        "migrated": db.migrated,
        "error": None if ok else (_last_error or "unreachable"),
    }


def reset(url: str | None = None) -> Database | None:
    """Forget the shared handle (tests, or after changing settings)."""
    global _db, _last_error
    with _lock:
        if _db is not None:
            _db.close()
        _db = None
        _last_error = None
        if url is not None:
            settings.database_url = url
    return get_database()


__all__ = [
    "Database",
    "DatabaseUnavailable",
    "ensure_ready",
    "get_database",
    "require",
    "reset",
    "status",
]
