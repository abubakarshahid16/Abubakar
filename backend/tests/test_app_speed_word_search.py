"""Word search on a large library (24 Dec 2026): whose a row is, is kept beside the index, so the stored text of every match is no longer
opened to check the scope. The answers, their order and the scope are the ones of the index itself."""

from __future__ import annotations

import random
import sqlite3

import pytest

from app import fts_index
from app.config import settings

WORDS = ("valve", "pressure", "paint", "flange", "API 610", "weld", "clause 5.3.2")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from app import db

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.delenv(fts_index.NOT_COMPARED_ENV, raising=False)
    db.reset_connection()
    db.init_db()
    made = db.connect()
    fts_index.ensure_schema(made)
    yield made
    db.reset_connection()


def _write(conn, doc: str, texts: list[str]) -> None:
    with conn:
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (doc,))
        conn.execute(
            "INSERT OR IGNORE INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
            " VALUES (?, ?, ?, 1, 'x', 'ready', '2026')",
            (doc, f"{doc}.pdf", doc),
        )
        conn.executemany(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash,"
            " retrievable) VALUES (?, ?, 'f', ?, 1, 1, ?, 2, 'h', 1)",
            [(f"{doc}-{i}", doc, i, t) for i, t in enumerate(texts)],
        )
        fts_index._index_rows(conn, doc)


def _drop(conn, doc: str) -> None:
    with conn:
        fts_index.delete_document_rows(conn, doc)
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (doc,))
        conn.execute("DELETE FROM documents WHERE id = ?", (doc,))


def _answers(scope: frozenset[str]) -> list:
    out: list = []
    for word in (*WORDS, "valve pressure paint", "absentword"):
        out.append(fts_index.search(word, limit=7, allowed_document_ids=scope))
        out.append(fts_index.term_occurrences(word, allowed_document_ids=scope))
        out.append(fts_index.term_documents(word, allowed_document_ids=scope))
        for doc in sorted(scope)[:1]:
            out.append(
                fts_index.search(word, document_id=doc, allowed_document_ids=scope)
            )
            out.append(
                fts_index.term_occurrences(word, doc, allowed_document_ids=scope)
            )
    return out


def _check(conn, monkeypatch, scope: frozenset[str]) -> None:
    assert fts_index._owners_known(conn)
    fast = _answers(scope)
    with monkeypatch.context() as asked:
        asked.setattr(fts_index, "_owners_known", lambda _conn: False)
        assert fast == _answers(scope)
    assert {
        hit["document_id"] for found in fast if isinstance(found, list) for hit in found
    } <= scope


def _owners(conn) -> bool:
    beside = conn.execute(
        "SELECT row_id, owner_document_id FROM keyword_index_rows ORDER BY row_id"
    ).fetchall()
    rows = conn.execute(
        "SELECT rowid, document_id FROM chunks_fts ORDER BY rowid"
    ).fetchall()
    return [tuple(r) for r in beside] == [tuple(r) for r in rows]


def test_the_same_answers_through_every_change_of_the_library(conn, monkeypatch):
    rng = random.Random(7)
    held: set[str] = set()
    for _step in range(60):
        doc = f"d{rng.randrange(8)}"
        if doc in held and rng.random() < 0.35:
            _drop(conn, doc)
            held.discard(doc)
        else:
            _write(
                conn,
                doc,
                [" ".join(rng.choices(WORDS, k=4)) for _ in range(rng.randrange(6))],
            )
            held.add(doc)
        assert _owners(conn)
        _check(conn, monkeypatch, frozenset(d for d in held if rng.random() < 0.6))


def test_the_stored_text_of_a_paper_outside_the_scope_is_not_opened(conn):
    _write(conn, "a", ["valve"] * 3)
    _write(conn, "b", ["valve"] * 3)
    asked: list[str] = []
    conn.set_trace_callback(asked.append)
    assert (
        len(fts_index.search("valve", limit=9, allowed_document_ids=frozenset({"a"})))
        == 3
    )
    assert (
        fts_index.term_occurrences("valve", allowed_document_ids=frozenset({"a"})) == 3
    )
    conn.set_trace_callback(None)
    source, column = fts_index._source(conn)
    scope, ids = fts_index._scope_predicate(frozenset({"a"}), column)
    plan = [
        r[3]
        for r in conn.execute(
            f"EXPLAIN QUERY PLAN SELECT COUNT(*) FROM {source} WHERE chunks_fts MATCH 'valve'{scope}",
            ids,
        )
    ]
    assert (
        "chunks_fts" in plan[0]
        and "keyword_index_rows USING INTEGER PRIMARY KEY" in plan[1]
    )
    matches = [q for q in asked if "MATCH" in q]
    assert matches and all(
        "owner_document_id IN" in q and " document_id IN" not in q for q in matches
    )


