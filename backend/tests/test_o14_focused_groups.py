"""THE FOCUSED REVIEW IN GROUPS OF CHECKLIST ITEMS on the connected Claude app's lane (`aim_review.focused_groups`): a checklist
of 580 invented items is asked in requests that each stay within the size and the item count, every item is asked exactly once
and accounted for, and a failed group's items are asked again by the sweep and, if that fails too, are "not judged" lines.
Off the lane one request holds every item, as before. Invented words only; no socket, no paid call."""

from __future__ import annotations

import re
from contextlib import nullcontext

from app.aim_review import faults, host_model
from app.aim_review import focused as FOC
from app.aim_review import focused_groups as FG
from app.aim_review import focused_items as FI
from app.aim_review.engine import StepFailed
from app.aim_review.paper import Paper

N_ITEMS = 580
PAPER = Paper(
    paper_id="doc_invented_groups",
    pages={
        p: f"Invented page {p}. " + "invented field value 10 bar; " * 900
        for p in (1, 2, 3)
    },
)


def _item(n: int) -> dict:
    return {"id": f"C{n:03d}", "topic": f"invented topic {n}", "what_to_check": "invented check " * 18,
            "book": "", "clause": "", "page": None, "rule_quote": "", "applies_when": "invented condition " * 10,
            "source": "not from a held standard"}  # fmt: skip


def _m(n: int = N_ITEMS) -> dict:
    items = {f"C{k:03d}": _item(k) for k in range(1, n + 1)}
    return {"items": items, "books": {}, "shown": {}, "carries": {PAPER.paper_id}}


class _State:
    def __init__(self) -> None:
        self.stop_reason, self.identity, self.unlisted = (
            "",
            {"kind": "datasheet"},
            set(),
        )

    def stop(self, why: str) -> None:
        self.stop_reason = self.stop_reason or why


class _Model:
    """Answers each step; the checking engineer reports every item it is shown as "no defect found". `fail` = {step: request
    numbers (1-based) that fail}."""

    def __init__(self, fail: dict[str, set[int]] | None = None) -> None:
        self.asked: list[dict] = []
        self.fail = fail or {}

    def ask(self, *, step, model, system, cached, prompt, carries, max_tokens, **_kw):
        self.asked.append({"step": step, "cached": cached or "", "prompt": prompt})
        if len([a for a in self.asked if a["step"] == step]) in self.fail.get(
            step, set()
        ):
            raise StepFailed(f"{step}: no_json invented failure")
        ids = _shown_ids(prompt)
        if step == FOC.STEP_WRITE:
            return {"comments": []}
        return {
            "add": [],
            "challenge": [],
            "items": [{"item": i, "status": "no defect found"} for i in ids],
        }


def _shown_ids(prompt: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r'"rule": "(C\d{3})"', prompt)))


def _requests(model, step) -> list[dict]:
    return [a for a in model.asked if a["step"] == step]


def _check(model, m, host=True):
    state, seen, items_seen = _State(), {}, {}
    parts = [sorted(PAPER.pages)]
    with host_model.host_run() if host else nullcontext():
        FOC.check(state, model, PAPER, m, parts, [], "lead", None, seen, items_seen)
        adds = []
        if FI.missing(m, items_seen, {}):
            adds = FI.sweep(
                state, model, PAPER, m, parts, [], "lead", 0, None, items_seen
            )
    return items_seen, adds


def test_580_items_are_asked_in_groups_each_within_the_size_and_count_every_item_once():
    m, model = _m(), _Model()
    seen, _adds = _check(model, m)
    checks = _requests(model, FOC.STEP_CHECK)
    assert len(checks) >= 4  # 580 items at most 150 a request
    for a in checks:
        assert len(a["cached"]) + len(a["prompt"]) <= FG.REQUEST_CHARS
        assert len(_shown_ids(a["prompt"])) <= FG.ITEMS_MOST
        assert (
            a["cached"] == checks[0]["cached"]
        )  # each group carries the same paper part
    asked = [i for a in checks for i in _shown_ids(a["prompt"])]
    assert asked == list(m["items"])  # every item once, in checklist order
    n = FI.counts(m, seen, {})
    assert n == {
        "items": N_ITEMS,
        "raised": 0,
        "no_defect": N_ITEMS,
        "not_applicable": 0,
        "not_judged": 0,
    }
    assert not _requests(model, FI.STEP_SWEEP)  # nothing left to sweep
    # the generic checks are asked in the first group only
    assert "K1:" in checks[0]["prompt"] and all(
        FG.GENERIC_ELSEWHERE in a["prompt"] for a in checks[1:]
    )


def test_a_failed_group_is_swept_and_if_the_sweep_fails_its_items_are_not_judged_lines():
    m = _m()
    model = _Model(fail={FOC.STEP_CHECK: {2}, FI.STEP_SWEEP: {1}})
    calls: list = []
    with faults.recording(calls):
        seen, _adds = _check(model, m)
    checks = _requests(model, FOC.STEP_CHECK)
    lost = _shown_ids(checks[1]["prompt"])
    assert lost and set(
        _shown_ids(_requests(model, FI.STEP_SWEEP)[0]["prompt"])
    ) == set(lost)  # only the lost group swept
    n = FI.counts(m, seen, {})
    assert n["not_judged"] == len(lost) and n["no_defect"] == N_ITEMS - len(lost)
    assert n["no_defect"] + n["not_judged"] == n["items"]  # asked = answered + failed
    lines = FI.not_judged_lines(m, seen, PAPER, False, {})
    assert len(lines) == 1 and lines[0]["comment"].startswith(
        f"{len(lost)} checklist items not judged ({FI.SWEEP_FAILED})"
    )
    assert all(i in lines[0]["comment"] for i in lost)
    assert any(
        c.step == FOC.STEP_CHECK and "group 2 of" in c.code
        for c in calls
        if hasattr(c, "code")
    )


def test_a_failed_group_whose_sweep_answers_is_judged_after_all():
    m = _m()
    model = _Model(fail={FOC.STEP_CHECK: {3}})
    seen, _adds = _check(model, m)
    assert FI.counts(m, seen, {})["no_defect"] == N_ITEMS


def test_the_writer_is_asked_in_the_same_groups_on_the_lane_and_once_off_it():
    m = _m()
    for host, most in ((True, None), (False, 1)):
        model, state = _Model(), _State()
        with host_model.host_run() if host else nullcontext():
            FOC.write(state, model, PAPER, m, [sorted(PAPER.pages)], "lead")
        writes = _requests(model, FOC.STEP_WRITE)
        assert [i for a in writes for i in _shown_ids(a["prompt"])] == list(m["items"])
        if most:
            assert len(writes) == most and "group 1 of" not in writes[0]["prompt"]
        else:
            assert len(writes) >= 4 and all(
                len(a["cached"]) + len(a["prompt"]) <= FG.REQUEST_CHARS for a in writes
            )


def test_off_the_lane_one_group_is_the_material_itself():
    m = _m(20)
    assert (
        FG.groups(m, 10**9) == [m["items"]]
        and FG.view(m, m["items"]) is m
        and FG.line(0, 1) == ""
    )


def test_a_grouping_that_drops_or_repeats_an_item_raises():
    items = {"C001": {}, "C002": {}}
    FG.asked(items, [{"C001": {}}, {"C002": {}}])
    for bad in ([{"C001": {}}], [{"C001": {}}, {"C001": {}, "C002": {}}]):
        try:
            FG.asked(items, bad)
        except ValueError:
            continue
        raise AssertionError("a bad grouping was accepted")
