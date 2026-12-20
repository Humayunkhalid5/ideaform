"""Word2Vec written from scratch: skip-gram with negative sampling (SGNS), NumPy only.

No pretrained weights and no machine-learning library: every formula below is
implemented and trained here, on IdeaForm's own shared knowledge base.

The idea
--------
Words used in similar contexts should get similar vectors. Each word ``w`` has two
vectors of ``dim`` numbers:

* ``v_w`` (matrix ``W_in``): the word as the *centre* of a window. This is the embedding we keep.
* ``u_w`` (matrix ``W_out``): the word as a *context* (neighbour). Only used while training.

Training (one centre word c, one real neighbour o, K random "negative" words n_1..n_K)::

    sigmoid(x) = 1 / (1 + e^-x)

    Loss   L = - log sigmoid(u_o . v_c)  -  sum_k log sigmoid(- u_nk . v_c)
               (real pair: push the score up)  (fake pairs: push the score down)

Because d/dx [-log sigmoid(x)] = sigmoid(x) - 1 and d/dx [-log sigmoid(-x)] = sigmoid(x),
the gradients are "prediction minus label", label 1 for the real pair and 0 for the fakes::

    dL/du_o  = (sigmoid(u_o  . v_c) - 1) * v_c
    dL/du_nk =  sigmoid(u_nk . v_c)      * v_c
    dL/dv_c  = (sigmoid(u_o  . v_c) - 1) * u_o + sum_k sigmoid(u_nk . v_c) * u_nk

and stochastic gradient descent does ``parameter -= learning_rate * gradient``.

From words to a text vector (SIF, "smooth inverse frequency", Arora et al. 2017)
-------------------------------------------------------------------------------
::

    v_text = (1/n) * sum_w  a / (a + p(w)) * v_w      p(w) = share of the corpus that is w
    v_text = v_text - (v_text . c) * c                c = the common component
    v_text = v_text / |v_text|                        unit length, so cosine = dot product

Frequent words ("the") get a small weight, rare words a weight near 1. ``c`` is the direction
that all text vectors share (their first singular vector), learned once at training time.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from app.services.knowledge.text import words

logger = logging.getLogger(__name__)

DIM = 384  # the same as the embeddings column, so no schema change
MODEL_FILE = "word2vec.npz"
META_FILE = "word2vec.json"
SIF_A = 1e-3
_EPS = 1e-8


@dataclass
class TrainConfig:
    """Standard word2vec settings (Mikolov et al. 2013), with more epochs for a small corpus."""

    dim: int = DIM
    window: int = 5  # up to this many neighbours on each side
    negatives: int = 5  # K, fake neighbours per real one
    min_count: int = 3  # rarer words are left out of the vocabulary
    subsample: float = 1e-4  # t in the subsampling formula
    epochs: int = 15
    batch_size: int = 1024  # (centre, context) pairs per update
    lr_start: float = 0.025
    lr_end: float = 0.0001
    sif_a: float = SIF_A
    seed: int = 42


# ------------------------------------------------------------------ the maths


def sigmoid(x: np.ndarray) -> np.ndarray:
    """1 / (1 + e^-x). Scores are clipped to +-30 so e^-x cannot overflow."""
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30.0, 30.0)))


def sgns_forward(v: np.ndarray, u: np.ndarray, neg_mask: np.ndarray | None = None) -> tuple[float, np.ndarray]:
    """Loss (summed over the batch) and the error of every score.

    ``v``: (B, D) centre vectors. ``u``: (B, 1+K, D) output vectors; column 0 is the real context
    o, columns 1..K the negatives n_1..n_K. ``neg_mask`` (B, K) is 0 where a random negative
    happens to be the real context, so that "fake" pair is left out.

    Returns ``loss`` and ``err`` (B, 1+K) = sigmoid(score) - label, label 1 for column 0 and 0
    for the negatives. Every gradient in the module docstring is ``err`` times a vector.
    """
    score = np.matmul(u, v[:, :, None])[:, :, 0]  # u . v_c for every column, shape (B, 1+K)
    # -log sigmoid(x) = log(1 + e^-x) and -log sigmoid(-x) = log(1 + e^x);
    # logaddexp(0, y) = log(1 + e^y) computes them without overflow
    pos_loss = np.logaddexp(0.0, -score[:, 0])
    neg_loss = np.logaddexp(0.0, score[:, 1:])
    err = sigmoid(score)
    err[:, 0] -= 1.0  # prediction - label
    if neg_mask is not None:
        neg_loss = neg_loss * neg_mask
        err[:, 1:] *= neg_mask
    return float(pos_loss.sum() + neg_loss.sum()), err


def sgns_loss_and_grads(
    v: np.ndarray, u_pos: np.ndarray, u_neg: np.ndarray, neg_mask: np.ndarray | None = None
) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    """Loss and the three gradients of the module docstring, written out one by one.

    ``v``: (B, D) centres, ``u_pos``: (B, D) real contexts, ``u_neg``: (B, K, D) negatives.
    Returns ``loss, dL/dv, dL/du_pos, dL/du_neg``. The tests compare these with numerical
    gradients; ``train`` applies the same numbers with fewer copies (``_descend_outputs``).
    """
    u = np.concatenate([u_pos[:, None, :], u_neg], axis=1)
    loss, err = sgns_forward(v, u, neg_mask)
    grad_v = np.matmul(err[:, None, :], u)[:, 0, :]  # (s_o - 1) u_o + sum_k s_k u_k
    grad_u = err[:, :, None] * v[:, None, :]  # err * v_c for every output vector
    return loss, grad_v, grad_u[:, 0, :], grad_u[:, 1:, :]


def _descend(weights: np.ndarray, rows: np.ndarray, grads: np.ndarray, lr: float) -> None:
    """``weights[row] -= lr * gradient``, adding up the gradients of a row that occurs twice."""
    order = np.argsort(rows, kind="stable")
    rows = rows[order]
    starts = np.flatnonzero(np.r_[True, rows[1:] != rows[:-1]])
    weights[rows[starts]] -= lr * np.add.reduceat(grads[order], starts, axis=0)


def _descend_outputs(w_out: np.ndarray, ids: np.ndarray, err: np.ndarray, v: np.ndarray, lr: float) -> None:
    """The output-vector update of a batch: ``u_w -= lr * sum of err * v_c`` over every place
    word w occurs in ``ids`` (B, 1+K).

    Frequent words occur many times in one batch, so their gradients must be added up. Written
    as a matrix: A[w, b] = sum of the errors of word w in row b, and the summed gradients are
    A @ V. That is the same sum as ``_descend`` with ``err * v_c`` rows, about twice as fast.
    """
    batch = len(v)
    unique, slot = np.unique(ids.ravel(), return_inverse=True)
    row = np.repeat(np.arange(batch), ids.shape[1])
    a = np.bincount(slot * batch + row, weights=err.ravel(), minlength=len(unique) * batch)
    w_out[unique] -= lr * (a.reshape(len(unique), batch).astype(np.float32) @ v)


# ------------------------------------------------------------------ corpus


def build_vocab(docs: list[list[str]], min_count: int) -> tuple[list[str], np.ndarray, int]:
    """Words seen at least ``min_count`` times (most frequent first), their counts, all tokens."""
    counts = Counter(token for doc in docs for token in doc)
    kept = sorted(((w, c) for w, c in counts.items() if c >= min_count), key=lambda x: (-x[1], x[0]))
    return [w for w, _ in kept], np.array([c for _, c in kept], dtype=np.int64), sum(counts.values())


def keep_probability(freq: np.ndarray, t: float) -> np.ndarray:
    """Subsampling: keep word w with probability min(1, sqrt(t / p(w)) + t / p(w)).

    "the" teaches little about its neighbours, so most of its occurrences are skipped.
    """
    ratio = t / freq
    return np.minimum(1.0, np.sqrt(ratio) + ratio)


def negative_distribution(counts: np.ndarray) -> np.ndarray:
    """P(w) = count(w)^0.75 / sum count^0.75: the power lifts rare words a little."""
    weights = counts.astype(np.float64) ** 0.75
    return weights / weights.sum()


def skipgram_pairs(
    tokens: np.ndarray, doc_ids: np.ndarray, window: int, rng: np.random.Generator
) -> tuple[np.ndarray, np.ndarray]:
    """Every (centre, context) pair, never crossing a document border.

    Each centre draws its own window size 1..``window``, so near neighbours are used more often.
    """
    reach = rng.integers(1, window + 1, size=len(tokens))
    centres, contexts = [], []
    for d in range(1, window + 1):
        same_doc = doc_ids[:-d] == doc_ids[d:]
        right = np.flatnonzero(same_doc & (reach[:-d] >= d))  # context is d words to the right
        left = np.flatnonzero(same_doc & (reach[d:] >= d)) + d  # context is d words to the left
        centres += [tokens[right], tokens[left]]
        contexts += [tokens[right + d], tokens[left - d]]
    return np.concatenate(centres), np.concatenate(contexts)


# ------------------------------------------------------------------ the trained model


def hashed_unit_vector(key: str, dim: int) -> np.ndarray:
    """A deterministic pseudo-random unit vector for a text with no known word.

    Cosine similarity is undefined for a zero vector, so there must always be a direction.
    It carries no meaning: it is close to nothing in particular.
    """
    raw = b"".join(hashlib.sha256(f"{i}:{key}".encode()).digest() for i in range(dim // 32 + 1))
    vec = np.frombuffer(raw[:dim], dtype=np.uint8).astype(np.float64) - 127.5  # never exactly 0
    return vec / np.linalg.norm(vec)


class Word2VecModel:
    """Word vectors, word frequencies and the common component: all that inference needs."""

    def __init__(self, vocab: list[str], vectors: np.ndarray, freq: np.ndarray,
                 common: np.ndarray, sif_a: float = SIF_A) -> None:
        self.vocab = list(vocab)
        self.vectors = np.asarray(vectors, dtype=np.float32)
        self.freq = np.asarray(freq, dtype=np.float64)
        self.common = np.asarray(common, dtype=np.float64)
        self.sif_a = float(sif_a)
        self.dim = int(self.vectors.shape[1])
        self.index = {word: i for i, word in enumerate(self.vocab)}
        self.sif_weights = self.sif_a / (self.sif_a + self.freq)  # a / (a + p(w))
        self.name = f"word2vec-scratch-{self.dim}-{self.fingerprint()}"

    def fingerprint(self) -> str:
        """Hash of everything that changes an output vector; a retrained model gets a new one."""
        digest = hashlib.sha256()
        digest.update("\n".join(self.vocab).encode("utf-8"))
        for array in (self.vectors, self.freq, self.common, np.array([self.sif_a])):
            digest.update(array.tobytes())
        return digest.hexdigest()[:12]

    def _average(self, text: str) -> np.ndarray | None:
        """The SIF-weighted mean of the known words' vectors, or None when no word is known."""
        ids = [self.index[w] for w in words(text) if w in self.index]
        if not ids:
            return None
        return self.sif_weights[ids] @ self.vectors[ids].astype(np.float64) / len(ids)

    def text_vector(self, text: str) -> np.ndarray:
        """Unit-length vector of a text (see the module docstring). Never zeros, never NaN."""
        mean = self._average(text)
        if mean is not None:
            mean = mean - (mean @ self.common) * self.common  # remove what all texts share
            norm = np.linalg.norm(mean)
            if norm > _EPS:
                return mean / norm
        return hashed_unit_vector(" ".join(words(text)) or text.strip(), self.dim)

    def learn_common_component(self, texts: Iterable[str]) -> None:
        """First singular vector of the training texts' averages (the direction they share).

        For the matrix X (one text per row) it is the top eigenvector of X^T X.
        """
        rows = [m for m in (self._average(t) for t in texts) if m is not None]
        x = np.vstack(rows)
        _, eigenvectors = np.linalg.eigh(x.T @ x)  # eigenvalues in ascending order
        common = eigenvectors[:, -1]
        # an eigenvector's sign is arbitrary; fix it so training is reproducible
        self.common = common * (1.0 if common[np.argmax(np.abs(common))] > 0 else -1.0)
        self.name = f"word2vec-scratch-{self.dim}-{self.fingerprint()}"

    def neighbours(self, word: str, k: int = 8) -> list[tuple[str, float]]:
        """The ``k`` words with the highest cosine similarity to ``word`` (for inspection)."""
        i = self.index.get(word.lower())
        if i is None:
            return []
        unit = self.vectors / np.maximum(np.linalg.norm(self.vectors, axis=1, keepdims=True), _EPS)
        sims = unit @ unit[i]
        sims[i] = -np.inf
        return [(self.vocab[j], float(sims[j])) for j in np.argsort(-sims)[:k]]

    # -------------------------------------------------------------- files

    def save(self, folder: Path, metadata: dict | None = None) -> Path:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / MODEL_FILE
        np.savez_compressed(path, vocab=np.array(self.vocab, dtype=np.str_), vectors=self.vectors,
                            freq=self.freq, common=self.common, sif_a=np.array(self.sif_a))
        meta = {"model_name": self.name, "dim": self.dim, "vocabulary": len(self.vocab), **(metadata or {})}
        (folder / META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, folder: Path) -> Word2VecModel:
        # allow_pickle=False: a model file can hold numbers and text only, never code
        with np.load(Path(folder) / MODEL_FILE, allow_pickle=False) as data:
            return cls(data["vocab"].tolist(), data["vectors"], data["freq"], data["common"],
                       float(data["sif_a"]))


