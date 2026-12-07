"""`_decide`, code's part of every judgment of the general review: one test per branch (contract section A)."""

from __future__ import annotations

import json

import pytest

from app.aim_review import code_numbers as CN
from app.aim_review import editor as ED
from app.aim_review import engine as E
from app.aim_review import steps as S
from app.aim_review.fail_words import AI_PAIRED_OPERATOR
from app.aim_review.paper import Paper

PAGES = {
    1: "Design pressure of the test item: 12 bar gauge at the inlet\nOperating temperature: 80 degC at the outlet\n",
    2: "Noise level of the test item: to be advised by the vendor later\nBody material: carbon steel, grade to buyer list\n",
}
PAPER = Paper(paper_id="doc_p", pages=PAGES)
BOOKS = {"B01": {"alias": "B01", "book": "doc_b", "identifier": "QX-STD-101"}}


def _item(kind="presence", source=S.HELD, **kw):
    it = {
        "id": "C001",
        "book": "B01" if source == S.HELD else "",
        "clause": "4.1",
        "source": source,
        "topic": "t",
        "kind": kind,
    }
    it.update(kw)
    return it


def test_no_answer_is_a_not_judged_question():
    d = S._decide(_item(), None, PAPER, BOOKS, "aim_judge: no_json")
    assert d["label"] == "Question"
    assert d["code"] == S.NOT_JUDGED
    assert d["comment"] == "not judged (aim_judge: no_json)"


def test_an_unverified_quote_never_carries_a_verdict():
    j = {
        "label": "Not met",
        "quote": "a sentence that is on no page of this paper at all",
        "page": 1,
    }
    d = S._decide(_item(), j, PAPER, BOOKS, "")
    assert d["label"] == "Question"
    assert "paper quote not found by code" in d["code"]
    assert d["quote"] == "" and d["quote_unverified"] == j["quote"]


def test_a_verdict_with_no_quote_is_a_question():
    d = S._decide(_item(), {"label": "Met", "quote": ""}, PAPER, BOOKS, "")
    assert d["label"] == "Question"
    assert "no paper quote for a verdict" in d["code"]


def test_a_value_the_vendor_left_open_is_a_question_never_a_verdict():
    j = {
        "label": "Not met",
        "quote": "Noise level of the test item: to be advised by the vendor later",
        "page": 2,
    }
    d = S._decide(_item(), j, PAPER, BOOKS, "")
    assert d["label"] == "Question"
    assert "left open by the vendor" in d["code"]
    assert d["page"] == 2


def test_the_model_saying_deferred_is_enough_for_a_question():
    j = {
        "label": "Met",
        "quote": "Body material: carbon steel, grade to buyer list",
        "page": 2,
        "deferred": True,
    }
    assert S._decide(_item(), j, PAPER, BOOKS, "")["label"] == "Question"


def test_a_paper_value_not_in_the_verified_quote_is_a_question():
    j = {
        "label": "Met",
        "quote": "Design pressure of the test item: 12 bar gauge at the inlet",
        "page": 1,
        "numbers": {
            "paper_value": "15",
            "paper_unit": "bar",
            "operator": "<=",
            "rule_value": "20",
            "rule_unit": "bar",
        },
    }
    d = S._decide(_item(kind="limit"), j, PAPER, BOOKS, "")
    assert d["label"] == "Question"
    assert "not in the verified quote" in d["code"]
    assert d["code_compare"] is None


@pytest.mark.usefixtures("comparison_only")
def test_code_compares_the_numbers_and_decides_the_label():
    quote = "Design pressure of the test item: 12 bar gauge at the inlet"
    fail = {
        "label": "Met",
        "quote": quote,
        "page": 1,
        "numbers": {
            "paper_value": "12",
            "paper_unit": "bar",
            "operator": "<=",
            "rule_value": "10",
            "rule_unit": "bar",
        },
    }
    # the item's verified rule quote states the limit (review R1, B1: the rule value, unit and operator come from it)
    d = S._decide(
        _item(kind="limit", rule_quote="The pressure shall not exceed 10 bar."),
        fail,
        PAPER,
        BOOKS,
        "",
    )
    assert d["label"] == "Not met"  # the model said Met; code compared 12 <= 10: false
    assert d["code_compare"]["result"] == "fail"
    ok = dict(fail, label="Not met", numbers=dict(fail["numbers"], rule_value="20"))
    item = _item(kind="limit", rule_quote="The pressure shall not exceed 20 bar.")
    assert S._decide(item, ok, PAPER, BOOKS, "")["label"] == "Met"


@pytest.mark.usefixtures("comparison_only")
def test_two_units_of_one_quantity_are_converted_by_the_apps_unit_code():
    quote = "Design pressure of the test item: 12 bar gauge at the inlet"
    j = {
        "label": "Met",
        "quote": quote,
        "page": 1,
        "numbers": {
            "paper_value": "12",
            "paper_unit": "bar",
            "operator": "<=",
            "rule_value": "150",
            "rule_unit": "psi",
        },
    }
    d = S._decide(
        _item(kind="limit", rule_quote="The pressure shall not exceed 150 psi."),
        j,
        PAPER,
        BOOKS,
        "",
    )
    assert d["label"] == "Not met"  # 12 bar is about 174 psi
    j["numbers"]["rule_value"] = "200"
    item = _item(kind="limit", rule_quote="The pressure shall not exceed 200 psi.")
    assert S._decide(item, j, PAPER, BOOKS, "")["label"] == "Met"


def test_units_of_different_quantities_are_never_compared():
    quote = "Operating temperature: 80 degC at the outlet"
    j = {
        "label": "Met",
        "quote": quote,
        "page": 1,
        "numbers": {
            "paper_value": "80",
            "paper_unit": "degC",
            "operator": "<=",
            "rule_value": "100",
            "rule_unit": "mm",
        },
    }
    d = S._decide(
        _item(kind="limit", rule_quote="The length shall not exceed 100 mm."),
        j,
        PAPER,
        BOOKS,
        "",
    )
    assert d["label"] == "Question"
    assert d["code_compare"]["result"] == "cannot"


def test_a_limit_without_numbers_is_a_question():
    j = {
        "label": "Met",
        "quote": "Design pressure of the test item: 12 bar gauge at the inlet",
        "page": 1,
    }
    d = S._decide(_item(kind="limit"), j, PAPER, BOOKS, "")
    assert d["label"] == "Question"
    assert "a limit with no numbers" in d["code"]


def test_a_presence_item_keeps_a_verified_verdict():
    j = {
        "label": "Met",
        "quote": "Operating temperature: 80 degC at the outlet",
        "page": 1,
    }
    d = S._decide(_item(kind="presence"), j, PAPER, BOOKS, "")
    assert d["label"] == "Met" and d["page"] == 1 and d["code"] == ""


def test_a_knowledge_item_is_never_met_or_not_met():
    j = {
        "label": "Not met",
        "quote": "Operating temperature: 80 degC at the outlet",
        "page": 1,
    }
    d = S._decide(_item(source=S.KNOWLEDGE), j, PAPER, BOOKS, "")
    assert d["label"] == "AI opinion"
    assert "never Met or Not met" in d["code"]
    assert (
        S._decide(_item(source=S.KNOWLEDGE), dict(j, label="Met"), PAPER, BOOKS, "")[
            "label"
        ]
        == "Does not apply"
    )


def test_knowledge_numbers_are_never_compared():
    j = {
        "label": "Met",
        "quote": "Design pressure of the test item: 12 bar gauge at the inlet",
        "page": 1,
        "numbers": {
            "paper_value": "12",
            "paper_unit": "bar",
            "operator": "<=",
            "rule_value": "10",
            "rule_unit": "bar",
        },
    }
    d = S._decide(_item(source=S.KNOWLEDGE, kind="limit"), j, PAPER, BOOKS, "")
    assert d["code_compare"] is None and d["label"] == "Does not apply"


def test_an_unknown_label_is_a_question():
    j = {
        "label": "Compliant",
        "quote": "Operating temperature: 80 degC at the outlet",
        "page": 1,
    }
    assert S._decide(_item(), j, PAPER, BOOKS, "")["label"] == "Question"


@pytest.mark.usefixtures("comparison_only")
def test_the_line_columns_carry_the_comparison_as_json():
    from app.aim_review.engine import to_line

    j = {
        "label": "Met",
        "quote": "Design pressure of the test item: 12 bar gauge at the inlet",
        "page": 1,
        "numbers": {
            "paper_value": "12",
            "paper_unit": "bar",
            "operator": "<=",
            "rule_value": "20",
            "rule_unit": "bar",
        },
    }
    item = _item(kind="limit", rule_quote="The pressure shall not exceed 20 bar.")
    line = to_line(1, S._decide(item, j, PAPER, BOOKS, ""))
    assert json.loads(line["code_compare_json"])["result"] == "pass"
    assert json.loads(line["numbers_json"])["rule_value"] == "20"
    assert line["standard"] == "QX-STD-101" and line["line_no"] == 1


# ---- review R1, B1 and B2: the code stamp rests on the verified quotes only; a value left to the vendor is always a Question ----

RULE_20 = "The design pressure of the item shall not exceed 20 bar gauge in any case."
J12 = {
    "label": "Not met",
    "quote": "Design pressure of the test item: 12 bar gauge at the inlet",
    "page": 1,
}


@pytest.mark.parametrize(
    ("numbers", "why"),
    [
        ({"paper_value": "12", "paper_unit": "bar", "operator": "<=", "rule_value": "10", "rule_unit": "bar"},
         "the rule value is not in the rule's verified words"),
        ({"paper_value": "13", "paper_unit": "bar", "operator": "<=", "rule_value": "20", "rule_unit": "bar"},
         "the paper value is not in the verified quote"),
    ],
)  # fmt: skip
def test_a_value_the_quotes_do_not_state_never_earns_a_code_stamp(numbers, why):
    d = S._decide(
        _item(kind="limit", rule_quote=RULE_20),
        dict(J12, numbers=numbers),
        PAPER,
        BOOKS,
        "",
    )
    assert d["label"] == "Question" and d["code_compare"] is None and why in d["code"]


@pytest.mark.usefixtures("comparison_only")
def test_units_and_operator_are_read_from_the_quotes_not_from_the_answer():
    """The model says MPa and >=; the quotes say 12 bar and 'shall not exceed 20 bar': code compares 12 bar <= 20 bar."""
    nums = {
        "paper_value": "12",
        "paper_unit": "MPa",
        "operator": ">=",
        "rule_value": "20",
        "rule_unit": "bar",
    }
    d = S._decide(
        _item(kind="limit", rule_quote=RULE_20),
        dict(J12, label="Not met", numbers=nums),
        PAPER,
        BOOKS,
        "",
    )
    assert d["code_compare"]["result"] == "pass" and d["label"] == "Met"
    assert d["code_compare"]["why"].startswith("12 bar <= 20 bar")
    assert "read from the quotes" in d["code"]


