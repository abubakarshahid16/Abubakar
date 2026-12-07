# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""STORE-TIME FLAGS (owner decision of 7 Dec 2026, "AI-first engineering review", design PR 1; `aim_review/check_flags.py`, way back
AIM_STORE_FLAGS_ENABLED): the judge's raw label and words are stored unchanged, and every code check that used to relabel, drop,
hold or rewrite an AI line at review time keeps the line and is a flag in `aim_lines.flags_json`, shown in the team note and never
in a client or contractor cell. With the switch off every line is as before. Invented papers, rules, numbers and words only; no
model, nothing sent."""

from __future__ import annotations

import json

import pytest

from app import aim_review, db
from app import aim_review_card as K
from app import aim_review_sheet as SH
from app import aim_review_store as ST
from app import aim_review_view as V
from app.aim_review import check_flags as CF
from app.aim_review import editor as ED
from app.aim_review import fail_words as FW
from app.aim_review import items as ITM
from app.aim_review import places as PL
from app.aim_review import steps as S
from app.aim_review import support as SUP
from app.aim_review.asks import mark as ask_mark
from app.aim_review.engine import to_line
from app.aim_review.paper import Paper
from app.config import settings
from tests.test_ai_first_numbers import NUMS, ROW, RULE
from tests.test_ai_first_numbers import PAPER as NUM_PAPER
from tests.test_aim_method_decide import EDIT_PAPER, _Editor, _sent_line
from tests.test_aim_quote_support import DOC as SUPPORT_DOC
from tests.test_aim_quote_support import FRAGMENT, MODEL, _App
from tests.test_aim_quote_support import _line as support_line
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture


@pytest.fixture
def off_flags(ai_first):
    """AI-first numbers on, the store-time flags off: today's main."""
    assert settings.aim_store_flags_enabled is False


def _item(source: str = S.HELD, **over) -> dict:
    return {"id": "C001", "book": "B1", "book_id": "b1", "clause": "5.1", "source": source, "topic": "invented topic",
            "what_to_check": "invented check", "rule_quote": RULE, "applies_when": "always", "paper_fields": [],
            "paper_pages": [1], "kind": "limit", **over}  # fmt: skip


def _decide(
    label, comment="Invented comment.", *, quote=ROW, nums=NUMS, item=None, **more
):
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
    return S._decide(item or _item(), j, NUM_PAPER, {}, "")


def _shown(d: dict) -> str:
    return ST.shown_label(
        d["label"], d.get("code_compare"), d.get("deferred"), d.get("code") or ""
    )


def _stored(d: dict, n: int = 1) -> dict:
    """The line as `aim_review_store` stores it: the columns by name."""
    row = ST._line_row("r", n, to_line(n, d))
    return dict(zip(ST.LINE_COLUMNS, row, strict=True))


# ------------------------------------------------------------------------------------------------ the switch


def test_the_switch_is_off_by_default_and_needs_both_ai_first_switches(
    monkeypatch, ai_first
):
    assert settings.aim_store_flags_enabled is False and CF.on() is False
    monkeypatch.setattr(settings, "aim_store_flags_enabled", True)
    assert CF.on() is True
    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", False)
    assert CF.on() is False
    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", True)
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
    assert CF.on() is False


def test_what_code_would_have_found_with_ai_first_off_is_the_earlier_code(store_flags):
    from app.aim_review.updates import forced

    assert CF.on() is True
    with forced(False):
        assert CF.on() is False


# ------------------------------------------------------------------------------------------------ the judge's raw label


@pytest.mark.parametrize("label", list(S.LABELS))
def test_the_judges_raw_label_is_stored_and_the_stored_label_is_the_same_word_when_nothing_changes(
    store_flags, label
):
    d = _decide(
        label, nums=None, quote="Set pressure (barg) : 21", item=_item(kind="rule")
    )
    row = _stored(d)
    assert row["judge_label"] == label and row["label"] == label


def test_switch_off_nothing_new_is_stored_and_the_line_has_no_new_key(off_flags):
    d = _decide("Met", nums=None, item=_item(kind="rule"))
    line = to_line(1, d)
    assert (
        "judge_label" not in d
        and "judge_label" not in line
        and "flags_json" not in line
    )
    row = _stored(d)
    assert row["judge_label"] is None and row["flags_json"] is None


