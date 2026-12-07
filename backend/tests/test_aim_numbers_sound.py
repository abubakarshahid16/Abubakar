"""Code's numerical comparison of the general review gives Pass or Fail only when the comparison is sound; anything code cannot
soundly compare is a Question ("cannot"). One test per defect of the independent probe (D1 to D4, C1, C2) and a sneaky variant
each. Every value, unit word and sentence here is invented."""

from __future__ import annotations

import pytest

from app.aim_review import code_numbers as CN
from app.aim_review import steps as S
from app.aim_review import verify as V
from app.aim_review.paper import Paper

BOOKS = {"B01": {"alias": "B01", "book": "doc_b", "identifier": "QX-STD-101"}}


def _decide(
    line: str,
    rule: str,
    pv: str,
    pu: str,
    rv: str,
    ru: str,
    op: str = "<=",
    label: str = "Met",
) -> dict:
    """A held limit item judged on a one-line invented paper, with the judge's numbers."""
    paper = Paper(paper_id="doc_p", pages={1: line + "\n"})
    it = {
        "id": "C001",
        "book": "B01",
        "clause": "4.1",
        "source": S.HELD,
        "topic": "t",
        "kind": "limit",
        "rule_quote": rule,
    }
    j = {
        "label": label,
        "quote": line,
        "page": 1,
        "numbers": {
            "paper_value": pv,
            "paper_unit": pu,
            "operator": op,
            "rule_value": rv,
            "rule_unit": ru,
        },
    }
    return S._decide(it, j, paper, BOOKS, "")


def _result(d: dict):
    return (d.get("code_compare") or {}).get("result")


HARD_MAX = "Hardness of the invented part shall not exceed 22 HRC."


# ------------------------------------------------------------------ D1: unit words code does not know


@pytest.mark.parametrize(
    "line, pv, pu",
    [
        ("Hardness of the invented part: 30 HRB at the face", "30", "HRB"),
        ("Hardness of the invented part: 200 HB at the face", "200", "HB"),
        # the sneaky variant: a Vickers figure far above the Rockwell C number
        ("Hardness of the invented part: 250 HV at the face", "250", "HV"),
        # and one far below it (a wrong Pass, not only a wrong Fail)
        ("Hardness of the invented part: 15 HV at the face", "15", "HV"),
    ],
)
def test_d1_unknown_scales_are_never_compared_as_plain_numbers(line, pv, pu):
    d = _decide(line, HARD_MAX, pv, pu, "22", "HRC")
    assert d["label"] == "Question"
    assert _result(d) == "cannot"
    assert "unit words" in d["code"]


def test_d1_a_bare_figure_against_a_unit_word_is_not_compared():
    d = _decide("Hardness of the invented part: 30 at the face", HARD_MAX, "30", "", "22", "HRC")  # fmt: skip
    assert d["label"] == "Question" and _result(d) == "cannot"


@pytest.mark.parametrize("value, label", [("20", "Met"), ("25", "Not met"), ("22", "Met")])  # fmt: skip
@pytest.mark.usefixtures("comparison_only")
def test_d1_the_same_unknown_spelling_on_both_sides_is_still_compared_as_written(
    value, label
):
    d = _decide(f"Hardness of the invented part: {value} HRC at the face", HARD_MAX, value, "HRC", "22", "HRC")  # fmt: skip
    assert d["label"] == label
    assert _result(d) in ("pass", "fail")


@pytest.mark.usefixtures("comparison_only")
def test_d1_a_count_in_one_word_on_both_sides_is_still_compared():
    d = _decide(
        "Count of the invented bolts: 8 pieces",
        "There shall be at least 6 pieces per joint.",
        "8",
        "pieces",
        "6",
        "pieces",
        ">=",
    )
    assert d["label"] == "Met" and _result(d) == "pass"


# ------------------------------------------------------------------ D2: a rule with two limits

BAND = "The invented pressure shall be maximum 20 bar and minimum 10 bar."


@pytest.mark.parametrize(
    "paper, rv, op",
    [
        (
            "5",
            "20",
            "<=",
        ),  # broken on the lower side, the AI compared the upper limit: was a Pass
        (
            "25",
            "10",
            ">=",
        ),  # broken on the upper side, the AI compared the lower limit: was a Pass
        ("15", "20", "<="),  # inside the band: one side never proves it
    ],
)
def test_d2_a_rule_with_two_limits_never_passes_from_one_side(paper, rv, op):
    d = _decide(f"Working pressure of the invented item: {paper} bar", BAND, paper, "bar", rv, "bar", op)  # fmt: skip
    assert d["label"] == "Question"
    assert _result(d) == "cannot"
    assert "more than one limit" in d["code"]


