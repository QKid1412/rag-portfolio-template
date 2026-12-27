import json
import logging
import queue
import re
import threading
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import JSONResponse, StreamingResponse
from slowapi import Limiter

from app.config import settings
from app.llm.factory import daily_cap, get_provider, last_provider_error, reset_provider, scrub
from app.llm.visitor_allowance import VisitorAllowance
from app.llm.visitor_allowance import notice as allowance_notice
from app.models.schemas import (
    AppearanceResponse,
    AppearanceUpdate,
    AdminLoginRequest,
    AIConfigRequest,
    AIConfigResponse,
    BrandingResponse,
    ChallengeAttemptRequest,
    ChallengeAttemptResponse,
    DeleteResponse,
    DocumentInfo,
    DocumentListResponse,
    IndexStatusResponse,
    DocumentReorderRequest,
    DocumentUpdateRequest,
    FooterResponse,
    HealthResponse,
    HintRequest,
    HintResponse,
    InvitationCodeResponse,
    InvitationCreateRequest,
    InvitationInfo,
    InvitationListResponse,
    InvitationRedeemRequest,
    InvitationRedeemResponse,
    InvitationUpdateRequest,
    LevelState,
    LevelsResponse,
    LevelsUpdateRequest,
    OverviewResponse,
    OwnerResponse,
    PortfolioStateResponse,
    ProviderStatus,
    ProfileResponse,
    PublicContact,
    PublicFooter,
    QueryRequest,
    QueryResponse,
    QuestionStats,
    QuestionsDelete,
    QuestionsDeleted,
    QuestionWantedUpdate,
    SettingsResponse,
    SettingsUpdate,
    ShareImageResponse,
    SkinInfo,
    UploadResponse,
    VisitorQuestion,
    VisitorQuestionsResponse,
    WantOffer,
    VisitorRow,
    VisitorsResponse,
)
from app.db import get_database
from app.db import status as db_status
from app.portfolio import challenges as challenge_service
from app.portfolio import invitations as invitation_service
from app.portfolio import progress as progress_service
from app.portfolio import visitors as visitor_service
from app.portfolio.jokes import WANT_LABEL, WANT_THANKS, language
from app.portfolio.models import Appearance, Branding, Footer, Owner
from app.portfolio.store import get_store as get_portfolio_store
from app.portfolio.tries import UnlockTries
from app.portfolio.unlocking import (
    DAY,
    effective_solved,
    is_complete,
    requirement_text,
    resolve_access,
    visible_levels,
)
from app.rag.access import build_policy
from app.rag.conversation import Turn
from app.rag.ingest import IngestionService
from app.rag.query import RAGService
from app.rag.vector_store import reset_embedding_service
from app.services.skins import list_skins, resolve_color, resolve_skin, skin_info

HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{3,8}$")
from app.security import (
    ADMIN_COOKIE_NAME,
    ADMIN_SESSION_SECONDS,
    create_admin_session,
    is_admin_authenticated,
    is_admin_key,
    require_admin,
)
from app.services.ai_config import get_store as get_ai_store
from app.services.ai_config import (
    EMBEDDING_PROVIDERS,
    KEY_ENV,
    KEYED_PROVIDERS,
    PROVIDER_LABELS,
    local_embeddings_installed,
    no_embeddings_message,
    public_base_url,
    resolve_ai_config,
)
from app.rag import recovery
from app.rag.ingest import SOURCE_CONTENT
from app.services.client_ip import client_address
from app.services.files import LocalFiles, StorageError
from app.services.files import status as files_status
from app.services.profile import PublicImage
from app.services.registry import is_ready
from app.services.upload_checks import CONTENT_TYPES
from app.services.questions import get_log as get_question_log

log = logging.getLogger("uvicorn.error")
router = APIRouter()
# For the endpoints that cost something or are worth guessing at. All requests
# together have a limit too: app/request_guard.py.
limiter = Limiter(key_func=client_address)

ingestion_service = IngestionService()
rag_service = RAGService()
avatar = PublicImage("avatar")
share_image = PublicImage("share")
portfolio_store = get_portfolio_store()
ai_store = get_ai_store()
question_log = get_question_log()
invitation_store = invitation_service.get_store()
visitor_log = visitor_service.get_log()


def verify_admin_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    require_admin(request, x_api_key)


def _provider_statuses(config, key_from_environment: bool) -> list[ProviderStatus]:
    """Each provider's state for the console: configured or not, a masked
    hint, the variable to set, and its models. Never a key."""
    statuses = []
    for provider in KEYED_PROVIDERS:
        embeds = provider in EMBEDDING_PROVIDERS
        statuses.append(
            ProviderStatus(
                id=provider,
                label=PROVIDER_LABELS[provider],
                configured=config.usable(provider),
                key_hint=config.masked_key(provider),
                key_env=KEY_ENV[provider],
                key_settable_in_console=provider == "openai" and not key_from_environment,
                model=config.model_for(provider),
                supports_embeddings=embeds,
                embedding_model=config.embedding_model_for(provider) if embeds else None,
                embeddings_configured=config.embeddings_usable(provider),
                base_url=(
                    public_base_url(config.compatible_base_url) or None
                    if provider == "openai_compatible"
                    else None
                ),
            )
        )
    return statuses


