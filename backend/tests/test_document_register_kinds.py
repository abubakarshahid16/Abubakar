"""The category of a paper is what the paper IS (its own title, then its number's type code), not where it came from. Invented names."""

from __future__ import annotations

import json

import pytest

from app import access, db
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
    ("PDS", None, "datasheet"), ("SP", None, "datasheet"), ("PID", None, "pid"), ("PFD", None, "drawing"), ("CN", None, "calculation"),
    ("JSS", None, "specification"), ("RT", None, "study"), ("NM", None, "list"), ("SOW", None, "contract"),
    ("PP", None, "design"), ("QQ", None, "design"),  # a code used for two things, and an unknown one: never guessed
    ("SP", "WIDGET SYSTEM SPECIFICATION", "specification"),  # the paper's own title is surer than its code
    ("CN", "WIDGET DESIGN CRITERIA & PHILOSOPHY", "specification"),
    ("RT", "WIDGET SIZING REPORT", "calculation"), ("RT", "WIDGET REGISTER", "list"),
    ("PP", "WIDGET EXECUTION PLAN", "procedure"), ("PP", "GEOTECHNICAL PROJECT EXECUTION PLAN", "procedure"),
    ("PP", "GEOTECHNICAL WIDGET REPORT", "study"), ("PP", "TOPOGRAPHIC WIDGET DETECTION", "study"),
    ("NM", "CAUSE & EFFECT DIAGRAM", "drawing"), ("NM", "WIDGET CABLE SCHEDULE", "list"),
])
def test_a_feed_paper_is_what_its_title_or_its_code_says_never_a_contract_for_its_role(code, title, button):
    _doc("d", f"{_feed(code)}_00.pdf", CON, _title_page(code, title) if title else "", kind="contract")
    assert _button("d") == button


@pytest.mark.parametrize(("name", "page", "button"), [
    ("Schedule Z - Widgets - Rev 08.pdf", "x", "contract"),
    ("07 - FORM OF AGREEMENT - Rev 06.pdf", "x", "contract"),
    ("SCHEDULE_Z_Attachment.pdf", "", "contract"),
    ("Invented Project.pdf", "Invented Project Tender No. ZZ99 Hourly Rate", "contract"),
    ("Invented Project.pdf", "", "contract"),  # not read yet: stays where its role puts it
    ("Widget Dimensions.pdf", "Widget table " * 40 + "CONTRACT NO: 1", "design"),  # the frame of a design sheet, not a contract page
    ("Widget Cases.pdf", "Stream description", "design"),
])
def test_only_the_contract_itself_is_under_contract(name, page, button):
    _doc("d", name, CON, page, kind="contract")
    assert _button("d") == button


@pytest.mark.parametrize(("name", "button"), [
    ("SAES-Z-999.pdf", "standard"), ("99-SAMSS-001.pdf", "standard"), ("SAEP-9999 Widget Procedure.pdf", "standard"),
    ("ADD0001.PDF", "standard"), ("AE-036833-001.pdf", "standard"),
    ("Widget INSTRUCTIONS for Vessels.pdf", "company"), ("Executive Regulation for Widgets.pdf", "company"),
    ("ZZQ-6400 Golden Rules.pdf", "standard"),
])
def test_a_company_procedure_or_a_regulation_is_not_under_standard(name, button):
    _doc("d", name, STD, kind="standard")
    assert _button("d") == button


def test_the_company_series_comes_from_the_local_file():
    (settings.data_dir / shown.LOCAL_SERIES).write_text(json.dumps({"company": ["ZZQ"]}))
    _doc("d", "ZZQ-6400 Golden Rules.pdf", STD)
    _doc("e", "ZZQRS-6400 Golden Rules.pdf", STD)
    assert (_button("d"), _button("e")) == ("company", "standard")
    (settings.data_dir / shown.LOCAL_SERIES).write_text("not json at all")
    assert _button("d") == "standard"


def test_supporting_papers_and_a_schedule_with_no_role():
    _doc("v", "Approved Vendors List.pdf", SUP)
    _doc("m", "Widget Operation Manual.pdf", SUP)
    _doc("x", "Widget map.pdf", SUP)
    _doc("s", "14b - SCHEDULE Z - Att II.docx", None)
    assert [_button(d) for d in "vmxs"] == ["list", "company", "other", "contract"]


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