def test_a_rule_without_a_comparison_word_is_a_question():
    nums = {
        "paper_value": "12",
        "paper_unit": "bar",
        "operator": "<=",
        "rule_value": "20",
        "rule_unit": "bar",
    }
    item = _item(kind="limit", rule_quote="The design pressure is 20 bar.")
    d = S._decide(item, dict(J12, numbers=nums), PAPER, BOOKS, "")
    assert d["label"] == "Question" and "no comparison" in d["code"]


@pytest.mark.parametrize("label", ["Met", "Not met", "AI opinion", "Does not apply"])
@pytest.mark.parametrize(
    "value",
    [
        "*",
        "VTA",
        "TBA",
        "TBD",
        "By Contractor",
        "By Vendor",
        "to be advised by the vendor later",
        "Later",
    ],
)
def test_any_label_on_a_value_left_to_the_vendor_is_a_question_and_reaches_the_store(
    label, value
):
    from app import aim_review_store
    from app.aim_review.engine import to_line

    pages = {1: f"Invented field of the test item: {value}\n"}
    d = S._decide(
        _item(),
        {
            "label": label,
            "quote": f"Invented field of the test item: {value}",
            "page": 1,
        },
        Paper("doc_x", pages),
        BOOKS,
        "",
    )
    assert d["label"] == "Question" and d["deferred"] is True, (label, value)
    line = to_line(1, d)
    assert line["deferred"] is True
    assert aim_review_store.shown_label("Met", None, line["deferred"]) == "Question"


def test_a_stated_value_is_not_taken_for_a_deferred_one():
    pages = {1: "Body material of the test item: carbon steel\n"}
    j = {
        "label": "Met",
        "quote": "Body material of the test item: carbon steel",
        "page": 1,
    }
    d = S._decide(_item(), j, Paper("doc_x", pages), BOOKS, "")
    assert d["label"] == "Met" and d["deferred"] is False


# ---- a figure the contractor FILLED IN beside a who-supplies note ("345 psig (By Contractor)") is a STATED value (owner, 18 Nov
# 2026 after live: "judge a filled-in value beside (By Contractor)"; it replaces the earlier provisional rule). Pass or Fail only
# when CODE compared it with a held rule; an AI Met / Not met stays an AI verdict; the note "filled in by the contractor" stays on
# the line; a who-supplies note with NO figure stays a Question (invented values).

OPEN_PAGES = {
    1: "Set pressure 345 psig (By Contractor, as per Code)\nInlet size psig (By Contractor)\n",
    2: "Back pressure 345 psig TBC\nWall thickness 12 mm *\nSeat material By Vendor\n",
}
OPEN_PAPER = Paper(paper_id="doc_open", pages=OPEN_PAGES)
STATED = "Set pressure 345 psig (By Contractor, as per Code)"


def _stated(label="Met", limit="315"):
    j = {"label": label, "quote": STATED, "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": "345", "paper_unit": "psig", "operator": "<=", "rule_value": limit, "rule_unit": "psig"}}  # fmt: skip
    item = _item(
        kind="limit", rule_quote=f"The set pressure shall not exceed {limit} psig."
    )
    return S._decide(item, j, OPEN_PAPER, BOOKS, "")


def _sent(d) -> bool:
    from app import aim_review
    from app.aim_review.engine import to_line

    return aim_review.sendable(to_line(1, d))


def _shown(d) -> str:
    from app import aim_review_store
    from app.aim_review.engine import to_line

    line = to_line(1, d)
    return aim_review_store.shown_label(
        line["label"], line["code_compare_json"], line["deferred"], line["code_note"]
    )


@pytest.mark.usefixtures("comparison_only")
def test_a_filled_figure_over_a_held_limit_is_a_fail_compared_by_code_with_the_note():
    from app import aim_review_store

    d = _stated(
        label="Met", limit="315"
    )  # the model said Met; code compared 345 <= 315: false
    assert (
        d["label"] == "Not met" and d["code_compare"]["result"] == "fail" and _sent(d)
    )
    assert (
        _shown(d) == aim_review_store.FAIL_BY_CODE and S.CONTRACTOR_FILLED in d["code"]
    )
    assert d["quote"] == STATED and not d["deferred"]


@pytest.mark.usefixtures("comparison_only")
def test_a_filled_figure_under_a_held_limit_is_a_pass_by_code_and_not_sent():
    from app import aim_review_store

    d = _stated(label="Not met", limit="400")
    assert (
        d["label"] == "Met"
        and _shown(d) == aim_review_store.PASS_BY_CODE
        and not _sent(d)
    )
    assert S.CONTRACTOR_FILLED in d["code"]


@pytest.mark.parametrize("label", ["Met", "Not met"])
def test_a_filled_figure_code_did_not_compare_stays_an_ai_verdict_never_by_code(label):
    from app import aim_review_store

    j = {
        "label": label,
        "quote": STATED,
        "page": 1,
        "comment": "the model's words",
    }  # no numbers: no comparison
    d = S._decide(_item(), j, OPEN_PAPER, BOOKS, "")
    assert (
        d["label"] == label
        and d["code_compare"] is None
        and S.CONTRACTOR_FILLED in d["code"]
    )
    assert _shown(d) not in (
        aim_review_store.PASS_BY_CODE,
        aim_review_store.FAIL_BY_CODE,
    )
    assert _shown(d).startswith("AI opinion")


def test_a_filled_figure_with_numbers_but_no_held_rule_is_never_by_code():
    from app import aim_review_store

    j = {"label": "Not met", "quote": STATED, "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": "345", "paper_unit": "psig", "operator": "<=", "rule_value": "315", "rule_unit": "psig"}}  # fmt: skip
    d = S._decide(_item(source=S.KNOWLEDGE), j, OPEN_PAPER, BOOKS, "")
    assert d["code_compare"] is None and _shown(d) not in (
        aim_review_store.PASS_BY_CODE,
        aim_review_store.FAIL_BY_CODE,
    )
    assert d["label"] == "AI opinion" and S.CONTRACTOR_FILLED in d["code"]


def test_the_judges_left_open_flag_never_turns_a_filled_figure_into_a_question():
    j = {"label": "Met", "quote": STATED, "page": 1, "comment": "c", "deferred": True}
    d = S._decide(_item(), j, OPEN_PAPER, BOOKS, "")
    assert d["label"] == "Met" and not d["deferred"]


# ---- paper vs paper: the value AND its limit are on the paper (the lead, 18 Nov 2026; invented values) ------------------------

PP_PAGES = {
    1: "Set pressure 345 psig (By Contractor)\nDesign pressure 12 bar gauge at the inlet\n",
    2: "Allowed pressure of the protected item 22.2 barg\nMaximum working pressure of the item 20 bar gauge\n",
}
PP_PAPER = Paper(paper_id="doc_pp", pages=PP_PAGES)
SET_ABOVE = (
    "The set pressure shall not exceed the allowed pressure of the protected item."
)
NO_OP = "The set pressure is chosen against the allowed pressure of the protected item."


def _pp(
    quote,
    value,
    unit,
    limit,
    limit_unit,
    limit_quote,
    rule_quote,
    label="Not met",
    op="<=",
):
    j = {"label": label, "quote": quote, "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": value, "paper_unit": unit, "operator": op, "rule_value": limit,
                     "rule_unit": limit_unit, "limit_quote": limit_quote, "limit_page": 2}}  # fmt: skip
    return S._decide(_item(kind="limit", rule_quote=rule_quote), j, PP_PAPER, BOOKS, "")


def test_a_filled_figure_over_a_limit_the_paper_states_is_a_sent_ai_opinion_with_both_numbers():
    """Paper vs paper is never a code verdict (the AI paired the values): an AI opinion with both numbers and the note."""
    from app import aim_review_store

    d = _pp("Set pressure 345 psig (By Contractor)", "345", "psig", "22.2", "barg",
            "Allowed pressure of the protected item 22.2 barg", SET_ABOVE)  # fmt: skip
    assert (
        d["code_compare"]["read_from"] == "verified paper quotes"
        and _computed(d["code_compare"]) == "fail"
    )
    assert _sent(d) and _shown(d) not in (
        aim_review_store.PASS_BY_CODE,
        aim_review_store.FAIL_BY_CODE,
    )
    assert (
        S.CONTRACTOR_FILLED in d["code"]
        and "22.2 barg (22.2 barg is 322 psig) stated on page 2" in d["comment"]
    )


RULE_OP = "The design pressure shall not exceed the working pressure."


@pytest.mark.parametrize("label", ["Met", "Not met"])
@pytest.mark.parametrize(("limit", "result"), [("20", "pass"), ("10", "fail")])
def test_a_verified_rule_operator_with_a_paper_limit_never_yields_pass_or_fail(
    label, limit, result
):
    """The lead, 18 Nov 2026: the model chose which paper number is the limit, so code did not prove the pairing. Even with the
    operator from the rule's verified words, a paper-vs-paper compare is an AI opinion, never "compared by code"."""
    from app import aim_review_store
    from app.aim_review.engine import to_line

    pages = {**PP_PAGES, 3: f"Maximum working pressure of the item {limit} bar gauge\n"}
    j = {"label": label, "quote": "Design pressure 12 bar gauge at the inlet", "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": "12", "paper_unit": "bar", "operator": "<=", "rule_value": limit, "rule_unit": "bar",
                     "limit_quote": f"Maximum working pressure of the item {limit} bar gauge", "limit_page": 3}}  # fmt: skip
    d = S._decide(
        _item(kind="limit", rule_quote=RULE_OP), j, Paper("doc_pp3", pages), BOOKS, ""
    )
    assert d["label"] == "AI opinion" and _computed(d["code_compare"]) == result
    assert d["code_compare"]["op_from"] == "the rule's verified words"
    line = to_line(1, d)
    shown = aim_review_store.shown_label(
        line["label"], line["code_compare_json"], line["deferred"]
    )
    assert shown not in (aim_review_store.PASS_BY_CODE, aim_review_store.FAIL_BY_CODE)
    if result == "pass":
        # held back by APPENDING the note: the line keeps its other notes (light check d8c11c00, note 1)
        assert d["code"].endswith("; paper_compare_passed") and not _sent(d)
    else:
        assert "code compared two values of the paper: 12 bar <= 10 bar: false" in d[
            "code"
        ] and _sent(d)
        assert d["comment"] == (
            "The stated 12 bar is above the 10 bar stated on page 3; contractor to confirm the value. "
            "the model's words"
        )


def test_a_limit_in_the_judged_quote_itself_names_the_judged_page():
    pages = {
        4: "Operating pressure 18 bar gauge, allowed pressure 15 bar gauge at the inlet\n"
    }
    j = {"label": "Not met", "quote": "Operating pressure 18 bar gauge, allowed pressure 15 bar gauge", "page": 4,
         "numbers": {"paper_value": "18", "paper_unit": "bar", "operator": "<=", "rule_value": "15", "rule_unit": "bar"}}  # fmt: skip
    d = S._decide(
        _item(kind="limit", rule_quote=RULE_OP), j, Paper("doc_pp4", pages), BOOKS, ""
    )
    assert (
        d["label"] == "AI opinion"
        and _computed(d["code_compare"]) == "fail"
        and _sent(d)
    )
    assert d["comment"].startswith(
        "The stated 18 bar is above the 15 bar stated on page 4;"
    )


