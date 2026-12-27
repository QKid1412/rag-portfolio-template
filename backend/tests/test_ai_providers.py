"""AI providers: choosing one, shaping its requests, reading its replies.

Every provider is exercised against a fake client: nothing here touches the
network, a real key, or `.env`. What the fakes prove is that requests are
shaped as each SDK documents them and that replies are parsed tolerantly;
they do not prove that a real API accepts them.
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.llm.base import GenerationContext, Passage, Persona  # noqa: E402
from app.services.ai_config import (  # noqa: E402
    CHUNKING_VERSION,
    GEMINI_BASE_URL,
    AIConfig,
    AIConfigStore,
)

OPENAI_KEY = "sk-test-openai-0000000000000000"
ANTHROPIC_KEY = "sk-ant-test-0000000000000000000000"
GEMINI_KEY = "AIzaTEST000000000000000000000000000"
COMPATIBLE_KEY = "gsk_TEST00000000000000000000"
ALL_KEYS = (OPENAI_KEY, ANTHROPIC_KEY, GEMINI_KEY, COMPATIBLE_KEY)


def config(**overrides) -> AIConfig:
    values = dict(
        provider="auto",
        api_key="",
        model="gpt-4o-mini",
        embedding_model="text-embedding-3-small",
        use_local_embeddings=False,
        anthropic_model="claude-sonnet-5-5",
        gemini_model="gemini-3.5-flash-lite",
        gemini_embedding_model="gemini-embedding-2",
    )
    values.update(overrides)
    return AIConfig(**values)


@pytest.fixture
def env_keys(monkeypatch):
    """Set environment-level settings for one test; blank by default."""

    def apply(**values):
        for name, value in values.items():
            monkeypatch.setattr(settings, name, value)

    for name in (
        "openai_api_key", "anthropic_api_key", "gemini_api_key",
        "openai_compatible_api_key", "openai_compatible_base_url",
        "openai_compatible_model", "openai_compatible_embedding_model",
    ):
        monkeypatch.setattr(settings, name, "")
    monkeypatch.setattr(settings, "ai_provider", "auto")
    monkeypatch.setattr(settings, "embedding_provider", "auto")
    monkeypatch.setattr(settings, "use_local_embeddings", False)
    return apply


# ------------------------------------------------- choosing the provider ---


@pytest.mark.parametrize(
    "keys, expected",
    [
        ({}, "local"),
        ({"api_key": OPENAI_KEY}, "openai"),
        ({"anthropic_api_key": ANTHROPIC_KEY}, "anthropic"),
        ({"gemini_api_key": GEMINI_KEY}, "gemini"),
        ({"compatible_base_url": "http://localhost:11434/v1", "compatible_model": "llama3"},
         "openai_compatible"),
        ({"api_key": OPENAI_KEY, "anthropic_api_key": ANTHROPIC_KEY, "gemini_api_key": GEMINI_KEY},
         "openai"),
        ({"anthropic_api_key": ANTHROPIC_KEY, "gemini_api_key": GEMINI_KEY}, "anthropic"),
        ({"gemini_api_key": GEMINI_KEY, "compatible_base_url": "http://x/v1",
          "compatible_model": "m"}, "gemini"),
    ],
)
def test_auto_takes_the_first_usable_provider_in_order(keys, expected):
    assert config(**keys).effective_provider == expected


def test_an_openai_compatible_api_needs_a_base_url_and_a_model():
    assert not config(compatible_base_url="http://x/v1").usable("openai_compatible")
    assert not config(compatible_model="m").usable("openai_compatible")
    # A key that is set must look real; no key at all is fine (local server).
    assert not config(compatible_base_url="http://x/v1", compatible_model="m",
                      compatible_api_key="changeme").usable("openai_compatible")
    assert config(compatible_base_url="http://x/v1", compatible_model="m").usable(
        "openai_compatible")


def test_a_chosen_provider_without_a_key_falls_back_to_local():
    assert config(provider="anthropic", api_key=OPENAI_KEY).effective_provider == "local"
    assert config(provider="gemini", gemini_api_key=GEMINI_KEY).effective_provider == "gemini"
    assert config(provider="local", api_key=OPENAI_KEY).effective_provider == "local"


def test_placeholder_keys_do_not_count():
    assert config(anthropic_api_key="sk-...").effective_provider == "local"
    assert config(gemini_api_key="changeme").effective_provider == "local"


# --------------------------------------------------------- embeddings ---


@pytest.mark.parametrize(
    "values, expected",
    [
        ({}, "local"),
        ({"api_key": OPENAI_KEY}, "openai"),
        # Claude has no embeddings API.
        ({"anthropic_api_key": ANTHROPIC_KEY}, "local"),
        ({"anthropic_api_key": ANTHROPIC_KEY, "gemini_api_key": GEMINI_KEY}, "gemini"),
        ({"anthropic_api_key": ANTHROPIC_KEY, "gemini_api_key": GEMINI_KEY, "api_key": OPENAI_KEY},
         "openai"),
        # The answer provider's own embeddings come first.
        ({"provider": "gemini", "gemini_api_key": GEMINI_KEY, "api_key": OPENAI_KEY}, "gemini"),
        ({"compatible_base_url": "http://x/v1", "compatible_model": "m",
          "compatible_embedding_model": "nomic-embed-text"}, "openai_compatible"),
        # A compatible API without an embedding model: the next in line.
        ({"compatible_base_url": "http://x/v1", "compatible_model": "m",
          "gemini_api_key": GEMINI_KEY, "provider": "openai_compatible"}, "gemini"),
        # Answering locally still embeds with a configured key, as before.
        ({"provider": "local", "api_key": OPENAI_KEY}, "openai"),
        ({"api_key": OPENAI_KEY, "use_local_embeddings": True}, "local"),
        ({"api_key": OPENAI_KEY, "gemini_api_key": GEMINI_KEY, "embedding_provider": "gemini"},
         "gemini"),
        # An explicit choice that can't embed falls back to local.
        ({"api_key": OPENAI_KEY, "embedding_provider": "gemini"}, "local"),
        ({"api_key": OPENAI_KEY, "embedding_provider": "local"}, "local"),
    ],
)
def test_embedding_provider_choice(values, expected):
    assert config(**values).effective_embedding_provider == expected


def test_openai_and_local_signatures_are_unchanged():
    """Existing indexes must not be flagged for re-indexing by this change."""
    assert config(api_key=OPENAI_KEY).embedding_signature == (
        "openai:text-embedding-3-small|sections-v1"
    )
    assert config().embedding_signature == "local:all-MiniLM-L6-v2|sections-v1"
    assert config(anthropic_api_key=ANTHROPIC_KEY).embedding_signature == (
        "local:all-MiniLM-L6-v2|sections-v1"
    )


def test_new_embedding_providers_get_their_own_signature():
    gemini = config(gemini_api_key=GEMINI_KEY)
    assert gemini.embedding_signature == f"gemini:gemini-embedding-2|{CHUNKING_VERSION}"
    compatible = config(compatible_base_url="http://x/v1", compatible_model="m",
                        compatible_embedding_model="nomic-embed-text")
    assert compatible.embedding_signature == (
        f"openai_compatible:nomic-embed-text|{CHUNKING_VERSION}"
    )
    # Switching provider is a different vector space, like switching model.
    both = dict(api_key=OPENAI_KEY, gemini_api_key=GEMINI_KEY)
    assert (config(**both, embedding_provider="openai").embedding_signature
            != config(**both, embedding_provider="gemini").embedding_signature)


def test_keys_are_left_out_of_repr():
    text = repr(config(api_key=OPENAI_KEY, anthropic_api_key=ANTHROPIC_KEY,
                       gemini_api_key=GEMINI_KEY, compatible_api_key=COMPATIBLE_KEY))
    assert not any(key in text for key in ALL_KEYS)


# ----------------------------------------------- resolving from settings ---


def test_keys_and_base_url_come_from_the_environment_only(env_keys, tmp_path):
    env_keys(anthropic_api_key=ANTHROPIC_KEY, ai_provider="anthropic",
             openai_compatible_base_url="http://env/v1")
    store = AIConfigStore(directory=tmp_path)
    store.path.write_text(json.dumps({
        "anthropic_api_key": "sk-ant-from-file-000000000000",
        "gemini_api_key": "AIzaFROMFILE0000000000000000",
        "compatible_base_url": "http://evil.example/v1",
        "anthropic_model": "claude-opus-5-5",
    }), encoding="utf-8")
    resolved = store.resolve()
    assert resolved.anthropic_api_key == ANTHROPIC_KEY
    assert resolved.gemini_api_key == ""
    assert resolved.compatible_base_url == "http://env/v1"
    assert resolved.anthropic_model == "claude-opus-5-5"  # models may be overridden
    assert resolved.effective_provider == "anthropic"


def test_ai_provider_from_the_environment_and_a_saved_choice_wins(env_keys, tmp_path):
    env_keys(gemini_api_key=GEMINI_KEY, ai_provider="gemini",
             embedding_provider="local")
    store = AIConfigStore(directory=tmp_path)
    assert store.resolve().provider == "gemini"
    assert store.resolve().embedding_provider == "local"
    store.update(provider="local")
    assert store.resolve().provider == "local"


def test_an_unknown_ai_provider_value_means_auto(env_keys, tmp_path):
    env_keys(ai_provider="claude", embedding_provider="voyage")
    resolved = AIConfigStore(directory=tmp_path).resolve()
    assert resolved.provider == "auto" and resolved.embedding_provider == "auto"


def test_update_validates_and_saves_models_but_never_keys(env_keys, tmp_path, monkeypatch):
    from app.services import ai_config

    monkeypatch.setattr(ai_config, "local_embeddings_installed", lambda: True)
    env_keys(anthropic_api_key=ANTHROPIC_KEY, gemini_api_key=GEMINI_KEY)
    store = AIConfigStore(directory=tmp_path)
    with pytest.raises(ValueError, match="Provider must be"):
        store.update(provider="claude")
    with pytest.raises(ValueError, match="Embedding provider must be"):
        store.update(embedding_provider="anthropic")
    resolved = store.update(
        provider="anthropic", embedding_provider="gemini",
        anthropic_model="claude-haiku-5-5", gemini_embedding_model="gemini-embedding-001",
    )
    assert resolved.effective_provider == "anthropic"
    assert resolved.effective_embedding_provider == "gemini"
    saved = store.path.read_text(encoding="utf-8")
    assert "claude-haiku-5-5" in saved and "gemini-embedding-001" in saved
    assert ANTHROPIC_KEY not in saved and GEMINI_KEY not in saved


def test_choosing_an_embedding_provider_that_cannot_embed_is_refused_on_a_light_build(
    env_keys, tmp_path, monkeypatch
):
    from app.services import ai_config

    monkeypatch.setattr(ai_config, "local_embeddings_installed", lambda: False)
    env_keys(openai_api_key=OPENAI_KEY)
    store = AIConfigStore(directory=tmp_path)
    with pytest.raises(ValueError, match="Google Gemini can't embed"):
        store.update(embedding_provider="gemini")
    with pytest.raises(ValueError, match="Keep an embedding provider"):
        store.update(embedding_provider="local")
    assert not store.path.exists()


# ------------------------------------------ OpenAI-style request shaping ---


class FakeStatusError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class FakeChat:
    """Records each chat.completions.create call and replies from a script."""

    def __init__(self, replies):
        self.calls: list[dict] = []
        self.replies = list(replies)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=reply))]
        )


PASSAGES = [
    Passage(text="I build data pipelines in Python.", document_id="d1", filename="cv.md"),
    Passage(text="I run trails.", document_id="d2", filename="life.md"),
]
CONTEXT = GenerationContext(
    persona=Persona(name="Sam"),
    history=[("assistant", "Hi, ask me anything."), ("user", "What do you do?")],
)
GOOD = json.dumps({"answer": "Pipelines.", "cited": [1], "state": "answered", "resources": []})


def test_openai_requests_are_shaped_as_before():
    from app.llm.openai_provider import OpenAIProvider

    fake = FakeChat([GOOD])
    provider = OpenAIProvider("unused", "gpt-4o-mini", client=fake)
    answer = provider.generate_answer("What stack?", PASSAGES, CONTEXT)
    assert answer.text == "Pipelines." and answer.cited == [0]
    call = fake.calls[0]
    assert call["model"] == "gpt-4o-mini"
    assert call["temperature"] == 0.3
    assert call["response_format"] == {"type": "json_object"}
    assert call["messages"][0]["role"] == "system"
    assert "Owner name: Sam" in call["messages"][0]["content"]
    assert call["messages"][-1]["role"] == "user"
    assert "[1] (cv.md)" in call["messages"][-1]["content"]


def test_openai_does_not_retry_without_json_mode():
    from app.llm.openai_provider import OpenAIProvider

    fake = FakeChat([FakeStatusError(400, "response_format is not supported"), GOOD])
    provider = OpenAIProvider("unused", "gpt-4o-mini", client=fake)
    with pytest.raises(FakeStatusError):
        provider.generate_answer("What stack?", PASSAGES)
    assert len(fake.calls) == 1


def test_a_compatible_api_that_rejects_json_mode_is_retried_once_without_it():
    from app.llm.openai_provider import OpenAIProvider

    fake = FakeChat([
        FakeStatusError(400, "Unrecognized request argument supplied: response_format"),
        "```json\n" + GOOD + "\n```",
        GOOD,
    ])
    provider = OpenAIProvider("unused", "llama3", name="openai_compatible",
                              json_mode_fallback=True, client=fake)
    first = provider.generate_answer("What stack?", PASSAGES)
    assert first.text == "Pipelines."
    assert "response_format" in fake.calls[0]
    assert "response_format" not in fake.calls[1]
    # Remembered: the next request doesn't try JSON mode again.
    provider.generate_answer("And then?", PASSAGES)
    assert len(fake.calls) == 3 and "response_format" not in fake.calls[2]


def test_other_failures_of_a_compatible_api_are_not_retried():
    from app.llm.openai_provider import OpenAIProvider

    fake = FakeChat([FakeStatusError(401, "invalid api key"), GOOD])
    provider = OpenAIProvider("unused", "m", json_mode_fallback=True, client=fake)
    with pytest.raises(FakeStatusError):
        provider.generate_answer("q", PASSAGES)
    fake = FakeChat([FakeStatusError(400, "model not found"), GOOD])
    provider = OpenAIProvider("unused", "m", json_mode_fallback=True, client=fake)
    with pytest.raises(FakeStatusError):
        provider.generate_answer("q", PASSAGES)
    assert len(fake.calls) == 1


def test_grading_through_a_compatible_api_falls_back_too():
    from app.llm.openai_provider import OpenAIProvider

    fake = FakeChat([
        FakeStatusError(422, "json mode unsupported"),
        'Here you go: {"correct": true, "confidence": 0.9, "feedback": "Yes."}',
    ])
    provider = OpenAIProvider("unused", "m", json_mode_fallback=True, client=fake)
    verdict = provider.evaluate_answer("Q?", "trail running", "running on trails")
    assert verdict.correct and verdict.feedback == "Yes." and verdict.confidence == 0.9
    assert fake.calls[1]["temperature"] == 0.0


def address_of(client: dict) -> dict:
    """Which key goes where. Every client must also give up in reasonable
    time: the SDK's own limit is ten minutes."""
    assert 0 < client["timeout"] <= 60 and client["max_retries"] <= 2
    return {k: v for k, v in client.items() if k not in ("timeout", "max_retries")}


