import html
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api.routes import limiter, router
from app.config import ROOT_DIR, looks_like_real_key, settings
from app.portfolio.store import load_config
from app.security import is_admin_authenticated
from app.services.skins import resolve_skin, skin_exists

FRONTEND_DIR = ROOT_DIR / "frontend"

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(_: FastAPI):
    warn_about_insecure_config()
    warn_about_missing_embeddings()
    warm_local_embeddings()
    index_content_folder()
    yield


app = FastAPI(
    title="Interactive Portfolio API",
    description="An interactive portfolio you can talk to, explore, and unlock.",
    version="1.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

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
    elif not looks_like_real_key(key) or key == "change-me-to-a-long-random-string":
        log.warning(
            "SECURITY: ADMIN_API_KEY is still the example value from .env.example. "
            "Anyone who has seen this repository can sign in. "
            "Set a long random value before exposing this to the internet."
        )
    elif len(key) < 20:
        log.warning(
            "SECURITY: ADMIN_API_KEY is short (%d characters) and guessable. "
            "Use something like `openssl rand -hex 32`.",
            len(key),
        )

    if settings.cors_origin_list and not settings.admin_cookie_secure:
        if any(o.startswith("https://") for o in settings.cors_origin_list):
            log.warning(
                "SECURITY: CORS_ORIGINS contains an https origin but "
                "ADMIN_COOKIE_SECURE is false, so the admin session cookie "
                "will be sent over plain HTTP. Set ADMIN_COOKIE_SECURE=true."
            )


def warn_about_missing_embeddings() -> None:
    """Say at startup, not at the first question, when search cannot work.

    With no API key the app embeds locally, which needs the optional
    `requirements-local.txt` install. Without it the site still starts, but
    every question would fail — so the fix is printed where the owner is
    already looking.
    """
    from importlib.util import find_spec

    from app.services.ai_config import resolve_ai_config

    if resolve_ai_config().embeddings_are_local and find_spec("sentence_transformers") is None:
        log.warning(
            "No OpenAI API key is configured and local embeddings are not "
            "installed, so documents cannot be indexed or searched. Fix either: "
            "pip install -r backend/requirements-local.txt  (large, works offline) "
            "or set an API key in .env or Console → Provider & key."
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


def render_page(filename: str, extra: dict[str, str] | None = None) -> HTMLResponse:
    """Serve a page with the site's name and description filled in.

    The title and meta tags are what search engines and link previews read,
    and neither runs JavaScript — so they are written on the server from the
    one `site_name` setting rather than patched in by the browser later. This
    is plain placeholder substitution, not a template engine, and every value
    is HTML-escaped.
    """
    branding = load_config().branding
    values = {
        "{{site_name}}": html.escape(branding.site_name, quote=True),
        "{{site_description}}": html.escape(
            branding.tagline or "An interactive portfolio you can talk to.", quote=True
        ),
    }
    values.update({key: html.escape(value, quote=True) for key, value in (extra or {}).items()})
    page = (FRONTEND_DIR / filename).read_text(encoding="utf-8")
    for placeholder, value in values.items():
        page = page.replace(placeholder, value)
    return HTMLResponse(page, headers={"Cache-Control": "no-cache"})


# HEAD as well as GET: uptime monitors and some platforms' health checks
# probe the root with HEAD, and a 405 there reads as "site down".
@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def serve_index(request: Request, skin: str | None = None) -> HTMLResponse:
    """The visitor page, with its theme ("skin") chosen on the server.

    `?skin=<id>` previews another installed theme: for visitors when the
    owner allows them to choose, and always for the signed-in owner. The
    browser may still swap in the visitor's saved choice (see index.html).
    """
    branding = load_config().branding
    default = resolve_skin(branding.skin)
    may_choose = branding.allow_visitor_theme or is_admin_authenticated(request)
    from_url = bool(skin and may_choose and skin_exists(skin))
    chosen = skin if from_url else default
    return render_page(
        "index.html",
        {
            "{{skin}}": chosen,
            "{{skin_default}}": default,
            "{{skin_switch}}": "true" if branding.allow_visitor_theme else "false",
            # A ?skin= link shows that skin, over the visitor's saved choice.
            "{{skin_pinned}}": "true" if from_url else "false",
            "{{palette}}": branding.theme,
        },
    )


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
