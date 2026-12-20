"""Train IdeaForm's own Word2Vec model (NumPy only, no pretrained vectors).

Reads the chunks of the shared knowledge bases KB-A and KB-B, each with its source title,
from the database in DATABASE_URL. KB-C is private user data and is never read.
The maths is in ``backend/app/services/knowledge/word2vec.py``.

    backend/.venv/Scripts/python scripts/train_word2vec.py
    backend/.venv/Scripts/python scripts/train_word2vec.py --epochs 5 --out D:/models/w2v

Writes ``word2vec.npz`` and ``word2vec.json`` to WORD2VEC_MODEL_PATH (or ``--out``). It only
reads from the database. After training, set EMBEDDING_BACKEND=word2vec and run
``scripts/reembed_all.py``: a retrained model has a new name, so old vectors no longer count.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
CALLER_DIR = Path.cwd()
os.chdir(ROOT / "backend")

from sqlalchemy import text  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.services.knowledge.embeddings import embedding_input, word2vec_folder  # noqa: E402
from app.services.knowledge.word2vec import MODEL_FILE, TrainConfig, train  # noqa: E402

PROBE_WORDS = ("startup", "customer", "database", "revenue")


def load_corpus(db) -> list[str]:
    """KB-A and KB-B only, in a fixed order so the same database gives the same model."""
    rows = db.execute(
        text(
            "SELECT s.title, c.content FROM research_chunks c "
            "JOIN research_sources s ON s.id = c.source_id "
            "WHERE c.kb IN ('A','B') AND s.kb IN ('A','B') "
            "AND c.user_id IS NULL AND c.project_id IS NULL "
            "ORDER BY c.source_id, c.chunk_index"
        )
    ).all()
    return [embedding_input(title, content) for title, content in rows]


def main() -> None:
    defaults = TrainConfig()
    parser = argparse.ArgumentParser(description="Train word2vec from scratch on KB-A and KB-B.")
    parser.add_argument("--out", type=Path, help="model folder (default: WORD2VEC_MODEL_PATH)")
    parser.add_argument("--overwrite", action="store_true", help="replace a model that is already there")
    for name in ("window", "negatives", "min_count", "epochs", "batch_size", "seed"):
        parser.add_argument(f"--{name.replace('_', '-')}", type=int, default=getattr(defaults, name))
    for name in ("subsample", "lr_start", "lr_end"):
        parser.add_argument(f"--{name.replace('_', '-')}", type=float, default=getattr(defaults, name))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    folder = (CALLER_DIR / args.out) if args.out else word2vec_folder()
    if (folder / MODEL_FILE).exists() and not args.overwrite:
        raise SystemExit(f"{folder / MODEL_FILE} already exists. Stored vectors may depend on it; "
                         "use --overwrite to replace it or --out for another folder.")

    with SessionLocal() as db:
        texts = load_corpus(db)
    if not texts:
        raise SystemExit("KB-A and KB-B are empty. Seed them first: scripts/seed_kb/ingest.py")

    config = TrainConfig(**{k: v for k, v in vars(args).items() if k in TrainConfig.__dataclass_fields__})
    model, report = train(texts, config)
    path = model.save(folder, {**report, "corpus": "KB-A + KB-B chunks with source titles",
                               "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})

    print(f"\nmodel       {model.name}")
    print(f"vocabulary  {len(model.vocab)} words, {model.dim} dimensions")
    print(f"corpus      {report['texts']} texts, {report['tokens']} tokens")
    print(f"loss        {report['loss_per_epoch'][0]:.4f} -> {report['loss_per_epoch'][-1]:.4f}")
    print(f"time        {report['seconds']} s")
    print(f"saved       {path}\n\nnearest neighbours (cosine)")
    for word in PROBE_WORDS:
        near = ", ".join(f"{w} {s:.2f}" for w, s in model.neighbours(word)) or "not in the vocabulary"
        print(f"  {word:10} {near}")


if __name__ == "__main__":
    main()
