"""THE INDEPENDENT ASSESSOR'S FAULTS OF 22 DEC 2026 (two live general reviews), written as tests first. Invented papers, books, numbers
and names only; no model, no network.

1. WRONG: a "not judged" line cited a clause the held book does not have (a table row number, "1.0"): its clause now obeys the rule of
   a judged line (REVIEW.md, 7 Dec 2026): shown only from the stored rule record, otherwise hidden and noted, never guessed.
2. A calculation code made on two values it read itself and that came out true showed as "Question": it now says it is a calculation
   by code, within (or outside) the limit, to be checked; never a Pass or a Fail (page text cannot prove the pairing), and a raw
   compare of two units stays a Question. Two units (psig, barg) are said with code's conversion beside them.
3. The checking engineer re-raised the writer's point in its own words with no mark: the pair is now flagged (same page, same verified
   quote, same rule book and class), never joined by code.
5. Noise: the "could not judge" items group by code's words; the items of a reference-practice book are one line naming no book; a
   material grade or a project document number cited by the paper is not said as a missing rule book.
"""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest

from app import aim_review
from app import aim_review_issue_join as J
from app import aim_review_store as ST
from app.aim_review import book_names as BN
from app.aim_review import calc_flags, clause_place
from app.aim_review import focused_items as FI
from app.aim_review import formulas as FM

RULE = "Invented nozzle necks shall be checked against the invented limit table."
BOOK_ID = "doc_inv_book_1"


def _conn(clause: str) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE standard_requirements (standard_document_id TEXT, clause TEXT, source_text TEXT, requirement_text TEXT,"
        " page INTEGER, superseded_at TEXT)"
    )
    conn.execute(
        "INSERT INTO standard_requirements VALUES (?,?,?,?,?,NULL)",
        (BOOK_ID, clause, RULE, RULE, 3),
    )
    return conn


def _text(conn, pages: dict[int, str]):
    return SimpleNamespace(conn=conn, pages=lambda _book: pages)


def _m(clause: str, n: int = 1, other_owner: bool = False) -> dict:
    items = {
        f"C{k:03d}": {"id": f"C{k:03d}", "book": "B1", "clause": clause, "rule_quote": RULE, "source": "held standard",
                      "topic": f"invented topic {k}"}
        for k in range(1, n + 1)
    }  # fmt: skip
    book = {"alias": "B1", "book": BOOK_ID, "identifier": "INV-STD-1"}
    if other_owner:
        book["other_owner"] = True
    return {"items": items, "books": {"B1": book}}


def _cannot(m: dict, whys: list[str] | None = None) -> dict:
    seen: dict = {}
    rows = [
        {
            "item": i,
            "status": "cannot judge",
            "why": (whys or [""] * len(m["items"]))[k],
        }
        for k, i in enumerate(m["items"])
    ]
    FI.items_of({"items": rows}, m, seen)
    return seen


# ------------------------------------------------------------------ 1. the clause of a not-judged line


def test_a_not_judged_line_never_shows_a_clause_the_rule_record_does_not_hold():
    m = _m("7.16")  # the checklist's clause: in the book only as a figure of a table
    pages = {
        1: "Table 2 invented sizes\n7.16\n8.20\n",
        3: "5.2 Invented heading\n" + RULE,
    }
    (line,) = FI.not_judged_lines(
        m, _cannot(m), None, False, {}, _text(_conn("5.2"), pages)
    )
    assert line["clause"] == "" and clause_place.NOT_CONFIRMED in line["code"]
    assert (
        aim_review.NOT_JUDGED in line["code"] and line["standard"] == "INV-STD-1"
    )  # the finding and its book stay
    assert line["book_document_id"] == BOOK_ID and not aim_review.sendable(
        {**line, "code_note": line["code"]}
    )


