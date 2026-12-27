"""Questions about the owner's feelings and the people close to them are
answered with what the owner wrote, and nothing added."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.llm.base import Answer, GenerationContext, Passage, Persona  # noqa: E402
from app.llm.openai_provider import OpenAIProvider  # noqa: E402
from app.llm.prompts import (  # noqa: E402
    BANTER_RULES,
    EXACT_BANTER_RULES,
    EXACT_RULES,
    TONES,
    evidence_block,
    reply_language,
    system_prompt,
)
from app.rag.conversation import Turn  # noqa: E402
from app.rag.evidence import asks_exactly, same_question  # noqa: E402
from app.rag.subject import is_personal  # noqa: E402
from test_rag_quality import FILLER, Recorder, ask, hit  # noqa: E402

THEIRS = hit("Someone who laughs at bad puns.", "open-doc", 0.8, "What do you look for in a partner?")


@pytest.mark.parametrize(
    "question",
    [
        "你找对象看重什么", "你老婆对你好吗", "你结婚了吗", "你们感情好吗", "你理想的约会是什么样的",
        "What do you look for in a partner?", "Are you married?", "Do you believe in true love?",
        "What's your idea of a perfect date?", "Do you want kids?", "How are your parents?",
        "Who's your best friend?", "When did you last cry?",
    ],
)
def test_personal_questions_are_recognised(question):
    assert is_personal(question)


@pytest.mark.parametrize(
    "question",
    [
        "What did you build with Kafka?", "你会什么技术", "What's your release date?", "你喜欢吃什么",
        "What games do you play?", "Which books do you love?", "你面向对象编程熟吗",
    ],
)
def test_other_questions_keep_their_tone(question):
    assert not is_personal(question)


def test_she_right_after_a_question_about_the_partner_is_personal():
    asked = [Turn("user", "你老婆是做什么的"), Turn("assistant", "这个我还没写。")]
    assert is_personal("她喜欢什么", asked) and not is_personal("它用了什么技术", asked)


def test_the_model_hears_only_to_restate():
    playful = Persona(tone="playful", voice="Loves a good pun.")
    exact = system_prompt(GenerationContext(persona=playful, banter=True, exact=True))
    assert EXACT_RULES in exact and EXACT_BANTER_RULES in exact and BANTER_RULES not in exact
    # Asked to be playful, a model embellishes.
    assert TONES["playful"] not in exact and "good pun" not in exact
    usual = system_prompt(GenerationContext(persona=playful, banter=True))
    assert EXACT_RULES not in usual and BANTER_RULES in usual and TONES["playful"] in usual


@pytest.mark.parametrize(
    ("question", "exact"), [("What matters to you in a partner?", True), ("What is their stack?", False)]
)
def test_the_question_decides(monkeypatch, question, exact):
    model = Recorder(name="openai", answer=Answer(text="Fine.", cited=[0]))
    stack = hit("Their stack is Python.", "open-doc", 0.8, "Stack")
    _, provider, _ = ask(question, [*FILLER, THEIRS if exact else stack], monkeypatch, provider=model)
    assert provider.context.exact is exact


@pytest.mark.parametrize(("exact", "temperature"), [(True, 0.0), (False, 0.3)])
def test_no_room_to_rephrase(exact, temperature):
    sent = {}

    def create(**kwargs):
        sent.update(kwargs)
        message = SimpleNamespace(content='{"answer": "Yes.", "cited": [], "state": "answered"}')
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    OpenAIProvider("k", "m", client=client).generate_answer("Q?", [], GenerationContext(exact=exact))
    assert sent["temperature"] == temperature


# ------------------------------------------- the owner's words, unchanged ---

LOOKING = "What do you look for in a partner?"
ZH = hit("能接住冷笑话的人。", "open-doc", 0.5, "你找对象看重什么？")


@pytest.mark.parametrize(
    ("question", "heading", "same"),
    [
        (LOOKING, LOOKING, True),
        ("what are you looking for in a partner", LOOKING, True),
        ("你找对象看重什么", "你找对象看重什么？", True),
        ("你找对象最看重什么", "你找对象看重什么？", True),
        ("Do you have a partner?", LOOKING, False),
        ("Do you have kids?", "Do you want kids?", False),
        ("你怕老婆吗", "你打老婆吗", False),
        (LOOKING, "你找对象看重什么？", False),
        ("", "", False),
    ],
)
def test_the_same_question_is_told_from_a_similar_one(question, heading, same):
    assert same_question(question, heading) is same


@pytest.mark.parametrize(("question", "passage"), [(LOOKING, THEIRS), ("你找对象看重什么", ZH)])
def test_an_answer_the_owner_wrote_is_quoted_without_the_model(monkeypatch, question, passage):
    model = Recorder(name="openai", answer=Answer(text="Humour, and a love of long walks.", cited=[0]))
    reply, provider, _ = ask(question, [*FILLER, THEIRS, ZH], monkeypatch, provider=model)
    assert reply.answer == passage["text"] and provider.calls == 0
    assert (reply.state, reply.evidence) == ("answered", "quoted")


def test_a_locked_answer_is_not_quoted(monkeypatch):
    locked = hit("Secret.", "deep-doc", 0.9, LOOKING)
    reply, _, _ = ask(LOOKING, [*FILLER, locked], monkeypatch)
    assert "Secret" not in reply.answer and reply.evidence != "quoted"


def test_half_an_answer_is_left_to_the_model(monkeypatch):
    more = {**THEIRS, "text": "Second half.", "chunk_index": 1}
    model = Recorder(name="openai", answer=Answer(text="Both halves.", cited=[0]))
    reply, _, _ = ask(LOOKING, [*FILLER, THEIRS, more], monkeypatch, provider=model)
    assert reply.answer == "Both halves."


def test_a_work_question_the_owner_answered_is_quoted_too(monkeypatch):
    stack = hit("Python and PostgreSQL.", "open-doc", 0.9, "What is your tech stack?")
    model = Recorder(name="openai", answer=Answer(text="Mostly Python.", cited=[0]))
    reply, provider, _ = ask("What's your tech stack", [*FILLER, stack], monkeypatch, provider=model)
    assert reply.answer == "Python and PostgreSQL." and provider.calls == 0


@pytest.mark.parametrize(
    ("question", "heading", "same"),
    [
        ("Which roles are you interested in?", "What roles are you interested in?", True),
        ("What roles are you interested in?", "What roles are you not interested in?", False),
        ("When did you learn Kafka?", "Why did you learn Kafka?", False),
        ("What is your biggest weakness?", "What is your biggest weakness, and what are you doing about it?", True),
    ],
)
def test_small_words_that_turn_a_question_round_count(question, heading, same):
    assert asks_exactly(question, heading) is same


def test_the_model_sees_the_question_a_passage_answers():
    block = evidence_block([Passage(text="No, never.", document_id="d", filename="a.md", section="Do you smoke?")])
    assert block == "[1] (a.md)\nHeading: Do you smoke?\nNo, never."
    assert evidence_block([Passage(text="Hi.", document_id="d", filename="a.md")]) == "[1] (a.md)\nHi."


def test_an_english_question_is_never_answered_in_chinese():
    assert "without Chinese characters" in reply_language("Are you married?")
    assert reply_language("你结婚了吗") == "Reply in Chinese."
