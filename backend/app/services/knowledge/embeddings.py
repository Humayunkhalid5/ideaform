"""Local embedding models (CPU) behind one small interface.

``EMBEDDING_BACKEND`` picks the model: ``sentence-transformers`` (pretrained MiniLM) or
``word2vec`` (our own, trained from scratch: see ``word2vec.py``). Vectors of different
models cannot be compared, so after a switch run ``scripts/reembed_all.py``.

``EMBEDDING_BACKEND=hashing`` swaps in a deterministic feature-hashing embedder
so tests run without downloading a model; it is not meant for real retrieval.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.config import get_settings
from app.services.knowledge.text import words

logger = logging.getLogger(__name__)

DIMENSIONS = 384
BACKEND_DIR = Path(__file__).resolve().parents[3]
BACKENDS = ("sentence-transformers", "word2vec", "hashing")


def chunk_header(*, category: str | None = None, location: str | None = None, entity: str | None = None,
                 url: str | None = None) -> str:
    """``[Category: ... | Location: ... | Entity: ... | Source: <domain>]``; empty parts are left out."""
    from urllib.parse import urlsplit

    try:
        domain = (urlsplit(url).hostname or "").removeprefix("www.") if url else ""
    except ValueError:
        domain = ""
    parts = [(label, " ".join(str(value or "").split())[:120]) for label, value in
             (("Category", category), ("Location", location), ("Entity", entity), ("Source", domain))]
    filled = [f"{label}: {value}" for label, value in parts if value]
    return f"[{' | '.join(filled)}]" if filled else ""


def embedding_input(title: str | None, content: str, header: str = "") -> str:
    """The text that is embedded for a stored chunk. Ingestion, re-embedding and training all
    use this, so a chunk always gets the same vector from the same model. ``header`` is the
    metadata line from ``chunk_header``: embedded, never stored in the chunk's text."""
    return f"{header} {title}. {content}" if header else f"{title}. {content}"


def use_model_cache_dir() -> None:
    """Point Hugging Face at HF_HOME from .env before the library is first imported."""
    home = get_settings().hf_home
    if home:
        os.environ.setdefault("HF_HOME", home)


class Embedder(Protocol):
    model_name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str) -> None:
        use_model_cache_dir()
        from sentence_transformers import SentenceTransformer  # heavy import, lazy

        self.model_name = model_name
        self._model = SentenceTransformer(model_name, device="cpu")
        get_dim = getattr(self._model, "get_embedding_dimension", None) or (
            self._model.get_sentence_embedding_dimension
        )
        self.dim = int(get_dim())
        self._lock = threading.Lock()
        if self.dim != DIMENSIONS:
            raise RuntimeError(
                f"{model_name} produces {self.dim}-d vectors but the embeddings column is "
                f"VECTOR({DIMENSIONS}); change the column and re-embed first."
            )

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        with self._lock:  # the model is not re-entrant across threads
            vectors = self._model.encode(
                texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False
            )
        return [v.astype(float).tolist() for v in vectors]


class HashingEmbedder:
    """Bag-of-words feature hashing, L2-normalised. Deterministic, dependency-free."""

    model_name = "hashing-384"
    dim = DIMENSIONS

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * self.dim
            for token in words(text):
                h = int(hashlib.md5(token.encode()).hexdigest(), 16)
                vec[h % self.dim] += 1.0 if (h >> 9) & 1 else -1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


def word2vec_folder() -> Path:
    """``WORD2VEC_MODEL_PATH``; a relative path starts at the backend folder."""
    return BACKEND_DIR / get_settings().word2vec_model_path


class Word2VecEmbedder:
    """Our own skip-gram model (``word2vec.py``), trained by ``scripts/train_word2vec.py``."""

    def __init__(self, folder: Path) -> None:
        from app.services.knowledge.word2vec import MODEL_FILE, Word2VecModel

        if not (folder / MODEL_FILE).is_file():
            raise RuntimeError(
                f"EMBEDDING_BACKEND=word2vec but there is no trained model at {folder / MODEL_FILE}. "
                "Train it first: backend/.venv/Scripts/python scripts/train_word2vec.py "
                "(or set WORD2VEC_MODEL_PATH to the folder that holds it)."
            )
        self._model = Word2VecModel.load(folder)
        self.model_name = self._model.name
        self.dim = self._model.dim
        if self.dim != DIMENSIONS:
            raise RuntimeError(
                f"{self.model_name} produces {self.dim}-d vectors but the embeddings column is "
                f"VECTOR({DIMENSIONS}); train it with {DIMENSIONS} dimensions."
            )

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._model.text_vector(t).tolist() for t in texts]


@lru_cache
def get_embedder() -> Embedder:
    """One model for the whole process: loading it per request cost seconds each time."""
    settings = get_settings()
    if settings.embedding_backend == "hashing":
        return HashingEmbedder()
    if settings.embedding_backend == "word2vec":
        logger.info("loading the word2vec model from %s", word2vec_folder())
        return Word2VecEmbedder(word2vec_folder())
    if settings.embedding_backend != "sentence-transformers":
        raise RuntimeError(f"unknown EMBEDDING_BACKEND {settings.embedding_backend!r}; use one of {BACKENDS}")
    logger.info("loading embedding model %s", settings.embedding_model)
    return SentenceTransformerEmbedder(settings.embedding_model)


def embed_texts(texts: list[str]) -> list[list[float]]:
    return get_embedder().embed(texts)


@lru_cache(maxsize=512)
def _embed_cached(text: str) -> tuple[float, ...]:
    return tuple(get_embedder().embed([text])[0])


def embed_query(text: str) -> list[float]:
    """The vector of one query; the same text (a requirement view asks again and again)
    is encoded once, which also makes the model's per-call overhead go away."""
    return list(_embed_cached(text))
