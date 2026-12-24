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


def test_the_exception_is_searched_in_its_own_paper_with_the_queries_subject_and_the_exceptions_words():
    run = _Run("7.6.6 Lids shall be red, except as required by this invented book.")
    got = C.follow_up(run, None, [1], "Blue lids")
    (query, within), = run.asked
    assert within == {"book"} and query == "Blue lids except as required by this invented book" and got.found[0][1] == ["S2"]
    assert "[S2]" in C.told(got, [], []) and C.open_text([], got) == ""
    C.follow_up(run, None, [1], "Blue lids")
    bare = _Run("7.6.6 Lids shall be red, except as required by this invented book.")
    C.follow_up(bare, None, [1], "")
    assert "Lids shall be red" in bare.asked[0][0]  # no subject line: the whole sentence
    assert len(run.asked) == 1  # looked up once, also when the points are given again


def test_the_forbidden_thing_is_searched_too_after_the_exception_itself():
    run = _Run("7.6.6 Blue lids are not allowed, except as required by this invented book.")
    got = C.follow_up(run, None, [1], "Gate lids")
    assert [q for q, _within in run.asked] == ["Gate lids except as required by this invented book", "Gate lids Blue lids"]
    assert 'forbids "Blue lids"' in got.found[-1][0]
    assert C.forbidden("Lids shall be red, except as noted.", "except as noted") == ""
    contract = _Run("7.6.6 Blue lids are not allowed, except as required by this invented book.")
    contract.sources[0]["label"] = "contract: invented terms"
    C.follow_up(contract, None, [1], "Gate lids")
    assert len(contract.asked) == 1


@pytest.mark.parametrize("label, read", [("standard: an invented book", C.HITS), ("contract: invented terms", C.GENERAL_HITS)])
def test_all_passages_of_a_standards_exception_are_read_and_few_of_the_contracts_general_terms(label, read):
    run = _Run("7.6.6 Lids shall be red, except as required by this invented book.")
    run.sources[0]["label"] = label
    run._search = lambda _query, _within: [{"document_id": "book", "text": f"9.{n} A lid."} for n in range(12)]
    assert len(C.follow_up(run, None, [1], "Blue lids").found[0][1]) == read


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
    assert "ask for it when" in left and "never write that it does not exist" in left and "An old reply?" not in left and "Done" not in left


def _pages(*rows):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE pages(document_id, page_no, text)")
    conn.execute("CREATE TABLE page_ocr(document_id, page_no, text, error)")
    conn.executemany("INSERT INTO pages VALUES(?,?,?)", rows)
    return conn


def test_a_drawing_inside_a_merged_file_is_found_by_the_number_on_its_page():
    conn = _pages(("merged", 7, "INVENTED LID DIAGRAM\nDRAWING NO.\nLID-QX \u2013 41-73 REV 2"), ("spec", 3, "as shown on LID-QX-41-73."),
                  ("spec", 4, "as shown on LID-QX-41-737 and LID-QX-41-73-2"), ("secret", 1, "DRAWING NO. LID-QX-41-73"))  # fmt: skip
    run = SimpleNamespace(readable=frozenset({"merged", "spec"}))
    own, named = R.Loop.pages_numbered(run, conn, "LID-QX-41-73")
    assert [(p["document_id"], p["page"]) for p in own] == [("merged", 7)] and [(p["document_id"], p["page"]) for p in named] == [("spec", 3)]
    assert R.Loop.pages_numbered(run, conn, "LID") == ([], []) and R.Loop.pages_numbered(run, conn, "lid diagram") == ([], [])


def test_a_scanned_drawing_is_found_by_its_recognised_text_and_running_text_is_no_title_block():
    conn = _pages(("merged", 7, "x"), ("merged", 8, "x"), ("merged", 9, "x"), ("spec", 3, "Lids shall follow this document notwithstanding LID-QX-41-73."))
    conn.execute("INSERT INTO page_ocr VALUES('merged', 7, ?, NULL)", ("a lid " * 60 + "LID-QX-41-73 ROW-ZB-11-22",))  # its frame prints a number of another family too
    conn.execute("INSERT INTO page_ocr VALUES('merged', 8, ?, NULL)", ("a list " * 60 + "LID-QX-41-73 LID-QX-41-74",))  # a list has several at its edge
    conn.execute("INSERT INTO page_ocr VALUES('merged', 9, ?, NULL)", ("a lid " * 60 + "LID-QX-41-73 ROW-ZB-11-22",))  # an exact copy: once
    own, named = R.Loop.pages_numbered(SimpleNamespace(readable=frozenset({"merged", "spec"})), conn, "LID-QX-41-73")
    assert [p["page"] for p in own] == [7] and [p["page"] for p in named] == [8, 3]


