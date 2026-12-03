"""Versioned, additive migrations.

Each file in `migrations/` is `NNNN_name.sql` and runs once, in order, inside
its own transaction; `schema_migrations` records what ran. A failed migration
rolls back completely and stops the rest.

Rules for writing one:
  - Only add: tables, columns (nullable or with a default), indexes.
  - Never DROP, TRUNCATE, or rewrite rows in a migration. Data changes go
    through the import/export commands, which refuse to overwrite.
  - Keep it portable (Postgres and SQLite); see connection.py.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path

from app.db.connection import Database

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
# Any two-key advisory lock id unique to this app.
_LOCK_ID = 726_100_2026

FORBIDDEN = re.compile(r"\b(DROP|TRUNCATE|DELETE\s+FROM|UPDATE\s+\w+\s+SET)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path

    def statements(self) -> list[str]:
        text = "\n".join(
            line for line in self.path.read_text(encoding="utf-8").splitlines()
            if not line.strip().startswith("--")
        )
        return [part.strip() for part in text.split(";") if part.strip()]


def available() -> list[Migration]:
    found = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        match = _NAME.match(path.name)
        if not match:
            raise ValueError(f"Badly named migration: {path.name}")
        found.append(Migration(int(match.group(1)), match.group(2), path))
    versions = [m.version for m in found]
    if len(set(versions)) != len(versions):
        raise ValueError("Two migrations share a version number.")
    return found


def _ensure_table(db: Database) -> None:
    with db.transaction() as cursor:
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version INTEGER PRIMARY KEY,"
            " name TEXT NOT NULL,"
            " applied_at BIGINT NOT NULL)"
        )


def applied(db: Database) -> dict[int, str]:
    _ensure_table(db)
    rows = db.fetchall("SELECT version, name FROM schema_migrations ORDER BY version")
    return {int(row["version"]): row["name"] for row in rows}


def pending(db: Database) -> list[Migration]:
    done = applied(db)
    return [m for m in available() if m.version not in done]


def apply_migrations(db: Database) -> list[str]:
    """Run every pending migration. Returns the names that ran."""
    ran: list[str] = []
    _ensure_table(db)
    for migration in available():
        with db.transaction() as cursor:
            if db.dialect == "postgres":
                # Two instances starting at once: the second waits, then sees
                # the migration recorded and skips it.
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_ID,))
            row = cursor.execute(
                "SELECT version FROM schema_migrations WHERE version = %s",
                (migration.version,),
            ).fetchone()
            if row:
                continue
            for statement in migration.statements():
                if FORBIDDEN.search(statement):
                    raise ValueError(
                        f"Migration {migration.path.name} would remove or rewrite data; "
                        "migrations may only add."
                    )
                cursor.execute(statement)
            cursor.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (%s, %s, %s)",
                (migration.version, migration.name, int(time.time())),
            )
            ran.append(f"{migration.version:04d}_{migration.name}")
    db.migrated = True
    return ran
