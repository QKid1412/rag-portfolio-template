"""The database stores, migrations, and the import/export commands.

Runs on SQLite (a file under tmp_path) every time. Set TEST_DATABASE_URL to
also run on Postgres: use the *direct* (not -pooler) connection string of a
throwaway Neon branch. Each test gets its own schema there, dropped after.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import quote

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db as database  # noqa: E402
from app.db import migrate  # noqa: E402
from app.db.connection import Database, DatabaseUnavailable, redact  # noqa: E402
from app.portfolio.models import Challenge, Level, PortfolioConfig  # noqa: E402

BACKENDS = ["sqlite"] + (["postgres"] if os.environ.get("TEST_DATABASE_URL") else [])


@pytest.fixture(params=BACKENDS)
def db(request, tmp_path, monkeypatch):
    from app.config import settings

    if request.param == "sqlite":
        url = f"sqlite:///{(tmp_path / 'site.db').as_posix()}"
        cleanup = None
    else:
        import psycopg

        base = os.environ["TEST_DATABASE_URL"]
        schema = "t_" + secrets.token_hex(6)
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(f"CREATE SCHEMA {schema}")
        url = base + ("&" if "?" in base else "?") + "options=" + quote(f"-csearch_path={schema}")

        def cleanup():
            with psycopg.connect(base, autocommit=True) as conn:
                conn.execute(f"DROP SCHEMA {schema} CASCADE")

    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    handle = database.reset(url)
    database.ensure_ready()
    yield handle
    database.reset("")
    if cleanup:
        cleanup()


def config_with_tiers() -> PortfolioConfig:
    return PortfolioConfig(
        levels=[
            Level(id="pro", name="Professional", order=1, access="public", subtitle="Work"),
            Level(
                id="personal",
                name="Beyond work",
                order=2,
                access="challenge",
                required_correct=1,
                access_days=30,
                listed=False,
                challenges=[
                    Challenge(id="q1", type="yes_no", prompt="Run?", expected="yes", hint="Shoes."),
                    Challenge(id="q2", type="number", prompt="How many?", expected="3",
                              enabled=False),
                ],
            ),
            Level(id="inner", name="Inner circle", order=3, access="invitation"),
        ]
    )


# ------------------------------------------------------------ migrations ---


def test_migrations_run_once_and_are_recorded(db):
    assert db.migrated
    first = migrate.applied(db)
    assert sorted(first) == [m.version for m in migrate.available()]
    assert migrate.apply_migrations(db) == []
    assert migrate.pending(db) == []


def test_a_migration_that_removes_data_is_refused(db, tmp_path, monkeypatch):
    folder = tmp_path / "migrations"
    folder.mkdir()
    for existing in migrate.available():
        (folder / existing.path.name).write_text(existing.path.read_text(encoding="utf-8"),
                                                 encoding="utf-8")
    (folder / "9999_bad.sql").write_text("DROP TABLE visitors;", encoding="utf-8")
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", folder)
    with pytest.raises(ValueError, match="only add"):
        migrate.apply_migrations(db)
    # Rolled back: not recorded, table still there.
    assert 9999 not in migrate.applied(db)
    assert db.fetchone("SELECT COUNT(*) AS n FROM visitors")["n"] == 0


def test_the_url_is_never_printed_with_its_password():
    # Built in parts so secret scanners don't flag this made-up password.
    url = "postgresql://owner:" + "s3cret-pass" + "@ep-x-pooler.neon.tech/neondb?sslmode=require"
    shown = redact(url)
    assert "s3cret" not in shown and "owner" not in shown
    assert "ep-x-pooler.neon.tech/neondb" in shown


def test_an_unreachable_database_raises_a_clean_error():
    unreachable = Database("postgresql://user:pw@127.0.0.1:1/none", timeout=1)
    with pytest.raises(DatabaseUnavailable) as caught:
        unreachable.fetchone("SELECT 1")
    assert "pw" not in str(caught.value)
    assert unreachable.ping() is False
    unreachable.close()


# ------------------------------------------------------------- portfolio ---


def test_the_portfolio_round_trips(db):
    from app.db.sql_portfolio import SqlPortfolioStore

    store = SqlPortfolioStore()
    original = config_with_tiers()
    original.branding.site_name = "Jordan Avery"
    original.owner.name = "Jordan"
    store.save(original)

    fresh = SqlPortfolioStore().load()
    assert fresh.model_dump() == original.model_dump()


def test_an_empty_database_bootstraps_from_the_seed(db):
    from app.db.sql_portfolio import SqlPortfolioStore

    config = SqlPortfolioStore().load()
    assert config.levels
    assert db.fetchone("SELECT COUNT(*) AS n FROM tiers")["n"] == len(config.levels)


def test_deleting_a_tier_removes_its_questions_and_invitation_links(db):
    from app.db.sql_invitations import SqlInvitationStore
    from app.db.sql_portfolio import SqlPortfolioStore

    store = SqlPortfolioStore()
    config = config_with_tiers()
    store.save(config)
    invitations = SqlInvitationStore()
    created = invitations.create("Friends", ["inner", "personal"])

    config.levels = [level for level in config.levels if level.id != "personal"]
    store.save(config)

    assert db.fetchone("SELECT COUNT(*) AS n FROM challenges")["n"] == 0
    assert invitations.get(created.invitation.id).tier_ids == ["inner"]


# -------------------------------------------------------------- documents ---


def test_document_records_behave_like_the_file_registry(db):
    from app.db.sql_documents import SqlDocumentRegistry
    from app.db.sql_invitations import SqlInvitationStore
    from app.db.sql_portfolio import SqlPortfolioStore

    SqlPortfolioStore().save(config_with_tiers())
    invitation = SqlInvitationStore().create("Friends", ["inner"]).invitation
    registry = SqlDocumentRegistry()

    registry.add("a", "a.md", "a.md", 10, 2, level_id="pro")
    registry.add("b", "b.md", "b.md", 20, 3, level_id="inner")
    registry.update("b", invitation_id=invitation.id, source="content", content_hash="abc")
    assert registry.get("b")["invitation_id"] == invitation.id
    assert registry.get("b")["content_hash"] == "abc"

    registry.update("b", invitation_id="")
    assert registry.get("b")["invitation_id"] is None
    assert registry.total_chunks() == 5

    registry.reorder(["b", "a"])
    assert [d["id"] for d in registry.list_documents()] == ["b", "a"]

    # Re-adding an id (a changed content-folder file) replaces it in place.
    registry.add("b", "b.md", "b2.md", 30, 4, level_id="inner")
    assert registry.get("b")["stored_filename"] == "b2.md"
    assert registry.get("b")["source"] == "content"
    assert len(registry.list_documents()) == 2

    assert registry.remove("a")["id"] == "a"
    assert registry.get("a") is None
    with pytest.raises(KeyError):
        registry.update("a", display_name="x")


def test_upload_states_and_errors_are_kept(db):
    from app.db.sql_documents import SqlDocumentRegistry

    registry = SqlDocumentRegistry()
    registry.add("u", "u.pdf", "u.pdf", 10, 0, status="pending")
    registry.update("u", status="failed", error="Couldn't index it: ValueError", sha256="f" * 64)
    record = registry.get("u")
    assert (record["status"], record["sha256"]) == ("failed", "f" * 64)
    registry.update("u", status="ready", error="")
    assert registry.get("u")["error"] is None

    # Rows imported from before upload states said "indexed".
    db.execute("UPDATE documents SET status = 'indexed' WHERE id = %s", ("u",))
    assert registry.get("u")["status"] == "ready"


# ------------------------------------------------------------ invitations ---


def test_invitations_store_only_a_hash(db):
    from app.db.sql_invitations import SqlInvitationStore
    from app.db.sql_portfolio import SqlPortfolioStore

    SqlPortfolioStore().save(config_with_tiers())
    store = SqlInvitationStore()
    created = store.create("Friends", ["inner"], note="for the team")
    code = created.code

    assert code not in json.dumps(db.fetchall("SELECT * FROM invitations"))
    assert store.find_by_code(code.lower()).id == created.invitation.id
    assert store.find_by_code("A" * 39) is None

    store.record_use(created.invitation.id)
    assert store.get(created.invitation.id).uses == 1

    rotated = store.rotate(created.invitation.id)
    assert store.find_by_code(code) is None
    assert store.find_by_code(rotated.code).id == created.invitation.id

    store.update(created.invitation.id, label="Close friends", tier_ids=["inner", "personal"])
    assert store.get(created.invitation.id).label == "Close friends"
    assert set(store.get(created.invitation.id).tier_ids) == {"inner", "personal"}

    store.revoke(created.invitation.id)
    assert store.get(created.invitation.id).status() == "revoked"


def test_an_invitation_with_reserved_documents_cannot_be_deleted(db):
    from app.db.sql_documents import SqlDocumentRegistry
    from app.db.sql_invitations import SqlInvitationStore
    from app.db.sql_portfolio import SqlPortfolioStore

    SqlPortfolioStore().save(config_with_tiers())
    store = SqlInvitationStore()
    invitation = store.create("Friends", ["inner"]).invitation
    registry = SqlDocumentRegistry()
    registry.add("d", "d.md", "d.md", 1, 1, level_id="inner")
    registry.update("d", invitation_id=invitation.id)

    with pytest.raises(Exception):
        store.delete(invitation.id)
    assert store.get(invitation.id) is not None

    registry.update("d", invitation_id="")
    store.delete(invitation.id)
    assert store.get(invitation.id) is None


# ---------------------------------------------------------- visitor logs ---


def test_visitor_rows_are_upserted_and_capped(db, monkeypatch):
    from app.db import sql_visitors
    from app.db.sql_visitors import SqlVisitorLog

    monkeypatch.setattr(sql_visitors, "MAX_VISITORS", 3)
    log = SqlVisitorLog()
    clock = iter(range(1000, 2000))
    monkeypatch.setattr(sql_visitors.time, "time", lambda: next(clock))
    for i in range(6):
        log.record(f"visitor{i}", ["pro"], i, [], "answer")
    log.record("visitor5", ["pro", "personal"], 9, ["inv_x"], "invite")

    rows = log.recent()
    assert len(rows) <= 4
    newest = rows[0]
    assert newest["visitor"] == "visitor5"[:8]
    assert newest["open_tiers"] == ["personal", "pro"]
    assert newest["solved"] == 9 and newest["invitations"] == ["inv_x"]


def test_the_question_log_records_searches_and_clears(db):
    from app.db.sql_questions import SqlQuestionLog

    log = SqlQuestionLog()
    log.record("What do you do?", state="answered", visitor_id="v1", level_ids=["pro"])
    log.record("Favourite food?", state="unknown", visitor_id="v2")
    log.record("What do you do?", state="answered", visitor_id="v3")

    assert len(log.all()) == 3
    assert [r.question for r in log.search(status="unanswered")] == ["Favourite food?"]
    stats = log.stats()
    assert stats["total"] == 3 and stats["unanswered"] == 1
    assert stats["most_asked"][0]["count"] == 2
    assert "v1" not in json.dumps(db.fetchall("SELECT visitor FROM visitor_questions"))

    log.clear()
    assert log.all() == []


# ------------------------------------------------------------------- AI ---


def test_the_api_key_is_never_stored(db):
    from app.db.sql_ai import SqlAIConfigStore

    store = SqlAIConfigStore()
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        store.update(api_key="sk-test-0123456789abcdef")
    resolved = store.update(provider="local", model="gpt-4o-mini")
    assert resolved.provider == "local"
    assert SqlAIConfigStore().resolve().provider == "local"
    columns = json.dumps(db.fetchone("SELECT * FROM ai_settings WHERE id = 1"))
    assert "api_key" not in columns and "sk-" not in columns


def test_provider_keys_from_the_environment_are_never_written(db, monkeypatch):
    from app.config import settings
    from app.db.sql_ai import SqlAIConfigStore
    from app.services import ai_config

    keys = {
        "openai_api_key": "sk-env-openai-0000000000000000",
        "anthropic_api_key": "sk-ant-env-000000000000000000",
        "gemini_api_key": "AIzaENV00000000000000000000000",
        "openai_compatible_api_key": "gsk_ENV000000000000000000000",
    }
    for name, value in keys.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(settings, "openai_compatible_base_url", "http://env.example/v1")
    monkeypatch.setattr(ai_config, "local_embeddings_installed", lambda: True)

    store = SqlAIConfigStore()
    resolved = store.update(
        provider="anthropic", embedding_provider="gemini",
        anthropic_model="claude-haiku-5-5", gemini_model="gemini-3.8-flash",
        gemini_embedding_model="gemini-embedding-001", compatible_model="llama3",
        compatible_embedding_model="nomic-embed-text",
    )
    assert resolved.effective_provider == "anthropic"
    assert resolved.effective_embedding_provider == "gemini"
    # The new choices survive a fresh store (they are in the table).
    again = SqlAIConfigStore().resolve()
    assert (again.anthropic_model, again.gemini_model, again.gemini_embedding_model,
            again.compatible_model, again.compatible_embedding_model) == (
        "claude-haiku-5-5", "gemini-3.8-flash", "gemini-embedding-001", "llama3",
        "nomic-embed-text")
    assert again.anthropic_api_key == keys["anthropic_api_key"]  # from the environment

    stored = json.dumps(db.fetchall("SELECT * FROM ai_settings"))
    assert not any(value in stored for value in keys.values())
    assert "env.example" not in stored
    with pytest.raises(ValueError, match="never stored"):
        store.update(api_key="sk-console-0000000000000000")


# --------------------------------------------------------- import/export ---


def _json_site(root: Path) -> dict:
    """A portfolio in JSON files, written by the file stores themselves."""
    from app.portfolio.invitations import InvitationStore
    from app.portfolio.store import PortfolioStore
    from app.portfolio.visitors import VisitorLog
    from app.services.questions import QuestionLog
    from app.services.registry import DocumentRegistry

    portfolio, uploads = root / "portfolio", root / "uploads"
    PortfolioStore(directory=portfolio).save(config_with_tiers())
    invitations = InvitationStore(portfolio)
    kept = invitations.create("Friends", ["inner"])
    gone = invitations.create("Old", ["inner"])
    registry = DocumentRegistry(upload_dir=uploads)
    registry.add("d1", "cv.md", "d1.md", 10, 2, level_id="pro")
    registry.add("d2", "note.md", "d2.md", 10, 1, level_id="inner",
                 invitation_id=kept.invitation.id)
    registry.add("d3", "orphan.md", "d3.md", 10, 1, level_id="inner",
                 invitation_id=gone.invitation.id)
    registry.update("d1", source="content", content_hash="h1")
    invitations.delete(gone.invitation.id)  # d3 now points at nothing
    VisitorLog(portfolio).record("abcdef123456", ["pro"], 1, [], "answer")
    QuestionLog(directory=portfolio).record("Hi?", state="answered", visitor_id="v")
    (portfolio / "ai.json").write_text(
        json.dumps({"provider": "openai", "api_key": "sk-should-not-move-0123", "model": "m",
                    "embedding_provider": "gemini", "anthropic_model": "claude-haiku-5-5",
                    "anthropic_api_key": "sk-ant-should-not-move-0123"}),
        encoding="utf-8",
    )
    return {"code": kept.code, "invitation_id": kept.invitation.id}


def _digest(folder: Path) -> dict[str, str]:
    return {
        str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*")) if p.is_file()
    }


def test_import_fills_an_empty_database_and_leaves_the_files_alone(db, tmp_path):
    from app.db.sql_ai import SqlAIConfigStore
    from app.db.sql_documents import SqlDocumentRegistry
    from app.db.sql_invitations import SqlInvitationStore
    from app.db.sql_portfolio import SqlPortfolioStore
    from app.db.sql_questions import SqlQuestionLog
    from app.db.sql_visitors import SqlVisitorLog
    from app.db.transfer import Sources, apply_import, backup_sources, plan_import

    source = tmp_path / "data"
    made = _json_site(source)
    before = _digest(source)
    sources = Sources(source / "portfolio", source / "uploads")

    plan = plan_import(sources)
    assert plan.summary()["documents"] == 2
    assert any("orphan.md" in item for item in plan.skipped)
    assert any("API key" in note for note in plan.notes)

    backup = backup_sources(sources, tmp_path)
    apply_import(db, plan)

    assert _digest(source) == before
    assert (backup / "portfolio.json").exists() and (backup / "registry.json").exists()

    assert SqlPortfolioStore().load().model_dump() == config_with_tiers().model_dump()
    assert SqlInvitationStore().find_by_code(made["code"]).id == made["invitation_id"]
    documents = {d["id"]: d for d in SqlDocumentRegistry().list_documents()}
    assert set(documents) == {"d1", "d2"}
    assert documents["d2"]["invitation_id"] == made["invitation_id"]
    assert documents["d1"]["content_hash"] == "h1"
    assert len(SqlVisitorLog().recent()) == 1
    assert [r.question for r in SqlQuestionLog().all()] == ["Hi?"]
    ai = SqlAIConfigStore().resolve()
    assert ai.provider == "openai" and ai.model == "m"
    assert ai.embedding_provider == "gemini" and ai.anthropic_model == "claude-haiku-5-5"
    assert "should-not-move" not in json.dumps(db.fetchall("SELECT * FROM ai_settings"))


def test_import_refuses_a_database_that_has_data(db, tmp_path):
    from app.db.sql_portfolio import SqlPortfolioStore
    from app.db.transfer import Sources, TransferError, apply_import, plan_import

    SqlPortfolioStore().save(PortfolioConfig())
    before = db.fetchone("SELECT updated_at FROM site WHERE id = 1")
    source = tmp_path / "data"
    _json_site(source)
    plan = plan_import(Sources(source / "portfolio", source / "uploads"))
    with pytest.raises(TransferError, match="already has"):
        apply_import(db, plan)
    assert db.fetchone("SELECT updated_at FROM site WHERE id = 1") == before
    assert db.fetchone("SELECT COUNT(*) AS n FROM invitations")["n"] == 0


def test_a_failed_import_changes_nothing(db, tmp_path, monkeypatch):
    from app.db import transfer
    from app.db.transfer import Sources, apply_import, database_is_empty, plan_import

    source = tmp_path / "data"
    _json_site(source)
    plan = plan_import(Sources(source / "portfolio", source / "uploads"))

    def explode(*_):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(transfer, "insert_question", explode)
    with pytest.raises(RuntimeError):
        apply_import(db, plan)
    assert database_is_empty(db)


def test_export_writes_files_the_file_stores_read(db, tmp_path):
    from app.db.transfer import Sources, TransferError, apply_import, export, plan_import
    from app.portfolio.invitations import InvitationStore
    from app.portfolio.store import PortfolioStore
    from app.services.registry import DocumentRegistry

    source = tmp_path / "data"
    made = _json_site(source)
    apply_import(db, plan_import(Sources(source / "portfolio", source / "uploads")))

    out = tmp_path / "export"
    counts = export(db, out)
    assert counts["documents"] == 2 and counts["invitations"] == 1

    config = PortfolioStore(directory=out / "portfolio").load()
    assert config.model_dump() == config_with_tiers().model_dump()
    assert InvitationStore(out / "portfolio").find_by_code(made["code"]) is not None
    assert {d["id"] for d in DocumentRegistry(upload_dir=out / "uploads").list_documents()} == {"d1", "d2"}

    with pytest.raises(TransferError, match="isn't empty"):
        export(db, out)


def test_the_command_line_dry_run_writes_nothing(db, tmp_path, capsys):
    from app.db.__main__ import main
    from app.db.transfer import database_is_empty

    source = tmp_path / "data"
    _json_site(source)
    main(["import", "--from", str(source)])
    assert "Dry run" in capsys.readouterr().out
    assert database_is_empty(db)
    assert not list(source.glob("import-backup-*"))

    main(["import", "--from", str(source), "--apply"])
    assert not database_is_empty(db)
    assert list(source.glob("import-backup-*"))
    with pytest.raises(SystemExit):
        main(["import", "--from", str(source), "--apply"])


# ---------------------------------------------------------------- health ---


def test_health_reports_the_database_and_live_never_touches_it(monkeypatch):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from app.main import app

    database.reset("postgresql://user:pw@127.0.0.1:1/none")
    monkeypatch.setattr(database.get_database(), "timeout", 1.0)
    try:
        client = TestClient(app)
        assert client.get("/api/v1/live").status_code == 200
        health = client.get("/api/v1/health")
        assert health.status_code == 503
        assert health.json()["storage"] == "database"
        assert "database" in health.json()["problems"][0]
        assert "pw" not in health.text
    finally:
        database.reset("")


def test_requests_that_need_the_database_get_a_503_not_a_500(monkeypatch):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from app.api import routes
    from app.db.sql_invitations import SqlInvitationStore
    from app.main import app

    database.reset("postgresql://user:pw@127.0.0.1:1/none")
    monkeypatch.setattr(database.get_database(), "timeout", 1.0)
    monkeypatch.setattr(routes, "invitation_store", SqlInvitationStore())
    routes.limiter.reset()  # earlier tests may have used up this minute
    try:
        response = TestClient(app).post(
            "/api/v1/invitations/redeem", json={"code": "A" * 39}
        )
        assert response.status_code == 503
        assert "pw" not in response.text and "127.0.0.1" not in response.text
    finally:
        database.reset("")
        routes.limiter.reset()


def test_timestamps_are_plain_integers(db):
    from app.db.sql_visitors import SqlVisitorLog

    SqlVisitorLog().record("v1", [], 0, [], "answer")
    row = db.fetchone("SELECT first_seen, last_seen FROM visitors")
    assert abs(int(row["last_seen"]) - time.time()) < 60
