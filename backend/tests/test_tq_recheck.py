"""The independent re-check of 28 Dec 2026 (S1, S2, S8, T10). Invented papers only; no model."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import pytest

from app import db, library_reader
from app import technical_query_cost as C
from app import technical_query_direct as D
from tests.test_tq_direct import _doc, said
from tests.test_tq_g_feature_off import storage  # noqa: F401
from tests.test_wp009_tq_agent import library  # noqa: F401

PAGE = ("The non-\nreturn valve. The pres-\nsure is 12 bar. Temper\u00adature 40\u00a0\u00b0C. Gap \u2265 50 mm. A size of 50 \u2013 60 mm. H\u2082S area. 5\u00d710. "
        "di\ufb00erent \ufb02ange. 3/4\u2033 pipe.")  # fmt: skip


@pytest.mark.parametrize("words", ["non-return", "nonreturn", "pressure", "the pressure is 12 bar", "Temperature", "40 \u00b0C", "40\u00b0C", ">= 50 mm", "50-60 mm", "H2S", "5x10", "different flange", '3/4"'])
def test_s1_a_word_is_found_however_the_page_breaks_it(library, words):
    _doc("dash", "INV-SPEC-300.pdf", PAGE + " A row of 70-\n80 mm.", role="CONTRACT_DOCUMENT")
    assert said(library_reader.Reader({"dash"}).call("find_words", {"words": words})).startswith("1 page(s)")


@pytest.mark.parametrize("words", ["pressures", "50-70 mm", "7080 mm", "40 \u00b0F", "100% sure", "under_line"])
def test_s1_what_is_not_there_is_not_found_and_the_next_step_is_said(library, words):
    _doc("dash", "INV-SPEC-300.pdf", PAGE + " A row of 70-\n80 mm.", role="CONTRACT_DOCUMENT")
    found = said(library_reader.Reader({"dash"}).call("find_words", {"words": words}))
    assert found.startswith("0 page(s)") and library_reader.OTHER_WORDS in found


def test_s2_a_search_for_a_paper_names_those_that_were_not_read_in(library):
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status = 'failed' WHERE id = 'std'")
        conn.execute("INSERT OR REPLACE INTO document_classification (document_id, document_role, suggested_by) VALUES ('std', 'COMPANY_STANDARD', 'x')")
    found = said(library_reader.Reader({"spec", "std"}).call("find_documents", {"words": "INV-STD-200"}))
    assert found.startswith("No document has these words") and "1 held paper(s) could not be searched" in found


@pytest.mark.parametrize("text", ["No clause of the contract requires this test.", "Annex Q is not held.", "The specification gives no value for the gap.", "The contract does not require it.", "Nothing in the contract asks for this."])
def test_s2_other_words_for_not_found(text):
    assert D._not_found(text)


def test_s8_a_figure_with_another_unit_is_no_proof():
    pages = "The gap is 48 mm. The wall is 12 mm thick. Pressure in bar: 16"
    assert D.lone_numbers("It is 48 bar.", pages) == ["48 bar"] and D.lone_numbers("It is 4.8 cm and 16 bar.", pages) == D.lone_numbers("It is 48 mm.", pages) == []


@pytest.mark.parametrize("text", ["The work is part of the lump sum.", "COMPANY refunds the difference.", "CONTRACTOR is given two more weeks.", "Neither money nor time is due.", "CONTRACTOR gets an extra month.",
                                  "The bill goes to CONTRACTOR.", "COMPANY takes over the difference in price.", "This does not entitle CONTRACTOR to a variation.", "CONTRACTOR meets this from its own budget."])  # fmt: skip
def test_t10_more_ways_to_decide_cost_or_time(text):
    assert C.states(text)


def test_t10_the_list_of_decisions_stands_beside_the_words():
    assert C.asked_of("Who bears the cost?") and C.asked_of("Is extra time due?") and not C.asked_of("Which cost breakdown applies to the pump?") and not C.asked_of("How long is the test time?")
    assert C.leaves_open("This reply does not decide cost or time.") and not C.leaves_open("The pump stays.")
