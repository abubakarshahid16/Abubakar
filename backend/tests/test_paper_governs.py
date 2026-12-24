"""What a paper governs, leaves out, its tables, and the paper that rules a kind of request (`app/paper_governs.py`). Invented papers."""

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


def test_the_items_and_what_is_left_out_come_in_the_paper_s_own_words():
    governs, excludes = G.items_of(CLAUSE)
    assert governs == ["made-up pumps"]
    assert [(x["item"].split(" that")[0], x["see"]) for x in excludes] == [
        ("sunken pumps", ["SAES-Z-998"]), ("Pumps for toys", []), ("Pumps on wheels, see SAES-Z-997", ["SAES-Z-997"])]  # fmt: skip


def test_a_list_of_what_is_left_out_ends_where_its_points_change_shape():
    clause = "This procedure is not applicable to:\n1.4.1 Yards still being built.\n1.4.2 Yards for toys.\n2.1 A way to find gaps in the yards."
    assert [x["item"] for x in G.items_of(clause)[1]] == ["Yards still being built", "Yards for toys"]


@pytest.mark.parametrize("sentence, governs, excludes", [
    ("Buried ducts are not covered by this standard.", [], ["Buried ducts"]),
    ("This document covers painted gates except where stricter rules are given elsewhere.", ["painted gates"], []),
    ("This directive provides Facility Operators (FO) with the general requirements for painted gates.", ["painted gates"], []),
    ("Not included in the scope of this standard.", [], []),
    ("The weather is fine in the invented city.", [], []),
])  # fmt: skip
def test_conditions_and_the_paper_itself_are_no_items(sentence, governs, excludes):
    got = G.items_of(sentence)
    assert (got[0], [x["item"] for x in got[1]]) == (governs, excludes)


def test_the_scope_clause_ends_at_the_next_heading_and_runs_over_the_page():
    lines = ["1 Scope", "This standard covers painted gates.", "It does not cover", "Page foot"]
    assert G.scope_clause(lines[:3], 0, ["toy gates.", "2", "Conflicts and Deviations", "Any conflict ..."]) == (
        "This standard covers painted gates.\nIt does not cover\ntoy gates.")  # fmt: skip


def test_tables_are_the_captions_and_not_the_lists_mentions_or_change_notes():
    pages = [
        (1, "Summary of Changes\nTable 1 - Invented gate sizes\nModification"),
        (2, "Contents\nTable 1 - Invented gate sizes"),
        (3, "Table 1 shall be used for all gates.\nTable 2"),
        (4, "Table 1 - Invented gate sizes\nTable 2\nPaint for gates"),
        (5, "Table 1 (Cont'd)"),
    ]
    assert G.tables_of(pages) == [
        {"table": "Table 1", "title": "Invented gate sizes", "page": 4}, {"table": "Table 2", "title": "Paint for gates", "page": 4}]  # fmt: skip


def test_the_facts_are_given_with_the_held_papers_they_point_to(conn):  # noqa: F811
    _paper("a", "SAES-Z-999.pdf", ["1 Scope\n" + CLAUSE, "Table 1 - Invented pump sizes"])
    _paper("b", "SAES-Z-998.pdf", ["1 Scope\nThis standard covers the invented sunken pumps of the made-up yard and their paint."])
    _paper("c", "New.pdf", ["x"])
    for doc in ("a", "b"):
        _role(doc, "COMPANY_STANDARD")
        P.read(conn, doc)
    got = G.governs(["a", "c"], allowed={"a", "b", "c"})
    assert (got["a"]["governs"], got["a"]["page"], got["a"]["guessed"]) == (["made-up pumps"], 1, False)
    assert got["a"]["excludes"][0]["see"] == [{"number": "SAES-Z-998", "document_ids": ["b"]}]
    assert got["a"]["tables"] == [{"table": "Table 1", "title": "Invented pump sizes", "page": 2, "guessed": False}]
    assert got["c"]["read"] is False and got["c"]["governs"] is None and got["c"]["tables"] is None


def test_a_paper_the_caller_may_not_open_is_not_named(conn):  # noqa: F811
    _paper("a", "SAES-Z-999.pdf", ["1 Scope\n" + CLAUSE])
    _paper("b", "SAES-Z-998.pdf", ["x"])
    for doc in ("a", "b"):
        _role(doc, "COMPANY_STANDARD")
        P.read(conn, doc)
    assert G.governs(["a", "b"], allowed={"a"})["a"]["excludes"][0]["see"] == [{"number": "SAES-Z-998", "document_ids": []}]
    assert "b" not in G.governs(["a", "b"], allowed={"a"})


def test_the_paper_that_rules_a_kind_of_request(conn):  # noqa: F811
    _paper("w", "QWEP-302.pdf", ["Purpose\nThis invented procedure explains how a request is written, sent and answered."])
    _company("w", "QWEP-302")
    for n in range(3):
        _paper(f"s{n}", f"SAES-Z-99{n}.pdf", ["Any deviation from this standard shall follow internal procedure QWEP-302."])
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
    assert G.governs(["a"], allowed={"a"})["a"]["governs"] is None
    assert G.procedures_for("waiver", allowed={"a"}) == []


def test_a_short_family_among_papers_the_reader_may_not_open_is_not_hinted_at(conn):  # noqa: F811
    _paper("w", "QWEP-302.pdf", ["x"])
    with connect() as c:
        c.execute("INSERT INTO document_classification (document_id, document_role, document_number, suggested_by) VALUES ('w', 'CONTRACT_DOCUMENT', 'QWEP-302', 'test')")
    for n in range(3):
        _paper(f"s{n}", f"SAES-Z-99{n}.pdf", ["1 Scope\nThis standard covers made-up pumps except toy pumps of QWEP-302.\n2 References\n"
                                              "Any deviation from this standard shall follow internal procedure QWEP-302."])  # fmt: skip
        _role(f"s{n}", "COMPANY_STANDARD")
    _paper("h", "QWEP-1.pdf", ["x"])
    _company("h", "QWEP-1")
    mine = {"w", "s0", "s1", "s2"}
    for doc in (*mine, "h"):
        P.read(conn, doc)
    assert G.procedures_for("waiver", allowed=mine) == []
    assert G.governs(["s0"], allowed=mine)["s0"]["excludes"][0]["see"] == []
    assert [r["document_id"] for r in G.procedures_for("waiver", allowed=mine | {"h"})] == ["w"]
