"""AI-FIRST NUMBERS (owner decision of 7 Dec 2026; way back `aim_review.updates.ai_first`, AIM_AI_FIRST_NUMBERS_ENABLED).

With the switch on, no number sets, changes or overrides a verdict, label or comment the AI wrote: code still COMPUTES a value the
AI supplied with its verified quote and records it as a calculation (team note and All points), and a calculation that disagrees
with the AI is flagged as an unresolved discrepancy for human review, never moved, held or rewritten. Values code reads itself (its
own read of the numbers, the formula rows, the relations, the contract's own figures) give nothing. With the switch off, the code
is as before (the rest of the suite runs with it off). Invented papers, rules and numbers only; no model, nothing sent."""

from __future__ import annotations

import itertools

import pytest

from app import aim_review
from app import aim_review_store as ST
from app.aim_review import fail_words as FW
from app.aim_review import steps as S
from app.aim_review.engine import to_line
from app.aim_review.paper import Paper
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture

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
    truth = "false" if computed == "fail" else "true"
    # the full calculation note, operator source pinned; the comparison's own words as code writes them (review A of #2183, M1)
    calc = f"{FW.CALCULATION}: {value} barg <= 20 barg: {truth} (operator <= from {FW.OP_FROM_RULE})"
    assert cmp_["compared"] == computed and calc in d["code"].split("; ")
    assert (
        cmp_["why"] == f"{value} barg <= 20 barg: {truth}"
        and FW.OP_FROM_RULE == "the rule's verified words"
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


# ---------------------------------------------------------------- review A of #2183: what the page, the card and the sheets show


def _point(d: dict, n: int = 1) -> dict:
    from app import aim_review_view as V

    row = {**d, "code_note": d["code"], "shown_label": ST.shown_label(d["label"], d.get("code_compare"), d.get("deferred"), d["code"])}  # fmt: skip
    return V.line_view(row, n)


def _value(
    label: str, value: str, ask: str = "", nums=True, comment="Complies."
) -> dict:
    row = ROW.replace("21", value)
    paper = Paper(paper_id="doc_inv_ai_first", pages={1: PAGES[1].replace(ROW, row)})
    return _decide(label, comment, quote=row, nums={**NUMS, "paper_value": value} if nums else None, paper=paper, ask=ask)  # fmt: skip


@pytest.mark.parametrize("value", ["21", "19"])
def test_a_met_with_a_calculation_is_asked_in_its_own_true_words(ai_first, value):
    """M2: a Met code made a calculation on is never "no value was compared by calculation"; it is confirmed in its own words, and
    the calculation (and a discrepancy) is on the card's team note."""
    from app import aim_review_sheet as SH
    from app import aim_review_to_confirm as TC
    from app import aim_review_view as V

    p = _point(_value("Met", value))
    comments, confirmations = V.comments_and_confirmations([p])
    confirmations = TC.add([p], confirmations, [TC.RULE])
    k = TC.kind(p)
    assert not comments and len(confirmations) == 1 and k == TC.MET_CALC
    ask = TC.ask(k, TC.reason_of(p))
    # the contractor reads main's MET sentence without the part that is not true for it; no process words (review S of #2183, M2)
    assert ask.startswith("Please confirm that the paper meets this requirement. ")
    from app import aim_review_contractor as C

    for said in (
        ask,
        C.contractor_ask({"we_ask": ask}),
        TC.issued_words({"confirmations": confirmations}),
    ):
        low = said.lower()
        assert (
            "calculation by code" not in low
            and "team note" not in low
            and "no value was compared" not in low
        )
    note = SH.team_note(confirmations[0])
    assert FW.CALCULATION.capitalize() in note and (
        FW.DISCREPANCY.capitalize() in note
    ) is (value == "21")
    view = {"confirmations": confirmations}
    assert "1 it read as met with a calculation by code" in TC.team_words(
        view
    )  # the team first sheet only
    assert "and 1 read as met:" in TC.issued_words(view)
    assert (
        TC.reason_waiting(view) == TC.REASON_WAITING
    )  # the contractor's reason: main's words
    assert (
        TC.kind(_point(_value("Met", value, nums=False))) == TC.MET
    )  # no calculation: the older words, true for it


def test_a_question_the_ai_asks_to_confirm_stays_a_confirmation_with_numbers(ai_first):
    """M3: numbers never turn the AI's "confirm" into "concern"; a calculation is no comparison of the line (`_confirm_only`)."""
    from app import aim_review_view as V

    for nums in (True, False):
        d = _value(
            "Question",
            "19",
            ask="confirm",
            nums=nums,
            comment="Please confirm the set pressure.",
        )
        p = _point(d)
        comments, confirmations = V.comments_and_confirmations([p])
        assert d["ask"] == "confirm" and not comments and len(confirmations) == 1


def test_the_class_of_a_point_never_depends_on_its_numbers(ai_first):
    """M4: an agreeing Not met with the AI's numbers has the class of the same line without numbers ("Must fix")."""
    from app import aim_review_card as CARD

    got = []
    for nums in (True, False):
        d = _value("Not met", "21", nums=nums, comment="Above the limit.")
        d["code"] = "; ".join(x for x in (d["code"], aim_review.TWO_READERS_AGREE) if x)
        got.append(CARD.point_class(_point(d)))
    assert got[0] == got[1] and got[0][0] == CARD.MUST_FIX


def test_the_class_of_a_number_at_stake_is_as_before_with_the_switch_off():
    from app import aim_review_card as CARD

    d = _value("Not met", "21", comment="Above the limit.")
    assert CARD.point_class(_point(d))[0] == CARD.MUST_FIX  # main: code's own Fail
    d = _value("Question", "19", comment="Please confirm.")
    assert CARD.point_class(_point(d))[0] == CARD.CHECK


def test_no_calculation_words_in_any_comment_place_or_member_text(ai_first):
    """M1: the comparison's words are code's as main writes them; a calculation adds nothing to a comment's places."""
    from app import aim_review_view as V

    pages = {1: "x\nSet pressure (barg) : 19\n", 2: "y\nSet pressure (barg) : 21\n"}
    paper = Paper(paper_id="doc_inv_two", pages=pages)
    points = []
    for n, (page, v) in enumerate(((1, "19"), (2, "21")), 1):
        d = _decide("Not met", "Above the limit.", quote=f"Set pressure (barg) : {v}", nums={**NUMS, "paper_value": v}, paper=paper, page=page)  # fmt: skip
        assert FW.CALCULATION not in d["code_compare"]["why"]
        points.append(_point(d, n))
    comments, _ = V.comments_and_confirmations(points)
    text = " ".join(c["comment"] for c in comments)
    assert len(comments) == 1 and "calculation" not in text and "barg <=" not in text
    assert all(not p["compared"] and not p["compare_kind"] for p in points)


def test_a_quote_code_did_not_find_is_the_same_with_or_without_numbers(ai_first):
    got = []
    for nums in (True, False):
        d = _decide("Met", "Complies.", quote="Set pressure : 19 barg (not on page)", nums={**NUMS, "paper_value": "19"} if nums else None)  # fmt: skip
        got.append((d["label"], d["ask"], aim_review.sendable(_line(d)), d["code"]))
    assert got[0] == got[1]


def test_round_2_reads_a_calculated_limit_as_code_s_own(ai_first):
    """M5: an earlier line whose comparison is a calculation still gives Round 2 its limit (no false NOT_CODE_LIMIT)."""
    from app.aim_review import round2 as R2

    d = _value("Not met", "21", comment="Above.")
    assert d["code_compare"]["result"] == "calculated"
    assert R2.code_limit([d]) == {"op": "<=", "value": "20", "unit": "barg"}
    assert (
        R2.code_limit([{**d, "code_compare": {**d["code_compare"], "compared": None}}])
        is None
    )


# ---------------------------------------------------------------- SHOULD: ambiguous figures, misleading notes


@pytest.mark.parametrize("figure", ["1.000", "1,000"])
def test_a_figure_that_may_be_a_thousand_or_a_decimal_is_not_calculated(
    ai_first, figure
):
    rule = f"The set pressure shall not exceed {figure} kPa."
    row = "Set pressure   800 kPa"
    paper = Paper(paper_id="doc_inv_amb", pages={1: "x\n" + row + "\n"})
    nums = {
        "paper_value": "800",
        "paper_unit": "kPa",
        "operator": "<=",
        "rule_value": figure,
        "rule_unit": "kPa",
    }
    d = _decide("Met", "Complies.", quote=row, nums=nums, rule=rule, paper=paper)
    assert (
        d["label"] == "Met"
        and d["code_compare"]["result"] == "cannot"
        and FW.AMBIGUOUS in d["code"]
    )
    assert FW.CALCULATION not in d["code"] and FW.DISCREPANCY not in d["code"]
    assert (
        not FW.ambiguous("0,025 in")
        and not FW.ambiguous("1.5 bar")
        and not FW.ambiguous("1.000,5")
    )


def test_a_pairing_note_never_says_the_ai_chose_a_verdict_under_its_own_label(ai_first):
    rule = "The set pressure shall not exceed the maximum allowable working pressure."
    pages = {
        1: "Invented sheet\nSet pressure (barg) : 19\nMaximum allowable working pressure (barg) : 20\n"
    }
    nums = {"paper_value": "19", "paper_unit": "barg", "operator": "<=", "rule_value": "20", "rule_unit": "barg",
            "limit_quote": "Maximum allowable working pressure (barg) : 20", "limit_page": 1}  # fmt: skip
    d = _decide("Met", "Complies.", quote="Set pressure (barg) : 19", nums=nums, rule=rule, paper=Paper(paper_id="doc_inv_pair2", pages=pages))  # fmt: skip
    assert (
        "the AI chose which paper value" not in d["code"]
        and "code compared" not in d["code"]
    )
    assert f"(operator <= from {d['code_compare']['op_from']})" in d["code"]


def test_a_direction_not_settled_is_said_as_no_calculation(ai_first):
    notes = [S.DIRECTION_NOT_SETTLED]
    assert FW.by_ai("Met", "Question", None, notes) == ("Met", None) and notes == [
        FW.NO_DIRECTION
    ]


# ---------------------------------------------------------------- second reviewer: nothing disappears, it becomes a flag


def _is_flag(line: dict) -> None:
    from app import aim_review_to_confirm as TC
    from app.aim_review import calc_flags

    stored = {
        **line,
        "code_note": line.get("code") if "code" in line else line.get("code_note"),
    }
    assert calc_flags.is_flag(line) and calc_flags.of([line]) == [line]
    assert line["label"] == "Question" and line["comment"].startswith(
        aim_review.CALC_FLAG
    )
    assert not aim_review.sendable(stored) and TC.kind(stored) is None
    cmp_ = line.get("code_compare")
    assert not (isinstance(cmp_, dict) and cmp_.get("result") in ("pass", "fail"))


FORMULA_LINE = {"item_id": "F-X1", "label": "Not met", "field": "invented formula", "page": 1, "quote": ROW,
                "comment": "Not met, proven by code: invented.", "code": "formula check X1: invented",
                "code_compare": {"result": "fail", "why": "21 barg <= 20 barg: false", "read_from": "verified quotes"},
                "source": "held standard", "deferred": False, "ask": ""}  # fmt: skip


@pytest.mark.parametrize("on", [True, False])
def test_a_formula_row_is_a_flag_and_never_joins_an_ai_line(monkeypatch, on):
    from types import SimpleNamespace

    from app.aim_review import formulas as FM
    from app.config import settings

    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", on)
    monkeypatch.setattr(FM, "lines", lambda *a: [dict(FORMULA_LINE)])
    joined = []
    monkeypatch.setattr(FM, "join_into", lambda decided, new: joined.append(new) or new)
    ai = {
        "item_id": "C001",
        "label": "AI opinion",
        "comment": "Looks high.",
        "code": "",
    }
    state = SimpleNamespace(decided=[dict(ai)], books={"b1"}, reference_ids=set())
    FM.add_lines(None, PAPER, state)
    assert state.decided[0] == ai and len(state.decided) == 2 and bool(joined) is not on
    if on:
        _is_flag(state.decided[1])
        assert state.decided[1]["code_compare"]["compared"] == "fail"


AMOUNT = "The Contract Price is US Dollars Forty Thousand (USD 50,000) payable as set out below."


def test_the_contract_s_own_figures_are_flags(ai_first):
    from app.aim_review import contract_code as CC

    got = CC.lines({1: AMOUNT}, {"kind": "contract"}, set())
    assert got
    for d in got:
        _is_flag(d)
        assert not d["comment"].startswith(
            FW.PROVEN_FAIL + ":", len(aim_review.CALC_FLAG) + 2
        )


def test_the_contract_s_own_figures_are_checked_as_before_with_the_switch_off():
    from app.aim_review import contract_code as CC

    got = CC.lines({1: AMOUNT}, {"kind": "contract"}, set())
    assert [d for d in got if (d.get("code_compare") or {}).get("result") == "fail"]


def test_a_relation_is_a_flag_and_puts_no_note_on_an_ai_line(ai_first, monkeypatch):
    from types import SimpleNamespace

    from app.aim_review import relations, updates

    res = SimpleNamespace(computed=1.0)
    monkeypatch.setattr(
        relations, "compute", lambda pages: [res, SimpleNamespace(computed=None)]
    )
    monkeypatch.setattr(relations, "line_of", lambda r: {"item_id": "R-1", "label": "Question", "comment": "21 - 20 = 1 bar",
                        "code": f"{aim_review.ENGINEER_QUESTION}; calculation by code [k]: 21 - 20 = 1 bar",
                        "code_compare": {"result": "calculated"}})  # fmt: skip
    monkeypatch.setattr(
        relations, "apply", lambda *a, **k: pytest.fail("no note on an AI line")
    )
    ai = {"item_id": "C001", "label": "Met", "comment": "Complies.", "code": ""}
    state = SimpleNamespace(decided=[dict(ai)], steps=[])
    updates.numeric_lines(PAPER, state, {})
    first = state.decided[
        0
    ]  # the AI line: no calculation note (the reason it was not compared is main's own step)
    assert (first["label"], first["comment"]) == (
        "Met",
        "Complies.",
    ) and "calculation by code" not in first["code"]
    assert len(state.decided) == 2
    _is_flag(state.decided[1])


def test_the_relations_run_as_before_with_the_switch_off(monkeypatch):
    from types import SimpleNamespace

    from app.aim_review import relations, updates

    called = []
    monkeypatch.setattr(relations, "apply", lambda *a, **k: called.append(a))
    updates.numeric_lines(PAPER, SimpleNamespace(decided=[], steps=[]), {})
    assert len(called) == 1


def _code_read(it: dict, j: dict, paper) -> tuple[list, list]:
    from app.aim_review import calc_flags

    token = calc_flags.start()
    lines = S._lines_of(it, [j], paper, {}, "", False)
    return lines, calc_flags.take(token)


def test_a_direction_code_read_from_a_head_word_is_a_flag_not_the_ai_line(ai_first):
    """Review A of #2176 (M1) and the second reviewer of #2183: the head-word direction code read gives no comparison on the AI's
    line; what code would have found is a flag of its own for the checking engineer."""
    paper = Paper(
        paper_id="doc_inv_mdmt", pages={1: "Invented vessel sheet\n" + MDMT_ROW + "\n"}
    )
    j = {
        "label": "Met",
        "quote": MDMT_ROW,
        "page": 1,
        "comment": "Acceptable.",
        "field": "mdmt",
        "numbers": dict(MDMT_NUMS),
    }
    lines, flags = _code_read(_item(MDMT_RULE), j, paper)
    assert [x["label"] for x in lines] == ["Met"] and lines[0][
        "comment"
    ] == "Acceptable."
    assert len(flags) == 1
    _is_flag(flags[0])
    assert flags[0]["code"].endswith(
        f"{aim_review.CALC_FLAG}: a value code read itself"
    )
    # the rule book's id, as the AI's line gets it: a reader who may not open the book sees no figure of the flag
    assert flags[0]["book_document_id"] == S.item_book(_item(MDMT_RULE), {}) == "b1"


def test_a_value_code_read_beside_a_label_is_a_flag(ai_first):
    page = "Invented sheet\nSet pressure : 21 barg\n"
    j = {
        "label": "Met",
        "quote": "Set pressure",
        "page": 1,
        "comment": "Complies.",
        "field": "set pressure",
        "numbers": dict(NUMS),
    }
    lines, flags = _code_read(
        _item(), j, Paper(paper_id="doc_inv_beside", pages={1: page})
    )
    assert lines[0]["quote"] == "Set pressure" and lines[0]["label"] == "Met"
    assert len(flags) == 1 and flags[0]["quote"] == "Set pressure : 21 barg"
    _is_flag(flags[0])


def test_no_code_read_flag_with_the_switch_off_or_outside_a_review():
    from app.aim_review import calc_flags

    paper = Paper(
        paper_id="doc_inv_mdmt", pages={1: "Invented vessel sheet\n" + MDMT_ROW + "\n"}
    )
    j = {
        "label": "Met",
        "quote": MDMT_ROW,
        "page": 1,
        "comment": "Acceptable.",
        "numbers": dict(MDMT_NUMS),
    }
    assert _code_read(_item(MDMT_RULE), j, paper)[1] == []
    calc_flags.code_read(
        _item(MDMT_RULE), [j], paper, {}, S._decide
    )  # no review keeping flags: nothing, no fault


def test_a_cross_document_compare_is_a_flag(ai_first, monkeypatch):
    from app import aim_review_jobs, cross_doc, cross_doc_meaning, tag_cross

    row = {"line_no": 5, "item_id": tag_cross.ITEM_ID, "label": "Question", "comment": "For TAG-1, this paper states 5 bar.",
           "code_note": f"{tag_cross.NOTE}: TAG-1", "code_compare_json": '{"result": "differs"}', "ask": "concern"}  # fmt: skip
    monkeypatch.setattr(cross_doc, "lane_on", lambda: False)
    monkeypatch.setattr(cross_doc_meaning, "lane_on", lambda: False)
    monkeypatch.setattr(tag_cross, "lines", lambda *a: [dict(row)])
    got = aim_review_jobs._cross_document(None, "doc_inv", ["doc_inv"], 4)
    assert len(got) == 1 and got[0]["code_note"].startswith(
        tag_cross.NOTE
    )  # a reader of the other paper only sees its value
    _is_flag(got[0])


def test_a_flag_is_counted_under_its_own_reason_so_m_plus_k_is_n(ai_first):
    from app import aim_review_contractor as C
    from app.aim_review import calc_flags

    flag = calc_flags.as_flag(dict(FORMULA_LINE), calc_flags.FORMULA)
    view = {"points": [{"n": 1, "code_note": flag["code"], "shown_label": "Question"}, {"n": 2, "code_note": "", "shown_label": "AI opinion: met"}]}  # fmt: skip
    assert C._no_comment_reasons(view, 2) == {
        C.REASON_CALC_FLAG: 1,
        C.REASON_NO_COMMENT_RAISED: 1,
    }


def test_the_switch_is_on_in_the_app():
    """The owner's decision of 7 Dec 2026 is the app's default; only the tests turn it off (conftest)."""
    from app.config import Settings

    assert Settings.model_fields["aim_ai_first_numbers_enabled"].default is True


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
        "reason": "Now revised.",
    }
    return step.decide(
        row, answer, Paper(paper_id="doc_inv_r2", pages={1: text + "\n"})
    )


