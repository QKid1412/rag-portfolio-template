"""Database commands. Run from `backend/`:

    python -m app.db status              where things stand (no changes)
    python -m app.db migrate             apply pending migrations
    python -m app.db import [--from backend/data] [--apply]
                                         JSON files -> an empty database
    python -m app.db export --to DIR     database -> JSON files in a new folder

Reads DATABASE_URL from the environment or `.env`. Prints the database host,
never the password.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.config import settings
from app.db import get_database
from app.db.connection import DatabaseUnavailable, redact
from app.db.migrate import applied, apply_migrations, available
from app.db.transfer import (
    DATA_TABLES,
    Sources,
    TransferError,
    apply_import,
    backup_sources,
    database_is_empty,
    export,
    plan_import,
)


def _db():
    db = get_database()
    if db is None:
        sys.exit("DATABASE_URL isn't set. Put the Neon pooled connection string in .env.")
    return db


def cmd_status(_args) -> None:
    db = _db()
    done = applied(db)
    print(f"database: {redact(db.url)} ({db.dialect})")
    for migration in available():
        mark = "applied" if migration.version in done else "PENDING"
        print(f"  {migration.version:04d}_{migration.name}: {mark}")
    if len(done) == len(available()):
        with db.transaction() as cursor:
            for table in DATA_TABLES:
                n = cursor.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
                print(f"  {table}: {n} rows")


def cmd_migrate(_args) -> None:
    ran = apply_migrations(_db())
    print("applied: " + (", ".join(ran) if ran else "nothing; up to date"))


def cmd_import(args) -> None:
    db = _db()
    root = Path(args.source).resolve() if args.source else None
    sources = Sources(
        portfolio_dir=(root / "portfolio") if root else settings.portfolio_dir,
        upload_dir=(root / "uploads") if root else settings.upload_dir,
    )
    plan = plan_import(sources)
    print(f"from: {sources.portfolio_dir.parent}")
    print(f"into: {redact(db.url)}")
    print(json.dumps(plan.summary(), indent=2))
    for note in plan.notes:
        print(f"note: {note}")
    for item in plan.skipped:
        print(f"left out: {item}")

    apply_migrations(db)
    if not database_is_empty(db):
        sys.exit(
            "The database already has portfolio data; import only fills an empty one. "
            "Nothing was changed."
        )
    if not args.apply:
        print("Dry run: nothing written. Add --apply to import.")
        return
    backup = backup_sources(sources, sources.portfolio_dir.parent)
    print(f"source files copied to {backup}")
    apply_import(db, plan)
    print("Imported. The JSON files were not changed; unset DATABASE_URL to go back to them.")


def cmd_export(args) -> None:
    counts = export(_db(), Path(args.to).resolve())
    print(json.dumps(counts, indent=2))
    print(f"Written to {Path(args.to).resolve()}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.db")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status").set_defaults(run=cmd_status)
    sub.add_parser("migrate").set_defaults(run=cmd_migrate)
    importer = sub.add_parser("import")
    importer.add_argument("--from", dest="source", help="folder holding portfolio/ and uploads/")
    importer.add_argument("--apply", action="store_true", help="write; without it, a dry run")
    importer.set_defaults(run=cmd_import)
    exporter = sub.add_parser("export")
    exporter.add_argument("--to", required=True)
    exporter.set_defaults(run=cmd_export)
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (TransferError, DatabaseUnavailable) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