def test_clients_are_built_with_the_right_base_url(monkeypatch):
    from app.llm import openai_provider

    built: list[dict] = []
    monkeypatch.setattr(openai_provider, "OpenAI", lambda **kw: built.append(kw) or object())
    openai_provider.OpenAIProvider("sk-a-000000000000", "gpt-4o-mini")
    openai_provider.OpenAIProvider("AIza-0000000000", "g", base_url=GEMINI_BASE_URL)
    assert address_of(built[0]) == {"api_key": "sk-a-000000000000"}  # SDK default URL, as before
    assert address_of(built[1]) == {"api_key": "AIza-0000000000", "base_url": GEMINI_BASE_URL}


def test_the_factory_builds_each_provider(monkeypatch):
    from app.llm import factory, openai_provider

    built: list[dict] = []
    monkeypatch.setattr(openai_provider, "OpenAI", lambda **kw: built.append(kw) or object())
    factory.reset_provider()
    try:
        gemini = factory.get_provider(config(gemini_api_key=GEMINI_KEY))
        assert gemini.name == "gemini" and gemini.model == "gemini-3.5-flash-lite"
        assert address_of(built[-1]) == {"api_key": GEMINI_KEY, "base_url": GEMINI_BASE_URL}

        compatible = factory.get_provider(config(
            compatible_base_url="http://localhost:11434/v1", compatible_model="llama3"))
        assert compatible.name == "openai_compatible" and compatible.model == "llama3"
        # No key configured: a stand-in, never None (which would send OPENAI_API_KEY).
        assert address_of(built[-1]) == {"api_key": "no-key", "base_url": "http://localhost:11434/v1"}

        openai = factory.get_provider(config(api_key=OPENAI_KEY))
        assert openai.name == "openai" and address_of(built[-1]) == {"api_key": OPENAI_KEY}

        assert factory.get_provider(config()).name == "local"
    finally:
        factory.reset_provider()


