"""The comment bar (`aim_review.comment_bar`, AIM_COMMENT_BAR_ENABLED): the focused review's writer and checking engineer class each
comment; code labels an observation, keeps it on All points and never deletes it. Fake model; an invented paper with invented
values and invented company prefixes (ZQ, XW); no paid call, no socket."""

from __future__ import annotations

import pytest

from app import aim_review, aim_review_ai_first
from app.aim_review import comment_bar as CB
from app.aim_review import engine as E
from app.aim_review import focused as FOC
from app.aim_review import focused_prompts as FP
from app.config import settings
from tests.test_aim_method_helpers import BOOK_A, BOOK_B, MemoryStore, _doc, open_aim_db

ZQ_PAPER = "doc_zqbarpaper1"
ZQ_PAGES = {
    1: "ZQ-100 PROCESS DATA SHEET FOR PUMP XW-P-101A\n"
    "Design pressure at the discharge: 16 barg\n"
    "Design pressure at the discharge (absolute): 17 bara\n"
    "Maximum operating pressure at the discharge: 18 barg\n",
    2: "Item 3 XW-P-101A seal flush plan to ZQ company table 7\n"
    "Item 5 XW-P-102A seal flush plan to ZQ company table 7\n"
    "Flushing duration 4 hours set by ZQ policy ZQ-POL-22\n"
    "Revision B issued for approval checked by XW\n",
}
Q_DESIGN = "Design pressure at the discharge: 16 barg"
Q_ABS = "Design pressure at the discharge (absolute): 17 bara"
Q_MOP = "Maximum operating pressure at the discharge: 18 barg"
Q_ITEM5 = "Item 5 XW-P-102A seal flush plan to ZQ company table 7"
Q_POLICY = "Flushing duration 4 hours set by ZQ policy ZQ-POL-22"
Q_REV = "Revision B issued for approval checked by XW"


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    for conn in open_aim_db(tmp_path, monkeypatch):
        with conn:
            _doc(
                conn,
                ZQ_PAPER,
                "zq-100-data-sheet.pdf",
                "CONTRACTOR_SUBMITTAL",
                ZQ_PAGES,
            )
        yield conn


@pytest.fixture
def focused(monkeypatch):
    monkeypatch.setattr(settings, "aim_focused_review_enabled", True, raising=False)


@pytest.fixture
def bar(monkeypatch):
    monkeypatch.setattr(settings, "aim_comment_bar_enabled", True, raising=False)


def _c(severity, finding, page, quote, bar_=None, **kw):
    c = {"severity": severity, "finding": finding, "field": kw.pop("field", "invented field"), "page": page, "quote": quote,
         "basis": {"type": "engineering knowledge"}, "action": kw.pop("action", "Revise the entry.")}  # fmt: skip
    if bar_ is not None:
        c["bar"] = bar_
    return c


#: One comment of each weakness kind, and a real defect and a needed question that must stay comments.
WRITER = [
    _c(
        "must fix",
        "The maximum operating pressure 18 barg is above the design pressure 16 barg.",
        1,
        Q_MOP,
        "defect",
    ),  # W001
    _c(
        "clarification",
        "Please state the minimum flow of the pump.",
        1,
        Q_DESIGN,
        "needed question",
    ),  # W002
    _c(
        "should fix",
        "Add a provision for future vibration monitoring.",
        1,
        Q_DESIGN,
        "checklist item, no defect found",
    ),  # W003
    _c(
        "should fix",
        "Raise or justify the 4 hour flushing duration.",
        2,
        Q_POLICY,
        "owner" + chr(0x2019) + "s own setting",
    ),  # W004
    _c(
        "should fix",
        "The revision block lacks the approver's name.",
        2,
        Q_REV,
        "Editorial",
    ),  # W005
    _c(
        "should fix",
        "Item 4 is missing between items 3 and 5.",
        2,
        Q_ITEM5,
        "not raised",
    ),  # W006
    _c("must fix", "16 barg and 17 bara conflict.", 1, Q_ABS, " not  raised "),  # W007
]
OBSERVED = ("W003", "W004", "W005", "W006", "W007")


def _run(conn, writer, check=None, run_id="run_bar_1"):
    model = E.FakeModel(
        kind="datasheet", subject_key="test_item",
        answers={FOC.STEP_WRITE: {"comments": writer}, FOC.STEP_CHECK: check or {"add": [], "challenge": []}},
    )  # fmt: skip
    r = aim_review.run(
        conn, run_id=run_id, paper_id=ZQ_PAPER, allowed_books=frozenset({BOOK_A, BOOK_B, ZQ_PAPER}), store=MemoryStore(),
        max_usd=5.0, model=model,
    )  # fmt: skip
    return r, model


def _ai(r):
    return {
        ln["item_id"]: ln
        for ln in r.lines
        if ln["item_id"][:1] in "WE" and ln["item_id"][1:].isdigit()
    }