def test_a_paper_limit_with_no_operator_in_any_rule_is_an_ai_opinion_never_a_code_verdict():
    from app import aim_review_store
    from app.aim_review.engine import to_line

    d = _pp("Design pressure 12 bar gauge at the inlet", "12", "bar", "20", "bar",
            "Maximum working pressure of the item 20 bar gauge", "The design pressure is compared with the working pressure.",
            label="Met")  # fmt: skip
    assert (
        d["label"] == "AI opinion" and d["code_compare"]["op_from"] == "the AI's answer"
    )
    # the numbers PASS with the AI's operator: no finding, held back in All points (the lead, 18 Nov 2026)
    assert d["code"].endswith("; paper_compare_passed") and not _sent(
        d
    )  # notes kept, the hold-back appended
    assert d["code_compare"]["why"] == f"{AI_PAIRED_OPERATOR}: 12 bar <= 20 bar: true"
    line = to_line(1, d)
    shown = aim_review_store.shown_label(
        line["label"], line["code_compare_json"], line["deferred"]
    )
    assert shown not in (aim_review_store.PASS_BY_CODE, aim_review_store.FAIL_BY_CODE)


def test_a_paper_compare_with_no_rule_operator_that_fails_is_a_sent_ai_opinion():
    d = _pp("Design pressure 12 bar gauge at the inlet", "12", "bar", "20", "bar",
            "Maximum working pressure of the item 20 bar gauge", "The design pressure is compared with the working pressure.",
            label="Not met", op=">=")  # fmt: skip
    assert d["label"] == "AI opinion" and _computed(d["code_compare"]) == "fail"
    assert "code compared two values of the paper: 12 bar >= 20 bar: false" in d[
        "code"
    ] and _sent(d)


def test_a_limit_quote_that_is_not_on_the_paper_is_never_compared():
    d = _pp("Design pressure 12 bar gauge at the inlet", "12", "bar", "20", "bar",
            "Maximum working pressure 20 bar gauge as invented here", SET_ABOVE, label="Met")  # fmt: skip
    assert d["label"] == "Question" and d["code_compare"] is None
    assert "nor in a verified quote of the paper" in d["code"]


@pytest.mark.parametrize(
    "rule_quote,op",
    [
        ("The set pressure shall not exceed the allowed pressure.", "<="),
        ("The thickness shall be at least the minimum required by the code.", ">="),
        ("The set pressure is chosen against the allowed pressure.", None),
        (
            "The minimum design temperature shall not exceed the operating temperature.",
            None,
        ),  # two comparisons: never guessed
    ],
)
def test_the_rule_operator_is_read_only_when_the_words_name_one(rule_quote, op):
    from app.aim_review.verify import rule_operator

    assert rule_operator(rule_quote) == op


@pytest.mark.parametrize(
    "quote,page",
    [
        ("Inlet size psig (By Contractor)", 1),  # a who-supplies note with no figure
        ("Back pressure 345 psig TBC", 2),  # a pending marker beside a figure
        ("Wall thickness 12 mm *", 2),  # a lone star beside a figure
        ("Seat material By Vendor", 2),  # who supplies, nothing stated
    ],
)
@pytest.mark.parametrize("label", ["Met", "Not met"])
def test_a_value_left_open_is_a_plain_sent_question(quote, page, label):
    d = S._decide(
        _item(), {"label": label, "quote": quote, "page": page}, OPEN_PAPER, BOOKS, ""
    )
    assert d["label"] == "Question" and d["deferred"] is True, (quote, label)
    assert d["code"] not in ("provisional", "provisional_fails") and _sent(d)


@pytest.mark.parametrize(
    "quote,left_open,provisional",
    [
        ("Set pressure 345 psig (By Contractor, as per Code)", False, True),
        ("Set pressure: 345 psig by vendor", False, True),
        ("Set pressure psig (By Contractor)", True, False),
        ("345 psig TBC", True, False),
        ("12 mm *", True, False),
        ("345 (*) psig", True, False),
        ("By Vendor", True, False),
        ("Noise level: 85 dBA, vendor to confirm", True, False),
        ("Noise level: to be confirmed", True, False),
        ("Rated speed 1480 rpm later", True, False),
        (
            "Rated flow 24 m3/h * see note 3",
            False,
            False,
        ),  # a star that points at a note is no value mark
        (
            "Item 2 set pressure: psig by vendor",
            True,
            False,
        ),  # "Item 2" is a pointer, no figure for the value
        ("Body material: carbon steel", False, False),
        ("Seal flush plan: N/A", False, False),
    ],
)
def test_pending_who_supplies_and_provisional_are_told_apart(
    quote, left_open, provisional
):
    from app import blank_markers

    assert blank_markers.value_left_open(quote) is left_open, quote
    assert blank_markers.is_provisional_figure(quote) is provisional, quote


# ---- light check d8c11c00 (18 Nov 2026): note 1, the AI's own Not met on its own operator is sent ------------------------------


def test_a_passed_paper_compare_on_the_ais_operator_is_sent_when_the_ai_said_not_met():
    d = _pp("Design pressure 12 bar gauge at the inlet", "12", "bar", "20", "bar",
            "Maximum working pressure of the item 20 bar gauge", "The design pressure is compared with the working pressure.",
            label="Not met")  # fmt: skip
    assert d["label"] == "AI opinion" and _computed(d["code_compare"]) == "pass"
    assert "paper_compare_passed" not in d["code"] and _sent(d)
    assert "code compared two values of the paper: 12 bar <= 20 bar: true" in d["code"]


# ---- light check d8c11c00, L1: the forms the round-1 list caught are open again (invented values) -----------------------------


@pytest.mark.parametrize(
    "quote",
    [
        "Design pressure of the test item: 25 bar gauge (HOLD)",  # hold, bracketed beside a figure
        "Design pressure of the test item: 25 bar gauge HOLD",
        "Flushing plan of the test item: later stage",
        "Gasket of the test item: to be supplied",
        "Gasket of the test item: to be provided",
        "Gasket of the test item: to be furnished",
    ],
)
@pytest.mark.parametrize("label", ["Met", "Not met", "AI opinion"])
def test_a_hold_a_later_stage_or_a_to_be_supplied_value_is_a_question(quote, label):
    from app import aim_review_store
    from app.aim_review.engine import to_line

    pages = {1: quote + "\n"}
    j = {"label": label, "quote": quote, "page": 1,
         "numbers": {"paper_value": "25", "paper_unit": "bar", "operator": "<=", "rule_value": "20", "rule_unit": "bar"}}  # fmt: skip
    d = S._decide(
        _item(kind="limit", rule_quote=RULE_20), j, Paper("doc_l1", pages), BOOKS, ""
    )
    assert d["label"] == "Question", (quote, label, d["label"])
    line = to_line(1, d)
    shown = aim_review_store.shown_label(
        line["label"], line["code_compare_json"], line["deferred"]
    )
    assert shown not in (aim_review_store.PASS_BY_CODE, aim_review_store.FAIL_BY_CODE)


#: Every form of the round-1 list (the experiment's `_DEFERRED` plus `blank_markers.names_a_marker`), as printed there.
ROUND1_FORMS = [
    "TBA", "TBC", "TBD", "to be advised", "to be confirmed", "to be determined", "to be provided", "to be supplied",
    "by vendor", "by the vendor", "by contractor", "by the contractor", "by manufacturer", "by others", "by seller",
    "by supplier", "by bidder", "by contractor / vendor", "later stage", "later", "(later)", "hold", "(hold)",
    "to be specified", "to be furnished", "to be decided", "vendor to advise", "vendor to confirm", "vendor to specify",
    "vendor to furnish", "vendor to provide", "vendor to state", "vendor to determine", "vendor to decide",
    "contractor to advise", "manufacturer to confirm", "supplier to provide", "seller to state", "bidder to decide",
]  # fmt: skip


@pytest.mark.parametrize("form", ROUND1_FORMS)
def test_no_form_of_the_round1_list_is_lost(form):
    """Alone it leaves the value open; beside a figure it is open or provisional: never a verdict either way."""
    from app import blank_markers

    assert blank_markers.value_left_open(f"Value of the test item: {form}"), form
    beside = f"Value of the test item: 25 bar {form}"
    assert blank_markers.value_left_open(beside) or blank_markers.is_provisional_figure(
        beside
    ), form


@pytest.mark.parametrize(
    "quote",
    [
        "Hydrotest hold time: 30 min",
        "Hold-down bolts of the test item: M20",
        "Drawing: see later revision 2",
    ],
)
def test_a_hold_time_a_hold_down_bolt_and_a_later_revision_are_values(quote):
    from app import blank_markers

    assert not blank_markers.value_left_open(quote)


# ---- several sheets of the same kind in one paper: one line per failing place (the lead, 18 Nov 2026; invented values) ---------

SHEETS = {
    n: f"Sheet {n} of 3, item tag QX-{n}0\nDesign pressure of the test item: {v} bar gauge at the inlet\n"
    for n, v in ((1, 12), (2, 25), (3, 30))
}
SHEET_PAPER = Paper(paper_id="doc_sheets", pages=SHEETS)
RULE_20_ANY = (
    "The design pressure of the item shall not exceed 20 bar gauge in any case."
)


def _on_sheet(n, value, label):
    quote = f"Design pressure of the test item: {value} bar gauge at the inlet"
    return {"label": label, "page": n, "quote": quote, "comment": f"sheet {n}",
            "numbers": {"paper_value": str(value), "paper_unit": "bar", "operator": "<=", "rule_value": "20", "rule_unit": "bar"}}  # fmt: skip


@pytest.mark.usefixtures("comparison_only")
def test_an_item_that_fails_on_two_sheets_gives_two_sent_lines_each_with_its_own_quote():
    js = [
        _on_sheet(1, 12, "Met"),
        _on_sheet(3, 30, "Not met"),
        _on_sheet(2, 25, "Not met"),
    ]
    lines = S._lines_of(
        _item(kind="limit", rule_quote=RULE_20_ANY), js, SHEET_PAPER, BOOKS, "", False
    )
    assert [ln["page"] for ln in lines] == [2, 3] and [
        ln["finding_no"] for ln in lines
    ] == [1, 2]
    assert [ln["quote"] for ln in lines] == [
        "Design pressure of the test item: 25 bar gauge at the inlet",
        "Design pressure of the test item: 30 bar gauge at the inlet",
    ]
    assert all(
        ln["label"] == "Not met"
        and ln["code_compare"]["result"] == "fail"
        and _sent(ln)
        for ln in lines
    )


@pytest.mark.usefixtures("comparison_only")
def test_an_item_that_holds_on_every_sheet_gives_one_line():
    js = [_on_sheet(1, 12, "Met"), _on_sheet(2, 12, "Met"), _on_sheet(3, 12, "Met")]
    pages = {n: SHEETS[1].replace("Sheet 1", f"Sheet {n}") for n in (1, 2, 3)}
    lines = S._lines_of(
        _item(kind="limit", rule_quote=RULE_20_ANY),
        js,
        Paper("doc_h", pages),
        BOOKS,
        "",
        False,
    )
    assert (
        len(lines) == 1 and lines[0]["label"] == "Met" and lines[0]["finding_no"] == 1
    )