def test_round_2_keeps_the_ai_s_closed_and_reason_and_flags_a_computed_fail(ai_first):
    from app import aim_round2_store as R

    got = _round2("12")
    assert got["status"] == R.CLOSED_AI and got["reason"] == "Now revised."
    assert (
        got["compared"]
        == f"{FW.CALCULATION}: 12 bar >= 15 bar: false; {FW.DISCREPANCY}: the AI said closed, code's calculation fails"
    )
    got = _round2("16")
    assert (
        got["status"] == R.CLOSED_AI
        and got["compared"] == f"{FW.CALCULATION}: 16 bar >= 15 bar: true"
    )


def test_round_2_decides_by_code_as_before_with_the_switch_off(monkeypatch):
    from app import aim_round2_store as R
    from app.config import settings

    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", True)
    assert (
        _round2("12")["status"] == R.OPEN_CODE
        and _round2("16")["status"] == R.CLOSED_CODE
    )
    assert _round2("12")["compared"] == "12 bar >= 15 bar: false"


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

    flagged = _value("Not met", "19", comment="Above the limit.")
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


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    from tests.test_aim_method_helpers import open_aim_db

    yield from open_aim_db(tmp_path, monkeypatch)


def test_a_review_run_appends_the_code_read_flags_after_every_other_line(
    ai_first, aim_db, monkeypatch
):
    """The engine keeps what code read itself apart while the AI steps run, then appends each flag as a line of its own, last."""
    from app.aim_review import calc_flags
    from app.aim_review import engine as E
    from tests.test_aim_method_helpers import BOOK_A, BOOK_B, MemoryStore
    from tests.test_aim_method_helpers import PAPER as PAPER_ID

    flag = calc_flags.as_flag(dict(FORMULA_LINE), calc_flags.CODE_READ)
    monkeypatch.setattr(
        calc_flags, "code_read", lambda *a: calc_flags._PENDING.get().append(dict(flag))
    )
    r = aim_review.run(aim_db, run_id="run_aim_af1", paper_id=PAPER_ID, allowed_books=frozenset({BOOK_A, BOOK_B}),
                       store=MemoryStore(), max_usd=5.0, model=E.FakeModel(kind="datasheet", subject_key="test_item"))  # fmt: skip
    flags = [x for x in r.lines if calc_flags.is_flag(x)]
    assert r.status == "done" and flags and r.lines[-len(flags) :] == flags
    assert calc_flags._PENDING.get() is None  # no review keeps flags after it ends


