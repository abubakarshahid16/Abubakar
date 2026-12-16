"""SAME-ISSUE JOINS THROUGH THE ISSUE RECORD (`app/aim_review_issue_join.py`, architecture step 3): planted faults, invented lines.

Each planted fault is a pair of stored lines a join must NOT make (a false join is WRONG, a missed one WEAK), next to the pair it
must make; then the written links (`aim_review_issues.joins`) and the rows (`apply`): a union, nothing dropped, the team flag only.
"""

from __future__ import annotations

import sqlite3

from app import aim_review_issue_join as J
from app import aim_review_issues as I
from app import aim_review_store as S

QUOTE = "Item ZQ-990 invented test value: to be advised"


def _line(n: int, **kw) -> dict:
    base = {"line_no": n, "label": "AI opinion", "shown_label": "AI opinion", "field": "invented value", "page": 1,
            "quote": QUOTE, "code_note": "", "code_compare_json": None, "numbers_json": None, "subject_tag": None,
            "requirement_item_id": "C001", "book_document_id": "doc-book", "clause": "4.1", "producer": "writer"}  # fmt: skip
    base.update(kw)
    return base


def _pair(a: dict, b: dict) -> list[list[int]]:
    return [g for g, _why in J.plan([a, b])[0]]


def test_the_writer_and_the_checker_on_one_statement_under_one_requirement_join():
    assert _pair(
        _line(1), _line(2, producer="checker", field="invented value limits")
    ) == [[1, 2]]
    # the same field and the same kind of finding under two rule books (one issue cited twice)
    assert _pair(
        _line(1),
        _line(
            2, requirement_item_id="C002", book_document_id="doc-other", clause="9.4"
        ),
    ) == [[1, 2]]
    # one step wrote the same field twice on one statement under one requirement
    assert _pair(_line(1), _line(2)) == [[1, 2]]


def test_each_planted_false_join_is_refused():
    a = _line(1)
    planted = {
        "another statement (another quote)": _line(
            2, producer="checker", quote="Item ZQ-991 another invented value: blank"
        ),
        "another page": _line(2, producer="checker", page=2),
        "one step, two fields under one requirement (two points it meant)": _line(
            2, field="invented other value"
        ),
        "sign-opposite fields of one load line by one step": _line(2, field="-Fx"),
        "two rule books, two fields": _line(
            2, requirement_item_id="C002", field="invented other value"
        ),
        "two rule books, same field, another kind of finding": _line(
            2, requirement_item_id="C002", label="Question", shown_label="Question"
        ),
        "a Not met with a Question": _line(
            2, producer="checker", label="Question", shown_label="Question"
        ),
        "a value code compared": _line(
            2, producer="checker", code_compare_json='{"verdict": "fail"}'
        ),
        "a value failed by code": _line(
            2, producer="checker", shown_label=S.FAIL_BY_CODE
        ),
        "different stated numbers": _line(
            2, producer="checker", numbers_json='{"value": 12}'
        ),
        "different equipment tags in the quotes": _line(
            2, producer="checker", subject_tag="ZQ-T2"
        ),
        "no verified quote": _line(2, producer="checker", quote=""),
        "taken off by the resolution": _line(
            2, producer="checker", code_note="edited: merged into W001"
        ),
        "a line that is not sent (Met)": _line(
            2, producer="checker", label="Met", shown_label="Met"
        ),
        "no page": _line(2, producer="checker", page=None),
    }
    a_not_met = _line(1, label="Not met", shown_label="Not met")
    for why, b in planted.items():
        first = (
            a_not_met
            if why == "a Not met with a Question"
            else (_line(1, field="+Fx") if "sign" in why else a)
        )
        if why == "different equipment tags in the quotes":
            first = _line(1, subject_tag="ZQ-T1")
        assert _pair(first, b) == [], why


def test_a_group_is_a_clique_no_chain_joins_two_lines_on_nothing():
    # 1-2 same requirement (writer, checker); 2-3 same field under another book; 1 and 3: another book and another field
    one = _line(1, field="invented value")
    two = _line(2, producer="checker", field="invented value limits")
    three = _line(
        3,
        requirement_item_id="C002",
        book_document_id="doc-other",
        field="invented value limits",
    )
    groups = [g for g, _w in J.plan([one, two, three])[0]]
    assert groups == [[1, 2]]
    # the answer does not depend on the order the lines are given in
    assert [g for g, _w in J.plan([three, two, one])[0]] == [[1, 2]]


def test_the_same_requirement_and_field_on_another_page_is_flagged_never_joined():
    joined, proposed = J.plan(
        [
            _line(1),
            _line(
                2,
                producer="page pass",
                page=2,
                quote="Summary ZQ-992: invented value not stated",
            ),
        ]
    )
    assert joined == [] and proposed == [(2, 1)]
    # another field on another page: nothing
    assert J.plan(
        [_line(1), _line(2, page=2, quote="x y z", field="invented other value")]
    ) == ([], [])


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    S._create(conn)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS document_classification (document_id TEXT, revision TEXT)"
    )
    return conn


