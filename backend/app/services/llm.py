"""Backwards-compatible shim.

Summarization now goes through the provider interface in `app.llm`, which
selects OpenAI or the local processor. This module is kept so existing imports
keep working.
"""

from __future__ import annotations

from app.llm.factory import get_provider


def summarize_document(text: str) -> str | None:
    """Deprecated: use `app.llm.factory.get_provider().summarize(text)`."""
    return get_provider().summarize(text)
