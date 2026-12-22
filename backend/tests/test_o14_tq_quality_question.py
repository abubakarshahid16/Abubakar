"""THE QUESTION OF A TQ / CFC, read from ALL pages of its form (independent live read of 22 Dec 2026: in 5 of 12 replies the extracted
question lost its substance: the real ask on page 2 never extracted, a hollow "please approve the above proposal" kept as the whole
question, three items listed twice as six). Code only; the model's list is given. Invented forms only."""

from __future__ import annotations

import time

import pytest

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
    # the AI's request stays first and whole; the section's longer reading is a different reading of the form, so code does not
    # decide they are one (review A of #2329, round 2): both are kept, and the engineer is told they look alike
    assert [p["question"] for p in out][0] == "Is the invented header rated for 10 bar?"
    assert all("from_above" not in p and "pass" not in p for p in out)
    if len(out) == 2:
        assert [n["line"] for n in Q.reading_notes(_ctx(page), out)][0] == (
            "Two requests look alike in invented-form.pdf (page 1): both are kept. Read the form before you reply.")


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


# ------------------------------------------------------------------ review A and B of #2329 (invented forms D1, D4, D6, D10, F1)


def _listed(monkeypatch, page: str, model_list: list[str]) -> list[str]:
    monkeypatch.setattr(Q, "_ask", lambda text: list(model_list))
    out, _note = Q.from_pages(_ctx(page))
    return [p["question"] for p in out]


def test_d1_two_numbered_items_where_one_extends_the_other_are_both_kept(monkeypatch):
    page = ("Question\n1. Confirm the invented design pressure of the shell.\n"
            "2. Confirm the invented design pressure of the shell and of the jacket at the invented upset case.\n")
    got = _listed(monkeypatch, page, ["1. Confirm the invented design pressure of the shell.",
                                      "2. Confirm the invented design pressure of the shell and of the jacket at the invented upset case."])
    assert len(got) == 2
    # the AI dropped the marks: the page prints each as its own item, so still two
    got = _listed(monkeypatch, page, ["Confirm the invented design pressure of the shell.",
                                      "Confirm the invented design pressure of the shell and of the jacket at the invented upset case."])
    assert len(got) == 2


def test_d4_roman_items_where_ii_extends_i_are_both_kept(monkeypatch):
    page = ("Question\ni) Advise the invented mu pump speed for the invented duty.\n"
            "ii) Advise the invented mu pump speed for the invented duty at the invented turndown.\n")
    got = _listed(monkeypatch, page, ["i) Advise the invented mu pump speed for the invented duty."])
    assert sum("mu pump speed" in g for g in got) == 2  # ii) read from the section is added, never swallowed by i)


def test_d10_a_lead_in_and_two_near_identical_items_are_three_lines(monkeypatch):
    page = ("Question\nCONTRACTOR requests COMPANY confirmation on the following:\n"
            "1. The invented mu pump speed shall be 2950 rpm.\n2. The invented mu pump speed shall be 2950 rpm at the invented rated flow.\n")
    got = _listed(monkeypatch, page, ["CONTRACTOR requests COMPANY confirmation on the following:",
                                      "1. The invented mu pump speed shall be 2950 rpm.",
                                      "2. The invented mu pump speed shall be 2950 rpm at the invented rated flow."])
    assert len(got) == 3


def test_a_cut_copy_of_one_item_is_still_replaced_by_the_whole_item(monkeypatch):
    page = ("Question\n1. The invented heater is proposed with an invented shell of the invented grade. Please confirm the invented "
            "grade is acceptable for the invented duty.\n")
    got = _listed(monkeypatch, page, ["Please confirm the invented grade is acceptable for the invented duty.",
                                      "1. The invented heater is proposed with an invented shell of the invented grade. Please confirm "
                                      "the invented grade is acceptable for the invented duty."])
    assert len(got) == 1 and got[0].startswith("1. The invented heater")


def test_d6_a_hollow_line_that_points_at_nothing_is_never_replaced_by_the_header_above():
    page = "INVENTED QUERY FORM\nQuery No: ZQ-001\nDate: invented\nSubject: invented\n\nPlease review and confirm.\n"
    assert Q.tidy(["Please review and confirm."], page) == [{"question": "Please review and confirm."}]
    # a pointing hollow line whose paragraph above is the header: kept as it is, never the header
    assert Q.tidy(["Please review and confirm the above."], page) == [{"question": "Please review and confirm the above."}]


def test_f1_the_section_paragraph_is_never_added_twice_beside_the_hollow_lines_replacement(monkeypatch):
    para = ("The invented contractor proposes to replace the invented gate valves with invented ball valves of the same invented "
            "rating in the invented utility service.")
    page = f"INVENTED FORM\ninvented\ninvented\n\nQuery\n{para}\n\nKindly review and confirm the same.\n"
    got = _listed(monkeypatch, page, ["Kindly review and confirm the same."])
    assert sum("ball valves" in g for g in got) == 1
    assert not any(g.startswith("Query") for g in got)  # the section label is not glued in front


