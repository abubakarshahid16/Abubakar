"""W1: every column that points at a document is accounted for, and a delete leaves a record.

Two defects, one cause. `DELETE /api/documents/{id}` depended on each table's
author having thought about it, and nothing checked that anyone had. Later
tables (reports, deliverables, field names, chat filing, acquisitions) each
chose differently, and a delete wrote no audit row at all.

 * `app/document_refs.py` lists every document reference with a disposition.
   This test builds the full schema, finds every reference by column name, and
   fails if one is missing, if a registry entry names a column that no longer
   exists, or if a declared foreign-key action differs from the database.
 * A delete writes one `document.deleted` audit row, ids and counts only.

Names are invented (SUBMITTAL-A-001).
"""

from __future__ import annotations

import re

from app import (
    ai_requirement_chunks,
    aim_review_store,
    clause_review,
    clause_review_claude,
    document_parts,
    document_refs,
    drawing_tags,
    field_naming,
    pid_graph_store,
    reading_state,
    standards_acquisition,
    standards_inventory,
    technical_queries,
    technical_query_pictures,
    word_pictures,
)
from app.db import connect
from tests.r2_security_support import h, temp_storage, world  # noqa: F401


def _full_schema() -> None:
    """Tables created lazily by their own module are created here too."""
    standards_acquisition.ensure_schema()
    clause_review.ensure_schema()
    clause_review_claude.ensure_schema()
    ai_requirement_chunks.ensure_reads_schema()
    with connect() as conn:
        conn.execute(field_naming._TABLE)
    word_pictures._ensure_table(connect())
    reading_state._ensure_table(connect())
    technical_query_pictures.ensure_table(connect())
    technical_queries._ensure_schema()  # the technical-query tables (attachments, evidence, jobs, Gmail import)
    with connect() as conn:  # goal 11: the drawing tag, sheet and line-reading tables (lazily made by their own modules)
        drawing_tags.ensure(conn)
        pid_graph_store.ensure(conn)
    aim_review_store.ensure_schema()  # the general review's tables and the canonical issue record
    with connect() as conn:  # the picture, table and formula readings (lazily made by `document_parts`)
        document_parts.create_table(conn)
    from app import aim_round2_store

    with connect() as conn:  # CRS Round 2's copied comments (lazily made at a Round 2 start)
        aim_round2_store.ensure(conn)
    from app import paper_covers

    paper_covers.ensure(connect())  # what each paper covers and names (lazily made in idle time)
    standards_inventory.ensure_citations_schema()  # the standards each paper names (made at the first missing-standards list)
    from app import letter_asks, letter_reply, letters

    with connect() as conn:  # the project's letters (lazily made at the first letters list)
        letters.ensure(conn)
        letter_asks.ensure(conn)
        letter_reply.ensure(conn)
    _older_text_tables()


def _older_text_tables() -> None:
    """The older tables that hold a document's text without a foreign key (`document_derived`), made from their modules' own
    statements (several are made only behind a switch)."""
    from app import (
        agent_review_reuse,
        agent_review_schema,
        ocr_box_import,
        picture_stage,
        pid_reading,
        review_point_decisions,
        rulebook_v2_schema,
        standards_compiler,
    )
    from app.aim_review import roles

    def made(conn, statements, *names) -> None:
        have = set(_tables(conn))
        for s in statements:
            head = s.split("(", 1)[0]
            if any(head.rstrip().endswith(f" {n}") for n in names if n not in have):
                conn.execute(s)

    with connect() as conn:
        for s in ocr_box_import._STATEMENTS:
            conn.execute(s)
        pid_reading.ensure(conn)
        picture_stage.create_table(conn)
        agent_review_reuse.ensure_tables(conn)
        made(conn, agent_review_schema._STATEMENTS, "agent_review_rule")
        made(conn, standards_compiler.SCHEMA, "compile_runs", "compiled_rules")
        made(conn, rulebook_v2_schema._TABLE_SQL, "rulebook_provenance", "rulebook_snapshot")
    review_point_decisions.ensure_schema()
    roles.ensure_schema()
    from app import library_classify

    library_classify.ensure_schema()  # the classification backfill's pass record (16 Dec 2026)


