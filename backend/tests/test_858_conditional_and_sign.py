"""#858: a conditional limit nobody checked, and a pressure of the opposite
sign, are never a plain Meets.

Found by the gold-lite key on a real vessel sheet (s2, 12 Oct 2026). Two
verdicts were reported as Meets and the planner ruled them false results
until shown otherwise:

  1. "In <an environment>, the operating temperature shall not exceed A for
     <one material>, and B for <another>" was compared with A. The
     extraction had left the requirement's `condition` column empty, so the
     condition gate (which reads only that column) had nothing to check.
  2. A negative gauge pressure was compared with a positive limit and passed
     by its sign, whatever its size.

Now: a numeric limit whose own sentence opens with a conditional clause, or
states several limits each for a different case, goes to the engineer with
the unchecked condition named; and two pressures of opposite sign are not
compared. Every test goes through `comparison.compare`, the function a
review calls. Invented requirements and values only.
"""
from __future__ import annotations

import time

import pytest

from app import comparison, conditions, requirements_3b


def _requirement(text, **fields):
    base = {"id": "r", "standard_document_id": None, "requirement_type": "numeric_limit",
            "requirement_text": text, "source_text": text, "operator": "<=", "raw_value": "80",
            "raw_unit": "°C", "field": "operating temperature", "exceptions": [], "condition": None}
    return {**base, **fields}


def _fact(value="30", unit="°C", name="operating temperature"):
    return {"id": "f", "document_id": None, "field_name": name, "field_label": name.capitalize(),
            "field_value": f"{value} {unit}", "raw_value": value, "raw_unit": unit, "is_blank": 0,
            "blank_marker": None}


PLAIN = "The operating temperature shall not exceed 80 °C."
CONDITIONAL = ("In acid gas environments, the operating temperature shall not exceed 80 °C for grade A, "
               "and 100 °C for grade B.")


def test_a_plain_limit_still_gives_meets_and_does_not_meet():
    assert comparison.compare(_requirement(PLAIN), _fact("30"))["status"] == comparison.COMPLIANT
    assert comparison.compare(_requirement(PLAIN), _fact("95"))["status"] == comparison.NON_COMPLIANT


def test_the_real_shape_is_an_engineer_question_naming_the_condition():
    """30 °C against "not more than 80 °C" would be Meets - if the sentence
    were not about one environment and two materials nobody established."""
    verdict = comparison.compare(_requirement(CONDITIONAL), _fact("30"))
    assert verdict["status"] == comparison.NEEDS_ENGINEER_REVIEW
    assert "In acid gas environments" in verdict["rationale"]
    assert "did not" in verdict["rationale"] and "no comparison was made" in verdict["rationale"]
    assert verdict["condition"]["state"] == conditions.UNKNOWN
    assert verdict["limit"] is None                       # no limit is shown as if it had been applied


def test_it_is_never_a_does_not_meet_either():
    """The other half of the same guess: 95 °C "fails" 80 °C only if the
    condition holds."""
    assert comparison.compare(_requirement(CONDITIONAL), _fact("95"))["status"] == comparison.NEEDS_ENGINEER_REVIEW


@pytest.mark.parametrize("text", [
    "Where the fluid is corrosive, the operating temperature shall not exceed 80 °C.",
    "When the vessel is insulated, the operating temperature shall not exceed 80 °C.",
    "If cladding is specified, the operating temperature shall not exceed 80 °C.",
    "Unless otherwise approved, the operating temperature shall not exceed 80 °C.",
    "Under cyclic service, the operating temperature shall not exceed 80 °C.",
    "(b) Where the fluid is corrosive, the operating temperature shall not exceed 80 °C.",
    "The operating temperature shall not exceed 80 °C for grade A, and 100 °C for grade B.",
])
def test_a_sentence_that_states_its_own_condition_is_not_decided(text):
    assert conditions.unread_condition(_requirement(text))
    assert comparison.compare(_requirement(text), _fact("30"))["status"] == comparison.NEEDS_ENGINEER_REVIEW


@pytest.mark.parametrize("text", [
    PLAIN,
    "In addition, the operating temperature shall not exceed 80 °C.",
    "In general, the operating temperature shall not exceed 80 °C.",
    "In accordance with the design code, the operating temperature shall not exceed 80 °C.",
    "In no case shall the operating temperature exceed 80 °C.",
    "The operating temperature shall not exceed 80 °C for the shell.",        # one limit, one subject
    "The operating temperature, in normal operation, shall not exceed 80 °C.",  # not an opening clause
])
def test_an_opener_that_only_orders_the_text_is_not_a_condition(text):
    assert conditions.unread_condition(_requirement(text)) is None
    assert comparison.compare(_requirement(text), _fact("30"))["status"] == comparison.COMPLIANT


