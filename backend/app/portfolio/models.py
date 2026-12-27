"""Data model for the portfolio layer.

Three groups live here, deliberately separate from the RAG core:
  - settings   — global product mode (levels on/off)
  - structure  — access tiers ("levels" in the code) and their questions
  - presentation — the site (branding), its owner, and the footer
"""

from __future__ import annotations

import copy
import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# How a tier is opened.
#   public     — open to everyone, always (the professional portfolio)
#   challenge  — opened by answering the tier's own questions
#   invitation — opened only by an invitation code the owner shared
AccessType = Literal["public", "challenge", "invitation"]

# The config file's shape. 1 had chained levels with unlock rules; 2 has tiers
# that carry their own questions. Older files are upgraded on load.
SCHEMA_VERSION = 2

# Question kinds. Deterministic types are graded without touching an LLM.
QuestionType = Literal["yes_no", "number", "multiple_choice", "short_text", "free_text"]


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
      short_text      — the answer, matched leniently then semantically; several
                        accepted answers are separated by "|"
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


class Level(BaseModel):
    """One access tier: a named set of documents and how it is opened.

    Called a level in the code and the stored file; the console calls it a
    tier. Tiers are independent: opening one never requires another. Names
    are configuration, never hard-coded.

    A challenge tier is opened by its own questions: any `required_correct`
    of them, or all when `require_all`. Its questions are shown to anyone who
    chooses to explore it; its documents only once it is open. A challenge
    tier with no enabled questions stays closed: nobody can open it until the
    owner writes one.

    Answering a question is an interaction, not proof of identity. Content
    that must reach only trusted people belongs in an invitation tier.
    """

    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    subtitle: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=600)
    order: int = 0
    accent: str | None = Field(default=None, max_length=32)
    access: AccessType = "public"
    # A listed challenge tier is offered to visitors as something to explore;
    # an unlisted one stays out of sight until it is open. Invitation tiers
    # are never shown to anyone who can't open them.
    listed: bool = True
    required_correct: int = Field(default=1, ge=1, le=50)
    require_all: bool = False
    # Access from answering questions lapses after this many days. None keeps
    # it for as long as the visitor's progress token lives.
    access_days: int | None = Field(default=None, ge=1, le=3650)
    # Wrong answers one visitor may give this tier's questions in a day; past
    # that they wait until midnight UTC (app/portfolio/tries.py). 0 = no limit.
    daily_tries: int = Field(default=3, ge=0, le=100)
    # Starter questions, shown under the tier's name on the home page once it
    # is open. Visitors who haven't opened the tier never receive them.
    suggested_questions: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=8
    )
    # A disabled tier is treated as though it does not exist: it is not
    # listed, its questions are not asked, and — importantly — its documents
    # are not retrievable. Disabling is how you take knowledge offline without
    # deleting it or re-indexing later.
    enabled: bool = True
    challenges: list[Challenge] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _from_old_shape(cls, data: Any) -> Any:
        """Accept one level in the old shape (visibility + unlock rule).

        Moving questions between levels needs the whole config; that happens
        in `upgrade_levels`. This only maps the fields, for a single level
        sent on its own.
        """
        if not isinstance(data, dict) or "access" in data:
            return data
        if "unlock" not in data and "visibility" not in data:
            return data
        upgraded, _ = upgrade_levels([data])
        return upgraded[0]

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A tier needs a name.")
        return value

    def ordered_challenges(self) -> list[Challenge]:
        """Enabled questions only, in display order."""
        return sorted(
            (c for c in self.challenges if c.enabled), key=lambda c: (c.order, c.id)
        )

    def gate_challenges(self) -> list[Challenge]:
        """The questions that open this tier. Only challenge tiers have them;
        questions left on other tiers are kept but never asked."""
        return self.ordered_challenges() if self.access == "challenge" else []

    def required_count(self) -> int:
        """Correct answers needed to open this tier; 0 when it can't be opened
        by answering."""
        gate = self.gate_challenges()
        if not gate:
            return 0
        return len(gate) if self.require_all else min(self.required_correct, len(gate))


