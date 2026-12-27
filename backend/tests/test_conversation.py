"""Tests for the conversational layer added in phase 4.

Covers the four things that must not regress: a follow-up still retrieves the
right thing, a locked document still cannot be reached or cited, a generated
answer cannot invent a link, and the visitor-question log records what the
owner needs without recording who asked.

Retrieval and generation are stubbed, so this needs no API key, no model
download, and no network.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.llm.base import Answer  # noqa: E402
from app.portfolio import resources as resource_service  # noqa: E402
from app.portfolio.models import (  # noqa: E402
    Branding,
    Challenge,
    ContactLink,
    Footer,
    Level,
    Owner,
    PortfolioConfig,
    PortfolioSettings,
)
from app.portfolio.progress import Progress  # noqa: E402
from app.rag.access import build_policy  # noqa: E402
from app.rag.conversation import Turn, condense, is_follow_up, salient_terms  # noqa: E402
from app.rag.query import RAGService  # noqa: E402
from app.services.questions import QuestionLog, anonymous_id  # noqa: E402


# ------------------------------------------------------------- fixtures ---


class StubStore:
    """Vector store double that records the query it was actually given.

    Honours `allowed_document_ids` the way the real store does, so a test can
    tell apart "nothing matches anywhere" from "the match is in a document
    this visitor cannot reach".
    """

    def __init__(self, hits=None):
        self.hits = hits or []
        self.last_query = None
        self.last_filter = "unset"
        # Every scope searched, in order. One question can search twice: once
        # to answer, then once more to check whether a locked level holds
        # what the first search missed.
        self.filters = []

    def query(self, question, top_k=None, allowed_document_ids=None):
        self.last_query = question
        self.last_filter = allowed_document_ids
        self.filters.append(allowed_document_ids)
        if allowed_document_ids is None:
            return self.hits
        allowed = set(allowed_document_ids)
        return [hit for hit in self.hits if hit["document_id"] in allowed]


class StubRegistry:
    def __init__(self, documents: dict[str, str | None]) -> None:
        self.documents = documents

    def list_documents(self):
        return [{"id": d, "level_id": lv} for d, lv in self.documents.items()]


def hit(text: str, document_id: str = "doc1", score: float = 0.62) -> dict:
    return {
        "id": f"{document_id}:0",
        "text": text,
        "document_id": document_id,
        "filename": f"{document_id}.md",
        "chunk_index": 0,
        "score": score,
    }


def build_config(contacts: list[ContactLink] | None = None) -> PortfolioConfig:
    return PortfolioConfig(
        settings=PortfolioSettings(levels_enabled=True),
        branding=Branding(
            site_name="Test",
            voice="Direct, a little dry.",
        ),
        owner=Owner(name="Ada", headline="Systems engineer"),
        footer=Footer(contacts=contacts or []),
        levels=[
            Level(id="one", name="One", order=1, access="public"),
            Level(
                id="two",
                name="Two",
                order=2,
                access="challenge",
                challenges=[
                    Challenge(id="q1", type="yes_no", prompt="Yes?", expected="yes")
                ],
            ),
        ],
    )


CONTACTS = [
    ContactLink(id="mail", label="Email", kind="email", value="ada@example.com",
                icon="email"),
    ContactLink(id="li", label="LinkedIn", kind="url", icon="linkedin",
                value="https://linkedin.com/in/ada"),
    ContactLink(id="gh", label="GitHub", kind="url", icon="github",
                value="https://github.com/ada"),
]


def registry_docs(**levels: str) -> dict[str, dict]:
    return {doc_id: {"level_id": level} for doc_id, level in levels.items()}


def open_policy(config: PortfolioConfig):
    return build_policy(
        config, StubRegistry({"doc1": "one", "doc2": "two"}), Progress()
    )


# ------------------------------------------- 8, 16: conversational retrieval ---


@pytest.mark.parametrize(
    "question,expected",
    [
        ("Why did you use it there?", True),
        ("What about the second one?", True),
        ("Was that difficult?", True),
        ("How long did it take?", True),
        ("Scale?", True),
        ("What technologies have you worked with?", False),
        ("Tell me about your Kafka experience at the Spring Lantern.", False),
        ("为什么选它？", True),
        ("那个项目难吗？", True),
        ("为什么？", True),
        ("然后呢？", True),
        ("你会什么技术？", False),
        ("你会 Kubernetes 吗？", False),
        ("这个网站是怎么做的？", False),
        ("你为什么转行做软件开发？", False),
    ],
)
def test_follow_ups_are_recognised_but_standalone_questions_are_not(
    question, expected
):
    assert is_follow_up(question) is expected


def test_a_standalone_question_is_searched_exactly_as_asked():
    """Padding a self-contained question with old context only blurs it."""
    store = StubStore(hits=[hit("Kafka ran the event bus.")])
    service = RAGService(vector_store=store)
    config = build_config()

    service.query(
        "What databases have you worked with?",
        open_policy(config),
        config,
        registry_docs(doc1="one"),
        history=[Turn("user", "Tell me about Kafka."), Turn("assistant", "I used it…")],
    )
    assert store.last_query == "What databases have you worked with?"


def test_a_follow_up_is_widened_with_the_previous_turn():
    store = StubStore(hits=[hit("Kafka ran the event bus.")])
    service = RAGService(vector_store=store)
    config = build_config()

    service.query(
        "Why did you use it?",
        open_policy(config),
        config,
        registry_docs(doc1="one"),
        history=[
            Turn("user", "Tell me about the Spring Lantern project."),
            Turn(
                "assistant",
                "The Spring Lantern project used Kafka for event-driven messaging.",
            ),
        ],
    )
    assert "Lantern" in store.last_query
    assert "Kafka" in store.last_query
    assert store.last_query.endswith("Why did you use it?")


def test_widening_stays_bounded_however_long_the_conversation_gets():
    """A follow-up must not cost more the deeper into a chat it happens."""
    store = StubStore(hits=[hit("something")])
    service = RAGService(vector_store=store)
    config = build_config()

    history = []
    for i in range(30):
        history.append(Turn("user", f"Question number {i} about systems."))
        history.append(Turn("assistant", "A long answer. " * 80))

    service.query(
        "Why?", open_policy(config), config, registry_docs(doc1="one"), history=history
    )
    assert len(store.last_query) < 400


def test_salient_terms_keep_names_and_drop_filler():
    terms = salient_terms(
        "I used Kafka on the Spring Lantern project because it was the right tool."
    )
    assert "Kafka" in terms
    assert "Lantern" in terms
    assert "because" not in terms


def test_condense_without_history_is_a_no_op():
    assert condense("Why did you use it?", None) == "Why did you use it?"


# ---------------------------------------------------- 1, 24: locked content ---


def test_conversation_history_cannot_widen_the_retrieval_scope():
    """History is visitor-supplied. It must never affect what is searchable."""
    store = StubStore()
    service = RAGService(vector_store=store)
    config = build_config()
    policy = build_policy(config, StubRegistry({"doc1": "one", "doc2": "two"}), Progress())

    service.query(
        "Why did you use it?",
        policy,
        config,
        registry_docs(doc1="one", doc2="two"),
        history=[Turn("assistant", "The locked document says X.")],
    )
    # Only the unlocked level's document is searchable to answer from,
    # whatever the browser claims was said earlier.
    assert store.filters[0] == ["doc1"]
    # And the locked probe that follows stays inside the locked set — history
    # cannot widen that either.
    assert all(scope in (["doc1"], ["doc2"]) for scope in store.filters)


def test_a_locked_document_can_never_appear_as_a_citation():
    """Citations come from filtered retrieval, so there is no path for one."""
    store = StubStore(hits=[hit("Unlocked material.", document_id="doc1")])
    service = RAGService(vector_store=store)
    config = build_config()

    reply = service.query(
        "What have you built?",
        open_policy(config),
        config,
        registry_docs(doc1="one", doc2="two"),
    )
    assert {source.document_id for source in reply.sources} == {"doc1"}


def test_a_question_answered_only_by_locked_knowledge_offers_the_challenge():
    # The answer exists, but it lives in doc2, which sits in the locked level.
    store = StubStore(
        hits=[hit("Checkout was down for an hour.", document_id="doc2")]
    )
    service = RAGService(vector_store=store)
    config = build_config()

    reply = service.query(
        "What happened in that production incident?",
        open_policy(config),
        config,
        registry_docs(doc1="one", doc2="two"),
    )
    assert reply.state == "locked"
    # The questions offered are the closed tier's own: they are its way in,
    # and say nothing about its documents.
    assert reply.challenge_level_id == "two"
    # Knowing a locked level is relevant must not leak a word of what is in it.
    assert reply.sources == []
    assert "checkout" not in reply.answer.lower()


def test_a_question_nothing_can_answer_is_unknown_not_locked():
    """§19: locked and unknown are different claims, and only one is true here.

    A locked level holding documents is not evidence that it holds *this*
    answer. Saying "that's deeper in" about a question the portfolio simply
    cannot answer sends the visitor to earn an unlock that reveals nothing.
    """
    store = StubStore(hits=[])
    service = RAGService(vector_store=store)
    config = build_config()

    reply = service.query(
        "What's your favourite movie?",
        open_policy(config),
        config,
        registry_docs(doc1="one", doc2="two"),
    )
    assert reply.state == "unknown"
    assert reply.challenge_level_id is None


def test_the_locked_probe_never_searches_outside_the_locked_set():
    """The probe widens scope, so its filter is a security boundary too."""
    store = StubStore(hits=[])
    service = RAGService(vector_store=store)
    config = build_config()

    service.query(
        "What happened in that production incident?",
        open_policy(config),
        config,
        registry_docs(doc1="one", doc2="two"),
    )
    # Two searches: the unlocked one that answers, then the locked one that
    # only decides which sentence to say. Never an unscoped search.
    assert store.filters == [["doc1"], ["doc2"]]


# ------------------------------------------------ 2, 19: grounded answering ---


class StubProvider:
    """Generator double. Returns whatever the test told it to."""

    name = "stub"
    available = True

    def __init__(self, answer: Answer) -> None:
        self.answer = answer
        self.last_context = None

    def generate_answer(self, question, passages, context=None):
        self.last_context = context
        return self.answer

    def summarize(self, text):
        return None

    def evaluate_answer(self, question, expected, given):  # pragma: no cover
        raise AssertionError("grading is not part of this test")


@pytest.fixture
def stub_provider(monkeypatch):
    def install(answer: Answer) -> StubProvider:
        provider = StubProvider(answer)
        monkeypatch.setattr("app.rag.query.get_provider", lambda: provider)
        return provider

    return install


def test_weak_matches_are_not_treated_as_evidence(stub_provider):
    """An off-topic question retrieves *something*; that isn't an answer."""
    stub_provider(Answer(text="should never be used"))
    store = StubStore(hits=[hit("Unrelated material.", score=0.04)])
    service = RAGService(vector_store=store)
    config = build_config()

    reply = service.query(
        "What's your favourite movie?",
        open_policy(config),
        config,
        registry_docs(doc1="one"),
    )
    assert reply.state == "unknown"
    assert reply.sources == []


