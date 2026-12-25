"""Papers read in a separate copy move into the library all at once, or not at all (`scripts/library_transfer.py`). Invented papers."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

from app import admin_only_papers, db, document_refs, fts_index, letter_reader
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


def _paper(folder: Path, words: str, status: str = "ready", readable: bool = True) -> str:
    data = words.encode()
    sha = hashlib.sha256(data).hexdigest()
    doc = f"doc_{sha[:12]}"
    (folder / "uploads").mkdir(exist_ok=True)
    (folder / "uploads" / f"{sha}.pdf").write_bytes(data)
    with connect() as c:
        c.execute("INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, chunk_count, embedded_count)"
                  " VALUES (?, ?, ?, 1, ?, ?, '2026-12-24', 1, 1)", (doc, f"{words[:6]}.pdf", sha, f"uploads/{sha}.pdf", status))  # fmt: skip
        c.execute("INSERT INTO document_classification (document_id, document_role, suggested_by) VALUES (?, 'COMPANY_STANDARD', 'test')", (doc,))
        if readable:
            c.execute("INSERT INTO document_role_access (document_id, role_id, permission, granted_at) SELECT ?, id, 'read', '2026' FROM roles WHERE name = 'admin'", (doc,))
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
    with connect() as c:
        c.execute("INSERT INTO roles (id, name, description, kind, created_at) VALUES ('role_a', 'admin', 'x', 'capability', 'now')")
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
    rows = {t: sorted(map(repr, c.execute(f'SELECT * FROM "{t}"'))) for t in names if t not in ("vector_generation", "audit_events")}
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
    for table in ("documents", "document_role_access", "pages", "chunks", "chunk_vectors", "document_classification"):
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
    assert "stays behind: 1: its reading is not finished" in capsys.readouterr().out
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
    assert "no paper was moved" in capsys.readouterr().out
    assert len(calls) == 2
    db.reset_connection()
    after = _everything(both["live"])
    assert len(after.pop("files")) == 3 and before.pop("files")  # the files wait under their hash; no row names them
    assert after == before
    monkeypatch.setattr(fts_index, "_index_rows", real)
    assert _run(both, "--write") == 0


@pytest.mark.parametrize("change, says", [
    ("CREATE TABLE invented_notes (document_id TEXT, note TEXT); INSERT INTO invented_notes SELECT id, 'x' FROM documents", "invented_notes"),
    ("CREATE TABLE invented_marks (paper TEXT); INSERT INTO invented_marks SELECT id FROM documents", "invented_marks.paper"),
    ("UPDATE document_classification SET superseded_by = (SELECT MAX(document_id) FROM chunks WHERE text LIKE '%harbour%')", "superseded_by"),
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
    after = _everything(both["live"])
    assert set(before.pop("files")) <= set(after.pop("files")) and after == before


def test_a_copy_is_marked_once_and_an_unmarked_folder_is_no_copy(both, tmp_path, capsys):
    assert T.main(["--mark", str(both["copy"])]) == 2
    (both["copy"] / T.BASE).unlink()
    assert _run(both, "--write") == 2
    assert "no marked copy" in capsys.readouterr().out
    capsys.readouterr()
    assert T.main(["--from", str(both["live"])]) == 2
    assert "same folder" in capsys.readouterr().out


def test_only_the_papers_asked_for_move(both, tmp_path):
    (tmp_path / "ids").write_text(both["new"][0])
    assert _run(both, "--write", "--only", str(tmp_path / "ids")) == 0
    assert {r[0] for r in connect().execute("SELECT id FROM documents")} == {both["first"], both["new"][0]}


def test_every_named_table_is_in_the_library(both):
    c = connect()
    for table, column in T.MOVED.items():
        columns = {r[1] for r in c.execute(f'PRAGMA table_info("{table}")')}
        assert not columns or column in columns, table  # some tables are made on their first use


def test_a_paper_deleted_in_the_library_never_comes_back(both, capsys):
    """It moved, somebody deleted it, and the tool runs again."""
    assert _run(both, "--write") == 0
    gone = both["new"][0]
    with connect() as c:
        c.execute("DELETE FROM documents WHERE id = ?", (gone,))
        document_refs.record_document_deleted(c, gone, {})
    capsys.readouterr()
    assert _run(both, "--write") == 0
    assert f"stays behind: 1: it was deleted in the library: {gone}" in capsys.readouterr().out
    assert connect().execute("SELECT 1 FROM documents WHERE id = ?", (gone,)).fetchone() is None


def test_a_paper_nobody_may_read_stays_behind_and_the_rights_of_the_others_come_over_exactly(both, capsys):
    both["use"](both["copy"])
    hidden = _paper(both["copy"], "silver bells of the harbour", readable=False)
    want = sorted(tuple(r) for r in connect().execute("SELECT document_id, role_id, permission FROM document_role_access"))
    both["use"](both["live"])
    assert _run(both, "--write") == 0
    assert f"nobody would be allowed to read it: {hidden}" in capsys.readouterr().out
    assert sorted(tuple(r) for r in connect().execute("SELECT document_id, role_id, permission FROM document_role_access")) == want
    assert len(want) == 3


@pytest.mark.parametrize("late", [False, True])
def test_a_merged_pdf_and_its_parts_move_together_or_not_at_all(both, late, capsys):
    both["use"](both["copy"])
    parent = _paper(both["copy"], "whole binder of the harbour", status="split_into_parts")
    part = _paper(both["copy"], "second part of the harbour", status="chunking" if late else "ready")
    with connect() as c:
        for number, child in enumerate((both["new"][0], part), start=1):
            c.execute("INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id) VALUES (?, ?, 1, 1, 'm', 't', 'written', ?)",
                      (parent, number, child))  # fmt: skip
    both["use"](both["live"])
    assert _run(both, "--write") == 0
    here = {r[0] for r in connect().execute("SELECT id FROM documents")}
    links = {r[0] for r in connect().execute("SELECT child_id FROM merged_pdf_parts")}
    if late:
        assert here == {both["first"], both["new"][1]} and not links
        assert "belongs to a merged PDF" in capsys.readouterr().out
    else:
        assert {parent, part, *both["new"]} < here and links == {both["new"][0], part}


def test_a_paper_that_comes_in_by_itself_meanwhile_keeps_its_file(both, monkeypatch, capsys):
    """The app takes the file in after the tool copied it: the tool refuses, and the paper in the library keeps its file."""
    real = T._files

    def and_then(*a):
        done = real(*a)
        monkeypatch.setattr(T, "_files", real)
        _paper(both["live"], "painted fences of the harbour")
        return done

    monkeypatch.setattr(T, "_files", and_then)
    assert _run(both, "--write") == 2
    assert "added to the library meanwhile" in capsys.readouterr().out
    stored = [r[0] for r in connect().execute("SELECT stored_path FROM documents")]
    assert len(stored) == 2 and all((both["live"] / s).exists() for s in stored)


def test_ctrl_c_at_the_commit_never_leaves_a_paper_without_its_file(both, monkeypatch):
    real = fts_index._owners_known

    class Conn:
        def __init__(self, conn):
            self.conn = conn

        def __getattr__(self, name):
            return getattr(self.conn, name)

        def __enter__(self):
            return self.conn.__enter__()

        def __exit__(self, *a):
            self.conn.__exit__(*a)  # the rows are in
            raise KeyboardInterrupt

    monkeypatch.setattr(fts_index, "_owners_known", lambda c: real(c.conn if isinstance(c, Conn) else c))
    whole = T.move
    monkeypatch.setattr(T, "move", lambda conn, *a: whole(Conn(conn), *a))
    with pytest.raises(KeyboardInterrupt):
        _run(both, "--write")
    stored = [r[0] for r in connect().execute("SELECT stored_path FROM documents")]
    assert len(stored) == 3 and all((both["live"] / s).exists() for s in stored)


def test_another_file_under_the_same_name_is_refused(both, capsys):
    stored = f"uploads/{hashlib.sha256(b'painted fences of the harbour').hexdigest()}.pdf"
    (both["live"] / stored).write_bytes(b"")  # left by a power cut
    assert _run(both, "--write") == 2
    assert "holds another file" in capsys.readouterr().out
    assert connect().execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1


@pytest.mark.parametrize("where", ["words", "output"])
def test_a_fault_after_the_papers_are_in_is_not_told_as_a_refusal(both, where, monkeypatch, capsys):
    def broken():
        raise OSError("x")

    if where == "words":
        monkeypatch.setattr(fts_index, "reset_vocabulary_cache", broken)
    else:  # whoever listened to the output is gone
        monkeypatch.setattr(T.json, "dumps", lambda *a, real=json.dumps, **k: broken() if k.get("indent") else real(*a, **k))
    assert _run(both, "--write") == 0
    told = capsys.readouterr()
    assert "All papers are in" in told.err and "REFUSED" not in told.out
    assert connect().execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 3


def test_the_backup_comes_before_any_write_and_the_app_must_be_stopped(both, monkeypatch, capsys):
    from app import live_guard

    asked = []

    def no_backup(why):
        asked.append(why)
        raise T.Refused("no backup")

    monkeypatch.setattr(live_guard, "clear_if_live", no_backup)
    before = _everything(both["live"])
    assert _run(both, "--write") == 2 and len(asked) == 1
    monkeypatch.setattr(live_guard, "is_live_shaped", lambda _p: True)
    monkeypatch.setattr(T, "_app_answers", lambda: True)
    assert _run(both, "--write") == 2 and len(asked) == 1
    assert "the app is running" in capsys.readouterr().out
    monkeypatch.setattr(T, "_app_answers", lambda: False)
    monkeypatch.setenv(live_guard.SERVER_ENV, live_guard.SERVER_VALUE)  # would switch the backup off
    assert _run(both, "--write") == 2 and len(asked) == 1
    assert "not the server" in capsys.readouterr().out
    monkeypatch.delenv(live_guard.SERVER_ENV)
    monkeypatch.setattr(settings, "data_dir", both["copy"].parent / "elsewhere")
    assert _run(both, "--write") == 2
    assert "different folders" in capsys.readouterr().out
    monkeypatch.setattr(settings, "data_dir", both["live"])
    assert _everything(both["live"]) == before


def test_a_stored_path_that_leaves_the_folder_and_missing_rows_are_refused(both, monkeypatch, capsys):
    real = T._rows
    monkeypatch.setattr(T, "_rows", lambda conn, table, column: real(conn, table, column) - (table == "pages"))
    assert _run(both, "--write") == 2
    assert "rows came over" in capsys.readouterr().out
    monkeypatch.setattr(T, "_rows", real)
    c = sqlite3.connect(both["copy"] / "rag_intelligence.sqlite")
    c.execute("UPDATE documents SET stored_path = '../' || stored_path WHERE id = ?", (both["new"][0],))
    c.commit()
    c.close()
    assert _run(both, "--write") == 2
    assert "own folder" in capsys.readouterr().out
    assert connect().execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1


def test_a_list_with_an_unknown_paper_is_refused(both, tmp_path, capsys):
    (tmp_path / "ids").write_text("doc_unknown " + both["new"][0])
    assert _run(both, "--write", "--only", str(tmp_path / "ids")) == 2
    assert "doc_unknown" in capsys.readouterr().out


def test_the_library_keeps_one_line_about_the_transfer(both):
    assert _run(both, "--write") == 0
    rows = connect().execute("SELECT detail FROM audit_events WHERE action = 'library.papers_moved_in'").fetchall()
    assert len(rows) == 1 and '"papers": 2' in rows[0][0]


def test_a_part_the_library_holds_on_its_own_is_never_given_to_an_arriving_pdf(both, capsys):
    """Its readers would then follow the arriving PDF's."""
    part = _paper(both["live"], "own paper of the library")
    both["use"](both["copy"])
    parent = _paper(both["copy"], "whole binder of the harbour", status="split_into_parts")
    assert _paper(both["copy"], "own paper of the library") == part
    with connect() as c:
        c.execute("INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id) VALUES (?, 1, 1, 1, 'm', 't', 'written', ?)", (parent, part))
    both["use"](both["live"])
    assert _run(both, "--write") == 0
    assert f"belongs to a merged PDF of which another part does not move: {parent}" in capsys.readouterr().out
    assert connect().execute("SELECT COUNT(*) FROM merged_pdf_parts").fetchone()[0] == 0


