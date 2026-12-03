from __future__ import annotations

import hashlib
import hmac
import time

from fastapi import HTTPException, Request

from app.config import settings

ADMIN_COOKIE_NAME = "docchat_admin_session"
ADMIN_SESSION_SECONDS = 60 * 60 * 12
_SESSION_MESSAGE = b"docchat-admin-session-v2"


def _sign(issued_at: str) -> str:
    return hmac.new(
        settings.admin_api_key.encode("utf-8"),
        _SESSION_MESSAGE + b"|" + issued_at.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def create_admin_session() -> str:
    """An opaque, expiring cookie value that never exposes the admin key.

    The issue time is signed into the value, so a copied cookie stops working
    after ADMIN_SESSION_SECONDS on the server too, not only in the browser
    that honours max_age. Changing ADMIN_API_KEY still ends every session.
    """
    issued_at = str(int(time.time()))
    return f"{issued_at}.{_sign(issued_at)}"


def _valid_session(value: str) -> bool:
    issued_at, _, signature = value.partition(".")
    if not issued_at.isdigit() or not signature:
        return False
    if not hmac.compare_digest(signature, _sign(issued_at)):
        return False
    age = time.time() - int(issued_at)
    return 0 <= age <= ADMIN_SESSION_SECONDS


def is_admin_authenticated(request: Request, api_key: str | None = None) -> bool:
    configured_key = settings.admin_api_key
    if not configured_key:
        return False
    if api_key and hmac.compare_digest(api_key, configured_key):
        return True
    session = request.cookies.get(ADMIN_COOKIE_NAME, "")
    return bool(session) and _valid_session(session)


def require_admin(request: Request, x_api_key: str | None = None) -> None:
    if not is_admin_authenticated(request, x_api_key):
        raise HTTPException(status_code=401, detail="Admin sign-in required.")