def test_the_factory_builds_anthropic_and_degrades_without_the_sdk(monkeypatch):
    from app.llm import factory

    made: list[dict] = []
    fake_sdk = types.ModuleType("anthropic")
    fake_sdk.Anthropic = lambda **kw: made.append(kw) or object()
    monkeypatch.setitem(sys.modules, "anthropic", fake_sdk)
    factory.reset_provider()
    try:
        provider = factory.get_provider(config(anthropic_api_key=ANTHROPIC_KEY))
        assert provider.name == "anthropic" and provider.model == "claude-sonnet-5-5"
        assert [address_of(client) for client in made] == [{"api_key": ANTHROPIC_KEY}]

        # The SDK missing (or failing): the local processor answers, and the
        # owner is told why — without the key.
        monkeypatch.setitem(sys.modules, "anthropic", None)
        factory.reset_provider()
        fallback = factory.get_provider(config(anthropic_api_key=ANTHROPIC_KEY))
        assert fallback.name == "local"
        error = factory.last_provider_error()
        assert error and "Anthropic" in error.message and ANTHROPIC_KEY not in error.message
    finally:
        factory.reset_provider()


# ------------------------------------------------------------ Anthropic ---


class FakeAnthropic:
    """Records messages.create / beta.messages.create calls."""

    def __init__(self, replies):
        self.calls: list[tuple[str, dict]] = []
        self.replies = list(replies)
        self.messages = SimpleNamespace(create=lambda **kw: self._reply("messages", kw))
        self.beta = SimpleNamespace(
            messages=SimpleNamespace(create=lambda **kw: self._reply("beta", kw))
        )

    def _reply(self, where, kwargs):
        self.calls.append((where, kwargs))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, SimpleNamespace):
            return reply
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text=reply),
            ],
        )