def test_d2_a_two_limit_rule_written_after_the_numbers_is_also_seen():
    rule = "The invented pressure shall be 20 bar or less and 10 bar or more."
    d = _decide("Working pressure of the invented item: 5 bar", rule, "5", "bar", "20", "bar")  # fmt: skip
    assert d["label"] == "Question" and _result(d) == "cannot"


@pytest.mark.usefixtures("comparison_only")
def test_d2_one_limit_and_another_quantity_is_still_one_limit():
    rule = "The invented pressure shall not exceed 20 bar at a temperature of minimum 10 degC."
    d = _decide("Working pressure of the invented item: 25 bar", rule, "25", "bar", "20", "bar")  # fmt: skip
    assert d["label"] == "Not met" and _result(d) == "fail"


# ------------------------------------------------------------------ D3: the paper's own qualifier

P_MAX = "The invented pressure shall not exceed 20 bar."


@pytest.mark.parametrize("written", ["approx. 20", "about 20", "approximately 20", "~20", "ca. 20"])  # fmt: skip
def test_d3_an_approximate_paper_figure_is_never_compared(written):
    d = _decide(f"Working pressure of the invented item: {written} bar", P_MAX, "20", "bar", "20", "bar")  # fmt: skip
    assert d["label"] == "Question"
    assert _result(d) == "cannot"
    assert "approximate" in d["code"]


@pytest.mark.usefixtures("comparison_only")
def test_d3_a_paper_figure_above_a_maximum_can_never_pass():
    d = _decide("Working pressure of the invented item: > 20 bar", P_MAX, "20", "bar", "20", "bar")  # fmt: skip
    assert d["label"] == "Not met" and _result(d) == "fail"


@pytest.mark.usefixtures("comparison_only")
def test_d3_a_paper_figure_below_a_bound_under_the_maximum_passes():
    d = _decide("Working pressure of the invented item: < 10 bar", P_MAX, "10", "bar", "20", "bar")  # fmt: skip
    assert d["label"] == "Met" and _result(d) == "pass"


@pytest.mark.parametrize("written, value", [("> 10", "10"), ("< 30", "30"), ("<= 20", "20")])  # fmt: skip
@pytest.mark.usefixtures("comparison_only")
def test_d3_a_paper_bound_that_allows_values_on_both_sides_is_a_question(
    written, value
):
    d = _decide(f"Working pressure of the invented item: {written} bar", P_MAX, value, "bar", "20", "bar")  # fmt: skip
    if written == "<= 20":  # every value up to 20 is within a maximum of 20: sound
        assert d["label"] == "Met" and _result(d) == "pass"
        return
    assert d["label"] == "Question" and _result(d) == "cannot"


@pytest.mark.usefixtures("comparison_only")
def test_d3_a_paper_minimum_exactly_at_the_rules_minimum_passes():
    d = _decide(
        "Working pressure of the invented item: >= 10 bar",
        "The invented pressure shall be not less than 10 bar.",
        "10",
        "bar",
        "10",
        "bar",
        ">=",
    )
    assert d["label"] == "Met" and _result(d) == "pass"


@pytest.mark.usefixtures("comparison_only")
def test_d3_a_strict_paper_bound_at_a_strict_rule_limit():
    # "> 10" against "more than 10": every value the paper allows is above 10
    d = _decide(
        "Working pressure of the invented item: > 10 bar",
        "The invented pressure shall be more than 10 bar.",
        "10",
        "bar",
        "10",
        "bar",
        ">",
    )
    assert d["label"] == "Met" and _result(d) == "pass"


# ------------------------------------------------------------------ D4: an unmarked pressure is read as gauge, and said


@pytest.mark.usefixtures("comparison_only")
def test_d4_gauge_against_an_unmarked_pressure_says_it_was_read_as_gauge():
    # 2 Dec 2026 (review of #2103): an unmarked pressure is read as gauge only when reading it as absolute gives the same answer;
    # 10 barg (145 psig) against 150 psi passes as gauge but not as absolute (about 135 psig): code does not guess, a Question
    d = _decide(
        "Working pressure of the invented item: 10 barg",
        "The invented pressure shall not exceed 150 psi.",
        "10",
        "barg",
        "150",
        "psi",
    )
    assert d["label"] == "Question" and _result(d) == "cannot"
    assert d["code_compare"]["why"] == CN.REFERENCES
    # 5 barg (73 psig) is within 150 psi read either way: compared, and said
    d = _decide(
        "Working pressure of the invented item: 5 barg",
        "The invented pressure shall not exceed 150 psi.",
        "5",
        "barg",
        "150",
        "psi",
    )
    assert d["label"] == "Met" and _result(d) == "pass"
    assert "read as gauge" in d["code_compare"]["why"]


