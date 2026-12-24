"""The scope clause of a paper, its tables, and the paper that rules a kind of request (`app/paper_governs.py`). Invented papers."""

from __future__ import annotations

import pytest

from app import paper_covers as P
from app import paper_governs as G
from app.config import settings
from app.db import connect
from tests.test_paper_covers import _company, _paper, conn  # noqa: F401 - the same library and helpers


def _role(doc: str, role: str, title: str | None = None) -> None:
    with connect() as c:
        c.execute("INSERT INTO document_classification (document_id, document_role, title, suggested_by) VALUES (?, ?, ?, 'test')", (doc, role, title))


CLAUSE = """1.1 This standard defines the minimum mandatory requirements governing the design and installation of made-up pumps
excluding sunken pumps that are covered by SAES-Z-998.
1.2 This standard does not apply to:
a) Pumps for toys.
b) Pumps on wheels, see SAES-Z-997.
1.3 The index is worked out each year."""


def test_the_scope_clause_ends_at_the_next_heading_and_runs_over_the_page():
    lines = ["1 Scope", "This standard covers painted gates.", "It does not cover", "Page foot"]
    assert G.scope_clause(lines[:3], 0, ["toy gates.", "2", "Conflicts and Deviations", "Any conflict ..."]) == (
        "This standard covers painted gates.\nIt does not cover\n\f\ntoy gates.", False)  # fmt: skip


def test_numbered_points_of_a_list_do_not_end_the_clause():
    """Cut there, "It does not apply to:" would stand alone and what is left out would be lost unsaid."""
    lines = ["1 Scope", "It does not apply to:", "1. Toy pumps", "2. Wheel Pumps", "3. Fire pumps.", "2 Fire Pumps", "3 Paint Rules"]
    assert G.scope_clause(lines, 0) == ("It does not apply to:\n1. Toy pumps\n2. Wheel Pumps\n3. Fire pumps.", False)


def test_the_references_end_the_clause_though_their_number_follows_a_point():
    lines = ["1 Scope", "It does not apply to:", "1. Toy pumps.", "2 References", "SAES-Z-998"]
    assert G.scope_clause(lines, 0) == ("It does not apply to:\n1. Toy pumps.", False)


@pytest.mark.parametrize("line", ["general requirements", "references", "Conflicts with the yard rules.", "conflicts between the yard rules.", "definitions given in the yard book.", "applicable codes and standards.", "2. Intent and Exclusions"])
def test_a_line_of_running_text_or_a_part_on_exclusions_does_not_end_the_clause(line):
    lines = ["1 Scope", "This standard covers gates and their", line, "It does not apply to toy gates.", "3 Paint Rules"]
    text, is_cut = G.scope_clause(lines, 0)
    assert text.endswith("It does not apply to toy gates.") and is_cut is False


@pytest.mark.parametrize("lines", [
    ["It does not apply to toy gates wider than", "12 Metres", "and wheel gates."],
    ["It does not apply to the following:", "1. Toy pumps", "3. Wheel Pumps", "2 References"],
])  # fmt: skip
def test_a_clause_that_may_go_on_is_said_to(lines):
    assert G.scope_clause(["1 Scope", *lines], 0)[1] is True


def test_a_remark_before_the_first_point_does_not_end_the_list():
    lines = ["1 Scope", "It does not apply to the following", "(gates of the yard only)", "1. Toy Pumps", "2. Wheel Pumps.", "1.9", "II", "2 References"]
    assert G.scope_clause(lines, 0) == ("\n".join(lines[1:5]), False)


