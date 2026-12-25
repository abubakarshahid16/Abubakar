"""Two editions of one standard, invented: what a quoted clause says in the other one (`other_edition`)."""

from __future__ import annotations

import pytest

from app import db
from app import other_edition as O
from tests.test_crs_endpoint import _submittal, temp_db  # noqa: F401 - fixture

OLD = ("3.1 The vessel shall be coated inside with two coats of the epoxy named in the sheet.\n"
       "3.2 Total dry film thickness shall be at least 75 micrometers for one coat.\n"
       "3.3 The contractor shall keep the records of the site for five years after the handover.")  # fmt: skip
NEW = ("4.1 The vessel shall be coated inside with two coats of the epoxy named in the sheet.\n"
       "4.2 Total dry film thickness shall be at least 105 micrometers for one coat.\n"
       "4.3 The contractor shall keep the records of the site during five years after the handover.")  # fmt: skip


def _book(doc_id: str, name: str, date: str | None, text: str, role: str = "COMPANY_STANDARD") -> str:
    _submittal(doc_id, name)
    with db.connect() as conn:
        conn.execute("DELETE FROM pages WHERE document_id = ?", (doc_id,))
        for no, words in enumerate((f"ENGINEERING STANDARD\nIssue Date: {date}" if date else "ENGINEERING STANDARD", text), 1):
            conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, ?, ?, ?, 1)", (doc_id, no, words, len(words)))
        conn.execute("INSERT OR REPLACE INTO document_classification (document_id, document_role, document_number, document_date, suggested_by)"
                     " VALUES (?, ?, 'ZQES-Q-104', ?, 'test')", (doc_id, role, date))  # fmt: skip
    return doc_id


@pytest.fixture
def pair(temp_db):  # noqa: F811 - the fixture's name
    return _book("doc_old", "ZQES-Q-104.pdf", "2019-05-23", OLD), _book("doc_new", "ZQES-Q-104 new.pdf", "2024-10-21", NEW)


def _point(quote: str, doc: str = "doc_old", clause: str = "3.2") -> dict:
    return {"clause_quote": quote, "clause": clause, "books": [{"id": doc, "name": "ZQES-Q-104"}]}


def _compare(quote: str, there: str, own: str | None = None, clause: str | None = None) -> str:
    return O.compare(quote, O.words_of([(2, there)]), O.words_of([(2, own or quote)]), clause)["is"]


@pytest.mark.parametrize(("quote", "there", "said"), [
    ("The vessel shall be coated inside with two coats of the epoxy named in the sheet.", OLD.replace("3.", "4."), O.SAME),
    ("The vessel shall be coated inside\nwith two coats of the epoxy named in the sheet", OLD.replace("3.", "4."), O.SAME),
    ("The vessel shall be coated inside with two coats of the epoxy named in the sheet.", NEW, O.DIFFERS),  # the next clause has another value
    ("Total dry film thickness shall be at least 75 micrometers for one coat.", NEW, O.DIFFERS),
    ("The contractor shall keep the records of the site for five years after the handover.", NEW, O.DIFFERS),
    ("Welders are tested by an independent laboratory before the first joint is made.", NEW, O.NOT_FOUND),
])  # fmt: skip
def test_a_quoted_clause_beside_the_other_edition(quote, there, said):
    assert _compare(quote, there, OLD) == said


def test_only_the_point_s_own_clause_number_is_left_out():
    quote = "3.1 The vessel shall be coated inside with two coats of the epoxy named in the sheet."
    assert _compare(quote, OLD.replace("3.", "4."), OLD, "3.1") == O.SAME
    assert _compare(quote, OLD.replace("3.", "4."), OLD) == O.DIFFERS
    assert _compare("1.6 Carbon steel pipe for the cooling water header", "3.2 Carbon steel pipe for the cooling water header", clause="7.4") == O.DIFFERS