def test_the_links_are_written_and_read_back_by_line_number_only():
    conn = _db()
    S.start_run(conn, "run-j", "doc-paper", "x")
    lines = [
        {**_line(1), "item_id": "W001", "comment": "invented comment one"},
        {**_line(2), "item_id": "W002", "comment": "invented comment two", "quote": "Item ZQ-993 another: blank",
         "field": "invented other"},
        {**_line(3), "item_id": "E001", "producer": "checker", "comment": "invented comment three", "field": "invented limits"},
        {**_line(4), "item_id": "E002", "producer": "page pass", "comment": "invented comment four", "page": 2,
         "quote": "Summary ZQ-994: invented value"},
    ]  # fmt: skip
    S.finish_run(
        conn, "run-j", {"status": "done", "lines": lines}, "2026-12-16T00:00:01Z"
    )
    got = I.joins(conn, "run-j")
    assert got == {"groups": [[1, 3]], "proposed": {4: 1}}
    issues = {x["evidence_lines"][0]: x for x in I.issues(conn, "run-j")}
    assert issues[1]["evidence_lines"] == [1, 3] and issues[1]["status"] == "open"
    joined = [x for x in I.issues(conn, "run-j") if x["status"] == "joined"]
    assert len(joined) == 1 and joined[0]["evidence_lines"] == [3]
    relations = sorted(
        (lk["line_no"], lk["relation"], lk["made_by"])
        for x in I.issues(conn, "run-j")
        for lk in x["links"]
    )
    assert relations == [(1, "own", "code"), (2, "own", "code"), (3, "exact", "code"), (3, "own", "code"),
                         (4, "own", "code"), (4, "proposed_same", "code")]  # fmt: skip
    # no text in the record's links: reasons are the module's own fixed words
    reasons = {lk["reason"] for x in I.issues(conn, "run-j") for lk in x["links"]}
    assert reasons <= {I.OWN_REASON, J.SAME_REQUIREMENT, J.SAME_FIELD, J.OTHER_PAGE}


def test_a_run_made_before_the_record_joins_nothing():
    conn = _db()
    conn.execute(
        f"INSERT INTO {S.RUNS} (run_id, paper_document_id, status, created_at) VALUES ('run-o', 'doc-paper', 'queued', 'x')"
    )
    S.finish_run(
        conn,
        "run-o",
        {"status": "done", "lines": [_line(1), {**_line(2), "producer": "checker"}]},
        "x",
    )
    assert I.joins(conn, "run-o") == {"groups": [], "proposed": {}}


def _point(n: int, **kw) -> dict:
    p = {"n": n, "page": 1, "comment": f"invented words {n}", "quote": QUOTE, "code_note": "", "quote_unverified": "",
         "field": "invented value", "standard": "", "clause": "", "book_document_id": None, "flags": [], "label": "AI opinion"}  # fmt: skip
    p.update(kw)
    return p


def _row(p: dict) -> dict:
    return {**p, "lines": [p["n"]], "pages": [p["page"]]}


def test_apply_makes_one_row_of_every_line_and_flags_it_for_the_team_only():
    points = [
        _point(1),
        _point(2, field="other"),
        _point(3, field="invented limits"),
        _point(4, page=2),
    ]
    rows = [_row(p) for p in points]
    out = J.apply(rows, points, {"groups": [[1, 3]], "proposed": {4: 1}})
    assert [r["lines"] for r in out] == [[1, 3], [2], [4]]
    joined = out[0]
    assert (
        "invented words 1" in joined["comment"]
        and "invented words 3" in joined["comment"]
    )  # each line's own words
    assert joined["quote"] == QUOTE  # one statement, said once
    assert joined[J.ISSUE_FLAGS] == [J.JOINED]
    assert out[2][J.ISSUE_FLAGS] == [J.POSSIBLE.format(n=1)]
    assert points[3]["flags"] == []  # the point's own flags are not touched
    assert J.shown_joins(out)["lines"] == 2 and J.shown_joins(out)["issues"] == 1
    # nothing joined: the rows are returned as they were
    assert J.apply(rows, points, {"groups": [], "proposed": {}}) is rows
    assert J.shown_joins(rows) is None


def test_a_joined_issue_split_over_two_parts_joins_only_inside_each_part():
    points = [_point(1), _point(2)]
    comments = J.apply([_row(points[0])], points, {"groups": [[1, 2]], "proposed": {}})
    confirmations = J.apply(
        [_row(points[1])], points, {"groups": [[1, 2]], "proposed": {}}
    )
    assert [r["lines"] for r in comments] == [[1]] and [
        r["lines"] for r in confirmations
    ] == [[2]]
    assert J.ISSUE_FLAGS not in comments[0]