# --- AI lines code would have overruled (coordinator of #2183, from review A of #2184): the AI's label stays, a flag says why ---


@pytest.mark.parametrize("label", ["Met", "Not met"])
def test_a_verdict_whose_quote_code_did_not_find_keeps_the_ai_label_and_is_flagged(
    ai_first, label
):
    from app import aim_review_sheet as SH

    d = _decide(
        label, "Invented AI words.", quote="Invented quote that is not on the page"
    )
    assert d["label"] == label and d["comment"] == "Invented AI words."
    assert (
        FW.QUOTE_FLAG in d["code"].split("; ")
        and "paper quote not found by code" in d["code"]
    )
    assert FW.NO_QUOTE_FLAG not in d["code"]
    assert (
        d["quote"] == "" and d["quote_unverified"]
    )  # the unfound quote is never shown as verified
    assert (
        FW.QUOTE_FLAG in SH.calculation_words(d["code"]).lower()
    )  # the engineer sees it on the card's team note


@pytest.mark.parametrize("label", ["Met", "Not met"])
def test_a_verdict_with_no_quote_keeps_the_ai_label_and_is_flagged(ai_first, label):
    d = _decide(label, "Invented AI words.", quote="", nums=None)
    assert d["label"] == label and d["comment"] == "Invented AI words."
    assert FW.NO_QUOTE_FLAG in d["code"].split("; ") and FW.QUOTE_FLAG not in d["code"]


