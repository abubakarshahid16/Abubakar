"""The query's own form is read before its enclosures: its question is never taken from an enclosure, and it is always given to the writer."""

from __future__ import annotations

import sqlite3

import pytest

from app import technical_query_files as F
from app import technical_query_material as M
from app import technical_query_questions as Q

OWN = "ABC-XY-CFC-00012"
SAYS = "The first invented book gives a round lid for the shed, and the second invented book gives a square lid for the same shed. " * 5 + "\n"
FORM = f"CONFLICT FINDING CLARIFICATION\nCFC No.: {OWN}\n\nQuestion\nPlease confirm which invented lid book applies to the shed.\n{SAYS}"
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


@pytest.mark.parametrize("said", [
    "Please review the attached list of queries and advise.", "Please confirm the items in the attached list are acceptable to COMPANY.",
    "Request for clarification on lids, see attached letter.", "Please refer to the attached list of queries and provide COMPANY reply.",
    "Details are given in Attachment 1. COMPANY is requested to confirm.", "Please refer to the attached document. COMPANY is requested to review and provide clarification.",
    "Please refer to the attached document. COMPANY is requested to review and confirm at the earliest to avoid any schedule impact.",
    "Refer to attached. Kindly confirm so that CONTRACTOR can proceed with procurement activities.",
    "Please find attached the document. Please provide COMPANY decision to enable CONTRACTOR to proceed with detailed design.",
    "Please refer to the attached document. COMPANY is requested to review and approve the CONTRACTOR proposal so that construction activities at site can continue without interruption.",
    "Please see attached. Your prompt response is requested since the subject activity is on the critical path of the project schedule.",
    "COMPANY is requested to respond within 7 days to avoid impact on the project schedule.",
    "The reviewer read the invented books for the shed and noted several conflicts. Please see attached file for details. Kindly provide clarification so that the design can go on. "
    "This is a critical activity and any delay will impact the overall project schedule. Your early response will be highly appreciated. Should you need any further information "
    "please contact the undersigned at any time.",
    f"{SAYS} The attached letter holds our questions. Please confirm.",
    f"{SAYS} Please confirm. The items of the attached list are to be confirmed by COMPANY.",
    f"{SAYS} Please confirm each lid in the attached list.",
    "Please see attached. COMPANY is kindly requested to review and respond.", "Refer attached file for details. Please review and advise at the earliest.",
    "Please find attached the technical clarification for the shed. Kindly review and provide your response.",
    "Please refer to the attached clarification sheet for the lid. COMPANY is requested to provide its response at the earliest.",
    "Please find attached document for COMPANY review. Kindly provide your confirmation at the earliest.",
    "Clarification is required on the lids as per the attached document. Please provide COMPANY response.",
    "Kindly refer to the attached document. Your early response is requested to avoid delay in the work.",
    "COMPANY is requested to respond to the questions listed in Attachment 1.", "Please confirm the lid as shown in Annex 2.",
])  # fmt: skip
def test_a_form_that_leaves_its_requests_to_an_enclosure_never_loses_them(said):
    context = _context(("list.pdf", ENCLOSURE), ("form.pdf", f"CFC No.: {OWN}\n\nQuestion\n{said}\n"))
    assert Q.asking(context, _key()) == context and Q.not_asked_in(context, context) == []


def test_a_form_that_asks_and_also_encloses_a_paper_keeps_its_own_question_and_says_what_was_not_used():
    context = _context(("list.pdf", ENCLOSURE), ("form.pdf", f"{FORM}The data sheet is attached.\n"))
    asked = Q.asking(context, _key())
    assert {p["filename"] for p in asked} == {"form.pdf"} and "list.pdf" in Q.not_asked_in(context, asked)[0]["line"]


def test_an_attached_list_of_things_is_no_list_of_requests():
    context = _context(("list.pdf", ENCLOSURE), ("form.pdf", f"{FORM}The attached list shows the confirmed doors of the shed.\n"))
    assert {p["filename"] for p in Q.asking(context, _key())} == {"form.pdf"}


def test_a_short_question_is_read_with_every_page():
    context = _context(("list.pdf", ENCLOSURE), ("form.pdf", f"CFC No.: {OWN}\n\nQuestion\nPlease confirm the lid colour.\n"))
    assert Q.asking(context, _key()) == context


def test_an_enclosure_named_with_the_number_is_never_the_form():
    context = _context((f"{OWN} Attachment_1.pdf", ENCLOSURE), (f"{OWN}.pdf", FORM), (f"{OWN} Attachment_2.pdf", ENCLOSURE), (f"{OWN}.docx", FORM))
    assert {p["filename"] for p in Q.asking(context, _key())} == {f"{OWN}.pdf", f"{OWN}.docx"}


def test_which_files_are_the_form():
    form, words = [FORM], ["words"]
    assert F.own_forms(_key(), [(f"{OWN} list of doors.pdf", words), ("form.pdf", form)]) == [1]
    assert F.own_forms(_key(), [(f"{OWN}_Rev 1 signed.pdf", words), ("form.pdf", form)]) == [1, 0]  # a scan, or its second part
    assert F.own_forms(_key(), [("list.pdf", words), (f"{OWN}.pdf", ["scan"])]) == [1]
    assert F.own_forms(_key(), [("list.pdf", words), (f"{OWN} lid question.pdf", words)]) == [1]  # nothing better is there
    assert F.own_forms(_key(), [("list.pdf", words)]) == []


def test_the_form_is_given_first_and_whole_beside_a_long_enclosure(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE technical_queries(id, ref_key); CREATE TABLE pages(document_id, page_no, text);
        CREATE TABLE query_messages(id, query_id, is_inbound, received_at);
        CREATE TABLE query_attachments(id, message_id, document_id, media_type, filename, split_at, scan_status, created_at, inline_picture, size_bytes);
        INSERT INTO query_messages VALUES('m','q',1,'2026-12-01T08:00:00Z');
        INSERT INTO query_attachments VALUES('a','m','long','application/pdf','list.pdf',NULL,'clean','1',0,1),('b','m','form','application/pdf','form.pdf',NULL,'clean','2',0,1);
    """)
    conn.execute("INSERT INTO technical_queries VALUES('q',?)", (_key(),))
    conn.executemany("INSERT INTO pages VALUES(?,1,?)", [("long", "door " * 9000), ("form", FORM)])
    for name, value in {"own_attachment_ids": {"long", "form"}, "_held_out": (frozenset(), {}), "_messages": ([], 0), "held_out_message_ids": frozenset(), "_blocked": False}.items():
        monkeypatch.setattr(M, name, lambda *_a, value=value: value)
    monkeypatch.setattr(M, "_attachment", lambda conn, doc, n, _t, name=None, own=None, came='': f"Attachment {n}: " + conn.execute("SELECT text FROM pages WHERE document_id=?", (doc,)).fetchone()[0])
    text, carried = M.material(conn, "q", None)
    assert "which invented lid book" in text and text.index("Attachment 1") < text.index("lid book") < text.index("door door") and carried == {"long", "form"}
