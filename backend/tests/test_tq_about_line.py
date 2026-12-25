"""A query whose subject is only a number or a file name says what it asks (owner, 22 Dec 2026: easy to read). Invented values only."""

from __future__ import annotations

import pytest

from app import technical_query_about as about


@pytest.mark.parametrize(("subject", "bare"), [
    ("90000-ABC-XYZ-TQ-22 - TQ TQ-00022 - 90000-ABC-XYZ-TQ-00022.pdf", True), ("90000-ABC-XYZ-CFC-00016.docx", True), ("Fw: TQ 12", True), ("", True),
    ("90000_ABC_TQ_00012.pdf", True), ("IQ-A-3", True), ("4500 psi relief valve TQ-00012", False), ("12345 Cooling Water Pump TQ-12", False),
    ("600 class valve TQ-3", False), ("90000-HOT-OIL-PUMP-TQ-00080.pdf", False), ("HOT-OIL-PUMP-TQ-00080.pdf", False), ("Propane tie-in clarifications", False), ("TQ-00012 - Invented_Datasheet_Rev2.pdf", False),
])
def test_only_a_number(subject, bare):
    assert about.only_a_number(subject) is bare


@pytest.mark.parametrize(("question", "line"), [
    ("About TQ-00022 - 90000-ABC-TQ-00022.pdf, the contractor asks for the following:\n1. CONTRACTOR kindly asks to COMPANY to clarify the final requirement.",
     "Clarify the final requirement"),
    ("The coating rule calls for zinc. It is severe.\n\nContractor kindly requests Company to review and approve the invented primer.",
     "Review and approve the invented primer"),
    ("The contractor asks for the following:\n1. Please confirm that boxes are included.\n2. Another point.", "Confirm that boxes are included"),
    ("The contractor asks for the following:\n1. Submit the revised drawing.", "Submit the revised drawing"), ("Please, confirm the size.", "Confirm the size"),
    ("Relief valve rating\n\n1. Please confirm the size.", "Confirm the size"), ("Relief valve rating\n1. Please confirm the size.", "Confirm the size"),
    ("", None), (None, None),
])
def test_the_line_is_the_request_in_its_own_words(question, line):
    assert about.of_question(question) == line


@pytest.mark.parametrize(("question", "line"), [
    ("Prepared by: A. Example | | Date", None), ("Originator: A. Example", None), ("Valve list | | A. Example", None),
    ("1. Attention: A. Example\n2. Please confirm the lid colour.", "Confirm the lid colour"),
    ("Please confirm the drawing approved by COMPANY still applies.", "Confirm the drawing approved by COMPANY still applies"),
    ("ITEM TYPE AREA REF", None), ("Drawing / Rev / Date", None), ("Confirm: 1", None), ("Please confirm item 2.", None),
    ("Docusign Envelope ID: 1A2B3C4D-0000-4E5F-8A9B-00112233AABB", None), ("DocuSign Envelope ID", None),
    ("DocuSign Envelope ID: 1A2B3C4D-0000-4E5F-8A9B-00112233AABB\nPlease confirm the lid colour.", "Confirm the lid colour"),
    ("1. ITEM TYPE AREA REF\n2. Please confirm the lid colour.", "Confirm the lid colour"),
    ("ITEM TYPE AREA REF\n\nThe lid is round. Please confirm the lid colour.", "Confirm the lid colour"),
    ("CONFIRM THE LID COLOUR", "CONFIRM THE LID COLOUR"), ("COOLING WATER PUMP SEAL", "COOLING WATER PUMP SEAL"), ("Confirm 2 lids are enough", "Confirm 2 lids are enough"),
    ("CONFIRM EQUIPMENT TYPE", "CONFIRM EQUIPMENT TYPE"), ("Equipment type", "Equipment type"),
])
def test_column_heads_a_signature_stamp_and_a_bare_instruction_are_no_title(question, line):
    assert about.of_question(question) == line


def test_the_next_wording_held_is_used_else_the_number_stands_alone():
    row = {"id": "q", "subject": "TQ-00012", "proposed_question": "ITEM TYPE AREA REF"}
    assert about.line({**row, "extracted_question": "Please confirm the lid colour."}) == "Confirm the lid colour"
    assert about.line(row) is None