def test_a_paper_replaced_by_one_that_stays_behind_does_not_arrive_with_a_link_to_nothing(both, capsys):
    both["use"](both["copy"])
    late = _paper(both["copy"], "copper roofs of the harbour", status="chunking")
    with connect() as c:
        c.execute("UPDATE document_classification SET superseded_by = ? WHERE document_id = ?", (late, both["new"][0]))
    both["use"](both["live"])
    assert _run(both, "--write") == 2
    assert both["new"][0] in capsys.readouterr().out
    assert connect().execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1


@pytest.mark.parametrize("fault", ["links", "index"])
def test_a_library_that_is_not_ready_to_take_papers_is_refused(both, fault, monkeypatch, capsys):
    """Links between rows must be checked by the database, and the keyword index must know its papers."""
    if fault == "links":
        connect().execute("PRAGMA foreign_keys = OFF")
    else:
        monkeypatch.setattr(fts_index, "_owners_known", lambda conn: False)
    assert _run(both, "--write") == 2
    assert {"links": "does not check that rows point", "index": "keyword index is not up to date"}[fault] in capsys.readouterr().out
    assert connect().execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1


def _open_to(doc: str) -> set[str]:
    return {r[0] for r in connect().execute("SELECT r.name FROM document_role_access a JOIN roles r ON r.id = a.role_id WHERE a.document_id = ?", (doc,))}


