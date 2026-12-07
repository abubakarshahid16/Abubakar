"""A held rule's limit relative to another value of the paper, read, computed and compared by code (owner, 7 Dec 2026). Also the unit
written before a table value, the same unknown unit words on both sides, and the comparison words the vocabulary misread. Invented
papers, rules and values only; no model, no network, no database."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app import aim_review_store as ST
from app.aim_review import code_numbers as CN
from app.aim_review import figure_words as FW
from app.aim_review import not_compared as NC
from app.aim_review import page_rows as PR
from app.aim_review import relative_limits as RLIM
from app.aim_review import rule_form as RF
from app.aim_review import steps as S
from app.aim_review import verify as V
from app.aim_review.paper import Paper
from app.config import settings

MAWP_RULE = (
    "The set pressure shall not exceed 110 % of the maximum allowable working pressure."
)
MARGIN_RULE = "The set pressure shall be at least 10 % or 100 kPa (15 psi), whichever is greater, above the maximum operating pressure."
TIMES_RULE = "The hydrotest pressure shall be at least 1.3 times the design pressure."
#: An invented sheet in the plain row form code decides on (`page_rows._plain`): row number, ONE label cell, ONE value with its
#: unit (a note reference after it allowed), one row a line. (A two-column sheet is never decided: round 4 of #2176.)
SHEET = (
    "1   Max. allow. working pressure   20 barg\n"
    "2   Set pressure                   300 psig\n"
    "3   Max. operating pressure        15 barg (Note 2)\n"
    "4   Design pressure                12 barg\n"
    "5   Hydrotest pressure             16 barg\n"
)


@pytest.fixture(autouse=True)
def _switch_on(monkeypatch):
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", True, raising=False)


def _item(rule: str, **kw) -> dict:
    it = {
        "id": "C001",
        "book": "B01",
        "clause": "4.1",
        "source": S.HELD,
        "topic": "t",
        "kind": "limit",
        "rule_quote": rule,
    }
    it.update(kw)
    return it


def _judge(
    quote: str, value: str, unit: str, op: str = "<=", page: int = 1, **more
) -> dict:
    nums = {
        "paper_value": value,
        "paper_unit": unit,
        "operator": op,
        "rule_value": "999",
        "rule_unit": unit,
        **more,
    }
    return {"label": "Question", "quote": quote, "page": page, "numbers": nums}


def _decide(rule: str, j: dict, pages: dict[int, str] | None = None) -> dict:
    return S._decide(
        _item(rule), j, Paper(paper_id="doc_r", pages=pages or {1: SHEET}), {}, ""
    )


def _shown(d: dict) -> str:
    return ST.shown_label(d["label"], d["code_compare"], d["deferred"], d["code"])


def _verdict(d: dict) -> bool:
    return _shown(d) in (ST.PASS_BY_CODE, ST.FAIL_BY_CODE)


def _reason(d: dict, rule: str) -> str | None:
    NC.mark([d], {"C001": _item(rule)})
    got = NC.of_note(d["code"])
    return next((k for k, (_, w) in NC.REASONS.items() if got and w == got[1]), None)


def _sheet(set_value: str = "300 psig", mawp: str = "20 barg", extra: str = "") -> str:
    return (
        SHEET.replace("300 psig\n", set_value + "\n").replace(
            "20 barg\n", mawp + "\n", 1
        )
        + extra
    )


# ------------------------------------------------------------------ A: the rule's words


def test_the_three_relative_shapes_are_read_from_the_rule_s_own_words():
    share = RLIM.parse(MAWP_RULE)
    assert (share.kind, share.op, share.percent, share.reference) == (
        "share",
        "<=",
        110.0,
        "maximum allowable working pressure",
    )
    margin = RLIM.parse(MARGIN_RULE)
    assert (margin.kind, margin.op, margin.percent, margin.offset, margin.pick, margin.sign) == (
        "margin", ">=", 10.0, ("100", "kPa"), "greater", 1)  # fmt: skip
    assert margin.reference == "maximum operating pressure"
    times = RLIM.parse(TIMES_RULE)
    assert (times.kind, times.op, times.factor, times.reference) == (
        "times",
        ">=",
        1.3,
        "design pressure",
    )
    assert (
        RLIM.parse("The flange shall be at least 6 mm thick.") is None
    )  # an absolute limit: not this module's


@pytest.mark.parametrize(
    "rule, why",
    [
        (
            "Back pressure should not exceed 10 % of the set pressure at 10 % overpressure.",
            RF.NOT_PLAIN,  # "should": not shall or must
        ),
        (
            "The drop shall not exceed 3 % of the set pressure if the valve is pilot operated.",
            RF.CONDITION,
        ),
        (
            "The set pressure shall not exceed 121 % of the maximum allowable working pressure for the fire case.",
            RF.CONDITION,
        ),
        (
            "The set pressure shall not exceed 110 % of the design pressure of the vessel during start-up.",
            RF.CONDITION,
        ),
        (
            "The set pressure shall not exceed 110 % of the design pressure of the vessel.",
            RF.NOT_PLAIN,  # a qualifier after the reference's name
        ),
        (
            "The set pressure shall not exceed 110 % of the design pressure and 5 % of the test pressure.",
            RF.NOT_PLAIN,
        ),
        ("The set pressure shall not exceed 110 % of it.", RLIM.UNNAMED),
        ("The set pressure shall not exceed 110 % of the stated value.", RLIM.UNNAMED),
        (
            "The setting shall be at least 10 % or 100 kPa above the maximum operating pressure.",
            RLIM.AMBIGUOUS,
        ),
    ],
)
def test_a_condition_an_unnamed_reference_or_an_unchosen_amount_is_never_a_limit(
    rule, why
):
    assert RLIM.parse(rule) == why
    d = _decide(rule, _judge("Set pressure                   300 psig", "300", "psig"))
    assert not _verdict(d) and d["code_compare"] is None


@pytest.mark.parametrize(
    "label, ref, same",
    [
        ("Max. allow. working pressure", "maximum allowable working pressure", True),
        ("MAWP (barg)", "maximum allowable working pressure", True),
        ("Max allowable working pressure :", "MAWP", True),
        ("Max. operating pressure", "maximum operating pressure", True),
        (
            "Operating pressure",
            "maximum operating pressure",
            False,
        ),  # never containment
        ("Minimum design pressure", "design pressure", False),
        (
            "Max. allow. working pressure (cold)",
            "maximum allowable working pressure",
            False,
        ),
        (
            "Design pressure (bara)",
            "design pressure",
            True,
        ),  # the unit in brackets is not part of the name
    ],
)
def test_a_label_names_the_reference_only_when_the_whole_folded_words_are_equal(
    label, ref, same
):
    assert RLIM.names(label, ref) is same


# ------------------------------------------------------------------ A: computed and compared by code


@pytest.mark.parametrize(
    "value, shown", [("300 psig", ST.PASS_BY_CODE), ("330 psig", ST.FAIL_BY_CODE)]
)
def test_a_percentage_of_a_named_paper_value_is_compared_by_code(value, shown):
    # 110 % of 20 barg = 22 barg = 319.1 psig; 330 psig is 22.75 barg
    sheet = _sheet(value)
    d = _decide(
        MAWP_RULE,
        _judge(f"Set pressure                   {value}", value.split()[0], "psig"),
        {1: sheet},
    )
    assert _shown(d) == shown
    assert d["code_compare"]["rule"][0] == pytest.approx(22 * 14.5037738, rel=1e-4)
    assert (
        "110 % of maximum allowable working pressure 20 barg on page 1"
        in d["code_compare"]["why"]
    )
    if shown == ST.FAIL_BY_CODE:  # the sent sentence says how code computed the limit
        assert (
            "319.083 psig (110 % of maximum allowable working pressure 20 barg on page 1)"
            in d["comment"]
        )
    assert d["code_compare"]["relative"]["reference_label_names_it"] is True
    assert NC.reason(d, _item(MAWP_RULE)) is None


@pytest.mark.parametrize(
    "mop, value, shown",
    [
        ("15 barg", "17 barg", ST.PASS_BY_CODE),  # 15 + max(1.5, 1.0) = 16.5
        ("15 barg", "16.2 barg", ST.FAIL_BY_CODE),
        (
            "5 barg",
            "6.2 barg",
            ST.PASS_BY_CODE,
        ),  # 5 + max(0.5, 1.0) = 6: the amount is the greater here
        (
            "5 barg",
            "5.8 barg",
            ST.FAIL_BY_CODE,
        ),  # 10 % alone (5.5) would have passed it
    ],
)
def test_a_margin_takes_the_greater_of_its_percentage_and_amount(mop, value, shown):
    sheet = SHEET.replace("15 barg (Note 2)", f"{mop} (Note 2)").replace(
        "300 psig\n", value + "\n"
    )
    v, u = value.split()
    d = _decide(
        MARGIN_RULE,
        _judge(f"Set pressure                   {value}", v, u, ">="),
        {1: sheet},
    )
    assert _shown(d) == shown


@pytest.mark.parametrize(
    "value, shown", [("16 barg", ST.PASS_BY_CODE), ("15 barg", ST.FAIL_BY_CODE)]
)
def test_a_factor_times_a_named_paper_value_is_compared_by_code(value, shown):
    sheet = SHEET.replace("16 barg", value)
    d = _decide(
        TIMES_RULE,
        _judge(
            f"Hydrotest pressure             {value}", value.split()[0], "barg", ">="
        ),
        {1: sheet},
    )
    assert _shown(d) == shown  # 1.3 x 12 barg = 15.6 barg


def test_the_limit_itself_passes_at_the_boundary_with_no_rounding_flake():
    rule = (
        "The set pressure shall be at least 10 % above the maximum operating pressure."
    )
    sheet = SHEET.replace("15 barg (Note 2)", "10 barg (Note 2)").replace(
        "300 psig\n", "11 barg\n"
    )
    d = _decide(
        rule,
        _judge("Set pressure                   11 barg", "11", "barg", ">="),
        {1: sheet},
    )
    assert (
        _shown(d) == ST.PASS_BY_CODE
    )  # 10 x 1.1 = 11.000000000000002 in floating point
    d2 = _decide(
        MAWP_RULE,
        _judge("Set pressure                   22 barg", "22", "barg"),
        {1: _sheet("22 barg")},
    )
    assert _shown(d2) == ST.PASS_BY_CODE


def test_without_the_judge_s_numbers_code_reads_the_value_only_when_the_label_names_the_rule_s_subject():
    d = _decide(
        MAWP_RULE,
        {
            "label": "Question",
            "quote": "Set pressure                   300 psig",
            "page": 1,
        },
    )
    assert _shown(d) == ST.PASS_BY_CODE
    other = _decide(
        MAWP_RULE,
        {
            "label": "Question",
            "quote": "Hydrotest pressure             16 barg",
            "page": 1,
        },
    )
    assert not _verdict(other) and other["code_compare"] is None


def test_the_judge_s_limit_quote_whose_label_does_not_name_the_reference_is_a_calculation_never_a_verdict():
    sheet = SHEET.replace(
        "Max. allow. working pressure", "Allowable pressure          "
    )
    j = _judge(
        "Set pressure                   300 psig",
        "300",
        "psig",
        limit_quote="Allowable pressure 20 barg",
        limit_page=1,
    )
    d = _decide(MAWP_RULE, j, {1: sheet})
    cmp_ = d["code_compare"]
    assert (
        cmp_["result"] == RLIM.CALCULATED
        and cmp_["tolerance"] is None
        and _shown(d) == "Question"
    )
    assert cmp_["computed"][0] == pytest.approx(22 * 14.5037738, rel=1e-4) and cmp_[
        "stated"
    ] == [300.0, "psig"]
    assert RLIM.TO_BE_CHECKED in cmp_["why"] and "Pass" not in d["label"]
    assert (
        NC.decided_by_code(d) and NC.reason(d, _item(MAWP_RULE)) is None
    )  # counted as a calculation by code


# ------------------------------------------------------------------ A: planted wrong pairings, never a Pass or a Fail


def test_a_reference_row_naming_a_different_quantity_gives_no_verdict():
    sheet = SHEET.replace(
        "Max. allow. working pressure", "Design/Operating pressure   "
    )
    d = _decide(
        MAWP_RULE,
        _judge("Set pressure                   300 psig", "300", "psig"),
        {1: sheet},
    )
    assert not _verdict(d) and _reason(d, MAWP_RULE) == "relative_no_reference"
    j = _judge("Set pressure                   300 psig", "300", "psig", limit_quote="Design pressure                12 barg",
               limit_page=1)  # fmt: skip
    d2 = _decide(MAWP_RULE, j, {1: sheet})
    assert not _verdict(d2) and d2["code_compare"]["result"] == RLIM.CALCULATED


@pytest.mark.parametrize(
    "mawp, set_value",
    [
        ("20 bara", "300 psig"),
        ("20 barg", "300 psia"),
        ("20 bar", "300 psig"),
    ],
)
def test_gauge_against_absolute_or_an_unstated_basis_is_never_joined(mawp, set_value):
    d = _decide(MAWP_RULE, _judge(f"Set pressure                   {set_value}", "300", set_value.split()[1]),
                {1: _sheet(set_value, mawp)})  # fmt: skip
    assert not _verdict(d) and _reason(d, MAWP_RULE) == "units"


def test_a_percentage_of_an_absolute_pressure_is_not_computed():
    d = _decide(
        MAWP_RULE,
        _judge("Set pressure                   300 psia", "300", "psia"),
        {1: _sheet("300 psia", "20 bara")},
    )
    assert not _verdict(d) and "absolute pressure is not computed" in d["code"]


@pytest.mark.parametrize(
    "rule",
    [
        "The set pressure shall not exceed 110 %.",
        "The set pressure shall not exceed 110 % of it.",
    ],
)
def test_a_percentage_of_an_unnamed_value_gives_no_verdict(rule):
    d = _decide(
        rule,
        _judge(
            "Set pressure                   300 psig",
            "300",
            "psig",
            rule_value="110",
            rule_unit="%",
        ),
    )
    assert not _verdict(d)


def test_two_candidate_reference_values_on_the_page_give_no_verdict_even_when_the_judge_points_at_one():
    sheet = SHEET + "6   MAWP                           25 barg\n"
    j = _judge(
        "Set pressure                   300 psig",
        "300",
        "psig",
        limit_quote="Max. allow. working pressure 20 barg",
        limit_page=1,
    )
    d = _decide(MAWP_RULE, j, {1: sheet})
    assert (
        not _verdict(d)
        and d["code_compare"] is None
        and _reason(d, MAWP_RULE) == "relative_several"
    )
    same = (
        SHEET + "6   MAWP                           20 barg\n"
    )  # the same name on two rows, even with one figure: code never chooses a row (`page_rows`, review of #2176 third round)
    d = _decide(MAWP_RULE, j, {1: same})
    assert not _verdict(d) and _reason(d, MAWP_RULE) == "relative_several"


def test_a_reference_on_another_page_is_at_most_a_calculation():
    pages = {1: SHEET.replace("Max. allow. working pressure", "Spare                       "),
             2: "1   Max. allow. working pressure   20 barg\n"}  # fmt: skip
    d = _decide(
        MAWP_RULE,
        _judge("Set pressure                   300 psig", "300", "psig"),
        pages,
    )
    assert not _verdict(d) and _reason(d, MAWP_RULE) == "relative_no_reference"
    j = _judge("Set pressure                   300 psig", "300", "psig", limit_quote="Max. allow. working pressure   20 barg",
               limit_page=2)  # fmt: skip
    d2 = _decide(MAWP_RULE, j, pages)
    assert not _verdict(d2) and d2["code_compare"]["result"] == RLIM.CALCULATED


def test_the_paper_value_that_is_the_reference_row_itself_is_not_compared():
    j = _judge("Max. allow. working pressure   20 barg", "20", "barg")
    d = _decide(MAWP_RULE, j)
    assert not _verdict(d) and _reason(d, MAWP_RULE) == "relative_same_value"


def test_a_converted_value_within_the_conversion_band_of_the_limit_is_not_decided():
    # 110 % of 20 barg = 22 barg = 319.08 psig; 319 psig is 0.03 % below it after converting units
    d = _decide(
        MAWP_RULE,
        _judge("Set pressure                   319 psig", "319", "psig"),
        {1: _sheet("319 psig")},
    )
    assert not _verdict(d) and "conversion band" in d["code"]


@pytest.mark.parametrize(
    "design, unit, verdict",
    [
        ("90", "degC", ST.PASS_BY_CODE),
        ("80", "degC", ST.FAIL_BY_CODE),
        ("190", "degF", None),
    ],
)
def test_a_temperature_margin_is_computed_only_in_one_unit_and_never_as_a_percentage(
    design, unit, verdict
):
    rule = "The design temperature shall be at least 25 degC above the operating temperature."
    page = f"1   Operating temperature   60 degC\n2   Design temperature   {design} {unit}\n"
    d = _decide(
        rule,
        _judge(f"Design temperature   {design} {unit}", design, unit, ">="),
        {1: page},
    )
    assert (_shown(d) if _verdict(d) else None) == verdict
    pct = (
        "The design temperature shall be at least 10 % above the operating temperature."
    )
    assert not _verdict(
        _decide(
            pct,
            _judge(f"Design temperature   {design} {unit}", design, unit, ">="),
            {1: page},
        )
    )


# ------------------------------------------------------------------ B: units


@pytest.mark.parametrize(
    "value, shown", [("10", ST.PASS_BY_CODE), ("21", ST.FAIL_BY_CODE)]
)
def test_a_table_cell_whose_unit_comes_before_its_number_is_compared(value, shown):
    rule = "The overpressure shall not exceed 10 %."
    page = f"15   Overpressure   %   {value}\n"
    j = {"label": "Question", "quote": f"Overpressure   %   {value}", "page": 1,
         "numbers": {"paper_value": value, "paper_unit": "%", "operator": "<=", "rule_value": "10", "rule_unit": "%"}}  # fmt: skip
    assert _shown(_decide(rule, j, {1: page})) == shown
    # round 4 of #2176: a rule sentence not in the plain form, or a two-column line, is never a code verdict
    loose = "Liquid service valves shall reach full rated capacity at 10 % or less overpressure."
    two = f"15   Over pressure %              {value}                          56   Weather hood\n"
    j2 = {**j, "quote": f"Over pressure % {value}"}
    assert not _verdict(_decide(loose, j2, {1: two})) and not _verdict(
        _decide(rule, j2, {1: two})
    )


def test_a_unit_after_another_figure_is_never_read_as_the_next_number_s_unit():
    assert V.quoted_value(9, "Max. pressure 41.5 barg 9")["unit"] == ""
    assert V.quoted_value(40, "Flow m3/h 40")["unit"] == "m3/h"
    assert (
        V.quoted_value(5, "Length m 5")["unit"] == ""
    )  # a one-letter word is not read as a label's unit


@pytest.mark.parametrize(
    "quote, compared",
    [
        ("Review period: 15 working days", ST.PASS_BY_CODE),
        ("Review period: 8 working days", ST.FAIL_BY_CODE),
        (
            "Review period: 15 working hours",
            None,
        ),  # same first word, another unit: never joined
        (
            "Review period: 15 working weeks",
            None,
        ),  # a calendar unit the unit code does not know: never joined either
        ("Review period: 15 days", None),  # calendar days are not working days
        (
            "Review within ten (10) working days of receipt",
            None,
        ),  # "within" is a bound: both sides of the limit
    ],
)
def test_the_same_unit_words_on_both_sides_are_compared_and_nothing_else(
    quote, compared
):
    rule = "A minimum of 10 working days shall be allowed for the review."
    value = next(
        w for w in quote.replace("(", " ").replace(")", " ").split() if w.isdigit()
    )
    got = CN.compare_quoted(
        V.quoted_value(value, quote), V.quoted_value("10", rule), rule
    )
    said = {"pass": ST.PASS_BY_CODE, "fail": ST.FAIL_BY_CODE}.get(got["result"])
    assert (
        said == compared
    )  # code's comparison of the same unit words, and nothing else
    j = {"label": "Question", "quote": quote, "page": 1,
         "numbers": {"paper_value": value, "paper_unit": "", "operator": ">=", "rule_value": "10", "rule_unit": ""}}  # fmt: skip
    d = _decide(rule, j, {1: quote + "\n"})
    # round 4 of #2176: the rule's words are not the plain form ("A minimum of ... shall be allowed"), so never a code verdict
    assert not _verdict(d)


def test_an_unknown_unit_word_the_same_on_both_sides_is_compared():
    rule = "The warranty shall be a minimum of 12 months."
    got = CN.compare_quoted(
        V.quoted_value("18", "Warranty: 18 months"), V.quoted_value("12", rule), rule
    )
    assert got["result"] == "pass"
    plain = "The warranty shall be at least 12 months."
    j = {"label": "Question", "quote": "Warranty: 18 months", "page": 1,
         "numbers": {"paper_value": "18", "paper_unit": "", "operator": ">=", "rule_value": "12", "rule_unit": ""}}  # fmt: skip
    assert _shown(_decide(plain, j, {1: "Warranty: 18 months\n"})) == ST.PASS_BY_CODE
    # "shall be a minimum of" is not on the closed list of comparison words: a calculation, never a code verdict
    assert not _verdict(_decide(rule, j, {1: "Warranty: 18 months\n"}))


# ------------------------------------------------------------------ C: comparison words


@pytest.mark.parametrize(
    "rule, value, shown",
    [
        (
            "The pressure shall be equal to or less than 10 barg.",
            "10",
            ST.PASS_BY_CODE,
        ),  # was read as strictly less
        (
            "The pressure shall be equal to or greater than 10 barg.",
            "10",
            ST.PASS_BY_CODE,
        ),
        ("The pressure shall not be lower than 10 barg.", "9", ST.FAIL_BY_CODE),
        ("The pressure shall not be higher than 10 barg.", "9", ST.PASS_BY_CODE),
        ("The pressure shall not be below 10 barg.", "12", ST.PASS_BY_CODE),
        ("The pressure shall not be above 10 barg.", "12", ST.FAIL_BY_CODE),
        # words not on the closed list (`rule_form._PHRASES`): never a code verdict (round 4 of #2176)
        ("The pressure shall not go above 10 barg.", "12", None),
    ],
)
def test_comparison_words_the_vocabulary_misread_are_read(rule, value, shown):
    j = {"label": "Question", "quote": f"Pressure: {value} barg", "page": 1,
         "numbers": {"paper_value": value, "paper_unit": "barg", "operator": "<=", "rule_value": "10", "rule_unit": "barg"}}  # fmt: skip
    d = _decide(rule, j, {1: f"Pressure: {value} barg\n"})
    assert (_shown(d) if _verdict(d) else None) == shown


# ------------------------------------------------------------------ the way back


def test_with_the_switch_off_everything_is_as_before(monkeypatch):
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", False)
    d = _decide(
        MAWP_RULE, _judge("Set pressure                   300 psig", "300", "psig")
    )
    assert (
        d["label"] == "Question"
        and d["code_compare"] is None
        and "relative" not in d["code"]
    )
    assert "the rule value is not in the rule's verified words" in d["code"]
    assert _decide(MAWP_RULE, {"label": "Question", "quote": "Set pressure                   300 psig", "page": 1})[
        "code_compare"] is None  # fmt: skip
    assert V.quoted_value(10, "Over pressure % 10")["unit"] == ""
    assert (
        V.quoted_value(10, "The pressure shall be equal to or less than 10 barg.")["op"]
        == "<"
    )
    assert V.quoted_value(10, "within ten (10) working days")["word"] == ""
    assert FW.extra_op("shall not be lower than ") is None


# ------------------------------------------------------------------ the report script's two questions


def test_the_report_counts_a_note_reference_as_no_value_and_a_document_number_as_no_limit():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import aim_held_rule_report as H

    assert not H.paper_value("By Contractor (Note 2)", False) and not H.paper_value(
        "Sheet 5 of 6 Rev. 1", False
    )
    assert H.paper_value("Design allowance for pressure part : 3.2 mm", False)
    assert not H.paper_value("Set pressure 300 psig", True)  # left open
    assert not H.rule_figure(
        "Relief valves shall comply with ABC-1234 and Form 175-3419."
    )
    assert H.rule_figure(MAWP_RULE) and H.rule_figure(
        "The minimum rating shall be Class 150."
    )


@pytest.mark.parametrize(
    "row, verdict",
    [
        (
            "1   MAWP   barg   20\n",
            True,
        ),  # a unit column between the label and the value
        ("1   MAWP (barg)   20\n", True),  # the label prints the unit
        (
            "1   MAWP   20 barg   25 barg\n",
            False,
        ),  # two values in one row: never chosen
        ("1   MAWP   By Vendor\n", False),  # a named row left open
        (
            "1   MAWP   By Vendor\n3   MAWP   20 barg\n",
            False,
        ),  # ... and no verdict from another named row either
    ],
)
def test_reference_rows_in_other_form_layouts(row, verdict):
    page = row + "2   Set pressure   300 psig\n"
    d = _decide(MAWP_RULE, _judge("Set pressure   300 psig", "300", "psig"), {1: page})
    assert _verdict(d) is verdict


# ------------------------------------------------------------------ reviewer A's planted pairings on #2176


def _page(*rows: str) -> dict[int, str]:
    return {1: "\n".join(rows) + "\n"}


@pytest.mark.parametrize(
    "rule, rows, quote, value, limit_quote",
    [
        (
            TIMES_RULE,
            ("Minimum design pressure   5 barg", "Hydrotest pressure   6 barg"),
            "Hydrotest pressure   6 barg",
            "6",
            "design pressure   5 barg",
        ),
        (
            "The set pressure shall be at least 10 % above the operating pressure.",
            ("Maximum operating pressure   10 barg", "Set pressure   10.5 barg"),
            "Set pressure   10.5 barg",
            "10.5",
            "operating pressure   10 barg",
        ),
    ],
)
def test_a_limit_quote_that_cuts_a_longer_label_short_is_read_by_the_page_s_own_row(
    rule, rows, quote, value, limit_quote
):
    j = _judge(quote, value, "barg", ">=", limit_quote=limit_quote, limit_page=1)
    d = _decide(rule, j, _page(*rows))
    cmp_ = d["code_compare"]
    assert not _verdict(d) and cmp_["result"] == RLIM.CALCULATED
    assert cmp_["relative"]["reference_label_names_it"] is False
    assert f"({rows[0].split('   ')[0]})" in cmp_["relative"]["formula"]


@pytest.mark.parametrize(
    "rule, paper_row, value",
    [
        # "at least 10 % below": the value must be <= 9 barg (the words bound the margin's size)
        ("The operating pressure shall be at least 10 % below the set pressure.", "Operating pressure   9.5 barg", "9.5"),
        ("The operating pressure shall be at least 10 % below the set pressure.", "Operating pressure   8 barg", "8"),
        # "not more than 7 % below": the value must be >= 9.3 barg
        ("The reseating pressure shall be not more than 7 % below the set pressure.", "Reseating pressure   9.5 barg", "9.5"),
        # "not lower than 7 % below": the words bound the value, >= 9.3 barg
        ("The reseating pressure shall not be lower than 7 % below the set pressure.", "Reseating pressure   9.5 barg", "9.5"),
        ("The reseating pressure shall be not less than 0.5 bar below the set pressure.", "Reseating pressure   9.8 barg", "9.8"),
    ],
)  # fmt: skip
def test_a_margin_below_another_value_is_never_decided(rule, paper_row, value):
    assert RLIM.parse(rule) == RLIM.BELOW
    for op in ("<=", ">="):
        j = _judge(paper_row, value, "barg", op)
        d = _decide(rule, j, _page("Set pressure   10 barg", paper_row))
        assert not _verdict(d) and d["code_compare"] is None
        assert NC.reason(d, _item(rule)) == "relative_below"


@pytest.mark.parametrize(
    "rule, value, shown",
    [
        # the words before the amount bound the value and the margin's size the same way above: >= 11 barg
        ("The set pressure shall be at least 10 % above the operating pressure.", "11.5", ST.PASS_BY_CODE),
        ("The set pressure shall be at least 10 % above the operating pressure.", "10.5", ST.FAIL_BY_CODE),
        ("The set pressure shall not be lower than 10 % above the operating pressure.", "10.5", ST.FAIL_BY_CODE),
        # <= 11 barg
        ("The set pressure shall be not more than 10 % above the operating pressure.", "10.5", ST.PASS_BY_CODE),
        ("The set pressure shall be not more than 10 % above the operating pressure.", "11.5", ST.FAIL_BY_CODE),
        ("The set pressure shall not exceed 10 % above the operating pressure.", "11.5", ST.FAIL_BY_CODE),
    ],
)  # fmt: skip
def test_a_margin_above_is_compared_the_way_its_words_bound_it(rule, value, shown):
    row = f"Set pressure   {value} barg"
    for op in (
        "<=",
        ">=",
    ):  # the judge's operator is not used: the rule's words decide it
        d = _decide(
            rule,
            _judge(row, value, "barg", op),
            _page("Operating pressure   10 barg", row),
        )
        assert _shown(d) == shown


@pytest.mark.parametrize(
    "rows",
    [
        (
            "Minimum   Design pressure   5 barg",
            "Hydrotest pressure   6 barg",
        ),  # a label split over two cells
        (
            "Minimum   Design pressure 5 barg",
            "Hydrotest pressure   6 barg",
        ),  # ... the second one holding the figure
        (
            "Minimum",
            "design pressure   5 barg",
            "Hydrotest pressure   6 barg",
        ),  # a label wrapped onto the next line
    ],
)
def test_a_label_that_may_be_the_end_of_a_longer_name_is_not_read(rows):
    j = _judge("Hydrotest pressure   6 barg", "6", "barg", ">=")
    d = _decide(TIMES_RULE, j, _page(*rows))
    assert not _verdict(d)
    assert RLIM.on_page(_page(*rows), 1, "design pressure")[0] == []


def test_a_label_after_a_row_number_a_value_or_a_note_is_still_read():
    page = _page(
        "1   Set pressure   10 barg (Note 2)",
        "2   Design pressure   12 barg",
        "3   Hydrotest pressure   16 barg",
    )
    got, unread = RLIM.on_page(page, 1, "design pressure")
    assert [(f.value, f.unit) for f in got] == [("12", "barg")] and unread == 0
    d = _decide(
        TIMES_RULE, _judge("3   Hydrotest pressure   16 barg", "16", "barg", ">="), page
    )
    assert _shown(d) == ST.PASS_BY_CODE  # 1.3 x 12 = 15.6 barg
    # round 4 of #2176: the same rows two to a line are never read (a line holds ONE row in the plain form)
    two = _page(
        "1   Set pressure   10 barg (Note 2)   2   Design pressure   12 barg",
        "3   Hydrotest pressure   16 barg",
    )
    assert RLIM.on_page(two, 1, "design pressure") == ([], 1)
    assert not _verdict(
        _decide(
            TIMES_RULE,
            _judge("3   Hydrotest pressure   16 barg", "16", "barg", ">="),
            two,
        )
    )


# ------------------------------------------------------------------ the reviewer's must-fix on #2176: a label wrapped onto a line of its own

OVER_OP_RULE = "The set pressure shall be at least 10 % above the operating pressure."


@pytest.mark.parametrize(
    "rule, rows, quote, value, reference",
    [
        # "Maximum" / "Operating pressure" is the maximum operating pressure, not the operating pressure (10.5 < 11 would Fail)
        (OVER_OP_RULE, ("Maximum", "Operating pressure   10 barg", "Set pressure   10.5 barg"),
         "Set pressure   10.5 barg", "10.5", "operating pressure"),
        # "Minimum" / "Design pressure" is the minimum design pressure (6 < 6.5 would Fail)
        (TIMES_RULE, ("Minimum", "Design pressure   5 barg", "Hydrotest pressure   6 barg"),
         "Hydrotest pressure   6 barg", "6", "design pressure"),
        # a three-line wrap
        (TIMES_RULE, ("Minimum", "Allowable", "Design pressure   5 barg", "Hydrotest pressure   6 barg"),
         "Hydrotest pressure   6 barg", "6", "design pressure"),
        # a heading line with a trailing colon
        (TIMES_RULE, ("Upset case:", "Design pressure   5 barg", "Hydrotest pressure   6 barg"),
         "Hydrotest pressure   6 barg", "6", "design pressure"),
        # the start of the label on a numbered line, its end on an unnumbered one
        (OVER_OP_RULE, ("3   Maximum", "Operating pressure   10 barg", "4   Set pressure   10.5 barg"),
         "4   Set pressure   10.5 barg", "10.5", "operating pressure"),
        # a word line holding a figure with no unit ("Stage 2" / "Operating pressure")
        (OVER_OP_RULE, ("Stage 2", "Operating pressure   10 barg", "Set pressure   10.5 barg"),
         "Set pressure   10.5 barg", "10.5", "operating pressure"),
        # the label in a second column of an unnumbered row
        (OVER_OP_RULE, ("Maximum", "Set pressure   10.5 barg   Operating pressure   10 barg"),
         "Set pressure   10.5 barg", "10.5", "operating pressure"),
    ],
)  # fmt: skip
def test_a_label_under_a_line_of_words_only_is_never_decided_by_code(
    rule, rows, quote, value, reference
):
    page = _page(*rows)
    assert RLIM.on_page(page, 1, reference)[0] == []
    for limit_quote in (
        None,
        next(
            r
            for r in rows
            if r.split("   ")[-1].endswith("barg") and reference in r.casefold()
        ),
    ):
        more = {"limit_quote": limit_quote, "limit_page": 1} if limit_quote else {}
        d = _decide(rule, _judge(quote, value, "barg", ">=", **more), page)
        assert not _verdict(d)
        assert d["code_compare"] is None or d["code_compare"]["result"] not in (
            "pass",
            "fail",
        )
    assert (
        RLIM.code_read(
            _item(rule), None, quote, [], Paper(paper_id="doc_r", pages=page), False, 1
        )
        is None
    )


@pytest.mark.parametrize(
    "rows, shown",
    [
        # numbered rows prove a start only when the line above holds a value with a unit (round 4 of #2176)
        (("1   Maximum", "4   Operating pressure   10 barg", "5   Set pressure   11.5 barg"), None),
        (("1   Size   4 in", "4   Operating pressure   10 barg", "5   Set pressure   11.5 barg"), ST.PASS_BY_CODE),
        (("Relief data", "Set pressure   10.5 barg   Operating pressure   10 barg"), None),  # (the case above: not read)
        (("Set pressure   11.5 barg", "Operating pressure   10 barg"), ST.PASS_BY_CODE),  # under a row holding a value
        (("Design   Operating", "Operating pressure   10 barg", "Set pressure   10.5 barg"), None),  # under words: not read
    ],
)  # fmt: skip
def test_a_label_under_a_value_row_or_in_a_numbered_table_is_still_read(rows, shown):
    quote = next(r for r in rows if "Set pressure" in r)
    if "   Operating" in quote:
        quote = quote.split("   Operating")[0]
    value = quote.split()[-2]
    d = _decide(OVER_OP_RULE, _judge(quote, value, "barg", ">="), _page(*rows))
    assert (_shown(d) if shown else _verdict(d)) == (shown or False)


# ------------------------------------------------------------------ the judge's limit quote: the page's one row that holds the whole quote


def test_a_limit_quote_held_by_two_page_rows_is_not_read_from_either():
    # (N3) two rows hold the quote's figure with different labels: code does not pick one
    page = _page(
        "Minimum design pressure   5 barg",
        "Normal design pressure   5 barg",
        "Hydrotest pressure   7 barg",
    )
    nums = {"limit_quote": "design pressure   5 barg", "limit_page": 1}
    assert RLIM.from_limit_quote(nums, page, "design pressure") is None
    rule = "The hydrotest pressure shall be at least 1.3 times the maximum design pressure."
    d = _decide(
        rule, _judge("Hydrotest pressure   7 barg", "7", "barg", ">=", **nums), page
    )
    assert d["code_compare"] is None and _reason(d, rule) == "relative_no_reference"


def test_a_limit_quote_is_read_only_from_a_row_whose_own_line_holds_the_whole_quote():
    # (N7) the quote starts on the line above ("... Maximum" / "Design pressure 5 barg"): that row is not the quote's row
    page = _page(
        "Set pressure   10 barg   Maximum",
        "Design pressure   5 barg",
        "Hydrotest pressure   7 barg",
    )
    nums = {"limit_quote": "Maximum Design pressure 5 barg", "limit_page": 1}
    assert V.find_page(nums["limit_quote"], page, 1) == 1  # the quote is on the page
    assert RLIM.from_limit_quote(nums, page, "maximum design pressure") is None
    rule = "The hydrotest pressure shall be at least 1.3 times the maximum design pressure."
    d = _decide(
        rule, _judge("Hydrotest pressure   7 barg", "7", "barg", ">=", **nums), page
    )
    assert d["code_compare"] is None and _reason(d, rule) == "relative_no_reference"


# ------------------------------------------------------------------ #2176 third round: one reading of a page's rows (`page_rows`)

ABSOLUTE_RULE = "The set pressure shall not exceed 22 barg."


def _no_numbers(rule: str, quote: str, page: dict[int, str]) -> dict:
    """The judge gave no numbers: code reads them itself (`code_numbers.decided`, `relative_limits.code_read`)."""
    return S._decide(
        _item(rule),
        {"label": "Question", "quote": quote, "page": 1},
        Paper(paper_id="doc_r", pages=page),
        {},
        "",
    )


@pytest.mark.parametrize(
    "rule, rows, quote, value",
    [
        # (1) the start of the label ends the multi-cell line above
        (TIMES_RULE, ("Set pressure   10 barg   Maximum", "Design pressure   5 barg", "Hydrotest pressure   6 barg"),
         "Hydrotest pressure   6 barg", "6"),
        (TIMES_RULE, ("1   Set pressure   10 barg   41   Maximum", "Design pressure   5 barg", "2   Hydrotest pressure   6 barg"),
         "2   Hydrotest pressure   6 barg", "6"),
        (TIMES_RULE, ("1   Set pressure   10 barg   41   Maximum", "                    Design pressure   5 barg",
                      "2   Hydrotest pressure   6 barg"), "2   Hydrotest pressure   6 barg", "6"),
        # (2) the row number on the continuation line only
        (OVER_OP_RULE, ("     Maximum", "5    Operating pressure   10 barg", "6    Set pressure   10.5 barg"),
         "6    Set pressure   10.5 barg", "10.5"),
        (OVER_OP_RULE, ("Maximum", "4   Operating pressure   10 barg", "5   Set pressure   10.5 barg"),
         "5   Set pressure   10.5 barg", "10.5"),
        # a lowercase continuation under a multi-cell line
        (OVER_OP_RULE, ("Set pressure   10.5 barg   Maximum", "operating pressure   10 barg"), "Set pressure   10.5 barg", "10.5"),
        # a blank line between the two halves
        (OVER_OP_RULE, ("Maximum", "", "Operating pressure   10 barg", "Set pressure   10.5 barg"), "Set pressure   10.5 barg", "10.5"),
    ],
)  # fmt: skip
def test_a_reference_label_whose_start_is_not_proven_is_never_decided(
    rule, rows, quote, value
):
    page = _page(*rows)
    reference = RLIM.parse(rule).reference
    assert RLIM.on_page(page, 1, reference)[0] == []
    for limit_quote in (
        None,
        next(r for r in rows if reference in r.casefold()).strip(),
    ):
        more = {"limit_quote": limit_quote, "limit_page": 1} if limit_quote else {}
        d = _decide(rule, _judge(quote, value, "barg", ">=", **more), page)
        assert not _verdict(d)
        assert d["code_compare"] is None or d["code_compare"]["result"] not in (
            "pass",
            "fail",
        )


@pytest.mark.parametrize(
    "rule, rows, quote",
    [
        # (3) the relative path: the paper value's label is the page row's whole label, compared exactly
        (MAWP_RULE, ("MAWP   20 barg", "Set pressure tolerance   3 barg"), "Set pressure tolerance   3 barg"),
        (MAWP_RULE, ("MAWP   20 barg", "Cold differential test set pressure   23 barg"),
         "Cold differential test set pressure   23 barg"),
        (MAWP_RULE, ("MAWP   20 barg", "Cold differential", "Set pressure   23 barg"), "Set pressure   23 barg"),
        (MAWP_RULE, ("MAWP   20 barg", "Cold differential   Set pressure   23 barg"), "Set pressure   23 barg"),
        # (4) the absolute path (live on main before this change): the same faults
        (ABSOLUTE_RULE, ("Set pressure tolerance   3 barg",), "Set pressure tolerance   3 barg"),
        (ABSOLUTE_RULE, ("Cold differential test set pressure   23 barg",), "Cold differential test set pressure   23 barg"),
        (ABSOLUTE_RULE, ("MAWP   20 barg", "Cold differential", "Set pressure   23 barg"), "Set pressure   23 barg"),
        (ABSOLUTE_RULE, ("MAWP   20 barg", "Cold differential   Set pressure   23 barg"), "Set pressure   23 barg"),
        (ABSOLUTE_RULE, ("Set pressure   10 barg   Maximum", "Set pressure   23 barg"), "Set pressure   23 barg"),
        # the same label on two rows of the page
        (ABSOLUTE_RULE, ("Set pressure   23 barg", "Set pressure   12 barg"), "Set pressure   23 barg"),
    ],
)  # fmt: skip
def test_code_reads_a_paper_value_only_from_its_page_row_named_exactly(
    rule, rows, quote
):
    d = _no_numbers(rule, quote, _page(*rows))
    assert not _verdict(d)
    assert d["code_compare"] is None or d["code_compare"]["result"] not in (
        "pass",
        "fail",
    )


@pytest.mark.parametrize(
    "rule, rows, quote, shown",
    [
        # a well-formed value-row table: each row under a row holding a value, the first one first on its page
        (ABSOLUTE_RULE, ("MAWP   20 barg", "Set pressure   23 barg"), "Set pressure   23 barg", ST.FAIL_BY_CODE),
        (ABSOLUTE_RULE, ("Set pressure   21 barg", "MAWP   20 barg"), "Set pressure   21 barg", ST.PASS_BY_CODE),
        (MAWP_RULE, ("MAWP   20 barg", "Set pressure   23 barg"), "Set pressure   23 barg", ST.FAIL_BY_CODE),
        (ABSOLUTE_RULE, ("MAWP   20 barg", "Set pressure (barg) :   21"), "Set pressure (barg) :   21", ST.PASS_BY_CODE),
        # a well-formed numbered table: every row carries its own number
        (ABSOLUTE_RULE, ("1   Size   4 in", "2   Set pressure   23 barg", "3   MAWP   20 barg"), "2   Set pressure   23 barg",
         ST.FAIL_BY_CODE),
        (MAWP_RULE, ("1   Size   4 in", "2   MAWP   20 barg", "3   Set pressure   21 barg"), "3   Set pressure   21 barg",
         ST.PASS_BY_CODE),
        # ... but a numbered words-only line above proves nothing (round 4 of #2176)
        (ABSOLUTE_RULE, ("1   Service", "2   Set pressure   23 barg", "3   MAWP   20 barg"), "2   Set pressure   23 barg",
         None),
    ],
)  # fmt: skip
def test_a_well_formed_table_is_still_decided_by_code(rule, rows, quote, shown):
    d = _no_numbers(rule, quote, _page(*rows))
    assert (_shown(d) if shown else _verdict(d)) == (shown or False)


def test_the_page_row_reading_itself():
    from app.aim_review import page_rows as PR

    got = {
        (r.label, r.value, r.proven)
        for r in PR.rows(
            "Minimum   Design pressure   5 barg\nMAWP   barg   20\n", first=True
        )
    }
    # a label of two word cells is not the plain form; and the line holding it proves nothing for the row below
    assert got == {
        ("Minimum Design pressure", "5 barg", False),
        ("MAWP", "20 barg", False),
    }
    # a word cell before a value cell that holds its own label words: two label parts, not the plain form
    split = PR.rows("Minimum   Design pressure 5 barg\nBody   Alloy X 7\n", first=True)
    assert [(r.label, r.proven) for r in split] == [
        ("Minimum Design pressure", False),
        ("Body Alloy X", False),
    ]
    assert PR.fold("Max. oper. press. (barg) :") == "maximum operating pressure"
    # round 4 of #2176: "Op." may be opening or operating, never expanded; "(min)" is a limit word, never a unit (minutes)
    assert PR.fold("Op. press.") != "operating pressure"
    assert PR.fold("Design temperature (min)") != PR.fold("Design temperature")
    assert PR.fold("Design pressure (g)") != PR.fold("Design pressure")
    assert PR.fold("Set pressure tolerance") != PR.fold("Set pressure")
    # sixth round of #2176: the subject's name is the WHOLE subject, its limit word kept (never "orifice diameter" alone)
    assert RF.read(
        "The maximum operating pressure shall not exceed 10 barg."
    ).names == {"maximum operating pressure"}


# ------------------------------------------------------------------ #2176 fourth round: a line proves the next row's start only when simple


@pytest.mark.parametrize(
    "rule, rows, quote, value",
    [
        # E1: the left half's label wraps ("Maximum") while the right half ends the line in a value
        (OVER_OP_RULE, ("Line size   4 in", "Maximum                 Design temp   200 degC", "Operating pressure   10 barg",
                        "Set pressure   10.5 barg"), "Set pressure   10.5 barg", "10.5"),
        # E1b: the wrapped label closed by the other half's row number
        (OVER_OP_RULE, ("4   Line size   4 in   44   Cap   Bolted", "5   Maximum   45   Design temp   200 degC",
                        "    Operating pressure   10 barg", "6   Set pressure   10.5 barg"), "6   Set pressure   10.5 barg", "10.5"),
        # E1c / E1d: the absolute path (code reads the numbers itself)
        (ABSOLUTE_RULE, ("Size   4 in", "Cold differential test   Rating   300 lb", "Set pressure   23 barg"),
         "Set pressure   23 barg", None),
        (ABSOLUTE_RULE, ("Size   4 in", "Cold differential test      Inlet size   4 in", "Set pressure   23 barg"),
         "Set pressure   23 barg", None),
        # a label with no value closed by a note reference on the line above
        (ABSOLUTE_RULE, ("Size   4 in", "Cold differential   (Note 2)   Inlet size   4 in", "Set pressure   23 barg"),
         "Set pressure   23 barg", None),
    ],
)  # fmt: skip
def test_a_line_above_that_is_not_simple_proves_no_row_start(rule, rows, quote, value):
    page = _page(*rows)
    if value is None:
        d = _no_numbers(rule, quote, page)
    else:
        d = _decide(rule, _judge(quote, value, "barg", ">="), page)
    assert not _verdict(d)
    assert d["code_compare"] is None or d["code_compare"]["result"] not in (
        "pass",
        "fail",
    )


@pytest.mark.parametrize(
    "above, shown",
    [
        # the line above ends in an unnumbered words cell: a numbered row that is not first on its line may continue it
        ("1   Set pressure   10 barg   Maximum", None),
        # ... closed by its own row number: still a row on a two-column line, never the plain form (round 4 of #2176)
        ("1   Set pressure   10 barg   41   Maximum", None),
    ],
)
def test_a_numbered_row_not_first_on_its_line_needs_no_open_words_above(above, shown):
    page = _page(
        above, "2   Hydrotest pressure   6 barg   42   Design pressure   5 barg"
    )
    j = _judge("2   Hydrotest pressure   6 barg", "6", "barg", ">=")
    d = _decide(TIMES_RULE, j, page)
    assert (_shown(d) if shown else _verdict(d)) == (
        shown or False
    )  # 6 < 1.3 x 5 = 6.5 barg


@pytest.mark.parametrize(
    "rows",
    [
        (
            "Line size   4 in   Design temp   200 degC",
            "Set pressure   23 barg",
        ),  # two simple rows on the line above
        (
            "Set pressure (barg) :   23",
            "MAWP   barg   20",
        ),  # a label with its unit in brackets; a unit cell
        (
            "MAWP   20 barg   (Note 2)",
            "Set pressure   23 barg",
        ),  # a note after the value
    ],
)
def test_a_line_of_simple_complete_rows_still_proves_the_next_row(rows):
    page = _page("Size   4 in", *rows)
    quote = next(r for r in rows if r.startswith("Set pressure"))
    assert _shown(_no_numbers(ABSOLUTE_RULE, quote, page)) == ST.FAIL_BY_CODE


# ------------------------------------------------------------------ #2176 fifth round: BOTH WHITELISTS (rule sentence and page row)
#: Code decides only when the rule sentence (`rule_form`) AND the page row (`page_rows._plain`) each match a strict, small form;
#: everything else is "calculation by code, pairing by AI, to be checked" (a missed verdict is WEAK, a wrong one WRONG).

CLEAN = (
    "Size   4 in",
    "MAWP   20 barg",
    "Set pressure   {v} barg",
    "Outlet size   3 in",
)
REL_RULE = "The set pressure shall not exceed 110 % of the MAWP."


def _clean(v: str = "23") -> dict[int, str]:
    return _page(*(r.format(v=v) for r in CLEAN))


def _j(rule: str, quote: str, v: str, op: str = "<=") -> dict:
    """The judge's numbers: the rule's own figure for an absolute limit, none for a relative one (`_judge`)."""
    figure = RF.absolute(RF.read(rule)) or (None, None)
    return _judge(
        quote, v, "barg", op, **({"rule_value": figure[0]} if figure[0] else {})
    )


@pytest.mark.parametrize("rule", [ABSOLUTE_RULE, REL_RULE])
@pytest.mark.parametrize("v, shown", [("23", ST.FAIL_BY_CODE), ("21", ST.PASS_BY_CODE)])
def test_a_plain_rule_against_a_plain_row_is_still_decided_on_both_paths(
    rule, v, shown
):
    quote = f"Set pressure   {v} barg"
    assert (
        _shown(_decide(rule, _j(rule, quote, v), _clean(v))) == shown
    )  # the judge's numbers
    assert (
        _shown(_no_numbers(rule, quote, _clean(v))) == shown
    )  # code reads the numbers itself


@pytest.mark.parametrize(
    "rule, why",
    [
        # M2: a negation before the modal turns the sentence round
        (
            "Under no circumstances shall the set pressure be greater than 22 barg.",
            RF.NOT_PLAIN,
        ),
        (
            "Under no circumstances shall the set pressure be greater than 110 % of the MAWP.",
            RF.NOT_PLAIN,
        ),
        (
            "The set pressure need not exceed 22 barg.",
            RF.NOT_PLAIN,
        ),  # permission, not a limit
        ("No set pressure shall exceed 22 barg.", RF.NOT_PLAIN),
        (
            "The set pressure shall never exceed 22 barg.",
            RF.NOT_PLAIN,
        ),  # not on the closed list
        # nor is this (">=" read as "<=" would be a wrong verdict)
        ("The set pressure shall be a minimum of 22 barg.", RF.NOT_PLAIN),
        ("The set pressure shall go above 22 barg.", RF.NOT_PLAIN),
        # a relative limit whose reference is followed by more words
        ("The set pressure shall not exceed 110 % of the MAWP (cold).", RF.NOT_PLAIN),
        (
            "The set pressure shall not exceed 110 % of the MAWP, as marked.",
            RF.NOT_PLAIN,
        ),
        # M5: a condition with no condition word, or a leading phrase
        (
            "For cyclic service, the set pressure shall not exceed 22 barg.",
            RF.CONDITION,
        ),
        (
            "In sour service the set pressure shall not exceed 110 % of the MAWP.",
            RF.CONDITION,
        ),
        ("Normally, the set pressure shall not exceed 22 barg.", RF.NOT_PLAIN),
        ("The set pressure of the spare valve shall not exceed 22 barg.", RF.NOT_PLAIN),
        # the limit is not exactly one figure and its unit, then the sentence's end
        ("The set pressure shall not exceed 22 barg at the inlet.", RF.NOT_PLAIN),
        (
            "The set pressure shall not exceed 22 barg or 110 % of the MAWP.",
            RF.NOT_PLAIN,
        ),
        (
            "The set pressure shall not exceed 22 barg; the test pressure shall be 30 barg.",
            RF.NOT_PLAIN,
        ),
        (
            "The set pressure shall not exceed 22 barg. The reseat pressure may be lower.",
            RF.NOT_PLAIN,
        ),
    ],
)
def test_a_rule_sentence_outside_the_plain_form_is_never_a_code_verdict(rule, why):
    assert RF.read(rule) == why or (
        why == RF.NOT_PLAIN and RF.absolute(RF.read(rule)) is None
    )
    for v in ("23", "21"):
        quote = f"Set pressure   {v} barg"
        for d in (
            _decide(rule, _j(rule, quote, v), _clean(v)),
            _no_numbers(rule, quote, _clean(v)),
        ):
            assert not _verdict(d)
            assert d["code_compare"] is None or d["code_compare"]["result"] not in (
                "pass",
                "fail",
            )


@pytest.mark.parametrize(
    "rule",
    [
        "The set pressure shall not exceed 22 barg. This applies only when the valve is new.",
        "The set pressure shall not exceed 110 % of the MAWP. Except for the fire case.",
    ],
)
def test_only_a_condition_word_stops_the_verdict(rule):
    """The rest of the sentence is the plain form: only the condition word (in a note after a full stop) stops code (B's S6)."""
    assert RF.read(rule) == RF.CONDITION
    for v in ("23", "21"):
        quote = f"Set pressure   {v} barg"
        assert not _verdict(_decide(rule, _j(rule, quote, v), _clean(v)))
        assert not _verdict(_no_numbers(rule, quote, _clean(v)))
    plain = rule.split(". ")[0] + "."
    assert (
        _shown(_decide(plain, _j(plain, "Set pressure   23 barg", "23"), _clean("23")))
        == ST.FAIL_BY_CODE
    )


def test_the_rule_figure_code_read_must_be_the_plain_form_s_own():
    """`whitelist_blocked` with the rule figure code read: another figure (the bracketed second unit) or another comparison than the
    form's own is not decided."""
    page = Paper(paper_id="doc_r", pages=_clean("23"))
    q = "Set pressure   23 barg"
    assert (
        RF.whitelist_blocked(
            ABSOLUTE_RULE, q, page, 1, {"value": "22", "unit": "barg", "op": "<="}
        )
        is None
    )
    assert (
        RF.whitelist_blocked(
            ABSOLUTE_RULE, q, page, 1, {"value": "22", "unit": "barg", "op": ">="}
        )
        == RF.NOT_PLAIN
    )
    assert (
        RF.whitelist_blocked(
            ABSOLUTE_RULE, q, page, 1, {"value": "30", "unit": "barg", "op": "<="}
        )
        == RF.NOT_PLAIN
    )


def test_the_rule_sentence_whitelist_itself():
    # sixth round of #2176: "shall be <figure>" is never the plain form, a limit word opening the name is part of the name
    assert (
        RF.read("7.2.1 The minimum design metal temperature shall be -29 °C (-20 °F).")
        == RF.NOT_PLAIN
    )
    got = RF.read(
        "7.2.1 The minimum design metal temperature shall not be higher than -29 °C (-20 °F)."
    )
    assert isinstance(got, RF.Form) and got.op == "<="
    assert got.names == {"minimum design metal temperature"}
    assert (
        RF.absolute(got) is None
    )  # code's unit code cannot check that -20 °F is -29 °C: no limit code may decide on
    # the limit's own conversion in brackets must agree (S2 of reviewer B): "10 barg (200 psig)" states two limits
    assert RF.absolute(
        RF.read("The set pressure shall not exceed 10 barg (145 psig).")
    ) == ("10", "barg")
    assert (
        RF.absolute(RF.read("The set pressure shall not exceed 10 barg (200 psig)."))
        is None
    )
    assert (
        RF.absolute(RF.read("The set pressure shall not exceed 10 barg (11 bara)."))
        is None
    )
    got = RF.read("The maximum operating pressure shall not exceed 10 barg.")
    assert got.names == {
        "maximum operating pressure"
    }  # the comparison words give the op: the limit word stays in the name
    assert (
        RF.read("The test pressure shall be at least 1.3 times the design pressure.").op
        == ">="
    )
    assert (
        RF.read("The set pressure must be not greater than 22 barg. See Table 3.").op
        == "<="
    )  # a pointer to a table
    assert RF.read("The set pressure shall exceed 22 barg.").op == ">"


# M1 / S1: a "(min)" bracket is a limit word, never a unit (minutes), and the sign before the figure is kept
MIN_ROW = (
    "Size   4 in",
    "Design temperature (min)   -46 °C",
    "Max. design temperature   250 °C",
)


def test_a_min_bracket_is_never_dropped_as_a_unit_and_the_sign_is_kept():
    from app import claims

    assert [
        m.raw_value
        for m in claims.extract_measurements("Design temperature (min)   -46 °C")
    ] == ["-46"]
    assert V.quoted_value("-46", "Design temperature (min)   -46 °C")["value"] == "-46"
    assert not claims.extract_measurements(
        "Design temperature (5)   -46 °C"
    )  # sign unknown: never read as +46
    rule = "The design temperature shall not exceed 200 °C."
    q = "Design temperature (min)   -46 °C"
    assert not _verdict(_no_numbers(rule, q, _page(*MIN_ROW)))
    assert not _verdict(_decide(rule, _judge(q, "-46", "°C"), _page(*MIN_ROW)))
    # the sign kept on a plain row: -46 is BELOW a minimum of -29, a Fail (read as +46 it would have been a Pass)
    low = "The minimum design temperature shall be not lower than -29 °C."
    page = _page(
        "Size   4 in", "Minimum design temperature   -46 °C", "Outlet size   3 in"
    )
    assert (
        _shown(_no_numbers(low, "Minimum design temperature   -46 °C", page))
        == ST.FAIL_BY_CODE
    )


@pytest.mark.parametrize(
    "rows, quote",
    [
        # M3: the label goes on below the row ("(minimum)", "cold differential" on the next line)
        (("Size   4 in", "Set pressure   23 barg", "(cold differential)", "Outlet size   3 in"), "Set pressure   23 barg"),
        (("Size   4 in", "Set pressure   23 barg", "cold differential", "Outlet size   3 in"), "Set pressure   23 barg"),
        # M4: a qualifier cell or a second value after the value on the line
        (("Size   4 in", "Set pressure   23 barg   (cold)", "Outlet size   3 in"), "Set pressure   23 barg"),
        (("Size   4 in", "Set pressure   23 barg   approx", "Outlet size   3 in"), "Set pressure   23 barg"),
        (("Size   4 in", "Set pressure   23 barg   21 barg", "Outlet size   3 in"), "Set pressure   23 barg"),
        (("Size   4 in", "Set pressure   23 barg   Tube side   21 barg", "Outlet size   3 in"), "Set pressure   23 barg"),
        (("Size   4 in", "Set pressure   23 barg at the inlet", "Outlet size   3 in"), "Set pressure   23 barg"),
        # a label of two word cells, a bracket that is not the value's unit
        (("Size   4 in", "Set pressure   Cold   23 barg", "Outlet size   3 in"), "Set pressure   Cold   23 barg"),
        (("Size   4 in", "Set pressure (g)   23 barg", "Outlet size   3 in"), "Set pressure (g)   23 barg"),
        (("Size   4 in", "Set pressure (mm)   23", "Outlet size   3 in"), "Set pressure (mm)   23"),
        (("Size   4 in", "Set pressure (mm)   23 barg", "Outlet size   3 in"), "Set pressure (mm)   23 barg"),
        # S4: two numbered lines with a words-only numbered line between
        (("1   Size   4 in", "2   Cold differential", "3   Set pressure   23 barg", "4   Outlet size   3 in"),
         "3   Set pressure   23 barg"),
    ],
)  # fmt: skip
def test_a_page_row_outside_the_plain_form_is_never_a_code_verdict(rows, quote):
    page = _page(*rows)
    assert not _verdict(_no_numbers(ABSOLUTE_RULE, quote, page))
    assert not _verdict(_decide(ABSOLUTE_RULE, _j(ABSOLUTE_RULE, quote, "23"), page))


@pytest.mark.parametrize(
    "rows",
    [
        (
            "Size   4 in",
            "MAWP   20 barg",
            "(minimum)",
            "Set pressure   23 barg",
        ),  # M3 on the reference row
        (
            "Size   4 in",
            "MAWP   20 barg   (shell)   25 barg   (tube)",
            "Set pressure   23 barg",
        ),  # M4: two values
        (
            "Size   4 in",
            "MAWP   20 barg   cold",
            "Set pressure   23 barg",
        ),  # M4: a qualifier after the value
        (
            "1   Size   4 in",
            "2   Minimum",
            "3   MAWP   20 barg",
            "4   Set pressure   23 barg",
        ),  # S4
        (
            "Size   4 in",
            "Op. press.   20 barg",
            "Set pressure   23 barg",
        ),  # S5: "Op." is never "operating"
    ],
)
def test_a_reference_row_outside_the_plain_form_is_never_read(rows):
    rule = (
        REL_RULE
        if "Op." not in rows[1]
        else "The set pressure shall not exceed 110 % of the operating pressure."
    )
    d = _decide(rule, _judge("Set pressure   23 barg", "23", "barg"), _page(*rows))
    assert not _verdict(d)


def test_a_label_over_a_page_break_is_never_read():
    """S3: a page's first line may go on from the page before, and a page's last row may go on onto the next page."""
    times = "The hydrotest pressure shall be at least 1.3 times the design pressure."
    pages = {
        1: "Size   4 in\nMinimum\n",
        2: "Design pressure   2 barg\nHydrotest pressure   3 barg\n",
    }
    j = {**_judge("Hydrotest pressure   3 barg", "3", "barg", ">="), "page": 2}
    assert not _verdict(
        S._decide(_item(times), j, Paper(paper_id="doc_r", pages=pages), {}, "")
    )
    over = {
        1: "Size   4 in\nSet pressure   23 barg\n",
        2: "(cold differential)\nOutlet size   3 in\n",
    }
    j = {**_j(ABSOLUTE_RULE, "Set pressure   23 barg", "23"), "page": 1}
    assert not _verdict(
        S._decide(_item(ABSOLUTE_RULE), j, Paper(paper_id="doc_r", pages=over), {}, "")
    )
    # the paper's FIRST page: its first line is proven
    first = {1: "Set pressure   23 barg\nOutlet size   3 in\n", 2: "Size   4 in\n"}
    assert (
        _shown(
            S._decide(
                _item(ABSOLUTE_RULE), j, Paper(paper_id="doc_r", pages=first), {}, ""
            )
        )
        == ST.FAIL_BY_CODE
    )
    later = {1: "Size   4 in\n", 2: "Set pressure   23 barg\nOutlet size   3 in\n"}
    j2 = {**j, "page": 2}
    assert not _verdict(
        S._decide(
            _item(ABSOLUTE_RULE), j2, Paper(paper_id="doc_r", pages=later), {}, ""
        )
    )


def test_the_judge_s_value_on_another_field_s_row_is_a_calculation_never_a_verdict():
    """B's 14: the judge quotes another field as the paper value; the reference is read by code, but the paper value's row does
    not name the rule's subject: a calculation by code, the AI's pairing to be checked."""
    page = _page(
        "Size   4 in",
        "MAWP   20 barg",
        "Operating pressure   23 barg",
        "Set pressure   21 barg",
    )
    d = _decide(REL_RULE, _judge("Operating pressure   23 barg", "23", "barg"), page)
    assert not _verdict(d) and d["code_compare"]["result"] == RLIM.CALCULATED


def test_a_calculation_paired_by_the_ai_says_so_and_is_counted_as_code_s_calculation():
    rule = "Under no circumstances shall the set pressure be greater than 22 barg."
    d = _decide(
        rule,
        {
            **_judge("Set pressure   23 barg", "23", "barg", rule_value="22"),
            "label": "Not met",
        },
        _clean("23"),
    )
    cmp_ = d["code_compare"]
    # read alone, "be greater than 22 barg" points the other way (23 > 22: "pass"): exactly why it is never a code verdict
    assert (
        d["label"] == "Question"
        and cmp_["result"] == "calculated"
        and cmp_["compared"] == "pass"
    )
    assert RF.PAIRED_BY_AI in d["code"] and RF.NOT_PLAIN in d["code"]
    assert NC.decided_by_code(d) and NC.reason(d, _item(rule)) is None


# ------------------------------------------------------------------ #2176 sixth round: "shall be <figure>", rows going on below,
# notes after the limit, two-way figures, units that disagree (reviewers A and B, NO GO at 70870bc4)

#: Q6, Q7, Q8, Q11, Q12, Q13 (reviewer A) and D1, D2 (reviewer B): "The minimum/maximum X shall be <figure>" gave a Pass or a Fail by
#: code on main too. In an engineering name the limit word belongs to the quantity (the minimum design metal temperature is a
#: value, not a lower bound), so a rule that only says what the quantity "shall be" is never a code verdict, on any path.
HEAD_WORD_CASES = [
    ("The minimum design temperature shall be -29 °C.", "Design temperature   -20 °C", "-20", "°C"),  # Q6
    ("The minimum design temperature shall be -29 °C.", "Minimum design temperature   -20 °C", "-20", "°C"),  # Q7
    ("The maximum allowable working pressure shall be 20 barg.", "MAWP   15 barg", "15", "barg"),  # Q8
    ("The minimum design metal temperature shall be -46 °C.", "MDMT   -29 °C", "-29", "°C"),  # Q11
    ("The maximum allowable operating pressure shall be 50 barg.", "MAOP   40 barg", "40", "barg"),  # Q12
    ("The minimum wall thickness shall be 3 mm.", "Wall thickness   3.2 mm", "3.2", "mm"),  # Q13
    ("The minimum design temperature shall be -29 °C.", "Minimum design temperature   -46 °C", "-46", "°C"),  # D1
    ("The maximum design temperature shall be 200 °C.", "Maximum design temperature   250 °C", "250", "°C"),  # D2
]  # fmt: skip


def _framed(row: str) -> dict[int, str]:
    """`row` under a value row and over a complete simple row: its start proven and its label closed."""
    return _page("Line size   2 in", row, "Outlet size   3 in")


def _numbers_for(rule: str, quote: str, v: str, unit: str, op: str) -> dict:
    figure = next(
        m for m in __import__("app.claims", fromlist=["x"]).extract_measurements(rule)
    )
    return _judge(
        quote, v, unit, op, rule_value=figure.raw_value, rule_unit=figure.raw_unit
    )


@pytest.mark.parametrize("a10", [True, False])
@pytest.mark.parametrize("rule, row, v, unit", HEAD_WORD_CASES)
def test_a_rule_that_only_says_shall_be_is_never_a_code_verdict_on_any_path(
    monkeypatch, a10, rule, row, v, unit
):
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", a10, raising=False)
    for op in (">=", "<="):  # whatever operator the AI read
        got = _decide(rule, _numbers_for(rule, row, v, unit, op), _framed(row))
        assert not _verdict(got)
        assert (got.get("code_compare") or {}).get("result") in (
            None,
            "calculated",
            "cannot",
        )
    got = _no_numbers(rule, row, _framed(row))
    assert not _verdict(got)
    assert RF.read(rule) == RF.NOT_PLAIN


@pytest.mark.parametrize("rule, row, v, unit", HEAD_WORD_CASES[:3])
def test_the_head_word_note_says_why(rule, row, v, unit):
    got = _decide(rule, _numbers_for(rule, row, v, unit, ">="), _framed(row))
    assert CN.HEAD_WORD in got["code"] and got["code_compare"]["result"] == "calculated"
    got = _no_numbers(rule, row, _framed(row))
    assert CN.HEAD_WORD in got["code"] and _reason(got, rule) == "rule_head_word"


def test_the_same_quantity_with_its_own_comparison_words_is_still_decided():
    rule = "The design temperature shall not be lower than -29 °C."
    for v, shown in (("-20", ST.PASS_BY_CODE), ("-46", ST.FAIL_BY_CODE)):
        row = f"Design temperature   {v} °C"
        assert (
            _shown(_decide(rule, _numbers_for(rule, row, v, "°C", ">="), _framed(row)))
            == shown
        )
        assert _shown(_no_numbers(rule, row, _framed(row))) == shown
    # the limit word kept in the name: "maximum operating pressure" never pairs with "Operating pressure"
    rule = "The maximum operating pressure shall not exceed 10 barg."
    row = "Operating pressure   12 barg"
    assert not _verdict(_no_numbers(rule, row, _framed(row)))
    assert not _verdict(
        _decide(rule, _numbers_for(rule, row, "12", "barg", "<="), _framed(row))
    )


def test_a_head_word_limit_is_never_a_round_2_limit():
    """S3 (reviewer B): Round 2 compares by code only against an earlier line's own pass or fail on a verified limit."""
    from app.aim_review import round2 as R2

    rule, row, v, unit = HEAD_WORD_CASES[0]
    line = _decide(rule, _numbers_for(rule, row, v, unit, ">="), _framed(row))
    assert (
        line["code_compare"]["result"] == "calculated" and R2.code_limit([line]) is None
    )
    plain = _decide(
        ABSOLUTE_RULE, _j(ABSOLUTE_RULE, "Set pressure   23 barg", "23"), _clean("23")
    )
    assert R2.code_limit([plain]) == {
        "op": "<=",
        "value": "22",
        "unit": "barg",
        "names": ["set pressure"],
    }
    page = _page("Size   4 in", "Set pressure   23 barg   approx", "Outlet size   3 in")
    off_row = _decide(
        ABSOLUTE_RULE, _j(ABSOLUTE_RULE, "Set pressure   23 barg", "23"), page
    )
    assert (
        off_row["code_compare"]["result"] == "calculated"
        and R2.code_limit([off_row]) is None
    )


@pytest.mark.parametrize(
    "rule",
    [
        "The set pressure should not exceed 22 barg.",
        "The set pressure may exceed 22 barg.",
    ],
)
def test_should_and_may_are_never_the_modal_of_the_plain_form(rule):
    """W17 (reviewer A)."""
    quote = "Set pressure   25 barg"
    assert RF.read(rule) == RF.NOT_PLAIN
    assert not _verdict(
        _decide(rule, _judge(quote, "25", "barg", "<=", rule_value="22"), _clean("25"))
    )
    assert not _verdict(_no_numbers(rule, quote, _clean("25")))


@pytest.mark.parametrize(
    "rows, quote",
    [
        (("Size   4 in", "Cold differential test pressure   25 barg", "Outlet size   3 in"), "Cold differential test pressure   25 barg"),
        (("Item   Value", "Maximum", "Set pressure   25 barg", "Outlet size   3 in"), "Set pressure   25 barg"),
    ],
)  # fmt: skip
def test_the_gate_holds_on_the_path_where_code_reads_the_numbers(rows, quote):
    """W10 (reviewer A): with no judge's numbers, code's own reading is gated by both whitelists too."""
    got = _no_numbers(ABSOLUTE_RULE, quote, _page(*rows))
    assert not _verdict(got)
    assert CN.OTHER_FIELD in got["code"] or CN.ROW_UNREAD in got["code"]


@pytest.mark.parametrize(
    "rule, row",
    [
        (
            "The weight shall not exceed 1.000 kg.",
            "Weight   2 kg",
        ),  # F8: one, or a thousand
        ("The weight shall not exceed 1,500 kg.", "Weight   2000 kg"),
        (
            "The design pressure shall not exceed 2 MPa.",
            "Design pressure   1,250 MPa",
        ),  # M4: 1.25 or 1250
        ("The weight shall not exceed 2 kg.", "Weight   1.500 kg"),
    ],
)
def test_a_figure_that_reads_two_ways_is_never_decided(rule, row):
    """M4 (reviewer B), reviewer A's should-fix: one to three digits, a comma or a dot, then exactly three digits."""
    m = __import__("app.claims", fromlist=["x"]).extract_measurements(row)[0]
    assert not _verdict(_no_numbers(rule, row, _framed(row)))
    assert not _verdict(
        _decide(
            rule, _numbers_for(rule, row, m.raw_value, m.raw_unit, "<="), _framed(row)
        )
    )


def test_a_figure_that_reads_one_way_is_still_plain():
    assert RF.absolute(RF.read("The thickness shall not exceed 0.125 in.")) == (
        "0.125",
        "in",
    )
    assert RF.absolute(RF.read("The weight shall not exceed 1500 kg.")) == (
        "1500",
        "kg",
    )
    assert RF.absolute(RF.read("The corrosion allowance shall not exceed 1,5 mm.")) == (
        "1,5",
        "mm",
    )
    assert [
        r.proven
        for r in PR.rows("Size   4 in\nThickness   0.125 in\nOutlet size   3 in\n")
        if r.label == "Thickness"
    ] == [True]
    assert [
        r.proven
        for r in PR.rows("Size   4 in\nWeight   1,250 kg\nOutlet size   3 in\n")
        if r.label == "Weight"
    ] == [False]


@pytest.mark.parametrize(
    "below",
    [
        "minimum (Note 1)",
        "minimum, see note 2",
        "Minimum   Inlet size   2 in",
        "Body   Alloy X 7",
        "(cold differential)",
        "Maximum",
    ],
)
def test_a_row_whose_label_may_go_on_below_is_never_decided(below):
    """M1 (reviewer B): only a line that opens with a complete simple row closes the label above; a digit below proves nothing."""
    quote = "Set pressure   23 barg"
    page = _page("Size   4 in", "MAWP   20 barg", quote, below)
    for rule in (ABSOLUTE_RULE, REL_RULE):
        assert not _verdict(_no_numbers(rule, quote, page))
        assert not _verdict(_decide(rule, _j(rule, quote, "23"), page))
    # the same on the next page's first line
    pages = {
        1: "Size   4 in\nMAWP   20 barg\n" + quote + "\n",
        2: below + "\nOutlet size   3 in\n",
    }
    assert not _verdict(_decide(ABSOLUTE_RULE, _j(ABSOLUTE_RULE, quote, "23"), pages))


@pytest.mark.parametrize(
    "below", ["minimum (Note 1)", "minimum, see note 2", "Minimum   Inlet size   2 in"]
)
def test_a_reference_row_whose_label_may_go_on_below_is_never_used(below):
    """M1 on the relative path (reviewer B C8 to C10): the reference row's label is closed the same way."""
    quote = "Set pressure   21 barg"
    page = _page("Size   4 in", quote, "MAWP   20 barg", below, "Outlet size   3 in")
    assert not _verdict(_decide(REL_RULE, _j(REL_RULE, quote, "21"), page))
    assert not _verdict(_no_numbers(REL_RULE, quote, page))
    closed = _page("Size   4 in", quote, "MAWP   20 barg", "Outlet size   3 in")
    assert (
        _shown(_decide(REL_RULE, _j(REL_RULE, quote, "21"), closed)) == ST.PASS_BY_CODE
    )


@pytest.mark.parametrize(
    "note",
    [
        "Higher values are acceptable with approval.",
        "Not applicable to vacuum vessels.",
        "Larger values are permitted.",
        "Higher values are acceptable.",
        "This is the maximum.",
    ],
)
def test_a_note_after_the_limit_that_is_not_a_pointer_is_not_the_plain_form(note):
    """M2 (reviewer B): a note may relax the limit or narrow its scope; only a pure pointer may follow."""
    for rule in (
        f"The set pressure shall not exceed 22 barg. {note}",
        f"{REL_RULE} {note}",
    ):
        assert RF.read(rule) == RF.NOT_PLAIN
        assert not _verdict(
            _decide(
                rule,
                _j(rule.split(". ")[0] + ".", "Set pressure   23 barg", "23"),
                _clean("23"),
            )
        )
        assert not _verdict(_no_numbers(rule, "Set pressure   23 barg", _clean("23")))


@pytest.mark.parametrize(
    "pointer", ["See Table 4.", "See Annex B.", "See clause 5.3.2."]
)
def test_a_pure_pointer_after_the_limit_keeps_the_plain_form(pointer):
    rule = f"The set pressure shall not exceed 22 barg. {pointer}"
    assert isinstance(RF.read(rule), RF.Form)
    assert (
        _shown(_no_numbers(rule, "Set pressure   23 barg", _clean("23")))
        == ST.FAIL_BY_CODE
    )


@pytest.mark.parametrize(
    "rule, row, shown",
    [
        ("The design temperature shall not exceed 95 °C.", "Design temperature (°F)   90 °C", None),  # S1
        ("The design pressure shall not exceed 12 barg.", "Design pressure (psig)   11 barg", None),  # S1
        ("The design pressure shall not exceed 12 barg.", "Design pressure (barg)   11", ST.PASS_BY_CODE),
        ("The set pressure shall not exceed 10 barg (200 psig).", "Set pressure   12 barg", None),  # S2
        ("The set pressure shall not exceed 10 barg (145 psig).", "Set pressure   12 barg", ST.FAIL_BY_CODE),
    ],
)  # fmt: skip
def test_units_that_disagree_on_one_side_give_no_verdict(rule, row, shown):
    """S1 and S2 (reviewer B): a label's bracket unit and the value's, or a limit and its own conversion, must agree."""
    got = _no_numbers(rule, row, _framed(row))
    if shown is None:
        assert not _verdict(got)
    else:
        assert _shown(got) == shown


def test_one_row_only_on_a_plain_line():
    """G5 (reviewer B): `_plain` takes a line of ONE row only."""
    assert PR._read_line("Set pressure   23 barg").plain
    assert not PR._read_line("Set pressure   23 barg   Design pressure   5 barg").plain
    two = PR.rows(
        "Size   4 in\nSet pressure   23 barg   Design pressure   5 barg\nOutlet size   3 in\n"
    )
    assert [
        (r.label, r.proven)
        for r in two
        if r.label in ("Set pressure", "Design pressure")
    ] == [
        ("Set pressure", False),
        ("Design pressure", False),
    ]


def test_the_no_numbers_path_keeps_its_own_gate_when_the_comparison_passes():
    """W10 (reviewer A): `code_numbers.decided` gates a Pass or a Fail by both whitelists itself, whatever its comparison returns
    (the comparison the method hands it is gated too; this is the second lock)."""
    quote = "Cold differential test pressure   25 barg"
    paper = Paper(
        paper_id="doc_r", pages=_page("Size   4 in", quote, "Outlet size   3 in")
    )

    def passes(*_a, **_k):
        return "Met", {
            "result": "pass",
            "why": "invented",
            "read_from": "verified quotes",
        }

    notes: list[str] = []
    it = _item(ABSOLUTE_RULE)
    assert (
        CN.decided(it, "Question", quote, notes, paper, False, passes, None, 1) is None
    )
    assert CN.OTHER_FIELD in notes
    notes = []
    got = CN.decided(
        _item(ABSOLUTE_RULE),
        "Question",
        "Set pressure   25 barg",
        notes,
        Paper(paper_id="doc_r", pages=_clean("25")),
        False,
        passes,
        None,
        1,
    )
    assert got is not None and got[0] == "Met"  # the plain twin is let through


def test_the_subject_is_one_to_six_plain_words():
    """W18 (reviewer A): a longer subject is not the plain form."""
    assert isinstance(
        RF.read(
            "The cold differential test set pressure value shall not exceed 22 barg."
        ),
        RF.Form,
    )
    assert (
        RF.read(
            "The cold differential test set pressure value limit shall not exceed 22 barg."
        )
        == RF.NOT_PLAIN
    )
    assert RF.read("Shall not exceed 22 barg.") == RF.NOT_PLAIN


def test_a_quote_held_by_two_rows_is_never_paired_with_one_of_them():
    """W16 (reviewer A): a short quote that two rows of the page hold ("25 barg") names no one row; code never picks one."""
    page = _page(
        "Size   4 in",
        "Set pressure   25 barg",
        "Design pressure   25 barg",
        "Outlet size   3 in",
    )
    paper = Paper(paper_id="doc_r", pages=page)
    assert CN.row_blocked(ABSOLUTE_RULE, "25 barg", paper, 1) is not None
    assert CN.row_blocked(ABSOLUTE_RULE, "Set pressure   25 barg", paper, 1) is None


# ------------------------------------------------------------------ #2176 seventh round (reviewer B NO GO at 68fd5a66)


@pytest.mark.parametrize(
    "pointer",
    [
        "See Note 4.",
        "Note 2.",
        "(Note 2)",
        "NOTE 2.",
        "See note 2 and 3.",
        "See clause 5 for exceptions.",  # X14
        "See Table 4 for exceptions.",
        "Note 2: higher values are acceptable.",
    ],
)
def test_a_pointer_to_a_note_or_with_more_words_is_not_the_plain_form(pointer):
    """S1 (reviewer B) and X14 (reviewer A): a note may hold the exception, and words after a pointer may narrow the rule."""
    rule = f"The set pressure shall not exceed 22 barg. {pointer}"
    assert not isinstance(RF.read(rule), RF.Form)
    assert not _verdict(_no_numbers(rule, "Set pressure   23 barg", _clean("23")))
    assert not _verdict(
        _decide(
            rule,
            _judge("Set pressure   23 barg", "23", "barg", rule_value="22"),
            _clean("23"),
        )
    )


@pytest.mark.parametrize(
    "below",
    [
        "maximum   25 barg",
        "Maximum   25 barg",
        "(minimum)   18 barg",
        "(hot, corroded)   18 barg",
        "Tube side   25 barg",
        "Shell side   25 barg",
        "Fire case   25 barg",
        "Normal   21 barg",
        "Design   21 barg",
        "Max. 2   25 barg",
        "(Cold differential)   25 barg",  # a bracketed cell
        "spring setting   25 barg",  # lower case
        # eighth round (reviewer A): a case of the field, same dimension, no noun naming a quantity whole
        "Upset   30 barg",
        "Peak   25 barg",
        "Startup   18 barg",
        "Emergency   40 barg",
        "Full vacuum   -1 barg",
        "Max. allowable   25 barg",
        "Settle-out   25 barg",
        "Hydrotest   30 barg",
        "Pressure peak   25 barg",  # the noun not last
        "Test temperature   25 barg",  # a noun of another dimension
        "Pressure   25 barg",  # one word: no evidence (reviewer B)
        # the clean-start checks still hold where (1) or (2) would close
        "maximum   250 °C",  # lower case
        "(Minimum)   -46 °C",  # a bracketed cell
        "Tube side pressure   25 barg",  # a side
        "Fire case   250 °C",  # a case
    ],
)
def test_a_sub_row_below_never_closes_the_label_above(below):
    """M1 (reviewer B, seventh round): a complete row below whose label is not a FRESH name (bracketed, lower case, qualifier
    words only, a side or a case) may be a sub-row of the row above: the row above is never decided, on either path."""
    quote = "Set pressure   23 barg"
    page = _page("Size   4 in", "MAWP   20 barg", quote, below)
    for rule in (ABSOLUTE_RULE, REL_RULE):
        assert not _verdict(_no_numbers(rule, quote, page))
        assert not _verdict(_decide(rule, _j(rule, quote, "23"), page))
    # the reference row of a relative limit too: "MAWP 20 barg" over "(hot, corroded) 18 barg"
    quote = "Set pressure   21 barg"
    page = _page("Size   4 in", quote, "MAWP   20 barg", below)
    assert not _verdict(_decide(REL_RULE, _j(REL_RULE, quote, "21"), page))
    assert not _verdict(_no_numbers(REL_RULE, quote, page))


@pytest.mark.parametrize(
    "below",
    [
        "Outlet size   3 in",
        "Inlet temperature   40 °C",
        "1   Body thickness   12 mm",
        "Design pressure   5 barg",
        # eighth round: (1) a value of another dimension, no noun needed
        "Inlet   2 in",
        "Outlet   3 in",
        "Maximum   250 °C",
        # (2) the same dimension, a label ending in a noun naming the quantity whole (after expansion)
        "Operating pressure   15 barg",
        "Test pressure   30 barg",
        "MAWP   22 barg",
        "Hydrotest pressure   30 barg",
        "Peak pressure   25 barg",
    ],
)
def test_a_fresh_row_below_still_closes_the_label_above(below):
    quote = "Set pressure   23 barg"
    page = _page("Size   4 in", "MAWP   20 barg", quote, below)
    assert _shown(_no_numbers(ABSOLUTE_RULE, quote, page)) == ST.FAIL_BY_CODE


def test_a_verdict_under_both_whitelists_carries_the_mark_round_2_requires():
    """M2 (reviewer B): Round 2 reuses a limit only from a verdict decided under both whitelists (`rule_form.PLAIN_FORM`)."""
    from app.aim_review import round2 as R2

    for d in (
        _decide(
            ABSOLUTE_RULE,
            _j(ABSOLUTE_RULE, "Set pressure   23 barg", "23"),
            _clean("23"),
        ),
        _no_numbers(ABSOLUTE_RULE, "Set pressure   23 barg", _clean("23")),
    ):
        assert _verdict(d) and d["code_compare"]["plain"] == RF.PLAIN_FORM
        assert R2.code_limit([d]) == {
            "op": "<=",
            "value": "22",
            "unit": "barg",
            "names": ["set pressure"],
        }
        old = {
            **d,
            "code_compare": {
                k: v for k, v in d["code_compare"].items() if k != "plain"
            },
        }
        assert R2.code_limit([old]) is None  # a verdict stored before the whitelists


def test_a_verdict_with_the_switch_off_carries_no_mark(monkeypatch):
    """The mark says "decided under both whitelists": with A10 off they did not run, so Round 2 never reuses that verdict."""
    from app.aim_review import round2 as R2

    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", False, raising=False)
    d = _decide(
        ABSOLUTE_RULE, _j(ABSOLUTE_RULE, "Set pressure   23 barg", "23"), _clean("23")
    )
    assert _verdict(d) and "plain" not in d["code_compare"]
    assert R2.code_limit([d]) is None


# ------------------------------------------------------------------ #2176 eighth round (reviewer A NO GO at cbb75d74)

TEMP_RULE = "The design temperature shall not exceed 220 °C."


@pytest.mark.parametrize(
    "below",
    [
        "Short-term   260 °C",
        "Ambient   45 °C",
        "Upset   250 °C",
        "Peak   240 °C",
        "Start-up   250 °C",
        "Decoking   400 °C",
        "Maximum   250 °C",
        "maximum   250 °C",
        "(minimum)   -46 °C",
        "Max. 2   250 °C",
    ],
)
def test_a_case_of_a_temperature_below_never_closes_its_label(below):
    """M1 (reviewer A, eighth round): the qualifier-word list leaked; a row below closes the row above only by positive evidence
    (`page_rows._closes`). A temperature case under a temperature row is no evidence: no verdict, on either path."""
    quote = "Design temperature   200 °C"
    page = _page("Size   4 in", "Outlet size   3 in", quote, below)
    assert not _verdict(_no_numbers(TEMP_RULE, quote, page))
    assert not _verdict(
        _decide(TEMP_RULE, _judge(quote, "200", "°C", rule_value="220"), page)
    )


@pytest.mark.parametrize(
    "below, shown",
    [
        ("Operating temperature   150 °C", ST.PASS_BY_CODE),  # (2)
        ("Design pressure   20 barg", ST.PASS_BY_CODE),  # (1) another dimension
        (
            "Upset   30 barg",
            ST.PASS_BY_CODE,
        ),  # (1): a pressure is no case of a temperature
    ],
)
def test_a_field_of_its_own_below_a_temperature_closes_its_label(below, shown):
    quote = "Design temperature   200 °C"
    page = _page("Size   4 in", "Outlet size   3 in", quote, below)
    assert _shown(_no_numbers(TEMP_RULE, quote, page)) == shown


def test_positive_evidence_needs_both_dimensions_and_the_last_noun():
    """(1) needs BOTH dimensions known by the unit code; (2) needs the LAST folded word to be a noun of the value's OWN dimension."""
    assert not PR._closes(
        "Peak", "120 kW", "20 barg"
    )  # kW: no dimension in the unit code
    assert not PR._closes("Peak", "25 barg", "20 kW")
    assert not PR._closes("Test temperature", "25 barg", "20 barg")
    assert not PR._closes("Pressure peak", "25 barg", "20 barg")
    assert not PR._closes("Max. allowable", "25 barg", "20 barg")
    assert PR._closes(
        "MAWP", "25 barg", "20 barg"
    )  # expanded: maximum allowable working pressure
    assert PR._closes("Inlet", "2 in", "20 barg")
    assert PR._closes("Corrosion allowance", "3 mm", "6 mm")
    # (2) needs two printed words or a known acronym (reviewer B): one noun or one abbreviation alone is no evidence
    assert not PR._closes("Pressure", "25 barg", "20 barg")
    assert not PR._closes("Temp.", "250 °C", "200 °C")
    assert PR._closes("Op. press.", "15 barg", "20 barg")


@pytest.mark.parametrize(
    "after, proven",
    [
        ("Upset   30 barg", False),
        ("Peak   25 barg", False),
        ("Operating pressure   15 barg", True),
        ("Inlet   2 in", True),
    ],
)
def test_the_next_pages_first_line_closes_by_the_same_rule(after, proven):
    got = PR.rows("Size   4 in\nDesign pressure   20 barg\n", first=True, after=after)
    assert [r.proven for r in got] == [True, proven]


# ------------------------------------------------------------------ #2176 ninth round (reviewer A NO GO at 4a489f54)


@pytest.mark.parametrize(
    "rule, row, v, unit, op, limit, below",
    [
        ("The operating pressure shall not exceed 16 barg.", "Operating pressure   15 barg", "15", "barg", "<=", "16",
         "Max. pressure   18 barg"),
        ("The operating pressure shall not exceed 16 barg.", "Operating pressure   15 barg", "15", "barg", "<=", "16",
         "Maximum pressure   18 barg"),
        ("The operating pressure shall not exceed 16 barg.", "Operating pressure   15 barg", "15", "barg", "<=", "16",
         "Min. pressure   5 barg"),
        ("The design temperature shall not exceed 220 °C.", "Design temperature   200 °C", "200", "°C", "<=", "220",
         "Max. temperature   250 °C"),
        ("The wall thickness shall be at least 9 mm.", "Wall thickness   10 mm", "10", "mm", ">=", "9",
         "Minimum thickness   8.75 mm"),
        ("The wall thickness shall be at least 9 mm.", "Wall thickness   10 mm", "10", "mm", ">=", "9",
         "Min. thickness   8.75 mm"),
    ],
)  # fmt: skip
def test_a_limit_of_the_same_noun_below_never_closes_the_label(
    rule, row, v, unit, op, limit, below
):
    """Reviewer A, ninth round: a label made only of limit words and the noun ("Max. pressure", "Minimum thickness"), of the same
    dimension, is the field above's own maximum or minimum, never a field of its own: no verdict, with or without the judge's
    numbers (a missed close is WEAK)."""
    page = _page("Size   4 in", row, below)
    assert not _verdict(_no_numbers(rule, row, page))
    assert not _verdict(_decide(rule, _judge(row, v, unit, op, rule_value=limit), page))


@pytest.mark.parametrize(
    "below, closes",
    [
        ("Upset pressure   18 barg", True),
        ("Peak pressure   18 barg", True),
        ("Normal pressure   14 barg", True),
        ("Short-term pressure   18 barg", True),
        ("MAWP   25 barg", True),
        ("Coincident temperature   120 °C", True),  # another dimension
        ("At   120 °C", True),
        (
            "Max   10 %",
            True,
        ),  # another dimension: the limit-word rule is for the same dimension only
        ("Pressure   25 barg", False),
        ("Max. pressure   18 barg", False),
        ("Minimum pressure   5 barg", False),
    ],
)
def test_the_limit_word_rule_is_narrow(below, closes):
    assert PR._closes(*PR.cells(below)[:1], PR.cells(below)[-1], "15 barg") is closes


# ------------------------------------------------------------------ #2176 tenth round (reviewer B NO GO at 1d7c1962): sibling rows

DT_RULE = "The design temperature shall not exceed 200 °C."


@pytest.mark.parametrize(
    "sibling",
    ["Max. design temp.   250 °C", "Maximum design temperature   250 °C", "Upset design temperature   250 °C",
     "Design temperature (min)   -46 °C", "1   Max. design temp.   250 °C"],
)  # fmt: skip
def test_a_sibling_row_anywhere_on_the_page_stops_a_verdict(sibling):
    """Another row of the page, however far, names a qualified form of the rule's quantity: code never decides on the plain row,
    with or without the judge's numbers."""
    quote = "Design temperature   -46 °C"
    page = _page(
        "Size   4 in", quote, "Outlet size   3 in", "Body thickness   12 mm", sibling
    )
    assert not _verdict(_no_numbers(DT_RULE, quote, page))
    assert not _verdict(
        _decide(DT_RULE, _judge(quote, "-46", "°C", rule_value="200"), page)
    )
    clean = _page("Size   4 in", quote, "Outlet size   3 in", "Body thickness   12 mm")
    assert _shown(_no_numbers(DT_RULE, quote, clean)) == ST.PASS_BY_CODE


@pytest.mark.parametrize(
    "rule, rows, quote, v",
    [
        ("The set pressure shall be at least 10 % above the operating pressure.",
         ("Set pressure   10 barg", "Operating pressure   8 barg", "Outlet size   3 in", "Maximum operating pressure   12 barg"),
         "Set pressure   10 barg", "10"),
        ("The set pressure shall not exceed 110 % of the MAWP.",
         ("Set pressure   21 barg", "MAWP   20 barg", "Outlet size   3 in", "Hot corroded MAWP   18 barg"),
         "Set pressure   21 barg", "21"),
    ],
)  # fmt: skip
def test_a_sibling_of_the_reference_stops_a_relative_verdict(rule, rows, quote, v):
    page = _page("Inlet size   2 in", *rows)
    op = ">=" if "at least" in rule else "<="
    assert not _verdict(_no_numbers(rule, quote, page))
    assert not _verdict(_decide(rule, _judge(quote, v, "barg", op), page))
    clean = _page("Inlet size   2 in", *rows[:3])
    assert _verdict(_no_numbers(rule, quote, clean))


def test_a_mention_is_every_name_word_anywhere_on_the_line():
    """`page_rows.mentions`: a line mentions the quantity when every folded word of its name is among the line's folded words, in any
    order, at any place; abbreviations expanded, one trailing "s" dropped, every other character a separator."""
    for line in ("Design temperature   -46 °C", "Max. temp. (design)   250 °C", "Design max. temperature   250 °C",
                 "Note 2: 250 °C is the maximum design temperature.", "Inlet size 2 in Max. design temp. 250 °C",
                 "Design temperatures   250 °C", "Temperature, design (max)   250 °C", "DESIGN TEMPERATURE MAX   250 °C"):  # fmt: skip
        assert len(PR.mentions({1: line}, "design temperature")) == 1, line
    assert PR.mentions({1: "Design pressure   20 barg"}, "design temperature") == []
    assert len(PR.mentions({1: "Hot corroded MAWP   18 barg"}, PR.fold("MAWP"))) == 1
    assert (
        len(PR.mentions({1: "MAWP   20 barg", 2: "MAWP   20 barg"}, PR.fold("MAWP")))
        == 2
    )  # the whole paper


def test_a_second_mention_of_any_wanted_name_stops_a_row():
    """`decidable` refuses a row when any wanted spelling is mentioned on another line of the paper, not only the row's own name."""
    text = "Size   4 in\nDesign temperature   -46 °C\nOutlet size   3 in\nMinimum metal temperature   -29 °C\n"
    row = next(r for r in PR.rows(text, first=True) if r.label == "Design temperature")
    assert row.proven and PR.decidable(text, row, {"design temperature"}, {1: text})
    assert not PR.decidable(
        text, row, {"design temperature", "metal temperature"}, {1: text}
    )
    assert not PR.decidable(
        text, row, {"design temperature"}, {1: text, 2: "Design temperature   250 °C\n"}
    )


# ------------------------------------------------------------------ #2176 eleventh round: THE ONE-MENTION RULE (design change)

ESCAPES = [
    # reviewer A (probe2176m)
    "Design temperature, max.   250 °C", "Design temperature: max   250 °C", "Design temperature;max   250 °C",
    "Design temperature(max)   250 °C", "Note 2: maximum design temperature 250 °C", "Case 2 design temperature   250 °C",
    "250 °C maximum design temperature", "Upset   Design temperature   250 °C", "Max. design temperatures   250 °C",
    "Temperature, design (max)   250 °C",
    # reviewer B (p14)
    "Design temperature, maximum   250 °C", "Design temperature\u2013max   250 °C", "Design max. temperature   250 °C",
    "Max. temp. (design)   250 °C", "Note 2: 250 °C is the maximum design temperature.",
    "Upset   250 °C max. design temperature", "Inlet size 2 in Max. design temp. 250 °C",
    "The design temperature at the maximum case is 250 °C.",  # a mention in a note sentence
]  # fmt: skip


@pytest.mark.parametrize("second", ESCAPES)
def test_one_mention_rule_stops_every_escape(second):
    """Reviewers A and B, eleventh round: a second line of the paper that mentions the rule's quantity in ANY shape stops a verdict
    on the plain row, with or without the judge's numbers; the clean single-mention page still decides."""
    quote = "Design temperature   -46 °C"
    page = _page(
        "Size   4 in", quote, "Outlet size   3 in", "Body thickness   12 mm", second
    )
    assert not _verdict(_no_numbers(DT_RULE, quote, page))
    assert not _verdict(
        _decide(DT_RULE, _judge(quote, "-46", "°C", rule_value="200"), page)
    )
    clean = _page("Size   4 in", quote, "Outlet size   3 in", "Body thickness   12 mm")
    assert _shown(_no_numbers(DT_RULE, quote, clean)) == ST.PASS_BY_CODE
    assert (
        _shown(_decide(DT_RULE, _judge(quote, "-46", "°C", rule_value="200"), clean))
        == ST.PASS_BY_CODE
    )


@pytest.mark.parametrize(
    "other",
    ["Size   4 in\nMax. design temp.   250 °C\nOutlet size   3 in\n",
     "Size   4 in\nDesign temperature   250 °C\nOutlet size   3 in\n"],  # a multi-tag sheet repeats its rows: refused, WEAK
)  # fmt: skip
def test_one_mention_rule_reads_the_whole_paper(other):
    quote = "Design temperature   -46 °C"
    pages = {1: "Size   4 in\n" + quote + "\nOutlet size   3 in\n", 2: other}
    paper = Paper(paper_id="doc_r", pages=pages)
    for j in (
        {"label": "Question", "quote": quote, "page": 1},
        _judge(quote, "-46", "°C", rule_value="200"),
    ):
        assert not _verdict(S._decide(_item(DT_RULE), j, paper, {}, ""))


@pytest.mark.parametrize(
    "rule, rows, quote, v, second",
    [
        ("The set pressure shall not exceed 110 % of the MAWP.", ("Set pressure   21 barg", "MAWP   20 barg"),
         "Set pressure   21 barg", "21", "MAWP, hot corroded   18 barg"),
        ("The set pressure shall not exceed 110 % of the MAWP.", ("Set pressure   21 barg", "MAWP   20 barg"),
         "Set pressure   21 barg", "21", "MAWP: corroded   18 barg"),
        ("The set pressure shall be at least 10 % above the operating pressure.",
         ("Set pressure   10 barg", "Operating pressure   8 barg"), "Set pressure   10 barg", "10",
         "Operating pressure, max.   12 barg"),
    ],
)  # fmt: skip
def test_one_mention_rule_stops_a_relative_reference(rule, rows, quote, v, second):
    op = ">=" if "at least" in rule else "<="
    page = _page("Inlet size   2 in", *rows, "Outlet size   3 in", second)
    assert not _verdict(_no_numbers(rule, quote, page))
    assert not _verdict(_decide(rule, _judge(quote, v, "barg", op), page))
    pages = {
        1: "Inlet size   2 in\n" + "\n".join(rows) + "\nOutlet size   3 in\n",
        2: "Size   4 in\n" + second + "\n",
    }
    assert not _verdict(_no_numbers(rule, quote, pages))  # on another page of the paper
    clean = _page("Inlet size   2 in", *rows, "Outlet size   3 in")
    assert _verdict(_no_numbers(rule, quote, clean))


#: The two whitelist modules' source, as of the mark `rule_form.PLAIN_FORM` below. A change to either whitelist must raise the mark
#: (a verdict stored under the older whitelists is then never reused by Round 2): change the source, raise PLAIN_FORM, then update
#: both lines here (reviewer B, eighth round of #2176).
WHITELIST_SOURCE = {
    "rule_form.py": "eef763e553b368d519be1ee0f80f186aec316afcffb9738f23ea76d598187f92",
    "page_rows.py": "c0789ff7385a9684fcca04c9391f71e5b5ee903307dd551fbf42d9cbe31d4472",
}
WHITELIST_MARK = 5


def test_a_whitelist_change_raises_the_plain_mark():
    import hashlib

    folder = Path(RF.__file__).parent
    got = {
        name: hashlib.sha256(
            (folder / name).read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        for name in WHITELIST_SOURCE
    }
    assert (RF.PLAIN_FORM, got) == (WHITELIST_MARK, WHITELIST_SOURCE), (
        "a whitelist module changed: raise rule_form.PLAIN_FORM if the change alters what code decides, then update "
        "WHITELIST_SOURCE and WHITELIST_MARK here"
    )
