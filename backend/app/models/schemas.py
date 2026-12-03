from typing import Literal

from pydantic import BaseModel, Field

from app.portfolio.models import (
    Branding,
    ContactLink,
    Footer,
    Level,
    Owner,
    PortfolioSettings,
    PublicChallenge,
)

# ---------------------------------------------------------------- chat ----


class ChatTurn(BaseModel):
    """One replayed message of recent conversation.

    History lives in the visitor's browser, so it is untrusted input: it is
    length-capped here and used only to resolve references like "it" or "that
    project". It never widens what can be retrieved — access is decided by the
    signed progress token alone.
    """

    role: Literal["user", "assistant"]
    content: str = Field(default="", max_length=4000)


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    # Signed guest progress token; absent for a first-time visitor.
    progress_token: str | None = Field(default=None, max_length=4096)
    # The tail of the conversation, oldest first. Bounded so a long chat costs
    # no more than a short one.
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)
    # A random id this browser generated for itself, so the owner can tell one
    # visitor's questions apart from another's. Stored only as a salted hash.
    visitor_id: str | None = Field(default=None, max_length=64)


class SourceChunk(BaseModel):
    document_id: str
    filename: str
    snippet: str
    score: float | None = None
    level_id: str | None = None
    level_name: str | None = None


class ChatAction(BaseModel):
    """Something the visitor can do, offered alongside an answer.

    The URL is always one the owner configured — resolved on the server from a
    resource id, never written by a language model.
    """

    type: Literal["external_link", "contact"]
    label: str
    icon: str = ""
    url: str


class QueryResponse(BaseModel):
    answer: str
    sources: list[SourceChunk]
    latency_ms: int
    provider: str = "local"
    # answered | unknown | locked | empty | greeting | error
    state: str = "answered"
    actions: list[ChatAction] = Field(default_factory=list)
    # When the answer sits behind a locked level: the id of the *unlocked*
    # level whose remaining questions open it, so the challenge can be offered
    # inline instead of sending the visitor hunting for it. Never the locked
    # level — its questions are not sent to a guest at all.
    challenge_level_id: str | None = None
    # How the answer was decided — strong | weak | none | locked | profile |
    # contact. Server-side only: it goes to the owner's question log and is
    # excluded from what the browser receives.
    evidence: str = Field(default="", exclude=True)


# ------------------------------------------------------------ progress ----


class PublicContact(BaseModel):
    """A footer contact as rendered publicly."""

    label: str
    kind: str
    icon: str = ""
    value: str
    href: str


class PublicFooter(BaseModel):
    show: bool = True
    tagline: str = ""
    note: str = ""
    contacts: list[PublicContact] = Field(default_factory=list)


class LevelState(BaseModel):
    """One level as a guest sees it. Never carries expected answers."""

    id: str
    name: str
    subtitle: str = ""
    description: str = ""
    order: int = 0
    accent: str | None = None
    visibility: str = "gated"
    enabled: bool = True
    unlocked: bool = False
    complete: bool = False
    document_count: int = 0
    requirement: str = ""
    challenges: list[PublicChallenge] = Field(default_factory=list)
    solved_count: int = 0
    challenge_count: int = 0


class SkinInfo(BaseModel):
    """A theme (a "skin" in the code): a whole visitor interface, found on
    disk under frontend/skins/<id>/. See skins-guide.md."""

    id: str
    name: str
    description: str = ""
    # Whether the skin uses the colour palettes (Branding.theme).
    palettes: bool = False


class PortfolioStateResponse(BaseModel):
    """Everything the guest UI needs to render, in one round trip."""

    mode: str = "portfolio"
    levels_enabled: bool = True
    branding: Branding
    owner: Owner
    footer: PublicFooter
    avatar_url: str | None = None
    levels: list[LevelState]
    progress_token: str
    unlocked_count: int
    total_levels: int
    solved_total: int
    challenge_total: int
    documents_available: int
    provider: str
    # Whether this server keeps the visitor-question log, so the page can say so.
    questions_logged: bool = False
    # When False, answers arrive without sources; the page drops stored ones too.
    show_sources: bool = True
    # The installed themes, for a visitor-facing switcher.
    skins: list[SkinInfo] = Field(default_factory=list)


class ChallengeAttemptRequest(BaseModel):
    level_id: str = Field(..., min_length=1, max_length=64)
    challenge_id: str = Field(..., min_length=1, max_length=64)
    answer: str = Field(..., min_length=1, max_length=2000)
    progress_token: str | None = Field(default=None, max_length=4096)


class ChallengeAttemptResponse(BaseModel):
    correct: bool
    feedback: str
    progress_token: str
    newly_unlocked: list[str] = Field(default_factory=list)
    newly_unlocked_names: list[str] = Field(default_factory=list)
    solved_in_level: int = 0
    total_in_level: int = 0