def test_an_extracted_condition_is_still_the_gates_business():
    """A requirement whose `condition` column is filled goes through
    `conditions.evaluate` exactly as before; the new reading does not touch it."""
    with_column = _requirement(CONDITIONAL, condition="acid gas environments")
    assert conditions.unread_condition(with_column) is None
    verdict = comparison.compare(with_column, _fact("30"), submittal_facts=[_fact("30")])
    assert verdict["status"] == comparison.NEEDS_ENGINEER_REVIEW
    assert verdict["condition"]["shape"] != "unread"


def test_only_numeric_limits_are_read_this_way():
    statement = _requirement(CONDITIONAL, requirement_type="statement")
    assert conditions.unread_condition(statement) is None


# ------------------------------------------------------------ opposite signs

def _pressure(limit="1", unit="barg", text="The external design pressure shall not exceed 1 barg."):
    return _requirement(text, raw_value=limit, raw_unit=unit, field="external design pressure")


def test_a_negative_pressure_does_not_pass_a_positive_limit_by_its_sign():
    """-0.5 <= 1 is true of the numbers and says nothing about the pressure:
    the same sentence would 'pass' -50."""
    for value in ("-0.5", "-50"):
        verdict = comparison.compare(_pressure(), _fact(value, "barg", "external design pressure"))
        assert verdict["status"] == comparison.NEEDS_ENGINEER_REVIEW, value
        assert "opposite signs" in verdict["rationale"] and "magnitudes" in verdict["rationale"]


def test_the_other_way_round_is_not_decided_either():
    verdict = comparison.compare(_pressure(limit="-1", text="The design vacuum shall not exceed -1 barg."),
                                 _fact("0.5", "barg", "external design pressure"))
    assert verdict["status"] == comparison.NEEDS_ENGINEER_REVIEW and "opposite signs" in verdict["rationale"]


def test_pressures_of_the_same_sign_are_compared_as_before():
    within = comparison.compare(_pressure(), _fact("0.5", "barg", "external design pressure"))
    over = comparison.compare(_pressure(), _fact("3", "barg", "external design pressure"))
    assert within["status"] == comparison.COMPLIANT and over["status"] == comparison.NON_COMPLIANT
    both_negative = comparison.compare(_pressure(limit="-0.2", text="The design vacuum shall not exceed -0.2 barg."),
                                       _fact("-0.5", "barg", "external design pressure"))
    assert "opposite signs" not in both_negative["rationale"]


def test_a_negative_temperature_is_a_real_value_and_is_still_compared():
    assert comparison.compare(_requirement(PLAIN), _fact("-20"))["status"] == comparison.COMPLIANT


# ---------------------------------------- a clause number in front of the sentence

TOXIC = "If the fluid is toxic, the operating temperature shall not exceed 80 °C."


@pytest.mark.parametrize("mark", ["6.1 ", "6.1. ", "C.5.2 ", "a. ", "a) ", "(iv) ", "(3) ", "3) ", "3 ", "6.1 a. ", "C.5 ", "6.1(a) ", "6.1: ", "(-4) "])
@pytest.mark.parametrize("value", ["30", "95"])
def test_a_numbered_sentence_keeps_its_condition(mark, value):
    """Found in the app's own rules: "If ..., the limit is X" was asked of the engineer, "6.1 If ..., the limit is X" was decided."""
    out = comparison.compare(_requirement(mark + TOXIC), _fact(value))
    assert out["status"] == comparison.NEEDS_ENGINEER_REVIEW
    assert "the fluid is toxic" in out["rationale"]
    assert requirements_3b.parse_condition(mark + TOXIC) == requirements_3b.parse_condition(TOXIC) == "the fluid is toxic"


@pytest.mark.parametrize("material", ["carbon steel", "stainless steel", "N/A"])
@pytest.mark.parametrize("value", ["30", "95"])
def test_a_stored_rule_whose_condition_the_number_hid_is_judged_as_if_it_had_been_read(value, material):
    text = "For carbon steel, the operating temperature shall not exceed 80 °C."
    facts = [{**_fact(name="shell material"), "field_value": material, "raw_value": material, "raw_unit": None}]
    read = comparison.compare(_requirement(text, condition="carbon steel"), _fact(value), submittal_facts=facts)
    hidden = comparison.compare(_requirement("13.8.6 " + text), _fact(value), submittal_facts=facts)
    assert (hidden["status"], hidden["condition"]["state"]) == (read["status"], read["condition"]["state"])
    assert read["condition"]["state"] == {"carbon steel": conditions.SATISFIED, "stainless steel": conditions.NOT_SATISFIED,
                                          "N/A": conditions.UNKNOWN}[material]