def test_anthropic_requests_map_system_and_messages():
    from app.llm.anthropic_provider import FALLBACK_BETA, AnthropicProvider

    fake = FakeAnthropic(["Sure — " + GOOD])
    provider = AnthropicProvider("unused", "claude-sonnet-5-5", client=fake)
    answer = provider.generate_answer("What stack?", PASSAGES, CONTEXT)
    assert answer.text == "Pipelines." and answer.cited == [0]

    where, call = fake.calls[0]
    assert where == "beta"
    assert call["betas"] == [FALLBACK_BETA] and call["fallbacks"] == "default"
    assert call["model"] == "claude-sonnet-5-5"
    assert call["max_tokens"] >= 1024
    assert call["output_config"] == {"effort": "low"}
    assert "Owner name: Sam" in call["system"]
    assert "temperature" not in call
    # The greeting from the assistant is dropped: the API opens with a user turn.
    roles = [m["role"] for m in call["messages"]]
    assert roles == ["user", "user"]
    assert all(m["role"] != "system" for m in call["messages"])


def test_anthropic_sends_only_what_an_older_model_accepts():
    from app.llm.anthropic_provider import AnthropicProvider

    fake = FakeAnthropic([GOOD])
    AnthropicProvider("unused", "claude-haiku-4-5", client=fake).generate_answer("q", PASSAGES)
    where, call = fake.calls[0]
    assert where == "messages"
    assert "output_config" not in call and "fallbacks" not in call and "betas" not in call


