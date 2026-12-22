# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The general review in the client's seven-column comment sheet (master plan, 6 Dec 2026, priority 1 item 3;
`aim_review_client_crs`). Invented papers, numbers and words only (`test_aim_sheet_rule`'s run)."""

from __future__ import annotations

import io
import json
import re

import pytest
from openpyxl import load_workbook

from app import aim_review_card as K
from app import aim_review_client_crs as X
from app import aim_review_contractor as C
from app import aim_review_merge as M
from app import aim_review_store, db
from app.aim_review_gate import AI_MARK
from app.aim_review_store import FAIL_BY_CODE, PASS_BY_CODE
from app.crs_export import HEADER_FIELDS, HEADERS, SUBTITLE
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client
from tests.test_o14_company_paper_review import _marked, _role, _stored_pair

BASE = f"/api/reviews/papers/{PAPER}/general"
LABELS = [lab for lab, _k in HEADER_FIELDS] + [
    X.NUMBER,
    X.REVISION,
    X.REVIEW_DATE,
    X.REVIEWED_BY,
    X.POINTS,
]
#: The counts line of a sheet in the layout a review signed before the one definition of issued keeps.
COUNTS = re.compile(
    r"^(\d+) points reviewed, (\d+) in this file(?:, (\d+) not issued: (.*))?$"
)


def _classified(
    number: str | None = "INV-PMP-0001",
    revision: str | None = "Rev. B",
    title: str | None = "Invented pump datasheet",
):
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO document_classification (document_id, suggested_by, document_number, revision, title) VALUES (?,?,?,?,?)",
            (PAPER, "test", number, revision, title),
        )


