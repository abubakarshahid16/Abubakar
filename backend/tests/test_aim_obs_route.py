"""THE OTHER ENGINEER ANSWERS EACH OBSERVATION (8 Dec 2026; `comment_bar.route`): live reviews lost real points the writer had
classed as observations. The checking engineer, in its EXISTING request, answers each writer's observation once (keep / needed
question / defect); the writer, in the EXISTING resolution, answers each of the checking engineer's own. Code only routes: an
overruled observation is issued with the overrule note; an agreed one stays off; no answer issues it labelled "AI observation, not
re-checked". Also the clause guard (`clause_place.untrusted`). Fake model; the invented ZQ/XW paper of `test_aim_comment_bar`; no
paid call, no socket."""

from __future__ import annotations

import dataclasses

import pytest

from app import aim_review, aim_review_store
from app.aim_review import comment_bar as CB
from app.aim_review import engine as E
from app.aim_review import focused as FOC
from app.aim_review import focused_prompts as FP
from app.config import settings
from tests import test_aim_comment_bar as TB
from tests.test_aim_comment_bar import (
    Q_DESIGN,
    Q_MOP,
    Q_POLICY,
    Q_REV,
    ZQ_PAPER,
    _ai,
    _c,
    _calls,
)
from tests.test_aim_method_helpers import BOOK_A, BOOK_B, MemoryStore


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from TB.aim_db.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def on(monkeypatch):
    for flag in (
        "aim_focused_review_enabled",
        "aim_comment_bar_enabled",
        "aim_ai_bar_check_enabled",
    ):
        monkeypatch.setattr(settings, flag, True, raising=False)


#: W001 a real defect classed right; W002 a blank value the writer held as a checklist item; W003 an editorial point; W004 an owner's
#: setting.
WRITER = [
    _c("must fix", "The maximum operating pressure 18 barg is above the design pressure 16 barg.", 1, Q_MOP, "defect"),
    _c("clarification", "The minimum flow is left to the vendor.", 1, Q_DESIGN, "checklist item, no defect found"),
    _c("should fix", "The revision block lacks the approver's name.", 2, Q_REV, "editorial"),
    _c("should fix", "Raise or justify the 4 hour flushing duration.", 2, Q_POLICY, "owner's own setting"),
]  # fmt: skip
NO_OBS = [
    WRITER[0],
    _c(
        "clarification",
        "Please state the minimum flow.",
        1,
        Q_DESIGN,
        "needed question",
    ),
]
ANSWERS = [
    {"id": "W002", "answer": "needed question", "reason": "A value left to the vendor is needed at this stage."},
    {"id": "W003", "answer": "keep", "reason": "Editorial only."},
    {"id": "W004", "answer": "Keep", "reason": "The owner's own setting."},
]  # fmt: skip
E_OBS = _c(
    "should fix", "The approver's signature block is empty.", 2, Q_REV, "editorial"
)


def _run(conn, writer=WRITER, check=None, resolve=None, fail=None, run_id="run_obs_1"):
    answers = {
        FOC.STEP_WRITE: {"comments": writer},
        FOC.STEP_CHECK: check or {"add": [], "challenge": []},
    }
    if resolve is not None:
        answers[FOC.STEP_RESOLVE] = resolve
    model = E.FakeModel(
        kind="datasheet", subject_key="test_item", answers=answers, fail=fail or {}
    )
    r = aim_review.run(
        conn, run_id=run_id, paper_id=ZQ_PAPER, allowed_books=frozenset({BOOK_A, BOOK_B, ZQ_PAPER}), store=MemoryStore(),
        max_usd=5.0, model=model,
    )  # fmt: skip
    return r, model


def _check(observations, add=()):
    return {"add": list(add), "challenge": [], "observations": observations}


# ------------------------------------------------------------------ what is asked


def test_the_checker_is_asked_about_each_writer_observation_in_its_existing_request(
    aim_db, on
):
    _r, model = _run(aim_db, check=_check(ANSWERS))
    (chk,) = _calls(model, FOC.STEP_CHECK)
    assert (
        "5. OBSERVATIONS: the writer kept the comments W002, W003, W004 off"
        in chk["prompt"]
    )
    assert "Then do five things:" in chk["prompt"]
    assert not _calls(
        model, FOC.STEP_RESOLVE
    )  # no challenge, no checker observation: no new call