def upgrade_levels(levels: list[Any]) -> tuple[list[Any], dict[str, list[str]]]:
    """Convert schema-1 levels (a chain) into schema-2 tiers.

    In schema 1 a level's questions opened the *next* level. In schema 2 a
    tier carries the questions that open it. So each gated level takes a copy
    of the questions that used to open it, with the same requirement:

      unlock "always" or visibility "public"   → public tier
      unlock "challenges" (n of level X)        → challenge tier, X's questions, n required
      unlock "all_questions" / "previous_level" → challenge tier, X's questions, all required
      visibility "secret"                       → unlisted

    The chain itself is gone: tiers no longer depend on each other. Questions
    nothing depended on are kept, switched off, so nothing is lost. Returns
    the tiers and, for old progress tokens, which tiers inherited each old
    level's questions.
    """
    originals = {
        level["id"]: copy.deepcopy(level.get("challenges") or [])
        for level in levels
        if isinstance(level, dict) and isinstance(level.get("id"), str)
    }
    aliases: dict[str, list[str]] = {}
    upgraded: list[Any] = []

    for level in levels:
        if not isinstance(level, dict) or "access" in level:
            upgraded.append(level)
            continue
        level = dict(level)
        rule = level.pop("unlock", None)
        rule = rule if isinstance(rule, dict) else {}
        visibility = level.pop("visibility", "gated")
        kind = rule.get("type", "always")
        source = rule.get("level_id")

        level["listed"] = visibility != "secret"
        if visibility == "public" or kind == "always":
            level["access"] = "public"
            level["challenges"] = []
        else:
            level["access"] = "challenge"
            level["challenges"] = copy.deepcopy(originals.get(source, [])) if source else []
            if source in originals:
                aliases.setdefault(source, []).append(level["id"])
            if kind == "challenges":
                level["required_correct"] = rule.get("required_correct", 1)
            else:
                level["require_all"] = True
        upgraded.append(level)

    for level in upgraded:
        if not isinstance(level, dict) or level.get("id") in aliases:
            continue
        kept = {c.get("id") for c in level.get("challenges", []) if isinstance(c, dict)}
        for challenge in originals.get(level.get("id"), []):
            if isinstance(challenge, dict) and challenge.get("id") not in kept:
                level.setdefault("challenges", []).append({**challenge, "enabled": False})

    return upgraded, aliases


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

# How the chosen theme is presented. Each option's first value is its default.
# Themes declare which of these they support in their skin.json `options`;
# motion applies to every theme.
APPEARANCE_CHOICES: dict[str, tuple[str, ...]] = {
    "density": ("comfortable", "compact"),
    "width": ("standard", "wide"),
    "sidebar": ("show", "hide"),
    "motion": ("subtle", "standard", "off"),
    "background": ("ambient", "none"),
    # How messages look: "reading" is question-and-answer prose; "bubbles"
    # and "cards" look like a chat.
    "chat": ("reading", "bubbles", "cards"),
}


class Appearance(BaseModel):
    """Presentation presets for the chosen theme.

    Lenient on purpose: a hand-edited or outdated value falls back to the
    default instead of failing the whole config, so a typo can never take
    the public site down. The console's API (AppearanceUpdate) is strict.
    """

    density: str = "comfortable"
    width: str = "standard"
    sidebar: str = "show"
    motion: str = "subtle"
    background: str = "ambient"
    chat: str = "reading"

    @model_validator(mode="before")
    @classmethod
    def _known_values_only(cls, data: object) -> object:
        if not isinstance(data, dict):
            return {}
        return {
            key: value if value in choices else choices[0]
            for key, choices in APPEARANCE_CHOICES.items()
            for value in [data.get(key, choices[0])]
        }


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
    # Let visitors pick another of the theme's colour schemes for
    # themselves. Only the owner ever chooses the theme.
    allow_visitor_colors: bool = True
    # The colour scheme: one of the chosen skin's `colors` in its skin.json.
    # One the skin doesn't offer falls back to the skin's first.
    theme: str = Field(default="editorial", max_length=32)
    accent: str | None = Field(default=None, max_length=32)
    # Density, width, sidebar, motion, background. See Appearance.
    appearance: Appearance = Field(default_factory=Appearance)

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
    # A professional one-liner: "Event coordinator, festivals and fundraisers".
    headline: str = Field(default="", max_length=160)
    # A short summary in the owner's own words. The assistant uses it for
    # framing (never as evidence for other claims), and it is quoted verbatim
    # — with the headline — when a visitor asks "who are you?" and no
    # document answers that.
    bio: str = Field(default="", max_length=1000)


