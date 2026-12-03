"""Shared test setup."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def _fresh_daily_ai_cap():
    """Each test starts with the whole day's AI allowance.

    The cap is process-wide, so without this, tests that use a model double
    named "openai" would slowly spend it and flip later tests to the local
    processor.
    """
    from app.llm.factory import daily_cap

    daily_cap.reset()
    yield
    daily_cap.reset()
