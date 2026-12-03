import hmac
from dataclasses import asdict

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings
from app.llm.factory import get_provider, last_provider_error, reset_provider, scrub
from app.models.schemas import (
    AdminLoginRequest,
    AIConfigRequest,
    AIConfigResponse,
    BrandingResponse,
    ChallengeAttemptRequest,
    ChallengeAttemptResponse,
    DeleteResponse,
    DocumentInfo,
    DocumentListResponse,
    DocumentReorderRequest,
    DocumentUpdateRequest,
    FooterResponse,
    HealthResponse,
    HintRequest,
    HintResponse,
    LevelState,
    LevelsResponse,
    LevelsUpdateRequest,
    OverviewResponse,
    OwnerResponse,
    PortfolioStateResponse,
    ProfileResponse,
    PublicContact,
    PublicFooter,
    QueryRequest,
    QueryResponse,
    QuestionStats,
    SettingsRequest,
    SettingsResponse,
    SettingsUpdate,
    SkinInfo,
    UploadResponse,
    VisitorQuestion,
    VisitorQuestionsResponse,
)
from app.portfolio import challenges as challenge_service
from app.portfolio import progress as progress_service
from app.portfolio.models import Branding, Footer, Owner
from app.portfolio.store import get_store as get_portfolio_store
from app.portfolio.unlocking import (
    is_complete,
    requirement_text,
    resolve_unlocked,
    visible_levels,
)
from app.rag.access import build_policy
from app.rag.conversation import Turn
from app.rag.ingest import IngestionService
from app.rag.query import RAGService
from app.rag.vector_store import reset_embedding_service
from app.services.skins import list_skins, skin_exists
from app.security import (
    ADMIN_COOKIE_NAME,
    ADMIN_SESSION_SECONDS,
    create_admin_session,
    require_admin,
)
from app.services.ai_config import get_store as get_ai_store
from app.services.ai_config import local_embeddings_installed, resolve_ai_config
from app.services.profile import ProfileService
from app.services.questions import get_log as get_question_log

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)

ingestion_service = IngestionService()
rag_service = RAGService()
profile_service = ProfileService()
portfolio_store = get_portfolio_store()
ai_store = get_ai_store()
question_log = get_question_log()


def verify_admin_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    require_admin(request, x_api_key)


def _ai_config_response() -> AIConfigResponse:
    config = resolve_ai_config()
    error = last_provider_error()
    return AIConfigResponse(
        provider=config.provider,
        effective_provider=config.effective_provider,
        model=config.model,
        embedding_model=config.embedding_model,
        use_local_embeddings=config.use_local_embeddings,
        api_key_configured=config.openai_usable,
        api_key_hint=config.masked_key(),
        local_processor_available=settings.local_processor_enabled,
        local_embeddings_available=local_embeddings_installed(),
        embedding_signature=config.embedding_signature,
        index_signature=ingestion_service.index_signature(),
        reindex_required=ingestion_service.reindex_required(),
        last_error=error.message if error else None,
        last_error_where=error.where if error else None,
        last_error_at=error.at if error else None,
    )


# ============================================================== admin auth ===


@router.post("/admin/session", status_code=204, response_model=None)
@limiter.limit("10/minute")
def create_admin_login(
    request: Request, payload: AdminLoginRequest, response: Response
) -> Response:
    # Rate-limited because this is the one endpoint where guessing the admin
    # key costs nothing but a request.
    if not settings.admin_api_key or not hmac.compare_digest(payload.api_key, settings.admin_api_key):
        raise HTTPException(status_code=401, detail="Incorrect admin key.")
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=create_admin_session(),
        httponly=True,
        secure=settings.admin_cookie_secure,
        samesite="lax",
        max_age=ADMIN_SESSION_SECONDS,
        path="/",
    )
    response.status_code = 204
    return response


