"""The RAG evaluation corpus, as a regression guard.

Runs `rag_eval/harness.py` end to end with real local embeddings. Skipped when
`sentence-transformers` isn't installed (the light, API-key install), so the
core suite never needs a model download or a key.

What is asserted, and why these and not "every case passes":

  * security is absolute — nothing outside a visitor's scope is ever cited
    or handed to the generator, in any case
  * no false answers — an UNKNOWN or LOCKED question is never answered by
    quoting something else. This is the failure that misleads a visitor,
    so it has no tolerance
  * the overall pass count does not drop below what was measured when the
    evidence rule was introduced. That floor is a tripwire for regressions,
    not a target to tune toward; the remaining failures are documented
    limitations of local embeddings (see scripts/evaluate_rag.py output)
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

pytest.importorskip("sentence_transformers", reason="local embeddings not installed")

from rag_eval.harness import run_evaluation  # noqa: E402

# ChromaDB's own internals trip a Pydantic 2.11 deprecation hundreds of times
# once a real index is used. Upstream and harmless; filtered by its exact text.
pytestmark = pytest.mark.filterwarnings(
    "ignore:Accessing the 'model_fields' attribute on the instance is deprecated"
)

# Measured when the evidence rule landed: 61 of 66 (baseline was 51).
PASS_FLOOR = 61


@pytest.fixture(scope="module")
def report():
    return run_evaluation()


def test_nothing_outside_scope_is_ever_cited_or_generated_from(report):
    assert report["security"]["locked_exclusion"]
    leaks = [r["id"] for r in report["results"] if not r["security_ok"]]
    assert leaks == []


def test_unknown_and_locked_questions_are_never_answered(report):
    false_answers = [
        (r["id"], r["source_docs"])
        for r in report["results"]
        if r["category"] in {"UNKNOWN", "LOCKED"} and r["state"] == "answered"
    ]
    assert false_answers == []


def test_contact_and_resource_links_are_only_configured_ones(report):
    bad = [
        r["id"] for r in report["results"]
        if r["category"] in {"CONTACT", "EXTERNAL_RESOURCE"} and not r["passed"]
    ]
    assert bad == []


def test_overall_quality_does_not_regress(report):
    failures = [f"{r['id']}: {r['reason']}" for r in report["results"] if not r["passed"]]
    assert report["passed"] >= PASS_FLOOR, "\n".join(failures)
