"""A list that grows with the library is read as one row (25 Dec 2026: three questions at once stood still for minutes in the live app, because
Python gives its turn away at every database row). Invented papers.

  R1 `rows_at_once` gives the same rows, order and values as the plain way;
  R2 a search reads no list of all papers row by row, and neither does the reader of a Claude session or its word search;
  R3 the kept counts follow every change of the library, and a paper outside the scope never shows;
  R4 a stopped session's calls that have not begun are dropped; a question waits its turn, is told so, and a Stop ends the wait."""

from __future__ import annotations

import json
import random
import sqlite3
import threading
import time

import pytest

from app import acronyms, chat_analyst, claude_session, db, library_reader, search, vector_store
from app.config import settings
from app.db import connect, rows_at_once

PAPERS = 60


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    conn = connect()
    for i in range(PAPERS):
        _paper(conn, f"p{i:02d}", "Positive Material Identification (PMI) of the pump\n casing")
    conn.commit()
    yield conn
    db.reset_connection()


def _paper(conn, paper: str, text: str) -> None:
    conn.execute(
        "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, uploaded_at, status, page_count) VALUES (?, ?, ?, 1, 'x', '2026-12-25', 'ready', 1)",
        (paper, f"{paper}.pdf", paper),
    )
    conn.execute(
        "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash, retrievable)"
        " VALUES (?, ?, 'x', 0, 1, 1, ?, 9, ?, 1)",
        (f"{paper}-0", paper, text, paper),
    )
    conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, ?, 9, 0)", (paper, text))


class _Counted:
    """A connection that counts the rows Python fetches."""

    def __init__(self, conn):
        self.conn, self.rows = conn, 0

    def __getattr__(self, name):
        return getattr(self.conn, name)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=()):
        outer = self

        class Cursor(sqlite3.Cursor):
            def __next__(self):
                row = super().__next__()
                outer.rows += 1
                return row

            def fetchone(self):
                outer.rows += 1
                return super().fetchone()

            def fetchall(self):
                rows = super().fetchall()
                outer.rows += len(rows)
                return rows

        return self.conn.cursor(Cursor).execute(sql, params)


def test_r1_the_same_rows_in_the_same_order(library):
    rng = random.Random(3)
    library.execute('CREATE TABLE odd (a, b, "c d")')
    values = [None, 0, -(2**63), 2**63 - 1, "", "é ü 漢", 'a "quote" \\ and\n a line', "\x01"]
    library.executemany("INSERT INTO odd VALUES (?, ?, ?)", [[rng.choice(values) for _ in range(3)] for _ in range(300)])
    for sql, params in (
        ("SELECT * FROM odd", ()),
        ('SELECT a, "c d" AS other FROM odd WHERE b IS NOT ? ORDER BY rowid DESC', (0,)),
        ("SELECT a AS x, COUNT(*) AS n FROM odd GROUP BY a ORDER BY n DESC, x", ()),
        ("SELECT a FROM odd WHERE 0", ()),
    ):
        assert rows_at_once(library, sql, params) == [list(r) for r in library.execute(sql, params)]


def test_r2_no_list_of_all_papers_is_read_row_by_row(library, monkeypatch):
    scope = search.every_document_id()
    acronyms.harvest(allowed_document_ids=scope)  # the papers' own texts are read once
    counted = _Counted(library)
    for module in (acronyms, search, library_reader):
        monkeypatch.setattr(module, "connect", lambda: counted)
    assert search.every_document_id() == scope and len(scope) == PAPERS
    assert len(acronyms._signatures(None, scope)) == PAPERS
    acronyms.harvest(allowed_document_ids=scope)
    reader = library_reader.Reader(scope)
    assert len(reader.ids) == PAPERS and reader._documents["p07"]["filename"] == "p07.pdf"
    said, refused = reader.call("find_words", {"words": "pump casing", "limit": 5})
    assert not refused and said[0]["text"].startswith(f"{PAPERS} page(s) have these words, the first 5 (go on with skip=5")
    assert counted.rows < PAPERS / 2


def test_r2_the_vector_index_reads_its_papers_at_once():
    import inspect

    assert "rows_at_once(idx" in inspect.getsource(vector_store._sqlite_vec_search)