def _calls(model, step):
    return [c for c in model.asked if c["step"] == step]


# ------------------------------------------------------------------ the way back


def test_switch_off_is_the_suite_pin_and_prompts_and_lines_are_as_before(
    aim_db, focused
):
    assert settings.aim_comment_bar_enabled is False  # the suite proves the way back
    assert (
        FP.write_task() is FP.WRITE_TASK
        and FP.check_task() is FP.CHECK_TASK
        and FP.shape() is FP.COMMENT_SHAPE
    )
    r, model = _run(aim_db, WRITER)
    (w,) = _calls(model, FOC.STEP_WRITE)
    (chk,) = _calls(model, FOC.STEP_CHECK)
    for p in (w["prompt"], chk["prompt"]):
        assert "THE COMMENT BAR" not in p and '"bar":' not in p
    by = _ai(r)
    assert list(by) == [f"W00{k}" for k in range(1, 8)]
    assert all(
        aim_review.sendable(ln) for ln in by.values()
    )  # the bar is not read: every comment sent, as before
    assert not any(CB.is_observation(ln["code_note"]) for ln in by.values())
    assert CB.mark([{"label": "Question", "comment": "x", "quote": ""}]) == 0


# ------------------------------------------------------------------ what the AI is asked


def test_the_writer_and_the_checking_engineer_are_given_the_bar_and_the_patterns(
    aim_db, focused, bar
):
    _r, model = _run(aim_db, WRITER)
    (w,) = _calls(model, FOC.STEP_WRITE)
    (chk,) = _calls(model, FOC.STEP_CHECK)
    for p in (w["prompt"], chk["prompt"]):
        assert "THE COMMENT BAR" in p and '"bar": "defect" | "needed question"' in p
        for pattern in ("a gap in a numbering sequence", "the same item number under\n  a different area or unit code",
                        "gauge and in absolute units", "already provides", "a check that passes"):  # fmt: skip
            assert pattern in p
        assert 'Never ask to "raise or justify" it' in p
        assert '"add a provision for ..."' in p
    assert (
        '"bar": "defect"' in chk["prompt"].split("THE COMMENTS:")[1]
    )  # the checker sees each comment's class


# ------------------------------------------------------------------ how a point is labelled and placed


def test_each_weakness_kind_is_an_observation_kept_on_all_points_and_a_real_defect_stays_a_comment(
    aim_db, focused, bar
):
    r, _m = _run(aim_db, WRITER)
    by = _ai(r)
    assert list(by) == [
        f"W00{k}" for k in range(1, 8)
    ]  # nothing deleted: every point is a line
    assert aim_review.sendable(by["W001"]) and not CB.is_observation(
        by["W001"]["code_note"]
    )  # the real defect
    assert (
        aim_review.sendable(by["W002"]) and by["W002"]["label"] == "Question"
    )  # a needed question
    for i in OBSERVED:
        assert not aim_review.sendable(by[i]), i
        assert by[i]["comment"]  # the AI's own words kept
    note = {i: by[i]["code_note"] for i in OBSERVED}
    assert (
        f"{aim_review.OBSERVATION}: no defect found: a checklist item the paper is silent on"
        in note["W003"]
    )
    assert "no defect found: the paper's owner sets this value" in note["W004"]
    assert "no defect found: an editorial or revision-block point" in note["W005"]
    for i in ("W006", "W007"):
        assert "no defect found: a point a senior reviewer does not raise" in note[i]


def test_the_quote_check_is_a_label_never_a_hold_in_a_full_run(aim_db, focused, bar):
    writer = [_c("must fix", "The rating is too low.", 1, "an invented sentence that is on no page of the ZQ paper", "defect"),
              _c("clarification", "Please state the XW impeller size.", 1, "", "needed question"),
              _c("must fix", "The casing rating is not stated.", 1, "")]  # fmt: skip
    r, _m = _run(aim_db, writer)
    by = _ai(r)
    for i in ("W001", "W002", "W003"):
        assert aim_review.sendable(by[i]), (
            i
        )  # a defect, a needed question, no bar: never held by the quote check
        assert (
            f"{aim_review.QUOTE_NOT_FOUND}: {CB.NO_QUOTE_REASON}" in by[i]["code_note"]
        )
    p = {"code_note": by["W001"]["code_note"]}
    aim_review_ai_first._reflag(p)  # AI-first output: shown as a flag, still sent
    assert p["flags"] and "flag: " + aim_review.QUOTE_NOT_FOUND in p["code_note"]
    assert aim_review.sendable(
        {"label": by["W001"]["label"], "code_note": p["code_note"]}
    )