def _paper_in_copy(both, words: str) -> str:
    both["use"](both["copy"])
    doc = _paper(both["copy"], words)
    both["use"](both["live"])
    return doc


def _teams(both, *docs: str, admin: bool = True) -> None:
    """In the copy, a team may open these papers."""
    for folder in ("copy", "live"):
        both["use"](both[folder])
        with connect() as c:
            c.execute("INSERT INTO roles (id, name, description, kind, created_at) VALUES ('role_c', 'Civil', 'x', 'discipline', 'now')")
            for doc in docs if folder == "copy" else ():
                c.execute("INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES (?, 'role_c', 'read', '2026')", (doc,))
                if not admin:
                    c.execute("DELETE FROM document_role_access WHERE document_id = ? AND role_id = 'role_a'", (doc,))


def _is_contract(both, doc: str, name: str) -> None:
    both["use"](both["copy"])
    with connect() as c:
        c.execute("UPDATE documents SET filename = ? WHERE id = ?", (name, doc))
        c.execute("UPDATE document_classification SET document_role = 'CONTRACT_DOCUMENT', register_kind = 'contract' WHERE document_id = ?", (doc,))
    both["use"](both["live"])


def test_a_contract_paper_from_the_copy_is_never_open_to_a_team(both, monkeypatch, capsys):
    paper, standard = both["new"]
    _teams(both, paper, standard)
    _is_contract(both, paper, "Schedule C - Contract Price - Rev 07.pdf")
    seen = []  # what another reader of the library sees while the papers come in
    close = admin_only_papers.close_moved_in

    def spy(conn, ids):
        got = close(conn, ids)
        other = sqlite3.connect(f"file:{both['live'] / 'rag_intelligence.sqlite'}?mode=ro", uri=True)
        seen.append(other.execute("SELECT COUNT(*) FROM documents WHERE id = ?", (paper,)).fetchone()[0])
        other.close()
        return got

    monkeypatch.setattr(admin_only_papers, "close_moved_in", spy)
    assert _run(both, "--write") == 0
    assert seen == [0]  # closed before anyone could see it
    assert _open_to(paper) == {"admin"} and _open_to(standard) == {"admin", "Civil"}
    assert '"closed, for the administrator only": 1' in capsys.readouterr().out
    line = connect().execute("SELECT detail FROM audit_events WHERE action = 'paper_starts_closed' AND resource_id = ?", (paper,)).fetchall()
    assert [r[0] for r in line] == ["contract"]


