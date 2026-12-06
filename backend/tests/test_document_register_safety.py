"""The document register's data-safety rules (review A of #2094): a link a person cleared is never put back; a reader's link that no
longer holds is taken back; a number only quoted on a page is never taken or linked, and links stay within one role or type; the
review's own fields of a contract or a possible rule book are never written; plus the reviewers' smaller points. INVENTED data only."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import access, aim_round2, classification
from app import document_register as R
from app import document_register_store as S
from app.config import settings
from app.db import connect
from app.main import app
from tests.test_document_register import (  # noqa: F401 - temp_db: the autouse fixture
    EPC,
    EPC2,
    SUB,
    _cls,
    _doc,
    _user,
    temp_db,
)

CALC = "Unit calculation.pdf"


def _link(*pairs):
    for doc_id, name in pairs:
        _doc(doc_id, name, role=SUB)
    for doc_id, _n in pairs:
        S.fill(connect(), doc_id)


# ------------------------------------------------------------------ M1: a person's clear stands


def test_a_link_cleared_on_the_classification_form_is_never_put_back():
    _link(("a", f"{EPC} Rev 01.pdf"), ("b", f"{EPC} Rev 02.pdf"))
    assert _cls("a")["superseded_by"] == "b"
    record = classification.of_document("a")
    meta = {k: record.get(k) for k in classification.METADATA_FIELDS} | {"superseded_by": None}
    classification.confirm("a", doc_type=None, discipline=None, doc_class=None, subject_ids=[], confirmed_by=None, metadata=meta)
    assert _cls("a")["superseded_by"] is None
    last = [h for h in S.history("a") if h["field"] == "revision link"][-1]
    assert last["by_person"] and last["old_value"] == "b" and last["new_value"] is None
    S.fill(connect(), "a")
    S.fill(connect(), "b")
    assert _cls("a")["superseded_by"] is None


def test_a_link_cleared_without_any_history_is_not_the_readers_either():
    _link(("a", f"{EPC} Rev 01.pdf"), ("b", f"{EPC} Rev 02.pdf"))
    with connect() as c:  # an older route that cleared it and wrote no history row
        c.execute("UPDATE document_classification SET superseded_by = NULL WHERE document_id = 'a'")
    S.relink(connect(), EPC)
    assert _cls("a")["superseded_by"] is None


def test_the_form_body_keeps_the_recorded_link():
    source = (Path(__file__).resolve().parents[2] / "frontend/src/components/classification/metadataBody.ts").read_text()
    assert "superseded_by: record?.superseded_by ?? null" in source


def test_a_field_cleared_on_the_form_is_a_persons_choice():
    _doc("a", f"{EPC} Rev 01 Alpha layout.pdf", role=SUB)
    S.fill(connect(), "a")
    record = classification.of_document("a")
    meta = {k: record.get(k) for k in classification.METADATA_FIELDS} | {"title": None}
    classification.confirm("a", doc_type=None, discipline=None, doc_class=None, subject_ids=[], confirmed_by=None, metadata=meta)
    S.fill(connect(), "a")
    assert _cls("a")["title"] is None


# ------------------------------------------------------------------ M2: stale links are taken back


def test_a_revision_made_unorderable_takes_back_the_readers_link():
    _link(("a", f"{EPC} Rev 01.pdf"), ("b", f"{EPC} Rev 02.pdf"))
    S.set_field("a", "revision", "IFC", None)
    assert _cls("a")["superseded_by"] is None


def test_a_cleared_number_takes_back_the_link_and_round_2_no_longer_finds_it():
    _link(("a", f"{EPC} Rev 01.pdf"), ("b", f"{EPC} Rev 02.pdf"))
    S.set_field("a", "number", "", None)
    assert _cls("a")["superseded_by"] is None
    assert aim_round2.find_earlier(connect(), "b", frozenset({"a", "b"})).earlier_id is None


def test_a_company_standard_role_takes_back_links_and_the_readers_fields():
    _link(("a", f"{EPC} Rev 01.pdf"), ("b", f"{EPC} Rev 02.pdf"))
    assert classification.set_role("b", "COMPANY_STANDARD")
    assert _cls("a")["superseded_by"] is None
    assert _cls("b")["document_number"] is None and _cls("b")["revision"] is None


def test_a_company_standard_with_a_number_already_set_is_left_as_it_is():
    _doc("s1", f"{EPC} Rev 01.pdf", role="COMPANY_STANDARD")
    _doc("s2", f"{EPC} Rev 02.pdf", role="COMPANY_STANDARD")
    with connect() as c:
        c.execute("UPDATE document_classification SET document_number = ?, revision = '1' WHERE document_id = 's1'", (EPC,))
        c.execute("UPDATE document_classification SET document_number = ?, revision = '2' WHERE document_id = 's2'", (EPC,))
    S.fill(connect(), "s1")
    S.fill(connect(), "s2")
    assert (_cls("s1")["superseded_by"], _cls("s1")["revision"], _cls("s2")["revision"]) == (None, "1", "2")


# ------------------------------------------------------------------ M3: a quoted number is never taken; one role or type


def test_a_number_quoted_on_the_first_page_is_seen_never_taken_or_linked():
    _doc("ds", f"{EPC} Rev 01.pdf", role=SUB)
    _doc("calc", CALC, f"Calculation\nInput taken from datasheet {EPC} Rev 02\n", role=SUB)
    S.fill(connect(), "ds")
    f = S.fill(connect(), "calc")
    assert _cls("calc")["document_number"] is None and "not taken" in f.not_read["number"]
    assert R.read(CALC, f"datasheet {EPC} Rev 02").fields["number"].seen == EPC
    assert _cls("ds")["superseded_by"] is None


def test_links_stay_within_one_role_or_type():
    _doc("a", f"{EPC} Rev 01.pdf", role=SUB)
    _doc("b", f"{EPC} Rev 02.pdf", role="SUPPORTING_DOCUMENT")
    S.fill(connect(), "a")
    S.fill(connect(), "b")
    assert _cls("a")["superseded_by"] is None


def test_two_numbers_in_a_file_name_are_settled_only_by_the_number_line():
    name = f"{EPC} and {EPC2}.pdf"
    got = R.read(name, "")
    assert got.value("number") is None and "more than one" in got.fields["number"].why
    assert R.read(name, f"Document No: {EPC2}\n").value("number") == EPC2


def test_a_letters_our_ref_line_is_its_number():
    got = R.read("letter.pdf", "Our Ref: ABC-LTR-0001\nDear Sir\n")
    assert got.value("number") == "ABC-LTR-0001" and got.fields["number"].where == R.WHERE_OUR_REF


# ------------------------------------------------------------------ M4: contracts and possible rule books


@pytest.mark.parametrize("name, role", [(f"{EPC} Rev 01 Alpha layout.pdf", "CONTRACT_DOCUMENT"),
                                        (f"{EPC} Rev 01 Alpha layout.pdf", "COMPANY_STANDARD"),
                                        ("API 9999 Rev 2 pumps.pdf", None)])
def test_the_review_fields_of_a_contract_or_a_possible_rule_book_are_never_written(name, role):
    _doc("k", name, "Title: Something\nDiscipline: Piping\n", role=role)
    f = S.fill(connect(), "k")
    c = _cls("k")
    assert f.protected
    assert (c["document_number"], c["revision"], c["title"], c["discipline"], c["discipline_canonical"]) == (None,) * 5


def test_a_contract_by_the_codes_kind_decision_is_protected_too():
    _doc("k", f"{EPC} Rev 01 Alpha layout.pdf", role=SUB)
    with connect() as c:
        c.execute("INSERT INTO document_kinds (document_id, kind, state, evidence, routed_at) VALUES ('k', 'contract', 'suggested', '{}', ?)",
                  ("2026-12-02T00:00:00Z",))
    S.fill(connect(), "k")
    assert _cls("k")["document_number"] is None


def test_a_document_that_becomes_a_contract_gets_back_only_what_a_person_wrote():
    _doc("k", f"{EPC} Rev 01 Alpha layout.pdf", role=SUB)
    S.fill(connect(), "k")
    S.set_field("k", "title", "Kept by a person", None)
    classification.set_role("k", "CONTRACT_DOCUMENT")
    c = _cls("k")
    assert (c["document_number"], c["revision"], c["title"]) == (None, None, "Kept by a person")


# ------------------------------------------------------------------ the smaller points


@pytest.mark.parametrize("text", ["Rev up to date", "Revision: ID 4", "Rev Ex", "rev a"])
def test_a_revision_needs_a_real_revision_shape(text):
    assert R.read("plain.pdf", text).value("revision") is None


@pytest.mark.parametrize("text, rev", [("Rev C01", "C01"), ("Rev A", "A"), ("REV: 0", "0"), ("Rev AB2", "AB2")])
def test_real_revision_shapes_are_read(text, rev):
    assert R.read("plain.pdf", text).value("revision") == rev


def test_one_revision_held_twice_links_to_the_reviewed_copy(monkeypatch):
    monkeypatch.setattr(S, "_reviewed", lambda conn, doc_id: doc_id == "b2")
    _link(("a", f"{EPC} Rev 01.pdf"), ("b1", f"{EPC} Rev 02.pdf"), ("b2", f"{EPC} Rev 02 copy.pdf"))
    assert _cls("a")["superseded_by"] == "b2"


def test_the_reader_writes_a_field_only_while_it_is_still_empty(monkeypatch):
    _doc("a", f"{EPC} Rev 01.pdf", role=SUB)
    real = S.first_page

    def meanwhile(conn, document_id):
        with conn:
            conn.execute("UPDATE document_classification SET revision = '07' WHERE document_id = ?", (document_id,))
        return real(conn, document_id)

    monkeypatch.setattr(S, "first_page", meanwhile)
    f = S.fill(connect(), "a")
    assert _cls("a")["revision"] == "07" and "revision" not in f.written


def test_the_upload_hook_never_raises(monkeypatch, tmp_path):
    def boom(*_a, **_k):
        raise RuntimeError("planted")

    monkeypatch.setattr(S, "fill", boom)
    S.on_upload("anything")  # never raises
    S.on_indexed("anything")
    path = tmp_path / f"{EPC} Rev 01.pdf"
    pdf = pymupdf.open()
    pdf.new_page().insert_text((40, 40), "invented page")
    pdf.save(str(path))
    pdf.close()
    with path.open("rb") as fh:
        r = TestClient(app).post("/api/documents", files={"file": (path.name, fh, "application/pdf")})
    assert r.status_code == 200, r.text


def test_the_upload_hook_reads_the_file_name(tmp_path):
    path = tmp_path / f"{EPC} Rev 01 Alpha layout.pdf"
    pdf = pymupdf.open()
    pdf.new_page().insert_text((40, 40), "scanned")
    pdf.save(str(path))
    pdf.close()
    with path.open("rb") as fh:
        r = TestClient(app).post("/api/documents", files={"file": (path.name, fh, "application/pdf")})
    doc_id = r.json()["document"]["id"]
    # the register's own columns only: the shared ones are left to the readers that run after the pages (never pre-empted)
    assert _cls(doc_id)["register_kind"] == "drawing"
    assert (_cls(doc_id)["document_number"], _cls(doc_id)["revision"]) == (None, None)
    # a scan that ends without searchable content is read in full there
    source = (Path(__file__).resolve().parents[1] / "app" / "ingest.py").read_text()
    branch = source[source.index("states.NO_SEARCHABLE_CONTENT, _now(),"):]
    assert "_read_register(doc_id)" in branch[: branch.index("return")]


def test_a_link_to_a_document_the_person_may_not_open_is_never_named(monkeypatch):
    admin = _user("ed", "admin", "capability")
    civil = _user("reader", "Civil", "discipline")
    _doc("a", f"{EPC} Rev 01.pdf", role=SUB, grants=(admin, civil))
    _doc("secret", f"{EPC} Rev 02.pdf", role=SUB, grants=(admin,))
    S.fill(connect(), "a")
    S.fill(connect(), "secret")
    assert _cls("a")["superseded_by"] == "secret"
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    access.set_user_resolver(lambda r: r.headers.get("x-test-user") or None)
    client = TestClient(app)
    rec = client.get("/api/register/a", headers={"x-test-user": "reader"}).json()
    links = [h for h in rec["history"] if h["field"] == "revision link"]
    assert links and all(h["new_value"] == S.HIDDEN_LINK for h in links)
    assert "secret" not in str(rec)
    rec = client.get("/api/register/a", headers={"x-test-user": "ed"}).json()
    assert [h for h in rec["history"] if h["field"] == "revision link"][-1]["new_value"] == "secret"


# ------------------------------------------------------------------ review B of #2094 (second round)


def test_a_leading_label_that_disagrees_with_the_shaped_number_leaves_the_number_blank():
    name = "CFC-00012 10000-ABCDE-XYZ-CFC-00011 pump seal query.pdf"
    got = R.read(name, "")
    assert got.value("number") is None and "disagree" in got.fields["number"].why
    assert "00012" not in (got.value("title") or "")
    assert R.read(name, "Code: 10000-ABCDE-XYZ-CFC-00011\n").value("number") == "10000-ABCDE-XYZ-CFC-00011"
    assert R.read("CFC-00011 10000-ABCDE-XYZ-CFC-00011.pdf", "").value("number") == "10000-ABCDE-XYZ-CFC-00011"


def test_a_query_or_letter_takes_its_title_from_the_subject_line():
    got = R.read("10000-ABCDE-XYZ-TQ-00002.pdf", "Subject: Seal flush plan for the invented pump\nDear Sir\n")
    assert got.value("title") == "Seal flush plan for the invented pump"
    assert got.fields["title"].where == "first page, the Subject line"
    assert R.read("Unit layout.pdf", "Subject: something else\n").value("title") == "Unit layout"  # not a letter or a query


@pytest.mark.parametrize("page", ["Code: 2020-11\n", "Doc No.: +966-13-555-0100\n", "Document No: 2025-04-03\n"])
def test_a_date_or_a_telephone_on_a_number_line_is_no_number(page):
    assert R.read("plain.pdf", page).value("number") is None


@pytest.mark.parametrize("text", ["Rev AA", "rev_b"])
def test_a_doubtful_revision_stays_blank(text):
    assert R.read(f"plain {text}.pdf", "").value("revision") is None


def test_an_error_in_the_registers_history_never_loses_the_admins_save(monkeypatch):
    _doc("a", f"{EPC} Rev 01.pdf", role=SUB)

    def boom(*_a, **_k):
        raise RuntimeError("planted")

    monkeypatch.setattr(S, "_record_person_changes", boom)
    record = classification.of_document("a")
    meta = {k: record.get(k) for k in classification.METADATA_FIELDS} | {"title": "Saved by the admin"}
    classification.confirm("a", doc_type=None, discipline=None, doc_class=None, subject_ids=[], confirmed_by=None, metadata=meta)
    assert _cls("a")["title"] == "Saved by the admin"


def test_a_number_cleared_while_the_register_is_off_stays_cleared_when_it_is_on(monkeypatch):
    _doc("a", f"{EPC} Rev 01.pdf", role=SUB)
    S.fill(connect(), "a")
    assert _cls("a")["document_number"] == EPC
    monkeypatch.setattr(settings, "document_register_enabled", False)
    record = classification.of_document("a")
    meta = {k: record.get(k) for k in classification.METADATA_FIELDS} | {"document_number": None}
    classification.confirm("a", doc_type=None, discipline=None, doc_class=None, subject_ids=[], confirmed_by=None, metadata=meta)
    last = [h for h in S.history("a") if h["field"] == "number"][-1]
    assert last["by_person"] and last["old_value"] == EPC and last["new_value"] is None  # recorded while off
    monkeypatch.setattr(settings, "document_register_enabled", True)
    S.fill(connect(), "a")
    S.on_indexed("a")
    assert _cls("a")["document_number"] is None


@pytest.mark.parametrize("name", [
    "TQ-000027 10000-ABCDE-XYZ-TQ-00028 seal flush.pdf",     # a six-digit label against a five-digit code: 27 is not 28
    "CFC-00008 10000-ABCDE-XYZ-CFC-00015 seal flush.pdf",    # a five-digit label against a different code
    "10000-ABCDE-XYZ-TQ-00028 reply to TQ-000027 seal flush.pdf",  # a label after the code
    "CFC-00028 10000-ABCDE-XYZ-TQ-00028 seal flush.pdf",     # another kind with the same running number
])
def test_a_label_that_conflicts_with_the_code_leaves_the_number_blank_and_never_titles(name):
    got = R.read(name, "")
    assert got.value("number") is None and "disagree" in got.fields["number"].why
    title = got.value("title") or ""
    assert "0000" not in title and "TQ" not in title and "CFC" not in title
    assert "seal flush" in title


@pytest.mark.parametrize("name", ["TQ-000028 10000-ABCDE-XYZ-TQ-00028 seal.pdf", "TQ 28 - 10000-ABCDE-XYZ-TQ-00028.pdf"])
def test_a_label_that_agrees_with_the_code_compared_as_integers(name):
    assert R.read(name, "").value("number") == "10000-ABCDE-XYZ-TQ-00028"


def test_a_sheet_titles_discipline_is_never_taken():
    assert R.read("sheet.pdf", "MECHANICAL DATASHEET\nInstrument transmitter\n").value("discipline") is None
    assert R.read("sheet.pdf", "Discipline: Instrumentation\n").value("discipline") == "Instrumentation"


def test_an_epc_number_whose_code_is_tq_or_iq_is_never_cut_as_a_label():
    for code in ("TQ", "IQ"):
        name = f"999999X-1234-{code}-0001-0001-001 Rev 02 Alpha layout.pdf"
        got = R.read(name, "")
        assert got.value("number") == f"999999X-1234-{code}-0001-0001-001"
        assert got.value("title") == "Alpha layout"
        assert got.value("revision") == "02"


def test_a_label_word_beside_a_correspondence_number_blanks_it_on_purpose():
    # conservative and deliberate: "IQ 3" may be an area, but it reads as a label that disagrees with the code, so the number is
    # left blank (never a wrong value); a change to this is a decision, not an accident
    got = R.read("10000-ABCDE-XYZ-TQ-00028 Area IQ 3 layout.pdf", "")
    assert got.value("number") is None and "disagree" in got.fields["number"].why
