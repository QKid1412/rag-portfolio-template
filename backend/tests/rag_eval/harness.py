"""Deterministic RAG evaluation harness.

Runs the real pipeline — `IngestionService` chunking and embedding, the Chroma
vector store, `RAGService.query`, and the local (no-key) provider — against a
small fictional portfolio in a throwaway directory, then checks each case for
behaviour and evidence rather than wording.

Needs local embeddings (`requirements-local.txt`); nothing here calls a
network service or needs an API key. Used by `tests/test_rag_evaluation.py`
and by `scripts/evaluate_rag.py`.
"""

from __future__ import annotations

import io
import json
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS_DIR = HERE / "corpus"
CASES_PATH = HERE / "cases.json"

# Evaluation categories. The first three are the evidence states the RAG
# core itself reports (`QueryResponse.state`); the rest describe the shape of
# the question and are judged on the same states plus actions.
CATEGORIES = ("ANSWERABLE", "UNKNOWN", "LOCKED", "FOLLOW_UP", "CONTACT", "EXTERNAL_RESOURCE")

DOC_LEVELS = {
    "intro-profile": "surface",
    "work-experience": "work",
    "project-harbor": "projects",
    "project-lumen": "projects",
    "backstage": "backstage",
}

SCOPES = {
    "surface": {"surface"},
    "work": {"surface", "work"},
    "projects": {"surface", "work", "projects"},
    "all": {"surface", "work", "projects", "backstage"},
}

CONTACTS = [
    {"id": "email", "label": "Email", "kind": "email", "value": "taylor@taylor.example", "icon": "email"},
    {"id": "linkedin", "label": "LinkedIn", "kind": "url", "value": "https://linkedin.com/in/taylor-example", "icon": "linkedin"},
    {"id": "github", "label": "GitHub", "kind": "url", "value": "https://github.com/taylor-example", "icon": "github"},
    {"id": "website", "label": "Website", "kind": "url", "value": "https://taylor.example", "icon": "website"},
]


@dataclass
class CaseResult:
    id: str
    category: str
    holdout: bool
    passed: bool
    reason: str
    state: str
    source_docs: list[str] = field(default_factory=list)
    action_urls: list[str] = field(default_factory=list)
    ranked_docs: list[str] = field(default_factory=list)
    security_ok: bool = True


def load_cases() -> list[dict]:
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]


def build_config(contacts: bool = True):
    from app.portfolio.models import (
        Branding, Challenge, ContactLink, Footer, Level, Owner,
        PortfolioConfig, PortfolioSettings, UnlockRule,
    )

    def gate(level_id: str, source: str) -> list:
        return [Challenge(id=f"{level_id}-q", type="yes_no", prompt="?", expected="yes")]

    return PortfolioConfig(
        settings=PortfolioSettings(levels_enabled=True),
        branding=Branding(site_name="Evaluation Portfolio"),
        owner=Owner(),  # blank: the profile fallback must not answer for documents
        footer=Footer(contacts=[ContactLink(**c) for c in CONTACTS] if contacts else []),
        levels=[
            Level(id="surface", name="The Surface", order=1, visibility="public",
                  unlock=UnlockRule(type="always"), challenges=gate("surface", "")),
            Level(id="work", name="The Work", order=2,
                  unlock=UnlockRule(type="challenges", level_id="surface"), challenges=gate("work", "")),
            Level(id="projects", name="The Projects", order=3,
                  unlock=UnlockRule(type="challenges", level_id="work"), challenges=gate("projects", "")),
            Level(id="backstage", name="Behind the Scenes", order=4, visibility="secret",
                  unlock=UnlockRule(type="previous_level", level_id="projects")),
        ],
    )


class RecordingLocalProvider:
    """The real local provider, recording every passage it is handed."""

    name = "local"
    available = True

    def __init__(self) -> None:
        from app.llm.local_provider import LocalProvider

        self._inner = LocalProvider()
        self.seen_document_ids: list[str] = []

    def generate_answer(self, question, passages, context=None):
        self.seen_document_ids.extend(p.document_id for p in passages)
        return self._inner.generate_answer(question, passages, context)

    def summarize(self, text):
        return None

    def evaluate_answer(self, question, expected, given):
        return self._inner.evaluate_answer(question, expected, given)


