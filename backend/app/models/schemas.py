from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.portfolio.models import (
    Branding,
    Footer,
    Level,
    Owner,
    PortfolioSettings,
    PublicChallenge,
    upgrade_levels,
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
    # Ignored. Older pages sent an id the browser made up; the visitor id now
    # comes from the signed progress token, so a page can't choose its own.
    visitor_id: str | None = Field(default=None, max_length=64)
    # Sent by the console's live preview. Honoured only for the signed-in
    # owner: their preview questions stay out of the visitor-question log.
    preview: bool = False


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
    # When the answer sits in a listed challenge tier the visitor hasn't
    # opened: that tier's id, so its questions can be offered inline. Never an
    # invitation tier or an unlisted one.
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
    """One tier as a guest sees it. Never carries expected answers."""

    id: str
    name: str
    subtitle: str = ""
    description: str = ""
    order: int = 0
    accent: str | None = None
    # public | challenge | invitation
    access: str = "public"
    enabled: bool = True
    unlocked: bool = False
    complete: bool = False
    document_count: int = 0
    requirement: str = ""
    # A challenge tier's own questions: the way in, shown whether or not it
    # is open yet. Empty for every other tier.
    challenges: list[PublicChallenge] = Field(default_factory=list)
    solved_count: int = 0
    challenge_count: int = 0
    # Correct answers needed to open it (challenge tiers only).
    required_count: int = 0
    # Unix time this visitor's access ends, when the tier's access lapses.
    open_until: int | None = None
    # Whether the visitor's access came from an invitation.
    invited: bool = False


class SkinColor(BaseModel):
    """One colour scheme a skin offers, from its skin.json."""

    id: str
    name: str
    # Shown in the console and in the visitor's colour menu.
    swatch: str = ""
    background: str = ""
    text: str = ""


class SkinInfo(BaseModel):
    """A theme (a "skin" in the code): a whole visitor interface, found on
    disk under frontend/skins/<id>/. See skins-guide.md."""

    id: str
    name: str
    description: str = ""
    # The skin's colour schemes, its default first. Empty: it has one look.
    colors: list[SkinColor] = Field(default_factory=list)
    # Appearance options it supports besides motion: density, width,
    # sidebar, background.
    options: list[str] = Field(default_factory=list)
    # A picture of it for the console, when the folder has thumbnail.svg.
    thumbnail: str = ""


class AppearanceUpdate(BaseModel):
    """What the console's Appearance page saves. Strict: an unknown value
    is a 422, never silently stored."""

    skin: str = Field(..., max_length=32)
    palette: str = Field(default="", max_length=32)
    # Whether visitors may switch to another of the theme's colour schemes.
    visitor_palettes: bool = True
    accent: str | None = Field(default=None, max_length=32)
    density: Literal["comfortable", "compact"] = "comfortable"
    width: Literal["standard", "wide"] = "standard"
    sidebar: Literal["show", "hide"] = "show"
    motion: Literal["subtle", "standard", "off"] = "subtle"
    background: Literal["ambient", "none"] = "ambient"
    chat: Literal["reading", "bubbles", "cards"] = "reading"


class AppearanceResponse(AppearanceUpdate):
    skins: list[SkinInfo] = Field(default_factory=list)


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
    # Tiers this visitor can see that are open, and that they can see at all.
    unlocked_count: int
    total_levels: int
    solved_total: int
    challenge_total: int
    # Labels of the invitations this visitor holds that still work.
    invitations: list[str] = Field(default_factory=list)
    documents_available: int
    provider: str
    # Whether this server keeps the visitor-question log, so the page can say so.
    questions_logged: bool = False
    # When False, answers arrive without sources; the page drops stored ones too.
    show_sources: bool = True
    # The installed themes and their colour schemes. The page reads its own
    # skin's colours from here; only the owner chooses the theme.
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
    required_in_level: int = 0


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
    invitation_id: str | None = None
    order: int = 0
    # pending | uploading | processing | ready | failed
    status: str = "ready"
    # Why it failed, for the owner. Never file content.
    error: str | None = None
    content_type: str | None = None
    # "content" for files from the content folder (re-indexed at startup).
    source: str | None = None


class IndexStatusResponse(BaseModel):
    running: bool = False
    total: int = 0
    done: int = 0
    # Ready documents with no vectors (empty while a rebuild runs).
    missing: list[str] = Field(default_factory=list)
    rebuilt: list[str] = Field(default_factory=list)
    missing_files: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    finished_at: float | None = None
    # Why a rebuild can't run now (no embedding model, or a model change).
    blocked: str | None = None


class DocumentListResponse(BaseModel):
    documents: list[DocumentInfo]
    total_chunks: int


class DocumentUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    level_id: str | None = Field(default=None, max_length=64)
    # An invitation id to reserve the document for its holders; "" for none.
    invitation_id: str | None = Field(default=None, max_length=64)


class DocumentReorderRequest(BaseModel):
    ordered_ids: list[str] = Field(default_factory=list)


class UploadResponse(BaseModel):
    document: DocumentInfo
    message: str


class DeleteResponse(BaseModel):
    message: str
    deleted_id: str


class InvitationRedeemRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=128)
    progress_token: str | None = Field(default=None, max_length=4096)


