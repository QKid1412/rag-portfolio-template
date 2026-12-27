"""AI provider choices in `ai_settings`. No API key is ever stored.

With a database every key comes only from the environment (OPENAI_API_KEY,
ANTHROPIC_API_KEY, GEMINI_API_KEY, OPENAI_COMPATIBLE_API_KEY), which the host
keeps encrypted. Saving a key from the console is refused with a message that
says where to put it instead.
"""

from __future__ import annotations

import threading

from app.db import require
from app.services.ai_config import AIConfig, AIConfigStore

KEY_FROM_ENVIRONMENT = (
    "With a database, API keys are never stored: set OPENAI_API_KEY (or "
    "ANTHROPIC_API_KEY, GEMINI_API_KEY, OPENAI_COMPATIBLE_API_KEY) in your "
    "host's environment (Render → Environment) and restart."
)

FIELDS = (
    "provider",
    "model",
    "embedding_model",
    "use_local_embeddings",
    "embedding_provider",
    "anthropic_model",
    "gemini_model",
    "gemini_embedding_model",
    "compatible_model",
    "compatible_embedding_model",
)


class SqlAIConfigStore(AIConfigStore):
    key_from_environment = True

    def __init__(self) -> None:  # noqa: D107 - nothing to load
        self._cache: dict | None = None
        self._lock = threading.Lock()

    def _load(self) -> dict:
        # Read on nearly every request, changed rarely: cached until saved.
        if self._cache is None:
            row = require().fetchone("SELECT * FROM ai_settings WHERE id = 1") or {}
            data = {k: row.get(k) for k in FIELDS if row.get(k) is not None}
            if "use_local_embeddings" in data:
                data["use_local_embeddings"] = bool(data["use_local_embeddings"])
            self._cache = data
        return dict(self._cache)

    def _save(self, data: dict) -> None:
        # Only the listed fields reach the table, so a key can't, whatever
        # `data` holds.
        values = [data.get(k) for k in FIELDS]
        columns = ", ".join(FIELDS)
        placeholders = ", ".join(["%s"] * len(FIELDS))
        updates = ", ".join(f"{k} = excluded.{k}" for k in FIELDS)
        with self._lock:
            require().execute(
                f"INSERT INTO ai_settings (id, {columns}) VALUES (1, {placeholders})"
                f" ON CONFLICT (id) DO UPDATE SET {updates}",
                values,
            )
            self._cache = None

    def update(self, api_key=None, clear_api_key=False, **changes) -> AIConfig:
        if api_key is not None and api_key.strip():
            raise ValueError(KEY_FROM_ENVIRONMENT)
        return super().update(clear_api_key=False, **changes)