def test_a_clause_whose_end_was_not_found_or_is_too_long_is_marked():
    assert G.scope_clause(["Scope", "This standard covers iron gates, but not:"], 0)[1] is True
    text, is_cut = G.scope_clause(["Scope", *["words of the invented yard"] * 400, "2 References"], 0)
    assert (len(text), is_cut) == (G.CLAUSE_CHARS, True)
    text, is_cut = G.scope_clause(["Scope", *["x" * (G.CLAUSE_CHARS // 2)] * 2, "2 References"], 0)
    assert (len(text), is_cut) == (G.CLAUSE_CHARS, True)


def test_a_paper_does_not_point_to_itself_and_a_short_number_is_read_with_its_family(conn):  # noqa: F811
    _paper("w", "QWEP-41.pdf", ["x"])
    _company("w", "QWEP-41")
    _paper("a", "SAES-Z-999.pdf", ["1 Scope\nThis standard SAES-Z-999 covers iron gates of the yard, see QWEP-41, but not"])
    P.read(conn, "w")
    _read(conn, "a")
    got = G.scopes(["a"], allowed={"w", "a"})["a"]
    assert {x["number"]: x["document_ids"] for x in got["points_to"]} == {"SAES-Z-999": [], "QWEP-41": ["w"]}
    assert G._named_in("see SAES-Z-\n998 and 999999X-9999-JSS-\n9999-0002.", frozenset()) == ["999999X-9999-JSS-9999-0002", "SAES-Z-998"]
    assert got["cut"] is True  # the paper ends there: more may follow


def test_tables_are_the_captions_and_not_the_lists_mentions_or_change_notes():
    pages = [
        (1, "Summary of Changes\nTable 1 - Invented gate sizes\nModification"),
        (2, "Contents\nTable 1 - Invented gate sizes"),
        (3, "Table 1 shall be used for all gates.\nTable 2"),
        (4, "Table 1 - Invented gate sizes\nTable 2\nPaint for gates"),
        (5, "Table 1 (Cont'd)"),
    ]
    assert G.tables_of(pages) == [
        {"table": "Table 1", "title": "Invented gate sizes", "page": 4, "guessed": False}, {"table": "Table 2", "title": "Paint for gates", "page": 4, "guessed": True}]  # fmt: skip


def test_the_facts_are_given_with_the_held_papers_they_point_to(conn):  # noqa: F811
    _paper("a", "SAES-Z-999.pdf", ["1 Scope\n" + CLAUSE + "\n2 References", "Table 1 - Invented pump sizes"])
    _paper("b", "SAES-Z-998.pdf", ["1 Scope\nThis standard covers the invented sunken pumps of the made-up yard and their paint."])
    _paper("c", "New.pdf", ["x"])
    for doc in ("a", "b"):
        _role(doc, "COMPANY_STANDARD")
        P.read(conn, doc)
    got = G.scopes(["a", "c"], allowed={"a", "b", "c"})
    assert (got["a"]["clause"], got["a"]["guessed"]) == ([{"page": 1, "text": CLAUSE}], False)
    assert got["a"]["points_to"] == [{"number": "SAES-Z-997", "document_ids": []}, {"number": "SAES-Z-998", "document_ids": ["b"]}]
    assert got["a"]["tables"] == [{"table": "Table 1", "title": "Invented pump sizes", "page": 2, "guessed": False}]
    assert got["c"]["read"] is False and got["c"]["clause"] is None and got["c"]["tables"] is None


def test_a_paper_the_caller_may_not_open_is_not_named(conn):  # noqa: F811
    _paper("a", "SAES-Z-999.pdf", ["1 Scope\n" + CLAUSE])
    _paper("b", "SAES-Z-998.pdf", ["x"])
    for doc in ("a", "b"):
        _role(doc, "COMPANY_STANDARD")
        P.read(conn, doc)
    assert G.scopes(["a", "b"], allowed={"a"})["a"]["points_to"][1] == {"number": "SAES-Z-998", "document_ids": []}
    assert "b" not in G.scopes(["a", "b"], allowed={"a"})


def test_the_paper_that_rules_a_kind_of_request(conn):  # noqa: F811
    _paper("w", "QWEP-41.pdf", ["Purpose\nThis invented procedure explains how a request is written, sent and answered."])
    _company("w", "QWEP-41")
    for n in range(3):
        _paper(f"s{n}", f"SAES-Z-99{n}.pdf", ["Any deviation from this standard shall follow internal procedure QWEP-41."])
        _role(f"s{n}", "COMPANY_STANDARD")
    _paper("i", "Plan.pdf", ["x"])
    _role("i", "CONTRACT_DOCUMENT", "Interface Management Plan")
    _paper("m", "Harbour.pdf", ["x"])
    _role("m", "COMPANY_STANDARD", "Yards with Marine Interface")
    _paper("p", "Sheet.pdf", ["x"])
    _role("p", "CONTRACT_DOCUMENT", "Yard interface points")  # a drawing's title: no plan or procedure
    ids = {"p", "w", "s0", "s1", "s2", "i", "m"}
    for doc in ids:
        P.read(conn, doc)
    (first,) = G.procedures_for("waiver", allowed=ids)
    assert (first["document_id"], first["why"], first["named_by"], first["request"]) == ("w", "named", 3, "deviation")
    assert [r["document_id"] for r in G.procedures_for("interface", allowed=ids)] == ["i"]
    assert G.procedures_for("waiver", allowed=ids - {"w"}) == []
    assert G.procedures_for("waiver", allowed=ids - {"s0"}) == []  # two papers only: a rule of their own
    assert G.procedures_for("weather", allowed=ids) == []


def test_a_contract_paper_is_found_by_a_clause_headed_so_with_its_page(conn):  # noqa: F811
    _role_first = [("1.1", 1, "1.1 Deviation Requests"), ("1.2", 1, "1.2 Any change request is written on the made-up form of the yard and sent to the gate.")]
    _paper("k", "Terms.pdf", ["1.1 Deviation Requests\n1.2 Any change request is written on the made-up form of the yard and sent to the gate."], chunks=_role_first)
    _role("k", "CONTRACT_DOCUMENT", "Invented terms")
    P.read(conn, "k")
    (row,) = G.procedures_for("deviation", allowed={"k"})
    assert (row["why"], row["clause"], row["page"], row["guessed"]) == ("clause", "1.1", 1, True)
    assert G.procedures_for("change", allowed={"k"}) == []  # a sentence is no heading


def test_the_switch_off_gives_nothing(conn, monkeypatch):  # noqa: F811
    _paper("a", "SAES-Z-999.pdf", ["1 Scope\n" + CLAUSE])
    P.read(conn, "a")
    monkeypatch.setattr(settings, "paper_covers_enabled", False)
    assert G.scopes(["a"], allowed={"a"})["a"]["clause"] is None
    assert G.procedures_for("waiver", allowed={"a"}) == []


def test_a_short_family_among_papers_the_reader_may_not_open_is_not_hinted_at(conn):  # noqa: F811
    _paper("w", "QWEP-41.pdf", ["x"])
    with connect() as c:
        c.execute("INSERT INTO document_classification (document_id, document_role, document_number, suggested_by) VALUES ('w', 'CONTRACT_DOCUMENT', 'QWEP-41', 'test')")
    for n in range(3):
        _paper(f"s{n}", f"SAES-Z-99{n}.pdf", ["1 Scope\nThis standard covers made-up pumps except toy pumps of QWEP-41.\n2 References\n"
                                              "Any deviation from this standard shall follow internal procedure QWEP-41."])  # fmt: skip
        _role(f"s{n}", "COMPANY_STANDARD")
    _paper("h", "QWEP-1.pdf", ["x"])
    _company("h", "QWEP-1")
    mine = {"w", "s0", "s1", "s2"}
    for doc in (*mine, "h"):
        P.read(conn, doc)
    assert G.procedures_for("waiver", allowed=mine) == []
    assert G.scopes(["s0"], allowed=mine)["s0"]["points_to"] == []
    assert [r["document_id"] for r in G.procedures_for("waiver", allowed=mine | {"h"})] == ["w"]


def _read(conn, *docs, role="COMPANY_STANDARD"):
    for doc in docs:
        _role(doc, role)
        P.read(conn, doc)


def test_the_scope_clause_is_read_and_not_an_introduction_before_it(conn):  # noqa: F811
    _paper("a", "SAES-Z-999.pdf", ["Introduction\nThis standard describes the history of the invented harbour and its owners.\n"
                                   "Scope\nThis standard covers the painted gates of the made-up yard and nothing more."])  # fmt: skip
    _paper("b", "SAES-Z-998.pdf", ["Scope: This procedure covers painted fences of the made-up yard, old and new.\nIt does not apply to toy fences."])
    _read(conn, "a", "b")
    got = G.scopes(["a", "b"], allowed={"a", "b"})
    assert [x["text"] for x in got["a"]["clause"]] == ["This standard covers the painted gates of the made-up yard and nothing more."]
    assert [x["text"] for x in got["b"]["clause"]] == ["This procedure covers painted fences of the made-up yard, old and new.\nIt does not apply to toy fences."]


def test_each_part_of_the_clause_has_its_page_and_no_page_head(conn):  # noqa: F811
    head = "Invented Yard Book\nMay 2020 Page {} of 9\n"
    _paper("a", "SAES-Z-999.pdf", ["Cover", head.format(2) + "Scope\nThis standard covers painted gates of the yard.\nIt does not cover:\na) Iron gates.",
                                   head.format(3) + "b) Toy gates.\n2 References", head.format(4) + "x"])  # fmt: skip
    _read(conn, "a")
    got = G.scopes(["a"], allowed={"a"})["a"]
    assert got["clause"] == [{"page": 2, "text": "This standard covers painted gates of the yard.\nIt does not cover:\na) Iron gates."}, {"page": 3, "text": "b) Toy gates."}]
    assert got["cut"] is False


def test_what_was_read_from_a_scan_or_is_no_plain_scope_is_guessed(conn):  # noqa: F811
    _paper("a", "SAES-Z-999.pdf", ["", ""])
    words = ["Scope\nThis standard covers painted gates of the yard.\nAny deviation from this standard shall follow SAES-Z-990.", "Table 1 - Invented gate sizes"]
    with connect() as c:
        for n, text in enumerate(words, 1):
            c.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no)"
                      " VALUES ('a', ?, ?, ?, 'x', 'x', 1, 1, 0, 'now', 1)", (n, text, len(text)))  # fmt: skip
    _paper("b", "SAES-Z-998.pdf", ["Introduction\nThis standard describes the painted gates of the invented harbour."])
    _read(conn, "a", "b")
    got = G.scopes(["a", "b"], allowed={"a", "b"})
    assert (got["a"]["guessed"], got["a"]["tables"][0]["guessed"], got["b"]["guessed"]) == (True, True, True)
    assert '"guessed": true' in conn.execute("SELECT follows_json FROM paper_governs WHERE document_id = 'a'").fetchone()[0]


def test_a_clause_that_runs_on_into_a_scan_is_guessed(conn):  # noqa: F811
    _paper("a", "SAES-Z-999.pdf", ["1 Scope\nThis standard covers iron gates of the yard. It does not apply to:", ""])
    with connect() as c:
        c.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no)"
                  " VALUES ('a', 2, 'a) Toy gates.', 1, 'x', 'x', 1, 1, 0, 'now', 1)")  # fmt: skip
    _read(conn, "a")
    got = G.scopes(["a"], allowed={"a"})["a"]
    assert (got["clause"][1], got["guessed"]) == ({"page": 2, "text": "a) Toy gates."}, True)