# ------------------------------------------------------------------ training


def train(texts: list[str], config: TrainConfig | None = None) -> tuple[Word2VecModel, dict]:
    """Train on ``texts`` and return the model with its training report (loss per epoch...)."""
    cfg = config or TrainConfig()
    rng = np.random.default_rng(cfg.seed)  # the only source of randomness
    started = time.perf_counter()

    docs = [words(t) for t in texts]
    vocab, counts, total = build_vocab(docs, cfg.min_count)
    if len(vocab) < 2:
        raise ValueError("the corpus has fewer than two words that reach min_count")
    index = {w: i for i, w in enumerate(vocab)}
    freq = counts / total  # p(w), used by subsampling and by SIF
    encoded = [[index[w] for w in doc if w in index] for doc in docs]
    tokens = np.array([i for doc in encoded for i in doc], dtype=np.int32)
    doc_ids = np.repeat(np.arange(len(encoded)), [len(doc) for doc in encoded])
    logger.info("corpus: %d texts, %d tokens, vocabulary %d (min_count %d)",
                len(texts), total, len(vocab), cfg.min_count)

    keep = keep_probability(freq, cfg.subsample)
    # the negative "table" as cumulative probabilities: a uniform number falls on word w
    # with probability P(w)
    negative_cdf = np.cumsum(negative_distribution(counts))
    negative_cdf[-1] = 1.0

    w_in = ((rng.random((len(vocab), cfg.dim)) - 0.5) / cfg.dim).astype(np.float32)
    w_out = np.zeros((len(vocab), cfg.dim), dtype=np.float32)

    losses: list[float] = []
    for epoch in range(cfg.epochs):
        epoch_started = time.perf_counter()
        kept = rng.random(len(tokens)) < keep[tokens]  # new subsample every epoch
        centres, contexts = skipgram_pairs(tokens[kept], doc_ids[kept], cfg.window, rng)
        order = rng.permutation(len(centres))
        centres, contexts = centres[order], contexts[order]

        loss_sum = 0.0
        for start in range(0, len(centres), cfg.batch_size):
            c = centres[start : start + cfg.batch_size]
            o = contexts[start : start + cfg.batch_size]
            n = np.searchsorted(negative_cdf, rng.random((len(c), cfg.negatives)), side="right")
            # the learning rate falls in a straight line from lr_start to lr_end
            done = (epoch + start / len(centres)) / cfg.epochs
            lr = cfg.lr_start + (cfg.lr_end - cfg.lr_start) * done

            mask = (n != o[:, None]).astype(np.float32)
            ids = np.concatenate([o[:, None], n], axis=1)  # column 0 real, 1..K negatives
            v, u = w_in[c], w_out[ids]
            loss, err = sgns_forward(v, u, mask)
            grad_v = np.matmul(err[:, None, :], u)[:, 0, :]  # dL/dv_c, from the old u
            _descend_outputs(w_out, ids, err, v, lr)  # u -= lr * dL/du
            _descend(w_in, c, grad_v, lr)  # v_c -= lr * dL/dv_c
            loss_sum += loss
        losses.append(loss_sum / max(len(centres), 1))
        logger.info("epoch %2d/%d  loss %.4f  pairs %d  %.1f s", epoch + 1, cfg.epochs, losses[-1],
                    len(centres), time.perf_counter() - epoch_started)

    model = Word2VecModel(vocab, w_in, freq, np.zeros(cfg.dim), cfg.sif_a)
    model.learn_common_component(texts)
    return model, {
        "texts": len(texts),
        "tokens": int(total),
        "loss_per_epoch": [round(x, 5) for x in losses],
        "seconds": round(time.perf_counter() - started, 1),
        "config": asdict(cfg),
    }
