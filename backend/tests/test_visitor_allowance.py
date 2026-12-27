"""The daily AI allowance per visitor.

The rule: one visitor gets at most `ai_visitor_limit` AI answers per UTC day,
however they try to look like someone else, and is told when they run out.
The site keeps answering from the documents.
"""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import db as database  # noqa: E402
from app.api import routes  # noqa: E402
from app.config import settings  # noqa: E402
from app.llm import factory, visitor_allowance  # noqa: E402
from app.llm.base import Answer, Verdict  # noqa: E402
from app.llm.visitor_allowance import UsageLedger, VisitorAllowance, notice  # noqa: E402
from app.portfolio import progress as progress_service  # noqa: E402
from app.portfolio.models import Challenge, Level, PortfolioConfig  # noqa: E402
from app.portfolio.store import PortfolioStore  # noqa: E402
from app.rag import query as query_module  # noqa: E402
from app.security import ADMIN_COOKIE_NAME, create_admin_session  # noqa: E402
from app.services.client_ip import client_address  # noqa: E402

ADMIN_KEY = "test-admin-key-0123456789abcdef"
EDGE = "X-Edge-Client"  # stands for the header the host's proxy sets


class Paid:
    name = "openai"

    def __init__(self):
        self.calls = 0

    def generate_answer(self, question, passages, context=None):
        self.calls += 1
        return Answer(text="Written by the model.", cited=[0])

    def evaluate_answer(self, question, expected, given):
        self.calls += 1
        return Verdict(correct=False, feedback="Not quite.")


# --------------------------------------------------------------- ledger ---


@pytest.fixture(params=["memory", "database"])
def ledger(request, tmp_path):
    if request.param == "memory":
        yield UsageLedger()
        return
    from app.db.sql_ai_usage import SqlUsageLedger

    database.reset(f"sqlite:///{(tmp_path / 'site.db').as_posix()}")
    database.ensure_ready()
    yield SqlUsageLedger()
    database.reset("")


def test_a_holder_gets_exactly_the_limit(ledger):
    assert [ledger.try_spend("2026-12-22", ["a"], 2) for _ in range(3)] == [True, True, False]
    assert ledger.try_spend("2026-12-22", ["b"], 2)


def test_nothing_is_counted_when_any_holder_is_full(ledger):
    assert ledger.try_spend("2026-12-22", ["full"], 1)
    for _ in range(3):
        assert not ledger.try_spend("2026-12-22", ["fresh", "full"], 1)
    assert ledger.try_spend("2026-12-22", ["fresh"], 1)


def test_the_allowance_comes_back_the_next_day(ledger):
    assert ledger.try_spend("2026-12-22", ["a"], 1)
    assert not ledger.try_spend("2026-12-22", ["a"], 1)
    assert ledger.try_spend("2026-12-23", ["a"], 1)


def test_requests_at_the_same_moment_cannot_exceed_the_limit(ledger):
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: ledger.try_spend("2026-12-22", ["a"], 5), range(40)))
    assert results.count(True) == 5


def test_the_database_keeps_counts_over_a_restart_and_drops_old_days(tmp_path):
    from app.db.sql_ai_usage import SqlUsageLedger

    database.reset(f"sqlite:///{(tmp_path / 'site.db').as_posix()}")
    try:
        database.ensure_ready()
        assert SqlUsageLedger().try_spend("2026-12-22", ["a"], 1)
        assert not SqlUsageLedger().try_spend("2026-12-22", ["a"], 1)  # a new process
        assert SqlUsageLedger().try_spend("2026-12-23", ["b"], 1)
        rows = database.require().fetchall("SELECT day, holder FROM ai_usage")
        assert rows == [{"day": "2026-12-23", "holder": "b"}]
    finally:
        database.reset("")


def test_a_failing_database_still_limits(monkeypatch):
    class Broken(UsageLedger):
        def try_spend(self, *_):
            raise RuntimeError("down")

    monkeypatch.setattr(visitor_allowance, "get_ledger", Broken)
    allowance = VisitorAllowance("198.51.100.7", "", 1)
    assert allowance.try_spend()
    assert not allowance.try_spend()