def test_the_lines_of_a_changed_file_are_not_given(conn):  # noqa: F811
    _paper("w", "SAES-Z-990.pdf", ["x"])
    _paper("a", "SAES-Z-999.pdf", ["1 Scope\n" + CLAUSE])
    for n in range(3):
        _paper(f"s{n}", f"SAES-Z-98{n}.pdf", ["x", "Any deviation from this standard shall follow SAES-Z-990."])
    _read(conn, "w", "a", "s0", "s1", "s2")
    ids = {"w", "a", "s0", "s1", "s2"}
    (row,) = G.procedures_for("deviation", allowed=ids)
    assert (row["document_id"], row["page"], [(x["document_id"], x["page"]) for x in row["named_at"]]) == ("w", None, [("s0", 2), ("s1", 2), ("s2", 2)])
    with connect() as c:
        c.execute("UPDATE documents SET sha256 = 'new' || id WHERE id IN ('a', 's1')")
    assert G.scopes(["a"], allowed=ids)["a"]["read"] is False
    assert G.procedures_for("deviation", allowed=ids) == []


def _three(conn, sentence):
    for n in range(3):
        _paper(f"s{n}", f"SAES-Z-98{n}.pdf", [sentence])
    _read(conn, "s0", "s1", "s2")
    return {"s0", "s1", "s2"}


