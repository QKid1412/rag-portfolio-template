"""Runtime AI configuration: environment defaults plus admin-panel overrides.

Precedence is override-file first, then `.env` / the environment. Keys are
never returned by any endpoint and never reach the browser — callers get
`configured` and a masked hint instead.

Two separate choices:

  answer provider     auto | openai | anthropic | gemini | openai_compatible | local
  embedding provider  auto | openai | gemini | openai_compatible | local

"auto" answers with the first provider that has a usable key, in the order
openai, anthropic, gemini, openai_compatible, else the local processor. Auto
embeddings use the answer provider's own embeddings when it has them (Claude
has none), else an OpenAI key, else a Gemini key, else the local model.

Where keys come from:
  - OpenAI: OPENAI_API_KEY, or (without a database only) a key saved in the
    console, kept in `ai.json` as before.
  - Anthropic, Gemini, OpenAI-compatible: their environment variables only.
    The console shows which variable to set; it never accepts these keys.
  - The OpenAI-compatible base URL is environment-only too: it decides
    where a key is sent, so the console cannot change it.
With a database (`app.db.sql_ai`) no key is ever stored: every key comes
from the environment.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from app.config import Settings, looks_like_real_key, settings

CONFIG_FILE = "ai.json"

# Answer providers that need a key, in the order "auto" tries them.
KEYED_PROVIDERS = ("openai", "anthropic", "gemini", "openai_compatible")
VALID_PROVIDERS = {"auto", "local", *KEYED_PROVIDERS}
# Providers with an embeddings API.
EMBEDDING_PROVIDERS = ("openai", "gemini", "openai_compatible")
VALID_EMBEDDING_PROVIDERS = {"auto", "local", *EMBEDDING_PROVIDERS}

PROVIDER_LABELS = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "gemini": "Google Gemini",
    "openai_compatible": "OpenAI-compatible API",
    "local": "Local processor",
}
KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openai_compatible": "OPENAI_COMPATIBLE_API_KEY",
}
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
LOCAL_EMBEDDING_MODEL = "all-MiniLM-L6-v2"
# Sent as the key to an OpenAI-compatible server configured without one (a
# local Ollama). Never None: the SDK would then send OPENAI_API_KEY there.
NO_KEY = "no-key"

# Model overrides the console may save, per provider. Keys are not here.
MODEL_FIELDS = (
    "model",
    "embedding_model",
    "anthropic_model",
    "gemini_model",
    "gemini_embedding_model",
    "compatible_model",
    "compatible_embedding_model",
)


def local_embeddings_installed() -> bool:
    """Whether this install can embed text without an API (the optional
    `requirements-local.txt`; the light Docker build leaves it out)."""
    from importlib.util import find_spec

    return find_spec("sentence_transformers") is not None

# Part of the index signature: bumped when what gets embedded changes, so an
# index built the old way is flagged for re-indexing like a model change is.
#   sections-v1 — chunks follow document headings; the heading is embedded
CHUNKING_VERSION = "sections-v1"


def _setting(name: str) -> str:
    """A setting, or its built-in default when set to blank (GEMINI_MODEL=)."""
    return (getattr(settings, name) or "").strip() or Settings.model_fields[name].default


def _choice(value: str | None, valid: set[str]) -> str:
    value = (value or "").strip().lower()
    return value if value in valid else "auto"


def mask(key: str) -> str | None:
    """A hint that identifies a key without revealing it."""
    key = (key or "").strip()
    if not key:
        return None
    return f"{key[:6]}…{key[-4:]}" if len(key) > 12 else "configured"


def public_base_url(url: str) -> str:
    """A base URL with any credentials, query, or fragment removed."""
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return ""
    if not parts.scheme or not parts.hostname:
        return ""
    host = parts.hostname
    if parts.port:
        host = f"{host}:{parts.port}"
    return f"{parts.scheme}://{host}{parts.path}"


@dataclass(frozen=True)
class AIConfig:
    """Fully resolved AI settings for this instance.

    `api_key`, `model`, and `embedding_model` are OpenAI's, named as they
    were before other providers existed. Keys are left out of repr().
    """

    provider: str  # auto | openai | anthropic | gemini | openai_compatible | local
    api_key: str = field(repr=False)
    model: str
    embedding_model: str
    use_local_embeddings: bool
    embedding_provider: str = "auto"
    anthropic_api_key: str = field(default="", repr=False)
    anthropic_model: str = ""
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = ""
    gemini_embedding_model: str = ""
    compatible_base_url: str = ""
    compatible_api_key: str = field(default="", repr=False)
    compatible_model: str = ""
    compatible_embedding_model: str = ""

    # -- keys ------------------------------------------------------------

    def key_for(self, provider: str) -> str:
        return {
            "openai": self.api_key,
            "anthropic": self.anthropic_api_key,
            "gemini": self.gemini_api_key,
            "openai_compatible": self.compatible_api_key,
        }.get(provider, "")

    def _compatible_key_ok(self) -> bool:
        # A local server may need no key; a key that is set must look real.
        key = self.compatible_api_key.strip()
        return not key or looks_like_real_key(key)

    def usable(self, provider: str) -> bool:
        """Whether `provider` can answer: its key (and for an OpenAI-
        compatible API, a base URL and a model) is configured."""
        if provider in ("openai", "anthropic", "gemini"):
            return looks_like_real_key(self.key_for(provider))
        if provider == "openai_compatible":
            return bool(
                self.compatible_base_url.strip()
                and self.compatible_model.strip()
                and self._compatible_key_ok()
            )
        return provider == "local"

    @property
    def openai_usable(self) -> bool:
        return self.usable("openai")

    @property
    def configured_providers(self) -> list[str]:
        return [p for p in KEYED_PROVIDERS if self.usable(p)]

    def masked_key(self, provider: str = "openai") -> str | None:
        if provider == "openai_compatible":
            return mask(self.compatible_api_key) if self.compatible_api_key.strip() else None
        if not self.usable(provider):
            return None
        return mask(self.key_for(provider))

    # -- answering -------------------------------------------------------

    @property
    def effective_provider(self) -> str:
        """Resolve `auto` (or an unusable choice) against the configured keys."""
        if self.provider in KEYED_PROVIDERS:
            return self.provider if self.usable(self.provider) else "local"
        if self.provider == "local":
            return "local"
        for candidate in KEYED_PROVIDERS:
            if self.usable(candidate):
                return candidate
        return "local"

    def model_for(self, provider: str) -> str:
        return {
            "openai": self.model,
            "anthropic": self.anthropic_model,
            "gemini": self.gemini_model,
            "openai_compatible": self.compatible_model,
        }.get(provider, "")

    def base_url_for(self, provider: str) -> str | None:
        if provider == "gemini":
            return GEMINI_BASE_URL
        if provider == "openai_compatible":
            return self.compatible_base_url.strip() or None
        return None

    # -- embeddings ------------------------------------------------------

    def embedding_model_for(self, provider: str) -> str:
        return {
            "openai": self.embedding_model,
            "gemini": self.gemini_embedding_model,
            "openai_compatible": self.compatible_embedding_model,
            "local": LOCAL_EMBEDDING_MODEL,
        }.get(provider, "")

    def embeddings_usable(self, provider: str) -> bool:
        """Whether `provider` can embed: a key plus an embedding model."""
        if provider == "openai":
            return self.openai_usable
        if provider == "gemini":
            return self.usable("gemini") and bool(self.gemini_embedding_model.strip())
        if provider == "openai_compatible":
            return bool(
                self.compatible_base_url.strip()
                and self.compatible_embedding_model.strip()
                and self._compatible_key_ok()
            )
        return False

    @property
    def effective_embedding_provider(self) -> str:
        if self.use_local_embeddings:
            return "local"
        choice = self.embedding_provider
        if choice in EMBEDDING_PROVIDERS:
            return choice if self.embeddings_usable(choice) else "local"
        if choice == "local":
            return "local"
        answer = self.effective_provider
        if answer in EMBEDDING_PROVIDERS and self.embeddings_usable(answer):
            return answer
        for candidate in ("openai", "gemini"):
            if self.embeddings_usable(candidate):
                return candidate
        return "local"

    @property
    def embeddings_are_local(self) -> bool:
        """Local embeddings when requested or when no API can embed."""
        return self.effective_embedding_provider == "local"

    @property
    def embedding_signature(self) -> str:
        """Identifies the vector space, so a provider or model swap is detected.

        OpenAI and local keep the format they always had, so an existing
        index is not flagged for re-indexing by this change.
        """
        provider = self.effective_embedding_provider
        if provider == "local":
            return f"local:{LOCAL_EMBEDDING_MODEL}|{CHUNKING_VERSION}"
        if provider == "openai":
            return f"openai:{self.embedding_model}|{CHUNKING_VERSION}"
        return f"{provider}:{self.embedding_model_for(provider)}|{CHUNKING_VERSION}"


def no_embeddings_message(config: AIConfig) -> str:
    """Why nothing can embed, in words the owner can act on.

    Only meaningful when embeddings are local and the local model is not
    installed.
    """
    install = "install backend/requirements-local.txt (local embeddings)"
    if config.use_local_embeddings:
        return (
            "No embeddings available: local embeddings are switched on but not "
            "installed. Install backend/requirements-local.txt or switch them off."
        )
    choice = config.embedding_provider
    if choice in EMBEDDING_PROVIDERS:
        needs = KEY_ENV[choice]
        if choice == "gemini":
            needs = "GEMINI_API_KEY and GEMINI_EMBEDDING_MODEL"
        elif choice == "openai_compatible":
            needs = "OPENAI_COMPATIBLE_BASE_URL and OPENAI_COMPATIBLE_EMBEDDING_MODEL"
        return (
            f"No embeddings available: {PROVIDER_LABELS[choice]} is chosen for "
            f"embeddings but not configured (set {needs}), and local embeddings "
            "aren't installed."
        )
    if config.effective_provider == "anthropic":
        return (
            "No embeddings available: Anthropic has no embeddings API. Set "
            "OPENAI_API_KEY or GEMINI_API_KEY for embeddings, configure an "
            f"OpenAI-compatible embedding model, or {install}."
        )
    return (
        f"No embeddings available: {install} or configure an API key "
        "(OpenAI, Gemini, or an OpenAI-compatible embedding model)."
    )


class AIConfigStore:
    """Persists admin overrides for provider, key, and model selection."""

    # Without a database the OpenAI key may be saved here from the console.
    key_from_environment = False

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

        def pick(name: str, default: str) -> str:
            return (overrides.get(name) or default or "").strip()

        return AIConfig(
            provider=_choice(overrides.get("provider") or settings.ai_provider, VALID_PROVIDERS),
            api_key=(api_key or "").strip(),
            model=overrides.get("model") or settings.openai_model,
            embedding_model=(
                overrides.get("embedding_model") or settings.openai_embedding_model
            ),
            use_local_embeddings=bool(
                overrides.get("use_local_embeddings", settings.use_local_embeddings)
            ),
            embedding_provider=_choice(
                overrides.get("embedding_provider") or settings.embedding_provider,
                VALID_EMBEDDING_PROVIDERS,
            ),
            # Keys and the base URL: environment only, whatever the file says.
            anthropic_api_key=(settings.anthropic_api_key or "").strip(),
            anthropic_model=pick("anthropic_model", _setting("anthropic_model")),
            gemini_api_key=(settings.gemini_api_key or "").strip(),
            gemini_model=pick("gemini_model", _setting("gemini_model")),
            gemini_embedding_model=pick(
                "gemini_embedding_model", _setting("gemini_embedding_model")
            ),
            compatible_base_url=(settings.openai_compatible_base_url or "").strip(),
            compatible_api_key=(settings.openai_compatible_api_key or "").strip(),
            compatible_model=pick("compatible_model", settings.openai_compatible_model),
            compatible_embedding_model=pick(
                "compatible_embedding_model", settings.openai_compatible_embedding_model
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
        embedding_provider: str | None = None,
        anthropic_model: str | None = None,
        gemini_model: str | None = None,
        gemini_embedding_model: str | None = None,
        compatible_model: str | None = None,
        compatible_embedding_model: str | None = None,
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

        if embedding_provider is not None:
            if embedding_provider not in VALID_EMBEDDING_PROVIDERS:
                raise ValueError(
                    "Embedding provider must be one of: "
                    f"{', '.join(sorted(VALID_EMBEDDING_PROVIDERS))}."
                )
            data["embedding_provider"] = embedding_provider

        if clear_api_key:
            # Drop the override so the environment value applies again.
            data.pop("api_key", None)
        elif api_key is not None and api_key.strip():
            if not looks_like_real_key(api_key):
                raise ValueError("That doesn't look like a valid API key.")
            data["api_key"] = api_key.strip()

        models = {
            "model": model,
            "embedding_model": embedding_model,
            "anthropic_model": anthropic_model,
            "gemini_model": gemini_model,
            "gemini_embedding_model": gemini_embedding_model,
            "compatible_model": compatible_model,
            "compatible_embedding_model": compatible_embedding_model,
        }
        for name, value in models.items():
            if value is not None and value.strip():
                data[name] = value.strip()
        if use_local_embeddings is not None:
            data["use_local_embeddings"] = bool(use_local_embeddings)

        # Only a change that breaks a working setup is refused; on an install
        # that can't search yet, saving still has to be possible.
        after = self._resolve(data)
        breaks_search = (
            after.embeddings_are_local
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
            if after.embedding_provider == "local":
                raise ValueError(
                    "Local embeddings aren't installed on this server, so search "
                    "would stop working. Keep an embedding provider that has a key."
                )
            if after.embedding_provider in EMBEDDING_PROVIDERS:
                raise ValueError(
                    f"{PROVIDER_LABELS[after.embedding_provider]} can't embed on this "
                    "server (no key or embedding model configured), and local "
                    "embeddings aren't installed, so search would stop working."
                )
            raise ValueError(
                "This server needs an API key for search: local embeddings "
                "aren't installed. Keep a key configured."
            )

        self._save(data)
        return self.resolve()


def make_store() -> AIConfigStore:
    from app.db import get_database

    if get_database() is not None:
        from app.db.sql_ai import SqlAIConfigStore

        return SqlAIConfigStore()
    return AIConfigStore()


_store: AIConfigStore | None = None


def get_store() -> AIConfigStore:
    global _store
    if _store is None:
        _store = make_store()
    return _store


def resolve_ai_config() -> AIConfig:
    return get_store().resolve()