def test_a_long_request_is_cut_at_a_word_with_a_visible_mark():
    said = about.of_question("Please confirm " + "invented words " * 40)
    assert said.endswith(" \u2026") and len(said) <= about.MAX_CHARS + 2


def test_a_query_with_its_own_subject_gets_no_line():
    row = {"id": "q", "proposed_question": "Please confirm the invented rating."}
    assert about.line({**row, "subject": "Invented pump rating"}) is None
    assert about.line({**row, "subject": "TQ-00012", "title_short": "Invented rating"}) is None
    file_name = "TQ-00012 - 90000-ABC-XYZ-TQ-00012.pdf"  # the live list: the short title is the file's own name
    assert about.line({**row, "subject": f"90000-ABC-XYZ-TQ-12 - TQ {file_name}", "title_short": file_name}) == "Confirm the invented rating"
    assert about.line({**row, "subject": "TQ-00012", "edited_question": "Please confirm the new wording."}) == "Confirm the new wording"
    assert about.line({**row, "subject": "TQ-00012"}) == "Confirm the invented rating"


def test_the_list_gives_no_line_from_an_attachment_the_person_may_not_read(monkeypatch):
    from contextlib import nullcontext

    import app.db as db

    class Conn:
        def execute(self, _sql):
            return self

        def fetchall(self):
            return [{"query_id": "a", "document_id": "doc_open"}, {"query_id": "b", "document_id": "doc_closed"}]

    monkeypatch.setattr(db, "connect", lambda: nullcontext(Conn()))
    rows = [{"id": n, "subject": "TQ-1", "proposed_question": "Please confirm the invented rating."} for n in "abc"]
    assert set(about.lines(rows, frozenset({"doc_open"}))) == {"a", "c"}
    assert set(about.lines(rows, None)) == {"a", "b", "c"}


@pytest.mark.parametrize(("question", "title"), [
    ("About Pump-seal-size-for-water, the contractor asks for the following:\n1. Please confirm our understanding.", "Pump seal size for water"),
    ("About Lid colour, round tank, the contractor asks for the following:\n1. Confirm.", "Lid colour, round tank"),
    ("About TQ-00012 - 90000-ABC-TQ-00012.pdf, the contractor asks for the following:\n1. Please confirm the lid colour.", "Confirm the lid colour"),
    ("About 90000-ABC-XYZ-PKG-3-TQ-00012, the contractor asks for the following:\n1. Please confirm the lid colour.", "Confirm the lid colour"),
    ("The contractor asks if the lid can be moved.", "The contractor asks if the lid can be moved"),
    ("Please confirm the rating in 90000-DS-0002 Page 2 of 5 is correct.", "Confirm the rating in 90000-DS-0002 Page 2 of 5 is correct"),
    ("XX001YY24 LID-FORM-02-Tmp03_REV01 Page 2 of 2 Company General Use CONTRACTOR kindly requests COMPANY\u2019s approval of the lid.", "Approval of the lid"),
    ("COMPANY is therefore requested to confirm the lid colour.", "Confirm the lid colour"),
    ("Consultant requests confirmation of the lid colour.", "Confirmation of the lid colour"),
    ("COMPANY to confirm the lid colour.", "Confirm the lid colour"), ("1. 1. Confirmation of the lid colour.\n2. 2. The seal.", "Confirmation of the lid colour"),
    ("The company standard names a lid colour. Is it held?", "Is it held?"),
])
def test_the_forms_own_title_stands_before_its_request(question, title):
    assert about.line({"id": "q", "subject": "TQ-00012", "proposed_question": question}) == title


def test_a_subject_that_is_only_the_projects_code_is_no_title():
    row = {"id": "q", "subject": "FW: 90000-ABC-XYZ-PKG-3-CFC-00008", "proposed_question": "Please confirm the lid colour."}
    assert about.line(row) == "Confirm the lid colour"
    assert about.line({**row, "subject": "TQ-00012 - 600 class valve"}) is None


@pytest.mark.parametrize("name", ("Technical query", "Conflict Finding Clarification form", "New TQ from the contractor", "Request for information 12"))
def test_the_name_of_the_form_itself_is_no_title(name):
    asked = f"About {name}, the contractor asks for the following: What is the minimum coating thickness for the tank?"
    assert "coating thickness" in about.line({"subject": "TQ-00012", "proposed_question": asked})
