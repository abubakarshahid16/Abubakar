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


@pytest.fixture
def off(monkeypatch):
    """The way back: the switch off."""
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)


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


def test_the_switch_is_on_by_default_owner_decision_of_7_dec():
    assert settings.crs_ai_first_enabled is True
    assert K.RULE_AI_FIRST in K.rules_in_force()


def test_the_rule_is_in_force_only_with_its_switch_and_then_without_the_rules_that_rewrite(
    monkeypatch,
):
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
    assert K.RULE_AI_FIRST not in K.rules_in_force()
    assert set(K.AI_FIRST_BYPASSES) <= set(K.rules_in_force())
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)
    assert K.RULE_AI_FIRST in K.rules_in_force()
    assert not set(K.AI_FIRST_BYPASSES) & set(K.rules_in_force())


def test_with_the_switch_off_the_view_is_the_one_before(temp_db, off):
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
        "page": 3,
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
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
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


# ------------------------------------------------------------------------------------------------ invariants with the switch on
# (reviewer A of #2184: decisions, sign-off, completeness and privacy hold whatever the switch; invented values only)

from app import aim_review_decisions as D  # noqa: E402
from app import aim_review_sheet  # noqa: E402
from app import aim_review_to_confirm as TC  # noqa: E402
from tests.test_g_signoff import CODE, client  # noqa: E402

BASE = f"/api/reviews/papers/{PAPER}/general"


def _decide(row: dict, part: str, state: str, text: str | None = None) -> None:
    conn = db.connect()
    D.record(
        conn,
        RUN,
        PAPER,
        row,
        part,
        state,
        actor="u_inv",
        text=text,
        reason="invented reason",
    )
    conn.commit()


def _both(v: dict) -> list[dict]:
    return [*v["comments"], *v["confirmations"]]


def test_an_engineer_decision_made_before_the_switch_stays_on_its_row(
    temp_db, monkeypatch
):
    """A held line (quote support doubt) is a confirmation with the switch off; the engineer REJECTS it; the switch goes on: the
    rejection is still on that line's row (F, 27 Nov 2026: a regrouping never takes a decision off an unsigned review)."""
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
    _make([_q(1, code_note=aim_review.QUOTE_NOT_SHOWN), _q(2)])
    row = next(c for c in _view()["confirmations"] if 1 in c["lines"])
    _decide(row, "confirmation", D.REJECT)
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)
    v = _view()
    assert (_row(v, 1).get("decision") or {}).get("state") == D.REJECT
    assert _row(v, 2).get(K.RULE_AI_FIRST)  # the undecided line: the AI's own row
    _complete(v)


def test_two_lines_one_decided_group_stay_decided_with_the_words_they_were_decided_on(
    temp_db, monkeypatch
):
    """Two lines the earlier grouping made ONE comment; the engineer EDITS it; the switch goes on: one row, the same lines, the same
    words, the edit on it; the other lines are the AI's own rows."""
    same = {
        "item_id": "C01",
        "comment": "Invented: the same words.",
        "field": "Invented field",
    }
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
    _make([_q(1, **same), _q(2, **same), _q(3)])
    before = next(c for c in _view()["comments"] if 1 in c["lines"])
    assert before["lines"] == [1, 2]
    _decide(before, "comment", D.EDIT, text="Invented engineer words.")
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)
    v = _view()
    row = _row(v, 1)
    assert (
        row["lines"] == [1, 2] and row["decision"]["text"] == "Invented engineer words."
    )
    assert (row["we_ask"], row["severity"], row["title"]) == (
        before["we_ask"],
        before["severity"],
        before["title"],
    )
    assert not row.get(K.RULE_AI_FIRST) and _row(v, 3).get(K.RULE_AI_FIRST)
    _complete(v)


