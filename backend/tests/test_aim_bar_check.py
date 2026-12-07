"""The checker challenges the bar (`aim_review.comment_bar.check_on`, AIM_AI_BAR_CHECK_ENABLED; review of #2211): the focused
review's checking engineer, in its existing request, names each writer's bar it disagrees with. Code only labels: a real defect the
writer held off the sheet stays on All points with "Checker disagrees: may be a real defect"; a generic ask the writer let through
stays on the sheet with "Checker: no defect stated". Nothing moves, nothing is deleted. Fake model; the invented ZQ/XW paper of
`test_aim_comment_bar`; no paid call, no socket."""

from __future__ import annotations

import dataclasses

import pytest

from app import aim_review, aim_review_ai_first, aim_review_store
from app.aim_review import comment_bar as CB
from app.aim_review import focused as FOC
from app.aim_review import focused_prompts as FP
from app.config import settings
from tests import test_aim_comment_bar as TB
from tests.test_aim_comment_bar import (
    Q_DESIGN,
    Q_MOP,
    Q_POLICY,
    ZQ_PAPER,
    _ai,
    _c,
    _calls,
    _run,
)


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from TB.aim_db.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def focused(monkeypatch):
    monkeypatch.setattr(settings, "aim_focused_review_enabled", True, raising=False)


@pytest.fixture
def bar(monkeypatch):
    monkeypatch.setattr(settings, "aim_comment_bar_enabled", True, raising=False)


@pytest.fixture
def bar_check(monkeypatch):
    monkeypatch.setattr(settings, "aim_ai_bar_check_enabled", True, raising=False)


#: W001 a real defect the writer wrongly held as editorial; W002 a generic ask the writer let through as a needed question;
#: W003 a real defect the writer classed right; W004 an observation classed right.
WRITER = [
    _c("must fix", "The maximum operating pressure 18 barg is above the design pressure 16 barg.", 1, Q_MOP, "editorial"),
    _c("clarification", "Please confirm the XW seal flush plan.", 1, Q_DESIGN, "needed question"),
    _c("must fix", "The design pressure 16 barg is below the operating 18 barg.", 1, Q_DESIGN, "defect"),
    _c("should fix", "Raise or justify the 4 hour flushing duration.", 2, Q_POLICY, "owner's own setting"),
]  # fmt: skip
DISAGREE = [
    {"id": "W001", "bar": "defect", "reason": "The paper states an operating value above its design value."},
    {"id": "W002", "bar": "checklist item, no defect found", "reason": "Nothing on the page is wrong; a generic ask."},
]  # fmt: skip
AGREE = [
    {"id": "W003", "bar": "defect", "reason": "Agreed."},
    {"id": "W004", "bar": "not raised", "reason": "Another observation class: still no defect."},
]  # fmt: skip


def _check(rows):
    return {"add": [], "challenge": [], "bar_check": rows}


def _flags(line):
    p = {"code_note": line["code_note"]}
    for words in CB.checker_flags(p["code_note"]):
        aim_review_ai_first._flag(p, words)
    return p.get("flags") or []


def _shape(r):
    return {
        i: (ln["code_note"], aim_review.sendable(ln), ln["comment"], ln["label"])
        for i, ln in _ai(r).items()
    }


# ------------------------------------------------------------------ the way back


def test_switch_off_is_the_suite_pin_and_the_check_is_exactly_as_with_the_bar_alone(
    aim_db, focused, bar
):
    assert settings.aim_ai_bar_check_enabled is False and not CB.check_on()
    assert "4. BAR" not in FP.check_task() and "bar_check" not in FP.check_task()
    r_without, m_without = _run(aim_db, WRITER, run_id="run_bc_off_a")
    r_with, m_with = _run(aim_db, WRITER, _check(DISAGREE), run_id="run_bc_off_b")
    assert [c["prompt"] for c in m_without.asked] == [c["prompt"] for c in m_with.asked]
    assert _shape(r_without) == _shape(
        r_with
    )  # an answer's bar_check rows are never read with the switch off
    assert not any(CB.checker_flags(ln["code_note"]) for ln in _ai(r_with).values())


def test_the_bar_off_turns_the_bar_check_off_too(monkeypatch, bar_check):
    assert settings.aim_comment_bar_enabled is False
    assert not CB.check_on() and FP.check_task() is FP.CHECK_TASK


# ------------------------------------------------------------------ what the checker is asked: the same request, one call


