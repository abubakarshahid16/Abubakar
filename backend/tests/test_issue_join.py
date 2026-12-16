"""SAME-ISSUE JOINS THROUGH THE ISSUE RECORD (`app/aim_review_issue_join.py`, architecture step 3): planted faults, invented lines.

Each planted fault is a pair of stored lines a join must NOT make (a false join is WRONG, a missed one WEAK), next to the pair it
must make; then the written links (`aim_review_issues.joins`) and the rows (`apply`): a union, nothing dropped, the team flag only.
A join needs the same point WORD FOR WORD: identical comment sentence (spaces only) and action (spaces, case), quote, page, field, class, tags and requirement (reviewer A,
#2289 rounds 2 and 3); anything less stays two rows, at most with a team flag; never across rule books.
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
            "requirement_item_id": "C001", "book_document_id": "doc-book", "clause": "4.1", "producer": "writer",
            "action": "Clarify", "comment": "State the invented value."}  # fmt: skip
    base.update(kw)
    return base


def _pair(a: dict, b: dict) -> list[list[int]]:
    return [g for g, _why in J.plan([a, b])[0]]


def test_the_same_point_raised_twice_joins():
    # the writer and the checking engineer: every part equal (field case and spacing aside)
    assert _pair(_line(1), _line(2, producer="checker", field="Invented  VALUE")) == [
        [1, 2]
    ]
    # one step wrote it twice
    assert _pair(_line(1), _line(2)) == [[1, 2]]


def test_reviewer_a_six_planted_pairs_never_join():
    planted = {
        "maximum vs minimum pressure (writer AI opinion, checker Not met)": (
            _line(1, field="maximum invented pressure"),
            _line(2, producer="checker", field="minimum invented pressure", label="Not met", shown_label="Not met"),
        ),
        "a Question with an AI opinion": (
            _line(1),
            _line(2, producer="checker", label="Question", shown_label="Question"),
        ),
        "shall vs shall not": (
            _line(1, comment="The invented part shall be coated."),
            _line(2, producer="checker", comment="The invented part shall not be coated."),
        ),
        "Clarify vs Revise and resubmit": (
            _line(1),
            _line(2, producer="checker", action="Revise and resubmit"),
        ),
        "a tag on one line only": (
            _line(1, subject_tag="ZQ-T1"),
            _line(2, producer="checker"),
        ),
        "units differing in the comment": (
            _line(1, comment="State the invented value, 10 bar."),
            _line(2, producer="checker", comment="State the invented value, 10 barg."),
        ),
    }  # fmt: skip
    for why, (a, b) in planted.items():
        assert _pair(a, b) == [], why
        # at most the team-only flag: the later line is marked a possible repeat of the earlier one
        joined, apart = J.plan([a, b])
        assert joined == [] and apart in ([], [(2, 1, "possible")]), why


def test_reviewer_a_round_two_pairs_never_join():
    planted = {
        "stainless vs carbon steel (no numbers on either)": (
            _line(1, comment="State the stainless steel grade."), _line(2, comment="State the carbon steel grade.")),
        "10 bar maximum vs minimum": (
            _line(1, comment="The maximum is 10 bar."), _line(2, comment="The minimum is 10 bar.")),
        "10 bar g vs 10 bar a": (
            _line(1, comment="Set at 10 bar g."), _line(2, comment="Set at 10 bar a.")),
        "missing vs present": (
            _line(1, comment="The invented item is missing."), _line(2, comment="The invented item is present.")),
        "Two vs Three": (
            _line(1, comment="Two invented supports are shown."), _line(2, comment="Three invented supports are shown.")),
        "an empty sentence on both lines": (_line(1, comment=""), _line(2, comment="")),
    }  # fmt: skip
    for why, (a, b) in planted.items():
        assert _pair(a, b) == [], why
        assert J.plan([a, b])[1] == [(2, 1, "possible")], why


def test_the_same_sentence_differing_only_in_spaces_joins_and_case_is_a_difference():
    assert _pair(_line(1, comment="State  the invented value."), _line(2, comment="State the invented value.")) == [[1, 2]]
    # case is kept: 10 MPa is not 10 mPa (reviewer A, #2289 round 4)
    a, b = _line(1, comment="Set 10 MPa."), _line(2, comment="Set 10 mPa.")
    assert _pair(a, b) == [] and J.plan([a, b])[1] == [(2, 1, "possible")]
    # the action may differ in case only
    assert _pair(_line(1, action="Clarify"), _line(2, action="clarify")) == [[1, 2]]
    # nothing else is stripped: a full stop is a difference
    assert _pair(_line(1, comment="State the invented value."), _line(2, comment="State the invented value")) == []


def test_each_other_planted_false_join_is_refused():
    planted = {
        "another statement (another quote)": _line(2, quote="Item ZQ-991 another invented value: blank"),
        "another page": _line(2, page=2),
        "another field": _line(2, field="invented other value"),
        "sign-opposite fields": _line(2, field="-Fx"),
        "a value code compared": _line(2, code_compare_json='{"verdict": "fail"}'),
        "a value failed by code": _line(2, shown_label=S.FAIL_BY_CODE),
        "different stated numbers": _line(2, numbers_json='{"value": 12}'),
        "different numbers in the comment": _line(2, comment="State the invented value, 12."),
        "no verified quote": _line(2, quote=""),
        "taken off by the resolution": _line(2, code_note="edited: merged into W001"),
        "a line that is not sent (Met)": _line(2, label="Met", shown_label="Met"),
        "no page": _line(2, page=None),
        "a requirement on one line only": _line(2, requirement_item_id=None, book_document_id=None, clause=None),
    }  # fmt: skip
    for why, b in planted.items():
        a = _line(1, field="+Fx") if "sign" in why else _line(1)
        assert _pair(a, b) == [], why


def test_two_rule_books_never_join_and_make_no_claim_either_way():
    a = _line(1)
    b = _line(2, requirement_item_id="C002", book_document_id="doc-other", clause="9.4")
    joined, apart = J.plan([a, b])
    assert joined == [] and apart == [(2, 1, "books")]
    # even word for word the same, under another book: never joined
    assert J.same_issue(a, b) == ("books", J.OTHER_BOOK)
    words = J.TWO_BOOKS.format(n=1)
    assert "agree" not in words and "differ" not in words


def test_a_group_is_a_clique_no_chain_joins_two_lines_on_nothing():
    one, two = _line(1), _line(2, producer="checker")
    three = _line(3, comment="State the invented value, 5.")  # 1-3 and 2-3 differ in numbers
    assert [g for g, _w in J.plan([one, two, three])[0]] == [[1, 2]]
    assert [g for g, _w in J.plan([three, two, one])[0]] == [[1, 2]]


def test_the_same_requirement_and_field_on_another_page_is_flagged_never_joined():
    joined, apart = J.plan(
        [_line(1), _line(2, producer="page pass", page=2, quote="Summary ZQ-992: invented value not stated")]
    )
    assert joined == [] and apart == [(2, 1, "page")]
    assert J.plan([_line(1), _line(2, page=2, quote="x y z", field="invented other value")]) == ([], [])


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    S._create(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS document_classification (document_id TEXT, revision TEXT)")
    return conn


def test_the_links_are_written_and_read_back_by_line_number_only():
    conn = _db()
    S.start_run(conn, "run-j", "doc-paper", "x")
    lines = [
        {**_line(1), "item_id": "W001"},
        {**_line(2), "item_id": "W002", "quote": "Item ZQ-993 another: blank", "field": "invented other"},
        {**_line(3), "item_id": "E001", "producer": "checker"},
        {**_line(4), "item_id": "E002", "producer": "page pass", "page": 2, "quote": "Summary ZQ-994: invented value"},
        {**_line(5), "item_id": "E003", "producer": "checker", "label": "Question", "shown_label": "Question"},
    ]  # fmt: skip
    S.finish_run(conn, "run-j", {"status": "done", "lines": lines}, "2026-12-16T00:00:01Z")
    got = I.joins(conn, "run-j")
    assert got == {"groups": [[1, 3]], "apart": {4: (1, "possible"), 5: (1, "possible")}}
    issues = {x["evidence_lines"][0]: x for x in I.issues(conn, "run-j")}
    assert issues[1]["evidence_lines"] == [1, 3] and issues[1]["status"] == "open"
    relations = sorted((lk["line_no"], lk["relation"]) for x in I.issues(conn, "run-j") for lk in x["links"])
    assert relations == [(1, "own"), (2, "own"), (3, "exact"), (3, "own"), (4, "own"), (4, "proposed_same"),
                         (5, "own"), (5, "proposed_same")]  # fmt: skip
    reasons = {lk["reason"] for x in I.issues(conn, "run-j") for lk in x["links"]}
    assert reasons <= {I.OWN_REASON, J.SAME_POINT, J.MAYBE, J.OTHER_PAGE, J.OTHER_BOOK}


def test_a_run_made_before_the_record_joins_nothing():
    conn = _db()
    conn.execute(
        f"INSERT INTO {S.RUNS} (run_id, paper_document_id, status, created_at) VALUES ('run-o', 'doc-paper', 'queued', 'x')"
    )
    S.finish_run(conn, "run-o", {"status": "done", "lines": [_line(1), {**_line(2), "producer": "checker"}]}, "x")
    assert I.joins(conn, "run-o") == {"groups": [], "apart": {}}


def _point(n: int, **kw) -> dict:
    p = {"n": n, "page": 1, "comment": f"invented words {n}", "quote": QUOTE, "code_note": "", "quote_unverified": "",
         "field": "invented value", "standard": "", "clause": "", "book_document_id": None, "flags": [], "label": "AI opinion"}  # fmt: skip
    p.update(kw)
    return p


def _row(p: dict) -> dict:
    return {**p, "lines": [p["n"]], "pages": [p["page"]]}


def test_apply_makes_one_row_of_every_line_and_flags_it_for_the_team_only():
    points = [_point(1), _point(2, field="other"), _point(3), _point(4, page=2), _point(5)]
    rows = [_row(p) for p in points]
    out = J.apply(rows, points, {"groups": [[1, 3]], "apart": {4: (1, "possible"), 5: (1, "books")}})
    assert [r["lines"] for r in out] == [[1, 3], [2], [4], [5]]
    joined = out[0]
    assert "invented words 1" in joined["comment"] and "invented words 3" in joined["comment"]
    assert joined["quote"] == QUOTE and joined["joined_lead"] == 1
    assert joined[J.ISSUE_FLAGS] == [J.JOINED]
    assert out[2][J.ISSUE_FLAGS] == [J.POSSIBLE.format(n=1)]
    assert out[3][J.ISSUE_FLAGS] == [J.TWO_BOOKS.format(n=1)]
    assert points[3]["flags"] == []
    assert J.shown_joins(out)["lines"] == 2 and J.shown_joins(out)["issues"] == 1
    assert J.apply(rows, points, {"groups": [], "apart": {}}) is rows
    assert J.shown_joins(rows) is None


def test_an_identical_sentence_is_said_once_a_different_one_kept_whole():
    same = J.joined_comment([_point(1, comment="Say it."), _point(2, comment="Say  it.", standard="ZQ-STD", clause="4.1")])
    assert same.count("Say it.") == 1
    assert same.endswith("The same point at 1 more place: invented value (page 1) [rule: ZQ-STD clause 4.1]")
    other = J.joined_comment([_point(1, comment="Say it."), _point(2, comment="Say it again.")])
    assert "Say it." in other and "Say it again." in other


def test_the_lead_is_the_strongest_class_and_each_line_keeps_its_basis():
    points = [_point(1, label="AI opinion", comment="opinion words"), _point(2, label="Not met", comment="not met words"),
              _point(3, label="Question", shown_label="Question", comment="question words")]  # fmt: skip
    out = J.apply([_row(p) for p in points], points, {"groups": [[1, 2, 3]], "apart": {}})
    assert out[0]["joined_lead"] == 2 and out[0]["comment"].startswith("not met words")
    assert out[0]["n"] == 1  # the row keeps its place
    assert "[basis:" in out[0]["comment"]  # the Question line's own basis beside it


def test_a_joined_issue_split_over_two_parts_joins_only_inside_each_part():
    points = [_point(1), _point(2)]
    comments = J.apply([_row(points[0])], points, {"groups": [[1, 2]], "apart": {}})
    confirmations = J.apply([_row(points[1])], points, {"groups": [[1, 2]], "apart": {}})
    assert [r["lines"] for r in comments] == [[1]] and [r["lines"] for r in confirmations] == [[2]]
    assert J.ISSUE_FLAGS not in comments[0]
