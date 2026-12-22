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
    assert line["clause"] == ""
    # the note stays the ONE whole not-judged note (`verify._whole_notes`, review A of #2334): no second note is appended
    assert line["code"] == aim_review.NOT_JUDGED and line["standard"] == "INV-STD-1"
    from app.aim_review import verify

    assert line["code"] in verify._whole_notes()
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
    "name", ["SS316L", "WCB", "Gr B7", "UNS S99999", "duplex", "F51", "316L", "Super Duplex UNS S99999", "Type 316"]
)  # fmt: skip
def test_a_bare_material_name_is_a_material(name):
    assert BN.reference_kind(name) == BN.MATERIAL


#: Review A of #2334 (look-alikes) and the lead's decision (review B): a material SPECIFICATION is a standard, and a name in which
#: any standard family is read stays a standard, so a book not held is never dropped from the not-held list.
LOOK_ALIKES = [
    "ASME B16.5 Gr 2.2", "ASME B31.3 Grade B", "ASME B16.47 Series A Gr 1.1", "API 6D / ASTM A350 LF2", "MSS SP-25 / A105 Gr",
    "ASME B16.34 / ASTM A216 WCB", "SAES-A-301 Grade", "SAES-A-301 (UNS S31803 duplex)",
    "ASTM A106 Gr B", "ASTM A193 Gr B7", "ASME SA-516 Gr 70", "ASTM A350 LF2", "SA 999 Gr 70N", "SA-999 Gr. B",
    "ASTM A 999 Grade 5", "SB 999 UNS N99999", "A999 TP316L", "A999 WCB",
    "API 610", "ASTM A105", "A105", "EN 10204 3.1", "SAES-L-108", "ASME B16.5", "API 5L Grade X52", "ISO 15156-3 UNS S32750",
    "ASTM A 999", "SA-9999", "ASME B16.5 Class 150", "API 999 Grade B", "INV 999 Gr 1", "ISO 99999", "INV-GR-100", "UNS Guide 5",
    "API 2H", "Grade 5",
]  # fmt: skip


@pytest.mark.parametrize("name", LOOK_ALIKES)
def test_a_specification_or_any_other_family_stays_a_standard(name):
    assert (
        BN.reference_kind(name) == BN.STANDARD
    )  # when in doubt a standard: a real missing book is never hidden


@pytest.mark.parametrize("name", ["B16-GR-001", "A12-GR-0001", "B31-UNS-100"])
def test_a_dash_joined_shape_is_never_a_material(name):
    assert BN.reference_kind(name) != BN.MATERIAL


def test_a_project_document_number_stays_a_project_document():
    assert BN.reference_kind("99999-ABC-DS-0001") == BN.PROJECT_DOCUMENT


def test_the_cited_points_say_what_a_reference_is():
    rows = [{"name": n, "why": BN.WHY_CITED_NOT_HELD, "page": 2, "quote": n}
            for n in ("Gr B7", "999999X-0000-AB-1234-0001", "INV 9999")]  # fmt: skip
    mat, doc, std = BN.cited_points(rows)
    assert (
        "material grade named by the paper: no rule book is missing" in mat["comment"]
    )
    assert mat["topic"] == "Cited reference Gr B7"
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
    BN.reference_kind("SS316L " * 30000 + "x")
    BN.reference_kind("Gr" + " " * 50000 + "x")
    assert time.monotonic() - t < 1.0


# ------------------------------------------------------------------ review A of #2334: every kind is said on the first sheet


@pytest.mark.parametrize("kind", [BN.STANDARD, *BN.KIND_WORDS])
def test_every_kind_of_cited_reference_gets_a_first_sheet_line(kind):
    from app import aim_review_to_confirm as TC

    name = "INV-NAME-77"
    lines = TC.cited_lines(
        [{"n": 1, "name": name, "page": 2, "kind": kind, "words": None}]
    )
    assert any(name in ln for ln in lines), (
        kind
    )  # never dropped from the first sheet of a CRS file


def test_a_bare_material_placeholder_is_said_on_the_first_sheet():
    from app import aim_review_to_confirm as TC

    cited = TC.cited_list(
        [{"n": 1, "standard": "Gr B7"}, {"n": 2, "standard": "INV 9999"}]
    )
    assert [c["kind"] for c in cited] == [BN.MATERIAL, BN.STANDARD]
    lines = TC.cited_lines(cited)
    assert any(
        ln.startswith(
            "Material grades named by the paper (not rule books), not checked: 1: Gr B7"
        )
        for ln in lines
    )
    assert any(ln.endswith("INV 9999") for ln in lines)


# ------------------------------------------------------------------ review A of #2334: a group line is withheld by id


def _docs(*ids: str) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE documents (id TEXT)")
    conn.executemany("INSERT INTO documents VALUES (?)", [(i,) for i in ids])
    return conn


NONE = SimpleNamespace(may_read=lambda _d: False)
ALL = SimpleNamespace(may_read=lambda _d: True)


def _stored(line: dict) -> dict:
    return {**line, "code_note": line["code"]}


