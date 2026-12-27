"""Calling the owner's partner "husband" when the partner is a she.

A fixed reply, so it is right every time and costs no AI answer.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.llm.base import Answer, GenerationContext  # noqa: E402
from app.llm.prompts import system_prompt  # noqa: E402
from app.models.schemas import SettingsUpdate  # noqa: E402
from app.portfolio.jokes import DEFAULT_JOKES_EN, DEFAULT_JOKES_ZH  # noqa: E402
from app.portfolio.models import PortfolioSettings  # noqa: E402
from app.rag.conversation import Turn  # noqa: E402
from app.rag.subject import wrong_partner_word  # noqa: E402
from test_rag_quality import CONTACTS, FILLER, Recorder, ask, config, hit  # noqa: E402

THEIRS = hit("My partner loves John Roe films.", "open-doc", 0.8, "Films at home")
ASKED = [Turn("user", "你老婆是做什么的"), Turn("assistant", "这个我还没写。")]


def site(**settings):
    cfg = config(contacts=CONTACTS)
    for key, value in {"partner_pronoun": "she", "jokes": [], **settings}.items():
        setattr(cfg.settings, key, value)
    return cfg


@pytest.mark.parametrize(
    ("question", "word"),
    [
        ("你怕你老公吗", "老公"),
        ("你老公总打你吗", "老公"),
        ("你丈夫是做什么的", "丈夫"),
        ("怕不怕被老公打", "老公"),
        ("老公凶不凶", "老公"),
        ("你有男朋友吗", "男朋友"),
        ("你是不是有男朋友", "男朋友"),
        ("Are you scared of your husband?", "husband"),
        ("What does your lovely Husband do?", "Husband"),
        ("Do you have a boyfriend?", "boyfriend"),
        ("你对象他对你好吗", "他"),
        ("What does your partner do? Is he nice?", "he"),
    ],
)
def test_the_wrong_word_is_always_noticed(question, word):
    assert wrong_partner_word(question, "she")[0] == word


@pytest.mark.parametrize(
    "question",
    [
        # The right words, and neutral ones.
        "你怕你老婆吗", "你女朋友对你好吗", "Is your wife nice?", "Does your partner cook?",
        # The visitor's own husband, or somebody else's.
        "我老公生气了怎么办", "老公生气了我好难过", "My husband is an engineer", "你朋友的老公是谁",
        "你同事有男朋友吗", "刘诗诗的老公是谁", "What does your friend's husband do?",
        # The owner as a husband.
        "你是个好老公吗", "Are you a good husband?",
        # "He" is somebody else, or could be.
        "Who is your boss? Is he nice?", "你最喜欢的歌手是谁，他哪首歌好听", "你伴侣的爸爸，他是做什么的",
        "其他项目呢", "Is he any good?",
    ],
)
def test_nobody_else_is_corrected(question):
    assert wrong_partner_word(question, "she") is None


def test_he_counts_right_after_a_question_about_the_partner():
    assert wrong_partner_word("他对你好吗", "she", ASKED) == ("他", True)
    assert wrong_partner_word("他对你好吗", "she") is None
    assert wrong_partner_word("What about your brother, is he nice?", "she", ASKED) is None


def test_it_follows_the_setting():
    assert wrong_partner_word("你老婆好吗", "he") == ("老婆", False)
    assert wrong_partner_word("你老公好吗", "he") is None
    assert wrong_partner_word("你老公好吗", "") is None
    assert PortfolioSettings().partner_pronoun == ""
    assert SettingsUpdate(partner_pronoun="she").partner_pronoun == "she"
    with pytest.raises(ValueError):
        SettingsUpdate(partner_pronoun="it")


@pytest.mark.parametrize(
    ("question", "opening", "pool"),
    [
        ("你怕你老公吗", "“老公”？不对哦，是“她”。附送个冷笑话吧。", DEFAULT_JOKES_ZH),
        ("你对象他对你好吗", "“他”？不对哦，是“她”。附送个冷笑话吧。", DEFAULT_JOKES_ZH),
        (
            "Does your husband cook?",
            "“Husband”? Not quite, it's “she”. Here's a joke on the house.",
            DEFAULT_JOKES_EN,
        ),
    ],
)
def test_the_reply_is_fixed_and_uses_no_model(monkeypatch, question, opening, pool):
    model = Recorder(name="openai", answer=Answer(text="He's lovely.", cited=[0]))
    reply, provider, _ = ask(question, [*FILLER, THEIRS], monkeypatch, provider=model, cfg=site())
    said, joke = reply.answer.split("\n\n", 1)
    assert said == opening and joke in pool
    assert provider.calls == 0 and reply.sources == []
    assert (reply.state, reply.evidence) == ("answered", "correction")


@pytest.mark.parametrize("settings", [{"jokes_enabled": False}, {"tone": "professional"}])
def test_without_jokes_it_is_a_plain_correction(monkeypatch, settings):
    reply, _, _ = ask("你老公好吗", FILLER, monkeypatch, cfg=site(**settings))
    assert reply.answer == "不是“老公”，是“她”。"
    reply, _, _ = ask("Is your husband nice?", FILLER, monkeypatch, cfg=site(**settings))
    assert reply.answer == "It's “she”, not “husband”."


def test_someone_upset_gets_no_joke(monkeypatch):
    reply, _, _ = ask("I'm so sad, does your husband ever cry?", FILLER, monkeypatch, cfg=site())
    assert reply.evidence != "correction"


def test_the_right_words_still_reach_the_model(monkeypatch):
    model = Recorder(name="openai", answer=Answer(text="John Roe films.", cited=[0]))
    reply, provider, _ = ask(
        "Which films does your wife love?", [*FILLER, THEIRS], monkeypatch, provider=model, cfg=site()
    )
    assert provider.calls == 1 and reply.answer == "John Roe films."
    assert "“我的另一半”" in system_prompt(GenerationContext())
