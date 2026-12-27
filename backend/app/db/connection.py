"""One small database handle for Postgres (Neon) and SQLite.

Postgres is what production uses: set `DATABASE_URL` to Neon's *pooled*
connection string. SQLite (`sqlite:///path/to/file.db`) runs the same SQL
locally and in tests, so every query is exercised without a server.

SQL in this package is written once, with `%s` placeholders and only
features both engines share (`ON CONFLICT ... DO UPDATE`, foreign keys,
CHECK constraints). JSON is stored as TEXT: the documents are small, and
nothing queries inside them.

Nothing here logs SQL parameters or the connection string: they can hold
visitor questions, invitation hashes, or the database password.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qs, urlparse

log = logging.getLogger("uvicorn.error")


class DatabaseUnavailable(RuntimeError):
    """The database could not be reached. Shown to visitors as a 503."""


def redact(url: str) -> str:
    """The URL without its password, for messages."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return "<unparseable url>"
    host = parsed.hostname or ""
    if parsed.scheme.startswith("sqlite"):
        return f"sqlite://{parsed.path}"
    return f"{parsed.scheme}://{host}{parsed.path}"


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def loads(text: str | None, default: Any = None) -> Any:
    if text is None or text == "":
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


def _storable(value: Any) -> Any:
    """Postgres can't store a NUL character in text and refuses the whole
    statement, so a visitor could turn any request into an error with one."""
    return value.replace("\x00", "") if isinstance(value, str) else value


class Cursor:
    """A cursor that speaks `%s` placeholders and returns dict rows."""

    def __init__(self, raw, dialect: str) -> None:
        self._raw = raw
        self.dialect = dialect

    def execute(self, sql: str, params: tuple | list = ()) -> "Cursor":
        if self.dialect == "sqlite":
            sql = sql.replace("%s", "?")
        self._raw.execute(sql, tuple(_storable(value) for value in params))
        return self

    def fetchone(self) -> dict | None:
        row = self._raw.fetchone()
        return self._row(row) if row is not None else None

    def fetchall(self) -> list[dict]:
        return [self._row(row) for row in self._raw.fetchall()]

    @property
    def rowcount(self) -> int:
        return self._raw.rowcount

    def _row(self, row) -> dict:
        if isinstance(row, dict):
            return row
        if isinstance(row, sqlite3.Row):
            return {key: row[key] for key in row.keys()}
        return dict(row)


class Database:
    """A connection pool (Postgres) or a single guarded connection (SQLite)."""

    def __init__(self, url: str, pool_size: int = 4, timeout: float = 10.0) -> None:
        self.url = url
        scheme = urlparse(url).scheme
        if scheme in {"postgres", "postgresql"}:
            self.dialect = "postgres"
        elif scheme == "sqlite":
            self.dialect = "sqlite"
        else:
            raise ValueError(
                "DATABASE_URL must start with postgresql:// (Neon) or sqlite:///."
            )
        self.pool_size = max(1, pool_size)
        self.timeout = max(1.0, float(timeout))
        self._pool = None
        self._sqlite: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self.migrated = False

    # -- connecting ------------------------------------------------------

    def _postgres_conninfo(self) -> str:
        url = self.url
        query = parse_qs(urlparse(url).query)
        host = urlparse(url).hostname or ""
        if "sslmode" not in query and host not in {"localhost", "127.0.0.1", "::1"}:
            url += ("&" if "?" in url else "?") + "sslmode=require"
        return url

    def _get_pool(self):
        if self._pool is None:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            self._pool = ConnectionPool(
                self._postgres_conninfo(),
                min_size=0,
                max_size=self.pool_size,
                # Neon's pooler (PgBouncer, transaction mode) can't keep
                # prepared statements across transactions.
                kwargs={
                    "prepare_threshold": None,
                    "row_factory": dict_row,
                    "connect_timeout": max(1, int(self.timeout)),
                },
                # Neon scales to zero; a stale connection is replaced, not used.
                check=ConnectionPool.check_connection,
                max_idle=300,
                timeout=self.timeout,
                open=True,
                name="portfolio",
            )
        return self._pool

    def _get_sqlite(self) -> sqlite3.Connection:
        if self._sqlite is None:
            path = urlparse(self.url).path
            # sqlite:///relative.db -> "/relative.db" on POSIX; on Windows
            # sqlite:///C:/x.db -> "/C:/x.db". Strip the slash before a drive.
            if len(path) > 2 and path[0] == "/" and path[2] == ":":
                path = path[1:]
            if path in {"", "/", "/:memory:", ":memory:"}:
                target = ":memory:"
            else:
                target = path
                Path(target).parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(target, check_same_thread=False, isolation_level=None)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            self._sqlite = connection
        return self._sqlite

    @contextmanager
    def transaction(self) -> Iterator[Cursor]:
        """One transaction: committed on success, rolled back on any error."""
        if self.dialect == "sqlite":
            with self._lock:
                connection = self._get_sqlite()
                connection.execute("BEGIN")
                try:
                    yield Cursor(connection.cursor(), "sqlite")
                except BaseException:
                    connection.execute("ROLLBACK")
                    raise
                else:
                    connection.execute("COMMIT")
            return

        import psycopg
        from psycopg_pool import PoolTimeout

        try:
            with self._get_pool().connection() as connection:
                with connection.transaction():
                    with connection.cursor() as raw:
                        yield Cursor(raw, "postgres")
        except (psycopg.OperationalError, PoolTimeout) as exc:
            # The class name only: the message can carry the host and user.
            raise DatabaseUnavailable(
                f"Can't reach the database ({exc.__class__.__name__})."
            ) from None

    # -- conveniences ----------------------------------------------------

    def fetchall(self, sql: str, params: tuple | list = ()) -> list[dict]:
        with self.transaction() as cursor:
            return cursor.execute(sql, params).fetchall()

    def fetchone(self, sql: str, params: tuple | list = ()) -> dict | None:
        with self.transaction() as cursor:
            return cursor.execute(sql, params).fetchone()

    def execute(self, sql: str, params: tuple | list = ()) -> int:
        with self.transaction() as cursor:
            return cursor.execute(sql, params).rowcount

    def ping(self) -> bool:
        try:
            self.fetchone("SELECT 1 AS ok")
            return True
        except Exception:  # noqa: BLE001 - a health probe reports, never raises
            return False

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None
        if self._sqlite is not None:
            self._sqlite.close()
            self._sqlite = None