def test_site_1_a_label_word_not_recognised_is_stored_as_a_question_with_the_raw_word_and_a_flag(
    store_flags,
):
    d = _decide("Satisfactory", nums=None, item=_item(kind="rule"))
    row = _stored(d)
    assert row["label"] == "Question" and row["judge_label"] == "Satisfactory"
    assert json.loads(row["flags_json"]) == [CF.LABEL_NOT_RECOGNISED]


def test_site_1_off_the_word_is_a_question_and_nothing_else_is_recorded(ai_first):
    d = _decide("Satisfactory", nums=None, item=_item(kind="rule"))
    assert (
        d["label"] == "Question"
        and "judge_label" not in d
        and _stored(d)["flags_json"] is None
    )


def test_a_line_code_made_has_no_judge_label(store_flags):
    d = S.decided_as(_item(), "rule book not cited by this paper", NUM_PAPER, {})
    assert "judge_label" not in d and _stored(d)["judge_label"] is None
    none = S._decide(_item(), None, NUM_PAPER, {}, "not judged")
    assert _stored(none)["judge_label"] is None and _stored(none)["flags_json"] is None


# ------------------------------------------------------------------------------------------------ site 5: a value left to the vendor


def test_site_5_the_ais_label_stays_flagged_and_is_shown_as_an_ai_opinion_never_a_pass_by_code(
    store_flags,
):
    d = _decide("Met", "Complies.", deferred=True, nums=None)
    assert d["label"] == "Met" and d["comment"] == "Complies." and d["deferred"] is True
    assert CF.VALUE_LEFT in d["code"] and S.LEFT_OPEN not in d["code"]
    assert d["code_compare"] is None
    row = _stored(d)
    assert row["label"] == "Met" and row["judge_label"] == "Met"
    assert row["shown_label"] == "AI opinion: met" and row["shown_label"] not in (
        ST.PASS_BY_CODE,
        ST.FAIL_BY_CODE,
    )
    assert CF.VALUE_LEFT in json.loads(row["flags_json"])


def test_site_5_a_value_left_open_is_never_compared_even_with_numbers(store_flags):
    d = _decide(
        "Met", "Complies.", deferred=True
    )  # numbers given: 21 against a limit of 20
    assert (
        d["label"] == "Met"
        and d["code_compare"] is None
        and FW.DISCREPANCY not in d["code"]
    )


def test_site_5_an_ai_question_stays_a_question_as_before(store_flags):
    d = _decide("Question", "Please state the value.", deferred=True, nums=None)
    assert (
        d["label"] == "Question"
        and CF.VALUE_LEFT not in d["code"]
        and _stored(d)["shown_label"] == "Question"
    )


def test_site_5_off_the_label_is_the_question_code_made_of_it(ai_first):
    d = _decide("Met", "Complies.", deferred=True, nums=None)
    assert (
        d["label"] == "Question"
        and S.LEFT_OPEN in d["code"]
        and CF.VALUE_LEFT not in d["code"]
    )
    assert _stored(d)["shown_label"] == "Question"


# ------------------------------------------------------------------------------------------------ site 11: a knowledge item


@pytest.mark.parametrize(
    "label, shown",
    [("Met", "AI opinion: met"), ("Not met", "AI opinion: not met")],
)
def test_site_11_a_knowledge_items_met_or_not_met_stays_and_is_shown_as_an_ai_opinion(
    store_flags, label, shown
):
    it = _item(source="not from a held standard", kind="rule")
    d = _decide(label, "Invented engineering view.", nums=None, item=it)
    assert (
        d["label"] == label
        and d["comment"] == "Invented engineering view."
        and FW.KNOWLEDGE_FLAG in d["code"]
    )
    row = _stored(d)
    assert row["shown_label"] == shown and row["judge_label"] == label
    assert FW.KNOWLEDGE_FLAG in json.loads(row["flags_json"])


def test_site_11_off_the_label_is_changed_as_before(ai_first):
    it = _item(source="not from a held standard", kind="rule")
    assert _decide("Met", nums=None, item=it)["label"] == "Does not apply"
    d = _decide("Not met", nums=None, item=it)
    assert d["label"] == "AI opinion" and "never Met or Not met" in d["code"]