@router.delete("/admin/session", status_code=204, response_model=None)
def delete_admin_login(response: Response) -> Response:
    response.delete_cookie(ADMIN_COOKIE_NAME, path="/")
    response.status_code = 204
    return response


# ================================================================== public ===


def _readiness_problems() -> tuple[list[str], bool]:
    """What stops search from working, and whether it is fatal.

    Fatal problems mean no question can be answered: there is nothing to turn
    text into vectors, or the vector store cannot be read. A stale index is
    reported but not fatal — the site still serves, and the owner fixes it
    from the console.
    """
    problems: list[str] = []
    fatal = False
    if resolve_ai_config().embeddings_are_local and not local_embeddings_installed():
        problems.append(
            "No embeddings available: install backend/requirements-local.txt or configure an API key."
        )
        fatal = True
    try:
        ingestion_service.vector_store.count_chunks()
    except Exception:
        problems.append("The vector store could not be read.")
        fatal = True
    if ingestion_service.reindex_required():
        problems.append("Documents were indexed with a different embedding model; re-index from the console.")
    return problems, fatal


@router.get("/health", response_model=HealthResponse)
def health(response: Response) -> HealthResponse:
    """Readiness, not just liveness: 503 when no question could be answered.

    Uptime checks that only need "is the process serving" should probe
    `HEAD /` instead.
    """
    problems, fatal = _readiness_problems()
    if fatal:
        response.status_code = 503
    docs, total_chunks = ingestion_service.list_documents()
    config = portfolio_store.load()
    return HealthResponse(
        status="unavailable" if fatal else ("degraded" if problems else "ok"),
        problems=problems,
        documents_indexed=len(docs),
        total_chunks=total_chunks,
        openai_configured=resolve_ai_config().openai_usable,
        provider=get_provider().name,
        levels_configured=len(config.levels),
        levels_enabled=config.settings.levels_enabled,
    )


def _public_footer(footer: Footer) -> PublicFooter:
    return PublicFooter(
        show=footer.show,
        tagline=footer.tagline,
        note=footer.note,
        contacts=[
            PublicContact(
                label=contact.label,
                kind=contact.kind,
                # Fall back to the kind, so a contact with no icon chosen
                # still renders something sensible.
                icon=contact.icon or contact.kind,
                value=contact.value,
                href=contact.href,
            )
            for contact in footer.visible_contacts()
        ],
    )


@router.get("/portfolio/state", response_model=PortfolioStateResponse)
def portfolio_state(progress_token: str | None = None) -> PortfolioStateResponse:
    """Everything the guest UI renders: branding, levels, and progression.

    Unlock state is recomputed from the signed token on every call, so a
    tampered or absent token simply yields the entry level.
    """
    config = portfolio_store.load()
    progress = progress_service.decode(progress_token)
    unlocked = resolve_unlocked(config, progress.solved)

    ingestion_service.registry.reload()
    documents = ingestion_service.registry.list_documents()
    fallback_level = config.entry_level_id()
    counts: dict[str, int] = {}
    for doc in documents:
        level_id = doc.get("level_id") or fallback_level
        if level_id:
            counts[level_id] = counts.get(level_id, 0) + 1

    levels: list[LevelState] = []
    solved_total = challenge_total = 0
    for level in visible_levels(config, unlocked):
        is_unlocked = level.id in unlocked
        public = challenge_service.public_challenges(level, progress)
        solved_count = sum(1 for c in public if c.solved)
        solved_total += solved_count
        challenge_total += len(public)
        levels.append(
            LevelState(
                id=level.id,
                name=level.name,
                subtitle=level.subtitle,
                description=level.description,
                order=level.order,
                accent=level.accent,
                visibility=level.visibility,
                unlocked=is_unlocked,
                complete=is_unlocked and is_complete(level, progress.solved),
                document_count=counts.get(level.id, 0),
                requirement=requirement_text(config, level),
                # Locked levels expose no prompts at all.
                challenges=public if is_unlocked else [],
                solved_count=solved_count if is_unlocked else 0,
                challenge_count=len(public),
            )
        )

    available = sum(counts.get(level_id, 0) for level_id in unlocked)
    return PortfolioStateResponse(
        mode=config.settings.mode,
        levels_enabled=config.settings.levels_enabled,
        branding=config.branding,
        owner=config.owner,
        footer=_public_footer(config.footer),
        avatar_url=profile_service.public_profile().get("avatar_url"),
        levels=levels if config.levels_active else [],
        progress_token=progress_service.encode(progress),
        unlocked_count=len(unlocked),
        total_levels=len(config.ordered_levels()),
        solved_total=solved_total,
        challenge_total=challenge_total,
        documents_available=len(documents) if not config.levels_active else available,
        provider=get_provider().name,
        questions_logged=settings.log_visitor_questions,
        show_sources=config.settings.show_sources,
        skins=list_skins(),
    )