def test_what_is_counted_is_not_an_address_or_a_visitor_id():
    assert VisitorAllowance("198.51.100.7", "visitor-id-1", 5).try_spend()
    stored = "".join(visitor_allowance.memory_ledger._used)
    assert "198.51" not in stored and "visitor-id" not in stored
    first = visitor_allowance._holder("2026-12-22", "address", "198.51.100.7")
    assert first != visitor_allowance._holder("2026-12-23", "address", "198.51.100.7")


# -------------------------------------------------------------- factory ---


def test_a_visitor_past_their_allowance_does_not_use_up_the_site_cap():
    paid = Paid()
    for _ in range(5):
        factory.for_visitor(paid, VisitorAllowance("198.51.100.7", "", 2))
    assert factory.daily_cap.used_today() == 2


def test_the_reason_for_a_refusal_is_kept(monkeypatch):
    monkeypatch.setattr(factory.settings, "ai_daily_limit", 2)
    reasons = []
    for address in ("a", "a", "b", "c"):
        allowance = VisitorAllowance(address, "", 1)
        factory.for_visitor(Paid(), allowance)
        reasons.append(allowance.blocked)
    assert reasons == ["", "visitor", "", "site"]


def test_the_notice_matches_the_language_and_counts_down_to_midnight_utc():
    ten_pm = 1_700_000_000 // 86_400 * 86_400 + 22 * 3600
    assert "about 2 hours" in notice("visitor", "en", ten_pm)
    assert "about 1 hour;" in notice("visitor", "en", ten_pm + 3700)
    assert notice("visitor", "zh", ten_pm).startswith("你今天的 AI 回答额度已用完，约 2 小时后恢复")
    assert notice("site", "zh", ten_pm).startswith("本站")
    assert notice("", "en") == ""


# -------------------------------------------------------------- address ---


def _request(header=None, host="10.0.0.1"):
    return SimpleNamespace(
        headers={EDGE: header} if header else {}, client=SimpleNamespace(host=host)
    )


def test_the_address_comes_from_the_trusted_header(monkeypatch):
    monkeypatch.setattr(settings, "client_ip_header", EDGE)
    assert client_address(_request("198.51.100.7")) == "198.51.100.7"
    assert client_address(_request()) == "10.0.0.1"
    assert client_address(_request("not an address")) == "10.0.0.1"


def test_one_ipv6_network_is_one_visitor(monkeypatch):
    monkeypatch.setattr(settings, "client_ip_header", EDGE)
    first = client_address(_request("2001:db8:1:2:aaaa::1"))
    assert first == client_address(_request("2001:db8:1:2:bbbb::9"))
    assert first != client_address(_request("2001:db8:1:3::1"))
    assert client_address(_request("::ffff:198.51.100.7")) == "198.51.100.7"


def test_render_uses_the_header_its_edge_sets(monkeypatch):
    monkeypatch.setattr(settings, "client_ip_header", "")
    monkeypatch.setattr(settings, "render_external_url", "https://site.onrender.com")
    assert settings.client_ip_header_name == "CF-Connecting-IP"
    monkeypatch.setattr(settings, "client_ip_header", "none")
    assert settings.client_ip_header_name == ""
    monkeypatch.setattr(settings, "client_ip_header", "")
    monkeypatch.setattr(settings, "render_external_url", "")
    assert settings.client_ip_header_name == ""


# ------------------------------------------------------------- over HTTP ---


