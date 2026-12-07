# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""THE CRS OUTPUT AUDIT (7 Dec 2026): A9 one definition of what goes to the contractor, A2 one row per blank field, A6 the client sheet's
professional layout, A7 a concise COMPANY comment with one basis line, A3 a held standard's contract applicability said, and a review
signed before these rules keeps its files. Invented papers, numbers and words only (`test_aim_sheet_rule`'s run)."""

from __future__ import annotations

import io
import re
import zipfile

import pytest
from openpyxl import load_workbook

from app import aim_review, evidence_authority
from app import aim_review_card as K
from app import aim_review_client_crs as X
from app import aim_review_contractor as C
from app import aim_review_one_finding as OF
from app import aim_review_sheet as S
from app.aim_review_store import FAIL_BY_CODE
from app.config import settings
from app.crs_export import HEADERS
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client

BASE = f"/api/reviews/papers/{PAPER}/general"

#: Two comments, one confirmation of a stated value (two lines, one item), and two points the AI alone read as met or not applying.
MIXED = [
    _line(1, "Not met", FAIL_BY_CODE),
    _line(2, "Question", "Question", item_id="Q02", page=4, ask="concern"),
    _line(3, "Question", "Question", item_id="C03", page=5, ask="confirm", quote_unverified=""),
    _line(4, "Question", "Question", item_id="C03", page=6, ask="confirm", quote_unverified=""),
    _line(5, "Met", "AI opinion: met"),
    _line(6, "Does not apply", "AI opinion: does not apply"),
]  # fmt: skip


def _blank(i: int, **over) -> dict:
    """A Question on a value the vendor left blank: the run's own deferred flag, ask "open"."""
    base = {"field": f"Invented blank field {i}", "quote": "TBA", "page": 5, "ask": "open", "deferred": 1, "quote_unverified": "",
            "comment": f"The invented value {i} is left blank; please state it.", "item_id": f"B{i:02d}"}  # fmt: skip
    return _line(i, "Question", "Question", **{**base, **over})


def _make(lines, created: str = "2026-11-19T00:00:00Z") -> None:
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=lines, created=created)


def _page(c) -> dict:
    r = c.get(f"{BASE}?run_id={RUN}")
    assert r.status_code == 200, r.text
    return r.json()


def _team_cells(c) -> list[str]:
    r = c.get(f"{BASE}/sheet", params={"run_id": RUN})
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    return [
        str(v)
        for row in wb[S.SUMMARY].iter_rows(values_only=True)
        for v in row
        if v is not None
    ]


def _client(c) -> dict:
    r = c.get(f"{BASE}/sheet", params={"run_id": RUN, "copy": "crs"})
    assert r.status_code == 200, r.text
    ws = load_workbook(io.BytesIO(r.content))[X.SHEET]
    values = [list(v) for v in ws.iter_rows(values_only=True)]
    top = next(i for i, v in enumerate(values) if v[0] == HEADERS[0])
    return {"ws": ws, "top": top, "head": X._header_said(values, top), "bytes": r.content,
            "rows": [v for v in values[top + 1 :] if any(x is not None for x in v)]}  # fmt: skip


def _numbers(said: dict) -> tuple:
    return tuple(
        said[k]
        for k in (
            "points",
            "in_file",
            "not_issued",
            "reasons_sum",
            "rows",
            "comments",
            "confirmations",
        )
    )


# ------------------------------------------------------------------------------------------------ A9: one definition of issued


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_the_team_file_the_client_sheet_and_the_page_state_the_same_numbers_in_the_same_words(
    temp_db,
):
    _make(MIXED)
    c = client(PAPER, BOOK)
    page = _page(c)
    issued = page["counts"]["issued"]
    # 2 comments + 1 please-confirm question are the rows; the 2 points the AI alone read wait for the engineer
    assert (
        issued["comments"],
        issued["confirmations"],
        issued["rows"],
        issued["waiting"],
    ) == (2, 1, 3, 2)
    team = next(x for x in (C.parse_issued(t) for t in _team_cells(c)) if x)
    sheet = _client(c)
    crs = C.parse_issued(sheet["head"][X.POINTS])
    assert (
        crs is not None
        and team["where"] == C.CONTRACTOR_FILE
        and crs["where"] == C.THIS_FILE
    )
    assert (
        _numbers(team) == _numbers(crs) == _numbers(C.parse_issued(issued["sentence"]))
    )
    assert len(sheet["rows"]) == crs["rows"] == 3
    # the same words: only "this file" / "the contractor's file" differ
    assert sheet["head"][X.POINTS] == issued["sentence"].replace(
        C.CONTRACTOR_FILE, C.THIS_FILE
    )
    assert any(t == issued["sentence"] for t in _team_cells(c))
    # the team file never calls an issued please-confirm question "not sent" any more
    cells = " ".join(_team_cells(c))
    assert "not included" not in cells and "not sent" not in cells
    assert f"2 {C.TC.REASON_WAITING}" in issued["sentence"]


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_after_sign_off_the_contractor_copy_states_the_same_numbers_too(temp_db):
    _make(MIXED)
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    page = _page(c)
    copy = c.get(f"{BASE}/sheet", params={"run_id": RUN, "copy": "contractor"})
    assert copy.status_code == 200, copy.text
    first = [
        str(v)
        for row in load_workbook(io.BytesIO(copy.content))["Summary"].iter_rows(
            values_only=True
        )
        for v in row
        if v
    ]
    contractor = next(x for x in (C.parse_issued(t) for t in first) if x)
    team = next(x for x in (C.parse_issued(t) for t in _team_cells(c)) if x)
    crs = C.parse_issued(_client(c)["head"][X.POINTS])
    # every point accepted: the two read by the AI alone are rows now (please-confirm questions), nothing waits
    assert (
        _numbers(contractor)
        == _numbers(team)
        == _numbers(crs)
        == _numbers(C.parse_issued(page["counts"]["issued"]["sentence"]))
    )
    assert contractor["rows"] == 5 and contractor["not_issued"] == 0
    assert page["signoff"]["signed"]["copy_statement"] == page["counts"]["issued"][
        "sentence"
    ].replace(C.CONTRACTOR_FILE, C.THIS_FILE)