def _tables(conn) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]


def _columns(conn, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info('{table}')")]


def test_every_document_reference_is_in_the_registry(world):
    _full_schema()
    conn = connect()
    pattern = re.compile(document_refs.REFERENCE_COLUMN_PATTERN)
    found = {(t, c) for t in _tables(conn) if t not in document_refs.NOT_REFERENCES
             for c in _columns(conn, t) if pattern.search(c)}
    missing = sorted(found - set(document_refs.REGISTRY))
    assert not missing, (
        "columns that name a document but are not in app/document_refs.py: "
        f"{missing}. Decide what a delete does to each and add a row.")


def test_every_registry_entry_still_exists_and_has_a_reason(world):
    _full_schema()
    conn = connect()
    for (table, column), (disposition, reason) in document_refs.REGISTRY.items():
        assert table in _tables(conn), f"registry names a missing table: {table}"
        assert column in _columns(conn, table), f"{table}.{column} no longer exists"
        assert disposition in document_refs.DISPOSITIONS, (table, column, disposition)
        assert len(reason.strip()) >= 15, f"{table}.{column}: say WHY in the reason"


def test_declared_foreign_key_actions_match_the_database(world):
    _full_schema()
    conn = connect()
    actions = {}
    for table in _tables(conn):
        for row in conn.execute(f"PRAGMA foreign_key_list('{table}')"):
            if row[2] == "documents":
                actions[(table, row[3])] = row[6]
    for (table, column), (disposition, _) in document_refs.REGISTRY.items():
        actual = actions.get((table, column))
        if disposition == document_refs.FK_CASCADE:
            assert actual == "CASCADE", f"{table}.{column} is declared cascade but is {actual}"
        elif disposition == document_refs.FK_SET_NULL:
            assert actual == "SET NULL", f"{table}.{column} is declared set-null but is {actual}"
        elif disposition == document_refs.FK_RESTRICT:
            assert actual == "RESTRICT", (
                f"{table}.{column} is declared restrict but is {actual}"
            )
        else:
            assert actual is None, (
                f"{table}.{column} has a foreign key to documents ({actual}) but is "
                f"registered as {disposition}; register the real behaviour")


def test_a_restrict_reference_refuses_the_delete_and_the_document_stays(world):
    """fk_restrict says what a delete does: refused while a row names the document, and nothing removed (invented values)."""
    import sqlite3

    import pytest

    _full_schema()
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO technical_queries(id,subject,status,received_at,created_at,updated_at)"
            " VALUES ('tq-1','Invented TQ-90012','received','x','x','x')"
        )
        conn.execute(
            "INSERT INTO query_evidence(id,query_id,document_id,exact_quote,quote_hash,created_at)"
            " VALUES ('e-1','tq-1','doc_sub','invented ZQ passage','h','x')"
        )
    with pytest.raises(sqlite3.IntegrityError), conn:
        conn.execute("DELETE FROM documents WHERE id = 'doc_sub'")
    count = "SELECT COUNT(*) FROM {} WHERE id = ?"
    assert conn.execute(count.format("documents"), ("doc_sub",)).fetchone()[0] == 1
    assert conn.execute(count.format("query_evidence"), ("e-1",)).fetchone()[0] == 1
    registry = document_refs.REGISTRY.items()
    restrict = [k for k, (d, _) in registry if d == document_refs.FK_RESTRICT]
    assert ("query_evidence", "document_id") in restrict


def test_a_delete_writes_one_audit_row_without_the_filename(world):
    r = world.delete("/api/documents/doc_sub?confirm=true", headers=h("u_admin"))
    assert r.status_code == 200, r.text
    rows = connect().execute(
        "SELECT actor_user_id, actor_username, resource_id, outcome, detail"
        " FROM audit_events WHERE action = 'document.deleted'").fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row["resource_id"] == "doc_sub" and row["outcome"] == "ok"
    assert row["actor_user_id"] == "u_admin"
    assert row["actor_username"] == "u_admin@example.com"
    assert "documents=1" in row["detail"]
    assert "SUBMITTAL-A-001" not in row["detail"], "the audit row carried a filename"


