import html
import re
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app import seo
from app.api.routes import limiter, router
from app.config import KEY_PLACEHOLDERS, ROOT_DIR, settings
from app.db.connection import DatabaseUnavailable
from app.portfolio.store import load_config
from app.portfolio.wording import localized
from app.request_guard import RequestGuard, page_policy
from app.security import is_admin_authenticated
from app.portfolio.models import APPEARANCE_CHOICES, PortfolioConfig
from app.services.skins import resolve_color, resolve_skin, skin_exists, skin_info

HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{3,8}$")

FRONTEND_DIR = ROOT_DIR / "frontend"

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(_: FastAPI):
    warn_about_insecure_config()
    prepare_database()
    recover_interrupted_uploads()
    warn_about_missing_embeddings()
    warm_local_embeddings()
    restore_saved_index()
    index_content_folder()
    rebuild_missing_index()
    yield


app = FastAPI(
    title="Interactive Portfolio API",
    description="An interactive portfolio you can talk to, explore, and unlock.",
    version="1.0.0",
    lifespan=lifespan,
    # The interactive docs are for development; a deployed site doesn't need
    # to hand out a list of its endpoints.
    docs_url=None if settings.is_public else "/docs",
    redoc_url=None,
    openapi_url=None if settings.is_public else "/openapi.json",
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)
# Outside the rate limits and the app, inside CORS (last added runs first).
app.add_middleware(RequestGuard)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1")


def warn_about_insecure_config() -> None:
    """Shout about settings that are fine locally but dangerous in public.

    The placeholder admin key ships in the repo, so leaving it in place means
    anyone who has read the README can sign in to the console. This is a
    warning rather than a hard failure so local development stays frictionless.
    """
    key = settings.admin_api_key.strip()

    if not key:
        log.warning(
            "ADMIN_API_KEY is empty — the admin console is unreachable. "
            "Set it in .env to manage this portfolio."
        )
    elif key.lower() in KEY_PLACEHOLDERS:
        log.warning(
            "SECURITY: ADMIN_API_KEY is still the example value from .env.example. "
            "%s Set a long random value.",
            "On a public site it signs nobody in."
            if settings.is_public
            else "Anyone who has seen this repository can sign in.",
        )
    elif len(key) < 20:
        log.warning(
            "SECURITY: ADMIN_API_KEY is short (%d characters) and guessable. "
            "Use something like `openssl rand -hex 32`.",
            len(key),
        )

    from app.services.files import r2_settings_state

    if r2_settings_state() == "partial":
        log.warning(
            "R2 is only partly configured: uploads are kept on the local disk. "
            "Set R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET_NAME, and "
            "R2_ACCOUNT_ID (or R2_ENDPOINT_URL)."
        )

    if settings.site_url.strip() and settings.public_url != settings.site_url.strip().rstrip("/"):
        log.warning(
            "SITE_URL is not a site address and is ignored. Write it as "
            "https://www.example.com, with nothing after the domain."
        )
    if settings.is_public and not settings.public_url:
        log.warning(
            "SITE_URL is not set: the page has no canonical link or structured "
            "data, and there is no sitemap. Set it to the site's public address."
        )

    if settings.cors_origin_list and not settings.cookie_secure:
        if any(o.startswith("https://") for o in settings.cors_origin_list):
            log.warning(
                "SECURITY: CORS_ORIGINS contains an https origin but "
                "ADMIN_COOKIE_SECURE is false, so the admin session cookie "
                "will be sent over plain HTTP. Set ADMIN_COOKIE_SECURE=true."
            )


def restore_saved_index() -> None:
    """Read back the search index a wiped disk took, before the port opens.

    One quick read from the database, so the first visitor gets complete
    answers. Whatever has no usable copy is re-embedded afterwards.
    """
    from app.api.routes import ingestion_service
    from app.rag import saved_index

    try:
        saved_index.restore(ingestion_service)
    except Exception as exc:  # noqa: BLE001 - startup must not die on this
        log.warning("The saved search index wasn't read: %s", exc.__class__.__name__)


