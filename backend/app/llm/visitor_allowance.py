"""How many AI answers one visitor gets per day.

`daily_cap.py` bounds the whole site; this stops one visitor from using all of
it. Past the allowance the local processor answers, which quotes the documents
and costs nothing, and the reply says so. The owner sets the number in
Console → Answers & mode (`PortfolioSettings.ai_visitor_limit`).

A visitor is recognised two ways, and each has its own count:

  - the network address, which clearing the browser doesn't change;
  - the visitor id the server signed into their progress token, which moving
    to another network doesn't change.

Both must have answers left. People behind one address (an office) therefore
share an allowance.

Neither is stored. What is counted is a hash salted with the server's secret
and the date, so a count can't be turned back into an address or followed from
one day to the next. Counts are kept in the database when there is one, else
in memory, where a restart clears them.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from datetime import datetime, timezone

log = logging.getLogger("uvicorn.error")

DAY_SECONDS = 86_400


class UsageLedger:
    """Today's counts, in memory."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._day = ""
        self._used: dict[str, int] = {}

    def try_spend(self, day: str, holders: list[str], limit: int) -> bool:
        """Count one answer for every holder, or for none if any is at `limit`."""
        with self._lock:
            if day != self._day:
                self._day, self._used = day, {}
            unique = set(holders)
            if any(self._used.get(holder, 0) >= limit for holder in unique):
                return False
            for holder in unique:
                self._used[holder] = self._used.get(holder, 0) + 1
            return True

    def used(self, day: str, holders: list[str]) -> dict[str, int]:
        """Today's counts for these holders; those with none are left out."""
        with self._lock:
            if day != self._day:
                return {}
            return {holder: self._used[holder] for holder in holders if holder in self._used}

    def give_back(self, day: str, holders: list[str]) -> None:
        """Take one off every holder's count."""
        with self._lock:
            if day == self._day:
                for holder in set(holders):
                    self._used[holder] = max(0, self._used.get(holder, 0) - 1)

    def reset(self) -> None:
        with self._lock:
            self._day, self._used = "", {}


# Used without a database, and if the database fails mid-question.
memory_ledger = UsageLedger()


def get_ledger() -> UsageLedger:
    from app.db import get_database

    if get_database() is None:
        return memory_ledger
    global _sql_ledger
    if _sql_ledger is None:
        from app.db.sql_ai_usage import SqlUsageLedger

        _sql_ledger = SqlUsageLedger()
    return _sql_ledger


_sql_ledger: UsageLedger | None = None


def _today(now: float) -> str:
    return datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d")


def _holder(day: str, kind: str, value: str) -> str:
    from app.portfolio.progress import _load_secret

    raw = f"{_load_secret()}|ai-allowance|{day}|{kind}|{value}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


class VisitorAllowance:
    """One request's claim on its visitor's allowance.

    `for_visitor` spends from it right before an AI call and records in
    `blocked` why a call was refused: "visitor" (their own allowance is used
    up) or "site" (everyone's is). Empty when nothing was refused.
    """

    def __init__(self, address: str, visitor_id: str, limit: int) -> None:
        self.address = address
        self.visitor_id = visitor_id
        self.limit = max(0, int(limit))
        self.blocked = ""

    def try_spend(self) -> bool:
        """Take one AI answer from today's allowance. A limit of 0 is no limit."""
        if not self.limit:
            return True
        day = _today(time.time())
        holders = [_holder(day, "address", self.address)]
        if self.visitor_id:
            holders.append(_holder(day, "visitor", self.visitor_id))
        try:
            return get_ledger().try_spend(day, holders, self.limit)
        except Exception as exc:  # noqa: BLE001 - a count must not break the answer
            log.warning("AI allowance counted in memory: %s", exc.__class__.__name__)
            return memory_ledger.try_spend(day, holders, self.limit)


def notice(blocked: str, lang: str, now: float | None = None) -> str:
    """What to tell the visitor when AI was refused; "" when it wasn't.

    Says how long until midnight UTC rather than "tomorrow", which would be
    wrong for most time zones.
    """
    if not blocked:
        return ""
    now = time.time() if now is None else now
    left = DAY_SECONDS - int(now) % DAY_SECONDS
    hours = -(-left // 3600)
    if lang == "zh":
        used = "你今天的 AI 回答额度已用完" if blocked == "visitor" else "本站今天的 AI 回答额度已用完"
        return f"{used}，约 {hours} 小时后恢复。在那之前，我会直接引用资料原文来回答。"
    used = (
        "You've used today's AI answers"
        if blocked == "visitor"
        else "This site's AI answers for today are used up"
    )
    unit = "hour" if hours == 1 else "hours"
    return (
        f"{used}. They're back in about {hours} {unit}; "
        "until then, replies quote my documents directly."
    )