def test_a_refused_delete_writes_no_deleted_row(world):
    """Without confirm the document stays, so no record may claim it went."""
    r = world.delete("/api/documents/doc_sub", headers=h("u_admin"))
    assert r.status_code == 400
    n = connect().execute(
        "SELECT COUNT(*) FROM audit_events WHERE action = 'document.deleted'").fetchone()[0]
    assert n == 0
    assert connect().execute("SELECT COUNT(*) FROM documents WHERE id='doc_sub'").fetchone()[0] == 1


def test_a_non_admin_cannot_delete_and_nothing_is_recorded(world):
    r = world.delete("/api/documents/doc_sub?confirm=true", headers=h("u_sub"))
    assert r.status_code == 404
    n = connect().execute(
        "SELECT COUNT(*) FROM audit_events WHERE action = 'document.deleted'").fetchone()[0]
    assert n == 0


def test_a_delete_removes_the_section_readers_notes(world):
    """W19: the reader's stored notes quote the document and have no foreign key; the delete route removes them."""
    conn = connect()
    with conn:
        for doc in ("doc_sub", "doc_keep"):
            conn.execute(
                "INSERT INTO contract_reading_notes (document_id, content_hash, plan_key, window_index, window_count,"
                " page_from, page_to, pages_json, state, items_json, verified, unverified, lane, created_at, updated_at)"
                " VALUES (?, 'h', 'p', 0, 1, 1, 2, '[1, 2]', 'done', '[{\"quote\": \"INVENTED-ZQ\"}]', 1, 0, 'app', '2031-01-01', '2031-01-01')",
                (doc,))
    r = world.delete("/api/documents/doc_sub?confirm=true", headers=h("u_admin"))
    assert r.status_code == 200, r.text
    left = [row[0] for row in connect().execute("SELECT document_id FROM contract_reading_notes")]
    assert left == ["doc_keep"]
    detail = connect().execute("SELECT detail FROM audit_events WHERE action = 'document.deleted'").fetchone()[0]
    assert "contract_reading_notes=1" in detail


def test_a_delete_removes_the_drawing_tags_sheets_and_line_readings_of_that_document_only(world):
    """Goal 11: the drawing tables are derived rows of one document with no foreign key; the delete route removes them."""
    conn = connect()
    drawing_tags.ensure(conn)
    pid_graph_store.ensure(conn)
    with conn:
        for doc in ("doc_sub", "doc_keep"):
            conn.execute("INSERT INTO drawing_tags VALUES (?, 's', 1, 'P-901', 'P901', 'equipment', 0, 0, 1, 1, 'x')", (doc,))
            conn.execute("INSERT INTO drawing_tag_reads VALUES (?, 's', 'v', 1, 0, 1, 'read', 't', 1)", (doc,))
            conn.execute("INSERT INTO drawing_sheet_pages VALUES (?, 's', 1, 'sheet')", (doc,))
            conn.execute("INSERT INTO pid_graph_reads(document_id,file_sha256,version,state,read_at) VALUES (?, 's', 'v', 'read', 't')",
                         (doc,))
            conn.execute("INSERT INTO pid_graph_pages(document_id,page_no,state) VALUES (?, 1, 'read')", (doc,))
            conn.execute("INSERT INTO pid_graph_nodes VALUES (?, 1, 1, 'P-901', 'pump', 'circle', 0, 0, 1, 1)", (doc,))
            conn.execute("INSERT INTO pid_graph_links VALUES (?, 1, 1, 'process line', '[1]', '[]')", (doc,))
    r = world.delete("/api/documents/doc_sub?confirm=true", headers=h("u_admin"))
    assert r.status_code == 200, r.text
    for table in document_refs.DRAWING_TABLES:
        left = [row[0] for row in connect().execute(f"SELECT document_id FROM {table}")]
        assert left == ["doc_keep"], table
    detail = connect().execute("SELECT detail FROM audit_events WHERE action = 'document.deleted'").fetchone()[0]
    assert "drawing_rows=7" in detail