def test_a_decision_on_an_ai_first_row_is_recorded_as_one_and_keeps_that_row(
    temp_db, on
):
    _make([_q(1), _q(2)])
    row = _row(_view(), 1)
    _decide(row, "comment", D.ACCEPT)
    with db.connect() as conn:
        original = conn.execute(
            f"SELECT original FROM {aim_review_store.DECISIONS}"
        ).fetchone()[0]
    assert D.marked(original, D.SHOWN_AI_FIRST)
    v = _view()
    assert _row(v, 1)["decision"]["state"] == D.ACCEPT and _row(v, 1)[K.RULE_AI_FIRST]
    assert _row(v, 1)["we_ask"] == row["we_ask"]


def test_an_ai_read_as_met_or_not_applying_waits_worded_as_before_advice_for_knowledge(
    temp_db, on
):
    """The engineer-facing confirmation of the AI's own Met / Does not apply keeps `aim_review_to_confirm.ask`'s words."""
    _make([_line(1, "Met", "AI opinion: met", comment="Invented reason one."),
           _line(2, "Does not apply", "AI opinion: does not apply", comment="Invented reason two.", source=KNOWS)])  # fmt: skip
    v = _view()
    one, two = _row(v, 1), _row(v, 2)
    assert one in v["confirmations"] and one["we_ask"] == TC.ask(
        one["to_confirm"], "Invented reason one."
    )
    assert two["we_ask"] == TC.ask(
        two["to_confirm"], "Invented reason two.", advice=True
    )
    assert one["basis"] == K.BASIS_AI and two["basis"] == K.BASIS_ADVICE
    _complete(v)


def test_a_question_the_ai_read_as_met_waits_as_the_ai_s_reading_not_as_a_question(
    temp_db, on
):
    _make([_q(1, code_note=aim_review.AI_MET_UNPROVEN, comment="Invented reason.")])
    v = _view()
    row = _row(v, 1)
    assert row in v["confirmations"] and row["to_confirm"] == TC.MET
    assert row["basis"] == K.BASIS_AI and row["we_ask"] == TC.ask(
        TC.MET, "Invented reason."
    )


#: Lines each carrying one of code's flags, and one plain line.
FLAGGED_LINES = [
    lambda: _q(1, code_note=aim_review.NO_ASK + ": invented reason"),
    lambda: _q(2, code_note=aim_review.QUOTE_NOT_SHOWN),
    lambda: _line(
        3,
        "Question",
        "Question",
        code_note="readers differ: first Not met, second Met: invented reason",
        comment="Invented: the value breaks the rule.",
    ),
    lambda: _q(4, code_note=CLAUSE_NOT_FOUND),
    lambda: _q(5),
]


def _cells(data: bytes) -> list[str]:
    import io

    from openpyxl import load_workbook

    return [
        str(x)
        for ws in load_workbook(io.BytesIO(data))
        for r in ws.iter_rows(values_only=True)
        for x in r
        if x is not None
    ]


def _flag_words() -> list[str]:
    return [*set(AF.FLAGGED.values()), AF.DISCREPANCY, AF.CUT_KEPT, AF.READING, AF.JUDGMENT, AF.VALUE_NOT_SHOWN, AF.NO_WORDS,
            "Flags:", f"{AF.FLAG}:", "UNRESOLVED"]  # fmt: skip


def test_every_sendable_line_is_sent_once_and_no_flag_reaches_the_client_sheet_or_the_contractor_copy(
    temp_db, on
):
    _make([f() for f in FLAGGED_LINES])
    c = client(PAPER, BOOK)
    v = _view()
    sent = [n for row in _both(v) for n in row["lines"]]
    assert sorted(sent) == sorted(
        {p["n"] for p in v["points"] if aim_review.sendable(p) or TC.kind(p)}
    )
    assert len(sent) == len(set(sent)) == 5
    assert any(row.get("flags") for row in _both(v))
    team = c.get(f"{BASE}/sheet", params={"run_id": RUN})
    assert team.status_code == 200 and any(
        "Flags:" in x for x in _cells(team.content)
    )  # the team file names them
    crs = c.get(f"{BASE}/sheet", params={"run_id": RUN, "copy": "crs"})
    assert crs.status_code == 200
    assert not [w for w in _flag_words() for x in _cells(crs.content) if w in x]
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    copy = c.get(f"{BASE}/sheet", params={"run_id": RUN, "copy": "contractor"})
    assert copy.status_code == 200, copy.text
    assert not [w for w in _flag_words() for x in _cells(copy.content) if w in x]
    for row in _both(_view()):  # "We ask" holds the AI's own words, never a flag
        assert not [w for w in _flag_words() if w in str(row["we_ask"])]


