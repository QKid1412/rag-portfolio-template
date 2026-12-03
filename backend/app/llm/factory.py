"""Chooses the provider that serves each request.

    key configured  ->  OpenAIProvider
    otherwise       ->  LocalProvider   (the original local processor)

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
from app.llm.base import LLMProvider
from app.llm.daily_cap import DailyCap
from app.llm.local_provider import LocalProvider
from app.llm.openai_provider import OpenAIProvider
from app.services.ai_config import AIConfig, resolve_ai_config

log = logging.getLogger("uvicorn.error")

_provider: LLMProvider | None = None
_provider_signature: tuple | None = None

# Anything that looks like a secret key, e.g. "sk-proj-abc123…". Conservative:
# long runs of key-ish characters after a known prefix.
_KEY_SHAPED = re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_\-*]{6,}")


@dataclass(frozen=True)
class ProviderError:
    """The most recent provider failure, as the owner sees it."""

    where: str
    message: str
    at: float


_last_error: ProviderError | None = None


def scrub(text: str) -> str:
    """Remove key-shaped strings from a message before it is logged or shown."""
    return _KEY_SHAPED.sub(lambda m: f"{m.group(1)}-…", text)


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
    return (config.effective_provider, config.api_key, config.model)


def get_provider(config: AIConfig | None = None) -> LLMProvider:
    """Return the active provider, rebuilding it when configuration changes."""
    global _provider, _provider_signature

    config = config or resolve_ai_config()
    signature = _signature(config)
    if _provider is not None and _provider_signature == signature:
        return _provider

    if config.effective_provider == "openai":
        candidate: LLMProvider = OpenAIProvider(config.api_key, config.model)
        # A key that fails to construct a client falls through to local, so a
        # bad key degrades instead of breaking the site.
        if not candidate.available:
            record_provider_error(
                "provider setup",
                RuntimeError(
                    "The OpenAI client could not be created with the configured "
                    "key; answering with the local processor instead."
                ),
            )
            candidate = _build_local_provider()
    else:
        candidate = _build_local_provider()

    _provider, _provider_signature = candidate, signature
    return candidate


daily_cap = DailyCap(lambda: settings.ai_daily_limit)
_local_fallback: LocalProvider | None = None
_cap_reported_on = ""


def for_visitor(provider: LLMProvider) -> LLMProvider:
    """The provider for one AI call a visitor triggered, within the daily cap.

    Call this only immediately before the call is made, so each use counts
    once. A paid provider past today's cap is swapped for the local
    processor. Reaching the cap is reported once a day, in the server log
    and in the console's provider-error slot.
    """
    global _local_fallback, _cap_reported_on
    if provider.name == LocalProvider.name or daily_cap.try_spend():
        return provider

    today = time.strftime("%Y-%m-%d", time.gmtime())
    if _cap_reported_on != today:
        _cap_reported_on = today
        record_provider_error(
            "daily AI limit",
            RuntimeError(
                f"Visitors used today's {daily_cap.limit} AI calls (AI_DAILY_LIMIT); "
                "they get the local processor until midnight UTC."
            ),
        )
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