@pytest.mark.usefixtures("comparison_only")
def test_d4_an_unmarked_paper_pressure_against_a_gauge_limit_says_it_too():
    d = _decide(
        "Working pressure of the invented item: 12 bar",
        "The invented pressure shall not exceed 10 barg.",
        "12",
        "bar",
        "10",
        "barg",
    )
    assert d["label"] == "Not met" and _result(d) == "fail"
    assert "read as gauge" in d["code_compare"]["why"]
    # the firm comment never calls it gauge against absolute
    assert "gauge against absolute" not in d["comment"]


@pytest.mark.usefixtures("comparison_only")
def test_d4_two_unmarked_pressures_carry_no_gauge_note():
    d = _decide(
        "Working pressure of the invented item: 145 psi",
        "The invented pressure shall not exceed 10 bar.",
        "145",
        "psi",
        "10",
        "bar",
    )
    assert d["label"] == "Met"
    assert "gauge" not in d["code_compare"]["why"]


# ------------------------------------------------------------------ C1: the inch mark


@pytest.mark.usefixtures("comparison_only")
def test_c1_the_inch_mark_after_a_number_is_read_as_inches():
    over = _decide(
        'Nominal size of the invented item: 2" bore',
        "The invented size shall not exceed 50 mm.",
        "2",
        '"',
        "50",
        "mm",
    )
    assert over["label"] == "Not met" and _result(over) == "fail"  # 2 in is 50.8 mm
    under = _decide(
        'Nominal size of the invented item: 2" bore',
        "The invented size shall not exceed 60 mm.",
        "2",
        "in",
        "60",
        "mm",
    )
    assert under["label"] == "Met" and _result(under) == "pass"


@pytest.mark.parametrize("quote", ['Invented class: "2" grade', 'Invented size: 1/2" bore', 'Invented size: 1-1/2" bore'])  # fmt: skip
def test_c1_a_quoted_number_or_a_fraction_is_never_read_as_whole_inches(quote):
    got = V.quoted_value("2", quote)
    assert got is None or got["unit"] != "in"


# ------------------------------------------------------------------ C2: a tried comparison keeps code's reason


def test_c2_a_question_code_could_not_compare_keeps_codes_reason():
    d = _decide("Hardness of the invented part: 30 HRB at the face", HARD_MAX, "30", "HRB", "22", "HRC", label="Question")  # fmt: skip
    assert d["label"] == "Question"
    assert "code could not compare" in d["code"]
    assert "unit words" in d["code"]
    assert "invented part" not in d["code"]  # no paper text in the reason


def test_c2_an_ai_opinion_whose_value_is_not_in_the_quote_keeps_the_reason():
    d = _decide("Working pressure of the invented item: 12 bar", P_MAX, "15", "bar", "20", "bar", label="AI opinion")  # fmt: skip
    assert d["label"] == "AI opinion"
    assert "the paper value is not in the verified quote" in d["code"]


@pytest.mark.usefixtures("comparison_only")
def test_c2_a_question_code_could_decide_is_still_decided():
    d = _decide("Working pressure of the invented item: 25 bar", P_MAX, "25", "bar", "20", "bar", label="Question")  # fmt: skip
    assert d["label"] == "Not met" and _result(d) == "fail"


# ------------------------------------------------------------------ sound comparisons stay as they were


