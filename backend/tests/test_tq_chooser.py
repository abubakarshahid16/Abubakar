"""Between two readings of a TQ / CFC reply the clause decides (`technical_query_chooser`, 27 Dec 2026). Invented papers; no model.

  T1 the fresh session is not told which answer the letter uses;
  T2 another pick goes back also when it asks less, and the letter that asks less is said and holds;
  T3 a pick without its words on the page, an open one and a point about safety hold; the letter's own answer closes the point;
  T4 no pick at all, an engineer's remark, or the switch off, is the way before."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json

import pytest

from app import claude_session
from app import technical_query_chooser as C
from app.config import settings
from tests.test_tq_direct import draft
from tests.test_tq_g_feature_off import storage  # noqa: F401
from tests.test_tq_second_reader import QUOTE, choice, full, notes_of, point
from tests.test_wp009_tq_agent import library  # noqa: F401

READINGS = [{"says": "Plan 53B with a pressurised barrier", "asks": "more"}, {"says": "Plan 11 for clean service", "asks": "less"}]


def pick(says, asked, **other):
    """The pick of the answer that says this, as the session would give it."""
    at = next(n for n, o in enumerate(asked["options"]) if says in o["says"])
    return {"id": asked["id"], "pick": chr(65 + at), "why": "the clause names it", "document_id": "spec", "page": 1, "quote": QUOTE, **other}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "technical_query_second_reader_enabled", True)
    monkeypatch.setattr(settings, "technical_query_chooser_enabled", True)


def play(library, letters, points, says=None, **other):
    seen, letters = [], list(letters)

    def run(system, task, reader, *, step, **kw):
        seen.append({"step": step, "task": task})
        text = json.dumps(points)
        if step == "tq-direct":
            text = letters.pop(0)
        elif step == C.STEP:
            asked = C.choices([choice(readings=READINGS)], C.R.objections(json.dumps(points), lambda *a: True)[0])
            text = "nothing" if says is None else json.dumps([pick(says, c, **other) for c in asked])
        reader.call("read_pages", {"document_id": "spec", "first_page": 1})
        return claude_session.Answer(text=text, ended=claude_session.FINISHED, model="m", seconds=10.0)

    made = draft(*library, run)
    return seen, made


LESS = point(asks="less", effect="asks too much", better="Plan 11 for clean service", decision="D1", quote=QUOTE)


def test_t1_the_session_is_not_told_which_answer_the_letter_uses(library, on):
    seen, _made = play(library, [full(choice(readings=READINGS))], [LESS], "Plan 53B")
    given = next(s for s in seen if s["step"] == C.STEP)["task"].split("THE QUESTIONS TO DECIDE:")[1]
    assert "Plan 11 for clean service" in given and "Plan 53B with" in given and not any(w in given.lower() for w in ("letter", "used", "asks", "second reader", "more", "less"))
    assert len([s for s in seen if s["step"] == "tq-direct"]) == 1  # the letter's own answer: nothing goes back


def test_t2_a_pick_that_asks_less_goes_back_and_is_said(library, on):
    seen, made = play(library, [full(choice(readings=READINGS)), full(choice(readings=READINGS, used=2))], [LESS], "Plan 11")
    again = [s for s in seen if s["step"] == "tq-direct"][1]["task"]
    assert "Decided: Plan 11 for clean service" in again and C.FOLLOW in again
    assert any("now asks less" in x for x in notes_of(made)) and not any("is not used" in x for x in notes_of(made))


def test_t2_a_decided_point_the_second_letter_ignores_holds(library, on):
    _seen, made = play(library, [full(choice(readings=READINGS))] * 2, [LESS], "Plan 11")
    assert any("Decided: Plan 11" in x for x in notes_of(made))


def test_t2_an_easier_reading_nobody_decided_is_still_not_used(library, on):
    other = choice(id="D2", question="Which seal?", readings=[{"says": "a double seal", "asks": "more"}, {"says": "one seal", "asks": "less"}])
    decisions, points = [choice(readings=READINGS), other], C.R.objections(json.dumps([LESS]), lambda *a: True)[0]
    eased = [choice(readings=READINGS, used=2), {**other, "used": 2}]
    assert C.R.eased(decisions, eased, points, frozenset({"d1"})) is True and C.R.eased(decisions, [eased[0], other], points, frozenset({"d1"})) is False


@pytest.mark.parametrize("other", [{"pick": "open"}, {"pick": "Open", "quote": None}])
def test_t3_what_no_page_settles_holds_and_does_not_go_back(library, on, other):
    seen, made = play(library, [full(choice(readings=READINGS))], [LESS], "Plan 11", **other)
    assert len([s for s in seen if s["step"] == "tq-direct"]) == 1 and any("no page settles this question" in x for x in notes_of(made))


@pytest.mark.parametrize("other", [{"quote": "words that stand on no page of it"}, {"pick": "Z"}, {"page": "one"}, {"pick": None}, {"id": "Q9"}])
def test_t3_a_pick_code_cannot_prove_leaves_the_point_on_its_way(library, on, other):
    seen, _made = play(library, [full(choice(readings=READINGS))] * 2, [point(decision="D1")], "Plan 11", **other)
    assert len([s for s in seen if s["step"] == "tq-direct"]) == 2 and "Decided:" not in [s for s in seen if s["step"] == "tq-direct"][1]["task"]


def rounds(decisions, raw, says):
    """What comes out when the pick of each question is the answer that says one of these."""
    points = C.R.objections(json.dumps(raw), lambda *a: True)[0]
    asked = C.choices(decisions, points)
    picks = C.picked(json.dumps([pick(next(w for w in says if any(w in o["says"] for o in c["options"])), c) for c in asked]), asked, lambda *a: True)
    return points, asked, C.settled(asked, picks, points, [C.R.said(o) for o in points])


def test_t3_each_point_on_one_decision_is_a_question_and_a_safety_point_never_vanishes():
    gas = point(better="a gas detector with an alarm at the skid", decision="D1")
    _points, asked, out = rounds([choice(readings=READINGS)], [gas, LESS], ["Plan 11", "gas detector"])
    assert len([c for c in asked if c["points"]]) == 2 and any("gas detector" in x for x in out["hold"]) and len(out["back"]) >= 2


@pytest.mark.parametrize("one, two", [("a clearance of 3 m from the grade", "a clearance of 2 m from the grade"), ("a vent is required on the skid", "a vent is not required on the skid")])
def test_t1_answers_that_differ_in_a_figure_or_a_not_stay_two(one, two):
    asked = C.choices([choice(readings=[{"says": one, "asks": "more"}, {"says": two, "asks": "less"}], used=2)], [])
    assert len(asked) == 1 and len(asked[0]["options"]) == 2 and asked[0]["less"]


def test_t1_a_question_that_speaks_of_the_letter_is_not_put():
    points = C.R.objections(json.dumps([point(letter="the letter accepts Plan 11", decision="")]), lambda *a: True)[0]
    assert C.choices([], points) == []
    assert C.choices([choice(readings=READINGS)], C.R.objections(json.dumps([point(about="beside", effect="incomplete", decision="D1", better="another paint")]), lambda *a: True)[0])[0]["points"] == []


def test_t3_an_easier_reading_beyond_the_questions_put_is_still_said(library, on):
    many = [choice(id=f"D{n}", question=f"Which plan for pump {n}?", used=2) for n in range(12)]
    run_points = C.R.objections("[]", lambda *a: True)[0]
    asked = C.choices(many, run_points)
    put = {c["decision"] for c in asked}
    from app import technical_query_direct as D

    assert len(asked) == C.MOST and len(D._undecided(C.R.faults(many), many, put)) == 2


def test_t2_only_the_picked_answer_may_ask_less():
    three = [{"says": "a double seal with a nitrogen quench", "asks": "more"}, {"says": "Plan 53B", "asks": "same"}, {"says": "a single seal without a nitrogen quench", "asks": "less"}]
    before = [choice(readings=three, used=2)]
    _points, _asked, out = rounds(before, [], ["double seal"])
    single, double = [choice(readings=three, used=3)], [choice(readings=three, used=1)]
    assert C.may_ask_less(out["changed"], single) == frozenset() and C.after(out["changed"], single) and not C.after(out["changed"], double)


def test_t3_a_point_about_safety_holds_also_when_the_letter_stands():
    asked = C.choices([choice(readings=READINGS)], points := C.R.objections(json.dumps([{**LESS, "effect": "unsafe"}]), lambda *a: True)[0])
    out = C.settled(asked, C.picked(json.dumps([pick("Plan 53B", asked[0])]), asked, lambda *a: True), points, ["the safety point"])
    assert "the safety point" in out["hold"] and not out["back"] and not out["beside"]


def test_t3_a_reading_that_gives_something_away_is_said_when_no_clause_settles_it():
    asked = C.choices([choice(readings=READINGS, used=2)], [])
    assert C.settled(asked, C.picked('[{"id": "K1", "pick": "open", "why": "no page"}]', asked, lambda *a: True), [], [])["hold"]
    asked = C.choices([choice(readings=READINGS)], [])
    assert not C.settled(asked, C.picked('[{"id": "K1", "pick": "open"}]', asked, lambda *a: True), [], [])["hold"]


def test_t4_no_pick_is_the_way_before(library, on, monkeypatch):
    more = point(decision="D1")
    _seen, one = play(library, [full(choice(readings=READINGS)), full(choice(readings=READINGS))], [more])
    monkeypatch.setattr(settings, "technical_query_chooser_enabled", False)
    seen, two = play(library, [full(choice(readings=READINGS)), full(choice(readings=READINGS))], [more])
    assert notes_of(one) == notes_of(two) and C.STEP not in [s["step"] for s in seen]