def test_the_same_place_from_two_windows_is_one_line():
    js = [
        _on_sheet(2, 25, "Not met"),
        _on_sheet(2, 25, "Not met"),
        {"id": "C001", "not_here": True},
    ]
    lines = S._lines_of(
        _item(kind="limit", rule_quote=RULE_20_ANY), js, SHEET_PAPER, BOOKS, "", True
    )
    assert len(lines) == 1 and lines[0]["page"] == 2


def test_at_most_six_places_per_item_and_the_rest_are_counted():
    pages = {
        n: f"Sheet {n}\nDesign pressure of the test item: {20 + n} bar gauge at the inlet\n"
        for n in range(1, 9)
    }
    js = [_on_sheet(n, 20 + n, "Not met") for n in range(1, 9)]
    lines = S._lines_of(
        _item(kind="limit", rule_quote=RULE_20_ANY),
        js,
        Paper("doc_cap", pages),
        BOOKS,
        "",
        False,
    )
    assert len(lines) == S.MAX_FINDINGS == 6 and [ln["page"] for ln in lines] == [
        1,
        2,
        3,
        4,
        5,
        6,
    ]
    assert "2 more place(s) of this item not listed (at most 6 per item)" in lines[0][
        "code"
    ] and _sent(lines[0])


def test_a_findings_list_in_one_row_is_read_as_places():
    class _Model:
        def ask(self, **_kw):
            return {"judgments": [{"id": "C001", "findings": [_on_sheet(2, 25, "Not met"), _on_sheet(3, 30, "Not met")]},
                                  {"id": "C002", **_on_sheet(1, 12, "Met")}]}  # fmt: skip

    class _Text:
        def pages(self, _doc):
            return {}

        def page(self, _doc, _n):
            return None

    full = {
        "what_to_check": "x",
        "applies_when": "always",
        "paper_fields": [],
        "paper_pages": [],
    }
    one = _item(kind="limit", rule_quote=RULE_20_ANY, **full)
    items = [one, dict(one, id="C002")]
    lines, stop = S.s4_judge(_Model(), SHEET_PAPER, {"books": list(BOOKS.values())}, _Text(), items=items,
                             windows=[[1, 2, 3]], lead="claude-sonnet-5-5")  # fmt: skip
    assert stop == "" and [(ln["item_id"], ln["page"]) for ln in lines] == [
        ("C001", 2),
        ("C001", 3),
        ("C002", 1),
    ]


# ---- S5, the editor: it may only take a sent line off the sheet, each move checked by code (the lead, 18 Nov 2026; light check
# of 5293a8f6, E1: a code-proven failure is never offered; a repeat is the same place; a contradiction answers a "not stated") ----

EDIT_PAGES = {
    1: "Back pressure of the test item: 3 bar gauge built up\nSet pressure of the test item: 25 bar gauge\n"
    "Operating temperature of the test item: 80 degC\n",
    2: "Seat material of the test item: stainless steel\nSet pressure of the test item: 31 bar gauge\n",
}
EDIT_PAPER = Paper(paper_id="doc_edit", pages=EDIT_PAGES)
BP_Q = "Back pressure of the test item: 3 bar gauge built up"


def _sent_line(
    item, field, label="Question", page=1, quote="", comment="c", code="", cmp_=None
):
    return {"item_id": item, "field": field, "label": label, "page": page, "quote": quote, "comment": comment, "code": code,
            "code_compare": cmp_}  # fmt: skip


def _fail(value):
    return {"result": "fail", "why": f"{value} bar <= 20 bar: false", "paper": [float(value), "bar"], "rule": [20.0, "bar"],
            "read_from": "verified quotes", "op": "<="}  # fmt: skip


class _Editor:
    def __init__(self, moves=None, fail=None):
        self.moves, self.fail, self.asked = moves or [], fail, []

    def ask(self, **kw):
        self.asked.append(kw)
        if self.fail:
            from app.aim_review.engine import StepFailed

            raise StepFailed(f"aim_edit: {self.fail}")
        return {"moves": self.moves}


def _edit(lines, moves):
    return ED.s5_edit(_Editor(moves), EDIT_PAPER, lines, "claude-sonnet-5-5")


def _code_failures():
    q1, q2 = (
        "Set pressure of the test item: 25 bar gauge",
        "Set pressure of the test item: 31 bar gauge",
    )
    return [
        _sent_line("C001", "set pressure", label="Not met", page=1, quote=q1, comment="25 bar is above 20 bar", cmp_=_fail(25)),
        _sent_line("C001", "set pressure", label="Not met", page=2, quote=q2, comment="31 bar is above 20 bar", cmp_=_fail(31)),
        _sent_line("C002", "back pressure", comment="the back pressure is not stated"),
    ]  # fmt: skip


def test_probe_a_any_real_words_of_the_page_never_move_a_code_proven_failure():
    lines = _code_failures()
    moves = [
        {
            "n": 1,
            "reason": "paper_states_otherwise",
            "page": 1,
            "quote": "Operating temperature of the test item: 80 degC",
        }
    ]
    assert _edit(lines, moves) == 0 and all(_sent(d) for d in lines)


def test_probe_b_a_failure_at_another_place_is_never_moved_as_a_repeat():
    lines = _code_failures()
    assert _edit(lines, [{"n": 2, "reason": "repeats", "of": 1}]) == 0 and _sent(
        lines[1]
    )


def test_a_code_proven_failure_is_never_offered_to_the_editor():
    lines = _code_failures()
    provisional = _sent_line("C003", "set pressure", page=1, quote="Set pressure of the test item: 25 bar gauge",
                             code="provisional_fails")  # fmt: skip
    model = _Editor()
    ED.s5_edit(model, EDIT_PAPER, [*lines, provisional], "claude-sonnet-5-5")
    shown = model.asked[0]["prompt"]
    assert '"n": 3' in shown and all(f'"n": {n}' not in shown for n in (1, 2, 4))


def test_a_repeat_needs_the_same_page_and_the_same_quote_or_compared_value():
    same = "Seat material of the test item: stainless steel"
    lines = [
        _sent_line("C004", "seat material", page=2, quote=same, comment="is the seat material to the buyer list?"),
        _sent_line("C005", "seat", page=2, quote=same, comment="please confirm the seat material grade"),  # same place
        _sent_line("C004", "seat material", page=1, quote=BP_Q, comment="same item and field, another place"),
        _sent_line("C006", "seat material", page=2, quote="Set pressure of the test item: 31 bar gauge", comment="x"),
    ]  # fmt: skip
    moves = [
        {"n": 2, "reason": "repeats", "of": 1},  # same page, same quote: moved
        {
            "n": 3,
            "reason": "repeats",
            "of": 1,
        },  # same item and field, another page: refused (no "same field" path)
        {
            "n": 4,
            "reason": "repeats",
            "of": 1,
        },  # same page and field, another quote: refused
        {"n": 1, "reason": "repeats", "of": 9},  # no line 9: refused
        {
            "n": 1,
            "reason": "repeats",
            "of": 2,
        },  # line 2 is already off the sheet: refused (never both)
    ]
    assert _edit(lines, moves) == 1
    assert lines[1]["code"] == "edited: repeats line 1" and not _sent(lines[1])
    assert all(_sent(lines[i]) for i in (0, 2, 3))


def test_a_repeat_by_the_same_compared_value_on_the_same_page():
    cmp_ = {"result": "pass", "why": "3 bar <= 5 bar: true", "paper": [3.0, "bar"], "rule": [5.0, "bar"],
            "read_from": "verified paper quotes", "op": "<=", "op_from": "the AI's answer"}  # fmt: skip
    lines = [
        _sent_line("C007", "back pressure", label="AI opinion", quote=BP_Q, cmp_=cmp_),
        _sent_line("C008", "built-up back pressure", label="AI opinion", quote="Back pressure of the test item: 3 bar gauge",
                   cmp_=dict(cmp_)),
    ]  # fmt: skip
    assert _edit(lines, [{"n": 2, "reason": "repeats", "of": 1}]) == 1 and not _sent(
        lines[1]
    )


def test_a_contradiction_only_answers_a_line_that_says_a_thing_is_not_stated():
    lines = [
        _sent_line("C002", "back pressure", comment="the back pressure is not stated"),
        _sent_line(
            "C009",
            "back pressure",
            comment="is the back pressure built up or superimposed?",
        ),  # no "not stated" claim
    ]
    moves = [
        {"n": i, "reason": "paper_states_otherwise", "page": 1, "quote": BP_Q}
        for i in (2, 1)
    ]
    assert _edit(lines, moves) == 1
    assert (
        lines[0]["code"]
        == f'edited: the paper gives a value for this field on page 1: "{BP_Q}"'
        and _sent(lines[1])
    )  # what code checked (N3)


def test_a_contradiction_quote_must_be_on_the_lines_page_and_hold_its_field_with_a_value():
    def one(**kw):
        return [
            _sent_line(
                "C002", "back pressure", comment="the back pressure is not stated", **kw
            )
        ]

    seat = "Seat material of the test item: stainless steel"
    assert (
        _edit(
            one(page=2),
            [{"n": 1, "reason": "paper_states_otherwise", "page": 1, "quote": BP_Q}],
        )
        == 0
    )  # not its page
    assert (
        _edit(
            one(),
            [{"n": 1, "reason": "paper_states_otherwise", "page": 2, "quote": seat}],
        )
        == 0
    )  # its page is 1
    assert (
        _edit(
            one(page=2),
            [{"n": 1, "reason": "paper_states_otherwise", "page": 2, "quote": seat}],
        )
        == 0
    )  # not its field
    no_page = one(
        page=None
    )  # a "not on any page" line: the editor's page, and still its field with a value
    assert (
        _edit(
            no_page,
            [{"n": 1, "reason": "paper_states_otherwise", "page": 1, "quote": BP_Q}],
        )
        == 1
    )


def test_a_field_label_with_a_blank_or_deferral_is_no_value():
    assert ED._states_value(
        "Back pressure of the test item: 3 bar gauge built up", "back pressure"
    )
    for empty in (
        "Back pressure: TBA",
        "Back pressure: ____",
        "Back pressure: By Contractor",
        "Back pressure:",
    ):
        assert not ED._states_value(empty, "back pressure"), empty


def test_a_moved_line_stays_in_all_points_with_its_label_and_reason():
    from app.aim_review.engine import to_line

    lines = _code_failures()
    _edit(
        lines, [{"n": 3, "reason": "paper_states_otherwise", "page": 1, "quote": BP_Q}]
    )
    assert (
        len(lines) == 3
        and lines[2]["label"] == "Question"
        and lines[2]["comment"] == "the back pressure is not stated"
    )
    assert to_line(3, lines[2])["code_note"].startswith(
        "edited: the paper gives a value for this field on page 1:"
    ) and not _sent(lines[2])