def test_a_generator_reporting_unknown_is_believed_over_the_scores(stub_provider):
    stub_provider(Answer(text="I'm not sure.", cited=[0], state="unknown"))
    store = StubStore(hits=[hit("Loosely related material.")])
    service = RAGService(vector_store=store)
    config = build_config()

    reply = service.query(
        "What was your biggest mistake?",
        open_policy(config),
        config,
        registry_docs(doc1="one"),
    )
    assert reply.state == "unknown"
    assert reply.sources == []  # nothing was used, so nothing is cited


def test_the_generator_receives_the_configured_voice_not_a_hardcoded_one(
    stub_provider,
):
    provider = stub_provider(Answer(text="Sure.", cited=[0]))
    store = StubStore(hits=[hit("Material.")])
    service = RAGService(vector_store=store)
    config = build_config(CONTACTS)

    service.query(
        "What have you built?", open_policy(config), config, registry_docs(doc1="one")
    )
    persona = provider.last_context.persona
    assert persona.name == "Ada"
    assert persona.voice == "Direct, a little dry."
    # Resources are offered as ids, never as URLs the model could copy out.
    assert {r.id for r in provider.last_context.resources} == {"mail", "li", "gh"}


def test_history_reaches_the_generator_trimmed_not_whole(stub_provider):
    provider = stub_provider(Answer(text="Sure.", cited=[0]))
    service = RAGService(vector_store=StubStore(hits=[hit("Material.")]))
    config = build_config()

    history = [Turn("user", f"turn {i}") for i in range(20)]
    service.query(
        "Why?", open_policy(config), config, registry_docs(doc1="one"), history=history
    )
    assert len(provider.last_context.history) <= 4


