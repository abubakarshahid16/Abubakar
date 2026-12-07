"""A firm formula line joins the comment already made on the same finding instead of repeating it (lead 4, 26 Nov 2026: valve-A 55 -> 57 comments).
Pure: invented lines, no model, no database."""

from __future__ import annotations

from app.aim_review import formulas as F


def firm(page=1, a=("200", "psig"), b=("10", "barg")):
    return {
        "item_id": "F-set_pressure", "label": "Not met", "field": "Relief set pressure against the limit", "page": page, "quote": "Set pressure  200 psig",
        "comment": "Not met, proven by code: the stated set pressure 200 psig is above the limit 10 barg.", "standard": "X-STD", "clause": "X-2",
        "book_document_id": "doc_x", "source": "held standard", "topic": "Relief set pressure against the limit", "code": "formula check set_pressure: code compared",
        "numbers": {"paper_value": a[0], "paper_unit": a[1], "rule_value": b[0], "rule_unit": b[1]},
        "code_compare": {"result": "fail", "read_from": "verified quotes", "why": "200 psig > 10 barg: false"}, "deferred": False, "ask": "",
        "read_keys": ["set_pressure", "mawp"],
    }  # fmt: skip


def ai(n=1, label="AI opinion", page=1, nums=None, **more):
    return {
        "item_id": f"C{n:03d}", "label": label, "field": "Set pressure vs MAWP", "page": page, "quote": "200 psig (By Contractor)", "comment": "The AI's words.",
        "standard": "Y-STD", "clause": "5.4", "source": "held standard", "code_note": "the AI chose which paper value is the limit", "deferred": False, "ask": "concern",
        "numbers": nums if nums is not None else {"paper_value": "13.79", "paper_unit": "barg", "rule_value": "10", "rule_unit": "barg"}, **more,
    }  # fmt: skip


def test_a_firm_line_upgrades_the_ai_comment_with_the_same_two_figures_on_the_same_page_and_adds_no_line():
    decided = [
        ai(1),
        ai(
            2,
            label="Question",
            nums={
                "paper_value": "200",
                "paper_unit": "psig",
                "rule_value": "6",
                "rule_unit": "barg",
            },
        ),
    ]
    appended = F.join_into(decided, [firm()])
    assert appended == []  # no second comment
    up = decided[0]
    assert (
        up["label"] == "Not met"
        and up["code_compare"]["result"] == "fail"
        and up["comment"].startswith("Not met, proven by code")
    )
    assert (
        up["standard"] == "X-STD"
        and up["clause"] == "X-2"
        and up["field"] == "Set pressure vs MAWP"
        and up["item_id"] == "C001"
    )  # the place and item stay
    assert (
        F.JOINED in up["code_note"]
        and "formula check" in up["code_note"]
        and "the AI chose" not in up["code_note"]
        and up["ask"] == ""
    )
    assert decided[1]["label"] == "Question"  # another figure pair: untouched


def test_the_figures_match_through_the_unit_code_in_either_order():
    swapped = ai(
        1,
        nums={
            "paper_value": "10",
            "paper_unit": "barg",
            "rule_value": "200",
            "rule_unit": "psig",
        },
    )
    assert F.join_into([swapped], [firm()]) == [] and swapped["label"] == "Not met"


def test_only_the_first_matching_line_is_upgraded():
    decided = [ai(1), ai(2)]
    assert F.join_into(decided, [firm()]) == []
    assert [d["label"] for d in decided] == ["Not met", "AI opinion"]


def test_another_page_other_figures_or_a_settled_line_make_the_firm_line_a_new_comment():
    line = firm()
    for decided in (
        [ai(1, page=2)],
        [
            ai(
                1,
                nums={
                    "paper_value": "100",
                    "paper_unit": "psig",
                    "rule_value": "10",
                    "rule_unit": "barg",
                },
            )
        ],
        [ai(1, label="Met")],
        [ai(1, label="Not met")],
        [ai(1, deferred=True)],
        [
            ai(
                1,
                nums={
                    "paper_value": "x",
                    "paper_unit": "psig",
                    "rule_value": "10",
                    "rule_unit": "barg",
                },
            )
        ],
        [ai(1, nums=None) | {"numbers": None}],
        [
            ai(
                1,
                nums={
                    "paper_value": "13.79",
                    "paper_unit": "bar",
                    "rule_value": "10",
                    "rule_unit": "bara",
                },
            )
        ],  # gauge is never set against absolute
    ):
        before = [dict(d) for d in decided]
        assert F.join_into(decided, [line]) == [line], decided
        assert decided == before


def test_a_met_line_is_always_appended_and_never_upgrades_a_comment():
    met = {**firm(), "label": "Met", "comment": ""}
    decided = [ai(1)]
    assert F.join_into(decided, [met]) == [met] and decided[0]["label"] == "AI opinion"