def test_a_not_judged_line_keeps_a_clause_the_rule_record_confirms_and_the_book_prints():
    m = _m("5.2")
    pages = {3: "5.2 Invented heading\n" + RULE}
    (line,) = FI.not_judged_lines(
        m, _cannot(m), None, False, {}, _text(_conn("5.2"), pages)
    )
    assert line["clause"] == "5.2" and clause_place.NOT_CONFIRMED not in line["code"]


def test_a_whole_number_clause_that_is_no_clause_is_hidden_and_no_book_text_hides_every_clause():
    m = _m("1.0")
    pages = {3: "5.2 Invented heading\n" + RULE}
    (line,) = FI.not_judged_lines(
        m, _cannot(m), None, False, {}, _text(_conn("5.2"), pages)
    )
    assert line["clause"] == ""
    (none,) = FI.not_judged_lines(_m("5.2"), _cannot(_m("5.2")), None, False, {})
    assert (
        none["clause"] == ""
    )  # no rule record to confirm it: hidden (WEAK), never shown unproven (WRONG)


# ------------------------------------------------------------------ 5. noise: grouped by code's words, reference practice apart


def test_could_not_judge_items_with_different_ai_whys_are_one_line_naming_each_why():
    m = _m("", n=7)
    whys = [f"invented table {k} is on no page" for k in range(1, 8)]
    lines = FI.not_judged_lines(m, _cannot(m, whys), None, False, {})
    assert len(lines) == 1
    (g,) = lines
    assert (
        g["item_id"] == "NJ001" and g["book_document_id"] is None and g["clause"] == ""
    )
    assert g["comment"].startswith(
        f"7 checklist items not judged ({FI.CANNOT_WHY}): C001 invented topic 1 (invented table 1"
    )
    assert all(
        f"C{k:03d} invented topic {k} (invented table {k} is on no page)"
        in g["comment"]
        for k in range(1, 8)
    )
    # five or fewer keep one line each, with the AI's why after code's words (as before)
    small = _m("", n=5)
    few = FI.not_judged_lines(small, _cannot(small, whys[:5]), None, False, {})
    assert [ln["item_id"] for ln in few] == ["C001", "C002", "C003", "C004", "C005"]
    assert (
        few[0]["comment"]
        == f"not judged ({FI.CANNOT_WHY} - invented table 1 is on no page)"
    )


def test_an_item_of_a_reference_practice_book_is_never_a_line_citing_that_book():
    m = _m("4.1.2", n=2, other_owner=True)
    lines = FI.not_judged_lines(m, _cannot(m, ["invented why a", ""]), None, False, {})
    assert len(lines) == 1
    (g,) = lines
    assert g["standard"] == "" and g["book_document_id"] is None and g["clause"] == ""
    assert g["comment"].startswith(
        f"2 checklist items not judged ({FI.REFERENCE_ONLY}): C001 invented topic 1 ({FI.CANNOT_WHY} - invented why a)"
    )
    assert "INV-STD-1" not in g["comment"] and aim_review.NOT_JUDGED in g["code"]
    one = _m("4.1.2", n=1, other_owner=True)
    (single,) = FI.not_judged_lines(one, _cannot(one), None, False, {})
    assert (
        single["comment"].startswith("1 checklist item not judged (")
        and single["standard"] == ""
    )


# ------------------------------------------------------------------ 2. a calculation code made: never "Question", never a Pass


def _flag(compared: str, paper_unit: str, rule_unit: str, converted: str = "") -> dict:
    cmp_ = {"result": compared, "why": "invented", "paper": [12.0, paper_unit], "rule": [9.0, rule_unit], "op": ">=",
            "read_from": "verified quotes", **({"converted": converted} if converted else {})}  # fmt: skip
    line = {"item_id": "F-x", "label": "Met" if compared == "pass" else "Not met", "comment": "", "code": "formula check x: invented",
            "code_compare": cmp_, "quote": "Invented pressure  12 barg", "deferred": False}  # fmt: skip
    return calc_flags.as_flag(line, calc_flags.FORMULA)


