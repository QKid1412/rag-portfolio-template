"""Question presentation, hints, and grading.

Three invariants:
  1. `expected` never leaves the server — guests receive prompts and options
     only, and for multiple choice the correct option is not marked.
  2. A question can only be attempted on a level the visitor has unlocked, so
     locked levels don't leak their questions.
  3. A hint is delivered only when asked for, and is the owner's hint text —
     never anything derived from the expected answer.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.llm.base import Verdict
from app.llm.factory import for_visitor, get_provider
from app.portfolio.grading import grade_answer, uses_llm
from app.portfolio.models import Challenge, Level, PortfolioConfig, PublicChallenge
from app.portfolio.progress import Progress
from app.portfolio.unlocking import resolve_unlocked


class ChallengeError(Exception):
    """Raised when a question cannot be attempted."""


@dataclass
class GradeResult:
    """Outcome of one attempt, including any levels it opened."""

    verdict: Verdict
    progress: Progress
    newly_unlocked: list[Level]
    solved_in_level: int
    total_in_level: int


def public_challenges(level: Level, progress: Progress) -> list[PublicChallenge]:
    """Questions for a level, with the visitor's solved flags.

    Deliberately drops `expected`, `explanation`, and the hint text itself —
    the hint is fetched separately, only when the visitor asks for it.
    """
    solved = set(progress.solved.get(level.id, []))
    return [
        PublicChallenge(
            id=challenge.id,
            type=challenge.type,
            prompt=challenge.prompt,
            options=challenge.options,
            has_hint=bool(challenge.hint),
            solved=challenge.id in solved,
        )
        for challenge in level.ordered_challenges()
    ]


def _find(
    config: PortfolioConfig, level_id: str, challenge_id: str
) -> tuple[Level, Challenge]:
    level = config.level(level_id)
    if level is None:
        raise ChallengeError("That level doesn't exist.")
    challenge = next(
        (c for c in level.ordered_challenges() if c.id == challenge_id), None
    )
    if challenge is None:
        raise ChallengeError("That question doesn't exist.")
    return level, challenge


def _require_access(config: PortfolioConfig, progress: Progress, level_id: str) -> None:
    if level_id not in resolve_unlocked(config, progress.solved):
        raise ChallengeError("This knowledge is still hidden.")


def get_hint(
    config: PortfolioConfig, progress: Progress, level_id: str, challenge_id: str
) -> str:
    """The owner's hint for a question, if they wrote one."""
    _require_access(config, progress, level_id)
    _, challenge = _find(config, level_id, challenge_id)
    if not challenge.hint:
        raise ChallengeError("There's no hint for this one.")
    return challenge.hint


def grade(
    config: PortfolioConfig,
    progress: Progress,
    level_id: str,
    challenge_id: str,
    answer: str,
) -> GradeResult:
    """Grade an attempt and return updated progress plus any new unlocks."""
    unlocked_before = resolve_unlocked(config, progress.solved)
    if level_id not in unlocked_before:
        raise ChallengeError("This knowledge is still hidden.")

    level, challenge = _find(config, level_id, challenge_id)

    if challenge_id in progress.solved.get(level_id, []):
        verdict = Verdict(correct=True, feedback="You've already answered this one.")
    else:
        provider = get_provider()
        if uses_llm(challenge):
            # Counts toward the daily AI cap even when the answer turns out to
            # match exactly and no call is made: erring towards fewer calls.
            provider = for_visitor(provider)
        verdict = grade_answer(challenge, answer, provider)
        if verdict.correct:
            progress.mark_solved(level_id, challenge_id)

    unlocked_after = resolve_unlocked(config, progress.solved)
    newly_unlocked = [
        lv for lv in config.ordered_levels() if lv.id in unlocked_after - unlocked_before
    ]

    valid_ids = {c.id for c in level.ordered_challenges()}
    return GradeResult(
        verdict=verdict,
        progress=progress,
        newly_unlocked=newly_unlocked,
        solved_in_level=len(set(progress.solved.get(level_id, [])) & valid_ids),
        total_in_level=len(level.ordered_challenges()),
    )