def test_anthropic_replies_are_parsed_tolerantly():
    from app.llm.anthropic_provider import AnthropicProvider

    fake = FakeAnthropic([
        "```json\n" + GOOD + "\n```",
        "Just prose, no JSON.",
        '{"correct": false, "feedback": "Look again."}',
        "  A short summary.  ",
    ])
    provider = AnthropicProvider("unused", "claude-sonnet-5-5", client=fake)
    assert provider.generate_answer("q", PASSAGES).text == "Pipelines."
    prose = provider.generate_answer("q", PASSAGES)
    assert prose.text == "Just prose, no JSON." and prose.cited == []
    verdict = provider.evaluate_answer("Q?", "x", "y")
    assert not verdict.correct and verdict.feedback == "Look again."
    assert provider.summarize("A long document.") == "A short summary."
    assert fake.calls[2][1]["system"].startswith("You grade")


def test_an_anthropic_refusal_is_a_failure_not_an_empty_answer():
    from app.llm.anthropic_provider import AnthropicProvider, ModelDeclined

    refusal = SimpleNamespace(stop_reason="refusal", content=[])
    fake = FakeAnthropic([refusal, refusal, refusal])
    provider = AnthropicProvider("unused", "claude-sonnet-5-5", client=fake)
    with pytest.raises(ModelDeclined):
        provider.generate_answer("q", PASSAGES)
    assert "couldn't grade" in provider.evaluate_answer("Q?", "x", "y").feedback
    assert provider.summarize("text") is None