def test_the_bar_rules_say_a_blank_or_by_vendor_value_is_a_needed_question():
    assert (
        'A value left blank, "by vendor" or "to be confirmed" is always a "needed question"'
        in " ".join(FP.BAR_RULES.split())
    )


# ------------------------------------------------------------------ routing


def test_an_overruled_observation_is_issued_and_labelled(aim_db, on):
    r, _m = _run(aim_db, check=_check(ANSWERS))
    w2 = _ai(r)["W002"]
    assert aim_review.sendable(w2) and w2["label"] == "Question"
    assert not CB.is_observation(w2["code_note"])
    assert (
        f"{CB.OVERRULED_BY_CHECKER}: A value left to the vendor is needed at this stage. "
        "(writer - checklist item, no defect found/clarification)"
        in w2["code_note"].split("; ")
    )
    assert CB.route_flags(w2["code_note"]) == [CB.OVERRULED_BY_CHECKER]


def test_a_defect_answer_on_a_clarification_is_issued_as_a_firm_comment(aim_db, on):
    r, _m = _run(
        aim_db,
        check=_check(
            [{"id": "W002", "answer": "defect", "reason": "The paper states it wrong."}]
        ),
    )
    w2 = _ai(r)["W002"]
    assert aim_review.sendable(w2) and w2["label"] == "AI opinion"


def test_the_checker_agreeing_keeps_the_line_off(aim_db, on):
    r, _m = _run(aim_db, check=_check(ANSWERS))
    by = _ai(r)
    for i in ("W003", "W004"):
        assert not aim_review.sendable(by[i]) and CB.is_observation(by[i]["code_note"])
        assert not CB.route_flags(by[i]["code_note"])
    assert aim_review.sendable(by["W001"]) and not CB.route_flags(
        by["W001"]["code_note"]
    )


def test_no_answer_issues_the_observation_labelled_not_rechecked(aim_db, on):
    r, _m = _run(aim_db, check=_check([ANSWERS[1]]))  # only W003 answered
    by = _ai(r)
    for i, held in (
        ("W002", "checklist item, no defect found"),
        ("W004", "owner's own setting"),
    ):
        assert aim_review.sendable(by[i]) and not CB.is_observation(by[i]["code_note"])
        assert f"{CB.NOT_RECHECKED} - {held}" in by[i]["code_note"].split("; ")
        assert CB.route_flags(by[i]["code_note"]) == [CB.NOT_RECHECKED]
    assert not aim_review.sendable(by["W003"])


def _group(r):
    (g,) = [ln for ln in r.lines if ln["item_id"] == CB.GROUP_ID]
    return g


def test_a_failed_check_lists_every_observation_in_one_team_question(aim_db, on):
    r, _m = _run(aim_db, fail={FOC.STEP_CHECK: "http_500"})
    by = _ai(r)
    for i in (
        "W002",
        "W003",
        "W004",
    ):  # each stays held on All points, its label naming the one group row
        assert not aim_review.sendable(by[i]) and CB.is_observation(by[i]["code_note"])
        assert (
            FOC.NOT_CHECKED in by[i]["code_note"]
            and f"listed in {CB.GROUP_ID}" in by[i]["code_note"]
        )
    g = _group(r)
    assert aim_review.sendable(g) and g["label"] == "Question"
    assert g["comment"].startswith(
        "3 AI observations not re-checked (the check step failed): W002 (checklist item, no defect found), "
        "W003 (editorial), W004 (owner's own setting)."
    )  # every id and class, nothing cut
    assert CB.route_flags(g["code_note"]) == [CB.NOT_RECHECKED]
    assert len([ln for ln in r.lines if ln["item_id"] == CB.GROUP_ID]) == 1


