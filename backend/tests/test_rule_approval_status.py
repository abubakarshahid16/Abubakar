"""`rule_approval`: a review point says how far the rule IT USED is approved, from recorded facts only (review B of #2316).
The review reads labelled rules or the book's pages, never compiled rules, so a compiled record never reaches a point; the
compiler's own record is a separate fact (`compiled_status`). In-memory tables, invented ids only."""

from __future__ import annotations

import sqlite3

import pytest

from app import rule_approval as RA


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.executescript(
        """CREATE TABLE standard_requirements (id TEXT, standard_document_id TEXT, clause TEXT);
        CREATE TABLE rule_label (source TEXT, rule_ref TEXT, state TEXT);
        CREATE TABLE compiled_rules (standard_document_id TEXT, clause TEXT, status TEXT, approved_by TEXT);"""
    )
    return c


def _label(conn, ref, clause, state, book="bk-1"):
    conn.execute(
        "INSERT INTO standard_requirements VALUES (?, ?, ?)", (ref, book, clause)
    )
    conn.execute("INSERT INTO rule_label VALUES ('requirement', ?, ?)", (ref, state))


def _compiled(conn, clause, status, by=None, book="bk-1"):
    conn.execute(
        "INSERT INTO compiled_rules VALUES (?, ?, ?, ?)", (book, clause, status, by)
    )


def test_a_clause_whose_label_two_ai_readers_agreed_on_is_ai_agreed(conn):
    _label(conn, "r1", "4.1", "ai_approved")
    assert RA.status(conn, "bk-1", "4.1") == RA.AI_AGREED
    assert RA.status(conn, "bk-1", " 4.1 ") == RA.AI_AGREED


@pytest.mark.parametrize("state", ["needs_human", "labelled_a", "quote_not_found"])
def test_a_label_the_readers_did_not_agree_on_is_text_only(conn, state):
    _label(conn, "r1", "4.1", state)
    assert RA.status(conn, "bk-1", "4.1") == RA.TEXT_ONLY


def test_another_books_or_clauses_label_is_never_borrowed(conn):
    _label(conn, "r1", "4.1", "ai_approved", book="bk-2")
    _label(conn, "r2", "4.2", "ai_approved")
    assert RA.status(conn, "bk-1", "4.1") == RA.TEXT_ONLY


def test_a_compiled_rule_never_reaches_a_point_held_or_engineer_approved(conn):
    _compiled(conn, "4.1", "approved", by="engineer-1")
    _compiled(conn, "4.2", "held")
    assert RA.status(conn, "bk-1", "4.1") == RA.TEXT_ONLY
    assert RA.status(conn, "bk-1", "4.2") == RA.TEXT_ONLY
    assert RA.compiled_status(conn, "bk-1", "4.1") == RA.ENGINEER
    assert RA.compiled_status(conn, "bk-1", "4.2") == RA.COMPILED_HELD
    assert RA.compiled_status(conn, "bk-1", "4.3") is None


def test_an_approved_compiled_rule_without_an_approver_is_never_engineer(conn):
    _compiled(conn, "4.1", "approved", by=None)
    assert RA.compiled_status(conn, "bk-1", "4.1") is None


def test_missing_tables_mean_not_recorded_never_approved():
    bare = sqlite3.connect(":memory:")
    assert RA.status(bare, "bk-1", "4.1") == RA.TEXT_ONLY
    assert RA.compiled_status(bare, "bk-1", "4.1") is None


def test_points_get_the_words_and_a_point_on_no_book_gets_none(conn):
    _label(conn, "r1", "4.1", "ai_approved")
    points = [{"book_document_id": "bk-1", "clause": "4.1"}, {"book_document_id": "bk-1", "clause": "9.9"},
              {"book_document_id": None, "clause": ""}]  # fmt: skip
    RA.label_points(conn, points)
    assert [p["rule_approval"] for p in points] == [
        RA.WORDS[RA.AI_AGREED],
        RA.WORDS[RA.TEXT_ONLY],
        "",
    ]
    assert all(RA.NOT_YET in p["rule_approval"] for p in points[:2])
    assert "compiled" not in " ".join(p["rule_approval"] for p in points).replace(
        "no compiled rule used", ""
    )


def test_the_status_query_starts_from_the_books_rows_never_from_every_label(conn):
    """Speed (22 Dec 2026): with a plain JOIN SQLite scanned every 'requirement' label for each clause (18 ms a clause on a library of
    37,000 labels; a runs list of 12 s). The query must search the book's rows first, then each one's label by its key."""
    conn.execute("CREATE INDEX idx_sr_doc ON standard_requirements(standard_document_id)")
    conn.execute("CREATE UNIQUE INDEX idx_rl_pk ON rule_label(source, rule_ref)")
    seen: list[str] = []
    conn.set_trace_callback(seen.append)  # the statement as run, its values filled in
    RA.status(conn, "bk-1", "4.1")
    conn.set_trace_callback(None)
    sql = next(s for s in seen if "standard_requirements sr" in s)
    plan = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql)]
    assert plan[0].startswith("SEARCH sr") and plan[1].startswith("SEARCH rl"), plan
