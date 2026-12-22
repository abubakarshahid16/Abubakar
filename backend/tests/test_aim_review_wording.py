"""Labels the general review shows the same on the screen and in the Excel (invented values only)."""

from app import aim_review_card as C
from app import aim_review_wording as W
from app.aim_review_view import steps_not_applied
from tests.test_crs_classes_v2 import _nm


def test_a_stored_should_fix_is_shown_as_a_fix_never_a_clarification():
    """Under card rule `RULE_STORED_SEVERITY` (reviewer A of #2315, finding 4) the AI's stored severity is the class."""
    assert (
        C.point_class(_nm(code_note="severity: should fix; invented note"), True)[0]
        == C.SHOULD_FIX
    )
    assert C.point_class(_nm(code_note="severity: must fix"), True)[0] == C.MUST_FIX
    # no stored severity (or "clarification"): the class is decided as before
    assert (
        C.point_class(_nm(code_note="severity: clarification"), True)[0]
        == C.point_class(_nm())[0]
    )
    # without the rule (a review signed before it) the stored severity decides nothing
    assert (
        C.point_class(_nm(code_note="severity: should fix"))[0]
        == C.point_class(_nm())[0]
    )


def test_a_value_left_open_stays_missing_whatever_the_severity():
    p = _nm(code_note="severity: should fix", deferred=True)
    assert C.point_class(p, True)[0] == C.MISSING


def test_a_stored_failed_row_is_never_rewritten_and_every_cause_is_counted_neutrally():
    # review A2 of #2315: code does not know why an item went unjudged; each cause keeps its own row and wording
    failed = {
        "step": W.ITEM_STEP,
        "ok": False,
        "model": "code",
        "code": "checklist account not applied: 3 of 9 checklist items not judged",
    }
    sweep = {
        "step": "aim_item_sweep",
        "ok": False,
        "code": "item sweep not applied: timed out",
    }
    stopped = {
        "step": "aim_judge",
        "ok": False,
        "code": "x not applied: the review stopped",
    }
    earlier = {
        "step": W.ITEM_STEP,
        "ok": True,
        "model": "code",
        "code": "2 checklist items could not be judged: old words",
    }
    calls = W.read_calls([failed, sweep, stopped, earlier])
    assert calls == [failed, sweep, stopped, earlier]  # as stored: never flipped to ok
    assert len(steps_not_applied(calls)) == 3
    assert (
        W.not_judged_count([failed]) == 3 and W.not_judged_count([failed, earlier]) == 5
    )
    assert (
        W.not_judged_code(3)
        == "3 checklist items not judged; each says why on All points"
    )
    assert "do not answer" not in W.not_judged_code(1)
    assert W.status_words("completed", 3) == "complete, 3 checklist items not judged"
    assert W.status_words("completed", 1) == "complete, 1 checklist item not judged"
    assert (
        W.status_words("stopped", 3) == "stopped"
        and W.status_words("completed", 0) == "completed"
    )


def test_the_count_patterns_are_anchored_and_fast():
    import time

    for ch in ("1", " ", "-", "a"):
        text = ch * 50_000 + "x"
        t0 = time.perf_counter()
        W._NEW_RE.search(text)
        W._OLD_RE.search(text)
        assert time.perf_counter() - t0 < 0.2


def test_audience_follows_the_kind_or_the_issuer():
    assert W.audience_of("contract", False) == "company"
    assert W.audience_of("datasheet", True) == "company"
    assert W.audience_of("datasheet", False) == "contractor"
    assert W.audience_words("company", "ACME")["asked"] == "the paper's author (ACME)"
    assert W.audience_words("contractor", "ACME")["asked"] == "the vendor"


def test_one_wording_for_no_held_rule_book_and_never_blank():
    for src in ("not from a held standard", "engineering knowledge (book not held)"):
        assert W.source_words(src) == W.NO_BOOK
    assert W.source_words("held standard") == "held standard"
    note = "cross_document: listed paper quote verified by code"
    row = {
        "standard": "",
        "code_note": note,
        "named_books": [{"name": "Invented Paper A"}],
    }
    assert (
        W.rule_book(row, "cross_document: listed paper")
        == "contract paper: Invented Paper A"
    )
    assert W.rule_book(row, "cross_document: listed paper", hidden=True) == W.NO_BOOK
    assert (
        W.rule_book({"standard": "", "code_note": ""}, "cross_document: listed paper")
        == W.NO_BOOK
    )
    assert W.rule_book({"standard": "STD-1"}, "x") == "STD-1"


def test_blank_cells_say_why():
    assert W.page_words(None) == W.NO_PAGE and W.page_words(4) == 4
    assert W.equipment_words(None, "contract") == W.EQUIPMENT_CONTRACT
    assert W.equipment_words("", "datasheet") == W.EQUIPMENT_BLANK
    assert W.equipment_words("pump", "datasheet") == "pump"


def test_app_lane_calls_are_known():
    assert W.is_app_call({"engine": "claude_mcp", "usd": 0})
    assert not W.is_app_call({"engine": "local"})
