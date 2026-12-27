"""The whole clause, the bid answers that name a drawing, and what the second writing added (`technical_query_whole_clause`, 27 Dec 2026).
Invented papers only; no model.

  W1 a clause is cut from its heading to the next one that is no part of it, over a page's end, and the quoted words always stay in;
  W2 without a heading the lines around the words are given; words that are not there give nothing;
  W3 a bid answer that names a drawing the letter uses is found by the number, also broken over a line; a number many answers name is left out;
  W4 a value the second letter adds is named when its page does not have it, or has it with a condition the letter leaves out; a right one is not;
  W5 the second readers and the second writing get both, only from papers the person may open; no further session runs;
  W6 with the way-back switch off nothing changes."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json

import pytest

from app import db
from app import technical_query_second_reader as R
from app import technical_query_whole_clause as W
from app.config import settings
from tests.test_tq_direct import PLAN, TESTED, draft
from tests.test_tq_g_feature_off import storage  # noqa: F401
from tests.test_tq_second_reader import choice, full, held, notes_of, on, point, sessions  # noqa: F401
from tests.test_wp009_tq_agent import library  # noqa: F401

BOOK = [(4, "INVENTED PUMP RULE\n7.1 General\nEvery pump has a tag.\n7.2 Seals\nThe seal shall be of type K at 40 bar.\na) for hot service of type M;"),
        (5, "b) for a room without a fan none is needed.\nException: a dry pump needs no seal.\n7.2.1 Fluid\nThe fluid shall be clean.\n7.3 Paint\nTwo coats shall be given.\n8 Records\nKeep them.")]  # fmt: skip


def test_w1_a_clause_runs_from_its_heading_to_the_next_over_the_page():
    found = W.cut(BOOK, "seal shall be of type K at 40 bar")
    assert found["clause"] == "7.2" and (found["page"], found["page_end"]) == (4, 5)
    assert found["text"].startswith("7.2 Seals") and "Exception: a dry pump" in found["text"] and "7.2.1 Fluid" in found["text"]
    assert "Every pump" not in found["text"] and "Two coats" not in found["text"]
    assert W.cut(BOOK, "Two coats shall be given")["text"] == "7.3 Paint\nTwo coats shall be given."


def test_w1_a_long_clause_is_cut_with_a_mark_and_keeps_the_quoted_words():
    long = [(1, "3.1 Rooms\n" + "\n".join(f"Line {n} of the invented rule says nothing new." for n in range(300)) + "\nThe door stands 9 m away.\n3.2 End\nx")]
    found = W.cut(long, "The door stands 9 m away")
    assert "The door stands 9 m away" in found["text"] and len(found["text"]) < W.CLAUSE_CHARS + 100


def test_w2_without_a_heading_the_lines_around_and_for_missing_words_nothing():
    plain = [(1, "\n".join(f"Loose line number {n} here" for n in range(60)))]
    found = W.cut(plain, "Loose line number 30 here")
    assert found["clause"] == "" and "number 25 here" in found["text"] and "number 50 here" not in found["text"]
    assert W.cut(BOOK, "The seal is of type Z at 90 bar") is None and W.cut(BOOK, "seal") is None and W.cut([], "The seal shall be") is None


def test_w3_the_answers_that_name_a_paper():
    letter = "As sheet INV-01-FIRE-DWG-0007 shows, and INV-01-PIPE-LST-\n0002; the standard INV-A-100 stays."
    numbers = W.numbers_of(letter)
    assert numbers == ["INV-01-FIRE-DWG-0007", "INV-01-PIPE-LST-0002"]
    answer = {"document_id": "j", "page_start": 3, "text": "41 Bidder: see INV-01-FIRE-\nDWG-0007. COMPANY: three of each type."}
    many = [{"document_id": "j", "page_start": n, "text": f"{n} INV-01-PIPE-LST-0002"} for n in range(W.COMMON + 1)]
    assert W.answers_naming([answer, *many], numbers) == [answer]
    assert "three of each type" in W.laid([], [answer]) and W.laid([], []) == ""


def test_w3_what_was_given_before_is_not_given_twice_and_what_does_not_fit_is_said():
    clause = W.cut(BOOK, "Two coats shall be given") | {"document_id": "b"}
    assert W.laid([clause], [], W.laid([clause], [])) == ""
    assert "more clauses are cited" in W.laid([{**clause, "text": "x" * (W.ALL_CHARS + 1)}], [])


PAGE = "4.4 Cooler. The outlet is 55 \u00b0C in clean condition of the cooler. Two pumps stand by. The wall is 200 mm thick. The door is 9 m away where gas is stored."


@pytest.mark.parametrize("sentence, note", [
    ("The outlet is 55 \u00b0C or lower [S1].", W.CONDITION), ("The outlet is 55 \u00b0C with a clean cooler [S1].", None), ("The outlet is 45 \u00b0C [S1].", W.NOT_THERE),
    ("Two pumps stand by [S1].", None), ("Three pumps stand by [S1].", W.NOT_THERE), ("The wall is 200 mm thick [S1].", None), ("The wall is 200 mm thick.", W.NOT_THERE),
    ("The door is 9 m away [S1].", W.CONDITION), ("Clause 7.9 on page 12 applies [S1].", None), ("The query says 77 bar.", None), ("The room is 30 m long [S9].", W.NOT_THERE)])  # fmt: skip
def test_w4_a_value_the_second_letter_adds(sentence, note):
    found = W.added(["The wall stands. The old value is 5 bar [S1]."], ["The old value is 5 bar [S1].", sentence], "Is 77 bar right?", lambda n: PAGE if n == 1 else "")
    assert ([] if note is None else [note.split("Value:")[0].split("The letter:")[0]]) == [f.split("Value:")[0].split("The letter:")[0] for f in found]


@pytest.fixture
def whole(on, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_whole_clauses_enabled", True)


def test_w5_the_readers_and_the_second_writing_get_the_whole_clause(library, whole):
    with db.connect() as conn:
        text = conn.execute("SELECT text FROM pages WHERE document_id='spec'").fetchone()[0]
    run = sessions(full(choice()), json.dumps([point()]), full(choice()))
    made = draft(*library, run)
    assert len(run.seen) == 3 and held(made)
    clause = W.cut([(1, text)], PLAN["quote"])["text"]
    for seen in run.seen[1:]:
        assert "THE CLAUSES THE LETTER CITES" in seen["task"] and clause in seen["task"]
    assert "THE CLAUSES THE LETTER CITES" not in run.seen[0]["task"]


def test_w5_a_paper_the_person_may_not_open_is_never_laid_out(library, whole):
    secret = {"n": 3, "document_id": "secret", "page": 1, "clause": "", "quote": "Barrier fluid grade 46 is required."}
    run = sessions(full(choice()).replace(json.dumps([PLAN, TESTED]), json.dumps([PLAN, secret])), json.dumps([point(document_id="secret", quote=secret["quote"])]), full(choice()))
    draft(*library, run)
    assert len(run.seen) > 1 and not any("grade 46 is required.\n" in s["task"].split("THE CLAUSES THE LETTER CITES")[-1].split("THE REPLY TO CHECK")[0] for s in run.seen[1:])


def test_w5_the_bid_answers_that_name_a_drawing_reach_the_sessions(library, whole, monkeypatch):
    entry = {"document_id": "spec", "page_start": 1, "page_end": 1, "text": "41 Bidder: INV-01-FIRE-DWG-0007? COMPANY: three detectors of each type."}
    other = {**entry, "document_id": "secret", "text": "42 INV-01-FIRE-DWG-0007 hidden answer"}
    monkeypatch.setattr("app.technical_query_bid_answers.entries", lambda conn, contracts: [entry, other])
    run = sessions(full(choice(), evaluation="Plan 53B is required [S1]. Drawing INV-01-FIRE-DWG-0007 shows it [S1]."), "[]")
    draft(*library, run)
    task = run.seen[1]["task"]
    assert "three detectors of each type" in task.split("THE REPLY TO CHECK")[0]
    assert "hidden answer" not in task


def test_w5_a_value_added_without_its_page_holds_with_a_note(library, whole):
    run = sessions(full(choice()), json.dumps([point()]), full(choice(), evaluation="Plan 53B is required for hazardous service [S1]. The barrier tank holds 90 litres [S1]."))
    made = draft(*library, run)
    assert held(made) and any("90" in x and "added a value" in x for x in notes_of(made))


def test_w5_a_fault_costs_nothing(library, whole, monkeypatch):
    monkeypatch.setattr(W, "whole_clauses", lambda *a: 1 / 0)
    monkeypatch.setattr(W, "added", lambda *a: 1 / 0)
    made = draft(*library, sessions(full(choice()), json.dumps([point()]), full(choice())))
    assert "Plan 53B" in made["result"]["answer"]


def test_w5_a_drawing_that_only_a_point_names_is_looked_for(library, whole, monkeypatch):
    entry = {"document_id": "spec", "page_start": 1, "page_end": 1, "text": "41 Bidder: INV-01-FIRE-DWG-0007? COMPANY: three detectors of each type."}
    monkeypatch.setattr("app.technical_query_bid_answers.entries", lambda conn, contracts: [entry])
    run = sessions(full(choice()), json.dumps([point(why="layout INV-01-FIRE-DWG-0007 shows the service is hazardous")]), full(choice()))
    draft(*library, run)
    assert "three detectors" not in run.seen[1]["task"] and "three detectors of each type" in run.seen[2]["task"]


def test_w2_a_place_that_could_not_be_cut_is_said():
    clause = W.cut(BOOK, "Two coats shall be given") | {"document_id": "b"}
    assert "NOT CUT OUT" in W.laid([clause], [], "", [("c", 9)]) and "document_id c, page 9" in W.laid([clause], [], "", [("c", 9)])


def test_w6_the_way_back(library, on):
    run = sessions(full(choice()), json.dumps([point()]), full(choice()))
    draft(*library, run)
    assert not any("THE CLAUSES THE LETTER CITES" in s["task"] for s in run.seen) and run.seen[1]["system"] == R.BRIEF