def test_a_team_file_whose_statement_differs_from_the_one_count_is_refused(
    temp_db, monkeypatch
):
    """PLANTED FAULT: the team file says one row fewer than the one count; its read-back refuses it (409)."""
    _make(MIXED)
    real = C.issued_statement
    monkeypatch.setattr(C, "issued_statement", lambda counts, where=C.THIS_FILE: real({**counts, "rows": counts["rows"] - 1,
                                                                                          "comments": counts["comments"] - 1}, where))  # fmt: skip
    r = client(PAPER, BOOK).get(f"{BASE}/sheet", params={"run_id": RUN})
    assert r.status_code == 409
    assert "for the contractor" in r.json()["detail"]["message"]


@pytest.mark.parametrize("text", ["6 points reviewed, 3 in this file, 3 not issued: 3 x. 3 rows for the contractor: 2 comments and 1 please-confirm question.",
                                  "6 points reviewed, 6 in the contractor's file. 1 row for the contractor: 1 comment and 0 please-confirm questions."])  # fmt: skip
def test_the_one_sentence_reads_back_to_its_own_numbers(text):
    got = C.parse_issued(text)
    assert (
        got is not None
        and got["in_file"] + got["not_issued"] == got["points"]
        and got["rows"] == got["comments"] + got["confirmations"]
    )
    counts = {"points": got["points"], "in_file": got["in_file"], "not_issued": got["not_issued"], "rows": got["rows"],
              "comments": got["comments"], "confirmations": got["confirmations"], "reasons": {"x": 3} if got["not_issued"] else {}}  # fmt: skip
    assert C.issued_statement(counts, got["where"]) == text
    assert C.parse_issued(text.replace("for the contractor", "for the client")) is None


# ------------------------------------------------------------------------------------------------ A2: one row per blank field


def test_a_page_with_five_blank_fields_gives_five_rows_each_one_decision(temp_db):
    _make([_blank(i) for i in range(1, 6)])
    c = client(PAPER, BOOK)
    page = _page(c)
    assert [cm["lines"] for cm in page["comments"]] == [[1], [2], [3], [4], [5]]
    rows = _client(c)["rows"]
    assert len(rows) == 5
    for i, row in enumerate(rows, 1):  # each row names its own field only
        assert (
            f"Invented blank field {i}" in row[2]
            and sum(f"Invented blank field {j}" in row[2] for j in range(1, 6)) == 1
        )
    # deciding one field's row never reshapes another's
    third = page["comments"][2]["n"]
    body = {
        "run_id": RUN,
        "comment": third,
        "state": "edit",
        "text": "Please state the invented value.",
    }
    assert c.post(f"{BASE}/decision", json=body).status_code == 200
    again = _page(c)
    assert [cm["lines"] for cm in again["comments"]] == [[1], [2], [3], [4], [5]]
    assert [cm.get("decision") is not None for cm in again["comments"]] == [
        False,
        False,
        True,
        False,
        False,
    ]


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_two_lines_of_one_field_on_one_page_are_one_card_and_a_unit_apart_is_two(
    temp_db,
):
    _make([_blank(1, field="Invented pressure (barg)"), _blank(2, field="INVENTED PRESSURE (BARG):", item_id="B99"),
           _blank(3, field="Invented pressure (bara)"), _blank(4, field="Invented sound level")])  # fmt: skip
    page = _page(client(PAPER, BOOK))
    assert sorted(cm["lines"] for cm in page["comments"]) == [[1, 2], [3], [4]]
    card = next(cm for cm in page["comments"] if cm["lines"] == [1, 2])
    assert card["title"] == OF.BLANK_ONE_TITLE and card["we_ask"].startswith(
        OF.BLANK_ONE_ASK
    )


