"""Draft model for one-click portfolio setup.

A draft is a *proposal*, never a live portfolio. Nothing here touches the
vector store or the portfolio config until the owner reviews it and applies it
explicitly — importing someone's resume and publishing the result unreviewed
would be the wrong default for a public page.

Every item carries `include`, so the review screen is a checklist rather than
an all-or-nothing accept.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.portfolio.models import AccessType, QuestionOption, QuestionType

SourceKind = Literal["resume", "github", "linkedin", "text"]

# How a draft was produced. Surfaced to the owner so they know whether a model
# wrote the questions or whether they came from deterministic rules.
GeneratedBy = Literal["heuristic", "llm"]


class DraftDocument(BaseModel):
    """A document the wizard proposes to create and index."""

    key: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=200)
    level_key: str = Field(..., min_length=1, max_length=64)
    content: str = Field(..., min_length=1, max_length=400_000)
    source: SourceKind = "text"
    include: bool = True

    @property
    def word_count(self) -> int:
        return len(self.content.split())


class DraftQuestion(BaseModel):
    """A challenge question the wizard proposes.

    Deliberately laxer than `portfolio.models.Challenge`: a draft is a working
    document, so a half-written prompt is valid here. `apply` skips anything
    still blank, and the live `Challenge` model enforces the real rules.
    """

    key: str = Field(..., min_length=1, max_length=64)
    level_key: str = Field(..., min_length=1, max_length=64)
    type: QuestionType = "short_text"
    prompt: str = Field(default="", max_length=500)
    expected: str = Field(default="", max_length=1000)
    options: list[QuestionOption] = Field(default_factory=list)
    hint: str | None = Field(default=None, max_length=300)
    include: bool = True


class DraftLevel(BaseModel):
    """A tier the wizard proposes, flattened for easy editing in the UI.

    The professional material is drafted public. Personal material becomes an
    optional tier, opened by questions about the public portfolio.
    """

    key: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    subtitle: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=600)
    order: int = 0
    access: AccessType = "public"
    required_correct: int = Field(default=1, ge=1, le=50)
    include: bool = True


class DraftIdentity(BaseModel):
    """Who the portfolio is for, as read from the imported material.

    Every value is a guess the owner edits before applying. A blank field
    means "leave the current setting alone", never "clear it", and nothing
    here touches the theme, the voice, the copy, or the contacts.

    `include` defaults to off when the portfolio already has an owner, so a
    second import never quietly renames someone's site.
    """

    site_name: str = Field(default="", max_length=80)
    owner_name: str = Field(default="", max_length=80)
    headline: str = Field(default="", max_length=160)
    bio: str = Field(default="", max_length=1000)
    include: bool = True


class PortfolioDraft(BaseModel):
    """The complete proposal shown on the review screen."""

    identity: DraftIdentity = Field(default_factory=DraftIdentity)
    levels: list[DraftLevel] = Field(default_factory=list, max_length=100)
    documents: list[DraftDocument] = Field(default_factory=list, max_length=200)
    questions: list[DraftQuestion] = Field(default_factory=list, max_length=500)

    generated_by: GeneratedBy = "heuristic"
    sources_used: list[SourceKind] = Field(default_factory=list)
    # Things the owner should look at before applying: guesses the wizard made,
    # content it could not classify, questions it could not derive an answer for.
    warnings: list[str] = Field(default_factory=list)

    def included_levels(self) -> list[DraftLevel]:
        return [level for level in self.levels if level.include]

    def summary(self) -> dict:
        return {
            "levels": len(self.included_levels()),
            "documents": sum(1 for d in self.documents if d.include),
            "questions": sum(1 for q in self.questions if q.include),
        }


class ApplyRequest(BaseModel):
    """A reviewed draft, plus how to treat what already exists."""

    draft: PortfolioDraft
    # "replace" clears existing levels and documents first; "merge" keeps them.
    # Defaults to merge so a mis-click cannot delete an existing portfolio.
    mode: Literal["merge", "replace"] = "merge"


class ApplyResponse(BaseModel):
    documents_created: int
    levels_created: int
    questions_created: int
    warnings: list[str] = Field(default_factory=list)
