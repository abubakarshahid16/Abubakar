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
from app.aim_review import relative_limits as RLIM
from app.aim_review import steps as S
from app.aim_review import verify as V
from app.aim_review.paper import Paper
from app.config import settings

MAWP_RULE = "The set pressure shall not exceed 110 % of the maximum allowable working pressure of the vessel."
MARGIN_RULE = "The setting shall be at least 10 % or 100 kPa (15 psi), whichever is greater, above the maximum operating pressure."
TIMES_RULE = "The hydrotest pressure shall be at least 1.3 times the design pressure."
#: An invented sheet in two columns, as a form is read: row number, label, value, then the other column's row.
SHEET = (
    "1   Max. allow. working pressure   20 barg By Vendor     40   Spring material   Alloy X\n"
    "2   Set pressure                   300 psig              41   Cap type          Bolted\n"
    "3   Max. operating pressure        15 barg (Note 2)      42   Seal              Disk\n"
    "4   Design pressure                12 barg               43   Bellows           None\n"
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


def _sheet(
    set_value: str = "300 psig", mawp: str = "20 barg By Vendor", extra: str = ""
) -> str:
    return (
        SHEET.replace("300 psig    ", set_value.ljust(12)).replace(
            "20 barg By Vendor", mawp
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
            RLIM.CONDITION,
        ),
        (
            "The drop shall not exceed 3 % of the set pressure if the valve is pilot operated.",
            RLIM.CONDITION,
        ),
        (
            "The set pressure shall not exceed 121 % of the maximum allowable working pressure for the fire case.",
            RLIM.CONDITION,
        ),
        (
            "The set pressure shall not exceed 110 % of the design pressure of the vessel during start-up.",
            RLIM.CONDITION,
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
        "300 psig    ", value.ljust(12)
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
        "300 psig    ", "11 barg".ljust(12)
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
        limit_quote="20 barg By Vendor",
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
        ("20 bara By Vendor", "300 psig"),
        ("20 barg By Vendor", "300 psia"),
        ("20 bar By Vendor", "300 psig"),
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
        limit_quote="20 barg By Vendor",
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
    rule = "Liquid service valves shall reach full rated capacity at 10 % or less overpressure."
    page = f"15   Over pressure %              {value}                          56   Weather hood\n"
    j = {"label": "Question", "quote": f"Over pressure % {value}", "page": 1,
         "numbers": {"paper_value": value, "paper_unit": "%", "operator": "<=", "rule_value": "10", "rule_unit": "%"}}  # fmt: skip
    assert _shown(_decide(rule, j, {1: page})) == shown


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
    j = {"label": "Question", "quote": quote, "page": 1,
         "numbers": {"paper_value": value, "paper_unit": "", "operator": ">=", "rule_value": "10", "rule_unit": ""}}  # fmt: skip
    d = _decide(rule, j, {1: quote + "\n"})
    assert (_shown(d) if _verdict(d) else None) == compared


def test_an_unknown_unit_word_the_same_on_both_sides_is_compared():
    rule = "The warranty shall be a minimum of 12 months."
    j = {"label": "Question", "quote": "Warranty: 18 months", "page": 1,
         "numbers": {"paper_value": "18", "paper_unit": "", "operator": ">=", "rule_value": "12", "rule_unit": ""}}  # fmt: skip
    assert _shown(_decide(rule, j, {1: "Warranty: 18 months\n"})) == ST.PASS_BY_CODE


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
        ("The pressure shall not go above 10 barg.", "12", ST.FAIL_BY_CODE),
    ],
)
def test_comparison_words_the_vocabulary_misread_are_read(rule, value, shown):
    j = {"label": "Question", "quote": f"Operating pressure: {value} barg", "page": 1,
         "numbers": {"paper_value": value, "paper_unit": "barg", "operator": "<=", "rule_value": "10", "rule_unit": "barg"}}  # fmt: skip
    assert _shown(_decide(rule, j, {1: f"Operating pressure: {value} barg\n"})) == shown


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
        "1   Set pressure   10 barg (Note 2)   2   Design pressure   12 barg",
        "3   Hydrotest pressure   16 barg",
    )
    got, unread = RLIM.on_page(page, 1, "design pressure")
    assert [(f.value, f.unit) for f in got] == [("12", "barg")] and unread == 0
    d = _decide(
        TIMES_RULE, _judge("3   Hydrotest pressure   16 barg", "16", "barg", ">="), page
    )
    assert _shown(d) == ST.PASS_BY_CODE  # 1.3 x 12 = 15.6 barg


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
        (("1   Maximum", "4   Operating pressure   10 barg", "5   Set pressure   11.5 barg"), ST.PASS_BY_CODE),  # numbered rows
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
        # a well-formed numbered table: every row carries its own number, a words-only row too
        (ABSOLUTE_RULE, ("1   Service", "2   Set pressure   23 barg", "3   MAWP   20 barg"), "2   Set pressure   23 barg",
         ST.FAIL_BY_CODE),
        (MAWP_RULE, ("1   Service", "2   MAWP   20 barg", "3   Set pressure   21 barg"), "3   Set pressure   21 barg",
         ST.PASS_BY_CODE),
    ],
)  # fmt: skip
def test_a_well_formed_table_is_still_decided_by_code(rule, rows, quote, shown):
    assert _shown(_no_numbers(rule, quote, _page(*rows))) == shown


def test_the_page_row_reading_itself():
    from app.aim_review import page_rows as PR

    got = {
        (r.label, r.value, r.proven)
        for r in PR.rows("Minimum   Design pressure   5 barg\nMAWP   barg   20\n")
    }
    # the second row: the line above holds a label of two word cells, so it proves nothing
    assert got == {
        ("Minimum Design pressure", "5 barg", True),
        ("MAWP", "20 barg", False),
    }
    assert PR.fold("Max. op. press. (barg) :") == "maximum operating pressure"
    assert PR.fold("Set pressure tolerance") != PR.fold("Set pressure")
    assert CN.subject_names("The minimum orifice diameter shall be 3 mm.") == {
        "minimum orifice diameter",
        "orifice diameter",
    }
    assert CN.subject_names(
        "The maximum operating pressure shall not exceed 10 barg."
    ) == {"maximum operating pressure"}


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
        # ... closed by its own row number: a row of its own, so the next numbered row is proven
        ("1   Set pressure   10 barg   41   Maximum", ST.FAIL_BY_CODE),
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
