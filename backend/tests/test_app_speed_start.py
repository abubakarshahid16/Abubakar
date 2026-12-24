"""The app opens first and the search index fills beside it (24 Dec 2026: a start with 600 new papers took over three minutes)."""

from __future__ import annotations

import threading

import numpy as np
import pytest

from app import db, embedder, vector_store
from app.config import settings
from app.db import connect

pytestmark = pytest.mark.skipif(
    not vector_store._extension()[0], reason="sqlite-vec does not load here"
)


def _vector(seed: int) -> np.ndarray:
    v = (
        np.random.default_rng(seed)
        .standard_normal(embedder.EMBEDDING_DIM)
        .astype("float32")
    )
    return v / np.linalg.norm(v)


def _paper(doc: str, seed: int) -> None:
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at) VALUES (?, 'f.pdf', ?, 1, 'x', 'ready', '2026')",
            (doc, doc),
        )
        conn.execute(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)"
            " VALUES (?, ?, 'f', 0, 1, 1, 't', 1, 'h')",
            (f"c-{doc}", doc),
        )
        conn.execute(
            "INSERT INTO chunk_vectors (chunk_id, document_id, dim, vector, model, created_at) VALUES (?, ?, ?, ?, ?, '2026')",
            (
                f"c-{doc}",
                doc,
                embedder.EMBEDDING_DIM,
                _vector(seed).tobytes(),
                embedder.embedding_tag(),
            ),
        )


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "vector_backend", "sqlite_vec")
    db.reset_connection()
    vector_store.reset()
    db.init_db()
    for i in range(3):
        _paper(f"d{i}", i)
    yield {f"d{i}" for i in range(3)}
    vector_store._filled.set()
    vector_store.reset()
    db.reset_connection()


def _found(scope, seed: int = 0) -> set[str]:
    return {
        r["chunk_id"]
        for r in vector_store.search(
            lambda: _vector(seed), limit=10, allowed_document_ids=frozenset(scope)
        )
    }


def test_the_start_does_not_wait_for_the_index_and_a_search_gets_the_whole_of_it(
    library, monkeypatch
):
    release, started, after, found = threading.Event(), threading.Event(), [], []
    real = vector_store.sync

    def slow():
        started.set()
        assert release.wait(20)
        return real()

    monkeypatch.setattr(vector_store, "sync", slow)
    thread = vector_store.startup_in_background(then=lambda: after.append("checked"))
    assert started.wait(10) and thread.is_alive() and after == []
    assert vector_store.status()["filling"] is True
    vector_store.keep_level()  # the worker does not wait for the fill
    search = threading.Thread(target=lambda: found.append(_found(library)))
    search.start()
    search.join(0.5)
    assert found == [], "half an index must never answer as if it were the whole"
    release.set()
    thread.join(20)
    search.join(20)
    assert after == ["checked"] and found == [{"c-d0", "c-d1", "c-d2"}]
    assert vector_store.status()["filling"] is False


def test_a_start_that_is_cut_off_keeps_the_papers_it_copied(library, monkeypatch):
    real, copied = vector_store._remove, []

    def cut_off(idx, document_id, incoming):
        if len(copied) == 2:
            raise KeyboardInterrupt
        copied.append(document_id)
        return real(idx, document_id, incoming)

    monkeypatch.setattr(vector_store, "_remove", cut_off)
    with pytest.raises(KeyboardInterrupt):
        vector_store.sync()
    monkeypatch.setattr(vector_store, "_remove", real)
    assert vector_store.sync()["documents_synced"] == 1
    assert _found(library) == {"c-d0", "c-d1", "c-d2"}


def test_a_paper_just_read_goes_into_the_index_at_once(library, monkeypatch):
    vector_store.startup()
    _paper("new", 9)
    vector_store.keep_level()
    monkeypatch.setattr(
        vector_store,
        "sync",
        lambda: pytest.fail("the next question had something to copy"),
    )
    assert "c-new" in _found(library | {"new"}, 9)


def test_keeping_level_never_stops_the_worker(library, monkeypatch):
    def broken():
        raise OSError("disk")

    monkeypatch.setattr(vector_store, "sync", broken)
    vector_store.keep_level()
