"""CRS Round 2 compares by code ONLY against a limit code itself read from a rule's verified words (`aim_review.round2.code_limit`):
the earlier comment's line must carry code's own comparison (`code_compare`: read from "verified quotes", a pass or a fail, code's
operator and limit), never the judge's numbers alone (a limit the AI read or computed). Otherwise the new value is shown as the AI's
reading and the status is the AI's, to be checked. Invented papers, numbers and words only; no model, nothing sent."""

from __future__ import annotations

import pytest

from app import aim_round2_store as S
from app.aim_review import round2 as step
from app.aim_review.paper import Paper
from app.aim_review.rule_form import PLAIN_FORM
from app.config import settings

#: The judge's numbers of an earlier comment: an AI-computed limit (an invented 110 % of a pressure it picked).
JUDGE = {
    "paper_value": "10",
    "paper_unit": "bar",
    "operator": ">=",
    "rule_value": "22",
    "rule_unit": "bar",
}


def _cmp(**over) -> dict:
    """Code's own comparison as `rule_form.decide_plain` stores it: the limit read from the rule's verified words, decided under
    both whitelists (`plain`, review of #2176 seventh round) with the rule's subject names beside it (eighth round)."""
    base = {"result": "fail", "why": "10 bar >= 15 bar: false", "paper": [10.0, "bar"], "rule": [15.0, "bar"],
            "read_from": "verified quotes", "op": ">=", "plain": PLAIN_FORM, "names": ["design pressure"]}  # fmt: skip
    return {**base, **over}


def _line(cmp=None, item_id: str = "C1", code_note: str = "") -> dict:
    return {
        "item_id": item_id,
        "code_compare": cmp,
        "numbers": JUDGE,
        "code_note": code_note,
    }


def _row(numbers, code_limit=None) -> dict:
    """A Round 2 row: the judge's numbers and, in its own column, code's limit (`aim_round2_store.rows`)."""
    return {
        "n": 1,
        "field": "Design pressure",
        "numbers": numbers,
        "code_limit": code_limit,
    }


CODE_15 = {"op": ">=", "value": "15", "unit": "bar", "names": ["design pressure"]}


def _closed(value: str, unit: str, text: str) -> dict:
    return {
        "status": "closed",
        "page": 1,
        "quote": text,
        "new_value": value,
        "new_unit": unit,
    }


def _paper(text: str) -> Paper:
    return Paper(paper_id="doc_inv_new", pages={1: text + "\n"})


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", True)


# ------------------------------------------------------------------ which earlier line carries a limit code read


def test_a_code_verified_limit_is_taken_from_codes_own_comparison():
    assert step.code_limit([_line(_cmp())]) == CODE_15
    assert step.code_limit([_line(_cmp(result="pass", rule=[0.75, "barg"], op="<="))]) == {
        "op": "<=", "value": "0.75", "unit": "barg", "names": ["design pressure"]}  # fmt: skip
    # two lines of one comment with the same limit: one limit
    assert step.code_limit([_line(_cmp()), _line(_cmp(paper=[11.0, "bar"]))]) == CODE_15


