"""Chooses the provider that serves each request.

    openai             ->  OpenAIProvider
    gemini             ->  OpenAIProvider on Google's OpenAI-compatible endpoint
    openai_compatible  ->  OpenAIProvider on the configured base URL
    anthropic          ->  AnthropicProvider
    otherwise          ->  LocalProvider   (the original local processor)

`AIConfig.effective_provider` decides which one, from the owner's choice and
the keys that are configured (app/services/ai_config.py).

The choice is re-evaluated whenever the admin panel changes AI settings, via
`reset_provider()`.

Failures degrade rather than break the site, but they are never silent: each
one is logged and kept as `last_provider_error()`, which the admin console
shows. The recorded text is scrubbed of anything shaped like a key, because
provider SDKs like to echo the key they rejected.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

from app.config import settings
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import LLMProvider
from app.llm.daily_cap import DailyCap
from app.llm.local_provider import LocalProvider
from app.llm.openai_provider import OpenAIProvider
from app.llm.visitor_allowance import VisitorAllowance
from app.portfolio.store import load_config
from app.services.ai_config import NO_KEY, PROVIDER_LABELS, AIConfig, resolve_ai_config

log = logging.getLogger("uvicorn.error")

_provider: LLMProvider | None = None
_provider_signature: tuple | None = None

# Anything that looks like a secret key. Conservative: long runs of key-ish
# characters after a known prefix.
#   sk-proj-…, sk-ant-…, sk-… (OpenAI, Anthropic, DeepSeek, OpenRouter, …)
_KEY_SHAPED = re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_\-*]{6,}")
#   AIza… (Google API keys, used by Gemini)
_GOOGLE_KEY = re.compile(r"\bAIza[0-9A-Za-z_\-]{10,}")
#   gsk_… (Groq), xai-… (xAI), pplx-… (Perplexity), nvapi-… (NVIDIA), hf_… (Hugging Face)
_PREFIXED_KEY = re.compile(r"\b(gsk|xai|pplx|nvapi|hf)([_-])[A-Za-z0-9_\-]{10,}")
#   "Bearer <token>", and "key=<token>" / "api_key=<token>" in an echoed URL
_BEARER = re.compile(r"\b([Bb]earer)\s+[A-Za-z0-9._\-~+/=]{8,}")
_KEY_PARAM = re.compile(r"(?i)\b((?:api[_-]?)?key|token)=[^&\s\"']{6,}")


@dataclass(frozen=True)
class ProviderError:
    """The most recent provider failure, as the owner sees it."""

    where: str
    message: str
    at: float


_last_error: ProviderError | None = None


def _configured_keys() -> list[str]:
    """The keys set in the environment, so one with no known shape is still
    removed. Read from settings only: scrubbing never touches storage."""
    values = (
        settings.openai_api_key,
        settings.anthropic_api_key,
        settings.gemini_api_key,
        settings.openai_compatible_api_key,
    )
    return [v.strip() for v in values if v and len(v.strip()) >= 8]


def scrub(text: str) -> str:
    """Remove key-shaped strings from a message before it is logged or shown."""
    for key in _configured_keys():
        text = text.replace(key, "…")
    text = _KEY_SHAPED.sub(lambda m: f"{m.group(1)}-…", text)
    text = _GOOGLE_KEY.sub("AIza…", text)
    text = _PREFIXED_KEY.sub(lambda m: f"{m.group(1)}{m.group(2)}…", text)
    text = _BEARER.sub(lambda m: f"{m.group(1)} …", text)
    return _KEY_PARAM.sub(lambda m: f"{m.group(1)}=…", text)


def record_provider_error(where: str, exc: BaseException) -> None:
    """Log a degraded request and remember it for the admin console."""
    global _last_error
    detail = scrub(" ".join(str(exc).split()))
    message = f"{exc.__class__.__name__}: {detail}" if detail else exc.__class__.__name__
    _last_error = ProviderError(where=where, message=message[:400], at=time.time())
    log.warning("Provider problem during %s — %s", where, message)


def last_provider_error() -> ProviderError | None:
    return _last_error


def clear_provider_error() -> None:
    global _last_error
    _last_error = None


def _build_local_provider() -> LocalProvider:
    """Local provider wired to the shared embedder for similarity grading."""

    def embed(texts: list[str]) -> list[list[float]]:
        # Imported lazily: the vector store pulls in chromadb, and the provider
        # layer must stay importable without it.
        from app.rag.vector_store import get_embedding_service

        return get_embedding_service().embed_texts(texts)

    return LocalProvider(
        embed_fn=embed,
        similarity_threshold=settings.challenge_similarity_threshold,
    )


def _signature(config: AIConfig) -> tuple:
    provider = config.effective_provider
    return (
        provider,
        config.key_for(provider),
        config.model_for(provider),
        config.base_url_for(provider),
    )


def build_paid_provider(config: AIConfig) -> LLMProvider | None:
    """The model-backed provider `config` selects, or None for local."""
    provider = config.effective_provider
    if provider == "openai":
        return OpenAIProvider(config.api_key, config.model)
    if provider == "anthropic":
        return AnthropicProvider(config.anthropic_api_key, config.anthropic_model)
    if provider in ("gemini", "openai_compatible"):
        return OpenAIProvider(
            config.key_for(provider) or NO_KEY,
            config.model_for(provider),
            base_url=config.base_url_for(provider),
            name=provider,
            label=PROVIDER_LABELS[provider],
            json_mode_fallback=True,
        )
    return None


def get_provider(config: AIConfig | None = None) -> LLMProvider:
    """Return the active provider, rebuilding it when configuration changes."""
    global _provider, _provider_signature

    config = config or resolve_ai_config()
    signature = _signature(config)
    if _provider is not None and _provider_signature == signature:
        return _provider

    candidate = build_paid_provider(config)
    # A key that fails to construct a client (or a missing SDK) falls through
    # to local, so it degrades instead of breaking the site.
    if candidate is not None and not candidate.available:
        label = PROVIDER_LABELS.get(config.effective_provider, config.effective_provider)
        record_provider_error(
            "provider setup",
            RuntimeError(
                f"The {label} client could not be created with the configured "
                "key; answering with the local processor instead."
            ),
        )
        candidate = None
    if candidate is None:
        candidate = _build_local_provider()

    _provider, _provider_signature = candidate, signature
    return candidate


def _usage_store():
    from app.db import get_database

    if get_database() is None:
        return None
    from app.db.sql_ai_usage import SiteUsage

    return SiteUsage()


def site_limit() -> int:
    """AI calls a day for all visitors together: the owner's number from the
    console or the server's AI_DAILY_LIMIT, whichever is lower. 0 = no cap."""
    limits = (load_config().settings.ai_site_limit, settings.ai_daily_limit)
    return min((limit for limit in limits if limit > 0), default=0)