@pytest.mark.parametrize(
    "line, rule, pv, pu, rv, ru, op, label",
    [
        ("Working pressure of the invented item: 12 bar", P_MAX, "12", "bar", "20", "bar", "<=", "Met"),
        ("Working pressure of the invented item: 25 bar", P_MAX, "25", "bar", "20", "bar", "<=", "Not met"),
        ("Working pressure of the invented item: 20 bar", P_MAX, "20", "bar", "20", "bar", "<=", "Met"),
        ("Working pressure of the invented item: 20 bar", "The invented pressure shall be less than 20 bar.", "20", "bar", "20", "bar", "<", "Not met"),
        ("Working pressure of the invented item: 20 bar", "The invented pressure shall be more than 20 bar.", "20", "bar", "20", "bar", ">", "Not met"),
        ("Working pressure of the invented item: 20 bar", "The invented pressure shall be at least 20 bar.", "20", "bar", "20", "bar", ">=", "Met"),
        ("Working pressure of the invented item: 250 psi", P_MAX, "250", "psi", "20", "bar", "<=", "Met"),
        ("Working pressure of the invented item: 3 MPa", P_MAX, "3", "MPa", "20", "bar", "<=", "Not met"),
        ("Working pressure of the invented item: 1500 kPa", P_MAX, "1500", "kPa", "20", "bar", "<=", "Met"),
        ("Wall of the invented item: 0.5 in", "The invented wall shall be at least 10 mm.", "0.5", "in", "10", "mm", ">=", "Met"),
        ("Working pressure of the invented item: 20 bara", "The invented pressure shall not exceed 25 barg.", "20", "bara", "25", "barg", "<=", "Met"),
    ],
)  # fmt: skip
@pytest.mark.usefixtures("comparison_only")
def test_sound_comparisons_keep_their_verdict(line, rule, pv, pu, rv, ru, op, label):
    d = _decide(line, rule, pv, pu, rv, ru, op)
    assert d["label"] == label
    assert _result(d) == {"Met": "pass", "Not met": "fail"}[label]


@pytest.mark.parametrize("value, label", [("12", "Met"), ("25", "Not met")])
def test_with_a10_on_the_same_comparison_is_never_a_verdict(monkeypatch, value, label):
    """Review of #2176, twelfth round (lead decision): the comparison above stays code's arithmetic, but with A10 on (live) it is
    never a Pass or a Fail, on any row: a calculation by code, the AI's pairing, to be checked (`compared` keeps the result)."""
    from app.config import settings

    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", True, raising=False)
    for line in (
        f"Working pressure of the invented item: {value} bar",
        f"Invented pressure: {value} bar",
    ):
        d = _decide(line, P_MAX, value, "bar", "20", "bar")
        assert d["label"] == "Question" and _result(d) == "calculated"
        assert (
            d["code_compare"]["compared"] == {"Met": "pass", "Not met": "fail"}[label]
        )


def test_a_missing_value_stays_a_question():
    d = _decide("Working pressure of the invented item: TBA", P_MAX, "20", "bar", "20", "bar")  # fmt: skip
    assert d["label"] == "Question" and d["code_compare"] is None


# ================================================================== round 2: the independent reviewer's refusals
# Each case reproduced first through `steps._decide` -> `steps._numbers` (or the paper-against-paper path). Invented values.

P_MIN = "The invented pressure shall be not less than 20 bar."


def _q(d: dict) -> bool:
    """A Question with code's "cannot": no Pass and no Fail."""
    return d["label"] == "Question" and _result(d) == "cannot"


# ------------------------------------------------------------------ 1: a bare limit is a limit of the same quantity


@pytest.mark.parametrize(
    "rule",
    [
        "The invented pressure minimum 10 and maximum 20 bar.",
        "The invented pressure not less than 10, and not more than 20 bar.",
    ],
)  # fmt: skip
def test_r1_a_bare_number_with_its_own_operator_counts_as_a_second_limit(rule):
    d = _decide("Working pressure of the invented item: 5 bar", rule, "5", "bar", "20", "bar")  # fmt: skip
    assert _q(d)
    assert "more than one limit" in d["code"]


# ------------------------------------------------------------------ 2: the paper's own comparator words


@pytest.mark.parametrize(
    "written, value, rule, op",
    [
        ("above 15", "15", P_MAX, "<="),
        ("over 15", "15", P_MAX, "<="),
        ("exceeding 15", "15", P_MAX, "<="),
        ("below 25", "25", P_MIN, ">="),
        ("up to 25", "25", P_MAX, "<="),
        ("nominal 25", "25", P_MAX, "<="),
        ("typical 15", "15", P_MAX, "<="),
        ("typically 15", "15", P_MAX, "<="),
    ],
)  # fmt: skip
def test_r2_a_paper_comparator_word_is_never_read_as_an_exact_value(
    written, value, rule, op
):
    d = _decide(f"Working pressure of the invented item: {written} bar", rule, value, "bar", "20", "bar", op)  # fmt: skip
    assert _q(d)


def test_r2_a_trailing_plus_is_a_lower_bound():
    d = _decide("Working pressure of the invented item: 15 bar+", P_MAX, "15", "bar", "20", "bar")  # fmt: skip
    assert _q(d)


