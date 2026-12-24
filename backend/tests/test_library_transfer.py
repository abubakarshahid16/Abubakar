"""Papers read in a separate copy move into the library all at once, or not at all (`scripts/library_transfer.py`). Invented papers."""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import sqlite3
from pathlib import Path

import pytest

from app import db, fts_index
from app.config import settings
from app.db import connect

_spec = importlib.util.spec_from_file_location("library_transfer", Path(__file__).resolve().parents[2] / "scripts" / "library_transfer.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)


def _use(monkeypatch, folder: Path) -> None:
    monkeypatch.setattr(settings, "data_dir", folder)
    monkeypatch.setattr(settings, "upload_dir", folder / "uploads")
    monkeypatch.setattr(settings, "db_path", folder / "rag_intelligence.sqlite")
    db.reset_connection()


def _paper(folder: Path, words: str, status: str = "ready") -> str:
    data = words.encode()
    sha = hashlib.sha256(data).hexdigest()
    doc = f"doc_{sha[:12]}"
    (folder / "uploads").mkdir(exist_ok=True)
    (folder / "uploads" / f"{sha}.pdf").write_bytes(data)
    with connect() as c:
        c.execute("INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, chunk_count, embedded_count)"
                  " VALUES (?, ?, ?, 1, ?, ?, '2026-12-24', 1, 1)", (doc, f"{words[:6]}.pdf", sha, f"uploads/{sha}.pdf", status))  # fmt: skip
        c.execute("INSERT INTO document_classification (document_id, document_role, suggested_by) VALUES (?, 'COMPANY_STANDARD', 'test')", (doc,))
        c.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, ?, 1, 0)", (doc, words))
        c.execute("INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash, retrievable)"
                  " VALUES (?, ?, 'x', 0, 1, 1, ?, 1, ?, 1)", (f"{doc}-0", doc, words, sha))  # fmt: skip
        c.execute("INSERT INTO chunk_vectors (chunk_id, document_id, dim, vector, model, created_at) VALUES (?, ?, 1, x'00', 'm', 'now')", (f"{doc}-0", doc))
        c.execute("INSERT INTO exclusions (document_id, scope, rule, reason, text_sample, text_length, created_at) VALUES (?, 'page', 'r', 'r', 's', 1, 'now')", (doc,))
        c.execute("INSERT INTO jobs (id, document_id, stage, state, started_at, updated_at, claimed_by) VALUES (?, ?, 'chunk', 'done', 'a', 'b', 'reader')", (f"job_{doc}", doc))
    if status == "ready":
        fts_index.index_document(doc)
    return doc


@pytest.fixture()
def both(tmp_path, monkeypatch):
    """A library with one paper, and a marked copy of it in which two more were read."""
    live, copy = tmp_path / "library", tmp_path / "copy"
    live.mkdir()
    _use(monkeypatch, live)
    db.init_db()
    first = _paper(live, "iron gates of the invented yard")
    connect().execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.reset_connection()
    shutil.copytree(live, copy)
    assert T.mark(copy) == 1
    _use(monkeypatch, copy)
    new = [_paper(copy, "painted fences of the harbour"), _paper(copy, "brass lamps of the harbour")]
    connect().execute("PRAGMA wal_checkpoint(TRUNCATE)")
    _use(monkeypatch, live)
    yield {"live": live, "copy": copy, "first": first, "new": new, "use": lambda folder: _use(monkeypatch, folder)}
    db.reset_connection()


def _everything(folder: Path) -> dict:
    c = sqlite3.connect(folder / "rag_intelligence.sqlite")
    names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'chunks_fts%' AND name NOT LIKE 'sqlite_%'")]
    rows = {t: sorted(map(repr, c.execute(f'SELECT * FROM "{t}"'))) for t in names if t != "vector_generation"}
    rows["files"] = sorted(p.name for p in (folder / "uploads").iterdir())
    rows["words"] = sorted(c.execute("SELECT document_id, text FROM chunks_fts").fetchall())
    c.close()
    return rows


def _run(both, *more: str) -> int:
    return T.main(["--from", str(both["copy"]), *more])


