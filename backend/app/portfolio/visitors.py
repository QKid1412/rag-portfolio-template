"""What the owner can see about visitors' progress.

One row per visitor id (the random id in their signed token): when they were
first and last seen, which tiers they have opened, how many questions they
answered, and which invitations they used. No IP address, user agent, answer
text, or anything typed. Rows are written when progress changes — an answer
or a redeemed invitation — not on every page view.

Capped, oldest dropped first. A JSON file next to the portfolio config, or
the database (`app.db.sql_visitors`) when one is configured.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from app.config import settings

VISITORS_FILE = "visitors.json"
MAX_VISITORS = 2000


class VisitorLog:
    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or settings.portfolio_dir
        self.path = self.directory / VISITORS_FILE
        self._lock = threading.Lock()

    def _read(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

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
        with self._lock:
            rows = self._read()
            now = int(time.time())
            row = rows.get(visitor_id) or {"first_seen": now}
            row.update(
                last_seen=now,
                open_tiers=sorted(set(open_tiers)),
                solved=int(solved),
                invitations=sorted(set(invitations)),
                last_event=event[:32],
            )
            rows[visitor_id] = row
            if len(rows) > MAX_VISITORS:
                ordered = sorted(rows.items(), key=lambda kv: kv[1].get("last_seen", 0))
                rows = dict(ordered[-MAX_VISITORS:])
            self.directory.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows), encoding="utf-8")
            tmp.replace(self.path)

    def recent(self, limit: int = 200) -> list[dict]:
        rows = self._read()
        ordered = sorted(rows.items(), key=lambda kv: -kv[1].get("last_seen", 0))
        return [{"visitor": vid[:8], **row} for vid, row in ordered[:limit]]


_log: VisitorLog | None = None


def get_log() -> VisitorLog:
    global _log
    if _log is None:
        from app.db import get_database

        if get_database() is not None:
            from app.db.sql_visitors import SqlVisitorLog

            _log = SqlVisitorLog()
        else:
            _log = VisitorLog()
    return _log