class IntroLine(BaseModel):
    label: str = Field(default="", max_length=100)
    text: str = Field(..., min_length=1, max_length=500)


class QuickIntro(BaseModel):
    """ "About me in 30 seconds": the owner's own text behind a button on the
    front page, for a visitor in a hurry. Shown word for word, without AI.
    Each line may be written twice, as "Now | 现在"."""

    show: bool = False
    # Blank: the interface's own wording.
    title: str = Field(default="", max_length=130)
    items: list[IntroLine] = Field(default_factory=list, max_length=6)


# How answers sound (Console → Answers & mode). `Branding.voice` adds detail in
# the owner's own words. What each one tells the model: app/llm/prompts.py.
Tone = Literal["gentle", "playful", "concise", "professional"]
PartnerPronoun = Literal["", "she", "he"]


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
    # When the portfolio has no answer, follow "I don't have that" with a
    # short joke in the visitor's language. `jokes` are the owner's own; when
    # none is in the visitor's language, built-in ones are used.
    jokes_enabled: bool = True
    # Whether an answer appears while the AI writes it, or once it is whole.
    live_answers: bool = True
    jokes: list[Annotated[str, Field(max_length=400)]] = Field(default_factory=list, max_length=200)
    # AI answers one visitor gets per day (UTC); past it they get quotes from
    # the documents and a note saying so. 0 = no limit per visitor.
    ai_visitor_limit: int = Field(default=20, ge=0, le=1000)
    # AI answers a day for all visitors together, which is what holds when
    # many addresses ask at once. 0 = no limit of the owner's. The server's
    # AI_DAILY_LIMIT applies either way: the lower of the two counts.
    ai_site_limit: int = Field(default=100, ge=0, le=10_000)
    # Every tone but "professional" may joke back about everyday life. Work
    # questions are answered seriously in all of them.
    tone: Tone = "gentle"
    # Things the AI must never get wrong, in the owner's words, such as "I
    # have two cats, not a dog". Sent to the model with every question as
    # true, so unlike `voice` these may state facts.
    owner_facts: str = Field(default="", max_length=600)
    # What the owner's partner is. Someone who then says "husband", "老公" or
    # "he" of a "she" (or the other way round) gets a fixed correction,
    # without the AI. Empty: nothing is corrected.
    partner_pronoun: PartnerPronoun = ""
    quick_intro: QuickIntro = Field(default_factory=QuickIntro)
    # Names kept out of answers though the documents have them, such as
    # employers: see `app.portfolio.private_names`.
    private_names: str = Field(default="", max_length=2000)
    # Said when someone asks about a skill or tool no document mentions, as
    # "English | 中文". Empty: the usual "I don't have that".
    unlisted_skill_reply: str = Field(default="", max_length=600)
    # Written when a schema-1 config is upgraded: old level id → the tiers
    # that inherited its questions, so answers in an old progress token still
    # count. Empty for configs created since.
    legacy_progress: dict[str, list[str]] = Field(default_factory=dict)

    @property
    def mode(self) -> str:
        return "portfolio" if self.levels_enabled else "knowledge"


class PortfolioConfig(BaseModel):
    """The complete owner-authored configuration for one portfolio."""

    schema_version: int = SCHEMA_VERSION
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
        """The tier documents with no tier belong to: the first public one.

        None when there is no public tier, so unassigned documents stay
        closed rather than defaulting to a gated tier's audience.
        """
        return next((lv.id for lv in self.ordered_levels() if lv.access == "public"), None)

    @model_validator(mode="before")
    @classmethod
    def _upgrade(cls, data: Any) -> Any:
        """Bring a schema-1 config (chained levels) up to tiers."""
        if not isinstance(data, dict):
            return data
        levels = data.get("levels")
        old = isinstance(levels, list) and any(
            isinstance(level, dict) and "access" not in level
            and ("unlock" in level or "visibility" in level)
            for level in levels
        )
        if not old:
            return data
        data = dict(data)
        data["levels"], aliases = upgrade_levels(levels)
        settings = dict(data.get("settings") or {})
        legacy = dict(settings.get("legacy_progress") or {})
        for source, tiers in aliases.items():
            legacy[source] = sorted(set(legacy.get(source, [])) | set(tiers))
        settings["legacy_progress"] = legacy
        data["settings"] = settings
        data["schema_version"] = SCHEMA_VERSION
        return data