@router.get("/skins", response_model=list[SkinInfo])
def get_skins() -> list[SkinInfo]:
    """The installed themes. Public: they are files any visitor can load."""
    return list_skins()


@router.post("/query", response_model=QueryResponse)
@limiter.limit(f"{settings.rate_limit_per_minute}/minute")
def query_question(request: Request, request_body: QueryRequest) -> QueryResponse:
    config = portfolio_store.load()
    progress = progress_service.decode(request_body.progress_token)
    ingestion_service.registry.reload()
    policy = build_policy(config, ingestion_service.registry, progress)

    question = request_body.question.strip()
    documents = ingestion_service.documents_by_id()
    response = rag_service.query(
        question,
        policy=policy,
        config=config,
        registry_docs=documents,
        history=[
            Turn(role=turn.role, content=turn.content) for turn in request_body.history
        ],
    )

    # Greetings aren't questions about the portfolio, and logging them would
    # bury the gaps this log exists to surface.
    if settings.log_visitor_questions and response.state != "greeting":
        question_log.record(
            question,
            state=response.state,
            visitor_id=request_body.visitor_id,
            provider=response.provider,
            level_ids=[s.level_id for s in response.sources if s.level_id],
            document_ids=[s.document_id for s in response.sources],
            mode=config.settings.mode,
            evidence=response.evidence,
        )

    # The owner's log above still records which documents answered; with
    # citations off, the visitor's response carries none at all.
    if not config.settings.show_sources:
        response = response.model_copy(update={"sources": []})
    return response


@router.post("/challenges/attempt", response_model=ChallengeAttemptResponse)
@limiter.limit("20/minute")
def attempt_challenge(
    request: Request, request_body: ChallengeAttemptRequest
) -> ChallengeAttemptResponse:
    config = portfolio_store.load()
    progress = progress_service.decode(request_body.progress_token)
    try:
        result = challenge_service.grade(
            config,
            progress,
            request_body.level_id,
            request_body.challenge_id,
            request_body.answer.strip(),
        )
    except challenge_service.ChallengeError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    return ChallengeAttemptResponse(
        correct=result.verdict.correct,
        feedback=result.verdict.feedback,
        progress_token=progress_service.encode(result.progress),
        newly_unlocked=[level.id for level in result.newly_unlocked],
        newly_unlocked_names=[level.name for level in result.newly_unlocked],
        solved_in_level=result.solved_in_level,
        total_in_level=result.total_in_level,
    )


@router.post("/challenges/hint", response_model=HintResponse)
@limiter.limit("30/minute")
def challenge_hint(request: Request, request_body: HintRequest) -> HintResponse:
    """Deliver a hint only when asked for, and only for an unlocked level."""
    config = portfolio_store.load()
    progress = progress_service.decode(request_body.progress_token)
    try:
        hint = challenge_service.get_hint(
            config, progress, request_body.level_id, request_body.challenge_id
        )
    except challenge_service.ChallengeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return HintResponse(hint=hint)