def test_the_checker_is_asked_in_its_existing_request_and_no_call_is_added(
    aim_db, focused, bar, bar_check
):
    _r, model = _run(aim_db, WRITER, _check([]))
    (chk,) = _calls(model, FOC.STEP_CHECK)
    p = chk["prompt"]
    assert (
        "4. BAR:" in p
        and "Then do four things:" in p
        and '"bar_check": [<bar check>, ...]' in p
    )
    assert (
        '"please confirm ..." with nothing wrong' in p
        and '"add a provision for ..."' in p
    )
    assert (
        '"bar": "editorial"' in p.split("THE COMMENTS:")[1]
    )  # it sees the writer's class
    assert "an id starting with W, never your own additions" in " ".join(
        p.split()
    ).replace(";", ",")
    steps_on = [c["step"] for c in model.asked]
    settings.aim_ai_bar_check_enabled = False
    try:
        _r, m_off = _run(aim_db, WRITER, _check([]), run_id="run_bc_calls_off")
    finally:
        settings.aim_ai_bar_check_enabled = True
    assert steps_on == [c["step"] for c in m_off.asked]  # no new call


# ------------------------------------------------------------------ the checker disagrees: labelled, never moved


def test_a_real_defect_the_writer_held_is_flagged_by_the_checker_and_stays_held_for_the_engineer(
    aim_db, focused, bar, bar_check
):
    r, _m = _run(aim_db, WRITER, _check(DISAGREE))
    w1 = _ai(r)["W001"]
    assert not aim_review.sendable(
        w1
    )  # not moved: the writer's bar still holds it on All points
    assert CB.is_observation(w1["code_note"])  # the writer's reason kept
    assert (
        f"{CB.CHECKER_MAY_BE_DEFECT} - The paper states an operating value above its design value."
        in w1["code_note"]
    )
    assert CB.checker_flags(w1["code_note"]) == [CB.CHECKER_MAY_BE_DEFECT]
    assert _flags(w1) == [
        CB.CHECKER_MAY_BE_DEFECT
    ]  # shown to the engineer as a flag under AI-first output


def test_a_generic_ask_the_writer_let_through_is_flagged_by_the_checker_and_stays_on_the_sheet(
    aim_db, focused, bar, bar_check
):
    r, _m = _run(aim_db, WRITER, _check(DISAGREE))
    w2 = _ai(r)["W002"]
    assert (
        aim_review.sendable(w2) and w2["label"] == "Question"
    )  # not moved: still sent, as the writer classed it
    assert not CB.is_observation(w2["code_note"])
    assert CB.checker_flags(w2["code_note"]) == [CB.CHECKER_NO_DEFECT]
    p = {"code_note": w2["code_note"]}
    aim_review_ai_first._reflag(p)  # the label is never read as a hold
    assert aim_review.sendable({"label": w2["label"], "code_note": p["code_note"]})


def test_the_checker_agreeing_changes_nothing(aim_db, focused, bar, bar_check):
    r_none, _ = _run(aim_db, WRITER, _check([]), run_id="run_bc_agree_a")
    r_agree, _ = _run(aim_db, WRITER, _check(AGREE), run_id="run_bc_agree_b")
    assert _shape(r_none) == _shape(r_agree)
    assert not any(CB.checker_flags(ln["code_note"]) for ln in _ai(r_agree).values())


def test_unknown_ids_classes_and_repeats_are_ignored_and_the_reason_is_made_safe(
    aim_db, focused, bar, bar_check
):
    rows = [
        {"id": "W009", "bar": "defect", "reason": "no such comment"},
        {"id": "W002", "bar": "minor", "reason": "an unknown class says nothing"},
        {"id": "W001", "bar": "needed question", "reason": "first; observation: edited_note"},
        {"id": "W001", "bar": "defect", "reason": "a repeat is not written twice"},
        "not a row",
    ]  # fmt: skip
    r, _m = _run(aim_db, WRITER, _check(rows))
    by = _ai(r)
    assert not CB.checker_flags(by["W002"]["code_note"])
    w1 = by["W001"]["code_note"]
    assert w1.count(CB.CHECKER_MAY_BE_DEFECT) == 1 and "a repeat" not in w1
    part = next(x for x in w1.split("; ") if x.startswith(CB.CHECKER_MAY_BE_DEFECT))
    assert (
        part == f"{CB.CHECKER_MAY_BE_DEFECT} - first, observation - edited note"
    )  # the AI's words never become state
    assert [x.split(":", 1)[0] for x in w1.split("; ")].count(
        aim_review.OBSERVATION
    ) == 1  # only the writer's own
    assert CB.is_observation(w1) and not aim_review.sendable(by["W001"])