def test_without_write_nothing_changes_and_with_it_the_papers_are_there_as_they_were_read(both, capsys):
    before = _everything(both["live"])
    assert _run(both) == 0
    assert "to move: 2" in capsys.readouterr().out
    assert _everything(both["live"]) == before
    assert _run(both, "--write") == 0
    here, there = _everything(both["live"]), _everything(both["copy"])
    assert here["files"] == there["files"] and here["words"] == there["words"]
    for table in ("documents", "pages", "chunks", "chunk_vectors", "document_classification"):
        assert here[table] == there[table], table
    assert connect().execute("SELECT COUNT(*) FROM exclusions").fetchone()[0] == 3
    assert {r[0] for r in connect().execute("SELECT claimed_by FROM jobs WHERE document_id != ?", (both["first"],))} == {None}
    found = fts_index.search("painted fences", allowed_document_ids=frozenset(both["new"]))
    assert found
    assert _run(both, "--write") == 0  # again: nothing left to move
    assert _everything(both["live"]) == here


def test_a_paper_changed_or_deleted_in_the_library_since_is_left_so(both):
    with connect() as c:
        c.execute("DELETE FROM documents WHERE id = ?", (both["first"],))
    added = _paper(both["live"], "painted fences of the harbour")  # the same file came in on its own
    with connect() as c:
        c.execute("UPDATE document_classification SET title = 'Named by a person' WHERE document_id = ?", (added,))
    assert _run(both, "--write") == 0
    ids = {r[0] for r in connect().execute("SELECT id FROM documents")}
    assert ids == set(both["new"]) and both["first"] not in ids
    assert connect().execute("SELECT title FROM document_classification WHERE document_id = ?", (added,)).fetchone()[0] == "Named by a person"


def test_a_paper_not_read_to_the_end_waits(both, capsys):
    both["use"](both["copy"])
    late = _paper(both["copy"], "copper roofs of the harbour", status="chunking")
    both["use"](both["live"])
    assert _run(both, "--write") == 0
    assert "not finished: 1" in capsys.readouterr().out
    assert connect().execute("SELECT 1 FROM documents WHERE id = ?", (late,)).fetchone() is None


def test_a_failure_half_way_leaves_the_library_as_it_was(both, monkeypatch, capsys):
    before = _everything(both["live"])
    real, calls = fts_index._index_rows, []

    def breaks(conn, doc):
        calls.append(doc)
        if len(calls) == 2:
            raise sqlite3.OperationalError("stopped")
        return real(conn, doc)

    monkeypatch.setattr(fts_index, "_index_rows", breaks)
    assert _run(both, "--write") == 2
    assert "nothing was written" in capsys.readouterr().out
    assert len(calls) == 2
    db.reset_connection()
    assert _everything(both["live"]) == before


@pytest.mark.parametrize("change, says", [
    ("CREATE TABLE invented_notes (document_id TEXT, note TEXT); INSERT INTO invented_notes SELECT id, 'x' FROM documents", "invented_notes"),
    ("ALTER TABLE pages ADD COLUMN invented TEXT; UPDATE pages SET invented = 'x'", "pages.invented"),
])  # fmt: skip
def test_rows_it_does_not_know_are_never_dropped_unsaid(both, change, says, capsys):
    before = _everything(both["live"])
    c = sqlite3.connect(both["copy"] / "rag_intelligence.sqlite")
    c.executescript(change)
    c.close()
    assert _run(both, "--write") == 2
    assert says in capsys.readouterr().out
    assert _everything(both["live"]) == before


def test_a_file_that_is_not_the_one_that_was_read_is_refused(both, capsys):
    before = _everything(both["live"])
    doc = both["new"][1]
    c = sqlite3.connect(both["copy"] / "rag_intelligence.sqlite")
    stored = c.execute("SELECT stored_path FROM documents WHERE id = ?", (doc,)).fetchone()[0]
    c.close()
    (both["copy"] / stored).write_bytes(b"other")
    assert _run(both, "--write") == 2
    assert "not the one that was read" in capsys.readouterr().out
    assert _everything(both["live"]) == before


def test_a_copy_is_marked_once_and_an_unmarked_folder_is_no_copy(both, tmp_path, capsys):
    assert T.main(["--mark", str(both["copy"])]) == 2
    (both["copy"] / T.BASE).unlink()
    assert _run(both, "--write") == 2
    assert "no marked copy" in capsys.readouterr().out
    assert T.main(["--from", str(both["live"])]) == 2


def test_only_the_papers_asked_for_move(both, tmp_path):
    (tmp_path / "ids").write_text(both["new"][0])
    assert _run(both, "--write", "--only", str(tmp_path / "ids")) == 0
    assert {r[0] for r in connect().execute("SELECT id FROM documents")} == {both["first"], both["new"][0]}


def test_every_named_table_is_in_the_library(both):
    c = connect()
    for table, column in T.MOVED.items():
        columns = {r[1] for r in c.execute(f'PRAGMA table_info("{table}")')}
        assert not columns or column in columns, table  # some tables are made on their first use