@pytest.mark.parametrize(
    "cmp",
    [
        None,  # the judge's numbers only
        _cmp(result="cannot"),
        _cmp(result="calculated"),
        _cmp(result="differs"),
        _cmp(
            read_from="verified paper quotes"
        ),  # the AI chose which paper value is the limit
        _cmp(read_from="verified paper quotes, the reference value chosen by the AI"),
        _cmp(read_from=""),
        {k: v for k, v in _cmp().items() if k != "read_from"},
        {k: v for k, v in _cmp().items() if k != "op"},
        {k: v for k, v in _cmp().items() if k != "rule"},
        _cmp(op="~"),
        _cmp(rule=["15", "bar"]),
        _cmp(rule=[True, "bar"]),
        _cmp(rule=[15.0]),
        _cmp(rule=[float("nan"), "bar"]),
        # a limit code computed from ANOTHER value of the earlier revision (relative or formula): the new revision may change it
        _cmp(relative={"kind": "share", "reference": "invented reference"}),
        # a verdict stored before the whitelists of #2176 (no mark), or under another version of them: never reused
        {k: v for k, v in _cmp().items() if k != "plain"},
        _cmp(plain=0),
        _cmp(plain="1"),
        # the seventh and eighth rounds' marks: their row whitelists leaked (#2176 eighth and ninth rounds)
        _cmp(plain=1),
        _cmp(plain=2),
        # the ninth and tenth rounds' marks: a second value of the quantity on the paper was not refused (#2176 tenth, eleventh)
        _cmp(plain=3),
        _cmp(plain=4),
        # no subject names stored beside the mark: round 2 could not tie a new row to the rule
        {k: v for k, v in _cmp().items() if k != "names"},
        _cmp(names=[]),
        _cmp(names=[""]),
        _cmp(names="design pressure"),
        _cmp(names=[7]),
        # reviewer B's probe: a stored Fail, no mark
        {
            "read_from": "verified quotes",
            "result": "fail",
            "op": ">",
            "rule": [22, "barg"],
        },
        _cmp(result="cannot"),  # X13
        "not a dict",
    ],
)
def test_no_limit_unless_code_read_it_from_the_rules_verified_words(cmp):
    assert step.code_limit([_line(cmp)]) is None


def test_a_formula_line_is_never_a_round2_limit():
    assert step.code_limit([_line(_cmp(), item_id="F-INV-1")]) is None
    assert (
        step.code_limit(
            [_line(_cmp(), code_note="formula check INV-1: code compared both values")]
        )
        is None
    )


def test_a_comment_whose_lines_differ_or_not_all_verified_has_no_limit():
    assert step.code_limit([_line(_cmp()), _line(None)]) is None
    assert step.code_limit([_line(_cmp()), _line(_cmp(rule=[16.0, "bar"]))]) is None
    assert step.code_limit([_line(_cmp()), _line(_cmp(op=">"))]) is None
    assert step.code_limit([_line(_cmp()), _line(_cmp(names=["set pressure"]))]) is None
    assert step.code_limit([]) is None


# ------------------------------------------------------------------ the status round 2 gives


def test_a_code_verified_limit_gives_a_code_verdict_with_codes_own_limit(on):
    text = "Design pressure: 16 bar"
    got = step.decide(_row(JUDGE, CODE_15), _closed("16", "bar", text), _paper(text))
    # code's 15 bar decides, never the judge's 22 bar (which would have failed it)
    assert (
        got["status"] == S.CLOSED_CODE and "16 bar >= 15 bar: true" in got["compared"]
    )
    text = "Design pressure: 12 bar"
    got = step.decide(_row(JUDGE, CODE_15), _closed("12", "bar", text), _paper(text))
    assert got["status"] == S.OPEN_CODE and "12 bar >= 15 bar: false" in got["compared"]


@pytest.mark.parametrize(
    "numbers, limit",
    [
        (JUDGE, None),
        (JUDGE, {"op": ">="}),
        # a limit stored before the subject names (#2176 seventh round): never compared by code
        (JUDGE, {"op": ">=", "value": "15", "unit": "bar"}),
        # the judge's own dict carrying the key (reviewer A's probe of #2177): never read as code's limit
        ({**JUDGE, "code_limit": {"op": "<=", "value": "999", "unit": "bar"}}, None),
    ],
)
def test_a_judge_only_limit_never_gives_a_code_verdict(on, numbers, limit):
    text = "Design pressure: 16 bar"
    got = step.decide(_row(numbers, limit), _closed("16", "bar", text), _paper(text))
    assert got["status"] == S.CLOSED_AI and got["compared"] == ""
    # the new value is shown, as the AI's reading, and why code did not compare
    assert (
        step.NEW_VALUE.format(value="16 bar") in got["reason"]
        and step.NOT_CODE_LIMIT in got["reason"]
    )
    assert "by code" not in S.WORDS[got["status"]]


def test_no_new_value_and_no_limit_says_nothing_new(on):
    text = "Casing drain: provided"
    got = step.decide({"n": 1, "field": "Casing drain", "numbers": None}, {"status": "closed", "page": 1, "quote": text,
                      "reason": "now stated"}, _paper(text))  # fmt: skip
    assert got == {
        "n": 1,
        "status": S.CLOSED_AI,
        "page": 1,
        "quote": text,
        "reason": "now stated",
        "compared": "",
    }


