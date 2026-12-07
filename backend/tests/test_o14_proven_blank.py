# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""A "BLANK" ONLY WITH CODE'S PROOF, A POINT'S ANSWER ON ITS OTHER LINES, A CLAUSE NEVER FROM A TABLE OF FIGURES (independent reader's
marks of a live datasheet CRS, 7 Dec 2026; `aim_review_blank_proof`, card rule `RULE_PROVEN_BLANK`). Invented papers, standards, fields,
numbers and words only."""

from __future__ import annotations

import re

from app import aim_review, aim_review_store, aim_review_view, db
from app import aim_review_blank_proof as PB
from app import aim_review_card as K
from app import aim_review_completeness as AC
from app import aim_review_one_finding as OF
from app.aim_review import table_figures as TF
from app.aim_review.verify import CLAUSE_NOT_FOUND, clause_in_book
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture

KNOWS = "engineering knowledge (book not held)"

#: An invented form page in the stored layout of a two-column sheet: a row number, its label, its value on the next line (an empty
#: value is a line holding a space), a section heading with no value cell, and a label that also stands as another row's value.
FORM = "\n".join(
    [
        "INVENTED SECTION ",
        "20",
        "Invented nozzle style",
        "Invented full style",
        "70",
        "Invented back pressure at temp ",
        " ",
        "30",
        "Invented orifice letter ",
        " ",
        "31",
        "Invented body type",
        "Invented seal",
        "60",
        "Invented seal ",
        "Invented alloy 99 or better",
        "79",
        "Invented flow at rated speed      ________*_________  m3/h ",
        "Invented spare cell ",
        "_____________ ",
        "Invented warranty ",
        " ",
        "The cover starts on delivery and runs for the period of the contract.",
        "Invented casting check (Note - 14)",
        "Invented tag ",
        " ",
        "41",
        "Invented tag        X-01",
    ]
)


def _store_page(text: str, page: int = 2, doc: str = PAPER) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO pages (document_id, page_no, text, char_count, needs_ocr, batch_no) VALUES (?,?,?,?,0,0)",
            (doc, page, text, len(text)),
        )


def _open(i: int, field: str, quote: str, page: int = 2, **over) -> dict:
    """A Question the run marked as a value left open (deferred, ask "open"), from engineering knowledge, its quote verified."""
    base = {"field": field, "quote": quote, "page": page, "ask": "open", "deferred": 1, "quote_unverified": "",
            "comment": f"Invented own request {i}: state the invented value and its basis.", "item_id": f"B{i:02d}",
            "standard": "", "clause": "", "book_document_id": None, "source": KNOWS}  # fmt: skip
    return _line(i, "Question", "Question", **{**base, **over})


def _make(lines, book_page: str | None = None) -> None:
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _store_page(FORM)
    if book_page is not None:
        _store_page(book_page, page=1, doc=BOOK)
    make_run(lines=lines)


def _view() -> dict:
    conn = db.connect()
    return aim_review_view.build(conn, aim_review_store.run(conn, RUN))


def _point(v: dict, n: int) -> dict:
    return next(p for p in v["points"] if p["n"] == n)


def _comment_of(v: dict, n: int) -> dict:
    return next(c for c in v["comments"] if n in c["lines"])


def _we_ask(c: dict) -> str:
    return (c.get(K.OWN_WORDS) or {}).get("we_ask") or ""


# ------------------------------------------------------------------------------------------------ the proof, point by point


def _proven(field: str, quote: str, page_text: str = FORM) -> bool:
    return PB.proven_blank(
        {"field": field, "quote": quote, "page": 2, "quote_unverified": False},
        page_text,
    )


def test_an_empty_value_cell_after_the_label_is_proof():
    assert _proven(
        "Invented back pressure at temp", "70   Invented back pressure at temp"
    )
    assert _proven("Invented orifice letter", "Invented orifice letter")


def test_an_open_mark_in_the_quote_or_on_the_label_line_is_proof():
    assert _proven("Invented orifice letter", "Invented orifice letter TBA")
    assert _proven(
        "Invented flow at rated speed", "Invented flow at rated speed ___*___ m3/h"
    )
    assert _proven(
        "Invented flow at rated speed", "Invented flow at rated speed"
    )  # the page line: fill-in ink after the label
    assert _proven(
        "Invented spare cell", "Invented spare cell"
    )  # the next line: only fill-in ink


def test_a_filled_field_is_never_proven_blank():
    """The defect: a field holding a material was called blank (its quote was the material, the field named two cells)."""
    assert not _proven(
        "Invented seal; Invented back pressure at temp", "Invented alloy 99 or better"
    )
    assert not _proven(
        "Invented seal", "Invented seal"
    )  # one line holds it as another row's value, one with a value after it
    assert not _proven(
        "Invented nozzle style", "Invented nozzle style"
    )  # the next line is its value
    assert not _proven(
        "Invented tag", "Invented tag"
    )  # empty on one line, a value on another: every line must be empty
    assert not _proven(
        "Invented orifice letter", "Invented alloy 99 or better"
    )  # the quote shows another cell, not this field


def test_a_heading_or_a_section_is_never_proven_blank():
    assert not _proven(
        "INVENTED SECTION", "INVENTED SECTION"
    )  # no value cell: the next line is the next row's number
    assert not _proven(
        "INVENTED SECTION", "64    Invented nozzle style    mm"
    )  # the quote shows another field


def test_a_sentence_a_paragraph_or_a_pointer_to_a_note_is_no_proof():
    assert not _proven(
        "Invented warranty", "the period of the Invented warranty."
    )  # a full stop is no fill-in ink
    assert not _proven(
        "Invented warranty", "Invented warranty"
    )  # an empty line, then a paragraph: a heading, not a cell
    assert not _proven(
        "Invented casting check", "Invented casting check (Note - 14)"
    )  # the value may stand in the note


def test_every_name_of_the_field_needs_its_proof():
    assert not _proven(
        "Invented orifice letter; Invented nozzle style", "Invented orifice letter"
    )
    assert not _proven("Invented orifice letter", "", FORM)  # no quote: nothing proven
    assert not PB.proven_blank(
        {
            "field": "Invented orifice letter",
            "quote": "Invented orifice letter",
            "page": None,
        },
        FORM,
    )


# ------------------------------------------------------------------------------------------------ the card on a built review


def test_an_unproven_blank_keeps_the_ais_own_request_and_a_proven_one_gets_the_card_with_every_own_request(
    temp_db,
):
    _make(
        [
            _open(1, "Invented seal; Invented back pressure at temp", "Invented alloy 99 or better"),
            _open(2, "Invented seal; Invented back pressure at temp", "Invented alloy 99 or better", page=3, item_id="B01",
                  comment="Invented own request 1: state the invented value and its basis."),
            _open(3, "INVENTED SECTION", "64    Invented nozzle style    mm", item_id="B03"),
            _open(4, "Invented orifice letter", "Invented orifice letter", item_id="B04"),
            _open(5, "Invented orifice letter", "30   Invented orifice letter", item_id="B04", comment="Invented orifice: state it."),
        ]
    )  # fmt: skip
    v = _view()
    assert len(v["points"]) == 5
    assert _point(v, 1)[PB.PROVEN] is False and _point(v, 4)[PB.PROVEN] is True
    filled, heading, proven = _comment_of(v, 1), _comment_of(v, 3), _comment_of(v, 4)
    assert (
        OF.BLANK_ONE_ASK not in _we_ask(filled) + filled["comment"]
    )  # never "the paper leaves it blank"
    assert filled.get(OF.MARK) != OF.BLANKS and heading.get(OF.MARK) != OF.BLANKS
    assert filled["comment"].startswith(
        "Invented own request 1"
    )  # the AI's own request, not a generic one
    assert heading["comment"].startswith("Invented own request 3")
    assert proven.get(OF.MARK) == OF.BLANKS and proven["lines"] == [4, 5]
    assert _we_ask(proven) == (
        f"{OF.BLANK_ONE_ASK} Invented orifice letter (page 2).\n"
        f"{K.ALSO_ASKED} Invented own request 4: state the invented value and its basis.\n"
        f"{K.ALSO_ASKED} Invented orifice: state it."
    )
    conn = db.connect()
    assert AC.checked(conn, aim_review_store.run(conn, RUN), v)[1]["ok"]


def test_a_member_request_said_word_for_word_is_said_once():
    from app.aim_review_view import line_view

    rows = [
        _open(
            n,
            "Invented orifice letter",
            "Invented orifice letter",
            comment="Invented: state it.",
        )
        for n in (1, 2)
    ]
    card = OF._blank_card(
        [line_view(r, n) for n, r in enumerate(rows, 1)], K.rules_in_force()
    )
    assert _we_ask(card).count("Invented: state it.") == 1


def test_a_review_without_the_rule_keeps_its_card_as_before(temp_db, monkeypatch):
    """A review signed before this rule: no proof is made and the card of blanks reads as it was signed."""
    old = tuple(r for r in K.CARD_RULES if r != K.RULE_PROVEN_BLANK)
    monkeypatch.setattr(K, "CARD_RULES", old)
    monkeypatch.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))
    _make(
        [
            _open(
                n,
                "INVENTED SECTION",
                "64    Invented nozzle style    mm",
                page=n,
                item_id="B01",
            )
            for n in (1, 2)
        ]
    )
    v = _view()
    assert PB.PROVEN not in _point(v, 1)
    assert (
        _we_ask(_comment_of(v, 1))
        == f"{OF.BLANK_ONE_ASK} INVENTED SECTION (pages 1, 2)."
    )


# ------------------------------------------------------------------------------------------------ the same point, answered

ANSWER = 'answered: the paper covers what it says ("the invented rating is in note 4") on page 5: "Invented flanges shall be class 300"; an engineer to check'  # fmt: skip
SAME = "Invented letter, size and rating are open. Confirm them."


def _same_point(answer_page: int = 5, comment: str = SAME) -> list[dict]:
    note = ANSWER.replace("on page 5", f"on page {answer_page}")
    return [
        _open(1, "Invented size, rating", "Invented size, rating By Vendor (Note 4)", page=1, item_id="C51", ask="confirm",
              deferred=0, comment=SAME, code_note=note),
        _open(2, "Invented size, rating", "Invented size, rating By Vendor (Note 4)", page=2, item_id="C51", ask="confirm",
              deferred=0, comment=SAME, code_note=note),
        _open(3, "Invented size, rating", "Invented size, rating By Vendor", page=4, item_id="C51", comment=comment),
    ]  # fmt: skip


def test_a_line_of_a_point_code_proved_answered_elsewhere_is_never_issued_as_missing(
    temp_db,
):
    _make(_same_point())
    v = _view()
    third = _point(v, 3)
    assert not aim_review.sendable(third)
    assert re.search(
        r"answered: as line 1 \(.*\), the paper covers it on page 5", third["code_note"]
    )
    assert all(3 not in c["lines"] for c in v["comments"] + v["confirmations"])
    assert v["counts"]["not_sent"][aim_review.ANSWERED] == 3 and len(v["points"]) == 3
    conn = db.connect()
    assert AC.checked(conn, aim_review_store.run(conn, RUN), v)[1]["ok"]


def test_an_answer_on_one_of_the_points_own_pages_or_other_words_is_not_carried(
    temp_db,
):
    _make(
        _same_point(answer_page=2)
    )  # the answer stands on a sheet of the point itself: it may be that sheet's own cell
    assert aim_review.sendable(_point(_view(), 3))


def test_an_answer_is_not_carried_to_a_line_in_other_words(temp_db):
    _make(_same_point(comment="Invented letter is open. State it."))
    assert aim_review.sendable(_point(_view(), 3))


def test_an_answer_is_never_carried_to_a_line_code_compared(temp_db):
    lines = _same_point()
    lines[2] = {**lines[2], "label": "Not met", "shown_label": "Fail, compared by code", "deferred": 0, "ask": "",
                "code_compare_json": '{"result": "fail", "why": "invented 9 barg > 5 barg: true"}'}  # fmt: skip
    _make(lines)
    assert aim_review.sendable(_point(_view(), 3))


# ------------------------------------------------------------------------------------------------ a clause is never a table cell

#: An invented rule-book page: a heading "7.16" on a line of its own, and a table whose cells are bare figures, "8.21" among them.
BOOK_PAGE = "\n".join(
    [
        "7.16 ",
        "Invented relief rules",
        "The invented device shall be tested.",
        "Invented size 8",
        "0.111",
        "8.21",
        "Invented size 10",
        "0.222",
    ]
)


def test_a_number_between_figures_is_a_table_cell_and_never_a_clause():
    assert clause_in_book("7.16", {1: BOOK_PAGE})
    assert not clause_in_book("8.21", {1: BOOK_PAGE})
    assert clause_in_book(
        "8.21", {1: BOOK_PAGE}, table_cells=True
    )  # the check as it was
    assert clause_in_book(
        "Clause 8.21", {1: "see Clause 8.21 for the rest"}
    )  # after a clause word: a clause
    m = re.search(r"8\.21", BOOK_PAGE)
    assert TF.table_value(BOOK_PAGE, m)


def test_a_stored_clause_found_only_in_a_table_is_not_shown_and_others_stay(temp_db):
    _make(
        [
            _line(
                1,
                "Question",
                "Question",
                clause="8.21",
                ask="concern",
                quote_unverified="",
            ),
            _line(
                2,
                "Question",
                "Question",
                clause="7.16",
                ask="concern",
                quote_unverified="",
            ),
            _line(
                3,
                "Question",
                "Question",
                clause="9.9",
                ask="concern",
                quote_unverified="",
            ),
        ],
        book_page=BOOK_PAGE,
    )
    v = _view()
    first, second, third = (_point(v, n) for n in (1, 2, 3))
    assert (
        first["clause"] == ""
        and not first["has_clause"]
        and CLAUSE_NOT_FOUND in first["code_note"]
    )
    assert second["clause"] == "7.16" and second["has_clause"]
    assert (
        third["clause"] == "9.9"
    )  # not on any page of the book: the run's own check decided it, left as stored