def rebuild_missing_index() -> None:
    """Re-embed uploads whose vectors a wiped disk took, in the background."""
    if not settings.rebuild_index_on_start:
        return
    from app.api.routes import ingestion_service
    from app.db.connection import DatabaseUnavailable
    from app.rag.recovery import start_in_background

    try:
        start_in_background(ingestion_service)
    except DatabaseUnavailable:
        log.warning("The search index wasn't checked: the database isn't reachable yet.")
    except Exception as exc:  # noqa: BLE001 - startup must not die on this
        log.warning("The search index wasn't checked: %s", exc.__class__.__name__)


def recover_interrupted_uploads() -> None:
    """An upload a restart cut off half-way is marked failed, so the owner
    sees it and can retry it instead of it sitting in "processing" forever."""
    from app.api.routes import ingestion_service
    from app.db.connection import DatabaseUnavailable

    try:
        count = ingestion_service.recover_interrupted()
    except DatabaseUnavailable:
        return
    if count:
        log.warning("%d upload(s) were interrupted by a restart; retry them in the console.", count)


def prepare_database() -> None:
    """Apply pending migrations before the first request, when a database is
    configured. Never fatal: if it's asleep or unreachable the site starts,
    /api/v1/health says so, and the next request tries again."""
    from app.db import ensure_ready, get_database
    from app.db.connection import DatabaseUnavailable

    if get_database() is None:
        return
    try:
        ensure_ready()
    except DatabaseUnavailable as exc:
        log.warning("Database not ready at startup: %s It will be retried.", exc)


def warn_about_missing_embeddings() -> None:
    """Say at startup, not at the first question, when search cannot work.

    With no API key the app embeds locally, which needs the optional
    `requirements-local.txt` install. Without it the site still starts, but
    every question would fail — so the fix is printed where the owner is
    already looking.
    """
    from importlib.util import find_spec

    from app.services.ai_config import no_embeddings_message, resolve_ai_config

    config = resolve_ai_config()
    if config.embeddings_are_local and find_spec("sentence_transformers") is None:
        log.warning(
            "%s Documents cannot be indexed or searched until this is fixed "
            "(.env, the host's environment, or Console → Provider & key).",
            no_embeddings_message(config),
        )


def warm_local_embeddings() -> None:
    """Load the local embedding model before the server accepts requests.

    Importing PyTorch and loading the model (downloading it, on a first boot)
    freezes the whole process for 10-80 seconds. Left to the first question,
    that freeze lands on live traffic and on the host's health checks; here
    it happens before Uvicorn opens the port. A failure is only logged: the
    site still starts, and /api/v1/health says what is wrong.
    """
    from importlib.util import find_spec

    from app.services.ai_config import resolve_ai_config

    if not resolve_ai_config().embeddings_are_local or find_spec("sentence_transformers") is None:
        return
    from app.rag.vector_store import _get_local_embedder

    log.info("Loading the local embedding model (downloads ~90 MB on a first start)...")
    try:
        _get_local_embedder()
    except Exception as exc:  # noqa: BLE001 - startup must not die on this
        log.warning("Could not load the local embedding model: %s", exc)


def index_content_folder() -> None:
    """Index `content/` before the first request. See app/rag/content.py.

    Runs before the port opens, so the first visitor after a free-plan wake
    already has the documents. Unchanged files are skipped, so on a host with
    a persistent disk this costs one file read each. Never fatal: a failure
    is logged and the site starts with whatever is already indexed.
    """
    from app.api.routes import ingestion_service, portfolio_store
    from app.rag.content import content_files, sync_content
    from app.services.ai_config import local_embeddings_installed, resolve_ai_config

    root = settings.content_dir
    if not content_files(root):
        return
    if resolve_ai_config().embeddings_are_local and not local_embeddings_installed():
        log.warning("content/ was not indexed: no embeddings available (see above).")
        return
    if ingestion_service.reindex_required():
        log.warning(
            "content/ was not indexed: the index was built with a different "
            "embedding model. Re-index from the console, then restart."
        )
        return
    try:
        levels = portfolio_store.load().all_levels()
        result = sync_content(ingestion_service, root, levels)
        log.info("content/: %s", result.summary())
    except Exception as exc:  # noqa: BLE001 - startup must not die on this
        log.warning("Could not index content/: %s", exc)


