"""THE FOCUSED REVIEW IN GROUPS OF CHECKLIST ITEMS on the connected Claude app's lane (`aim_review.focused_groups`): a checklist
of 580 invented items is asked in requests that each stay within the size and the item count, every item is asked exactly once
and accounted for, and a failed group's items are asked again by the sweep and, if that fails too, are "not judged" lines.
Off the lane one request holds every item, as before. Invented words only; no socket, no paid call."""

from __future__ import annotations

import json
import re
from contextlib import nullcontext

import pytest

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

    def __init__(
        self,
        fail: dict[str, set[int]] | None = None,
        writer=None,
        challenge_all: bool = False,
    ) -> None:
        self.asked: list[dict] = []
        self.fail = fail or {}
        self.writer = writer or (lambda n: [])
        self.challenge_all = challenge_all

    fail_obs: set[int] = frozenset()  # observation requests (1-based) that fail

    def ask(self, **kw):
        """Every answer goes the connected Claude app's way: as text with words around a fenced block, read back by the lane's
        own reader with the step's answer keys (`host_model`: `parse_json(text, ANSWER_KEYS.get(step))`); none: no_json."""
        return app_answer(kw["step"], self._answer(**kw))

    def _answer(
        self, *, step, model, system, cached, prompt, carries, max_tokens, **_kw
    ):
        self.asked.append({"step": step, "cached": cached or "", "prompt": prompt})
        if OBS_MARK in prompt and len(_obs_requests(self)) in self.fail_obs:
            raise StepFailed(f"{step}: no_json invented failure")
        if len([a for a in self.asked if a["step"] == step]) in self.fail.get(
            step, set()
        ):
            raise StepFailed(f"{step}: no_json invented failure")
        ids = _shown_ids(prompt)
        if step == FOC.STEP_WRITE:
            return {"comments": self.writer(len(_requests(self, step)))}
        shown = _comment_ids(prompt)
        # a checker that challenges every comment it is shown, and one it is not shown (W999: never accepted)
        challenge = (
            [
                {"id": c, "action": "remove", "reason": "invented"}
                for c in [*shown, "W999"]
            ]
            if self.challenge_all
            else []
        )
        obs = _obs_ids(prompt)
        if (
            OBS_MARK in prompt
        ):  # the observation step answers with its own key only, as its prompt asks
            return {
                "observations": [
                    {"id": c, "answer": "keep", "reason": "invented"} for c in obs
                ]
            }
        return {
            "add": [],
            "observations": [
                {"id": c, "answer": "keep", "reason": "invented"} for c in obs
            ],
            "challenge": challenge,
            "items": [{"item": i, "status": "no defect found"} for i in ids],
        }


def app_answer(step: str, obj):
    """`obj` as the Claude app writes it (a sentence, a fenced block, a closing line), read back as the app lane reads it."""
    from app.aim_review.prompts import ANSWER_KEYS, parse_json

    text = f"Here is my answer.\n```json\n{json.dumps(obj, indent=1)}\n```\nThat covers every item shown."
    out = parse_json(text, ANSWER_KEYS.get(step))
    if out is None:
        raise StepFailed(f"{step}: no_json")
    return out


def _comment_ids(prompt: str) -> list[str]:
    mark = next(
        (x for x in ("\nTHE COMMENTS:\n", "\nTHE OBSERVATIONS:\n") if x in prompt), None
    )
    shown = prompt.split(mark, 1)[-1] if mark else ""
    return re.findall(r'"id": "(W\d{3})"', shown)


OBS_MARK = "\nTHE OBSERVATIONS:\n"


def _obs_requests(model) -> list[dict]:
    return [a for a in model.asked if OBS_MARK in a["prompt"]]