@router.get("/profile", response_model=ProfileResponse)
def get_profile() -> ProfileResponse:
    """Legacy public profile shape, backed by the portfolio branding config."""
    branding = portfolio_store.load().branding
    return ProfileResponse(
        avatar_url=profile_service.public_profile().get("avatar_url"),
        title=branding.site_name or None,
        brief=branding.intro or None,
    )


@router.get("/profile/avatar", response_model=None)
def get_avatar() -> FileResponse:
    path = profile_service.avatar_path()
    if not path:
        raise HTTPException(status_code=404, detail="No avatar configured.")
    return FileResponse(path)


# =================================================================== admin ===


@router.get("/admin/overview", response_model=OverviewResponse)
def admin_overview(_: None = Depends(verify_admin_key)) -> OverviewResponse:
    config = portfolio_store.load()
    documents, total_chunks = ingestion_service.list_documents()
    known_levels = {level.id for level in config.levels}
    unassigned = sum(
        1 for doc in documents if (doc.get("level_id") or "") not in known_levels
    )
    question_stats = question_log.stats()
    return OverviewResponse(
        documents=len(documents),
        total_chunks=total_chunks,
        levels=len(config.levels),
        unassigned_documents=unassigned,
        challenges=sum(len(level.challenges) for level in config.levels),
        contacts=len(config.footer.contacts),
        theme=config.branding.theme,
        mode=config.settings.mode,
        levels_enabled=config.settings.levels_enabled,
        ai=_ai_config_response(),
        questions_total=question_stats["total"],
        questions_unanswered=question_stats["unanswered"],
    )


@router.get("/admin/questions", response_model=VisitorQuestionsResponse)
def admin_questions(
    search: str = "",
    status: str = "all",
    days: int | None = None,
    limit: int = 200,
    _: None = Depends(verify_admin_key),
) -> VisitorQuestionsResponse:
    """What visitors have asked. Owner-only — this is the whole log.

    A visitor can never read this: there is no public route to it, and the
    stored visitor handle is a salted hash, so even the owner cannot use it to
    identify anyone.
    """
    records = question_log.search(
        text=search, status=status, days=days, limit=max(1, min(limit, 500))
    )
    return VisitorQuestionsResponse(
        questions=[VisitorQuestion(**asdict(record)) for record in records],
        stats=QuestionStats(**question_log.stats()),
    )


@router.delete("/admin/questions", status_code=204, response_model=None)
def clear_admin_questions(_: None = Depends(verify_admin_key)) -> Response:
    """Erase the log. The owner's data, so the owner can drop it."""
    question_log.clear()
    return Response(status_code=204)


@router.get("/settings", response_model=SettingsResponse)
def get_settings(_: None = Depends(verify_admin_key)) -> SettingsResponse:
    config = portfolio_store.load()
    return SettingsResponse(settings=config.settings, mode=config.settings.mode)


@router.put("/settings", response_model=SettingsResponse)
def put_settings(
    payload: SettingsUpdate,
    _: None = Depends(verify_admin_key),
) -> SettingsResponse:
    """Change product settings: portfolio or knowledge mode, and citations.

    Only the fields sent change. Level and document assignments are left
    untouched, so every switch is fully reversible.
    """
    current = portfolio_store.load().settings
    changes = payload.model_dump(exclude_none=True)
    config = portfolio_store.save_settings(current.model_copy(update=changes))
    return SettingsResponse(settings=config.settings, mode=config.settings.mode)


@router.get("/footer", response_model=FooterResponse)
def get_footer(_: None = Depends(verify_admin_key)) -> FooterResponse:
    return FooterResponse(footer=portfolio_store.load().footer)


@router.put("/footer", response_model=FooterResponse)
def put_footer(
    payload: Footer,
    _: None = Depends(verify_admin_key),
) -> FooterResponse:
    ids = [contact.id for contact in payload.contacts]
    if len(ids) != len(set(ids)):
        raise HTTPException(status_code=400, detail="Contact ids must be unique.")
    config = portfolio_store.save_footer(payload)
    return FooterResponse(footer=config.footer)