def test_the_same_field_on_two_pages_is_two_rows():
    by_n = {n: {"n": n, "field": "Invented rated power", "page": p, "label": "Question", "shown_label": "Question", "ask": "open",
                "deferred": True, "comment": f"c{n}", "quote": "TBA", "code_note": "", "compare_kind": "", "compared": "",
                "compare_result": "", "source": "held standard", "standard": "STD-X", "clause": "1"} for n, p in ((1, 3), (2, 4))}  # fmt: skip
    comments = [{**p, "lines": [p["n"]], "pages": [p["page"]]} for p in by_n.values()]
    out = OF.apply(comments, by_n, (K.RULE_BLANK_CARD, K.RULE_ONE_FIELD_PER_ROW))
    assert [c["lines"] for c in out] == [[1], [2]]
    # before the rule: one card per page too (the field key adds no join)
    assert [c["lines"] for c in OF.apply(comments, by_n, (K.RULE_BLANK_CARD,))] == [
        [1],
        [2],
    ]


def _bl(n: int, field: str, page: int = 2, **over) -> dict:
    """An invented point; by default a value the vendor left blank (ask "open", the run's deferred flag)."""
    base = {"n": n, "field": field, "page": page, "label": "Question", "shown_label": "Question", "ask": "open", "deferred": True,
            "comment": f"Invented ask {n}.", "quote": "TBA", "code_note": "", "compare_kind": "", "compared": "", "compare_result": "",
            "source": "held standard", "standard": "STD-X", "clause": f"{n}.1", "same_point_as": 1, "quote_unverified": ""}  # fmt: skip
    return {**base, **over}


def _one(members: list[dict]) -> dict:
    from app import aim_review_view as V

    return V._same_point(members)


def test_a_list_of_blank_values_over_several_fields_is_one_row_per_field_and_any_other_row_keeps_its_grouping():
    """A comment of values left blank over three fields that the EDITOR did not read as one point (one checklist item, one clause) is a
    list of separate requests: one row per field (a hyphen and an en dash are one field). An editor same-point group of blanks stays
    ONE row; so do a group an engineer decided, one finding over several fields (a Question on a stated value), a "concern" line of
    class Missing information beside blanks, and a mixed row: never several rows asking the same thing."""
    names = ("Invented rated power", "Invented nameplate power", "invented  RATED power:", "Invented rated power \u2013 normal",
             "Invented rated power - normal")  # fmt: skip
    listed = {n: _bl(n, f, 7 if n == 2 else 2, same_point_as=None) for n, f in enumerate(names, 1)}
    assert [c["lines"] for c in OF.per_field([_one(list(listed.values()))], listed)] == [[1, 3], [2], [4, 5]]
    assert [c["lines"] for c in OF.per_field([_one(list(listed.values()))], listed, decided=[[1, 2, 3, 4, 5]])] == [[1, 2, 3, 4, 5]]
    editor = {n: {**p, "same_point_as": 1} for n, p in listed.items()}
    assert [c["lines"] for c in OF.per_field([_one(list(editor.values()))], editor)] == [[1, 2, 3, 4, 5]]
    stated = {"quote": "Invented rating 25 barg at 40 C", "ask": "concern", "deferred": False}
    finding = {n: {**p, **stated} for n, p in listed.items()}
    assert [c["lines"] for c in OF.per_field([_one(list(finding.values()))], finding)] == [[1, 2, 3, 4, 5]]
    concern = {**listed, 2: {**listed[2], "ask": "concern"}}  # deferred and "concern": class Missing information, not a blank
    assert [c["lines"] for c in OF.per_field([_one(list(concern.values()))], concern)] == [[1, 2, 3, 4, 5]]
    mixed = {**listed, 2: {**listed[2], **stated}}
    assert [c["lines"] for c in OF.per_field([_one(list(mixed.values()))], mixed)] == [[1, 2, 3, 4, 5]]  # fmt: skip


def test_a_blank_row_and_a_request_for_the_same_missing_value_are_one_row_with_both_bases():
    """On one page and the exact same folded field, a value left blank and a request to supply it (class "Missing information") are
    ONE row; the held book's line leads; a Question on a stated value of that field, another field, or another page stays apart."""
    rules = (K.RULE_ONE_FINDING, K.RULE_BLANK_CARD, K.RULE_ONE_FIELD_PER_ROW)
    pts = [
        _bl(1, "Invented min flow", source="engineering knowledge (book not held)", standard="", clause=""),
        _bl(2, "invented MIN flow", deferred=False, quote="", comment="The invented flows are not given; provide them."),
        _bl(3, "Invented min flow", ask="concern", deferred=False, quote="Invented 12 m3/h"),  # a Question on a stated value
        _bl(4, "Invented min flow (thermal)"),  # another field: never by containment
        _bl(5, "Invented min flow", page=3),  # another page
    ]  # fmt: skip
    by_n = {p["n"]: p for p in pts}
    out = OF.apply(
        [{**p, "lines": [p["n"]], "pages": [p["page"]]} for p in pts], by_n, rules
    )
    assert sorted(c["lines"] for c in out) == [[1, 2], [3], [4], [5]]
    row = next(c for c in out if c["lines"] == [1, 2])
    assert (
        row[OF.MARK] == OF.MISSING_MARK and row["joined_lead"] == 2
    )  # the held book's line leads
    assert OF.ALSO_MISSING in row["comment"] and "Invented ask 1." in row["comment"]
    # before the rule: the blank card and the request stay two rows
    old = OF.apply(
        [{**p, "lines": [p["n"]], "pages": [p["page"]]} for p in pts], by_n, rules[:2]
    )
    assert [1, 2] not in [c["lines"] for c in old]


