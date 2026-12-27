"""Shared test setup."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Tests never use the developer's database, bucket, or AI keys from .env:
# the stores are chosen at import, so blank these before the app is imported
# (an environment variable wins over .env). Tests that need Postgres read
# TEST_DATABASE_URL themselves; tests that need a provider use a fake client.
for _name in (
    "DATABASE_URL",
    "R2_ACCOUNT_ID",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_BUCKET_NAME",
    "R2_ENDPOINT_URL",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "OPENAI_COMPATIBLE_API_KEY",
    "OPENAI_COMPATIBLE_BASE_URL",
    "OPENAI_COMPATIBLE_MODEL",
    "OPENAI_COMPATIBLE_EMBEDDING_MODEL",
):
    os.environ[_name] = ""
# Provider choices from .env would change which code paths the tests take.
os.environ["AI_PROVIDER"] = "auto"
os.environ["EMBEDDING_PROVIDER"] = "auto"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def _fresh_daily_ai_cap(monkeypatch):
    """Each test starts with the whole day's AI allowance.

    The cap is process-wide, so without this, tests that use a model double
    named "openai" would slowly spend it and flip later tests to the local
    processor.
    """
    from app.llm import factory
    from app.llm.factory import daily_cap
    from app.api.routes import limiter
    from app.llm.visitor_allowance import memory_ledger
    from app.portfolio.models import PortfolioConfig
    from app.request_guard import reset_requests
    from app.security import reset_wrong_keys

    # The default limit, not the one saved in this computer's own portfolio.
    monkeypatch.setattr(factory, "load_config", PortfolioConfig)
    # Every test comes from the same address.
    limiter.reset()
    reset_wrong_keys()
    reset_requests()
    daily_cap.reset()
    memory_ledger.reset()
    yield
    daily_cap.reset()
    memory_ledger.reset()