@router.get("/documents", response_model=DocumentListResponse)
def list_documents(_: None = Depends(verify_admin_key)) -> DocumentListResponse:
    docs, total_chunks = ingestion_service.list_documents()
    return DocumentListResponse(
        documents=[DocumentInfo(**doc) for doc in docs],
        total_chunks=total_chunks,
    )


@router.post("/documents/upload", response_model=UploadResponse)
@limiter.limit("10/minute")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    level_id: str | None = Form(default=None),
    _: None = Depends(verify_admin_key),
) -> UploadResponse:
    config = portfolio_store.load()
    known = {level.id for level in config.levels}
    resolved_level = level_id if level_id in known else config.entry_level_id()

    try:
        record = ingestion_service.ingest_upload(file, level_id=resolved_level)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Ingestion failed: {scrub(str(exc))}"
        ) from exc

    return UploadResponse(
        document=DocumentInfo(**record),
        message=f"Indexed {record['filename']} into {record['chunk_count']} chunks.",
    )


@router.patch("/documents/{document_id}", response_model=DocumentInfo)
def update_document(
    document_id: str,
    payload: DocumentUpdateRequest,
    _: None = Depends(verify_admin_key),
) -> DocumentInfo:
    config = portfolio_store.load()
    known = {level.id for level in config.levels}
    if payload.level_id is not None and payload.level_id not in known:
        raise HTTPException(status_code=400, detail="Unknown level.")
    try:
        record = ingestion_service.registry.update(
            document_id,
            display_name=payload.display_name,
            level_id=payload.level_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return DocumentInfo(**record)


@router.post("/documents/reorder", response_model=DocumentListResponse)
def reorder_documents(
    payload: DocumentReorderRequest,
    _: None = Depends(verify_admin_key),
) -> DocumentListResponse:
    ingestion_service.registry.reorder(payload.ordered_ids)
    docs, total_chunks = ingestion_service.list_documents()
    return DocumentListResponse(
        documents=[DocumentInfo(**doc) for doc in docs],
        total_chunks=total_chunks,
    )


@router.delete("/documents/{document_id}", response_model=DeleteResponse)
def delete_document(
    document_id: str,
    _: None = Depends(verify_admin_key),
) -> DeleteResponse:
    try:
        ingestion_service.delete_document(document_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return DeleteResponse(message="Document removed from index.", deleted_id=document_id)


@router.get("/levels", response_model=LevelsResponse)
def get_levels(_: None = Depends(verify_admin_key)) -> LevelsResponse:
    """Full level config including expected answers - admin only."""
    return LevelsResponse(levels=portfolio_store.load().all_levels())


@router.put("/levels", response_model=LevelsResponse)
def put_levels(
    payload: LevelsUpdateRequest,
    _: None = Depends(verify_admin_key),
) -> LevelsResponse:
    ids = [level.id for level in payload.levels]
    if len(ids) != len(set(ids)):
        raise HTTPException(status_code=400, detail="Level ids must be unique.")

    known = set(ids)
    for level in payload.levels:
        # A rule pointing at a level that no longer exists would silently fail
        # open, so reject it at save time rather than at retrieval time.
        if level.unlock.type != "always" and level.unlock.level_id not in known:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"“{level.name}” unlocks from a level that doesn't exist. "
                    "Pick an existing level or set it to open from the start."
                ),
            )
        if level.unlock.level_id == level.id:
            raise HTTPException(
                status_code=400,
                detail=f"“{level.name}” can't unlock from itself.",
            )
        question_ids = [c.id for c in level.challenges]
        if len(question_ids) != len(set(question_ids)):
            raise HTTPException(
                status_code=400,
                detail=f"Question ids inside “{level.name}” must be unique.",
            )

    config = portfolio_store.load()
    config.levels = payload.levels
    portfolio_store.save(config)
    return LevelsResponse(levels=config.all_levels())


