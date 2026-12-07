"""DATASHEET NUMBERS COMPARED BY CODE WHERE THE RULE HAS A LIMIT (owner fault, 2 Dec 2026: "203 points, 0 compared by code").

"Pass, compared by code" / "Fail, compared by code" only when code holds a VERIFIED paper value and a VERIFIED rule limit in
compatible units; everything else stays a Question. Invented datasheet rows and invented rules only; no model, no network."""

from __future__ import annotations

import pytest

from app import aim_review_store as ST
from app.aim_review import code_numbers as CN
from app.aim_review import not_compared as NC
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
#: The orifice row closed below by a complete simple row: the layouts the earlier review rounds of #2176 still decided. With A10 on
#: no layout gives a Pass or a Fail by code (twelfth round); with it off, every one compares as main.
CLOSED_BELOW = Paper(
    paper_id="doc_inv_ds3",
    pages={
        1: "Inlet nozzle size :     40      mm\nOrifice diameter : 2.5 mm\nOutlet nozzle size : 50 mm\n"
    },
)
#: The same rows with the set pressure row under a value row (on PAGE it sits right under the sheet's title line).
UNDER_A_VALUE = Paper(
    paper_id="doc_inv_ds2",
    pages={1: "Inlet nozzle size :     40      mm\nSet pressure (barg) : 12\n"},
)


def _item(rule: str, **over) -> dict:
    return {"id": "C001", "book": "B1", "book_id": "b1", "clause": "5.1", "source": S.HELD, "topic": "invented topic",
            "what_to_check": "invented check", "rule_quote": rule, "applies_when": "always", "paper_fields": [],
            "paper_pages": [1], "kind": "limit", **over}  # fmt: skip


def _decide(
    rule: str, quote: str, numbers=None, label="Question", paper=PAPER, **over
) -> dict:
    j = {"id": "C001", "label": label, "field": "invented", "page": 1, "quote": quote, "comment": "Please confirm.",
         **({"numbers": numbers} if numbers else {}), **over}  # fmt: skip
    line = S._decide(_item(rule), j, paper, {}, "")
    line["shown"] = ST.shown_label(
        line["label"],
        line.get("code_compare"),
        line.get("deferred"),
        line.get("code") or "",
    )
    return line


BY_CODE = (ST.PASS_BY_CODE, ST.FAIL_BY_CODE)


# ---------------------------------------------------------------------------------------------------- units


@pytest.mark.usefixtures("comparison_only")
def test_code_reads_and_compares_when_the_judge_gave_no_numbers():
    """The switch-off path (as main): code reads the numbers itself and compares them."""
    for paper in (PAPER, UNDER_A_VALUE):
        got = _decide(
            "The set pressure shall not exceed 10 barg.",
            "Set pressure (barg) : 12",
            paper=paper,
        )
        assert got["shown"] == ST.FAIL_BY_CODE and CN.NOTE in got["code"]
        got = _decide(
            "The set pressure shall not exceed 15 barg.",
            "Set pressure (barg) : 12",
            paper=paper,
        )
        assert got["shown"] == ST.PASS_BY_CODE
    for paper in (PAPER, CLOSED_BELOW):
        got = _decide(
            "The orifice diameter shall be at least 3 mm.",
            "Orifice diameter : 2.5 mm",
            paper=paper,
        )
        assert got["shown"] == ST.FAIL_BY_CODE and CN.NOTE in got["code"]
    # sixth review round of #2176 (lead order, 7 Dec 2026): "The minimum X shall be 3 mm" gives no direction in the rule's own
    # words (a limit word opening an engineering name is part of the name: the minimum design metal temperature is a value), so
    # it is never a Pass or a Fail by code, on any setting; the AI's label stands
    got = _decide(
        "The minimum orifice diameter shall be 3 mm.", "Orifice diameter : 2.5 mm"
    )
    assert got["shown"] not in BY_CODE and CN.HEAD_WORD in got["code"]