@pytest.mark.parametrize(("quote", "there"), [
    # more is said beside the words
    ("Welding shall be performed by a qualified welder only", "No welding shall be performed by a qualified welder only"),
    ("Welding shall be performed by a qualified welder only", "Welding shall be performed by a qualified welder only except where the sheet says so"),
    ("Welding of this material in the shop or at site is permitted.", "Welding of this material in the shop or at site is not permitted."),
    ("The wall thickness of the shell shall be 75", "The wall thickness of the shell shall be minimum 75"),
    # the same words answer another clause, and this one has another value
    ("The wall thickness shall be at least 75 mm for this service.", "Vessels: the wall thickness shall be at least 105 mm for this service.\nTanks: the wall thickness shall be at least 75 mm for this service."),
    # a number, a reference, a date
    ("Install the software of version 10.2.1 in every panel of the plant.", "Install the software of version 12.4.0 in every panel of the plant."),
    ("The rule holds for orders placed after 12.05.19 by the company.", "The rule holds for orders placed after 12.05.24 by the company."),
    ("The test shall be made as written in paragraph 6.3.2 of this standard.", "The test shall be made as written in paragraph 6.4.1 of this standard."),
    ("The design pressure shall be at least\n1.5 MPa for the whole system.", "The design pressure shall be at least\n2.5 MPa for the whole system."),
    ("The number of anchors shall be\n10. The vessel stands on them.", "The number of anchors shall be\n24. The vessel stands on them."),
    # signs, units, marks
    ("The lowest temperature of the metal is - 29 degrees", "The lowest temperature of the metal is 29 degrees"),
    ("The loss of the line shall be at most 5% of it", "The loss of the line shall be at most 5 of it"),
    ("The gap between the two plates shall be 5 \u03bcm wide", "The gap between the two plates shall be 5 mm wide"),
    ("The gap between the two plates shall be 2-5 mm", "The gap between the two plates shall be 2.5 mm"),
    ("The slope of the line to the drain shall be 1/50", "The slope of the line to the drain shall be 1.50"),
    ("The weight of one lifted part shall be 1,250 kg", "The weight of one lifted part shall be 1.250 kg"),
    ("The hardness of the weld and its zone \u2a7d 200", "The hardness of the weld and its zone \u2a7e 200"),
    ("The hardness of the weld and its zone \u2264 200", "The hardness of the weld and its zone \u2265 200"),
    ("The hardness of the weld and its zone = 200", "The hardness of the weld and its zone \u2260 200"),
    ("The nozzle on top of the vessel is 6\" wide", "The nozzle on top of the vessel is 6' wide"),
    ("The leak rate of the seal is below 1x10-6 units", "The leak rate of the seal is below 1x10 6 units"),
    ("The gap between the two plates shall be .5 mm", "The gap between the two plates shall be 5 mm"),
    ("The power of the motor for the pump is 5 MW", "The power of the motor for the pump is 5 mW"),
    ("The load on the beam is 2 (3 + 4) in all", "The load on the beam is 2 3 + 4 in all"),
    ("The cell of the table is 10\u207b\u2076 for this gas", "The cell of the table is 10\u207b\u2079 for this gas"),
])  # fmt: skip
def test_a_real_difference_is_never_called_the_same(quote, there):
    assert _compare(quote, there) != O.SAME


COATS = "the vessel shall be coated inside with two coats of epoxy"


@pytest.mark.parametrize(("own", "there"), [
    ("The following are permitted: a) {}.", "The following are prohibited: a) {}."),
    ("Permitted for this plant: {}.", "Not permitted for this plant: {}."),
    ("Allowed work, e.g. {}.", "Forbidden work, e.g. {}."),
    ("{}.", "{}; except in dry service."),
    ("{}.", "{}: not required for water tanks."),
    ("{}. Records shall be kept.", "{}. This does not apply to water tanks. Records shall be kept."),
    ("Thickness in mm: {}", "Thickness in inch: {}"),
    ("If the service is wet in that part of the plant, {}.", "If the service is not wet in that part of the plant, {}."),
    ("{} before it leaves the shop.", "{} before it leaves the shop unless the buyer waives it."),
])  # fmt: skip
def test_other_words_around_the_passage_are_said(own, there):
    got = O.compare(COATS, O.words_of([(2, there.format(COATS))]), O.words_of([(2, own.format(COATS))]))
    assert got["is"] == O.DIFFERS and got["words"] == O.AROUND
    assert _compare(COATS, own.format(COATS), own.format(COATS)) == O.SAME