def _missing_pair() -> tuple[list[dict], dict]:
    """Two plain lines of one missing value (one field, one page): joined into ONE missing-value row unless an engineer decided them."""
    pts = [
        _bl(1, "Invented min flow"),
        _bl(2, "invented MIN flow", deferred=False, quote="", comment="The invented flows are not given; provide them."),
    ]  # fmt: skip
    return pts, {p["n"]: p for p in pts}


_RULES = (K.RULE_ONE_FINDING, K.RULE_BLANK_CARD, K.RULE_ONE_FIELD_PER_ROW)


def test_a_decided_pair_cut_in_two_is_never_made_into_one_missing_value_unless_it_was_shown_so():
    """`_decided` path: the decided group's two comments stay two when it was not decided as one missing value; they are made one row
    only when it was SHOWN so (`shown`). Fails alone when `_decided` passes `decided=False` to `recompose`."""
    pts, by_n = _missing_pair()
    cut = [{**p, "lines": [p["n"]], "pages": [p["page"]]} for p in pts]
    out = OF.apply(cut, by_n, _RULES, decided=[[1, 2]])
    assert sorted(c["lines"] for c in out) == [[1], [2]]
    shown = OF.apply(
        cut, by_n, _RULES, decided=[[1, 2]], shown=frozenset({frozenset({1, 2})})
    )
    assert [c["lines"] for c in shown] == [[1, 2]] and shown[0][
        OF.MARK
    ] == OF.MISSING_MARK


def test_a_decided_row_of_two_lines_keeps_its_words_unless_it_was_shown_as_one_missing_value():
    """Fixed-group `_composed` path: a decided comment that already holds both lines keeps its own words when it was not decided as one
    missing value. Fails alone when `apply` passes `decided=False` for a fixed comment."""
    pts, by_n = _missing_pair()
    row = {
        **pts[1],
        "lines": [1, 2],
        "pages": [2],
        "comment": "Words it was decided with.",
    }
    out = OF.apply([row], by_n, _RULES, decided=[[1, 2]])
    assert out == [row] and OF.MARK not in out[0]
    shown = OF.apply(
        [row], by_n, _RULES, decided=[[1, 2]], shown=frozenset({frozenset({1, 2})})
    )
    assert shown[0][OF.MARK] == OF.MISSING_MARK


# ------------------------------------------------------------------------------------------------ A6: the professional layout


def test_the_client_sheet_has_a_print_layout_and_no_frozen_header_block(temp_db):
    long = (
        "Please state the invented value with its invented unit and its invented basis. "
        * 8
    )
    _make(
        [
            *MIXED[:2],
            _line(
                7,
                "Question",
                "Question",
                item_id="Q07",
                page=7,
                ask="concern",
                comment=long,
            ),
        ]
    )
    s = _client(client(PAPER, BOOK))
    ws, top = s["ws"], s["top"]
    assert ws.max_column == len(HEADERS) == 7 and [
        c.value for c in ws[top + 1]
    ] == list(HEADERS)
    assert [r[0] for r in s["rows"]] == list(range(1, len(s["rows"]) + 1))
    assert ws.freeze_panes is None  # nothing frozen below the column-header row
    assert (
        ws.print_title_rows == f"${top + 1}:${top + 1}"
    )  # the column-header row on every printed page
    assert ws.oddFooter.center.text == "Page &P of &N"
    assert (
        ws.page_setup.orientation == "landscape"
        and str(ws.page_setup.paperSize) == ws.PAPERSIZE_A4
    )
    assert (
        ws.page_setup.fitToWidth == 1
        and ws.page_setup.fitToHeight == 0
        and ws.sheet_properties.pageSetUpPr.fitToPage
    )
    heights = {
        r: ws.row_dimensions[r].height for r in range(top + 2, top + 2 + len(s["rows"]))
    }
    longest = max(heights, key=lambda r: len(str(ws.cell(row=r, column=4).value)))
    assert heights[longest] > 15 and heights[longest] > min(heights.values())
    assert (
        top + 1 <= 12
    )  # a compact header: the column headers stand near the top (they stood on row 44)


# ------------------------------------------------------------------------------------------------ A7 and A3: the COMPANY comment


def test_the_company_comment_is_the_request_and_one_basis_line(temp_db):
    _make(MIXED)
    rows = _client(client(PAPER, BOOK))["rows"]
    for row in rows:
        cell = str(row[3])
        assert (
            "Paper says:" not in cell
            and "Rule says:" not in cell
            and "We ask:" not in cell
        )
        lines = cell.split("\n")
        assert (
            lines[-1].startswith("Basis: ")
            and sum(x.startswith("Basis: ") for x in lines) == 1
        )
        assert not [what for pattern, what in C.INTERNAL if re.search(pattern, cell)], (
            cell
        )
    assert rows[0][3].endswith(
        "Basis: STD-X cl. 4.1 (contract applicability to be confirmed)"
    )


