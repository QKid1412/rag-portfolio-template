"""Today's AI answers and unlock tries per visitor in `ai_usage`, so a restart doesn't hand
every visitor a fresh allowance (free hosts restart after minutes of quiet)."""

from __future__ import annotations

from app.db import require
from app.llm.visitor_allowance import UsageLedger


class _Full(Exception):
    """Raised inside the transaction so that nothing is counted."""


class SqlUsageLedger(UsageLedger):
    def __init__(self) -> None:
        self._cleaned_for = ""

    def try_spend(self, day: str, holders: list[str], limit: int) -> bool:
        try:
            with require().transaction() as cursor:
                if self._cleaned_for != day:
                    cursor.execute("DELETE FROM ai_usage WHERE day < %s", (day,))
                # Always in the same order, so two requests can't deadlock.
                for holder in sorted(set(holders)):
                    # One statement checks and counts, so requests sent at the
                    # same moment can't both take the last answer.
                    spent = cursor.execute(
                        "INSERT INTO ai_usage (day, holder, used) VALUES (%s, %s, 1)"
                        " ON CONFLICT (day, holder) DO UPDATE SET used = ai_usage.used + 1"
                        " WHERE ai_usage.used < %s",
                        (day, holder, limit),
                    ).rowcount
                    if not spent:
                        raise _Full
        except _Full:
            return False
        self._cleaned_for = day
        return True

    def used(self, day: str, holders: list[str]) -> dict[str, int]:
        rows = require().fetchall(
            "SELECT holder, used FROM ai_usage WHERE day = %s AND holder = ANY(%s)",
            (day, list(holders)),
        )
        return {row["holder"]: int(row["used"]) for row in rows}

    def give_back(self, day: str, holders: list[str]) -> None:
        with require().transaction() as cursor:
            for holder in sorted(set(holders)):
                cursor.execute(
                    "UPDATE ai_usage SET used = used - 1 WHERE day = %s AND holder = %s AND used > 0",
                    (day, holder),
                )


class SiteUsage:
    """The whole site's AI answers today, in the same table. The holder is a
    word, so it can't be a visitor's (theirs are 32 hex digits)."""

    HOLDER = "site"

    def load(self, day: str) -> int:
        row = require().fetchone(
            "SELECT used FROM ai_usage WHERE day = %s AND holder = %s", (day, self.HOLDER)
        )
        return int(row["used"]) if row else 0

    def add(self, day: str) -> None:
        require().execute(
            "INSERT INTO ai_usage (day, holder, used) VALUES (%s, %s, 1)"
            " ON CONFLICT (day, holder) DO UPDATE SET used = ai_usage.used + 1",
            (day, self.HOLDER),
        )
