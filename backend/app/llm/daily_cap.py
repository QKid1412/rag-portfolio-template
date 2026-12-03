"""A site-wide daily ceiling on the paid AI calls that visitors trigger.

The per-visitor rate limit stops one person from hammering the site, but it
does nothing about many people (or one person on many addresses) together.
This cap bounds the whole site's AI spend per day: once it is used up,
visitors are answered by the local processor until midnight UTC, which costs
nothing. The site keeps working; answers just quote the documents instead of
being written by a model.

Only visitor-triggered calls count: answering a question and grading an open
challenge answer. The owner's own actions (summaries on upload, the setup
assistant) are not capped, because only the owner can trigger them.

The count lives in memory. It is exact for the single instance this app
supports; a restart starts the day's count again, so the provider-side spend
limit (deployment-guide.md) remains the hard ceiling.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone


class DailyCap:
    def __init__(self, limit: Callable[[], int], clock: Callable[[], float] = time.time):
        # A callable so tests and a changed setting are read at use time.
        self._limit = limit
        self._clock = clock
        self._lock = threading.Lock()
        self._day = ""
        self._used = 0

    def _today(self) -> str:
        return datetime.fromtimestamp(self._clock(), tz=timezone.utc).strftime("%Y-%m-%d")

    def _roll(self) -> None:
        today = self._today()
        if today != self._day:
            self._day, self._used = today, 0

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
            return True

    def used_today(self) -> int:
        with self._lock:
            self._roll()
            return self._used

    def reset(self) -> None:
        with self._lock:
            self._day, self._used = "", 0