# ------------------------------------------------------------------------------------------------ sites 2-4, 9, 10, 12: read back as flags


def test_sites_2_and_3_a_quote_code_did_not_find_keeps_the_label_and_is_a_stored_flag(
    store_flags,
):
    d = _decide(
        "Met",
        "Complies.",
        quote="Invented words that are not on the page",
        nums=None,
        item=_item(kind="rule"),
    )
    assert d["label"] == "Met" and FW.QUOTE_FLAG in json.loads(_stored(d)["flags_json"])
    d = _decide("Not met", "Misses.", quote="", nums=None, item=_item(kind="rule"))
    assert d["label"] == "Not met" and FW.NO_QUOTE_FLAG in json.loads(
        _stored(d)["flags_json"]
    )


def test_site_4_a_scope_code_did_not_verify_keeps_does_not_apply_and_is_a_stored_flag(
    store_flags,
):
    j = S._scope_unverified(
        {"label": "Does not apply", "comment": "outside the paper's stated scope"},
        False,
    )
    assert j["label"] == "Does not apply"
    d = S._decide(
        _item(kind="rule"), {**j, "quote": "", "page": None}, NUM_PAPER, {}, ""
    )
    assert d["label"] == "Does not apply" and FW.SCOPE_FLAG in json.loads(
        _stored(d)["flags_json"]
    )


def test_site_10_a_limit_with_no_numbers_keeps_the_ais_label_and_is_a_flag(store_flags):
    d = _decide(
        "Met", "Complies.", nums=None
    )  # a held limit item, a verified quote, no numbers to compare
    assert d["label"] == "Met" and CF.LIMIT_NO_NUMBERS in d["code"]
    assert CF.LIMIT_NO_NUMBERS in json.loads(_stored(d)["flags_json"])


def test_site_10_off_ai_first_it_is_a_question_as_before(monkeypatch):
    monkeypatch.setattr(settings, "aim_code_reads_numbers_enabled", False)
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", False)
    d = _decide("Met", "Complies.", nums=None)
    assert d["label"] == "Question" and CF.LIMIT_NO_NUMBERS in d["code"]


def test_site_9_the_direction_notes_are_flags():
    assert (
        CF.from_notes(S.DIRECTION_NOT_SETTLED)
        == [CF.DIRECTION]
        == CF.from_notes(FW.NO_DIRECTION)
    )
    assert CF.from_notes(
        "code could not compare the two paper values: invented; other"
    ) == [CF.COULD_NOT_COMPARE]


def test_site_12_the_ais_words_stay_and_the_code_sentence_is_in_the_team_note_only(
    store_flags,
):
    d = _decide("Not met", "Invented AI words: above the limit.")
    assert (
        d["comment"] == "Invented AI words: above the limit."
        and d["code_compare"]["result"] == "calculated"
    )
    assert not d["comment"].startswith(FW.PROVEN_FAIL) and FW.CALCULATION in d["code"]


def test_site_12_off_everything_the_code_sentence_replaces_the_ais_words():
    d = _decide("Not met", "Invented AI words: above the limit.")
    assert d["comment"].startswith(FW.PROVEN_FAIL)


# ------------------------------------------------------------------------------------------------ site 14: places


def _q(i, label="Question", page=None, quote=None, **over):
    return {"item_id": "C001", "label": label, "page": page if page is not None else i, "quote": quote or f"invented place {i}",
            "comment": f"Please state invented value {i}.", "code": "", **over}  # fmt: skip


def test_site_14_every_place_is_kept_and_those_past_the_cap_are_flagged(store_flags):
    decided = [_q(i) for i in range(1, 9)]
    out = PL.one_per_place(decided)
    assert len(out) == 8 and [d["finding_no"] for d in out] == list(range(1, 9))
    over = CF.MORE_PLACES.format(n=PL.MAX_FINDINGS)
    assert [bool(over in (d.get(CF.KEY) or [])) for d in out] == [False] * 6 + [
        True
    ] * 2
    assert all("more place" not in d["code"] for d in out)


