"""A "to be checked" label only where there is something to check (label count of 23 Dec 2026: 125 of 146 were false), and still there where there is.
Invented papers, numbers and words only."""

from __future__ import annotations

import pytest

from app import answer, answer_structure as AS, db
from app import technical_query_reply_format as F
from app import technical_query_source_fit as SF
from tests.test_tq_g_feature_off import storage  # noqa: F401 - storage: the autouse database fixture

QUESTION = "The invented list ZQ-LIST-2002X asks for a lid of ABC-12 at 60 mm and 60 \u00b0C. TQ-5 was sent before. Is it accepted?"
PASSAGE = "7.2 The CONTRACTOR shall submit the invented plan within 14 days and keep the lid at 95 mm."


@pytest.fixture(autouse=True)
def paper(storage):  # noqa: F811 - after the database fixture
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES ('d1','plan.pdf',?,1,'plan.pdf','ready','x')", ("a" * 64,))
        text = "Invented works ZQ-SOW-0001X rev 4, DN-300\n" + PASSAGE + "\nThe cover is 77 mm."
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('d1',3,?,?,0)", (text, len(text)))


def checked(text: str) -> str:
    rows = [{"text": PASSAGE, "document_id": "d1", "page_start": 3, "page_end": 3}]
    return answer.verify_claims(text, rows, question=QUESTION, label_failed=True)[0]


@pytest.mark.parametrize("line", [
    '- Scope ZQ-SOW-0001X, section 7.2 [S1 "shall submit the invented plan"].',
    'Update list ZQ-LIST-2002X and submit it again [S1 "shall submit the invented plan"].',
    "Item 1 \u2013 not yet confirmed.",
    "Items 1 to 3 \u2013 not yet confirmed.",
    "**Basis**\n- CONTRACT (no clause decided in this reply)",
    "**Basis**\n- The CONTRACT",
    "ABC-12 is not yet approved.",
    "**Information required from CONTRACTOR**\n1. Give the grade of ABC-12 at 60 \u00b0C.",
    'The lid is kept at 95 mm [S1 "keep the lid at 95 mm"].\nNumbers compared: 60 mm (proposed) against 95 mm (contract); difference 35 mm.',
])  # fmt: skip
def test_what_claims_nothing_or_is_proven_carries_no_label(line):
    assert "to be checked" not in checked(line)


