"""Route-level checks for the boundaries phase 4 added.

The rest of the suite tests the rules; this tests that the HTTP surface
actually enforces them — that a visitor cannot read the question log however
they ask, and that a forged progress token buys no access at all.

Skipped when the optional test client isn't installed, so the core suite still
runs on a minimal environment.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytest.importorskip("httpx", reason="fastapi.testclient needs httpx")

from fastapi.testclient import TestClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.security import ADMIN_COOKIE_NAME, create_admin_session  # noqa: E402


@pytest.fixture
def client(monkeypatch, tmp_path):
    """A test client whose data directories are throwaway."""
    monkeypatch.setattr(settings, "admin_api_key", "test-admin-key-0123456789")

    from app.api import routes
    from app.services.questions import QuestionLog

    monkeypatch.setattr(routes, "question_log", QuestionLog(directory=tmp_path))

    from app.main import app

    return TestClient(app)


def as_owner(client: TestClient) -> TestClient:
    """Sign the client in the way a browser would, via the session cookie."""
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    return client


# ------------------------------------------------ 24: question-log access ---


def test_an_anonymous_visitor_cannot_read_the_question_log(client):
    response = client.get("/api/v1/admin/questions")
    assert response.status_code == 401


def test_a_wrong_admin_key_cannot_read_the_question_log(client):
    response = client.get(
        "/api/v1/admin/questions", headers={"X-API-Key": "not-the-key"}
    )
    assert response.status_code == 401


def test_an_anonymous_visitor_cannot_erase_the_question_log(client):
    assert client.delete("/api/v1/admin/questions").status_code == 401


def test_the_owner_can_read_the_question_log(client):
    response = as_owner(client).get("/api/v1/admin/questions")
    assert response.status_code == 200
    body = response.json()
    assert "questions" in body and "stats" in body


def test_there_is_no_public_route_that_returns_visitor_questions(client):
    """A visitor's own history lives in their browser, never on the server."""
    from app.main import app

    # A visitor may ask for an answer (POST, no body back); nothing reads.
    readable = [
        route.path
        for route in app.routes
        if getattr(route, "path", "").startswith("/api/v1")
        and "admin" not in getattr(route, "path", "")
        and getattr(route, "methods", set()) != {"POST"}
    ]
    assert not any("question" in path for path in readable)


# ------------------------------------------------- 24: forged progression ---


def test_a_forged_progress_token_grants_no_progress(client):
    response = client.get(
        "/api/v1/portfolio/state",
        params={"progress_token": "eyJzIjp7Im9uZSI6WyJxMSJdfX0.deadbeef"},
    )
    assert response.status_code == 200
    body = response.json()
    # A tampered token degrades to a first visit, never to elevated access.
    assert body["solved_total"] == 0


def test_a_forged_progress_token_does_not_widen_a_query(client, monkeypatch):
    seen = {}

    def fake_query(question, policy, config=None, registry_docs=None, history=None, allowance=None, on_text=None):
        seen["unrestricted"] = policy.unrestricted
        seen["allowed"] = policy.allowed_document_ids
        from app.models.schemas import QueryResponse

        return QueryResponse(answer="ok", sources=[], latency_ms=1)

    from app.api import routes

    monkeypatch.setattr(routes.rag_service, "query", fake_query)

    response = client.post(
        "/api/v1/query",
        json={"question": "anything?", "progress_token": "forged.signature"},
    )
    assert response.status_code == 200
    # Either everything is open (knowledge mode) or the scope came from the
    # server's own resolution — never from the token's claims.
    assert seen["unrestricted"] or isinstance(seen["allowed"], list)


# --------------------------------------------------- 14: no secrets stored ---


def test_the_chat_response_carries_no_key_or_internal_state(client, monkeypatch):
    from app.api import routes
    from app.models.schemas import QueryResponse

    monkeypatch.setattr(
        routes.rag_service,
        "query",
        lambda *a, **k: QueryResponse(answer="hello", sources=[], latency_ms=1),
    )

    body = client.post("/api/v1/query", json={"question": "hi there"}).json()
    assert set(body) <= {
        "answer",
        "notice",
        "sources",
        "latency_ms",
        "provider",
        "state",
        "actions",
        "challenge_level_id",
        "want",
        "related",
    }


# ------------------------------------------- phase 7: owner session + login ---