# ------------------------------------------------- 4, 5, 24: external links ---


def test_a_model_cannot_invent_a_link(stub_provider):
    """Only ids the owner configured survive. Everything else is dropped."""
    stub_provider(
        Answer(
            text="Have a look here.",
            cited=[0],
            resources=["https://evil.example.com", "not-a-real-id"],
        )
    )
    service = RAGService(vector_store=StubStore(hits=[hit("Material.")]))
    config = build_config(CONTACTS)

    reply = service.query(
        "What have you built?", open_policy(config), config, registry_docs(doc1="one")
    )
    assert all(
        action.url in {c.href for c in CONTACTS} for action in reply.actions
    )


def test_a_model_may_offer_a_configured_resource_by_id(stub_provider):
    stub_provider(Answer(text="Here's the code.", cited=[0], resources=["gh"]))
    service = RAGService(vector_store=StubStore(hits=[hit("Material.")]))
    config = build_config(CONTACTS)

    reply = service.query(
        "Where's the source?", open_policy(config), config, registry_docs(doc1="one")
    )
    assert [(a.label, a.url, a.type) for a in reply.actions] == [
        ("GitHub", "https://github.com/ada", "external_link")
    ]


def test_a_disabled_contact_can_never_be_offered(stub_provider):
    contacts = [c.model_copy(update={"enabled": c.id != "gh"}) for c in CONTACTS]
    stub_provider(Answer(text="Here.", cited=[0], resources=["gh"]))
    service = RAGService(vector_store=StubStore(hits=[hit("Material.")]))
    config = build_config(contacts)

    reply = service.query(
        "Where's the code repository?",
        open_policy(config),
        config,
        registry_docs(doc1="one"),
    )
    assert all(action.label != "GitHub" for action in reply.actions)


