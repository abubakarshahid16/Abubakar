"""A held rule's limit relative to another value of the paper, read and computed by code (owner, 7 Dec 2026); the unit written before
a table value, the same unknown unit words on both sides, and the comparison words the vocabulary misread. And the twelfth review
round of #2176 (lead decision): a value read from a page's TEXT never gives a Pass or a Fail by code, on any path: every comparison on
it is a calculation by code, pairing by AI, to be checked. Invented papers, rules and values only; no model, no network, no database.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

from app import aim_review_store as ST
from app.aim_review import code_numbers as CN
from app.aim_review import figure_words as FW
from app.aim_review import label_words as LW
from app.aim_review import not_compared as NC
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
ABSOLUTE_RULE = "The set pressure shall not exceed 22 barg."
REL_RULE = "The set pressure shall not exceed 110 % of the MAWP."
#: An invented sheet: row number, one label cell, one value with its unit, one row a line.
SHEET = (
    "1   Max. allow. working pressure   20 barg\n"
    "2   Set pressure                   300 psig\n"
    "3   Max. operating pressure        15 barg (Note 2)\n"
    "4   Design pressure                12 barg\n"
    "5   Hydrotest pressure             16 barg\n"
)
MAWP_ROW = "Max. allow. working pressure   20 barg"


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


def _paired(quote: str, value: str, unit: str, op: str = "<=", ref: str = MAWP_ROW, page: int = 1) -> dict:  # fmt: skip
    """The judge's numbers with the reference value it paired: its `limit_quote` on `page`."""
    return _judge(quote, value, unit, op, limit_quote=ref, limit_page=page)


def _decide(rule: str, j: dict, pages: dict[int, str] | None = None) -> dict:
    return S._decide(
        _item(rule), j, Paper(paper_id="doc_r", pages=pages or {1: SHEET}), {}, ""
    )


def _no_numbers(rule: str, quote: str, pages: dict[int, str], page: int = 1) -> dict:
    """The judge gave no numbers: code reads them itself (`code_numbers.decided`)."""
    return S._decide(
        _item(rule),
        {"label": "Question", "quote": quote, "page": page},
        Paper(paper_id="doc_r", pages=pages),
        {},
        "",
    )


def _shown(d: dict) -> str:
    return ST.shown_label(d["label"], d["code_compare"], d["deferred"], d["code"])


def _verdict(d: dict) -> bool:
    """A Pass or a Fail by code, on the screen or in the stored comparison."""
    stored = (d.get("code_compare") or {}).get("result") in ("pass", "fail")
    return stored or _shown(d) in (ST.PASS_BY_CODE, ST.FAIL_BY_CODE)


def _reason(d: dict, rule: str) -> str | None:
    NC.mark([d], {"C001": _item(rule)})
    got = NC.of_note(d["code"])
    return next((k for k, (_, w) in NC.REASONS.items() if got and w == got[1]), None)


def _page(*rows: str) -> dict[int, str]:
    return {1: "\n".join(rows) + "\n"}


def _sheet(set_value: str = "300 psig", mawp: str = "20 barg") -> str:
    return SHEET.replace("300 psig\n", set_value + "\n").replace(
        "20 barg\n", mawp + "\n", 1
    )


def _calc(d: dict) -> dict:
    """The line's calculation by code (never a verdict): the comparison it stores."""
    assert not _verdict(d) and d["label"] in ("Question", "AI opinion"), (
        d["label"],
        d["code_compare"],
    )
    cmp_ = d["code_compare"]
    assert cmp_["result"] == RLIM.CALCULATED, cmp_
    return cmp_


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
        ("Back pressure should not exceed 10 % of the set pressure at 10 % overpressure.", RF.NOT_PLAIN),  # "should"
        ("The drop shall not exceed 3 % of the set pressure if the valve is pilot operated.", RF.CONDITION),
        ("The set pressure shall not exceed 121 % of the maximum allowable working pressure for the fire case.", RF.CONDITION),
        ("The set pressure shall not exceed 110 % of the design pressure of the vessel during start-up.", RF.CONDITION),
        ("The set pressure shall not exceed 110 % of the design pressure of the vessel.", RF.NOT_PLAIN),  # a qualifier
        ("The set pressure shall not exceed 110 % of the design pressure and 5 % of the test pressure.", RF.NOT_PLAIN),
        ("The set pressure shall not exceed 110 % of it.", RLIM.UNNAMED),
        ("The set pressure shall not exceed 110 % of the stated value.", RLIM.UNNAMED),
        ("The setting shall be at least 10 % or 100 kPa above the maximum operating pressure.", RLIM.AMBIGUOUS),
        ("The set pressure shall not exceed 110 % of the MAWP. Higher values are acceptable with approval.", RF.NOT_PLAIN),
        ("The set pressure shall not exceed 110 % of the MAWP. See Note 4.", RF.NOT_PLAIN),
        ("The set pressure shall not exceed 110 % of the MAWP. Except for the fire case.", RF.CONDITION),
    ],
)  # fmt: skip
def test_a_condition_an_unnamed_reference_or_an_unchosen_amount_is_never_a_limit(
    rule, why
):
    assert RLIM.parse(rule) == why
    j = _paired("Set pressure                   300 psig", "300", "psig")
    d = _decide(rule, j)
    assert not _verdict(d) and d["code_compare"] is None