def test_units_and_gauge_against_absolute_are_unchanged(on):
    limit = {"op": "<=", "value": "10", "unit": "barg", "names": ["design pressure"]}
    text = "Design pressure: 140 psig"  # 140 psig is about 9.65 barg
    got = step.decide(_row(None, limit), _closed("140", "psig", text), _paper(text))
    assert (
        got["status"] == S.CLOSED_CODE
        and "140 psig <= 10 barg: true" in got["compared"]
    )
    # gauge against absolute: decided by the unit code only when every atmospheric pressure gives the same answer (as before)
    text = "Design pressure: 9 bara"
    got = step.decide(_row(None, limit), _closed("9", "bara", text), _paper(text))
    assert got["status"] == S.CLOSED_CODE and "gauge and absolute" in got["compared"]
    text = "Design pressure: 10.5 bara"  # the answer depends on the site's atmospheric pressure: never by code
    got = step.decide(_row(None, limit), _closed("10.5", "bara", text), _paper(text))
    assert (
        got["status"] == S.CLOSED_AI
        and got["compared"] == ""
        and step.NOT_CODE_LIMIT not in got["reason"]
    )


def test_switch_off_is_main_the_judges_numbers(monkeypatch):
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", False)
    text = "Design pressure: 16 bar"
    got = step.decide(_row(JUDGE), _closed("16", "bar", text), _paper(text))
    assert got["status"] == S.OPEN_CODE and "16 bar >= 22 bar: false" in got["compared"]
    assert (
        step.NOT_CODE_LIMIT not in got["reason"] and "AI's reading" not in got["reason"]
    )
    # and a code limit stored beside them is not read with the switch off
    got = step.decide(_row(JUDGE, CODE_15), _closed("16", "bar", text), _paper(text))
    assert got["status"] == S.OPEN_CODE


def test_the_judges_numbers_lose_code_reserved_keys_at_intake():
    """`steps._decide` drops a key only code writes from the judge's numbers before anything stores or reads them."""
    from app.aim_review import steps

    item = {"id": "I1", "clause": "4.1", "source": "not from a held standard", "topic": "invented", "kind": "value",
            "book_document_id": None, "what_to_check": ""}  # fmt: skip
    forged = {**JUDGE, "code_limit": {"op": "<=", "value": "999", "unit": "bar"}}
    judged = {"label": "Question", "quote": "Design pressure: 16 bar", "page": 1, "field": "Design pressure",
              "comment": "invented", "numbers": forged}  # fmt: skip
    line = steps._decide(item, judged, _paper("Design pressure: 16 bar"), {}, "")
    assert line["numbers"] == JUDGE and "code_limit" in steps.CODE_RESERVED


def test_an_older_round2_table_gets_the_code_limit_field_empty():
    """A rows table made before the code-read limit had its own field gets it on the next start; its older rows read no limit."""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    old = S._SCHEMA[1].replace("        code_limit_json TEXT,\n", "")
    assert "code_limit_json" not in old
    conn.execute(S._SCHEMA[0])
    conn.execute(old)
    conn.execute(
        f"INSERT INTO {S.ROWS} (run_id, n, status, numbers_json) VALUES ('run_inv_old', 1, 'closed', ?)",
        ('{"operator": ">=", "rule_value": "15", "rule_unit": "bar"}',),
    )
    S.ensure(conn)
    S.ensure(conn)  # twice: no error
    (row,) = S.rows(conn, "run_inv_old")
    assert row["code_limit"] is None and row["numbers"]["rule_value"] == "15"