def test_a_clause_that_only_has_neighbours_here_is_not_called_found():
    run = _Run("7.6 Lids shall meet clause 9.4.")
    run.tool_clause = lambda _conn, inp: run.add(None, {"document_id": "book", "text": "9.3 An invented neighbour."})
    got = C.follow_up(run, None, [1], "t")
    assert got.found == [] and got.nothing == ["[S1] sends to its clause 9.4"] and "is open" in C.open_text([], got)
    assert C.referred_in("Lids shall meet section 5.2.1 of Invented Book 9 and section 4.1 of this book.") == ["4.1"]


def test_the_last_round_never_takes_away_a_point_that_was_answered():
    from app import technical_query_agent as TA

    run = TA.Investigation.__new__(TA.Investigation)
    run.result, run.asked_last, run.sources, run.plans, run.followed, run.failed = TA.Result(), True, [], {}, C.Followed(), {}
    run.looked, run.looked_pages, run.readable, run.title = {}, set(), frozenset(), ""
    done, still = {"point": "Which plan?", "sources": [1], "answered": True}, {"point": "Which lid?", "sources": [], "answered": False}
    run.result.points = [done, still]
    run._completed = lambda _route: ""
    run.on_finish({"points": [{"point": "Which lid?", "sources": [], "answered": False, "open_because": C.CONTRACTOR}]})
    assert [(p["point"], p["answered"]) for p in run.result.points] == [("Which lid?", False), ("Which plan?", True)] and run.result.points[0]["open_because"] == C.CONTRACTOR
    run.on_finish({"points": []})
    assert len(run.result.points) == 2