@pytest.mark.parametrize(("own", "there"), [
    ("The test pressure of the shell is\n1.5 MPa at the top.\n{}.", "The test pressure of the shell is\n3.5 MPa at the top.\n{}."),
    ("The number of anchors is\n10. The base is flat.\n{}.", "The number of anchors is\n24. The base is flat.\n{}."),
    ("2.5 mm wall and more: {}.", "6.5 mm wall and more: {}."),
    ("1.6 carbon\n{}.", "3.2 carbon\n{}."),
])  # fmt: skip
def test_a_number_at_the_head_of_a_line_is_said(own, there):
    got = O.compare(COATS, O.words_of([(2, there.format(COATS))]), O.words_of([(2, own.format(COATS))]))
    assert got["words"] == O.BUT_NUMBERS and "but for numbers or letters" in O._sentence(got)


@pytest.mark.parametrize(("quote", "paper", "words"), [
    ("5.1 The pump shall be tested in the shop. 5.2 The pump shall stand on one base.", "5.1 The pump shall be tested in the shop.\n5.2 The pump shall stand on one base.", O.ALL),
    ("The design pressure shall be at least 1.6 MPa for the whole system.", "The design pressure shall be at least\n1.6 MPa for the whole system.", O.ALL),
    (COATS, f"Vessels: {COATS}.\nTanks: {COATS}.", O.TWICE),
])  # fmt: skip
def test_two_identical_papers_are_never_said_to_differ(quote, paper, words):
    there = O.words_of([(2, paper)])
    assert O.compare(quote, there, there)["words"] == words


def test_a_quote_not_found_in_its_own_paper_is_said():
    assert O.compare(COATS, O.words_of([(2, COATS)]), O.words_of([(2, "another text")]))["words"] == O.ALONE


def test_a_word_alone_on_a_line_is_never_taken_for_a_page_head():
    pages = [(n, "ZQES-Q-104 VESSELS AND TANKS\nThe valve shall\nnot\nbe closed by the operator of the unit.") for n in range(1, 7)]
    kept = O._own_lines(pages)
    assert all("not" in text.splitlines() for _, text in kept)
    assert not any("ZQES" in text for _, text in kept)


def test_a_few_words_say_nothing_and_an_empty_paper_holds_nothing():
    assert O.compare("two coats of epoxy", O.words_of([(1, "two coats of epoxy")])) is None
    assert O.compare("The vessel shall be coated inside with two coats.", O.Words())["is"] == O.NOT_FOUND


def test_the_note_names_both_dates_and_leaves_the_choice_to_an_engineer(pair):
    p = _point("Total dry film thickness shall be at least 75 micrometers for one coat.")
    O.add_to([p], frozenset(pair))
    assert "Quoted from the edition of 2019-05-23" in p["other_edition"] and "edition of 2024-10-21" in p["other_edition"]
    assert "an engineer decides" in p["other_edition"] and "page 2" in p["other_edition"]
    assert "\u201c75\u201d, there \u201c105\u201d" in p["other_edition"]
    same = _point("The vessel shall be coated inside with two coats of the epoxy named in the sheet.", clause="3.1")
    O.add_to([same], frozenset(pair))
    assert "the same words stand there (page 2), but" in same["other_edition"] and "engineer" not in same["other_edition"]
    assert O.of_book("doc_old", [p, same]) == "edition of 2024-10-21: 0 quoted clause(s) with the same words, also around them (numbers and letters at the head of a line aside), 1 with the same words, but look at the place: 3.1, 1 in other words or not found, to compare by an engineer: 3.2"


