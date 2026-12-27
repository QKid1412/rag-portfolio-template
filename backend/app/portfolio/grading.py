"""Answer validation, dispatched by question type.

Deterministic types (yes/no, number, multiple choice) are graded locally and
never reach a language model — that is cheaper, instant, and more reliable
than asking a model whether "7" equals 7. Only genuinely open answers are
sent to the provider for semantic judgement.

Adding a question type means adding a grader here and a member to
`models.QuestionType`. Nothing else changes.
"""

from __future__ import annotations

import datetime
import re
import unicodedata
from typing import Callable

from app.llm.base import LLMProvider, Verdict
from app.portfolio.jokes import language
from app.portfolio.models import Challenge
from app.portfolio.wording import localized

_YES = {"是", "对", "yes", "y", "true", "t", "yep", "yeah", "correct", "1", "affirmative"}
_NO = {"否", "不", "不是", "no", "n", "false", "f", "nope", "nah", "incorrect", "0", "negative"}

# Grabs the first number in a free-form answer, so "about 7 years" reads as 7.
_NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")

# Fixed replies, in the visitor's language. A model's own words aren't used for
# a wrong answer: its nudge could give the answer away.
MESSAGES = {
    "right": {"en": "That's right.", "zh": "答对了。"},
    "wrong": {"en": "Not quite.", "zh": "不对哦。"},
    "yes_no": {"en": "Answer with yes or no.", "zh": "请回答“是”或“否”。"},
    "number": {"en": "Answer with a number.", "zh": "请填一个数字。"},
    "choice": {"en": "Choose one of the options.", "zh": "请选一个选项。"},
    "empty": {"en": "Write an answer and I'll take a look.", "zh": "先写下你的答案。"},
}
UNGRADED = {
    "en": "I couldn't check that just now. Please try again.",
    "zh": "刚才没能判断，请再试一次。",
}