@pytest.mark.parametrize(
    "label, ref, same",
    [
        ("Max. allow. working pressure", "maximum allowable working pressure", True),
        ("MAWP (barg)", "maximum allowable working pressure", True),
        ("Max allowable working pressure :", "MAWP", True),
        ("Max. operating pressure", "maximum operating pressure", True),
        ("Operating pressure", "maximum operating pressure", False),  # never containment
        ("Minimum design pressure", "design pressure", False),
        ("Max. allow. working pressure (cold)", "maximum allowable working pressure", False),
        ("Design pressure (bara)", "design pressure", True),  # the unit in brackets is not part of the name
    ],
)  # fmt: skip
def test_a_label_names_the_reference_only_when_the_whole_folded_words_are_equal(
    label, ref, same
):
    assert RLIM.names(label, ref) is same


def test_the_rule_sentence_form_a_relative_limit_is_read_from():
    """`rule_form.read`: one to six plain subject words, shall or must, one comparison of the closed list, then the sentence's end
    (a pure pointer to a table, figure, clause or annex may follow; never a note)."""
    got = RF.read(
        "7.2.1 The minimum design metal temperature shall not be higher than -29 °C (-20 °F)."
    )
    assert isinstance(got, RF.Form) and got.op == "<="
    assert (
        RF.read("7.2.1 The minimum design metal temperature shall be -29 °C.")
        == RF.NOT_PLAIN
    )
    assert (
        RF.read("The test pressure shall be at least 1.3 times the design pressure.").op
        == ">="
    )
    assert (
        RF.read("The set pressure must be not greater than 22 barg. See Table 3.").op
        == "<="
    )
    assert RF.read("The set pressure shall exceed 22 barg.").op == ">"
    for rule in ("The set pressure should not exceed 22 barg.", "The set pressure may exceed 22 barg.",
                 "The cold differential test set pressure value limit shall not exceed 22 barg.", "Shall not exceed 22 barg.",
                 "The set pressure shall not exceed 22 barg. Note 2.", "The set pressure shall not exceed 22 barg. See clause 5 for exceptions.",
                 "The set pressure shall not exceed 1,500 kPa."):  # fmt: skip
        assert not isinstance(RF.read(rule), RF.Form), rule
    assert (
        RF.read(
            "The set pressure shall not exceed 22 barg. This applies only when the valve is new."
        )
        == RF.CONDITION
    )


# ------------------------------------------------------------------ A: computed by code, on the AI's pairing


@pytest.mark.parametrize("value, over", [("300 psig", False), ("330 psig", True)])
def test_a_percentage_of_the_value_the_ai_paired_is_a_calculation_by_code(value, over):
    # 110 % of 20 barg = 22 barg = 319.08 psig; 330 psig is 22.75 barg
    j = _paired(f"Set pressure                   {value}", value.split()[0], "psig")
    d = _decide(MAWP_RULE, j, {1: _sheet(value)})
    cmp_ = _calc(d)
    assert cmp_["computed"][0] == pytest.approx(22 * 14.5037738, rel=1e-4)
    assert (cmp_["difference"] > 0) is over and cmp_["tolerance"] is None
    assert (
        "110 % of maximum allowable working pressure 20 barg (Max. allow. working pressure) on page 1"
        in cmp_["why"]
    )
    assert RLIM.TO_BE_CHECKED in cmp_["why"] and cmp_["read_from"] == RLIM.AI_REFERENCE
    assert "reference_label_names_it" not in cmp_["relative"]
    assert (
        NC.decided_by_code(d) and NC.reason(d, _item(MAWP_RULE)) is None
    )  # counted as a calculation by code