def test_with_the_switch_on_a_value_read_from_page_text_is_never_a_pass_or_fail_by_code():
    """Review of #2176, twelfth round (lead decision): with A10 on (live) no layout of the page gives a Pass or a Fail by code, not
    even a clean row under a value row or over a complete one; the line says why (`CN.PAGE_TEXT`, a pairing reason). Thirteenth
    round: the figures code computed stay on the line as a calculation, and a computed fail is worded with both figures."""
    cases = [
        (
            "The set pressure shall not exceed 10 barg.",
            "Set pressure (barg) : 12",
            PAPER,
        ),
        (
            "The set pressure shall not exceed 15 barg.",
            "Set pressure (barg) : 12",
            UNDER_A_VALUE,
        ),
        (
            "The set pressure shall not exceed 150 psig.",
            "Set pressure (barg) : 12",
            UNDER_A_VALUE,
        ),
        (
            "The orifice diameter shall be at least 3 mm.",
            "Orifice diameter : 2.5 mm",
            CLOSED_BELOW,
        ),
        (
            "The orifice diameter shall be at least 3 mm.",
            "Orifice diameter : 2.5 mm",
            PAPER,
        ),
    ]
    for rule, quote, paper in cases:
        got = _decide(rule, quote, paper=paper)
        assert (
            got["shown"] not in BY_CODE
            and CN.PAGE_TEXT in got["code"]
            and CN.NOTE not in got["code"]
        )
        # thirteenth round (reviewers A and B): what code computed is kept as a calculation with its figures, never lost; a
        # calculation is code's own work, so the not-compared count gives it no reason
        cmp_ = got["code_compare"]
        assert cmp_["result"] == "calculated" and cmp_["compared"] in ("pass", "fail")
        assert (
            NC.reason(got, _item(rule)) is None
            and NC.REASONS["page_text"][0] == NC.PAIRING
        )
        if cmp_["compared"] == "fail":
            assert (
                got["comment"].startswith("The stated ")
                and "contractor to confirm the value" in got["comment"]
            )
    got = _decide(
        "The minimum orifice diameter shall be 3 mm.",
        "Orifice diameter : 2.5 mm",
        paper=CLOSED_BELOW,
    )
    assert got["shown"] not in BY_CODE and CN.HEAD_WORD in got["code"]


@pytest.mark.parametrize("result", ["pass", "fail"])
def test_with_the_switch_on_code_s_own_read_keeps_a_computed_pass_or_fail_as_a_calculation(
    monkeypatch, result
):
    """Review A of #2176 (should-fix A, thirteenth round): when code read the numbers itself (no judge numbers) and the method's
    comparison reached Pass or Fail, the result is never lost and never a verdict: a Question carrying a calculation by code with
    both figures and what it computed, the page-text reason in the notes."""
    from app.aim_review import budget

    monkeypatch.setattr(budget, "is_local", lambda: True)
    cmp_ = {"result": result, "operator": "<=", "paper_value": 12.0, "paper_unit": "barg", "rule_value": 10.0,
            "rule_unit": "barg", "why": "12 barg <= 10 barg: " + ("true" if result == "pass" else "false")}  # fmt: skip

    def compare(it, label, found, quote, tried, paper, deferred):
        tried.append("tried note")
        return ("Met" if result == "pass" else "Not met"), dict(cmp_)

    notes: list[str] = []
    got = CN.decided(_item("The set pressure shall not exceed 10 barg."), "Question", "Set pressure (barg) : 12", notes,
                     PAPER, False, compare)  # fmt: skip
    assert got is not None
    label, calc = got
    assert (
        label == "Question"
        and calc["result"] == "calculated"
        and calc["compared"] == result
    )
    assert (
        calc["paper_value"] == 12.0
        and calc["rule_value"] == 10.0
        and "12 barg <= 10 barg" in calc["why"]
    )
    assert CN.PAGE_TEXT in notes and "tried note" in notes


@pytest.mark.usefixtures("comparison_only")
def test_two_units_of_one_quantity_are_converted_by_the_apps_unit_code():
    # 12 barg is 174 psig: over a 150 psig limit, within a 200 psig one
    assert (
        _decide(
            "The set pressure shall not exceed 150 psig.",
            "Set pressure (barg) : 12",
            paper=UNDER_A_VALUE,
        )["shown"]
        == ST.FAIL_BY_CODE
    )
    assert (
        _decide(
            "The set pressure shall not exceed 200 psig.",
            "Set pressure (barg) : 12",
            paper=UNDER_A_VALUE,
        )["shown"]
        == ST.PASS_BY_CODE
    )
    got = _decide(
        "The orifice diameter shall be at least 3 mm.",
        "Orifice diameter : 2.5 mm",
        paper=CLOSED_BELOW,
    )
    assert got["shown"] == ST.FAIL_BY_CODE
    got = _decide(
        "The orifice diameter shall be at least 0.08 in.",
        "Orifice diameter : 2.5 mm",
        paper=CLOSED_BELOW,
    )
    assert got["shown"] == ST.PASS_BY_CODE  # 2.5 mm >= 2.03 mm
    # "The minimum orifice diameter shall be ..." states no direction of its own: never by code (sixth round of #2176)
    got = _decide(
        "The minimum orifice diameter shall be 0.08 in.", "Orifice diameter : 2.5 mm"
    )
    assert got["shown"] not in BY_CODE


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