def _obs_ids(prompt: str) -> list[str]:
    got = re.search(
        r"OBSERVATIONS: the writer kept the comments ([W0-9, ]+) off", prompt
    )
    return [x.strip() for x in got.group(1).split(",")] if got else []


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
        c.step == FOC.STEP_CHECK and "group 2" in c.code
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
    assert FG.groups(m, 10**9) == [m["items"]] and FG.view(m, m["items"]) is m
    assert list(FG.ask_groups(m, lambda: 0)) == [(0, m["items"], "")]
    assert (
        FG.dedupe([{"id": "W001", "action": "remove"}] * 2)
        == [{"id": "W001", "action": "remove"}] * 2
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


def _cmt(n: int, rule: str) -> dict:
    return {"severity": "should fix", "finding": f"invented finding {n}", "field": "invented field", "page": 1,
            "quote": "invented field value 10 bar", "basis": {"type": "held rule" if rule else "engineering knowledge", "rule": rule},
            "action": "Revise."}  # fmt: skip


def test_a_groups_checker_sees_and_challenges_only_the_comments_on_its_own_items_each_once():
    m = _m()
    comments = [FOC.comment_of(_cmt(1, "C001"), "W001"), FOC.comment_of(_cmt(2, "C560"), "W002"),
                FOC.comment_of(_cmt(3, ""), "W003")]  # fmt: skip
    model, state = _Model(challenge_all=True), _State()
    with host_model.host_run():
        _adds, challenges = FOC.check(
            state,
            model,
            PAPER,
            m,
            [sorted(PAPER.pages)],
            comments,
            "lead",
            None,
            {},
            {},
        )
    checks = _requests(model, FOC.STEP_CHECK)
    shown = [_comment_ids(a["prompt"]) for a in checks]
    assert (
        shown[0] == ["W001", "W003"]
        and shown[-1] == ["W002"]
        and all(not x for x in shown[1:-1])
    )
    assert sorted(ch["id"] for ch in challenges) == [
        "W001",
        "W002",
        "W003",
    ]  # each once; W999 (not shown) never


def test_on_the_lane_duplicate_challenges_are_one_and_a_long_resolution_is_asked_in_batches():
    chs = [
        {"id": f"W{n:03d}", "action": "remove", "merge_with": ""} for n in range(1, 71)
    ]
    rebase = {"id": "W001", "action": "fix basis", "merge_with": "", "by_code": True}
    asked = []

    def resolve_one(
        state, mdl, paper, m, comments, part, lead, cancelled, observe=True
    ):
        asked.append((len(part), observe))
        return {
            n: {"decision": "accept", "id": ch["id"]} for n, ch in enumerate(part, 1)
        }

    with host_model.host_run():
        once = FG.dedupe([*chs, *chs[:5], rebase, rebase])
        got = FG.resolve(resolve_one, None, None, None, None, [], once, "lead", None)
    assert (
        len(once) == 72 and once[:70] == chs
    )  # 70 + the two re-base requests of code, kept
    assert asked == [(30, True), (30, False), (12, False)]
    assert sorted(got) == list(range(1, 73)) and all(
        got[n]["id"] == once[n - 1]["id"] for n in got
    )
    asked.clear()
    assert FG.resolve(
        resolve_one, None, None, None, None, [], chs, "lead", None
    ) and asked == [(70, True)]  # off the lane: one


def test_a_failed_writer_group_on_the_lane_is_said_and_the_run_goes_on():
    m, calls = _m(), []
    model, state = _Model(fail={FOC.STEP_WRITE: {2}}), _State()
    with faults.recording(calls), host_model.host_run():
        FOC.write(state, model, PAPER, m, [sorted(PAPER.pages)], "lead")
    writes = _requests(model, FOC.STEP_WRITE)
    assert not state.stop_reason and [
        i for a in writes for i in _shown_ids(a["prompt"])
    ] == list(m["items"])
    assert any(
        c.step == FOC.STEP_WRITE and "group 2" in c.code
        for c in calls
        if hasattr(c, "code")
    )


def _many(_n: int) -> list[dict]:
    return [
        _cmt(k, "") | {"finding": "invented longer finding " * 40} for k in range(6)
    ]


def test_the_room_counts_what_earlier_requests_added(monkeypatch):
    """Each request's room is measured just before it is asked: the findings the earlier requests wrote count."""
    monkeypatch.setattr(FG, "RULES_FLOOR", 1_000)
    m = _m()
    model, state = _Model(writer=_many), _State()
    with host_model.host_run():
        FOC.write(state, model, PAPER, m, [sorted(PAPER.pages)], "lead")
    writes = _requests(model, FOC.STEP_WRITE)
    assert len(writes) >= 5
    for a in writes:
        earlier = a["prompt"].split("FINDINGS ALREADY WRITTEN", 1)[1].split("Write ONLY", 1)[0] if "FINDINGS ALREADY" in a["prompt"] else ""  # fmt: skip
        rules = sum(FG.item_chars(m, i) for i in _shown_ids(a["prompt"]))
        assert rules <= FG.REQUEST_CHARS - FG.TASK_ROOM - len(a["cached"]) - len(earlier) + 400  # fmt: skip
    assert len(_shown_ids(writes[-1]["prompt"])) < len(
        _shown_ids(writes[0]["prompt"])
    )  # later groups smaller: findings grew
    assert [i for a in writes for i in _shown_ids(a["prompt"])] == list(m["items"])


def test_the_comments_of_a_failed_checker_group_say_they_were_not_checked():
    m = _m()
    comments = [
        FOC.comment_of(_cmt(1, "C001"), "W001"),
        FOC.comment_of(_cmt(2, "C560"), "W002"),
    ]
    model, state = _Model(fail={FOC.STEP_CHECK: {1}}), _State()
    with host_model.host_run():
        FOC.check(
            state,
            model,
            PAPER,
            m,
            [sorted(PAPER.pages)],
            comments,
            "lead",
            None,
            {},
            {},
        )
    assert any(
        FOC.NOT_CHECKED in n for n in comments[0]["notes"]
    )  # its group failed: said on the sheet
    assert (
        not any(FOC.NOT_CHECKED in n for n in comments[1]["notes"])
        and not state.stop_reason
    )  # checked by its own group


@pytest.fixture
def bar_on(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "aim_comment_bar_enabled", True, raising=False)
    monkeypatch.setattr(settings, "aim_ai_bar_check_enabled", True, raising=False)


def _observations(n: int) -> list[dict]:
    """`n` writer observations spread over the checklist (every fifth cites no item)."""
    got = []
    for k in range(1, n + 1):
        rule = "" if k % 5 == 0 else f"C{(k * 37) % 600 + 1:03d}"
        got.append(FOC.comment_of(_cmt(k, rule) | {"bar": "editorial"}, f"W{k:03d}"))
    return got


def _check_obs(m, comments, model):
    state = _State()
    with host_model.host_run():
        FOC.check(
            state,
            model,
            PAPER,
            m,
            [sorted(PAPER.pages)],
            comments,
            "lead",
            None,
            {},
            {},
        )
    groups = [
        a for a in _requests(model, FOC.STEP_CHECK) if OBS_MARK not in a["prompt"]
    ]
    return groups, _obs_requests(model)


def test_with_the_bar_on_the_observations_are_asked_in_their_own_step_each_once_with_its_comment(
    bar_on,
):
    from app.aim_review import comment_bar as CB

    m, comments = _m(600), _observations(70)
    assert CB.check_on() and len(CB.held_of(comments, "W")) == 70
    groups, obs = _check_obs(m, comments, _Model())
    assert len(groups) >= 4 and all(
        not _obs_ids(a["prompt"]) for a in groups
    )  # no group asks an observation
    asked = []
    for a in obs:
        ids = _obs_ids(a["prompt"])
        assert len(ids) <= FG.OBS_MOST and ids == _comment_ids(
            a["prompt"]
        )  # each shown with its own comment
        assert len(a["cached"]) + len(a["prompt"]) <= FG.REQUEST_CHARS
        asked += ids
    assert (
        sorted(asked) == sorted(c["id"] for c in comments) and len(obs) == 3
    )  # each once, 70 in batches of 30
    assert all(c.get("obs_answer", {}).get("answer") == "keep" for c in comments)


def test_an_observation_on_items_of_two_groups_is_answered_though_one_group_failed(
    bar_on,
):
    m = _m(600)
    obs = FOC.comment_of(_cmt(1, "C001, C560") | {"bar": "editorial"}, "W001")
    _groups, asked = _check_obs(m, [obs], _Model(fail={FOC.STEP_CHECK: {1}}))
    assert (
        len(asked) == 1
        and obs.get("obs_answer", {}).get("answer") == "keep"
        and not obs.get("obs_failed")
    )


def test_a_failed_observation_batch_keeps_exactly_its_observations_held_and_listed(
    bar_on,
):
    from app.aim_review import comment_bar as CB

    m, comments = _m(600), _observations(70)
    model = _Model()
    model.fail_obs = {2}
    _groups, obs = _check_obs(m, comments, model)
    lost = set(_obs_ids(obs[1]["prompt"]))
    assert lost and {c["id"] for c in comments if c.get("obs_failed")} == lost
    assert all(
        c.get("obs_answer", {}).get("answer") == "keep"
        for c in comments
        if c["id"] not in lost
    )
    assert all(
        CB.route(c) == "failed" for c in comments if c["id"] in lost
    )  # stays held, listed


def test_with_the_bar_on_a_comment_checked_by_another_group_is_not_noted_and_a_lost_one_is_noted_once(
    bar_on,
):
    m = _m(600)
    both = FOC.comment_of(
        _cmt(1, "C001, C560"), "W001"
    )  # shown to the first group and the last
    only = FOC.comment_of(_cmt(2, "C002"), "W002")  # shown to the first group only
    model, state = _Model(fail={FOC.STEP_CHECK: {1}}), _State()
    with host_model.host_run():
        FOC.check(
            state,
            model,
            PAPER,
            m,
            [sorted(PAPER.pages)],
            [both, only],
            "lead",
            None,
            {},
            {},
        )
    assert not any(FOC.NOT_CHECKED in n for n in both["notes"])
    assert sum(FOC.NOT_CHECKED in n for n in only["notes"]) == 1


def test_a_batch_decision_numbered_past_its_batch_is_dropped_and_the_basis_keeps_challenges_apart():
    chs = [
        {
            "id": f"W{n:03d}",
            "action": "fix basis",
            "merge_with": "",
            "basis": {"rule": "C001"},
        }
        for n in range(1, 41)
    ]

    def resolve_one(
        state, mdl, paper, m, comments, part, lead, cancelled, observe=True
    ):
        return {
            n: {"decision": "accept"} for n in range(1, len(part) + 5)
        }  # four numbers past the batch

    with host_model.host_run():
        got = FG.resolve(resolve_one, None, None, None, None, [], chs, "lead", None)
        two = FG.dedupe([chs[0], {**chs[0], "basis": {"rule": "C002"}}, chs[0]])
    assert sorted(got) == list(range(1, 41))
    assert [c["basis"]["rule"] for c in two] == ["C001", "C002"]
