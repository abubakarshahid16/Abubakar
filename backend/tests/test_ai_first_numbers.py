"""AI-FIRST NUMBERS (owner decision of 7 Dec 2026; way back `aim_review.updates.ai_first`, AIM_AI_FIRST_NUMBERS_ENABLED).

With the switch on, no number sets, changes or overrides a verdict, label or comment the AI wrote: code still COMPUTES a value the
AI supplied with its verified quote and records it as a calculation (team note and All points), and a calculation that disagrees
with the AI is flagged as an unresolved discrepancy for human review, never moved, held or rewritten. Values code reads itself (its
own read of the numbers, the formula rows, the relations, the contract's own figures) give nothing. With the switch off, the code
is as before (the rest of the suite runs with it off). Invented papers, rules and numbers only; no model, nothing sent."""

from __future__ import annotations

import pytest

from app import aim_review
from app import aim_review_store as ST
from app.aim_review import fail_words as FW
from app.aim_review import steps as S
from app.aim_review.engine import to_line
from app.aim_review.paper import Paper

RULE = "The set pressure shall not exceed 20 barg."
ROW = "Set pressure (barg) : 21"
PAGES = {
    1: "Invented relief valve sheet\nLine size : 2 in\n"
    + ROW
    + "\nOutlet size : 3 in\n"
}
PAPER = Paper(paper_id="doc_inv_ai_first", pages=PAGES)
NUMS = {
    "paper_value": "21",
    "paper_unit": "barg",
    "operator": "<=",
    "rule_value": "20",
    "rule_unit": "barg",
}


def _item(rule: str = RULE, **over) -> dict:
    return {"id": "C001", "book": "B1", "book_id": "b1", "clause": "5.1", "source": S.HELD, "topic": "invented topic",
            "what_to_check": "invented check", "rule_quote": rule, "applies_when": "always", "paper_fields": [],
            "paper_pages": [1], "kind": "limit", **over}  # fmt: skip


def _decide(
    label: str,
    comment: str,
    *,
    quote: str = ROW,
    nums=NUMS,
    rule: str = RULE,
    paper=PAPER,
    **more,
) -> dict:
    j = {
        "label": label,
        "quote": quote,
        "page": 1,
        "comment": comment,
        "field": "set pressure",
        "ask": "confirm",
        **more,
    }
    if nums is not None:
        j["numbers"] = dict(nums)
    d = S._decide(_item(rule), j, paper, {}, "")
    d["shown"] = ST.shown_label(
        d["label"], d.get("code_compare"), d.get("deferred"), d.get("code") or ""
    )
    return d


def _line(d: dict) -> dict:
    return {**d, "code_note": d["code"]}


def _calc(d: dict) -> dict:
    cmp_ = d["code_compare"]
    assert cmp_["result"] == "calculated" and FW.CALCULATION in d["code"]
    return cmp_


BY_CODE = (ST.PASS_BY_CODE, ST.FAIL_BY_CODE)


# ---------------------------------------------------------------- the AI's verdict and words stand; code computes


@pytest.mark.parametrize(
    "label, comment, value, computed, discrepancy",
    [
        (
            "Met",
            "Complies.",
            "21",
            "fail",
            True,
        ),  # a computed fail under the AI's Met: flagged, not rewritten
        ("Not met", "Above the limit.", "21", "fail", False),
        (
            "Not met",
            "Above the limit.",
            "19",
            "pass",
            True,
        ),  # a computed pass under the AI's Not met: flagged, still sent
        ("Met", "Complies.", "19", "pass", False),
        (
            "Question",
            "Please confirm the set pressure.",
            "21",
            "fail",
            False,
        ),  # main made it Not met by code
        (
            "AI opinion",
            "The set pressure looks high.",
            "19",
            "pass",
            False,
        ),  # main made it Met by code
    ],
)
def test_the_ai_label_and_words_stand_and_code_s_result_is_a_calculation(
    ai_first, label, comment, value, computed, discrepancy
):
    row = ROW.replace("21", value)
    paper = Paper(paper_id="doc_inv_ai_first", pages={1: PAGES[1].replace(ROW, row)})
    d = _decide(
        label, comment, quote=row, nums={**NUMS, "paper_value": value}, paper=paper
    )
    assert d["label"] == label and d["comment"] == comment
    cmp_ = _calc(d)
    assert (
        cmp_["compared"] == computed
        and f"{value} barg <= 20 barg" in d["code"]
        and "operator <= from" in d["code"]
    )
    assert d["shown"] not in BY_CODE and FW.PROVEN_FAIL not in d["comment"]
    assert (FW.DISCREPANCY in d["code"]) is discrepancy
    line = _line(d)
    # never held, never withheld for it: sent exactly when the AI's own label is sendable
    assert aim_review.sendable(line) is (
        label in aim_review.SENDABLE
    ) and not aim_review.held_for_engineer(line)
    assert not any(n.startswith("code compared") for n in d["code"].split("; "))