@pytest.mark.usefixtures("comparison_only")
def test_not_less_than_and_a_range_and_a_bound():
    assert (
        _decide(
            "The set pressure shall be not less than 10 barg.",
            "Set pressure (barg) : 12",
            paper=UNDER_A_VALUE,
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


@pytest.mark.usefixtures("comparison_only")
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
        1: "Design pressure (see note 3) 12 barg\nFlow : 25 m3/h  Speed 1450 rpm\nGap : 30 mm\n"
    }
    assert (
        CN.beside_label("Design pressure", pages) == ""
    )  # words between the label and the figure
    assert CN.beside_label("Gap :", pages, "31") == ""  # the judge named another figure
    assert CN.beside_label("Gap :", pages, "30") == "Gap : 30 mm"
    assert (
        CN.beside_label("Gap :", pages) == "Gap : 30 mm"
    )  # one figure on the line: no value named is needed
    # another field printed beside the value on the same line: nothing is read, with or without the judge's value
    assert (
        CN.beside_label("Flow :", pages) == ""
        and CN.beside_label("Flow :", pages, "25") == ""
    )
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


# ---------------------------------------------------------------------------------------------------- review of #2103: qualifiers, fields


QUALIFIED = [
    "Set pressure : 8 barg (approx.)",
    "Set pressure : 8 barg approximately",
    "Set pressure : 8 barg approx",
    "Set pressure : 8 barg (by vendor)",
    "Set pressure : 8 barg, to be confirmed",
    "Set pressure : 8 barg (TBC by vendor)",
    "Set pressure : 12 barg (approx.)",
]


def _shown(line: dict) -> str:
    return ST.shown_label(
        line["label"],
        line.get("code_compare"),
        line.get("deferred"),
        line.get("code") or "",
    )


@pytest.mark.parametrize("line", QUALIFIED)
def test_a_cell_with_a_qualifier_on_its_line_is_never_read(line):
    """Review A, item 1: the label quoted alone must give what the whole line gives: a Question, never Pass or Fail by code."""
    paper = Paper(paper_id="doc_inv_q", pages={1: "Invented sheet\n" + line + "\n"})
    j = {
        "id": "C001",
        "label": "Question",
        "field": "f",
        "page": 1,
        "quote": "Set pressure :",
        "comment": "Please confirm.",
    }
    got = S._decide(
        _item("The set pressure shall not exceed 10 barg."), j, paper, {}, ""
    )
    assert _shown(got) not in BY_CODE and got["quote"] == "Set pressure :"
    whole = S._decide(
        _item("The set pressure shall not exceed 10 barg."),
        {**j, "quote": line},
        paper,
        {},
        "",
    )
    # quoted whole, the line gives no verdict either; a figure written beside a who-supplies note ("by vendor") is the one
    # exception, by the owner's decision of 18 Nov 2026 (a figure the contractor filled in is a stated value), quoted whole only
    assert _shown(whole) not in BY_CODE or line.endswith("(by vendor)")


def test_a_label_is_read_as_a_whole_word_and_two_places_must_agree():
    """Review A, item 2: "set pressure" is never read inside "Reset pressure"; two places that disagree read nothing."""
    pages = {1: "Reset pressure : 5 barg\nset pressure : 12 barg\n"}
    assert CN.beside_label("set pressure", pages) == "set pressure : 12 barg"
    pages = {1: "Set pressure : 5 barg\nNotes\nSet pressure : 12 barg\n"}
    assert CN.beside_label("Set pressure", pages) == ""
    pages = {1: "Set pressure : 12 barg\nNotes\nSet pressure : 12 barg\n"}
    assert CN.beside_label("Set pressure", pages) == "Set pressure : 12 barg"


@pytest.mark.usefixtures(
    "comparison_only"
)  # the field-name check of the switch-off path (switch on: never a verdict at all)
@pytest.mark.parametrize(
    ("rule", "quote"),
    [
        ("The maximum corrosion allowance shall be 3 mm.", "Wall : 3.2 mm"),
        ("The corrosion allowance shall not exceed 3 mm.", "Wall : 3.2 mm"),
        ("The set pressure shall not exceed 10 barg.", "Design pressure : 20 barg"),
    ],
)
def test_code_never_pairs_a_value_of_another_field(rule, quote):
    """Review A, item 3: the unit alone does not make the value the rule's: the paper's field label must name what it limits."""
    paper = Paper(paper_id="doc_inv_f", pages={1: quote + "\n"})
    j = {
        "id": "C001",
        "label": "Question",
        "field": "f",
        "page": 1,
        "quote": quote,
        "comment": "Please confirm.",
    }
    got = S._decide(_item(rule), j, paper, {}, "")
    # a rule that only says what the quantity "shall be" is stopped earlier, by its own words (`CN.HEAD_WORD`, #2176 sixth round)
    assert _shown(got) not in BY_CODE and (
        CN.OTHER_FIELD in got["code"] or CN.HEAD_WORD in got["code"]
    )


def test_the_subject_words_of_a_rule():
    assert CN.subject_words(
        "The set pressure of the device shall not exceed 10 barg."
    ) == {"set", "pressure"}
    # a limit word opening the subject is part of the quantity's name (#2176 sixth round): never dropped for a containment join
    assert CN.subject_words("The minimum orifice diameter shall be 3.2 mm.") == {
        "minimum",
        "orifice",
        "diameter",
    }
    assert CN.subject_words("No requirement here.") == set()


@pytest.mark.usefixtures("comparison_only")
def test_an_unmarked_pressure_against_a_marked_one_is_compared_only_when_the_reading_does_not_matter():
    """Review A, item 4: "bar" against "barg" is read both ways; a verdict stands only when both readings agree."""
    paper = Paper(
        paper_id="doc_inv_g",
        pages={1: "Set pressure : 10.5 bar\nInlet pressure : 2 bar\n"},
    )
    j = {
        "id": "C001",
        "label": "Question",
        "field": "f",
        "page": 1,
        "comment": "Please confirm.",
    }
    close = S._decide(
        _item("The set pressure shall not exceed 10 barg."),
        {**j, "quote": "Set pressure : 10.5 bar"},
        paper,
        {},
        "",
    )
    assert _shown(close) not in BY_CODE
    far = S._decide(
        _item("The inlet pressure shall not exceed 10 barg."),
        {**j, "quote": "Inlet pressure : 2 bar"},
        paper,
        {},
        "",
    )
    assert (
        _shown(far) == ST.PASS_BY_CODE
    )  # 2 bar is within 10 barg whether it is gauge or absolute


def test_a_requirement_with_a_second_figure_for_another_case_is_several_limits():
    """Review B: "3 mm for pipe and 5 mm for tanks" is two limits; code never compares against the first alone."""
    rule = "The minimum thickness shall be 3 mm for pipe and 5 mm for tanks."
    assert (
        len(CN.limits(rule)) == 2
        and CN.numbers(rule, "Wall thickness for tanks : 4 mm") is None
    )
    paper = Paper(paper_id="doc_inv_t", pages={1: "Wall thickness for tanks : 4 mm\n"})
    j = {
        "id": "C001",
        "label": "Question",
        "field": "f",
        "page": 1,
        "quote": "Wall thickness for tanks : 4 mm",
        "comment": "c",
    }
    assert _shown(S._decide(_item(rule), j, paper, {}, "")) not in BY_CODE
    # with the judge's numbers the comparison against 3 mm alone is refused too
    nums = {
        "paper_value": "4",
        "paper_unit": "mm",
        "operator": ">=",
        "rule_value": "3",
        "rule_unit": "mm",
    }
    got = S._decide(_item(rule), {**j, "numbers": nums}, paper, {}, "")
    assert _shown(got) not in BY_CODE and CN.SEVERAL_LIMITS in got["code"]
    # the same limit in two units counts once
    assert (
        len(CN.limits("The minimum orifice diameter shall be 3.2 mm (0.126 in).")) == 1
    )


def test_several_limits_counts_a_requirement_with_a_maximum_and_a_minimum():
    rule = "The maximum design pressure shall be 50 bar and the minimum 10 bar."
    figure = CN.with_requirement_op(rule, V.quoted_value("50", rule))
    assert figure["op"] == "<=" and CN.several_limits(rule, figure)
    assert CN.numbers(rule, "Design pressure : 5 bar") is None


# ---------------------------------------------------------------------------------------------------- follow-up of #2103


def test_the_judges_numbers_never_pair_with_one_of_a_maximum_and_a_minimum():
    """The judge-numbers path reads the rule's 10 bar (its own "minimum"); the 50 bar heads a requirement: two limits."""
    rule = "The maximum pressure shall be 50 bar and the minimum 10 bar."
    ten = V.quoted_value("10", rule)
    assert ten["op"] == ">=" and CN.several_limits(rule, ten)
    paper = Paper(paper_id="doc_inv_mm", pages={1: "Pressure : 60 bar\n"})
    nums = {
        "paper_value": "60",
        "paper_unit": "bar",
        "operator": ">=",
        "rule_value": "10",
        "rule_unit": "bar",
    }
    j = {
        "id": "C001",
        "label": "Question",
        "field": "f",
        "page": 1,
        "quote": "Pressure : 60 bar",
        "comment": "c",
        "numbers": nums,
    }
    got = S._decide(_item(rule), j, paper, {}, "")
    assert _shown(got) not in BY_CODE and CN.SEVERAL_LIMITS in got["code"]


def test_a_cell_is_never_read_when_its_line_leaves_the_value_open(monkeypatch):
    """Defence in depth: `_cell` asks `blank_markers.value_left_open` of the line itself (the separators-only rule already refuses
    every open marker known today); a line the marker list calls open is never read."""
    from app import blank_markers

    pages = {1: "Gap : 30 mm\n"}
    assert CN.beside_label("Gap :", pages) == "Gap : 30 mm"
    monkeypatch.setattr(blank_markers, "value_left_open", lambda text: True)
    assert CN.beside_label("Gap :", pages) == ""


def test_a_value_left_open_is_never_read_beside_its_label():
    """Defence in depth: `cell_quote` keeps the quote unchanged for a value the judge or code found left open."""
    item = _item("The gap shall not exceed 40 mm.")
    notes: list[str] = []
    assert CN.cell_quote(
        item, None, "Gap :", "Gap : 30 mm\n", False, notes
    ) == "Gap : 30 mm" and notes == [CN.BESIDE]
    notes = []
    assert (
        CN.cell_quote(item, None, "Gap :", "Gap : 30 mm\n", True, notes) == "Gap :"
        and notes == []
    )


def test_a_subject_of_more_than_six_words_before_shall_be_gives_no_operator():
    """The requirement head reads at most six subject words (the safe side): a longer subject is left to the judge."""
    six = "The minimum one two three four five shall be 3 mm."
    seven = "The minimum one two three four five six seven shall be 3 mm."
    assert CN.with_requirement_op(six, V.quoted_value("3", six))["op"] == ">="
    assert not CN.with_requirement_op(seven, V.quoted_value("3", seven)).get("op")


CROWDED = [
    # a subject of more than six words: not a requirement head, yet two limits (reviewer B, #2121)
    "The maximum allowable working pressure of valves in Class 300 shall be 50 bar and the minimum 10 bar.",
    # two limits written with their own words (reviewer A, #2121)
    "The set pressure shall not exceed 50 bar and shall not be below 10 bar.",
]


@pytest.mark.parametrize("rule", CROWDED)
def test_two_figures_of_one_quantity_in_a_sentence_of_limits_are_several_limits_on_both_paths(
    rule,
):
    # the code-read path: never one limit
    assert (
        len(CN.limits(rule)) >= 2
        and CN.numbers(rule, "Working pressure : 60 bar") is None
    )
    # the judge-numbers path: whichever figure the judge names, the rule holds several limits
    for value in ("50", "10"):
        figure = CN.with_requirement_op(rule, V.quoted_value(value, rule))
        assert CN.several_limits(rule, figure), value
    paper = Paper(paper_id="doc_inv_cr", pages={1: "Working pressure : 60 bar\n"})
    nums = {
        "paper_value": "60",
        "paper_unit": "bar",
        "operator": ">=",
        "rule_value": "10",
        "rule_unit": "bar",
    }
    j = {"id": "C001", "label": "Question", "field": "f", "page": 1, "quote": "Working pressure : 60 bar", "comment": "c",
         "numbers": nums}  # fmt: skip
    got = S._decide(_item(rule), j, paper, {}, "")
    assert _shown(got) not in BY_CODE


def test_a_single_limit_in_a_long_subject_is_still_one_limit():
    """What the code does today, unchanged: a long subject reads one limit when its own words give the operator ("not exceed")."""
    rule = "The maximum allowable working pressure of valves in Class 300 shall not exceed 50 bar."
    found = CN.limits(rule)
    assert len(found) == 1 and found[0].comparator == "<="
    assert (
        CN.numbers(
            rule, "Maximum allowable working pressure of valves in Class 300 : 40 bar"
        )["rule_value"]
        == "50"
    )
    # the same limit written in two units is still one limit
    assert len(CN.limits("The set pressure shall not exceed 10 barg (145 psig).")) == 1