def test_with_the_switch_off_a_verdict_with_no_found_quote_is_a_question_as_before():
    d = _decide(
        "Met", "Invented AI words.", quote="Invented quote that is not on the page"
    )
    assert d["label"] == "Question" and FW.QUOTE_FLAG not in d["code"]
    d = _decide("Not met", "Invented AI words.", quote="", nums=None)
    assert d["label"] == "Question" and FW.NO_QUOTE_FLAG not in d["code"]


def test_a_question_with_an_unfound_quote_gets_no_flag(ai_first):
    d = _decide(
        "Question", "Invented AI words.", quote="Invented quote that is not on the page"
    )
    assert d["label"] == "Question" and FW.QUOTE_FLAG not in d["code"]


SCOPE_DNA = {
    "label": "Does not apply",
    "comment": "Outside the paper's stated scope: invented operating phase.",
}


def test_a_scope_reason_with_no_verified_scope_keeps_does_not_apply_and_is_flagged(
    ai_first,
):
    got = S._scope_unverified(dict(SCOPE_DNA), False)
    assert got["label"] == "Does not apply" and got["scope_unverified"] is True
    d = S._decide(
        _item(),
        {**got, "page": 1, "quote": "Invented relief valve sheet"},
        PAPER,
        {},
        "",
    )
    assert d["label"] == "Does not apply" and d["comment"] == SCOPE_DNA["comment"]
    assert (
        FW.SCOPE_FLAG in d["code"].split("; ") and S.SCOPE_NOT_VERIFIED not in d["code"]
    )