def test_the_editor_can_never_add_rewrite_or_relabel_a_line():
    lines = _code_failures()
    before = [dict(d) for d in lines]
    moves = [
        {"n": 99, "reason": "repeats", "of": 1},
        {"add": {"label": "Not met", "comment": "a new finding"}},
        {"n": 3, "label": "Met", "comment": "rewritten"},
        {"n": 3, "reason": "rewrite", "comment": "rewritten"},
        "not a move",
    ]
    assert _edit(lines, moves) == 0 and lines == before


def test_a_failed_editor_call_moves_nothing_and_no_offered_line_means_no_call():
    lines = _code_failures()
    assert (
        ED.s5_edit(_Editor(fail="stop budget"), EDIT_PAPER, lines, "claude-sonnet-5-5")
        == 0
    )
    assert all(d["code"] == "" for d in lines)
    quiet = _Editor()
    assert (
        ED.s5_edit(quiet, EDIT_PAPER, lines[:2], "claude-sonnet-5-5") == 0
        and quiet.asked == []
    )  # only code failures


# ---- a clause number is shown only if the book prints it as a clause (lead, 18 Nov 2026; invented books) ----------------------


@pytest.mark.parametrize(
    "clause,page_text,found",
    [
        (
            "4.2",
            "4.2 Design pressure\nThe design pressure shall not exceed 20 bar.",
            True,
        ),
        ("4.2", "Requirements of section 4.2 apply to every item.", True),
        ("4.2", "4.21 Other heading\nThe item shall be tagged.", False),  # not 4.21
        (
            "28.96",
            "The molar mass M = 28.96 kg/kmol is used in the formula.",
            False,
        ),  # a value, not a clause
        ("Annex B", "Annex B (normative) Testing of the item", True),
        ("6.1.2", "", False),
    ],
)
def test_a_clause_is_found_only_where_the_book_prints_it_as_a_clause(
    clause, page_text, found
):
    from app.aim_review.verify import clause_in_book

    assert clause_in_book(clause, {7: page_text}) is found


class _Text:
    def __init__(self, pages):
        self._pages = pages

    def pages(self, _doc):
        return self._pages


def test_an_unfound_clause_is_dropped_and_noted_the_standard_stays():
    from app.aim_review import verify as V

    line = {
        "book_document_id": "doc_b",
        "clause": "28.96",
        "standard": "QX-STD-101",
        "code": "code compared: x",
    }
    V.keep_clause_if_found(line, _Text({3: "The molar mass M = 28.96 kg/kmol."}))
    assert line["clause"] == "" and line["standard"] == "QX-STD-101"
    assert (
        line["code"] == "code compared: x; clause number not confirmed in the book"
    )  # never a claim the book lacks it
    kept = {"book_document_id": "doc_b", "clause": "4.1", "code": ""}
    V.keep_clause_if_found(kept, _Text({3: "4.1 The item shall be tagged."}))
    assert kept["clause"] == "4.1" and kept["code"] == ""
    never = {
        "book_document_id": "doc_b",
        "clause": "9.9",
        "code": S.NOT_JUDGED,
    }  # a line never judged keeps its one note
    V.keep_clause_if_found(never, _Text({1: "nothing"}))
    assert never["clause"] == "" and never["code"] == S.NOT_JUDGED


@pytest.mark.parametrize(
    "clause,book,found",
    [
        ("Clause 4.2", "4.2 General\nThe item shall be tagged.", True),
        ("Section 5", "5 Materials\nThe body shall be steel.", True),
        ("\u00a74.2", "4.2 General", True),
        (
            "4.2.1 (a)",
            "4.2.1 Marking\n(a) the tag shall be fixed",
            True,
        ),  # found by its base
        (
            "5",
            "5 valves shall be tested before shipment.",
            False,
        ),  # a sentence, not a heading
        ("5", "5 Testing", True),
    ],
)
def test_clause_words_and_sub_items_are_read_as_the_book_prints_them(
    clause, book, found
):
    from app.aim_review.verify import clause_in_book

    assert clause_in_book(clause, {1: book}) is found


def test_a_clause_heading_far_before_the_rules_page_is_found_in_the_whole_book():
    from app.aim_review.verify import clause_in_book

    pages = {
        1: "4.2 General requirements",
        **dict.fromkeys(range(2, 12), "running text of the invented book"),
    }
    assert clause_in_book("4.2", pages)


# ---- the editor's GROUPS: one comment per point across sheets and fields (owner's pre-live condition; invented values) ---------

GROUP_PAGES = {
    n: f"Sheet {n}\nSet pressure of the invented item: 345 psig\n" for n in range(1, 5)
}
GROUP_PAPER = Paper(paper_id="doc_grp", pages=GROUP_PAGES)


def _q(item, field, page, label="Question", comment=None):
    return {"item_id": item, "field": field, "label": label, "page": page, "quote": f"Sheet {page}", "code": "",
            "comment": comment or f"Is the {field} on sheet {page} within the limit?"}  # fmt: skip


class _Grouper:
    def __init__(self, groups):
        self.groups = groups

    def ask(self, **_kw):
        return {"moves": [], "groups": self.groups}


def test_four_lines_across_items_and_fields_are_one_group_marked_by_code():
    lines = [
        _q("C001", "set pressure", 1),
        _q("C002", "relief setting", 2),
        _q("C007", "set point", 3),
        _q("G2", "pressure", 4),
    ]
    ED.s5_edit(_Grouper([[4, 2, 1, 3]]), GROUP_PAPER, lines, "claude-sonnet-5-5")
    assert all(d["code"] == "same point as line 1" for d in lines) and all(
        _sent(d) for d in lines
    )


def test_a_group_of_a_finding_and_a_question_is_refused():
    lines = [
        _q("C001", "set pressure", 1),
        _q("C002", "set pressure", 2, label="AI opinion"),
    ]
    ED.s5_edit(_Grouper([[1, 2]]), GROUP_PAPER, lines, "claude-sonnet-5-5")
    assert all(d["code"] == "" for d in lines)  # another shown label: never one point


def test_a_group_with_a_fake_line_a_single_line_or_a_line_twice_is_refused():
    lines = [_q("C001", "a", 1), _q("C002", "b", 2), _q("C003", "c", 3)]
    ED.s5_edit(
        _Grouper([[1, 9], [2], [1, "x"], [1, 2], [2, 3]]),
        GROUP_PAPER,
        lines,
        "claude-sonnet-5-5",
    )
    assert [d["code"] for d in lines] == [
        "same point as line 1",
        "same point as line 1",
        "",
    ]  # [2, 3] overlaps: refused


# ---- a big sheet: a compact answer, at most two calls, each applied whole or not at all (valve rescore c5729d62) ---------------


def _big_sheet(n=180):
    return [_q(f"C{i:03d}", f"field {i}", 1 + i % 4) for i in range(1, n + 1)]


class _Splitter:
    """Answers each editor call with a group of the first two lines it was shown (and, on demand, a group across calls)."""

    def __init__(self, fail_first=False, cross=None):
        self.meter = E.Meter(cap=0.0)
        self.shown, self.fail_first, self.cross = [], fail_first, cross

    def ask(self, **kw):
        import re

        ns = [int(x) for x in re.findall(r'"n": (\d+)', kw["prompt"])]
        self.shown.append(ns)
        if self.fail_first and len(self.shown) == 1:
            raise E.StepFailed("aim_edit: stop_max_tokens")
        return {"moves": [], "groups": [ns[:2], *([self.cross] if self.cross else [])]}


def test_a_180_line_sheet_is_edited_in_two_calls_each_whole_and_never_overlapping():
    lines = _big_sheet()
    model = _Splitter(cross=[1, 180])  # a group across the two calls: refused
    ED.s5_edit(model, GROUP_PAPER, lines, "claude-sonnet-5-5")
    assert len(model.shown) == 2 and set(model.shown[0]).isdisjoint(model.shown[1])
    assert (
        sorted(model.shown[0] + model.shown[1]) == list(range(1, 181))
        and max(map(len, model.shown)) <= 90
    )
    first, second = model.shown[0][:2], model.shown[1][:2]
    assert [lines[n - 1]["code"] for n in first] == [
        f"same point as line {first[0]}"
    ] * 2
    assert [lines[n - 1]["code"] for n in second] == [
        f"same point as line {second[0]}"
    ] * 2
    assert (
        lines[179]["code"] == ""
    )  # the group across the two calls ([1, 180]) is refused


def test_a_cut_answer_is_never_applied_and_the_run_says_so():
    lines = _big_sheet()
    model = _Splitter(fail_first=True)
    ED.s5_edit(model, GROUP_PAPER, lines, "claude-sonnet-5-5")
    assert all(
        lines[n - 1]["code"] == "" for n in model.shown[0]
    )  # the cut call: nothing applied
    assert [lines[n - 1]["code"] for n in model.shown[1][:2]] == [
        f"same point as line {model.shown[1][0]}"
    ] * 2
    notes = [
        c.code for c in model.meter.calls if c.step == "aim_edit" and c.model == "code"
    ]
    assert notes == ["editor not applied: answer too long"]


def test_a_compact_answer_for_180_lines_is_parsed_in_full():
    import json

    from app.aim_review import prompts as P

    answer = {
        "moves": [{"n": 7, "reason": "repeats", "of": 3}],
        "groups": [[i, i + 1] for i in range(1, 180, 2)],
    }
    got = P.parse_json(json.dumps(answer, separators=(",", ":")))
    assert got == answer and len(got["groups"]) == 90
    assert (
        "COMPACT" in P.EDIT_TASK and ED.EDIT_MAX_TOKENS == 16000 and ED.EDIT_CHUNK == 80
    )


# ---- what a Question asks: recorded on the line, decided by code from the judge's mark and the run's state (18 Nov 2026) -------

ASK_STATED = "Operating temperature: 80 degC at the outlet"
ASK_OPEN_QUOTE = "Noise level of the test item: to be advised by the vendor later"


@pytest.mark.parametrize(
    "said, quote, page, extra, asks",
    [
        (
            "confirm",
            ASK_STATED,
            1,
            {},
            S.ASK_CONFIRM,
        ),  # the judge's own word, nothing suspected, a stated value
        ("concern", ASK_STATED, 1, {}, S.ASK_CONCERN),
        (None, ASK_STATED, 1, {}, S.ASK_CONCERN),  # no mark: the safe side
        ("maybe", ASK_STATED, 1, {}, S.ASK_CONCERN),  # an unknown mark: the safe side
        (
            "confirm",
            ASK_OPEN_QUOTE,
            2,
            {},
            S.ASK_OPEN,
        ),  # code reads the quote as left open: never "confirm"
        (
            "confirm",
            ASK_STATED,
            1,
            {"deferred": True},
            S.ASK_OPEN,
        ),  # the judge's own deferred flag
        (
            "confirm",
            ASK_STATED,
            1,
            {"numbers": {"paper_value": "80", "operator": "<=", "rule_value": "70"}},
            S.ASK_CONCERN,
        ),
    ],
)
def test_a_question_records_what_it_asks(said, quote, page, extra, asks):
    j = {"label": "Question", "quote": quote, "page": page, "ask": said, **extra}
    d = S._decide(_item(), j, PAPER, BOOKS, "")
    assert d["label"] == "Question" and d["ask"] == asks


