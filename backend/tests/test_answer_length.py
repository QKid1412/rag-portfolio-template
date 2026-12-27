"""Answers are short, and longer only when there is more to say."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.llm.base import Answer, GenerationContext, Passage, Persona  # noqa: E402
from app.llm.local_provider import LocalProvider  # noqa: E402
from app.llm.prompts import conversation, system_prompt  # noqa: E402
from app.rag.length import MAX_ANSWER_CHARS, shorten  # noqa: E402
from test_rag_quality import FILLER, Recorder, ask, hit  # noqa: E402

LONG_EN = "I led the ASP.NET work from the first sketch to production. " * 30
LONG_ZH = "我负责从设计到上线的全部工作。" * 60


def test_a_short_answer_is_left_alone():
    assert shorten("  我用 ASP.NET。\n") == "  我用 ASP.NET。\n"
    exact = "x" * MAX_ANSWER_CHARS
    assert shorten(exact) == exact


@pytest.mark.parametrize("text, end", [(LONG_EN, "production."), (LONG_ZH, "工作。")])
def test_a_long_answer_ends_with_a_whole_sentence(text, end):
    short = shorten(text)
    assert MAX_ANSWER_CHARS * 0.8 < len(short) <= MAX_ANSWER_CHARS
    assert short.endswith(end) and text.startswith(short)


def test_a_dot_inside_a_name_is_not_the_end_of_a_sentence():
    text = "It works well. " + "word " * 40 + "with ASP.NET and Node.js " + "word " * 200
    short = shorten(text)
    assert short.endswith("…") and not short.endswith("ASP.…")
    assert len(short) <= MAX_ANSWER_CHARS


def test_a_list_is_cut_between_items():
    items = "\n".join(f"• item number {n} with a few more words" for n in range(80))
    short = shorten(items)
    assert short.endswith("a few more words") and len(short) <= MAX_ANSWER_CHARS


def test_closing_quotes_stay_with_their_sentence():
    text = "他说：“可以。”" + "字" * MAX_ANSWER_CHARS
    assert shorten("开" * (MAX_ANSWER_CHARS // 2) + text).endswith("。”")


def test_a_wordy_model_is_cut_before_it_reaches_the_visitor(monkeypatch):
    model = Recorder(answer=Answer(text=LONG_EN, cited=[0], state="answered"))
    response, _, _ = ask(
        "What did you build with Kafka?",
        [hit("I built it with Kafka and ASP.NET.", "open-doc", 0.9), *FILLER],
        monkeypatch,
        provider=model,
    )
    assert response.state == "answered"
    assert len(response.answer) <= MAX_ANSWER_CHARS and response.answer.endswith("production.")


def test_the_local_quote_fits_too():
    passage = Passage(text=LONG_EN, document_id="d", filename="work.md")
    answer = LocalProvider().generate_answer("What work did you lead?", [passage])
    assert len(answer.text) <= MAX_ANSWER_CHARS


def test_the_model_is_told_twice_how_short_to_be():
    prompt = system_prompt(GenerationContext(persona=Persona(name="Ada")))
    assert "never more than 150 words" in prompt and "400 Chinese characters" in prompt
    assert "Never make a point twice" in prompt
    turn = conversation("你会什么技术", [], None)[-1]["content"]
    assert "400 Chinese characters" in turn and "Nothing said twice" in turn
