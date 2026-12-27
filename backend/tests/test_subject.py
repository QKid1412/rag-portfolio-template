"""Questions about someone close to the owner are never answered with facts
about the owner, by a model or by quoting."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.llm.base import Answer, GenerationContext  # noqa: E402
from app.llm.prompts import system_prompt  # noqa: E402
from app.rag.conversation import Turn  # noqa: E402
from app.rag.subject import about, asks_for_a_fact, person_asked_about  # noqa: E402
from test_rag_quality import FILLER, Recorder, ask, hit  # noqa: E402

ACTOR = hit("My favourite actor is Jane Doe (简多伊).", "open-doc", 0.9, "Who's your favourite actor?")
THEIRS = hit("My wife loves John Roe films.", "open-doc", 0.8, "Films at home")


@pytest.mark.parametrize(
    ("question", "person"),
    [
        ("你老婆最喜欢的明星是谁", "partner"),
        ("老婆最喜欢的明星是谁", "partner"),
        ("你的妻子是做什么工作的？", "partner"),
        ("你老公喜欢什么？", "partner"),
        ("Who is your wife's favourite actor?", "partner"),
        ("What does your lovely wife do?", "partner"),
        ("What do you think your partner likes?", "partner"),
        ("你妈妈最喜欢吃什么", "parents"),
        ("How old are your grandparents?", "grandparents"),
        ("你最好的朋友是谁", "friends"),
        ("你家人喜欢什么", "family"),
        ("Do your kids like games?", "children"),
        # About the owner, whoever else is mentioned.
        ("你最喜欢的演员是谁", None),
        ("Who's your favourite actor?", None),
        ("你会给朋友推荐什么书", None),
        ("What would you cook for your wife?", None),
        ("你和你老婆周末做什么", None),
        ("What's your mother tongue?", None),
        ("你对象棋感兴趣吗", None),
        ("Who was your business partner on this project?", None),
        # The visitor's own.
        ("我老婆生气了怎么办", None),
        ("What should I buy my wife?", None),
    ],
)
def test_who_a_question_is_about(question, person):
    assert person_asked_about(question) == person


def test_she_is_whoever_the_visitor_just_asked_about():
    asked = [Turn("user", "你怕你老婆吗"), Turn("assistant", "怕呀")]
    assert person_asked_about("她最喜欢的明星是谁", asked) == "partner"
    assert person_asked_about("What's her favourite food?", asked) == "partner"
    # With nobody named, "she" is the owner; "其他" isn't "he".
    assert person_asked_about("What does she do for work?", [Turn("user", "Hi there")]) is None
    assert person_asked_about("还有其他爱好吗", asked) is None


def test_only_passages_about_the_person_count():
    title_only = {**hit("I like tea.", "open-doc", 0.9), "title": "Family, my wife and friends"}
    assert about("partner", [ACTOR, THEIRS, title_only]) == [THEIRS]
    assert about(None, [ACTOR, THEIRS]) == [ACTOR, THEIRS]


@pytest.mark.parametrize("question", ["你老婆最喜欢的明星是谁", "Who is your wife's favourite actor?"])
@pytest.mark.parametrize("name", ["openai", "local"])
def test_the_owners_favourite_is_never_given_as_their_wifes(monkeypatch, question, name):
    # Even a model that would happily say it never gets the chance.
    wrong = Recorder(name=name, answer=Answer(text="It's Jane Doe!", cited=[0], state="playful"))
    reply, provider, _ = ask(question, [*FILLER, ACTOR], monkeypatch, provider=wrong)
    assert reply.state == "unknown" and "Jane Doe" not in reply.answer
    assert reply.sources == [] and provider.calls == 0


def test_the_owners_own_favourite_and_a_real_answer_still_work(monkeypatch):
    reply, _, _ = ask("Who's your favourite actor?", [*FILLER, ACTOR], monkeypatch)
    assert reply.state == "answered" and "Jane Doe" in reply.answer
    model = Recorder(name="openai", answer=Answer(text="John Roe.", cited=[0]))
    reply, provider, _ = ask("Which films does your wife love?", [*FILLER, ACTOR, THEIRS], monkeypatch, provider=model)
    assert reply.state == "answered" and [p.text for p in provider.passages] == [THEIRS["text"]]


@pytest.mark.parametrize("question", ["你怕你老婆吗", "你老婆总打你吗", "你老婆凶不凶", "Does your wife hit you?"])
def test_teasing_about_the_wife_can_still_get_a_joke(monkeypatch, question):
    assert not asks_for_a_fact(question)
    joke = Recorder(name="openai", answer=Answer(text="怎么会！", state="playful"))
    reply, provider, _ = ask(question, [*FILLER, ACTOR], monkeypatch, provider=joke)
    assert reply.evidence == "banter" and provider.passages == []


def test_the_model_is_told_which_question_gets_which_reply():
    prompt = system_prompt(GenerationContext(banter=True))
    assert "怕呀，家里谁说了算我很清楚。" in prompt and "怎么会，对我好着呢！" in prompt
    assert "whose life the question is about" in system_prompt(GenerationContext())
