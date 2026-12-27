"""Ask a fixed list of questions, and compare the answers with last time's.

    python scripts/check_answers.py my-documents/answer-check --documents my-documents/final
    python scripts/check_answers.py my-documents/answer-check --answers from-the-site.json

The first asks the AI service whose key is in `.env`, with the documents in a
temporary index: about one paid answer per question, and nothing on the site,
its database or its question log is touched. The second only judges answers
that were collected elsewhere: `{"<case id>": {"state": ..., "answer": ...}}`.

The folder holds `cases.json`; keep it out of git when the questions are about
real documents (`my-documents/` is):

    {"tiers": {"life": ["hobbies.md"]},          files not listed are open to all
     "cases": [{"id": "role", "question": "...",
                "must": [["teacher", "tutor"], ["music"]],  one of each group
                "must_not": ["piano"],
                "state": ["answered"],
                "open": ["life"],                    tiers this visitor opened
                "serious": true,                     no jokes, no "!"
                "history": [["user", "..."], ["assistant", "..."]]}]}

Each run is saved there as `<date>-<time>.json` and compared with the newest
earlier one. The exit code is 1 when a question that passed before now fails.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

OPEN = "open"
JOKES = ("!", "！", "😄", "😉", "😂", "哈哈")


def problems(case: dict, result: dict) -> list[str]:
    """What is wrong with one answer; empty when it passes."""
    answer = result.get("answer") or ""
    text = answer.casefold()
    found = []
    states = case.get("state") or ["answered"]
    if result.get("state") not in states:
        found.append(f"{result.get('state')} instead of {' or '.join(states)}")
    if result.get("state") == "answered":
        for group in case.get("must", []):
            options = [group] if isinstance(group, str) else group
            if not any(option.casefold() in text for option in options):
                found.append(f"doesn't say {' / '.join(options)}")
    found += [f"says {word}" for word in case.get("must_not", []) if word.casefold() in text]
    if case.get("serious"):
        found += [f"not serious ({mark})" for mark in JOKES if mark in answer][:1]
    return found


def compare(cases: list[dict], before: dict, now: dict) -> dict[str, list[str]]:
    """Case ids that got better or worse, and those that fail as before."""
    out: dict[str, list[str]] = {"better": [], "worse": [], "failing": []}
    for case in cases:
        key = case["id"]
        failed = bool(problems(case, now[key])) if key in now else None
        if failed is None:
            continue
        failed_before = bool(problems(case, before[key])) if key in before else None
        if failed and failed_before is False:
            out["worse"].append(key)
        elif failed:
            out["failing"].append(key)
        elif failed_before:
            out["better"].append(key)
    return out


def ask_all(cases: list[dict], tiers: dict[str, list[str]], documents: Path) -> dict:
    # Before the app is imported: the real database and bucket stay out of it.
    for name in ("DATABASE_URL", "R2_ACCOUNT_ID", "R2_BUCKET_NAME", "R2_ENDPOINT_URL"):
        os.environ[name] = ""
    logging.getLogger("chromadb").setLevel(logging.ERROR)

    from fastapi import UploadFile
    from rag_eval.harness import evaluation_environment

    from app.config import settings
    from app.llm.factory import get_provider, last_provider_error, reset_provider
    from app.portfolio.models import Challenge, Level, PortfolioConfig, PortfolioSettings
    from app.portfolio.unlocking import Access
    from app.rag import vector_store
    from app.rag.access import AccessPolicy, readable_documents
    from app.rag.conversation import Turn
    from app.rag.ingest import IngestionService
    from app.rag.query import RAGService

    key = settings.openai_api_key
    levels = [Level(id=OPEN, name="Work", order=1, access="public")]
    for order, name in enumerate(tiers, 2):
        gate = Challenge(id=f"{name}-q", type="yes_no", prompt="?", expected="yes")
        levels.append(Level(id=name, name=name.title(), order=order, access="challenge", challenges=[gate]))
    config = PortfolioConfig(settings=PortfolioSettings(levels_enabled=True), levels=levels)
    tier_of = {file: name for name, files in tiers.items() for file in files}

    results = {}
    with evaluation_environment():
        settings.openai_api_key = key
        vector_store.reset_embedding_service()
        reset_provider()
        print(f"Answered by: {get_provider().name}")
        ingestion = IngestionService()
        for path in sorted(documents.glob("*.md")):
            upload = UploadFile(filename=path.name, file=io.BytesIO(path.read_bytes()))
            ingestion.ingest_upload(upload, level_id=tier_of.get(path.name, OPEN))
        registry_docs = ingestion.documents_by_id()
        service = RAGService(vector_store=ingestion.vector_store)
        for case in cases:
            opened = frozenset({OPEN, *case.get("open", [])})
            access = Access(open_tiers=opened, invitations=frozenset())
            policy = AccessPolicy(
                allowed_document_ids=readable_documents(config, ingestion.registry, access),
                unlocked_level_ids=opened,
                unrestricted=False,
            )
            history = [Turn(role, text) for role, text in case.get("history", [])]
            started, first = time.perf_counter(), []
            reply = service.query(
                case["question"], policy, config, registry_docs, history=history,
                on_text=lambda _text: first or first.append(time.perf_counter() - started),
            )
            results[case["id"]] = {
                "state": reply.state,
                "answer": reply.answer,
                "provider": reply.provider,
                "seconds": round(time.perf_counter() - started, 1),
                "first_words": round(first[0], 1) if first else None,
            }
        if error := last_provider_error():
            print(f"The AI service failed at least once: {error.message}")
    reset_provider()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="where cases.json is and results are kept")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--documents", type=Path, help="ask now, from the .md files in this folder")
    source.add_argument("--answers", type=Path, help="judge answers collected elsewhere")
    parser.add_argument("--compare", type=Path, help="an earlier result (default: the newest one)")
    parser.add_argument("--only", nargs="*", help="just these case ids")
    args = parser.parse_args()

    spec = json.loads((args.folder / "cases.json").read_text(encoding="utf-8"))
    cases = [case for case in spec["cases"] if not args.only or case["id"] in args.only]
    earlier = sorted(args.folder.glob("20*.json"))
    before_path = args.compare or (earlier[-1] if earlier else None)
    before = json.loads(before_path.read_text(encoding="utf-8")) if before_path else {}

    if args.answers:
        now = json.loads(args.answers.read_text(encoding="utf-8"))
    else:
        now = ask_all(cases, spec.get("tiers", {}), args.documents)

    for case in cases:
        if case["id"] in now and (wrong := problems(case, now[case["id"]])):
            print(f"\n✗ {case['id']}: {case['question']}\n  {'; '.join(wrong)}\n  → {now[case['id']]['answer'][:300]}")
    asked = [case for case in cases if case["id"] in now]
    passed = sum(not problems(case, now[case["id"]]) for case in asked)
    print(f"\n{passed} of {len(asked)} pass")
    changed = compare(cases, before, now)
    if before_path:
        print(f"Compared with {before_path.name}: better {changed['better'] or 'none'}, worse {changed['worse'] or 'none'}")
    if not args.only:
        target = args.folder / f"{time.strftime('%Y-%m-%d-%H%M')}.json"
        target.write_text(json.dumps(now, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Saved to {target}")
    return 1 if changed["worse"] else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
