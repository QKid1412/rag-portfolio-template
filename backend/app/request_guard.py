"""What every request passes before the app looks at it.

- **Whose page.** A request that changes something and comes from another
  website's page is refused, signed in or not (`_from_another_site`).
- **Size.** A body past its limit is refused while it arrives, whether or not
  the request said how big it is. Without this, FastAPI reads the whole body
  into memory (or a temporary file) before anything else runs, so one large
  request from anyone could exhaust a small server.
- **How often.** One address gets `GENERAL_LIMIT` requests, whatever they are.
  Endpoints that cost something have their own, lower limits (`routes.py`).
  Files under /static are not counted: a page loads dozens, and they are cheap.
- **Sign-in first.** Requests that change something need the owner, except the
  few in `PUBLIC_WRITES`. The endpoints check that themselves; here it is
  checked *before* the body is read, so a stranger can't make the server
  receive an upload it is going to refuse.
- **Headers.** Every response tells the browser not to guess types, not to let
  other sites frame the page, and to keep to HTTPS. Pages also get a content
  security policy (`page_policy`), so injected text can't run as a script.

A new public endpoint that takes a body must be added to `PUBLIC_WRITES`;
`tests/test_request_guard.py` fails until it is.
"""

from __future__ import annotations

import base64
import hashlib
import re

from fastapi import HTTPException
from limits import parse
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings
from app.security import require_admin
from app.services.client_ip import client_address

API = "/api/v1"

# Generous: an office shares one address, and the console makes many calls.
GENERAL_LIMIT = parse("300/minute")
_requests = FixedWindowRateLimiter(MemoryStorage())

KB, MB = 1024, 1024 * 1024
# A question (2,000 characters), 12 earlier messages (4,000 each) and a
# progress token: about 300 KB when every character is escaped.
PUBLIC_BODY = 512 * KB
# Tiers with their questions, or a whole setup draft.
OWNER_BODY = 4 * MB
# On top of a file's own limit: form fields and boundaries.
FORM_EXTRA = 256 * KB

PUBLIC_WRITES = re.compile(
    rf"{API}/(query|query/stream|challenges/attempt|challenges/hint|invitations/redeem"
    r"|admin/session|questions/[^/]+/want)/?"
)


def reset_requests() -> None:
    _requests.storage.reset()


def _uncounted(path: str) -> bool:
    # The host's own health check must never be refused.
    return path.startswith("/static/") or path == f"{API}/live"


def body_limit(path: str) -> int:
    if PUBLIC_WRITES.fullmatch(path):
        return PUBLIC_BODY
    if path == f"{API}/documents/upload":
        return settings.upload_max_bytes + FORM_EXTRA
    if path in (f"{API}/profile/avatar", f"{API}/profile/share"):
        return settings.avatar_max_bytes + FORM_EXTRA
    if path == f"{API}/setup/import":
        # A resume and a LinkedIn export of up to 10 MB each, plus pasted text.
        return 21 * MB
    return OWNER_BODY


class _TooLarge(Exception):
    pass


class RequestGuard:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                _add_headers(MutableHeaders(scope=message))
            await send(message)

        path = scope["path"]
        if not _uncounted(path) and not _requests.hit(
            GENERAL_LIMIT, "all", client_address(Request(scope))
        ):
            await _refuse(
                429, "Too many requests. Wait a minute and try again.", scope, receive, send_with_headers
            )
            return

        if scope["method"] in ("GET", "HEAD", "OPTIONS"):
            # Nothing here reads a body from these.
            await self.app(scope, receive, send_with_headers)
            return

        if _from_another_site(Headers(scope=scope)):
            await _refuse(403, "This request came from another website.", scope, receive, send_with_headers)
            return

        if path.startswith(f"{API}/") and not PUBLIC_WRITES.fullmatch(path):
            request = Request(scope)
            try:
                require_admin(request, request.headers.get("x-api-key"))
            except HTTPException as exc:
                await _refuse(exc.status_code, exc.detail, scope, receive, send_with_headers)
                return

        limit = body_limit(path)
        stated = Headers(scope=scope).get("content-length", "")
        if stated.isdigit() and int(stated) > limit:
            await _refuse(413, _too_large(limit), scope, receive, send_with_headers)
            return

        received = 0
        over = started = False

        async def counted_receive() -> Message:
            nonlocal received, over
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    over = True
                    raise _TooLarge
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            # FastAPI turns any problem while reading a body into its own 400.
            if over and not started:
                return
            started = True
            await send_with_headers(message)

        try:
            await self.app(scope, counted_receive, guarded_send)
        except _TooLarge:
            pass
        if over and not started:
            await _refuse(413, _too_large(limit), scope, receive, send_with_headers)


def _from_another_site(headers: Headers) -> bool:
    """Whether a browser sent this on behalf of someone else's page.

    Browsers add these headers themselves and pages can't change them. A
    program (curl, a script) sends neither, and isn't what this is about.
    """
    origin = headers.get("origin", "").rstrip("/")
    if origin and origin in settings.cors_origin_list:
        return False
    site = headers.get("sec-fetch-site", "")
    if site:
        return site not in ("same-origin", "none")
    # Browsers from before 2023: compare the addresses. "null" never matches.
    return bool(origin) and origin.partition("://")[2] != headers.get("host", "")


def _too_large(limit: int) -> str:
    size = f"{limit / MB:.0f} MB" if limit >= MB else f"{limit // KB} KB"
    return f"That's too much at once (the limit is {size})."


async def _refuse(status: int, detail: str, scope: Scope, receive: Receive, send: Send) -> None:
    # The rest of the body is unread, so the connection can't be reused.
    response = JSONResponse({"detail": detail}, status_code=status, headers={"Connection": "close"})
    await response(scope, receive, send)


# --------------------------------------------------------------- headers ---


def _add_headers(headers: MutableHeaders) -> None:
    headers.setdefault("X-Content-Type-Options", "nosniff")
    # The console previews the site in a frame, so not DENY.
    headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if settings.serves_https:
        headers.setdefault("Strict-Transport-Security", "max-age=15552000")


_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.DOTALL)


def page_policy(page: str) -> str:
    """The content security policy for one of our pages.

    Scripts run only from this site, plus the page's own inline ones, each
    named by its hash. Styles may be inline (the pages use style attributes).
    """
    hashes = " ".join(
        "'sha256-" + base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode() + "'"
        for script in _INLINE_SCRIPT.findall(page.replace("\r\n", "\n"))
    )
    return "; ".join((
        "default-src 'self'",
        f"script-src 'self' {hashes}".strip(),
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com",
        "img-src 'self' data: blob:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'self'",
    ))