@pytest.mark.parametrize("line", [
    'Scope ZQ-SOW-0001X asks for a lid at 96 mm [S1 "shall submit the invented plan"].',  # the right paper, a wrong value
    'Scope ZQ-SOW-0001X asks for a cover of 77 mm [S1 "shall submit the invented plan"].',  # on the page, not in the passage
    'The lid is kept at 60 mm [S1 "shall submit the invented plan"].',  # the contractor's value as the contract's
    'The pipe is DN-300 [S1 "shall submit the invented plan"].',
    'Scope ZQ-SOW-0002X asks for it [S1 "shall submit the invented plan"].',
    "Item 1 \u2013 not yet confirmed, as the limit is 40 mm.",
    "The 40 mm lid is not yet approved.",
    "Not accepted because the plan is not yet confirmed.",
    "**Information required from CONTRACTOR**\n1. The grade is ABC-12 at 60 \u00b0C.",
    "Give the grade of ABC-12 at 60 \u00b0C.",
    "**Information required from CONTRACTOR**\n1. Give the grade.\n\n**Resolution / instruction**\nSubmit ABC-12 at 60 \u00b0C.",
    "The substitution is accepted, the plan is not yet approved.",
    "COMPANY accepts the substitution and the plan is not yet approved.",
    "The proposal is rejected; the vendor is not yet approved.",
    "CONTRACTOR may proceed with fabrication, the drawing is not yet approved.",
    "ABC-400 applies and the plan is not yet approved.",
    *(f"**Information required from CONTRACTOR**\n1. {line}" for line in (
        "Confirm that COMPANY accepts the lid at 60 mm.", "Confirm the 60 mm lid, which COMPANY has accepted.", "Submit the plan within 7 days at CONTRACTOR cost.",
        "Update the lid to 40 mm.", "Revise the lid to 40 mm as ABC-400 requires.", "Provide the lid at 40 mm because the contract limit is 40 mm.",
        "Confirm that the lid is 40 mm, as required by 7.9.")),
    *(f"**Information required from CONTRACTOR**\n1. {line}" for line in (
        "State the reason for 60 mm against the contract value of 40 mm.", "Submit a revised drawing with the lid at the contract value of 40 mm.",
        "Submit revised calculation showing 40 mm lid per ABC-400.", "Provide the plan, COMPANY allows 60 mm.", "Provide the lid at 40 mm.", "Provide the lid at 60 bar.",
        "Submit hardness test results to NACE MR0175.", "Submit the calculation in line with ASME B31.3.", "Provide material certificates of ASTM A350 LF2.",
        "Submit the revised ABC-12 plan prior to fabrication.", "Submit the ABC-12 plan immediately.", "Submit the ABC-12 plan without additional payment.")),
    *(f'{line} [S1 "submit the invented plan within 14 days"].' for line in (
        "According to ZQ-LIST-2002X, the plan is due within 14 days", "The plan is due within 14 days per clause 5.2 of ZQ-LIST-2002X",
        "ZQ-LIST-2002X Rev 2 requires the plan within 14 days", "ZQ-LIST-2002X: the plan is due within 14 days", "Submit the plan as in ZQ-LIST-2002X within 14 days",
        "The response to TQ-5 accepted the substitution and the plan is due within 14 days", "As per the response to TQ-5, the plan is due within 14 days",
        "CONTRACTOR is not required to update ZQ-LIST-2002X", "COMPANY will correct ZQ-LIST-2002X", "Submit the plan following ZQ-LIST-2002X",
        "Update list ZQ-LIST-2002X and submit it within two weeks", "Update list ZQ-LIST-2002X and submit it at CONTRACTOR cost",
        "Update list ZQ-LIST-2002X as ZQ-LIST-2002X requires within 14 days")),
    *(f'Update list ZQ-LIST-2002X {line}' for line in (
        'and submit it [S1 "submit the invented plan"] at CONTRACTOR cost.', 'and submit it [S1 "submit the invented plan"] within 14 days.',
        '[S1 "submit the invented plan"] at CONTRACTOR cost.', '[S1 "submit the invented plan"] within 14 days.')),
    "Item 2: ABC-12 rejected \u2013 not yet confirmed.",
    'The lid is kept at 95 mm [S1 "keep the lid at 95 mm"].\nNumbers compared: 60 mm (value the contract sets for CONTRACTOR) against 95 mm (contract); difference 35 mm.',
    "**Information required from CONTRACTOR**\n1. Give the grade.\n\n**Resolution**: Submit ABC-12 at 60 \u00b0C.",
    "**Information required from CONTRACTOR**\n1. Give the grade.\nCOMPANY position\nSubmit ABC-12 at 60 \u00b0C.",
    'The lid is kept at 95 mm [S1 "keep the lid at 95 mm"].\nNumbers compared: 60 mm (proposed) against 95 mm (contract); difference 35 mm, so the proposal is acceptable.',
    'The lid is kept at 95 mm [S1 "keep the lid at 95 mm"].\nNumbers compared: 95 mm (proposed) against 60 mm (contract); difference 35 mm.',
    'ZQ-LIST-2002X requires the plan within 14 days [S1 "submit the invented plan within 14 days"].',
    'The plan is due within 14 days as required by ZQ-LIST-2002X [S1 "submit the invented plan within 14 days"].',
    "Numbers compared: 60 mm (proposed) against 95 mm (contract); difference 35 mm.",  # no sentence above proves either
    'The lid is kept at 95 mm [S1 "keep the lid at 95 mm"].\nNumbers compared: 61 mm (proposed) against 95 mm (contract); difference 34 mm.',
])  # fmt: skip
def test_what_is_to_be_checked_keeps_its_label(line):
    assert "to be checked" in checked(line)


def test_a_page_that_cannot_be_read_proves_no_name(monkeypatch):
    monkeypatch.setattr(db, "connect", lambda: (_ for _ in ()).throw(RuntimeError("invented")))
    assert AS.names_printed([{"document_id": "d1", "page_start": 3}]) == ""


def test_a_point_left_open_is_not_asked_of_its_source():
    assert SF._claims_nothing("- Item 2 \u2013 not yet confirmed [S1].") and not SF._claims_nothing("The lid is confirmed [S1].")


def test_one_source_is_named_once_in_the_basis_with_every_mark():
    one, two = 'Invented schedule, clause 5 [S3 "first words here"].', 'Invented schedule, clause 5 [S3 "second words here"].'
    assert F._each_once([one, two, one, "Invented plan [S1]"]) == ['Invented schedule, clause 5 [S3 "first words here"] [S3 "second words here"].', "Invented plan [S1]"]


@pytest.mark.parametrize("line", ["**Basis**\n- CONTRACT ZQ-SOW-0001X (no clause decided in this reply)", "**Basis**\n- The CONTRACT, clause 99.9",
                                  "**Basis**\n- CONTRACT (no objection, COMPANY accepts the proposal)", "**Basis**\n- CONTRACT (no cost impact, CONTRACTOR accepts all)",
                                  "**Company evaluation**\n- CONTRACT requires 80 mm."])  # fmt: skip
def test_a_basis_line_that_names_a_paper_or_a_clause_is_still_checked(line):
    assert "to be checked" in checked(line)