def test_a_merged_file_with_a_contract_part_comes_in_closed_with_all_its_parts(both):
    part, other = both["new"]
    whole = _paper_in_copy(both, "a bundle of the harbour")
    _teams(both, whole, part, other)
    _is_contract(both, part, "Schedule C - Contract Price - Rev 07.pdf")
    both["use"](both["copy"])
    with connect() as c:
        for n, child in enumerate((part, other)):
            c.execute("INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id) VALUES (?, ?, 1, 1, 'm', 't', 'written', ?)", (whole, n, child))
    both["use"](both["live"])
    assert _run(both, "--write") == 0
    assert [_open_to(d) for d in (whole, part, other)] == [{"admin"}] * 3
    said = dict(tuple(r) for r in connect().execute("SELECT resource_id, detail FROM audit_events WHERE action = 'paper_starts_closed'"))
    assert said == {whole: "contract", part: "contract", other: "part of a closed file"}


def test_a_contract_paper_without_the_administrators_row_is_refused(both, capsys):
    paper = both["new"][0]
    _teams(both, paper, admin=False)
    _is_contract(both, paper, "Schedule C - Contract Price - Rev 07.pdf")
    before = _everything(both["live"])
    assert _run(both, "--write") == 2
    assert "open to no administrator" in capsys.readouterr().out
    after = _everything(both["live"])
    assert {k: v for k, v in after.items() if k != "files"} == {k: v for k, v in before.items() if k != "files"}