def test_with_the_switch_off_a_scope_reason_with_no_verified_scope_is_a_question():
    got = S._scope_unverified(dict(SCOPE_DNA), False)
    assert got["label"] == "Question"
    d = S._decide(
        _item(),
        {**got, "page": 1, "quote": "Invented relief valve sheet"},
        PAPER,
        {},
        "",
    )
    assert (
        d["label"] == "Question"
        and S.SCOPE_NOT_VERIFIED in d["code"]
        and FW.SCOPE_FLAG not in d["code"]
    )


PRECEDENCE_PAGES = {
    1: "Order of Precedence\n1. Schedule A\n2. Schedule B\n3. Schedule C\n\n4.1 Invented next clause"
}


@pytest.mark.parametrize(
    "comment, said",
    [
        ("Schedule C's  30 days conflict with Schedule A's 45 days; please confirm.",
         "ranks Schedule A above Schedule C, so Schedule A governs where they differ."),
        ("Schedule C prevails over Schedule A for the invented  payment terms.",
         "Note: The order of precedence on page 1 ranks Schedule A above Schedule C."),
    ],
)  # fmt: skip
def test_the_contract_s_precedence_sentence_is_a_flag_never_the_ai_comment(
    ai_first, comment, said
):
    from app import aim_review_sheet as SH
    from app.aim_review import contract_precedence as X

    lines = [{"comment": comment, "code": "invented earlier note"}]
    assert X.decide(lines, PRECEDENCE_PAGES) == 1
    assert (
        lines[0]["comment"] == comment
    )  # byte for byte: not even its spaces are touched
    parts = lines[0]["code"].split("; ")
    assert parts[0] == "invented earlier note" and parts[1].startswith(
        f"{FW.PRECEDENCE_FLAG}: "
    )
    assert parts[1].endswith(said) and said in SH.calculation_words(lines[0]["code"])


