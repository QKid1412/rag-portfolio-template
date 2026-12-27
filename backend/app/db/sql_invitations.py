"""Invitations in `invitations` and `invitation_tiers`.

Same behaviour as the JSON store: only the code's hash is kept, revoking and
expiry are checked on every request, and a delete is refused (by a foreign
key) while documents are reserved for the invitation.
"""

from __future__ import annotations

import secrets
import time

from app.db import require
from app.db.connection import Cursor
from app.portfolio.invitations import (
    MAX_INVITATIONS,
    Created,
    Invitation,
    InvitationError,
    InvitationStore,
    _hash,
    new_code,
    normalise_code,
)


def insert_invitation(cursor: Cursor, invitation: Invitation) -> None:
    cursor.execute(
        "INSERT INTO invitations (id, label, code_hash, code_hint, note, created_at,"
        " expires_at, revoked_at, uses, last_used_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            invitation.id, invitation.label, invitation.code_hash, invitation.code_hint,
            invitation.note, invitation.created_at, invitation.expires_at,
            invitation.revoked_at, invitation.uses, invitation.last_used_at,
        ),
    )
    _set_tiers(cursor, invitation.id, invitation.tier_ids)


def _set_tiers(cursor: Cursor, invitation_id: str, tier_ids: list[str]) -> None:
    cursor.execute("DELETE FROM invitation_tiers WHERE invitation_id = %s", (invitation_id,))
    for tier_id in dict.fromkeys(tier_ids):
        cursor.execute(
            "INSERT INTO invitation_tiers (invitation_id, tier_id) VALUES (%s, %s)",
            (invitation_id, tier_id),
        )


def _from_row(row: dict, tier_ids: list[str]) -> Invitation:
    return Invitation(
        id=row["id"],
        label=row["label"],
        tier_ids=tier_ids,
        code_hash=row["code_hash"],
        created_at=int(row["created_at"]),
        expires_at=row["expires_at"],
        revoked_at=row["revoked_at"],
        uses=int(row["uses"]),
        last_used_at=row["last_used_at"],
        code_hint=row["code_hint"],
        note=row["note"],
    )


def _read(cursor: Cursor, where: str = "", params: tuple = ()) -> list[Invitation]:
    rows = cursor.execute(
        f"SELECT * FROM invitations {where} ORDER BY created_at DESC, id", params
    ).fetchall()
    if not rows:
        return []
    links = cursor.execute(
        "SELECT it.invitation_id, it.tier_id FROM invitation_tiers it"
        " JOIN tiers t ON t.id = it.tier_id ORDER BY t.position, t.id"
    ).fetchall()
    tiers: dict[str, list[str]] = {}
    for link in links:
        tiers.setdefault(link["invitation_id"], []).append(link["tier_id"])
    return [_from_row(row, tiers.get(row["id"], [])) for row in rows]


class SqlInvitationStore(InvitationStore):
    def __init__(self) -> None:  # noqa: D107 - nothing to load
        pass

    def reload(self) -> None:
        return None

    def all(self) -> list[Invitation]:
        with require().transaction() as cursor:
            return _read(cursor)

    def get(self, invitation_id: str) -> Invitation | None:
        with require().transaction() as cursor:
            found = _read(cursor, "WHERE id = %s", (invitation_id,))
        return found[0] if found else None

    def find_by_code(self, code: str) -> Invitation | None:
        normalised = normalise_code(code)
        if not normalised:
            return None
        # A lookup by the hash of a 192-bit code: nothing to learn from timing.
        with require().transaction() as cursor:
            found = _read(cursor, "WHERE code_hash = %s", (_hash(normalised),))
        return found[0] if found else None

    def create(
        self,
        label: str,
        tier_ids: list[str],
        expires_at: int | None = None,
        note: str = "",
    ) -> Created:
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
        with require().transaction() as cursor:
            count = cursor.execute("SELECT COUNT(*) AS n FROM invitations").fetchone()["n"]
            if int(count) >= MAX_INVITATIONS:
                raise InvitationError(
                    "There are too many invitations. Delete some you no longer need."
                )
            insert_invitation(cursor, invitation)
        return Created(invitation, code)

    def update(self, invitation_id: str, **fields) -> Invitation:
        with require().transaction() as cursor:
            invitation = self._require_in(cursor, invitation_id)
            if "label" in fields:
                invitation.label = (fields["label"] or "").strip()[:80] or invitation.label
            if "note" in fields:
                invitation.note = (fields["note"] or "").strip()[:300]
            if "expires_at" in fields:
                invitation.expires_at = fields["expires_at"]
            cursor.execute(
                "UPDATE invitations SET label = %s, note = %s, expires_at = %s WHERE id = %s",
                (invitation.label, invitation.note, invitation.expires_at, invitation_id),
            )
            if "tier_ids" in fields:
                invitation.tier_ids = list(dict.fromkeys(fields["tier_ids"] or []))
                _set_tiers(cursor, invitation_id, invitation.tier_ids)
        return invitation

    def rotate(self, invitation_id: str) -> Created:
        code = new_code()
        with require().transaction() as cursor:
            invitation = self._require_in(cursor, invitation_id)
            invitation.code_hash = _hash(code)
            invitation.code_hint = code[-4:]
            cursor.execute(
                "UPDATE invitations SET code_hash = %s, code_hint = %s WHERE id = %s",
                (invitation.code_hash, invitation.code_hint, invitation_id),
            )
        return Created(invitation, code)

    def revoke(self, invitation_id: str) -> Invitation:
        with require().transaction() as cursor:
            invitation = self._require_in(cursor, invitation_id)
            invitation.revoked_at = invitation.revoked_at or int(time.time())
            cursor.execute(
                "UPDATE invitations SET revoked_at = %s WHERE id = %s",
                (invitation.revoked_at, invitation_id),
            )
        return invitation

    def delete(self, invitation_id: str) -> None:
        with require().transaction() as cursor:
            self._require_in(cursor, invitation_id)
            cursor.execute("DELETE FROM invitations WHERE id = %s", (invitation_id,))

    def record_use(self, invitation_id: str) -> None:
        require().execute(
            "UPDATE invitations SET uses = uses + 1, last_used_at = %s WHERE id = %s",
            (int(time.time()), invitation_id),
        )

    @staticmethod
    def _require_in(cursor: Cursor, invitation_id: str) -> Invitation:
        found = _read(cursor, "WHERE id = %s", (invitation_id,))
        if not found:
            raise InvitationError("That invitation doesn't exist.")
        return found[0]