@pytest.mark.parametrize(
    "written, value, rule, op, label",
    [
        (
            "above 25",
            "25",
            P_MAX,
            "<=",
            "Not met",
        ),  # every value above 25 breaks a maximum of 20
        (
            "below 15",
            "15",
            P_MIN,
            ">=",
            "Not met",
        ),  # every value below 15 breaks a minimum of 20
        (
            "up to 15",
            "15",
            P_MAX,
            "<=",
            "Met",
        ),  # every value up to 15 is within a maximum of 20
    ],
)
@pytest.mark.usefixtures("comparison_only")
def test_r2_a_paper_comparator_word_is_decided_when_sound_whatever_the_true_value(
    written, value, rule, op, label
):
    d = _decide(f"Working pressure of the invented item: {written} bar", rule, value, "bar", "20", "bar", op)  # fmt: skip
    assert d["label"] == label


@pytest.mark.usefixtures("comparison_only")
def test_r2_a_comparator_after_an_unknown_unit_word_is_read():
    d = _decide("Hardness of the invented part: 15 HRC min", HARD_MAX, "15", "HRC", "22", "HRC")  # fmt: skip
    assert _q(d)
    sound = _decide("Hardness of the invented part: 25 HRC min", HARD_MAX, "25", "HRC", "22", "HRC")  # fmt: skip
    assert sound["label"] == "Not met"


@pytest.mark.usefixtures("comparison_only")
def test_r2_a_count_with_minimum_after_its_word():
    loose = _decide(
        "Paint of the invented part: 4 coats minimum",
        "There shall be at most 5 coats.",
        "4",
        "coats",
        "5",
        "coats",
    )
    assert _q(loose)
    sound = _decide(
        "Paint of the invented part: 4 coats minimum",
        "There shall be at most 3 coats.",
        "4",
        "coats",
        "3",
        "coats",
    )
    assert sound["label"] == "Not met"


# ------------------------------------------------------------------ 3: a scale word before the number

HARD_BEFORE = "Hardness HRC max 22"


@pytest.mark.parametrize("value", ["30", "20"])  # fmt: skip
def test_r3_different_scale_words_before_the_numbers_are_not_compared(value):
    d = _decide(f"Hardness HRB: {value}", HARD_BEFORE, value, "", "22", "")
    assert _q(d)
    assert "unit words" in d["code"]


def test_r3_a_scale_word_before_against_a_unit_word_after():
    assert _q(_decide("Hardness HRB: 20", HARD_MAX, "20", "", "22", "HRC"))


@pytest.mark.parametrize("value, label", [("20", "Met"), ("25", "Not met")])  # fmt: skip
@pytest.mark.usefixtures("comparison_only")
def test_r3_the_same_scale_word_before_and_after_is_compared(value, label):
    assert _decide(f"Hardness HRC: {value}", HARD_BEFORE, value, "", "22", "")["label"] == label  # fmt: skip
    assert _decide(f"Hardness HRC: {value}", HARD_MAX, value, "", "22", "HRC")["label"] == label  # fmt: skip


# ------------------------------------------------------------------ 4: one end of a paper range


@pytest.mark.parametrize(
    "written, value",
    [
        ("10-30", "10"),
        ("10-30", "30"),
        ("10 - 30", "10"),
        ("10 to 30", "10"),
        ("10...30", "10"),
        ("10" + chr(8211) + "30", "10"),
    ],
)  # fmt: skip
def test_r4_one_end_of_a_range_is_never_compared_alone(written, value):
    assert _q(_decide(f"Working pressure of the invented item: {written} bar", P_MAX, value, "bar", "20", "bar"))  # fmt: skip


@pytest.mark.parametrize(
    "written, value, label",
    [
        ("10-15", "10", "Met"),
        ("10-15", "15", "Met"),
        ("25-30", "25", "Not met"),
    ],
)  # fmt: skip
@pytest.mark.usefixtures("comparison_only")
def test_r4_a_range_wholly_within_or_wholly_outside_is_decided(written, value, label):
    d = _decide(f"Working pressure of the invented item: {written} bar", P_MAX, value, "bar", "20", "bar")  # fmt: skip
    assert d["label"] == label


# ------------------------------------------------------------------ 5: paper against paper

PP_RULE = "The invented set pressure shall not exceed the allowed pressure of the invented item."
PP_LIMIT = "Allowed pressure of the invented item: 20 bar"


