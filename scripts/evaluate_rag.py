"""Run the deterministic RAG evaluation and print a report.

    python scripts/evaluate_rag.py
    python scripts/evaluate_rag.py --save baseline.json
    python scripts/evaluate_rag.py --compare baseline.json

Uses local embeddings and the local processor only, so it needs
`backend/requirements-local.txt` and no API key. The corpus and cases live in
`backend/tests/rag_eval/`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

# Before the app is imported: a database or bucket in .env stays out of it.
for _name in ("DATABASE_URL", "R2_ACCOUNT_ID", "R2_BUCKET_NAME", "R2_ENDPOINT_URL"):
    os.environ[_name] = ""

from rag_eval.harness import format_report, run_evaluation  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--save", type=Path, help="write the full JSON report here")
    parser.add_argument("--compare", type=Path, help="a previously saved report to diff against")
    args = parser.parse_args()

    # Chroma's telemetry client is noisy and irrelevant here.
    logging.getLogger("chromadb").setLevel(logging.ERROR)

    report = run_evaluation()
    baseline = json.loads(args.compare.read_text(encoding="utf-8")) if args.compare else None
    print(format_report(report, baseline))

    if args.save:
        args.save.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nSaved to {args.save}")

    security_ok = all(report["security"].values())
    return 0 if security_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