def _shown(line: dict) -> str:
    return ST.shown_label(
        line["label"], line["code_compare"], line["deferred"], line["code"]
    )


def test_a_true_calculation_in_one_unit_says_so_and_is_still_no_pass_and_never_sent():
    f = _flag("pass", "barg", "barg")
    assert f["label"] == "Question" and _shown(f) == ST.CALC_WITHIN
    assert _shown(f) not in (
        ST.PASS_BY_CODE,
        ST.FAIL_BY_CODE,
    ) and "compared by code" not in _shown(f)
    assert not aim_review.sendable(
        {**f, "code_note": f["code"]}
    ) and calc_flags.is_flag(f)
    assert _shown(_flag("fail", "C", "C")) == ST.CALC_OUTSIDE


def test_two_units_are_said_only_when_code_converted_them():
    assert (
        _shown(_flag("pass", "psig", "barg", "9 barg is 130.5 psig")) == ST.CALC_WITHIN
    )
    assert (
        _shown(_flag("pass", "psig", "barg")) == "Question"
    )  # a raw compare of two units: never said as a result


def test_only_a_calculation_flag_changes_an_ai_line_and_a_question_keep_their_words():
    calc = {
        "result": "calculated",
        "compared": "pass",
        "paper": [1, "mm"],
        "rule": [1, "mm"],
    }
    assert (
        ST.shown_label("Question", calc, False, "") == "Question"
    )  # not a flag: the AI's own Question
    assert (
        ST.shown_label(
            "AI opinion", calc, False, f"{aim_review.CALC_FLAG}: {calc_flags.FORMULA}"
        )
        == "AI opinion"
    )
    note = f"{aim_review.CALC_FLAG}: {calc_flags.FORMULA}"
    assert (
        ST.shown_label("Question", calc, True, note) == "Question"
    )  # a value left open stays a Question
    assert (
        ST.shown_label("Question", {**calc, "result": "cannot"}, False, note)
        == "Question"
    )


def test_a_flag_still_counts_under_its_own_reason_on_the_contractor_sheet():
    from app import aim_review_contractor as C

    f = _flag("pass", "barg", "barg")
    view = {"points": [{"n": 1, "code_note": f["code"], "shown_label": _shown(f)}]}
    assert C._no_comment_reasons(view, 1) == {C.REASON_CALC_FLAG: 1}


def test_a_formula_compare_across_units_says_code_s_conversion_beside_the_figures():
    check = next(c for c in FM.checks() if c.id == "set_pressure")
    decided = FM._decide(
        check, FM.Val(150.0, 150.0, "psig"), FM.Val(12.0, 12.0, "barg"), 110.0
    )
    assert decided is not None and decided[0] == "Met"
    why = FM._why(
        FM.Val(150.0, 150.0, "psig"), FM.Val(12.0, 12.0, "barg"), decided[1], "Met"
    )
    assert why == "150 psig <= 12 barg (12.0 barg is 174 psig): true"
    same = FM._why(
        FM.Val(10.0, 10.0, "barg"),
        FM.Val(8.0, 8.0, "barg"),
        {"op": ">=", "factor": 1.0},
        "Met",
    )
    assert same == "10 barg >= 8 barg: true"  # one unit: as before


# ------------------------------------------------------------------ 3. the checking engineer's repeat: flagged, never joined by code


QUOTE = "Invented annex applicability  No"


def _line(n: int, **kw) -> dict:
    base = {"line_no": n, "label": "Question", "shown_label": "Question", "field": "invented annex", "page": 4, "quote": QUOTE,
            "code_note": "", "code_compare_json": None, "numbers_json": None, "subject_tag": None, "requirement_item_id": "C001",
            "book_document_id": None, "clause": "", "producer": "writer", "action": "Confirm the invented annex.",
            "comment": "The invented annex is set to no."}  # fmt: skip
    base.update(kw)
    return base