def _paper_pair(written: str, value: str) -> dict:
    line = f"Set pressure of the invented valve: {written} bar"
    paper = Paper(paper_id="doc_pp", pages={1: line + "\n", 2: PP_LIMIT + "\n"})
    it = {
        "id": "C001",
        "book": "B01",
        "clause": "4.1",
        "source": S.HELD,
        "topic": "t",
        "kind": "limit",
        "rule_quote": PP_RULE,
    }
    j = {"label": "Met", "quote": line, "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": value, "paper_unit": "bar", "operator": "<=", "rule_value": "20", "rule_unit": "bar",
                     "limit_quote": PP_LIMIT, "limit_page": 2}}  # fmt: skip
    return S._decide(it, j, paper, BOOKS, "")


@pytest.mark.parametrize("written, value", [("approx. 12", "12"), ("10-30", "10"), ("above 12", "12"), ("nominal 25", "25")])  # fmt: skip
def test_r5_an_unsound_paper_pair_neither_holds_back_nor_writes_codes_sentence(
    written, value
):
    d = _paper_pair(written, value)
    assert _q(d)
    assert "paper_compare_passed" not in d["code"]
    assert d["comment"] == "the model's words"


def test_r5_different_unknown_words_on_a_paper_pair_are_not_compared():
    line = "Allowed hardness of the invented item: 22 HRC"
    paper = Paper(paper_id="doc_pp", pages={1: "Hardness of the invented valve: 30 HRB\n", 2: line + "\n"})  # fmt: skip
    it = {"id": "C001", "book": "B01", "clause": "4.1", "source": S.HELD, "topic": "t", "kind": "limit",
          "rule_quote": "The invented hardness shall not exceed the allowed hardness of the invented item."}  # fmt: skip
    j = {"label": "Met", "quote": "Hardness of the invented valve: 30 HRB", "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": "30", "paper_unit": "HRB", "operator": "<=", "rule_value": "22", "rule_unit": "HRC",
                     "limit_quote": line, "limit_page": 2}}  # fmt: skip
    d = S._decide(it, j, paper, BOOKS, "")
    assert _q(d) and d["comment"] == "the model's words"


@pytest.mark.parametrize("written, value, result", [("12", "12", "pass"), ("25", "25", "fail")])  # fmt: skip
def test_r5_a_sound_paper_pair_is_unchanged(written, value, result):
    d = _paper_pair(written, value)
    # a pairing of two paper values is a calculation by code (#2176, twelfth round): what code computed is kept in `compared`
    assert d["label"] == "AI opinion" and _result(d) == "calculated"
    assert d["code_compare"]["compared"] == result
    assert ("paper_compare_passed" in d["code"]) == (result == "pass")


# ------------------------------------------------------------------ 6: a closing quotation mark is not an inch mark


def test_r6_a_number_that_ends_a_quotation_is_not_inches():
    assert (
        V.quoted_value("16", 'Invented flange rated "PN 16" by the vendor')["unit"]
        != "in"
    )
    assert V.quoted_value("16", "Invented flange rated “PN 16” by the vendor")["unit"] != "in"  # fmt: skip


def test_r6_a_second_inch_mark_after_a_first_is_still_inches():
    assert V.quoted_value("3", 'Invented pipes: 2" and 3" bore')["unit"] == "in"


# ------------------------------------------------------------------ 7: a bare "max" on the paper against a field name


def test_r7_a_paper_figure_labelled_max_above_a_maximum_is_a_question():
    # "max 30 bar": the value is at most 30, so it may still be within 20: never a Fail
    assert _q(_decide("Working pressure of the invented item: max 30 bar", P_MAX, "30", "bar", "20", "bar"))  # fmt: skip


@pytest.mark.parametrize(
    "line, value, label",
    [
        ("Max working pressure 30 bar", "30", "Not met"),
        ("Max working pressure: 15 bar", "15", "Met"),
    ],
)  # fmt: skip
@pytest.mark.usefixtures("comparison_only")
def test_r7_a_field_name_with_max_is_a_stated_value_and_compared(line, value, label):
    assert _decide(line, P_MAX, value, "bar", "20", "bar")["label"] == label


# ------------------------------------------------------------------ sound cases of round 2 stay as they were


