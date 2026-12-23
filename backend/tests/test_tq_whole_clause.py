"""A clause that runs over a page is given whole (23 Dec 2026: only the first half of the contract's order of precedence was ever read, and which paper
controls stood in the second). Invented words only; no model, no network."""

from __future__ import annotations

import pytest

from app import technical_query_cited as TC

FIRST = """INVENTED AGREEMENT
11 PAPERS
11.1 Order of Papers
The invented papers are read together. If they differ, and subject to Sub-
Article 2.2 of this BOOK, the order of the invented papers is
Page 28 of 40"""
SECOND = """INVENTED AGREEMENT
29
as follows:
11.1.1 This BOOK
11.1.2 Drawing list
11.1.3 Pump papers of the shed
If they differ within one invented paper, the stricter one controls.
11.2 Notices
Invented notices are sent by post."""
PAGES = [(27, "10.4 Invented Tools\nTools are kept dry."), (28, FIRST), (29, SECOND), (30, "12 END\nNothing more.")]


def test_the_whole_clause_with_its_list_and_its_last_sentence():
    assert "stricter one controls" not in TC.find_clause(PAGES, "11.1")["text"]
    got = TC.whole_clause(PAGES, "11.1")
    assert got["text"].startswith("11.1 Order of Papers") and got["text"].endswith("the stricter one controls.")
    assert "Article 2.2 of this BOOK" in got["text"] and "11.1.2 Drawing list" in got["text"] and "Notices" not in got["text"]
    assert (got["page"], got["page_end"], got["shortened"]) == (28, 29, False)
    assert " ".join(got["text"].split()) in " ".join(f"{FIRST} {SECOND}".split())  # word for word as the pages print it


def test_a_neighbour_goes_on_over_the_page_but_without_its_sub_clauses_and_a_long_one_says_it_is_cut():
    near = TC.whole_clause(PAGES, "11.1", inside=False)
    assert near["text"].endswith("as follows:") and near["page_end"] == 29
    cut = TC.whole_clause(PAGES, "11.1", 150)
    assert cut["shortened"] and len(cut["text"]) <= 151
    assert TC.whole_clause(PAGES, "11.2")["text"] == "11.2 Notices\nInvented notices are sent by post." and TC.whole_clause(PAGES, "17.3") is None


@pytest.fixture
def paged(monkeypatch):
    monkeypatch.setattr(TC, "_part_pages", lambda _conn, _doc: PAGES)


def _found(text, page=28, **kw):
    return {"document_id": "d", "page_start": page, "page_end": page, "text": text, **kw}


def test_a_found_passage_that_stops_inside_a_sentence_at_the_foot_of_its_page_gets_its_rest(paged):
    half = "If they differ, and subject to Sub- Article 2.2 of this BOOK, the order of the invented papers is"
    got = TC.run_on(None, _found(half))
    assert got["page_end"] == 29 and got["text"].startswith(half) and got["text"].endswith("the stricter one controls.")
    assert got["text"] in " ".join(f"{FIRST} {SECOND}".split())


@pytest.mark.parametrize("passage", [
    _found("The invented papers are read together."),  # a whole sentence
    _found("INVENTED"),  # it stops at the top of the page: the next passage is there to be found
    _found("12 END", page=30),  # the last page
    _found("words that are not there"),
    _found("| cell | order of the invented papers is"),
    _found("the order of the invented papers is", cited="11.1"),
])  # fmt: skip
def test_any_other_passage_stays_as_it_was_found(paged, passage):
    assert TC.run_on(None, passage) == passage
