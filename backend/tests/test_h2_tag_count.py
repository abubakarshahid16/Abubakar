"""`drawing_tags.not_read_yet` is two joined lookups per 500 documents; it must count exactly what the per-document rules count."""

import pytest

from app import db, drawing_tags as D
from app.config import settings


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "tagcount.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    yield db.connect()
    db.reset_connection()


def _doc(conn, doc_id, filename, *, doc_class=None, title=None, state=None, sha_ok=True, version=None):
    with conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES (?,?,?,1,?,'ready','x',1)", (doc_id, filename, f"sha-{doc_id}", filename))
        if doc_class or title:
            conn.execute("INSERT INTO document_classification(document_id, suggested_by, doc_class, title) VALUES (?, 'test', ?, ?)",
                         (doc_id, doc_class, title))
        if state is not None:
            D.ensure(conn)
            conn.execute("INSERT INTO drawing_tag_reads(document_id,file_sha256,version,pages_read,pages_no_text,tags,state,read_at,drawing) "
                         "VALUES (?,?,?,1,0,0,?,'x',1)", (doc_id, f"sha-{doc_id}" if sha_ok else "old", version or D.READ_VERSION, state))


def _old(conn, ids):
    return sum(1 for d in sorted(ids) if D._unread_drawing(conn, d))


def test_the_one_query_count_equals_the_per_document_count_on_a_mixed_library(conn):
    n = 0
    kinds = [
        dict(state="read"), dict(state="failed"), dict(state="interrupted"), dict(state="could not open the file"),
        dict(state="not a drawing (words)"), dict(state="not a PDF drawing"),
        dict(state="read", sha_ok=False), dict(state="failed", sha_ok=False), dict(state="read", version="old-version"),
        dict(), dict(doc_class="P&ID"), dict(title="Layout of unit"),
    ]
    for rep in range(4):
        for kw in kinds:
            name = "plan-drawing.pdf" if kw.get("state") is None and not kw.get("doc_class") and not kw.get("title") and rep % 2 else f"paper{n}.pdf"
            _doc(conn, f"d{n:03d}", name, **kw)
            n += 1
    _doc(conn, "word", "notes-drawing.docx")  # named but not a PDF
    _doc(conn, "plain", "datasheet.pdf")  # no record, not named
    ids = frozenset([f"d{i:03d}" for i in range(n)] + ["word", "plain", "missing-id"])
    old = _old(conn, ids)
    assert old > 0
    assert D.not_read_yet(conn, ids) == old
    some = frozenset(sorted(ids)[::3])  # a smaller readable set
    assert D.not_read_yet(conn, some) == _old(conn, some)
    assert D.not_read_yet(conn, frozenset()) == 0


def test_each_state_is_counted_as_before(conn):
    cases = {"a": (dict(state="read"), 0), "b": (dict(state="failed"), 1), "c": (dict(state="interrupted"), 1),
             "d": (dict(state="could not open the file"), 1), "e": (dict(state="not a drawing (words)"), 0),
             "f": (dict(), 0), "g": (dict(state="read", sha_ok=False), 0)}
    for k, (kw, _) in cases.items():
        _doc(conn, k, f"{k}.pdf", **kw)
    _doc(conn, "h", "unit-drawing.pdf")  # no record + named drawing
    for k, (_, want) in cases.items():
        assert D.not_read_yet(conn, frozenset({k})) == want
    assert D.not_read_yet(conn, frozenset({"h"})) == 1


def test_more_than_five_hundred_documents_are_counted_in_chunks(conn):
    for i in range(1203):
        _doc(conn, f"x{i:04d}", f"x{i}.pdf", state="failed" if i % 2 else "read")
    ids = frozenset(f"x{i:04d}" for i in range(1203))
    seen = []
    conn.set_trace_callback(lambda q: seen.append(q) if "drawing_tag_reads" in q and "SELECT" in q else None)
    assert D.not_read_yet(conn, ids) == 601
    conn.set_trace_callback(None)
    assert len(seen) == 3
