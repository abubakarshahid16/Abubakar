"""The query's own form is read before its enclosures: its question is never taken from an enclosure, and it is always given to the writer."""

from __future__ import annotations

import sqlite3

from app import technical_query_files as F
from app import technical_query_material as M
from app import technical_query_questions as Q

OWN = "ABC-XY-CFC-00012"
FORM = f"CONFLICT FINDING CLARIFICATION\nCFC No.: {OWN}\n\nQuestion\nPlease confirm which invented lid book applies to the shed.\n"
ENCLOSURE = "Question\nPlease confirm the colour of each invented door in the long list of doors.\n"


def _key():
    from app import technical_query_subject as S

    return S.parse(OWN)["reference"]


def _context(*files):
    return [{"filename": name, "page": n, "text": text} for name, *pages in files for n, text in enumerate(pages, 1)]


def test_the_question_is_read_from_the_form_that_prints_the_number():
    context = _context(("list.pdf", ENCLOSURE), ("form.pdf", FORM, "page two"))
    assert [(p["filename"], p["page"]) for p in Q.asking(context, _key())] == [("form.pdf", 1), ("form.pdf", 2)]


def test_all_pages_are_read_when_no_form_is_known_or_the_form_asks_nothing():
    context = _context(("list.pdf", ENCLOSURE), ("form.pdf", FORM))
    assert Q.asking(context, None) == context and Q.asking(context, "another") == context
    silent = _context(("list.pdf", ENCLOSURE), ("form.pdf", f"CFC No.: {OWN}\nSee the list."))
    assert Q.asking(silent, _key()) == silent


def test_a_name_counts_only_where_no_page_prints_the_number():
    assert F.own_forms(_key(), [(f"{OWN} list.pdf", ["words"]), ("form.pdf", [FORM])]) == [1]
    assert F.own_forms(_key(), [("list.pdf", ["words"]), (f"{OWN}.pdf", ["scan"])]) == [1]


def test_the_form_is_given_first_and_whole_beside_a_long_enclosure(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE technical_queries(id, ref_key); CREATE TABLE pages(document_id, page_no, text);
        CREATE TABLE query_messages(id, query_id, is_inbound);
        CREATE TABLE query_attachments(id, message_id, document_id, media_type, filename, split_at, scan_status, created_at);
        INSERT INTO query_messages VALUES('m','q',1);
        INSERT INTO query_attachments VALUES('a','m','long','application/pdf','list.pdf',NULL,'clean','1'),('b','m','form','application/pdf','form.pdf',NULL,'clean','2');
    """)
    conn.execute("INSERT INTO technical_queries VALUES('q',?)", (_key(),))
    conn.executemany("INSERT INTO pages VALUES(?,1,?)", [("long", "door " * 9000), ("form", FORM)])
    for name, value in {"own_attachment_ids": {"long", "form"}, "_held_out": (frozenset(), {}), "_messages": ([], 0), "held_out_message_ids": frozenset(), "_blocked": False}.items():
        monkeypatch.setattr(M, name, lambda *_a, value=value: value)
    monkeypatch.setattr(M, "_attachment", lambda conn, doc, n, _t: f"Attachment {n}: " + conn.execute("SELECT text FROM pages WHERE document_id=?", (doc,)).fetchone()[0])
    text, carried = M.material(conn, "q", None)
    assert "which invented lid book" in text and text.index("Attachment 1") < text.index("lid book") < text.index("door door") and carried == {"long", "form"}