daily_cap = DailyCap(site_limit, store=_usage_store)
_local_fallback: LocalProvider | None = None
_cap_reported_on = ""


def for_visitor(
    provider: LLMProvider, allowance: VisitorAllowance | None = None
) -> LLMProvider:
    """The provider for one AI call a visitor triggered, within the daily limits.

    `allowance` is this visitor's own share of the day; it notes why a call was
    refused, so the reply can say so.

    Call this only immediately before the call is made, so each use counts
    once. Every provider except the local processor counts against the cap
    (OpenAI, Anthropic, Gemini, and any OpenAI-compatible API, even a free
    local one). A provider past today's cap is swapped for the local
    processor. Reaching the cap is reported once a day, in the server log
    and in the console's provider-error slot.
    """
    global _cap_reported_on
    if provider.name == LocalProvider.name:
        return provider
    # The visitor's own allowance is checked before the site's cap is spent:
    # someone past theirs must not keep using up everyone else's.
    if not daily_cap.exhausted():
        if allowance is not None and not allowance.try_spend():
            allowance.blocked = "visitor"
            return _local()
        if daily_cap.try_spend():
            return provider

    if allowance is not None:
        allowance.blocked = "site"
    today = time.strftime("%Y-%m-%d", time.gmtime())
    if _cap_reported_on != today:
        _cap_reported_on = today
        record_provider_error(
            "daily AI limit",
            RuntimeError(
                f"Visitors used today's {daily_cap.limit} AI answers (Console → Answers & mode); "
                "they get the local processor until midnight UTC."
            ),
        )
    return _local()


def _local() -> LLMProvider:
    global _local_fallback
    if _local_fallback is None:
        _local_fallback = _build_local_provider()
    return _local_fallback


def reset_provider() -> None:
    """Force the next `get_provider()` call to rebuild."""
    global _provider, _provider_signature, _local_fallback
    _provider, _provider_signature = None, None
    _local_fallback = None
    # New settings deserve a clean slate; a stale error would point the owner
    # at a problem they may just have fixed.
    clear_provider_error()