def _normalize(text: str) -> str:
    """Casefold, strip accents and punctuation, and collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^\w\s]", " ", stripped.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _finish(correct: bool, challenge: Challenge, confidence: float | None, lang: str) -> Verdict:
    """Attach the owner's explanation, which is revealed only for a right answer.

    An explanation usually restates the answer ("hospitality shapes how
    guests are treated, graphic design how clearly"), so showing it after a wrong guess
    would hand the answer to anyone who typed nonsense first.
    """
    feedback = MESSAGES["right" if correct else "wrong"][lang]
    if correct and challenge.explanation:
        feedback = f"{feedback} {localized(challenge.explanation, lang)}".strip()
    return Verdict(correct=correct, feedback=feedback, confidence=confidence)


def _not_an_answer(kind: str, lang: str) -> Verdict:
    return Verdict(correct=False, feedback=MESSAGES[kind][lang], confidence=0.0, judged=False)


# --------------------------------------------------------------- graders --


def _grade_yes_no(challenge: Challenge, answer: str, provider: LLMProvider, lang: str) -> Verdict:
    normalized = _normalize(answer)
    first = normalized.split(" ")[0] if normalized else ""

    if first in _YES or normalized in _YES:
        given = True
    elif first in _NO or normalized in _NO:
        given = False
    else:
        return _not_an_answer("yes_no", lang)

    expected = challenge.expected.strip().lower() in {"yes", "true"}
    return _finish(given == expected, challenge, 1.0, lang)


def _grade_number(challenge: Challenge, answer: str, provider: LLMProvider, lang: str) -> Verdict:
    match = _NUMBER_RE.search(answer.replace(",", ""))
    if not match:
        return _not_an_answer("number", lang)

    try:
        given = float(match.group().replace(",", "."))
        expected = float(challenge.expected.replace(",", ""))
    except ValueError:
        return _finish(False, challenge, 0.0, lang)

    tolerance = challenge.tolerance or 0.0
    return _finish(abs(given - expected) <= tolerance, challenge, 1.0, lang)


def _grade_multiple_choice(
    challenge: Challenge, answer: str, provider: LLMProvider, lang: str
) -> Verdict:
    given = answer.strip()
    valid = {option.id for option in challenge.options}

    # Accept the option id directly, or its visible text for keyboard answers.
    if given not in valid:
        normalized = _normalize(given)
        match = next(
            (o.id for o in challenge.options if _normalize(o.text) == normalized), None
        )
        if match is None:
            return _not_an_answer("choice", lang)
        given = match

    return _finish(given == challenge.expected.strip(), challenge, 1.0, lang)


# -- short answers -------------------------------------------------------

# Longer than any one-line answer; more likely a list of guesses, or text
# written to talk the grading model round.
SHORT_ANSWER_CHARS = 120

# Words around an answer that aren't another guess: "I think it's blue".
_FILLER = set(
    "a about am an and answer are be born definitely favorite favourite for guess hmm "
    "i in is it its love loves like likes maybe me my name of on or perhaps please probably s "
    "say so sure that the they think this to totally was well would you your yours".split()
)
_FILLER_ZH = set("我你您的是最喜欢爱应该大概可能吧呢啊呀吗了觉得猜想在叫做为当然肯定一定就")


def _covers(expected: str, given: str, prompt: str) -> bool:
    """Whether `given` (normalized) is `expected` with only small talk around it.

    Whole words only, so "b" isn't "blue"; and at most one other word (two
    Chinese characters), so a list of every colour isn't an answer.
    """
    if language(expected) == "zh":
        if expected not in given:
            return False
        rest = given.replace(expected, "", 1).replace(" ", "")
        return sum(char not in _FILLER_ZH and char not in prompt for char in rest) <= 2
    wanted, words = expected.split(), given.split()
    size = len(wanted)
    for start in range(len(words) - size + 1):
        if words[start : start + size] == wanted:
            rest = words[:start] + words[start + size :]
            known = _FILLER | set(prompt.split())
            return sum(word not in known for word in rest) <= 1
    return False


_MONTHS = {
    name[:3]: number
    for number, name in enumerate(
        "january february march april may june july august september october november december".split(),
        start=1,
    )
}
_MONTH_NAME = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DATES = (
    re.compile(r"(?:(?P<y>\d{4})\s*年\s*)?(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*[日号]?"),
    re.compile(r"(?<!\d)(?P<y>\d{4})\s*[-/.]\s*(?P<m>\d{1,2})\s*[-/.]\s*(?P<d>\d{1,2})(?!\d)"),
    re.compile(r"(?<!\d)(?P<y>(?:19|20)\d{2})(?P<m>\d{2})(?P<d>\d{2})(?!\d)"),
    re.compile(
        r"(?<!\d)(?P<m>\d{1,2})\s*[-/.]\s*(?P<d>\d{1,2})(?:\s*[-/.]\s*(?P<y>\d{4}))?(?![\d/.-])"
    ),
    re.compile(
        rf"\b(?P<name>{_MONTH_NAME})\.?\s+(?:the\s+)?(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b"
        r"(?:,?\s+(?P<y>\d{4}))?"
    ),
    re.compile(
        rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<name>{_MONTH_NAME})\b"
        r"(?:,?\s+(?P<y>\d{4}))?"
    ),
)


def _dates(text: str) -> list[tuple[int | None, int, int]]:
    """Every (year or None, month, day) written in `text`, read month first."""
    text = text.lower()
    for pattern in _DATES:
        found = []
        for match in pattern.finditer(text):
            parts = match.groupdict()
            month = _MONTHS[parts["name"][:3]] if parts.get("name") else int(parts["m"])
            day = int(parts["d"])
            if month > 12 and day <= 12 and not parts.get("name"):
                month, day = day, month
            try:
                datetime.date(2000, month, day)
            except ValueError:
                continue
            found.append((int(parts["y"]) if parts.get("y") else None, month, day))
        if found:
            return found
    return []


def _same_date(expected: tuple, given: tuple) -> bool:
    """The same day; the year counts only when both sides give one."""
    return expected[1:] == given[1:] and (
        expected[0] is None or given[0] is None or expected[0] == given[0]
    )


def _grade_short_text(
    challenge: Challenge, answer: str, provider: LLMProvider, lang: str
) -> Verdict:
    """The owner's answer, any of them when several are separated by "|".

    Settled without a model where possible: the same words with small talk
    around them, or the same day for a date, however it is written. Only
    another wording ("C#" for "c sharp") goes to the provider.
    """
    given = _normalize(answer)
    if not given:
        return _finish(False, challenge, 0.0, lang)
    if len(answer) > SHORT_ANSWER_CHARS:
        return _finish(False, challenge, 1.0, lang)

    accepted = [part.strip() for part in re.split(r"[|｜]", challenge.expected) if part.strip()]
    prompt = _normalize(challenge.prompt)
    days = [day for part in accepted for day in _dates(part)[:1]]
    guessed = _dates(answer)
    if days and guessed:
        right = len(guessed) == 1 and any(_same_date(day, guessed[0]) for day in days)
        return _finish(right, challenge, 1.0, lang)

    for part in map(_normalize, accepted):
        if part and (given == part or _covers(part, given, prompt)):
            return _finish(True, challenge, 1.0, lang)

    # Without a model, "red" is as close to "blue" as "navy" is: a similarity
    # score can't judge an answer of a word or two.
    if provider.name == "local" and all(len(_normalize(part)) <= 24 for part in accepted):
        return _finish(False, challenge, 0.5, lang)
    return _semantic(challenge, answer, provider, lang)


def _grade_free_text(
    challenge: Challenge, answer: str, provider: LLMProvider, lang: str
) -> Verdict:
    return _semantic(challenge, answer, provider, lang)


def _semantic(challenge: Challenge, answer: str, provider: LLMProvider, lang: str) -> Verdict:
    """Hand an open answer to the configured provider."""
    verdict = provider.evaluate_answer(challenge.prompt, challenge.expected, answer)
    if not verdict.judged:
        return Verdict(correct=False, feedback=UNGRADED[lang], judged=False)
    return _finish(verdict.correct, challenge, verdict.confidence, lang)


GRADERS: dict[str, Callable[[Challenge, str, LLMProvider, str], Verdict]] = {
    "yes_no": _grade_yes_no,
    "number": _grade_number,
    "multiple_choice": _grade_multiple_choice,
    "short_text": _grade_short_text,
    "free_text": _grade_free_text,
}


def grade_answer(
    challenge: Challenge, answer: str, provider: LLMProvider, lang: str = "en"
) -> Verdict:
    """Grade one answer using the strategy for its question type."""
    answer = (answer or "").strip()
    if not answer:
        return _not_an_answer("empty", lang)
    grader = GRADERS.get(challenge.type, _grade_free_text)
    return grader(challenge, answer, provider, lang)


def uses_llm(challenge: Challenge) -> bool:
    """Whether grading this question can reach the provider."""
    return challenge.type in {"short_text", "free_text"}
