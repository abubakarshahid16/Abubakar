"""Every checklist item accounted for in the focused review (`aim_review.focused_items`): the checking engineer reports each item
by id, the items no answer accounted for are asked once more, and an item still not judged is a "not judged" line on All points,
never a judgement that silently disappears. Fake model, invented papers and words only; no paid call, no socket."""

from __future__ import annotations

import dataclasses
import re

import pytest

from app import aim_review, aim_review_store
from app.aim_review import engine as E
from app.aim_review import focused as FOC
from app.aim_review import focused_items as FI
from app.config import settings
from tests.test_aim_focused_review import Q_NOISE, Q_PRESSURE, _ai, _c, _calls, _run
from tests.test_aim_method_helpers import PAPER, open_aim_db


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture(autouse=True)
def focused(monkeypatch):
    monkeypatch.setattr(settings, "aim_focused_review_enabled", True, raising=False)


def _coverage_ids(prompt: str) -> list[str]:
    shown = prompt.split("THE COVERAGE LIST", 1)[1].split("THE GENERIC CHECKS")[0]
    return re.findall(r'\{"item": "([^"]+)"', shown)


def _sweep_ids(prompt: str) -> list[str]:
    shown = prompt.split("THE ITEMS NOT YET JUDGED")[1].split(
        "THE COMMENTS ALREADY WRITTEN"
    )[0]
    return re.findall(r'"rule": "([^"]+)"', shown)


def _model(writer=None, check=None, sweep=None, **kw):
    answers = {FOC.STEP_WRITE: {"comments": writer or []}}
    if check is not None:
        answers[FOC.STEP_CHECK] = check
    if sweep is not None:
        answers[FI.STEP_SWEEP] = sweep
    return E.FakeModel(kind="datasheet", subject_key="test_item", answers=answers, **kw)


def _check_reporting(pick):
    """A checking engineer that reports the items `pick(ids)` returns, as {id: status}."""

    def answer(_step, _cached, prompt):
        ids = _coverage_ids(prompt)
        return {"add": [], "challenge": [], "items": [{"item": i, "status": s} for i, s in pick(ids).items()]}  # fmt: skip

    return answer


def _not_judged(r):
    return [
        ln for ln in r.lines if aim_review.NOT_JUDGED in str(ln.get("code_note") or "")
    ]


def _account(r) -> dict:
    (row,) = [
        c
        for c in r.calls
        if c["step"] == FI.COVERAGE_STEP and c.get("code") == "coverage"
    ]
    return dict(p.rsplit(" ", 1) for p in row["note"].split("; "))


# ------------------------------------------------------------------ the checking engineer is asked for every item by id


def test_the_checking_engineer_is_given_every_item_with_its_id_and_asked_to_report_each(
    aim_db,
):
    _r, model = _run(aim_db)
    (chk,) = _calls(model, FOC.STEP_CHECK)
    ids = _coverage_ids(chk["prompt"])
    assert ids and len(ids) == len(set(ids))
    assert (
        '"items": [<item row>, ...]' in chk["prompt"]
        and "for EVERY item id" in chk["prompt"]
    )
    assert (
        "never write one\ncomment per topic" in chk["prompt"]
    )  # the account is not one comment per item


def test_every_item_reported_no_sweep_no_extra_row_and_the_account_in_the_run(aim_db):
    r, model = _run(
        aim_db,
        _model(check=_check_reporting(lambda ids: dict.fromkeys(ids, FI.NO_DEFECT))),
    )
    assert not _calls(model, FI.STEP_SWEEP)
    assert not _not_judged(r)
    acc = _account(r)
    assert (
        int(acc["items"]) > 0
        and acc["no_defect"] == acc["items"]
        and acc["not_judged"] == "0"
    )
    # the usefulness of the focused review is kept: an item with no defect is never a row
    (chk,) = _calls(model, FOC.STEP_CHECK)
    assert not {ln["item_id"] for ln in r.lines} & set(_coverage_ids(chk["prompt"]))


def test_items_no_one_reported_are_asked_once_more_and_only_they(aim_db):
    def first_two(ids):
        return dict.fromkeys(ids[:2], FI.NOT_APPLICABLE)

    r, model = _run(aim_db, _model(check=_check_reporting(first_two)))
    (chk,) = _calls(model, FOC.STEP_CHECK)
    every = _coverage_ids(chk["prompt"])
    (sw,) = _calls(model, FI.STEP_SWEEP)
    assert _sweep_ids(sw["prompt"]) == every[2:]
    assert (
        sw["cached"] and "=== PAGE" in sw["cached_text"]
    )  # the paper, as the checking engineer reads it
    assert not _not_judged(r)  # the fake sweep reports every item it is given