def test_starting_round_2_on_an_older_rows_table_adds_the_column_and_older_rows_get_the_ai_status(
    on,
):
    """`record` (the start's write) on a rows table made before the code-read limit had its column: the column is added, the older row
    reads no limit, and the status Round 2 gives that row is the AI's (never "by code"); the new run's row stores its limit."""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(S._SCHEMA[0])
    conn.execute(S._SCHEMA[1].replace("        code_limit_json TEXT,\n", ""))
    conn.execute(
        f"INSERT INTO {S.ROWS} (run_id, n, field, status, numbers_json) VALUES ('run_inv_old', 1, 'Design pressure', 'closed', ?)",
        (__import__("json").dumps(JUDGE),),
    )
    block = {
        "earlier_document_id": "doc_inv_1",
        "earlier_run_id": "run_inv_old",
        "how": "invented",
    }
    S.record(
        conn,
        "run_inv_new",
        block,
        [
            {
                "earlier_n": 1,
                "field": "Design pressure",
                "numbers": JUDGE,
                "code_limit": CODE_15,
            }
        ],
        0,
    )
    assert "code_limit_json" in {
        r[1] for r in conn.execute(f"PRAGMA table_info({S.ROWS})")
    }
    (old,) = S.rows(conn, "run_inv_old")
    (new,) = S.rows(conn, "run_inv_new")
    assert old["code_limit"] is None and new["code_limit"] == CODE_15
    text = "Design pressure: 16 bar"
    got = step.decide(old, _closed("16", "bar", text), _paper(text))
    assert got["status"] == S.CLOSED_AI and got["compared"] == ""
    assert (
        step.decide(new, _closed("16", "bar", text), _paper(text))["status"]
        == S.CLOSED_CODE
    )


def test_with_numeric_checks_off_no_comment_carries_a_code_limit_and_the_stored_column_stays_null(
    monkeypatch,
):
    import sqlite3

    from app import aim_review_store, aim_review_view, aim_round2

    view = {"points": [{"n": 1, "compared": "16 bar >= 15 bar: true", "book_document_id": None}],
            "comments": [{"n": 1, "lines": [1], "field": "Design pressure", "title": "t", "comment": "c", "we_ask": "a",
                          "page": 1, "standard": "STD-X", "clause": "1", "severity": "x"}]}  # fmt: skip
    monkeypatch.setattr(aim_review_view, "build", lambda *_a, **_k: view)
    monkeypatch.setattr(aim_review_store, "lines", lambda *_a, **_k: [_line(_cmp())])
    run = {"run_id": "run_inv_old"}
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", True)
    (on_c,), _ = aim_round2.earlier_comments(None, run, None)
    assert (
        on_c["code_limit"] == CODE_15
    )  # the control: the same comment with the switch on
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", False)
    called = []
    monkeypatch.setattr(
        aim_review_store, "lines", lambda *_a, **_k: called.append(1) or [_line(_cmp())]
    )
    comments, _removed = aim_round2.earlier_comments(None, run, None)
    assert [c["code_limit"] for c in comments] == [None] and not called
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    S.record(
        conn,
        "run_inv_new",
        {"earlier_document_id": "d", "earlier_run_id": "r"},
        comments,
        0,
    )
    assert conn.execute(f"SELECT code_limit_json FROM {S.ROWS}").fetchone()[0] is None


# ------------------------------------------------------------------ #2176 eighth round (reviewer B): the new row, same whitelist


TEMP_LIMIT = {"op": "<=", "value": "200", "unit": "°C", "names": ["design temperature"]}


def _temp_row() -> dict:
    return {
        "n": 1,
        "field": "Design temperature",
        "numbers": None,
        "code_limit": TEMP_LIMIT,
    }