def test_site_14_off_the_cap_drops_the_rest_and_counts_them():
    out = PL.one_per_place([_q(i) for i in range(1, 9)])
    assert len(out) == 6 and "2 more place(s)" in out[0]["code"]


def test_site_14_a_met_beside_a_failing_place_is_kept_as_another_answer(store_flags):
    out = PL.one_per_place([_q(1, "Not met"), _q(2, "Met")])
    assert (
        [d["label"] for d in out] == ["Not met", "Met"]
        and CF.OTHER_ANSWER in out[1][CF.KEY]
        and CF.KEY not in out[0]
    )


def test_site_14_an_item_with_one_answer_is_the_same_line_on_and_off(
    store_flags, monkeypatch
):
    one = [_q(1)]
    on = PL.one_per_place([dict(x) for x in one])
    monkeypatch.setattr(settings, "aim_store_flags_enabled", False)
    off = PL.one_per_place([dict(x) for x in one])
    assert on == off


# ------------------------------------------------------------------------------------------------ site 15: two items


def test_site_15_two_items_is_a_flag_and_the_line_stays_sent(store_flags):
    d = _q(1, code="")
    out = ITM._different(d, ["Invented pump A", "Invented pump B"], 3)
    line = to_line(1, out)
    assert aim_review.sendable(line) and not aim_review.held_for_engineer(line)
    assert aim_review.DIFFERENT_ITEMS_HELD not in out["code"]
    assert any(f.startswith(CF.TWO_ITEMS) for f in json.loads(line["flags_json"]))


def test_site_15_off_the_line_is_held_as_before(ai_first):
    out = ITM._different(_q(1, code=""), ["Invented pump A", "Invented pump B"], 3)
    assert aim_review.held_for_engineer(to_line(1, out))


# ------------------------------------------------------------------------------------------------ site 19: the editor


def _edit(lines, moves):
    return ED.s5_edit(_Editor(moves), EDIT_PAPER, lines, "claude-sonnet-5-5")


def _edit_lines():
    q = "Set pressure of the test item: 25 bar gauge"
    return [
        _sent_line("C001", "set pressure", page=1, quote=q, comment="the set pressure is not stated"),
        _sent_line("C001", "set pressure", page=1, quote=q, comment="set pressure missing"),
        _sent_line("C002", "operating temperature", page=1, comment="the operating temperature is not stated",
                   quote="Operating temperature of the test item: 80 degC"),
    ]  # fmt: skip


def test_site_19_a_repeat_stays_on_the_sheet_and_is_a_flag(store_flags):
    lines = _edit_lines()
    moved = _edit(lines, [{"n": 2, "reason": "repeats", "of": 1}])
    assert moved == 1 and all(
        aim_review.sendable(to_line(i, d)) for i, d in enumerate(lines, 1)
    )
    assert not any(aim_review.EDITED in d["code"] for d in lines)
    assert lines[1][CF.KEY] == [f"{CF.EDITOR_REPEATS} 1"] and CF.KEY not in lines[0]


def test_site_19_states_otherwise_stays_on_the_sheet_and_is_a_flag(store_flags):
    lines = _edit_lines()
    q = "Operating temperature of the test item: 80 degC"
    moved = _edit(
        lines, [{"n": 3, "reason": "paper_states_otherwise", "page": 1, "quote": q}]
    )
    assert moved == 1 and aim_review.sendable(to_line(3, lines[2]))
    assert (
        lines[2][CF.KEY][0].startswith(CF.EDITOR_OTHERWISE)
        and "page 1" in lines[2][CF.KEY][0]
    )


def test_site_19_a_refused_move_is_nothing_on_and_off(store_flags):
    lines = _edit_lines()
    assert _edit(lines, [{"n": 2, "reason": "repeats", "of": 3}]) == 0 and all(
        CF.KEY not in d for d in lines
    )


def test_site_19_off_the_line_leaves_the_sheet_as_before(ai_first):
    lines = _edit_lines()
    assert _edit(lines, [{"n": 2, "reason": "repeats", "of": 1}]) == 1
    assert not aim_review.sendable(to_line(2, lines[1])) and CF.KEY not in lines[1]


# ------------------------------------------------------------------------------------------------ site 20: the quote support reader


