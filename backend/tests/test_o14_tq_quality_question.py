"""THE QUESTION OF A TQ / CFC, read from ALL pages of its form (independent live read of 22 Dec 2026: in 5 of 12 replies the extracted
question lost its substance: the real ask on page 2 never extracted, a hollow "please approve the above proposal" kept as the whole
question, three items listed twice as six). Code only; the model's list is given. Invented forms only."""

from __future__ import annotations

import time

from app import technical_queries as tq
from app import technical_query_questions as Q

PAGE_1 = """INVENTED TECHNICAL QUERY FORM
Invented project
Invented form number

Question
CONTRACTOR proposes the following for the invented vessel:
1. The invented vessel nozzle loads are taken from the invented table.
2. The invented vessel shell thickness is checked for the invented wind case."""

PAGE_2 = """3. Which minimum design metal temperature shall apply to the invented vessel shell?

Answer
"""


def _ctx(*pages: str) -> list[dict]:
    return [{"filename": "invented-form.pdf", "page": n, "text": t} for n, t in enumerate(pages, 1)]


def test_the_real_ask_on_page_2_is_part_of_the_question(monkeypatch):
    # the model lists only what page 1 shows; the request section runs onto page 2 and its item 3 is the real ask
    monkeypatch.setattr(Q, "_ask", lambda text: ["The invented vessel nozzle loads are taken from the invented table."] if "nozzle" in text else [])
    out, note = Q.from_pages(_ctx(PAGE_1, PAGE_2))
    words = [p["question"] for p in out]
    assert note == ""
    assert "Which minimum design metal temperature shall apply to the invented vessel shell?" in words
    assert next(p for p in out if "metal temperature" in p["question"])["page"] == 2
    # each item once, intact
    assert sum("nozzle loads" in w for w in words) == 1
    assert any(w.startswith("The invented vessel shell thickness is checked") for w in words)


def test_with_nothing_listed_the_form_question_field_is_read_across_its_pages(monkeypatch):
    monkeypatch.setattr(Q, "_ask", lambda text: [])
    assert Q.from_pages(_ctx(PAGE_1, PAGE_2)) == ([], Q.NONE_FOUND)  # nothing proposed: said, as before
    got = Q.form_question(_ctx(PAGE_1, PAGE_2))
    assert "nozzle loads" in got and "minimum design metal temperature" in got  # the section's page-2 part is part of the question


def test_a_code_found_request_never_replaces_a_request_the_ai_listed(monkeypatch):
    page = "Invented\nInvented\nInvented\nQuestion: Is the invented header rated for 10 bar?\nRequested reply date: invented"
    monkeypatch.setattr(Q, "_ask", lambda text: ["Is the invented header rated for 10 bar?"])
    out, _note = Q.from_pages(_ctx(page))
    assert [p["question"] for p in out] == ["Is the invented header rated for 10 bar?"]


def test_an_item_the_model_numbered_and_the_page_lists_is_listed_once(monkeypatch):
    page = "Invented form\nInvented title\nInvented number\n\nPlease confirm each item below:\n1. Invented alpha cable tray spacing is 300 mm.\n2. Invented beta cable tray cover is not needed.\n"
    monkeypatch.setattr(Q, "_ask", lambda text: ["1. Invented alpha cable tray spacing is 300 mm.", "Please confirm each item below:",
                                                 "Invented beta cable tray cover is not needed."])
    out, _note = Q.from_pages(_ctx(page))
    keys = [Q._item_key(p["question"]) for p in out]
    assert len(keys) == len(set(keys))
    assert sum("alpha cable tray" in k for k in keys) == 1 and sum("beta cable tray" in k for k in keys) == 1
    # the composed question numbers each request once too
    text = tq.propose_question("", out, "Invented trays")
    assert text.count("alpha cable tray") == 1 and text.count("beta cable tray") == 1


def test_a_hollow_request_is_replaced_by_what_it_points_at_or_dropped_when_that_is_listed():
    page = ("CONTRACTOR proposes to route the invented drain line below grade with a sealed invented pit.\n\n"
            "Please approve the above proposal.\n")
    assert Q.hollow("Please approve the above proposal.") and Q.hollow("Kindly review and confirm the same.")
    assert not Q.hollow("Please confirm the invented drain line may run below grade.")
    assert not Q.hollow("CONTRACTOR requests COMPANY confirmation on the following two points:")  # a lead-in, never hollow
    got = Q.tidy(["Please approve the above proposal."], page)
    assert got == [{"question": "CONTRACTOR proposes to route the invented drain line below grade with a sealed invented pit."}]
    # the proposal is already listed: the hollow line adds nothing and is dropped
    listed = "CONTRACTOR proposes to route the invented drain line below grade with a sealed invented pit."
    assert Q.tidy([listed, "Please approve the above proposal."], page) == [{"question": listed}]


def test_a_hollow_line_with_content_elsewhere_and_nothing_above_is_dropped_but_never_when_it_is_all_there_is():
    page = "Please approve.\n\nInvented gamma pump seal plan 53B is proposed for the invented service."
    assert Q.tidy(["Please approve.", "Invented gamma pump seal plan 53B is proposed for the invented service."], page) == [
        {"question": "Invented gamma pump seal plan 53B is proposed for the invented service."}]
    assert Q.tidy(["Please approve."], "Please approve.") == [{"question": "Please approve."}]


def test_a_question_read_from_page_1_only_is_said_on_the_query():
    page_2 = "Further, may the invented heater be tested at the invented shop instead of at site?"
    notes = Q.reading_notes(_ctx("Invented form page one with an invented request?", page_2),
                            [{"question": "Invented form page one with an invented request?", "filename": "invented-form.pdf", "page": 1}])
    assert len(notes) == 1
    assert notes[0]["line"] == ("The question was read from page 1 only of invented-form.pdf; page 2 also asks something. Read the form "
                                "before you reply.")
    # every asking page represented: nothing to say
    assert Q.reading_notes(_ctx("Invented one?", page_2), [{"filename": "invented-form.pdf", "page": 1, "question": "Invented one?"},
                                                           {"filename": "invented-form.pdf", "page": 2, "question": page_2}]) == []


def test_new_patterns_read_long_runs_once():
    hostile = " " * 50_000 + "x"
    started = time.perf_counter()
    Q.hollow(hostile)
    Q._item_key(hostile)
    Q.section_requests([{"filename": "f", "page": 1, "text": hostile}])
    Q.section_requests([{"filename": "f", "page": 1, "text": "Invented\nInvented\nInvented\nQuestion\n" + hostile}])
    Q.reading_notes([{"filename": "f", "page": 1, "text": hostile}, {"filename": "f", "page": 2, "text": hostile + "?"}], [])
    assert time.perf_counter() - started < 2.0