@pytest.mark.parametrize("other_owner", [False, True])
def test_a_group_line_carries_the_id_of_its_book_and_a_viewer_who_may_open_none_has_it_withheld(
    other_owner,
):
    from app import aim_review_view as V

    m = _m("", n=7, other_owner=other_owner)
    whys = ["invented why naming INV-STD-1"] * 7
    (g,) = FI.not_judged_lines(m, _cannot(m, whys), None, False, {})
    assert g["item_id"] == "NJ001" and g["named_books"] == [
        {"id": BOOK_ID, "name": "INV-STD-1"}
    ]
    conn = _docs(BOOK_ID)
    assert V.book_hidden(conn, _stored(g), NONE) is True
    assert V.book_hidden(conn, _stored(g), ALL) is False
    shown = V.line_view(_stored(g), 1, hidden=True)
    assert "INV-STD-1" not in shown["comment"] and shown["book_document_id"] in (
        None,
        "",
    )


def test_could_not_judge_items_of_two_books_are_one_group_line_per_book():
    m = _m("", n=7)
    m["books"]["B2"] = {
        "alias": "B2",
        "book": "doc_inv_book_2",
        "identifier": "INV-STD-2",
    }
    for k in (5, 6, 7):
        m["items"][f"C{k:03d}"]["book"] = "B2"
    lines = FI.not_judged_lines(m, _cannot(m), None, False, {})
    assert [ln["item_id"] for ln in lines] == ["NJ001", "NJ002"]
    assert [ln["named_books"] for ln in lines] == [
        [{"id": BOOK_ID, "name": "INV-STD-1"}],
        [{"id": "doc_inv_book_2", "name": "INV-STD-2"}],
    ]
    assert lines[0]["comment"].startswith("4 checklist items not judged") and lines[1][
        "comment"
    ].startswith("3 checklist items")
    # a viewer who may open the first book only: the second group alone is withheld
    from app import aim_review_view as V

    conn = _docs(BOOK_ID, "doc_inv_book_2")
    first = SimpleNamespace(may_read=lambda d: d == BOOK_ID)
    assert [V.book_hidden(conn, _stored(ln), first) for ln in lines] == [False, True]


def test_a_group_line_also_carries_the_books_its_items_words_name():
    m = _m("", n=7)
    m["items"]["C003"]["named_books"] = [
        {"id": "doc_inv_listed", "name": "Invented listed paper"}
    ]
    (g,) = FI.not_judged_lines(m, _cannot(m), None, False, {})
    assert {b["id"] for b in g["named_books"]} == {BOOK_ID, "doc_inv_listed"}
    from app import aim_review_view as V

    only_book = SimpleNamespace(may_read=lambda d: d == BOOK_ID)
    assert (
        V.book_hidden(_docs(BOOK_ID, "doc_inv_listed"), _stored(g), only_book) is True
    )


# ------------------------------------------------------------------ review B of #2334: a calculation flag still asks


def test_a_calculation_flag_asks_like_a_question():
    assert ST.asks("Question") and ST.asks(ST.CALC_WITHIN) and ST.asks(ST.CALC_OUTSIDE)
    assert not ST.asks("AI opinion") and not ST.asks(None)


def test_a_page_whose_only_point_is_a_calculation_flag_is_to_confirm(monkeypatch):
    from app import aim_review_live as L
    from app import aim_review_pages as PG

    lib = {
        "text": {1: 500, 2: 500},
        "ocr": {},
        "native": {1: "text", 2: "text"},
        "pictures": set(),
        "partly": set(),
        "tags": {},
    }
    monkeypatch.setattr(PG, "_library", lambda _conn, _paper: lib)
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE documents (id TEXT, page_count INTEGER)")
    conn.execute("INSERT INTO documents VALUES ('doc_inv_paper', 2)")
    run = {"paper_document_id": "doc_inv_paper", "calls_json": "[]"}
    points = [
        {"n": 1, "page": 1, "shown_label": ST.CALC_WITHIN},
        {"n": 2, "page": 2, "shown_label": "AI opinion"},
    ]
    pages, counts = L._page_states(conn, run, True, points, [])
    assert [p["state"] for p in pages] == [L.CONFIRM, L.TEXT] and counts[
        "requires_confirmation"
    ] == 1


def test_a_calculation_flag_is_in_the_question_family_of_the_merge():
    from app import aim_review_merge as MG

    line = {
        "label": "Question",
        "field": "invented field",
        "page": 2,
        "comment": "invented words",
        "compare_kind": "",
    }
    by_n = {
        1: {**line, "shown_label": ST.CALC_OUTSIDE},
        2: {**line, "shown_label": "Question"},
    }
    fam = [MG._profile({"lines": [n]}, by_n)["family"] for n in (1, 2)]
    assert fam == [frozenset({"question"}), frozenset({"question"})]


# ------------------------------------------------------------------ review A of #2334: the AI step is told the true reason


def test_a_checker_repeat_pair_is_offered_with_its_own_reason_words():
    from app import aim_review_same_issue as SI

    writer = _line(9)
    checker = _line(
        50,
        producer="checker",
        field="Invented annex applicability (row 7)",
        requirement_item_id="C170",
    )
    same_field = _line(51, producer="checker", requirement_item_id="C171")
    text = SI.prompt(
        {"L1": writer, "L2": checker, "L3": same_field},
        [("P1", "L1", "L2", "possible"), ("P2", "L1", "L3", "possible")],
    )
    assert SI.WHY["repeat"] in text and SI.WHY["possible"] in text
    assert text.index(SI.WHY["repeat"]) < text.index(
        SI.WHY["possible"]
    )  # P1 the repeat, P2 the shared field
    assert J.repeat_only(writer, checker) and not J.repeat_only(writer, same_field)