def test_a_paper_the_reader_may_not_open_is_not_hinted_at(pair):
    p = _point("Total dry film thickness shall be at least 75 micrometers for one coat.")
    O.add_to([p], frozenset({"doc_old"}))
    assert p["other_edition"] is None and O.of_book("doc_old", [p]) == ""
    assert O.others(db.connect(), {"doc_new"}, {"doc_old"}) == {}


def test_only_another_date_makes_another_edition(pair):
    conn = db.connect()
    every = {*pair, _book("doc_none", "ZQES-Q-104 b.pdf", None, NEW), _book("doc_twin", "ZQES-Q-104 c.pdf", "2019-05-23", OLD),
             _book("doc_paper", "ZQES-Q-104 d.pdf", "2020-01-01", OLD, role="CONTRACT_DOCUMENT")}  # fmt: skip
    assert [e["id"] for e in O.others(conn, {"doc_old"}, every)["doc_old"]] == ["doc_new"]
    with conn:
        conn.execute("UPDATE document_classification SET superseded_by = 'doc_new' WHERE document_id = 'doc_old'")
    assert "doc_old" not in {e["id"] for v in O.others(conn, every, every).values() for e in v}


def test_a_failed_look_leaves_the_page_standing(pair, monkeypatch):
    monkeypatch.setattr(O, "others", lambda *a: 1 / 0)
    p = _point("Total dry film thickness shall be at least 75 micrometers for one coat.")
    O.add_to([p], frozenset(pair))
    assert p["other_edition"] is None and p["_editions"] == []


def test_a_source_a_reply_cites_says_what_the_other_edition_says(pair, monkeypatch):
    coat = "Total dry film thickness shall be at least 75 micrometers for one coat."
    rows = [{"id": "e1", "document_id": "doc_old", "exact_quote": "3.2 " + coat, "locator": "3.2 Coating"},
            {"id": "e2", "document_id": "doc_old", "exact_quote": coat}]  # fmt: skip
    O.beside_sources(rows, {"e1"}, frozenset(pair))
    assert "2024-10-21" in rows[0]["other_edition"] and "105" in rows[0]["other_edition"] and "an engineer decides" in rows[0]["other_edition"]
    assert "other_edition" not in rows[1]  # the reply does not cite it
    hidden = [dict(rows[1], id="e1")]
    O.beside_sources(hidden, {"e1"}, frozenset({"doc_old"}))  # the other edition is not this reader's: no hint of it
    assert "other_edition" not in hidden[0]
    monkeypatch.setattr(O, "others", lambda *_a: 1 / 0)
    O.beside_sources(hidden, {"e1"}, frozenset(pair))  # a look that fails never fails the page
    assert "other_edition" not in hidden[0]


@pytest.mark.parametrize("read", [True, False])  # False: the reading of the scan failed and left nothing, the page's own words stay
def test_a_scanned_edition_is_read_from_its_ocr_words(pair, read):
    with db.connect() as conn:
        words = conn.execute("SELECT text FROM pages WHERE document_id = 'doc_old' AND page_no = 2").fetchone()[0]
        conn.execute("UPDATE pages SET text = ?, needs_ocr = 1 WHERE document_id = 'doc_new' AND page_no = 2", ("" if read else words,))
        conn.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no)"
                     " VALUES ('doc_new', 2, ?, 1, 'x', 'x', 1, 1, 1, 'x', 1)", (words if read else "",))  # fmt: skip
    row = {"id": "e1", "document_id": "doc_old", "exact_quote": "3.2 Total dry film thickness shall be at least 75 micrometers for one coat."}
    reading = {**row, "evidence_kind": "ai_reading"}
    O.beside_sources([row, reading], {"e1"}, frozenset(pair))
    assert "the same words stand there (page 2)" in row["other_edition"] and "other_edition" not in reading