@pytest.mark.parametrize(
    "mop, value, limit",
    [
        ("15 barg", "17 barg", 16.5),  # 15 + max(1.5, 1.0)
        ("15 barg", "16.2 barg", 16.5),
        (
            "5 barg",
            "6.2 barg",
            6.0,
        ),  # 5 + max(0.5, 1.0): the amount is the greater here
        ("5 barg", "5.8 barg", 6.0),
    ],
)
def test_a_margin_takes_the_greater_of_its_percentage_and_amount(mop, value, limit):
    sheet = SHEET.replace("15 barg (Note 2)", f"{mop} (Note 2)").replace(
        "300 psig\n", value + "\n"
    )
    v, u = value.split()
    j = _paired(
        f"Set pressure                   {value}",
        v,
        u,
        ">=",
        ref=f"Max. operating pressure        {mop}",
    )
    cmp_ = _calc(_decide(MARGIN_RULE, j, {1: sheet}))
    assert cmp_["computed"] == [pytest.approx(limit), "barg"]
    assert cmp_["difference"] == pytest.approx(float(v) - limit)


@pytest.mark.parametrize("value", ["16 barg", "15 barg"])
def test_a_factor_times_the_value_the_ai_paired_is_a_calculation_by_code(value):
    j = _paired(
        f"Hydrotest pressure             {value}",
        value.split()[0],
        "barg",
        ">=",
        ref="Design pressure   12 barg",
    )
    cmp_ = _calc(_decide(TIMES_RULE, j, {1: SHEET.replace("16 barg", value)}))
    assert cmp_["computed"] == [pytest.approx(15.6), "barg"]  # 1.3 x 12 barg


def test_the_limit_itself_has_no_rounding_flake():
    rule = (
        "The set pressure shall be at least 10 % above the maximum operating pressure."
    )
    sheet = SHEET.replace("15 barg (Note 2)", "10 barg (Note 2)").replace(
        "300 psig\n", "11 barg\n"
    )
    j = _paired(
        "Set pressure                   11 barg",
        "11",
        "barg",
        ">=",
        ref="Max. operating pressure        10 barg",
    )
    assert (
        _calc(_decide(rule, j, {1: sheet}))["difference"] == 0
    )  # 10 x 1.1 = 11.000000000000002 in floating point


def test_code_never_reads_the_reference_from_the_page_by_itself():
    """Twelfth round: the reference is the AI's pairing only. A clean sheet naming it exactly gives no comparison without the
    judge's limit quote, and the judge giving no numbers records nothing (the AI's label stands)."""
    d = _decide(
        MAWP_RULE, _judge("Set pressure                   300 psig", "300", "psig")
    )
    assert (
        not _verdict(d)
        and d["code_compare"] is None
        and _reason(d, MAWP_RULE) == "relative_no_reference"
    )
    assert RLIM.NO_REFERENCE in d["code"]
    d = _no_numbers(MAWP_RULE, "Set pressure                   300 psig", {1: SHEET})
    assert not _verdict(d) and d["code_compare"] is None


@pytest.mark.parametrize(
    "ref, page, why",
    [
        ("Max. allow. working pressure   25 barg", 1, "not on the paper"),
        ("MAWP 20 barg at 10 barg back pressure", 1, "two figures"),
        ("Max. allow. working pressure   by vendor", 1, "no figure"),
    ],
)
def test_the_reference_is_read_from_the_ai_quote_only_when_it_is_on_the_paper_with_one_figure(
    ref, page, why
):
    pages = {
        1: SHEET
        + "6   MAWP 20 barg at 10 barg back pressure\n7   Max. allow. working pressure   by vendor\n"
    }
    d = _decide(
        MAWP_RULE,
        _paired(
            "Set pressure                   300 psig", "300", "psig", ref=ref, page=page
        ),
        pages,
    )
    assert (
        not _verdict(d) and d["code_compare"] is None and RLIM.NO_REFERENCE in d["code"]
    ), why


def test_a_reference_on_another_page_is_a_calculation_that_says_its_page():
    pages = {
        1: SHEET.replace(
            "Max. allow. working pressure", "Spare                       "
        ),
        2: "1   " + MAWP_ROW + "\n",
    }
    d = _decide(
        MAWP_RULE,
        _paired("Set pressure                   300 psig", "300", "psig", page=2),
        pages,
    )
    assert "on page 2" in _calc(d)["why"]


