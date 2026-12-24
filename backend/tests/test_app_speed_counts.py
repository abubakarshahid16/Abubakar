"""The Dashboard's counts are kept beside the index, not read from every passage each time (24 Dec 2026): the same numbers as before."""

from __future__ import annotations

import random

import numpy as np
import pytest

from app import embedder, fts_index, metrics, vector_store
from app.config import settings


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from app import db

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "vector_backend", "sqlite_vec")
    db.reset_connection()
    vector_store.reset()
    db.init_db()
    made = db.connect()
    fts_index.ensure_schema(made)
    yield made
    vector_store.reset()
    db.reset_connection()


def _write(conn, doc: str, passages: int, stale: int = 0) -> None:
    """The document's passages, vectors and keyword rows, all written anew."""
    vector = np.ones(embedder.EMBEDDING_DIM, dtype="f4").tobytes()
    with conn:
        conn.execute("DELETE FROM chunk_vectors WHERE document_id = ?", (doc,))
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (doc,))
        conn.execute(
            "INSERT OR IGNORE INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
            " VALUES (?, ?, ?, 1, 'x', 'ready', '2026')",
            (doc, f"{doc}.pdf", doc),
        )
        for i in range(passages):
            chunk = f"{doc}-{random.random()}"
            conn.execute(
                "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash,"
                " retrievable) VALUES (?, ?, 'f', ?, 1, 1, 'valve pressure', 2, 'h', 1)",
                (chunk, doc, i),
            )
            conn.execute(
                "INSERT INTO chunk_vectors (chunk_id, document_id, model, vector, dim, created_at) VALUES (?, ?, ?, ?, 384, '2026')",
                (chunk, doc, "old" if i < stale else embedder.embedding_tag(), vector),
            )
        fts_index._index_rows(conn, doc)


def _drop(conn, doc: str) -> None:
    with conn:
        conn.execute("DELETE FROM chunk_vectors WHERE document_id = ?", (doc,))
        fts_index.delete_document_rows(conn, doc)
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (doc,))
        conn.execute("DELETE FROM documents WHERE id = ?", (doc,))


def _plain(conn) -> dict[str, int]:
    return dict(
        tuple(r)
        for r in conn.execute(
            "SELECT document_id, COUNT(*) FROM chunks_fts GROUP BY document_id"
        )
    )


def _check(conn, step) -> None:
    plain = _plain(conn)
    kept = {d: n for d, n in fts_index.counts_by_document(conn).items() if n}
    assert kept == plain, step
    some = frozenset(sorted(plain)[::2])
    assert fts_index.indexed_count(allowed_document_ids=some) == sum(
        plain[d] for d in some
    )
    for doc in plain:
        assert fts_index.indexed_count(doc, allowed_document_ids=some) == (
            plain[doc] if doc in some else 0
        )
    assert vector_store._counts() == vector_store._count_vectors(conn, None), step


@pytest.mark.parametrize("seed", range(6))
def test_the_kept_counts_are_the_counted_ones_after_any_change(conn, seed):
    rng = random.Random(seed)
    for step in range(25):
        doc = f"d{rng.randrange(6)}"
        if rng.random() < 0.3:
            _drop(conn, doc)
        else:
            size = rng.randrange(5)
            _write(conn, doc, size, stale=rng.randrange(size + 1))
        if rng.random() < 0.5:
            vector_store.sync()
        if rng.random() < 0.8:
            _check(conn, step)
    vector_store.sync()
    _check(conn, "end")
    assert metrics.corpus()["chunks_indexed_keyword"] == sum(_plain(conn).values())


def test_a_paper_that_takes_over_the_last_ones_row_numbers_is_counted_as_itself(conn):
    _write(conn, "a", 2)
    _write(conn, "last", 3)
    assert fts_index.counts_by_document(conn) == {"a": 2, "last": 3}
    _drop(conn, "last")
    _write(conn, "new", 3)
    assert fts_index.counts_by_document(conn) == {"a": 2, "new": 3}