def test_with_the_switch_off_the_precedence_sentence_is_in_the_comment_as_before():
    from app.aim_review import contract_precedence as X

    lines = [
        {
            "comment": "Schedule C's 30 days conflict with Schedule A's 45 days.",
            "code": "",
        }
    ]
    assert X.decide(lines, PRECEDENCE_PAGES) == 1
    assert (
        lines[0]["comment"].endswith("so Schedule A governs where they differ.")
        and lines[0]["code"] == ""
    )


def test_the_line_flags_are_state_words_every_viewer_sees_without_their_sentence():
    from app import aim_review_view as V

    note = f"{FW.QUOTE_FLAG}; {FW.PRECEDENCE_FLAG}: invented sentence; invented figure 21 barg"
    assert V._state_words(note) == f"{FW.QUOTE_FLAG}; {FW.PRECEDENCE_FLAG}"


def test_a_quote_found_in_a_reading_drops_the_quote_flag(ai_first, monkeypatch):
    from app.aim_review import parts

    d = _decide(
        "Met", "Invented AI words.", quote="Invented quote that is not on the page"
    )
    monkeypatch.setattr(parts, "reading_of", lambda *a: (1, "invented reading note"))
    out = parts.qualify(d, PAPER)
    assert (
        FW.QUOTE_FLAG not in out["code"]
        and "paper quote not found by code" not in out["code"]
    )


@pytest.mark.parametrize("printed, flags", [("1,500", 0), ("1.500", 0), ("1500", 1)])
def test_a_value_code_read_that_may_be_a_thousand_or_a_decimal_gives_no_flag(
    ai_first, printed, flags
):
    page = f"Invented sheet\nSet pressure : {printed} barg\n"
    j = {
        "label": "Met",
        "quote": "Set pressure",
        "page": 1,
        "comment": "Complies.",
        "field": "set pressure",
    }
    it = _item("The set pressure shall not exceed 2000 barg.")
    lines, got = _code_read(it, j, Paper(paper_id="doc_inv_amb", pages={1: page}))
    assert lines[0]["label"] == "Met" and len(got) == flags


def test_the_contractor_copy_refuses_calculation_words_as_a_second_lock(ai_first):
    """Review S of #2183 (M2): under the one count, a contractor cell with the team's calculation words is refused before issue;
    a signed review keeps the guard it was signed with, and with the switch off main's guard stands."""
    from app import aim_review_contractor as C
    from app.aim_review.updates import forced
    from app.aim_review_card import RULE_AI_FIRST_NUMBERS, RULE_ISSUED_ONE_COUNT

    on = {"card_rules": [RULE_ISSUED_ONE_COUNT, RULE_AI_FIRST_NUMBERS]}
    off = {
        "card_rules": [RULE_ISSUED_ONE_COUNT]
    }  # unsigned with the switch off, or signed with it off (nothing recorded)
    for text in (
        "Please check (a calculation by code is shown).",
        "See the team note.",
    ):
        assert C._problems("c", {"n": 1}, {"We ask": text}, C.internal(on))
        with forced(False):  # the guard follows the review's rules, not the switch now
            assert C._problems("c", {"n": 1}, {"We ask": text}, C.internal(on))
        assert not C._problems("c", {"n": 1}, {"We ask": text}, C.internal(off))


RELATION_ROW = {"label": "Question", "shown_label": "Question", "comment": "Relation: 2 x 3 = 6, the sheet says 7.",
                "code_note": "engineer_question", "field": "flow", "page": 1, "quote": "Flow : 7", "standard": "", "clause": "",
                "code_compare": {"result": "calculated", "why": "2 x 3 = 6", "read_from": "verified quotes"}, "ask": "",
                "deferred": False}  # fmt: skip
MAIN_PLACE = 'page 1: "Flow : 7" (2 x 3 = 6)'  # main's output for this stored relation line (review S of #2183, M1)


def test_with_the_switch_off_a_stored_calculated_line_shows_as_on_main():
    from app import aim_review_view as V

    p = V.line_view(dict(RELATION_ROW), 1)
    assert (p["compared"], p["compare_kind"], V._place(p)) == (
        "2 x 3 = 6",
        "verified quotes",
        MAIN_PLACE,
    )


def test_with_the_switch_set_off_explicitly_a_stored_calculated_line_shows_as_on_main(
    monkeypatch,
):
    """Outside the autouse fixture's reach: the setting is set off here, and the override is forced off too."""
    from app import aim_review_view as V
    from app.aim_review.updates import forced
    from app.config import settings

    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", False, raising=False)
    assert V._place(V.line_view(dict(RELATION_ROW), 1)) == MAIN_PLACE
    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", True, raising=False)
    with forced(False):  # a signed review is viewed this way
        assert V._place(V.line_view(dict(RELATION_ROW), 1)) == MAIN_PLACE
    assert (
        V._place(V.line_view(dict(RELATION_ROW), 1)) == 'page 1: "Flow : 7"'
    )  # AI-first: no calculation in the place


