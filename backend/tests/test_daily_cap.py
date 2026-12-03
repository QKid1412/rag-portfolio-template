"""The site-wide daily ceiling on visitor-triggered AI calls.

The rule: a paid provider is used for at most AI_DAILY_LIMIT visitor calls per
UTC day; after that visitors get the local processor, and the owner is told
once. The RAG side of it (strong evidence still answered, weak evidence never
quoted) is in test_rag_quality.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.llm import factory  # noqa: E402
from app.llm.base import Verdict  # noqa: E402
from app.llm.daily_cap import DailyCap  # noqa: E402
from app.portfolio import challenges  # noqa: E402
from app.portfolio.models import Challenge, Level, PortfolioConfig, UnlockRule  # noqa: E402
from app.portfolio.progress import Progress  # noqa: E402

DAY = 86_400


class Clock:
    def __init__(self, now=1_700_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def test_the_cap_allows_exactly_the_limit_then_refuses():
    cap = DailyCap(lambda: 2, Clock())
    assert [cap.try_spend() for _ in range(3)] == [True, True, False]
    assert cap.used_today() == 2


def test_the_allowance_comes_back_the_next_utc_day():
    clock = Clock()
    cap = DailyCap(lambda: 1, clock)
    assert cap.try_spend() and not cap.try_spend()
    clock.now += DAY
    assert cap.try_spend()
    assert cap.used_today() == 1


def test_a_limit_of_zero_means_no_cap():
    cap = DailyCap(lambda: 0, Clock())
    assert all(cap.try_spend() for _ in range(1000))


def test_a_lowered_setting_applies_without_a_restart():
    limit = {"value": 10}
    cap = DailyCap(lambda: limit["value"], Clock())
    for _ in range(3):
        cap.try_spend()
    limit["value"] = 3
    assert not cap.try_spend()


class Paid:
    name = "openai"

    def __init__(self):
        self.graded = 0

    def evaluate_answer(self, question, expected, given):
        self.graded += 1
        return Verdict(correct=True, feedback="Model says yes.")


@pytest.fixture
def cap_of_one(monkeypatch):
    monkeypatch.setattr(factory.settings, "ai_daily_limit", 1)
    monkeypatch.setattr(factory, "_cap_reported_on", "")
    factory.daily_cap.reset()
    factory.clear_provider_error()
    yield
    factory.daily_cap.reset()
    factory.clear_provider_error()


def test_a_paid_provider_is_swapped_for_the_local_one_past_the_cap(cap_of_one):
    paid = Paid()
    assert factory.for_visitor(paid) is paid
    fallback = factory.for_visitor(paid)
    assert fallback.name == "local"


def test_the_local_provider_never_uses_the_allowance(cap_of_one):
    local = factory._build_local_provider()
    for _ in range(5):
        assert factory.for_visitor(local) is local
    assert factory.daily_cap.used_today() == 0


def test_the_owner_is_told_once_when_the_cap_is_reached(cap_of_one, monkeypatch):
    reports = []
    monkeypatch.setattr(factory, "record_provider_error", lambda where, exc: reports.append(where))
    paid = Paid()
    for _ in range(4):
        factory.for_visitor(paid)
    assert reports == ["daily AI limit"]


def _grading_setup(challenge_type, expected):
    level = Level(
        id="open", name="Open", order=1, visibility="public",
        unlock=UnlockRule(type="always"),
        challenges=[
            Challenge(id="a", type=challenge_type, prompt="What do they build?", expected=expected),
            Challenge(id="b", type=challenge_type, prompt="And then?", expected=expected),
        ],
    )
    return PortfolioConfig(levels=[level])


def test_open_answer_grading_falls_back_to_local_past_the_cap(cap_of_one, monkeypatch):
    paid = Paid()
    monkeypatch.setattr(challenges, "get_provider", lambda: paid)
    local_calls = []

    class LocalStub:
        name = "local"

        def evaluate_answer(self, question, expected, given):
            local_calls.append(given)
            return Verdict(correct=False, feedback="Local says no.")

    monkeypatch.setattr(factory, "_build_local_provider", LocalStub)
    monkeypatch.setattr(factory, "_local_fallback", None)
    cfg = _grading_setup("free_text", "backend services")

    challenges.grade(cfg, Progress(), "open", "a", "services for the backend")
    result = challenges.grade(cfg, Progress(), "open", "b", "services for the backend")
    assert paid.graded == 1
    assert local_calls == ["services for the backend"]
    assert result.verdict.feedback.startswith("Local says no.")


def test_questions_graded_without_a_model_do_not_use_the_cap(cap_of_one, monkeypatch):
    monkeypatch.setattr(challenges, "get_provider", lambda: Paid())
    cfg = _grading_setup("yes_no", "yes")
    for _ in range(3):
        challenges.grade(cfg, Progress(), "open", "a", "yes")
    assert factory.daily_cap.used_today() == 0
