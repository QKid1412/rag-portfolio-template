"""A site-wide daily ceiling on the paid AI calls that visitors trigger.

The per-visitor limits (the rate limit, and `visitor_allowance.py`) hold one
person back, but do nothing about many people (or one person on many
addresses) together.
This cap bounds the whole site's AI spend per day: once it is used up,
visitors are answered by the local processor until midnight UTC, which costs
nothing. The site keeps working; answers just quote the documents instead of
being written by a model. The owner sets the number in the console
(`PortfolioSettings.ai_site_limit`), up to the server's AI_DAILY_LIMIT.

Only visitor-triggered calls count: answering a question and grading an open
challenge answer. The owner's own actions (summaries on upload, the setup
assistant) are not capped, because only the owner can trigger them.

The count lives in memory, exact for the single instance this app supports.
With a database it is also written there and read back after a restart; free
hosts restart after minutes of quiet, and each one would otherwise hand out a
fresh day. The provider-side spend limit (deployment-guide.md) remains the
hard ceiling.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Protocol

log = logging.getLogger("uvicorn.error")


class UsageStore(Protocol):
    """Where the day's count outlives the process."""

    def load(self, day: str) -> int: ...

    def add(self, day: str) -> None: ...


class DailyCap:
    def __init__(
        self,
        limit: Callable[[], int],
        clock: Callable[[], float] = time.time,
        store: Callable[[], UsageStore | None] = lambda: None,
    ):
        # A callable so tests and a changed setting are read at use time.
        self._limit = limit
        self._store = store
        self._clock = clock
        self._lock = threading.Lock()
        self._day = ""
        self._used = 0

    def _today(self) -> str:
        return datetime.fromtimestamp(self._clock(), tz=timezone.utc).strftime("%Y-%m-%d")

    def _roll(self) -> None:
        today = self._today()
        if today != self._day:
            self._day, self._used = today, self._from_store("load", today) or 0

    def _from_store(self, action: str, day: str) -> int | None:
        """A count that can't be kept must not break the answer."""
        try:
            store = self._store()
            return getattr(store, action)(day) if store else None
        except Exception as exc:  # noqa: BLE001
            log.warning("The site's AI count is in memory only: %s", exc.__class__.__name__)
            return None

    @property
    def limit(self) -> int:
        return max(0, int(self._limit()))

    def try_spend(self) -> bool:
        """Take one call from today's allowance. False when none is left.

        A limit of 0 means no cap.
        """
        with self._lock:
            self._roll()
            limit = self.limit
            if limit and self._used >= limit:
                return False
            self._used += 1
            day = self._day
        self._from_store("add", day)
        return True

    def exhausted(self) -> bool:
        """Whether today's allowance is gone, without spending any."""
        with self._lock:
            self._roll()
            return bool(self.limit) and self._used >= self.limit

    def used_today(self) -> int:
        with self._lock:
            self._roll()
            return self._used

    def reset(self) -> None:
        with self._lock:
            self._day, self._used = "", 0
