# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""AI-FIRST OUTPUT (owner decision of 7 Dec 2026; `aim_review_ai_first`, card rule `RULE_AI_FIRST`, switch CRS_AI_FIRST_ENABLED): the
AI's own label, words and grouping reach the sheets unchanged, code's checks are flags, and with the switch off nothing changes.
Invented papers, standards, fields, numbers and words only."""

from __future__ import annotations

import re

import pytest

from app import (
    aim_review,
    aim_review_client_crs,
    aim_review_completeness,
    aim_review_signoff,
    aim_review_store,
    aim_review_view,
    db,
)
from app import aim_review_ai_first as AF
from app import aim_review_card as K
from app import (
    aim_review_contractor as C,
)
from app import aim_review_one_finding as OF
from app.aim_review import clause_flag as CF
from app.aim_review.verify import CLAUSE_NOT_FOUND, clause_in_book
from app.config import settings
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture

KNOWS = "engineering knowledge (book not held)"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)


def _q(i: int, **over) -> dict:
    """A Question the AI asked about a stated value, its quote verified."""
    base = {"field": f"Invented field {i}", "quote": f"Invented field {i} 10 barg", "ask": "concern", "deferred": 0, "quote_unverified": "",
            "comment": f"Invented request {i}: please state the invented basis.", "item_id": f"C{i:02d}"}  # fmt: skip
    return _line(i, "Question", "Question", **{**base, **over})


def _make(lines) -> None:
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=lines)


def _view(scope=None) -> dict:
    conn = db.connect()
    return aim_review_view.build(conn, aim_review_store.run(conn, RUN), scope)


def _row(v: dict, n: int) -> dict:
    return next(c for c in [*v["comments"], *v["confirmations"]] if n in c["lines"])


def _point(v: dict, n: int) -> dict:
    return next(p for p in v["points"] if p["n"] == n)


def _complete(v: dict) -> None:
    conn = db.connect()
    run = aim_review_store.run(conn, RUN)
    assert aim_review_completeness.checked(conn, run, v)[1]["ok"]
    counts = C.counts_of(v)
    assert (
        counts["in_file"] + counts["not_issued"] == counts["points"] == len(v["points"])
    )


# ------------------------------------------------------------------------------------------------ the switch


def test_the_rule_is_in_force_only_with_its_switch_and_then_without_the_rules_that_rewrite(
    monkeypatch,
):
    assert K.RULE_AI_FIRST not in K.rules_in_force()
    assert set(K.AI_FIRST_BYPASSES) <= set(K.rules_in_force())
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)
    assert K.RULE_AI_FIRST in K.rules_in_force()
    assert not set(K.AI_FIRST_BYPASSES) & set(K.rules_in_force())


def test_with_the_switch_off_the_view_is_the_one_before(temp_db):
    _make([_q(1, code_note=aim_review.NO_ASK + ": invented reason"), _q(2)])
    v = _view()
    assert not aim_review.sendable(_point(v, 1)) and "flags" not in _point(v, 2)
    assert all(K.RULE_AI_FIRST not in c and "flags" not in c for c in v["comments"])


# ------------------------------------------------------------------------------------------------ the line as the AI wrote it


@pytest.mark.parametrize(
    "mark",
    [
        aim_review.NO_ASK + ": states a pass",  # asks.mark
        aim_review.QUOTE_NOT_SHOWN,  # support.s4d_support
        aim_review.STATED_NOT_VERIFIED,
        aim_review.MAY_BE_UNREAD,
        aim_review.DIFFERENT_ITEMS_HELD + ': page 2 "A" / page 3 "B"',
        aim_review.OWN_PLACE_ANSWER
        + ': the paper may state what it asks, on its own page 3: "x"; an engineer to check',
    ],
)
def test_a_code_check_that_held_or_kept_a_line_off_is_a_flag_and_the_line_is_sent_as_written(
    temp_db, on, mark
):
    _make([_q(1, code_note=mark, ask="concern")])
    v = _view()
    p = _point(v, 1)
    assert aim_review.sendable(p) and not aim_review.held_for_engineer(p)
    assert p["flags"] == [AF.FLAGGED[mark.split(":")[0]]] and p["code_note"].startswith(
        f"{AF.FLAG}: "
    )
    row = _row(v, 1)
    assert (
        row in v["comments"]
        and row["we_ask"] == "Invented request 1: please state the invented basis."
    )
    assert row["flags"] == p["flags"]
    _complete(v)


def test_the_second_reader_never_relabels_the_first_readers_label_stands_flagged_for_every_viewer(
    temp_db, on
):
    note = "readers differ: first Not met, second Met: invented reason"
    _make(
        [
            _line(
                1,
                "Question",
                "Question",
                code_note=note,
                comment="Invented: the value breaks the rule.",
            )
        ]
    )

    class _NoBook:
        is_admin = False

        def may_read(self, doc_id):
            return doc_id != BOOK

    for v in (_view(), _view(_NoBook())):
        p = _point(v, 1)
        assert p["label"] == "Not met" and AF.DISCREPANCY in p["flags"]
        assert _row(v, 1)["severity"] == K.MUST_FIX
    v = _view()
    assert aim_review_signoff.status(
        db.connect(), aim_review_store.run(db.connect(), RUN), v
    )["discrepancies"] == [{"part": "comment", "n": 1}]


def test_a_comment_the_whole_paper_check_cut_keeps_its_full_text(temp_db, on):
    note = ('side claim answered: the paper covers "the size" on page 4: "Invented size 8" - cut from the comment, which read '
            'before the cut: "Invented: state the size and the rating."')  # fmt: skip
    _make([_q(1, comment="Invented: state the rating.", code_note=note)])
    v = _view()
    assert (
        _row(v, 1)["we_ask"] == "Invented: state the size and the rating."
        and AF.CUT_KEPT in _point(v, 1)["flags"]
    )


# ------------------------------------------------------------------------------------------------ grouping only where the AI grouped


def test_code_never_groups_lines_the_ai_did_not_group_and_keeps_the_ai_s_own_groups(
    temp_db, on
):
    same = {
        "item_id": "C01",
        "comment": "Invented: the same words.",
        "field": "Invented field",
    }
    _make(
        [
            _q(1, **same),
            _q(2, **same),
            _q(3, code_note="same point as line 3"),
            _q(4, code_note="same point as line 3"),
        ]
    )
    v = _view()
    assert [c["lines"] for c in v["comments"]] == [[1], [2], [3, 4]]
    joined = _row(v, 3)["we_ask"]
    assert "Invented request 3" in joined and "Invented request 4" in joined
    _complete(v)


def test_values_left_open_keep_each_line_s_own_words_never_the_blank_template(
    temp_db, on
):
    open_ = {
        "ask": "open",
        "deferred": 1,
        "quote": "TBA",
        "source": KNOWS,
        "book_document_id": None,
        "standard": "",
        "clause": "",
    }
    _make([_q(i, **open_) for i in (1, 2, 3)])
    v = _view()
    assert len(v["comments"]) == 3
    for i in (1, 2, 3):
        row = _row(v, i)
        assert (
            row["we_ask"] == f"Invented request {i}: please state the invented basis."
        )
        assert (
            OF.BLANK_ASK not in row["we_ask"]
            and OF.BLANK_ONE_ASK not in row["we_ask"]
            and row.get(OF.MARK) is None
        )
        assert row["severity"] == K.MISSING
    _complete(v)


# ------------------------------------------------------------------------------------------------ the AI's own words and class


@pytest.mark.parametrize(
    "label,shown,want",
    [
        ("Not met", "AI opinion: not met", K.MUST_FIX),
        ("AI opinion", "AI opinion", K.RECOMMEND),
        ("Question", "Question", K.CLARIFY),
        # code's own calculation is a flag for the checking engineer, never the class (numbers lane, owner 7 Dec 2026)
        ("Question", aim_review_store.FAIL_BY_CODE, K.CLARIFY),
        ("AI opinion", aim_review_store.FAIL_BY_CODE, K.RECOMMEND),
    ],
)
def test_the_class_is_the_ai_s_own_label_one_for_one(temp_db, on, label, shown, want):
    _make(
        [
            _line(
                1,
                label,
                shown,
                comment="Invented: the device shall be tested.",
                source=KNOWS,
            )
        ]
    )
    v = _view()
    row = _row(v, 1)
    assert row["severity"] == want
    assert (
        row["we_ask"] == "Invented: the device shall be tested."
    )  # never "should", never a sentence before it
    assert aim_review_client_crs.honest_class(row, [_point(v, 1)]) == (
        want,
        row["basis"],
    )


def test_a_value_no_verified_quote_shows_is_a_flag_never_a_sentence_before_the_ask(
    temp_db, on
):
    _make([_q(1, quote="", quote_unverified=1, ask="confirm")])
    row = _row(_view(), 1)
    assert (
        not row["we_ask"].startswith(K.VALUE_NOT_SHOWN)
        and AF.VALUE_NOT_SHOWN in row["flags"]
    )


def test_the_client_sheet_and_team_file_carry_the_ai_rows_and_the_counts_hold(
    temp_db, on
):
    _make(
        [
            _q(1, code_note=aim_review.NO_ASK + ": x"),
            _q(2),
            _line(3, "Met", "AI opinion: met", comment="Invented met."),
        ]
    )
    v = _view()
    data, _info = aim_review_client_crs.build_v2(v, {})
    assert (
        data and C.counts_of(v)["in_file"] == 2
    )  # the met point waits for the engineer, as before (a sign-off rule)
    assert _row(v, 3)["to_confirm"] and _row(v, 3) in v["confirmations"]
    from app.aim_review_sheet import team_note

    assert "Flags: " + AF.FLAGGED[aim_review.NO_ASK] in team_note(_row(v, 1))
    _complete(v)


def test_a_review_signed_before_the_rule_keeps_its_rules(temp_db, on, monkeypatch):
    """A sign-off recorded the rules it was signed under (`aim_review_signoff.card_rules`): one made before this rule keeps the
    sheet it was signed with, the switch on or off."""
    _make([_q(1, code_note=aim_review.NO_ASK + ": x")])
    recorded = tuple(r for r in K.CARD_RULES if r != K.RULE_AI_FIRST)
    monkeypatch.setattr(aim_review_signoff, "card_rules", lambda conn, run_id: recorded)
    v = _view()
    assert not aim_review.sendable(_point(v, 1)) and all(
        K.RULE_AI_FIRST not in c for c in v["comments"]
    )


# ------------------------------------------------------------------------------------------------ the clause the AI cited


class _Text:
    def __init__(self, pages):
        self._pages = pages

    def pages(self, _book):
        return self._pages


def test_an_unconfirmed_clause_is_kept_and_flagged_with_the_switch_on_and_blank_with_it_off(
    monkeypatch,
):
    line = {"book_document_id": BOOK, "clause": "9.9", "code": ""}
    CF.keep_clause_if_found(line, _Text({1: "4.1 Invented heading"}))
    assert line == {"book_document_id": BOOK, "clause": "", "code": CLAUSE_NOT_FOUND}
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)
    line = {"book_document_id": BOOK, "clause": "9.9", "code": ""}
    CF.keep_clause_if_found(line, _Text({1: "4.1 Invented heading"}))
    assert line == {"book_document_id": BOOK, "clause": "9.9", "code": CLAUSE_NOT_FOUND}


#: An invented rule-book page: a heading on a line of its own, and a table whose cells are bare figures, "8.21" among them.
BOOK_PAGE = "\n".join(["7.16 ", "Invented relief rules", "The invented device shall be tested.", "Invented size 8", "0.111", "8.21",
                       "Invented size 10", "0.222"])  # fmt: skip


def test_a_number_between_figures_is_a_table_cell_only_when_asked_and_a_heading_never_is():
    assert clause_in_book(
        "8.21", {1: BOOK_PAGE}
    )  # the run's check as it was: unchanged
    assert not clause_in_book("8.21", {1: BOOK_PAGE}, table_cells=False)
    assert clause_in_book("7.16", {1: BOOK_PAGE}, table_cells=False)
    assert CF.table_value(BOOK_PAGE, re.search(r"8\.21", BOOK_PAGE))
    # reviewer A of #2182: a heading over its first sub-clause, and a heading after the page's number, are never table cells
    assert clause_in_book(
        "4.2",
        {
            1: "Invented intro.\n4.2\n4.2.1\nInvented heading\nThe device shall be tested.\n"
        },
        table_cells=False,
    )
    assert clause_in_book(
        "4.2",
        {1: "12\n4.2\nInvented heading\nThe device shall be tested.\n"},
        table_cells=False,
    )


def _store_page(text: str, page: int, doc: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO pages (document_id, page_no, text, char_count, needs_ocr, batch_no) VALUES (?,?,?,?,0,0)",
            (doc, page, text, len(text)),
        )


def test_a_stored_clause_the_book_prints_only_in_a_table_is_flagged_never_removed(
    temp_db, on
):
    _make(
        [
            _q(1, clause="8.21"),
            _q(2, clause="7.16"),
            _q(3, clause="9.9", code_note=aim_review.NOT_JUDGED),
        ]
    )
    _store_page(BOOK_PAGE, 1, BOOK)
    v = _view()
    first, second = _point(v, 1), _point(v, 2)
    assert first["clause"] == "8.21" and CF.TABLE_ONLY in first["flags"]
    assert second["clause"] == "7.16" and CF.TABLE_ONLY not in (
        second.get("flags") or []
    )
    assert CF.TABLE_ONLY not in (_point(v, 3).get("flags") or [])


def test_the_editor_pass_never_moves_a_point_into_a_code_composed_list_under_the_rule():
    from app import aim_review_editor_pass as EP

    out = {
        "comment": [{"n": 1, "lines": [1]}, {"n": 2, "lines": [2]}],
        "confirmation": [],
    }
    move = {"kind": "move", "part": "comment", "from_parts": ["comment", "comment"], "from": [[1], [2]], "lines": [1, 2],
            "parts": [{"part": "comment", "lines": [1, 2], "keep": [1]}]}  # fmt: skip
    assert EP._apply(move, out, {}, {}, (K.RULE_AI_FIRST,), None, OF) is out
