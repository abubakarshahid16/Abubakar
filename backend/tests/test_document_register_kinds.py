"""The category of a paper is what the paper IS (its own title, then its number's type code), not where it came from. Invented names."""

from __future__ import annotations

import json

import pytest

from app import access, chat_counts, corpus, db
from app import document_register as R
from app import document_register_list as L
from app import document_register_shown as shown
from app.config import settings
from app.db import connect

CON, STD, SUP = "CONTRACT_DOCUMENT", "COMPANY_STANDARD", "SUPPORTING_DOCUMENT"


def _feed(code: str) -> str:
    return f"999999X-1234-{code}-9999-0001"


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "kinds.sqlite")
    monkeypatch.setattr(settings, "document_register_enabled", True)
    monkeypatch.setattr(shown, "_READ", {})
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def _doc(doc_id: str, filename: str, role: str | None, page: str = "", kind: str | None = None, evidence: dict | None = None) -> str:
    with connect() as c:
        c.execute("INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
                  " VALUES (?, ?, ?, 1, 'x.pdf', 'ready', '2026-01-01T00:00:00Z')", (doc_id, filename, doc_id))
        if page:
            c.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, ?, ?, 0)",
                      (doc_id, page, len(page)))
        c.execute("INSERT INTO document_classification (document_id, document_role, register_kind, register_evidence, suggested_by)"
                  " VALUES (?, ?, ?, ?, 'test')", (doc_id, role, kind, json.dumps(evidence or {})))
    return doc_id


def _button(doc_id: str) -> str:
    return L.kinds(frozenset({doc_id}))[doc_id]


def _title_page(code: str, title: str) -> str:
    return f"INVENTED PROGRAM\nRev. 00\nUncontrolled When Printed\n{title}\nCONTRACTOR DOC NO: {_feed(code)}\n"


@pytest.mark.parametrize(("code", "title", "button"), [
    ("PDS", None, "datasheet"), ("PID", None, "pid"), ("PFD", None, "drawing"), ("SOW", None, "contract"),
    # a code used for several kinds, and an unknown one: nothing is guessed until a title is read
    ("SP", None, "design"), ("CN", None, "design"), ("RT", None, "design"), ("NM", None, "design"), ("PP", None, "design"), ("QQ", None, "design"),
    ("CN", "WIDGET PROCESS DESCRIPTION", "specification"), ("RT", "TECHNICAL NOTE FOR WIDGETS", "study"),
    ("NM", "LINE DESIGNATION TABLE FOR WIDGETS", "list"),
    ("CN", "WIDGET STORY", "design"), ("PDS", "WIDGET STORY", "design"),  # a title that names no kind: not the code
    ("SP", "WIDGET SYSTEM SPECIFICATION", "specification"), ("SP", "MECHANICAL DATASHEET WIDGET", "datasheet"),
    ("CN", "WIDGET DESIGN CRITERIA & PHILOSOPHY", "specification"),
    ("RT", "WIDGET SIZING REPORT", "calculation"), ("RT", "WIDGET REGISTER", "list"), ("RT", "WIDGET REPORT", "study"),
    ("PP", "WIDGET EXECUTION PLAN", "procedure"), ("PP", "GEOTECHNICAL PROJECT EXECUTION PLAN", "procedure"),
    ("PP", "WIDGET STUDY PROCEDURE", "procedure"), ("PP", "GEOTECHNICAL WIDGET REPORT", "study"), ("PP", "TOPOGRAPHIC WIDGET DETECTION", "study"),
    ("JSD", "WIDGET MANAGEMENT PLAN", "procedure"),
    ("NM", "CAUSE & EFFECT DIAGRAM", "drawing"), ("NM", "WIDGET CABLE SCHEDULE", "list"),
])
def test_a_feed_paper_is_what_its_title_or_its_code_says_never_a_contract_for_its_role(code, title, button):
    _doc("d", f"{_feed(code)}_00.pdf", CON, _title_page(code, title) if title else "", kind="contract")
    assert _button("d") == button


def test_a_design_paper_without_its_number_in_the_file_name_is_not_the_contract():
    page = "INVENTED PROGRAM\nCONTRACT NO: ZZ99\nRev. 00\nUncontrolled When Printed\n{}\nCONTRACTOR DOC NO: 999999X-1234-JSD-0001\n"
    _doc("a", "Widget Basis.pdf", CON, page.format("WIDGET BASIS OF DESIGN"), kind="contract")
    _doc("b", "Widget Story.pdf", CON, page.format("WIDGET STORY"), kind="contract")
    _doc("c", "09 - SCHEDULE Z - Att 9 Widgets.pdf", CON, page.format("WIDGET MATRIX"), kind="contract")
    assert [_button(d) for d in "abc"] == ["specification", "design", "contract"]


