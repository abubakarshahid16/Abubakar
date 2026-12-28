"""The independent re-check of 28 Dec 2026 (S1, S2, S8, T10). Invented papers only; no model."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json

import pytest

from app import db, library_reader
from app import technical_query_auto
from app import technical_query_cost as C
from app import technical_query_direct as D
from app import technical_query_second_reader as R
from tests.test_tq_direct import _doc, said
from tests.test_tq_g_feature_off import storage  # noqa: F401
from tests.test_wp009_tq_agent import library  # noqa: F401
from tests.test_tq_second_reader import choice, draft, full, held, notes_of, on, point, sessions  # noqa: F401

PAGE = ("The non-\nreturn valve. The pres-\nsure is 12 bar. Temper\u00adature 40\u00a0\u00b0C. Gap \u2265 50 mm. A size of 50 \u2013 60 mm. H\u2082S area. 5\u00d710. "
        "di\ufb00erent \ufb02ange. 3/4\u2033 pipe. Load 2,500 kg.")  # fmt: skip


@pytest.mark.parametrize("words", ["non-return", "nonreturn", "pressure", "the pressure is 12 bar", "Temperature", "40 \u00b0C", "40\u00b0C", ">= 50 mm", "50-60 mm", "H2S", "5x10", "2500 kg", "2,500 kg", "different flange", '3/4"'])
def test_s1_a_word_is_found_however_the_page_breaks_it(library, words):
    _doc("dash", "INV-SPEC-300.pdf", PAGE + " A row of 70-\n80 mm.", role="CONTRACT_DOCUMENT")
    assert said(library_reader.Reader({"dash"}).call("find_words", {"words": words})).startswith("1 page(s)")


@pytest.mark.parametrize("words", ["pressures", "50-70 mm", "7080 mm", "3500 kg", "40 \u00b0F", "100% sure", "under_line"])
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


@pytest.mark.parametrize("text", ["The letter gives no date for this standard.", "The CFC does not ask for a drawing; the contract applies.", "CONTRACTOR has no objection under the contract.", "The drawing is attached and the reply does not address the pump.",
                                  "The contract applies and it does not matter which pump is used."])  # fmt: skip
def test_s2_what_the_letter_or_the_query_does_not_say_is_no_search(text):
    assert not D._not_found(text)


def test_s8_the_word_in_before_a_clause_is_no_inch():
    assert D.lone_numbers("The gap is 48 in clause 7.1 and 48 in Table 3.", "Clause 7.1: the gap is 48 mm.") == []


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


#: Ways to say it that no list of words was made for (the second look of the re-check): the list of decisions says that the letter settles cost or time.
UNHEARD = ["CONTRACTOR has a further 14 days.", "COMPANY funds the extra pump.", "The change is free to COMPANY.", "CONTRACTOR has already been paid for this.", "The date of handover is put back by a week.",
           "This falls inside the agreed price.", "CONTRACTOR recovers nothing for it.", "COMPANY accepts the claim.", "The expense lies with the vendor of CONTRACTOR.", "The deadline is relaxed.", "No money changes hands.",
           "The milestone stays in place.", "COMPANY grants relief for the late start.", "CONTRACTOR may invoice the work."]  # fmt: skip
COST = {"id": "D2", "question": "What follows for CONTRACTOR?", "governs": "INV-SPEC-100, page 1", "used": 1, "why": "x", "asked": "yes", "readings": [{"says": "as written", "asks": "same"}]}


def with_line(line, *decisions):
    return full(choice(), *decisions, evaluation=f"Plan 53B is required for hazardous service [S1]. {line}")


@pytest.mark.parametrize("line", UNHEARD)
def test_t10_a_decision_on_cost_or_time_holds_however_the_letter_says_it(library, on, line):
    made = draft(*library, sessions(with_line(line, {**COST, "cost_or_time": "yes"}), "[]"))
    said_on = any(D.COST_UNSEEN in x for x in notes_of(made))
    assert line in made["result"]["answer"] and said_on is not C.states(line)
    assert held(made) if said_on else any("cost or schedule" in x or "cost or time" in x for x in technical_query_auto.approval_reasons(made["result"] | {"model": "m"}))


@pytest.mark.parametrize("line", UNHEARD[4:7])
def test_t10_a_second_letter_that_decides_it_is_seen_too(library, on, line):
    made = draft(*library, sessions(full(choice(used=2)), json.dumps([point()]), with_line(line, {**COST, "cost_or_time": "yes"})))
    assert sum(D.COST_UNSEEN in x for x in notes_of(made)) == (0 if C.states(line) else 1)


def test_t10_nothing_is_said_where_the_list_leaves_it_open(library, on):
    made = draft(*library, sessions(with_line("The pump stays.", {**COST, "cost_or_time": "no"}), "[]"))
    assert not any(D.COST_UNSEEN in x for x in notes_of(made))


def test_s2_the_engineer_always_sees_that_a_held_paper_was_not_read(library, on):
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status = 'failed' WHERE id = 'std'")
    made = draft(*library, sessions(full(choice()), "[]"))
    assert any("held paper(s) could not be read or handed" in x for x in made["unresolved"])


@pytest.mark.parametrize("text", ["The extra work is for CONTRACTOR to bear 50 % and for COMPANY to bear 50 % [S1].", "The rest is for COMPANY to bear 5,000 USD at most.", "The bill is for CONTRACTOR.", "COMPANY deducts the amount.", "It is for CONTRACTOR to bear 200 man-hours of the rework.", "The rework is for COMPANY to bear 1.5 mln USD.", "It is for CONTRACTOR to bear 3 m EUR.", "The rework is for COMPANY to bear 2 mn USD.", "It is for CONTRACTOR to bear 12 tons of replacement steel.", "The bill is on COMPANY.", "CONTRACTOR is not entitled to any time."])
def test_t10_a_share_or_a_sum_is_a_position(text):
    assert C.states(text)


@pytest.mark.parametrize("text", ["CONTRACTOR deducts the corrosion allowance of the vessel.", "CONTRACTOR shall credit the measured flow to train A.", "The bill is attached.", "COMPANY gives two more days of endurance test.", "CONTRACTOR is entitled to submit the drawing at any time.", "The invoice is on hold.", "The contract does not entitle CONTRACTOR to use another vendor."])  # fmt: skip
def test_t10_a_flow_and_a_test_are_none(text):
    assert not C.states(text)


@pytest.mark.parametrize("question", ["Who bears the cost?", "What nitrogen charge does the accumulator need?"])
def test_t10_a_clear_no_of_the_list_wins_over_the_words_of_its_question(question):
    entry = {**COST, "question": question}
    assert R.settles_cost([entry]) and not R.settles_cost([{**entry, "cost_or_time": "no"}]) and R.settles_cost([{**entry, "cost_or_time": "yes"}])


def test_s2_an_unread_paper_is_counted_and_never_named_in_a_stored_reply(library, on):
    with db.connect() as conn:
        name = conn.execute("SELECT filename FROM documents WHERE id = 'std'").fetchone()[0]
        conn.execute("UPDATE documents SET status = 'failed' WHERE id = 'std'")
    for more in ("", " The value was not found in the contract."):
        made = draft(*library, sessions(with_line(more), "[]"))
        assert "held paper(s) could not be read" in json.dumps(made) and name.rsplit(".", 1)[0] not in json.dumps([made["result"], made["unresolved"]])


def test_s1_a_figure_above_the_line_is_no_plain_figure_and_a_paper_number_keeps_its_dash(library):
    _doc("dash", "INV-SPEC-300.pdf", "A flow of 10\u00b2 units. Pump P-\nA-100. The cross-\nsection is 5,000 mm wide.", role="CONTRACT_DOCUMENT")
    found = [said(library_reader.Reader({"dash"}).call("find_words", {"words": w}))[:1] for w in ("102", "PA-100", "cross-section is 5000 mm")]
    assert found == ["0", "0", "1"]


@pytest.mark.parametrize(("cell", "quote"), [("6\u2033 drain valve of the pump", '6" drain valve of the pump'), ("6'' drain valve of the pump", '6" drain valve of the pump'), ('Status "Approved" for the invented pump', "Status Approved for the invented pump"),
                                              ('Marked "Class 300" on the body', "Marked 'Class 300' on the body"), ('The "NPS 24" pipe of the pump', "The NPS 24 pipe of the pump")])  # fmt: skip
def test_a_table_quote_with_another_sign_for_the_inch_is_found(cell, quote):
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pages (document_id, page_no, tables_json)")
    conn.execute("INSERT INTO pages VALUES ('d', 1, ?)", (json.dumps([[[cell]]]),))
    assert D.in_table(conn, quote, "d", 1)


def test_s1_the_second_look_goes_on_where_it_stopped(library):
    _doc("dash", "INV-SPEC-300.pdf", "The \ufb01re water main.", role="CONTRACT_DOCUMENT")
    r = library_reader.Reader({"dash"})
    assert said(r.call("find_words", {"words": "fire water main", "skip": 1})).startswith("1 page(s) have these words, none after number 1.")


def test_s8_two_ways_to_write_a_noise_level():
    assert D.lone_numbers("The level is 85 dBA.", "Noise: 85 dB(A)") == D.lone_numbers("The level is 85 dB(A).", "Noise: 85 dBA") == []


@pytest.mark.parametrize(("page", "wrong"), [("48 mm", "48 m"), ("48 mm", "48 cm"), ("12 bar", "12 kPa"), ("12 bar", "12 MPa"), ("20 kg", "20 t")])
def test_s8_a_wrong_unit_of_the_same_family_is_named(page, wrong):
    assert D.lone_numbers(f"It is {wrong}.", f"The value is {page}.") == [wrong] and D.lone_numbers(f"It is {page}.", f"The value is {page}.") == []


@pytest.mark.parametrize(("page", "same"), [("48 mm", "0.048 m"), ("12 bar", "1.2 MPa"), ("12 bar", "1200 kPa")])
def test_s8_the_same_value_in_another_unit_is_quiet(page, same):
    assert D.lone_numbers(f"It is {same}.", f"The value is {page}.") == []


def test_t10_leaving_one_thing_open_does_not_answer_a_yes_of_the_list(library, on):
    made = draft(*library, sessions(with_line("CONTRACTOR meets the outlay itself. This reply does not decide the schedule.", {**COST, "cost_or_time": "yes"}), "[]"))
    assert any(D.COST_UNSEEN in x for x in notes_of(made)) and held(made)
    asked = {**COST, "question": "Who bears the cost?"}
    assert D._cost_unseen([asked], with_line("This reply does not decide cost or time.", asked)) == []
