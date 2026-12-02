"""DATASHEET NUMBERS COMPARED BY CODE WHERE THE RULE HAS A LIMIT (owner fault, 2 Dec 2026: "203 points, 0 compared by code").

"Pass, compared by code" / "Fail, compared by code" only when code holds a VERIFIED paper value and a VERIFIED rule limit in
compatible units; everything else stays a Question. Invented datasheet rows and invented rules only; no model, no network."""

from __future__ import annotations

import pytest

from app import aim_review_store as ST
from app.aim_review import code_numbers as CN
from app.aim_review import steps as S
from app.aim_review import verify as V
from app.aim_review.paper import Paper

PAGE = (
    "Invented relief valve sheet\n"
    "Set pressure (barg) : 12\n"
    "Inlet nozzle size :     40      mm\n"
    "External design temperature :          149               °C\n"
    "Orifice diameter : 2.5 mm\n"
    "Body rating 300 class RF\n"
    "Allowed pressure 10-16 barg\n"
    "Noise level : TBA\n"
)
PAPER = Paper(paper_id="doc_inv_ds", pages={1: PAGE})


def _item(rule: str, **over) -> dict:
    return {"id": "C001", "book": "B1", "book_id": "b1", "clause": "5.1", "source": S.HELD, "topic": "invented topic",
            "what_to_check": "invented check", "rule_quote": rule, "applies_when": "always", "paper_fields": [],
            "paper_pages": [1], "kind": "limit", **over}  # fmt: skip


def _decide(rule: str, quote: str, numbers=None, label="Question", **over) -> dict:
    j = {"id": "C001", "label": label, "field": "invented", "page": 1, "quote": quote, "comment": "Please confirm.",
         **({"numbers": numbers} if numbers else {}), **over}  # fmt: skip
    line = S._decide(_item(rule), j, PAPER, {}, "")
    line["shown"] = ST.shown_label(
        line["label"],
        line.get("code_compare"),
        line.get("deferred"),
        line.get("code") or "",
    )
    return line


BY_CODE = (ST.PASS_BY_CODE, ST.FAIL_BY_CODE)


# ---------------------------------------------------------------------------------------------------- units


def test_code_reads_and_compares_when_the_judge_gave_no_numbers():
    got = _decide(
        "The set pressure shall not exceed 10 barg.", "Set pressure (barg) : 12"
    )
    assert got["shown"] == ST.FAIL_BY_CODE and CN.NOTE in got["code"]
    got = _decide(
        "The set pressure shall not exceed 15 barg.", "Set pressure (barg) : 12"
    )
    assert got["shown"] == ST.PASS_BY_CODE


def test_two_units_of_one_quantity_are_converted_by_the_apps_unit_code():
    # 12 barg is 174 psig: over a 150 psig limit, within a 200 psig one
    assert (
        _decide(
            "The set pressure shall not exceed 150 psig.", "Set pressure (barg) : 12"
        )["shown"]
        == ST.FAIL_BY_CODE
    )
    assert (
        _decide(
            "The set pressure shall not exceed 200 psig.", "Set pressure (barg) : 12"
        )["shown"]
        == ST.PASS_BY_CODE
    )
    got = _decide(
        "The minimum orifice diameter shall be 3 mm.", "Orifice diameter : 2.5 mm"
    )
    assert got["shown"] == ST.FAIL_BY_CODE
    got = _decide(
        "The minimum orifice diameter shall be 0.08 in.", "Orifice diameter : 2.5 mm"
    )
    assert got["shown"] == ST.PASS_BY_CODE  # 2.5 mm >= 2.03 mm


def test_mismatched_units_are_refused():
    got = _decide(
        "The set pressure shall not exceed 20 mm.", "Set pressure (barg) : 12"
    )
    assert got["shown"] not in BY_CODE  # a length is never compared with a pressure


# ---------------------------------------------------------------------------------------------------- rule wording


@pytest.mark.parametrize(
    ("rule", "op"),
    [
        ("The minimum orifice diameter shall be 3.2 mm.", ">="),
        ("7.1.2.3 The maximum C.A. shall be 3.2 mm.", "<="),
        ("The invented unit shall be limited to a rating of 225 kW.", "<="),
        ("Minimum wall thickness must be 6 mm.", ">="),
    ],
)
def test_a_requirement_headed_by_a_limit_word_gives_its_operator(rule, op):
    figure = V.value_in(rule.split()[-2], rule.split()[-1].rstrip("."), rule)
    assert CN.with_requirement_op(rule, figure)["op"] == op