def _pt(**over) -> dict:
    return {"n": 1, "standard": "STD-X", "clause": "4.2", "source": K.HELD, **over}


@pytest.mark.parametrize(
    ("members", "line"),
    [
        ([_pt()], "Basis: STD-X cl. 4.2 (contract applicability to be confirmed)"),
        ([_pt(source=aim_review.CONTRACT_REQUIREMENT, standard="Invented job specification", clause="3.1")],
         "Basis: Invented job specification cl. 3.1 (project contract or specification)"),
        ([_pt(authority=evidence_authority.CONTRACT, standard="Invented contract", clause="")],
         "Basis: Invented contract (project contract or specification)"),
        ([_pt(source="engineering knowledge (book not held)", standard="")], X.PRACTICE_BASIS),
        ([_pt(standard="")], X.PRACTICE_BASIS),
        ([_pt(), _pt(n=2), _pt(n=3, standard="STD-Y", clause="7")],
         "Basis: STD-X cl. 4.2 (contract applicability to be confirmed); STD-Y cl. 7 (contract applicability to be confirmed)"),
    ],
)  # fmt: skip
def test_the_basis_line_says_whether_the_contract_invokes_the_standard(members, line):
    assert X.basis_line(members) == line


def test_an_engineers_edit_is_the_request_and_the_class_word_is_not_said_twice():
    c = {
        "n": 1,
        "title": "Invented title",
        "we_ask": "Invented ask.",
        "decision": {"state": "edit", "text": "Edited invented ask."},
    }
    assert (
        X.company_cell(c, K.CLARIFY, [_pt()]).split("\n")[0]
        == "Question: Edited invented ask."
    )
    confirm = {"n": 2, "we_ask": "Please confirm the invented value."}
    assert (
        X.company_cell(confirm, K.CONFIRM, [_pt()]).split("\n")[0]
        == "Please confirm the invented value."
    )


# ------------------------------------------------------------------------------------------------ a review signed before keeps its files


def _parts(data: bytes) -> dict:
    """A workbook, every part byte for byte except `docProps/core.xml` (it carries the download time to the second)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


def _before_these_rules(mp) -> None:
    old = tuple(
        r
        for r in K.CARD_RULES
        if r not in (K.RULE_ISSUED_ONE_COUNT, K.RULE_ONE_FIELD_PER_ROW)
    )
    mp.setattr(K, "CARD_RULES", old)
    mp.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output
    mp.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))


def test_a_review_signed_before_these_rules_keeps_its_layout_statements_and_bytes(
    temp_db, monkeypatch
):
    _make([*MIXED, _blank(7), _blank(8)])
    c = client(PAPER, BOOK)
    with (
        monkeypatch.context() as before
    ):  # signed, and downloaded, while these rules did not exist
        _before_these_rules(before)
        assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
        assert (
            c.post(
                f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE}
            ).status_code
            == 200
        )
        then = {copy: _parts(c.get(f"{BASE}/sheet", params={"run_id": RUN, **({"copy": copy} if copy else {})}).content)
                for copy in ("", "crs", "contractor")}  # fmt: skip
    page = _page(c)
    assert (
        K.RULE_ISSUED_ONE_COUNT not in page["card_rules"]
        and page["counts"]["issued"] is None
    )
    assert [
        cm["lines"] for cm in page["comments"] if cm.get("one_finding") == OF.BLANKS
    ] == [[7, 8]]  # its per-page card
    raw = {copy: c.get(f"{BASE}/sheet", params={"run_id": RUN, **({"copy": copy} if copy else {})}).content
           for copy in ("", "crs", "contractor")}  # fmt: skip
    ws = load_workbook(io.BytesIO(raw["crs"]))[X.SHEET]
    assert ws.freeze_panes is not None and any(
        r[0] == X.ROWS for r in ws.iter_rows(values_only=True)
    )  # the older layout
    assert S.CONFIRMATIONS in load_workbook(io.BytesIO(raw[""])).sheetnames
    # every part byte for byte as when it was signed (the download time aside); the contractor copy is the kept one
    assert {k: _parts(v) for k, v in raw.items()} == then


# ------------------------------------------------------------------------------------------------ review of #2171


@pytest.mark.parametrize("source", sorted(K.ADVICE_SOURCES))
def test_an_advice_line_is_never_cited_as_a_standard_in_the_basis(source):
    """A line resting on engineering knowledge or on a book the paper cites but we do not hold names no standard in the client's Basis,
    even when its record carries a standard's name: engineering practice."""
    assert X.basis_line([_pt(source=source, standard="Invented cited book", clause="9.9")]) == X.PRACTICE_BASIS
    assert "held" not in X.PRACTICE_BASIS  # a contractor reads it: no word of our library


BLANK = {"ask": "open", "deferred": 1, "quote": "TBA", "quote_unverified": ""}