def _files(c) -> tuple[list[str], bytes, bytes]:
    team = c.get(f"{BASE}/sheet", params={"run_id": RUN})
    crs = c.get(f"{BASE}/sheet", params={"run_id": RUN, "copy": "crs"})
    copy = c.get(f"{BASE}/sheet", params={"run_id": RUN, "copy": "contractor"})
    assert team.status_code == crs.status_code == copy.status_code == 200, (
        team.text,
        crs.text,
        copy.text,
    )
    return _cells(team.content), _cells(crs.content), _cells(copy.content)


@pytest.mark.parametrize("signed_on", [False, True])
def test_a_signed_review_keeps_its_files_whatever_the_switch_says_later(
    temp_db, monkeypatch, signed_on
):
    """Signed with the switch off (every review signed before this change) or on: every later download, the switch either way,
    gives the same team file, client sheet and contractor copy, and the page, the files and the counts agree."""
    monkeypatch.setattr(settings, "crs_ai_first_enabled", signed_on)
    _make([f() for f in FLAGGED_LINES])
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    first = _files(c)
    page = _view()
    assert (
        K.RULE_AI_FIRST in page["signoff"]["signed"]["counts"]["card_rules"]
    ) is signed_on
    issued = C.parse_issued(page["counts"]["issued"]["sentence"])
    for later in (True, False):
        monkeypatch.setattr(settings, "crs_ai_first_enabled", later)
        assert _files(c) == first
        _complete(_view())
    assert issued and C.parse_issued(_view()["counts"]["issued"]["sentence"]) == issued


def test_the_page_the_team_file_and_the_sheets_state_the_same_counts_with_the_switch_on(
    temp_db, on
):
    _make(
        [
            *(f() for f in FLAGGED_LINES),
            _line(6, "Met", "AI opinion: met", comment="Invented reason."),
        ]
    )
    c = client(PAPER, BOOK)
    v = _view()
    _complete(v)
    issued = v["counts"]["issued"]
    assert issued["rows"] == len(v["comments"]) + sum(
        1 for x in v["confirmations"] if not x.get("to_confirm")
    )
    page = C.parse_issued(issued["sentence"])
    team = next(
        x
        for x in (
            C.parse_issued(t)
            for t in _cells(c.get(f"{BASE}/sheet", params={"run_id": RUN}).content)
        )
        if x
    )
    assert page == team
    assert (
        aim_review_sheet.flags_words(["a", "b"]) == "Flags: a; b."
        and aim_review_sheet.flags_words([]) is None
    )


def test_a_line_the_ai_wrote_no_request_for_is_still_sent_flagged(temp_db, on):
    _make([_q(1, comment="", ask="concern"), _q(2)])
    v = _view()
    row = _row(v, 1)
    # never an empty row (22 Dec 2026 baseline): its checklist item's own words, flagged as the AI's, to be checked
    assert row in v["comments"] and AF.ITEM_WORDS in row["flags"]
    assert row["we_ask"] == f"{AF.ITEM_ASK} invented topic"
    _complete(v)


def test_a_comment_that_says_must_stays_a_clarification_question_when_the_ai_label_is_a_question(
    temp_db, on
):
    _make([_q(1, comment="Invented: the device must be tested and shall be sized.")])
    v = _view()
    assert _row(v, 1)["severity"] == K.CLARIFY
    assert AF.severity_of(_point(v, 1)) == K.CLARIFY


# ------------------------------------------------------------------------------------------------ decided rows: audience, hidden books, overlap

from tests.test_o14_company_paper_review import _role  # noqa: E402

SECRET = "STD-SECRET-77"


class _NoBook:
    is_admin = False

    def may_read(self, doc_id):
        return doc_id != BOOK


