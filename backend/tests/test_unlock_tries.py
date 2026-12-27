"""Wrong answers to a tier's questions are limited per day, and short answers
can't be guessed letter by letter."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.llm import visitor_allowance  # noqa: E402
from app.llm.base import Verdict  # noqa: E402
from app.llm.local_provider import LocalProvider  # noqa: E402
from app.portfolio import challenges, tries as tries_module  # noqa: E402
from app.portfolio.grading import grade_answer  # noqa: E402
from app.portfolio.models import Challenge, Level, PortfolioConfig  # noqa: E402
from app.portfolio.progress import Progress  # noqa: E402
from app.portfolio.tries import UnlockTries, tries_note  # noqa: E402
from app.portfolio.wording import localized  # noqa: E402

COLOUR = Challenge(
    id="q", type="short_text", prompt="What's my favourite colour?", expected="blue | 蓝色"
)
BIRTHDAY = Challenge(id="b", type="short_text", prompt="When is my birthday?", expected="March 4, 1991")


def config(**level) -> PortfolioConfig:
    level = {"access": "challenge", "challenges": [COLOUR], "daily_tries": 2, **level}
    return PortfolioConfig(
        levels=[
            Level(id="work", name="Work", access="public"),
            Level(id="life", name="Life | 生活", order=2, **level),
        ]
    )


def attempt(answer, visitor=("203.0.113.1", "visitor-one"), cfg=None, progress=None, lang="en"):
    return challenges.grade(
        cfg or config(), progress or Progress(), "life", "q", answer,
        tries=UnlockTries(*visitor), lang=lang,
    )


def test_a_right_answer_is_refused_once_the_tries_are_used_up():
    assert attempt("red").tries_left == 1
    last = attempt("green")
    assert last.tries_left == 0 and "No tries left today" in last.verdict.feedback
    late = attempt("blue")
    assert late.verdict.correct is False and late.newly_unlocked == []
    assert late.progress.solved == {}
    # Nothing tells it apart from a wrong one.
    assert late.verdict.feedback == attempt("red").verdict.feedback


def test_a_cleared_browser_or_another_network_gets_no_more_tries():
    attempt("red"), attempt("green")
    assert attempt("blue", ("203.0.113.1", "fresh-browser")).verdict.correct is False
    assert attempt("blue", ("198.51.100.7", "visitor-one")).verdict.correct is False
    assert attempt("blue", ("198.51.100.8", "someone-else")).verdict.correct is True


def test_right_and_unjudged_answers_cost_nothing():
    number = Challenge(id="q", type="number", prompt="How many cats?", expected="4")
    cfg = config(challenges=[number])
    assert attempt("no idea", cfg=cfg).tries_left == 2
    assert attempt("4", cfg=cfg).tries_left == 2
    assert attempt("5", cfg=cfg).tries_left == 1


def test_a_grader_that_fails_costs_nothing(monkeypatch):
    class Down:
        name = "openai"

        def evaluate_answer(self, *_):
            return Verdict(correct=False, feedback="down", judged=False)

    monkeypatch.setattr(challenges, "get_provider", Down)
    result = attempt("the shade of the sea")
    assert result.tries_left == 2 and "try again" in result.verdict.feedback


def test_each_tier_has_its_own_tries_and_zero_is_no_limit():
    open_ended = config(daily_tries=0)
    for _ in range(5):
        assert attempt("red", cfg=open_ended).tries_left is None
    attempt("red"), attempt("red")
    other = Level(id="other", name="Other", access="challenge", challenges=[COLOUR])
    assert UnlockTries("203.0.113.1", "visitor-one").left([other]) == {"other": 3}


def test_tries_come_back_the_next_day(monkeypatch):
    attempt("red"), attempt("green")
    now = visitor_allowance.time.time()
    monkeypatch.setattr(tries_module.time, "time", lambda: now + 86_400)
    assert attempt("blue").verdict.correct is True


def test_a_broken_counter_still_counts(monkeypatch):
    class Broken:
        def __getattr__(self, _):
            raise RuntimeError("database down")

    monkeypatch.setattr(tries_module, "get_ledger", Broken)
    attempt("red"), attempt("green")
    assert attempt("blue").verdict.correct is False


@pytest.mark.parametrize("answer", ["blue", "Blue!", "It's blue", "I think it is dark blue", "蓝色", "我猜你最喜欢蓝色"])
def test_the_answer_with_small_talk_around_it_is_right(answer):
    assert grade_answer(COLOUR, answer, LocalProvider()).correct


@pytest.mark.parametrize(
    "answer",
    ["b", "e", "lu", "blueberry", "red", "蓝", "色", "红色", "your favourite colour",
     "red orange yellow green blue purple black white", "红色橙色黄色绿色蓝色紫色", "blue " * 40],
)
def test_guesses_and_scraps_of_the_answer_are_wrong(answer):
    # As close as any two colours can be: the score alone must not pass.
    provider = LocalProvider(embed_fn=lambda texts: [[1.0, 0.0] for _ in texts])
    assert not grade_answer(COLOUR, answer, provider).correct


@pytest.mark.parametrize(
    "answer",
    ["March 4", "4 March", "Mar 4th", "the 4th of March 1991", "3/4", "03-04", "1991-03-04", "3月4日", "3 月 4 号", "1991年3月4日", "It's March 4!", "19910304"],
)
def test_a_birthday_can_be_written_any_way(answer):
    assert grade_answer(BIRTHDAY, answer, LocalProvider()).correct


@pytest.mark.parametrize("answer", ["March", "4", "March 5", "3/5", "March 4, 1990", "1991", "3月", "3/3 3/4 3/5"])
def test_a_wrong_or_half_birthday_is_wrong(answer):
    assert not grade_answer(BIRTHDAY, answer, LocalProvider()).correct


@pytest.mark.parametrize(
    ("answer", "right"),
    [("19910304", True), ("1991-03-04", True), ("March 4", True), ("3月4日", True), ("19910305", False), ("19900304", False)],
)
def test_the_owner_may_write_the_birthday_as_eight_digits(answer, right):
    birthday = BIRTHDAY.model_copy(update={"expected": "19910304"})
    assert grade_answer(birthday, answer, LocalProvider()).correct is right


def test_a_model_never_gets_to_give_the_answer_away():
    class Chatty:
        name = "openai"

        def evaluate_answer(self, *_):
            return Verdict(correct=False, feedback="Think of the sky, it's blue.")

    assert grade_answer(COLOUR, "a warm one", Chatty()).feedback == "Not quite."


def test_replies_follow_the_visitors_language():
    assert attempt("red", lang="zh").verdict.feedback == "不对哦。今天还可以试 1 次。"
    assert "约 2 小时后" in tries_note(0, "zh", now=22 * 3600)
    assert "about 1 hour." in tries_note(0, "en", now=23 * 3600)
    assert tries_note(None, "en") == ""


def test_a_line_in_two_languages_shows_one():
    assert localized("Work | 工作", "zh") == "工作" and localized("工作｜Work", "en") == "Work"
    for text in ("Ada | Engineer", "工作 | 生活", "a | 二 | c", "| 工作", "Work"):
        assert localized(text, "zh") == text


def test_the_page_says_how_many_tries_are_left_and_hides_closed_starters(monkeypatch):
    from fastapi.testclient import TestClient

    from app.api import routes
    from app.main import app

    cfg = config(suggested_questions=["What's my cat called?"])
    monkeypatch.setattr(routes.portfolio_store, "load", lambda: cfg)
    client = TestClient(app)

    def life(state):
        return next(level for level in state["levels"] if level["id"] == "life")

    state = client.get("/api/v1/portfolio/state").json()
    assert life(state)["tries_left"] == 2 and life(state)["suggested_questions"] == []
    assert "What's my cat called?" not in str(state)

    def send(answer):
        return client.post(
            "/api/v1/challenges/attempt",
            json={"level_id": "life", "challenge_id": "q", "answer": answer,
                  "progress_token": state["progress_token"], "lang": "zh"},
        ).json()

    wrong = send("red")
    assert wrong["tries_left"] == 1 and "1 次" in wrong["feedback"]
    right = send("蓝色")
    after = client.get(
        "/api/v1/portfolio/state", headers={"X-Progress-Token": right["progress_token"]}
    ).json()
    assert life(after)["suggested_questions"] == ["What's my cat called?"]
    assert life(after)["tries_left"] is None