@router.get("/branding", response_model=BrandingResponse)
def get_branding(_: None = Depends(verify_admin_key)) -> BrandingResponse:
    config = portfolio_store.load()
    return BrandingResponse(
        branding=config.branding,
        owner=config.owner,
        avatar_url=profile_service.public_profile().get("avatar_url"),
    )


@router.put("/branding", response_model=BrandingResponse)
def put_branding(
    payload: Branding,
    _: None = Depends(verify_admin_key),
) -> BrandingResponse:
    if not skin_exists(payload.skin):
        raise HTTPException(
            status_code=422,
            detail=f"There is no installed theme called '{payload.skin}'.",
        )
    config = portfolio_store.save_branding(payload)
    return BrandingResponse(
        branding=config.branding,
        owner=config.owner,
        avatar_url=profile_service.public_profile().get("avatar_url"),
    )


@router.put("/owner", response_model=OwnerResponse)
def put_owner(
    payload: Owner,
    _: None = Depends(verify_admin_key),
) -> OwnerResponse:
    """Who the portfolio belongs to — separate from what the site is called."""
    config = portfolio_store.save_owner(payload)
    return OwnerResponse(owner=config.owner)


@router.post("/profile/settings", response_model=ProfileResponse)
def save_settings(
    payload: SettingsRequest,
    _: None = Depends(verify_admin_key),
) -> ProfileResponse:
    """Legacy title/brief endpoint, mapped onto the branding config."""
    config = portfolio_store.load()
    config.branding = config.branding.model_copy(
        update={
            "site_name": payload.title.strip() or config.branding.site_name,
            "intro": payload.brief.strip(),
        }
    )
    portfolio_store.save(config)
    return ProfileResponse(
        avatar_url=profile_service.public_profile().get("avatar_url"),
        title=config.branding.site_name or None,
        brief=config.branding.intro or None,
    )


@router.post("/profile/avatar", response_model=ProfileResponse)
async def upload_avatar(
    file: UploadFile = File(...),
    _: None = Depends(verify_admin_key),
) -> ProfileResponse:
    try:
        await profile_service.save_avatar(file)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_profile()


@router.delete("/profile/avatar", status_code=204, response_model=None)
def delete_avatar(_: None = Depends(verify_admin_key)) -> Response:
    profile_service.delete_avatar()
    return Response(status_code=204)


@router.get("/ai", response_model=AIConfigResponse)
def get_ai_config(_: None = Depends(verify_admin_key)) -> AIConfigResponse:
    return _ai_config_response()


@router.put("/ai", response_model=AIConfigResponse)
def put_ai_config(
    payload: AIConfigRequest,
    _: None = Depends(verify_admin_key),
) -> AIConfigResponse:
    try:
        ai_store.update(
            provider=payload.provider,
            api_key=payload.api_key,
            model=payload.model,
            embedding_model=payload.embedding_model,
            use_local_embeddings=payload.use_local_embeddings,
            clear_api_key=payload.clear_api_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Rebuild the provider and embedder against the new configuration.
    reset_provider()
    reset_embedding_service()
    return _ai_config_response()


from app.api.setup_routes import build_setup_router  # noqa: E402

# One-click setup lives in its own module but shares this router's services,
# so there is exactly one IngestionService and one PortfolioStore per process.
router.include_router(
    build_setup_router(ingestion_service, portfolio_store, verify_admin_key)
)


@router.post("/admin/reindex", response_model=DocumentListResponse)
def reindex(_: None = Depends(verify_admin_key)) -> DocumentListResponse:
    """Re-embed every stored document, e.g. after changing embedding model."""
    try:
        ingestion_service.reindex_all()
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Reindex failed: {scrub(str(exc))}"
        ) from exc
    docs, total_chunks = ingestion_service.list_documents()
    return DocumentListResponse(
        documents=[DocumentInfo(**doc) for doc in docs],
        total_chunks=total_chunks,
    )