@pytest.mark.parametrize("stored", [None, "carbon steel"])
@pytest.mark.parametrize("mark", ["", "6.1 "])
@pytest.mark.parametrize("value, other", [("30", "100"), ("90", "100"), ("70", "60")])
def test_a_sentence_with_a_limit_for_each_case_stays_with_the_engineer(value, other, mark, stored):
    text = f"{mark}For carbon steel, the operating temperature shall not exceed 80 °C for grade A, and {other} °C for grade B."
    facts = [{**_fact(name="shell material"), "field_value": "carbon steel", "raw_value": "carbon steel", "raw_unit": None}]
    out = comparison.compare(_requirement(text, condition=stored), _fact(value), submittal_facts=facts)
    assert out["status"] == comparison.NEEDS_ENGINEER_REVIEW and "several limits" in out["rationale"]


@pytest.mark.parametrize("opening", ["In acid gas environments", "Under cyclic service"])
def test_a_numbered_circumstance_only_the_safety_net_reads_is_asked_too(opening):
    text = f"6.1 {opening}, the operating temperature shall not exceed 80 °C."
    out = comparison.compare(_requirement(text), _fact("30"))
    assert out["status"] == comparison.NEEDS_ENGINEER_REVIEW and opening in out["rationale"]


def test_a_numbered_plain_limit_is_still_decided():
    text = "6.1 The operating temperature shall not exceed 80 °C."
    assert comparison.compare(_requirement(text), _fact("30"))["status"] == comparison.COMPLIANT
    assert comparison.compare(_requirement(text), _fact("95"))["status"] == comparison.NON_COMPLIANT


@pytest.mark.parametrize("text", [
    "5.5 mm shall be the smallest thickness.", "5.5 MPa for one hour shall be held.", "10 bar if the vessel is new.",
    "1.5 for carbon steel, 3.0 for stainless steel, shall be the minimum.", "100 where the pressure is above 10 bar, shall be the limit.",
    "24 VDC for control.", "10 A for motors.", "(mm) If a gate is open, it shall be locked.", "In general, gates shall open.", "Section 6.1 If a gate is open, it shall be locked.", "",
])  # fmt: skip
def test_a_value_or_a_word_in_front_is_not_a_mark(text):
    assert requirements_3b.without_mark(text) == text


# ---------------------------------------- what may not excuse a rule


def _sheet(**fields):
    return [{**_fact(name=n.replace("_", " ")), "field_value": v, "raw_value": v, "raw_unit": None} for n, v in fields.items()]


@pytest.mark.parametrize("mark", ["", "7.8 "])
@pytest.mark.parametrize("opening, sheet", [
    ("When corrosion resistant weld overlay is specified", {"shell_material": "carbon steel"}),
    ("For partially clad vessels", {"shell_material": "carbon steel", "cladding_material": "316L stainless steel"}),
    ("For galvanized parts", {"shell_material": "carbon steel"}),
    ("Unless the shell is clad", {"shell_material": "carbon steel"}),
    ("Unless the shell is stainless steel", {"shell_material": "carbon steel"}),
    ("Unless the shell is stainless steel", {"shell_material": "stainless steel"}),
    ("Where valve spindles pass through the floor", {"equipment_type": "centrifugal pump"}),
    ("For vessels connected to a pump", {"equipment_type": "pressure vessel"}),
    ("Where the drain is routed to a tank", {"equipment_type": "centrifugal pump"}),
    ("When mounted on a vessel", {"equipment_type": "centrifugal pump"}),
    ("Where nozzles adjoin a vessel", {"equipment_type": "centrifugal pump"}),
    ("Where a relief valve protects a vessel", {"equipment_type": "centrifugal pump"}),
    ("For nozzles connected to piping", {"equipment_type": "pressure vessel"}),
    ("Where the shell is supplied with a heater", {"equipment_type": "pressure vessel"}),
    ("If the discharge line has a relief valve", {"equipment_type": "pump"}),
    ("Where the driver is a motor", {"equipment_type": "centrifugal pump"}),
    ("If the valve is closed", {"equipment_type": "pressure vessel"}),
    ("Unless a tank has a molded liner", {"equipment_type": "pump"}),
    ("For motor control center rooms", {"equipment_type": "compressor"}),
])  # fmt: skip
def test_a_rule_is_not_excused_by_a_base_metal_an_exception_or_a_part_of_something(mark, opening, sheet):
    text = f"{mark}{opening}, the operating temperature shall not exceed 80 °C."
    condition = requirements_3b.parse_condition(text)
    assert condition
    for stored in (condition, None) if mark else (condition,):
        out = comparison.compare(_requirement(text, condition=stored), _fact("95"), submittal_facts=_sheet(**sheet))
        assert out["status"] == comparison.NEEDS_ENGINEER_REVIEW