def test_a_second_number_only_a_hidden_paper_makes_readable_changes_nothing(conn):  # noqa: F811
    _paper("w", "SAES-Z-990.pdf", ["x"])
    _read(conn, "w")
    ids = _three(conn, "Any deviation from this standard shall follow SAES-Z-990 and the form QWEP-7.") | {"w"}
    before = G.procedures_for("waiver", allowed=ids)
    assert [r["document_id"] for r in before] == ["w"]
    _paper("h", "QWEP-1.pdf", ["x"])
    _company("h", "QWEP-1")
    for doc in (*ids, "h"):
        P.read(conn, doc)
    assert G.procedures_for("waiver", allowed=ids) == before
    assert G.procedures_for("waiver", allowed=ids | {"h"}) == []  # who sees both numbers: which of them rules is not said


@pytest.mark.parametrize("sentence", [
    "Dimensional deviations of the shaft shall be in accordance with SAES-Z-990.",
    "Deviations from the requirements in accordance with SAES-Z-990 shall not be allowed.",
    "Any deviation from this standard is described in accordance with SAES-Z-990.",
])  # fmt: skip
def test_a_size_that_deviates_and_a_deviation_not_allowed_send_nobody_anywhere(conn, sentence):  # noqa: F811
    _paper("w", "SAES-Z-990.pdf", ["x"])
    _read(conn, "w")
    assert G.procedures_for("deviation", allowed=_three(conn, sentence) | {"w"}) == []