def test_the_judge_s_value_on_another_field_s_row_is_a_calculation_never_a_verdict():
    page = _page(
        "Size   4 in",
        "MAWP   20 barg",
        "Operating pressure   23 barg",
        "Set pressure   21 barg",
    )
    d = _decide(
        REL_RULE,
        _paired("Operating pressure   23 barg", "23", "barg", ref="MAWP   20 barg"),
        page,
    )
    _calc(d)


# ------------------------------------------------------------------ A: planted wrong pairings: no comparison


@pytest.mark.parametrize(
    "mawp, set_value",
    [("20 bara", "300 psig"), ("20 barg", "300 psia"), ("20 bar", "300 psig")],
)
def test_gauge_against_absolute_or_an_unstated_basis_is_never_joined(mawp, set_value):
    j = _paired(
        f"Set pressure                   {set_value}",
        "300",
        set_value.split()[1],
        ref=f"Max. allow. working pressure   {mawp}",
    )
    d = _decide(MAWP_RULE, j, {1: _sheet(set_value, mawp)})
    assert not _verdict(d) and _reason(d, MAWP_RULE) == "units"


def test_a_percentage_of_an_absolute_pressure_is_not_computed():
    j = _paired(
        "Set pressure                   300 psia",
        "300",
        "psia",
        ref="Max. allow. working pressure   20 bara",
    )
    d = _decide(MAWP_RULE, j, {1: _sheet("300 psia", "20 bara")})
    assert not _verdict(d) and "absolute pressure is not computed" in d["code"]


def test_the_paper_value_that_is_the_reference_row_itself_is_not_compared():
    d = _decide(MAWP_RULE, _paired(MAWP_ROW, "20", "barg"))
    assert not _verdict(d) and _reason(d, MAWP_RULE) == "relative_same_value"


@pytest.mark.parametrize(
    "design, unit, computed",
    [("90", "degC", True), ("80", "degC", True), ("190", "degF", False)],
)
def test_a_temperature_margin_is_computed_only_in_one_unit_and_never_as_a_percentage(
    design, unit, computed
):
    rule = "The design temperature shall be at least 25 degC above the operating temperature."
    page = {
        1: f"1   Operating temperature   60 degC\n2   Design temperature   {design} {unit}\n"
    }
    j = _paired(
        f"Design temperature   {design} {unit}",
        design,
        unit,
        ">=",
        ref="Operating temperature   60 degC",
    )
    d = _decide(rule, j, page)
    assert not _verdict(d)
    assert ((d["code_compare"] or {}).get("result") == RLIM.CALCULATED) is computed
    pct = (
        "The design temperature shall be at least 10 % above the operating temperature."
    )
    assert (_decide(pct, j, page)["code_compare"] or {}).get(
        "result"
    ) != RLIM.CALCULATED


# ------------------------------------------------------------------ B: units, C: comparison words (code's arithmetic, kept)


@pytest.mark.parametrize("value, compared", [("10", "pass"), ("21", "fail")])
def test_a_table_cell_whose_unit_comes_before_its_number_is_read(value, compared):
    rule = "The overpressure shall not exceed 10 %."
    j = {"label": "Question", "quote": f"Overpressure   %   {value}", "page": 1,
         "numbers": {"paper_value": value, "paper_unit": "%", "operator": "<=", "rule_value": "10", "rule_unit": "%"}}  # fmt: skip
    d = _decide(rule, j, {1: f"15   Overpressure   %   {value}\n"})
    assert _calc(d)["compared"] == compared and CN.PAGE_TEXT in d["code"]


def test_a_unit_after_another_figure_is_never_read_as_the_next_number_s_unit():
    assert V.quoted_value(9, "Max. pressure 41.5 barg 9")["unit"] == ""
    assert V.quoted_value(40, "Flow m3/h 40")["unit"] == "m3/h"
    assert (
        V.quoted_value(5, "Length m 5")["unit"] == ""
    )  # a one-letter word is not read as a label's unit


@pytest.mark.parametrize(
    "quote, compared",
    [
        ("Review period: 15 working days", "pass"),
        ("Review period: 8 working days", "fail"),
        ("Review period: 15 working hours", None),  # same first word, another unit: never joined
        ("Review period: 15 working weeks", None),  # a calendar unit the unit code does not know: never joined either
        ("Review period: 15 days", None),  # calendar days are not working days
        ("Review within ten (10) working days of receipt", None),  # "within" is a bound: both sides of the limit
    ],
)  # fmt: skip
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
    assert {"pass": "pass", "fail": "fail"}.get(got["result"]) == compared
    j = {"label": "Question", "quote": quote, "page": 1,
         "numbers": {"paper_value": value, "paper_unit": "", "operator": ">=", "rule_value": "10", "rule_unit": ""}}  # fmt: skip
    assert not _verdict(_decide(rule, j, {1: quote + "\n"}))