@pytest.fixture
def world(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run()
    return client(PAPER, BOOK)


def _get(c, run=RUN, status=200):
    r = c.get(f"{BASE}/sheet", params={"run_id": run, "copy": "crs"})
    assert r.status_code == status, r.text
    return r


def _sheet(c, run=RUN):
    r = _get(c, run)
    ws = load_workbook(io.BytesIO(r.content))[X.SHEET]
    values = [list(v) for v in ws.iter_rows(values_only=True)]
    top = next(i for i, v in enumerate(values) if v[0] == HEADERS[0])
    # the professional layout (CRS output audit A6): a label in column A (value in C) or E (value in F); an empty value is None
    head = {k: (v or None) for k, v in X._header_said(values, top).items()}
    rows = [v for v in values[top + 1 :] if any(x is not None for x in v)]
    return {
        "ws": ws,
        "values": values,
        "top": top,
        "head": head,
        "rows": rows,
        "response": r,
    }


def _page(c, run=RUN):
    r = c.get(f"{BASE}?run_id={run}")
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------------------------------------ header block


def test_the_header_block_names_the_paper_the_date_the_reviewer_and_the_counts(world):
    _classified()
    s = _sheet(world)
    assert s["values"][1][0] == SUBTITLE
    # a COMPACT header (CRS output audit A6): the template's six beside the paper's four, then ONE counts line; no list of cited
    # books, no statistics to confirm, no explanation of rows (those are the team file's first sheet)
    assert [k for k in s["head"] if k not in (SUBTITLE,)] == [
        lab
        for pair in zip(
            [lab for lab, _k in HEADER_FIELDS],
            [X.NUMBER, X.REVISION, X.REVIEW_DATE, X.REVIEWED_BY, None, None],
            strict=True,
        )
        for lab in pair
        if lab
    ] + [X.POINTS]
    assert (
        s["top"] == 10
    )  # the column-header row is row 11 (it was row 44 with the long header block)
    head = s["head"]
    assert head["Document Title:"] == "Invented pump datasheet"
    assert head[X.NUMBER] == "INV-PMP-0001" and head[X.REVISION] == "B"
    assert head["Submittal No.:"] == "INV-PMP-0001 Rev B"
    assert head[X.REVIEW_DATE] == "2026-11-18"
    assert head[X.REVIEWED_BY] == AI_MARK  # until an engineer signs
    assert (
        head["Date Issued:"] is None
    )  # a draft is not issued: nothing, never a guessed date
    assert C.parse_issued(head[X.POINTS]) is not None
    assert (
        'filename="client-crs-invented-paper.xlsx"'
        in s["response"].headers["content-disposition"]
    )
    assert all(r[1] == "INV-PMP-0001 Rev B" for r in s["rows"])  # Document Name


def test_a_paper_with_no_recorded_number_says_so_and_uses_its_name(world):
    s = _sheet(world)
    # never an empty cell (live walk, 7 Dec 2026): no identity of the paper is recorded at all
    assert s["head"][X.NUMBER] == s["head"][X.REVISION] == X.NOT_RECORDED
    assert s["head"]["Document Title:"] == "invented-paper.pdf" and all(
        r[1] == "invented-paper.pdf" for r in s["rows"]
    )


def test_a_classified_paper_with_no_number_or_revision_says_they_are_not_stated(world):
    _classified(number=None, revision=None, title="Invented procedure")
    s = _sheet(world)
    assert s["head"][X.NUMBER] == s["head"][X.REVISION] == X.NOT_STATED
    _classified(number="INV-PRC-0002", revision=None, title="Invented procedure")
    s = _sheet(world)
    assert (
        s["head"][X.NUMBER] == "INV-PRC-0002" and s["head"][X.REVISION] == X.NOT_STATED
    )


# ------------------------------------------------------------------------------------------------ seven columns, 1..N


def test_seven_columns_and_rows_numbered_one_to_n_one_decision_each(world):
    s = _sheet(world)
    page = _page(world)
    assert s["values"][s["top"]] == list(HEADERS) and s["ws"].max_column == 7
    # a point the AI alone read as met or not applying is no row until an engineer accepts it (owner, 6 Dec 2026)
    n = len(page["comments"]) + sum(
        1 for cm in page["confirmations"] if not cm.get("to_confirm")
    )
    assert n > 1 and [r[0] for r in s["rows"]] == list(range(1, n + 1))
    assert all(
        r[4] == AI_MARK and r[5] is None and r[6] is None for r in s["rows"]
    )  # Comment By; the two columns to come
    for row, cm in zip(
        s["rows"], page["comments"], strict=False
    ):  # page order: each row is its comment, its request first (CRS output audit A7)
        assert C._ask(cm) in row[3]


# ------------------------------------------------------------------------------------------------ counts line, 409 on a difference


def test_the_counts_line_adds_up_m_plus_k_is_n(world):
    s = _sheet(world)
    page = _page(world)
    got = C.parse_issued(s["head"][X.POINTS])
    # the points to confirm wait for the engineer, outside the file (owner, 6 Dec 2026: `aim_review_to_confirm`)
    covered = sum(
        len(cm["lines"])
        for cm in [*page["comments"], *page["confirmations"]]
        if not cm.get("to_confirm")
    )
    assert got["points"] == page["counts"]["points"] == 6
    assert (
        got["in_file"] == covered
        and got["in_file"] + got["not_issued"] == got["points"]
    )
    assert got["reasons_sum"] == got["not_issued"] and got["where"] == C.THIS_FILE
    assert got["rows"] == len(s["rows"]) == got["comments"] + got["confirmations"]
    # the page states the same numbers in the same words (CRS output audit A9)
    issued = page["counts"]["issued"]
    assert s["head"][X.POINTS] == issued["sentence"].replace(
        C.CONTRACTOR_FILE, C.THIS_FILE
    )


def test_every_point_in_the_file_says_n_in_this_file(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(
        lines=[_line(1, "Not met", FAIL_BY_CODE), _line(2, "Question", "Question")]
    )
    s = _sheet(client(PAPER, BOOK))
    assert s["head"][X.POINTS] == (
        "2 points reviewed, 2 in this file. 2 rows for the contractor: 2 comments and 0 please-confirm questions."
    )


@pytest.mark.parametrize(
    "fault",
    ["counts", "dropped row", "numbering", "eighth column", "row text"],
)
def test_a_sheet_whose_counts_or_rows_differ_is_refused_with_409(
    world, monkeypatch, fault
):
    """PLANTED FAULTS: each is caught by the read-back and answered 409 with a sentence of counts (no document text)."""
    if fault == "counts":
        real = C.counts_of
        monkeypatch.setattr(
            C,
            "counts_of",
            lambda v: {
                **real(v),
                "in_file": real(v)["in_file"] - 1,
                "not_issued": real(v)["not_issued"] + 1,
            },
        )
    elif fault == "dropped row":
        real_rows = X.rows_of
        monkeypatch.setattr(X, "rows_of", lambda v, name: real_rows(v, name)[:-1])
    elif fault == "numbering":
        real_rows = X.rows_of
        monkeypatch.setattr(
            X,
            "rows_of",
            lambda v, name: [[r[0] + 1, *r[1:]] for r in real_rows(v, name)],
        )
    elif fault == "eighth column":
        real_rows = X.rows_of
        monkeypatch.setattr(
            X, "rows_of", lambda v, name: [[*r, "extra"] for r in real_rows(v, name)]
        )
    else:
        real_write = X._write

        def wrong(ws, r, c, v):
            return real_write(
                ws,
                r,
                c,
                "edited by hand"
                if c == 4 and isinstance(v, str) and "\nBasis: " in v
                else v,
            )

        monkeypatch.setattr(X, "_write", wrong)
    r = _get(world, status=409)
    # a wrong count is caught by the team file's own read-back of the one statement first (CRS output audit A9), the rest by this
    # sheet's read-back: refused either way, never given out
    want = (
        "was not given out"
        if fault == "counts"
        else "client comment sheet was not given out"
    )
    assert want in r.json()["detail"]["message"]


def test_the_team_files_own_completeness_refusal_also_refuses_the_client_sheet(
    world, monkeypatch
):
    from app import aim_review_completeness

    monkeypatch.setattr(
        aim_review_completeness, "_database_lines", lambda conn, run_id: []
    )
    r = _get(world, status=409)
    assert "not complete" in r.json()["detail"]["message"]


# ------------------------------------------------------------------------------------------------ honest severity


def _p(**over) -> dict:
    base = {"n": 1, "label": "Not met", "shown_label": "AI opinion", "source": "held standard", "quote": "", "field": "Invented field",
            "clause": "4.2", "code_note": "", "numbers": None, "compare_kind": "", "deferred": False, "ask": ""}  # fmt: skip
    return {**base, **over}


SEVERITY_CASES = [
    # (point, the page's class, the client sheet's class, its basis)
    (_p(shown_label=FAIL_BY_CODE), K.MUST_FIX, K.MUST_FIX, K.BASIS_CODE),
    (_p(label="Met", shown_label=PASS_BY_CODE, numbers={"paper_value": "16", "rule_value": "19"}), K.CHECK, K.CHECK, K.BASIS_CODE),
    (_p(shown_label=FAIL_BY_CODE, code_note="provisional_fails"), K.CHECK, K.CLARIFY, K.BASIS_QUESTION),
    (_p(numbers={"paper_value": "21", "rule_value": "19"}), K.CHECK, K.CLARIFY, K.BASIS_AI),
    (_p(label="AI opinion", source="engineering knowledge (book not held)", numbers={"paper_value": "21"}), K.CHECK, K.RECOMMEND,
     K.BASIS_ADVICE),
    (_p(quote="Invented flange class ABC", code_note="two readers agree"), K.MUST_FIX, K.CLARIFY, K.BASIS_AI),
    (_p(label="Question", shown_label="Question", deferred=True), K.MISSING, K.MISSING, K.BASIS_QUESTION),
    (_p(label="AI opinion", source="engineering knowledge (book not held)"), K.RECOMMEND, K.RECOMMEND, K.BASIS_ADVICE),
]  # fmt: skip


@pytest.mark.parametrize(("point", "page", "sheet", "basis"), SEVERITY_CASES)
def test_must_fix_and_check_a_value_only_where_code_compared(point, page, sheet, basis):
    assert K.point_class(point)[0] == page  # #2092's class, as the page shows it
    assert X.honest_point(point) == (sheet, basis)
    assert K.SEVERITIES.index(sheet) >= K.SEVERITIES.index(
        page
    )  # never more severe than the page
    if sheet in X.CODE_CLASSES:
        assert X.compared(point)


def test_an_ai_opinion_is_labelled_as_such():
    assert "AI" in X.label(K.CLARIFY, K.BASIS_AI)
    assert X.label(K.RECOMMEND, K.BASIS_ADVICE).endswith(f"{X.AI_OPINION})")
    assert X.label(K.MUST_FIX, K.BASIS_CODE) == "Must fix (Verified by code)"


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_the_file_prints_the_honest_class_on_every_row(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    nums = json.dumps(
        {
            "paper_value": "21",
            "paper_unit": "bar",
            "operator": "<=",
            "rule_value": "19",
            "rule_unit": "bar",
        }
    )
    make_run(lines=[
        _line(1, "Not met", FAIL_BY_CODE),
        _line(2, "Not met", "AI opinion", numbers_json=nums),
        _line(3, "AI opinion", "AI opinion", source="engineering knowledge (book not held)", numbers_json=nums),
        _line(4, "Not met", FAIL_BY_CODE, code_note="provisional_fails"),
        _line(5, "Question", "Question", deferred=1),
    ])  # fmt: skip
    c = client(PAPER, BOOK)
    page = _page(c)
    assert [cm["severity"] for cm in page["comments"]] == [
        K.MUST_FIX,
        K.CHECK,
        K.CHECK,
        K.CHECK,
        K.MISSING,
    ]
    # the concise COMPANY comment (CRS output audit A7) opens with the honest class word, then the request; no AI words
    first = [r[3].split(":", 1)[0] for r in _sheet(c)["rows"]]
    assert first == [
        "Must fix",
        "Question",
        "Recommendation",
        "Question",
        "Missing information",
    ]


# ------------------------------------------------------------------------------------------------ company paper: internal file only


def test_a_company_issued_paper_gets_the_internal_file_only(world):
    _role(PAPER, "CONTRACT_DOCUMENT")
    r = _get(world, status=409)
    assert r.json()["detail"]["message"] == X.internal_only_words()
    assert (
        world.get(f"{BASE}/sheet", params={"run_id": RUN}).status_code == 200
    )  # the team file is still there


# ------------------------------------------------------------------------------------------------ signed review: built from the signed decisions, unchanged


def _snapshot():
    with db.connect() as conn:
        return {
            t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY rowid")]
            for t in (
                "aim_comment_decisions",
                "aim_signoffs",
                "aim_issued_copies",
                aim_review_store.LINES,
                aim_review_store.RUNS,
            )
        }


def test_a_signed_review_is_built_from_its_signed_decisions_and_never_changed(world):
    c = world

    def _decide(n, state, **kw):
        body = {"run_id": RUN, "comment": n, "state": state, **kw}
        return c.post(f"{BASE}/decision", json=body)

    page = _page(c)
    first, second, third = (cm["n"] for cm in page["comments"][:3])
    assert _decide(first, "accept").status_code == 200
    assert (
        _decide(
            second, "edit", text="Please state the invented value on the sheet."
        ).status_code
        == 200
    )
    assert (
        _decide(
            third, "reject", reason="The invented paper states it on page 3."
        ).status_code
        == 200
    )
    # the points the AI alone read as met or not applying are decided too (owner, 6 Dec 2026: `aim_review_to_confirm`): rejected here
    for cm in page["confirmations"]:
        body = {
            "run_id": RUN,
            "comment": cm["n"],
            "part": "confirmation",
            "state": "reject",
            "reason": "Agreed by the engineer.",
        }
        assert c.post(f"{BASE}/decision", json=body).status_code == 200
    assert (
        c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE}).status_code
        == 200
    )
    before = _snapshot()
    contractor = c.get(
        f"{BASE}/sheet", params={"run_id": RUN, "copy": "contractor"}
    ).content
    s = _sheet(c)
    assert _snapshot() == before  # nothing written
    assert (
        c.get(f"{BASE}/sheet", params={"run_id": RUN, "copy": "contractor"}).content
        == contractor
    )  # byte for byte
    assert _page(c)["signoff"]["state"] == "signed"
    rows = s["rows"]
    assert [r[0] for r in rows] == [
        1,
        2,
    ]  # the rejected comment is left out, the rest renumbered 1..N
    assert (
        rows[1][3]
        .split("\n")[0]
        .endswith("Please state the invented value on the sheet.")
    )  # the engineer's edit is the request
    signed = _page(c)["signoff"]["signed"]
    assert all(r[4] == signed["by"] and r[6] == "Open" for r in rows)
    assert s["head"][X.REVIEWED_BY] == f"{signed['by']}, signed off {signed['at'][:10]}"
    assert s["head"]["Date Issued:"] == signed["at"][:10]
    # one comment and the two points to confirm were rejected (owner, 6 Dec 2026: `aim_review_to_confirm`)
    assert "3 rejected by the engineer" in s["head"][X.POINTS]
    again = _sheet(c)
    assert (
        again["rows"] == rows and again["head"] == s["head"]
    )  # the same sheet each time


# ------------------------------------------------------------------------------------------------ merged and split groups


@pytest.fixture
def grouped(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run("run-split", _stored_pair())
    _marked("run-split", M.PER_ISSUE)
    make_run("run-merged", _stored_pair(), created="2026-11-30T10:00:00Z")
    _marked("run-merged", M.SAME_ISSUE)
    return client(PAPER, BOOK)


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_merged_and_split_groups_follow_the_reviews_own_grouping(grouped):
    c = grouped
    for run, lines in (("run-merged", [[1, 2], [3]]), ("run-split", [[1], [2], [3]])):
        page = _page(c, run)
        assert [cm["lines"] for cm in page["comments"]] == lines
        s = _sheet(c, run)
        assert [r[0] for r in s["rows"]] == list(
            range(1, len(lines) + 1)
        )  # one row per decision of the page
        got = C.parse_issued(s["head"][X.POINTS])
        assert (got["points"], got["in_file"], got["not_issued"], got["rows"]) == (
            3,
            3,
            0,
            len(lines),
        )
        for row, cm in zip(s["rows"], page["comments"], strict=True):
            assert C._ask(cm) in row[3] and row[3].split("\n")[-1].startswith("Basis: ")


# ------------------------------------------------------------------------------------------------ the honesty reviewer's probes (#2125)


@pytest.mark.parametrize("order", ["fail first", "ai first"])
def test_a_grouped_row_takes_its_most_severe_honest_point(order):
    """One compared Fail and one AI point in one row: the row is the compared Fail's "Must fix", whatever the order (min, not max)."""
    fail = _p(n=1, shown_label=FAIL_BY_CODE)
    ai = _p(n=2, numbers={"paper_value": "21", "rule_value": "19"})
    members = [fail, ai] if order == "fail first" else [ai, fail]
    assert X.honest_class({"n": 1, "severity": K.MUST_FIX}, members) == (
        K.MUST_FIX,
        K.BASIS_CODE,
    )


def _view(state: str, by: str = "Invented Engineer") -> dict:
    point = _p(n=1, shown_label=FAIL_BY_CODE)
    comment = {
        "n": 1,
        "lines": [1],
        "severity": K.MUST_FIX,
        "title": "Invented title",
        "we_ask": "Invented ask.",
    }
    signed = {"by": by, "at": "2026-12-01T10:00:00Z"}
    return {"points": [point], "comments": [comment], "confirmations": [], "counts": {"points": 1},
            "signoff": {"state": state, "signed": signed}, "finished_at": "2026-11-30T10:00:00Z"}  # fmt: skip


@pytest.mark.parametrize(
    ("state", "by"),
    [
        ("changed", "Invented Engineer"),
        ("not_signed", "Invented Engineer"),
        ("signed", ""),
        ("signed", "  "),
    ],
)
def test_a_changed_or_nameless_sign_off_keeps_the_ai_mark(state, by):
    view = _view(state, by)
    assert X.signer(view) is None
    row = X.rows_of(view, "invented-paper.pdf")[0]
    assert row[4] == AI_MARK and row[6] == ""  # Comment By, Final Resolution
    head = dict(X.header(view, {}, C.counts_of(view), 1))
    assert head[X.REVIEWED_BY] == AI_MARK and head["Date Issued:"] == ""
    assert "signed off" not in str(head)


def test_a_signed_view_names_the_signer():
    view = _view("signed")
    assert X.rows_of(view, "p")[0][4] == "Invented Engineer"
    assert (
        dict(X.header(view, {}, C.counts_of(view), 1))[X.REVIEWED_BY]
        == "Invented Engineer, signed off 2026-12-01"
    )


def test_a_decision_after_the_sign_off_puts_the_sheet_back_to_the_ai_mark(world):
    c = world
    page = _page(c)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    assert (
        c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE}).status_code
        == 200
    )
    edit = {"run_id": RUN, "comment": page["comments"][0]["n"], "state": "edit", "text": "Invented later wording."}  # fmt: skip
    assert c.post(f"{BASE}/decision", json=edit).status_code == 200
    assert _page(c)["signoff"]["state"] == "changed"
    s = _sheet(c)
    assert s["head"][X.REVIEWED_BY] == AI_MARK and s["head"]["Date Issued:"] is None
    assert all(r[4] == AI_MARK and r[6] is None for r in s["rows"])


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_a_sheet_class_above_the_pages_is_refused(world, monkeypatch):
    """PLANTED FAULT: an honest class may only lower the page's; a higher one is refused (409), never printed."""
    monkeypatch.setattr(X, "honest_point", lambda p, *_: (K.MUST_FIX, K.BASIS_CODE))
    r = _get(world, status=409)
    assert "more severe than the review's own comment" in r.json()["detail"]["message"]
    assert X.more_severe(K.MUST_FIX, K.CLARIFY)
    assert not X.more_severe(K.CLARIFY, K.MUST_FIX) and not X.more_severe(
        K.MISSING, None
    )