def test_a_flag_on_a_book_the_viewer_may_not_open_shows_no_figure(ai_first):
    from app import aim_review_view as V
    from app.aim_review import calc_flags

    d = _decide("Met", "Complies.")
    flag = calc_flags.as_flag(
        {**d, "code_note": d["code"], "standard": "Invented Book 9"},
        calc_flags.CODE_READ,
    )
    p = V.line_view({**flag, "shown_label": "Question"}, 1, True)
    assert p["comment"] == aim_review.CALC_FLAG and not any(
        ch.isdigit() for ch in p["comment"] + p["code_note"]
    )
    assert (
        "21" in V.line_view({**flag, "shown_label": "Question"}, 1, False)["comment"]
    )  # a reader of the book sees it


def test_a_pairing_with_the_operator_from_the_ai_says_so(ai_first):
    pages = {
        1: "Invented sheet\nSet pressure (barg) : 21\nMaximum allowable working pressure (barg) : 20\n"
    }
    nums = {"paper_value": "21", "paper_unit": "barg", "operator": "<=", "rule_value": "20", "rule_unit": "barg",
            "limit_quote": "Maximum allowable working pressure (barg) : 20", "limit_page": 1}  # fmt: skip
    d = _decide("Met", "Complies.", nums=nums, rule="Each relief valve shall have a nameplate.",
                paper=Paper(paper_id="doc_inv_pair_ai", pages=pages))  # fmt: skip
    assert "(operator <= from the AI's answer)" in d["code"] and d["label"] == "Met"


@pytest.mark.parametrize("printed", ["1.500", "1,500"])
def test_a_code_made_flag_on_an_ambiguous_figure_gives_no_figure(ai_first, printed):
    from app.aim_review import calc_flags

    line = {"label": "Question", "comment": f"Calculation: 2 x 750 = 1500, the sheet says {printed}.", "quote": f"Flow : {printed}",
            "code": f"calculation by code [ka]: computed 1500, stated {printed}",
            "code_compare": {"result": "pass", "why": f"1500 = {printed}"}, "numbers": {"paper_value": printed}}  # fmt: skip
    only_said = {
        **line,
        "quote": "Flow : see table",
        "code": "c",
    }  # the figure only in code's own words
    only_note = {
        **line,
        "quote": "Flow : see table",
        "comment": "x",
        "code_compare": None,
    }  # only in the note
    kinds = (
        calc_flags.FORMULA,
        calc_flags.CONTRACT,
        calc_flags.RELATION,
        calc_flags.CROSS_DOCUMENT,
    )
    for kind, given in itertools.product(kinds, (line, only_said, only_note)):
        f = calc_flags.as_flag(given, kind)
        assert f["comment"] == f"{aim_review.CALC_FLAG}: {calc_flags.AMBIGUOUS_FLAG}"
        assert f["code_compare"]["result"] == "cannot" and f["numbers"] is None
        assert not any(ch.isdigit() for ch in f["code"]) and calc_flags.is_flag(f)
    plain = calc_flags.as_flag(
        {
            **line,
            "comment": "x 1500",
            "quote": "Flow : 1500",
            "code": "c",
            "code_compare": None,
        },
        calc_flags.FORMULA,
    )
    assert plain["comment"].endswith(
        "x 1500"
    )  # a figure that is not ambiguous is shown


def test_the_quote_flag_is_on_the_team_note_of_the_sent_card(ai_first):
    from app import aim_review_sheet as SH
    from app import aim_review_view as V

    d = _decide(
        "Not met",
        "Invented AI words.",
        quote="Invented quote that is not on the page",
        nums=None,
    )
    comments, _ = V.comments_and_confirmations([_point(d)])
    assert len(
        comments
    ) == 1 and "Quote not found by code, to be checked." in SH.team_note(comments[0])


def test_by_number_never_makes_a_concern_with_the_switch_on(ai_first):
    """`steps._ask` never meets a failed compare under AI-first (`by_ai` makes it a calculation); the rule holds on its own too."""
    from app.aim_review.updates import forced

    assert not any(
        FW.by_number(f, n) for f in (True, False) for n in (None, {"paper_value": "21"})
    )
    with forced(False):
        assert FW.by_number(True, None) and FW.by_number(False, {"paper_value": "21"})


# --- a signed review is viewed as it was signed (final review of #2183, S5): the switch state is recorded with the sign-off ---


def _signed_world(monkeypatch, on: bool):
    """An invented finished run with a Met code calculated on, a Question with numbers and an AI Not met with numbers."""
    import json

    from app.config import settings
    from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
    from tests.test_g_signoff import CODE, client

    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", on, raising=False)
    calc = {"result": "calculated", "why": "21 barg <= 20 barg: false", "read_from": "verified quotes", "op": "<=",
            "rule": [20.0, "barg"], "paper": [21.0, "barg"], "compared": "fail"}  # fmt: skip
    nums = json.dumps(dict(NUMS))
    rows = [
        _line(1, "Met", "AI opinion: met", quote="Set pressure (barg) : 21", numbers_json=nums, code_compare_json=json.dumps(calc),
              code_note=f"{FW.CALCULATION}: 21 barg <= 20 barg: false (operator <= from the rule's verified words)"),
        _line(2, "Question", "Question", quote="Set pressure (barg) : 19", numbers_json=nums, ask="confirm",
              comment="Please confirm the invented value."),
        _line(3, "Not met", "AI opinion: not met", quote="Set pressure (barg) : 21", numbers_json=nums),
    ]  # fmt: skip
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(RUN, rows)
    return client(PAPER, BOOK), f"/api/reviews/papers/{PAPER}/general", RUN, CODE


