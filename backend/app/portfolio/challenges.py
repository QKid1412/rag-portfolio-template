"""Question presentation, hints, and grading.

Five invariants:
  1. `expected` never leaves the server — guests receive prompts and options
     only, and for multiple choice the correct option is not marked.
  2. Only a challenge tier's own questions can be seen or attempted. They are
     the way in, so a visitor may answer them while the tier is still closed;
     its documents stay closed until enough are right.
  3. A hint is delivered only when asked for, and is the owner's hint text —
     never anything derived from the expected answer.
  4. A visitor who used up today's tries at a tier isn't graded at all, so a
     right answer looks no different from a wrong one.
  5. Unlisted challenge tiers can be answered only by someone who already
     knows the question's ids — i.e. nobody, unless the owner shared them.
     Listing is presentation; the requirement is what grants access.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Iterable

from app.llm.base import Verdict
from app.llm.factory import for_visitor, get_provider
from app.llm.visitor_allowance import VisitorAllowance
from app.portfolio.grading import grade_answer, uses_llm
from app.portfolio.models import Challenge, Level, PortfolioConfig, PublicChallenge
from app.portfolio.progress import Progress
from app.portfolio.tries import UnlockTries, tries_note
from app.portfolio.unlocking import effective_solved, resolve_access


class ChallengeError(Exception):
    """Raised when a question cannot be attempted."""


@dataclass
class GradeResult:
    """Outcome of one attempt, including any tiers it opened."""

    verdict: Verdict
    progress: Progress
    newly_unlocked: list[Level]
    solved_in_level: int
    total_in_level: int
    required_in_level: int = 0
    # Tries left today at this tier's questions; None when they aren't limited.
    tries_left: int | None = None


def public_challenges(
    level: Level, progress: Progress, config: PortfolioConfig | None = None
) -> list[PublicChallenge]:
    """A challenge tier's questions, with the visitor's solved flags.

    Deliberately drops `expected`, `explanation`, and the hint text itself —
    the hint is fetched separately, only when the visitor asks for it.
    """
    solved_map = effective_solved(config, progress.solved) if config else progress.solved
    solved = set(solved_map.get(level.id, []))
    return [
        PublicChallenge(
            id=challenge.id,
            type=challenge.type,
            prompt=challenge.prompt,
            options=challenge.options,
            has_hint=bool(challenge.hint),
            solved=challenge.id in solved,
        )
        for challenge in level.gate_challenges()
    ]


def _find(
    config: PortfolioConfig, level_id: str, challenge_id: str
) -> tuple[Level, Challenge]:
    """A gate question. Anything else reads as not found, so ids of
    invitation tiers or questions on public tiers can't be probed."""
    level = config.level(level_id)
    if level is None or level.access != "challenge":
        raise ChallengeError("That question doesn't exist.")
    challenge = next((c for c in level.gate_challenges() if c.id == challenge_id), None)
    if challenge is None:
        raise ChallengeError("That question doesn't exist.")
    return level, challenge


def get_hint(
    config: PortfolioConfig, progress: Progress, level_id: str, challenge_id: str
) -> str:
    """The owner's hint for a question, if they wrote one."""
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
    invitations: Iterable | None = None,
    allowance: VisitorAllowance | None = None,
    tries: UnlockTries | None = None,
    lang: str = "en",
) -> GradeResult:
    """Grade an attempt and return updated progress plus any newly open tiers.

    `tries` holds this visitor's wrong answers today; None doesn't limit them.
    """
    level, challenge = _find(config, level_id, challenge_id)
    invitations = list(invitations or [])
    before = resolve_access(config, progress, invitations)

    if level.id in before.expired_tiers:
        # Time-limited access ran out: start this tier's questions afresh.
        progress.solved.pop(level.id, None)
        progress.granted.pop(level.id, None)
        for old_id, tier_ids in config.settings.legacy_progress.items():
            if level.id in tier_ids:
                progress.solved.pop(old_id, None)
        before = resolve_access(config, progress, invitations)

    already = challenge_id in effective_solved(config, progress.solved).get(level.id, [])
    if already:
        verdict = Verdict(
            correct=True,
            feedback="这题你已经答过了。" if lang == "zh" else "You've already answered this one.",
        )
    elif tries is not None and not tries.take(level):
        verdict = Verdict(correct=False, feedback="", judged=False)
    else:
        provider = get_provider()
        if uses_llm(challenge):
            # Counts toward the daily AI limits even when the answer turns out to
            # match exactly and no call is made: erring towards fewer calls.
            provider = for_visitor(provider, allowance)
        try:
            verdict = grade_answer(challenge, answer, provider, lang)
        except Exception:
            if tries is not None:
                tries.give_back(level)
            raise
        if tries is not None and (verdict.correct or not verdict.judged):
            tries.give_back(level)
        if verdict.correct:
            progress.mark_solved(level.id, challenge_id)

    tries_left = tries.left([level]).get(level.id) if tries is not None else None
    if not verdict.correct:
        space = "" if lang == "zh" else " "
        verdict.feedback = f"{verdict.feedback}{space}{tries_note(tries_left, lang)}".strip()

    after = resolve_access(config, progress, invitations)
    opened = after.open_tiers - before.open_tiers
    now = int(time.time())
    for tier_id in opened:
        progress.granted.setdefault(tier_id, now)

    solved = effective_solved(config, progress.solved)
    valid = {c.id for c in level.gate_challenges()}
    return GradeResult(
        verdict=verdict,
        progress=progress,
        newly_unlocked=[lv for lv in config.ordered_levels() if lv.id in opened],
        solved_in_level=len(set(solved.get(level.id, [])) & valid),
        total_in_level=len(valid),
        required_in_level=level.required_count(),
        tries_left=tries_left,
    )
