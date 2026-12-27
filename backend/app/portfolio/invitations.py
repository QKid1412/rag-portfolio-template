"""Invitations: the owner's way to share a tier with particular people.

An invitation is a random code (or a link carrying it) that opens the tiers
the owner chose. Redeeming it puts the invitation's *id* in the visitor's
signed progress token; the code itself is never stored, only its SHA-256
hash, so the file can't be used to mint links. The code is shown to the
owner once, when the invitation is created or its code is replaced.

Access is checked against this store on every request, so revoking an
invitation, or letting it expire, closes it for everyone who redeemed it.
Replacing the code stops the old link from being redeemed without taking
access away from people who already used it.

Documents can belong to one invitation (`invitation_id` on the document
record): only visitors holding that invitation can read them, even if other
invitations open the same tier.

Storage is a small JSON file next to the portfolio config, or the database
(`app.db.sql_invitations`) when one is configured.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.config import settings

INVITATIONS_FILE = "invitations.json"
# 24 random bytes, base32: 39 characters with no padding, case-insensitive,
# without characters people misread. Far beyond guessing at any rate limit.
CODE_BYTES = 24
MAX_INVITATIONS = 500
_CODE_SHAPE = re.compile(r"^[A-Z2-7]{16,64}$")


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode("ascii")).hexdigest()


def normalise_code(raw: str) -> str | None:
    """A typed or pasted code, cleaned up; None if it can't be a code."""
    cleaned = re.sub(r"[\s-]", "", raw or "").upper()
    return cleaned if _CODE_SHAPE.match(cleaned) else None


def new_code() -> str:
    import base64

    raw = base64.b32encode(secrets.token_bytes(CODE_BYTES)).decode("ascii")
    return raw.rstrip("=")


@dataclass
class Invitation:
    id: str
    label: str
    tier_ids: list[str]
    code_hash: str
    created_at: int
    expires_at: int | None = None
    revoked_at: int | None = None
    uses: int = 0
    last_used_at: int | None = None
    # The last four characters, so the owner can tell links apart.
    code_hint: str = ""
    note: str = ""

    def is_active(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        if self.revoked_at:
            return False
        return self.expires_at is None or now < self.expires_at

    def status(self, now: float | None = None) -> str:
        if self.revoked_at:
            return "revoked"
        if not self.is_active(now):
            return "expired"
        return "active"

    @classmethod
    def from_dict(cls, data: dict) -> "Invitation | None":
        try:
            return cls(
                id=str(data["id"]),
                label=str(data.get("label", ""))[:80],
                tier_ids=[str(t) for t in data.get("tier_ids", [])],
                code_hash=str(data["code_hash"]),
                created_at=int(data.get("created_at", 0)),
                expires_at=data.get("expires_at"),
                revoked_at=data.get("revoked_at"),
                uses=int(data.get("uses", 0)),
                last_used_at=data.get("last_used_at"),
                code_hint=str(data.get("code_hint", ""))[:8],
                note=str(data.get("note", ""))[:300],
            )
        except (KeyError, TypeError, ValueError):
            return None


class InvitationError(Exception):
    """Raised for an operation the owner can fix (unknown id, bad input)."""


@dataclass
class Created:
    """An invitation plus its code, which exists only in this object."""

    invitation: Invitation
    code: str = field(repr=False)


class InvitationStore:
    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or settings.portfolio_dir
        self.path = self.directory / INVITATIONS_FILE
        self._lock = threading.Lock()
        self._items: dict[str, Invitation] | None = None

    # -- persistence -----------------------------------------------------

    def _load(self) -> dict[str, Invitation]:
        if self._items is not None:
            return self._items
        items: dict[str, Invitation] = {}
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                for entry in raw.get("invitations", []):
                    invitation = Invitation.from_dict(entry)
                    if invitation:
                        items[invitation.id] = invitation
            except (OSError, json.JSONDecodeError, AttributeError):
                items = {}
        self._items = items
        return items

    def _save(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        data = {"invitations": [asdict(i) for i in self._load().values()]}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def reload(self) -> None:
        self._items = None

    # -- reads -----------------------------------------------------------

    def all(self) -> list[Invitation]:
        return sorted(self._load().values(), key=lambda i: (-i.created_at, i.id))

    def get(self, invitation_id: str) -> Invitation | None:
        return self._load().get(invitation_id)

    def find_by_code(self, code: str) -> Invitation | None:
        """The invitation a code belongs to, or None. Compared by hash in
        constant time, so lookups don't leak how close a guess was."""
        normalised = normalise_code(code)
        if not normalised:
            return None
        wanted = _hash(normalised)
        found = None
        for invitation in self._load().values():
            if hmac.compare_digest(invitation.code_hash, wanted):
                found = invitation
        return found

    # -- writes ----------------------------------------------------------

    def create(
        self,
        label: str,
        tier_ids: list[str],
        expires_at: int | None = None,
        note: str = "",
    ) -> Created:
        with self._lock:
            items = self._load()
            if len(items) >= MAX_INVITATIONS:
                raise InvitationError(
                    "There are too many invitations. Delete some you no longer need."
                )
            code = new_code()
            invitation = Invitation(
                id="inv_" + secrets.token_hex(6),
                label=label.strip()[:80] or "Invitation",
                tier_ids=list(dict.fromkeys(tier_ids)),
                code_hash=_hash(code),
                created_at=int(time.time()),
                expires_at=expires_at,
                code_hint=code[-4:],
                note=note.strip()[:300],
            )
            items[invitation.id] = invitation
            self._save()
            return Created(invitation, code)

    def update(self, invitation_id: str, **fields) -> Invitation:
        with self._lock:
            invitation = self._require(invitation_id)
            for key in ("label", "tier_ids", "expires_at", "note"):
                if key in fields:
                    value = fields[key]
                    if key == "label":
                        value = (value or "").strip()[:80] or invitation.label
                    elif key == "note":
                        value = (value or "").strip()[:300]
                    elif key == "tier_ids":
                        value = list(dict.fromkeys(value or []))
                    setattr(invitation, key, value)
            self._save()
            return invitation

    def rotate(self, invitation_id: str) -> Created:
        """A new code for the same invitation; the old link stops working."""
        with self._lock:
            invitation = self._require(invitation_id)
            code = new_code()
            invitation.code_hash = _hash(code)
            invitation.code_hint = code[-4:]
            self._save()
            return Created(invitation, code)

    def revoke(self, invitation_id: str) -> Invitation:
        with self._lock:
            invitation = self._require(invitation_id)
            invitation.revoked_at = invitation.revoked_at or int(time.time())
            self._save()
            return invitation

    def delete(self, invitation_id: str) -> None:
        with self._lock:
            self._require(invitation_id)
            del self._load()[invitation_id]
            self._save()

    def record_use(self, invitation_id: str) -> None:
        with self._lock:
            invitation = self._load().get(invitation_id)
            if invitation is None:
                return
            invitation.uses += 1
            invitation.last_used_at = int(time.time())
            self._save()

    def _require(self, invitation_id: str) -> Invitation:
        invitation = self._load().get(invitation_id)
        if invitation is None:
            raise InvitationError("That invitation doesn't exist.")
        return invitation


_store: InvitationStore | None = None


def get_store() -> InvitationStore:
    global _store
    if _store is None:
        from app.db import get_database

        if get_database() is not None:
            from app.db.sql_invitations import SqlInvitationStore

            _store = SqlInvitationStore()
        else:
            _store = InvitationStore()
    return _store
