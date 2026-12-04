"""Answer validation, dispatched by question type.

Deterministic types (yes/no, number, multiple choice) are graded locally and
never reach a language model — that is cheaper, instant, and more reliable
than asking a model whether "7" equals 7. Only genuinely open answers are
sent to the provider for semantic judgement.

Adding a question type means adding a grader here and a member to
`models.QuestionType`. Nothing else changes.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Callable

from app.llm.base import LLMProvider, Verdict
from app.portfolio.models import Challenge

_YES = {"yes", "y", "true", "t", "yep", "yeah", "correct", "1", "affirmative"}
_NO = {"no", "n", "false", "f", "nope", "nah", "incorrect", "0", "negative"}

# Grabs the first number in a free-form answer, so "about 7 years" reads as 7.
_NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")

WRONG_FEEDBACK = "Not quite. Explore this level a little more and try again."
RIGHT_FEEDBACK = "That's right."


def _normalize(text: str) -> str:
    """Casefold, strip accents and punctuation, and collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^\w\s]", " ", stripped.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _finish(correct: bool, challenge: Challenge, confidence: float | None = None) -> Verdict:
    """Attach the owner's explanation, which is revealed only for a right answer.

    An explanation usually restates the answer ("business shapes what gets
    built, computer science how well"), so showing it after a wrong guess
    would hand the answer to anyone who typed nonsense first.
    """
    feedback = RIGHT_FEEDBACK if correct else WRONG_FEEDBACK
    if correct and challenge.explanation:
        feedback = f"{feedback} {challenge.explanation}".strip()
    return Verdict(correct=correct, feedback=feedback, confidence=confidence)


# --------------------------------------------------------------- graders --


def _grade_yes_no(challenge: Challenge, answer: str, provider: LLMProvider) -> Verdict:
    normalized = _normalize(answer)
    first = normalized.split(" ")[0] if normalized else ""

    if first in _YES or normalized in _YES:
        given = True
    elif first in _NO or normalized in _NO:
        given = False
    else:
        return Verdict(
            correct=False,
            feedback="Answer with yes or no.",
            confidence=0.0,
        )

    expected = challenge.expected.strip().lower() in {"yes", "true"}
    return _finish(given == expected, challenge, 1.0)


def _grade_number(challenge: Challenge, answer: str, provider: LLMProvider) -> Verdict:
    match = _NUMBER_RE.search(answer.replace(",", ""))
    if not match:
        return Verdict(
            correct=False,
            feedback="Answer with a number.",
            confidence=0.0,
        )

    try:
        given = float(match.group().replace(",", "."))
        expected = float(challenge.expected.replace(",", ""))
    except ValueError:
        return _finish(False, challenge, 0.0)

    tolerance = challenge.tolerance or 0.0
    return _finish(abs(given - expected) <= tolerance, challenge, 1.0)


def _grade_multiple_choice(
    challenge: Challenge, answer: str, provider: LLMProvider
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
            return Verdict(
                correct=False,
                feedback="Choose one of the options.",
                confidence=0.0,
            )
        given = match

    return _finish(given == challenge.expected.strip(), challenge, 1.0)


def _grade_short_text(
    challenge: Challenge, answer: str, provider: LLMProvider
) -> Verdict:
    """Exact-after-normalization first, then fall back to semantic judgement.

    "C#" and "c sharp" should both pass, and so should an answer that means the
    right thing in different words — but the cheap check catches most cases
    before any model is involved.
    """
    given, expected = _normalize(answer), _normalize(challenge.expected)
    if not given:
        return Verdict(correct=False, feedback=WRONG_FEEDBACK, confidence=0.0)

    if given == expected:
        return _finish(True, challenge, 1.0)

    # A short expected answer contained in a longer sentence still counts.
    if expected and (expected in given or given in expected):
        return _finish(True, challenge, 0.9)

    return _semantic(challenge, answer, provider)


def _grade_free_text(challenge: Challenge, answer: str, provider: LLMProvider) -> Verdict:
    return _semantic(challenge, answer, provider)


def _semantic(challenge: Challenge, answer: str, provider: LLMProvider) -> Verdict:
    """Hand an open answer to the configured provider."""
    verdict = provider.evaluate_answer(challenge.prompt, challenge.expected, answer)
    if verdict.correct and challenge.explanation:
        verdict.feedback = f"{verdict.feedback} {challenge.explanation}".strip()
    return verdict


GRADERS: dict[str, Callable[[Challenge, str, LLMProvider], Verdict]] = {
    "yes_no": _grade_yes_no,
    "number": _grade_number,
    "multiple_choice": _grade_multiple_choice,
    "short_text": _grade_short_text,
    "free_text": _grade_free_text,
}


def grade_answer(
    challenge: Challenge, answer: str, provider: LLMProvider
) -> Verdict:
    """Grade one answer using the strategy for its question type."""
    answer = (answer or "").strip()
    if not answer:
        return Verdict(
            correct=False,
            feedback="Write an answer and I'll take a look.",
            confidence=0.0,
        )

    grader = GRADERS.get(challenge.type, _grade_free_text)
    return grader(challenge, answer, provider)


def uses_llm(challenge: Challenge) -> bool:
    """Whether grading this question can reach the provider."""
    return challenge.type in {"short_text", "free_text"}