def test_contact_questions_surface_the_contact_options():
    config = build_config(CONTACTS)
    suggested = resource_service.suggest(config, "How can I contact you?")
    assert suggested
    assert "contact" in suggested[0].topics


def test_a_contact_question_leads_with_the_offer_not_an_apology():
    """§26 Example D: the owner configured contacts, so this is answerable.

    Retrieval finds nothing, because "how do I reach you" is not in any
    document — but saying "I don't have that" while rendering an Email button
    contradicts itself.
    """
    store = StubStore(hits=[])
    service = RAGService(vector_store=store)
    config = build_config(CONTACTS)

    reply = service.query(
        "How can I contact you?",
        open_policy(config),
        config,
        registry_docs(doc1="one", doc2="two"),
    )
    assert reply.state == "answered"
    assert "don't have" not in reply.answer.lower()
    assert [action.label for action in reply.actions][:1] == ["Email"]


def test_a_question_with_no_contact_intent_still_says_it_does_not_know():
    """The offer only replaces the apology when the question asked for it."""
    store = StubStore(hits=[])
    service = RAGService(vector_store=store)
    config = build_config(CONTACTS)

    reply = service.query(
        "What's your favourite movie?",
        open_policy(config),
        config,
        registry_docs(doc1="one", doc2="two"),
    )
    assert reply.state == "unknown"
    assert "don't have" in reply.answer.lower()


def test_employment_questions_prefer_the_career_link():
    config = build_config(CONTACTS)
    labels = [r.label for r in resource_service.suggest(config, "your work history?")]
    assert "LinkedIn" in labels
    assert "GitHub" not in labels


def test_code_questions_prefer_the_code_link():
    config = build_config(CONTACTS)
    labels = [
        r.label
        for r in resource_service.suggest(config, "Can I see the implementation?")
    ]
    assert "GitHub" in labels


def test_no_link_is_offered_when_the_question_does_not_call_for_one():
    config = build_config(CONTACTS)
    assert resource_service.suggest(config, "What is event-driven messaging?") == []


def test_topics_are_configuration_not_a_hardcoded_platform_list():
    """An owner can point any link at any kind of question."""
    contact = ContactLink(
        id="wiki",
        label="My wiki",
        kind="url",
        value="https://wiki.example.com",
        topics=["code", "projects"],
    )
    config = build_config([contact])
    labels = [r.label for r in resource_service.suggest(config, "any open source?")]
    assert labels == ["My wiki"]


