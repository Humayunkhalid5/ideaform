"""Embedding storage and cosine search.

Works with either column type migration 0001 may have created:

* ``VECTOR(384)`` (pgvector installed): search runs in SQL with ``<=>`` and HNSW.
* ``REAL[]`` (no pgvector): vectors are normalised, so cosine similarity is a dot
  product computed in Python over the *already scoped* candidate rows.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app.services.knowledge.embeddings import get_embedder

logger = logging.getLogger(__name__)

# the column type never changes while the app runs, so the catalog is read once per database
# instead of on every search
_COLUMN_TYPES: dict[str, str] = {}


def _column_type(conn: Connection) -> str:
    key = str(conn.engine.url)
    cached = _COLUMN_TYPES.get(key)
    if cached is not None:
        return cached
    value = (
        conn.execute(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'embeddings'::regclass AND attname = 'embedding'"
            )
        ).scalar()
        or ""
    )
    _COLUMN_TYPES[key] = value
    return value


def uses_pgvector(db: Session) -> bool:
    """True when ``embeddings.embedding`` is a pgvector column (one catalog lookup per database)."""
    return _column_type(db.connection()).startswith("vector")


def _literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{v:.7f}" for v in vector) + "]"


def store_embeddings(
    db: Session, rows: list[tuple[uuid.UUID, list[float]]], model_name: str
) -> None:
    if not rows:
        return
    if uses_pgvector(db):
        stmt = text(
            "INSERT INTO embeddings (chunk_id, model_name, embedding) "
            "VALUES (:chunk_id, :model, CAST(:vec AS vector))"
        )
        params = [{"chunk_id": cid, "model": model_name, "vec": _literal(v)} for cid, v in rows]
    else:
        stmt = text(
            "INSERT INTO embeddings (chunk_id, model_name, embedding) "
            "VALUES (:chunk_id, :model, :vec)"
        )
        params = [{"chunk_id": cid, "model": model_name, "vec": v} for cid, v in rows]
    db.execute(stmt, params)


# (database, model) pairs already checked: the warning is logged once per process, not per search
_CHECKED: set[tuple[str, str]] = set()


def embedding_counts(db: Session) -> dict[str, int]:
    """How many stored vectors each model has."""
    rows = db.execute(text("SELECT model_name, count(*) FROM embeddings GROUP BY model_name ORDER BY model_name"))
    return {name: int(n) for name, n in rows.all()}


def warn_about_other_models(db: Session, model_name: str) -> None:
    """Log once when stored vectors belong to another model: search cannot see those chunks."""
    key = (str(db.connection().engine.url), model_name)
    if key in _CHECKED:
        return
    _CHECKED.add(key)
    others = {name: n for name, n in embedding_counts(db).items() if name != model_name}
    if others:
        logger.warning(
            "%d stored vectors belong to another embedding model (%s) and are ignored by semantic "
            "search; the active model is %s. Run scripts/reembed_all.py to fix this.",
            sum(others.values()), ", ".join(f"{name}: {n}" for name, n in others.items()), model_name,
        )


def semantic_search(
    db: Session,
    query_vector: list[float],
    where_sql: str,
    params: dict,
    k: int,
) -> list[tuple[uuid.UUID, float]]:
    """Top-``k`` chunk ids by cosine similarity among chunks matching ``where_sql``.

    ``where_sql`` is built by the retrieval layer from fixed fragments (never user
    text) and always contains the isolation rule; values travel in ``params``.

    ``query_vector`` must come from the active embedder. Only vectors of that same model are
    compared with it: a cosine between two models' vectors is a meaningless number.
    """
    model_name = get_embedder().model_name
    warn_about_other_models(db, model_name)
    params = {**params, "active_model": model_name}
    base = (
        "FROM research_chunks c JOIN research_sources s ON s.id = c.source_id "
        "JOIN embeddings e ON e.chunk_id = c.id "
        f"WHERE e.model_name = :active_model AND {where_sql}"
    )
    if uses_pgvector(db):
        rows = db.execute(
            text(
                f"SELECT c.id, 1 - (e.embedding <=> CAST(:qvec AS vector)) AS sim {base} "
                "ORDER BY e.embedding <=> CAST(:qvec AS vector) LIMIT :k"
            ),
            {**params, "qvec": _literal(query_vector), "k": k},
        ).all()
        return [(r[0], float(r[1])) for r in rows]

    rows = db.execute(text(f"SELECT c.id, e.embedding {base}"), params).all()
    if not rows:
        return []
    try:
        import numpy as np

        matrix = np.asarray([r[1] for r in rows], dtype="float32")
        sims = matrix @ np.asarray(query_vector, dtype="float32")
        order = np.argsort(-sims)[:k]
        return [(rows[i][0], float(sims[i])) for i in order]
    except ImportError:  # pragma: no cover - numpy ships with sentence-transformers
        scored = [(r[0], sum(a * b for a, b in zip(r[1], query_vector))) for r in rows]
        return sorted(scored, key=lambda x: x[1], reverse=True)[:k]
