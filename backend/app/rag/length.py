"""How long an answer may be.

Visitors read on a phone, between other things. The prompt asks the model for
a few sentences, and for more only when there is more to say; this is the
guarantee behind it, for every reply the visitor sees, whoever wrote it. A
full story of the owner's still fits.
"""

from __future__ import annotations

import re

MAX_ANSWER_CHARS = 1000

# The end of a sentence, with any closing quote or bracket. A Latin full stop
# counts only before a space, so "ASP.NET" isn't one. A line break ends a list
# item.
_SENTENCE_END = re.compile(r"[。！？][”’」』）)\"']*|[.!?][”’)\"']*(?=\s)|(?=\n)")


def sentences(text: str) -> list[str]:
    """`text` cut after each sentence or line; joined again, it is unchanged.

    A piece without a letter ("2." opening a list item) stays with the next.
    """
    parts: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        end = match.end()
        if end > start and any(char.isalpha() for char in text[start:end]):
            parts.append(text[start:end])
            start = end
    if start < len(text):
        parts.append(text[start:])
    return parts


def shorten(text: str, limit: int = MAX_ANSWER_CHARS) -> str:
    """`text`, cut after its last whole sentence that fits in `limit`."""
    if len(text) <= limit:
        return text
    # One more character, to see the space after a full stop at the limit.
    ends = [m.end() for m in _SENTENCE_END.finditer(text[: limit + 1]) if m.end() <= limit]
    # A sentence end near the start would throw most of the answer away.
    if ends and ends[-1] >= limit * 0.4:
        return text[: ends[-1]].rstrip()
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space >= limit * 0.8:
        cut = cut[:space]
    return cut.rstrip(" ,;:，；：、") + "…"
