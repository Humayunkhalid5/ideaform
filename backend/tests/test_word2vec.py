"""Word2Vec from scratch: the maths, the model file, the backend switch and safe search."""

from __future__ import annotations

import importlib.util
import logging
import sys
import uuid
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import text

from app.config import get_settings
from app.services.knowledge import embeddings, vector_store
from app.services.knowledge.ingest import DocumentIn, ingest_document
from app.services.knowledge.retrieval import Scope, search
from app.services.knowledge.word2vec import (
    MODEL_FILE,
    TrainConfig,
    Word2VecModel,
    _descend,
    _descend_outputs,
    keep_probability,
    negative_distribution,
    sgns_forward,
    sgns_loss_and_grads,
    skipgram_pairs,
    train,
)

ROOT = Path(__file__).resolve().parents[2]

CORPUS = [
    "The startup founder pitched investors and the startup raised funding from investors.",
    "Investors gave the startup founder funding after the founder pitched revenue numbers.",
    "The database stores rows and the database index makes queries on rows fast.",
    "Queries read rows from the database and the index keeps queries fast.",
] * 10
SMALL = TrainConfig(min_count=2, epochs=8, batch_size=64, subsample=1.0)


@pytest.fixture(scope="module")
def trained():
    return train(CORPUS, SMALL)


# ------------------------------------------------------------------ the maths


def test_gradients_match_numerical_gradients():
    rng = np.random.default_rng(0)
    v, u_pos, u_neg = rng.normal(size=(3, 6)), rng.normal(size=(3, 6)), rng.normal(size=(3, 4, 6))
    mask = np.ones((3, 4))
    mask[1, 2] = 0.0
    _, *grads = sgns_loss_and_grads(v, u_pos, u_neg, mask)
    h = 1e-5
    for param, grad in zip((v, u_pos, u_neg), grads):
        numeric = np.zeros_like(param)
        for i in np.ndindex(param.shape):
            original = param[i]
            param[i] = original + h
            up = sgns_loss_and_grads(v, u_pos, u_neg, mask)[0]
            param[i] = original - h
            down = sgns_loss_and_grads(v, u_pos, u_neg, mask)[0]
            param[i] = original
            numeric[i] = (up - down) / (2 * h)  # central difference
        np.testing.assert_allclose(grad, numeric, atol=1e-6)


def test_fast_batch_update_equals_the_plain_gradient_step():
    rng = np.random.default_rng(1)
    w_in, w_out = rng.normal(size=(5, 6)), rng.normal(size=(5, 6))
    c, o = np.array([0, 1, 1]), np.array([2, 3, 2])
    n = np.array([[2, 4], [4, 4], [0, 3]])  # repeated rows must add up
    mask = (n != o[:, None]).astype(float)
    _, g_v, g_pos, g_neg = sgns_loss_and_grads(w_in[c], w_out[o], w_out[n], mask)
    plain_in, plain_out = w_in.copy(), w_out.copy()
    np.add.at(plain_in, c, -0.1 * g_v)
    np.add.at(plain_out, np.concatenate([o, n.ravel()]), -0.1 * np.vstack([g_pos, g_neg.reshape(-1, 6)]))

    ids = np.concatenate([o[:, None], n], axis=1)
    _, err = sgns_forward(w_in[c], w_out[ids], mask)
    grad_v = np.matmul(err[:, None, :], w_out[ids])[:, 0, :]
    fast_out, fast_in = w_out.copy(), w_in.copy()
    _descend_outputs(fast_out, ids, err, w_in[c], 0.1)
    _descend(fast_in, c, grad_v, 0.1)
    np.testing.assert_allclose(fast_out, plain_out, atol=1e-6)
    np.testing.assert_allclose(fast_in, plain_in, atol=1e-12)


def test_subsampling_and_negative_distribution():
    keep = keep_probability(np.array([0.05, 1e-5]), 1e-4)
    assert keep[0] < 0.05 and keep[1] == 1.0  # frequent words are mostly dropped, rare ones kept
    p = negative_distribution(np.array([16, 1]))
    np.testing.assert_allclose(p, [8 / 9, 1 / 9])  # 16^0.75 = 8


def test_pairs_stay_inside_a_document():
    tokens, docs = np.array([0, 1, 2, 3]), np.array([0, 0, 1, 1])
    centres, contexts = skipgram_pairs(tokens, docs, 3, np.random.default_rng(0))
    assert sorted(zip(centres.tolist(), contexts.tolist())) == [(0, 1), (1, 0), (2, 3), (3, 2)]


def test_loss_falls(trained):
    losses = trained[1]["loss_per_epoch"]
    assert losses[-1] < losses[0] * 0.9


def test_training_is_deterministic(trained):
    again, _ = train(CORPUS, SMALL)
    assert again.name == trained[0].name
    np.testing.assert_array_equal(again.vectors, trained[0].vectors)
    other, _ = train(CORPUS, TrainConfig(**{**trained[1]["config"], "seed": 7}))
    assert other.name != trained[0].name  # a retrained model gets a new name


# ------------------------------------------------------------------ text vectors and files


def test_save_and_load_give_identical_vectors(trained, tmp_path):
    model = trained[0]
    model.save(tmp_path, trained[1])
    loaded = Word2VecModel.load(tmp_path)
    assert loaded.name == model.name and loaded.name.startswith("word2vec-scratch-384-")
    for sample in (CORPUS[0], "startup database", "zzz unknown"):
        np.testing.assert_array_equal(loaded.text_vector(sample), model.text_vector(sample))