def _mark_per_issue() -> None:
    from app import aim_review_merge as M

    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET grouping_version = ? WHERE run_id = ?",
            (M.PER_ISSUE, RUN),
        )


def test_a_decision_on_a_company_paper_keeps_its_company_words_and_audience_with_the_switch_on(
    temp_db, monkeypatch
):
    """A paper the COMPANY issued, a row decided with the switch off: viewed with the switch on it reads and is addressed exactly as
    it did (the earlier rules include the company wording), and the undecided row is worded for COMPANY too."""
    from app import paper_issuer

    _doc(PAPER, "invented-terms.pdf")
    _doc(BOOK, "invented-book.pdf")
    _role(PAPER, "CONTRACT_DOCUMENT")
    make_run(
        lines=[
            _q(1, comment="Contractor to confirm the invented warranty period."),
            _q(2, comment="Contractor to state the invented spares list."),
        ]
    )
    _mark_per_issue()
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
    v = _view()
    before = _row(v, 1)
    assert before["audience"] == "company" and before["we_ask"].startswith(
        paper_issuer.contract_gap()
    )
    _decide(before, "comment", D.ACCEPT)
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)
    v = _view()
    row, other = _row(v, 1), _row(v, 2)
    assert row["decision"]["state"] == D.ACCEPT and not row.get(K.RULE_AI_FIRST)
    assert (row["we_ask"], row.get("audience"), row["basis"]) == (
        before["we_ask"],
        "company",
        before["basis"],
    )
    assert other.get("audience") == "company" and other["we_ask"].startswith(
        paper_issuer.contract_gap()
    )
    _complete(v)


def test_a_restricted_viewer_s_decided_row_never_shows_a_hidden_books_name_clause_or_id(
    temp_db, monkeypatch
):
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
    _make(
        [
            _q(1, standard=SECRET, clause="4.1.9", comment=f"Invented: {SECRET} asks for a test."),
            _q(2),
        ]
    )  # fmt: skip
    _decide(_row(_view(), 1), "comment", D.ACCEPT)
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)
    v = _view(_NoBook())
    row = _row(v, 1)
    assert row["decision"]["state"] == D.ACCEPT and not row.get(K.RULE_AI_FIRST)
    text = repr(row)
    assert SECRET not in text and "4.1.9" not in text and BOOK not in text
    assert aim_review_view.HIDDEN_BOOK_WORDS in text
    # the same decided row, seen by someone who may open the book, does name it
    assert SECRET in repr(_row(_view(), 1))


def test_a_restricted_viewer_never_gets_the_full_text_before_a_cut_of_a_hidden_book(
    temp_db, on
):
    note = (f'side claim answered: the paper covers "the size" on page 4: "Invented size 8" - cut from the comment, which read '
            f'before the cut: "Invented: {SECRET} asks for the size and the rating."')  # fmt: skip
    _make([_q(1, standard=SECRET, comment="Invented: state the rating.", code_note=note)])
    v = _view(_NoBook())
    assert SECRET not in repr(v) and AF.CUT_KEPT not in repr(_point(v, 1))
    # for a viewer who may open the book the full text is kept
    full = _view()
    assert (
        SECRET in _row(full, 1)["we_ask"] and AF.CUT_KEPT in _point(full, 1)["flags"]
    )


def test_overlapping_decided_groups_put_every_line_on_one_row_only(temp_db, monkeypatch):
    """Two recorded decisions share line 2 (one on lines 1-2, one on 2-3): the newer wins, the other is skipped, and no line is sent
    twice."""
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
    _make([_q(1), _q(2), _q(3), _q(4)])
    base = _row(_view(), 1)
    for lines in ([1, 2], [2, 3]):
        _decide({**base, "lines": lines, "n": lines[0]}, "comment", D.ACCEPT)
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)
    v = _view()
    sent = [n for row in _both(v) for n in row["lines"]]
    assert sorted(sent) == sorted(set(sent)) and set(sent) >= {1, 2, 3, 4}
    assert sum(1 for n in sent if n == 2) == 1