def test_q11_a_request_cut_to_its_last_sentence_is_put_back_whole(monkeypatch):
    para = ("The invented contractor proposes an invented bolt grade for the invented flanges of the invented cooling water "
            "header, as the specified invented grade is not available within the invented schedule.")
    page = f"INVENTED FORM\ninvented\ninvented\n\nQuery\n{para}\n\nPlease confirm this is acceptable.\n"
    assert Q.hollow("Please confirm this is acceptable.")
    got = _listed(monkeypatch, page, ["Please confirm this is acceptable."])
    assert any("invented bolt grade" in g for g in got) and "Please confirm this is acceptable." not in got


@pytest.mark.parametrize("first, second", [
    ("- Confirm the invented design pressure of the shell.", "- Confirm the invented design pressure of the shell and of the jacket."),
    ("1.1 Confirm the invented design pressure of the shell", "1.2 Confirm the invented design pressure of the shell and of the jacket"),
    ("Item 1: Confirm the invented design pressure of the shell.", "Item 2: Confirm the invented design pressure of the shell and of the jacket."),
    ("Confirm the invented design pressure of the shell.", "Confirm the invented design pressure of the shell and of the jacket."),
])
def test_two_printed_items_that_look_alike_are_both_kept_and_said(monkeypatch, first, second):
    # bullets, "1.1 " with no dot, "Item 1:", two unnumbered asking paragraphs (review A of #2329, round 2)
    page = f"Question\n{first}\n\n{second}\n"
    plain = [Q._unit_key(first), Q._unit_key(second)]
    got = _listed(monkeypatch, page, [first, second])
    assert len(got) == 2, got
    got = _listed(monkeypatch, page, plain)  # the AI dropped the marks: still two
    assert len(got) == 2, got
    monkeypatch.setattr(Q, "_ask", lambda text: plain)
    out, _ = Q.from_pages(_ctx(page))
    assert any("look alike" in n["line"] and "both are kept" in n["line"] for n in Q.reading_notes(_ctx(page), out))


def test_the_section_paragraph_is_never_added_beside_the_listed_items_it_holds(monkeypatch):
    # review B of #2329, round 3: two dash bullets and a closing line; the AI lists the three; the section reading of the paragraph
    # (the last bullet and the closing line) must not come back as a fourth item
    page = ("INVENTED QUERY FORM\nInvented project\nForm ZQ-TQ-0050\n\nQuery\nCONTRACTOR proposes the following changes to the invented "
            "pump:\n- Seal plan 53B is used instead of seal plan 52 for the invented pump.\n- The casing drain valve of the invented pump "
            "is deleted.\nPlease confirm the above changes are acceptable.\n")
    listed = ["Seal plan 53B is used instead of seal plan 52 for the invented pump.", "The casing drain valve of the invented pump is deleted.",
              "Please confirm the above changes are acceptable."]
    monkeypatch.setattr(Q, "_ask", lambda text: list(listed))
    out, _ = Q.from_pages(_ctx(page))
    keys = [Q._item_key(p["question"]) for p in out]
    assert not any(a != b and a in b for a in keys for b in keys), keys
    assert len(out) <= 3
    assert not any("look alike" in n["line"] for n in Q.reading_notes(_ctx(page), out))


def test_a_bare_numbered_ask_is_not_listed_beside_the_real_requests(monkeypatch):
    page = "Question\n1. The invented pump speed shall be 2950 rpm at the invented rated flow.\n2. Please advise.\n"
    got = _listed(monkeypatch, page, ["1. The invented pump speed shall be 2950 rpm at the invented rated flow."])
    assert got == ["1. The invented pump speed shall be 2950 rpm at the invented rated flow."]


def test_a_request_of_the_section_that_could_not_be_placed_is_said():
    page = ("Question\n1. Confirm the invented design pressure of the invented shell.\n"
            "2. Advise the invented test medium for the invented jacket.\n")
    notes = Q.reading_notes(_ctx(page), [{"filename": "invented-form.pdf", "page": 1,
                                          "question": "1. Confirm the invented design pressure of the invented shell."}])
    assert [n["line"] for n in notes] == ["1 request of the request section of invented-form.pdf is not in the question shown (page 1). "
                                          "Read the form before you reply."]


def test_new_patterns_read_long_runs_once():
    hostile = " " * 50_000 + "x"
    started = time.perf_counter()
    Q.hollow(hostile)
    Q._item_key(hostile)
    Q.form_units([hostile, "1." + hostile, "(" + hostile, "Item 1:" + hostile, "-" + hostile, "1.1" + hostile])
    Q._unit_key("item " + hostile)
    Q._paragraph_above("Please confirm the above.", ("Label: " + hostile + "\n") * 3 + "\n\nPlease confirm the above.")
    Q._header([hostile, "a:" + hostile])
    Q.section_requests([{"filename": "f", "page": 1, "text": hostile}])
    Q.section_requests([{"filename": "f", "page": 1, "text": "Invented\nInvented\nInvented\nQuestion\n" + hostile}])
    Q.reading_notes([{"filename": "f", "page": 1, "text": hostile}, {"filename": "f", "page": 2, "text": hostile + "?"}], [])
    assert time.perf_counter() - started < 2.0