def test_an_item_still_not_reported_is_a_not_judged_line_never_sent_and_counted(aim_db):
    r, _m = _run(
        aim_db,
        _model(check={"add": [], "challenge": []}, sweep={"add": [], "items": []}),
    )
    nj = _not_judged(r)
    assert nj, "an item no step judged must not disappear"
    acc = _account(r)
    assert int(acc["not_judged"]) == len(nj) == int(acc["items"])
    for ln in nj:
        assert ln["label"] == "Question" and FI.NOT_REPORTED in ln["comment"]
        assert not aim_review.sendable(ln)  # All points only: never a contractor row
        assert not re.match(
            r"^[WE]\d{3}$", ln["item_id"]
        )  # the checklist item's own id
    # an item the papers do not answer is not a failed step: one ok row says so (never "did not run")
    assert not [
        c for c in r.calls if c["step"] == FI.COVERAGE_STEP and c.get("ok") is False
    ]
    said = [
        c
        for c in r.calls
        if c["step"] == FI.COVERAGE_STEP and "could not be judged" in str(c.get("code"))
    ]
    assert said and said[0]["ok"] is True
    assert (
        f"{len(nj)} checklist item" in said[0]["code"]
        and "the papers given do not answer them" in said[0]["code"]
    )


def test_a_comment_citing_an_item_accounts_for_it(aim_db):
    holder = {}

    def check(_step, _cached, prompt):
        holder["ids"] = _coverage_ids(prompt)
        return {"add": [], "challenge": []}

    def writer(_step, _cached, prompt):
        rule = re.findall(r'\{"rule": "([^"]+)"', prompt)[0]
        holder["rule"] = rule
        return {
            "comments": [
                _c(
                    "must fix",
                    "The pressure is too high.",
                    1,
                    Q_PRESSURE,
                    {"type": "held rule", "rule": rule},
                )
            ]
        }

    model = E.FakeModel(
        kind="datasheet",
        subject_key="test_item",
        answers={FOC.STEP_WRITE: writer, FOC.STEP_CHECK: check},
    )
    r, model = _run(aim_db, model)
    (sw,) = _calls(model, FI.STEP_SWEEP)
    assert holder["rule"] not in _sweep_ids(sw["prompt"])
    assert set(_sweep_ids(sw["prompt"])) == set(holder["ids"]) - {holder["rule"]}
    assert _account(r)["raised"] == "1"


def test_cannot_judge_keeps_the_ai_reason_as_safe_words(aim_db):
    def pick(ids):
        return dict.fromkeys(ids, FI.NO_DEFECT)

    def check(step, cached, prompt):
        got = _check_reporting(pick)(step, cached, prompt)
        got["items"][0] = {
            "item": got["items"][0]["item"],
            "status": "cannot judge",
            "why": "page 3 was not read; the_code",
        }
        return got

    r, model = _run(aim_db, _model(check=check))
    assert not _calls(model, FI.STEP_SWEEP)  # it was reported: not asked again
    (ln,) = _not_judged(r)
    assert FI.CANNOT_WHY in ln["comment"] and "page 3 was not read" in ln["comment"]
    assert "the_code" not in ln["comment"] and not aim_review.sendable(ln)


def test_a_failed_sweep_is_a_failed_step_and_its_items_are_not_judged(aim_db):
    r, _m = _run(
        aim_db,
        _model(check={"add": [], "challenge": []}, fail={FI.STEP_SWEEP: "no_json"}),
    )
    nj = _not_judged(r)
    assert nj and all(FI.SWEEP_FAILED in ln["comment"] for ln in nj)
    assert any(c["step"] == FI.STEP_SWEEP and c.get("ok") is False for c in r.calls)
    assert r.status == "done"


