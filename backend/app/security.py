from __future__ import annotations

import hashlib
import hmac
import time

from fastapi import HTTPException, Request
from limits import parse
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter

from app.config import settings
from app.services.client_ip import client_address

ADMIN_COOKIE_NAME = "docchat_admin_session"
ADMIN_SESSION_SECONDS = 60 * 60 * 12
_SESSION_MESSAGE = b"docchat-admin-session-v2"


# Wrong keys one address may try, however it sends them: the sign-in form or
# the X-API-Key header, on any endpoint. Signing in, and a signed-in owner,
# never count.
WRONG_KEY_LIMITS = [parse("10/minute"), parse("60/day")]
_wrong_keys = FixedWindowRateLimiter(MemoryStorage())


def reset_wrong_keys() -> None:
    _wrong_keys.storage.reset()


def _same(given: str, expected: str) -> bool:
    # As bytes: comparing text raises on anything but ASCII.
    return hmac.compare_digest(
        given.encode("utf-8", "surrogatepass"), expected.encode("utf-8", "surrogatepass")
    )


def is_admin_key(request: Request, given: str) -> bool:
    """Whether `given` is the admin key. A wrong one is counted, and once an
    address has used up its tries even the right one gets a 429."""
    key = settings.active_admin_key
    if not key or not given:
        return False
    holder = client_address(request)
    if not all(_wrong_keys.test(limit, "wrong-key", holder) for limit in WRONG_KEY_LIMITS):
        raise HTTPException(
            status_code=429,
            detail="Too many wrong admin keys. Wait a while and try again.",
            headers={"Retry-After": "60"},
        )
    if _same(given, key):
        return True
    for limit in WRONG_KEY_LIMITS:
        _wrong_keys.hit(limit, "wrong-key", holder)
    return False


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
    if not (issued_at.isascii() and issued_at.isdigit()) or not signature:
        return False
    if not _same(signature, _sign(issued_at)):
        return False
    age = time.time() - int(issued_at)
    return 0 <= age <= ADMIN_SESSION_SECONDS


def is_admin_authenticated(request: Request, api_key: str | None = None) -> bool:
    if not settings.active_admin_key:
        return False
    # The cookie first: a signature can't be guessed, so it needs no limit.
    session = request.cookies.get(ADMIN_COOKIE_NAME, "")
    if session and _valid_session(session):
        return True
    return bool(api_key) and is_admin_key(request, api_key)


def require_admin(request: Request, x_api_key: str | None = None) -> None:
    if not is_admin_authenticated(request, x_api_key):
        raise HTTPException(status_code=401, detail="Admin sign-in required.")