# ------------------------------------------- links written in documents ---


LINKED = (
    "## A fun project\n\nI made [Night Garden](https://stars.example.com/) to look "
    "at the stars. The code is at https://github.com/someone/stars."
)


def ask(question, *hits, answer=None, stub=None, contacts=CONTACTS):
    if stub:
        stub(answer)
    config = build_config(contacts)
    return RAGService(vector_store=StubStore(hits=list(hits))).query(
        question, open_policy(config), config, registry_docs(doc1="one", doc2="two")
    )


def test_links_in_a_cited_passage_become_buttons(stub_provider):
    reply = ask(
        "Tell me about Night Garden", hit(LINKED),
        answer=Answer(text="I made [Night Garden](https://stars.example.com/).", cited=[0]),
        stub=stub_provider,
    )
    assert reply.answer == "I made Night Garden."
    assert [(a.label, a.url, a.type) for a in reply.actions[:2]] == [
        ("Night Garden", "https://stars.example.com/", "external_link"),
        ("github.com/someone/stars", "https://github.com/someone/stars", "external_link"),
    ]
    assert "](" not in reply.sources[0].snippet


def test_links_in_a_passage_the_answer_did_not_cite_are_not_offered(stub_provider):
    reply = ask(
        "Tell me about Night Garden", hit(LINKED),
        answer=Answer(text="I like stars.", cited=[]), stub=stub_provider,
    )
    assert all("stars.example.com" not in a.url for a in reply.actions)


def test_a_project_link_replaces_the_contact_with_the_same_name(stub_provider):
    text = "The code for that project is on [GitHub](https://github.com/ada/stars)."
    reply = ask(
        "Where is the code for that project?", hit(text),
        answer=Answer(text="On GitHub.", cited=[0]), stub=stub_provider,
    )
    assert [a.url for a in reply.actions if a.label == "GitHub"] == [
        "https://github.com/ada/stars"
    ]


def test_only_web_links_are_offered_and_never_twice():
    links = resource_service.passage_links([
        "[bad](javascript:alert(1)) [file](file:///etc/passwd) "
        "[One](https://www.example.com/a/) https://example.com/a. "
        "看这里：https://example.com/b。"
    ])
    assert [link.url for link in links] == ["https://www.example.com/a/", "https://example.com/b"]


@pytest.mark.parametrize("question", [
    "What are your salary expectations?",
    "Are you open to new opportunities?",
    "Do you need visa sponsorship?",
    "Can I get your CV or résumé?",
    "你期望薪资多少？",
    "可以要你的简历吗？",
])
def test_a_question_for_the_owner_gets_every_way_to_reach_them(question):
    reply = ask(question)
    # Still a gap in the portfolio, so the owner sees it in the question log.
    assert reply.state == "unknown"
    assert ("ask me directly" in reply.answer) == (question[0] < "z")
    assert {a.label for a in reply.actions} >= {"Email", "LinkedIn", "GitHub"}
    assert ("直接问我" in reply.answer) == (question[0] > "z")


@pytest.mark.parametrize("question", [
    "What's your expected salary?",
    "How much do you make?",
    "What is your notice period?",
    "Can I see your résumé?",
    "How can I hire you?",
    "期望薪资是多少？",
    "你工资多少？",
    "可以看看你的简历吗？",
])
def test_a_sensitive_question_never_reaches_the_documents_or_the_model(question, stub_provider):
    reply = ask(
        question, hit("I earn 1000 a year. Call 555-0100."),
        answer=Answer(text="I earn 1000, call 555-0100.", cited=[0]), stub=stub_provider,
    )
    zh = question[0] > "z"
    assert ("邮箱或 LinkedIn 联系我" if zh else "email or LinkedIn") in reply.answer
    assert "1000" not in reply.answer and "555" not in reply.answer and not reply.sources
    assert [a.label for a in reply.actions] == ["Email", "LinkedIn", "GitHub"]