MDMT_RULE = "The minimum design metal temperature shall be -46 °C."
MDMT_ROW = "Minimum design metal temperature   -50 °C"
MDMT_NUMS = {
    "paper_value": "-50",
    "paper_unit": "°C",
    "operator": ">=",
    "rule_value": "-46",
    "rule_unit": "°C",
}


def _mdmt() -> dict:
    paper = Paper(
        paper_id="doc_inv_mdmt", pages={1: "Invented vessel sheet\n" + MDMT_ROW + "\n"}
    )
    return _decide(
        "Met",
        "Colder than the minimum; acceptable.",
        quote=MDMT_ROW,
        nums=MDMT_NUMS,
        rule=MDMT_RULE,
        paper=paper,
    )


def test_a_head_word_rule_gives_no_direction_and_no_calculation(ai_first):
    """Review A of #2176 (M1): "The minimum design metal temperature shall be -46 °C" read as a direction by code gave a computed
    fail that replaced the AI's correct Met. AI-first: code never reads a direction from a limit word; the AI's Met and words stand,
    no calculation, no discrepancy, not sent."""
    d = _mdmt()
    assert (
        d["label"] == "Met" and d["comment"] == "Colder than the minimum; acceptable."
    )
    assert (d.get("code_compare") or {}).get("result") not in (
        "pass",
        "fail",
        "calculated",
    )
    assert FW.DISCREPANCY not in d["code"] and not aim_review.sendable(_line(d))


def test_a_head_word_rule_is_read_as_before_with_the_switch_off():
    """The case above is real: with the switch off, main's head-word direction makes it a code fail (the M1 fault)."""
    d = _mdmt()
    assert d["label"] == "Not met" and d["shown"] == ST.FAIL_BY_CODE


def test_a_number_code_cannot_compare_never_changes_the_ai_label(ai_first):
    """Main turned the AI's Met into a Question when code could not compare its numbers; AI-first keeps the AI's Met."""
    d = _decide(
        "Met", "Complies.", nums={**NUMS, "paper_value": "99"}
    )  # 99 is not in the quote
    assert (
        d["label"] == "Met"
        and d["comment"] == "Complies."
        and aim_review.AI_MET_UNPROVEN not in d["code"]
    )
    d = _decide("Not met", "No limit given.", nums=None, rule=RULE)
    assert (
        d["label"] == "Not met"
    )  # main: "a limit with no numbers for code to compare" made it a Question


def test_code_never_reads_the_numbers_itself(ai_first, monkeypatch):
    """The local model's own-read path (`code_numbers.decided`): nothing, the AI's Question stands with no calculation."""
    from app.aim_review import budget

    monkeypatch.setattr(budget, "is_local", lambda: True)
    d = _decide("Question", "Please confirm the set pressure.", nums=None)
    assert d["label"] == "Question" and d.get("code_compare") is None


@pytest.mark.parametrize(
    "on, want", [(True, "Set pressure"), (False, "Set pressure : 21 barg")]
)
def test_code_never_rewrites_the_ai_s_quote(monkeypatch, on, want):
    """`code_numbers.cell_quote`: the AI quoted the label only; with the switch on code does not add the value printed beside it
    (off: main adds it)."""
    from app.aim_review import code_numbers as CN
    from app.config import settings

    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", on)
    page = "Invented sheet\nSet pressure : 21 barg\n"
    assert CN.cell_quote(_item(), NUMS, "Set pressure", page, False, []) == want


def test_a_pairing_of_two_paper_values_is_a_calculation_with_the_ai_words(ai_first):
    rule = "The set pressure shall not exceed the maximum allowable working pressure."
    pages = {
        1: "Invented sheet\nSet pressure (barg) : 21\nMaximum allowable working pressure (barg) : 20\n"
    }
    nums = {"paper_value": "21", "paper_unit": "barg", "operator": "<=", "rule_value": "20", "rule_unit": "barg",
            "limit_quote": "Maximum allowable working pressure (barg) : 20", "limit_page": 1}  # fmt: skip
    d = _decide(
        "Met",
        "Complies.",
        nums=nums,
        rule=rule,
        paper=Paper(paper_id="doc_inv_pair", pages=pages),
    )
    assert d["label"] == "Met" and d["comment"] == "Complies."
    assert _calc(d)["compared"] == "fail" and FW.DISCREPANCY in d["code"]
    assert aim_review.PAPER_COMPARE_PASSED not in d["code"]


def test_with_the_switch_off_the_code_is_as_before():
    """The way back: main's code verdict (the rest of the suite runs this way)."""
    d = _decide("Met", "Complies.")
    assert (
        d["label"] == "Not met"
        and d["shown"] == ST.FAIL_BY_CODE
        and d["comment"].startswith(FW.PROVEN_FAIL)
    )


# ---------------------------------------------------------------- values code reads itself give nothing


