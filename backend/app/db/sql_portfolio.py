"""The portfolio configuration in the database: `site`, `tiers`, `challenges`.

Reads rebuild the same plain data the JSON file holds, so validation,
upgrades and defaults stay in one place (`PortfolioConfig`). A save writes
the whole configuration in one transaction: tiers that are gone are deleted
(their questions and invitation links with them), the rest are upserted.
"""

from __future__ import annotations

import time

from app.db import require
from app.db.connection import Cursor, dumps, loads
from app.portfolio.models import Level, PortfolioConfig
from app.portfolio.store import PortfolioStore

# Level fields that have their own column; everything else goes in `details`.
_TIER_COLUMNS = {
    "id", "name", "order", "access", "enabled", "listed",
    "required_correct", "require_all", "access_days", "challenges",
}


def tier_row(level: Level) -> dict:
    details = level.model_dump(mode="json", exclude=_TIER_COLUMNS)
    return {
        "id": level.id,
        "position": level.order,
        "name": level.name,
        "access": level.access,
        "enabled": level.enabled,
        "listed": level.listed,
        "required_correct": level.required_correct,
        "require_all": level.require_all,
        "access_days": level.access_days,
        "details": dumps(details),
    }


def write_config(cursor: Cursor, config: PortfolioConfig) -> None:
    """Write a whole configuration. Call inside a transaction."""
    data = config.model_dump(mode="json")
    cursor.execute(
        "INSERT INTO site (id, schema_version, settings, branding, owner, footer, updated_at)"
        " VALUES (1, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (id) DO UPDATE SET schema_version = excluded.schema_version,"
        " settings = excluded.settings, branding = excluded.branding,"
        " owner = excluded.owner, footer = excluded.footer, updated_at = excluded.updated_at",
        (
            data["schema_version"],
            dumps(data["settings"]),
            dumps(data["branding"]),
            dumps(data["owner"]),
            dumps(data["footer"]),
            int(time.time()),
        ),
    )

    keep = {level.id for level in config.levels}
    for row in cursor.execute("SELECT id FROM tiers").fetchall():
        if row["id"] not in keep:
            cursor.execute("DELETE FROM tiers WHERE id = %s", (row["id"],))

    for level in config.levels:
        row = tier_row(level)
        cursor.execute(
            "INSERT INTO tiers (id, position, name, access, enabled, listed,"
            " required_correct, require_all, access_days, details)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (id) DO UPDATE SET position = excluded.position,"
            " name = excluded.name, access = excluded.access, enabled = excluded.enabled,"
            " listed = excluded.listed, required_correct = excluded.required_correct,"
            " require_all = excluded.require_all, access_days = excluded.access_days,"
            " details = excluded.details",
            tuple(row.values()),
        )
        cursor.execute("DELETE FROM challenges WHERE tier_id = %s", (level.id,))
        for position, challenge in enumerate(level.challenges):
            cursor.execute(
                "INSERT INTO challenges (tier_id, id, position, enabled, body)"
                " VALUES (%s, %s, %s, %s, %s)",
                (
                    level.id,
                    challenge.id,
                    position,
                    challenge.enabled,
                    dumps(challenge.model_dump(mode="json")),
                ),
            )


def read_config_data(cursor: Cursor) -> dict | None:
    site = cursor.execute("SELECT * FROM site WHERE id = 1").fetchone()
    if site is None:
        return None
    tiers = cursor.execute("SELECT * FROM tiers ORDER BY position, id").fetchall()
    questions = cursor.execute(
        "SELECT tier_id, body FROM challenges ORDER BY tier_id, position, id"
    ).fetchall()

    by_tier: dict[str, list[dict]] = {}
    for question in questions:
        by_tier.setdefault(question["tier_id"], []).append(loads(question["body"], {}))

    levels = []
    for tier in tiers:
        levels.append(
            {
                **loads(tier["details"], {}),
                "id": tier["id"],
                "name": tier["name"],
                "order": tier["position"],
                "access": tier["access"],
                "enabled": bool(tier["enabled"]),
                "listed": bool(tier["listed"]),
                "required_correct": tier["required_correct"],
                "require_all": bool(tier["require_all"]),
                "access_days": tier["access_days"],
                "challenges": by_tier.get(tier["id"], []),
            }
        )
    return {
        "schema_version": site["schema_version"],
        "settings": loads(site["settings"], {}),
        "branding": loads(site["branding"], {}),
        "owner": loads(site["owner"], {}),
        "footer": loads(site["footer"], {}),
        "levels": levels,
    }


class SqlPortfolioStore(PortfolioStore):
    def describe(self) -> str:
        return "the portfolio configuration in the database"

    def _read_data(self) -> dict | None:
        with require().transaction() as cursor:
            return read_config_data(cursor)

    def _write(self, config: PortfolioConfig) -> None:
        with require().transaction() as cursor:
            write_config(cursor, config)

    def _keep_unreadable(self) -> None:
        return None  # no row yet; there is nothing to keep

    def _backup_before_upgrade(self) -> None:
        # Rows are written in the current shape by every save and by the
        # importer; the JSON source an import came from is never modified.
        return None