def test_a_session_cookie_expires_on_the_server(client, monkeypatch):
    from app import security

    cookie = create_admin_session()
    client.cookies.set(ADMIN_COOKIE_NAME, cookie)
    assert client.get("/api/v1/documents").status_code == 200

    later = time.time() + security.ADMIN_SESSION_SECONDS + 60
    monkeypatch.setattr(security.time, "time", lambda: later)
    assert client.get("/api/v1/documents").status_code == 401


@pytest.mark.parametrize(
    "cookie",
    ["", "not-a-session", "1.abc", "9999999999." + "0" * 64, "a" * 64],
)
def test_a_forged_session_cookie_is_refused(client, cookie):
    client.cookies.set(ADMIN_COOKIE_NAME, cookie)
    assert client.get("/api/v1/documents").status_code == 401


def test_a_session_issued_under_another_key_is_refused(client, monkeypatch):
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    monkeypatch.setattr(settings, "admin_api_key", "a-rotated-admin-key-0123456789")
    assert client.get("/api/v1/documents").status_code == 401


def test_guessing_the_admin_key_is_rate_limited(client):
    from app.api.routes import limiter

    limiter.reset()
    try:
        codes = [
            client.post("/api/v1/admin/session", json={"api_key": f"guess-{n}"}).status_code
            for n in range(12)
        ]
    finally:
        limiter.reset()
    assert codes[:10] == [401] * 10
    assert 429 in codes[10:]


# ------------------------------------------------ phase 7: honest health ---


def test_health_is_unavailable_when_nothing_can_embed(client, monkeypatch):
    import importlib.util

    from app.api import routes
    from app.services.ai_config import AIConfig

    real_find_spec = importlib.util.find_spec
    nothing_configured = AIConfig(
        provider="auto", api_key="", model="m", embedding_model="e", use_local_embeddings=False
    )
    monkeypatch.setattr(routes, "resolve_ai_config", lambda: nothing_configured)
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *a: None if name == "sentence_transformers" else real_find_spec(name, *a),
    )
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"
    assert response.json()["problems"]


def test_head_root_stays_up_for_uptime_checks(client):
    assert client.head("/").status_code == 200


# ----------------------------- AI settings can't take a light build offline ---


@pytest.fixture
def light_build(client, monkeypatch, tmp_path):
    """An owner on a server with a key and no local embeddings installed."""
    from app.api import routes
    from app.services import ai_config

    store = ai_config.AIConfigStore(directory=tmp_path / "ai")
    monkeypatch.setattr(ai_config, "_store", store)
    monkeypatch.setattr(routes, "ai_store", store)
    monkeypatch.setattr(ai_config, "local_embeddings_installed", lambda: False)
    monkeypatch.setattr(routes, "local_embeddings_installed", lambda: False)
    monkeypatch.setattr(settings, "openai_api_key", "sk-test-0000000000000000000000")
    monkeypatch.setattr(settings, "use_local_embeddings", False)
    return as_owner(client), store


def test_local_embeddings_are_refused_where_they_are_not_installed(light_build):
    owner, store = light_build
    response = owner.put("/api/v1/ai", json={"provider": "local", "use_local_embeddings": True})
    assert response.status_code == 400
    assert "Local processor only" in response.json()["detail"]
    assert not store.path.exists()  # nothing was saved
    assert owner.get("/api/v1/health").status_code == 200


def test_local_processor_only_is_allowed_and_keeps_search_working(light_build):
    owner, _ = light_build
    response = owner.put("/api/v1/ai", json={"provider": "local", "use_local_embeddings": False})
    assert response.status_code == 200
    body = response.json()
    assert body["effective_provider"] == "local"
    assert body["local_embeddings_available"] is False
    assert owner.get("/api/v1/health").status_code == 200


def test_removing_the_only_key_is_refused_on_a_light_build(light_build, monkeypatch):
    owner, store = light_build
    monkeypatch.setattr(settings, "openai_api_key", "")
    assert owner.put("/api/v1/ai", json={"api_key": "sk-console-00000000000000000000"}).status_code == 200
    response = owner.put("/api/v1/ai", json={"clear_api_key": True})
    assert response.status_code == 400
    assert "needs an API key" in response.json()["detail"]
    assert owner.get("/api/v1/health").status_code == 200


def test_an_install_that_cannot_search_yet_can_still_save(light_build, monkeypatch):
    owner, _ = light_build
    monkeypatch.setattr(settings, "openai_api_key", "")
    response = owner.put("/api/v1/ai", json={"model": "gpt-4o-mini"})
    assert response.status_code == 200