@pytest.mark.parametrize("on", [True, False])
def test_the_formula_rows_give_no_line(monkeypatch, on):
    """Switch on: the formula rows are never read (no line); off: read as before."""
    from types import SimpleNamespace

    from app.aim_review import formulas as FM
    from app.config import settings

    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", on)
    calls: list = []
    monkeypatch.setattr(FM, "lines", lambda *a: calls.append(a) or [])
    state = SimpleNamespace(
        decided=[{"item_id": "C001"}], books={"b1"}, reference_ids=set()
    )
    FM.add_lines(None, PAPER, state)
    assert state.decided == [{"item_id": "C001"}] and bool(calls) is not on


def test_the_switch_is_on_in_the_app():
    """The owner's decision of 7 Dec 2026 is the app's default; only the tests turn it off (conftest)."""
    from app.config import Settings

    assert Settings.model_fields["aim_ai_first_numbers_enabled"].default is True


def test_the_relations_give_nothing(ai_first, monkeypatch):
    from types import SimpleNamespace

    from app.aim_review import relations, updates

    called = []
    monkeypatch.setattr(relations, "apply", lambda *a, **k: called.append(a))
    updates.numeric_lines(PAPER, SimpleNamespace(decided=[], steps=[]), {})
    assert called == []


def test_the_relations_run_as_before_with_the_switch_off(monkeypatch):
    from types import SimpleNamespace

    from app.aim_review import relations, updates

    called = []
    monkeypatch.setattr(relations, "apply", lambda *a, **k: called.append(a))
    updates.numeric_lines(PAPER, SimpleNamespace(decided=[], steps=[]), {})
    assert len(called) == 1


AMOUNT = "The Contract Price is US Dollars Forty Thousand (USD 50,000) payable as set out below."


def test_the_contract_s_own_figures_give_no_line(ai_first):
    from app.aim_review import contract_code as CC

    identity = {"kind": "contract"}
    assert CC.is_contract(identity)
    got = CC.lines({1: AMOUNT}, identity, set())
    assert not [
        d
        for d in got
        if (d.get("code_compare") or {}).get("result") in ("fail", "calculated")
    ]


def test_the_contract_s_own_figures_are_checked_as_before_with_the_switch_off():
    from app.aim_review import contract_code as CC

    got = CC.lines({1: AMOUNT}, {"kind": "contract"}, set())
    assert [d for d in got if (d.get("code_compare") or {}).get("result") == "fail"]


# ---------------------------------------------------------------- round 2 and the editor


def _round2(value: str):
    from app.aim_review import round2 as step

    text = f"Design pressure: {value} bar"
    row = {"n": 1, "field": "Design pressure", "numbers": {"paper_value": "10", "paper_unit": "bar", "operator": ">=",
           "rule_value": "22", "rule_unit": "bar"}, "code_limit": {"op": ">=", "value": "15", "unit": "bar"}}  # fmt: skip
    answer = {
        "status": "closed",
        "page": 1,
        "quote": text,
        "new_value": value,
        "new_unit": "bar",
    }
    return step.decide(
        row, answer, Paper(paper_id="doc_inv_r2", pages={1: text + "\n"})
    )


def test_round_2_keeps_the_ai_s_closed_and_flags_a_computed_fail(ai_first):
    from app import aim_round2_store as R

    got = _round2("12")
    assert (
        got["status"] == R.CLOSED_AI
        and got["compared"].startswith(FW.CALCULATION)
        and FW.DISCREPANCY in got["reason"]
    )
    got = _round2("16")
    assert (
        got["status"] == R.CLOSED_AI
        and got["compared"].startswith(FW.CALCULATION)
        and FW.DISCREPANCY not in got["reason"]
    )


def test_round_2_decides_by_code_as_before_with_the_switch_off(monkeypatch):
    from app import aim_round2_store as R
    from app.config import settings

    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", True)
    assert (
        _round2("12")["status"] == R.OPEN_CODE
        and _round2("16")["status"] == R.CLOSED_CODE
    )


class _Editor:
    def __init__(self, moves):
        self.moves, self.asked = moves, []

    def ask(self, **kw):
        self.asked.append(kw)
        return {"moves": self.moves}


def test_an_editor_move_never_loses_a_flagged_calculation(ai_first):
    """The editor removal case (review A of #2176, M2): the AI editor decides the comment sheet, but a line it moves off keeps its
    calculation and its discrepancy flag in the team note and stays on All points (nothing is deleted)."""
    from app.aim_review import editor as ED

    flagged = _decide("Not met", "Above the limit.", quote=ROW.replace("21", "19"), nums={**NUMS, "paper_value": "19"},
                      paper=Paper(paper_id="doc_inv_ai_first", pages={1: PAGES[1].replace("21", "19")}))  # fmt: skip
    other = _decide("Not met", "The set pressure is above the limit.", nums=None)
    lines = [other, flagged]
    ED.s5_edit(
        _Editor([{"n": 2, "reason": "repeats", "of": 1}]),
        PAPER,
        lines,
        "claude-sonnet-5-5",
    )
    assert (
        len(lines) == 2
        and FW.DISCREPANCY in lines[1]["code"]
        and FW.CALCULATION in lines[1]["code"]
    )
    assert lines[1]["label"] == "Not met" and lines[1]["comment"] == "Above the limit."
    assert to_line(2, lines[1])  # still a line of the run (All points)
