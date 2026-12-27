"""Answers checked against their evidence: figures and names, sentence by sentence."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.rag.grounding import Sources, keep_supported  # noqa: E402
from app.rag.length import sentences  # noqa: E402

EVIDENCE = [
    "The club has held 1,300+ concerts and 700+ workshops, with more than 45 volunteers.",
    "Waiting time went from more than 20 minutes to 3–4 minutes, with a second entrance and online booking.",
    "F# and ASP.NET Core with MySQL and Svelte, on Heroku. The booking page took about a month, with six rounds of tests.",
    "The archive is in Postgres. I had 3 million photos to sort in Springfield.",
]


def supported(sentence, question=""):
    return Sources(EVIDENCE, question).support(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "We've held over 1,300 concerts and 700 workshops.",
        "我们办过 1300 多场音乐会，700 多场工作坊。",
        "It went from 20 minutes to 3-4 minutes.",
        "等候时间从 20 分钟降到 3 到 4 分钟。",
        "It took me 1 month and 6 rounds.",
        "一次要整理 300 万张照片。",
        "I use F#, ASP.NET Core and Svelte.",
        "主要用 F#、ASP.NET Core、Svelte 和 PostgreSQL。",
        "I'm in Springfield, and I think AI helps.",
        "Honestly, it depends.",
    ],
)
def test_what_the_evidence_says_is_kept(sentence):
    assert supported(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "We've held 1,200 concerts.",
        "It is 90% faster now.",
        "我有 8 年经验。",
        "I also use React and AWS.",
        "我还会用 Kubernetes。",
        "I live in Toronto.",
    ],
)
def test_a_made_up_figure_or_name_is_caught(sentence):
    assert not supported(sentence)


def test_what_only_the_visitor_said_may_be_denied_but_not_confirmed():
    asked = "Do you know Kubernetes? 你有 8 年 React 经验吗"
    assert supported("I haven't worked with Kubernetes.", asked)
    assert supported("我没有用过 React。", asked)
    assert not supported("Yes, I know Kubernetes well.", asked)
    assert not supported("我有 8 年 React 经验。", asked)


def test_only_the_bad_sentence_goes():
    text = "I use F# at work. I also know Rust. Svelte is on the front end."
    assert keep_supported(text, Sources(EVIDENCE)) == "I use F# at work. Svelte is on the front end."
    assert keep_supported("I love Rust.", Sources(EVIDENCE)) == ""


def test_sentences_join_back_unchanged():
    text = "ASP.NET is fine. Really!\n1. First\n2. Second 好的。然后呢？\n\nEnd"
    assert "".join(sentences(text)) == text
    assert sentences("2. Second thing") == ["2. Second thing"]
    assert sentences("") == []


def test_a_month_by_name_is_the_same_month_in_chinese():
    sources = Sources(["I've been there since March 2018, and before that from Nov 2016."])
    assert sources.support("我从2018年3月开始在那里工作。") and sources.support("2016年11月入职。")
    assert not sources.support("我从2018年4月开始在那里工作。")