def _apart(a: dict, b: dict):
    joined, apart = J.plan([a, b])
    return joined, apart


def test_a_checker_add_on_the_writer_s_statement_is_flagged_and_never_joined():
    writer = _line(9)
    checker = _line(50, producer="checker", field="Invented annex applicability (row 7)", requirement_item_id="C170",
                    comment="The annex for the invented service is marked no.", action="State the basis.")  # fmt: skip
    joined, apart = _apart(writer, checker)
    assert joined == [] and apart == [(50, 9, "possible")]
    assert J.pairs([writer, checker], []) == [
        (9, 50, "possible")
    ]  # offered to the AI grouping step, whose guards decide


@pytest.mark.parametrize(
    "change",
    [
        {"book_document_id": "doc_inv_other"},  # another rule book
        {"label": "AI opinion", "shown_label": "AI opinion"},  # another class
        {"page": 5},  # another page
        {"quote": "Invented annex applicability  Yes"},  # another statement
        {"producer": "page pass"},  # not the checking engineer's add
    ],
)
def test_no_flag_without_every_stored_fact(change):
    writer = _line(1)
    other = _line(
        2,
        **{
            "producer": "checker",
            "field": "another invented field",
            "requirement_item_id": "C099",
            **change,
        },
    )
    joined, apart = _apart(writer, other)
    assert joined == [] and apart == []


def test_two_checker_adds_are_not_a_writer_repeat():
    a = _line(1, producer="checker")
    b = _line(
        2, producer="sweep", field="another invented field", requirement_item_id="C099"
    )
    assert _apart(a, b) == ([], [])


# ------------------------------------------------------------------ 5. a material grade or a project number is no missing rule book


@pytest.mark.parametrize(
    "name",
    ["SA 999 Gr 70N", "SA-999 Gr. B", "ASTM A 999 Grade 5", "SB 999 UNS N99999", "SA 999 UNS S99999", "A999 TP316L", "A999 WCB"],
)  # fmt: skip
def test_a_material_grade_is_a_material(name):
    assert BN.reference_kind(name) == BN.MATERIAL


@pytest.mark.parametrize(
    "name",
    [
        "ASTM A 999",
        "SA-9999",
        "ASME B16.5 Class 150",
        "API 999 Grade B",
        "INV 999 Gr 1",
        "ISO 99999",
    ],
)
def test_a_specification_alone_or_another_family_stays_a_standard(name):
    assert (
        BN.reference_kind(name) == BN.STANDARD
    )  # when in doubt a standard: a real missing book is never hidden


def test_the_cited_points_say_what_a_reference_is():
    rows = [{"name": n, "why": BN.WHY_CITED_NOT_HELD, "page": 2, "quote": n}
            for n in ("SA 999 Gr 70N", "999999X-0000-AB-1234-0001", "INV 9999")]  # fmt: skip
    mat, doc, std = BN.cited_points(rows)
    assert (
        "material grade named by the paper: no rule book is missing" in mat["comment"]
    )
    assert mat["topic"] == "Cited reference SA 999 Gr 70N"
    assert (
        "project document number: not a rule book" in doc["comment"]
        and "book is not held" not in doc["comment"]
    )
    assert (
        std["comment"]
        == "Cited by the paper (page 2); the book is not held, so its requirements were not checked."
    )
    assert std["topic"] == "Cited standard INV 9999"
    books, apart = BN.split_not_held(rows)
    assert [b["name"] for b in books] == ["INV 9999"]
    assert {a["kind"] for a in apart} == {BN.MATERIAL, BN.PROJECT_DOCUMENT}


def test_the_material_shape_is_fast_on_a_long_run_of_spaces():
    import time

    t = time.monotonic()
    BN.reference_kind("SA 999" + " " * 50000 + "x")
    BN.reference_kind("A" + "-" * 50000 + "x")
    BN.reference_kind("SA 999 " + "Gr " * 20000 + "x")
    assert time.monotonic() - t < 1.0
