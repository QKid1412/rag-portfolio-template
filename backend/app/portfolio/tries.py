"""How many wrong answers a visitor may give a tier in one day.

Past the owner's number (`Level.daily_tries`, set in Console → Access tiers)
the tier's questions stay closed to that visitor until midnight UTC. Without
this a short answer, such as a colour, is found by trying them all.

A visitor is recognised as for the daily AI answers (app/llm/visitor_allowance.py):
by network address, so clearing the browser doesn't hand out more tries, and by
the id in their signed progress token. People behind one address share them.
Counts live in the same table, as salted hashes that change every day.
"""

from __future__ import annotations

import logging
import time
from typing import Callable, TypeVar

from app.llm.visitor_allowance import (
    DAY_SECONDS,
    UsageLedger,
    _holder,
    _today,
    get_ledger,
    memory_ledger,
)
from app.portfolio.models import Level

log = logging.getLogger("uvicorn.error")

T = TypeVar("T")


class UnlockTries:
    """One visitor's tries today."""

    def __init__(self, address: str, visitor_id: str = "") -> None:
        self.address = address
        self.visitor_id = visitor_id

    def _holders(self, day: str, level: Level) -> list[str]:
        holders = [_holder(day, f"tries-address:{level.id}", self.address)]
        if self.visitor_id:
            holders.append(_holder(day, f"tries-visitor:{level.id}", self.visitor_id))
        return holders

    def _count(self, action: Callable[[UsageLedger], T]) -> T:
        try:
            return action(get_ledger())
        except Exception as exc:  # noqa: BLE001 - still counted, in memory
            log.warning("Unlock tries counted in memory: %s", exc.__class__.__name__)
            return action(memory_ledger)

    def take(self, level: Level) -> bool:
        """Use a try, before grading, so answers sent at once can't share one."""
        if not level.daily_tries:
            return True
        day = _today(time.time())
        holders = self._holders(day, level)
        return self._count(lambda ledger: ledger.try_spend(day, holders, level.daily_tries))

    def give_back(self, level: Level) -> None:
        """The answer was right, or was never judged."""
        if not level.daily_tries:
            return
        day = _today(time.time())
        holders = self._holders(day, level)
        self._count(lambda ledger: ledger.give_back(day, holders))

    def left(self, levels: list[Level]) -> dict[str, int]:
        """Tries left today by tier id; tiers without a limit are left out."""
        limited = [level for level in levels if level.daily_tries]
        if not limited:
            return {}
        day = _today(time.time())
        holders = {level.id: self._holders(day, level) for level in limited}
        every = [holder for held in holders.values() for holder in held]
        used = self._count(lambda ledger: ledger.used(day, every))
        return {
            level.id: max(
                0, level.daily_tries - max(used.get(holder, 0) for holder in holders[level.id])
            )
            for level in limited
        }


def tries_note(left: int | None, lang: str, now: float | None = None) -> str:
    """What to add after a wrong answer; "" when tries aren't limited."""
    if left is None:
        return ""
    if left > 0:
        if lang == "zh":
            return f"今天还可以试 {left} 次。"
        return f"{left} {'try' if left == 1 else 'tries'} left today."
    now = time.time() if now is None else now
    # Hours rather than "tomorrow": midnight UTC is another time for most.
    hours = -(-(DAY_SECONDS - int(now) % DAY_SECONDS) // 3600)
    if lang == "zh":
        return f"今天的次数用完了，约 {hours} 小时后可以再试。"
    unit = "hour" if hours == 1 else "hours"
    return f"No tries left today. You can try again in about {hours} {unit}."