def test_anthropic_without_a_client_is_unavailable():
    from app.llm.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider("", "claude-sonnet-5-5")
    assert not provider.available
    assert provider.generate_answer("q", PASSAGES).text == ""


# --------------------------------------------------- tolerant JSON parsing ---


@pytest.mark.parametrize(
    "content",
    [
        GOOD,
        "```json\n" + GOOD + "\n```",
        "```\n" + GOOD + "```",
        "Here is my reply:\n" + GOOD + "\nThanks.",
    ],
)
def test_extract_json_finds_the_object(content):
    from app.llm.prompts import extract_json

    assert extract_json(content)["answer"] == "Pipelines."


def test_extract_json_rejects_what_is_not_an_object():
    from app.llm.prompts import extract_json

    assert extract_json("") is None
    assert extract_json("[1, 2]") is None
    assert extract_json("no braces here") is None


# --------------------------------------------------------------- embeddings ---


def test_the_embedding_service_uses_the_chosen_provider(monkeypatch):
    from app.rag import vector_store

    built: list[dict] = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            built.append(kwargs)
            self.embeddings = SimpleNamespace(create=self.create)
            self.calls = []

        def create(self, model, input, **kwargs):
            self.calls.append((model, kwargs))
            return SimpleNamespace(data=[SimpleNamespace(embedding=[0.1, 0.2]) for _ in input])

    monkeypatch.setattr(vector_store, "OpenAI", FakeOpenAI)
    FLOAT = {"encoding_format": "float"}

    cases = [
        (config(gemini_api_key=GEMINI_KEY),
         {"api_key": GEMINI_KEY, "base_url": GEMINI_BASE_URL}, "gemini-embedding-2", FLOAT),
        # OpenAI's request stays exactly as before: no encoding_format.
        (config(api_key=OPENAI_KEY), {"api_key": OPENAI_KEY}, "text-embedding-3-small", {}),
        (config(compatible_base_url="http://x/v1", compatible_model="m",
                compatible_embedding_model="nomic-embed-text"),
         {"api_key": "no-key", "base_url": "http://x/v1"}, "nomic-embed-text", FLOAT),
    ]
    for resolved, client_kwargs, model, extra in cases:
        monkeypatch.setattr(vector_store, "resolve_ai_config", lambda r=resolved: r)
        service = vector_store.EmbeddingService()
        assert address_of(built[-1]) == client_kwargs
        assert service.embed_texts(["a", "b"]) == [[0.1, 0.2], [0.1, 0.2]]
        assert service._openai.calls == [(model, extra)]
        assert service.signature == resolved.embedding_signature