def test_with_the_rule_switched_off_the_rights_come_over_as_they_were(both, monkeypatch):
    paper = both["new"][0]
    _teams(both, paper)
    _is_contract(both, paper, "Schedule C - Contract Price - Rev 07.pdf")
    monkeypatch.setattr(settings, "contract_papers_admin_only", False)
    assert _run(both, "--write") == 0
    assert _open_to(paper) == {"admin", "Civil"}


LETTER = (
    "P.O Box 1, Invented Town\nDate:   November 04th, 2031\nOur Ref. No.:      99001-ABCDE-XYZ-L-00015\nYour Ref. No.:     N/A\n"
    "Attention to:      Invented Person\nSubject:           REQUEST FOR PUMP DATA SHEETS\nDear Sir,\nPlease send the sheets.\nYours faithfully,\n"
)


def _reads(both, doc: str, name: str, kind: str, words: str | None = None, role: str | None = None) -> None:
    """In the copy, this paper has this name, kind and page."""
    both["use"](both["copy"])
    with connect() as c:
        c.execute("UPDATE documents SET filename = ? WHERE id = ?", (name, doc))
        c.execute("UPDATE document_classification SET document_role = ?, register_kind = ?, register_evidence = '{}' WHERE document_id = ?", (role, kind, doc))
        if words:
            c.execute("UPDATE pages SET text = ? WHERE document_id = ?", (words, doc))
    both["use"](both["live"])


def test_a_letter_known_only_by_its_pages_comes_in_closed_and_a_query_stays_open(both):
    letter, query = both["new"]
    _teams(both, letter, query)
    _reads(both, letter, "99001-ABCDE-XYZ-L-00015.pdf", "procedure", LETTER)
    _reads(both, query, "99001-ABCDE-XYZ-L-00015 query.pdf", "tq", LETTER)
    assert _run(both, "--write") == 0
    assert _open_to(letter) == {"admin"} and _open_to(query) == {"admin", "Civil"}


