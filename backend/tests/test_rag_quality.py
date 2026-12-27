"""RAG quality and boundary tests that need no embedding model and no API key.

The evaluation corpus (`test_rag_evaluation.py`) measures behaviour end to end
with real embeddings. These pin the rules underneath it with fixed scores, so
they run everywhere and fail for one reason at a time:

  * evidence: what makes a chunk evidence rather than a neighbour
  * unknown vs locked, including a weak open match against a strong locked one
  * the provider never sees, and can never cite, anything outside scope
  * follow-ups: bounded, pronoun-aware, and reset by a standalone question
  * links: only configured destinations, only http(s) and mailto
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.llm.base import Answer  # noqa: E402
from app.llm.local_provider import LocalProvider  # noqa: E402
from app.portfolio.models import (  # noqa: E402
    Challenge, ContactLink, Footer, Level, PortfolioConfig, PortfolioSettings,
)
from app.portfolio.progress import Progress  # noqa: E402
from app.rag import evidence  # noqa: E402
from app.rag.access import build_policy  # noqa: E402
from app.rag.conversation import Turn, condense, is_follow_up  # noqa: E402
from app.rag.query import RAGService  # noqa: E402
from app.services.document_parser import Chunk, chunk_sections  # noqa: E402

# ------------------------------------------------------------- fixtures ---

DOCS = {"open-doc": "open", "deep-doc": "deep", "secret-doc": "hidden"}


class Registry:
    def list_documents(self):
        return [{"id": d, "level_id": lv} for d, lv in DOCS.items()]


class Store:
    """Honours the access filter like the real store; fixed scores; IDF over all hits."""

    def __init__(self, hits):
        self.hits = hits
        self.filters = []

    def query(self, question, top_k=None, allowed_document_ids=None):
        self.filters.append(allowed_document_ids)
        if allowed_document_ids is None:
            return list(self.hits)
        return [h for h in self.hits if h["document_id"] in set(allowed_document_ids)]

    def term_weights(self):
        return evidence.TermWeights.from_texts([evidence.chunk_label(h) for h in self.hits])


def hit(text, document_id, score, section=""):
    return {"text": text, "document_id": document_id, "filename": f"{document_id}.md",
            "section": section, "title": "", "chunk_index": 0, "score": score}


def config(levels_enabled=True, contacts=None) -> PortfolioConfig:
    return PortfolioConfig(
        settings=PortfolioSettings(levels_enabled=levels_enabled),
        footer=Footer(contacts=contacts or []),
        levels=[
            Level(id="open", name="Open", order=1, access="public"),
            Level(id="deep", name="Deep", order=2, access="challenge",
                  challenges=[Challenge(id="q", type="yes_no", prompt="?", expected="yes")]),
            Level(id="hidden", name="Hidden", order=3, access="invitation"),
        ],
    )


class Recorder:
    """A provider double. `name` decides whether it counts as a judging model."""

    def __init__(self, name="stub", answer=None):
        self.name = name
        self.answer = answer
        self.passages = []
        self.calls = 0
        self.context = None

    def generate_answer(self, question, passages, context=None):
        self.calls += 1
        self.context = context
        self.passages = list(passages)
        if self.answer is not None:
            return self.answer
        return LocalProvider().generate_answer(question, passages)


def ask(question, hits, monkeypatch, *, provider=None, cfg=None, history=None, progress=None):
    cfg = cfg or config()
    provider = provider or Recorder(name="local")
    monkeypatch.setattr("app.rag.query.get_provider", lambda: provider)
    store = Store(hits)
    policy = build_policy(cfg, Registry(), progress or Progress())
    reply = RAGService(vector_store=store).query(
        question, policy, cfg, {d: {"level_id": lv} for d, lv in DOCS.items()}, history=history
    )
    return reply, provider, store


# Filler chunks so IDF has something to compare against, as a real index does.
FILLER = [
    hit("They are a software developer who works on backend systems.", "open-doc", 0.05, "Profile"),
    hit("They work with Python and PostgreSQL every day at work.", "open-doc", 0.04, "Stack"),
    hit("Outside work they run and build furniture.", "secret-doc", 0.03, "Outside work"),
]

# ------------------------------------------------------------- evidence ---


def test_terms_stem_lightly_and_keep_domain_words():
    assert evidence.terms("They studied and owned the events") == {"study", "own", "event"}
    # No domain blacklist: "developer" is a content word; IDF decides its weight.
    assert "developer" in evidence.terms("What did the developer do?")
    assert evidence.terms("What did they do?") == set()


def test_chinese_text_counts_as_overlapping_character_pairs():
    assert evidence.terms("你最喜欢吃什么？") == {"你最", "最喜", "喜欢", "欢吃", "吃什", "什么"}
    assert evidence.terms("用 Python 写") == {"python"}  # a lone character is no term
    weights = evidence.TermWeights.from_texts(
        ["你最喜欢吃什么？我最喜欢吃火锅。", "你最喜欢的书是哪本？红楼梦。", "Experience at Acme"]
    )
    right = evidence.lexical_support("你最喜欢吃什么", "你最喜欢吃什么？我最喜欢吃火锅。", weights)
    wrong = evidence.lexical_support("你最喜欢吃什么", "你最喜欢的书是哪本？红楼梦。", weights)
    assert right == pytest.approx(1.0)
    assert wrong < 0.5


def test_a_missing_rare_word_outweighs_a_shared_common_one():
    weights = evidence.TermWeights.from_texts(
        ["software developer backend", "software developer frontend", "developer intern selenium"]
    )
    generic = evidence.lexical_support("developer intern", "software developer backend", weights)
    specific = evidence.lexical_support("developer intern", "developer intern selenium", weights)
    assert specific == pytest.approx(1.0)
    assert generic < 0.5 < specific


def test_a_word_the_portfolio_never_uses_makes_the_question_unanswerable_lexically():
    weights = evidence.TermWeights.from_texts(["python fastapi postgres", "react d3 typescript"])
    assert evidence.lexical_support("kubernetes", "python fastapi postgres", weights) == 0.0


def test_the_evidence_rule():
    # Generic topical similarity with no shared distinctive words: weak.
    assert not evidence.is_strong(0.34, 0.0, gap=0.05)
    # Moderate similarity plus real lexical support: strong.
    assert evidence.is_strong(0.30, 0.6, gap=0.0)
    # A close paraphrase stands on similarity alone.
    assert evidence.is_strong(0.50, 0.0, gap=0.0)
    # A distinctive paraphrase — clearly ahead of every other document.
    assert evidence.is_strong(0.32, 0.0, gap=0.2)
    # Below the noise floor nothing counts...
    assert not evidence.is_strong(0.15, 1.0, gap=0.3)
    # ...unless the chunk contains every word of a specific question.
    assert evidence.is_strong(0.15, 1.0, gap=0.0, specific=True)


def test_common_words_are_not_distinctive():
    weights = evidence.TermWeights.from_texts(
        ["work alpha", "work beta", "work gamma", "work delta", "study epsilon", "zeta"]
    )
    assert not weights.distinctive("work")
    assert weights.distinctive("study")
    assert weights.distinctive("never-seen")


# ------------------------------------------------------ unknown vs locked ---


def test_a_generic_open_match_is_not_quoted_as_an_answer(monkeypatch):
    # Realistic neighbours: in a real index, other chunks about the same person
    # sit around 0.2-0.3 for a question like this, so nothing stands out.
    hits = FILLER + [
        hit("They are a software developer who works on backend systems.", "open-doc", 0.33),
        hit("They prefer small, reviewable changes.", "open-doc", 0.27, "How they work"),
        hit("Currently open to new backend roles.", "open-doc", 0.24, "Availability"),
    ]
    reply, provider, _ = ask("What did they do as an intern?", hits, monkeypatch)
    assert reply.state == "unknown"
    assert reply.sources == []
    assert provider.calls == 0  # the local processor is never handed weak evidence


def test_strong_locked_beats_weak_open(monkeypatch):
    hits = FILLER + [
        hit("They are a software developer.", "open-doc", 0.30),
        hit("A twelve-month internship writing Selenium tests.", "deep-doc", 0.55, "Developer Intern"),
    ]
    reply, provider, _ = ask("What did they do as a developer intern?", hits, monkeypatch)
    assert reply.state == "locked"
    assert reply.sources == []
    assert "Selenium" not in reply.answer and "internship" not in reply.answer
    assert provider.calls == 0


def test_a_clearly_better_locked_answer_overrides_a_decent_open_one(monkeypatch):
    hits = FILLER + [
        hit("Software developer building backend services.", "open-doc", 0.40, "Profile"),
        hit("Developer intern: wrote Selenium tests.", "deep-doc", 0.62, "Developer Intern"),
    ]
    reply, _, _ = ask("What did they do as a developer intern?", hits, monkeypatch)
    assert reply.state == "locked"


def test_a_good_open_answer_is_kept_when_locked_is_only_slightly_better(monkeypatch):
    hits = FILLER + [
        hit("Their stack is Python and PostgreSQL.", "open-doc", 0.55, "Stack"),
        hit("Harbor also used Python and PostgreSQL.", "deep-doc", 0.60),
    ]
    reply, _, _ = ask("What stack do they use, Python?", hits, monkeypatch)
    assert reply.state == "answered"
    assert {s.document_id for s in reply.sources} == {"open-doc"}


def test_weak_locked_evidence_does_not_claim_hidden_depth(monkeypatch):
    hits = FILLER + [hit("Loosely related operations notes.", "deep-doc", 0.24)]
    reply, _, _ = ask("What is their current salary?", hits, monkeypatch)
    assert reply.state == "unknown"
    assert "Deep" not in reply.answer


def test_a_secret_level_is_never_advertised(monkeypatch):
    hits = FILLER + [hit("Trail running and woodworking on weekends.", "secret-doc", 0.7, "Hobbies")]
    reply, _, _ = ask("What are their hobbies, trail running?", hits, monkeypatch)
    assert reply.state == "unknown"
    assert "Hidden" not in reply.answer


def test_request_phrasing_is_not_treated_as_the_subject():
    assert evidence.terms("Who are you, in one paragraph?") == set()
    assert evidence.terms("Briefly explain the Kafka choice") == {"kafka", "choice"}


def test_the_owners_profile_answers_who_are_you_before_any_lock(monkeypatch):
    from app.portfolio.models import Owner

    cfg = config()
    cfg.owner = Owner(name="Taylor", headline="Backend developer", bio="I build quiet systems.")
    hits = FILLER + [hit("A paragraph about craft and paragraphs.", "deep-doc", 0.5, "Craft")]
    reply, _, _ = ask("Who are you, in one paragraph?", hits, monkeypatch, cfg=cfg)
    assert reply.state == "answered"
    assert reply.answer.startswith("I'm Taylor — Backend developer.")


def test_knowledge_mode_searches_everything_and_never_probes_locks(monkeypatch):
    hits = FILLER + [hit("A twelve-month internship writing Selenium tests.", "deep-doc", 0.6, "Developer Intern")]
    reply, _, store = ask("What did they do as an intern?", hits, monkeypatch, cfg=config(levels_enabled=False))
    assert reply.state == "answered"
    assert [s.document_id for s in reply.sources] == ["deep-doc"]
    # One search, no locked probe: open and challenge tiers are searchable,
    # but an invitation tier stays closed even in knowledge mode.
    assert store.filters == [["open-doc", "deep-doc"]]


# ------------------------------------------- provider and citation boundary ---


def test_a_judging_model_may_read_borderline_evidence_but_never_locked(monkeypatch):
    provider = Recorder(name="openai", answer=Answer(text="Not something I cover.", state="unknown"))
    hits = FILLER + [
        hit("They are a software developer.", "open-doc", 0.25),
        hit("LOCKED: internship details.", "deep-doc", 0.26),
    ]
    reply, provider, _ = ask("What is their favourite colour?", hits, monkeypatch, provider=provider)
    assert provider.calls == 1
    assert {p.document_id for p in provider.passages} <= {"open-doc"}
    assert all("LOCKED" not in p.text for p in provider.passages)
    assert reply.state == "unknown" and reply.sources == []


def test_a_model_cannot_cite_a_passage_it_was_not_given(monkeypatch):
    provider = Recorder(name="openai", answer=Answer(text="An answer.", cited=[0, 7, -1, 99]))
    hits = FILLER + [hit("Their stack is Python and PostgreSQL.", "open-doc", 0.6, "Stack"),
                     hit("LOCKED stack notes", "deep-doc", 0.5)]
    reply, provider, _ = ask("What stack do they use?", hits, monkeypatch, provider=provider)
    supplied = {p.document_id for p in provider.passages}
    assert reply.state == "answered"
    assert {s.document_id for s in reply.sources} <= supplied <= {"open-doc"}


def test_citations_trace_back_to_retrieved_open_chunks(monkeypatch):
    text = "Their stack is Python and PostgreSQL, deployed on Linux."
    hits = FILLER + [hit(text, "open-doc", 0.6, "Stack")]
    reply, _, _ = ask("What stack do they use?", hits, monkeypatch)
    assert reply.state == "answered"
    (source,) = reply.sources
    assert source.document_id == "open-doc"
    assert source.level_id == "open"
    assert source.snippet in text or text.startswith(source.snippet)


def test_an_unknown_answer_cites_nothing(monkeypatch):
    reply, _, _ = ask("What is their visa status?", FILLER, monkeypatch)
    assert reply.state == "unknown" and reply.sources == []


# ------------------------------------------------------------ follow-ups ---


def test_owner_pronouns_do_not_make_a_question_a_follow_up():
    assert not is_follow_up("What do they do outside of work?")
    assert not is_follow_up("Where did she study?")


@pytest.mark.parametrize("question", ["Why did they choose it?", "What did they build there?", "How did that go?"])
def test_references_to_the_last_topic_are_follow_ups(question):
    assert is_follow_up(question)


def test_a_technology_reference_resolves_against_the_last_turn():
    history = [Turn("user", "What carries events in Harbor?"), Turn("assistant", "Events flow through Kafka.")]
    widened = condense("Why did they choose it?", history)
    assert "Kafka" in widened and "Harbor" in widened
    assert widened.endswith("Why did they choose it?")


def test_a_standalone_question_resets_the_topic():
    history = [Turn("user", "Tell me about Harbor."), Turn("assistant", "Harbor tracks shipments.")]
    assert condense("What do they do outside of work?", history) == "What do they do outside of work?"


def test_a_new_conversation_has_no_carried_context():
    assert condense("Why did they choose it?", []) == "Why did they choose it?"


def test_context_stays_bounded_however_long_the_chat():
    history = [Turn("user", f"Tell me about project {i} " * 20) for i in range(50)]
    assert len(condense("Why that one?", history)) < 400


# ----------------------------------------------------- chunk provenance ---


def test_chunks_follow_headings_and_carry_them():
    chunks = chunk_sections(
        "# Harbor\n\n## Architecture\n\nKafka carries events.\n\n## Hardest problem\n\nDuplicate webhooks.",
        chunk_size=800, overlap=0,
    )
    assert [(c.section, c.title) for c in chunks] == [("Architecture", "Harbor"), ("Hardest problem", "Harbor")]
    assert chunks[0].embedding_text().startswith("Harbor — Architecture\n")
    assert "Duplicate" not in chunks[0].text  # sections are never merged


def test_text_without_headings_chunks_as_before():
    chunks = chunk_sections("Just prose. " * 10, chunk_size=800, overlap=0)
    assert len(chunks) == 1 and chunks[0].section == "" and chunks[0].embedding_text() == chunks[0].text


def test_every_stored_chunk_traces_to_its_document():
    from app.rag.vector_store import VectorStore

    class FakeCollection:
        def add(self, **kwargs):
            self.kwargs = kwargs

    store = VectorStore.__new__(VectorStore)
    store.collection = FakeCollection()

    class Embedder:
        def embed_texts(self, texts):
            self.texts = texts
            return [[0.0] for _ in texts]

    embedder = Embedder()
    monkey = type(store).embedder
    try:
        type(store).embedder = property(lambda self: embedder)
        store.add_chunks("doc-1", "harbor.md", [Chunk("Kafka carries events.", "Architecture", "Harbor")])
    finally:
        type(store).embedder = monkey

    kwargs = store.collection.kwargs
    assert kwargs["ids"] == ["doc-1:0"]
    assert kwargs["metadatas"][0] == {
        "document_id": "doc-1", "filename": "harbor.md", "chunk_index": 0,
        "section": "Architecture", "title": "Harbor",
    }
    assert kwargs["documents"] == ["Kafka carries events."]  # stored text stays the body
    assert embedder.texts == ["Harbor — Architecture\nKafka carries events."]


def test_chunking_changes_flag_existing_indexes_for_reindex():
    from app.services.ai_config import CHUNKING_VERSION, AIConfig

    config = AIConfig(provider="auto", api_key="", model="m", embedding_model="e", use_local_embeddings=False)
    assert config.embedding_signature.endswith(CHUNKING_VERSION)


# ---------------------------------------------------- contacts and links ---


@pytest.mark.parametrize(
    "value",
    ["javascript:alert(1)", "JAVASCRIPT:alert(1)", " javascript:alert(1)", "data:text/html,<b>x</b>",
     "vbscript:msgbox(1)", "file:///etc/passwd", "//evil.example", "mailto:x@y.z", "ftp://files.example"],
)
def test_a_link_contact_only_accepts_http_or_https(value):
    with pytest.raises(ValueError):
        ContactLink(id="x", label="X", kind="url", value=value)


def test_an_email_contact_can_only_ever_render_as_mailto():
    contact = ContactLink(id="e", label="Email", kind="email", value="taylor@taylor.example")
    assert contact.href == "mailto:taylor@taylor.example"
    with pytest.raises(ValueError):
        ContactLink(id="e", label="Email", kind="email", value="javascript:alert(1)")


CONTACTS = [
    ContactLink(id="email", label="Email", kind="email", value="t@t.example", icon="email"),
    ContactLink(id="linkedin", label="LinkedIn", kind="url", value="https://linkedin.com/in/t", icon="linkedin"),
    ContactLink(id="github", label="GitHub", kind="url", value="https://github.com/t", icon="github"),
    ContactLink(id="website", label="Website", kind="url", value="https://t.example", icon="website"),
]


@pytest.mark.parametrize(
    "question,expected",
    [
        ("How do I email them?", "mailto:t@t.example"),
        ("Can I connect on LinkedIn?", "https://linkedin.com/in/t"),
        ("Where is their GitHub?", "https://github.com/t"),
        ("Do they have a personal website?", "https://t.example"),
    ],
)
def test_contact_and_resource_questions_offer_the_configured_link(question, expected, monkeypatch):
    reply, _, _ = ask(question, FILLER, monkeypatch, cfg=config(contacts=CONTACTS))
    urls = [a.url for a in reply.actions]
    assert expected in urls
    assert set(urls) <= {c.href for c in CONTACTS}


def test_no_configured_contacts_means_no_links(monkeypatch):
    reply, _, _ = ask("How can I contact them?", FILLER, monkeypatch, cfg=config(contacts=[]))
    assert reply.actions == []


def test_a_model_supplied_link_or_id_never_becomes_an_action(monkeypatch):
    provider = Recorder(name="openai", answer=Answer(
        text="Here.", cited=[0], resources=["javascript:alert(1)", "https://evil.example", "nope", "github"]))
    hits = FILLER + [hit("Their stack is Python and PostgreSQL.", "open-doc", 0.6, "Stack")]
    reply, _, _ = ask("What stack do they use?", hits, monkeypatch, provider=provider, cfg=config(contacts=CONTACTS))
    assert [a.url for a in reply.actions] == ["https://github.com/t"]


def test_a_question_naming_a_configured_resource_is_answered_with_it(monkeypatch):
    reply, _, _ = ask("Can I see your LinkedIn?", FILLER, monkeypatch, cfg=config(contacts=CONTACTS))
    assert reply.state == "answered"
    assert "don't have" not in reply.answer
    assert [a.url for a in reply.actions] == ["https://linkedin.com/in/t"]


def test_naming_an_unconfigured_platform_offers_nothing(monkeypatch):
    reply, _, _ = ask("Can I see your Mastodon?", FILLER, monkeypatch, cfg=config(contacts=CONTACTS))
    assert all("mastodon" not in a.url for a in reply.actions)
    assert reply.state == "unknown"


class Failing(Recorder):
    def generate_answer(self, question, passages, context=None):
        self.calls += 1
        self.passages = list(passages)
        raise RuntimeError("provider down")


def test_a_provider_outage_never_turns_weak_evidence_into_a_quote(monkeypatch):
    hits = FILLER + [hit("They are a software developer.", "open-doc", 0.25)]
    reply, provider, _ = ask("What is their favourite colour?", hits, monkeypatch, provider=Failing(name="openai"))
    assert provider.calls == 1  # the model was asked to judge...
    assert reply.state == "unknown" and reply.sources == []  # ...and its absence isn't a licence to quote


def test_a_provider_outage_on_strong_evidence_still_answers_locally(monkeypatch):
    hits = FILLER + [hit("Their stack is Python and PostgreSQL.", "open-doc", 0.6, "Stack")]
    reply, _, _ = ask("What stack do they use?", hits, monkeypatch, provider=Failing(name="openai"))
    assert reply.state == "answered" and reply.provider == "local"
    assert [s.document_id for s in reply.sources] == ["open-doc"]


# ----------------------------------------------------------- daily AI cap ---


@pytest.fixture
def cap_of_one(monkeypatch):
    from app.llm import factory
    monkeypatch.setattr("app.config.settings.ai_daily_limit", 1)
    factory.daily_cap.reset()
    yield factory.daily_cap
    factory.daily_cap.reset()


def test_past_the_daily_cap_strong_evidence_is_quoted_without_the_model(monkeypatch, cap_of_one):
    hits = FILLER + [hit("Their stack is Python and PostgreSQL.", "open-doc", 0.6, "Stack")]
    model = Recorder(name="openai", answer=Answer(text="Python and PostgreSQL.", cited=[0]))
    first, _, _ = ask("What stack do they use?", hits, monkeypatch, provider=model)
    second, _, _ = ask("What stack do they use?", hits, monkeypatch, provider=model)
    assert model.calls == 1
    assert first.provider == "openai"
    assert second.state == "answered" and second.provider == "local"
    assert [s.document_id for s in second.sources] == ["open-doc"]


def test_past_the_daily_cap_weak_evidence_is_not_quoted(monkeypatch, cap_of_one):
    hits = FILLER + [hit("They are a software developer.", "open-doc", 0.25)]
    model = Recorder(name="openai", answer=Answer(text="Not covered.", state="unknown"))
    ask("What is their favourite colour?", hits, monkeypatch, provider=model)
    reply, _, _ = ask("What is their favourite colour?", hits, monkeypatch, provider=model)
    assert model.calls == 1
    assert reply.state == "unknown" and reply.sources == []


def test_questions_the_model_never_sees_do_not_use_the_cap(monkeypatch, cap_of_one):
    serious = config(contacts=CONTACTS)
    serious.settings.tone = "professional"  # nothing to joke about, so nothing to ask
    ask("hello", FILLER, monkeypatch, provider=Recorder(name="openai"))
    ask("What is their favourite colour?", FILLER, monkeypatch, provider=Recorder(name="openai"), cfg=serious)
    ask("How do I contact you?", FILLER, monkeypatch, provider=Recorder(name="openai"), cfg=config(contacts=CONTACTS))
    assert cap_of_one.used_today() == 0
