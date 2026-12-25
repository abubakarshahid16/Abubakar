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


@pytest.mark.parametrize(("quote", "said"), [
    ("The vessel shall be coated inside with two coats of the epoxy named in the sheet.", O.SAME),
    ("3.1 The vessel shall be coated inside with two coats of the epoxy named in the sheet.", O.SAME),
    ("Total dry film thickness shall be at least 75 micrometers for one coat.", O.OTHER_VALUES),
    ("The contractor shall keep the records of the site for five years after the handover.", O.OTHER_WORDS),
    ("The contractor should keep the records of the site for five years after the handover.", O.OTHER_VALUES),
    ("Welders are tested by an independent laboratory before the first joint is made.", O.NOT_FOUND),
])  # fmt: skip
def test_a_quoted_clause_beside_the_other_edition(quote, said):
    words = tuple(O._words(NEW))
    assert O.compare(quote, words, (2,) * len(words))["is"] == said


def test_a_few_words_say_nothing_and_an_empty_paper_holds_nothing():
    assert O.compare("two coats of epoxy", ("two", "coats", "of", "epoxy")) is None
    assert O.compare("The vessel shall be coated inside with two coats.", ())["is"] == O.NOT_FOUND


def test_the_note_names_both_dates_and_leaves_the_choice_to_an_engineer(pair):
    p = _point("Total dry film thickness shall be at least 75 micrometers for one coat.")
    O.add_to([p], frozenset(pair))
    assert "Quoted from the edition of 2019-05-23" in p["other_edition"] and "edition of 2024-10-21" in p["other_edition"]
    assert "an engineer decides" in p["other_edition"] and "page 2" in p["other_edition"]
    same = _point("The vessel shall be coated inside with two coats of the epoxy named in the sheet.", clause="3.1")
    O.add_to([same], frozenset(pair))
    assert "says the same there" in same["other_edition"] and "engineer" not in same["other_edition"]
    assert O.of_book("doc_old", [p, same]) == "edition of 2024-10-21: 1 quoted clause(s) the same, 1 not the same, to compare by an engineer: 3.2"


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