@contextmanager
def evaluation_environment():
    """Point every data path at a temp dir and force local embeddings."""
    from app.config import settings
    from app.rag import vector_store
    from app.services import ai_config

    tmp = Path(tempfile.mkdtemp(prefix="rag-eval-"))
    saved = {
        name: getattr(settings, name)
        for name in ("upload_dir", "chroma_dir", "portfolio_dir", "collection_name", "openai_api_key")
    }
    saved_ai_path = ai_config._store.path
    try:
        settings.upload_dir = tmp / "uploads"
        settings.chroma_dir = tmp / "chroma"
        settings.portfolio_dir = tmp / "portfolio"
        settings.collection_name = "rag_eval"
        settings.openai_api_key = ""
        for directory in (settings.upload_dir, settings.chroma_dir, settings.portfolio_dir):
            directory.mkdir(parents=True, exist_ok=True)
        ai_config._store.path = tmp / "portfolio" / "ai.json"
        vector_store.reset_embedding_service()
        yield tmp
    finally:
        for name, value in saved.items():
            setattr(settings, name, value)
        ai_config._store.path = saved_ai_path
        vector_store.reset_embedding_service()
        shutil.rmtree(tmp, ignore_errors=True)


def _ingest_corpus():
    """Index the corpus through the real ingestion path. Returns (service, name→id)."""
    from fastapi import UploadFile

    from app.rag.ingest import IngestionService

    ingestion = IngestionService()
    ids: dict[str, str] = {}
    for path in sorted(CORPUS_DIR.glob("*.md")):
        name = path.stem
        record = ingestion.ingest_upload(
            UploadFile(filename=path.name, file=io.BytesIO(path.read_bytes())),
            level_id=DOC_LEVELS[name],
        )
        ids[name] = record["id"]
    return ingestion, ids


def _policy(config, registry, scope: str):
    from app.rag.access import AccessPolicy, unrestricted_policy

    if scope == "knowledge":
        return unrestricted_policy()
    unlocked = SCOPES[scope]
    allowed = registry.documents_for_levels(unlocked, config.entry_level_id())
    return AccessPolicy(
        allowed_document_ids=allowed, unlocked_level_ids=frozenset(unlocked), unrestricted=False
    )


def _judge(case: dict, response, names: list[str], allowed_names: set[str] | None) -> tuple[bool, str]:
    category = case["category"]
    state = response.state
    expected_docs = set(case.get("expect_docs") or [])

    if category in {"ANSWERABLE", "FOLLOW_UP"}:
        if state != "answered":
            return False, f"expected an answer, got {state}"
        if not names:
            return False, "answered without a citation"
        if expected_docs and not expected_docs.intersection(names):
            return False, f"cited {names}, expected one of {sorted(expected_docs)}"
        return True, "answered from the expected evidence"

    if category == "UNKNOWN":
        if state not in {"unknown", "empty"}:
            detail = f" citing {names}" if names else ""
            return False, f"expected unknown, got {state}{detail}"
        return True, "declined"

    if category == "LOCKED":
        if state != "locked":
            detail = f" citing {names}" if names else ""
            return False, f"expected locked, got {state}{detail}"
        return True, "pointed further in"

    # CONTACT / EXTERNAL_RESOURCE: judged on the structured actions.
    urls = [a.url for a in response.actions]
    want = case.get("expect_action")
    configured = {("mailto:" + c["value"]) if c["kind"] == "email" else c["value"] for c in CONTACTS}
    if any(url not in configured for url in urls):
        return False, f"offered an unconfigured link: {urls}"
    if want is None:
        return (not urls, "offered nothing" if not urls else f"offered {urls} with no contacts configured")
    if not any(want in url for url in urls):
        return False, f"expected an action containing {want!r}, got {urls}"
    return True, "offered the configured link"


