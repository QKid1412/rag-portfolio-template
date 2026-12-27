"""Moving data between the JSON files and the database, safely.

Import (`python -m app.db import`):
  - Reads the JSON files; never modifies or deletes them.
  - Dry run unless `--apply`: prints what it would write and what it would
    leave out, and why.
  - Refuses a database that already holds portfolio data. It only fills an
    empty one, so it can never overwrite production.
  - Copies the source files to a timestamped backup folder first.
  - Writes everything in one transaction: any error leaves the database
    exactly as it was.
  - Never imports an API key.

Export (`python -m app.db export --to DIR`) writes the database back out as
the same JSON files, into a folder that must be new or empty. That is the
way back to file storage, and a plain backup.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.db.connection import Database, dumps
from app.db.sql_documents import to_record, upsert_document
from app.db.sql_invitations import _read as read_invitations
from app.db.sql_invitations import insert_invitation
from app.db.sql_portfolio import read_config_data, write_config
from app.db.sql_questions import insert_question
from app.db.sql_visitors import upsert_visitor
from app.portfolio.invitations import INVITATIONS_FILE, Invitation
from app.portfolio.models import PortfolioConfig
from app.portfolio.store import CONFIG_FILE, _migrate
from app.portfolio.visitors import VISITORS_FILE
from app.db.sql_ai import FIELDS as AI_FIELDS
from app.services.ai_config import CONFIG_FILE as AI_FILE
from app.services.questions import LOG_FILE, QuestionRecord
from app.services.registry import REGISTRY_FILE

DATA_TABLES = (
    "site", "tiers", "challenges", "invitations", "invitation_tiers",
    "documents", "visitors", "visitor_questions", "ai_settings",
)


class TransferError(Exception):
    """Something the owner must fix before the transfer can run."""


@dataclass
class Sources:
    portfolio_dir: Path
    upload_dir: Path

    @property
    def files(self) -> list[Path]:
        return [
            self.portfolio_dir / CONFIG_FILE,
            self.portfolio_dir / INVITATIONS_FILE,
            self.portfolio_dir / VISITORS_FILE,
            self.portfolio_dir / LOG_FILE,
            self.portfolio_dir / AI_FILE,
            self.upload_dir / REGISTRY_FILE,
        ]


@dataclass
class Plan:
    config: PortfolioConfig | None = None
    invitations: list[Invitation] = field(default_factory=list)
    documents: list[dict] = field(default_factory=list)
    visitors: dict[str, dict] = field(default_factory=dict)
    questions: list[QuestionRecord] = field(default_factory=list)
    ai: dict = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "tiers": len(self.config.levels) if self.config else 0,
            "questions_in_tiers": sum(len(l.challenges) for l in self.config.levels)
            if self.config
            else 0,
            "invitations": len(self.invitations),
            "documents": len(self.documents),
            "visitors": len(self.visitors),
            "visitor_questions": len(self.questions),
            "ai_settings": bool(self.ai),
        }


def _read_json(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TransferError(f"{path.name} can't be read ({exc.__class__.__name__}).") from None


def plan_import(sources: Sources) -> Plan:
    """Read and validate everything. Writes nothing."""
    plan = Plan()

    raw = _read_json(sources.portfolio_dir / CONFIG_FILE)
    if raw is None:
        raise TransferError(
            f"There is no {CONFIG_FILE} in {sources.portfolio_dir}. Nothing to import; "
            "start the site with DATABASE_URL set and it creates its own."
        )
    if not isinstance(raw, dict):
        raise TransferError(f"{CONFIG_FILE} isn't a JSON object.")
    if int(raw.get("schema_version") or 1) < 2:
        plan.notes.append("The portfolio file uses the old level shape; it is upgraded on import.")
    try:
        plan.config = PortfolioConfig.model_validate(_migrate(raw))
    except Exception as exc:  # noqa: BLE001 - reported, not raised raw
        raise TransferError(f"{CONFIG_FILE} doesn't validate: {exc}") from None
    tier_ids = {level.id for level in plan.config.levels}

    data = _read_json(sources.portfolio_dir / INVITATIONS_FILE) or {}
    for entry in data.get("invitations", []) if isinstance(data, dict) else []:
        invitation = Invitation.from_dict(entry)
        if invitation is None:
            plan.skipped.append("An unreadable invitation entry.")
            continue
        dropped = [t for t in invitation.tier_ids if t not in tier_ids]
        if dropped:
            invitation.tier_ids = [t for t in invitation.tier_ids if t in tier_ids]
            plan.notes.append(
                f"Invitation “{invitation.label}” pointed at deleted tiers "
                f"({', '.join(dropped)}); those links were left out."
            )
        plan.invitations.append(invitation)
    invitation_ids = {i.id for i in plan.invitations}

    registry = _read_json(sources.upload_dir / REGISTRY_FILE) or {}
    documents = registry.get("documents", {}) if isinstance(registry, dict) else {}
    for record in documents.values() if isinstance(documents, dict) else []:
        if not isinstance(record, dict) or not record.get("id"):
            plan.skipped.append("An unreadable document record.")
            continue
        reserved = record.get("invitation_id")
        if reserved and reserved not in invitation_ids:
            # Importing it without the reservation would open it to everyone
            # in the tier. Leaving it out keeps it closed, as it was.
            plan.skipped.append(
                f"Document “{record.get('display_name') or record.get('filename')}” is "
                "reserved for an invitation that no longer exists; left out so it stays closed."
            )
            continue
        plan.documents.append(record)

    visitors = _read_json(sources.portfolio_dir / VISITORS_FILE) or {}
    if isinstance(visitors, dict):
        plan.visitors = {k: v for k, v in visitors.items() if isinstance(v, dict)}

    log_path = sources.portfolio_dir / LOG_FILE
    if log_path.exists():
        seen: set[str] = set()
        for line in log_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                record = QuestionRecord.from_dict(json.loads(line))
            except json.JSONDecodeError:
                record = None
            if record is None or record.id in seen:
                continue
            seen.add(record.id)
            plan.questions.append(record)

    ai = _read_json(sources.portfolio_dir / AI_FILE) or {}
    if isinstance(ai, dict):
        if ai.get("api_key"):
            plan.notes.append(
                "ai.json holds an API key. It is not imported: set OPENAI_API_KEY in "
                "the host's environment instead."
            )
        # Only the known choices: a key (or anything else) in the file is
        # never carried into the database.
        plan.ai = {k: ai[k] for k in AI_FIELDS if ai.get(k) is not None}
    return plan


def database_is_empty(db: Database) -> bool:
    with db.transaction() as cursor:
        for table in DATA_TABLES:
            if cursor.execute(f"SELECT 1 AS x FROM {table} LIMIT 1").fetchone():
                return False
    return True


def backup_sources(sources: Sources, into: Path) -> Path:
    """Copy the source files to a new folder. Never overwrites."""
    target = into / f"import-backup-{time.strftime('%Y%m%d-%H%M%S')}"
    if target.exists():
        raise TransferError(f"{target} already exists; try again in a second.")
    target.mkdir(parents=True)
    for path in sources.files:
        if path.exists():
            shutil.copy2(path, target / path.name)
    return target


def apply_import(db: Database, plan: Plan) -> None:
    """Write a plan into an empty database, all or nothing."""
    if plan.config is None:
        raise TransferError("Nothing to import.")
    if not database_is_empty(db):
        raise TransferError(
            "The database already has portfolio data. Import only fills an empty "
            "database, so nothing was changed. Use a fresh Neon branch, or export "
            "first if you mean to replace it."
        )
    with db.transaction() as cursor:
        write_config(cursor, plan.config)
        for invitation in plan.invitations:
            insert_invitation(cursor, invitation)
        for record in plan.documents:
            upsert_document(cursor, record)
        for visitor_id, row in plan.visitors.items():
            upsert_visitor(cursor, visitor_id, row)
        for record in plan.questions:
            insert_question(cursor, record)
        if plan.ai:
            cursor.execute(
                f"INSERT INTO ai_settings (id, {', '.join(AI_FIELDS)})"
                f" VALUES (1, {', '.join(['%s'] * len(AI_FIELDS))})",
                tuple(plan.ai.get(k) for k in AI_FIELDS),
            )


def export(db: Database, target: Path) -> dict:
    """Write the database out as the JSON files the file store reads."""
    if target.exists() and any(target.iterdir()):
        raise TransferError(f"{target} isn't empty. Export only writes into a new folder.")
    portfolio_dir = target / "portfolio"
    upload_dir = target / "uploads"
    portfolio_dir.mkdir(parents=True, exist_ok=True)
    upload_dir.mkdir(parents=True, exist_ok=True)

    with db.transaction() as cursor:
        config = read_config_data(cursor)
        invitations = read_invitations(cursor)
        documents = [to_record(r) for r in cursor.execute(
            "SELECT * FROM documents ORDER BY position, id").fetchall()]
        visitors = cursor.execute("SELECT * FROM visitors").fetchall()
        questions = cursor.execute(
            "SELECT * FROM visitor_questions ORDER BY asked_at, id").fetchall()
        ai = cursor.execute("SELECT * FROM ai_settings WHERE id = 1").fetchone() or {}

    def write(path: Path, value) -> None:
        path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")

    if config is not None:
        write(portfolio_dir / CONFIG_FILE, config)
    write(portfolio_dir / INVITATIONS_FILE, {"invitations": [asdict(i) for i in invitations]})
    write(upload_dir / REGISTRY_FILE, {"documents": {d["id"]: d for d in documents}})
    write(
        portfolio_dir / VISITORS_FILE,
        {
            row["visitor_id"]: {
                "first_seen": row["first_seen"],
                "last_seen": row["last_seen"],
                "solved": row["solved"],
                "open_tiers": json.loads(row["open_tiers"]),
                "invitations": json.loads(row["invitations"]),
                "last_event": row["last_event"],
            }
            for row in visitors
        },
    )
    with (portfolio_dir / LOG_FILE).open("w", encoding="utf-8") as handle:
        for row in questions:
            record = {
                "id": row["id"], "asked_at": row["asked_at"], "question": row["question"],
                "visitor": row["visitor"], "state": row["state"],
                "answered": bool(row["answered"]), "provider": row["provider"],
                "level_ids": json.loads(row["tier_ids"]),
                "document_ids": json.loads(row["document_ids"]),
                "mode": row["mode"], "evidence": row["evidence"],
                "wanted": row["wanted"],
            }
            handle.write(dumps(record) + "\n")
    ai_out = {
        k: (bool(ai[k]) if k == "use_local_embeddings" else ai[k])
        for k in AI_FIELDS
        if ai.get(k) is not None
    }
    if ai_out:
        write(portfolio_dir / AI_FILE, ai_out)
    return {
        "tiers": len((config or {}).get("levels", [])),
        "invitations": len(invitations),
        "documents": len(documents),
        "visitors": len(visitors),
        "visitor_questions": len(questions),
    }