def test_an_unknown_unit_word_the_same_on_both_sides_is_compared():
    rule = "The warranty shall be a minimum of 12 months."
    got = CN.compare_quoted(
        V.quoted_value("18", "Warranty: 18 months"), V.quoted_value("12", rule), rule
    )
    assert got["result"] == "pass"
    j = {"label": "Question", "quote": "Warranty: 18 months", "page": 1,
         "numbers": {"paper_value": "18", "paper_unit": "", "operator": ">=", "rule_value": "12", "rule_unit": ""}}  # fmt: skip
    assert (
        _calc(
            _decide(
                "The warranty shall be at least 12 months.",
                j,
                {1: "Warranty: 18 months\n"},
            )
        )["compared"]
        == "pass"
    )


@pytest.mark.parametrize(
    "rule, value, compared",
    [
        ("The pressure shall be equal to or less than 10 barg.", "10", "pass"),  # was read as strictly less
        ("The pressure shall be equal to or greater than 10 barg.", "10", "pass"),
        ("The pressure shall not be lower than 10 barg.", "9", "fail"),
        ("The pressure shall not be higher than 10 barg.", "9", "pass"),
        ("The pressure shall not be below 10 barg.", "12", "pass"),
        ("The pressure shall not be above 10 barg.", "12", "fail"),
    ],
)  # fmt: skip
def test_comparison_words_the_vocabulary_misread_are_read(rule, value, compared):
    j = {"label": "Question", "quote": f"Pressure: {value} barg", "page": 1,
         "numbers": {"paper_value": value, "paper_unit": "barg", "operator": "<=", "rule_value": "10", "rule_unit": "barg"}}  # fmt: skip
    assert (
        _calc(_decide(rule, j, {1: f"Pressure: {value} barg\n"}))["compared"]
        == compared
    )


# ------------------------------------------------------------------ "shall be <figure>": no direction of its own (sixth round)

HEAD_WORD_CASES = [
    ("The minimum design temperature shall be -29 °C.", "Design temperature   -20 °C", "-20", "°C"),
    ("The minimum design temperature shall be -29 °C.", "Minimum design temperature   -20 °C", "-20", "°C"),
    ("The maximum allowable working pressure shall be 20 barg.", "MAWP   15 barg", "15", "barg"),
    ("The minimum design metal temperature shall be -46 °C.", "MDMT   -29 °C", "-29", "°C"),
    ("The minimum wall thickness shall be 3 mm.", "Wall thickness   3.2 mm", "3.2", "mm"),
]  # fmt: skip


def _framed(row: str) -> dict[int, str]:
    return _page("Line size   2 in", row, "Outlet size   3 in")


def _numbers_for(rule: str, quote: str, v: str, unit: str, op: str) -> dict:
    from app import claims

    figure = claims.extract_measurements(rule)[0]
    return _judge(
        quote, v, unit, op, rule_value=figure.raw_value, rule_unit=figure.raw_unit
    )


@pytest.mark.parametrize("a10", [True, False])
@pytest.mark.parametrize("rule, row, v, unit", HEAD_WORD_CASES)
def test_a_rule_that_only_says_shall_be_is_never_a_code_verdict_on_any_setting(
    monkeypatch, a10, rule, row, v, unit
):
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", a10, raising=False)
    for op in (">=", "<="):  # whatever operator the AI read
        got = _decide(rule, _numbers_for(rule, row, v, unit, op), _framed(row))
        assert not _verdict(got)
    assert not _verdict(_no_numbers(rule, row, _framed(row)))
    got = _no_numbers(rule, row, _framed(row))
    assert CN.HEAD_WORD in got["code"] and _reason(got, rule) == "rule_head_word"


# ------------------------------------------------------------------ the twelfth round: NO PAGE TEXT EVER GIVES A PASS OR A FAIL