@pytest.mark.parametrize("sample", [CORPUS[0], "startup", "", "   ", "12345 !!!", "qqqq wwww", "ستارت اپ"])
def test_vectors_are_384d_unit_length_and_deterministic(trained, sample):
    vec = trained[0].text_vector(sample)
    assert vec.shape == (384,) and np.isfinite(vec).all()
    assert np.linalg.norm(vec) == pytest.approx(1.0, abs=1e-6)
    np.testing.assert_array_equal(vec, trained[0].text_vector(sample))


def test_unknown_words_are_skipped(trained):
    model = trained[0]
    np.testing.assert_allclose(model.text_vector("startup qqqq"), model.text_vector("startup"))
    assert not np.allclose(model.text_vector("qqqq"), model.text_vector("wwww"))


# ------------------------------------------------------------------ backend switch


@pytest.fixture
def word2vec_backend(trained, tmp_path, monkeypatch):
    trained[0].save(tmp_path)
    monkeypatch.setattr(get_settings(), "embedding_backend", "word2vec")
    monkeypatch.setattr(get_settings(), "word2vec_model_path", str(tmp_path))
    _clear()
    yield tmp_path
    _clear()


def _clear():
    embeddings.get_embedder.cache_clear()
    embeddings._embed_cached.cache_clear()
    vector_store._CHECKED.clear()


def test_backend_selects_word2vec_without_sentence_transformers(word2vec_backend, trained, monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # importing it would now fail
    embedder = embeddings.get_embedder()
    assert embedder.model_name == trained[0].name and embedder.dim == 384
    assert embedder.embed(["startup"])[0] == embeddings.embed_query("startup")


def test_missing_model_names_the_training_command(word2vec_backend):
    (word2vec_backend / MODEL_FILE).unlink()
    with pytest.raises(RuntimeError, match="scripts/train_word2vec.py"):
        embeddings.get_embedder()


# ------------------------------------------------------------------ database


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ingest(db, title: str, body: str, **kw) -> uuid.UUID:
    scope = {"kb": "A", "licence_note": "CC0", "attribution": "test", **kw}
    result = ingest_document(db, DocumentIn(title=title, text=body, **scope))
    assert result.status == "created", result.reason
    db.commit()
    return result.source_id


def test_search_ignores_vectors_of_another_model(db_session, caplog):
    vector_store._CHECKED.clear()
    mine = _ingest(db_session, "Startup", " ".join(CORPUS[:2]))
    other = _ingest(db_session, "Startup copy", " ".join(CORPUS[:2]) + " Extra startup founder words.")
    db_session.execute(
        text("UPDATE embeddings SET model_name = 'another-model' WHERE chunk_id IN "
             "(SELECT id FROM research_chunks WHERE source_id = :s)"), {"s": other})
    db_session.commit()
    with caplog.at_level(logging.WARNING, logger=vector_store.__name__):
        found = search(db_session, "startup founder investors", scope=Scope(), mode="vector")
        search(db_session, "startup founder", scope=Scope(), mode="vector")
    assert [p.source_id for p in found] == [mine]
    warnings = [r for r in caplog.records if "another-model" in r.getMessage()]
    assert len(warnings) == 1  # clear, but not repeated on every search


def test_reembed_switches_every_kb_and_back(db_session, word2vec_backend, monkeypatch, project):
    from app.models.project import Project

    row = db_session.get(Project, uuid.UUID(project["id"]))
    monkeypatch.setattr(get_settings(), "embedding_backend", "hashing")
    _clear()
    _ingest(db_session, "Startup", " ".join(CORPUS[:2]))
    _ingest(db_session, "Database", " ".join(CORPUS[2:4]), kb="B")
    _ingest(db_session, "Private", " ".join(CORPUS[1:3]), kb="C", user_id=row.user_id, project_id=row.id)
    vectors = text("SELECT chunk_id, embedding FROM embeddings ORDER BY chunk_id")
    before = db_session.execute(vectors).all()
    script = _script("reembed_all")

    monkeypatch.setattr(get_settings(), "embedding_backend", "word2vec")
    _clear()
    name = embeddings.get_embedder().model_name
    assert script.reembed_all(db_session, embeddings.get_embedder(), batch_size=2) == 3
    db_session.commit()
    assert vector_store.embedding_counts(db_session) == {name: 3}
    assert search(db_session, "database rows index", scope=Scope(), mode="vector")[0].title == "Database"

    monkeypatch.setattr(get_settings(), "embedding_backend", "hashing")
    _clear()
    script.reembed_all(db_session, embeddings.get_embedder())
    db_session.commit()
    assert vector_store.embedding_counts(db_session) == {"hashing-384": 3}
    assert db_session.execute(vectors).all() == before  # rolling back restores the same vectors


def test_failed_reembed_keeps_the_old_vectors(db_session):
    _ingest(db_session, "Startup", " ".join(CORPUS[:2]))
    _ingest(db_session, "Database", " ".join(CORPUS[2:4]))

    class Broken:
        model_name, dim, calls = "broken", 384, 0

        def embed(self, texts):
            self.calls += 1
            if self.calls == 2:
                raise ValueError("boom")
            return [[0.0] * 384 for _ in texts]

    with pytest.raises(ValueError, match="boom"):
        _script("reembed_all").reembed_all(db_session, Broken(), batch_size=1)
    db_session.rollback()
    assert vector_store.embedding_counts(db_session) == {"hashing-384": 2}


def test_training_corpus_never_contains_kb_c(db_session, project):
    from app.models.project import Project

    row = db_session.get(Project, uuid.UUID(project["id"]))
    _ingest(db_session, "Public", " ".join(CORPUS[:2]))
    _ingest(db_session, "Secret", " ".join(CORPUS[2:4]), kb="C", user_id=row.user_id, project_id=row.id)
    corpus = _script("train_word2vec").load_corpus(db_session)
    assert len(corpus) == 1 and corpus[0].startswith("Public. ")