def test_only_a_question_records_an_ask_and_a_failed_compare_is_a_concern():
    met = {"label": "Met", "quote": ASK_STATED, "page": 1, "ask": "confirm"}
    assert S._decide(_item(), met, PAPER, BOOKS, "")["ask"] == ""
    assert (
        S._ask({"ask": "confirm"}, "Question", False, {"result": "fail"}, None)
        == S.ASK_CONCERN
    )
    assert (
        S._ask({"ask": "confirm"}, "Question", False, None, None, "provisional_fails")
        == S.ASK_CONCERN
    )


def test_the_judge_is_asked_for_the_mark():
    from app.aim_review import prompts as P

    assert (
        '"ask": for a "Question" only: "concern"' in P.S4_TASK
        and '"confirm" if nothing is suspected' in P.S4_TASK
    )


# ---- code does every number and unit comparison: a Question or AI opinion with verified numbers against a HELD rule is decided by
# code, whatever the AI's label (18 Nov 2026 after live; invented values) ----------------------------------------------------------


def _held_q(
    label, paper_value="345", limit="315", quote=None, source=None, numbers_extra=None
):
    j = {"label": label, "quote": quote or STATED, "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": paper_value, "paper_unit": "psig", "operator": "<=", "rule_value": limit, "rule_unit": "psig",
                     **(numbers_extra or {})}}  # fmt: skip
    item = _item(
        kind="limit",
        rule_quote=f"The set pressure shall not exceed {limit} psig.",
        **({"source": source} if source else {}),
    )
    return S._decide(item, j, OPEN_PAPER, BOOKS, "")


@pytest.mark.parametrize("label", ["Question", "AI opinion"])
@pytest.mark.usefixtures("comparison_only")
def test_failing_held_numbers_make_a_fail_by_code_whatever_the_ai_label(label):
    from app import aim_review_store

    d = _held_q(label, limit="315")
    assert (
        d["label"] == "Not met"
        and d["code_compare"]["result"] == "fail"
        and _shown(d) == aim_review_store.FAIL_BY_CODE
    )
    assert _sent(d)


@pytest.mark.usefixtures("comparison_only")
def test_passing_held_numbers_make_a_pass_by_code_that_is_not_sent():
    from app import aim_review_store

    d = _held_q("Question", limit="400")
    assert (
        d["label"] == "Met"
        and _shown(d) == aim_review_store.PASS_BY_CODE
        and not _sent(d)
    )


def test_numbers_with_no_held_rule_leave_the_ai_label():
    d = _held_q("Question", source=S.KNOWLEDGE)
    assert d["label"] == "Question" and d["code_compare"] is None


def test_a_value_left_open_is_never_compared():
    d = _held_q(
        "Question", quote="Inlet size psig (By Contractor)"
    )  # a who-supplies note with no figure
    assert d["label"] == "Question" and d["code_compare"] is None


@pytest.mark.parametrize("label", ["Question", "AI opinion"])
def test_when_code_reaches_no_verdict_the_ai_label_stands(label):
    d = _held_q(
        label, paper_value="999"
    )  # the paper value is not in the verified quote: code cannot read it
    assert d["label"] == label and d["code_compare"] is None


def test_the_judge_is_asked_for_numbers_on_every_held_limit_whatever_its_label():
    from app.aim_review import prompts as P

    assert "WHATEVER your label" in P.S4_TASK and "rule's limit" in P.S4_TASK


def test_a_comparison_code_cannot_make_leaves_an_ai_opinion_as_it_is():
    """Units of different quantities: code's comparison is "cannot"; the AI's own label stands (never turned into a Question)."""
    j = {"label": "AI opinion", "quote": "Operating temperature: 80 degC at the outlet", "page": 1, "comment": "c",
         "numbers": {"paper_value": "80", "paper_unit": "degC", "operator": "<=", "rule_value": "100", "rule_unit": "mm"}}  # fmt: skip
    d = S._decide(
        _item(kind="limit", rule_quote="The length shall not exceed 100 mm."),
        j,
        PAPER,
        BOOKS,
        "",
    )
    assert d["label"] == "AI opinion" and d["code_compare"] is None


# ---- "Not met, proven by code" (lead 4, owner's order of 18 Nov): one home, firm words, never on anything code did not prove ----

_LIMIT = "The pressure shall not exceed 10 bar."
_NUMS = {
    "paper_value": "12",
    "paper_unit": "bar",
    "operator": "<=",
    "rule_value": "10",
    "rule_unit": "bar",
}


def _judged(
    label="Question", comment="Please confirm the design pressure.", quote=None, **nums
):
    return {"label": label, "ask": "confirm", "comment": comment, "page": 1, "field": "design pressure",
            "quote": quote or "Design pressure of the test item: 12 bar gauge at the inlet", "numbers": {**_NUMS, **nums}}  # fmt: skip


@pytest.mark.parametrize("label", ["Question", "AI opinion", "Met", "Not met"])
@pytest.mark.usefixtures("comparison_only")
def test_a_value_code_proves_breaks_a_held_limit_is_a_firm_not_met_whatever_the_ai_said(
    label,
):
    d = S._decide(
        _item(kind="limit", rule_quote=_LIMIT), _judged(label), PAPER, BOOKS, ""
    )
    assert (
        d["label"] == "Not met" and d["code_compare"]["read_from"] == "verified quotes"
    )
    assert d["comment"].startswith(
        S.PROVEN_FAIL + ": the stated 12 bar is above the 10 bar limit of"
    )
    assert "confirm" not in d["comment"].lower()


def test_a_forged_value_never_makes_a_proven_fail():
    """The model's numbers only point at a value: a figure that is not in the verified quote, or a limit that is not in the
    rule's verified words, is never compared, so never "Not met, proven by code"."""
    forged = S._decide(
        _item(kind="limit", rule_quote=_LIMIT),
        _judged(paper_value="99"),
        PAPER,
        BOOKS,
        "",
    )
    assert forged["code_compare"] is None and not forged["comment"].startswith(
        S.PROVEN_FAIL
    )
    no_rule = S._decide(
        _item(kind="limit", rule_quote="The pressure shall be suitable."),
        _judged(),
        PAPER,
        BOOKS,
        "",
    )
    assert no_rule["label"] != "Not met" or not no_rule["comment"].startswith(
        S.PROVEN_FAIL
    )


def test_a_value_left_to_the_vendor_is_never_a_proven_fail():
    open_q = "Noise level of the test item: to be advised by the vendor later"
    left = S._decide(
        _item(kind="limit", rule_quote=_LIMIT),
        _judged(quote=open_q, paper_value="12"),
        PAPER,
        BOOKS,
        "",
    )
    assert left["label"] == "Question" and not left["comment"].startswith(S.PROVEN_FAIL)
    assert not S.proven_fail(
        "Not met", {"read_from": "verified quotes", "result": "fail"}, True, []
    )  # left open
    assert not S.proven_fail(
        "Not met", {"read_from": "verified paper quotes", "result": "fail"}, False, []
    )  # AI's pairing
    assert not S.proven_fail("Not met", None, False, [])  # the AI's words alone
    assert S.proven_fail(
        "Not met", {"read_from": "verified quotes", "result": "fail"}, False, []
    )


def test_a_knowledge_item_never_says_proven_by_code():
    d = S._decide(_item(kind="limit", source="engineering knowledge (book not held)", rule_quote=""), _judged("Not met"), PAPER,
                  BOOKS, "")  # fmt: skip
    assert d["label"] != "Not met" and not d["comment"].startswith(S.PROVEN_FAIL)


_FILLED = Paper(
    paper_id="doc_f",
    pages={
        1: "Set pressure of the invented valve: 345 psig (By Contractor)\nBack pressure of the invented valve: By Contractor\n"
    },
)
_SET = {
    "paper_value": "345",
    "paper_unit": "psig",
    "operator": "<=",
    "rule_value": "300",
    "rule_unit": "psig",
}


@pytest.mark.usefixtures("comparison_only")
def test_a_figure_filled_in_beside_by_contractor_that_breaks_the_limit_is_proven_firmly():
    """Owner's after-live order (18 Nov, item 5): a figure FILLED IN beside "By Contractor" is a stated value; code proves it."""
    j = {"label": "Question", "comment": "Confirm.", "page": 1, "field": "set pressure", "numbers": _SET,
         "quote": "Set pressure of the invented valve: 345 psig (By Contractor)"}  # fmt: skip
    d = S._decide(
        _item(kind="limit", rule_quote="The set pressure shall not exceed 300 psig."),
        j,
        _FILLED,
        BOOKS,
        "",
    )
    assert d["label"] == "Not met" and S.CONTRACTOR_FILLED in d["code"]
    assert d["comment"].startswith(
        S.PROVEN_FAIL
        + ": the stated 345 psig (by contractor) is above the 300 psig limit"
    )


def test_by_contractor_with_no_figure_stays_a_question_never_proven():
    j = {"label": "Not met", "comment": "Exceeds the limit.", "page": 1, "field": "back pressure", "numbers": _SET,
         "quote": "Back pressure of the invented valve: By Contractor"}  # fmt: skip
    d = S._decide(
        _item(kind="limit", rule_quote="The set pressure shall not exceed 300 psig."),
        j,
        _FILLED,
        BOOKS,
        "",
    )
    assert (
        d["label"] == "Question"
        and d["deferred"]
        and not d["comment"].startswith(S.PROVEN_FAIL)
    )


@pytest.mark.parametrize(
    ("text", "want"),
    [
        (
            'Reading the items {n} in turn. {"reads": [{"n": 1}]}',
            {"reads": [{"n": 1}]},
        ),  # a brace in the words before it
        (
            'Clause [3] applies. {"reads": []}',
            {"reads": []},
        ),  # an object is preferred to a bracket in the words
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ("[1, 2]", [1, 2]),
        ("no json here at all", None),
    ],
)
def test_the_answer_is_read_from_the_first_opener_that_decodes(text, want):
    from app.aim_review.prompts import parse_json

    assert parse_json(text) == want


@pytest.mark.parametrize(
    ("text", "want"),
    [
        (
            'An example looks like {"n": 1, "label": "Met"}. Answer: {"reads": [{"n": 1}]}',
            {"reads": [{"n": 1}]},
        ),
        (
            'Reading "{x}" and {"note": "a foreign object"} first. {"reads": []}',
            {"reads": []},
        ),
        (
            '{"note": "only a foreign object"}',
            None,
        ),  # no object holds the step's key: no JSON for this step
        ('[{"n": 1}]', None),  # a step that names its keys never takes a bare list
    ],
)
def test_a_step_takes_only_the_first_object_holding_its_own_answer_key(text, want):
    """Trying every opener could take a small valid but foreign object (an example in the reasoning): a step's answer is the first
    object that holds one of its own answer keys (`ANSWER_KEYS`), else nothing (no_json, as before)."""
    from app.aim_review.prompts import ANSWER_KEYS, parse_json

    assert parse_json(text, ANSWER_KEYS["aim_second_read"]) == want


