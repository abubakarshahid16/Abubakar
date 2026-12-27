"""Where a contractor's form speaks of money, time or scope (`technical_query_money`). Invented forms."""

from __future__ import annotations

import json

import pytest

from app import technical_query_money


def row(n, text, *more):
    return {"id": f"q{n}", "ref_key": f"ABC-TQ-{n}", "attachment_context": json.dumps([{"filename": "form.pdf", "page": 1, "text": f"TQ No: ABC-TQ-{n:04}\n{text}"}, *more])}


FOOT = "Note 1: a query is no change order and gives no extra cost."


def test_the_contractors_words_are_found_across_lines_and_printed_ones_are_not():
    rows = [row(1, f"The widget is blue.\nThe header must be larger. Change with Cost\nImpact.\n{FOOT}"), row(2, f"Impact due to the new widget list is to be agreed.\n{FOOT}"),
            row(3, f"This wall is understood to be outside the scope of the package.\n{FOOT}"), row(4, f"The impact of the jet on the plate is small. A time delay of 5 s is set.\n{FOOT}")]  # fmt: skip
    found, begun = technical_query_money.spoken(rows)
    assert set(found) == {"q1", "q2", "q3"}
    assert "Change with Cost Impact" in found["q1"] and "extra cost" not in found["q1"] and "outside the scope of the package" in found["q3"] and not begun


def test_the_forms_boxes_and_its_note_are_no_contractors_words():
    printed = "SCHEDULE IMPACT\nYes\nNo\nN/A\nCOST IMPACT: Yes No N/A\nPrepared by Note: If this TQ results in schedule/cost impact, a Change Order is agreed by the parties to the contract."
    assert technical_query_money.spoken([row(1, printed), row(2, "SCHEDULE IMPACT Yes COST IMPACT Yes 5. Description of the query")])[0] == {}
    found, _begun = technical_query_money.spoken([row(1, f"This is a Change with Cost Impact for us.\n{printed}")])
    assert "Change with Cost Impact for us." in found["q1"] and "Yes" not in found["q1"]


@pytest.mark.parametrize("claim", ("If this TQ is not answered by 5 January, it will delay the project and cause extra cost.", "Kindly note if this query remains open, further delay to the project is expected.",
                                   "COST IMPACT: Yes, USD 50,000 for the pipe.", "Note: If this TQ results in schedule/cost impact, a note follows\nThe header is outside the scope of the package."))  # fmt: skip
def test_a_claim_beside_the_forms_print_stays(claim):
    assert technical_query_money.spoken([row(1, claim)])[0]["q1"]


def test_companys_words_are_never_given():
    text = "CONTRACTOR QUERY\nPlease confirm the widget.\nCOMPANY EVALUATION OF THE CONFLICT FINDING CLARIFICATION\nCOMPANY sees no cost impact.\nCOMPANY RESOLUTION/INSTRUCTION TO PROCEED ACCORDING TO EVALUATION\nProceed without extension of time."
    assert technical_query_money.spoken([row(1, text)]) == ({}, {"q1"})


@pytest.mark.parametrize("name,text", (
    ("letter.pdf", "From: COMPANY\nTo: CONTRACTOR\nCOMPANY accepts the additional cost of the larger header."),
    ("form.pdf", "8.1 A Change Order is needed for any extension of time."),  # a piece of a contract behind the form
    ("earlier.pdf", "TQ No: ABC-TQ-0077\nCONTRACTOR QUERY\nPlease confirm the pump?\nCOMPANY EVALUATION OF THE CONFLICT FINDING CLARIFICATION\nThe pump is outside the scope and COMPANY accepts the additional cost."),
))  # fmt: skip
def test_what_was_sent_along_is_not_the_contractors_word(name, text):
    own = "Please confirm the header, it is an extra cost."
    found, begun = technical_query_money.spoken([row(1, own, {"filename": name, "page": 2, "text": text})])
    assert found == {"q1": f"TQ No: ABC-TQ-0001 {own}"} and not begun


def test_an_enclosure_named_with_the_number_is_no_form():
    pages = [{"filename": "form.pdf", "page": 1, "text": "TO No. A8C-T0-OOO1\nPlease confirm the header?"}, {"filename": "ABC-TQ-0001 Attachment 1.pdf", "page": 1, "text": "From: COMPANY\nCOMPANY accepts the additional cost of it."}]
    assert technical_query_money.spoken([{"id": "q1", "ref_key": "ABC-TQ-1", "attachment_context": json.dumps(pages)}]) == ({}, set())


def test_at_most_three_places_and_a_broken_record_is_no_fault():
    many = " ".join(f"Point {n} asks for an extension of time because the widget number {n} came late and the rest of this sentence is only here to make it long enough to stand by itself, as it would on a real form of a contractor." for n in "abcde")
    found, _begun = technical_query_money.spoken([row(1, many), {"id": "q2", "ref_key": None, "attachment_context": "not json"}, {"id": "q3", "ref_key": "TQ-3", "attachment_context": None}])
    assert technical_query_money.spoken([row(1, "." * 200 + "Extension of time is requested?")])[0]["q1"].startswith("Extension of time")
    assert set(found) == {"q1"} and found["q1"].count("extension of time") == 3