@pytest.mark.parametrize(
    "rule",
    [
        "For set pressures below 50 psig, the manufacturer must be consulted.",  # a condition, not a requirement
        "The valve shall be 3 mm thick and 5 mm wide.",  # no limit word heads the subject
        "The minimum of the two values shall be stated; 3 mm or 5 mm.",  # the figure is not the complement of "shall be"
        "Minimum flange rating shall be Class 150.",  # a bare number: no unit the unit code reads
    ],
)
def test_no_operator_is_read_from_other_wording(rule):
    from app import numparse

    nums = numparse.find_numbers(rule)
    figure = V.quoted_value(nums[-1].value, rule) if nums else None
    got = CN.with_requirement_op(rule, figure)
    assert not got or not got.get("op")


def test_not_less_than_and_a_range_and_a_bound():
    assert (
        _decide(
            "The set pressure shall be not less than 10 barg.",
            "Set pressure (barg) : 12",
        )["shown"]
        == ST.PASS_BY_CODE
    )
    # a paper RANGE: code never reads one end itself; with the judge's numbers it is decided only when both ends give one answer
    rng = "Allowed pressure 10-16 barg"
    assert (
        _decide("The allowed pressure shall not exceed 20 barg.", rng)["shown"]
        not in BY_CODE
    )
    nums = {
        "paper_value": "16",
        "paper_unit": "barg",
        "operator": "<=",
        "rule_value": "20",
        "rule_unit": "barg",
    }
    assert (
        _decide("The allowed pressure shall not exceed 20 barg.", rng, nums)["shown"]
        == ST.PASS_BY_CODE
    )
    nums = {**nums, "rule_value": "12"}
    assert (
        _decide("The allowed pressure shall not exceed 12 barg.", rng, nums)["shown"]
        not in BY_CODE
    )
    # a rule that states two limits: code never chooses one
    two = _decide(
        "The set pressure shall be at least 5 barg and at most 20 barg.",
        "Set pressure (barg) : 12",
    )
    assert two["shown"] not in BY_CODE


# ---------------------------------------------------------------------------------------------------- table cells


def test_the_value_printed_right_after_a_quoted_label_is_read_as_its_cell():
    got = _decide(
        "The external design temperature shall not exceed 120 °C.",
        "External design temperature :",
    )
    assert got["shown"] == ST.FAIL_BY_CODE
    assert (
        got["quote"] == "External design temperature : 149 °C"
        and CN.BESIDE in got["code"]
    )
    assert (
        V.find_page(got["quote"], PAPER.pages) == 1
    )  # the stored quote is the page's own text


def test_no_cell_is_read_when_something_else_stands_between_or_the_judge_named_another_value():
    pages = {
        1: "Design pressure (see note 3) 12 barg\nFlow : 25 m3/h  Speed 1450 rpm\n"
    }
    assert (
        CN.beside_label("Design pressure", pages) == ""
    )  # words between the label and the figure
    assert (
        CN.beside_label("Flow :", pages, "30") == ""
    )  # the judge named another figure
    assert CN.beside_label("Flow :", pages, "25") == "Flow : 25 m3/h"
    assert (
        CN.beside_label("Flow : 25 m3/h", pages) == ""
    )  # the quote already holds its value


def test_a_value_left_open_and_an_unverified_quote_are_never_compared():
    assert (
        _decide("Noise shall not exceed 85 dBA.", "Noise level : TBA")["shown"]
        not in BY_CODE
    )
    unfound = _decide(
        "The set pressure shall not exceed 10 barg.", "Set pressure (barg) : 99"
    )
    assert unfound["shown"] not in BY_CODE and unfound["quote"] == ""


def test_a_judgment_that_the_item_does_not_apply_is_never_compared():
    got = _decide(
        "The set pressure shall not exceed 10 barg.",
        "Set pressure (barg) : 12",
        label="Does not apply",
    )
    assert got["shown"] not in BY_CODE


def test_the_way_back_switch_compares_as_before(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "aim_code_reads_numbers_enabled", False)
    assert (
        _decide(
            "The set pressure shall not exceed 10 barg.", "Set pressure (barg) : 12"
        )["shown"]
        not in BY_CODE
    )
    got = _decide(
        "The external design temperature shall not exceed 120 °C.",
        "External design temperature :",
    )
    assert (
        got["quote"] == "External design temperature :" and got["shown"] not in BY_CODE
    )
    assert (
        CN.with_requirement_op is not None
    )  # the reader stays; only its use is switched
