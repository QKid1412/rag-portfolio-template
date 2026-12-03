"""Runtime AI configuration: environment defaults plus admin-panel overrides.

Precedence is override-file first, then `.env`. The API key lives only in this
file on the server; it is never returned by any endpoint and never reaches the
browser — callers get `configured` and a masked hint instead.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.config import looks_like_real_key, settings

CONFIG_FILE = "ai.json"
VALID_PROVIDERS = {"auto", "openai", "local"}


def local_embeddings_installed() -> bool:
    """Whether this install can embed text without an API (the optional
    `requirements-local.txt`; the light Docker build leaves it out)."""
    from importlib.util import find_spec

    return find_spec("sentence_transformers") is not None

# Part of the index signature: bumped when what gets embedded changes, so an
# index built the old way is flagged for re-indexing like a model change is.
#   sections-v1 — chunks follow document headings; the heading is embedded
CHUNKING_VERSION = "sections-v1"


@dataclass(frozen=True)
class AIConfig:
    """Fully resolved AI settings for this instance."""

    provider: str  # auto | openai | local
    api_key: str
    model: str
    embedding_model: str
    use_local_embeddings: bool

    @property
    def openai_usable(self) -> bool:
        return looks_like_real_key(self.api_key)

    @property
    def effective_provider(self) -> str:
        """Resolve `auto` against whether a usable key is present."""
        if self.provider == "openai":
            return "openai" if self.openai_usable else "local"
        if self.provider == "local":
            return "local"
        return "openai" if self.openai_usable else "local"

    @property
    def embeddings_are_local(self) -> bool:
        """Local embeddings when explicitly requested or when no key exists."""
        return self.use_local_embeddings or not self.openai_usable

    @property
    def embedding_signature(self) -> str:
        """Identifies the vector space, so a model swap can be detected."""
        if self.embeddings_are_local:
            return f"local:all-MiniLM-L6-v2|{CHUNKING_VERSION}"
        return f"openai:{self.embedding_model}|{CHUNKING_VERSION}"

    def masked_key(self) -> str | None:
        if not self.openai_usable:
            return None
        key = self.api_key.strip()
        return f"{key[:6]}…{key[-4:]}" if len(key) > 12 else "configured"


class AIConfigStore:
    """Persists admin overrides for provider, key, and model selection."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or settings.portfolio_dir
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / CONFIG_FILE

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _save(self, data: dict) -> None:
        self.path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def resolve(self) -> AIConfig:
        """Merge the override file over environment defaults."""
        return self._resolve(self._load())

    @staticmethod
    def _resolve(overrides: dict) -> AIConfig:
        api_key = overrides.get("api_key")
        if api_key is None:
            api_key = settings.openai_api_key
        return AIConfig(
            provider=overrides.get("provider") or "auto",
            api_key=(api_key or "").strip(),
            model=overrides.get("model") or settings.openai_model,
            embedding_model=(
                overrides.get("embedding_model") or settings.openai_embedding_model
            ),
            use_local_embeddings=bool(
                overrides.get("use_local_embeddings", settings.use_local_embeddings)
            ),
        )

    def update(
        self,
        provider: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        embedding_model: str | None = None,
        use_local_embeddings: bool | None = None,
        clear_api_key: bool = False,
    ) -> AIConfig:
        """Apply a partial update. Omitted fields keep their current value.

        Refuses, before saving anything, a combination this server cannot
        run: one where search would need local embeddings that are not
        installed. Saved, that would make every question fail, and a host
        whose health check sees that takes the whole site offline.
        """
        data = self._load()

        if provider is not None:
            if provider not in VALID_PROVIDERS:
                raise ValueError(
                    f"Provider must be one of: {', '.join(sorted(VALID_PROVIDERS))}."
                )
            data["provider"] = provider

        if clear_api_key:
            # Drop the override so the environment value applies again.
            data.pop("api_key", None)
        elif api_key is not None and api_key.strip():
            if not looks_like_real_key(api_key):
                raise ValueError("That doesn't look like a valid API key.")
            data["api_key"] = api_key.strip()

        if model is not None and model.strip():
            data["model"] = model.strip()
        if embedding_model is not None and embedding_model.strip():
            data["embedding_model"] = embedding_model.strip()
        if use_local_embeddings is not None:
            data["use_local_embeddings"] = bool(use_local_embeddings)

        # Only a change that breaks a working setup is refused; on an install
        # that can't search yet, saving still has to be possible.
        breaks_search = (
            self._resolve(data).embeddings_are_local
            and not self.resolve().embeddings_are_local
            and not local_embeddings_installed()
        )
        if breaks_search:
            if data.get("use_local_embeddings"):
                raise ValueError(
                    "Local embeddings aren't installed on this server, so search "
                    "would stop working. To stop AI-written answers, set Mode to "
                    "\"Local processor only\" and leave local embeddings off."
                )
            raise ValueError(
                "This server needs an API key for search: local embeddings "
                "aren't installed. Keep a key configured."
            )

        self._save(data)
        return self.resolve()


_store = AIConfigStore()


def get_store() -> AIConfigStore:
    return _store


def resolve_ai_config() -> AIConfig:
    return _store.resolve()
