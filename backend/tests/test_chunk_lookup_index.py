"""One paper's searchable text is found by the paper, never by walking the library (24 Dec 2026: starts of over three minutes)."""

from __future__ import annotations

import pytest

from app import db, library_health
from app.ingest import _NOT_CURRENT


def _plan(sql: str) -> str:
    db.init_db()
    with db.connect() as conn:
        return " | ".join(
            str(r["detail"])
            for r in conn.execute("EXPLAIN QUERY PLAN " + sql, [None] * sql.count("?"))
        )


@pytest.mark.parametrize(
    "sql",
    [
        # the copy into the search index, one paper at a time (vector_store.sync)
        "SELECT v.chunk_id FROM chunk_vectors v JOIN chunks c ON c.id = v.chunk_id AND c.document_id = v.document_id WHERE v.document_id = ? AND c.retrievable = 1",
        # the check of every ready paper at each start (library_health.stale_documents)
        f"SELECT d.id FROM documents d WHERE {library_health._stale_clause()[0]}",
        # the reading of a paper: what still needs its vector (ingest)
        f"SELECT 1 FROM chunks c LEFT JOIN chunk_vectors v ON v.chunk_id = c.id WHERE {_NOT_CURRENT}",
        "SELECT text FROM chunks WHERE document_id = ? AND retrievable = 1 ORDER BY ordinal",
        "SELECT text FROM chunks WHERE retrievable=1 AND document_id IN (?,?) ORDER BY document_id, ordinal",
    ],
)
def test_a_papers_text_is_found_by_the_paper(sql):
    plan = _plan(sql)
    assert "idx_chunks_retrievable (" not in plan and "SCAN c" not in plan.replace(
        "SCAN ch", "SCAN c"
    ), plan


def test_a_read_by_paper_alone_keeps_its_reading_order():
    """An index that starts with the paper would hand such a read the hidden pieces first, and the first heading found decides a review's scope."""
    assert "idx_chunks_document (" in _plan(
        "SELECT section FROM chunks WHERE document_id = ?"
    )
