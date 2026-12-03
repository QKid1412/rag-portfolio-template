"""Tamper-proof guest progression.

Guests have no account, and their progress lives in browser storage — so the
browser cannot be trusted to say what it has unlocked. Instead the server
issues an HMAC-signed token listing only the challenge IDs the visitor has
actually solved. The browser stores and replays it; the signature makes it
unforgeable, and unlocked levels are re-derived server-side on every request.

A missing, malformed, expired, or tampered token degrades to "no progress",
never to "full access".
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass, field

from app.config import settings

SECRET_FILE = "progress_secret.txt"
_secret_cache: str | None = None


def _load_secret() -> str:
    """Signing secret: explicit setting, then admin key, then a generated one."""
    global _secret_cache
    if _secret_cache:
        return _secret_cache

    if settings.progress_secret.strip():
        _secret_cache = settings.progress_secret.strip()
        return _secret_cache

    if settings.admin_api_key.strip():
        # Derived, not reused directly, so the token secret never equals the
        # admin key even if a token were somehow reversed.
        _secret_cache = hashlib.sha256(
            b"progress|" + settings.admin_api_key.encode("utf-8")
        ).hexdigest()
        return _secret_cache

    # No configuration at all: generate once and persist, so progress survives
    # a restart on a zero-config dev instance.
    settings.portfolio_dir.mkdir(parents=True, exist_ok=True)
    path = settings.portfolio_dir / SECRET_FILE
    if path.exists():
        _secret_cache = path.read_text(encoding="utf-8").strip()
    if not _secret_cache:
        _secret_cache = secrets.token_hex(32)
        path.write_text(_secret_cache, encoding="utf-8")
    return _secret_cache


def reset_secret_cache() -> None:
    global _secret_cache
    _secret_cache = None


@dataclass
class Progress:
    """What a visitor has proven. Unlocked levels are derived from this."""

    solved: dict[str, list[str]] = field(default_factory=dict)
    issued_at: int = 0

    def mark_solved(self, level_id: str, challenge_id: str) -> None:
        entries = self.solved.setdefault(level_id, [])
        if challenge_id not in entries:
            entries.append(challenge_id)

    def total_solved(self) -> int:
        return sum(len(ids) for ids in self.solved.values())


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _sign(payload: str) -> str:
    return hmac.new(
        _load_secret().encode("utf-8"), payload.encode("ascii"), hashlib.sha256
    ).hexdigest()


def encode(progress: Progress) -> str:
    """Serialize progress into a signed `<payload>.<signature>` token."""
    body = {
        "s": {k: sorted(set(v)) for k, v in progress.solved.items() if v},
        "iat": progress.issued_at or int(time.time()),
    }
    payload = _b64encode(json.dumps(body, separators=(",", ":")).encode("utf-8"))
    return f"{payload}.{_sign(payload)}"


def decode(token: str | None) -> Progress:
    """Verify and read a token. Any problem yields empty progress."""
    if not token or "." not in token:
        return Progress(issued_at=int(time.time()))

    payload, _, signature = token.partition(".")
    # A genuine token is pure base64url and hex. Anything else is forged or
    # mangled, and must be rejected here: both `_sign` and `compare_digest`
    # raise on non-ASCII input, which would turn a tampered token into a 500
    # instead of "no progress".
    if not (payload.isascii() and signature.isascii()):
        return Progress(issued_at=int(time.time()))
    if not hmac.compare_digest(signature, _sign(payload)):
        return Progress(issued_at=int(time.time()))

    try:
        body = json.loads(_b64decode(payload))
        issued_at = int(body.get("iat", 0))
    except (ValueError, json.JSONDecodeError, TypeError, AttributeError):
        return Progress(issued_at=int(time.time()))

    max_age = settings.progress_token_days * 86400
    if max_age > 0 and issued_at and time.time() - issued_at > max_age:
        return Progress(issued_at=int(time.time()))

    raw_solved = body.get("s") or {}
    if not isinstance(raw_solved, dict):
        return Progress(issued_at=int(time.time()))

    solved: dict[str, list[str]] = {}
    for level_id, challenge_ids in raw_solved.items():
        if isinstance(level_id, str) and isinstance(challenge_ids, list):
            solved[level_id] = [c for c in challenge_ids if isinstance(c, str)]

    return Progress(solved=solved, issued_at=issued_at or int(time.time()))