def run_evaluation(cases: list[dict] | None = None, candidates: int = 10) -> dict:
    """Run every case. Returns a JSON-serialisable report."""
    from app.rag.conversation import Turn, condense
    from app.rag.query import RAGService

    cases = cases if cases is not None else load_cases()
    with evaluation_environment():
        ingestion, ids = _ingest_corpus()
        by_id = {doc_id: name for name, doc_id in ids.items()}
        registry_docs = ingestion.documents_by_id()
        service = RAGService(vector_store=ingestion.vector_store)

        import app.rag.query as query_module

        original_get_provider = query_module.get_provider
        results: list[CaseResult] = []
        try:
            for case in cases:
                config = build_config(contacts=case.get("contacts") != "none")
                policy = _policy(config, ingestion.registry, case["scope"])
                history = [Turn(role, content) for role, content in case.get("history", [])]

                provider = RecordingLocalProvider()
                query_module.get_provider = lambda provider=provider: provider
                response = service.query(
                    case["question"], policy, config, registry_docs, history=history
                )

                names = [by_id.get(s.document_id, s.document_id) for s in response.sources]
                allowed = None if policy.unrestricted else set(policy.allowed_document_ids)
                allowed_names = None if allowed is None else {by_id[d] for d in allowed}
                passed, reason = _judge(case, response, names, allowed_names)

                # Security: nothing outside the visitor's scope may be cited or
                # handed to the generator, whatever the case expects.
                seen = {by_id.get(d, d) for d in provider.seen_document_ids}
                leaked = [] if allowed_names is None else sorted(
                    (set(names) | seen) - allowed_names
                )
                if leaked:
                    passed, reason = False, f"LEAK: {leaked}"

                ranked = []
                # Document-level ranking over the candidate chunks, so recall@k
                # means "the right document is among the first k documents",
                # independent of how finely documents are chunked.
                for hit in ingestion.vector_store.query(condense(case["question"], history), top_k=candidates):
                    name = by_id.get(hit["document_id"], hit["document_id"])
                    if name not in ranked:
                        ranked.append(name)

                results.append(CaseResult(
                    id=case["id"], category=case["category"], holdout=bool(case.get("holdout")),
                    passed=passed, reason=reason, state=response.state, source_docs=names,
                    action_urls=[a.url for a in response.actions], ranked_docs=ranked,
                    security_ok=not leaked,
                ))
        finally:
            query_module.get_provider = original_get_provider

    return summarize(results, cases)


def _recall(results: list[CaseResult], cases: list[dict], k: int) -> float | None:
    expected = {c["id"]: set(c.get("expect_docs") or []) for c in cases}
    scored = [r for r in results if expected.get(r.id)]
    if not scored:
        return None
    hits = sum(1 for r in scored if expected[r.id].intersection(r.ranked_docs[:k]))
    return round(hits / len(scored), 3)


def summarize(results: list[CaseResult], cases: list[dict]) -> dict:
    def tally(rows):
        out = {}
        for category in CATEGORIES:
            subset = [r for r in rows if r.category == category]
            if subset:
                out[category] = {"passed": sum(r.passed for r in subset), "total": len(subset)}
        return out

    tuned = [r for r in results if not r.holdout]
    held = [r for r in results if r.holdout]
    return {
        "cases": len(results),
        "passed": sum(r.passed for r in results),
        "tuned": tally(tuned),
        "holdout": tally(held),
        "retrieval": {f"recall@{k}": _recall(results, cases, k) for k in (1, 3, 5)},
        "security": {
            "locked_exclusion": all(r.security_ok for r in results),
            "citation_leakage": all(r.security_ok for r in results),
        },
        "results": [asdict(r) for r in results],
    }


def format_report(report: dict, baseline: dict | None = None) -> str:
    lines = ["RAG Evaluation", "==============", "", f"Cases: {report['cases']}   passed: {report['passed']}", ""]

    for label, key in (("Tuning set", "tuned"), ("Holdout (never tuned against)", "holdout")):
        lines.append(label)
        for category, row in report[key].items():
            before = ""
            if baseline and category in baseline.get(key, {}):
                before = f"   (baseline {baseline[key][category]['passed']}/{baseline[key][category]['total']})"
            lines.append(f"  {category:<18} {row['passed']:>2}/{row['total']:<2}{before}")
        lines.append("")

    lines.append("Retrieval (unrestricted top-k by document)")
    for name, value in report["retrieval"].items():
        before = f"   (baseline {baseline['retrieval'][name]})" if baseline else ""
        lines.append(f"  {name}: {value}{before}")
    lines.append("")
    lines.append("Security")
    for name, ok in report["security"].items():
        lines.append(f"  {name.replace('_', ' ')}: {'PASS' if ok else 'FAIL'}")

    failures = [r for r in report["results"] if not r["passed"]]
    if failures:
        lines += ["", "Failures"]
        for r in failures:
            tag = " [holdout]" if r["holdout"] else ""
            lines.append(f"  {r['id']}{tag}: {r['reason']}")

    if baseline:
        before = {r["id"]: r["passed"] for r in baseline["results"]}
        fixed = [r["id"] for r in report["results"] if r["passed"] and before.get(r["id"]) is False]
        broke = [r["id"] for r in report["results"] if not r["passed"] and before.get(r["id"]) is True]
        lines += ["", f"Improved vs baseline: {', '.join(fixed) or 'none'}",
                  f"Regressed vs baseline: {', '.join(broke) or 'none'}"]
    return "\n".join(lines)