def test_a_voltage_that_varies_is_no_change_request():
    assert G.follows_of([(1, "Voltage variations shall be in accordance with SAES-Z-990.")]) == []
    assert G.follows_of([(1, "Any variation order shall be in accordance with SAES-Z-990.")])[0]["request"] == "change"


def test_copies_of_one_paper_are_one_voice(conn):  # noqa: F811
    _paper("w", "SAES-Z-990.pdf", ["x"])
    for n in range(3):
        _paper(f"s{n}", f"SAES-Z-980_{n}.pdf", ["Any deviation from this standard shall follow SAES-Z-990."])
        with connect() as c:
            c.execute("INSERT INTO document_classification (document_id, document_role, document_number, suggested_by) VALUES (?, 'COMPANY_STANDARD', 'SAES-Z-980', 'test')", (f"s{n}",))
        P.read(conn, f"s{n}")
    _read(conn, "w")
    assert G.procedures_for("deviation", allowed={"w", "s0", "s1", "s2"}) == []


def test_the_best_shown_comes_first_and_a_hidden_plan_never(conn):  # noqa: F811
    for doc, title in (("a", "Interface Diagram of the process plan"), ("b", "Interface notes"), ("c", "Interface Management Plan"), ("h", "Interface Control Plan"),
                       ("d", "Clarification Procedure"), ("e", "Bid Clarification Management")):  # fmt: skip
        _paper(doc, f"{doc}.pdf", ["x"])
        _role(doc, "CONTRACT_DOCUMENT", title)
        P.read(conn, doc)
    _paper("t", "Deviation Procedure.pdf", ["x"])  # no recorded title: only its file name says so
    _paper("u", "u.pdf", ["x"])
    _role("t", "CONTRACT_DOCUMENT")
    _role("u", "CONTRACT_DOCUMENT", "Deviation Procedure")
    _paper("w", "SAES-Z-990.pdf", ["x"])
    _read(conn, "w")
    ids = set("abcdetuw") | _three(conn, "Any deviation from this standard shall follow SAES-Z-990.")
    for doc in "tu":
        P.read(conn, doc)
    assert [r["document_id"] for r in G.procedures_for("interface", allowed=ids)] == ["c"]
    assert [r["document_id"] for r in G.procedures_for("clarification", allowed=ids)] == ["d"]
    rows = G.procedures_for("deviation", allowed=ids)
    assert [(r["document_id"], r["why"], r["guessed"]) for r in rows] == [("w", "named", False), ("u", "title", False), ("t", "title", True)]
    assert [r["document_id"] for r in G.procedures_for("deviation", allowed=ids, limit=1)] == ["w"]


@pytest.mark.parametrize("words, kind", [("TQ 12", "clarification"), ("an RFI", "clarification"), ("engineering query", "clarification"), ("CFC", "change"),
    ("request for change", "change"), ("field change", "change"), ("variation", "change"), ("NCR", "nonconformance"),
    ("Clarification: interface level of the separator", "clarification"), ("the weather", None)])  # fmt: skip
def test_the_words_people_use_for_a_request(words, kind):
    assert G.request_of(words) == kind


def test_a_sentence_after_a_table_number_is_no_title_and_two_tables_of_one_number_are_both_given():
    pages = [(1, "Table 2\nThe gates of the yard are painted each year."), (2, "Table 3. Gates of the yard are painted green each year."),
             (3, "Table 1 - Invented gate sizes\nTable 4, 13, details:"), (4, "Table 1 - Invented gate sizes"), (9, "Table 1 - Paint of the annex")]  # fmt: skip
    assert [(t["title"], t["page"]) for t in G.tables_of(pages)] == [("Invented gate sizes", 3), ("Paint of the annex", 9)]


def test_a_table_of_an_older_shape_is_made_again(conn):  # noqa: F811
    _paper("a", "SAES-Z-999.pdf", ["1 Scope\n" + CLAUSE])
    with connect() as c:
        c.execute("CREATE TABLE paper_governs (document_id TEXT PRIMARY KEY, clause TEXT)")
    assert G.scopes(["a"], allowed={"a"})["a"]["read"] is False
    _read(conn, "a")
    assert G.scopes(["a"], allowed={"a"})["a"]["read"] is True


