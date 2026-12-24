"""A standard held in two editions: each source says which one it is, and a reply is marked where the two read differently. Invented papers only."""

from __future__ import annotations

from datetime import date

import pytest

from app import db
from app import technical_query_editions as E
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)

OLD = "Lids of invented works\nDocument Responsibility: Lids Committee\nPrevious Issue: 3 May 2001 Next Planned Update: 9 May 2009\n7 June 2004"
NEW = "Lids of invented works\nPrevious Revision: 7 June 2004\nNext Revision:\n1 May 2015\n2 July 2010"


@pytest.mark.parametrize(("page", "day"), [
    (OLD, date(2004, 6, 7)), (NEW, date(2010, 7, 2)), ("Issue Date: 7 June 2004", date(2004, 6, 7)), ("7 June 2004 ... 7 JUNE 2004", date(2004, 6, 7)),
    ("7 June 2004 and 8 June 2004", None), ("Previous Issue: 3 May 2001", None), ("", None), ("31 February 2004", None),
    ("7-Jun-04\nPrevious Revision:\nNext Revision:\n3 May 2001\n9 May 2009", None), ("07 Jun 2004\nPrevious Revision: 3 May 2001\nNext Revision:\n\n9 May 2009", None),
    ("Next Revision: TBD\n7 June 2004", date(2004, 6, 7)), ("Plastics Committee\n07 June 2004\n7 June 2004", date(2004, 6, 7))])  # fmt: skip
def test_only_the_papers_own_date_is_its_edition(page, day):
    assert E.edition_of(page) == day


def _doc(conn, doc, name, first, body="", role="COMPANY_STANDARD"):
    conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')", (doc, name, doc.encode().hex().ljust(64, "0")[:64], name))
    if role:
        conn.execute("INSERT INTO document_classification(document_id,document_role,suggested_by) VALUES (?,?,'rules')", (doc, role))
    for n, text in enumerate((first, body), 1):
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,1)", (doc, n, text, len(text)))


@pytest.fixture
def two(storage, monkeypatch):  # noqa: F811
    monkeypatch.setattr(E, "_KEPT", {})
    monkeypatch.setattr(E.R, "_READ", {})
    monkeypatch.setattr(E.R, "_HELD", {})
    with db.connect() as conn:
        _doc(conn, "old", "SAES-Z-998.pdf", OLD, "5.1 The lid shall be 40 mm thick. The hinge shall be painted green on both sides after the fitting test.")
        _doc(conn, "new", "SAES-Z-998 (2010).pdf", NEW, "5.1 The lid shall be 60 mm thick. The hinge shall be painted green on both sides after the fitting test.", role=None)
        _doc(conn, "about", "SAES-Z-998 comments.pdf", "5 May 2011")
        _doc(conn, "alone", "SAES-Z-997.pdf", OLD)
        yield conn


ALL = frozenset({"old", "new", "about", "alone"})


def test_each_copy_says_its_edition_and_the_other_one(two):
    assert E.note(two, "old", ALL).startswith("edition of 7 June 2004; another edition is held too (2 July 2010)")
    assert E.note(two, "new", ALL).startswith("edition of 2 July 2010; another edition is held too (7 June 2004)")
    assert E.note(two, "alone", ALL) == E.note(two, "about", ALL) == ""


def test_a_copy_the_person_may_not_read_is_never_told(two):
    assert E.note(two, "old", frozenset({"old", "alone"})) == ""


def test_a_reply_is_marked_only_where_the_editions_differ(two):
    said = [{"document_id": "old", "text": "The lid shall be 40 mm thick."}, {"document_id": "old", "text": "The hinge shall be painted green on both sides after the fitting test."}]
    marks = E.doubts(two, said, [1, 2], ALL)
    assert len(marks) == 1 and "source 1 is the edition of 7 June 2004; the edition of 2 July 2010" in marks[0]


def test_the_reply_and_the_look_through_are_told(two):
    from app import answer, verified_passages

    hits = verified_passages.hits_from_evidence(two, [{"id": "e", "document_id": "old", "page_start": 2, "page_end": 2, "exact_quote": "The lid shall be 40 mm thick."}], ALL)
    assert "edition of 7 June 2004" in hits[0]["edition_note"]
    from app import technical_query_agent as G

    run = object.__new__(G.Investigation)
    run.readable = ALL
    assert "edition of 7 June 2004" in run.label(two, "old") and "edition of" not in run.label(two, "alone")
    prompt = answer._build_prompt("q", [{**hits[0]}])
    assert "another edition is held too (2 July 2010)" in prompt


def test_the_writer_is_told_though_the_other_edition_is_no_source_of_the_reply(two, monkeypatch):
    from app import answer, verified_passages

    seen: list = []
    monkeypatch.setattr(answer, "answer", lambda q, **k: seen.extend(verified_passages._GIVEN.get() or []) or {})
    rows = [{"id": "e", "document_id": "old", "page_start": 2, "page_end": 2, "exact_quote": "The lid shall be 40 mm thick."}]
    verified_passages.answer("q", evidence=rows, allowed_document_ids=frozenset({"old"}), readable=ALL)
    assert "2 July 2010" in seen[0]["edition_note"]