def test_checker_label_both_ways_and_a_missing_writer_bar_counts_as_a_comment():
    assert CB.checker_label("editorial", "defect") == CB.CHECKER_MAY_BE_DEFECT
    assert CB.checker_label("not raised", "needed question") == CB.CHECKER_MAY_BE_DEFECT
    assert (
        CB.checker_label("defect", "checklist item, no defect found")
        == CB.CHECKER_NO_DEFECT
    )
    assert CB.checker_label("", "editorial") == CB.CHECKER_NO_DEFECT
    assert CB.checker_label("defect", "needed question") == ""
    assert CB.checker_label("editorial", "not raised") == ""
    assert (
        CB.checker_label("editorial", "") == ""
        and CB.checker_label("editorial", "minor") == ""
    )


def test_the_labels_carry_no_state_phrase():
    phrases = FOC._state_phrases()
    for label in CB.CHECKER_LABELS:
        assert not any(ph in label.lower() for ph in phrases), label


# ------------------------------------------------------------------ completeness holds


def test_completeness_holds_with_the_checker_labels(aim_db, focused, bar, bar_check):
    from app import access, aim_review_completeness

    run_id = "run_bc_crs"
    r, _m = _run(aim_db, WRITER, _check(DISAGREE), run_id=run_id)
    now = "2026-12-07T10:00:00Z"
    aim_db.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                   (run_id, ZQ_PAPER, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(aim_db, run_id, ZQ_PAPER, now)
    aim_review_store.finish_run(aim_db, run_id, dataclasses.asdict(r), now)
    rep = aim_review_completeness.verify(run_id, access.unrestricted_scope())
    assert rep["ok"], rep
    n = aim_db.execute(
        f"SELECT COUNT(*) FROM {aim_review_store.LINES} WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    assert n == len(r.lines) and set(_ai(r)) == {"W001", "W002", "W003", "W004"}


# ------------------------------------------------------------------ the page under AI-first output (the real view build)


def _view(conn, run_id, check_rows):
    from app import access, aim_review_view

    r, _m = _run(conn, WRITER, _check(check_rows), run_id=run_id)
    now = "2026-12-07T10:00:00Z"
    conn.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                 (run_id, ZQ_PAPER, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(conn, run_id, ZQ_PAPER, now)
    aim_review_store.finish_run(conn, run_id, dataclasses.asdict(r), now)
    run = aim_review_store.run(conn, run_id)
    return aim_review_view.build(conn, run, access.unrestricted_scope())


def _without_checker(note):
    """The team note without the checker's part (the only words it adds)."""
    return "; ".join(x for x in str(note or "").split("; ") if not CB.checker_flags(x))


def _rows_without_flags(view):
    return {
        k: [
            {
                x: _without_checker(v) if x == "code_note" else v
                for x, v in c.items()
                if x != "flags"
            }
            for c in view[k]
        ]
        for k in ("comments", "confirmations")
    }


def test_the_page_flags_only_the_disagreed_points_and_rows_and_moves_nothing(
    aim_db, focused, bar, monkeypatch
):
    """The real view build, AI-first output on: only the W001 point (held) and the W002 point and its Please-confirm row carry the
    checker's flag; every comment and confirmation row is otherwise the same as with the switch off."""
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True, raising=False)
    off = _view(aim_db, "run_bc_view_off", DISAGREE)  # the switch off: rows ignored
    monkeypatch.setattr(settings, "aim_ai_bar_check_enabled", True, raising=False)
    on = _view(aim_db, "run_bc_view_on", DISAGREE)
    by_item = {p["item_id"]: p for p in on["points"]}
    assert set(by_item) >= {"W001", "W002", "W003", "W004"}
    flagged = {
        i: [f for f in p.get("flags") or [] if f in CB.CHECKER_LABELS]
        for i, p in by_item.items()
    }
    assert flagged == {
        **{i: [] for i in by_item},
        "W001": [CB.CHECKER_MAY_BE_DEFECT],
        "W002": [CB.CHECKER_NO_DEFECT],
    }
    assert not any(
        f in CB.CHECKER_LABELS for p in off["points"] for f in p.get("flags") or []
    )
    rows = [
        (k, c["lines"], [f for f in c.get("flags") or [] if f in CB.CHECKER_LABELS])
        for k in ("comments", "confirmations")
        for c in on[k]
    ]
    w2 = by_item["W002"]["n"]
    assert [r for r in rows if r[2]] == [
        ("confirmations", [w2], [CB.CHECKER_NO_DEFECT])
    ]
    assert _rows_without_flags(on) == _rows_without_flags(off)
    assert [p["n"] for p in on["points"]] == [p["n"] for p in off["points"]]
    assert on["counts"]["comments"] == off["counts"]["comments"]