@pytest.mark.parametrize(
    "line, rule, pv, pu, rv, ru, op, label",
    [
        ("Working pressure of the invented item: 1,500 kPa", P_MAX, "1,500", "kPa", "20", "bar", "<=", "Met"),
        ("Working pressure of the invented item: 2,5 bar", "The invented pressure shall not exceed 2 bar.", "2,5", "bar", "2", "bar", "<=", "Not met"),
        ("Moisture of the invented item: 5 %", "Moisture shall not exceed 10 %.", "5", "%", "10", "%", "<=", "Met"),
        ("Chloride of the invented item: 150 ppm", "Chloride shall not exceed 100 ppm.", "150", "ppm", "100", "ppm", "<=", "Not met"),
        ("Design temperature of the invented item: -29 degC", "The temperature shall be not less than -46 degC.", "-29", "degC", "-46", "degC", ">=", "Met"),
        ("Design temperature of the invented item: -50 degC", "The temperature shall be not less than -46 degC.", "-50", "degC", "-46", "degC", ">=", "Not met"),
        ("Design temperature of the invented item: 150 degF", "The temperature shall not exceed 100 degC.", "150", "degF", "100", "degC", "<=", "Met"),
    ],
)  # fmt: skip
@pytest.mark.usefixtures("comparison_only")
def test_r_sound_cases_keep_their_verdict(line, rule, pv, pu, rv, ru, op, label):
    assert _decide(line, rule, pv, pu, rv, ru, op)["label"] == label


# ================================================================== round 3: negations, two-unit ranges, "nom."

T_MIN = "The invented temperature shall be not less than -29 degC."


@pytest.mark.parametrize(
    "line, rule, pv, pu, rv, ru, op, label, bound",
    [
        ("Pressure not below 15 bar", P_MAX, "15", "bar", "20", "bar", "<=", "Question", ">= 15"),
        ("Pressure never below 15 bar", P_MAX, "15", "bar", "20", "bar", "<=", "Question", ">= 15"),
        ("Pressure not under 15 bar", P_MAX, "15", "bar", "20", "bar", "<=", "Question", ">= 15"),
        ("Pressure not over 25 bar", P_MIN, "25", "bar", "20", "bar", ">=", "Question", "<= 25"),
        ("Pressure not above 25 bar", P_MAX, "25", "bar", "20", "bar", "<=", "Question", "<= 25"),
        ("Temperature not below -40 degC", T_MIN, "-40", "degC", "-29", "degC", ">=", "Question", ">= -40"),
        # verdicts sound whatever the true value is, and the stored why states the true bound
        ("Pressure not below 25 bar", P_MAX, "25", "bar", "20", "bar", "<=", "Not met", ">= 25"),
        ("Pressure not over 15 bar", P_MIN, "15", "bar", "20", "bar", ">=", "Not met", "<= 15"),
        ("Temperature not below -20 degC", T_MIN, "-20", "degC", "-29", "degC", ">=", "Met", ">= -20"),
        ("Pressure never exceeding 15 bar", P_MAX, "15", "bar", "20", "bar", "<=", "Met", "<= 15"),
        ("Pressure no more than 15 bar", P_MAX, "15", "bar", "20", "bar", "<=", "Met", "<= 15"),
        ("Pressure no less than 25 bar", P_MAX, "25", "bar", "20", "bar", "<=", "Not met", ">= 25"),
    ],
)  # fmt: skip
@pytest.mark.usefixtures("comparison_only")
def test_r3_1_a_negation_flips_the_bound_and_the_why_states_it(
    line, rule, pv, pu, rv, ru, op, label, bound
):
    d = _decide(line, rule, pv, pu, rv, ru, op)
    assert d["label"] == label
    if label == "Question":
        assert _result(d) == "cannot"
    assert f"({bound} " in d["code_compare"]["why"]


@pytest.mark.parametrize(
    "line",
    # each was a verdict on the bound word alone: above 25 -> Fail, less than 15 -> Pass, below 15 -> Pass
    ["Pressure not necessarily above 25 bar", "Pressure never less than 15 bar", "Pressure not always below 15 bar"],
)  # fmt: skip
def test_r3_1_a_negation_code_does_not_fully_read_is_a_question(line):
    value = "25" if "25" in line else "15"
    assert _q(_decide(line, P_MAX, value, "bar", "20", "bar"))


def test_r3_1_a_negated_paper_pair_never_holds_a_comment_back():
    d = _paper_pair("not below 15", "15")
    assert (
        _q(d)
        and "paper_compare_passed" not in d["code"]
        and d["comment"] == "the model's words"
    )


