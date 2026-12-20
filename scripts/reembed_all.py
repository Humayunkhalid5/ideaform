"""Re-embed every stored chunk (KB-A, KB-B and KB-C) with the active embedding model.

Run it after changing EMBEDDING_BACKEND or retraining word2vec: search only uses vectors
whose ``model_name`` is the active one. Back up the database and stop the API and any
worker first.

    powershell -File scripts/backup_db.ps1 -Database "<name>"
    backend/.venv/Scripts/python scripts/reembed_all.py --dry-run
    backend/.venv/Scripts/python scripts/reembed_all.py

Everything happens in one transaction: if any step fails, the old vectors stay as they were.
To roll back to MiniLM, set EMBEDDING_BACKEND=sentence-transformers and run it again.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.chdir(ROOT / "backend")

from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.services.knowledge.embeddings import Embedder, embedding_input, get_embedder  # noqa: E402
from app.services.knowledge.ingest import embedding_header  # noqa: E402
from app.services.knowledge.vector_store import embedding_counts, store_embeddings  # noqa: E402


def reembed_all(db: Session, embedder: Embedder, batch_size: int = 256, progress=lambda done, total: None) -> int:
    """Replace every vector, batch by batch, in the caller's transaction. The caller commits."""
    # other sessions can read, but not write, vectors until this transaction ends
    db.execute(text("SET LOCAL lock_timeout = '10s'"))
    db.execute(text("LOCK TABLE embeddings IN SHARE ROW EXCLUSIVE MODE"))
    chunks = db.execute(
        text("SELECT c.id, s.title, c.content, s.category, s.location, s.url FROM research_chunks c "
             "JOIN research_sources s ON s.id = c.source_id ORDER BY c.id")
    ).all()
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        # the same text ingestion embeds (knowledge.ingest.source_header)
        vectors = embedder.embed([
            embedding_input(title, content,
                            embedding_header(category=category, location=location, entity=title, url=url))
            for _, title, content, category, location, url in batch
        ])
        ids = [row[0] for row in batch]
        db.execute(text("DELETE FROM embeddings WHERE chunk_id = ANY(:ids)"), {"ids": ids})
        store_embeddings(db, list(zip(ids, vectors)), embedder.model_name)
        progress(start + len(batch), len(chunks))
    counts = embedding_counts(db)
    expected = {embedder.model_name: len(chunks)} if chunks else {}
    if counts != expected:
        raise RuntimeError(f"expected {expected} after re-embedding but found {counts}")
    return len(chunks)


def show(title: str, counts: dict[str, int]) -> None:
    print(title)
    for name, n in counts.items():
        print(f"  {name:48} {n}")
    if not counts:
        print("  (no vectors)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-embed every chunk with the active model.")
    parser.add_argument("--dry-run", action="store_true", help="show what would change; write nothing")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    embedder = get_embedder()  # fails here, before any change, when the model is missing
    started = time.perf_counter()
    with SessionLocal() as db:
        url = db.get_bind().url
        print(f"database      {url.host}:{url.port} {url.database!r}")
        print(f"active model  {embedder.model_name}")
        show("vectors per model before:", embedding_counts(db))
        per_kb = db.execute(text("SELECT kb, count(*) FROM research_chunks GROUP BY kb ORDER BY kb")).all()
        print("chunks to embed: " + ", ".join(f"KB-{kb} {n}" for kb, n in per_kb))
        if args.dry_run:
            print("dry run: nothing was changed")
            return
        try:
            total = reembed_all(db, embedder, args.batch_size,
                                lambda done, all_: print(f"  {done}/{all_}", flush=True))
            db.commit()
        except BaseException:
            db.rollback()
            print("FAILED: rolled back, the old vectors are unchanged", file=sys.stderr)
            raise
        show("vectors per model after:", embedding_counts(db))
    print(f"re-embedded {total} chunks in {time.perf_counter() - started:.0f} s")


if __name__ == "__main__":
    main()