class InvitationRedeemResponse(BaseModel):
    progress_token: str
    label: str
    opened: list[str] = Field(default_factory=list)
    opened_names: list[str] = Field(default_factory=list)


class InvitationInfo(BaseModel):
    """An invitation as the owner sees it. Never the code or its hash."""

    id: str
    label: str
    tier_ids: list[str]
    note: str = ""
    status: str
    created_at: int
    expires_at: int | None = None
    revoked_at: int | None = None
    uses: int = 0
    last_used_at: int | None = None
    code_hint: str = ""
    document_count: int = 0


class InvitationCreateRequest(BaseModel):
    label: str = Field(..., min_length=1, max_length=80)
    tier_ids: list[str] = Field(default_factory=list, max_length=50)
    # Days from now; None never expires.
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    note: str = Field(default="", max_length=300)


class InvitationUpdateRequest(BaseModel):
    label: str | None = Field(default=None, max_length=80)
    tier_ids: list[str] | None = Field(default=None, max_length=50)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    # True removes the expiry; takes precedence over expires_in_days.
    never_expires: bool = False
    note: str | None = Field(default=None, max_length=300)


class InvitationCodeResponse(BaseModel):
    """Returned once, when a code is made. The code is not stored."""

    invitation: InvitationInfo
    code: str
    link: str


class InvitationListResponse(BaseModel):
    invitations: list[InvitationInfo]


class VisitorRow(BaseModel):
    visitor: str
    first_seen: int
    last_seen: int
    open_tiers: list[str] = Field(default_factory=list)
    solved: int = 0
    invitations: list[str] = Field(default_factory=list)
    last_event: str = ""


class VisitorsResponse(BaseModel):
    visitors: list[VisitorRow]
    total: int


class LevelsUpdateRequest(BaseModel):
    """Full replacement of the tier list — simplest correct semantics."""

    levels: list[Level]

    @model_validator(mode="before")
    @classmethod
    def _upgrade(cls, data):
        """A list in the old chained shape moves its questions as a whole."""
        if isinstance(data, dict) and isinstance(data.get("levels"), list):
            data = {**data, "levels": upgrade_levels(data["levels"])[0]}
        return data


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


class ProviderStatus(BaseModel):
    """One AI provider as the owner sees it. Never includes a key."""

    id: str
    label: str
    # A usable key (and, for an OpenAI-compatible API, base URL and model).
    configured: bool
    key_hint: str | None = None
    # Where the key comes from: the environment variable to set.
    key_env: str
    # True only for OpenAI without a database: its key can be saved here.
    key_settable_in_console: bool = False
    model: str = ""
    supports_embeddings: bool = False
    embedding_model: str | None = None
    # Whether this provider can embed right now (key plus embedding model).
    embeddings_configured: bool = False
    # OpenAI-compatible only, without credentials or query string.
    base_url: str | None = None


class AIConfigResponse(BaseModel):
    """AI settings as shown to the admin. Never includes a raw key."""

    provider: str
    effective_provider: str
    # What actually answers now: differs from effective_provider when that
    # provider's client could not be created (see last_error).
    active_provider: str = "local"
    # OpenAI's models, under the names they always had.
    model: str
    embedding_model: str
    use_local_embeddings: bool
    # OpenAI's key, as before.
    api_key_configured: bool
    api_key_hint: str | None = None
    # With a database no key is ever stored; they come from the environment.
    api_key_from_environment: bool = False
    # Every provider, configured or not, in the order "auto" tries them.
    providers: list[ProviderStatus] = Field(default_factory=list)
    configured_providers: list[str] = Field(default_factory=list)
    # The owner's embedding choice, and what it resolves to.
    embedding_provider: str = "auto"
    effective_embedding_provider: str = "local"
    # False when nothing can embed (search is down); `embedding_problem` says why.
    embeddings_available: bool = True
    embedding_problem: str | None = None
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
    """A partial AI settings change. Only OpenAI's key can be sent, and only
    without a database; other keys and the OpenAI-compatible base URL are
    environment-only, so there are no fields for them."""

    provider: str | None = Field(default=None, max_length=24)
    api_key: str | None = Field(default=None, max_length=512)
    model: str | None = Field(default=None, max_length=120)
    embedding_model: str | None = Field(default=None, max_length=120)
    use_local_embeddings: bool | None = None
    clear_api_key: bool = False
    embedding_provider: str | None = Field(default=None, max_length=24)
    anthropic_model: str | None = Field(default=None, max_length=120)
    gemini_model: str | None = Field(default=None, max_length=120)
    gemini_embedding_model: str | None = Field(default=None, max_length=120)
    compatible_model: str | None = Field(default=None, max_length=120)
    compatible_embedding_model: str | None = Field(default=None, max_length=120)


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
    # Providers with a usable key (never the keys), and which one embeds.
    providers_configured: list[str] = Field(default_factory=list)
    embedding_provider: str = "local"
    levels_configured: int = 0
    levels_enabled: bool = True
    # files | database
    storage: str = "files"
    # Where uploaded files and the avatar live: local | r2
    files: str = "local"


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
# Returned after an avatar upload.


class ProfileResponse(BaseModel):
    avatar_url: str | None = None
    title: str | None = None
    brief: str | None = None