@pytest.mark.parametrize("question", [
    "Are you open to new opportunities?",
    "Are you looking for a new job?",
    "Do you need visa sponsorship?",
    "现在考虑新的机会吗？",
    "你在找工作吗？",
    "你需要签证吗？",
])
def test_documents_answer_job_and_visa_questions_with_ways_to_reach_the_owner(
    question, stub_provider
):
    reply = ask(
        question, hit("Are you open to new opportunities? Do you need a visa? 新的机会 找工作 签证"),
        answer=Answer(text="Yes, I'm open.", cited=[0]), stub=stub_provider,
    )
    assert reply.state == "answered" and reply.answer == "Yes, I'm open."
    assert [a.label for a in reply.actions] == ["Email", "LinkedIn", "GitHub"]


@pytest.mark.parametrize("question", [
    "What experience is on your resume?",
    "What skills do you have on your resume?",
    "When did you start programming?",
    "What do you do for work?",
    "你的工作内容是什么？",
    "你的第一份工作怎么样？",
    "亲戚问工资怎么回答？",
])
def test_ordinary_work_questions_are_not_sensitive(question):
    assert not resource_service.is_sensitive_question(question)


def test_a_sensitive_question_without_any_contacts_is_answered_as_usual(stub_provider):
    reply = ask(
        "What is your salary?", hit("My salary is a secret."),
        answer=Answer(text="It's a secret.", cited=[0]), stub=stub_provider, contacts=[],
    )
    assert reply.answer == "It's a secret."


def test_someone_upset_about_pay_is_not_sent_to_the_contact_page():
    reply = ask("I'm so depressed about my salary")
    assert "ask me directly" not in reply.answer


@pytest.mark.parametrize("question", ["你怎么和同事合作？", "我想参加你的游戏", "两者有什么联系？"])
def test_ordinary_chinese_questions_are_not_taken_for_contact(question):
    assert not resource_service.is_contact_question(question)


def test_a_chinese_contact_question_is_answered_in_chinese():
    reply = ask("怎么联系你？")
    assert reply.state == "answered"
    assert "联系我" in reply.answer
    assert reply.actions[0].label == "Email"


# --------------------------------------------------- 10, 24: question log ---


@pytest.fixture
def log(tmp_path) -> QuestionLog:
    return QuestionLog(directory=tmp_path)


def test_a_question_is_stored_with_its_state_and_time(log):
    record = log.record("What do you build?", state="answered", provider="local")
    assert record.question == "What do you build?"
    assert record.answered is True
    assert record.asked_at
    assert log.all()[0].id == record.id


def test_unanswered_questions_are_the_ones_that_stand_out(log):
    log.record("Answered one", state="answered")
    log.record("Missing one", state="unknown")
    log.record("Deeper one", state="locked")

    stats = log.stats()
    assert stats["total"] == 3
    assert stats["answered"] == 1
    assert stats["unanswered"] == 2
    assert stats["locked"] == 1

    unanswered = log.search(status="unanswered")
    assert {r.question for r in unanswered} == {"Missing one", "Deeper one"}


def test_repeated_questions_are_counted_so_a_gap_is_obvious(log):
    for text in ("What was your biggest incident?", "what was your BIGGEST incident?"):
        log.record(text, state="unknown")
    log.record("Something else", state="unknown")

    most_asked = log.stats()["most_asked"]
    assert most_asked and most_asked[0]["count"] == 2


def test_the_log_is_searchable_by_text(log):
    log.record("Tell me about Kafka", state="answered")
    log.record("Tell me about Postgres", state="answered")
    assert [r.question for r in log.search(text="kafka")] == ["Tell me about Kafka"]


def test_a_visitor_is_a_salted_hash_not_an_identifier(log):
    record = log.record("Hello?", state="answered", visitor_id="browser-abc")
    assert record.visitor
    assert "browser-abc" not in record.visitor
    # Stable, so one visitor's questions still group together.
    assert record.visitor == anonymous_id("browser-abc")
    assert anonymous_id("browser-abc") != anonymous_id("browser-xyz")


def test_no_visitor_id_stores_no_visitor(log):
    assert log.record("Hello?", state="answered").visitor == ""


def test_a_corrupt_line_does_not_take_the_log_down(log):
    log.record("Fine", state="answered")
    with log.path.open("a", encoding="utf-8") as handle:
        handle.write("{not json\n")
    log.record("Also fine", state="answered")

    assert [r.question for r in log.all()] == ["Also fine", "Fine"]