def test_overrule_note_records_the_original_class_and_severity_and_the_checkers_severity(
    aim_db, on
):
    rows = [
        {"id": "W002", "answer": "defect", "reason": "Wrong.", "severity": "must fix"},
        {"id": "W003", "answer": "defect", "reason": "Wrong too."},
    ]
    r, _m = _run(aim_db, check=_check(rows))
    by = _ai(r)
    assert by["W002"]["label"] == "AI opinion"
    assert (
        f"{CB.OVERRULED_BY_CHECKER}: Wrong. (writer - checklist item, no defect found/clarification)"
        in by["W002"]["code_note"].split("; ")
    )
    assert (
        "severity: must fix" in by["W002"]["code_note"]
    )  # the checker's own severity kept
    assert (  # W003 was a should fix already: kept, no fallback said
        f"{CB.OVERRULED_BY_CHECKER}: Wrong too. (writer - editorial/should fix)"
        in by["W003"]["code_note"].split("; ")
    )


def test_a_defect_on_a_clarification_with_no_severity_falls_back_and_says_so(
    aim_db, on
):
    r, _m = _run(
        aim_db, check=_check([{"id": "W002", "answer": "defect", "reason": "Wrong."}])
    )
    note = _ai(r)["W002"]["code_note"]
    assert "severity: should fix" in note
    assert (
        f"{CB.OVERRULED_BY_CHECKER}: Wrong. (writer - checklist item, no defect found/clarification, severity should fix set "
        "by code (no severity given))" in note.split("; ")
    )


def test_an_explicit_keep_in_a_later_part_beats_an_earlier_bar_disagreement():
    held = [{"id": "W002", "bar": "editorial", "notes": [], "off": ""}]
    held[0]["obs_answer"] = {
        "answer": "defect",
        "reason": "x",
        "by": "checker",
        "fallback": True,
    }
    CB.record_answers(
        [{"id": "W002", "answer": "keep", "reason": "Editorial only."}],
        0,
        held,
        "checker",
        str,
    )
    assert held[0]["obs_answer"]["answer"] == "keep" and CB.route(held[0]) == "kept"
    CB.record_answers(
        [{"id": "W002", "answer": "defect", "reason": "later"}], 0, held, "checker", str
    )
    assert (
        held[0]["obs_answer"]["answer"] == "keep"
    )  # an explicit answer is never replaced


def test_the_keep_definition_gives_examples(aim_db, on):
    for block in (FP.OBS_CHECK, FP.OBS_RESOLVE):
        assert (
            "e.g. a checklist item with no defect found, an editorial wording"
            in " ".join(block.split())
        )


def test_unreadable_answers_and_unknown_ids_count_as_no_answer(aim_db, on):
    rows = [
        {"id": "W002", "answer": "maybe"},
        {"id": "W009", "answer": "defect"},
        "x",
        {"id": "W001", "answer": "keep"},
    ]
    r, _m = _run(aim_db, check=_check(rows))
    by = _ai(r)
    assert CB.route_flags(by["W002"]["code_note"]) == [CB.NOT_RECHECKED]
    assert aim_review.sendable(by["W001"]) and not CB.route_flags(
        by["W001"]["code_note"]
    )  # a defect is never routed


def test_the_checkers_own_observation_is_answered_by_the_writer_in_the_resolution(
    aim_db, on
):
    resolve = {
        "decisions": [],
        "observations": [
            {
                "id": "E001",
                "answer": "needed question",
                "reason": "Needed; observation: x",
            }
        ],
    }
    r, model = _run(aim_db, check=_check(ANSWERS, add=[E_OBS]), resolve=resolve)
    (res,) = _calls(
        model, FOC.STEP_RESOLVE
    )  # the existing step, run for the checker's observation
    assert (
        "THE CHECKING ENGINEER'S OBSERVATIONS: the checking engineer added the comments E001"
        in res["prompt"]
    )
    assert '"id": "E001"' in res["prompt"].split("THE COMMENTS:")[1]
    e1 = _ai(r)["E001"]
    assert aim_review.sendable(e1) and e1["label"] == "Question"
    assert (
        f"{CB.OVERRULED_BY_WRITER}: Needed, observation - x (checking engineer - editorial/should fix)"
        in e1["code_note"].split("; ")
    )


