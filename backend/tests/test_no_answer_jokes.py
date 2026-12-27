"""When the portfolio has no answer: say so, in the visitor's language, then a
joke — unless the visitor sounds upset, who gets a kind line instead.

Only the "unknown" reply changes. An answered question and a locked one
("that's in a part you haven't opened") never get a joke.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.portfolio import jokes  # noqa: E402
from app.portfolio.jokes import (  # noqa: E402
    DEFAULT_JOKES_EN,
    DEFAULT_JOKES_ZH,
    JOKE_INTRO,
    KIND_LINE,
    NO_ANSWER,
    language,
    no_answer_message,
    pick_joke,
    sounds_upset,
)
from test_productization import _ask_gated, _hit, gated_config  # noqa: E402

# ------------------------------------------------------------- the rules ---


def test_the_reply_follows_the_visitors_language():
    assert language("What's your favourite food?") == "en"
    assert language("你最喜欢吃什么？") == "zh"
    assert language("你喜欢 Python 吗") == "zh"
    assert NO_ANSWER["zh"] in no_answer_message("你的 MBTI 是什么？", jokes_enabled=False)
    assert NO_ANSWER["en"] in no_answer_message("What's your MBTI?", jokes_enabled=False)


def test_a_joke_comes_from_the_visitors_language():
    rng = random.Random(0)
    for _ in range(20):
        assert no_answer_message("Favourite colour?", rng=rng).split(JOKE_INTRO["en"])[1] in DEFAULT_JOKES_EN
        assert no_answer_message("最喜欢的颜色？", rng=rng).split(JOKE_INTRO["zh"])[1] in DEFAULT_JOKES_ZH


def test_the_owners_jokes_replace_the_built_in_ones_in_their_language():
    own = ["My own pun.", "我自己的冷笑话。"]
    assert pick_joke(own, "en") == "My own pun."
    assert pick_joke(own, "zh") == "我自己的冷笑话。"
    # Only English ones written: a Chinese question still gets a built-in Chinese joke.
    assert pick_joke(["Only English."], "zh") in DEFAULT_JOKES_ZH


def test_jokes_can_be_switched_off():
    assert no_answer_message("Favourite colour?", jokes_enabled=False) == NO_ANSWER["en"]


@pytest.mark.parametrize(
    "question",
    [
        "I'm very frustrated, what should I do?",
        "I feel so lonely",
        "im stressed lol",
        "my dog passed away",
        "I want to die",
        "我最近压力好大",
        "最近好烦",
        "我不想活了",
    ],
)
def test_someone_who_sounds_upset_gets_kindness_not_a_joke(question):
    assert sounds_upset(question)
    reply = no_answer_message(question)
    assert KIND_LINE[language(question)] in reply
    assert JOKE_INTRO[language(question)] not in reply


@pytest.mark.parametrize(
    "question",
    [
        "What are you afraid of?",
        "What makes you sad?",
        "How do you handle stress?",
        "Tell me about the Sadie project",
        "你会焦虑吗？",
        "你喜欢 sad songs 吗",
    ],
)
def test_a_question_about_the_owners_feelings_still_gets_its_joke(question):
    assert not sounds_upset(question)


def test_the_built_in_jokes_are_short_and_cover_both_languages():
    assert len(DEFAULT_JOKES_EN) >= 15 and len(DEFAULT_JOKES_ZH) >= 15
    assert all(language(joke) == "en" for joke in DEFAULT_JOKES_EN)
    assert all(language(joke) == "zh" for joke in DEFAULT_JOKES_ZH)
    assert all(len(joke) <= 400 for joke in jokes.DEFAULT_JOKES)


# ------------------------------------------------------ through the query ---


def test_an_unanswerable_question_gets_a_joke():
    reply = _ask_gated("What's your favourite food?", [_hit("Loosely related.", "locked-doc", 0.22)])
    assert reply.state == "unknown"
    assert NO_ANSWER["en"] in reply.answer
    assert JOKE_INTRO["en"] in reply.answer


def test_a_chinese_question_gets_a_chinese_reply():
    reply = _ask_gated("你最喜欢吃什么？", [_hit("Loosely related.", "locked-doc", 0.22)])
    assert reply.state == "unknown"
    assert NO_ANSWER["zh"] in reply.answer
    assert JOKE_INTRO["zh"] in reply.answer


def test_the_owner_can_turn_the_joke_off():
    config = gated_config()
    config.settings.jokes_enabled = False
    reply = _ask_gated("What's your favourite food?", [_hit("Loosely related.", "locked-doc", 0.22)], config)
    assert reply.answer == NO_ANSWER["en"]


def test_a_locked_reply_never_gets_a_joke():
    reply = _ask_gated("What's deeper?", [_hit("Clearly relevant.", "locked-doc", 0.5)])
    assert reply.state == "locked"
    assert JOKE_INTRO["en"] not in reply.answer


# ------------------------------------------------------- owner settings ---


@pytest.fixture
def client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app.config import settings
    from app.main import app
    from app.portfolio.store import get_store
    from app.security import ADMIN_COOKIE_NAME, create_admin_session

    monkeypatch.setattr(settings, "admin_api_key", "test-admin-key-0123456789")
    store = get_store()
    monkeypatch.setattr(store, "path", tmp_path / "portfolio.json")
    monkeypatch.setattr(store, "_cache", None)
    test_client = TestClient(app)
    test_client.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    return test_client


def test_the_console_sees_the_built_in_jokes_and_saves_its_own(client):
    current = client.get("/api/v1/settings").json()
    assert current["settings"]["jokes_enabled"] is True
    assert current["settings"]["jokes"] == []
    assert set(DEFAULT_JOKES_EN) <= set(current["default_jokes"])

    saved = client.put("/api/v1/settings", json={"jokes": [" Mine. ", "", "  ", "我的。"], "jokes_enabled": False})
    assert saved.status_code == 200
    assert saved.json()["settings"]["jokes"] == ["Mine.", "我的。"]
    assert saved.json()["settings"]["jokes_enabled"] is False
    # Other settings are left as they were.
    assert saved.json()["settings"]["levels_enabled"] == current["settings"]["levels_enabled"]


def test_overlong_or_too_many_jokes_are_refused(client):
    assert client.put("/api/v1/settings", json={"jokes": ["x" * 401]}).status_code == 422
    assert client.put("/api/v1/settings", json={"jokes": ["ha"] * 201}).status_code == 422


def test_only_the_owner_can_change_the_jokes(client):
    client.cookies.clear()
    assert client.put("/api/v1/settings", json={"jokes": ["Not yours."]}).status_code == 401
