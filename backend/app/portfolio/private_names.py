"""Names the owner keeps out of answers, and what to say instead.

A résumé names its employers; the answers on the site may be meant to speak of
"a regional hospital". The owner lists such names in the console, one a line:

    Acme Corp = a regional hospital | 一家地区医院

They are replaced in the passages before a model reads them, so it has no name
to give away, and once more in what goes out. The documents stay as they are.
"""

from __future__ import annotations

import re

from app.portfolio.jokes import language
from app.portfolio.wording import localized

# A name inside a longer Latin word isn't the name. Chinese is written without
# spaces, so a Chinese neighbour is no reason to leave a name in.
_LATIN = "A-Za-z0-9\u00c0-\u024f"


class PrivateNames:
    def __init__(self, listed: str) -> None:
        self._instead: dict[str, str] = {}
        for line in listed.splitlines():
            name, equals, instead = (part.strip() for part in line.partition("="))
            if equals and name and instead:
                self._instead[name.casefold()] = instead
        # The longest first: "Acme Corp" before "Acme".
        names = sorted(self._instead, key=len, reverse=True)
        self._pattern = (
            re.compile(
                f"(?<![{_LATIN}])(?:{'|'.join(map(re.escape, names))})(?![{_LATIN}])", re.IGNORECASE
            )
            if names
            else None
        )

    def hide(self, text: str, lang: str | None = None) -> str:
        """`text` without the names, reworded in `lang` (its own by default)."""
        if not self._pattern or not text:
            return text
        lang = lang or language(text)
        return self._pattern.sub(
            lambda found: localized(self._instead.get(found.group().casefold(), ""), lang), text
        )

    def hide_in(self, hit: dict) -> dict:
        """A search hit without the names, in a copy."""
        if not self._pattern:
            return hit
        return {
            **hit,
            **{key: self.hide(hit[key]) for key in ("text", "section", "filename") if hit.get(key)},
        }


def unreadable_lines(listed: str) -> list[str]:
    """The lines that aren't "name = what to say", which would protect nothing."""
    bad = []
    for line in listed.splitlines():
        name, equals, instead = (part.strip() for part in line.partition("="))
        if line.strip() and not (equals and name and instead):
            bad.append(line.strip())
    return bad