def test_the_writer_keeping_the_checkers_observation_holds_it_and_a_failed_resolution_labels_it(
    aim_db, on
):
    keep = {
        "decisions": [],
        "observations": [{"id": "E001", "answer": "keep", "reason": "Editorial."}],
    }
    r, _m = _run(
        aim_db, check=_check(ANSWERS, add=[E_OBS]), resolve=keep, run_id="run_obs_keep"
    )
    assert not aim_review.sendable(_ai(r)["E001"])
    r, _m = _run(
        aim_db,
        check=_check(ANSWERS, add=[E_OBS]),
        fail={FOC.STEP_RESOLVE: "http_500"},
        run_id="run_obs_fail",
    )
    e1 = _ai(r)["E001"]
    assert not aim_review.sendable(e1) and f"listed in {CB.GROUP_ID}" in e1["code_note"]
    assert (
        "1 AI observations not re-checked (the check step failed): E001 (editorial)."
        in _group(r)["comment"]
    )


def test_switch_off_nothing_is_asked_and_observations_stay_held(
    aim_db, on, monkeypatch
):
    monkeypatch.setattr(settings, "aim_ai_bar_check_enabled", False, raising=False)
    r, model = _run(aim_db, check=_check(ANSWERS))
    (chk,) = _calls(model, FOC.STEP_CHECK)
    assert "OBSERVATIONS" not in chk["prompt"]
    by = _ai(r)
    for i in ("W002", "W003", "W004"):
        assert not aim_review.sendable(by[i]) and not CB.route_flags(by[i]["code_note"])


# ------------------------------------------------------------------ no writer observation: byte-identical but for the one sentence


def test_no_writer_observation_sends_the_same_requests_but_for_the_new_bar_rules_sentence(
    aim_db, on, monkeypatch
):
    new = FP.BAR_RULES
    sentence = ' A value left blank, "by vendor" or "to be confirmed" is always a "needed question", never an observation.'
    old = new.replace(sentence, "", 1)
    assert old != new and len(new) - len(old) == len(sentence)
    _r, m_new = _run(aim_db, writer=NO_OBS, run_id="run_obs_bytes_new")
    monkeypatch.setattr(FP, "BAR_RULES", old)
    _r, m_old = _run(aim_db, writer=NO_OBS, run_id="run_obs_bytes_old")
    assert [c["step"] for c in m_new.asked] == [c["step"] for c in m_old.asked]
    for a, b in zip(m_new.asked, m_old.asked):
        assert a["cached_text"] == b["cached_text"]
        assert a["prompt"].replace(sentence, "", 1) == b["prompt"]
    assert (
        FP.with_observations(FP.check_task(), []) == FP.check_task()
        and FP.resolve_task([]) is FP.RESOLVE_TASK
    )


# ------------------------------------------------------------------ completeness after a move