class HintRequest(BaseModel):
    level_id: str = Field(..., min_length=1, max_length=64)
    challenge_id: str = Field(..., min_length=1, max_length=64)
    progress_token: str | None = Field(default=None, max_length=4096)


class HintResponse(BaseModel):
    hint: str


# --------------------------------------------------------------- admin ----


class AdminLoginRequest(BaseModel):
    api_key: str = Field(..., min_length=1, max_length=512)


class DocumentInfo(BaseModel):
    id: str
    filename: str
    display_name: str | None = None
    size_bytes: int
    chunk_count: int
    uploaded_at: str
    summary: str | None = None
    level_id: str | None = None
    order: int = 0
    status: str = "indexed"


class DocumentListResponse(BaseModel):
    documents: list[DocumentInfo]
    total_chunks: int


class DocumentUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    level_id: str | None = Field(default=None, max_length=64)


class DocumentReorderRequest(BaseModel):
    ordered_ids: list[str] = Field(default_factory=list)


class UploadResponse(BaseModel):
    document: DocumentInfo
    message: str


class DeleteResponse(BaseModel):
    message: str
    deleted_id: str


class LevelsUpdateRequest(BaseModel):
    """Full replacement of the level list — simplest correct semantics."""

    levels: list[Level]


class LevelsResponse(BaseModel):
    levels: list[Level]


class BrandingResponse(BaseModel):
    branding: Branding
    owner: Owner
    avatar_url: str | None = None


class OwnerResponse(BaseModel):
    owner: Owner


class FooterResponse(BaseModel):
    footer: Footer


class SettingsResponse(BaseModel):
    settings: PortfolioSettings
    mode: str


class SettingsUpdate(BaseModel):
    """A partial settings change. Fields left out keep their current value,
    so a console screen that knows one switch can't reset the others."""

    levels_enabled: bool | None = None
    show_sources: bool | None = None


class ContactsUpdateRequest(BaseModel):
    contacts: list[ContactLink]


class AIConfigResponse(BaseModel):
    """AI settings as shown to the admin. Never includes the raw key."""

    provider: str
    effective_provider: str
    model: str
    embedding_model: str
    use_local_embeddings: bool
    api_key_configured: bool
    api_key_hint: str | None = None
    local_processor_available: bool = True
    # False on the light build: the console then can't offer local embeddings.
    local_embeddings_available: bool = True
    embedding_signature: str
    index_signature: str | None = None
    reindex_required: bool = False
    # The most recent provider failure since settings last changed, so a bad
    # key or a missing local model is visible here rather than only in a log.
    # Scrubbed of anything key-shaped before it is stored.
    last_error: str | None = None
    last_error_where: str | None = None
    last_error_at: float | None = None


class AIConfigRequest(BaseModel):
    provider: str | None = Field(default=None, max_length=16)
    api_key: str | None = Field(default=None, max_length=512)
    model: str | None = Field(default=None, max_length=120)
    embedding_model: str | None = Field(default=None, max_length=120)
    use_local_embeddings: bool | None = None
    clear_api_key: bool = False


# --------------------------------------------------- visitor questions ----


class VisitorQuestion(BaseModel):
    """One logged question, as the owner sees it."""

    id: str
    asked_at: str
    question: str
    visitor: str = ""
    state: str = "answered"
    answered: bool = True
    provider: str = ""
    level_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)
    mode: str = ""
    evidence: str = ""


class QuestionStats(BaseModel):
    """The few numbers worth showing above the table."""

    total: int = 0
    today: int = 0
    this_week: int = 0
    answered: int = 0
    unanswered: int = 0
    locked: int = 0
    most_asked: list[dict] = Field(default_factory=list)


class VisitorQuestionsResponse(BaseModel):
    questions: list[VisitorQuestion]
    stats: QuestionStats


class HealthResponse(BaseModel):
    # ok | degraded (serving, but the owner has something to fix) |
    # unavailable (503: no question can be answered)
    status: str
    problems: list[str] = Field(default_factory=list)
    documents_indexed: int
    total_chunks: int
    openai_configured: bool
    provider: str = "local"
    levels_configured: int = 0
    levels_enabled: bool = True


class OverviewResponse(BaseModel):
    documents: int
    total_chunks: int
    levels: int
    unassigned_documents: int
    challenges: int
    contacts: int
    theme: str
    mode: str
    levels_enabled: bool
    ai: AIConfigResponse
    # Surfaced on the dashboard because an unanswered question is the single
    # most actionable thing an owner can see about their own portfolio.
    questions_total: int = 0
    questions_unanswered: int = 0


# ------------------------------------------------------------- profile ----
# Kept for backwards compatibility with the original public profile endpoint.


class ProfileResponse(BaseModel):
    avatar_url: str | None = None
    title: str | None = None
    brief: str | None = None


class SettingsRequest(BaseModel):
    title: str = Field(default="", max_length=80)
    brief: str = Field(default="", max_length=280)