def test_only_what_changed_is_read(conn, monkeypatch):
    for i in range(4):
        _write(conn, f"d{i}", 2)
    vector_store.sync()
    fts_index.counts_by_document(conn)
    _write(conn, "d4", 3, stale=1)
    asked, read = [], []
    real = vector_store._count_vectors

    def count(main, document_ids):
        asked.append(document_ids)
        return real(main, document_ids)

    monkeypatch.setattr(vector_store, "_count_vectors", count)
    assert vector_store._counts() == (10, 1) and asked == [["d4"]]
    conn.set_trace_callback(read.append)
    assert fts_index.counts_by_document(conn)["d4"] == 3
    fts_index.counts_by_document(conn)
    conn.set_trace_callback(None)
    whole = [q for q in read if "GROUP BY" in q and "rowid >" not in q]
    assert whole == []


def test_an_index_of_another_model_is_not_believed(conn, monkeypatch):
    _write(conn, "a", 2)
    vector_store.sync()
    monkeypatch.setattr(embedder, "PASSAGE_INPUT_VERSION", "another")
    assert vector_store._counted_in_index() == {}
    assert vector_store._counts() == (0, 2)


def test_the_data_folder_is_walked_once_in_a_while(conn, tmp_path, monkeypatch):
    first = metrics._directory_size()
    (tmp_path / "more.txt").write_text("x" * 100, encoding="utf-8")
    assert metrics._directory_size() == first
    monkeypatch.setattr(metrics, "DIRECTORY_SIZE_TTL_SECONDS", -1)
    assert metrics._directory_size() > first


@pytest.mark.parametrize(("waited", "stalled"), [(20, False), (4000, True)])
def test_work_that_came_in_after_a_quiet_time_is_not_a_standstill(
    conn, waited, stalled
):
    """621 papers arrived after a quiet hour and the app said "stalled" in the first seconds (24 Dec 2026)."""
    import time
    from datetime import UTC, datetime, timedelta

    from app.ingest import IngestionWorker

    at = (datetime.now(UTC) - timedelta(seconds=waited)).isoformat()
    with conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
            " VALUES ('p', 'P.pdf', 'p', 1, 'x', 'queued', ?)",
            (at,),
        )
    worker = IngestionWorker()
    worker.last_progress = time.time() - 4000
    reasons = worker.status()["stalled_reasons"]
    assert any("no_progress" in r for r in reasons) is stalled


class _WriteAfterTheCount:
    """The connection, with one write of another process landing right after the count of every row."""

    def __init__(self, conn, write):
        self.conn, self.write, self.done = conn, write, False

    def execute(self, sql, *args):
        rows = self.conn.execute(sql, *args).fetchall()
        if ("GROUP BY" in sql) == self.after_count and not self.done:
            self.done = True
            self.write()
        return _Rows(rows)

    after_count = True


class _WriteAfterTheState(_WriteAfterTheCount):
    after_count = False


class _Rows(list):
    def fetchone(self):
        return self[0] if self else None

    def fetchall(self):
        return list(self)


@pytest.mark.parametrize("size", [3, 5])
def test_a_paper_written_while_the_rows_are_counted_is_seen_by_the_next_count(
    conn, size
):
    _write(conn, "a", 2)
    _write(conn, "last", 3)

    def replaced():
        _drop(conn, "last")
        _write(conn, "new", size)

    meanwhile = _WriteAfterTheCount(conn, replaced)
    assert fts_index.counts_by_document(meanwhile) == {"a": 2, "last": 3}
    assert fts_index.counts_by_document(conn) == {"a": 2, "new": size}


def test_a_paper_that_came_and_went_during_a_count_is_not_remembered(conn):
    _write(conn, "a", 2)
    meanwhile = _WriteAfterTheState(conn, lambda: _write(conn, "b", 3))
    assert fts_index.counts_by_document(meanwhile) == {"a": 2, "b": 3}
    _drop(conn, "b")
    assert fts_index.counts_by_document(conn) == {"a": 2}
