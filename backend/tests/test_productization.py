"""Checks for the reusable-product boundaries.

A different person must be able to clone this, name their own portfolio, and
publish it without editing source. That rests on a handful of properties:

  * the site has a neutral default name, and one setting names it everywhere
  * the site and its owner are separate, and neither is invented
  * Quick Setup drafts an identity but never overwrites one unasked
  * a provider failure degrades for visitors but is visible to the owner
  * a forged or mangled progress token is harmless, however it is mangled
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.llm.base import Answer, GenerationContext, Passage, Persona  # noqa: E402
from app.portfolio.defaults import default_config  # noqa: E402
from app.portfolio.models import (  # noqa: E402
    DEFAULT_SITE_NAME,
    Branding,
    Challenge,
    Level,
    Owner,
    PortfolioConfig,
    PortfolioSettings,
)
from app.portfolio.progress import Progress  # noqa: E402
from app.rag.access import build_policy  # noqa: E402
from app.rag.query import RAGService  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------- helpers ---


class Registry:
    def __init__(self, documents: dict[str, str]) -> None:
        self.documents = documents

    def list_documents(self):
        return [{"id": d, "level_id": lv} for d, lv in self.documents.items()]


class LeakyStore:
    """A vector store that ignores its access filter entirely.

    The real store filters inside the search; this one simulates that
    guarantee breaking, to prove the query layer still refuses locked hits.
    """

    def __init__(self, hits):
        self.hits = hits

    def query(self, question, top_k=None, allowed_document_ids=None):
        return list(self.hits)


def _hit(text, document_id, score=0.7):
    return {"text": text, "document_id": document_id, "filename": f"{document_id}.md",
            "chunk_index": 0, "score": score}


def gated_config(**owner) -> PortfolioConfig:
    return PortfolioConfig(
        settings=PortfolioSettings(levels_enabled=True),
        branding=Branding(site_name="Northwind Notes"),
        owner=Owner(**owner),
        levels=[
            Level(id="open", name="Open", order=1, access="public"),
            Level(id="deep", name="Deep", order=2, access="challenge",
                  challenges=[Challenge(id="q", type="yes_no", prompt="?", expected="yes")]),
        ],
    )


class RecordingProvider:
    name = "stub"
    available = True

    def __init__(self, answer=None, error=None):
        self.answer = answer or Answer(text="An answer.", cited=[0])
        self.error = error
        self.context: GenerationContext | None = None
        self.passages: list[Passage] = []

    def generate_answer(self, question, passages, context=None):
        self.context = context
        self.passages = list(passages)
        if self.error:
            raise self.error
        return self.answer


# ----------------------------------------------------- 1-3: site identity ---


def test_the_default_site_name_is_generic():
    assert DEFAULT_SITE_NAME == "My Portfolio"
    assert Branding().site_name == DEFAULT_SITE_NAME
    assert default_config().branding.site_name == DEFAULT_SITE_NAME


def test_the_repo_seed_names_no_product_and_no_person():
    seed = json.loads((ROOT / "config" / "portfolio.json").read_text(encoding="utf-8"))
    assert seed["branding"]["site_name"] == DEFAULT_SITE_NAME
    assert seed["owner"]["name"] == ""
    assert "atlas" not in json.dumps(seed).lower()


def test_no_old_product_name_ships_in_the_app():
    """The old working name must never reach a visitor or a fresh install."""
    shipped = [ROOT / "frontend", ROOT / "backend" / "app", ROOT / "config", ROOT / "content"]
    found = [
        str(path.relative_to(ROOT))
        for folder in shipped
        for path in folder.rglob("*")
        if path.is_file()
        and path.suffix in {".py", ".js", ".css", ".html", ".json", ".md", ".sql"}
        and "atlas" in path.read_text(encoding="utf-8", errors="ignore").lower()
    ]
    assert found == []


def test_a_blank_site_name_falls_back_instead_of_emptying_the_title():
    assert Branding(site_name="   ").site_name == DEFAULT_SITE_NAME


def test_legacy_config_keys_migrate_to_site_and_owner(tmp_path):
    from app.portfolio.store import PortfolioStore

    (tmp_path / "portfolio.json").write_text(
        json.dumps({"branding": {"portfolio_name": "Old Name", "display_name": "Ada"}}),
        encoding="utf-8",
    )
    config = PortfolioStore(directory=tmp_path).load()
    assert config.branding.site_name == "Old Name"
    assert config.owner.name == "Ada"


def test_migration_never_overwrites_an_explicit_new_value(tmp_path):
    from app.portfolio.store import PortfolioStore

    (tmp_path / "portfolio.json").write_text(
        json.dumps({
            "branding": {"site_name": "New", "portfolio_name": "Old", "display_name": "Legacy"},
            "owner": {"name": "Current"},
        }),
        encoding="utf-8",
    )
    config = PortfolioStore(directory=tmp_path).load()
    assert config.branding.site_name == "New"
    assert config.owner.name == "Current"


# --------------------------------------------------------- 4: the persona ---


def test_the_assistant_represents_the_owner_not_a_product():
    from app.llm.prompts import persona_block

    block = persona_block(Persona(site_name="Northwind Notes", name="Ada Park"))
    assert "representing the owner" in block
    assert "Portfolio name: Northwind Notes" in block
    assert "Owner name: Ada Park" in block
    assert "You are Northwind Notes" not in block


def test_an_unconfigured_owner_name_is_stated_as_unknown_not_invented():
    from app.llm.prompts import persona_block

    block = persona_block(Persona(site_name="Northwind Notes"))
    assert "not configured" in block
    assert "Do not invent" in block


def test_the_owner_name_never_falls_back_to_the_site_name():
    provider = RecordingProvider()
    config = gated_config()
    service = RAGService(vector_store=LeakyStore([_hit("Evidence.", "a")]))
    import app.rag.query as query_module

    original = query_module.get_provider
    query_module.get_provider = lambda: provider
    try:
        service.query("What do you do?", build_policy(config, Registry({"a": "open"}), Progress()),
                      config, {"a": {"level_id": "open"}})
    finally:
        query_module.get_provider = original

    persona = provider.context.persona
    assert persona.site_name == "Northwind Notes"
    assert persona.name == ""


def test_the_answer_rules_forbid_document_speak():
    from app.llm.prompts import ANSWER_RULES

    for phrase in ("according to the documents", "the provided context"):
        assert phrase in ANSWER_RULES  # named, so the model is told not to say it
    assert "Never write" in ANSWER_RULES


# ------------------------------------------------ 6: the retrieval boundary ---


def test_a_locked_hit_is_dropped_even_if_the_store_ignores_its_filter(monkeypatch):
    provider = RecordingProvider(Answer(text="From the open level.", cited=[0, 1]))
    monkeypatch.setattr("app.rag.query.get_provider", lambda: provider)

    config = gated_config()
    docs = {"open-doc": "open", "locked-doc": "deep"}
    policy = build_policy(config, Registry(docs), Progress())
    store = LeakyStore([_hit("LOCKED SECRET", "locked-doc", 0.9), _hit("Open fact.", "open-doc")])

    reply = RAGService(vector_store=store).query(
        "anything", policy, config, {d: {"level_id": lv} for d, lv in docs.items()}
    )

    assert [s.document_id for s in reply.sources] == ["open-doc"]
    assert "LOCKED SECRET" not in reply.answer
    # Nothing locked was among what the generator was allowed to read.
    assert [p.document_id for p in provider.passages] == ["open-doc"]


def test_knowledge_mode_intentionally_searches_everything():
    config = gated_config()
    config.settings.levels_enabled = False
    policy = build_policy(config, Registry({"a": "open", "b": "deep"}), Progress())
    assert policy.unrestricted
    assert policy.filter_for_store() is None


@pytest.mark.parametrize(
    "token",
    [
        "é.é",                                 # non-ASCII in both halves
        "eyJzIjp7fX0.☃",                       # non-ASCII signature
        "☃☃☃.deadbeef",                        # non-ASCII payload
        "....",                                # all separators
        "a" * 4000 + ".b",                     # long garbage
    ],
)
def test_a_mangled_progress_token_is_empty_progress_not_an_error(token):
    from app.portfolio import progress

    decoded = progress.decode(token)
    assert decoded.solved == {}


# ------------------------------------------ 12: unknown vs locked, honestly ---


class ScoredStore:
    """Honours the filter, like the real store, with fixed per-document scores."""

    def __init__(self, hits):
        self.hits = hits

    def query(self, question, top_k=None, allowed_document_ids=None):
        if allowed_document_ids is None:
            return list(self.hits)
        return [h for h in self.hits if h["document_id"] in set(allowed_document_ids)]


def _ask_gated(question, hits, config=None):
    config = config or gated_config()
    docs = {"open-doc": "open", "locked-doc": "deep"}
    policy = build_policy(config, Registry(docs), Progress())
    return RAGService(vector_store=ScoredStore(hits)).query(
        question, policy, config, {d: {"level_id": lv} for d, lv in docs.items()}
    )


def test_a_weak_locked_match_is_not_claimed_as_hidden_depth():
    # 0.22 clears the answer floor but not the bar for "there's more further in".
    reply = _ask_gated("Who knows?", [_hit("Loosely related.", "locked-doc", 0.22)])
    assert reply.state == "unknown"
    assert "Deep" not in reply.answer


def test_a_strong_locked_match_is_still_offered_as_locked():
    reply = _ask_gated("What's deeper?", [_hit("Clearly relevant.", "locked-doc", 0.5)])
    assert reply.state == "locked"
    assert reply.sources == []
    assert "Clearly relevant." not in reply.answer


def test_a_marginal_quote_does_not_hide_a_clear_locked_answer():
    reply = _ask_gated(
        "What did you do as an intern?",
        [_hit("Loosely related intro.", "open-doc", 0.2), _hit("The intern role.", "locked-doc", 0.46)],
    )
    assert reply.state == "locked"
    assert reply.sources == []
    assert "The intern role." not in reply.answer and "Loosely related" not in reply.answer


def test_a_good_accessible_answer_is_never_second_guessed(monkeypatch):
    monkeypatch.setattr("app.rag.query.get_provider", lambda: RecordingProvider())
    reply = _ask_gated(
        "What's open?",
        [_hit("Open answer.", "open-doc", 0.4), _hit("Also locked.", "locked-doc", 0.6)],
    )
    assert reply.state == "answered"
    assert [s.document_id for s in reply.sources] == ["open-doc"]


def test_local_quotes_leave_markdown_headings_out():
    from app.llm.local_provider import LocalProvider

    text = (
        "# Introduction\n\n## Profile\n\nI studied hospitality and graphic design. "
        "That mix is deliberate. It shapes what I build. It also shapes how."
    )
    answer = LocalProvider().generate_answer(
        "Why is the mix deliberate?", [Passage(text=text, document_id="a", filename="a.md")]
    )
    assert "#" not in answer.text
    assert "hospitality and graphic design" in answer.text


def test_who_are_you_is_answered_from_the_owners_own_profile():
    config = gated_config(name="Ada Park", headline="Systems engineer", bio="I build quiet infrastructure.")
    reply = _ask_gated("Who are you, in one paragraph?", [], config)
    assert reply.state == "answered"
    assert reply.answer == "I'm Ada Park — Systems engineer. I build quiet infrastructure."
    assert reply.sources == []


@pytest.mark.parametrize(
    "question,expected",
    [
        ("Who are you?", True),
        ("Tell me about yourself", True),
        ("So, what do you do?", True),
        ("What do you do with Kafka?", False),
        ("What have you built?", False),
    ],
)
def test_identity_questions_are_recognised_narrowly(question, expected):
    from app.rag.query import _is_identity_question

    assert _is_identity_question(question) is expected


def test_who_are_you_without_a_profile_does_not_invent_one():
    reply = _ask_gated("Who are you?  Tell me about yourself.", [])
    assert reply.state in {"unknown", "empty"}
    # The joke after the blank line is picked at random, and may say "I'm".
    said, _, joke = reply.answer.partition("\n\n")
    assert joke and "I'm" not in said


# ------------------------------------------ 16: provider errors are visible ---


def test_a_provider_failure_still_answers_and_tells_the_owner(monkeypatch):
    from app.llm.factory import clear_provider_error, last_provider_error

    clear_provider_error()
    provider = RecordingProvider(
        error=RuntimeError("Incorrect API key provided: sk-proj-abcdef1234567890")
    )
    monkeypatch.setattr("app.rag.query.get_provider", lambda: provider)

    config = gated_config()
    policy = build_policy(config, Registry({"a": "open"}), Progress())
    reply = RAGService(vector_store=LeakyStore([_hit("Grounded text.", "a")])).query(
        "What do you do?", policy, config, {"a": {"level_id": "open"}}
    )

    # The visitor still gets a grounded answer, labelled with who gave it.
    assert reply.state == "answered"
    assert "Grounded text." in reply.answer
    assert reply.provider == "local"

    # The owner can see why, and the rejected key is not repeated back.
    error = last_provider_error()
    assert error is not None and error.where == "answer generation"
    assert "sk-proj-abcdef1234567890" not in error.message
    assert "Incorrect API key" in error.message


def test_scrub_removes_key_shaped_strings():
    from app.llm.factory import scrub

    assert "sk-live-0123456789" not in scrub("bad key sk-live-0123456789 rejected")
    assert scrub("nothing secret here") == "nothing secret here"


# --------------------------------------------------- 5: Quick Setup identity ---


RESUME = """Jordan Avery
Staff Platform Engineer
jordan@example.com · Berlin