def _ai_config_response() -> AIConfigResponse:
    config = resolve_ai_config()
    # Built (no request is sent) before reading the error, so a client that
    # can't be created is reported on this same response.
    active = get_provider(config).name
    error = last_provider_error()
    key_from_environment = bool(getattr(ai_store, "key_from_environment", False))
    local_installed = local_embeddings_installed()
    embeddings_available = not (config.embeddings_are_local and not local_installed)
    return AIConfigResponse(
        provider=config.provider,
        effective_provider=config.effective_provider,
        active_provider=active,
        model=config.model,
        embedding_model=config.embedding_model,
        use_local_embeddings=config.use_local_embeddings,
        api_key_configured=config.openai_usable,
        api_key_hint=config.masked_key(),
        api_key_from_environment=key_from_environment,
        providers=_provider_statuses(config, key_from_environment),
        configured_providers=config.configured_providers,
        embedding_provider=config.embedding_provider,
        effective_embedding_provider=config.effective_embedding_provider,
        embeddings_available=embeddings_available,
        embedding_problem=None if embeddings_available else no_embeddings_message(config),
        local_processor_available=settings.local_processor_enabled,
        local_embeddings_available=local_installed,
        embedding_signature=config.embedding_signature,
        index_signature=ingestion_service.index_signature(),
        reindex_required=ingestion_service.reindex_required(),
        last_error=error.message if error else None,
        last_error_where=error.where if error else None,
        last_error_at=error.at if error else None,
    )


# ============================================================== admin auth ===


@router.post("/admin/session", status_code=204, response_model=None)
@limiter.limit("10/minute;100/day")
def create_admin_login(
    request: Request, payload: AdminLoginRequest, response: Response
) -> Response:
    # Rate-limited because this is the one endpoint where guessing the admin
    # key costs nothing but a request.
    if not is_admin_key(request, payload.api_key.strip()):
        raise HTTPException(status_code=401, detail="Incorrect admin key.")
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=create_admin_session(),
        httponly=True,
        secure=settings.cookie_secure,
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
    database = db_status()
    if database["configured"] and not database["reachable"]:
        # Everything else reads the database, so stop here.
        return ["The database can't be reached."], True
    ai = resolve_ai_config()
    if ai.embeddings_are_local and not local_embeddings_installed():
        problems.append(no_embeddings_message(ai))
        fatal = True
    try:
        ingestion_service.vector_store.count_chunks()
    except Exception:
        problems.append("The vector store could not be read.")
        fatal = True
    if ingestion_service.reindex_required():
        problems.append("Documents were indexed with a different embedding model; re-index from the console.")
    files = files_status()
    if files["problem"]:
        # Answers still work from the index; uploads and downloads don't.
        problems.append(files["problem"])
    index = recovery.status(ingestion_service)
    if index["running"]:
        problems.append(
            f"Rebuilding the search index from stored files: {index['done']} of "
            f"{index['total']} documents done."
        )
    elif index["missing"]:
        count = len(index["missing"])
        problems.append(
            f"{count} document{'s are' if count != 1 else ' is'} missing from the search index; "
            "rebuild in Console → Documents."
        )
    failed = sum(
        1 for doc in ingestion_service.registry.list_documents() if doc.get("status") == "failed"
    )
    if failed:
        problems.append(
            f"{failed} document{'s' if failed != 1 else ''} couldn't be indexed; retry or delete "
            "in Console → Documents."
        )
    return problems, fatal


@router.api_route("/live", methods=["GET", "HEAD"])
def live() -> dict:
    """Liveness: the process is serving. Touches nothing else, so a sleeping
    database or a missing model never gets a healthy server restarted. Point
    the host's health check here."""
    return {"status": "alive"}