@pytest.fixture
def site(monkeypatch, tmp_path):
    """The real endpoints and answer flow; only search and the model are fake."""
    monkeypatch.setattr(settings, "admin_api_key", ADMIN_KEY)
    monkeypatch.setattr(settings, "log_visitor_questions", False)
    monkeypatch.setattr(settings, "client_ip_header", EDGE)
    store = PortfolioStore(tmp_path)
    store.save(
        PortfolioConfig(
            levels=[
                Level(id="open", name="Open", order=1, access="public"),
                Level(
                    id="more", name="More", order=2, access="challenge", require_all=True,
                    challenges=[Challenge(id="q", type="free_text", prompt="Why?", expected="x")],
                ),
            ]
        )
    )
    record = {"id": "d1", "filename": "work.md", "level_id": "open", "status": "ready"}
    registry = SimpleNamespace(reload=lambda: None, list_documents=lambda: [record])
    monkeypatch.setattr(routes, "portfolio_store", store)
    monkeypatch.setattr(factory, "load_config", store.load)
    monkeypatch.setattr(routes.ingestion_service, "registry", registry)
    monkeypatch.setattr(routes.ingestion_service, "documents_by_id", lambda: {"d1": record})
    hit = {
        "id": "d1:0", "document_id": "d1", "filename": "work.md", "score": 0.8,
        "text": "I built a payments ledger in Python.", "chunk_index": 0,
    }
    monkeypatch.setattr(
        routes.rag_service, "vector_store",
        SimpleNamespace(query=lambda *a, **k: [dict(hit)], count=lambda: 1),
    )
    paid = Paid()
    monkeypatch.setattr(query_module, "get_provider", lambda: paid)
    from app.portfolio import challenges

    monkeypatch.setattr(challenges, "get_provider", lambda: paid)
    routes.limiter.reset()
    from app.main import app

    yield SimpleNamespace(
        paid=paid,
        visitor=TestClient(app, headers={EDGE: "198.51.100.7"}),
        owner=TestClient(app, headers={EDGE: "198.51.100.7", "X-API-Key": ADMIN_KEY}),
    )
    routes.limiter.reset()


def _limit(site, value):
    response = site.owner.put("/api/v1/settings", json={"ai_visitor_limit": value})
    assert response.status_code == 200, response.text
    assert response.json()["settings"]["ai_visitor_limit"] == value


def _site_limit(site, value):
    response = site.owner.put("/api/v1/settings", json={"ai_site_limit": value})
    assert response.status_code == 200, response.text
    return response.json()


