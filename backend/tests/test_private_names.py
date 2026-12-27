"""Names kept out of answers, and the reply for a technology nobody listed."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.llm.base import Answer  # noqa: E402
from app.models.schemas import SettingsUpdate  # noqa: E402
from app.portfolio.private_names import PrivateNames  # noqa: E402
from app.rag.subject import names_a_technology  # noqa: E402
from test_rag_quality import FILLER, Recorder, ask, config, hit  # noqa: E402

LISTED = "Acme = a regional hospital | 一家地区医院\nAcme (formerly Bolt) = a regional hospital | 一家地区医院"
QUICK = "Not on my résumé, but I'm a quick learner. | 简历上没有这一项，不过我学东西很快。"
JOB = hit("Senior developer at Acme (formerly Bolt) since 2020, on invoices.", "open-doc", 0.7, "Working at Acme")


def cfg(**settings):
    made = config()
    made.settings = made.settings.model_copy(update=settings)
    return made


def test_names_are_replaced_whole_and_in_the_right_language():
    names = PrivateNames(LISTED)
    assert names.hide("At ACME (formerly Bolt) I code.") == "At a regional hospital I code."
    assert names.hide("我在Acme工作") == "我在一家地区医院工作"
    assert names.hide("Acmeville is a town.") == "Acmeville is a town."
    assert PrivateNames("").hide("Acme") == "Acme"


def test_the_model_never_reads_the_name(monkeypatch):
    model = Recorder(name="openai", answer=Answer(text="I write software for invoices. Yes, at Acme.", cited=[0]))
    reply, provider, _ = ask("Do you work at Acme?", [*FILLER, JOB], monkeypatch, provider=model, cfg=cfg(private_names=LISTED))
    assert provider.passages
    assert not any("Acme" in f"{p.text}{p.section}{p.filename}" for p in provider.passages)
    # Nothing it read says so: a name the visitor suggests is never confirmed.
    assert reply.answer == "I write software for invoices."
    assert "Acme" not in reply.model_dump_json()


def test_quotes_and_sources_leave_it_out_without_a_model(monkeypatch):
    for question in ("Working at Acme", "Are you a senior developer on invoices?"):
        reply, _, _ = ask(question, [*FILLER, JOB], monkeypatch, cfg=cfg(private_names=LISTED))
        assert reply.state == "answered" and "Acme" not in reply.model_dump_json()


def test_a_line_that_protects_nothing_is_refused():
    assert SettingsUpdate(private_names=f"{LISTED}\n\n").private_names == LISTED
    for bad in ("Acme", "Acme =", "= a company"):
        with pytest.raises(ValueError):
            SettingsUpdate(private_names=bad)


@pytest.mark.parametrize(
    "question",
    [
        "Do you know Kubernetes?", "你会React吗？", "用过 AWS 吗", "Do you use Go?",
        "How many years of React experience?", "Any C++?", "Have you worked with .NET?", "你熟悉Rust吗",
    ],
)
def test_technologies_are_recognised(question):
    assert names_a_technology(question)


@pytest.mark.parametrize(
    "question",
    ["How do you react to criticism?", "What do you do in spring?", "Where did you go?", "你春天喜欢做什么？", "Do you know how to go on?"],
)
def test_everyday_words_are_not_technologies(question):
    assert not names_a_technology(question)


def unknown(about=""):
    return Recorder(name="openai", answer=Answer(text="", cited=[], state="unknown", about=about))


def test_an_unlisted_technology_gets_the_owners_reply(monkeypatch):
    near = hit("I use Azure at work.", "open-doc", 0.3)
    settings = cfg(unlisted_skill_reply=QUICK)
    reply, _, _ = ask("Do you know Kubernetes?", [*FILLER, near], monkeypatch, provider=unknown(), cfg=settings)
    assert reply.state == "unknown" and reply.answer == "Not on my résumé, but I'm a quick learner."
    reply, _, _ = ask("你会Kubernetes吗？", [*FILLER, near], monkeypatch, provider=unknown(), cfg=settings)
    assert reply.answer == "简历上没有这一项，不过我学东西很快。"
    # One that only the model recognises, and a question that isn't about one.
    reply, _, _ = ask("Do you know Zorblax?", [*FILLER, near], monkeypatch, provider=unknown("skill"), cfg=settings)
    assert "quick learner" in reply.answer
    reply, _, _ = ask("Which awards have you won at work?", [*FILLER, near], monkeypatch, provider=unknown("work"), cfg=settings)
    assert "quick learner" not in reply.answer


def test_a_listed_technology_is_answered_as_usual(monkeypatch):
    model = Recorder(name="openai", answer=Answer(text="Yes, Python every day.", cited=[0]))
    listed = hit("I use Python every day.", "open-doc", 0.7)
    reply, _, _ = ask("Do you know Python?", [*FILLER, listed], monkeypatch, provider=model, cfg=cfg(unlisted_skill_reply=QUICK))
    assert reply.answer == "Yes, Python every day."


def test_only_a_preview_carries_what_the_model_read(monkeypatch):
    from app.rag.query import RAGService
    from test_rag_quality import DOCS, Progress, Registry, Store, build_policy

    model = Recorder(name="openai", answer=Answer(text="Since 2020. I know AWS.", cited=[0]))
    reply, _, _ = ask("What is your job?", [*FILLER, JOB], monkeypatch, provider=model)
    assert reply.trace is None
    made = config()
    reply = RAGService(vector_store=Store([*FILLER, JOB])).query(
        "What is your job?", build_policy(made, Registry(), Progress()), made,
        {d: {"level_id": lv} for d, lv in DOCS.items()}, trace={},
    )
    assert reply.trace["said"] == "Since 2020. I know AWS." and reply.trace["kept"] == "Since 2020."
    assert any("Working at Acme" in read for read in reply.trace["read"])
