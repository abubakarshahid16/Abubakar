"""CRS Round 2 compares by code ONLY against a limit code itself read from a rule's verified words (`aim_review.round2.code_limit`):
the earlier comment's line must carry code's own comparison (`code_compare`: read from "verified quotes", a pass or a fail, code's
operator and limit), never the judge's numbers alone (a limit the AI read or computed). Otherwise the new value is shown as the AI's
reading and the status is the AI's, to be checked. Invented papers, numbers and words only; no model, nothing sent."""

from __future__ import annotations

import pytest

from app import aim_round2_store as S
from app.aim_review import round2 as step
from app.aim_review.paper import Paper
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
    """Code's own comparison as `code_numbers.decide_quoted` stores it: the limit read from the rule's verified words."""
    base = {"result": "fail", "why": "10 bar >= 15 bar: false", "paper": [10.0, "bar"], "rule": [15.0, "bar"],
            "read_from": "verified quotes", "op": ">="}  # fmt: skip
    return {**base, **over}


def _line(cmp=None, item_id: str = "C1", code_note: str = "") -> dict:
    return {
        "item_id": item_id,
        "code_compare": cmp,
        "numbers": JUDGE,
        "code_note": code_note,
    }


def _row(numbers) -> dict:
    return {"n": 1, "field": "Design pressure", "numbers": numbers}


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
    assert step.code_limit([_line(_cmp())]) == {
        "op": ">=",
        "value": "15",
        "unit": "bar",
    }
    assert step.code_limit([_line(_cmp(result="pass", rule=[0.75, "barg"], op="<="))]) == {
        "op": "<=", "value": "0.75", "unit": "barg"}  # fmt: skip
    # two lines of one comment with the same limit: one limit
    assert step.code_limit([_line(_cmp()), _line(_cmp(paper=[11.0, "bar"]))]) == {
        "op": ">=",
        "value": "15",
        "unit": "bar",
    }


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
    assert step.code_limit([]) is None


# ------------------------------------------------------------------ the status round 2 gives


def test_a_code_verified_limit_gives_a_code_verdict_with_codes_own_limit(on):
    numbers = {**JUDGE, "code_limit": {"op": ">=", "value": "15", "unit": "bar"}}
    text = "Design pressure: 16 bar"
    got = step.decide(_row(numbers), _closed("16", "bar", text), _paper(text))
    # code's 15 bar decides, never the judge's 22 bar (which would have failed it)
    assert (
        got["status"] == S.CLOSED_CODE and "16 bar >= 15 bar: true" in got["compared"]
    )
    text = "Design pressure: 12 bar"
    got = step.decide(_row(numbers), _closed("12", "bar", text), _paper(text))
    assert got["status"] == S.OPEN_CODE and "12 bar >= 15 bar: false" in got["compared"]


@pytest.mark.parametrize(
    "numbers",
    [JUDGE, {**JUDGE, "code_limit": None}, {**JUDGE, "code_limit": {"op": ">="}}],
)
def test_a_judge_only_limit_never_gives_a_code_verdict(on, numbers):
    text = "Design pressure: 16 bar"
    got = step.decide(_row(numbers), _closed("16", "bar", text), _paper(text))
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
    limit = {"code_limit": {"op": "<=", "value": "10", "unit": "barg"}}
    text = "Design pressure: 140 psig"  # 140 psig is about 9.65 barg
    got = step.decide(_row(limit), _closed("140", "psig", text), _paper(text))
    assert (
        got["status"] == S.CLOSED_CODE
        and "140 psig <= 10 barg: true" in got["compared"]
    )
    # gauge against absolute: decided by the unit code only when every atmospheric pressure gives the same answer (as before)
    text = "Design pressure: 9 bara"
    got = step.decide(_row(limit), _closed("9", "bara", text), _paper(text))
    assert got["status"] == S.CLOSED_CODE and "gauge and absolute" in got["compared"]
    text = "Design pressure: 10.5 bara"  # the answer depends on the site's atmospheric pressure: never by code
    got = step.decide(_row(limit), _closed("10.5", "bara", text), _paper(text))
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
    got = step.decide(_row({**JUDGE, "code_limit": {"op": ">=", "value": "15", "unit": "bar"}}), _closed("16", "bar", text),
                      _paper(text))  # fmt: skip
    assert got["status"] == S.OPEN_CODE