def _shape(page: dict) -> list:
    """What the switch decides on a page: classes, asks, compared words and the number facts."""
    return [
        [(p["n"], p.get("compared"), p.get("compare_kind"), p.get("number_at_stake"), p.get("to_confirm")) for p in page["points"]],
        [(c["n"], c.get("severity"), c.get("basis"), c.get("we_ask")) for c in page["comments"]],
        [(c["n"], c.get("to_confirm"), c.get("we_ask")) for c in page["confirmations"]],
    ]  # fmt: skip


@pytest.mark.parametrize("signed_on", [True, False])
def test_a_signed_review_is_viewed_with_the_switch_it_was_signed_with(
    temp_db,  # noqa: F811
    monkeypatch,
    signed_on,
):
    from app.config import settings

    c, base, run, code = _signed_world(monkeypatch, signed_on)
    before = _shape(c.get(f"{base}?run_id={run}").json())
    assert c.post(f"{base}/accept-rest", json={"run_id": run}).status_code == 200
    assert (
        c.post(f"{base}/signoff", json={"run_id": run, "review_code": code}).status_code
        == 200
    )
    from app import aim_review_card, aim_review_signoff, db

    # a sign-off with the switch off records nothing for it (an older sign-off is the same): viewed with the switch off
    recorded = aim_review_signoff.card_rules(db.connect(), run)
    assert (aim_review_card.RULE_AI_FIRST_NUMBERS in recorded) is signed_on
    for now in (True, False):
        monkeypatch.setattr(
            settings, "aim_ai_first_numbers_enabled", now, raising=False
        )
        page = c.get(f"{base}?run_id={run}").json()
        assert page["signoff"]["signed"] and _shape(page) == before, (signed_on, now)


def test_the_switch_changes_the_unsigned_view(temp_db, monkeypatch):  # noqa: F811
    """The test above compares something the switch decides: unsigned, the two views differ."""
    from app.config import settings

    c, base, run, _code = _signed_world(monkeypatch, True)
    on = _shape(c.get(f"{base}?run_id={run}").json())
    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", False, raising=False)
    assert _shape(c.get(f"{base}?run_id={run}").json()) != on


def test_the_contractor_and_client_files_count_the_flags_as_internal_checks():
    """Final review of #2183 (SHOULD 1): the team's wording stays in the team file; the counts are the same (M + K = N)."""
    from app import aim_review_contractor as C

    counts = {"points": 10, "in_file": 5, "not_issued": 5, "rows": 5, "comments": 3, "confirmations": 2,
              "reasons": {C.REASON_CALC_FLAG: 3, C.REASON_NO_COMMENT_RAISED: 2}}  # fmt: skip
    for outward in (C.issued_statement(counts, C.THIS_FILE), C.statement(counts)):
        assert "3 internal checks" in outward and C.REASON_CALC_FLAG not in outward
    team = C.issued_statement(counts, C.CONTRACTOR_FILE)
    assert f"3 {C.REASON_CALC_FLAG}" in team and "internal checks" not in team
    said = C.parse_issued(C.issued_statement(counts, C.THIS_FILE))
    assert said["reasons_sum"] == said["not_issued"] == 5


def test_round_two_and_the_joins_still_know_a_calculated_line(ai_first):
    """Final review of #2183 (SHOULD 2): AI-first blanks a calculated line's compared words, but Round 2's limit and the
    one-finding join still see that code compared it; a book the viewer may not open gives no limit."""
    from app import aim_review_one_finding as OF
    from app import aim_review_view as V
    from app.aim_round2 import _code_limit

    d = _value("Met", "21")
    stored = [_line(d)]
    p = _point(d)
    assert p["compared"] == "" and p["compare_result"] == "calculated"
    assert _code_limit({"n": 1}, {1: p}, stored) == {
        "op": "<=",
        "value": "20",
        "unit": "barg",
    }
    hidden = {**p, "standard": V.HIDDEN_BOOK_WORDS}
    assert _code_limit({"n": 1}, {1: hidden}, stored) is None
    assert not OF._plain({**p, "label": "Question", "shown_label": "Question"})


def test_the_sign_bar_lists_and_counts_the_calculation_flags(ai_first):
    """Final review of #2183 (SHOULD 3): the engineer sees each calculation flag before signing, counted."""
    from app.aim_review import calc_flags

    flag = calc_flags.as_flag(dict(FORMULA_LINE), calc_flags.FORMULA)
    points = [
        {**_point(_value("Met", "21")), "n": 1},
        {**flag, "code_note": flag["code"], "n": 2},
    ]
    assert calc_flags.signer_list({"points": points}) == [
        {"part": "point", "n": 2, "kind": aim_review.CALC_FLAG}
    ]