def test_deciding_one_part_of_a_split_row_never_reshapes_the_others(temp_db):
    """Reviewer's probe: one item's three blank fields are three rows; rejecting one leaves the others and keeps the decision on it."""
    _make([_line(n, "Question", "Question", item_id="G2", field=f, page=1, comment="Left blank.", **BLANK)
           for n, f in ((1, "Invented pressure"), (2, "Invented tag"), (3, "Invented speed"))])  # fmt: skip
    c = client(PAPER, BOOK)
    assert sorted(cm["lines"] for cm in _page(c)["comments"]) == [[1], [2], [3]]
    part = next(cm for cm in _page(c)["comments"] if cm["lines"] == [2])
    r = c.post(f"{BASE}/decision", json={"run_id": RUN, "comment": part["n"], "state": "reject", "reason": "Invented reason."})
    assert r.status_code == 200, r.text
    got = {tuple(cm["lines"]): (cm.get("decision") or {}).get("state") for cm in _page(c)["comments"]}
    assert got == {(1,): None, (2,): "reject", (3,): None}  # fmt: skip


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_deciding_a_joined_missing_value_row_keeps_its_lines_words_and_decision(temp_db):
    """Reviewer's probe, and a decided row is never re-worded or re-joined: one item's two blank fields and another item's blank of
    the first field on the same page give [1, 3] and [2]; the edited [1, 3] keeps its lines, words and decision, and a new blank of
    that field never joins it."""
    lines = [_line(1, "Question", "Question", item_id="G3", field="Invented pressure", page=1, comment="Left blank a.", **BLANK),
             _line(2, "Question", "Question", item_id="G3", field="Invented tag", page=1, comment="Left blank b.", **BLANK),
             _line(3, "Question", "Question", item_id="G9", field="Invented pressure", page=1, comment="Left blank z.", **BLANK)]  # fmt: skip
    _make(lines)
    c = client(PAPER, BOOK)
    before = {tuple(cm["lines"]): cm for cm in _page(c)["comments"]}
    assert sorted(before) == [(1, 3), (2,)]
    r = c.post(f"{BASE}/decision", json={"run_id": RUN, "comment": before[(1, 3)]["n"], "state": "edit", "text": "Invented edit."})
    assert r.status_code == 200, r.text
    after = {tuple(cm["lines"]): cm for cm in _page(c)["comments"]}
    assert sorted(after) == [(1, 3), (2,)] and after[(1, 3)]["decision"]["state"] == "edit"
    assert after[(1, 3)]["comment"] == before[(1, 3)]["comment"]  # fmt: skip


def _flow_lines(at: int = 1) -> list[dict]:
    """One item: a blank of an invented field and a request to supply it, same field and page (today: ONE missing value)."""
    return [_line(at, "Question", "Question", item_id="G4", field="Invented flow", page=2, comment="Left blank.", **BLANK),
            _line(at + 1, "Question", "Question", item_id="G4", field="Invented flow", page=2, ask="open", deferred=0, quote="",
                  comment="Provide the invented flow.", standard="STD-Y", clause="7.7")]  # fmt: skip


def _words(c) -> dict:
    """What an engineer decides on, per row: its lines, its comment, its ask, its shape; and every COMPANY cell of the client sheet."""
    page = _page(c)
    return {tuple(cm["lines"]): (cm["comment"], cm.get("we_ask"), cm.get(OF.MARK)) for cm in page["comments"]} | {
        "cells": sorted(str(r[3]) for r in _client(c)["rows"])}  # fmt: skip


def _kept(before: dict, after: dict) -> bool:
    """Every row as it was, and every COMPANY cell still there (accepting a point to confirm ADDS its row to the client sheet)."""
    rest = list(after["cells"])
    for cell in before["cells"]:
        if cell not in rest:
            return False
        rest.remove(cell)
    return {k: v for k, v in before.items() if k != "cells"} == {k: v for k, v in after.items() if k != "cells"}


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_a_row_decided_as_one_missing_value_keeps_those_words_after_the_rebuild(temp_db):
    """Words at decision = words after the rebuild: a row shown as one missing value (both asks in it) and accepted stays that row."""
    _make(_flow_lines())
    c = client(PAPER, BOOK)
    before = _words(c)
    row = before[(1, 2)]
    assert row[2] == OF.MISSING_MARK and OF.ALSO_MISSING in row[0] and "Provide the invented flow." in row[0]
    r = c.post(f"{BASE}/decision", json={"run_id": RUN, "comment": _page(c)["comments"][0]["n"], "state": "accept"})
    assert r.status_code == 200, r.text
    assert _words(c) == before


def test_a_row_decided_under_the_older_rules_keeps_its_older_words(temp_db, monkeypatch):
    """A group decided while the older rules showed it (no one-missing-value shape) keeps those words under today's rules."""
    _make(_flow_lines())
    c = client(PAPER, BOOK)
    with monkeypatch.context() as mp:
        _before_these_rules(mp)
        old = {tuple(cm["lines"]): (cm["comment"], cm.get("we_ask")) for cm in _page(c)["comments"]}
        r = c.post(f"{BASE}/decision", json={"run_id": RUN, "comment": _page(c)["comments"][0]["n"], "state": "accept"})
        assert r.status_code == 200, r.text
    now = {tuple(cm["lines"]): (cm["comment"], cm.get("we_ask")) for cm in _page(c)["comments"]}
    assert now == old and OF.ALSO_MISSING not in now[(1, 2)][0]