# ------------------------------------------------------------------- scrub ---


@pytest.mark.parametrize(
    "secret",
    [
        "sk-ant-api03-abcdefghij0123456789",  # short of a real key: no secret-scan hit
        "sk-proj-abcdefghijklmnop0123456789",
        "AIzaSyA-abcdefghijklmnopqrstuvwxyz0123",
        "gsk_abcdefghijklmnopqrstuvwxyz0123",
        "xai-abcdefghijklmnopqrstuvwxyz0123",
    ],
)
def test_scrub_masks_key_shapes_of_every_provider(secret):
    from app.llm.factory import scrub

    message = f"Error code: 401 - Incorrect API key provided: {secret}."
    assert secret not in scrub(message)
    assert "Incorrect API key provided" in scrub(message)


def test_scrub_masks_tokens_in_urls_and_headers_and_configured_keys(monkeypatch):
    from app.llm.factory import scrub

    assert "abcdef0123456789" not in scrub(
        "GET https://host/v1/models?key=abcdef0123456789&alt=json failed")
    assert "abcdef0123456789" not in scrub("Authorization: Bearer abcdef0123456789")
    # A key with no recognisable shape is still removed when it is configured.
    monkeypatch.setattr(settings, "openai_compatible_api_key", "plainsecretvalue42")
    assert "plainsecretvalue42" not in scrub("rejected plainsecretvalue42")
    assert scrub("nothing secret here") == "nothing secret here"


# ---------------------------------------------------------------- daily cap ---


@pytest.mark.parametrize("name", ["anthropic", "gemini", "openai_compatible", "openai"])
def test_the_daily_cap_applies_to_every_paid_provider(name, monkeypatch):
    from app.llm import factory

    monkeypatch.setattr(settings, "ai_daily_limit", 1)
    paid = SimpleNamespace(name=name)
    assert factory.for_visitor(paid) is paid
    assert factory.for_visitor(paid).name == "local"


# ------------------------------------------------------------- HTTP surface ---

@pytest.fixture
def owner_client(monkeypatch, tmp_path, env_keys):
    """An owner signed in, with an AI store in a throwaway folder."""
    pytest.importorskip("httpx", reason="fastapi.testclient needs httpx")
    from fastapi.testclient import TestClient

    from app.api import routes
    from app.security import ADMIN_COOKIE_NAME, create_admin_session
    from app.services import ai_config
    from app.services.questions import QuestionLog

    monkeypatch.setattr(settings, "admin_api_key", "test-admin-key-0123456789")
    monkeypatch.setattr(routes, "question_log", QuestionLog(directory=tmp_path))
    store = AIConfigStore(directory=tmp_path / "ai")
    monkeypatch.setattr(ai_config, "_store", store)
    monkeypatch.setattr(routes, "ai_store", store)

    from app.llm import factory
    from app.main import app

    factory.reset_provider()
    client = TestClient(app)
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    yield client, store
    factory.reset_provider()