#: Every page layout the review rounds 2 to 11 of #2176 planted (words-only lines above, rows not named exactly, rows outside the
#: plain form, labels going on below, sub-rows, cases, limits of the same noun, siblings, second mentions on the same or another
#: page) AND the clean pages those rounds still decided (a well-formed table, a fresh row below, the single-mention page): built from
#: the round-11 tests' own parameters (invented values only).
CASES = json.loads(
    (Path(__file__).parent / "data" / "page_text_cases_2176.json").read_text(
        encoding="utf-8"
    )
)
#: Reviewer A's twelfth-round escapes of the one-mention rule (probe2176n): a label wrapped over two lines or broken by a hyphen,
#: abbreviations no table holds; with the clean control.
TWELFTH = [
    "Maximum design\ntemperature   250 °C", "Max. design   Body   A105\ntemperature   250 °C", "Maximum design tem-\nperature   250 °C",
    "Max. dsgn tmp.   250 °C", "Max. design T   250 °C", "Max. des. temp.   250 °C", "Max. D. temp.   250 °C",
    "Temperature (design, max)   250 °C", "Max design tempr.   250 °C", "Note 2: the maximum design\ntemperature is 250 °C.",
    "Body   A105",  # the control: one clean mention
]  # fmt: skip


def _pages(case: dict) -> dict[int, str]:
    return {int(k): v for k, v in case["pages"].items()}


def _limit_figure(rule: str) -> tuple[str, str] | None:
    from app import claims

    got = [
        m for m in claims.extract_measurements(rule) if m.raw_unit and m.raw_unit != "%"
    ]
    return (got[0].raw_value, got[0].raw_unit) if got else None


def _reference_line(case: dict) -> str | None:
    """The page line the AI would pair as the reference of a relative rule: one whose words before its figure name the reference."""
    shape = RLIM.parse(case["rule"])
    if not isinstance(shape, RLIM.Shape):
        return None
    for text in _pages(case).values():
        for line in text.splitlines():
            m = re.search(r"[-+]?\d", line)
            if (
                m
                and line != case["quote"]
                and RLIM.names(
                    re.sub(r"^\s*\d+\s+", "", line[: m.start()]), shape.reference
                )
            ):
                return line.strip()
    return None


def test_the_corpus_holds_every_round():
    rounds = {c["case"].split()[0] for c in CASES}
    assert (
        len(CASES) >= 200
        and {f"r{n}" for n in range(2, 12)} <= rounds
        and "clean" in rounds
    )


@pytest.mark.parametrize(
    "case", CASES, ids=[f"{i}-{c['case']}" for i, c in enumerate(CASES)]
)
def test_no_page_text_case_of_rounds_2_to_11_gives_a_pass_or_fail(case):
    rule, quote, pages = case["rule"], case["quote"], _pages(case)
    page = next(p for p, t in pages.items() if quote in t)
    d = _no_numbers(rule, quote, pages, page)
    # without the judge's pairing code's own read is recorded as a calculation with its figures, never a verdict (#2176 follow-up)
    assert not _verdict(d) and _calculation_or_none(d)
    figure = _limit_figure(rule)
    more = (
        {"rule_value": case["limit"] or figure[0], "rule_unit": figure[1]}
        if figure
        else {}
    )
    ref = _reference_line(case)
    if ref:
        more.update(
            limit_quote=ref, limit_page=next(p for p, t in pages.items() if ref in t)
        )
    d = _decide(
        rule,
        {**_judge(quote, case["value"], case["unit"], case["op"], page=page, **more)},
        pages,
    )
    assert not _verdict(d)
    assert (d["code_compare"] or {}).get("result") in (None, "calculated", "cannot")


@pytest.mark.parametrize("extra", TWELFTH)
def test_the_twelfth_round_escapes_and_their_clean_control_give_no_verdict(extra):
    rule, row = (
        "The design temperature shall not exceed 220 °C.",
        "Design temperature   200 °C",
    )
    pages = {
        1: "Line size   2 in\n"
        + row
        + "\nInlet size   2 in\nSpring   A105\n"
        + extra
        + "\n"
    }
    nums = {
        "paper_value": "200",
        "paper_unit": "°C",
        "operator": "<=",
        "rule_value": "220",
        "rule_unit": "°C",
    }
    d = _decide(
        rule, {"label": "Question", "quote": row, "page": 1, "numbers": nums}, pages
    )
    cmp_ = _calc(d)
    assert (
        cmp_["compared"] == "pass" and CN.PAGE_TEXT in d["code"]
    )  # code's arithmetic, the AI's pairing
    d = _no_numbers(rule, row, pages)
    # code's own read (no judge numbers): the same calculation with its figures, never a verdict (#2176 follow-up, review A)
    assert (
        not _verdict(d) and _calc(d)["compared"] == "pass" and CN.PAGE_TEXT in d["code"]
    )
    assert (
        d["label"] == "Question"
        and _reason(d, rule) is None
        and NC.REASONS["page_text"][0] == NC.PAIRING
    )