def test_deciding_every_row_leaves_every_row_s_words_as_they_were(temp_db):
    """Replay-style: a review with one missing value, a list of blanks, a mixed set and confirmations; every row accepted one by one,
    then rebuilt: every row's lines, comment, ask and COMPANY cell are as they were before any decision."""
    blanks = [_line(n, "Question", "Question", item_id="G5", field=f"Invented blank {n}", page=3, comment="Left blank.", **BLANK)
              for n in (7, 8, 9)]  # fmt: skip
    _make([*MIXED, *_flow_lines(21), *blanks])
    c = client(PAPER, BOOK)
    before = _words(c)
    for part in ("comment", "confirmation"):
        for cm in (_page(c)["comments"] if part == "comment" else _page(c)["confirmations"]):
            r = c.post(f"{BASE}/decision", json={"run_id": RUN, "comment": cm["n"], "part": part, "state": "accept"})
            assert r.status_code == 200, r.text
            assert _kept(before, _words(c))


def test_the_review_s_own_process_words_are_caught_before_issue_and_our_own_template_is_reworded():
    view = {"card_rules": [K.RULE_ISSUED_ONE_COUNT]}
    patterns = C.internal(view)
    for text in ("This standard is not held in the review library.", "We could not find this value on the page."):
        assert C._problems("comment", {"n": 1}, {"We ask": text}, patterns), text
        assert not C._problems("comment", {"n": 1}, {"We ask": text}, C.internal({"card_rules": []}))  # a signed-before review
    ours = f"{K.VALUE_NOT_SHOWN} Invented field."
    assert not C._problems("comment", {"n": 1}, C._row({"n": 1, "we_ask": ours}, 1, True), patterns)
    cell = X.company_cell({"n": 1, "we_ask": ours}, K.MISSING, [_pt()])
    assert "could not find" not in cell and C.FOR_CONTRACTOR[K.VALUE_NOT_SHOWN] in cell
    # the review's library words in an AI ask: reworded in the client cell and the contractor copy; an engineer's edit as written
    lib = {"n": 2, "we_ask": "STD-Q is not held in the review library; state its edition."}
    for text in (X.company_cell(lib, K.CLARIFY, [_pt()]), C._row(lib, 1, True)["We ask"]):
        assert "library" not in text and f"STD-Q is {C.AVAILABLE}; state its edition." in text
        assert not any(re.search(p, text) for p, _w, *_o in patterns)
    edited = {**lib, "decision": {"state": "edit", "text": "STD-Q is not in the review library."}}
    assert C._row(edited, 1, True)["We ask"] == "STD-Q is not in the review library."
    assert C._problems("comment", edited, C._row(edited, 1, True), patterns)  # stopped at issue


LIBRARY_ASKS = (
    "STD-Q, the governing invented standard, is cited and is not held in this review's library. State the applicable edition.",
    "The review's library does not hold STD-Q. State the applicable edition.",
    "The library does not contain STD-Q; state the edition.",
    "STD-Q is not in the library: state the edition.",
    "STD-Q is held in the library, but its edition is not stated.",
    "Check STD-Q in the libraries and state the edition.",
)


def test_every_phrasing_with_the_word_library_is_reworded_for_the_client_and_the_contractor_and_the_guard_stops_an_edit():
    view = {"card_rules": [K.RULE_ISSUED_ONE_COUNT]}
    patterns = C.internal(view)
    for ask in LIBRARY_ASKS:
        c = {"n": 3, "we_ask": ask}
        for text in (
            X.company_cell(c, K.CLARIFY, [_pt()]),
            C._row(c, 1, True)["We ask"],
            C.contractor_ask(c),
        ):
            assert not re.search(r"(?i)librar", text), (ask, text)
            assert "STD-Q" in text and not C._problems(
                "comment", c, {"We ask": text}, patterns
            )
        edited = {**c, "decision": {"state": "edit", "text": ask}}
        assert (
            C.contractor_ask(edited) == ask
        )  # an engineer's own edit is never rewritten ...
        assert C._problems("comment", edited, C._row(edited, 1, True), patterns), (
            ask
        )  # ... the guard stops it at issue
        assert not C._problems(
            "comment", edited, {"We ask": ask}, C.internal({"card_rules": []})
        )  # a review signed before: as it was
    assert C.for_contractor(LIBRARY_ASKS[0]).startswith(
        "STD-Q, the governing invented standard, is cited and is not available to the reviewer."
    )
    assert C.for_contractor(LIBRARY_ASKS[1]).startswith(
        "The reviewer does not have STD-Q."
    )


def _join(lead: str, *others: str, once: bool = True) -> str:
    ms = [{"n": i, "comment": t} for i, t in enumerate((lead, *others), 1)]
    return K.joined_ask(ms[0], ms, once)