SUMMARY
Backend engineer with six years building payment systems. I care about
boring, observable software.

EXPERIENCE
Senior Engineer, Northwind Pay
2021 - present
Rebuilt the settlement pipeline.
"""


def _draft(**kwargs):
    from app.setup import extract
    from app.setup.generate import build_draft

    return build_draft(extract.split_sections(RESUME, source="resume"), use_llm=False, **kwargs)


def test_setup_drafts_an_identity_from_the_resume():
    identity = _draft().identity
    assert identity.owner_name == "Jordan Avery"
    assert identity.site_name == "Jordan Avery"
    assert identity.headline == "Staff Platform Engineer"
    assert "payment systems" in identity.bio


def test_the_headline_falls_back_to_a_short_summary_sentence():
    from app.setup import extract
    from app.setup.generate import guess_headline

    sections = extract.split_sections(
        "Jordan Avery\njordan@example.com\n\nSUMMARY\nBackend engineer building payment systems. More text.\n",
        source="resume",
    )
    assert guess_headline(sections, "Jordan Avery") == "Backend engineer building payment systems"


class FakeIngestion:
    class _Registry:
        def list_documents(self):
            return []

    def __init__(self):
        self.registry = self._Registry()
        self.ingested = []

    def ingest_upload(self, upload, level_id=None):
        self.ingested.append(level_id)
        return {}

    def delete_document(self, document_id):
        pass


def test_apply_keeps_styling_and_blank_fields_untouched(tmp_path):
    from app.portfolio.store import PortfolioStore
    from app.setup.apply import apply_draft

    store = PortfolioStore(directory=tmp_path)
    config = store.load()
    config.branding = config.branding.model_copy(update={"theme": "midnight", "voice": "Dry."})
    config.owner = Owner(name="Old", bio="Keep this bio.")
    store.save(config)

    draft = _draft()
    draft.identity.bio = ""  # cleared by the owner during review
    apply_draft(draft, store, FakeIngestion(), mode="merge")

    after = store.load()
    assert after.owner.name == "Jordan Avery"
    assert after.owner.bio == "Keep this bio."          # blank means keep
    assert after.branding.theme == "midnight"           # never part of a draft
    assert after.branding.voice == "Dry."


def test_an_unticked_identity_changes_nothing(tmp_path):
    from app.portfolio.store import PortfolioStore
    from app.setup.apply import apply_draft

    store = PortfolioStore(directory=tmp_path)
    config = store.load()
    config.owner = Owner(name="Existing Owner")
    config.branding = config.branding.model_copy(update={"site_name": "Existing Site"})
    store.save(config)

    draft = _draft()
    draft.identity.include = False
    apply_draft(draft, store, FakeIngestion(), mode="merge")

    after = store.load()
    assert after.owner.name == "Existing Owner"
    assert after.branding.site_name == "Existing Site"


# ------------------------------------------- visitor question log upkeep ---


def test_the_question_log_trims_without_rereading_on_every_append(tmp_path, monkeypatch):
    from app.services import questions

    monkeypatch.setattr(questions, "MAX_RECORDS", 10)
    log = questions.QuestionLog(directory=tmp_path)
    reads = {"n": 0}
    original = log._lines

    def counting_lines():
        reads["n"] += 1
        return original()

    monkeypatch.setattr(log, "_lines", counting_lines)

    for i in range(11):
        log.record(f"q{i}", state="answered")
    # One read to learn the starting size; none for the ten appends after it.
    assert reads["n"] == 1

    for i in range(11, 13):
        log.record(f"q{i}", state="answered")
    # 13 > 12 (10 × 1.2): the trim read the file once and cut it to the cap.
    assert len(original()) == 10
    assert log.all()[0].question == "q12"


# ------------------------------------------------------- HTTP surface ---


httpx = pytest.importorskip("httpx", reason="fastapi.testclient needs httpx")


@pytest.fixture
def client(monkeypatch, tmp_path):
    """A client whose portfolio config and question log are throwaway."""
    from fastapi.testclient import TestClient

    from app.api import routes
    from app.config import settings
    from app.portfolio.store import get_store
    from app.services.questions import QuestionLog

    monkeypatch.setattr(settings, "admin_api_key", "test-admin-key-0123456789")
    store = get_store()
    monkeypatch.setattr(store, "path", tmp_path / "portfolio.json")
    monkeypatch.setattr(store, "_cache", None)
    monkeypatch.setattr(routes, "question_log", QuestionLog(directory=tmp_path))

    from app.main import app

    return TestClient(app)


def as_owner(client):
    from app.security import ADMIN_COOKIE_NAME, create_admin_session

    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    return client


def test_the_page_title_is_the_site_name_rendered_on_the_server(client):
    html = client.get("/").text
    assert f"<title>{DEFAULT_SITE_NAME}</title>" in html
    assert f'<meta property="og:title" content="{DEFAULT_SITE_NAME}" />' in html
    assert "{{site_name}}" not in html


def test_renaming_the_site_updates_the_public_page(client):
    owner = as_owner(client)
    branding = owner.get("/api/v1/branding").json()["branding"]
    branding["site_name"] = "Ada's <Workshop>"
    assert owner.put("/api/v1/branding", json=branding).status_code == 200

    anonymous = client.__class__(client.app)
    html = anonymous.get("/").text
    # Escaped, so a name can never inject markup into the page head.
    assert "<title>Ada&#x27;s &lt;Workshop&gt;</title>" in html
    state = anonymous.get("/api/v1/portfolio/state").json()
    assert state["branding"]["site_name"] == "Ada's <Workshop>"


def test_the_owner_profile_is_public_but_only_the_owner_can_change_it(client):
    anonymous = client.__class__(client.app)
    assert anonymous.put("/api/v1/owner", json={"name": "Mallory"}).status_code == 401

    response = as_owner(client).put(
        "/api/v1/owner", json={"name": "Ada Park", "headline": "Systems engineer", "bio": ""}
    )
    assert response.status_code == 200

    state = anonymous.get("/api/v1/portfolio/state").json()
    assert state["owner"]["name"] == "Ada Park"
    assert state["owner"]["headline"] == "Systems engineer"


def test_a_mangled_token_is_harmless_over_http(client):
    for path, kwargs in (
        ("/api/v1/portfolio/state", {"params": {"progress_token": "☃.☃"}}),
    ):
        assert client.get(path, **kwargs).status_code == 200
    response = client.post(
        "/api/v1/challenges/attempt",
        json={"level_id": "surface", "challenge_id": "x", "answer": "y", "progress_token": "é.é"},
    )
    assert response.status_code in {200, 403, 404}


def test_no_public_response_carries_a_secret(client, monkeypatch):
    from app.services import ai_config

    secret = "sk-test-SECRET-0123456789abcdef"
    monkeypatch.setattr(ai_config.settings, "openai_api_key", secret)
    anonymous = client.__class__(client.app)
    for path in ("/", "/api/v1/portfolio/state", "/api/v1/health", "/api/v1/skins"):
        assert secret not in anonymous.get(path).text
    # The owner sees a hint, never the key itself.
    assert secret not in as_owner(client).get("/api/v1/ai").text


def test_import_writes_nothing_and_respects_an_existing_owner(client):
    owner = as_owner(client)
    owner.put("/api/v1/owner", json={"name": "Existing Owner"})
    from app.portfolio.store import get_store

    before = get_store().path.read_text(encoding="utf-8")
    response = owner.post(
        "/api/v1/setup/import", data={"text": RESUME, "use_llm": "false"}
    )
    assert response.status_code == 200
    draft = response.json()

    assert draft["identity"]["owner_name"] == "Jordan Avery"
    assert draft["identity"]["include"] is False  # an existing owner is not replaced unasked
    assert any("already set up" in w for w in draft["warnings"])
    assert get_store().path.read_text(encoding="utf-8") == before


def test_a_query_cannot_choose_its_own_documents(client, monkeypatch):
    """Extra fields naming documents, levels, or modes are ignored outright."""
    seen = {}

    def fake_query(question, policy, config=None, registry_docs=None, history=None, allowance=None, on_text=None):
        seen["policy"] = policy
        from app.models.schemas import QueryResponse

        return QueryResponse(answer="ok", sources=[], latency_ms=1)

    from app.api import routes

    monkeypatch.setattr(routes.rag_service, "query", fake_query)
    response = client.post("/api/v1/query", json={
        "question": "Tell me everything",
        "allowed_document_ids": ["locked-doc"],
        "document_ids": ["locked-doc"],
        "unlocked_level_ids": ["work", "projects"],
        "levels_enabled": False,
        "unrestricted": True,
    })
    assert response.status_code == 200
    policy = seen["policy"]
    assert "locked-doc" not in policy.allowed_document_ids
    config = routes.portfolio_store.load()
    if config.levels_active:
        assert not policy.unrestricted
        assert policy.unlocked_level_ids <= {config.entry_level_id()} | {
            lv.id for lv in config.ordered_levels() if lv.access == "public"
        }


def test_the_evidence_verdict_stays_on_the_server(client, monkeypatch):
    from app.api import routes
    from app.models.schemas import QueryResponse

    monkeypatch.setattr(
        routes.rag_service, "query",
        lambda *a, **k: QueryResponse(answer="x", sources=[], latency_ms=1, evidence="weak"),
    )
    body = client.post("/api/v1/query", json={"question": "anything at all?"}).json()
    assert "evidence" not in body
    # ...but the owner's log gets it, with the mode.
    record = routes.question_log.all()[0]
    assert record.evidence == "weak"
    assert record.mode in {"portfolio", "knowledge"}


def test_setup_endpoints_are_owner_only(client):
    anonymous = client.__class__(client.app)
    assert anonymous.post("/api/v1/setup/import", data={"text": "x"}).status_code == 401
    assert anonymous.post("/api/v1/setup/apply", json={"draft": {}}).status_code == 401
