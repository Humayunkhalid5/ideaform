"""Smoke-test retrieval for tech / B2B SaaS ideas after ingesting tech_saas.jsonl (and yelp.jsonl).

    backend/.venv/Scripts/python scripts/seed_kb/check_tech_saas_retrieval.py
    backend/.venv/Scripts/python scripts/seed_kb/check_tech_saas_retrieval.py "your idea text"

Prints the top passages (hybrid + rerank) for a few sample ideas, with their source,
so you can see whether the YC sector stats and case studies come back for SaaS ideas
and Yelp evidence comes back for local-business ideas.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
os.chdir(ROOT / "backend")

from app.db.session import SessionLocal  # noqa: E402
from app.services.knowledge import retrieval  # noqa: E402

SAMPLES = [
    "B2B SaaS that automates invoice follow-ups and collections for small trade contractors; "
    "monthly subscription; competitors QuickBooks and FreshBooks",
    "AI developer tool: a hosted RAG platform that lets engineering teams search internal docs",
    "HR software for SMBs to run payroll and onboarding",
    "a specialty coffee shop with a co-working space",  # control: should hit Yelp evidence
]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
    queries = sys.argv[1:] or SAMPLES
    db = SessionLocal()
    try:
        for q in queries:
            print(f"\n=== {q}")
            passages = retrieval.search(db, q, scope=retrieval.Scope(), k=8, mode="hybrid", rerank=True)
            for i, p in enumerate(passages, 1):
                title = getattr(p, "title", None) or getattr(p, "source_title", "") or ""
                text = (getattr(p, "content", None) or getattr(p, "text", "") or "").replace("\n", " ")
                print(f"{i}. [KB-{p.kb}] [{p.url}] {title[:90]}\n     {text[:160]}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
