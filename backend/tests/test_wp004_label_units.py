"""A unit that a form prints in the field's LABEL, and "N percent", are read as the figure's unit (1 Dec 2026: on a scored
datasheet two real finds stayed questions because code read "one value has a unit and the other has none"). Invented values only."""

from __future__ import annotations

import pytest

from app.aim_review import steps as S
from app.aim_review import verify as V
from app.aim_review.paper import Paper

BOOKS = {"B01": {"alias": "B01", "book": "doc_b", "identifier": "QX-STD-101"}}


def _unit(quote: str, value: str) -> tuple[str, str]:
    got = V.quoted_value(value, quote) or {}
    return got.get("unit"), got.get("word")


@pytest.mark.parametrize("quote, value, unit", [
    ("Overpressure of the invented item (%) 21", "21", "%"),
    ("Allowed pressure of the invented item (barg) 23.5", "23.5", "barg"),
    ("Set pressure of the invented item (psig): 340", "340", "psig"),
    ("Overpressure of the invented item: 21 percent", "21", "%"),
    ("The overpressure shall not exceed 10 percent of the set pressure", "10", "%"),
])  # fmt: skip
def test_the_units_code_now_reads(quote, value, unit):
    assert _unit(quote, value) == (unit, "")


@pytest.mark.parametrize("quote, value", [
    ("Item of the invented list (A) 5", "5"),  # a single letter in brackets is no unit here
    ("Design of the invented item (Note 3) 25", "25"),  # a bracketed note
    ("Quantity of the invented item (see list) 4", "4"),
    ("Flow of the invented item (m3/h) 12 and 14", "14"),  # another figure stands between the label and this one
    ("Rating of the invented item (xyz) 7", "7"),  # a word the unit code does not know
])  # fmt: skip
def test_a_bracket_that_is_no_known_unit_or_not_next_to_the_figure_gives_none(
    quote, value
):
    assert _unit(quote, value)[0] == ""


def test_a_scale_word_before_the_number_is_still_kept_as_a_word_never_a_unit():
    assert _unit("Hardness HRB: 30", "30") == ("", "HRB")


def _decide(
    line: str, rule: str, pv: str, pu: str, rv: str, ru: str, label: str = "Question"
) -> dict:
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
    j = {"label": label, "quote": line, "page": 1,
         "numbers": {"paper_value": pv, "paper_unit": pu, "operator": "<=", "rule_value": rv, "rule_unit": ru}}  # fmt: skip
    return S._decide(it, j, paper, BOOKS, "")


@pytest.mark.usefixtures("comparison_only")
def test_a_label_unit_lets_code_decide_what_was_a_question():
    rule = "The overpressure of the invented item shall not exceed 10 percent."
    fail = _decide(
        "Overpressure of the invented item (%) 21", rule, "21", "%", "10", "%"
    )
    assert (
        fail["label"] == "Not met"
        and (fail["code_compare"] or {}).get("result") == "fail"
    )
    ok = _decide("Overpressure of the invented item (%) 8", rule, "8", "%", "10", "%")
    assert ok["label"] == "Met" and (ok["code_compare"] or {}).get("result") == "pass"
    # a label unit of another quantity than the rule's is never compared
    other = _decide(
        "Overpressure of the invented item (barg) 21", rule, "21", "barg", "10", "%"
    )
    assert (other["code_compare"] or {}).get("result") != "fail" and other[
        "label"
    ] == "Question"


@pytest.mark.parametrize(
    "quote",
    [
        "Wall thickness of the invented item (mm) SCH 80",
        "Flange rating of the invented item (psi) Class 300",
        "Test pressure of the invented item (barg) Test duration 30",
        "Capacity (kg/h) see note 3",
        "Thickness (mm) Rev 2",
        "Nozzle size (in) Qty 2",
        "Count (in) stock 4",
        "Size (in): 4",
    ],
)
def test_a_word_between_the_label_and_the_figure_reads_no_unit(quote):
    """The fresh reviewer's cases (1 Dec 2026): the figure is something else (a schedule, a class, a note), never the label's unit."""
    import re

    from app.aim_review import verify

    last = list(re.finditer(r"\d+(?:\.\d+)?", quote))[-1]
    assert verify._label_unit(quote, last.start()) == ""