def _library(conn, *books: tuple[str, str, str]) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS documents (id TEXT, filename TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS document_classification (document_id TEXT, document_number TEXT, title TEXT)")
    for n, (filename, number, title) in enumerate(books):
        conn.execute("INSERT INTO documents VALUES(?, ?)", (f"d{n}", filename))
        conn.execute("INSERT INTO document_classification VALUES(?, ?, ?)", (f"d{n}", number, title))


def test_code_says_not_held_only_after_a_look_that_could_have_found_the_paper(monkeypatch):
    from contextlib import nullcontext

    from app import db
    from app.config import settings

    assert not C.truly_not_held("Spring Locking Handbook")  # off: nothing is said
    monkeypatch.setattr(settings, "technical_query_not_held_look_enabled", True)
    conn = _pages(("d0", 1, "The lids follow the Hinge Philosophy and LID-QX-41-74."), ("d3", 40, "SPRING LOCKING PHILOSOPHY\nGeneral."), ("d4", 2, "CONTENTS\nLid Paint Philosophy ..... 9"),
                  ("d5", 1, "Bolt Philosophy: please confirm."), ("d6", 1, "DRAWING NO: LID-QX-41-73"),
                  ("d3", 60, "SPX-9310-0001 Rev 0\nSPECIFICATION FOR PAINT OF LIDS"), ("d1", 9, "2.1 References\nNFPA 924\nLatch Philosophy\nmore"),
                  ("d3", 70, "LID LINING DATA SHEET\nTag 1"), ("d3", 71, "LID PRESSURE CALCULATION\n1 Input"), ("d3", 72, "DATASHEET FOR LID HINGES\nTag 2"),
                  ("d3", 73, "QXSPEC\u2011LL\u2011001 Invented Specification for Lid Seals and their Coating Rev 2\nGeneral"),
                  ("d3", 74, "REFERENCE DRAWINGS\nLID-QX-51-80 LID PLAN\nLID-QX-51-81 LID SECTION\nLID-QX-51-82 LID DETAIL\nDRAWING NO. LID-QX-51-73 REV 1"),
                  ("d3", 90, "REFERENCE DRAWINGS\nLID-QX-81-80\nLID-QX-81-81\nLID-QX-81-82\n1. WELDING AS PER ASME IX\nDOCUMENT NO.: LID-QX-81-73"),
                  ("d3", 91, "Specification for crank paint\nSPX-7310\nRev 0"), ("d3", 97, "DRAWING NO. P101 REV 1"), ("d3", 96, "DRAWING NO. LID-QX-13-73R1\nLAYOUT"), ("d3", 92, "1. FOR HINGES SEE NOTE 3\nLID-QX-91-73 REV 1"), ("d10", 1, "LAYOUT\nLID-QX-31-73"),
                  ("d3", 93, "1. WELDING AS PER ASME IX DOCUMENT NO. LID-QX-21-73 REV 1 SHEET 1"), ("d3", 94, "Specification for crank paint LID-QX-11-73 Rev 0\nGeneral"),
                  ("d3", 95, "REFERENCE DRAWINGS\nHinges\nLID-QX-12-73\nLayout"),
                  ("d3", 80, "Bidder question 4\nRef 1: LATCH DESIGN CRITERIA &\n(Doc No: QXCN-0006)\nPlease confirm."),
                  ("d3", 81, "Procedures\nQXP-3414 Lids\nQXP-3415 Bolts\nQXP-3416 Keys\n"),
                  ("d3", 82, "A waiver is asked for as per QXP 3415 and\nTHE COATING SHALL BE AS PER PROJECT\nDOC. NO. QXLS-0231."),
                  ("d3", 83, "REFERENCE DRAWINGS\nLID-QX-61-80 PLAN\nLID-QX-61-81 SECTION\nLID-QX-61-82 DETAIL\nDRAWING NO. REV\nLID-QX-61-73 1"),
                  ("d3", 84, "LID-QX-71-80 LID-QX-71-81 LID-QX-71-82 DOCUMENT LQX-011-05 SHEET"))  # fmt: skip
    _library(conn, ("Lid Coating Philosophy.pdf", "", ""), ("SAES-Q-901.pdf", "SAES-Q-901", ""), ("LIDSPEC-77_Rev2.pdf", "", ""), ("volume 2.pdf", "", ""), ("volume 3.pdf", "", ""),
             ("TQ-00012 Bolt Philosophy.pdf", "", ""), ("merged.pdf", "", ""), ("AB123456.pdf", "", ""), ("Lid Pump Data Sheets.pdf", "", ""), ("HingeLockCalculation.pdf", "", ""), ("CFC-00012-ATTACHMENT_1.pdf", "", ""))  # fmt: skip
    monkeypatch.setattr(db, "connect", lambda: nullcontext(conn))
    # only mentioned: in another paper, in a list of contents, in a query about it
    for absent in ("Hinge Philosophy", "SAES-Q-902", "LID-QX-41-75", "Lid Paint Philosophy", "Bolt Philosophy", "Lid specification LIDSPEC-78", "NFPA 924", "Latch Philosophy", "Latch design criteria", "Latch design criteria QXCN-0006", "QXP-3415"):
        assert C.truly_not_held(absent), absent
    for held in ("Lid Coating Philosophy", "The Lid Coating Philosophy document, Rev 3", "Lid Coating Philosophy (SAES-Q-902)", "Project specification for lid coating", "SAES-Q-901", "LID-QX-41-73", "Lid specification LIDSPEC-77",
                 "Drawing AB123456, lid general arrangement", "Spring Locking Philosophy", "Lid paint specification SPX-9310-0001", "Lid pump datasheet", "Hinge lock calculations", "LID-QX-51-73", "LID-QX-61-73", "LID-QX-81-73", "Latch grease specification SPX-7310", "LID-QX-91-73", "LID-QX-31-73", "P101R1", "P101-R1", "LID-QX-13-73R1", "LID-QX-41-73_Rev1", "Drawing LID-QX-41-73-R1", "LID-QX-41-73_Rev.1", "LID-QX-21-73", "LID-QX-11-73", "LID-QX-12-73", "LQX-011-05", "Lid lining data sheet", "Lid lining datasheet", "Lid pressure calculations",
                 "Lid hinges data sheet", "Lid seal specification QXSPEC-LL-001"):  # fmt: skip
        assert not C.truly_not_held(held), held
    for no_name in ("", None, "none", "unknown", "Not applicable", "not named", "the contract", "Schedule Q, lid design basis", "philosophy"):
        assert not C.truly_not_held(no_name), no_name