def test_no_endpoint_returns_any_provider_key(owner_client, env_keys):
    client, store = owner_client
    env_keys(
        openai_api_key=OPENAI_KEY, anthropic_api_key=ANTHROPIC_KEY,
        gemini_api_key=GEMINI_KEY, openai_compatible_api_key=COMPATIBLE_KEY,
        openai_compatible_base_url="https://user:pw@api.example.com/v1?token=abc123456",
        openai_compatible_model="m",
    )
    anonymous = client.__class__(client.app)
    bodies = [anonymous.get(p).text for p in
              ("/", "/api/v1/portfolio/state", "/api/v1/health", "/api/v1/skins")]
    bodies += [client.get(p).text for p in ("/api/v1/ai", "/api/v1/admin/overview")]
    bodies.append(client.put("/api/v1/ai", json={"provider": "anthropic"}).text)
    for body in bodies:
        assert not any(key in body for key in ALL_KEYS)
        assert "pw@" not in body and "abc123456" not in body

    ai = client.get("/api/v1/ai").json()
    assert ai["configured_providers"] == ["openai", "anthropic", "gemini", "openai_compatible"]
    compatible = next(p for p in ai["providers"] if p["id"] == "openai_compatible")
    assert compatible["base_url"] == "https://api.example.com/v1"
    assert all(p["key_hint"] for p in ai["providers"])
    assert ai["effective_provider"] == "anthropic"
    assert ai["effective_embedding_provider"] == "openai"
    # Nothing key-shaped was written by the save either.
    saved = store.path.read_text(encoding="utf-8")
    assert not any(key in saved for key in ALL_KEYS)


def test_the_console_cannot_set_other_providers_keys_or_base_url(owner_client, env_keys):
    client, store = owner_client
    env_keys(anthropic_api_key=ANTHROPIC_KEY, gemini_api_key=GEMINI_KEY)
    response = client.put("/api/v1/ai", json={
        "provider": "gemini",
        "anthropic_api_key": "sk-ant-console-000000000000",
        "gemini_api_key": "AIzaCONSOLE00000000000000000",
        "compatible_base_url": "http://evil.example/v1",
        "gemini_model": "gemini-3.8-flash",
    })
    assert response.status_code == 200
    saved = store.path.read_text(encoding="utf-8")
    assert "console" not in saved.lower() and "evil" not in saved
    assert json.loads(saved)["gemini_model"] == "gemini-3.8-flash"
    assert response.json()["effective_provider"] == "gemini"


def test_health_reports_providers_and_embeddings(owner_client, env_keys):
    client, _ = owner_client
    env_keys(anthropic_api_key=ANTHROPIC_KEY, gemini_api_key=GEMINI_KEY)
    body = client.get("/api/v1/health").json()
    assert body["providers_configured"] == ["anthropic", "gemini"]
    assert body["embedding_provider"] == "gemini"
    assert body["openai_configured"] is False


def test_anthropic_alone_on_a_light_build_says_why_search_is_down(
    owner_client, env_keys, monkeypatch
):
    from app.api import routes

    client, _ = owner_client
    monkeypatch.setattr(routes, "local_embeddings_installed", lambda: False)
    env_keys(anthropic_api_key=ANTHROPIC_KEY)
    health = client.get("/api/v1/health")
    assert health.status_code == 503
    assert any("Anthropic has no embeddings API" in p for p in health.json()["problems"])
    ai = client.get("/api/v1/ai").json()
    assert ai["embeddings_available"] is False
    assert "GEMINI_API_KEY" in ai["embedding_problem"]


def test_the_console_shows_what_actually_answers(owner_client, env_keys, monkeypatch):
    """A chosen provider whose client can't start is reported, not pretended."""
    client, _ = owner_client
    monkeypatch.setitem(sys.modules, "anthropic", None)  # SDK not installed
    env_keys(anthropic_api_key=ANTHROPIC_KEY)
    ai = client.get("/api/v1/ai").json()
    assert ai["effective_provider"] == "anthropic"
    assert ai["active_provider"] == "local"
    assert "Anthropic client could not be created" in ai["last_error"]