def test_site_20_a_not_is_a_flag_with_no_retry_and_the_ais_quote_stays(store_flags):
    lines = [support_line()]
    app = _App(reads={1: "not"})
    counts = SUP.s4d_support(app, SUPPORT_DOC, lines, MODEL)
    d = lines[0]
    assert [a["step"] for a in app.asked] == [
        SUP.STEP
    ]  # the retry does not run: a better quote is the checking engineer's
    assert d["quote"] == FRAGMENT and d[CF.KEY] == [CF.QUOTE_MAY_NOT_SHOW]
    assert aim_review.QUOTE_NOT_SHOWN not in d[
        "code"
    ] and not aim_review.held_for_engineer(to_line(1, d))
    assert counts["not"] == 1 and counts["held"] == 0 and counts["corrected"] == 0


def test_site_20_a_supported_or_partly_answer_adds_no_flag(store_flags):
    lines = [support_line(), support_line(item_id="C02")]
    SUP.s4d_support(
        _App(reads={1: "supported", 2: "partly"}), SUPPORT_DOC, lines, MODEL
    )
    assert all(CF.KEY not in d for d in lines)


def test_site_20_off_the_line_is_held_as_before(ai_first):
    lines = [support_line()]
    SUP.s4d_support(
        _App(reads={1: "not"}, retry=[{"n": 1, "page": 1, "quote": ""}]),
        SUPPORT_DOC,
        lines,
        MODEL,
    )
    assert aim_review.held_for_engineer(to_line(1, lines[0])) and CF.KEY not in lines[0]


# ------------------------------------------------------------------------------------------------ site 21: asks nothing


def _confirm(**over):
    return {"item_id": "C001", "label": "Question", "ask": "confirm", "deferred": False, "page": 1, "quote": "invented",
            "comment": "The set pressure equals the invented value.", "code": "", **over}  # fmt: skip


def test_site_21_asks_nothing_is_a_flag_and_the_line_stays_sent(store_flags):
    d = _confirm()
    assert ask_mark([d]) == 1
    assert aim_review.NO_ASK not in d["code"] and aim_review.sendable(to_line(1, d))
    assert d[CF.KEY] == [CF.ASKS_NOTHING]
    assert json.loads(to_line(1, d)["flags_json"]) == [CF.ASKS_NOTHING]


def test_site_21_a_comment_with_no_words_says_why(store_flags):
    d = _confirm(comment="")
    ask_mark([d])
    from app.aim_review.asks import NO_WORDS_REASON

    assert d[CF.KEY] == [f"asks nothing: {NO_WORDS_REASON}"]


def test_site_21_off_the_line_is_not_sent_as_before(ai_first):
    d = _confirm()
    ask_mark([d])
    assert (
        aim_review.NO_ASK in d["code"]
        and not aim_review.sendable(to_line(1, d))
        and CF.KEY not in d
    )


# ------------------------------------------------------------------------------------------------ the store and what a user sees


def _stored_lines(
    i: int, flags: list[str] | None, judge: str | None = "Question", **over
) -> dict:
    return _line(i, "Question", "Question", judge_label=judge, flags_json=json.dumps(flags) if flags else None,
                 ask="concern", deferred=0, comment=f"Invented request {i}: please state the invented basis.", **over)  # fmt: skip


def _view(temp_lines):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=temp_lines)
    conn = db.connect()
    return V.build(conn, ST.run(conn, RUN), None)


def _row(v, n):
    return next(c for c in [*v["comments"], *v["confirmations"]] if n in c["lines"])


def test_the_columns_exist_and_a_stored_line_round_trips(temp_db):
    ST.ensure_schema()
    cols = {r[1] for r in db.connect().execute(f"PRAGMA table_info({ST.LINES})")}
    assert {"judge_label", "flags_json"} <= cols
    v = _view(
        [
            _stored_lines(
                1, [CF.TWO_ITEMS + ': page 2 "A" / page 3 "B"'], judge="Question"
            )
        ]
    )
    assert v["points"][0]["n"] == 1
    stored = ST.lines(db.connect(), RUN)[0]
    assert stored["judge_label"] == "Question" and CF.of_row(stored) == [
        CF.TWO_ITEMS + ': page 2 "A" / page 3 "B"'
    ]


