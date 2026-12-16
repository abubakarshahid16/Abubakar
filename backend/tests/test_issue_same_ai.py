"""DUPLICATE-COMMENT STEP 4 (`app/aim_review_same_issue.py`): the AI groups the flagged pairs, code joins. Invented lines only.

REVIEW.md, 16 Dec 2026: a new AI step is proven only through the lane's REAL reader with app-style text (a sentence, a fenced JSON
block, a closing line), under its own step name and answer key; a reader that guesses which object is the answer must not turn a
foreign example into a join (the first-match reader is kept; an example the app repeats names no offered line and is refused).
REVIEW.md, 7 Dec 2026: let the AI group, let code write the words: the guards below only refuse, and #2289's planted pairs never
join even when the AI proposes them.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from app import aim_review_issue_join as J
from app import aim_review_issues as I
from app import aim_review_same_issue as A
from app import aim_review_store as S
from app.aim_review.prompts import ANSWER_KEYS, parse_json

QUOTE = "Item ZQ-990 invented test value: to be advised"


def _line(n: int, **kw) -> dict:
    base = {"line_no": n, "label": "AI opinion", "shown_label": "AI opinion", "field": "invented value", "page": 1,
            "quote": QUOTE, "code_note": "", "code_compare_json": None, "numbers_json": None, "subject_tag": None,
            "requirement_item_id": "C001", "book_document_id": "doc-book", "clause": "4.1", "producer": "writer",
            "action": "State the value.", "comment": "The invented value (ZQ-990) is left open."}  # fmt: skip
    base.update(kw)
    return base


def _check(a: dict, b: dict, answer=None):
    offered = {"L1": a, "L2": b}
    pairs = {frozenset(("L1", "L2")): "P1"}
    return A.check(answer or {A.KEY: [{"lines": ["L1", "L2"]}]}, offered, pairs)


# ------------------------------------------------------------------ the reader: the lane's real one, app-style text


def _app(obj, form: int) -> str:
    body = json.dumps(obj, indent=1)
    return (
        f"Here is my answer.\n```json\n{body}\n```\nThat covers every pair shown.",
        f"I read every line.\n```json\n{body}\n```\nAll pairs above are reported.",
        f'Answer (in the shape {{"same_issue_groups": [{{"lines": ["L0", "L00"]}}]}} as asked):\n```json\n{body}\n```\nEnd.',
        f"```json\n{body}\n```",
    )[form]


def test_the_step_has_its_own_name_and_key_and_the_app_style_answer_is_read_by_the_real_readers():
    from app.aim_review import host_model

    assert A.STEP == "aim_same_issue_groups" and ANSWER_KEYS[A.STEP] == frozenset(
        {A.KEY}
    )
    assert A.STEP not in {
        "aim_crs_editor",
        "aim_edit",
        "aim_check",
    }  # never another step's name (REVIEW.md, #2265/#2269)
    obj = {"same_issue_groups": [{"lines": ["L1", "L3"]}]}
    for form in range(4):
        assert parse_json(_app(obj, form), ANSWER_KEYS[A.STEP]) == obj, form
        assert host_model.parse_json(_app(obj, form), ANSWER_KEYS.get(A.STEP)) == obj, (
            form
        )
    # a true empty answer is read as such
    assert parse_json(_app({"same_issue_groups": []}, 0), ANSWER_KEYS[A.STEP]) == {
        "same_issue_groups": []
    }
    # another step's answer is not this step's
    assert (
        parse_json(_app({"joins": [{"rows": ["R1", "R2"]}]}, 0), ANSWER_KEYS[A.STEP])
        is None
    )


def test_an_echoed_prompt_example_names_no_offered_line_and_joins_nothing():
    # the app repeats the prompt's shape example in words, with no fence: the first-match reader takes the example...
    echoed = 'I answer in the shape {"same_issue_groups": [{"lines": ["L0", "L00"]}]} as asked.\nNo pair is the same.'
    got = parse_json(echoed, ANSWER_KEYS[A.STEP])
    assert got == {"same_issue_groups": [{"lines": ["L0", "L00"]}]}
    # ...and code refuses it: the example's ids are never ids of an offered line
    groups, refused = _check(_line(1), _line(2), got)
    assert groups == [] and refused == {A.UNKNOWN: 1}
    assert '"L0", "L00"' in A.TASK and "L0" not in {f"L{i}" for i in range(1, 500)}


# ------------------------------------------------------------------ the guards (each only refuses)


def test_a_reworded_repeat_the_ai_judges_one_point_is_accepted():
    a = _line(1)
    b = _line(2, producer="checker", field="invented value limits", comment="No figure is given for the invented value (ZQ-990).",
              action="Give the value.")  # fmt: skip
    assert _check(a, b) == ([[1, 2]], {})


def test_the_planted_pairs_of_2289_never_join_even_when_the_ai_proposes_them():
    planted = {
        "10 MPa vs 10 mPa": ("Set the invented value to 10 MPa.", "Set the invented value to 10 mPa.", A.NUMBERS),
        "stainless vs carbon steel": ("State the stainless steel grade.", "State the carbon steel grade.", A.OPPOSITE),
        "maximum vs minimum": ("The maximum is 10 bar.", "The minimum is 10 bar.", A.OPPOSITE),
        "10 bar g vs 10 bar a": ("Set at 10 bar g.", "Set at 10 bar a.", A.NUMBERS),
        "missing vs present": ("The invented item is missing.", "The invented item is present.", A.OPPOSITE),
        "Two vs Three": ("Two invented supports are shown.", "Three invented supports are shown.", A.NUMBER_WORDS),
        "shall vs shall not": ("The invented part shall be coated.", "The invented part shall not be coated.", A.OPPOSITE),
        "10 bar vs 10 barg": ("State the invented value, 10 bar.", "State the invented value, 10 barg.", A.NUMBERS),
        "12 vs 13": ("The invented count is 12 in the table.", "Thirteen? The invented count is 13 per the list.", A.NUMBERS),
        "one word changed": ("The invented valve body is cast.", "The invented valve body is forged.", A.NEAR),
    }  # fmt: skip
    for why, (x, y, reason) in planted.items():
        groups, refused = _check(
            _line(1, comment=x), _line(2, producer="checker", comment=y)
        )
        assert groups == [] and refused == {reason: 1}, (why, refused)


def _far(x: str, y: str) -> tuple[str, str]:
    """Two sentences more than two words apart, so the one-or-two-words guard cannot be what refuses them."""
    return (
        f"For the invented item (ZQ-990) the drawing shows {x}.",
        f"Please confirm on the invented sheet that the item (ZQ-990) is {y} as noted.",
    )


def test_4b_opposite_words_and_phrases_never_join_even_when_the_ai_proposes_them():
    pairs = [
        ("the support shall be provided", "the support is not required"),
        ("the support is required", "the support is not required"),
        ("the coating shall be applied", "the coating shall not be applied here"),
        ("the coating must be applied", "the coating must not be applied"),
        ("the valve upstream", "the valve downstream"),
        ("rotation clockwise", "rotation anticlockwise"),
        ("rotation clockwise", "rotation counter-clockwise"),
        ("rotation clockwise", "rotation counterclockwise"),
        ("a horizontal mounting", "a vertical mounting"),
        ("the left nozzle", "the right nozzle"),
        ("the valve open", "the valve closed"),
        ("the valve normally open", "the valve normally closed"),
        ("the valve fail open", "the valve fail closed"),
        ("the supply header", "the return header"),
        ("the suction line", "the discharge line"),
        ("the hot side", "the cold side"),
        ("the high alarm", "the low alarm"),
        ("the item above grade", "the item below grade"),
        ("the internal lining", "the external lining"),
        ("an indoor panel", "an outdoor panel"),
        ("the primary seal", "the secondary seal"),
        ("the duty pump", "the standby pump"),
    ]
    for x, y in pairs:
        a, b = _far(x, y)
        assert A.near(a, b) is False, (x, y)
        for one, two in ((a, b), (b, a)):
            groups, refused = _check(
                _line(1, comment=one), _line(2, producer="checker", comment=two)
            )
            assert groups == [] and refused == {A.OPPOSITE: 1}, (x, y, refused)


def test_4b_a_longer_phrase_is_read_before_the_words_inside_it():
    assert A.said("normally closed") == {
        (A.OPPOSITES.index(("normally open", "normally closed")), 1)
    }
    assert A.said("turn it counter-clockwise") & {(A.OPPOSITES.index(("clockwise", ("anticlockwise", "anti clockwise",
        "counterclockwise", "counter clockwise"))), 0)} == set()  # fmt: skip
    # the same side on both lines is no reason to refuse
    a, b = _far("the valve normally closed", "the valve normally closed, tagged")
    assert _check(_line(1, comment=a), _line(2, producer="checker", comment=b)) == (
        [[1, 2]],
        {},
    )


def test_4b_a_word_negated_on_one_line_only_never_joins():
    planted = [
        (
            "The invented flange is given without the gasket.",
            "The gasket of the invented flange is given on the sheet.",
        ),
        (
            "No gasket is stated for the invented flange.",
            "The gasket stated for the invented flange is unclear.",
        ),
        (
            "The invented drain is not shown on the sketch.",
            "Please confirm the invented drain shown on the sketch.",
        ),
    ]
    for x, y in planted:
        for one, two in ((x, y), (y, x)):
            groups, refused = _check(
                _line(1, comment=one), _line(2, producer="checker", comment=two)
            )
            assert groups == [] and refused == {A.NEGATED: 1}, (one, two, refused)
    # never, cannot / can't, the n't forms (straight and curly apostrophe), lacks
    more = [
        (
            "The invented relief valve was never tested at the shop.",
            "The invented relief valve was tested at the shop, per the list.",
        ),
        (
            "The invented flange rating isn't specified on the sheet.",
            "The invented flange rating is specified on the sheet as noted.",
        ),
        (
            "The invented flange rating isn\u2019t specified on the sheet.",
            "The invented flange rating is specified on the sheet as noted.",
        ),
        (
            "The invented cover cannot be removed in service.",
            "Please confirm the invented cover can be removed in service.",
        ),
        (
            "The invented cover can't be removed in service.",
            "Please confirm the invented cover can be removed in service.",
        ),
        (
            "The invented cover can\u2019t be removed in service.",
            "Please confirm the invented cover can be removed in service.",
        ),
        (
            "The invented nozzle doesn't show the drain.",
            "The invented nozzle does show the drain, as drawn.",
        ),
        (
            "The invented skid lacks a drip tray.",
            "The invented skid has a drip tray as drawn on the sheet.",
        ),
    ]
    for x, y in more:
        for one, two in ((x, y), (y, x)):
            groups, refused = _check(
                _line(1, comment=one), _line(2, producer="checker", comment=two)
            )
            assert groups == [] and refused == {A.NEGATED: 1}, (one, two, refused)
    for x, y in [
        (
            "The invented coating is absent on the sheet.",
            "Please confirm the invented coating present as drawn.",
        ),
        (
            "None of the invented supports are shown.",
            "Some of the invented supports are shown on the other sheet.",
        ),
    ]:
        for one, two in ((x, y), (y, x)):
            groups, refused = _check(
                _line(1, comment=one), _line(2, producer="checker", comment=two)
            )
            assert groups == [] and refused == {A.OPPOSITE: 1}, (one, two, refused)
    # a shortened negative and its long form are the same point and still join
    a = _line(1, comment="The invented drain isn't shown on the sketch at all.")
    b = _line(
        2, producer="checker", comment="Please note: the invented drain is not shown."
    )
    assert _check(a, b) == ([[1, 2]], {})
    # "No" before a word the other line does not use is a rewording: the accepted pair still joins
    assert A.negated("No figure is given for the invented value (ZQ-990).")[0] == {
        "figure"
    }
    assert _check(_line(1), _line(2, producer="checker", field="invented value limits",
                  comment="No figure is given for the invented value (ZQ-990).", action="Give the value.")) == ([[1, 2]], {})  # fmt: skip
    # "No" attaches to the head of the words after it, not to a describing word before it
    assert A.negated("No minimum hold time is defined for the invented step.")[0] == {
        "time"
    }
    assert A.negated("The invented part shall not be coated.")[0] == {"coated"}
    # the same word negated on both lines is no reason to refuse
    a = _line(1, comment="The invented drain is not shown on the sketch at all.")
    b = _line(
        2, producer="checker", comment="Please note: the invented drain is not shown."
    )
    assert _check(a, b) == ([[1, 2]], {})


def test_each_other_guard_refuses():
    a = _line(1)
    planted = {
        "another page and another field": (_line(2, page=2, field="another invented value"), A.NOT_SAME_PLACE),
        "a tag on one line only": (_line(2, subject_tag="ZQ-T1"), A.TAGS),
        "different stored numbers": (_line(2, numbers_json='{"value": 12}'), A.STORED_NUMBERS),
        "a number in the action of one line only": (_line(2, action="State the value, 5 mm."), A.NUMBERS),
    }  # fmt: skip
    for why, (b, reason) in planted.items():
        assert _check(a, b) == ([], {reason: 1}), why
    inlet = _line(
        1, comment="The invented inlet size (ZQ-990) is left to the vendor for now."
    )
    outlet = _line(
        2, comment="Please give the outlet size of the invented valve (ZQ-990)."
    )
    assert _check(inlet, outlet) == ([], {A.OPPOSITE: 1})
    # the same field on another page passes the place guard (the same requirement flagged "page")
    assert _check(a, _line(2, page=2, quote="Summary ZQ-991: invented value open"))[
        0
    ] == [[1, 2]]


def test_a_group_must_be_a_clique_of_flagged_pairs_never_a_chain():
    a, b, c = (
        _line(1),
        _line(2, producer="checker"),
        _line(3, producer="page pass", page=2, quote="Summary ZQ-991: open"),
    )
    offered = {"L1": a, "L2": b, "L3": c}
    pairs = {
        frozenset(("L1", "L2")): "P1",
        frozenset(("L1", "L3")): "P2",
    }  # L2-L3 was not flagged
    groups, refused = A.check({A.KEY: [{"lines": ["L1", "L2", "L3"]}]}, offered, pairs)
    assert groups == [] and refused == {A.NOT_A_PAIR: 1}
    # a line in two groups: both refused
    groups, refused = A.check({A.KEY: [["L1", "L2"], ["L1", "L3"]]}, offered, pairs)
    assert groups == [] and refused == {A.TWICE: 2}
    # one pair of it alone is accepted
    assert A.check({A.KEY: [{"lines": ["L2", "L1"]}]}, offered, pairs) == ([[1, 2]], {})
    # anything that is not a group of ids is ignored
    assert A.check(
        {A.KEY: ["L1", {"lines": "L1 L2"}, {"lines": ["L1"]}]}, offered, pairs
    ) == ([], {})
    assert A.check({"other": []}, offered, pairs) == ([], {})


def test_the_guard_reads_units_with_case_kept_and_numbers_with_signs():
    assert A.numbers_of("Set 10 MPa.") != A.numbers_of("Set 10 mPa.")
    assert A.numbers_of("at 10 bar g,") != A.numbers_of("at 10 bar a,")
    assert A.numbers_of("at 10 bar g, then") == A.numbers_of("Hold 10 bar g. Then")
    assert A.numbers_of("set to -5 degC") != A.numbers_of("set to 5 degC")
    assert A.near("State the value.", "State the values.") and not A.near(
        "State the value.", "State the value."
    )
    assert not A.near(
        "The set pressure is left to the vendor.",
        "No set pressure is given for the relief valve.",
    )


# ------------------------------------------------------------------ the record: links written, read back, shown


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    S._create(conn)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS document_classification (document_id TEXT, revision TEXT)"
    )
    return conn


def _stored(conn, lines: list[dict], run_id: str = "run-a") -> None:
    S.start_run(conn, run_id, "doc-paper", "x")
    S.finish_run(conn, run_id, {"status": "done", "lines": [{**d, "item_id": f"W{d['line_no']:03d}"} for d in lines]},
                 "2026-12-16T00:00:01Z")  # fmt: skip


def _three():
    return [
        _line(1),
        _line(
            2,
            producer="checker",
            field="invented value limits",
            comment="No figure is given for the invented value (ZQ-990).",
        ),
        _line(
            3, comment="The invented value (ZQ-990) is left open.", producer="checker"
        ),  # word for word line 1: code joins
        _line(
            4,
            page=2,
            quote="Summary ZQ-991: open",
            producer="page pass",
            comment="Summary (ZQ-991) leaves it open.",
        ),
    ]


def test_ai_links_join_through_the_record_and_are_read_back_apart_from_codes(
    monkeypatch,
):
    conn = _db()
    _stored(conn, _three())
    before = I.joins(conn, "run-a")
    assert before["groups"] == [[1, 3]] and "by_ai" not in before
    flagged = J.pairs(
        [
            dict(r)
            for r in conn.execute(f"SELECT * FROM {S.LINES} WHERE run_id = 'run-a'")
        ],
        before["groups"],
    )
    assert (1, 2, "possible") in flagged and (1, 4, "page") in flagged
    assert all(
        {a, b} != {1, 3} for a, b, _k in flagged
    )  # two lines code already joined are never asked about
    with conn:
        assert I.ai_join(conn, "run-a", [[1, 2]], "2026-12-16T00:00:02Z") == 1
    got = I.joins(conn, "run-a")
    assert got["groups"] == [[1, 2, 3]] and got["by_ai"] == [1]
    assert got["apart"][4] == (
        1,
        "possible",
    )  # line 4 keeps its flag against the issue it was flagged with
    shown = J.apply(
        [{**_point(n), "lines": [n], "pages": [1]} for n in (1, 2, 3, 4)],
        [_point(n) for n in (1, 2, 3, 4)],
        got,
    )
    assert [r["lines"] for r in shown] == [[1, 2, 3], [4]]
    assert shown[0][J.ISSUE_FLAGS] == [J.AI_JOINED] and shown[1][J.ISSUE_FLAGS] == [
        J.POSSIBLE.format(n=1)
    ]
    links = [
        (lk["line_no"], lk["relation"], lk["made_by"])
        for x in I.issues(conn, "run-a")
        for lk in x["links"]
    ]
    assert (2, "ai_joined", "ai") in links
    # the way-back switch off: an unsigned review shows the AI's join apart again (step-3 rows)
    monkeypatch.setattr("app.config.settings.aim_ai_same_issue_enabled", False)
    off = I.joins(conn, "run-a")
    assert off["groups"] == [[1, 3]] and "by_ai" not in off
    # a signed review keeps what it was signed with
    conn.execute(f"INSERT INTO {S.SIGNOFFS} (id, run_id, paper_document_id, signed_by, signed_at, review_code, counts_json,"
                 " decisions_digest, team_sha256) VALUES ('s1', 'run-a', 'doc-paper', 'u', 'x', 'A', '{}', 'd', 't')")  # fmt: skip
    assert I.joins(conn, "run-a")["by_ai"] == [1]


def _point(n: int, **kw) -> dict:
    p = {"n": n, "page": 1, "comment": f"invented words {n}", "quote": QUOTE, "code_note": "", "quote_unverified": "",
         "field": "invented value", "standard": "", "clause": "", "book_document_id": None, "flags": [], "label": "AI opinion"}  # fmt: skip
    p.update(kw)
    return p


def test_an_ai_joined_row_is_one_row_of_the_lines_own_words_with_its_own_flag_and_counted_apart():
    points = [_point(1, standard="ZQ-STD-A", clause="3.2", book_document_id="b1"),
              _point(2, label="Not met", standard="ZQ-STD-B", clause="9.4", book_document_id="b2"),
              _point(3), _point(4, field="other")]  # fmt: skip
    rows = [{**p, "lines": [p["n"]], "pages": [1]} for p in points]
    out = J.apply(rows, points, {"groups": [[1, 2], [3, 4]], "by_ai": [1], "apart": {}})
    ai, code = out
    assert ai[J.ISSUE_FLAGS] == [J.AI_JOINED] and code[J.ISSUE_FLAGS] == [J.JOINED]
    assert ai["joined_lead"] == 2 and ai["comment"].startswith(
        "invented words 2"
    )  # the strongest class leads
    assert "invented words 1" in ai["comment"]  # each line's own words kept
    # across two rule books the joined row lists both books' clauses
    assert set(ai["standard"].split("; ")) == {"ZQ-STD-A", "ZQ-STD-B"} and set(
        ai["clause"].split("; ")
    ) == {"3.2", "9.4"}
    said = J.shown_joins(out)
    assert (said["lines"], said["issues"], said["ai_lines"], said["ai_issues"]) == (
        4,
        2,
        2,
        1,
    )
    assert (
        said["words"].startswith("2 lines joined into 1 issue by code")
        and "where the AI judged them the same point" in said["words"]
    )
    from app.aim_review_client_crs import joined_words

    crs = joined_words({"issue_joins": said})
    assert (
        "4 points were the same point" in crs
        and "2 points word for word into 1 row" in crs
        and "2 points the AI judged" in crs
    )
    # code's joins alone: the words exactly as before step 4
    only = J.shown_joins([code])
    assert "ai_lines" not in only and only["words"].startswith(
        "2 lines joined into 1 issue by code"
    )
    assert "AI" not in joined_words({"issue_joins": only})


# ------------------------------------------------------------------ the step: Claude through the app only; otherwise it says so


def _notes(conn, run_id: str = "run-a") -> list[str]:
    row = conn.execute(
        f"SELECT calls_json FROM {S.RUNS} WHERE run_id = ?", (run_id,)
    ).fetchone()
    return [c["code"] for c in json.loads(row[0] or "[]") if c.get("step") == A.STEP]


@pytest.fixture
def stored():
    conn = _db()
    _stored(conn, _three())
    conn.execute(
        f"UPDATE {S.RUNS} SET issue_record_version = ? WHERE run_id = 'run-a'",
        (I.ISSUE_RECORD,),
    )
    return conn


def test_a_run_without_the_record_or_without_a_flagged_pair_makes_no_call_and_says_nothing():
    conn = _db()
    _stored(conn, [_line(1), _line(2, page=2, quote="x y", field="far away")])
    assert (
        A.run_step(conn, "run-a", None, None)["status"] == "skipped"
        and _notes(conn) == []
    )


def test_local_only_and_the_claude_api_join_nothing_and_say_why(stored):
    from app.aim_review.faults import NOT_APPLIED_WORDS

    assert A.run_step(stored, "run-a", None, None, local=True)["why"] == A.LOCAL_WORDS
    assert (
        A.run_step(stored, "run-a", object(), None)["why"] == A.APP_AWAY
    )  # the Claude API's model: no paid call for this step
    assert _notes(stored) == [
        f"{A.STEP} not applied: {A.LOCAL_WORDS}",
        f"{A.STEP} not applied: {A.APP_AWAY}",
    ]
    assert "by_ai" not in I.joins(stored, "run-a")
    words = NOT_APPLIED_WORDS[A.STEP].format(why=A.APP_AWAY)
    assert words.startswith("Repeats not grouped: the Claude app was not connected")


def test_an_app_that_is_away_joins_nothing_and_says_the_app_was_not_connected(
    stored, tmp_path, monkeypatch
):
    from app import aim_review_view
    from app.aim_review import host_model
    from app.config import settings

    monkeypatch.setattr(
        aim_review_view,
        "build",
        lambda conn, run, scope=None: {"points": [_point(n) for n in (1, 2, 3, 4)]},
    )
    monkeypatch.setattr(host_model, "gate_refusal", lambda carries: None)
    for switched_on in (
        False,
        True,
    ):  # the lane switched off meanwhile, then on with no app asking for work
        monkeypatch.setattr(settings, "aim_mcp_host_enabled", switched_on)
        app = host_model.HostModel(root=tmp_path / "q", timeout=1)
        got = A.run_step(stored, "run-a", app, None)
        assert got == {"status": "not grouped", "why": A.APP_AWAY}, got
    assert _notes(stored)[-1] == f"{A.STEP} not applied: {A.APP_AWAY}"
    assert not list((tmp_path / "q").rglob("*.json"))  # nothing was written for the app
    assert "by_ai" not in I.joins(stored, "run-a")


def test_the_way_back_switch_off_makes_no_call(stored, monkeypatch):
    monkeypatch.setattr("app.config.settings.aim_ai_same_issue_enabled", False)
    assert (
        A.run_step(stored, "run-a", None, None, local=True) == {"status": "skipped"}
        and _notes(stored) == []
    )


def test_the_request_names_books_by_an_opaque_label_only():
    offered = {
        "L1": _line(1, book_document_id="doc-secret-book"),
        "L2": _line(2, book_document_id="doc-other-book"),
    }
    text = A.prompt(offered, [("P1", "L1", "L2", "books")])
    assert (
        "doc-secret-book" not in text
        and '"rule_book": "B1"' in text
        and '"rule_book": "B2"' in text
    )
    assert A.WHY["books"] in text