def test_a_cover_page_in_table_order_is_read_only_when_its_lines_agree():
    own = f"CONTRACTOR DOC NO: {_feed('NM')}"
    _doc("a", f"{_feed('NM')}_00.pdf", CON, f"PREPARED\nCHECKED\n{own}\nWIDGET INDEX - INVENTED STATION\n")
    _doc("b", f"{_feed('NM')}_01.pdf", CON, f"PREPARED\nCHECKED\n{own}\nWIDGET LIST\nWIDGET DATASHEET\n")
    _doc("c", f"{_feed('NM')}_02.pdf", CON, "PREPARED\nCHECKED\nCONTRACTOR DOC NO: 888888X-1234-NM-0001\nWIDGET LIST\n")
    assert [_button(d) for d in "abc"] == ["list", "design", "design"]  # one kind; two kinds; another paper's number


def test_the_title_block_decides_the_kind_even_when_its_number_is_written_differently():
    page = "Rev. 00\nUncontrolled When Printed\nWIDGET PHILOSOPHY REPORT\nCONTRACTOR DOC NO: 999999X-1234-RT-0001\n"
    _doc("d", f"{_feed('RT')}_00.pdf", CON, page)
    assert _button("d") == "specification"


@pytest.mark.parametrize(("name", "page", "button"), [
    ("Schedule Z - Widgets - Rev 08.pdf", "x", "contract"),
    ("99 - WIDGET AGREEMENT - Rev 55.pdf", "x", "contract"),
    ("SCHEDULE_Z_Attachment.pdf", "", "contract"),
    ("Invented Project.pdf", "Invented Project Tender No. ZZ99 Hourly Rate", "contract"),
    ("Invented Terms.pdf", "SCHEDULE Z - ATTACHMENT 1 Widgets", "contract"),
    ("Cable Schedule.pdf", "x", "list"), ("Widget Project Schedule Level 3.pdf", "x", "list"),
    ("Invented Project.pdf", "", "contract"),  # not read yet: stays where its role puts it
    ("Widget Dimensions.pdf", "Widget table " * 40 + "CONTRACT NO: 1", "design"),  # the frame of a design sheet, not a contract page
    ("Widget Cases.pdf", "Stream description", "design"),
])
def test_only_the_contract_itself_is_under_contract(name, page, button):
    _doc("d", name, CON, page, kind="contract")
    assert _button("d") == button


@pytest.mark.parametrize(("name", "button"), [
    ("SAES-Z-999.pdf", "standard"), ("99-SAMSS-001.pdf", "standard"), ("SAEP-9999 Widget Procedure.pdf", "standard"),
    ("ZZD0001.PDF", "standard"), ("ZA-999999-001.pdf", "standard"), ("999-999999_1_.pdf", "standard"), ("ZA-999999-001 _1_.pdf", "standard"), ("999-999999 _Rev.1_.pdf", "standard"), ("ZZZGL01.PDF", "standard"),
    ("7999999.pdf", "other"), ("scan0001.pdf", "other"), ("Minutes-2099.pdf", "other"), ("A_ 99-98.pdf", "other"), ("Widget Handover- 2099.pdf", "other"),  # nothing says it is a standard
    ("Widget INSTRUCTIONS for Vessels.pdf", "company"), ("Executive Regulation for Widgets.pdf", "company"),
    ("ZZQ-6400 Golden Rules.pdf", "other"),
])
def test_a_company_procedure_or_a_regulation_is_not_under_standard(name, button):
    _doc("d", name, STD, kind="standard")
    assert _button("d") == button


def test_the_company_series_comes_from_the_local_file():
    (settings.data_dir / shown.LOCAL_SERIES).write_text(json.dumps({"company": ["ZZQ"]}))
    _doc("d", "ZZQ-6400 Golden Rules.pdf", STD)
    _doc("e", "ZZQRS-6400 Golden Rules.pdf", STD)
    assert (_button("d"), _button("e")) == ("company", "other")
    (settings.data_dir / shown.LOCAL_SERIES).write_text("not json at all")
    assert _button("d") == "other"


def test_supporting_papers_and_a_schedule_with_no_role():
    _doc("v", "Approved Vendors List.pdf", SUP)
    _doc("m", "Widget Operation Manual.pdf", SUP)
    _doc("x", "Widget map.pdf", SUP)
    _doc("s", "14b - SCHEDULE Z - Att II.docx", None)
    assert [_button(d) for d in "vmxs"] == ["list", "company", "other", "contract"]


@pytest.mark.parametrize("role", [CON, STD, SUP, None])
def test_a_persons_choice_wins_whatever_the_role(role):
    hand = {R.FIELDS["type"]: {"read": True, "where": R.WHERE_BY_HAND}}
    for n, (kind, button) in enumerate([("procedure", "procedure"), ("company_procedure", "company"), ("list", "list"),
                                        ("design_paper", "design"), ("report", "study")]):
        assert R.known_type(kind)
        _doc(f"d{n}", f"SAES-Z-99{n}.pdf", role, kind=kind, evidence=hand)
        assert _button(f"d{n}") == button