@pytest.mark.parametrize("condition, sheet", [
    ("carbon steel", {"shell_material": "duplex"}), ("a pump", {"equipment_type": "storage tank"}),
    ("each pump with a driver", {"equipment_type": "storage tank"}), ("zone 1", {"area_class": "zone 2"}),
    ("equipment in zone 1 areas", {"area_class": "zone 2"}),
])  # fmt: skip
def test_a_stated_other_kind_still_excuses_a_rule(condition, sheet):
    out = comparison.compare(_requirement("The operating temperature shall not exceed 80 °C.", condition=condition), _fact("95"),
                             submittal_facts=_sheet(**sheet))
    assert out["status"] == comparison.NOT_APPLICABLE


@pytest.mark.parametrize("words, thin, thick", [
    ("no more than", conditions.SATISFIED, conditions.NOT_SATISFIED), ("not more than", conditions.SATISFIED, conditions.NOT_SATISFIED),
    ("no less than", conditions.NOT_SATISFIED, conditions.SATISFIED), ("more than", conditions.NOT_SATISFIED, conditions.SATISFIED),
])  # fmt: skip
def test_no_more_than_is_not_more_than(words, thin, thick):
    rule = _requirement(f"6.1 For wall thickness of {words} 10 mm, the operating temperature shall not exceed 80 °C.")
    for value, state in (("5", thin), ("20", thick)):
        assert conditions.evaluate(rule, [_fact(value, "mm", "wall thickness")])["state"] == state


@pytest.mark.parametrize("mark", ["(i)", "(i) ", "i. ", "6.1(i)", "1.1 ", "(a)", "x) "])
def test_a_badly_read_page_of_marks_costs_no_time(mark):
    started = time.perf_counter()
    requirements_3b.without_mark(mark * 3000)
    assert time.perf_counter() - started < 0.5


@pytest.mark.parametrize("stored", [False, True])
@pytest.mark.parametrize("said", ["No", "Yes", "None"])
@pytest.mark.parametrize("exception, name", [("a heater is provided", "heater"), ("insulation is specified", "insulation")])
def test_an_exception_is_never_settled_by_what_the_sheet_states(exception, name, said, stored):
    rule = _requirement(f"6.1 Unless {exception}, the operating temperature shall not exceed 80 °C.", condition=f"unless {exception}" if stored else None)
    facts = [{**_fact(name=name), "field_value": said, "raw_value": said, "raw_unit": None}]
    assert comparison.compare(rule, _fact("95"), submittal_facts=facts)["status"] == comparison.NEEDS_ENGINEER_REVIEW


@pytest.mark.parametrize("stored", [None, "carbon steel"])
@pytest.mark.parametrize("cases", ["80 °C for grade A, and 100 °C for stainless steel", "80 °C and for stainless steel 100 °C"])
def test_a_sentence_that_names_the_sheets_own_case_later_does_not_excuse_it(cases, stored):
    facts = [{**_fact(name="shell material"), "field_value": "stainless steel", "raw_value": "stainless steel", "raw_unit": None}]
    rule = _requirement(f"6.1 For carbon steel, the operating temperature shall not exceed {cases}.", condition=stored)
    assert comparison.compare(rule, _fact("120"), submittal_facts=facts)["status"] == comparison.NEEDS_ENGINEER_REVIEW


@pytest.mark.parametrize("name", ["hardness", "hardness limit", "maximum hardness reading"])
def test_a_limit_exceeded_by_a_number_is_a_difference_not_a_threshold(name):
    rule = _requirement("6.1 If any reading exceeds the specified hardness limit by no more than 10 BHN, the temperature shall not exceed 80 °C.")
    out = conditions.evaluate(rule, [_fact("200", "BHN", name)])
    assert out is None or out["state"] == conditions.UNKNOWN


@pytest.mark.parametrize("stored", [False, True])
@pytest.mark.parametrize("said", ["No", "Yes", "None", "Not provided"])
@pytest.mark.parametrize("mark", ["", "6.1 "])
@pytest.mark.parametrize("missing", ["no heater is provided", "no electrical heater is installed"])
def test_a_condition_that_something_is_absent_is_not_read_the_wrong_way_round(missing, mark, said, stored):
    rule = _requirement(f"{mark}Where {missing}, the operating temperature shall not exceed 80 °C.", condition=f"where {missing}" if stored else None)
    facts = [{**_fact(name="heater"), "field_value": said, "raw_value": said, "raw_unit": None}]
    assert comparison.compare(rule, _fact("95"), submittal_facts=facts)["status"] == comparison.NEEDS_ENGINEER_REVIEW