@pytest.mark.parametrize(
    "page, quote",
    [
        (
            "Size   4 in\nMinimum design temperature   -46 °C\nOutlet size   3 in",
            "Minimum design temperature   -46 °C",
        ),
        (
            "Size   4 in\nDesign temperature (min)   -46 °C\nOutlet size   3 in",
            "Design temperature (min)   -46 °C",
        ),
        (
            "Size   4 in\nDesign temperature   -46 °C\nminimum (Note 1)\nOutlet size   3 in",
            "Design temperature   -46 °C",
        ),
        (
            "Size   4 in\nDesign temperature   -46 °C\nOutlet size   3 in\nDesign temperature   250 °C",
            "Design temperature   -46 °C",
        ),
        (
            "Size   4 in\nDesign temperature   1,500 °C\nOutlet size   3 in",
            "Design temperature   1,500 °C",
        ),
        (
            "Size   4 in\nDesign temperature   -46 °C\nUpset   250 °C",
            "Design temperature   -46 °C",
        ),
    ],
)
def test_round2_compares_only_a_new_row_the_row_whitelist_reads(on, page, quote):
    """M2 (reviewer B, eighth round): the earlier marked limit is applied to the new revision's value only on its ONE row read by
    round 1's row whitelist against the rule's stored subject names; else the new value as the AI read it, to be checked."""
    value = quote.split("   ")[-1].split()[0]
    got = step.decide(
        _temp_row(),
        _closed(value, "°C", quote),
        Paper(paper_id="doc_inv_new", pages={1: page + "\n"}),
    )
    assert got["status"] == S.CLOSED_AI and got["compared"] == ""
    assert "by code" not in S.WORDS[got["status"]]
    assert step.NEW_VALUE.format(value=f"{value} °C") in got["reason"]


@pytest.mark.parametrize(
    "value, status", [("-46", S.CLOSED_CODE), ("250", S.OPEN_CODE)]
)
def test_round2_compares_a_clean_whitelisted_new_row(on, value, status):
    quote = f"Design temperature   {value} °C"
    page = f"Size   4 in\n{quote}\nOutlet size   3 in\n"
    got = step.decide(
        _temp_row(),
        _closed(value, "°C", quote),
        Paper(paper_id="doc_inv_new", pages={1: page}),
    )
    assert got["status"] == status and f"{value} °C <= 200 °C" in got["compared"]


def test_round2_compares_the_rows_printed_figure_never_the_ais():
    """The AI's value must stand in the quote, but code compares the row's own printed figure."""
    from app.aim_review import page_rows as PR

    assert PR.figure_unit("-46 °C") == ("-46", "°C")
    assert PR.figure_unit("40 mm (Note 2)") == ("40", "mm")
    assert PR.figure_unit("40 to 50 mm") is None


def test_round2_gives_no_code_status_while_a_sibling_row_names_a_qualified_form(on):
    """Reviewer B, tenth round: "Design temp. 180 °C" with "Max. design temp. 250 °C" on the same page: the new value is the AI's
    reading, never Closed by code."""
    quote = "Design temp.   180 °C"
    page = f"Size   4 in\n{quote}\nOutlet size   3 in\nMax. design temp.   250 °C\n"
    got = step.decide(
        _temp_row(),
        _closed("180", "°C", quote),
        Paper(paper_id="doc_inv_new", pages={1: page}),
    )
    assert got["status"] == S.CLOSED_AI and got["compared"] == ""
    clean = f"Size   4 in\n{quote}\nOutlet size   3 in\n"
    got = step.decide(
        _temp_row(),
        _closed("180", "°C", quote),
        Paper(paper_id="doc_inv_new", pages={1: clean}),
    )
    assert got["status"] == S.CLOSED_CODE


@pytest.mark.parametrize(
    "second",
    [
        "Design temperature, maximum   250 °C",
        "Max. temp. (design)   250 °C",
        "Note 2: the maximum design temperature is 250 °C.",
    ],
)
def test_round2_gives_no_code_status_on_a_second_mention(on, second):
    quote = "Design temp.   180 °C"
    page = f"Size   4 in\n{quote}\nOutlet size   3 in\n{second}\n"
    got = step.decide(
        _temp_row(),
        _closed("180", "°C", quote),
        Paper(paper_id="doc_inv_new", pages={1: page}),
    )
    assert got["status"] == S.CLOSED_AI and got["compared"] == ""
    lim = ("<=", "200", "°C", ("design temperature",))
    assert (
        step._whitelisted(
            lim, "180", "°C", quote, Paper(paper_id="doc_inv_new", pages={1: page}), 1
        )
        is None
    )
    other_page = Paper(
        paper_id="doc_inv_new",
        pages={1: f"Size   4 in\n{quote}\nOutlet size   3 in\n", 2: second + "\n"},
    )
    assert step._whitelisted(lim, "180", "°C", quote, other_page, 1) is None