def test_a_recorded_drawing_is_not_made_the_contract_by_a_word_in_its_name():
    _doc("d", "Schedule Z drawing.pdf", CON, "x", kind="drawing")
    assert _button("d") == "drawing"


def test_both_chat_counts_of_contracts_are_the_button():
    _doc("a", "Schedule Z - Widgets.pdf", CON, "x")
    _doc("b", f"{_feed('PDS')}_00.pdf", CON, "x")
    ids = frozenset({"a", "b"})
    asked = corpus.classify("how many contract documents are loaded")
    assert asked is not None and asked.role == CON
    assert corpus.statement(asked, allowed_document_ids=ids)["loaded"] == 1
    assert "1 contract document you may open" in chat_counts.answer("how many contracts are there?", allowed_document_ids=ids)["answer"]


def test_a_persons_choice_wins_and_the_words_agree_with_the_button():
    hand = {R.FIELDS["type"]: {"read": True, "where": R.WHERE_BY_HAND}}
    _doc("h", f"{_feed('PDS')}_00.pdf", CON, kind="drawing", evidence=hand)
    _doc("a", f"{_feed('PDS')}_01.pdf", CON, kind="contract")
    ids = frozenset({"h", "a"})
    page = L.listing(access.AccessScope(user_id=None, allowed_document_ids=ids))
    rows = {r["document_id"]: r for r in page["rows"]}
    assert (rows["h"]["button"], rows["a"]["button"]) == ("drawing", "datasheet")
    assert rows["a"]["type_words"] == "Datasheet"
    assert rows["a"]["role"] == CON  # the role answers rely on is untouched
    assert {b["id"]: b["count"] for b in page["buttons"]}["contract"] == 0


def test_the_review_picker_keeps_the_contract_package_and_the_standards_folder_together():
    group = L.picker_group_of
    assert group("datasheet", CON) == group("design", CON) == group("contract", CON) == "Contracts and Specifications"
    assert group("drawing", CON) == "Drawings"
    assert group("company", STD) == "Standards"
    assert group("datasheet", "CONTRACTOR_SUBMITTAL") == "Submittals"
    assert (group("company", SUP), group(None, None)) == ("Other", "Other")


@pytest.mark.parametrize(("name", "title", "role", "button"), [
    # owner, 24 Dec 2026: "Type unclear" stood beside a title that says what the paper is
    ("INV-1.pdf", "Widget transfer welding procedure", "CONTRACTOR_SUBMITTAL", "procedure"),
    ("INV-2 isometric drawing.pdf", None, None, "drawing"),
    ("INV-3.pdf", "Widget stress calculation", "COMPANY_STANDARD", "calculation"),
    ("INV-4.pdf", "Pump datasheet for a widget", "SUPPORTING_DOCUMENT", "datasheet"),
    # about another paper, or saying nothing: never a guess
    ("INV-5.pdf", "Comments on the pump datasheet", None, "other"),
    ("INV-6.pdf", "RE: widget layout drawing", None, "other"),
    ("INV-9.pdf", "Widget air material requisition", None, "requisition"),
    ("INV-7.pdf", "Widget story", "CONTRACTOR_SUBMITTAL", "submittal"),
    ("INV-8 pump datasheet.pdf", "Widget story", None, "other"),  # its own title goes before the name of its file
])
def test_a_plain_title_says_what_a_paper_is_when_nothing_else_does(name, title, role, button):
    _doc("d", name, role, "")
    with connect() as conn:
        conn.execute("INSERT OR IGNORE INTO document_classification(document_id, suggested_by) VALUES('d','none')")
        conn.execute("UPDATE document_classification SET title = ? WHERE document_id = 'd'", (title,))
        conn.commit()
    assert _button("d") == button


def test_what_nobody_knows_yet_is_one_group_for_a_reader():
    """Owner, 24 Dec 2026: "Design paper, type unclear" beside "Type unclear" read as two groups of the same thing."""
    _doc("a", "Widget Cases.pdf", CON, "Stream description")
    _doc("b", "Widget story.pdf", None, "Stream description")
    # an address kept from before still opens the list
    rows = L.listing(access.AccessScope(user_id=None, allowed_document_ids=frozenset("ab")), button="design")
    assert (rows["button"], rows["total"]) == ("other", 2)
    ids = [x["id"] for x in rows["buttons"]]
    assert "design" not in ids and next(x["count"] for x in rows["buttons"] if x["id"] == "other") == 2
    assert next(x["count"] for x in rows["needs"] if x["id"] == "kind") == 2
