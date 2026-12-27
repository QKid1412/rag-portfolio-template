"""Limits that hold before, and around, everything the app does.

Each test is a way the site could be abused that once worked: guessing the key
through a header instead of the form, making the server swallow a huge body
without signing in, crashing a request with odd text, or outlasting a daily
limit by restarting the server.
"""

from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytest.importorskip("httpx", reason="fastapi.testclient needs httpx")

from fastapi.testclient import TestClient  # noqa: E402

from app import db as database  # noqa: E402
from app import request_guard  # noqa: E402
from app.config import Settings, settings  # noqa: E402
from app.main import app  # noqa: E402
from app.security import ADMIN_COOKIE_NAME, create_admin_session  # noqa: E402

KEY = "test-admin-key-0123456789"
API = "/api/v1"


@pytest.fixture
def visitor(monkeypatch):
    monkeypatch.setattr(settings, "admin_api_key", KEY)
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def owner(visitor):
    visitor.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    return visitor


# ---------------------------------------------------------- guessing the key ---


@pytest.mark.parametrize("path", ["/settings", "/documents", "/admin/overview"])
def test_guessing_through_the_key_header_runs_out(visitor, path):
    codes = [
        visitor.get(API + path, headers={"X-API-Key": f"guess-{n}"}).status_code for n in range(30)
    ]
    assert codes == [401] * 10 + [429] * 20


def test_the_form_and_the_header_share_one_budget(visitor):
    for n in range(10):
        visitor.get(f"{API}/settings", headers={"X-API-Key": f"guess-{n}"})
    assert visitor.post(f"{API}/admin/session", json={"api_key": KEY}).status_code == 429


def test_the_right_key_and_a_signed_in_owner_never_run_out(visitor):
    for _ in range(30):
        assert visitor.get(f"{API}/settings", headers={"X-API-Key": KEY}).status_code == 200
    for n in range(12):
        visitor.get(f"{API}/settings", headers={"X-API-Key": f"guess-{n}"})
    visitor.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    assert visitor.get(f"{API}/settings").status_code == 200


def test_requests_without_a_key_are_not_guesses(visitor):
    for _ in range(15):
        visitor.get(f"{API}/settings")
    assert visitor.get(f"{API}/settings", headers={"X-API-Key": KEY}).status_code == 200


@pytest.mark.parametrize("cookie", ["²", "1.é", "²²²." + "a" * 64])
def test_text_that_is_not_ascii_is_wrong_not_an_error(visitor, cookie):
    assert visitor.post(f"{API}/admin/session", json={"api_key": "密码"}).status_code == 401
    header = {"X-API-Key": "é".encode("latin-1")}
    assert visitor.get(f"{API}/settings", headers=header).status_code == 401
    cookies = {"Cookie": f"{ADMIN_COOKIE_NAME}={cookie}".encode("utf-8")}
    assert visitor.get(f"{API}/settings", headers=cookies).status_code == 401


def test_the_example_key_opens_nothing_on_a_public_site(monkeypatch):
    example = "change-me-to-a-long-random-string"
    assert Settings(_env_file=None, admin_api_key=example, render_external_url="").active_admin_key
    public = Settings(
        _env_file=None, admin_api_key=example, render_external_url="https://x.onrender.com"
    )
    assert public.active_admin_key == ""
    assert public.cookie_secure  # without ADMIN_COOKIE_SECURE being set


# ------------------------------------------------------ other sites' pages ---


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "same-site"},
    ],
)
def test_no_write_works_from_another_sites_page(owner, headers):
    """Signed in, so a missing check can't hide behind a 401."""
    seen = 0
    for method, path in _api_routes():
        if method in ("GET", "HEAD"):
            continue
        seen += 1
        url = re.sub(r"\{[^}]+\}", "some-id", path)
        assert owner.request(method, url, json={}, headers=headers).status_code == 403, (method, path)
    assert seen > 20


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},
        {"Origin": "http://testserver"},
        {"Origin": "https://www.example.com", "Sec-Fetch-Site": "cross-site"},
    ],
)
def test_our_own_pages_and_allowed_sites_still_work(owner, monkeypatch, headers):
    monkeypatch.setattr(settings, "cors_origins", "https://www.example.com")
    response = owner.post(f"{API}/documents/reorder", json={"ordered_ids": []}, headers=headers)
    assert response.status_code == 200


# -------------------------------------------------------------- body sizes ---


def _sent(chunk: bytes, times: int, counter: list[int]):
    for _ in range(times):
        counter[0] += 1
        yield chunk