def test_every_model_step_of_the_package_names_its_answer_keys():
    """A new model step without an entry would fall back to "the first object", so every step the package asks is listed."""
    import pathlib
    import re as _re

    from app.aim_review.prompts import ANSWER_KEYS

    src = "".join(f.read_text() for f in pathlib.Path("app/aim_review").glob("*.py"))
    asked = set(_re.findall(r'step="(aim_[a-z_]+)"', src)) | {"aim_judge"}
    assert asked - {"aim_read_pages"} <= set(ANSWER_KEYS), asked - set(ANSWER_KEYS)


_PSV = Paper(
    paper_id="doc_psv",
    pages={1: "Set pressure of the invented valve: 315 psig at the inlet\n"},
)
_SETQ = "Set pressure of the invented valve: 315 psig at the inlet"


def _psv(rule_value, rule_unit, paper_value="315"):
    return {"label": "Question", "comment": "Confirm.", "page": 1, "field": "set pressure", "quote": _SETQ,
            "numbers": {"paper_value": paper_value, "paper_unit": "psig", "operator": "<=", "rule_value": rule_value,
                        "rule_unit": rule_unit}}  # fmt: skip


@pytest.mark.parametrize(
    ("rule_quote", "rule_value", "rule_unit"),
    [
        (
            "The set pressure shall be 300 psig or less.",
            "300",
            "psig",
        ),  # the comparison words AFTER the value
        ("The set pressure shall be 300 psig maximum.", "300", "psig"),
        (
            "The set pressure shall be 20 barg or less.",
            "20",
            "barg",
        ),  # 20 barg is about 290 psig: converted by code
        ("The set pressure shall not exceed 2 MPa.", "2", "MPa"),
    ],
)
@pytest.mark.usefixtures("comparison_only")
def test_a_limit_stated_after_its_value_or_in_another_unit_is_proven_by_code(
    rule_quote, rule_value, rule_unit
):
    d = S._decide(
        _item(kind="limit", rule_quote=rule_quote),
        _psv(rule_value, rule_unit),
        _PSV,
        BOOKS,
        "",
    )
    assert d["label"] == "Not met" and d["code_compare"]["result"] == "fail"
    assert (
        d["comment"].startswith(S.PROVEN_FAIL + ": the stated 315 psig is above the")
        and "clause 4.1" in d["comment"]
    )


@pytest.mark.usefixtures("comparison_only")
def test_gauge_against_absolute_is_compared_only_when_the_answer_cannot_change_and_then_says_so():
    """The app's unit code compares a gauge value with an absolute limit only when the answer is the same for every atmospheric
    pressure, and says so; when it would change (a borderline case), code does not compare and the line is never proven."""
    clear = S._decide(_item(kind="limit", rule_quote="The set pressure shall be 20 bara or less."), _psv("20", "bara"), _PSV,
                      BOOKS, "")  # fmt: skip
    assert clear["label"] == "Not met" and "gauge against absolute" in clear["comment"]
    near = S._decide(_item(kind="limit", rule_quote="The set pressure shall be 22.2 bara or less."), _psv("22.2", "bara"),
                     _PSV, BOOKS, "")  # fmt: skip
    assert near["label"] != "Not met" and not near["comment"].startswith(S.PROVEN_FAIL)


def test_a_forged_figure_with_a_trailing_limit_is_never_compared():
    d = S._decide(_item(kind="limit", rule_quote="The set pressure shall be 300 psig or less."),
                  _psv("300", "psig", paper_value="390"), _PSV, BOOKS, "")  # fmt: skip
    assert d["code_compare"] is None and not d["comment"].startswith(S.PROVEN_FAIL)


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (("360", "psig", "<=", "22.2", "barg"), "22.2 barg is 322 psig"),
        (("2.5", "MPa", "<=", "25", "bar"), "25 bar is 2.5 MPa"),
        (("100", "mm", "<=", "4", "in"), "4 in is 101.6 mm"),
    ],
)
def test_a_comparison_across_units_says_the_converted_limit(args, said):
    from app.aim_review.verify import compare

    got = compare(*args)
    assert got.get("converted") == said and said in got["why"]


@pytest.mark.usefixtures("comparison_only")
def test_a_proven_fail_in_another_unit_names_the_converted_limit():
    d = S._decide(
        _item(kind="limit", rule_quote="The set pressure shall be 20 barg or less."),
        _psv("20", "barg"),
        _PSV,
        BOOKS,
        "",
    )
    assert d["comment"].startswith(
        S.PROVEN_FAIL
        + ": the stated 315 psig is above the 20 barg (20 barg is 290.1 psig) limit"
    )


def test_a_pairing_of_two_paper_values_in_two_units_is_converted_and_stays_an_ai_opinion():
    """Set pressure in psig against the vessel's MAWP in barg on the same paper: code converts and compares, says the conversion,
    and the line stays an AI opinion (the AI chose which paper value is the limit), never "proven by code"."""
    paper = Paper(paper_id="p2", pages={1: "Set pressure of the invented valve: 360 psig at the inlet\nMAWP of the invented "
                                            "vessel: 22.2 barg at 120 degC\n"})  # fmt: skip
    j = {"label": "Not met", "comment": "Above the MAWP.", "page": 1, "field": "set pressure",
         "quote": "Set pressure of the invented valve: 360 psig at the inlet",
         "numbers": {"paper_value": "360", "paper_unit": "psig", "operator": "<=", "rule_value": "22.2", "rule_unit": "barg",
                     "limit_quote": "MAWP of the invented vessel: 22.2 barg at 120 degC", "limit_page": 1}}  # fmt: skip
    d = S._decide(_item(kind="limit", rule_quote="The set pressure shall not exceed the MAWP of the protected vessel."), j, paper,
                  BOOKS, "")  # fmt: skip
    assert d["label"] == "AI opinion" and _computed(d["code_compare"]) == "fail"
    assert "22.2 barg is 322 psig" in d["comment"] and not d["comment"].startswith(
        S.PROVEN_FAIL
    )


def test_no_sent_comment_of_a_whole_run_carries_the_ais_own_process_words(
    tmp_path, monkeypatch
):
    """Owner, 19 Nov 2026: internal AI wording ("the AI paired ...", "first reader", "two readers", "code compared them") is never
    comment text; it is the team file's note only. Walks every SENT comment of a whole fake run, with a paper-vs-paper pairing
    that fails, against the ONE list the contractor copy's guard uses (`aim_review_contractor.INTERNAL`, process words entry)."""
    import re as _re

    from app import aim_review, aim_review_contractor
    from tests.test_aim_method_helpers import (
        BOOK_A,
        BOOK_B,
        MemoryStore,
        open_aim_db,
    )
    from tests.test_aim_method_helpers import (
        PAPER as P_ID,
    )

    conn = next(open_aim_db(tmp_path, monkeypatch))

    def judge(step, cached, prompt):
        ids = _re.findall(r'"id": "([CG]\d+)"', prompt)
        q1 = "Design pressure of the test item: 12 bar gauge at the inlet"
        return {"judgments": [{"id": i, "label": "Not met", "page": 1, "quote": q1, "field": "f", "comment": "Too high.",
                               "numbers": {"paper_value": "12", "paper_unit": "bar", "operator": "<=", "rule_value": "10",
                                           "rule_unit": "bar", "limit_quote": q1, "limit_page": 1}} for i in ids]}  # fmt: skip

    r = aim_review.run(conn, run_id="run_words", paper_id=P_ID, allowed_books=frozenset({BOOK_A, BOOK_B}), store=MemoryStore(),
                       max_usd=5.0, model=E.FakeModel(kind="datasheet", subject_key="test_item", answers={"aim_judge": judge}))  # fmt: skip
    process = next(
        p
        for p, what in aim_review_contractor.INTERNAL
        if what == "the AI's own process words"
    )
    sent = [ln["comment"] for ln in r.lines if aim_review.sendable(ln)]
    assert sent and not [c for c in sent if _re.search(process, c)]


# ---- fresh review of update 5 (19 Nov): B1 and A's part of B4 ----------------------------------------------------------------


def test_b1_a_quote_code_did_not_find_on_the_paper_is_never_a_fail_proven_by_code():
    """The reviewer's test, as written: a forged quote ("400 psig" on a paper that says 250) is never compared, never firm."""
    from types import SimpleNamespace as NS

    paper = NS(pages={1: "Design pressure 250 psig."}, paper_id="p")
    rule = "The design pressure shall not exceed 300 psig."
    item = {
        "id": "I1",
        "book": "b",
        "clause": "4.2",
        "source": S.HELD,
        "topic": "t",
        "rule_quote": rule,
        "kind": "limit",
    }
    for label in ("Question", "AI opinion", "Not met"):
        j = {"label": label, "quote": "Design pressure 400 psig", "page": 1, "comment": "x", "field": "f",
             "numbers": {"paper_value": 400, "rule_value": 300}}  # fmt: skip
        d = S._decide(item, j, paper, {"b": {"identifier": "ZQ-STD-001"}}, "")
        assert d["quote"] == "" and "paper quote not found by code" in d["code"]
        assert d["label"] != "Not met", (label, d["label"])
        assert S.PROVEN_FAIL not in d["comment"], d["comment"]
        assert (d.get("code_compare") or {}).get("result") != "fail"


def test_b4_a_long_firm_sentence_or_ai_comment_is_never_cut_without_a_mark():
    long_words = (
        "Please state the full basis. " * 30
    )  # about 900 characters of the model's own words
    j = {"label": "Question", "comment": long_words.strip(), "page": 1, "field": "f",
         "quote": "Design pressure of the test item: 12 bar gauge at the inlet"}  # fmt: skip
    d = S._decide(_item(kind="presence"), j, PAPER, BOOKS, "")
    assert (
        d["comment"] == long_words.strip()
    )  # whole (the sheet cuts with its own mark and keeps the full text)


PLAIN_PAGES = {1: "Number of invented coats 2\n", 2: "Invented tolerance class 15\n"}


def test_two_bare_paper_numbers_with_no_unit_are_never_compared_and_the_point_stays_a_question():
    """Package 007 (1 Dec 2026): the AI paired a count with another figure, code compared plain numbers, the compare "passed"
    and a real finding was held back. Two bare numbers are never compared: the line stays a Question with the AI's words."""
    paper = Paper(paper_id="doc_plain", pages=PLAIN_PAGES)
    j = {"label": "Not met", "quote": "Number of invented coats 2", "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": "2", "paper_unit": "", "operator": ">=", "rule_value": "15", "rule_unit": "",
                     "limit_quote": "Invented tolerance class 15", "limit_page": 2}}  # fmt: skip
    d = S._decide(_item(kind="limit", rule_quote=NO_OP), j, paper, BOOKS, "")
    assert d["label"] == "Question" and d["code_compare"]["result"] == "cannot"
    assert CN.PLAIN_PAIR in d["code_compare"]["why"] and _sent(d)


