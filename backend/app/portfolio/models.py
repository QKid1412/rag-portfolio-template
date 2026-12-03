"""Data model for the portfolio layer.

Three groups live here, deliberately separate from the RAG core:
  - settings   — global product mode (levels on/off)
  - structure  — levels, unlock rules, questions
  - presentation — the site (branding), its owner, and the footer
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# Unlock rule kinds. Adding one means adding a member here and a resolver in
# `unlocking.py` — nothing else in the codebase needs to change.
UnlockType = Literal["always", "challenges", "all_questions", "previous_level"]

# How a level behaves once levels are enabled.
#   public — always open, regardless of the unlock rule (an entry level)
#   gated  — the unlock rule decides (the normal case)
#   secret — hidden from the map entirely until its rule is satisfied
LevelVisibility = Literal["public", "gated", "secret"]

# Question kinds. Deterministic types are graded without touching an LLM.
QuestionType = Literal["yes_no", "number", "multiple_choice", "short_text", "free_text"]

THEMES = ("editorial", "minimal", "midnight", "playful", "terminal")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class QuestionOption(BaseModel):
    """One choice in a multiple-choice question."""

    id: str = Field(..., min_length=1, max_length=16)
    text: str = Field(..., min_length=1, max_length=200)


class Challenge(BaseModel):
    """A question that proves the visitor explored a level.

    `expected` is interpreted per `type`:
      yes_no          — "yes" or "no"
      number          — a numeric literal, with optional `tolerance`
      multiple_choice — the id of the correct option
      short_text      — the answer, matched leniently then semantically
      free_text       — the answer, graded semantically

    It is stripped from every guest-facing response by `PublicChallenge`.
    """

    id: str = Field(..., min_length=1, max_length=64)
    type: QuestionType = "free_text"
    prompt: str = Field(..., min_length=1, max_length=500)
    expected: str = Field(default="", max_length=1000)
    options: list[QuestionOption] = Field(default_factory=list)
    tolerance: float | None = Field(default=None, ge=0)
    hint: str | None = Field(default=None, max_length=300)
    explanation: str | None = Field(default=None, max_length=500)
    order: int = 0
    required: bool = True
    # A disabled question is retired without being deleted: guests never see
    # it, and it stops counting toward any unlock requirement. Progress
    # already recorded against it is ignored rather than lost, so re-enabling
    # restores it.
    enabled: bool = True

    @model_validator(mode="after")
    def _check_shape(self) -> "Challenge":
        """Reject configurations that could never be answered correctly."""
        expected = (self.expected or "").strip()

        if self.type == "yes_no":
            if expected.lower() not in {"yes", "no", "true", "false"}:
                raise ValueError("A yes/no question expects 'yes' or 'no'.")
        elif self.type == "number":
            try:
                float(expected.replace(",", ""))
            except ValueError:
                raise ValueError("A number question expects a numeric answer.") from None
        elif self.type == "multiple_choice":
            if len(self.options) < 2:
                raise ValueError("A multiple-choice question needs at least two options.")
            ids = [option.id for option in self.options]
            if len(ids) != len(set(ids)):
                raise ValueError("Multiple-choice option ids must be unique.")
            if expected not in ids:
                raise ValueError("The expected answer must match one of the options.")
        elif not expected:
            raise ValueError("This question needs an expected answer.")

        return self


class PublicChallenge(BaseModel):
    """The guest-visible half of a question.

    Never carries `expected`. Options are included for multiple choice, since
    the visitor has to see them, but the correct one is not marked.
    """

    id: str
    type: QuestionType
    prompt: str
    options: list[QuestionOption] = Field(default_factory=list)
    has_hint: bool = False
    solved: bool = False


class UnlockRule(BaseModel):
    """How a level becomes available.

    always          — open from the first visit
    challenges      — `required_correct` answers solved in `level_id`
    all_questions   — every question in `level_id` solved
    previous_level  — `level_id` unlocked and all of its questions solved
    """

    type: UnlockType = "always"
    level_id: str | None = None
    required_correct: int = Field(default=1, ge=1, le=50)


class Level(BaseModel):
    """One tier of the portfolio. Names are configuration, never hard-coded."""

    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    subtitle: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=600)
    order: int = 0
    accent: str | None = Field(default=None, max_length=32)
    visibility: LevelVisibility = "gated"
    # A disabled level is treated as though it does not exist: it is not
    # listed, its questions are not asked, and — importantly — its documents
    # are not retrievable. Disabling is how you take knowledge offline without
    # deleting it or re-indexing later.
    enabled: bool = True
    unlock: UnlockRule = Field(default_factory=UnlockRule)
    challenges: list[Challenge] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A level needs a name.")
        return value

    def ordered_challenges(self) -> list[Challenge]:
        """Enabled questions only, in display order."""
        return sorted(
            (c for c in self.challenges if c.enabled), key=lambda c: (c.order, c.id)
        )


class ContactLink(BaseModel):
    """One footer contact. Platforms are not hard-coded — a label and a value."""

    id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=40)
    # How to validate the value. Deliberately not a platform list.
    kind: Literal["email", "url"] = "url"
    value: str = Field(..., min_length=1, max_length=300)
    # Which glyph to draw. A free-form slug, not an enum, so a platform the
    # icon set doesn't cover still renders (the UI falls back to a generic
    # link glyph) and adding one later needs no model change.
    icon: str = Field(default="", max_length=32)
    # Which kinds of question this link is a good answer to, so the
    # conversation can offer it in context instead of listing every link under
    # every answer. Blank means "infer it from the icon slug".
    topics: list[str] = Field(default_factory=list, max_length=8)
    enabled: bool = True
    order: int = 0

    @model_validator(mode="after")
    def _check_value(self) -> "ContactLink":
        value = self.value.strip()
        if self.kind == "email":
            if not _EMAIL_RE.match(value):
                raise ValueError(f"“{value}” is not a valid email address.")
        elif not re.match(r"^https?://\S+\.\S+", value):
            raise ValueError(
                f"“{value}” must be a full URL starting with http:// or https://"
            )
        return self

    @property
    def href(self) -> str:
        return f"mailto:{self.value}" if self.kind == "email" else self.value


class Footer(BaseModel):
    """Configurable footer, so contact details are never hard-coded."""

    show: bool = True
    tagline: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=200)
    contacts: list[ContactLink] = Field(default_factory=list)

    def visible_contacts(self) -> list[ContactLink]:
        return sorted(
            (c for c in self.contacts if c.enabled), key=lambda c: (c.order, c.label)
        )


DEFAULT_SITE_NAME = "My Portfolio"


class Branding(BaseModel):
    """The site: what the portfolio is called and how it looks.

    Deliberately separate from `Owner`. The site name is what goes in the
    browser tab and the masthead; the owner is the person the conversation
    speaks for. The two are often the same words, but only the owner decides
    that — nothing here assumes a product name.
    """

    site_name: str = Field(default=DEFAULT_SITE_NAME, max_length=80)
    # The site description: one line under the name, and the page's meta
    # description for search engines and link previews.
    tagline: str = Field(default="", max_length=160)
    intro: str = Field(default="", max_length=600)
    welcome_message: str = Field(default="", max_length=600)
    suggested_questions: list[str] = Field(default_factory=list)

    # How the conversation should sound. This is the *only* source of the
    # assistant's personality — nothing about tone is hard-coded, so two
    # portfolios built from this repo don't answer in the same voice.
    voice: str = Field(default="", max_length=400)

    # Visitor-facing copy. Blank means "use the built-in wording", so an owner
    # only overrides the lines they actually care about.
    chat_placeholder: str = Field(default="", max_length=120)
    challenge_prompt: str = Field(default="", max_length=160)
    unlock_message: str = Field(default="", max_length=200)
    locked_message: str = Field(default="", max_length=200)

    # The whole visitor interface: a folder under frontend/skins/. Checked
    # against what is installed when saved; see skins-guide.md.
    skin: str = Field(default="classic", max_length=32)
    # Let visitors choose a different theme and colours for themselves.
    allow_visitor_theme: bool = True
    # The colour palette, for themes that use palettes.
    theme: str = Field(default="editorial", max_length=32)
    accent: str | None = Field(default=None, max_length=32)
    heading_font: str | None = Field(default=None, max_length=120)
    body_font: str | None = Field(default=None, max_length=120)

    @field_validator("site_name")
    @classmethod
    def _site_name_not_blank(cls, value: str) -> str:
        # A blank title leaves the browser tab showing the URL; fall back to
        # the neutral default rather than rejecting the whole save.
        return value.strip() or DEFAULT_SITE_NAME


class Owner(BaseModel):
    """The person the portfolio belongs to, and the conversation speaks for.

    Every field may be blank. A blank name is not an invitation to invent
    one: the assistant is told it doesn't know it, and the UI falls back to
    the site name. Contact links live on `Footer` — they are the owner's, but
    they are rendered as part of the site.
    """

    name: str = Field(default="", max_length=80)
    # A professional one-liner: "Backend engineer, payments and data".
    headline: str = Field(default="", max_length=160)
    # A short summary in the owner's own words. The assistant uses it for
    # framing (never as evidence for other claims), and it is quoted verbatim
    # — with the headline — when a visitor asks "who are you?" and no
    # document answers that.
    bio: str = Field(default="", max_length=1000)


class PortfolioSettings(BaseModel):
    """Global product mode.

    levels_enabled = True  → Portfolio mode: explore, answer, unlock.
    levels_enabled = False → Knowledge mode: every document is askable.

    Turning levels off never deletes the configured structure, so it can be
    switched back on without reconfiguring anything.

    show_sources = False stops the server sending citations (document names
    and excerpts) with answers at all, rather than only hiding them in the
    page.
    """

    levels_enabled: bool = True
    show_sources: bool = True

    @property
    def mode(self) -> str:
        return "portfolio" if self.levels_enabled else "knowledge"


class PortfolioConfig(BaseModel):
    """The complete owner-authored configuration for one portfolio."""

    settings: PortfolioSettings = Field(default_factory=PortfolioSettings)
    branding: Branding = Field(default_factory=Branding)
    owner: Owner = Field(default_factory=Owner)
    footer: Footer = Field(default_factory=Footer)
    levels: list[Level] = Field(default_factory=list)

    @property
    def levels_active(self) -> bool:
        """Whether level gating actually applies right now."""
        return self.settings.levels_enabled and bool(self.ordered_levels())

    def ordered_levels(self) -> list[Level]:
        """Enabled levels, in display order.

        Everything downstream — unlocking, access control, the guest API —
        reads levels through here, so a disabled level disappears from the
        whole system in one place rather than needing a check at each call
        site. `all_levels()` is the admin-side escape hatch.
        """
        return sorted(
            (level for level in self.levels if level.enabled),
            key=lambda level: (level.order, level.id),
        )

    def all_levels(self) -> list[Level]:
        """Every level including disabled ones — for the admin editor only."""
        return sorted(self.levels, key=lambda level: (level.order, level.id))

    def level(self, level_id: str) -> Level | None:
        """Look up an enabled level. Disabled ones resolve to None."""
        return next((lv for lv in self.ordered_levels() if lv.id == level_id), None)

    def entry_level_id(self) -> str | None:
        """The level unassigned documents fall back to."""
        levels = self.ordered_levels()
        return levels[0].id if levels else None