def _stored(conn, r, run_id):
    from app import access, aim_review_view

    now = "2026-12-08T10:00:00Z"
    conn.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                 (run_id, ZQ_PAPER, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(conn, run_id, ZQ_PAPER, now)
    aim_review_store.finish_run(conn, run_id, dataclasses.asdict(r), now)
    return aim_review_view.build(
        conn, aim_review_store.run(conn, run_id), access.unrestricted_scope()
    )


def test_completeness_and_m_plus_k_equals_n_hold_after_a_move(aim_db, on):
    from app import access, aim_review_completeness, aim_review_contractor

    run_id = "run_obs_crs"
    r, _m = _run(
        aim_db, check=_check([ANSWERS[0], ANSWERS[1]]), run_id=run_id
    )  # W002 sent, W003 kept, W004 unchecked
    view = _stored(aim_db, r, run_id)
    rep = aim_review_completeness.verify(run_id, access.unrestricted_scope())
    assert rep["ok"], rep
    n = aim_db.execute(
        f"SELECT COUNT(*) FROM {aim_review_store.LINES} WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    assert n == len(r.lines)
    counts = aim_review_contractor.counts_of(view)
    assert counts["in_file"] + counts["not_issued"] == counts["points"]
    assert sum(counts["reasons"].values()) == counts["not_issued"]
    sent = {p["item_id"] for k in ("comments", "confirmations") for c in view[k] for x in c["lines"] for p in view["points"] if p["n"] == x}  # fmt: skip
    assert {"W001", "W002", "W004"} <= sent and "W003" not in sent


# ------------------------------------------------------------------ the clause guard


@pytest.fixture
def store():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE standard_requirements (id TEXT, standard_document_id TEXT, clause TEXT, page INTEGER,"
                 " requirement_text TEXT, source_text TEXT, superseded_at TEXT)")  # fmt: skip
    return conn


_RULE = "the invented hold time shall be one hour for every lined vessel"


def _put(conn, clause, pages, text=_RULE):
    for p in pages:
        conn.execute(
            "INSERT INTO standard_requirements VALUES ('r', 'bk1', ?, ?, ?, ?, NULL)",
            (clause, p, text, text),
        )


def _check_line(conn, clause):
    from app.aim_review import clause_place as CP

    line = {"book_document_id": "bk1", "clause": clause, "code": ""}
    return line, CP.check(line, _RULE, conn)


def test_a_clause_spanning_54_pages_is_not_confirmed(store):
    from app.aim_review import clause_place as CP

    _put(store, "5.3", [1], _RULE)
    _put(store, "5.3", range(2, 55), "other invented words")
    line, ok = _check_line(store, "5.3")
    assert not ok and line["clause"] == "" and CP.NOT_CONFIRMED in line["code"]


def test_a_value_looking_clause_is_not_confirmed(store):
    from app.aim_review import clause_place as CP

    for value in ("0.2930711", "5.1234"):
        _put(store, value, [3])
        line, ok = _check_line(store, value)
        assert not ok and line["clause"] == "" and CP.NOT_CONFIRMED in line["code"], (
            value
        )
        store.execute("DELETE FROM standard_requirements")
    assert (
        CP.untrusted("0.2930711")
        and CP.untrusted("12.2026")
        and not CP.untrusted("5.3.2")
    )


def test_a_long_first_part_is_a_clause_not_a_value(store):
    for clause in (
        "1107.9",
        "3101.1",
    ):  # invented clause shapes of books numbered by thousands
        _put(store, clause, [3])
        assert _check_line(store, clause)[1], clause
        store.execute("DELETE FROM standard_requirements")


def test_an_introduction_clause_stays_when_the_book_has_other_zero_clauses(store):
    _put(store, "0.1", [2])
    _put(store, "0.2", [3], "other invented words")
    assert _check_line(store, "0.1")[1]
    store.execute("DELETE FROM standard_requirements")
    _put(store, "0.1", [2])  # a lone "0.N" number: read as a value
    assert not _check_line(store, "0.1")[1]


def test_a_long_top_level_chapter_alone_in_its_pages_is_confirmed(store):
    _put(store, "7", [20], _RULE)
    _put(store, "7", range(21, 40), "other invented words")
    _put(store, "8.1", [45, 46], "other invented words")  # outside its page range
    assert _check_line(store, "7")[1]
    _put(
        store, "7.2", [30], "other invented words"
    )  # another clause inside its range: not trusted
    assert not _check_line(store, "7")[1]


def test_a_clause_over_three_pages_is_still_confirmed(store):
    from app.aim_review import clause_place as CP

    _put(store, "5.3", [4, 5, 6])
    line, ok = _check_line(store, "5.3")
    assert ok and line["clause"] == "5.3" and line["code"] == ""
    _put(store, "5.3", range(7, 14))  # ten pages in all: still trusted
    assert (
        _check_line(store, "5.3")[1] and len(CP.book_clauses(store, "bk1")["5.3"]) == 10
    )


def test_completeness_and_m_plus_k_equals_n_hold_with_the_group_row(aim_db, on):
    from app import access, aim_review_completeness, aim_review_contractor

    run_id = "run_obs_crs_group"
    r, _m = _run(aim_db, fail={FOC.STEP_CHECK: "http_500"}, run_id=run_id)
    view = _stored(aim_db, r, run_id)
    rep = aim_review_completeness.verify(run_id, access.unrestricted_scope())
    assert rep["ok"], rep
    n = aim_db.execute(
        f"SELECT COUNT(*) FROM {aim_review_store.LINES} WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    assert n == len(r.lines)
    counts = aim_review_contractor.counts_of(view)
    assert counts["in_file"] + counts["not_issued"] == counts["points"]
    assert sum(counts["reasons"].values()) == counts["not_issued"]
    sent = {p["item_id"] for k in ("comments", "confirmations") for c in view[k] for x in c["lines"] for p in view["points"] if p["n"] == x}  # fmt: skip
    assert CB.GROUP_ID in sent and not {"W002", "W003", "W004"} & sent
