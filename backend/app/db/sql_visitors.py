"""Visitor progress rows in `visitors`, capped like the JSON log."""

from __future__ import annotations

import time

from app.db import require
from app.db.connection import Cursor, dumps, loads
from app.portfolio.visitors import MAX_VISITORS, VisitorLog


def upsert_visitor(cursor: Cursor, visitor_id: str, row: dict) -> None:
    cursor.execute(
        "INSERT INTO visitors (visitor_id, first_seen, last_seen, solved, open_tiers,"
        " invitations, last_event) VALUES (%s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (visitor_id) DO UPDATE SET last_seen = excluded.last_seen,"
        " solved = excluded.solved, open_tiers = excluded.open_tiers,"
        " invitations = excluded.invitations, last_event = excluded.last_event",
        (
            visitor_id,
            int(row.get("first_seen") or row.get("last_seen") or 0),
            int(row.get("last_seen") or 0),
            int(row.get("solved") or 0),
            dumps(sorted(set(row.get("open_tiers") or []))),
            dumps(sorted(set(row.get("invitations") or []))),
            str(row.get("last_event") or "")[:32],
        ),
    )


class SqlVisitorLog(VisitorLog):
    def __init__(self) -> None:  # noqa: D107 - nothing to load
        pass

    def record(
        self,
        visitor_id: str,
        open_tiers: list[str],
        solved: int,
        invitations: list[str],
        event: str,
    ) -> None:
        if not visitor_id:
            return
        now = int(time.time())
        with require().transaction() as cursor:
            upsert_visitor(
                cursor,
                visitor_id,
                {
                    "first_seen": now,
                    "last_seen": now,
                    "solved": solved,
                    "open_tiers": open_tiers,
                    "invitations": invitations,
                    "last_event": event,
                },
            )
            cutoff = cursor.execute(
                "SELECT last_seen FROM visitors ORDER BY last_seen DESC LIMIT 1 OFFSET %s",
                (MAX_VISITORS,),
            ).fetchone()
            if cutoff:
                cursor.execute(
                    # Strictly older: rows tied with the cutoff (and the one
                    # just written) are kept, so the cap is approximate.
                    "DELETE FROM visitors WHERE last_seen < %s", (cutoff["last_seen"],)
                )

    def recent(self, limit: int = 200) -> list[dict]:
        rows = require().fetchall(
            "SELECT * FROM visitors ORDER BY last_seen DESC, visitor_id LIMIT %s", (limit,)
        )
        return [
            {
                "visitor": row["visitor_id"][:8],
                "first_seen": row["first_seen"],
                "last_seen": row["last_seen"],
                "open_tiers": loads(row["open_tiers"], []),
                "solved": row["solved"],
                "invitations": loads(row["invitations"], []),
                "last_event": row["last_event"],
            }
            for row in rows
        ]