def _describe_location(location: tuple) -> str:
    """Turn a pydantic error path into something an owner can act on.

    ("body", "levels", 2, "challenges", 0, "expected")  ->  "levels 3 › question 1"
    """
    parts: list[str] = []
    previous: str | None = None
    for item in location:
        if item == "body":
            continue
        if isinstance(item, int):
            label = "question" if previous == "challenges" else (previous or "item")
            parts.append(f"{label.rstrip('s')} {item + 1}")
        else:
            previous = str(item)
            if item not in {"challenges", "options"}:
                parts.append(str(item).replace("_", " "))
    return " › ".join(parts) or "request"


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(_: Request, exc: DatabaseUnavailable):
    log.warning("Request failed: %s", exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "The site's storage isn't reachable right now. Try again in a minute."},
        headers={"Retry-After": "30"},
    )


@app.exception_handler(RequestValidationError)
async def readable_validation_error(_: Request, exc: RequestValidationError):
    """Return one plain-language message instead of a raw pydantic dump."""
    messages = []
    for error in exc.errors():
        reason = error.get("msg", "is invalid")
        reason = reason.replace("Value error, ", "")
        messages.append(f"{_describe_location(error.get('loc', ()))}: {reason}")

    return JSONResponse(
        status_code=422,
        content={"detail": " · ".join(messages[:4]) or "That request wasn't valid."},
    )


def page_title(config: PortfolioConfig) -> str:
    """The site's name, then the owner's headline: "Ada — Music teacher"."""
    name = localized(config.branding.site_name, settings.language)
    headline = localized(config.owner.headline, settings.language).strip()
    return f"{name} — {headline}" if headline and headline != name else name


def preview_image(config: PortfolioConfig, address: str) -> tuple[str, str]:
    """The picture for link previews, and the kind of card it suits.

    The owner's own, else their avatar, else their initial. Previews need a
    full address and a bitmap, so the initials are ready-made PNGs.
    """
    from app.api.routes import avatar, share_image

    try:
        if share_image.url:
            return address + share_image.url, "summary_large_image"
        if avatar.url:
            return address + avatar.url, "summary"
    except Exception as exc:  # noqa: BLE001 - the page matters more than its preview
        log.warning("Couldn't look up the preview image: %s", exc.__class__.__name__)
    initial = (config.owner.name or config.branding.site_name).strip()[:1].lower()
    if not ("a" <= initial <= "z"):
        initial = "a"
    return f"{address}/static/img/initials/{initial}.png", "summary_large_image"


def avatar_address(address: str) -> str:
    """The owner's uploaded picture, or "" when there is none."""
    from app.api.routes import avatar

    try:
        return address + avatar.url if avatar.url else ""
    except Exception as exc:  # noqa: BLE001 - the page matters more than its picture
        log.warning("Couldn't look up the avatar: %s", exc.__class__.__name__)
        return ""


def render_page(
    filename: str, extra: dict[str, str] | None = None, markup: dict[str, str] | None = None
) -> HTMLResponse:
    """Serve a page with the site's name and description filled in.

    The title and meta tags are what search engines and link previews read,
    and neither runs JavaScript — so they are written on the server from the
    one `site_name` setting rather than patched in by the browser later. This
    is plain placeholder substitution, not a template engine, and every value
    is HTML-escaped. `markup` holds the few that are HTML already, built and
    escaped in app/seo.py; they go in first, so no value can add a placeholder.
    """
    branding = load_config().branding
    lang = settings.language
    values = {
        "{{lang}}": "zh-CN" if lang == "zh" else "en",
        "{{site_name}}": html.escape(localized(branding.site_name, lang), quote=True),
        "{{site_description}}": html.escape(
            localized(branding.tagline, lang) or "An interactive portfolio you can talk to.", quote=True
        ),
    }
    values.update({key: html.escape(value, quote=True) for key, value in (extra or {}).items()})
    page = (FRONTEND_DIR / filename).read_text(encoding="utf-8")
    for placeholder, value in {**(markup or {}), **values}.items():
        page = page.replace(placeholder, value)
    return HTMLResponse(
        page,
        headers={"Cache-Control": "no-cache", "Content-Security-Policy": page_policy(page)},
    )


PREVIEW_PARAMS = ("skin", "palette", "color", "accent", *APPEARANCE_CHOICES)


