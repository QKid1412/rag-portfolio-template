"""Resolves which tiers a visitor may open, from what their token proves.

Access is always *derived* — never stored and never trusted from the client.
A visitor's signed token carries the question ids they have solved, when each
tier opened, and the invitations they redeemed. Tiers are re-evaluated from
the owner's current configuration on every request, so changing a tier,
revoking an invitation, or disabling a question takes effect immediately.

  public      open to everyone
  challenge   open once enough of its own questions are answered (and, if
              the tier says so, for a limited number of days)
  invitation  open only through an active invitation that covers it

An invitation may also cover challenge tiers, opening them without questions.

When tiers are switched off globally ("knowledge mode") public and challenge
tiers are open; invitation tiers still need an invitation, because switching
off the questions must never publish what was shared privately. That is
decided here rather than at each call site, so no caller can forget it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

from app.portfolio.models import Level, PortfolioConfig

if TYPE_CHECKING:  # pragma: no cover
    from app.portfolio.progress import Progress

# tier id -> solved question ids
SolvedMap = dict[str, list[str]]

DAY = 86400


@dataclass(frozen=True)
class Access:
    """What one visitor may open right now."""

    open_tiers: frozenset[str]
    # Invitation ids that are redeemed, not revoked, and not expired.
    invitations: frozenset[str]
    # Challenge tiers whose time-limited access has run out.
    expired_tiers: frozenset[str] = frozenset()

    def can_read(self, tier_id: str | None, invitation_id: str | None = None) -> bool:
        """Whether a document in `tier_id`, optionally meant for one
        invitation only, may be read."""
        if tier_id is None or tier_id not in self.open_tiers:
            return False
        return invitation_id is None or invitation_id in self.invitations


def effective_solved(config: PortfolioConfig, solved: SolvedMap) -> SolvedMap:
    """Solved answers keyed by the tier they now count towards.

    Tokens issued before tiers existed list answers under the level the
    question used to live on. `settings.legacy_progress` says which tiers
    inherited those questions, so old answers keep their credit.
    """
    merged: dict[str, set[str]] = {k: set(v) for k, v in solved.items()}
    for old_id, tier_ids in config.settings.legacy_progress.items():
        answers = solved.get(old_id)
        if not answers:
            continue
        for tier_id in tier_ids:
            merged.setdefault(tier_id, set()).update(answers)
    return {k: sorted(v) for k, v in merged.items()}


def solved_count(level: Level, solved: SolvedMap) -> int:
    """How many of `level`'s current gate questions are solved.

    Intersected with the live question list, so deleting or disabling a
    question cannot leave a visitor credited for it.
    """
    valid = {c.id for c in level.gate_challenges()}
    return len(set(solved.get(level.id, [])) & valid)


def answered_enough(level: Level, solved: SolvedMap) -> bool:
    """Whether the visitor's answers meet this tier's requirement.

    A challenge tier without enabled questions can't be opened this way.
    """
    needed = level.required_count()
    return needed > 0 and solved_count(level, solved) >= needed


def _active_invitations(
    progress: "Progress", invitations: Iterable | None, now: float
) -> dict[str, frozenset[str]]:
    """Redeemed invitations that still work: id -> tiers they cover."""
    if not invitations or not progress.invitations:
        return {}
    held = set(progress.invitations)
    active: dict[str, frozenset[str]] = {}
    for invitation in invitations:
        if invitation.id in held and invitation.is_active(now):
            active[invitation.id] = frozenset(invitation.tier_ids)
    return active


def resolve_access(
    config: PortfolioConfig,
    progress: "Progress",
    invitations: Iterable | None = None,
    now: float | None = None,
) -> Access:
    """Every tier this visitor may open, and the invitations that apply."""
    now = time.time() if now is None else now
    levels = config.ordered_levels()
    active = _active_invitations(progress, invitations, now)
    invited_tiers = set().union(*active.values()) if active else set()
    solved = effective_solved(config, progress.solved)
    knowledge_mode = not config.settings.levels_enabled

    open_tiers: set[str] = set()
    expired: set[str] = set()
    for level in levels:
        if level.id in invited_tiers:
            open_tiers.add(level.id)
        elif level.access == "public":
            open_tiers.add(level.id)
        elif level.access == "challenge":
            if knowledge_mode:
                open_tiers.add(level.id)
            elif answered_enough(level, solved):
                if level.access_days and _lapsed(level, progress, now):
                    expired.add(level.id)
                else:
                    open_tiers.add(level.id)
        # Invitation tiers open only through `invited_tiers`, above.

    return Access(
        open_tiers=frozenset(open_tiers),
        invitations=frozenset(active),
        expired_tiers=frozenset(expired),
    )


def _lapsed(level: Level, progress: "Progress", now: float) -> bool:
    granted = progress.granted.get(level.id) or progress.issued_at or now
    return now - granted > (level.access_days or 0) * DAY


def is_complete(level: Level, solved: SolvedMap) -> bool:
    """Whether the visitor has answered everything this tier asks."""
    gate = level.gate_challenges()
    if not gate:
        return True
    return solved_count(level, solved) >= len(gate)


def visible_levels(config: PortfolioConfig, access: Access) -> list[Level]:
    """Tiers the visitor may see listed.

    Public tiers always. Challenge tiers when listed, or once open — a listed
    locked tier is an invitation to explore, and its questions are how in.
    Invitation tiers only for those who hold one: being invisible to everyone
    else is the point of them.
    """
    shown: list[Level] = []
    for level in config.ordered_levels():
        if level.id in access.open_tiers or level.access == "public":
            shown.append(level)
        elif level.access == "challenge" and level.listed and level.gate_challenges():
            shown.append(level)
    return shown


def requirement_text(config: PortfolioConfig, level: Level) -> str:
    """Human-readable way in, safe to show a guest."""
    if level.access == "public":
        return "Open to everyone"
    if level.access == "invitation":
        return "By invitation"
    if not config.settings.levels_enabled:
        return "Open"
    needed = level.required_count()
    if needed == 0:
        return "Not open yet"
    total = len(level.gate_challenges())
    if needed >= total:
        text = {1: "Answer the question", 2: "Answer both questions"}.get(
            total, f"Answer all {total} questions"
        )
    else:
        text = f"Answer {needed} of {total} questions"
    if level.access_days:
        days = "day" if level.access_days == 1 else "days"
        text += f" · open for {level.access_days} {days}"
    return text
