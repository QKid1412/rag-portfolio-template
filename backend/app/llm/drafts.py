"""Reading a JSON reply while the model is still writing it.

The contract (`prompts.RESPONSE_FORMAT`) puts "state" and "cited" before
"answer", so by the time the first words arrive it is known whether they are
an answer at all. A model that ignores that order just isn't shown early.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Callable

_ANSWER = re.compile(r'"answer"\s*:\s*"')
_STATE = re.compile(r'"state"\s*:\s*"(\w+)"')


@dataclass(frozen=True)
class Draft:
    """The answer as far as it is written."""

    state: str
    text: str
    # The closing quote has arrived: nothing will be added to `text`.
    finished: bool = False


OnDraft = Callable[[Draft], None]


class DraftReader:
    """Collects the pieces of one reply and reports each longer draft."""

    def __init__(self, on_draft: OnDraft) -> None:
        self.raw = ""
        self._on_draft = on_draft
        self._state = ""
        self._start = 0  # where the answer's text begins, once seen
        self._scan = 0
        self._end = 0
        self._shown = ""

    def feed(self, piece: str) -> None:
        self.raw += piece
        if self._end:
            return
        if not self._start:
            opening = _ANSWER.search(self.raw)
            if not opening:
                return
            state = _STATE.search(self.raw, 0, opening.start())
            self._start = self._scan = opening.end()
            self._state = state.group(1) if state else ""
        self._find_end()
        if not self._state:
            return
        text = _decode(self.raw[self._start : self._end or self._scan])
        if self._end or text != self._shown:
            self._shown = text
            self._on_draft(Draft(self._state, text, finished=bool(self._end)))

    def _find_end(self) -> None:
        """Move `_scan` past every whole character; `_end` is the closing quote."""
        raw = self.raw
        while self._scan < len(raw):
            char = raw[self._scan]
            if char == '"':
                self._end = self._scan
                return
            step = 1
            if char == "\\":
                step = 6 if raw[self._scan + 1 : self._scan + 2] == "u" else 2
            if self._scan + step > len(raw):
                return
            self._scan += step


def _decode(escaped: str) -> str:
    """The text of a JSON string's inside; half an emoji at the end is left off."""
    try:
        text = json.loads(f'"{escaped}"', strict=False)
    except json.JSONDecodeError:
        return ""
    return text[:-1] if text and 0xD800 <= ord(text[-1]) < 0xDC00 else text
