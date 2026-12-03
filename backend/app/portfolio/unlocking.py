"""Resolves which levels a visitor has unlocked, from what they have solved.

Unlock state is always *derived* — never stored and never trusted from the
client. A visitor's token carries only the question IDs they have solved; the
level graph is re-evaluated from the owner's current configuration on every
request. Changing a rule therefore takes effect immediately.

When levels are switched off globally, every level resolves as unlocked. That
is decided here rather than at each call site, so no caller can forget it.
"""

from __future__ import annotations

from typing import Callable

from app.portfolio.models import Level, PortfolioConfig

# level_id -> solved question ids
SolvedMap = dict[str, list[str]]


def _solved_count(solved: SolvedMap, level: Level) -> int:
    """How many of `level`'s currently-configured questions are solved.

    Intersected with the live question list, so deleting a question cannot
    leave a visitor credited for it.
    """
    valid_ids = {c.id for c in level.ordered_challenges()}
    return len(set(solved.get(level.id, [])) & valid_ids)


def _required_count(level: Level) -> int:
    """Questions that must be answered to consider a level complete."""
    active = level.ordered_challenges()
    return sum(1 for c in active if c.required) or len(active)


def _rule_always(config: PortfolioConfig, level: Level, solved: SolvedMap,
                 unlocked: set[str]) -> bool:
    return True


def _rule_challenges(config: PortfolioConfig, level: Level, solved: SolvedMap,
                     unlocked: set[str]) -> bool:
    source = config.level(level.unlock.level_id or "")
    if source is None:
        # Dangling reference: fail open rather than stranding the visitor.
        return True
    if not source.ordered_challenges():
        # Nothing to prove yet — the owner hasn't authored questions here.
        return True
    if source.id not in unlocked:
        return False
    return _solved_count(solved, source) >= level.unlock.required_correct


def _rule_all_questions(config: PortfolioConfig, level: Level, solved: SolvedMap,
                        unlocked: set[str]) -> bool:
    source = config.level(level.unlock.level_id or "")
    if source is None or not source.ordered_challenges():
        return True
    return _solved_count(solved, source) >= _required_count(source)


def _rule_previous_level(config: PortfolioConfig, level: Level, solved: SolvedMap,
                         unlocked: set[str]) -> bool:
    source = config.level(level.unlock.level_id or "")
    if source is None:
        return True
    if source.id not in unlocked:
        return False
    if not source.ordered_challenges():
        return True
    return _solved_count(solved, source) >= _required_count(source)


# Register new unlock mechanisms here; `models.UnlockType` gates the values.
RULES: dict[str, Callable[[PortfolioConfig, Level, SolvedMap, set[str]], bool]] = {
    "always": _rule_always,
    "challenges": _rule_challenges,
    "all_questions": _rule_all_questions,
    "previous_level": _rule_previous_level,
}


def resolve_unlocked(config: PortfolioConfig, solved: SolvedMap) -> set[str]:
    """Return every unlocked level id.

    Runs to a fixpoint so a chain of dependent levels opens in one pass,
    regardless of declaration order.
    """
    levels = config.ordered_levels()

    # Knowledge mode: the structure is preserved but nothing is gated.
    if not config.settings.levels_enabled:
        return {level.id for level in levels}

    unlocked: set[str] = {lv.id for lv in levels if lv.visibility == "public"}

    for _ in range(len(levels) + 1):
        changed = False
        for level in levels:
            if level.id in unlocked:
                continue
            rule = RULES.get(level.unlock.type, _rule_always)
            if rule(config, level, solved, unlocked):
                unlocked.add(level.id)
                changed = True
        if not changed:
            break

    # A portfolio with levels must always have at least one way in.
    if levels and not unlocked:
        unlocked.add(levels[0].id)
    return unlocked


def is_complete(level: Level, solved: SolvedMap) -> bool:
    """Whether the visitor has answered everything this level asks."""
    if not level.ordered_challenges():
        return True
    return _solved_count(solved, level) >= _required_count(level)


def visible_levels(
    config: PortfolioConfig, unlocked: set[str]
) -> list[Level]:
    """Levels the visitor may see listed.

    Secret levels stay off the map until they are unlocked — that is the point
    of them. Every other level is listed, locked ones included, because a
    visible locked level is what creates the pull to go deeper.
    """
    return [
        level
        for level in config.ordered_levels()
        if level.visibility != "secret" or level.id in unlocked
    ]


def requirement_text(config: PortfolioConfig, level: Level) -> str:
    """Human-readable unlock requirement, safe to show a guest."""
    if not config.settings.levels_enabled:
        return "Open"
    if level.visibility == "public":
        return "Open from the start"

    rule = level.unlock
    source = config.level(rule.level_id or "") if rule.level_id else None

    if rule.type == "always":
        return "Open from the start"

    if source is None or not source.ordered_challenges():
        return "Open from the start"

    if rule.type == "challenges":
        plural = "s" if rule.required_correct != 1 else ""
        return f"Answer {rule.required_correct} question{plural} about {source.name}"

    if rule.type == "all_questions":
        count = _required_count(source)
        plural = "s" if count != 1 else ""
        return f"Answer all {count} question{plural} about {source.name}"

    if rule.type == "previous_level":
        return f"Complete {source.name}"

    return "Locked"
