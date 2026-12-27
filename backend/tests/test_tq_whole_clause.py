"""The whole clause, the bid answers that name a drawing, and what the second writing added (`technical_query_whole_clause`, 27 Dec 2026).
Invented papers only; no model.

  W1 a clause is cut from its heading to the next one that is no part of it, over a page's end, and the quoted words always stay in;
  W2 without a heading the lines around the words are given; words that are not there give nothing;
  W3 a bid answer that names a drawing the letter uses is found by the number, also broken over a line; a number many answers name is left out;
  W4 a value the second letter adds is named when its page does not have it, figure and unit or thing;
  W5 the second readers and the second writing get both, only from papers the person may open; no further session runs;
  W7 a design note is cut out with the beginning of its own pages and found by its rare words;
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
    answer = {"document_id": "j", "page_start": 3, "page_end": 3, "text": "41 Bidder: see INV-01-FIRE-\nDWG-0007. COMPANY: three of each type."}
    many = [{"document_id": "j", "page_start": n, "page_end": n, "text": f"{n} INV-01-PIPE-LST-0002"} for n in range(W.COMMON + 1)]
    assert W.answers_naming([answer, *many], numbers) == [answer]
    assert "three of each type" in W.laid([], [answer]) and W.laid([], []) == ""


def test_w3_what_was_given_before_is_not_given_twice_and_what_does_not_fit_is_said():
    clause = W.cut(BOOK, "Two coats shall be given") | {"document_id": "b"}
    assert W.laid([clause], [], W.laid([clause], [])) == ""
    assert "NOT GIVEN HERE" in W.laid([{**clause, "text": "x" * (W.ALL_CHARS + 1)}], [])
    assert "Two coats" in W.laid([{**clause, "text": "x" * (W.ALL_CHARS + 1)}, clause], [])


PAGE = "4.4 Cooler. The outlet is 55 \u00b0C in clean condition of the cooler. Two pumps stand by. The wall is 200 mm thick. The door is 9 m away where gas is stored."


@pytest.mark.parametrize("sentence, note", [
    ("The outlet is 55 \u00b0C or lower [S1].", None), ("The outlet is 45 \u00b0C [S1].", W.NOT_THERE),
    ("Two pumps stand by [S1].", None), ("Three pumps stand by [S1].", W.NOT_THERE), ("The wall is 200 mm thick [S1].", None), ("The wall is 200 mm thick.", W.NOT_THERE),
    ("The door is 9 m away [S1].", None), ("Two detectors stand by [S1].", W.NOT_THERE), ("The new value is 5 mm [S1].", W.NOT_THERE), ("Clause 7.9 on page 12 applies [S1].", None), ("The query says 77 bar.", None), ("The room is 30 m long [S9].", W.NOT_THERE)])  # fmt: skip
def test_w4_a_value_the_second_letter_adds(sentence, note):
    found = W.added(["The wall stands. The old value is 5 bar and 2 psig [S1]."], ["The old value is 5 bar [S1].", sentence], "Is 77 bar right?", lambda n: PAGE if n == 1 else "")
    assert len(found) == (note is not None) and all("did not find on the page" in f for f in found)


def test_w4_a_value_on_another_source_page_rounded_or_a_count_of_papers_is_no_alarm():
    pages = {1: "The rule asks for a check.", 2: "The level is 595.7271 mm."}
    look = lambda n: pages.get(n, "")  # noqa: E731
    assert W.added([""], ["The level is 595.73 mm [S1]."], "", look, [1, 2]) == [] and len(W.added([""], ["The level is 595.73 mm [S1]."], "", look)) == 1
    assert len(W.added([""], ["The level is 595.74 mm [S1]."], "", look, [1, 2])) == 1 and W.added([""], ["Two papers differ [S1]."], "", look) == []


def test_w4_a_unit_written_another_way_is_the_same_value():
    page = "The step is 750 mm high at 500 kPag."
    assert W.added([""], ["The step is 0.75 m high at 5 barg [S1]."], "", lambda n: page) == []
    assert len(W.added([""], ["The step is 0.85 m high [S1]."], "", lambda n: page)) == 1


RECORD = [(7, "Bidder query COMPANY response\n981 First question?\nCOMPANY response: yes.\n982 May layout INV-01-FIRE-DWG-0007 keep"),
          (8, "Bidder query COMPANY response\none detector of each type?\nCOMPANY response: no.\n3 detectors of each type.\n983 Next?\nCOMPANY response: 12\nyes.\n985 Last?\nCOMPANY response: no.")]  # fmt: skip


def test_w3_an_entry_keeps_its_answer_over_the_page():
    parts = W.split_entries(RECORD)
    assert [p["text"].split()[0] for p in parts] == ["981", "982", "983", "985"]
    assert (parts[1]["page_start"], parts[1]["page_end"]) == (7, 8) and "3 detectors of each type." in parts[1]["text"] and "Next?" not in parts[1]["text"]
    assert len(W.split_entries([(1, "no number here"), (2, "nor here")])) == 2


def test_w3_the_record_is_read_from_its_pages(library, monkeypatch):
    monkeypatch.setattr("app.technical_query_bid_answers.records_of", lambda conn, contracts: {"spec": (("x",), {1})})
    with db.connect() as conn:
        found = W.bid_answers(conn, ["spec"])
    assert found and all(e["document_id"] == "spec" and e["page_start"] == 1 for e in found)


def test_w1_a_date_or_a_page_frame_is_no_heading():
    pages = [(1, "Invented rule\n30.10.24 Rev 2\n5.1 Frame\n4.2 Doors\nA door is of steel."), (2, "Invented rule\n30.10.24 Rev 2\n5.1 Frame\nIt opens to the outside.\n4.3 Walls\nNone.")]
    found = W.cut(pages, "It opens to the outside")
    assert found["clause"] == "4.2" and found["text"].startswith("4.2 Doors") and "None." not in found["text"]


def test_w1_a_clause_like_a_date_stays_a_heading_and_a_value_is_none():
    pages = [(1, "7.1.21 Gates\nOne gate.\n7.1.22 Fences\nA fence is of steel.\n50.0 \u00b0C at most\n7.1.23 Roads\nNone.")]
    assert W.cut(pages, "A fence is of steel")["text"] == "7.1.22 Fences\nA fence is of steel.\n50.0 \u00b0C at most"


def test_w1_two_places_of_one_long_clause_are_both_shown(library, monkeypatch):
    text = "3.1 Rooms\nThe floor is of steel.\n" + "\n".join(f"Line {n} of the invented rule says nothing new." for n in range(300)) + "\nThe door stands 9 m away."
    monkeypatch.setattr(W, "_pages", lambda *a: [(1, text)])
    found, _ = W.whole_clauses(None, [{"document_id": "a", "page": 1, "quote": q} for q in ("The floor is of steel", "The door stands 9 m away")], frozenset({"a"}))
    assert len(found) == 2 and "9 m away" in found[1]["text"]


def test_w5_the_places_of_the_points_come_first():
    a, b, c = ({"document_id": d, "page": p} for d, p in (("a", 1), ("b", 5), ("b", 9)))
    o = {"document_id": "b", "page": 8}
    assert W.first_those_of([o], [a, b, c]) == [o, c, a, b]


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


def test_w5_only_the_reader_that_compares_clauses_gets_them(library, whole, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_two_second_readers_enabled", True)
    run = sessions(full(choice()), "[]", "[]")
    draft(*library, run)
    readers = {s["system"].startswith(R.CLAUSES): "THE CLAUSES THE LETTER CITES" in s["task"] for s in run.seen[1:3]}
    assert readers == {True: True, False: False}


def test_w5_a_paper_the_person_may_not_open_is_never_laid_out(library, whole):
    secret = {"n": 3, "document_id": "secret", "page": 1, "clause": "", "quote": "Barrier fluid grade 46 is required."}
    run = sessions(full(choice()).replace(json.dumps([PLAN, TESTED]), json.dumps([PLAN, secret])), json.dumps([point(document_id="secret", quote=secret["quote"])]), full(choice()))
    draft(*library, run)
    assert len(run.seen) > 1 and not any("grade 46 is required.\n" in s["task"].split("THE CLAUSES THE LETTER CITES")[-1].split("THE REPLY TO CHECK")[0] for s in run.seen[1:])


def test_w5_the_bid_answers_that_name_a_drawing_reach_the_sessions(library, whole, monkeypatch):
    entry = {"document_id": "spec", "page_start": 1, "page_end": 1, "text": "41 Bidder: INV-01-FIRE-DWG-0007? COMPANY: three detectors of each type."}
    other = {**entry, "document_id": "secret", "text": "42 INV-01-FIRE-DWG-0007 hidden answer"}
    monkeypatch.setattr("app.technical_query_whole_clause.bid_answers", lambda conn, contracts: [entry, other])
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
    monkeypatch.setattr("app.technical_query_whole_clause.bid_answers", lambda conn, contracts: [entry])
    run = sessions(full(choice()), json.dumps([point(why="layout INV-01-FIRE-DWG-0007 shows the service is hazardous")]), full(choice()))
    draft(*library, run)
    assert "three detectors" not in run.seen[1]["task"] and "three detectors of each type" in run.seen[2]["task"]


def test_w2_a_place_that_could_not_be_cut_is_said():
    clause = W.cut(BOOK, "Two coats shall be given") | {"document_id": "b"}
    assert "NOT GIVEN HERE" in W.laid([clause], [], "", [("c", 9)]) and "document_id c, page 9" in W.laid([clause], [], "", [("c", 9)])


NOTES = [(1, "Table of notes\n" + "\n".join(f"DN-000{n} Invented note {n} about {w}.\nIt says a little more." for n, w in enumerate(("doors", "roads", "fans", "pumps", "gates", "lamps"), 1))),
         (2, "Attachments to Design Note Number\nDN-0003"), (3, "Frame line\nThe foam extinguishing unit of the hall is deleted."), (4, "Frame line\nMore text."), (5, "Frame line\nThe end."),
         (6, "Attachments to Design Note Number\nDN-0005"), (7, "The gate opens to the outside.")]  # fmt: skip


def test_w7_a_design_note_is_kept_with_its_own_pages_and_found_by_its_subject():
    notes = W.split_notes(NOTES)
    assert len(notes) == 6 and notes[2]["row"].startswith("DN-0003") and "deleted" in notes[2]["own"] and "Frame line" not in notes[2]["own"]
    assert "gate opens" in notes[4]["own"] and notes[0]["own"] == "" and "DN-0002" not in notes[0]["row"]
    first = W.nearest([{"document_id": "b", **n} for n in notes], [], ["Order a new calculation for the foam extinguishing unit"])[0]
    assert "is deleted" in first["text"] and "behind page 2" in first["text"]
    assert W.split_notes(BOOK) == [] and W.nearest([], [], ["foam"]) == []
    text = W.laid([], [], near=[first])
    assert "DESIGN NOTES AND BID ANSWERS" in text and W.laid([], [], text, near=[first]) == ""


def test_w7_a_list_without_own_pages_is_cut_too_and_each_note_is_kept_once(library, monkeypatch):
    assert len(W.split_notes(NOTES[:1])) == 6 and W.split_notes(NOTES[:1])[2]["own"] == ""
    with db.connect() as conn:
        W._NOTES.clear()
        docs = [r[0] for r in conn.execute("SELECT DISTINCT document_id FROM pages ORDER BY document_id")][:2]
        given = iter([W.split_notes(NOTES[:1]), W.split_notes(NOTES)])
        monkeypatch.setattr(W, "split_notes", lambda pages: next(given))
        found = W.design_notes(conn, docs)
    W._NOTES.clear()
    assert len(docs) == 2 and len(found) == 6 and "is deleted" in next(n for n in found if n["name"] == "DN-0003")["own"]


def test_w7_the_sessions_get_the_note_only_from_a_paper_the_person_may_open(library, whole, monkeypatch):
    rows = [{**n, "document_id": d} for d, n in zip(("spec", "secret"), W.split_notes(NOTES)[2:4], strict=True)]
    monkeypatch.setattr(W, "design_notes", lambda conn, contracts: rows)
    run = sessions(full(choice()), json.dumps([point(better="the foam extinguishing unit and the pumps are deleted")]), full(choice()))
    draft(*library, run)
    assert "extinguishing unit of the hall is deleted" in run.seen[2]["task"] and "about pumps" not in run.seen[2]["task"]


def test_w6_the_way_back(library, on):
    run = sessions(full(choice()), json.dumps([point()]), full(choice()))
    draft(*library, run)
    assert not any("THE CLAUSES THE LETTER CITES" in s["task"] for s in run.seen) and run.seen[1]["system"] == R.BRIEF


def test_w8_a_paper_that_numbers_each_page_anew_costs_little_time():
    import time

    begun = time.monotonic()
    assert W.split_entries([(p, "\n".join(f"{n} an invented line" for n in range(1, 9))) for p in range(1, 2001)])
    assert time.monotonic() - begun < 20


def test_w8_dashes_that_stand_alone_are_found_in_no_time(library):
    import time

    from app.library_reader import Reader

    exact = Reader._spelled("Sight glass - - - - - - Yes")[1]
    begun = time.monotonic()
    assert not exact.search("Sight glass   " + ("-" + " " * 24) * 6 + "No") and exact.search("Sight glass - -  \u2013 - -\n- Yes")
    assert Reader._spelled("fail-safe")[1].search("fail-\nsafe") and time.monotonic() - begun < 1


ROWS_OUT = [(1, "Table of notes\n" + "\n".join(f"DN-000{n} {t}" for n, t in enumerate(("Deletion of the foam extinguishing unit in the invented hall", "New doors for the hall", "Fans of the kitchen", "Pumps of the yard", "Gates to the road", "Lamps in the hall"), 1)))]


@pytest.mark.parametrize("order, seen", [("Install the foam extinguishing unit in the hall.", 1), ("Install the lamps in the hall.", 0), ("The foam extinguishing unit in the hall is deleted.", 0), ("Order new doors for the hall.", 0)])
def test_w9_an_order_for_a_deleted_item_is_named(order, seen):
    notes = W.split_notes(ROWS_OUT)
    assert len(W.deleted_items(notes, ["Hand in the drawings.", order], order)) == seen
    assert W.deleted_items(notes, [order], order + " See DN-0001.") == []


def test_w9_the_engineer_is_warned_and_a_paper_he_may_not_open_says_nothing(library, on, monkeypatch):
    monkeypatch.setattr(W, "design_notes", lambda conn, contracts: [{**n, "document_id": d} for n in W.split_notes(ROWS_OUT)])
    for d, warned in (("spec", True), ("secret", False)):
        run = sessions(full(choice()).replace("CONTRACTOR shall supply Plan 53B", "Install the foam extinguishing unit in the hall"), "[]")
        assert any("DN-0001" in x for x in notes_of(draft(*library, run))) is warned


def test_w9_the_frame_of_the_table_and_a_long_row_hide_no_deletion():
    row = "DN-0001 Deletion of the foam extinguishing unit\nCommercial proposal\nBidder optimisation\nAttachment 7 Page 12 of 90 Rev 3 INV-77-X"
    long = "DN-0002 " + "The doors get new paint and other handles and locks in the whole yard. " * 20 + "The ladder behind the tower is deleted. The fans stay."
    notes = [{"name": r[:7], "row": r} for r in (row, long, "DN-0003 Fans of the kitchen", "DN-0004 Pumps of the yard", "DN-0005 Gates to the road", "DN-0006 Lamps")]
    assert [n["name"] for n, _o in W.deleted_items(notes, ["Install the foam extinguishing unit."], "x")] == ["DN-0001"]
    assert [n["name"] for n, _o in W.deleted_items(notes, ["Paint the ladder behind the tower."], "x")] == ["DN-0002"]
    assert W.deleted_items(notes, ["Paint the doors in the yard and set new locks.", "Hand in the commercial proposal of the bidder."], "x") == []


def test_w9_the_writer_hears_of_a_deleted_item_before_it_follows_a_reader(library, on, monkeypatch):
    monkeypatch.setattr(W, "design_notes", lambda conn, contracts: [{**n, "document_id": "spec"} for n in W.split_notes(ROWS_OUT)])
    run = sessions(full(choice()), json.dumps([point(better="Order the foam extinguishing unit for the hall")]), full(choice()))
    draft(*library, run)
    assert "BEFORE YOU FOLLOW THE OTHER POINTS" in run.seen[2]["task"] and "DN-0001" in run.seen[2]["task"]


def test_w9_the_lines_of_a_clause_nobody_used_and_the_used_ones_not():
    clause = {**W.cut(BOOK, "seal shall be of type K at 40 bar"), "document_id": "d"}
    named = [x["line"] for x in W.unused([clause], "The seal is of type K at 40 bar for hot service of type M.", "Which seal for the dry pump?")]
    assert named[0].startswith("Exception: a dry pump") or any("dry pump" in x for x in named)
    assert not any("type K at 40 bar" in x for x in named) and all(x for x in named)
    assert any("40 bar" in x["line"] for x in W.unused([clause], "The seal is of type K.", "")) and len(W.unused([clause] * 9, "", "")) <= W.LINES


def test_w9_a_side_paper_that_was_open_is_not_asked_again():
    answers = [{"document_id": "j", "page_start": n, "page_end": n, "text": f"{n} invented {word} for the pump"} for n, word in enumerate(("silencer", "gasket", "coating", "motor"), 1)]
    assert W.beside([], answers, ["Supply a silencer"])[0]["page_start"] == 1
    assert all(e["page_start"] != 1 for e in W.beside([], answers, ["Supply a silencer"], [("j", 1)]))