@pytest.mark.parametrize("words", ("pump", "PUMP  casing", "of the", "Identification (PMI)", "nowhere", "pump of"))
@pytest.mark.parametrize("limit", (1, 3, 100))
def test_r2_the_word_search_finds_what_it_found(library, monkeypatch, words, limit):
    for i in range(7):
        _paper(library, f"q{i}", ["pump and casing", "a pump casing here", "impumped", "nothing"][i % 4])
    library.commit()
    monkeypatch.setattr(library_reader, "PAGES_A_TIME", 4)
    reader = library_reader.Reader(search.every_document_id())
    said = reader.call("find_words", {"words": words, "limit": limit})[0][0]["text"].splitlines()
    want = [
        r["document_id"]
        for r in library.execute("SELECT document_id, text FROM pages ORDER BY document_id")
        if " ".join(words.lower().split()) in " ".join(r["text"].lower().split())
    ]
    assert said[0].startswith(f"{len(want)} page(s)") and [line.split(" | ")[0] for line in said[1:]] == (want[:limit] or [library_reader.OTHER_WORDS])


def test_r2_the_word_search_reads_a_scanned_page_but_never_a_failed_scan(library):
    for paper, error in (("s1", None), ("s2", "unreadable")):
        _paper(library, paper, "")
        library.execute(
            "INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no, error) VALUES (?, 1, 'a gasket seat', 13, 'x', 'x', 300, 1, 1, 'x', 0, ?)",
            (paper, error),
        )
    library.commit()
    said = library_reader.Reader(search.every_document_id()).call("find_words", {"words": "gasket seat"})[0][0]["text"].splitlines()
    assert said[0].startswith("1 page(s)") and [line.split(" | ")[0] for line in said[1:]] == ["s1"]


def test_r3_the_kept_counts_follow_the_library(library):
    def plain(scope):
        marks = ",".join("?" * len(scope))
        return {
            r[0]: tuple(r)[1:]
            for r in library.execute(
                "SELECT c.document_id, COUNT(*), MAX(c.rowid), SUM(c.rowid), (SELECT chunk_signature FROM documents d WHERE d.id = c.document_id)"
                f" FROM chunks c WHERE c.retrievable = 1 AND c.document_id IN ({marks}) GROUP BY c.document_id",
                sorted(scope),
            )
        }

    everything = search.every_document_id()
    for change in (
        "SELECT 1",
        "UPDATE chunks SET retrievable = 0 WHERE id = 'p03-0'",
        "UPDATE documents SET chunk_signature = 'new' WHERE id = 'p04'",
        "DELETE FROM chunks WHERE id = 'p05-0'",
        "UPDATE chunks SET document_id = 'p06' WHERE id = 'p07-0'",
        "UPDATE chunks SET retrievable = 1 WHERE id = 'p03-0'",
    ):
        library.execute(change)
        assert acronyms._signatures(None, everything) == plain(everything), change
        library.commit()
        some = frozenset({"p03", "p04", "p06", "gone"})
        assert acronyms._signatures(None, some) == plain(some)
        assert acronyms._signatures("p04", some) == plain({"p04"}) and acronyms._signatures("p09", some) == {}
    library.execute("DELETE FROM chunks WHERE id = 'p10-0'")
    acronyms._signatures(None, everything)
    library.rollback()  # what was read inside an undone change is not believed after it
    assert acronyms._signatures(None, everything) == plain(everything)


def test_r4_calls_that_have_not_begun_are_dropped_when_the_session_ends(tmp_path):
    (tmp_path / "calls").mkdir()
    (tmp_path / "answers").mkdir()
    for i in range(claude_session.AT_ONCE * 3):
        (tmp_path / "calls" / f"{i:02d}.json").write_text(json.dumps({"id": f"{i:02d}", "name": "x"}))
    over, begun = threading.Event(), []

    class Reader:
        def call(self, name, arguments):
            begun.append(name)
            over.wait(10)
            return [], False

    serving = threading.Thread(target=claude_session._serve, args=(tmp_path, Reader(), over))
    serving.start()
    end = time.monotonic() + 10
    while len(begun) < claude_session.AT_ONCE and time.monotonic() < end:
        time.sleep(0.01)
    over.set()
    serving.join(10)
    assert not serving.is_alive() and len(begun) == claude_session.AT_ONCE


def test_r4_a_question_waits_its_turn_and_a_stop_ends_the_wait(monkeypatch):
    monkeypatch.setattr(chat_analyst, "_SLOTS", threading.Semaphore(1))
    told: list[str] = []
    assert chat_analyst._a_place(None, told.append) and told == []  # a free place: nothing to say
    threading.Timer(0.3, chat_analyst._SLOTS.release).start()
    assert chat_analyst._a_place(threading.Event(), told.append) and told == [chat_analyst.WAITING]
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    began = time.monotonic()
    assert not chat_analyst._a_place(stop, told.append) and time.monotonic() - began < 5