def test_a_file_that_repeats_a_letter_or_a_held_contract_paper_comes_in_closed(both):
    letter, file = both["new"]
    other = _paper_in_copy(both, "another bundle")
    _teams(both, letter, file, other)
    _reads(both, letter, "99001-ABCDE-XYZ-L-00015.pdf", "procedure", LETTER)
    for folder in ("copy", "live"):  # the paper the library holds already
        both["use"](both[folder])
        with connect() as c:
            c.execute("UPDATE documents SET filename = 'Schedule C - Contract Price - Rev 07.pdf' WHERE id = ?", (both["first"],))
            c.execute("UPDATE document_classification SET document_role = 'CONTRACT_DOCUMENT', register_kind = 'contract' WHERE document_id = ?", (both["first"],))
            if folder == "copy":
                for whole, held in ((file, letter), (other, both["first"])):
                    c.execute("INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, duplicate_of)"
                              " VALUES (?, 0, 1, 1, 'm', 't', 'duplicate', ?)", (whole, held))  # fmt: skip
            else:
                c.execute("INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES (?, 'role_c', 'read', '2026')", (both["first"],))
    for doc in (file, other):
        _reads(both, doc, "bundle.pdf", "other")
    assert _run(both, "--write") == 0
    assert [_open_to(d) for d in (letter, file, other)] == [{"admin"}] * 3
    assert _open_to(both["first"]) == {"admin", "Civil"}  # what was here before is the administrator's own decision


def test_one_persons_opening_in_the_copy_does_not_come_over_for_a_contract_paper(both):
    paper, standard = both["new"]
    _teams(both, standard)
    _is_contract(both, paper, "Schedule C - Contract Price - Rev 07.pdf")
    for folder in ("copy", "live"):
        both["use"](both[folder])
        with connect() as c:
            c.execute("INSERT INTO roles (id, name, description, kind, created_at) VALUES ('role_p', 'one person', 'x', 'person', 'now')")
            for doc in both["new"] if folder == "copy" else ():
                c.execute("INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES (?, 'role_p', 'read', '2026')", (doc,))
    assert _run(both, "--write") == 0
    assert _open_to(paper) == {"admin"} and _open_to(standard) == {"admin", "Civil", "one person"}


def test_loose_sheets_of_a_merged_file_keep_their_teams_as_after_an_upload(both):
    sheet, whole = both["new"]
    _teams(both, sheet, whole)
    _reads(both, sheet, "Widget sheet.pdf", None, "3 widgets, 40 mm", role="CONTRACT_DOCUMENT")
    _reads(both, whole, "all of it.pdf", None)
    both["use"](both["copy"])
    with connect() as c:
        c.execute("INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id) VALUES (?, 0, 1, 1, 'm', 't', 'written', ?)", (whole, sheet))
    both["use"](both["live"])
    assert _run(both, "--write") == 0
    assert _open_to(sheet) == _open_to(whole) == {"admin", "Civil"}


def test_an_attachment_with_a_letters_number_that_is_no_letter_stays_open(both):
    paper = both["new"][0]
    _teams(both, paper)
    _reads(both, paper, "99001-ABCDE-XYZ-L-00015 pump curve.pdf", "datasheet", "Flow 40 m3/h, head 12 m")
    assert _run(both, "--write") == 0
    assert _open_to(paper) == {"admin", "Civil"}


def test_a_page_that_cannot_be_read_names_its_paper_and_nothing_moves(both, monkeypatch, capsys):
    paper = both["new"][0]
    _teams(both, paper)
    _reads(both, paper, "99001-ABCDE-XYZ-L-00015.pdf", "procedure", LETTER)
    monkeypatch.setattr(letter_reader, "read", lambda *_: (_ for _ in ()).throw(ValueError("the page's own words")))
    assert _run(both, "--write") == 2
    said = capsys.readouterr().out
    assert f"whether {paper} is a contract paper or a letter could not be read (ValueError)" in said and "own words" not in said
    assert connect().execute("SELECT 1 FROM documents WHERE id = ?", (paper,)).fetchone() is None