def test_an_index_from_before_answers_and_is_written_down_at_the_start(
    conn, monkeypatch
):
    _write(conn, "a", ["valve", "paint"])
    _write(conn, "b", ["valve"])
    with conn:
        conn.execute("DELETE FROM keyword_index_rows")
    assert not fts_index._owners_known(conn)
    assert (
        len(fts_index.search("valve", allowed_document_ids=frozenset({"a", "b"}))) == 2
    )
    _write(conn, "b", ["valve", "weld"])  # a paper indexed before the next start
    assert len(fts_index.search("weld", allowed_document_ids=frozenset({"b"}))) == 1
    fts_index.recount_documents()
    assert _owners(conn)
    _check(conn, monkeypatch, frozenset({"a", "b"}))


def _an_older_version_swaps_the_paper(conn) -> None:
    """Same number of rows, same newest row, another paper: nothing but the comparison at the start sees it."""
    _write(conn, "a", ["valve"] * 2)
    with conn:
        conn.execute("UPDATE chunks_fts SET document_id = 'secret'")


def test_an_older_versions_change_never_shows_a_paper_outside_the_scope(
    conn, monkeypatch
):
    _an_older_version_swaps_the_paper(conn)
    assert fts_index.search("valve", allowed_document_ids=frozenset({"a"})) == []
    fts_index.recount_documents()
    _check(conn, monkeypatch, frozenset({"a"}))
    assert fts_index.term_documents(
        "valve", allowed_document_ids=frozenset({"a", "secret"})
    ) == {"secret"}


def test_a_start_that_could_not_compare_believes_nothing(conn, monkeypatch):
    _an_older_version_swaps_the_paper(conn)

    def broken(_conn):
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as failing:
        failing.setattr(fts_index, "_write_owners", broken)
        fts_index.recount_documents()
    assert (
        fts_index.term_occurrences("valve", allowed_document_ids=frozenset({"a"})) == 0
    )
    _write(conn, "b", ["paint"])
    fts_index.recount_documents()
    assert _owners(conn) and fts_index._owners_known(conn)


def test_a_write_that_is_rolled_back_leaves_both_as_they_were(conn):
    _write(conn, "a", ["valve", "paint"])
    with pytest.raises(ZeroDivisionError), conn:
        fts_index.delete_document_rows(conn, "a")
        1 / 0
    assert (
        _owners(conn)
        and len(fts_index.search("valve", allowed_document_ids=frozenset({"a"}))) == 1
    )


def test_after_a_failed_comparison_the_reading_process_removes_no_other_papers_rows(
    conn, monkeypatch
):
    """The older version replaced x by y (same count, same newest row), the comparison at the start failed, and x is indexed again, in
    the child process as in the live app."""
    from app import helper_process, live_guard

    _write(conn, "k", ["weld"])
    _write(conn, "x", ["valve"] * 2)
    with conn:
        conn.execute("UPDATE chunks_fts SET document_id = 'y' WHERE document_id = 'x'")
    monkeypatch.setenv(live_guard.SERVER_ENV, live_guard.SERVER_VALUE)

    def broken(_conn):
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as failing:
        failing.setattr(fts_index, "_write_owners", broken)
        fts_index.recount_documents()
    child = helper_process.HelperProcess("a test")
    try:
        child.run(fts_index.index_document, "x")
    finally:
        child.stop()
    rows = [
        r[0] for r in conn.execute("SELECT document_id FROM chunks_fts ORDER BY rowid")
    ]
    assert rows == ["k", "y", "y", "x", "x"]


def test_a_table_that_is_wrong_never_removes_another_papers_rows(conn):
    _write(conn, "x", ["valve"] * 2)
    with conn:
        conn.execute("UPDATE chunks_fts SET document_id = 'y'")
    assert fts_index._owners_known(conn)
    _drop(conn, "x")
    assert [r[0] for r in conn.execute("SELECT document_id FROM chunks_fts")] == [
        "y",
        "y",
    ]
    assert not fts_index._owners_known(conn)


def test_what_is_remembered_ends_with_any_change(conn, tmp_path):
    _write(conn, "a", ["valve"])
    assert fts_index._owners_known(conn)
    other = sqlite3.connect(tmp_path / "t.sqlite")
    with other:
        other.execute("DELETE FROM keyword_index_rows")
    other.close()
    assert not fts_index._owners_known(conn)
    fts_index.recount_documents()
    assert fts_index._owners_known(conn)
    with pytest.raises(ZeroDivisionError), conn:
        conn.execute("DELETE FROM keyword_index_rows")
        assert not fts_index._owners_known(conn)
        1 / 0
    assert fts_index._owners_known(conn)