def test_a_stored_line_with_a_code_note_key_is_read_and_written_the_same_way():
    stored = ai(1)
    stored["code"] = stored.pop("code_note")  # an engine line names its note `code`
    assert F.join_into([stored], [firm()]) == [] and F.JOINED in stored["code"]


# ------------------------------------------------------------------ A10 on: a formula check is a calculation (#2176, twelfth round)


def _met():
    m = firm()
    m.update(
        label="Met",
        comment="",
        code_compare={
            "result": "pass",
            "read_from": "verified quotes",
            "why": "200 psig <= 300 psig: true",
        },
    )
    return m  # fmt: skip


def test_with_a10_on_a_formula_line_is_a_calculation_for_the_engineer_never_a_pass_or_a_fail():
    """Lead rule of #2176's twelfth round: the two values come from the page's text and the limit is a value of the paper times the
    clause's factor, so code's result is a calculation by code (a Question for the engineer, never sent by itself), never Met or
    Not met; what code computed is kept in `compared`. Invented lines."""
    from app.aim_review import CALCULATED_TO_CONFIRM, ENGINEER_QUESTION
    from app.aim_review_store import shown_label

    for line, computed in ((firm(), "fail"), (_met(), "pass")):
        out = F.calculations_into([], [line])
        assert len(out) == 1
        calc = out[0]
        assert (
            calc["label"] == "Question"
            and calc["code_compare"]["result"] == "calculated"
        )
        assert calc["code_compare"]["compared"] == computed
        assert calc["code_compare"]["why"].startswith(F.CALC_WORDS)
        # a computed fail is held for the engineer as an item to confirm, with its figures; a computed pass is the engineer's only
        mark = CALCULATED_TO_CONFIRM if computed == "fail" else ENGINEER_QUESTION
        assert calc["code"].startswith(
            mark + "; calculation by code [F-set_pressure-p1]: "
        )
        assert "proven by code" not in calc["comment"]
        if computed == "fail":
            assert (
                "200 psig" in calc["comment"]
                and "10 barg" in calc["comment"]
                and calc["ask"] == "concern"
            )
            assert (
                "page text" not in calc["comment"]
                and "Please confirm" in calc["comment"]
            )
        else:
            assert "not a Pass or a Fail" in calc["comment"]
        assert shown_label(calc["label"], calc["code_compare"]) == "Question"
        assert line["label"] in ("Met", "Not met")  # the input line is not changed


def test_with_a10_on_a_computed_fail_on_a_finding_already_commented_adds_its_calculation_to_that_line_and_no_new_line():
    decided = [
        ai(
            1,
            nums={
                "paper_value": "200",
                "paper_unit": "psig",
                "rule_value": "10",
                "rule_unit": "barg",
            },
        )
    ]
    assert F.calculations_into(decided, [firm()]) == []
    kept = decided[0]
    assert (
        kept["label"] == "AI opinion" and kept["comment"] == "The AI's words."
    )  # its own label and words stay
    assert (
        "calculation by code [F-set_pressure-p1]" in kept["code_note"]
        and "code_compare" not in kept
    )
    F.calculations_into(decided, [firm()])
    assert (
        kept["code_note"].count("calculation by code [F-set_pressure-p1]") == 1
    )  # once


def test_add_lines_follows_the_a10_switch(monkeypatch):
    from types import SimpleNamespace

    from app.config import settings

    monkeypatch.setattr(F, "lines", lambda conn, paper, books: [firm(page=7)])
    for flag, label in ((True, "Question"), (False, "Not met")):
        monkeypatch.setattr(settings, "aim_numeric_checks_enabled", flag)
        state = SimpleNamespace(decided=[], books=set(), reference_ids=set())
        F.add_lines(None, None, state)
        assert [d["label"] for d in state.decided] == [label]


def test_a_computed_fail_uses_the_formula_line_s_own_request_and_is_held_for_the_engineer_to_confirm():
    """Review A (#2176 follow-up): before A10 a formula fail was a sent "Not met"; now it is an item the engineer confirms, with
    its figures and the clause, never sent by itself and never lost; accepted, its words may go to the contractor (no process words)."""
    from app import aim_review

    line = {
        **firm(),
        "confirm_comment": "The stated set pressure 200 psig is above 10 barg [...]; X-STD clause X-2. Please confirm.",
    }
    (calc,) = F.calculations_into([], [line])
    assert calc["comment"] == line["confirm_comment"]
    stored = {**calc, "code_note": calc["code"]}
    assert aim_review.sendable(stored) and aim_review.held_for_engineer(stored)
    met = {**_met(), "confirm_comment": ""}
    (calc,) = F.calculations_into([], [met])
    assert not aim_review.sendable(
        {**calc, "code_note": calc["code"]}
    )  # a computed pass asks nothing: All points only