def test_a_page_number_line_printed_once_is_no_part_of_the_clause():
    assert G.scope_clause(["Scope", "This standard covers painted", "Yard Book Page 3 of 9", "gates."], 0)[0] == "This standard covers painted\ngates."


def test_a_paper_that_names_itself_is_not_one_of_those_that_send_there(conn):  # noqa: F811
    sentence = "Any deviation from this standard shall follow SAES-Z-990."
    _paper("w", "SAES-Z-990.pdf", ["x", sentence])
    _paper("s0", "SAES-Z-980.pdf", [sentence])
    _paper("s1", "SAES-Z-981.pdf", [sentence])
    _read(conn, "w", "s0", "s1")
    assert G.procedures_for("deviation", allowed={"w", "s0", "s1"}) == []


def test_where_a_scan_and_a_typed_page_say_it_a_hidden_paper_changes_nothing(conn):  # noqa: F811
    _paper("w", "SAES-Z-990.pdf", ["x"])
    scan = "Any deviation from this standard shall follow SAES-Z-990 and the form QWEP-7."
    for n in range(3):
        _paper(f"s{n}", f"SAES-Z-98{n}.pdf", ["", "Any deviation from this standard shall follow SAES-Z-990."])
        with connect() as c:
            c.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no)"
                      " VALUES (?, 1, ?, 1, 'x', 'x', 1, 1, 0, 'now', 1)", (f"s{n}", scan))  # fmt: skip
    _read(conn, "w", "s0", "s1", "s2")
    ids = {"w", "s0", "s1", "s2"}
    before = G.procedures_for("deviation", allowed=ids)
    assert (before[0]["guessed"], [x["page"] for x in before[0]["named_at"]]) == (False, [2, 2, 2])
    _paper("h", "QWEP-1.pdf", ["x"])
    _company("h", "QWEP-1")
    for doc in (*ids, "h"):
        P.read(conn, doc)
    assert G.procedures_for("deviation", allowed=ids) == before


def test_only_scans_send_there_and_it_is_guessed(conn):  # noqa: F811
    _paper("w", "SAES-Z-990.pdf", ["x"])
    for n in range(3):
        _paper(f"s{n}", f"SAES-Z-98{n}.pdf", [""])
        with connect() as c:
            c.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no)"
                      " VALUES (?, 1, 'Any deviation shall follow SAES-Z-990.', 1, 'x', 'x', 1, 1, 0, 'now', 1)", (f"s{n}",))  # fmt: skip
    _read(conn, "w", "s0", "s1", "s2")
    (row,) = G.procedures_for("deviation", allowed={"w", "s0", "s1", "s2"})
    assert (row["why"], row["guessed"]) == ("named", True)


def test_a_mark_of_a_list_on_a_line_of_its_own_is_no_page_head():
    pages = [(n, "\u2022\nInvented Yard Book\n1.2\nwords") for n in range(1, 5)]
    assert G.frame_of(pages) == {"invented yard book", "words"}


def test_a_standard_with_a_clause_headed_so_does_not_rule_the_request(conn):  # noqa: F811
    _paper("k", "SAES-Z-970.pdf", ["1.1 Deviation Requests\n1.2 Paint of the yard."], chunks=[("1.1", 1, "1.1 Deviation Requests"), ("1.2", 1, "1.2 Paint of the yard.")])
    _read(conn, "k")
    assert G.procedures_for("deviation", allowed={"k"}) == []


@pytest.mark.parametrize("sentence, kinds", [
    ("Any interface shall be painted in accordance with SAES-Z-990.", []),
    ("Any deviation from this standard is not allowed without a waiver, which shall follow SAES-Z-990.", ["deviation"]),
    ("Any deviation from SAES-Z-001 shall follow SAES-Z-990.", ["deviation"]),
])  # fmt: skip
def test_which_sentences_send_a_request_to_a_paper(sentence, kinds):
    assert [f["request"] for f in G.follows_of([(1, sentence)])] == kinds


def test_at_most_two_hundred_tables():
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    pages = [(n + 1, "\n".join(f"Table {a}{n} - Invented size of gate {a}{n}" for a in letters)) for n in range(10)]
    assert len(G.tables_of(pages)) == 200