def test_a_real_problem_found_by_the_sweep_is_an_added_comment_after_the_checkers(
    aim_db,
):
    check = {
        "add": [_c("should fix", "The noise level is left to the vendor.", 2, Q_NOISE)],
        "challenge": [],
    }

    def sweep(_step, _cached, prompt):
        ids = _sweep_ids(prompt)
        return {"add": [_c("must fix", "The pressure breaks the rule.", 1, Q_PRESSURE, {"type": "held rule", "rule": ids[0]})],
                "items": [{"item": i, "status": "raised" if k == 0 else "no defect found", "by": "E002"} for k, i in enumerate(ids)]}  # fmt: skip

    r, _m = _run(aim_db, _model(check=check, sweep=sweep))
    by = {ln["item_id"]: ln for ln in _ai(r)}
    assert {"E001", "E002"} <= set(by)
    assert (
        FOC.ADDED in by["E002"]["code_note"]
    )  # its label is code's (here code compared the value itself)
    assert not _not_judged(r)


def test_a_stopped_review_says_its_items_were_not_judged(aim_db):
    r, _m = _run(aim_db, _model(fail={FOC.STEP_WRITE: "timeout"}))
    nj = _not_judged(r)
    assert r.stop_reason and nj and all(FI.STOPPED in ln["comment"] for ln in nj)
    assert not _calls(_m, FI.STEP_SWEEP)  # a stopped run asks nothing more


