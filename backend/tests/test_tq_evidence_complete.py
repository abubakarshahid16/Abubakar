"""The evidence check of a look-through: exceptions and referred clauses looked up by code, failed look-ups and open points said with their kind, a drawing found by the
number on its page. Invented values only."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest

from app import agentic_rag as R
from app import technical_query_complete as C


@pytest.mark.parametrize(("said", "found"), [
    ("Lids shall be red, except as required by this invented book.", True), ("Lids shall be red unless otherwise specified in the order.", True),
    ("Lids shall be red, or otherwise approved by the owner.", True), ("Lids shall be red, except the small ones.", False), ("Lids shall be red.", False),
])  # fmt: skip
def test_an_exception_that_points_elsewhere_is_seen(said, found):
    assert any(C.points_elsewhere(e) for _s, e in C.exceptions_in(said)) is found


def test_only_a_clause_named_as_one_is_followed():
    assert C.referred_in("7.6 Lids shall meet section 9.1.2 and paragraph 4.3, at 12.5 mm, see clause 9.1.2.") == ["9.1.2", "4.3"]


class _Run:
    """A look-through with two pages of one book: the deciding clause and the one its exception means."""

    def __init__(self, text: str) -> None:
        self.sources = [{"document_id": "book", "text": text, "locator": None}]
        self.context, self.readable, self.cancel, self.followed, self.asked = [], frozenset({"book"}), None, C.Followed(), []

    def _over(self, _cancel):
        return None

    def _search(self, query, within):
        self.asked.append((query, within))
        return [{"document_id": "book", "text": "9.1.2 Lids by the sea are blue."}]

    def add(self, _conn, hit):
        self.sources.append({**hit, "locator": None})
        return f"S{len(self.sources)}"

    def tool_clause(self, _conn, inp):
        self.asked.append(inp["clause"])
        self.add(None, {"document_id": "book", "text": f"{inp['clause']} An invented clause."})


def test_the_exception_is_searched_in_its_own_paper_with_the_clauses_subject_and_the_queries_title():
    run = _Run("7.6.6 Lids shall be red, except as required by this invented book.")
    got = C.follow_up(run, None, [1], "Blue lids")
    (query, within), = run.asked
    assert within == {"book"} and "Lids shall be red" in query and "Blue lids" in query and got.found[0][1] == ["S2"]
    assert "[S2]" in C.told(got, [], []) and C.open_text([], got) == ""
    C.follow_up(run, None, [1], "Blue lids")
    assert len(run.asked) == 1  # looked up once, also when the points are given again


def test_a_referred_clause_is_read_unless_it_was_and_the_number_of_lookups_is_bounded():
    run = _Run("7.6 Lids shall meet clause 9.1.2.")
    assert C.follow_up(run, None, [1], "t").found == [("[S1] sends to its clause 9.1.2", ["S2"])] and run.asked == ["9.1.2"]
    run = _Run("7.6 Lids shall meet " + " and ".join(f"clause 9.{n}" for n in range(1, 20)) + ".")
    got = C.follow_up(run, None, [1], "t")
    assert len(run.asked) == C.MOST_LOOKUPS and got.over == 19 - C.MOST_LOOKUPS


def test_an_open_point_says_why_and_only_a_failed_search_asks_for_one_more_round():
    points = [{"point": "The weight?", "answered": False, "open_because": C.CONTRACTOR}, {"point": "The paper?", "answered": False, "open_because": C.NOT_HELD},
              {"point": "An old reply?", "answered": False, "open_because": C.NO_REPLY}, {"point": "The rule?", "answered": False}, {"point": "Done", "answered": True}]  # fmt: skip
    assert [p["point"] for p in C.unfinished(points)] == ["The rule?"]
    left = C.open_text(points, C.Followed())
    assert "`to_submit`" in left and "never write that it does not exist" in left and "An old reply?" not in left and "Done" not in left


def _pages(*rows):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE pages(document_id, page_no, text)")
    conn.executemany("INSERT INTO pages VALUES(?,?,?)", rows)
    return conn


def test_a_drawing_inside_a_merged_file_is_found_by_the_number_on_its_page():
    conn = _pages(("merged", 7, "INVENTED LID DIAGRAM\nDRAWING NO.\nLID-QX \u2013 41-73 REV 2"), ("spec", 3, "as shown on LID-QX-41-73."),
                  ("spec", 4, "as shown on LID-QX-41-737 and LID-QX-41-73-2"), ("secret", 1, "DRAWING NO. LID-QX-41-73"))  # fmt: skip
    run = SimpleNamespace(readable=frozenset({"merged", "spec"}))
    own, named = R.Loop.pages_numbered(run, conn, "LID-QX-41-73")
    assert [(p["document_id"], p["page"]) for p in own] == [("merged", 7)] and [(p["document_id"], p["page"]) for p in named] == [("spec", 3)]
    assert R.Loop.pages_numbered(run, conn, "LID") == ([], []) and R.Loop.pages_numbered(run, conn, "lid diagram") == ([], [])
