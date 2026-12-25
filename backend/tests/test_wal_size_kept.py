"""The write-ahead file gives its space back (25 Dec 2026: 5.8 GB on the live app after copies that did not end)."""

from __future__ import annotations

import sqlite3

import pytest

from app import db, vector_store
from app.config import settings


@pytest.fixture(autouse=True)
def small(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(db, "WAL_KEPT_BYTES", 200_000)
    db.reset_connection()
    yield
    db.reset_connection()


def test_the_file_shrinks_when_the_long_read_is_over_and_nothing_is_lost(tmp_path):
    conn, wal = db.connect(), tmp_path / "t.sqlite-wal"
    with conn:
        conn.execute("CREATE TABLE t (x)")
    reader = sqlite3.connect(tmp_path / "t.sqlite")
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM t").fetchone()  # a copy being made: nothing may be put away meanwhile
    for _ in range(60):
        with conn:
            conn.executemany("INSERT INTO t VALUES (?)", ((b"x" * 4000,) for _ in range(50)))
    assert wal.stat().st_size > 10_000_000
    reader.close()
    for _ in range(3):  # ordinary work goes on
        with conn:
            conn.execute("INSERT INTO t VALUES (1)")
    assert wal.stat().st_size <= 200_000
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3_003
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_the_search_index_has_the_same_limit():
    conn = vector_store._index_conn()
    assert conn.execute("PRAGMA journal_size_limit").fetchone()[0] == vector_store.WAL_KEPT_BYTES > 0