def test_completeness_counts_the_not_judged_lines(aim_db):
    from app import access, aim_review_completeness

    r, _m = _run(
        aim_db,
        _model(check={"add": [], "challenge": []}, sweep={"add": [], "items": []}),
        run_id="run_items_crs",
    )
    assert _not_judged(r)
    now = "2031-01-07T10:00:00Z"
    aim_db.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                   ("run_items_crs", PAPER, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(aim_db, "run_items_crs", PAPER, now)
    aim_review_store.finish_run(aim_db, "run_items_crs", dataclasses.asdict(r), now)
    rep = aim_review_completeness.verify("run_items_crs", access.unrestricted_scope())
    assert rep["ok"], rep


# ------------------------------------------------------------------ the account itself (no model)


def _cm(cid, rule="", off=""):
    return {"id": cid, "basis": {"rule": rule}, "off": off, "absorbed": []}


def test_the_strongest_status_wins_across_parts_and_bad_rows_are_counted():
    m = {"items": {"C001": {}, "C002": {}, "C003": {}}}
    seen: dict = {}
    assert FI.items_of({"items": [{"item": "C001", "status": "not applicable"}, {"item": "C009", "status": "raised"},
                                  {"item": "C002", "status": "maybe"}, "x"]}, m, seen) == 3  # fmt: skip
    FI.items_of(
        {"items": [{"item": "C001", "status": "raised", "by": "W001"}]}, m, seen
    )
    FI.items_of({"items": [{"item": "C001", "status": "no defect found"}]}, m, seen)
    live = FI.live_of([_cm("W001", "C001")])
    assert FI.status_of("C001", seen, live, m)[0] == FI.RAISED
    assert FI.missing(m, seen, live) == ["C002", "C003"]
    assert (
        FI.items_of({"items": "not a list"}, m, seen) == 1
        and FI.items_of({}, m, seen) == 0
    )
    assert FI.counts(m, seen, live) == {
        "items": 3,
        "raised": 1,
        "no_defect": 0,
        "not_applicable": 0,
        "not_judged": 2,
    }


# ------------------------------------------------------------------ review A of #2241: planted faults


def test_raised_by_a_comment_that_is_not_there_is_not_accounted_for(aim_db):
    """Planted: every item "raised" by W999 and no comment written. It must not count: swept, then not judged."""

    def check(_step, _cached, prompt):
        return {"add": [], "challenge": [], "items": [{"item": i, "status": "raised", "by": "W999"} for i in _coverage_ids(prompt)]}  # fmt: skip

    r, model = _run(aim_db, _model(check=check, sweep={"add": [], "items": []}))
    (chk,) = _calls(model, FOC.STEP_CHECK)
    every = _coverage_ids(chk["prompt"])
    (sw,) = _calls(model, FI.STEP_SWEEP)
    assert _sweep_ids(sw["prompt"]) == every  # not taken as raised: asked again
    nj = _not_judged(r)
    assert len(nj) == len(every) and all(FI.NO_COMMENT in ln["comment"] for ln in nj)
    assert _account(r)["raised"] == "0" and _account(r)["not_judged"] == str(len(every))


def test_one_comment_raises_every_item_the_checker_names_it_for(aim_db):
    """The writer groups points: one standing comment, whose basis names ONE item, rightly raises every item the checker names it
    for (live run of 8 Dec 2026: 29 of 34 "not judged" items were raised by an issued comment)."""

    def writer(_step, _cached, prompt):
        rule = re.findall(r'\{"rule": "([^"]+)"', prompt)[0]
        return {
            "comments": [
                _c(
                    "must fix",
                    "The pressure is too high.",
                    1,
                    Q_PRESSURE,
                    {"type": "held rule", "rule": rule},
                )
            ]
        }

    def check(_step, _cached, prompt):
        return {"add": [], "challenge": [], "items": [{"item": i, "status": "raised", "by": "W001"} for i in _coverage_ids(prompt)]}  # fmt: skip

    model = E.FakeModel(kind="datasheet", subject_key="test_item",
                        answers={FOC.STEP_WRITE: writer, FOC.STEP_CHECK: check, FI.STEP_SWEEP: {"add": [], "items": []}})  # fmt: skip
    r, model = _run(aim_db, model)
    (chk,) = _calls(model, FOC.STEP_CHECK)
    assert not _calls(model, FI.STEP_SWEEP) and not _not_judged(r)
    assert _account(r)["raised"] == str(len(_coverage_ids(chk["prompt"])))


def test_cannot_judge_in_one_part_survives_no_defect_in_another():
    """Planted: one part "cannot judge (page 7 not read)", another "no defect found": an unread page is never the author's omission."""
    m = {"items": {"C001": {}, "C002": {}}}
    seen: dict = {}
    FI.items_of({"items": [{"item": "C001", "status": "cannot judge", "why": "page 7 not read"},
                           {"item": "C002", "status": "no defect found"}]}, m, seen)  # fmt: skip
    FI.items_of({"items": [{"item": "C001", "status": "no defect found"}, {"item": "C002", "status": "cannot judge"}]}, m, seen)  # fmt: skip
    assert FI.status_of("C001", seen, {}, m) == (FI.CANNOT, "page 7 not read")
    assert FI.status_of("C002", seen, {}, m)[0] == FI.CANNOT
    # only a real raised outranks it
    FI.items_of(
        {"items": [{"item": "C001", "status": "raised", "by": "W001"}]}, m, seen
    )
    assert (
        FI.status_of("C001", seen, FI.live_of([_cm("W001", "C001")]), m)[0] == FI.RAISED
    )
    assert (
        FI.status_of("C001", seen, {}, m)[0] == FI.CANNOT
    )  # its comment is not there: the cannot-judge stands


def test_a_comment_taken_off_after_the_challenge_no_longer_accounts_for_its_item():
    m = {"items": {"C001": {}, "C002": {}}}
    seen: dict = {}
    FI.by_basis([_cm("W001", "C001"), _cm("W002", "C002")], m, seen)
    every = [
        _cm("W001", "C001", off="removed"),
        _cm("W002", "C002", off="merged into W003"),
        _cm("W003"),
    ]
    every[2]["absorbed"] = ["W002"]
    live = FI.live_of(every)
    assert FI.status_of("C001", seen, live, m) == (
        None,
        FI.NO_COMMENT,
    )  # removed: not judged, said why
    assert (
        FI.status_of("C002", seen, live, m)[0] == FI.RAISED
    )  # merged into a standing comment: still raised


# ------------------------------------------------------------------ review of #2241, round 2


def _m(n, extra=None):
    items = {f"C{k:03d}": {"id": f"C{k:03d}", "topic": f"invented topic {k}", "clause": "", "source": "knowledge"} for k in range(1, n + 1)}  # fmt: skip
    return {"items": items, "books": {}, **(extra or {})}


def test_more_than_five_items_not_judged_for_one_why_are_one_question_naming_each():
    m = _m(9)
    seen: dict = {}
    FI.items_of({"items": [{"item": "C001", "status": "no defect found"},
                           {"item": "C002", "status": "cannot judge", "why": "page 7 not read"}]}, m, seen)  # fmt: skip
    lines = FI.not_judged_lines(m, seen, None, False, {})
    # 7 items nobody judged: one grouped row; the one cannot-judge stays its own row
    assert len(lines) == 2
    group = next(ln for ln in lines if ln["item_id"].startswith(FI.GROUP_ID))
    assert group["comment"].startswith(
        f"7 checklist items not judged ({FI.NOT_REPORTED}): C003 invented topic 3; "
    )
    assert all(
        f"C{k:03d} invented topic {k}" in group["comment"] for k in range(3, 10)
    )  # every item named, none cut
    assert group["item_id"] == "NJ001" and group["label"] == "Question"
    assert not aim_review.sendable({**group, "code_note": group["code"]})
    assert aim_review.NOT_JUDGED in group["code"]
    # five or fewer: one row each, with the item's own id
    small = FI.not_judged_lines(_m(5), {}, None, False, {})
    assert [ln["item_id"] for ln in small] == ["C001", "C002", "C003", "C004", "C005"]
    assert FI.NOT_REPORTED == "Nobody judged this item"


def test_a_grouped_row_is_one_point_for_completeness_and_the_contractor_counts():
    from app import aim_review_contractor as AC

    lines = FI.not_judged_lines(_m(8), {}, None, False, {})
    assert (
        len(lines) == 1
    )  # one line in the database: one point on the page, one row in each file
    view = {"points": [{"n": 1, "code_note": aim_review.NOT_JUDGED}, {"n": 2, "code_note": ""}, {"n": 3, "code_note": ""}],
            "comments": [{"n": 3, "lines": [3]}]}  # fmt: skip
    got = AC._no_comment_reasons(view, 2)
    assert got == {
        AC.REASON_NOT_JUDGED: 1,
        AC.REASON_NO_COMMENT_RAISED: 1,
    }  # never "no comment raised"
    assert AC.outward(got) == got and sum(got.values()) == 2  # M + K = N kept


def _cmt(cid, rule="", off=""):
    return {"id": cid, "basis": {"rule": rule}, "off": off, "absorbed": []}


def test_a_basis_citing_several_ids_raises_each_and_a_standing_comment_may_raise_more():
    m = _m(4)
    seen: dict = {}
    FI.by_basis([_cmt("W001", "C001, C002")], m, seen)
    FI.items_of(
        {"items": [{"item": "C003", "status": "raised", "by": "W001"}]}, m, seen
    )  # an item outside its basis list
    live = FI.live_of([_cmt("W001", "C001, C002")])
    assert [
        FI.status_of(i, seen, live, m)[0] for i in ("C001", "C002", "C003", "C004")
    ] == [FI.RAISED] * 3 + [None]
    assert FI.cited(_cmt("W", "C001;C004 / C009"), m) == {"C001", "C004"}


def test_one_knowledge_comment_raises_three_items_and_by_may_name_several():
    m = _m(4)
    seen: dict = {}
    FI.items_of({"items": [{"item": i, "status": "raised", "by": "W001"} for i in ("C001", "C002", "C003")]}, m, seen)  # fmt: skip
    FI.items_of(
        {"items": [{"item": "C004", "status": "raised", "by": "W003, W016"}]}, m, seen
    )
    live = FI.live_of([_cmt("W001"), _cmt("W016", "C001")])
    assert all(
        FI.status_of(i, seen, live, m)[0] == FI.RAISED for i in m["items"]
    )  # C004: W016 stands (W003 does not)
    assert seen["C004"]["by"] == ["W003", "W016"]


def test_a_removed_comment_raises_nothing():
    """Safety kept: a claim on a comment taken off (removed after the challenge) or never written does not count."""
    m = _m(2)
    seen: dict = {}
    FI.items_of({"items": [{"item": "C001", "status": "raised", "by": "W001"},
                           {"item": "C002", "status": "raised", "by": "W009"}]}, m, seen)  # fmt: skip
    live = FI.live_of(
        [_cmt("W001", off="removed after the checking engineer's challenge")]
    )
    assert FI.status_of("C001", seen, live, m) == (None, FI.NO_COMMENT)
    assert FI.status_of("C002", seen, live, m) == (None, FI.NO_COMMENT)


def test_completeness_agrees_with_a_grouped_row(aim_db, monkeypatch):
    from app import access, aim_review_completeness

    monkeypatch.setattr(
        FI, "GROUP_OVER", 1
    )  # the invented checklist is small: group from two items
    r, _m = _run(
        aim_db,
        _model(check={"add": [], "challenge": []}, sweep={"add": [], "items": []}),
        run_id="run_items_grp",
    )
    groups = [ln for ln in r.lines if ln["item_id"].startswith(FI.GROUP_ID)]
    assert len(groups) == 1 and len(_not_judged(r)) == 1
    now = "2031-01-07T10:00:00Z"
    aim_db.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                   ("run_items_grp", PAPER, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(aim_db, "run_items_grp", PAPER, now)
    aim_review_store.finish_run(aim_db, "run_items_grp", dataclasses.asdict(r), now)
    rep = aim_review_completeness.verify("run_items_grp", access.unrestricted_scope())
    assert rep["ok"], rep