def test_reviewer_repro_with_ai_first_off_both_lines_stay_sendable(monkeypatch, bar):
    """Review of #2211 (MUST 1): AI-first output off, the bar on. A needed question for an unstated value (no quote by nature) and
    a defect whose quote was misread are labelled, never held."""
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False, raising=False)
    lines = [
        {"label": "Question", "bar": "needed question", "field": "XW design pressure", "quote": "", "comment": "Please state the XW design pressure."},
        {"label": "AI opinion", "bar": "defect", "quote": "", "quote_unverified": "rated 9O bar", "comment": "The ZQ rating is below the design."},
    ]  # fmt: skip
    before = [aim_review.sendable(E.to_line(n, d)) for n, d in enumerate(lines, 1)]
    assert CB.mark(lines) == 2
    after = [aim_review.sendable(E.to_line(n, d)) for n, d in enumerate(lines, 1)]
    assert before == after == [True, True]
    assert all(aim_review.QUOTE_NOT_FOUND in d["code"] for d in lines)
    assert not any(CB.is_observation(d["code"]) for d in lines)


def test_a_quote_kept_but_marked_unverified_is_no_verified_quote():
    """Both "quote" and "quote_unverified" set (a quote code could not confirm): not verified."""
    assert CB.has_verified_quote({"quote": "16 barg", "quote_unverified": ""})
    assert not CB.has_verified_quote(
        {"quote": "16 barg", "quote_unverified": "16 barg"}
    )
    note, _why = CB.reason_of(
        {"bar": "defect", "quote": "16 barg", "quote_unverified": "16 barg"}
    )
    assert note == aim_review.QUOTE_NOT_FOUND


def test_bar_rules_put_a_broken_rule_first_and_a_missing_approval_is_not_editorial():
    assert 'A value that breaks an applicable rule is always a "defect"' in FP.BAR_RULES
    assert "even if the owner set it, even if it looks\neditorial" in FP.BAR_RULES
    assert (
        "A required\n  approval or signature missing on a paper issued for use is NOT editorial"
        in FP.BAR_RULES
    )


def test_an_ai_observation_stays_off_the_sheet_under_ai_first(aim_db, focused, bar):
    r, _m = _run(aim_db, WRITER)
    p = {"code_note": _ai(r)["W003"]["code_note"]}
    aim_review_ai_first._reflag(p)  # the AI's own conclusion: never turned into a flag
    assert not p.get("flags") and not aim_review.sendable(
        {"label": "AI opinion", "code_note": p["code_note"]}
    )


def test_the_checking_engineers_additions_carry_a_bar_too(aim_db, focused, bar):
    check = {"add": [_c("should fix", "The revision B description is vague.", 2, Q_REV, "editorial"),
                     _c("must fix", "The design pressure 16 barg is below the operating 18 barg.", 1, Q_DESIGN, "defect")],
             "challenge": []}  # fmt: skip
    r, _m = _run(aim_db, [WRITER[0]], check)
    by = _ai(r)
    assert set(by) == {"W001", "E001", "E002"}
    assert not aim_review.sendable(by["E001"]) and aim_review.sendable(by["E002"])


def test_a_missing_or_unknown_bar_is_never_an_observation(aim_db, focused, bar):
    writer = [_c("must fix", "The operating pressure is above design.", 1, Q_MOP),
              _c("must fix", "The operating pressure exceeds design.", 1, Q_MOP, "something else")]  # fmt: skip
    r, _m = _run(aim_db, writer)
    assert all(aim_review.sendable(ln) for ln in _ai(r).values())


def test_bar_of_reads_loosely_and_only_known_classes():
    assert CB.bar_of("  Owner" + chr(0x2019) + "s   OWN setting ") == FP.BAR_OWNER
    assert CB.bar_of("checklist item, no defect found") == FP.BAR_CHECKLIST
    assert CB.bar_of("minor") == "" and CB.bar_of(None) == ""


def test_observations_are_counted_under_their_own_reason_in_the_team_file_and_as_no_comment_outward():
    from app import aim_review_contractor as AC

    obs = f"{aim_review.OBSERVATION}: {CB.REASONS[FP.BAR_EDITORIAL]}"
    view = {"points": [{"n": 1, "code_note": obs}, {"n": 2, "code_note": ""}, {"n": 3, "code_note": "flag: " + aim_review.QUOTE_NOT_FOUND}, {"n": 4, "code_note": aim_review.QUOTE_NOT_FOUND + ": x; no_ask: y"}],
            "comments": [{"n": 3, "lines": [3]}]}  # fmt: skip
    got = AC._no_comment_reasons(
        view, 3
    )  # line 4: held for another reason, its quote label is no observation
    assert got == {AC.REASON_OBSERVATION: 1, AC.REASON_NO_COMMENT_RAISED: 2}
    assert AC.outward(got) == {
        AC.REASON_NO_COMMENT_RAISED: 3
    }  # the contractor never reads "observations"