def test_a_joined_part_is_dropped_only_when_its_whole_text_equals_an_earlier_part():
    """Under the one count a part is not said again after "Also:" only when its WHOLE text (spacing folded, case kept, one trailing full
    stop ignored) equals the lead's or an earlier part's; nothing is cut into sentences, so no short form can lose a distinct ask."""
    one = "Invented rating is left to the vendor. State it."
    assert (
        _join(one, "Invented rating is  left to the vendor.   State it.") == one
    )  # an exact repeat: dropped
    assert (
        _join(one, "Invented rating is left to the vendor. State it") == one
    )  # one trailing stop ignored
    assert (
        _join(one, "Say why.", "Say why.") == one + "\nAlso: Say why."
    )  # a repeat of an earlier part
    # a part that holds an earlier one (containment), or is part of it, is another ask: kept
    assert _join(one, "State it.") == one + "\nAlso: State it."
    assert (
        _join(one, "State it, and its unit.") == one + "\nAlso: State it, and its unit."
    )
    assert _join(one, one + " Say why.") == one + "\nAlso: " + one + " Say why."
    # a review signed before keeps the words it was signed with
    assert _join(one, "State it.", once=False) == one + "\nAlso: State it."
    # a short form's stop never ends a sentence: the second ask is never lost
    for lead, other in (
        ("Bolt dia. 20 mm. Nut dia. 30 mm.", "Bolt dia. 30 mm."),
        ("Plate thk. 10 mm. Gasket thk. 3 mm.", "Plate thk. 3 mm."),
        ("Design temp. 40 C. Test temp. 20 C.", "Design temp. 20 C."),
        ("Made in the U.S. Confirm the origin.", "Confirm the origin."),
        ("Thickness min. 10 mm. Gasket min. 3 mm.", "Thickness min. 3 mm."),
        ("Confirm the item per cl. 4. Confirm the size per cl. 5.", "Confirm the item per cl. 5."),
        ("Use flange No. 2. State the bolt No. 4.", "Use flange No. 4."),
        ("Confirm the item, e.g. the valve.", "e.g. the valve."),
        ("See cl. 4.2. Confirm the class.", "See cl. 4.3. Confirm the class."),
    ):  # fmt: skip
        assert _join(lead, other) == f"{lead}\nAlso: {other}", (lead, other)
    # case and a number are meanings: a repeat that differs in either is kept
    for lead, other in (("Confirm 10 MW.", "Confirm 10 mW."), ("State 5 MPa.", "State 5 mPa."),
                        ("Confirm the design pressure is 10 barg.", "Confirm the design pressure is 12 barg."),
                        ("State the edition.", "state the edition.")):  # fmt: skip
        assert _join(lead, other) == f"{lead}\nAlso: {other}", (lead, other)


def test_the_review_s_library_words_are_reworded_and_the_papers_own_library_is_left_alone():
    for kept in ("Confirm the software library version 3.2 used by the PLC.", "The cable library on sheet 4 lists 12 cables.",
                 "State the symbol library used for the P&ID legend.", "The libraries of the vendor are not listed.",
                 "See the library of the vendor.", "Library: confirm."):  # fmt: skip
        assert C.for_contractor(kept) == kept, kept
        assert not C._problems(
            "comment",
            {"n": 1},
            {"We ask": kept},
            C.internal({"card_rules": [K.RULE_ISSUED_ONE_COUNT]}),
        ), kept
    assert C.for_contractor("Check the library.") == "Check the reviewer's documents."
    assert (
        C.for_contractor("The library's edition is not stated.")
        == "The reviewer's edition is not stated."
    )
    # a possessive "Its library" is the paper's own subject (a product's), never the review's
    assert (
        C.for_contractor("Its library holds 3 types.") == "Its library holds 3 types."
    )
    assert not C._problems(
        "comment", {"n": 1}, {"We ask": "Its library holds 3 types."}, C.INTERNAL_V2
    )
    # no determiner at the start of a sentence is neither reworded nor guarded (the trade-off for leaving the paper's words alone)
    assert C.for_contractor("Library does not hold X.") == "Library does not hold X."
    # the guard reads the We ask cell only: a paper's quote or a rule's words never block the issue
    c = {"n": 1, "title": "Cable schedule", "paper_says": "Cable library rev 2 lists 12 cables", "rule_says": "The library does not hold it",
         "we_ask": "State the rating."}  # fmt: skip
    row = C._row(c, 1, True)
    assert not C._problems("comment", c, row, C.INTERNAL_V2)
    assert C._problems("comment", c, {"We ask": "The library does not hold it."}, C.INTERNAL_V2)


def test_a_company_issued_paper_s_team_file_and_page_never_say_rows_for_the_contractor(temp_db):
    from tests.test_o14_company_paper_review import _role

    _make(MIXED)
    _role(PAPER, "CONTRACT_DOCUMENT")
    c = client(PAPER, BOOK)
    issued = _page(c)["counts"]["issued"]
    assert C.INTERNAL_FILE in issued["sentence"] and "for the company" in issued["rows_words"]
    assert "contractor" not in issued["sentence"]
    team = next(x for x in (C.parse_issued(t) for t in _team_cells(c)) if x)
    assert team["where"] == C.INTERNAL_FILE and team["rows"] == issued["rows"]
