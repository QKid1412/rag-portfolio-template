"""Work questions: answered plainly, from the right passage, and only from it."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.llm.base import Answer, GenerationContext, Persona  # noqa: E402
from app.llm.prompts import (  # noqa: E402
    BANTER_RULES,
    FIND_EXACT,
    FIND_WORK,
    SERIOUS_REMINDER,
    SERIOUS_RULES,
    TONES,
    conversation,
    parse_answer,
    system_prompt,
)
from app.portfolio.jokes import JOKE_INTRO, NO_ANSWER  # noqa: E402
from app.rag.conversation import Turn  # noqa: E402
from app.rag.subject import is_work  # noqa: E402
from test_rag_quality import FILLER, Recorder, ask, config, hit  # noqa: E402

STACK = hit("I use Python and PostgreSQL, and cut load times by 40%.", "open-doc", 0.6, "Stack")
WEAKNESS_AT_CHESS = hit("My biggest weakness is chess openings.", "deep-doc", 0.75, "Your biggest weakness at games?")


def model(text="Python and PostgreSQL.", **fields):
    return Recorder(name="openai", answer=Answer(text=text, cited=fields.pop("cited", [0]), **fields))


@pytest.mark.parametrize(
    "question",
    [
        "Do you know Kubernetes? Any cloud experience?", "What are you strongest at?", "What is your biggest weakness?",
        "Have you managed people?", "你最大的弱点是什么？", "你做过最有挑战的项目是什么？", "你怎么看开会？",
        "和你共事是什么感觉？", "How do you debug?", "What have you actually shipped?", "How do you calm a nervous patient?", "你怎么备课？",
    ],
)
def test_work_questions_are_recognised(question):
    assert is_work(question)


@pytest.mark.parametrize("question", ["What's your favourite food?", "你最喜欢吃什么？", "Do you snore?", "你周末一般怎么过？"])
def test_life_questions_are_not_work(question):
    assert not is_work(question)


def test_the_model_is_told_to_be_plain():
    persona = Persona(tone="playful", voice="Loves a good pun.")
    prompt = system_prompt(GenerationContext(persona=persona, serious=True))
    assert SERIOUS_RULES in prompt and TONES["professional"] in prompt
    assert FIND_WORK in prompt and FIND_EXACT not in prompt
    assert FIND_EXACT in system_prompt(GenerationContext(persona=persona))
    assert BANTER_RULES not in prompt and TONES["playful"] not in prompt and "good pun" not in prompt
    last = conversation("Q?", [], GenerationContext(serious=True))[-1]["content"]
    assert SERIOUS_REMINDER in last and "unless you are joking" not in last


EARLIER = [("user", "What did you build with Kafka?"), ("assistant", "An integration layer.")]


def test_a_follow_up_at_work_names_what_it_is_about_in_its_own_turn():
    (turn,) = conversation("Why did you choose it?", [], GenerationContext(serious=True, history=EARLIER))
    asked = turn["content"].split("Question: ")[1]
    assert "What did you build with Kafka?" in asked and "An integration layer." in asked

    (alone,) = conversation("Why did you choose it?", [], GenerationContext(serious=True))
    assert "last question was" not in alone["content"]
    # Everyday talk keeps the conversation as messages.
    assert len(conversation("Why?", [], GenerationContext(history=EARLIER))) == 3


@pytest.mark.parametrize(
    "question,kept",
    [
        ("What technologies do you use at work?", False),
        ("Was that project hard for the team?", True),
        ("为什么选它？", True),
    ],
)
def test_a_new_question_about_work_leaves_the_last_topic_behind(monkeypatch, question, kept):
    history = [Turn(role, text) for role, text in EARLIER]
    _, provider, _ = ask(question, [*FILLER, STACK], monkeypatch, provider=model(), history=history)
    assert provider.context.serious
    assert bool(provider.context.history) is kept


def test_work_is_serious_and_life_keeps_its_tone(monkeypatch):
    _, provider, _ = ask("What is your stack at work?", [*FILLER, STACK], monkeypatch, provider=model())
    assert provider.context.serious and not provider.context.banter
    # Without a work word, evidence from the first tier says so.
    _, provider, _ = ask("Python or PostgreSQL?", [*FILLER, STACK], monkeypatch, provider=model())
    assert provider.context.serious
    snore = hit("Only when I have a cold.", "open-doc", 0.2, "Sleep")
    _, provider, _ = ask("Do you snore?", [*FILLER, snore], monkeypatch, provider=model("Ha.", state="playful"))
    assert provider.context.banter and not provider.context.serious


def test_a_work_question_without_an_answer_gets_no_joke(monkeypatch):
    unknown = model("", state="unknown", cited=[])
    reply, _, _ = ask("Which certifications do you have?", [*FILLER, STACK], monkeypatch, provider=unknown)
    assert reply.state == "unknown" and NO_ANSWER["en"] in reply.answer and JOKE_INTRO["en"] not in reply.answer
    # Recognised by the model alone.
    by_model = model("", state="unknown", cited=[], about="work")
    near = hit("Something else.", "open-doc", 0.2)
    reply, _, _ = ask("Do you know Zorblax?", [*FILLER, near], monkeypatch, provider=by_model)
    assert JOKE_INTRO["en"] not in reply.answer
    by_model = model("", state="unknown", cited=[], about="life")
    reply, _, _ = ask("Do you know Zorblax?", [*FILLER, near], monkeypatch, provider=by_model)
    assert JOKE_INTRO["en"] in reply.answer


# ------------------------------------------- the open tier answers first ---


def test_a_work_question_is_not_sent_to_a_closed_tier_that_shares_its_words(monkeypatch):
    open_answer = hit("I say yes to too many things.", "open-doc", 0.3, "Interview")
    hits = [*FILLER, open_answer, WEAKNESS_AT_CHESS]
    reply, provider, _ = ask(
        "What is your biggest weakness?", hits, monkeypatch, provider=model("I say yes to too many things.")
    )
    assert reply.state == "answered" and provider.calls == 1
    assert all(p.document_id == "open-doc" for p in provider.passages)


def test_the_closed_tier_is_named_once_the_model_found_nothing_open(monkeypatch):
    hits = [*FILLER, hit("I like quiet offices.", "open-doc", 0.2, "Office"), WEAKNESS_AT_CHESS]
    reply, _, _ = ask(
        "What is your biggest weakness?", hits, monkeypatch, provider=model("", state="unknown", cited=[])
    )
    assert reply.state == "locked" and "chess" not in reply.answer


def test_other_questions_still_go_straight_to_the_closed_tier(monkeypatch):
    hits = [*FILLER, hit("I like quiet offices.", "open-doc", 0.2), hit("Hot pot.", "deep-doc", 0.7, "Favourite food")]
    reply, provider, _ = ask("What's your favourite food?", hits, monkeypatch, provider=model())
    assert reply.state == "locked" and provider.calls == 0


# --------------------------------------------------------- what is checked ---


def test_a_made_up_sentence_never_reaches_the_visitor(monkeypatch):
    written = model("I use Python at work. I also know AWS. Load times fell by 40%. That is 90% better.")
    reply, _, _ = ask("What is your stack at work?", [*FILLER, STACK], monkeypatch, provider=written)
    assert reply.answer == "I use Python at work. Load times fell by 40%."


def test_an_answer_with_nothing_left_is_no_answer(monkeypatch):
    reply, _, _ = ask(
        "Do you use AWS at work?", [*FILLER, STACK], monkeypatch, provider=model("Yes, AWS every day.")
    )
    assert reply.state == "unknown"


def test_the_owners_name_and_links_are_known(monkeypatch):
    from app.portfolio.models import Owner

    cfg = config()
    cfg.owner = Owner(name="Taylor Reed", headline="Engineer at Acme")
    reply, _, _ = ask(
        "Who do you work for?", [*FILLER, STACK], monkeypatch, cfg=cfg, provider=model("I'm Taylor, and I work at Acme.")
    )
    assert reply.answer == "I'm Taylor, and I work at Acme."


# ------------------------------------------------------ in two languages ---


def test_a_suggested_question_is_searched_in_the_documents_language(monkeypatch):
    cfg = config()
    cfg.levels[0].suggested_questions = ["What are you proudest of? | 你最自豪的是什么？"]
    asked = []
    from test_rag_quality import Store

    original = Store.query
    monkeypatch.setattr(Store, "query", lambda self, q, **kw: asked.append(q) or original(self, q, **kw))
    ask("你最自豪的是什么", [*FILLER, STACK], monkeypatch, provider=model("Python。"), cfg=cfg)
    assert asked[0] == "What are you proudest of?"
    asked.clear()
    ask("你最喜欢什么", [*FILLER, STACK], monkeypatch, provider=model("Python。"), cfg=cfg)
    assert asked[0] == "你最喜欢什么"


def test_a_question_in_another_language_gets_more_passages(monkeypatch):
    many = [hit(f"Passage number {i}.", "open-doc", 0.5 - i / 100) for i in range(9)]
    _, provider, _ = ask("你的团队怎么样？", many, monkeypatch, provider=model("好。"))
    assert len(provider.passages) == 8
    _, provider, _ = ask("How is your team?", many, monkeypatch, provider=model("Good."))
    assert len(provider.passages) == 5


# --------------------------------------------------- while it is written ---


class Writer(Recorder):
    """Writes its reply a few characters at a time, like a real model."""

    def __init__(self, raw):
        super().__init__(name="openai")
        self.raw = raw

    def generate_answer(self, question, passages, context=None):
        from app.llm.drafts import DraftReader

        self.calls += 1
        self.context = context
        reader = DraftReader(context.on_draft)
        for i in range(0, len(self.raw), 3):
            reader.feed(self.raw[i : i + 3])
        return parse_answer(self.raw, len(passages))


def written(raw, monkeypatch, question="What is your stack at work?", **kw):
    from app.portfolio.progress import Progress
    from app.rag.access import build_policy
    from app.rag.query import RAGService
    from test_rag_quality import DOCS, Registry, Store

    cfg = config()
    monkeypatch.setattr("app.rag.query.get_provider", lambda: Writer(raw))
    shown = []
    reply = RAGService(vector_store=Store([*FILLER, STACK])).query(
        question, build_policy(cfg, Registry(), Progress()), cfg,
        {d: {"level_id": lv} for d, lv in DOCS.items()}, on_text=shown.append, **kw,
    )
    return reply, shown


def test_the_answer_appears_sentence_by_sentence(monkeypatch):
    raw = (
        '{"about": "work", "state": "answered", "cited": [1], '
        '"answer": "I use Python. I know AWS too. And \\"PostgreSQL\\" \\u2014 daily.", "resources": []}'
    )
    reply, shown = written(raw, monkeypatch)
    assert shown == ["I use Python.", 'I use Python. And "PostgreSQL" — daily.']
    assert reply.answer == shown[-1]


@pytest.mark.parametrize(
    "raw",
    [
        '{"state": "unknown", "cited": [], "answer": "That is not here. Sorry about it."}',
        # The state comes too late to know that this is an answer.
        '{"answer": "I use Python. Daily.", "cited": [1], "state": "answered"}',
        "Not JSON at all. Really.",
    ],
)
def test_nothing_is_shown_that_might_be_taken_back(monkeypatch, raw):
    _, shown = written(raw, monkeypatch)
    assert shown == []


def test_a_follow_up_may_repeat_what_was_said_before(monkeypatch):
    raw = '{"state": "answered", "cited": [1], "answer": "Because Kafka fits Python."}'
    history = [Turn("user", "What did you build?"), Turn("assistant", "A Kafka pipeline.")]
    reply, _ = written(raw, monkeypatch, question="Why did you choose it?", history=history)
    assert reply.answer == "Because Kafka fits Python."