def test_a_stored_flag_is_in_the_team_note_and_the_line_is_sent_as_the_ai_wrote_it(
    temp_db,
):
    v = _view([_stored_lines(1, [CF.ASKS_NOTHING, CF.VALUE_LEFT])])
    row = _row(v, 1)
    assert (
        row in v["comments"]
        and row["we_ask"] == "Invented request 1: please state the invented basis."
    )
    assert [f for f in row["flags"] if f in (CF.ASKS_NOTHING, CF.VALUE_LEFT)] == [
        CF.ASKS_NOTHING,
        CF.VALUE_LEFT,
    ]
    assert f"Flags: {CF.ASKS_NOTHING}; {CF.VALUE_LEFT}" in SH.team_note(row)


def _cells(data: bytes) -> str:
    import io

    from openpyxl import load_workbook

    return " ".join(
        str(v)
        for ws in load_workbook(io.BytesIO(data))
        for r in ws.iter_rows(values_only=True)
        for v in r
        if v
    )


def test_a_flag_is_never_in_a_client_or_contractor_cell(temp_db):
    from app import aim_review_client_crs as X

    flags = [
        CF.ASKS_NOTHING,
        CF.QUOTE_MAY_NOT_SHOW,
        CF.VALUE_LEFT,
        CF.EDITOR_REPEATS + " 2",
    ]
    v = _view([_stored_lines(1, flags)])
    row = _row(v, 1)
    assert K.RULE_AI_FIRST in row and set(flags) <= set(row["flags"]) | {CF.VALUE_LEFT}
    team = _cells(aim_review_sheet_build(v))
    assert f"Flags: {CF.ASKS_NOTHING}" in team  # the team file says it
    client = _cells(X.build(v, {"document_name": "invented.pdf"})[0])
    shown = " ".join(
        str(row.get(k) or "") for k in ("we_ask", "paper_says", "rule_says", "title")
    )
    for words in (*flags, "Flags:"):
        assert words not in client and words not in shown


def aim_review_sheet_build(v: dict) -> bytes:
    return SH.build(v)


def test_a_calculation_flag_already_in_the_note_is_not_said_twice(temp_db):
    note = f"{FW.QUOTE_FLAG}"
    v = _view([_stored_lines(1, [FW.QUOTE_FLAG], code_note=note)])
    row = _row(v, 1)
    assert FW.QUOTE_FLAG not in (row.get("flags") or [])
    assert SH.team_note(row).lower().count(FW.QUOTE_FLAG) == 1


def test_a_line_stored_with_the_switch_off_reads_as_before(temp_db):
    v = _view([_stored_lines(1, None, judge=None)])
    assert "flags" not in v["points"][0] or not v["points"][0].get("flags")
    assert not set(_row(v, 1).get("flags") or []) & {
        CF.ASKS_NOTHING,
        CF.VALUE_LEFT,
        CF.TWO_ITEMS,
        CF.QUOTE_MAY_NOT_SHOW,
    }


def test_an_unreadable_flag_column_is_no_flags():
    assert (
        CF.of_row({"flags_json": "not json"})
        == []
        == CF.of_row({"flags_json": '{"a": 1}'})
        == CF.of_row({})
    )


def test_the_note_flags_are_read_back_once_and_the_hold_marks_are_not_flags_of_this_switch():
    note = "; ".join(
        [
            FW.QUOTE_FLAG,
            FW.QUOTE_FLAG,
            "an unrelated note",
            f"{FW.PRECEDENCE_FLAG}: invented sentence",
        ]
    )
    assert CF.from_notes(note) == [FW.QUOTE_FLAG, FW.PRECEDENCE_FLAG]
    assert CF.from_notes(aim_review.NO_ASK + ": x") == []


def test_the_source_has_one_home_of_flag_words():
    from app import aim_review_ai_first as AF

    assert (
        AF.FLAGGED[aim_review.NO_ASK] is CF.ASKS_NOTHING
        and AF.FLAGGED[aim_review.QUOTE_NOT_SHOWN] is CF.QUOTE_MAY_NOT_SHOW
    )
    assert AF.FLAGGED[aim_review.DIFFERENT_ITEMS_HELD] is CF.TWO_ITEMS
    assert Paper is not None