# HEAD as well as GET: uptime monitors and some platforms' health checks
# probe the root with HEAD, and a 405 there reads as "site down".
@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def serve_index(request: Request) -> HTMLResponse:
    """The visitor page, with its theme ("skin") and appearance set on the server.

    Only the owner chooses the theme, so every visitor sees the same one. A
    visitor may pick another of its colour schemes when the owner allows it;
    that choice lives in their browser and is applied before first paint
    (see index.html).

    For the signed-in owner only, query parameters preview unsaved settings
    (`?skin=game&palette=dusk&motion=off`): nothing is saved, and the page
    keeps its conversation and progress in memory. Everyone else gets the
    saved settings whatever the URL says.
    """
    config = load_config()
    branding = config.branding
    query = request.query_params
    preview = any(name in query for name in PREVIEW_PARAMS) and is_admin_authenticated(request)

    chosen = resolve_skin(branding.skin)
    palette = branding.theme
    accent = branding.accent or ""
    appearance = branding.appearance.model_dump()
    if preview:
        if skin_exists(query.get("skin")):
            chosen = query["skin"]
        palette = query.get("palette") or query.get("color") or palette
        if "accent" in query:
            accent = query["accent"]
        # Unknown values are ignored, so the saved ones show instead.
        appearance.update({
            key: query[key]
            for key, choices in APPEARANCE_CHOICES.items()
            if query.get(key) in choices
        })

    info = skin_info(chosen)
    color_ids = [item.id for item in info.colors] if info else []
    visitor_colors = branding.allow_visitor_colors and len(color_ids) > 1 and not preview
    address = seo.public_address(request)
    here = address or str(request.base_url).rstrip("/")
    image, card = preview_image(config, here)
    lang = settings.language
    profile = seo.public_profile(config, lang)
    return render_page(
        "index.html",
        markup={
            "{{address_tags}}": seo.address_tags(address),
            "{{structured_data}}": seo.structured_data(profile, address, lang, avatar_address(address)),
            "{{public_summary}}": seo.summary_html(profile, lang),
        },
        extra={
            "{{page_title}}": page_title(config),
            "{{share_image}}": image,
            "{{share_card}}": card,
            "{{skin}}": chosen,
            "{{palette}}": resolve_color(info, palette),
            "{{colors}}": " ".join(color_ids),
            "{{color_choice}}": "true" if visitor_colors else "false",
            "{{accent}}": accent if HEX_COLOR.match(accent) else "",
            "{{preview}}": "true" if preview else "false",
            **{f"{{{{{key}}}}}": value for key, value in appearance.items()},
        },
    )


@app.get("/robots.txt", response_class=PlainTextResponse)
def serve_robots(request: Request) -> str:
    return seo.robots_txt(seo.public_address(request))


@app.get("/sitemap.xml", response_model=None)
def serve_sitemap(request: Request) -> Response:
    address = seo.public_address(request)
    if not address:
        return PlainTextResponse("No sitemap: SITE_URL is not set.\n", status_code=404)
    return Response(seo.sitemap_xml(address), media_type="application/xml")


@app.get("/llms.txt", response_model=None)
def serve_llms(request: Request) -> Response:
    lang = settings.language
    text = seo.llms_txt(seo.public_profile(load_config(), lang), seo.public_address(request), lang)
    return Response(text, media_type="text/markdown; charset=utf-8")


@app.get("/admin/login", response_class=HTMLResponse)
def serve_admin_login() -> HTMLResponse:
    return render_page("admin-login.html")


@app.get("/admin", response_model=None)
def serve_admin(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    return render_page("admin.html")


class RevalidatingStaticFiles(StaticFiles):
    """Static assets that are always revalidated before being reused.

    The frontend is unversioned -- `app.css` keeps its name across every
    edit -- so a browser heuristically caching it shows stale CSS after a
    deploy, with no way for the visitor to know. `no-cache` does not mean
    "do not store": the browser keeps the file and revalidates with its
    ETag, so the usual response is a 304 carrying no body. For a handful of
    small files that is a fair price for never serving a stale one.
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


if FRONTEND_DIR.exists():
    app.mount("/static", RevalidatingStaticFiles(directory=FRONTEND_DIR), name="static")