def _ask(site, question="What did you build in Python?", headers=None, token=None, **extra):
    response = site.visitor.post(
        "/api/v1/query",
        json={"question": question, "progress_token": token, **extra},
        headers=headers or {},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_past_the_limit_the_answer_is_quoted_and_says_so(site):
    _limit(site, 2)
    first = [_ask(site) for _ in range(2)]
    assert all(r["provider"] == "openai" and r["notice"] == "" for r in first)
    past = _ask(site)
    assert past["provider"] == "local"
    assert past["state"] == "answered"
    assert "payments ledger" in past["answer"]
    assert past["notice"].startswith("You've used today's AI answers")
    assert "额度已用完" in _ask(site, "你用 Python 做过什么？")["notice"]
    assert site.paid.calls == 2


def test_a_made_up_address_or_a_cleared_browser_does_not_help(site):
    _limit(site, 1)
    _ask(site, token=progress_service.encode(progress_service.Progress()))
    for n in range(4):
        result = _ask(
            site,
            headers={"X-Forwarded-For": f"203.0.113.{n}"},
            token=progress_service.encode(progress_service.Progress()),  # a new visitor id
        )
        assert result["provider"] == "local"
    assert site.paid.calls == 1


def test_moving_to_another_network_does_not_help(site):
    _limit(site, 1)
    token = progress_service.encode(progress_service.Progress())
    assert _ask(site, token=token)["provider"] == "openai"
    assert _ask(site, token=token, headers={EDGE: "192.0.2.1"})["provider"] == "local"


def test_other_visitors_are_not_affected(site):
    _limit(site, 1)
    _ask(site)
    assert _ask(site)["provider"] == "local"
    assert _ask(site, headers={EDGE: "192.0.2.1"})["provider"] == "openai"


def test_the_limit_can_be_raised_or_switched_off_without_a_restart(site):
    _limit(site, 1)
    _ask(site)
    assert _ask(site)["provider"] == "local"
    _limit(site, 2)
    assert _ask(site)["provider"] == "openai"
    assert _ask(site)["provider"] == "local"
    _limit(site, 0)
    assert _ask(site)["provider"] == "openai"


def test_only_ai_answers_count(site):
    _limit(site, 1)
    for question in ("hi", "hello"):
        assert _ask(site, question)["notice"] == ""
    assert _ask(site)["provider"] == "openai"


def test_grading_an_open_question_uses_the_same_allowance(site):
    _limit(site, 1)
    attempt = {"level_id": "more", "challenge_id": "q", "answer": "because"}
    for _ in range(3):
        assert site.visitor.post("/api/v1/challenges/attempt", json=attempt).status_code == 200
    assert site.paid.calls == 1
    assert _ask(site)["provider"] == "local"


def test_only_the_signed_in_owners_preview_is_exempt(site):
    _limit(site, 1)
    _ask(site)
    assert _ask(site, preview=True)["provider"] == "local"  # a visitor claiming it
    site.visitor.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    assert _ask(site, preview=True)["provider"] == "openai"
    assert _ask(site)["provider"] == "local"  # signed in, but on the real page


# ------------------------------------------- all visitors together, over HTTP ---


def test_many_addresses_together_get_no_more_than_the_site_limit(site):
    _site_limit(site, 3)
    results = [_ask(site, headers={EDGE: f"192.0.2.{n}"}) for n in range(1, 9)]
    assert [r["provider"] for r in results] == ["openai"] * 3 + ["local"] * 5
    assert results[-1]["notice"].startswith("This site's AI answers for today are used up")
    assert "payments ledger" in results[-1]["answer"]
    assert site.paid.calls == 3


def test_the_site_limit_is_100_until_the_owner_changes_it(site):
    saved = site.owner.get("/api/v1/settings").json()
    assert saved["settings"]["ai_site_limit"] == 100
    assert factory.daily_cap.limit == 100


def test_the_site_limit_can_be_raised_during_the_day(site):
    _site_limit(site, 1)
    _ask(site)
    assert _ask(site)["provider"] == "local"
    assert _site_limit(site, 2)["ai_site_used"] == 1
    assert _ask(site)["provider"] == "openai"
    assert _ask(site)["provider"] == "local"


@pytest.mark.parametrize(
    "chosen, ceiling, applies",
    [(100, 300, 100), (500, 300, 300), (0, 300, 300), (100, 0, 100), (0, 0, 0)],
)
def test_the_console_cannot_go_past_the_servers_ceiling(site, monkeypatch, chosen, ceiling, applies):
    monkeypatch.setattr(settings, "ai_daily_limit", ceiling)
    assert _site_limit(site, chosen)["ai_site_ceiling"] == ceiling
    assert factory.daily_cap.limit == applies


@pytest.mark.parametrize("value", [-1, 10_001, "many", 1.5])
def test_a_senseless_site_limit_is_refused(site, value):
    assert site.owner.put("/api/v1/settings", json={"ai_site_limit": value}).status_code == 422


def test_only_the_owner_can_change_the_site_limit(site):
    assert site.visitor.put("/api/v1/settings", json={"ai_site_limit": 9}).status_code == 401


@pytest.mark.parametrize("value", [-1, 1001, "many"])
def test_a_senseless_limit_is_refused(site, value):
    assert site.owner.put("/api/v1/settings", json={"ai_visitor_limit": value}).status_code == 422


def test_only_the_owner_can_change_the_limit(site):
    response = site.visitor.put("/api/v1/settings", json={"ai_visitor_limit": 1000})
    assert response.status_code == 401


def test_saving_another_setting_leaves_the_limit_alone(site):
    _limit(site, 7)
    response = site.owner.put("/api/v1/settings", json={"show_sources": False})
    assert response.json()["settings"]["ai_visitor_limit"] == 7


def test_the_sign_in_limit_cannot_be_dodged_with_a_made_up_address(site):
    codes = [
        site.visitor.post(
            "/api/v1/admin/session",
            json={"api_key": f"guess-{n}"},
            headers={"X-Forwarded-For": f"203.0.113.{n}"},
        ).status_code
        for n in range(12)
    ]
    assert codes == [401] * 10 + [429] * 2