def test_an_ai_met_on_two_bare_paper_numbers_stays_internal_and_is_never_sent():
    """Reviewer B, F1 (blocker): the judge's Met on two bare numbers code would not compare is an AI pass: kept on All points,
    never sent as a concern, on every engine (before the guard, the passed compare kept it internal too)."""
    paper = Paper(paper_id="doc_plain", pages=PLAIN_PAGES)
    j = {"label": "Met", "quote": "Number of invented coats 2", "page": 1, "comment": "The coats meet the requirement.",
         "numbers": {"paper_value": "2", "paper_unit": "", "operator": "<=", "rule_value": "15", "rule_unit": "",
                     "limit_quote": "Invented tolerance class 15", "limit_page": 2}}  # fmt: skip
    d = S._decide(_item(kind="limit", rule_quote=NO_OP), j, paper, BOOKS, "")
    assert not _sent(d) and "ai_met_unproven" in d["code"]


# 3 Dec 2026, a second reviewer: a design temperature was FAILED against the paper's maximum operating temperature because the
# rule quote's "shall not exceed" was about ANOTHER limit (an external-pressure chart). The rule's words orient a paper-vs-paper
# compare only when they relate the same two quoted fields. Invented values.
TEMP_PAGES = {
    1: "Internal maximum design temperature : 95 degC\n",
    2: "Maximum operating temperature : 60 degC\n",
}
OTHER_LIMIT = (
    "In addition, design temperatures for vessels under external pressure shall not exceed the maximum temperatures given on the"
    " external pressure charts."
)


def _temp(check, ai_op):
    j = {"label": "Not met", "quote": "Internal maximum design temperature : 95 degC", "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": "95", "paper_unit": "degC", "operator": ai_op, "rule_value": "60", "rule_unit": "degC",
                     "limit_quote": "Maximum operating temperature : 60 degC", "limit_page": 2}}  # fmt: skip
    item = _item(kind="consistency", rule_quote=OTHER_LIMIT, what_to_check=check)
    return S._decide(item, j, Paper("doc_temp", TEMP_PAGES), BOOKS, "")


def test_a_rule_comparator_about_another_limit_never_orients_a_paper_pair():
    d = _temp(
        "Design temperature is not below the maximum operating temperature.", "<="
    )
    cmp_ = d["code_compare"]
    assert cmp_["op"] == ">=" and _computed(cmp_) == "pass", cmp_
    assert (
        cmp_["op_from"] == "the checklist relationship between the quoted paper fields"
    )
    assert not _sent(d)


def test_with_no_checklist_relationship_a_disagreeing_loose_rule_leaves_a_question():
    # the other limit's "shall not exceed" (<=) does not name these fields and the AI read ">=": the direction is not settled
    d = _temp("", ">=")
    assert d["label"] == "Question" and d["code_compare"] is None
    assert S.DIRECTION_NOT_SETTLED in d["code"]


def test_a_held_back_pair_keeps_the_ai_not_met_for_the_engineer():
    d = _temp(
        "Design temperature is not below the maximum operating temperature.", "<="
    )
    assert d["code"].endswith("; paper_compare_passed") and not _sent(d)
    assert (
        S.AI_SAID_NOT_MET + "the checklist relationship between the quoted paper fields"
    ) in d["code"]


def test_a_strict_shall_exceed_relation_falls_back_to_the_ai_operator():
    from app.aim_review.verify import paper_relation

    assert (
        paper_relation(
            "Design temperature shall exceed the maximum operating temperature.",
            "Internal maximum design temperature : 95 degC",
            "Maximum operating temperature : 60 degC",
        )
        is None
    )
    d = _temp(
        "Design temperature shall exceed the maximum operating temperature.", "<="
    )
    # the checklist sentence orients nothing; the next sources decide (here the AI and the loose rule agree on "<=")
    assert (
        d["code_compare"]["op_from"]
        != "the checklist relationship between the quoted paper fields"
    )
    assert d["label"] == "AI opinion"


def test_two_checklist_sentences_that_disagree_give_no_orientation():
    from app.aim_review.verify import paper_relation

    assert (
        paper_relation(
            "Design temperature is not below the maximum operating temperature. "
            "Design temperature shall not exceed the maximum operating temperature.",
            "Internal maximum design temperature : 95 degC",
            "Maximum operating temperature : 60 degC",
        )
        is None
    )


def test_no_disagreement_note_when_the_ai_did_not_say_not_met():
    j = {"label": "Met", "quote": "Internal maximum design temperature : 95 degC", "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": "95", "paper_unit": "degC", "operator": ">=", "rule_value": "60", "rule_unit": "degC",
                     "limit_quote": "Maximum operating temperature : 60 degC", "limit_page": 2}}  # fmt: skip
    item = _item(
        kind="consistency",
        rule_quote=OTHER_LIMIT,
        what_to_check="Design temperature is not below the maximum operating temperature.",
    )
    d = S._decide(item, j, Paper("doc_temp", TEMP_PAGES), BOOKS, "")
    assert (
        d["code"].endswith("; paper_compare_passed")
        and S.AI_SAID_NOT_MET not in d["code"]
    )


# Review of #2112 (reviewer A): a real clause rarely repeats the paper's field names; its one comparator still counts when it
# AGREES with the AI, and a disagreement is a Question - never a lost finding, never a false gap. Invented values.
MAWP_PAGES = {
    1: "Set pressure {v} barg\n",
    2: "Maximum allowable working pressure 12 barg\n",
}
MAWP_RULE = "The set pressure shall not exceed the MAWP of the vessel at the coincident temperature."


def _mawp(value, label, ai_op):
    pages = {k: v.format(v=value) for k, v in MAWP_PAGES.items()}
    j = {"label": label, "quote": f"Set pressure {value} barg", "page": 1, "comment": "the model's words",
         "numbers": {"paper_value": value, "paper_unit": "barg", "operator": ai_op, "rule_value": "12", "rule_unit": "barg",
                     "limit_quote": "Maximum allowable working pressure 12 barg", "limit_page": 2}}  # fmt: skip
    item = _item(kind="limit", rule_quote=MAWP_RULE, what_to_check="")
    return S._decide(item, j, Paper("doc_mawp", pages), BOOKS, "")


def test_a_real_gap_is_not_lost_when_the_ai_reads_the_wrong_way():
    d = _mawp("14", "Met", ">=")
    assert d["label"] == "Question" and S.DIRECTION_NOT_SETTLED in d["code"]


def test_a_compliant_value_is_not_sent_as_a_gap_when_the_ai_reads_the_wrong_way():
    d = _mawp("10", "Not met", ">=")
    assert d["label"] == "Question" and S.DIRECTION_NOT_SETTLED in d["code"]


def test_a_loose_rule_comparator_that_agrees_with_the_ai_still_orients_the_pair():
    d = _mawp("10", "Not met", "<=")
    assert (
        d["code_compare"]["op_from"] == "the rule's verified words"
        and _computed(d["code_compare"]) == "pass"
    )
    assert d["code"].endswith("; paper_compare_passed") and not _sent(d)
    sent = _mawp("14", "Met", "<=")
    assert _computed(sent["code_compare"]) == "fail" and _sent(sent)


def _computed(cmp_):
    """A pairing of two paper values is a calculation by code, never a stored Pass or Fail (#2176, twelfth round, A10 on): what
    code computed."""
    assert cmp_["result"] == "calculated", cmp_
    return cmp_["compared"]


# ------------------------------------------------------------------ #2176 twelfth round: the lead rule on operator and limit
# Pass or Fail by code only when the operator comes from a held rule book's verified words (never the AI, never "==") and the
# limit from such a rule's verified sentence (never the paper itself). With A10 on nothing that reaches `_decide` is either, so
# no line it makes carries a stored Pass or Fail. Invented values in the shape of three stored lines a measurement found WRONG.

WRONG_SHAPES = {
    # the operator backwards: a loose "shall not exceed" of another clause against a design temperature above its operating one
    "operator_backwards": (
        {1: "Internal maximum design temperature : 95 degC\n", 2: "Maximum operating temperature : 60 degC\n"},
        "Internal maximum design temperature : 95 degC", "95", "degC", "60", "degC", "Maximum operating temperature : 60 degC",
        "Design temperatures shall not exceed the maximum temperatures given on the charts.",
    ),
    # the AI's "==" across units, on a limit quote holding two figures
    "ai_equals": (
        {1: "Relief set pressure 130 psig\n", 2: "Allowed pressure 14 / 4 barg\n"},
        "Relief set pressure 130 psig", "130", "psig", "14", "barg", "Allowed pressure 14 / 4 barg",
        "The set pressure shall be equal to the allowed pressure.",
    ),
    # the "limit" is the paper's own figure
    "paper_figure_as_limit": (
        {1: "Corrosion allowance 3.2 mm\n", 2: "Corrosion allowance 3.2 mm\n"},
        "Corrosion allowance 3.2 mm", "3.2", "mm", "3.2", "mm", "Corrosion allowance 3.2 mm",
        "The corrosion allowance shall be 3.2 mm.",
    ),
}  # fmt: skip


@pytest.mark.parametrize("shape", sorted(WRONG_SHAPES))
@pytest.mark.parametrize("op", ["<=", ">=", "==", "<", ">", ""])
@pytest.mark.parametrize("label", ["Met", "Not met", "Question", "AI opinion"])
@pytest.mark.parametrize("with_limit_quote", [True, False])
def test_no_line_of_the_three_wrong_shapes_is_a_pass_or_a_fail_by_code(
    shape, op, label, with_limit_quote
):
    from app import aim_review_store
    from app.aim_review.engine import to_line

    pages, quote, pv, pu, rv, ru, limit_quote, rule_quote = WRONG_SHAPES[shape]
    nums = {
        "paper_value": pv,
        "paper_unit": pu,
        "operator": op,
        "rule_value": rv,
        "rule_unit": ru,
    }
    if with_limit_quote:
        nums.update(limit_quote=limit_quote, limit_page=2)
    j = {
        "label": label,
        "quote": quote,
        "page": 1,
        "comment": "the model's words",
        "numbers": nums,
    }
    for kind in ("limit", "consistency", "value"):
        d = S._decide(
            _item(kind=kind, rule_quote=rule_quote),
            j,
            Paper("doc_wrong", pages),
            BOOKS,
            "",
        )
        cmp_ = d.get("code_compare") or {}
        assert cmp_.get("result") not in ("pass", "fail"), (kind, cmp_)
        line = to_line(1, d)
        shown = aim_review_store.shown_label(
            line["label"], line["code_compare_json"], line["deferred"]
        )
        assert shown not in (
            aim_review_store.PASS_BY_CODE,
            aim_review_store.FAIL_BY_CODE,
        )
        assert not d["comment"].startswith(S.PROVEN_FAIL)


@pytest.mark.parametrize("label", ["Question", "AI opinion"])
def test_a_pairing_of_two_paper_values_on_a_question_is_not_recorded_as_main(label):
    """A Question or an AI opinion whose numbers pair two values of the PAPER gets no comparison, as main: the calculation code
    makes of it (#2176, twelfth round) is not recorded, so it neither holds the point back nor changes what is sent. Invented."""
    for value, limit in (("12", "20"), ("25", "20")):
        d = _pp(f"Design pressure {value} bar gauge at the inlet", value, "bar", limit, "bar",
                f"Maximum working pressure of the item {limit} bar gauge", SET_ABOVE, label=label)  # fmt: skip
        assert (
            d.get("code_compare") is None and "paper_compare_passed" not in d["code"]
        ), d
