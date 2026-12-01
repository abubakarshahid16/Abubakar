"""WP008, review B of #2051: a merged file split into its documents, everywhere it is counted or guarded.

1. A part reads EXACTLY like its merged file: a grant removed from the merged file is removed from its parts, by any
   delete path (the admin revoke, a plain DELETE), with `recursive_triggers` on or off, two levels down; deleting the
   merged file itself leaves its parts' grants in place; a held document a part duplicates is never touched.
2. Chat's library counts leave a split file out (its parts carry the content): never "not yet loaded" forever.
4. The Dashboard's corpus numbers leave it out of documents and declared pages, and count it apart.
5. A summary refuses a split file with a plain sentence instead of "still processing" forever.

Rows are built directly: invented ids, no client text.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app import admin, analysis, classification, corpus, db, fts_index, metrics

NOW = datetime.now(UTC).isoformat()


@pytest.fixture
def home(tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield tmp_path
    db.reset_connection()


def _doc(conn, doc_id: str, status: str = "ready", pages: int = 2) -> None:
    conn.execute(
        "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, page_count,"
        " chunk_count) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)",
        (
            doc_id,
            f"{doc_id}.pdf",
            doc_id.ljust(64, "0"),
            f"{doc_id}.pdf",
            status,
            NOW,
            pages,
            0 if status == "split_into_parts" else 3,
        ),
    )


def _part(
    conn,
    parent: str,
    no: int,
    child: str | None,
    state: str = "written",
    duplicate_of: str | None = None,
):
    conn.execute(
        "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id,"
        " duplicate_of) VALUES (?, ?, 1, 2, 'outline', 't.pdf', ?, ?, ?)",
        (parent, no, state, child, duplicate_of),
    )


def _role(conn, name: str) -> str:
    conn.execute(
        "INSERT INTO roles (id, name, description, kind, created_at) VALUES (?, ?, '', 'discipline', ?)",
        (f"role-{name}", name, NOW),
    )
    return f"role-{name}"


def _grant(conn, doc_id: str, role: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO document_role_access (document_id, role_id, permission, granted_at)"
        " VALUES (?, ?, 'read', ?)",
        (doc_id, role, NOW),
    )


def _readers(doc_id: str) -> set[str]:
    rows = db.connect().execute(
        "SELECT role_id FROM document_role_access WHERE document_id = ?", (doc_id,)
    )
    return {r[0] for r in rows}


def _family(conn) -> dict:
    """merged -> two parts; part a was split again -> grandchild; part 3 duplicates a held document."""
    for doc_id, status in (
        ("merged", "split_into_parts"),
        ("part_a", "split_into_parts"),
        ("part_b", "ready"),
        ("grand", "ready"),
        ("held", "ready"),
    ):
        _doc(conn, doc_id, status)
    _part(conn, "merged", 1, "part_a")
    _part(conn, "merged", 2, "part_b")
    _part(conn, "merged", 3, None, state="duplicate", duplicate_of="held")
    _part(conn, "part_a", 1, "grand")
    return {
        "alpha": _role(conn, "Discipline Alpha"),
        "beta": _role(conn, "Discipline Beta"),
    }


@pytest.mark.parametrize("recursive", [False, True])
def test_a_grant_and_a_revoke_on_the_merged_file_reach_its_parts_two_levels_down(
    home, recursive
):
    conn = db.connect()
    conn.execute(f"PRAGMA recursive_triggers = {'ON' if recursive else 'OFF'}")
    with conn:
        roles = _family(conn)
        _grant(
            conn, "held", roles["beta"]
        )  # the held twin is read by another discipline only
        _grant(conn, "merged", roles["alpha"])
    assert all(_readers(d) == {roles["alpha"]} for d in ("part_a", "part_b", "grand"))
    assert _readers("held") == {roles["beta"]}
    with conn:
        conn.execute(
            "DELETE FROM document_role_access WHERE document_id = 'merged'"
        )  # any delete path
    assert all(_readers(d) == set() for d in ("merged", "part_a", "part_b", "grand"))
    assert _readers("held") == {roles["beta"]}


def test_the_admin_revoke_reaches_the_parts(home):
    conn = db.connect()
    with conn:
        roles = _family(conn)
        _grant(conn, "merged", roles["alpha"])
        _grant(conn, "merged", roles["beta"])
    admin.revoke_grant(
        admin.GrantRequest(document_id="merged", discipline="Discipline Alpha"), None
    )
    assert all(
        _readers(d) == {roles["beta"]} for d in ("merged", "part_a", "part_b", "grand")
    )


def test_a_revoke_on_a_part_alone_stays_on_that_part(home):
    conn = db.connect()
    with conn:
        roles = _family(conn)
        _grant(conn, "merged", roles["alpha"])
        conn.execute("DELETE FROM document_role_access WHERE document_id = 'part_b'")
    assert _readers("merged") == {roles["alpha"]} and _readers("part_a") == {
        roles["alpha"]
    }
    assert _readers("part_b") == set()


def test_deleting_the_merged_file_keeps_its_parts_readable(home):
    conn = db.connect()
    with conn:
        roles = _family(conn)
        _grant(conn, "merged", roles["alpha"])
    with conn:
        conn.execute(
            "DELETE FROM documents WHERE id = 'merged'"
        )  # its grants and part rows go by the cascade
    assert _readers("part_a") == {roles["alpha"]} and _readers("part_b") == {
        roles["alpha"]
    }
    assert _readers("grand") == {roles["alpha"]}


def test_chat_counts_leave_a_split_file_out(home):
    conn = db.connect()
    with conn:
        _family(conn)
    classification.set_role(
        "merged", "CONTRACT_DOCUMENT"
    )  # reaches part_a, part_b and, through part_a, grand
    got = corpus.counts(
        allowed_document_ids=frozenset({"merged", "part_a", "part_b", "grand", "held"})
    )
    # merged and part_a are split files: neither is counted, as loaded or as not loaded
    assert got["CONTRACT_DOCUMENT"] == {"loaded": 2, "not_loaded": 0}
    assert got[None] == {"loaded": 1, "not_loaded": 0}


def test_dashboard_numbers_count_a_split_file_apart(home):
    fts_index.ensure_schema()
    conn = db.connect()
    with conn:
        _doc(conn, "merged", "split_into_parts", pages=40)
        _doc(conn, "one", "ready", pages=10)
        _doc(conn, "two", "ready", pages=30)
    got = metrics.corpus(None)
    assert got["documents"] == 2 and got["merged_files_kept"] == 1
    assert (
        got["pages_declared"] == 40
    )  # the parts' pages, never the merged file's again


def test_a_summary_refuses_a_split_file_in_plain_words(home):
    conn = db.connect()
    with conn:
        _doc(conn, "merged", "split_into_parts")
    got = analysis.collection_summary(
        "Summarise this document",
        frozenset({"merged"}),
        allowed_document_ids=frozenset({"merged"}),
    )
    assert got["answer_type"] == "insufficient_evidence"
    assert got["reason"] == "This file was split into separate documents: pick those."
