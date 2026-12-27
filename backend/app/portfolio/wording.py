"""Owner-written text in two languages.

The owner may write a line as "Work | 工作": each visitor then sees the half in
their language. Only a pair with Chinese on exactly one side counts, so "Ada |
Engineer" stays as it is. The page does the same (`frontend/js/core/i18n.js`);
this is for the sentences the server writes itself.
"""

from __future__ import annotations

import re

from app.portfolio.jokes import language

_BAR = re.compile(r"\s*[|｜]\s*")


def localized(text: str, lang: str) -> str:
    """The half of `text` in `lang` ("en" or "zh"), or all of it."""
    halves = _BAR.split((text or "").strip())
    if len(halves) != 2 or not all(halves):
        return text
    by_language = {language(half): half for half in halves}
    return by_language.get(lang, text) if len(by_language) == 2 else text


def other_half(text: str, half: str) -> str:
    """The translation the owner wrote beside `half` in "Work | 工作", else ""."""
    halves = _BAR.split((text or "").strip())
    if len(halves) != 2 or not all(halves) or language(halves[0]) == language(halves[1]):
        return ""
    bare = _letters(half)
    for mine, other in (halves, halves[::-1]):
        if bare and _letters(mine) == bare:
            return other
    return ""


def _letters(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())