@pytest.mark.parametrize(
    "line, value",
    [
        ("Pressure 10 bar to 30 bar", "10"),
        ("Pressure 10 bar - 30 bar", "10"),
        ("Pressure 10 barg to 30 barg", "10"),
        ("Pressure 10 bar to 30 bar", "30"),
    ],
)  # fmt: skip
def test_r3_2_a_range_with_the_unit_on_both_ends_is_a_range(line, value):
    unit = "barg" if "barg" in line else "bar"
    assert _q(_decide(line, P_MAX, value, unit, "20", "bar"))


@pytest.mark.parametrize("line, label", [("Pressure 10 bar to 15 bar", "Met"), ("Pressure 25 bar - 30 bar", "Not met")])  # fmt: skip
@pytest.mark.usefixtures("comparison_only")
def test_r3_2_a_two_unit_range_wholly_within_or_outside_is_decided(line, label):
    value = line.split()[1]
    assert _decide(line, P_MAX, value, "bar", "20", "bar")["label"] == label


@pytest.mark.usefixtures("comparison_only")
def test_r3_2_two_quantities_are_not_a_range():
    d = _decide("Rated 10 bar to 30 degC", P_MAX, "10", "bar", "20", "bar")
    assert d["label"] == "Met" and _result(d) == "pass"


@pytest.mark.parametrize("line", ["Pressure (nom.) 18 bar", "Pressure nom. 18 bar"])  # fmt: skip
def test_r3_3_nom_before_a_figure_is_approximate(line):
    assert _q(_decide(line, P_MAX, "18", "bar", "20", "bar"))


@pytest.mark.usefixtures("comparison_only")
def test_r3_3_a_following_nominal_parenthetical_does_not_mark_the_limit():
    rule = "The invented pressure shall not exceed 20 bar (nominal 18 bar)."
    d = _decide("Working pressure of the invented item: 25 bar", rule, "25", "bar", "20", "bar")  # fmt: skip
    assert d["label"] == "Not met" and _result(d) == "fail"


def test_r_a_rule_value_missing_from_the_rule_quote_stays_a_question():
    d = _decide(
        "Working pressure of the invented item: 12 bar",
        "The invented pressure shall not exceed the rated value.",
        "12",
        "bar",
        "20",
        "bar",
    )
    assert d["label"] == "Question" and d["code_compare"] is None


# ------------------------------------------------------------------ round 4 (reviewer, 30 Nov 2026): fail closed, never a false why

P20 = "The invented pressure shall not exceed 20 bar."


@pytest.mark.parametrize("line, pv, pu", [
    ("Pressure of the invented part 2.5 MPa - 1500 kPa", "2.5", "MPa"),
    ("Pressure of the invented part 10 bar to 3 MPa", "10", "bar"),
    ("Pressure of the invented part 100 psi - 30 bar", "100", "psi"),
    ("Pressure of the invented part non-exceeding 25 bar", "25", "bar"),
    ("Pressure of the invented part neither above 25 bar nor below 10 bar", "25", "bar"),
    ("Pressure of the invented part 25 bar, not more", "25", "bar"),
    ("Pressure of the invented part 15 bar or not less", "15", "bar"),
])  # fmt: skip
def test_r4_a_range_in_two_units_or_a_negation_code_does_not_read_is_a_question(
    line, pv, pu
):
    d = _decide(line, P20, pv, pu, "20", "bar")
    assert _q(d), (line, d["label"], _result(d))
    why = str((d.get("code_compare") or {}).get("why") or "")
    assert (
        "range (" not in why and "(>" not in why and "(<" not in why
    )  # no bound or range the paper does not state


def test_r4_a_spelt_minus_is_never_read_as_a_positive_figure():
    d = _decide("Temperature of the invented part minus 40 degC", "The invented temperature shall be at least -29 degC.",
                "40", "degC", "-29", "degC", op=">=")  # fmt: skip
    assert _q(d), (d["label"], _result(d))


@pytest.mark.usefixtures("comparison_only")
def test_r4_the_sound_readings_next_to_them_keep_their_verdicts():
    assert (
        _decide(
            "Pressure of the invented part 10 bar to 15 bar",
            P20,
            "10",
            "bar",
            "20",
            "bar",
        )["label"]
        == "Met"
    )
    assert (
        _decide(
            "Pressure of the invented part not above 15 bar",
            P20,
            "15",
            "bar",
            "20",
            "bar",
        )["label"]
        == "Met"
    )
    assert (
        _decide(
            "Pressure of the invented part 25 bar at the inlet",
            P20,
            "25",
            "bar",
            "20",
            "bar",
        )["label"]
        == "Not met"
    )