def test_a_picture_reading_or_an_unread_page_changes_nothing():
    """Text code does not read (a picture reading, an unread page) cannot make a value proven: none is."""
    rule, row = (
        "The design temperature shall not exceed 220 °C.",
        "Design temperature   200 °C",
    )
    for pages in ({1: row + "\n", 2: ""}, {1: row + "\n"}):
        d = _decide(rule, _numbers_for(rule, row, "200", "°C", "<="), pages)
        assert _calc(d)["compared"] == "pass"


# ------------------------------------------------------------------ the mark Round 2 requires: nothing writes it now


def test_no_line_carries_the_proven_mark_and_round_2_reuses_none():
    from app.aim_review import round2 as R2

    for d in (
        _decide(ABSOLUTE_RULE, _numbers_for(ABSOLUTE_RULE, "Set pressure   23 barg", "23", "barg", "<="), _framed("Set pressure   23 barg")),
        _no_numbers(ABSOLUTE_RULE, "Set pressure   23 barg", _framed("Set pressure   23 barg")),
    ):  # fmt: skip
        assert "plain" not in (d["code_compare"] or {}) and R2.code_limit([d]) is None


def test_with_the_switch_off_a_verdict_carries_no_mark_either(monkeypatch):
    from app.aim_review import round2 as R2

    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", False, raising=False)
    d = _decide(ABSOLUTE_RULE, _numbers_for(ABSOLUTE_RULE, "Set pressure   23 barg", "23", "barg", "<="), _framed("Set pressure   23 barg"))  # fmt: skip
    assert (
        _verdict(d) and "plain" not in d["code_compare"] and R2.code_limit([d]) is None
    )


def test_no_module_writes_the_proven_mark():
    """`rule_form.PLAIN_FORM` is read by Round 2 only; no module of the review package writes a "plain" key into a comparison (the
    table-cell change will, with its own review)."""
    root = Path(__file__).resolve().parents[1] / "app" / "aim_review"
    writers = [
        p.name
        for p in sorted(root.glob("*.py"))
        if re.search(r"""["']plain["']\s*:""", p.read_text(encoding="utf-8"))
    ]
    assert writers == []
    assert RF.PLAIN_FORM == 6


def test_the_label_words_are_only_names():
    """What is left of the page-row reading: a name's folded words, no row and no verdict."""
    assert (
        LW.fold("Max. allow. working pressure (barg):")
        == "maximum allowable working pressure"
    )
    assert LW.fold("MAWP") == "maximum allowable working pressure"
    assert (
        LW.fold("Design temperature (min)") == "design temperature (min)"
    )  # a limit word in brackets is never a unit
    assert sorted(n for n in dir(LW) if not n.startswith("_")) == ["NOTE_REF", "annotations", "bracket_unit", "fold", "printed_words", "re"]  # fmt: skip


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


def _calculation_or_none(d: dict) -> bool:
    """No comparison, or a calculation by code that keeps what code computed (`compared`) and says why it is no verdict."""
    cmp_ = d.get("code_compare")
    if cmp_ is None:
        return True
    return (
        cmp_.get("result") == "calculated"
        and cmp_.get("compared") in ("pass", "fail")
        and d["label"] == "Question"
        and CN.PAGE_TEXT in d["code"]
    )


# ------------------------------------------------------------------ round 13 (reviewers A and B): a computed result is never lost
_ROW = "Set pressure   23 barg"
_PAGES = {1: "Line size   2 in\n" + _ROW + "\nMAWP   20 barg\nOutlet size   3 in\n"}


def _judged(label: str, comment: str, rule: str, **more) -> dict:
    nums = {
        "paper_value": "23",
        "paper_unit": "barg",
        "operator": "<=",
        "rule_value": "22",
        "rule_unit": "barg",
        **more,
    }
    return S._decide(_item(rule), {"label": label, "quote": _ROW, "page": 1, "comment": comment, "numbers": nums},
                     Paper(paper_id="doc_r", pages=_PAGES), {}, "")  # fmt: skip


def _line(d: dict) -> dict:
    return {**d, "code_note": d["code"]}