@router.get("/health", response_model=HealthResponse)
def health(response: Response) -> HealthResponse:
    """Readiness: 503 when no question could be answered.

    For "is the process serving", probe `/api/v1/live` (or `HEAD /`).
    """
    problems, fatal = _readiness_problems()
    storage = "database" if get_database() is not None else "files"
    if fatal:
        response.status_code = 503
    if storage == "database" and problems == ["The database can't be reached."]:
        return HealthResponse(
            status="unavailable",
            problems=problems,
            documents_indexed=0,
            total_chunks=0,
            openai_configured=False,
            storage=storage,
        )
    docs, total_chunks = ingestion_service.list_documents()
    config = portfolio_store.load()
    ai = resolve_ai_config()
    return HealthResponse(
        status="unavailable" if fatal else ("degraded" if problems else "ok"),
        problems=problems,
        documents_indexed=sum(1 for doc in docs if is_ready(doc)),
        total_chunks=total_chunks,
        openai_configured=ai.openai_usable,
        provider=get_provider().name,
        providers_configured=ai.configured_providers,
        embedding_provider=ai.effective_embedding_provider,
        levels_configured=len(config.levels),
        levels_enabled=config.settings.levels_enabled,
        storage=storage,
        files=ingestion_service.files.backend,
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
def portfolio_state(
    request: Request,
    progress_token: str | None = Query(default=None, max_length=4096),
    x_progress_token: str | None = Header(default=None, max_length=4096),
) -> PortfolioStateResponse:
    """Everything the guest UI renders: branding, tiers, and progression.

    The page sends the token as a header, which keeps it out of access logs;
    the query parameter still works.

    Access is recomputed from the signed token on every call, so a tampered
    or absent token simply yields the public tiers.
    """
    config = portfolio_store.load()
    progress = progress_service.decode(x_progress_token or progress_token)
    invitations = invitation_store.all()
    access = resolve_access(config, progress, invitations)
    solved = effective_solved(config, progress.solved)

    ingestion_service.registry.reload()
    documents = ingestion_service.registry.list_documents()
    readable = set(
        build_policy(config, ingestion_service.registry, progress, invitations)
        .allowed_document_ids
    )
    fallback_level = config.entry_level_id()
    counts: dict[str, int] = {}
    for doc in documents:
        if not is_ready(doc):
            continue
        level_id = doc.get("level_id") or fallback_level
        # Documents reserved for an invitation count only for its holders, so
        # the number can't reveal that they exist.
        if level_id and (not doc.get("invitation_id") or doc["id"] in readable):
            counts[level_id] = counts.get(level_id, 0) + 1

    invited_tiers = {
        tier
        for invitation in invitations
        if invitation.id in access.invitations
        for tier in invitation.tier_ids
    }
    tries_left = UnlockTries(client_address(request), progress.visitor_id).left(
        [
            level for level in visible_levels(config, access)
            if level.access == "challenge" and level.id not in access.open_tiers
        ]
    )
    levels: list[LevelState] = []
    solved_total = challenge_total = 0
    for level in visible_levels(config, access):
        is_open = level.id in access.open_tiers
        public = challenge_service.public_challenges(level, progress, config)
        solved_count = sum(1 for c in public if c.solved)
        solved_total += solved_count
        challenge_total += len(public)
        lapses = (
            is_open
            and level.access == "challenge"
            and bool(level.access_days)
            and level.id not in invited_tiers
            and config.settings.levels_enabled
        )
        granted = progress.granted.get(level.id) or progress.issued_at
        levels.append(
            LevelState(
                id=level.id,
                name=level.name,
                subtitle=level.subtitle,
                description=level.description,
                order=level.order,
                accent=level.accent,
                access=level.access,
                unlocked=is_open,
                complete=is_open and is_complete(level, solved),
                document_count=counts.get(level.id, 0),
                requirement=requirement_text(config, level),
                # A challenge tier's questions are its way in, so they are
                # shown while it is closed. No other tier has any.
                challenges=public,
                solved_count=solved_count,
                challenge_count=len(public),
                required_count=level.required_count(),
                open_until=granted + (level.access_days or 0) * DAY if lapses else None,
                invited=level.id in invited_tiers,
                access_days=level.access_days if level.access == "challenge" else None,
                suggested_questions=level.suggested_questions if is_open else [],
                tries_left=tries_left.get(level.id),
            )
        )

    available = len(readable) if config.levels else len(documents)
    return PortfolioStateResponse(
        mode=config.settings.mode,
        levels_enabled=config.settings.levels_enabled,
        branding=config.branding,
        owner=config.owner,
        footer=_public_footer(config.footer),
        avatar_url=avatar.url,
        levels=levels if config.levels else [],
        progress_token=progress_service.encode(progress),
        unlocked_count=sum(1 for level in levels if level.unlocked),
        total_levels=len(levels),
        solved_total=solved_total,
        challenge_total=challenge_total,
        invitations=[i.label for i in invitations if i.id in access.invitations],
        documents_available=available,
        provider=get_provider().name,
        questions_logged=settings.log_visitor_questions,
        show_sources=config.settings.show_sources,
        # Not even its text leaves the server while the owner has it off.
        quick_intro=intro if (intro := config.settings.quick_intro).show and intro.items else None,
        skins=list_skins(),
    )


@router.get("/skins", response_model=list[SkinInfo])
def get_skins() -> list[SkinInfo]:
    """The installed themes. Public: they are files any visitor can load."""
    return list_skins()


def _allowance(request: Request, progress, config, unlimited: bool = False) -> VisitorAllowance:
    """This visitor's share of today's AI answers."""
    return VisitorAllowance(
        client_address(request),
        progress.visitor_id,
        0 if unlimited else config.settings.ai_visitor_limit,
    )


# One allowance for both ways of asking.
_asking = limiter.shared_limit(
    f"{settings.rate_limit_per_minute}/minute;{settings.rate_limit_per_day}/day", scope="query"
)


@router.post("/query", response_model=QueryResponse)
@_asking
def query_question(request: Request, request_body: QueryRequest) -> QueryResponse | JSONResponse:
    response = _answer(request, request_body)
    if response.trace and is_admin_authenticated(request):
        return JSONResponse({**response.model_dump(mode="json"), "trace": response.trace})
    return response


@router.post("/query/stream", response_class=StreamingResponse, response_model=None)
@_asking
def query_question_live(request: Request, request_body: QueryRequest) -> StreamingResponse:
    """The same as `/query`, with the answer shown while it is being written.

    Server-sent events, each a JSON object: any number of
    `{"type": "text", "text": <the answer so far>}`, then either
    `{"type": "done", "response": <what /query returns>}`, which replaces the
    text, or `{"type": "error", "detail": ...}`. With `live_answers` off, no
    text is sent before the answer is whole.
    """
    events: queue.SimpleQueue[dict] = queue.SimpleQueue()

    def work() -> None:
        try:
            live = portfolio_store.load().settings.live_answers
            response = _answer(
                request, request_body,
                on_text=(lambda text: events.put({"type": "text", "text": text})) if live else None,
            )
            events.put({"type": "done", "response": response.model_dump(mode="json")})
        except HTTPException as exc:
            events.put({"type": "error", "detail": str(exc.detail)})
        except Exception:
            log.exception("A streamed answer failed")
            events.put({"type": "error", "detail": "Something went wrong. Please try again."})

    def lines():
        # In a thread of its own: the answer goes on, and is logged, when the
        # visitor leaves halfway.
        threading.Thread(target=work, name="answer", daemon=True).start()
        while True:
            event = events.get()
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event["type"] != "text":
                return

    return StreamingResponse(
        lines(),
        media_type="text/event-stream",
        # Proxies would otherwise hold it back until it is complete.
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )


def _answer(
    request: Request, request_body: QueryRequest, on_text: Callable[[str], None] | None = None
) -> QueryResponse:
    config = portfolio_store.load()
    progress = progress_service.decode(request_body.progress_token)
    ingestion_service.registry.reload()
    policy = build_policy(
        config, ingestion_service.registry, progress, invitation_store.all()
    )

    question = request_body.question.strip()
    documents = ingestion_service.documents_by_id()
    # The owner's console preview is not a visitor.
    owner_preview = request_body.preview and is_admin_authenticated(request)
    allowance = _allowance(request, progress, config, unlimited=owner_preview)
    response = rag_service.query(
        question,
        policy=policy,
        config=config,
        registry_docs=documents,
        history=[
            Turn(role=turn.role, content=turn.content) for turn in request_body.history
        ],
        allowance=allowance,
        on_text=on_text,
        **({"trace": {}} if owner_preview else {}),
    )
    if allowance.blocked:
        response.notice = allowance_notice(allowance.blocked, language(question))

    # Greetings aren't questions about the portfolio, and logging them would
    # bury the gaps this log exists to surface.
    if settings.log_visitor_questions and response.state != "greeting" and not owner_preview:
        record = question_log.record(
            question,
            state=response.state,
            visitor_id=progress.visitor_id,
            provider=response.provider,
            level_ids=[s.level_id for s in response.sources if s.level_id],
            document_ids=[s.document_id for s in response.sources],
            mode=config.settings.mode,
            evidence=response.evidence,
        )
        # Not after "ask me directly": that reply already says what to do.
        if response.state == "unknown" and response.evidence != "contact":
            lang = language(question)
            response.want = WantOffer(
                question_id=record.id, label=WANT_LABEL[lang], thanks=WANT_THANKS[lang]
            )

    # The owner's log above still records which documents answered; with
    # citations off, the visitor's response carries none at all.
    if not config.settings.show_sources:
        response = response.model_copy(update={"sources": []})
    return response


@router.post("/questions/{question_id}/want", status_code=204, response_model=None)
@limiter.limit("20/minute;200/day")
def want_question(request: Request, question_id: str) -> Response:
    """The visitor would like an answer: put it on the owner's to-answer list.

    The id is random and only ever sent to whoever asked the question.
    """
    if not question_log.want(question_id):
        raise HTTPException(status_code=404, detail="That question can't be added.")
    return Response(status_code=204)


@router.post("/challenges/attempt", response_model=ChallengeAttemptResponse)
@limiter.limit("20/minute;300/day")
def attempt_challenge(
    request: Request, request_body: ChallengeAttemptRequest
) -> ChallengeAttemptResponse:
    config = portfolio_store.load()
    progress = progress_service.decode(request_body.progress_token)
    invitations = invitation_store.all()
    try:
        result = challenge_service.grade(
            config,
            progress,
            request_body.level_id,
            request_body.challenge_id,
            request_body.answer.strip(),
            invitations,
            allowance=_allowance(request, progress, config),
            tries=UnlockTries(client_address(request), progress.visitor_id),
            lang=request_body.lang,
        )
    except challenge_service.ChallengeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if result.verdict.correct:
        _record_visitor(config, result.progress, invitations, "answer")
    return ChallengeAttemptResponse(
        correct=result.verdict.correct,
        feedback=result.verdict.feedback,
        progress_token=progress_service.encode(result.progress),
        newly_unlocked=[level.id for level in result.newly_unlocked],
        newly_unlocked_names=[level.name for level in result.newly_unlocked],
        solved_in_level=result.solved_in_level,
        total_in_level=result.total_in_level,
        required_in_level=result.required_in_level,
        tries_left=result.tries_left,
    )


def _record_visitor(config, progress, invitations, event: str) -> None:
    """Note this visitor's progress for the owner. Never fails a request."""
    try:
        access = resolve_access(config, progress, invitations)
        private = [
            tier for tier in access.open_tiers
            if (config.level(tier) or None) and config.level(tier).access != "public"
        ]
        visitor_log.record(
            progress.ensure_visitor_id(),
            open_tiers=private,
            solved=progress.total_solved(),
            invitations=list(access.invitations),
            event=event,
        )
    except Exception:
        pass


@router.post("/invitations/redeem", response_model=InvitationRedeemResponse)
@limiter.limit("10/minute;100/day")
def redeem_invitation(
    request: Request, request_body: InvitationRedeemRequest
) -> InvitationRedeemResponse:
    """Exchange an invitation code for access, recorded in the signed token.

    Unknown, revoked, and expired codes get the same answer, so the endpoint
    can't be used to learn which codes once existed.
    """
    invitation = invitation_store.find_by_code(request_body.code)
    if invitation is None or not invitation.is_active():
        raise HTTPException(
            status_code=404,
            detail="That invitation code isn't valid. Check it, or ask for a new one.",
        )
    config = portfolio_store.load()
    progress = progress_service.decode(request_body.progress_token)
    invitations = invitation_store.all()
    before = resolve_access(config, progress, invitations).open_tiers
    progress.add_invitation(invitation.id)
    invitation_store.record_use(invitation.id)
    after = resolve_access(config, progress, invitations).open_tiers
    opened = [lv for lv in config.ordered_levels() if lv.id in after - before]
    _record_visitor(config, progress, invitations, "invitation")
    return InvitationRedeemResponse(
        progress_token=progress_service.encode(progress),
        label=invitation.label,
        opened=[lv.id for lv in opened],
        opened_names=[lv.name for lv in opened],
    )


@router.post("/challenges/hint", response_model=HintResponse)
@limiter.limit("30/minute")
def challenge_hint(request: Request, request_body: HintRequest) -> HintResponse:
    """Deliver a hint only when asked for, and only for a challenge tier's
    own questions."""
    config = portfolio_store.load()
    progress = progress_service.decode(request_body.progress_token)
    try:
        hint = challenge_service.get_hint(
            config, progress, request_body.level_id, request_body.challenge_id
        )
    except challenge_service.ChallengeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return HintResponse(hint=hint)


def _image_response(image: PublicImage) -> StreamingResponse:
    try:
        found = image.stream()
    except StorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if not found:
        raise HTTPException(status_code=404, detail="No image configured.")
    stream, media_type = found
    return StreamingResponse(
        stream,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/profile/avatar", response_model=None)
def get_avatar() -> StreamingResponse:
    return _image_response(avatar)


@router.get("/profile/share", response_model=None)
def get_share_image() -> StreamingResponse:
    """The picture that link previews show."""
    return _image_response(share_image)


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
    search: str = Query(default="", max_length=200),
    status: str = Query(default="all", max_length=32),
    days: int | None = Query(default=None, ge=1, le=3650),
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


@router.patch("/admin/questions/{question_id}", status_code=204, response_model=None)
def update_admin_question(
    question_id: str,
    payload: QuestionWantedUpdate,
    _: None = Depends(verify_admin_key),
) -> Response:
    """Add a question to the to-answer list, tick it off, or take it off."""
    if not question_log.set_wanted(question_id, payload.wanted):
        raise HTTPException(status_code=404, detail="Question not found.")
    return Response(status_code=204)


@router.post("/admin/questions/delete", response_model=QuestionsDeleted)
def delete_admin_questions(
    payload: QuestionsDelete, _: None = Depends(verify_admin_key)
) -> QuestionsDeleted:
    """Erase some questions and keep the rest, such as the owner's own tests."""
    return QuestionsDeleted(deleted=question_log.delete(payload.ids))


@router.delete("/admin/questions", status_code=204, response_model=None)
def clear_admin_questions(_: None = Depends(verify_admin_key)) -> Response:
    """Erase the log. The owner's data, so the owner can drop it."""
    question_log.clear()
    return Response(status_code=204)


def _settings_response(config) -> SettingsResponse:
    return SettingsResponse(
        settings=config.settings,
        mode=config.settings.mode,
        ai_site_ceiling=max(0, settings.ai_daily_limit),
        ai_site_used=daily_cap.used_today(),
    )


@router.get("/settings", response_model=SettingsResponse)
def get_settings(_: None = Depends(verify_admin_key)) -> SettingsResponse:
    config = portfolio_store.load()
    return _settings_response(config)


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
    changes = {
        name: value for name in payload.model_fields_set if (value := getattr(payload, name)) is not None
    }
    config = portfolio_store.save_settings(current.model_copy(update=changes))
    return _settings_response(config)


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
    level_id: str | None = Form(default=None, max_length=64),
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
    return UploadResponse(document=DocumentInfo(**record), message=_upload_message(record))


def _upload_message(record: dict) -> str:
    if record.get("status") == "ready":
        return f"Indexed {record['filename']} into {record['chunk_count']} chunks."
    return f"{record['filename']} wasn't indexed. {record.get('error') or ''}".strip()


@router.post("/documents/{document_id}/retry", response_model=UploadResponse)
@limiter.limit("10/minute")
def retry_document(
    request: Request,
    document_id: str,
    _: None = Depends(verify_admin_key),
) -> UploadResponse:
    """Index a failed document again from its stored file."""
    try:
        record = ingestion_service.retry(document_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Document not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return UploadResponse(document=DocumentInfo(**record), message=_upload_message(record))


@router.get("/documents/{document_id}/file", response_model=None)
def download_document(
    document_id: str,
    _: None = Depends(verify_admin_key),
) -> StreamingResponse:
    """The original file, for the owner only. Visitors never get files."""
    record = ingestion_service.registry.get(document_id)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        if record.get("source") == SOURCE_CONTENT:
            # Content-folder files keep their local copy, wherever uploads go.
            stream = LocalFiles().iter_bytes("documents", record["stored_filename"])
        else:
            stream = ingestion_service.files.iter_bytes("documents", record["stored_filename"])
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="The stored file is missing.") from exc
    except StorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    suffix = Path(record["stored_filename"]).suffix.lower()
    return StreamingResponse(
        stream,
        media_type=CONTENT_TYPES.get(suffix, "application/octet-stream"),
        headers={
            "Content-Disposition": _attachment(record.get("filename") or f"document{suffix}"),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _attachment(filename: str) -> str:
    """A Content-Disposition that is safe for any file name."""
    ascii_name = "".join(c if 32 <= ord(c) < 127 and c not in '"\\;' else "_" for c in filename)
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


@router.patch("/documents/{document_id}", response_model=DocumentInfo)
def update_document(
    document_id: str,
    payload: DocumentUpdateRequest,
    _: None = Depends(verify_admin_key),
) -> DocumentInfo:
    config = portfolio_store.load()
    known = {level.id for level in config.levels}
    if payload.level_id is not None and payload.level_id not in known:
        raise HTTPException(status_code=400, detail="Unknown tier.")
    if payload.invitation_id and invitation_store.get(payload.invitation_id) is None:
        raise HTTPException(status_code=400, detail="Unknown invitation.")
    try:
        record = ingestion_service.registry.update(
            document_id,
            display_name=payload.display_name,
            level_id=payload.level_id,
            invitation_id=payload.invitation_id,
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
    except StorageError as exc:
        raise HTTPException(
            status_code=502, detail=f"{exc} Nothing was removed; try again."
        ) from exc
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
        raise HTTPException(status_code=400, detail="Tier ids must be unique.")

    for level in payload.levels:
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


# ------------------------------------------------------------- invitations


def _reserved_counts() -> dict[str, int]:
    ingestion_service.registry.reload()
    counts: dict[str, int] = {}
    for doc in ingestion_service.registry.list_documents():
        if doc.get("invitation_id"):
            counts[doc["invitation_id"]] = counts.get(doc["invitation_id"], 0) + 1
    return counts


def _invitation_info(invitation, counts: dict[str, int] | None = None) -> InvitationInfo:
    counts = _reserved_counts() if counts is None else counts
    return InvitationInfo(
        id=invitation.id,
        label=invitation.label,
        tier_ids=invitation.tier_ids,
        note=invitation.note,
        status=invitation.status(),
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
        revoked_at=invitation.revoked_at,
        uses=invitation.uses,
        last_used_at=invitation.last_used_at,
        code_hint=invitation.code_hint,
        document_count=counts.get(invitation.id, 0),
    )


def _check_tiers(tier_ids: list[str]) -> None:
    known = {level.id for level in portfolio_store.load().levels}
    unknown = [t for t in tier_ids if t not in known]
    if unknown:
        raise HTTPException(status_code=400, detail="Unknown tier in this invitation.")


def _code_response(created) -> InvitationCodeResponse:
    return InvitationCodeResponse(
        invitation=_invitation_info(created.invitation),
        code=created.code,
        # A fragment, not a query: it never reaches the server, so the code
        # stays out of access logs and referrers.
        link=f"/#invite={created.code}",
    )


def _expiry(days: int | None) -> int | None:
    import time

    return int(time.time()) + days * DAY if days else None


@router.get("/admin/invitations", response_model=InvitationListResponse)
def list_invitations(_: None = Depends(verify_admin_key)) -> InvitationListResponse:
    """Every invitation and its status. Codes are never listed: they aren't
    stored, only their hashes."""
    counts = _reserved_counts()
    return InvitationListResponse(
        invitations=[_invitation_info(i, counts) for i in invitation_store.all()]
    )


@router.post("/admin/invitations", response_model=InvitationCodeResponse)
def create_invitation(
    payload: InvitationCreateRequest, _: None = Depends(verify_admin_key)
) -> InvitationCodeResponse:
    """A new invitation. The response carries the code; it is shown once."""
    _check_tiers(payload.tier_ids)
    try:
        created = invitation_store.create(
            payload.label,
            payload.tier_ids,
            expires_at=_expiry(payload.expires_in_days),
            note=payload.note,
        )
    except invitation_service.InvitationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _code_response(created)


@router.patch("/admin/invitations/{invitation_id}", response_model=InvitationInfo)
def update_invitation(
    invitation_id: str,
    payload: InvitationUpdateRequest,
    _: None = Depends(verify_admin_key),
) -> InvitationInfo:
    fields: dict = {}
    if payload.label is not None:
        fields["label"] = payload.label
    if payload.note is not None:
        fields["note"] = payload.note
    if payload.tier_ids is not None:
        _check_tiers(payload.tier_ids)
        fields["tier_ids"] = payload.tier_ids
    if payload.never_expires:
        fields["expires_at"] = None
    elif payload.expires_in_days is not None:
        fields["expires_at"] = _expiry(payload.expires_in_days)
    try:
        invitation = invitation_store.update(invitation_id, **fields)
    except invitation_service.InvitationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _invitation_info(invitation)


@router.post("/admin/invitations/{invitation_id}/rotate", response_model=InvitationCodeResponse)
def rotate_invitation(
    invitation_id: str, _: None = Depends(verify_admin_key)
) -> InvitationCodeResponse:
    """Replace the code. The old link stops working; people who already used
    it keep their access."""
    try:
        created = invitation_store.rotate(invitation_id)
    except invitation_service.InvitationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _code_response(created)


@router.post("/admin/invitations/{invitation_id}/revoke", response_model=InvitationInfo)
def revoke_invitation(
    invitation_id: str, _: None = Depends(verify_admin_key)
) -> InvitationInfo:
    """End the invitation for everyone who used it, immediately."""
    try:
        invitation = invitation_store.revoke(invitation_id)
    except invitation_service.InvitationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _invitation_info(invitation)


@router.delete("/admin/invitations/{invitation_id}", status_code=204, response_model=None)
def delete_invitation(invitation_id: str, _: None = Depends(verify_admin_key)) -> Response:
    """Remove an invitation. Refused while documents are reserved for it:
    those would otherwise be readable by nobody, silently."""
    reserved = _reserved_counts().get(invitation_id, 0)
    if reserved:
        noun = "document is" if reserved == 1 else "documents are"
        raise HTTPException(
            status_code=409,
            detail=(
                f"{reserved} {noun} reserved for this invitation. Move them in "
                "Knowledge first, or revoke the invitation instead."
            ),
        )
    try:
        invitation_store.delete(invitation_id)
    except invitation_service.InvitationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(status_code=204)


@router.get("/admin/visitors", response_model=VisitorsResponse)
def list_visitors(
    limit: int = 200, _: None = Depends(verify_admin_key)
) -> VisitorsResponse:
    """Visitors who answered a question or used an invitation, newest first.
    No IP addresses, answers, or anything a visitor typed."""
    rows = visitor_log.recent(max(1, min(limit, 500)))
    return VisitorsResponse(visitors=[VisitorRow(**row) for row in rows], total=len(rows))


APPEARANCE_FIELDS = ("skin", "theme", "allow_visitor_colors", "accent", "appearance")


def _appearance_response(branding: Branding) -> AppearanceResponse:
    return AppearanceResponse(
        skin=resolve_skin(branding.skin),
        palette=resolve_color(skin_info(resolve_skin(branding.skin)), branding.theme),
        visitor_palettes=branding.allow_visitor_colors,
        accent=branding.accent,
        **branding.appearance.model_dump(),
        skins=list_skins(),
    )


@router.get("/appearance", response_model=AppearanceResponse)
def get_appearance(_: None = Depends(verify_admin_key)) -> AppearanceResponse:
    """The theme, its colour scheme, and presentation presets."""
    return _appearance_response(portfolio_store.load().branding)


@router.put("/appearance", response_model=AppearanceResponse)
def put_appearance(
    payload: AppearanceUpdate,
    _: None = Depends(verify_admin_key),
) -> AppearanceResponse:
    """Save the public theme. Touches nothing but appearance."""
    skin = skin_info(payload.skin)
    if skin is None:
        raise HTTPException(
            status_code=422,
            detail=f"There is no installed theme called '{payload.skin}'.",
        )
    accent = (payload.accent or "").strip() or None
    if accent and not HEX_COLOR.match(accent):
        raise HTTPException(status_code=422, detail="The accent must be a hex colour such as #9a3412.")
    current = portfolio_store.load().branding
    updated = current.model_copy(
        update={
            "skin": skin.id,
            "theme": resolve_color(skin, payload.palette) or current.theme,
            "allow_visitor_colors": payload.visitor_palettes,
            "accent": accent,
            "appearance": Appearance(
                density=payload.density,
                width=payload.width,
                sidebar=payload.sidebar,
                motion=payload.motion,
                background=payload.background,
                chat=payload.chat,
            ),
        }
    )
    config = portfolio_store.save_branding(updated)
    return _appearance_response(config.branding)


@router.get("/branding", response_model=BrandingResponse)
def get_branding(_: None = Depends(verify_admin_key)) -> BrandingResponse:
    config = portfolio_store.load()
    return BrandingResponse(
        branding=config.branding,
        owner=config.owner,
        avatar_url=avatar.url,
        share_url=share_image.url,
    )


@router.put("/branding", response_model=BrandingResponse)
def put_branding(
    payload: Branding,
    _: None = Depends(verify_admin_key),
) -> BrandingResponse:
    # Appearance belongs to PUT /appearance. A profile save that leaves these
    # fields out keeps the saved theme instead of resetting it to defaults.
    current = portfolio_store.load().branding
    kept = {
        field: getattr(current, field)
        for field in APPEARANCE_FIELDS
        if field not in payload.model_fields_set
    }
    if kept:
        payload = payload.model_copy(update=kept)
    skin = skin_info(payload.skin)
    if skin is None:
        raise HTTPException(
            status_code=422,
            detail=f"There is no installed theme called '{payload.skin}'.",
        )
    # A colour scheme the theme doesn't offer becomes its default one, so
    # the saved config always says what visitors actually see.
    color = resolve_color(skin, payload.theme)
    if color and color != payload.theme:
        payload = payload.model_copy(update={"theme": color})
    config = portfolio_store.save_branding(payload)
    return BrandingResponse(
        branding=config.branding,
        owner=config.owner,
        avatar_url=avatar.url,
        share_url=share_image.url,
    )


@router.put("/owner", response_model=OwnerResponse)
def put_owner(
    payload: Owner,
    _: None = Depends(verify_admin_key),
) -> OwnerResponse:
    """Who the portfolio belongs to — separate from what the site is called."""
    config = portfolio_store.save_owner(payload)
    return OwnerResponse(owner=config.owner)


async def _save_image(image: PublicImage, file: UploadFile) -> None:
    try:
        await image.save(file)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except StorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def _delete_image(image: PublicImage) -> Response:
    try:
        image.delete()
    except StorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return Response(status_code=204)


@router.post("/profile/avatar", response_model=ProfileResponse)
@limiter.limit("10/minute")
async def upload_avatar(
    request: Request,
    file: UploadFile = File(...),
    _: None = Depends(verify_admin_key),
) -> ProfileResponse:
    await _save_image(avatar, file)
    branding = portfolio_store.load().branding
    return ProfileResponse(
        avatar_url=avatar.url,
        title=branding.site_name or None,
        brief=branding.intro or None,
    )


@router.delete("/profile/avatar", status_code=204, response_model=None)
def delete_avatar(_: None = Depends(verify_admin_key)) -> Response:
    return _delete_image(avatar)


@router.post("/profile/share", response_model=ShareImageResponse)
@limiter.limit("10/minute")
async def upload_share_image(
    request: Request,
    file: UploadFile = File(...),
    _: None = Depends(verify_admin_key),
) -> ShareImageResponse:
    await _save_image(share_image, file)
    return ShareImageResponse(share_url=share_image.url)


@router.delete("/profile/share", status_code=204, response_model=None)
def delete_share_image(_: None = Depends(verify_admin_key)) -> Response:
    return _delete_image(share_image)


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
            embedding_provider=payload.embedding_provider,
            anthropic_model=payload.anthropic_model,
            gemini_model=payload.gemini_model,
            gemini_embedding_model=payload.gemini_embedding_model,
            compatible_model=payload.compatible_model,
            compatible_embedding_model=payload.compatible_embedding_model,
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


@router.get("/admin/index", response_model=IndexStatusResponse)
def index_status(_: None = Depends(verify_admin_key)) -> IndexStatusResponse:
    """How complete the search index is, and the last rebuild's result."""
    return IndexStatusResponse(
        **recovery.status(ingestion_service), blocked=recovery.blocked_reason(ingestion_service)
    )


@router.post("/admin/index/rebuild", response_model=IndexStatusResponse)
@limiter.limit("3/minute")
def rebuild_index(request: Request, _: None = Depends(verify_admin_key)) -> IndexStatusResponse:
    """Re-embed the ready documents that have no vectors, from their files."""
    reason = recovery.blocked_reason(ingestion_service)
    if reason:
        raise HTTPException(status_code=409, detail=reason)
    if recovery.state.running:
        raise HTTPException(status_code=409, detail="A rebuild is already running.")
    recovery.rebuild_missing(ingestion_service)
    return index_status(None)


@router.post("/admin/reindex", response_model=DocumentListResponse)
@limiter.limit("3/minute")
def reindex(request: Request, _: None = Depends(verify_admin_key)) -> DocumentListResponse:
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
