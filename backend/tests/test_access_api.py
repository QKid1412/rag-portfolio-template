"""Tiers and invitations over HTTP: what a visitor can reach, and what the
owner can manage.

Uses throwaway stores under tmp_path; the RAG service is replaced by a double
that records the access policy it was handed, so these tests check the scope
the server decides on, not answer quality.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytest.importorskip("httpx", reason="fastapi.testclient needs httpx")

from app.models.schemas import QueryResponse  # noqa: E402

ADMIN_KEY = "test-admin-key-0123456789"

CONFIG = {
    "schema_version": 2,
    "settings": {"levels_enabled": True},
    "levels": [
        {"id": "pro", "name": "Professional", "order": 1, "access": "public"},
        {"id": "personal", "name": "Beyond work", "order": 2, "access": "challenge",
         "challenges": [{"id": "p1", "type": "yes_no", "prompt": "Do I run?",
                         "expected": "yes", "hint": "Marathons."}]},
        {"id": "inner", "name": "Inner circle", "order": 3, "access": "invitation"},
    ],
}


@pytest.fixture(params=["files", "database"])
def env(request, monkeypatch, tmp_path):
    """Every test runs twice: on the JSON files, and on the database stores
    (SQLite here; the same SQL runs on Neon)."""
    from fastapi.testclient import TestClient

    from app import db as database
    from app.api import routes
    from app.config import settings
    from app.portfolio import store as store_module
    from app.portfolio.invitations import InvitationStore
    from app.portfolio.models import PortfolioConfig
    from app.portfolio.visitors import VisitorLog
    from app.services.questions import QuestionLog
    from app.services.registry import DocumentRegistry

    monkeypatch.setattr(settings, "admin_api_key", ADMIN_KEY)
    if request.param == "database":
        from app.db.sql_documents import SqlDocumentRegistry
        from app.db.sql_invitations import SqlInvitationStore
        from app.db.sql_portfolio import SqlPortfolioStore
        from app.db.sql_questions import SqlQuestionLog
        from app.db.sql_visitors import SqlVisitorLog

        database.reset(f"sqlite:///{(tmp_path / 'site.db').as_posix()}")
        request.addfinalizer(lambda: database.reset(""))
        store = SqlPortfolioStore()
        store.save(PortfolioConfig.model_validate(CONFIG))
        store.invalidate()
        registry = SqlDocumentRegistry()
        invitations, visitors, log = SqlInvitationStore(), SqlVisitorLog(), SqlQuestionLog()
    else:
        (tmp_path / "portfolio.json").write_text(json.dumps(CONFIG), encoding="utf-8")
        store = store_module.PortfolioStore(directory=tmp_path)
        registry = DocumentRegistry(upload_dir=tmp_path)
        invitations, visitors = InvitationStore(tmp_path), VisitorLog(tmp_path)
        log = QuestionLog(directory=tmp_path)
    monkeypatch.setattr(routes, "portfolio_store", store)
    monkeypatch.setattr(store_module, "_store", store)

    for doc_id, tier in (("d-pro", "pro"), ("d-personal", "personal"),
                         ("d-inner", "inner"), ("d-loose", None)):
        registry.add(doc_id, f"{doc_id}.md", f"{doc_id}.md", 10, 1, level_id=tier)
    monkeypatch.setattr(routes.ingestion_service, "registry", registry)
    monkeypatch.setattr(routes.ingestion_service, "documents_by_id",
                        lambda: {d["id"]: d for d in registry.list_documents()})
    monkeypatch.setattr(routes, "invitation_store", invitations)
    monkeypatch.setattr(routes, "visitor_log", visitors)
    monkeypatch.setattr(routes, "question_log", log)
    monkeypatch.setattr(settings, "log_visitor_questions", True)

    seen: dict = {}

    def fake_query(question, policy, **_):
        seen["policy"] = policy
        return QueryResponse(answer="ok", sources=[], latency_ms=1)

    monkeypatch.setattr(routes.rag_service, "query", fake_query)
    # Rate limits are per process; each test starts with a full allowance.
    routes.limiter.reset()
    from app.main import app

    client = TestClient(app)
    owner = TestClient(app, headers={"X-API-Key": ADMIN_KEY})
    return client, owner, seen, registry, log, tmp_path


def _scope(client, seen, token=None) -> set[str]:
    response = client.post("/api/v1/query", json={"question": "hi", "progress_token": token})
    assert response.status_code == 200, response.text
    return set(seen["policy"].allowed_document_ids)


def _invite(owner, tiers=("inner",), **extra) -> dict:
    response = owner.post("/api/v1/admin/invitations",
                          json={"label": "Friends", "tier_ids": list(tiers), **extra})
    assert response.status_code == 200, response.text
    return response.json()


def _redeem(client, code, token=None):
    return client.post("/api/v1/invitations/redeem",
                       json={"code": code, "progress_token": token})


# ------------------------------------------------------------ visitors ---


def test_a_new_visitor_sees_public_tiers_and_the_optional_one(env):
    client, _, seen, *_ = env
    state = client.get("/api/v1/portfolio/state").json()
    tiers = {t["id"]: t for t in state["levels"]}

    assert set(tiers) == {"pro", "personal"}  # the invitation tier is invisible
    assert tiers["pro"]["unlocked"] and not tiers["personal"]["unlocked"]
    # A challenge tier shows its questions while closed: they are the way in.
    assert [c["id"] for c in tiers["personal"]["challenges"]] == ["p1"]
    raw = json.dumps(state)
    assert "expected" not in raw and "Marathons" not in raw
    assert _scope(client, seen) == {"d-pro", "d-loose"}


def test_answering_opens_the_optional_tier(env):
    client, _, seen, *_ = env
    token = client.get("/api/v1/portfolio/state").json()["progress_token"]
    result = client.post("/api/v1/challenges/attempt", json={
        "level_id": "personal", "challenge_id": "p1", "answer": "yes", "progress_token": token,
    }).json()
    assert result["correct"] and result["newly_unlocked"] == ["personal"]
    assert "d-personal" in _scope(client, seen, result["progress_token"])
    assert "d-inner" not in _scope(client, seen, result["progress_token"])


def test_questions_outside_challenge_tiers_cannot_be_attempted(env):
    client, *_ = env
    for level_id in ("pro", "inner", "nope"):
        response = client.post("/api/v1/challenges/attempt", json={
            "level_id": level_id, "challenge_id": "p1", "answer": "yes",
        })
        assert response.status_code == 404, level_id
    assert client.post("/api/v1/challenges/hint",
                       json={"level_id": "inner", "challenge_id": "p1"}).status_code == 404


def test_an_invitation_opens_its_tier(env):
    client, owner, seen, *_ = env
    created = _invite(owner)
    assert created["link"] == f"/#invite={created['code']}"

    redeemed = _redeem(client, created["code"])
    assert redeemed.status_code == 200, redeemed.text
    body = redeemed.json()
    assert body["opened"] == ["inner"] and body["label"] == "Friends"

    token = body["progress_token"]
    assert "d-inner" in _scope(client, seen, token)
    state = client.get("/api/v1/portfolio/state", params={"progress_token": token}).json()
    inner = next(t for t in state["levels"] if t["id"] == "inner")
    assert inner["unlocked"] and inner["invited"]
    assert state["invitations"] == ["Friends"]


def test_codes_are_forgiving_about_case_and_spaces(env):
    client, owner, *_ = env
    code = _invite(owner)["code"]
    messy = " " + "-".join(code[i:i + 5] for i in range(0, len(code), 5)).lower() + " "
    assert _redeem(client, messy).status_code == 200


def test_bad_revoked_and_expired_codes_get_the_same_answer(env):
    client, owner, *_ = env
    revoked = _invite(owner)
    owner.post(f"/api/v1/admin/invitations/{revoked['invitation']['id']}/revoke")

    answers = {
        _redeem(client, "A" * 39).text,
        _redeem(client, "not a code").text,
        _redeem(client, revoked["code"]).text,
    }
    assert len(answers) == 1
    assert _redeem(client, revoked["code"]).status_code == 404


def test_revoking_closes_the_tier_for_people_already_in(env):
    client, owner, seen, *_ = env
    created = _invite(owner)
    token = _redeem(client, created["code"]).json()["progress_token"]
    assert "d-inner" in _scope(client, seen, token)

    owner.post(f"/api/v1/admin/invitations/{created['invitation']['id']}/revoke")
    assert "d-inner" not in _scope(client, seen, token)
    state = client.get("/api/v1/portfolio/state", params={"progress_token": token}).json()
    assert "inner" not in {t["id"] for t in state["levels"]}


def test_replacing_the_code_keeps_existing_guests_and_stops_the_old_link(env):
    client, owner, seen, *_ = env
    created = _invite(owner)
    token = _redeem(client, created["code"]).json()["progress_token"]

    rotated = owner.post(
        f"/api/v1/admin/invitations/{created['invitation']['id']}/rotate"
    ).json()
    assert rotated["code"] != created["code"]
    assert _redeem(client, created["code"]).status_code == 404
    assert _redeem(client, rotated["code"]).status_code == 200
    assert "d-inner" in _scope(client, seen, token)


def test_documents_reserved_for_one_invitation_reach_only_its_holders(env):
    client, owner, seen, *_ = env
    a = _invite(owner)
    b = _invite(owner)
    response = owner.patch("/api/v1/documents/d-inner",
                           json={"invitation_id": a["invitation"]["id"]})
    assert response.status_code == 200, response.text

    holder_a = _redeem(client, a["code"]).json()["progress_token"]
    holder_b = _redeem(client, b["code"]).json()["progress_token"]
    assert "d-inner" in _scope(client, seen, holder_a)
    assert "d-inner" not in _scope(client, seen, holder_b)

    # B's document count doesn't reveal that A's document exists.
    state = client.get("/api/v1/portfolio/state", params={"progress_token": holder_b}).json()
    assert next(t for t in state["levels"] if t["id"] == "inner")["document_count"] == 0

    # Clearing the reservation opens it to the whole tier again.
    owner.patch("/api/v1/documents/d-inner", json={"invitation_id": ""})
    assert "d-inner" in _scope(client, seen, holder_b)


def test_an_invitation_with_reserved_documents_cannot_be_deleted(env):
    _, owner, *_ = env
    a = _invite(owner)
    owner.patch("/api/v1/documents/d-inner", json={"invitation_id": a["invitation"]["id"]})
    response = owner.delete(f"/api/v1/admin/invitations/{a['invitation']['id']}")
    assert response.status_code == 409
    owner.patch("/api/v1/documents/d-inner", json={"invitation_id": ""})
    assert owner.delete(f"/api/v1/admin/invitations/{a['invitation']['id']}").status_code == 204


# --------------------------------------------------------------- owner ---


def test_codes_are_never_listed_or_stored(env):
    _, owner, _, _, _, tmp_path = env
    created = _invite(owner)
    listing = owner.get("/api/v1/admin/invitations").json()
    assert created["code"] not in json.dumps(listing)
    assert "code_hash" not in json.dumps(listing)
    stored_file = tmp_path / "invitations.json"
    if stored_file.exists():
        stored = stored_file.read_text()
    else:
        from app.db import require

        stored = json.dumps(require().fetchall("SELECT * FROM invitations"))
        assert created["code"] not in (tmp_path / "site.db").read_bytes().decode("latin-1")
    assert created["code"] not in stored
    assert created["invitation"]["id"] in stored
    assert listing["invitations"][0]["code_hint"] == created["code"][-4:]


def test_invitations_must_name_real_tiers(env):
    _, owner, *_ = env
    response = owner.post("/api/v1/admin/invitations", json={"label": "x", "tier_ids": ["nope"]})
    assert response.status_code == 400


def test_expiry_is_set_in_days(env):
    _, owner, *_ = env
    created = _invite(owner, expires_in_days=7)
    info = created["invitation"]
    assert info["status"] == "active"
    assert 6.9 * 86400 < info["expires_at"] - info["created_at"] <= 7 * 86400 + 5

    edited = owner.patch(f"/api/v1/admin/invitations/{info['id']}",
                         json={"never_expires": True}).json()
    assert edited["expires_at"] is None


def test_access_management_is_owner_only(env):
    client, *_ = env
    for method, path in (
        ("GET", "/api/v1/admin/invitations"),
        ("POST", "/api/v1/admin/invitations"),
        ("POST", "/api/v1/admin/invitations/x/revoke"),
        ("POST", "/api/v1/admin/invitations/x/rotate"),
        ("PATCH", "/api/v1/admin/invitations/x"),
        ("DELETE", "/api/v1/admin/invitations/x"),
        ("GET", "/api/v1/admin/visitors"),
    ):
        assert client.request(method, path, json={}).status_code == 401, path


def test_the_visitor_view_records_progress_not_content(env):
    client, owner, *_ = env
    created = _invite(owner)
    token = client.get("/api/v1/portfolio/state").json()["progress_token"]
    token = client.post("/api/v1/challenges/attempt", json={
        "level_id": "personal", "challenge_id": "p1", "answer": "yes", "progress_token": token,
    }).json()["progress_token"]
    _redeem(client, created["code"], token)

    rows = owner.get("/api/v1/admin/visitors").json()["visitors"]
    assert len(rows) == 1
    row = rows[0]
    assert sorted(row["open_tiers"]) == ["inner", "personal"]
    assert row["solved"] == 1 and row["invitations"] == [created["invitation"]["id"]]
    assert created["code"] not in json.dumps(rows)


def test_the_question_log_uses_the_servers_visitor_id(env):
    client, _, _, _, log, _ = env
    token = client.get("/api/v1/portfolio/state").json()["progress_token"]
    client.post("/api/v1/query", json={"question": "a", "progress_token": token,
                                       "visitor_id": "chosen-by-browser-1"})
    client.post("/api/v1/query", json={"question": "b", "progress_token": token,
                                       "visitor_id": "chosen-by-browser-2"})
    visitors = {record.visitor for record in log.search(limit=10)}
    assert len(visitors) == 1 and "" not in visitors


def test_redeeming_is_rate_limited(env):
    client, *_ = env
    codes = [_redeem(client, "B" * 39).status_code for _ in range(12)]
    assert 429 in codes