@pytest.mark.parametrize("u7b", [True, False])
@pytest.mark.parametrize("local", [True, False])
@pytest.mark.parametrize("rule, more, limit", [
    (ABSOLUTE_RULE, {}, "22 barg"),
    (REL_RULE, {"limit_quote": "MAWP   20 barg", "limit_page": 1}, "22 barg (110 %"),
])  # fmt: skip
def test_a_computed_fail_keeps_code_s_figures_in_the_comment_and_is_sent(
    monkeypatch, u7b, local, rule, more, limit
):
    """B M1: 23 barg against "shall not exceed 22 barg" (or 110 % of 20 barg) with the AI's Met and "Complies.": code's sentence
    with both figures is the comment, the line is sent (never withheld as an unproven Met, on any engine), the AI's contrary
    words are kept whole in the team note (`formulas.CALC_REPLACED`), never a Pass or a Fail."""
    from app import aim_review
    from app.aim_review import budget
    from app.aim_review import formulas as FM
    from app.config import settings

    monkeypatch.setattr(settings, "aim_u7b_enabled", u7b, raising=False)
    monkeypatch.setattr(budget, "is_local", lambda: local)
    d = _judged("Met", "Complies.", rule, **more)
    cmp_ = _calc(d)
    assert cmp_["compared"] == "fail"
    assert (
        d["comment"].startswith("The stated 23 barg is above the ")
        and limit in d["comment"]
    )
    assert "Complies" not in d["comment"]
    assert aim_review.sendable(_line(d)) and aim_review.AI_MET_UNPROVEN not in d["code"]
    assert FM.replaced_of(d["code"]) == [
        {"kind": "replaced_calc", "before": "Complies."}
    ]
    other = _judged("Not met", "Above the limit.", rule, **more)
    assert other["comment"].endswith(" Above the limit.") and aim_review.sendable(
        _line(other)
    )


@pytest.mark.parametrize("label", ["Met", "Question", "AI opinion", "Not met"])
def test_a_computed_pass_on_a_held_limit_is_held_back_never_a_new_sent_row(label):
    """B S1: a computed pass under the AI's Met is on All points only (as main's Pass by code was never a comment): the client
    sheet gains no row. The AI's own Question, opinion or Not met stays sent as before: the client sheet loses no row either."""
    from app import aim_review

    pages = {1: _PAGES[1].replace("23 barg", "21 barg")}
    nums = {
        "paper_value": "21",
        "paper_unit": "barg",
        "operator": "<=",
        "rule_value": "22",
        "rule_unit": "barg",
    }
    d = S._decide(_item(ABSOLUTE_RULE), {"label": label, "quote": "Set pressure   21 barg", "page": 1, "comment": "Complies.",
                  "numbers": nums}, Paper(paper_id="doc_r", pages=pages), {}, "")  # fmt: skip
    assert _calc(d)["compared"] == "pass"
    held = label == "Met"
    assert (
        aim_review.sendable(_line(d)) is not held
        and d["code"].endswith(aim_review.PAPER_COMPARE_PASSED) is held
    )
    assert S.AI_SAID_NOT_MET not in d["code"] and d["label"] != "Met"


def test_the_editor_counts_a_computed_paper_pair_fail():
    """B S2 (plant Q9): the editor's `_code_failed` sees a computed fail of two paper values (a calculation now)."""
    from app.aim_review import editor as ED

    calc = {
        "result": "calculated",
        "compared": "fail",
        "read_from": "verified paper quotes",
    }
    assert ED._code_failed({"code_compare": calc, "code": ""})
    assert not ED._code_failed(
        {"code_compare": {**calc, "compared": "pass"}, "code": ""}
    )


def test_the_relative_path_changes_none_of_its_inputs_and_gives_one_answer():
    """B S4: no call changes the judge's numbers or the paper's pages, and the same inputs always compute the same limit."""
    import copy

    paper = Paper(paper_id="doc_r", pages=dict(_PAGES))
    seen = set()
    for _ in range(20):
        for label in ("Met", "Not met", "Question", "AI opinion"):
            nums = {"paper_value": "23", "paper_unit": "barg", "operator": "<=", "rule_value": "9", "rule_unit": "barg",
                    "limit_quote": "MAWP   20 barg", "limit_page": 1}  # fmt: skip
            j = {
                "label": label,
                "quote": _ROW,
                "page": 1,
                "comment": "c",
                "numbers": nums,
            }
            before = (copy.deepcopy(j), copy.deepcopy(paper.pages))
            d = S._decide(_item(REL_RULE), j, paper, {}, "")
            assert (j, paper.pages) == before
            seen.add(tuple(d["code_compare"]["computed"]))
    assert seen == {(22.0, "barg")}


def test_the_team_file_says_a_calculation_replaced_the_ai_s_words():
    from app.aim_review_sheet import cut_words

    words = cut_words({"kind": "replaced_calc", "before": "Complies."})
    assert (
        "calculation by code, to be checked" in words
        and '"Complies."' in words
        and "proven" not in words
    )