def test_a_visitor_cannot_send_a_huge_question(visitor):
    body = b'{"question": "' + b"a" * (600 * 1024) + b'"}'
    response = visitor.post(
        f"{API}/query", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413
    assert "512 KB" in response.json()["detail"]


def test_a_stated_size_that_is_too_big_is_refused_without_reading(visitor):
    import asyncio

    async def app_not_reached(scope, receive, send):
        raise AssertionError("the request went through")

    async def receive():
        raise AssertionError("the body was read")

    sent = []

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": f"{API}/query",
        "headers": [(b"content-length", b"99999999")],
        "client": ("127.0.0.1", 1),
    }
    asyncio.run(request_guard.RequestGuard(app_not_reached)(scope, receive, send))
    assert sent[0]["status"] == 413


def test_a_body_that_does_not_state_its_size_is_cut_off(visitor):
    response = visitor.post(
        f"{API}/query",
        content=_sent(b"a" * 65536, 40, [0]),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_a_full_conversation_still_fits(visitor):
    import json

    turns = [{"role": "user", "content": "长" * 4000}] * 12
    body = {"question": "问" * 2000, "history": turns, "progress_token": "x" * 4096}
    size = len(json.dumps(body))  # every character escaped, the longest form
    assert size < request_guard.PUBLIC_BODY


def test_an_upload_is_refused_before_it_is_received(visitor, monkeypatch):
    from starlette.formparsers import MultiPartParser

    async def parse(self):
        raise AssertionError("the body was read before the sign-in check")

    monkeypatch.setattr(MultiPartParser, "parse", parse)
    for path in ("/documents/upload", "/profile/avatar", "/profile/share", "/setup/import"):
        response = visitor.post(API + path, files={"file": ("a.txt", b"x" * 1000)})
        assert response.status_code == 401


def test_even_the_owner_has_a_limit(owner):
    response = owner.post(
        f"{API}/profile/avatar", files={"file": ("a.png", b"x" * (3 * 1024 * 1024), "image/png")}
    )
    assert response.status_code == 413
    response = owner.post(f"{API}/documents/reorder", json={"ordered_ids": ["x"] * 3000})
    assert response.status_code == 422


def _api_routes():
    """Every route, from the app's own description of itself."""
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            yield method.upper(), path


def test_every_write_is_public_on_purpose_or_needs_sign_in(visitor):
    """A new endpoint must be placed in one group or the other."""
    public = {
        f"{API}/query", f"{API}/query/stream", f"{API}/challenges/attempt", f"{API}/challenges/hint",
        f"{API}/invitations/redeem", f"{API}/admin/session", f"{API}/questions/{{question_id}}/want",
    }
    seen = 0
    for method, path in _api_routes():
        if method in ("GET", "HEAD"):
            continue
        seen += 1
        url = re.sub(r"\{[^}]+\}", "some-id", path)
        assert bool(request_guard.PUBLIC_WRITES.fullmatch(url)) == (path in public), path
        if path not in public:
            assert visitor.request(method, url, json={}).status_code == 401, (method, path)
    assert seen > 20


def test_every_read_is_public_on_purpose_or_needs_sign_in(visitor):
    public = {f"{API}/live", f"{API}/health", f"{API}/portfolio/state", f"{API}/skins"}
    public |= {f"{API}/profile/avatar", f"{API}/profile/share"}
    for method, path in _api_routes():
        if method != "GET" or not path.startswith(API) or path in public:
            continue
        url = re.sub(r"\{[^}]+\}", "some-id", path)
        assert visitor.get(url).status_code == 401, path


def test_all_requests_together_have_a_limit(visitor):
    codes = [visitor.get(f"{API}/{path}").status_code for _ in range(151) for path in ("skins", "settings")]
    assert 429 not in codes[:300] and codes[300:] == [429, 429]
    # The host's health check and the page's own files are never refused.
    assert visitor.get(f"{API}/live").status_code == 200
    assert visitor.get("/static/css/tokens.css").status_code == 200


def test_the_limits_on_single_endpoints_apply(visitor):
    """A library upgrade once made limits like these stop working silently."""
    hint = {"level_id": "none", "challenge_id": "none"}
    codes = [visitor.post(f"{API}/challenges/hint", json=hint).status_code for _ in range(31)]
    assert codes == [404] * 30 + [429]


# ---------------------------------------------------------------- odd input ---


def test_a_blank_question_is_refused_and_control_characters_are_dropped(visitor, monkeypatch):
    from app.api import routes

    assert visitor.post(f"{API}/query", json={"question": "  \u0000 "}).status_code == 422
    asked = []

    def answer(question, **_):
        asked.append(question)
        raise RuntimeError("far enough")

    monkeypatch.setattr(routes.rag_service, "query", answer)
    visitor.post(f"{API}/query", json={"question": "what\u0000 do\nyou do?"})
    assert asked == ["what do\nyou do?"]


def test_the_database_never_sees_a_nul_character(tmp_path):
    database.reset(f"sqlite:///{(tmp_path / 'site.db').as_posix()}")
    try:
        row = database.require().fetchone("SELECT %s AS text, %s AS number", ("a\x00b", 3))
        assert row == {"text": "ab", "number": 3}
    finally:
        database.reset("")


def test_a_small_export_that_unpacks_to_a_lot_is_refused(owner):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Profile.csv", "First Name\n" + "a" * (30 * 1024 * 1024))
    response = owner.post(
        f"{API}/setup/import", files={"linkedin": ("export.zip", packed.getvalue())}
    )
    assert response.status_code == 400
    assert "unpacks" in response.json()["detail"]


# ------------------------------------------------------------------ headers ---


@pytest.mark.parametrize("path", ["/", "/admin/login", f"{API}/skins", "/static/css/tokens.css"])
def test_every_response_carries_the_browser_protections(visitor, path):
    headers = visitor.get(path).headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "SAMEORIGIN"
    assert headers["referrer-policy"]


@pytest.mark.parametrize("path", ["/", "/admin/login"])
def test_only_our_own_scripts_run(visitor, path):
    response = visitor.get(path)
    policy = dict(p.split(" ", 1) for p in response.headers["content-security-policy"].split("; "))
    assert "unsafe-inline" not in policy["script-src"] and "unsafe-eval" not in policy["script-src"]
    inline = re.findall(r"<script(?![^>]*\bsrc=)", response.text)
    assert policy["script-src"].count("sha256-") == len(inline) > 0


def test_refusals_carry_them_too(visitor):
    response = visitor.post(f"{API}/documents/upload", content=b"x")
    assert response.status_code == 401
    assert response.headers["x-content-type-options"] == "nosniff"


# --------------------------------------------------------------- AI spending ---


def test_the_site_cap_survives_a_restart(tmp_path, monkeypatch):
    from app.llm import factory
    from app.llm.daily_cap import DailyCap

    database.reset(f"sqlite:///{(tmp_path / 'site.db').as_posix()}")
    try:
        database.ensure_ready()
        # The one the site really uses, not a copy made for the test.
        monkeypatch.setattr(settings, "ai_daily_limit", 3)
        factory.daily_cap.reset()
        assert [factory.daily_cap.try_spend() for _ in range(2)] == [True, True]
        restarted = DailyCap(lambda: 3, store=factory._usage_store)
        assert restarted.used_today() == 2
        assert [restarted.try_spend() for _ in range(2)] == [True, False]
    finally:
        database.reset("")


def test_a_failing_store_still_caps():
    from app.llm.daily_cap import DailyCap

    class Broken:
        def load(self, day):
            raise RuntimeError("down")

        add = load

    cap = DailyCap(lambda: 2, store=Broken)
    assert [cap.try_spend() for _ in range(3)] == [True, True, False]


def test_ai_calls_have_a_length_and_a_time_limit():
    from app.llm.openai_provider import MAX_OUTPUT_TOKENS, OpenAIProvider

    sent = []

    class Client:
        class chat:  # noqa: N801 - the SDK's shape
            class completions:  # noqa: N801
                @staticmethod
                def create(**kwargs):
                    sent.append(kwargs)
                    raise RuntimeError("far enough")

    for base_url, name in ((None, "max_completion_tokens"), ("https://x.example/v1", "max_tokens")):
        provider = OpenAIProvider("", "m", base_url=base_url, client=Client)
        with pytest.raises(RuntimeError):
            provider.generate_answer("hi", [])
        assert sent[-1][name] == MAX_OUTPUT_TOKENS
    real = OpenAIProvider("sk-made-up-key-for-a-test", "m")
    assert real._client.timeout <= 60 and real._client.max_retries <= 1


# ------------------------------------------------------------ private stays ---


def test_deleting_every_tier_does_not_publish_an_invited_document(tmp_path):
    from app.portfolio.models import PortfolioConfig
    from app.portfolio.progress import Progress
    from app.rag.access import build_policy
    from app.services.registry import DocumentRegistry

    registry = DocumentRegistry(tmp_path)
    registry.add("open", "a.md", "a.md", 1, 1)
    assert build_policy(PortfolioConfig(), registry, Progress(), []).unrestricted
    registry.add("reserved", "b.md", "b.md", 1, 1, level_id="gone", invitation_id="inv-1")
    policy = build_policy(PortfolioConfig(), registry, Progress(), [])
    assert not policy.unrestricted and policy.allowed_document_ids == ["open"]


def test_a_damaged_settings_file_is_kept(tmp_path):
    from app.portfolio.store import PortfolioStore

    store = PortfolioStore(tmp_path)
    store.path.write_text('{"levels": [', encoding="utf-8")
    store.load()
    kept = store.path.with_name(store.path.name + ".unreadable")
    assert kept.read_text(encoding="utf-8") == '{"levels": ['
