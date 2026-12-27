"""Checking an answer against what it was written from, one sentence at a time.

A model told to stay with the evidence still slips in a number or a product
name now and then. Those are also the two things that can be checked without
another model: a figure or a name that is nowhere in the evidence was made up.
Such a sentence is left out, wherever the answer goes next.

What it can't see is a wrong claim made of ordinary words; the prompt and the
owner's question set are for those. English and Chinese; no model call.
"""

from __future__ import annotations

import re

from app.rag.length import sentences

# -- numbers ---------------------------------------------------------------

_NUMBER = re.compile(r"\d+(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_WORDS = {
    word: value
    for value, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen twenty".split()
    )
} | {
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90, "hundred": 100, "thousand": 1000, "million": 1_000_000, "couple": 2,
    "both": 2, "twice": 2, "dozen": 12,
}
_DIGITS_ZH = {char: value for value, char in enumerate("零一二三四五六七八九十")} | {"两": 2, "百": 100, "千": 1000, "万": 10_000}
# "August 2020" is "2020 年 8 月" in Chinese.
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = re.compile(rf"\b({'|'.join(_MONTHS)})[a-z]*\.?\s+\d", re.IGNORECASE)
_UNITS = {
    "k": 1e3, "thousand": 1e3, "million": 1e6, "m": 1e6, "billion": 1e9,
    "百": 1e2, "千": 1e3, "万": 1e4, "亿": 1e8,
}
_UNIT = re.compile(r"\s*\+?\s*(thousand|million|billion|[km](?![a-z])|[百千万亿])", re.IGNORECASE)
# "a month" becomes "1 个月", and a list may be numbered.
_ALWAYS = {0.0, 1.0}
_LIST_MARK = re.compile(r"^\s*\d{1,2}[.)、](?=\s|$)", re.MULTILINE)


def _numbers(text: str) -> list[tuple[float, float]]:
    """Every figure in `text`: as written, and with its unit ("5 万" is 50000)."""
    found = []
    for match in _NUMBER.finditer(text):
        value = float(match.group().replace(",", ""))
        unit = _UNIT.match(text, match.end())
        found.append((value, value * _UNITS[unit.group(1).lower()] if unit else value))
    return found


# -- names -----------------------------------------------------------------

_NAME = re.compile(r"(?<![A-Za-z0-9])\.?[A-Za-z][A-Za-z0-9+#]*(?:[.\-/'’][A-Za-z0-9+#]+)*")
# General words that are written with capitals wherever they stand.
_COMMON = set(
    "i i'm i've i'd i'll ai api apis app apps web ui ux it pr prs qa cv ok url id ios english "
    "chinese canadian devops crud db faq".split()
)
_NOT = re.compile(
    r"\b(?:no|not|never|none|nothing|without|neither|nor|cannot)\b|n[’']t\b|没|不|无|未|非", re.IGNORECASE
)


def _plain(token: str) -> str:
    token = token.replace("’", "'").lower().strip(".")
    return re.sub(r"'s$", "", token)


def _parts(token: str) -> list[str]:
    return [part for part in re.split(r"[.\-/']", token) if part]


def _names(sentence: str) -> list[str]:
    """The words of a sentence that name something: "Kafka", "AWS", ".NET".

    An English sentence opens with a capital anyway, so its first word counts
    only when another letter gives it away.
    """
    found = []
    first = True
    for match in _NAME.finditer(sentence):
        token = match.group()
        opens, first = first, False
        capitals = re.search(r"[A-Z]", token[1:] if opens and sentence.isascii() else token)
        if capitals and _plain(token) not in _COMMON:
            found.append(_plain(token))
    return found


class Sources:
    """Everything an answer may take its facts from."""

    def __init__(self, texts: list[str], question: str = "") -> None:
        text = "\n".join(texts)
        numbers = {value for pair in _numbers(text) for value in pair}
        lowered = text.lower()
        numbers |= {float(_WORDS[w]) for w in re.findall(r"[a-z]+", lowered) if w in _WORDS}
        numbers |= {float(_DIGITS_ZH[c]) for c in text if c in _DIGITS_ZH}
        numbers |= {float(_MONTHS.index(m.lower()) + 1) for m in _MONTH.findall(text)}
        self._numbers = numbers | _ALWAYS
        self._words = self._vocabulary(text)
        self._asked = self._vocabulary(question)
        self._asked_numbers = {value for pair in _numbers(question) for value in pair}

    @staticmethod
    def _vocabulary(text: str) -> set[str]:
        tokens = {_plain(match.group()) for match in _NAME.finditer(text)}
        return tokens | {part for token in tokens for part in _parts(token)}

    @staticmethod
    def _known(name: str, words: set[str]) -> bool:
        if name in words or all(part in words for part in _parts(name)):
            return True
        # Plurals and short forms: "Postgres" for PostgreSQL, "PRs" for PR.
        return len(name) >= 3 and any(
            word.startswith(name) or (len(word) >= 3 and name.startswith(word) and len(name) - len(word) <= 2)
            for word in words
        )

    def support(self, sentence: str) -> bool:
        """Whether every figure and name in `sentence` was in the sources.

        One only the visitor brought up may be denied ("I haven't used
        Kubernetes"), never confirmed.
        """
        denied = bool(_NOT.search(sentence))
        for value, scaled in _numbers(_LIST_MARK.sub("", sentence)):
            if value in self._numbers or scaled in self._numbers:
                continue
            if not (denied and value in self._asked_numbers):
                return False
        return all(
            self._known(name, self._words) or (denied and self._known(name, self._asked))
            for name in _names(sentence)
        )


def keep_supported(text: str, sources: Sources) -> str:
    """`text` without the sentences that state something the sources don't."""
    return "".join(part for part in sentences(text) if sources.support(part)).strip()
