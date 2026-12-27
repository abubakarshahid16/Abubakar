"""Between two readings of a TQ / CFC reply the clause decides (`technical_query_chooser`, 27 Dec 2026). Invented papers; no model.

  T1 the fresh session is not told which answer the letter uses;
  T2 another pick goes back also when it asks less, and the letter that asks less is said and holds;
  T3 a pick without its words on the page, an open one and a point about safety hold; the letter's own answer closes the point;
  T4 no pick at all, an engineer's remark, or the switch off, is the way before."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json
import re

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


def put(task):
    """The questions as one session sees them, its answers in the order of its own task."""
    out = []
    for line in task.split("THE QUESTIONS TO DECIDE:")[1].splitlines():
        if m := re.match(r"(K\d+): ", line):
            out.append({"id": m[1], "question": line, "options": []})
        elif m := re.match(r"  [A-Z]: (.*)", line):
            out[-1]["options"].append({"says": m[1]})
    return out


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
            text = "nothing" if says is None else json.dumps([pick(says, c, **other) for c in put(task)])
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
    assert any("It asks less" in x and "A fresh AI reader read the page so" in x for x in notes_of(made)) and not any("is not used" in x for x in notes_of(made))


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
    assert len([c for c in asked if c["points"]]) == 2 and any("gas detector" in x for x in out["hold"])
    assert [c["theirs"]["says"] for c in out["changed"]] == ["a gas detector with an alarm at the skid"] and any("Decided: Plan 11" in x and C.LESS_SAFE in x for x in out["hold"])


@pytest.mark.parametrize("one, two", [("a clearance of 3 m from the grade", "a clearance of 2 m from the grade"), ("a vent is required on the skid", "a vent is not required on the skid"),
                                      ("the valve on the inlet line shall fail closed on loss of air", "the valve on the inlet line shall fail open on loss of air")])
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
    assert not C.followed(out["changed"], single) and C.after(out, single)[0] and not C.after(out, double)[0] and C.after(out, double)[1]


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


CLEARANCE = [{"says": "a clearance of 3 m", "asks": "more"}, {"says": "a clearance of 2 m", "asks": "less"}]


def test_t3_something_left_out_is_no_other_answer_and_goes_its_way(library, on):
    ladder = point(effect="incomplete", asks="more", better="add a ladder on the north side", decision="D1")
    seen, _made = play(library, [full(choice(readings=READINGS))] * 2, [ladder], "Plan 53B")
    assert "add a ladder" in [s for s in seen if s["step"] == "tq-direct"][1]["task"].split("THE POINTS:")[1]
    asked = C.choices([choice(readings=READINGS)], C.R.objections(json.dumps([ladder]), lambda *a: True)[0])
    assert "ladder" not in json.dumps(asked)


def test_t3_a_side_point_settles_no_reading_of_the_letter():
    decisions = [choice(readings=CLEARANCE, used=2)]
    raw = [point(decision="D1", effect="wrong", better="paint it red"), point(decision="D1", effect="wrong", better="paint it blue")]
    points = C.R.objections(json.dumps(raw), lambda *a: True)[0]
    asked = C.choices(decisions, points)
    side = [pick("clearance of 2 m", c) for c in asked if c["points"]]
    assert len(side) == 2 and C.settled(asked, C.picked(json.dumps(side), asked, lambda *a: True), points, ["", ""])["decided"] == set()


@pytest.mark.parametrize("now", ["a clearance of 4 m", "a clearance of 1 m", "a clearance"])
def test_t2_a_third_value_in_the_second_letter_is_said_with_its_own_words(now):
    _points, _asked, out = rounds([choice(readings=CLEARANCE)], [], ["2 m"])
    second = [choice(readings=[*CLEARANCE, {"says": now, "asks": "less"}], used=3)]
    assert not C.followed(out["changed"], second) and C.after(out, second)[0] and now in C.R.changes([choice(readings=CLEARANCE)], second, {})["d1"]


def test_t2_an_easier_answer_nobody_decided_is_used_and_said_but_never_on_safety(library, on, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_chooser_enabled", False)
    side = point(decision="D2", effect="wrong", question="Which paint?", better="two coats")
    for asked, used in (("yes", True), ("hazard", False)):
        _seen, made = play(library, [full(choice(asked=asked)), full(choice(asked=asked, used=2), evaluation="Plan 11 is accepted [S1].")], [side])
        assert ("Plan 11 is accepted" in made["result"]["answer"]) is used
        assert any(("answers this question otherwise" if used else "is not used") in x for x in notes_of(made))


def test_t1_a_decision_nobody_asked_is_no_question():
    assert C.choices([choice(asked="no")], C.R.objections(json.dumps([point(decision="D1")]), lambda *a: True)[0]) == []


def test_t5_an_answer_a_page_confirmed_is_kept_and_said_when_the_second_letter_turns_it(library, on):
    pit = choice(id="D2", question="How many pits?", readings=[{"says": "one pit for the pumps", "asks": "less"}, {"says": "two pits for the pumps", "asks": "more"}])
    before = [choice(readings=READINGS), pit]
    raw = [LESS]

    def run(system, task, reader, *, step, **kw):
        reader.call("read_pages", {"document_id": "spec", "first_page": 1})
        text = json.dumps(raw)
        if step == "tq-direct":
            tasks.append(task)
            text = letters.pop(0)
        elif step == C.STEP:
            text = json.dumps([pick("one pit" if "pits" in c["question"] else "Plan 11", c) for c in put(task)])
        return claude_session.Answer(text=text, ended=claude_session.FINISHED, model="m", seconds=10.0)

    for used, held in ((2, True), (1, False)):
        tasks, letters = [], [full(*before), full(choice(readings=READINGS, used=2), {**pit, "used": used})]
        made = draft(*library, run)
        text = made["result"]["answer"]
        assert "- How many pits?: one pit for the pumps" in tasks[1] and any("had read the page as the first letter did" in x for x in notes_of(made)) is held
        assert ("came to the same one. Question: How many pits" in text) is not held


@pytest.mark.parametrize("one, two", [("a flame detector with an alarm", "a flame detector without an alarm"), ("a design of -20 C", "a design of 20 C"), ("a gap > 3 m", "a gap < 3 m"),
                                      ("the valve upstream of the strainer", "the strainer upstream of the valve")])  # fmt: skip
def test_t2_a_near_miss_is_not_the_picked_answer(one, two):
    readings = [{"says": one, "asks": "less"}, {"says": "none at all", "asks": "more"}]
    _points, _asked, out = rounds([choice(readings=readings, used=2)], [], [one])
    second = [choice(readings=[*readings, {"says": two, "asks": "less"}], used=3)]
    assert out["changed"] and not C.followed(out["changed"], second) and C.after(out, second)[0] and two in C.R.changes([choice(readings=readings, used=2)], second, {})["d1"]
    assert len(C.choices([choice(readings=[{"says": one, "asks": "more"}, {"says": two, "asks": "less"}])], [])) == 1


DETECTOR = [{"says": "one gas detector", "asks": "more"}, {"says": "no detector", "asks": "less"}]


def test_t6_a_safer_second_letter_is_used_and_a_new_easier_one_is_not():
    before, stays = [choice(asked="hazard", readings=DETECTOR)], C.R.first_stays
    three = {"says": "three detectors with voting and a trip", "asks": "more"}
    assert not stays(before, [choice(asked="hazard", readings=[three])], [])
    assert stays(before, [choice(asked="hazard", readings=[{"says": "a fence only", "asks": "less"}])], [])
    assert stays(before, None, []) and not stays([choice()], None, [])
    assert stays(before, [choice(asked="hazard", readings=DETECTOR, used=2)], []) and stays([choice()], [choice(asked="hazard", used=2)], [])


def test_t6_every_question_answered_otherwise_is_named():
    wall = choice(id="D2", question="Which wall?", asked="hazard", readings=[{"says": "a blast wall of 4 bar", "asks": "more"}])
    lines = C.R.changes([choice(), wall], [choice(used=2), {**wall, "readings": [{"says": "a fence only", "asks": "more"}]}], {})
    assert C.R.LESS in lines["d1"] and "a fence only" in lines["d2"] and C.R.SAFETY in lines["d2"]
    assert C.R.changes([choice()], [choice()], {}) == {} and C.R.changes([choice()], None, {}) == {"": C.R.NOT_COMPARED}


def test_t6_what_changes_is_not_kept_beside_it():
    three = [{"says": "Plan 54", "asks": "more"}, *READINGS[:1], READINGS[1]]
    raw = [point(asks="less", effect="asks too much", better=x, decision="D1", quote=QUOTE) for x in ("Plan 11 for clean service", "Plan 54")]
    points = C.R.objections(json.dumps(raw), lambda *a: True)[0]
    asked = C.choices([choice(readings=three, used=2)], points)
    picks = [pick("Plan 11" if n == 0 else "Plan 53B", c) for n, c in enumerate(asked) if n < 2 and any("Plan 11" in o["says"] for o in c["options"])]
    out = C.settled(asked, C.picked(json.dumps(picks), asked, lambda *a: True), points, ["", ""])
    assert not (out["changed"] and out["kept"])


def test_t6_a_sentence_turned_round_is_a_lost_one():
    from app import technical_query_direct as D

    letter = "Company evaluation\n{0}\n\nResolution / instruction\nSubmit the data sheet.\n\nSources\n[]"
    first = letter.format("COMPANY does not accept a bypass of the high level trip during start-up.")
    assert D._gone(first, letter.format("COMPANY does accept a bypass of the high level trip during start-up [S1]."))
    assert not D._gone(first, letter.format("COMPANY does not accept a bypass of the high level trip during start-up [S1]."))
    assert D._unsourced(letter.format("COMPANY accepts Plan 53B. See [S1].")) == []


def test_t7_a_question_only_the_second_letter_decides_is_named():
    trip = choice(id="D9", question="May the trip be bypassed?", asked="hazard", readings=[{"says": "it may be bypassed during start-up", "asks": "less"}])
    note = C.R.changes([choice()], [choice(), trip], {})["new 1"]
    assert "may be bypassed" in note and C.R.SAFETY in note and C.R.LESS in note
    lines = list(C.R.changes([choice(readings=[{"says": "x", "asks": "same"}])], [choice(readings=[{"says": "y", "asks": "same"}]), trip], {}).values())
    assert "bypassed" in lines[0]


def test_t7_ids_numbered_anew_mix_no_two_questions():
    paint, gas = choice(id="D1", question="Which paint?", readings=[{"says": "two coats", "asks": "same"}]), choice(id="D2", question="Is gas detected?", readings=DETECTOR)
    assert C.R.changes([paint, gas], [{**gas, "id": "D1"}], {}) == {}
    long = "a skid " * 80
    assert not C.R.same_words(long + "with a detector", long + "without a detector")


def test_t7_a_question_that_changes_leaves_no_note_that_it_stands():
    kept = {"decision": "d1", "line": "the same one", "theirs": {"says": "Plan 53B"}}
    out = C._in_step({"changed": [{"decision": "d1", "line": "changed", "theirs": {"says": "Plan 11"}}], "back": [("d1", "x")], "kept": [kept], "hold": ["the same one", "z"], "beside": ["the same one"], "decided": {"d1"}})
    assert out["hold"] == ["z"] and not out["beside"] and not out["kept"] and out["back"] == ["x"]


def test_t7_a_source_added_to_a_sentence_loses_nothing():
    from app import technical_query_direct as D

    letter = "Company evaluation\n{0}\n\nResolution / instruction\nSubmit the data sheet.\n\nSources\n[]"
    assert not D._gone(letter.format("COMPANY does not accept Plan 11 for this pump."), letter.format("COMPANY does not accept Plan 11 for this pump under clause 7.2 [S1]."))
    assert D._gone(letter.format("COMPANY accepts a gap of 50 mm."), letter.format("COMPANY accepts a gap of 40 mm, instead of 50 mm."))


def test_t8_an_order_with_a_page_never_leaves_without_a_word():
    from app import technical_query_direct as D

    letter = "Company evaluation\nThe pit is accepted [S1].\n\nResolution / instruction\n{0}\n\nSources\n[]"
    first = letter.format("Submit the data sheet [S1]. Line the pond with a double membrane and a leak detection layer [S2].")
    (note,) = D._gone(first, letter.format("Submit the data sheet [S1]."))
    assert note.startswith(C.R.LEFT) and "membrane" in note
    assert not D._gone(first, letter.format("Submit the data sheet [S1]. The pond is lined with a double membrane, with a leak detection layer between [S2]."))


def test_t8_two_decisions_in_the_same_words_stay_two():
    one = choice(id="D1", question="Is the deviation accepted?", asked="hazard", readings=[{"says": "a trip", "asks": "more"}, {"says": "a fence only", "asks": "less"}])
    two = {**one, "id": "D2"}
    turned = [one, {**two, "used": 2}]
    assert C.R.first_stays([one, two], turned, []) and list(C.R.changes([one, two], turned, {})) == ["d2"]
    other = {**two, "readings": [{"says": "no", "asks": "same"}]}
    assert C.R.changes([one, other], [one, other], {}) == {}


def test_t8_a_long_answer_is_followed_and_an_open_question_is_said():
    long = "a skid with every seal of its own " * 20
    assert C.followed([{"decision": "d1", "theirs": {"says": C.R._plain(long)}}], [choice(readings=[{"says": long, "asks": "more"}])]) == {"d1"}
    asked = C.choices([choice(readings=READINGS)], [])
    assert C.settled(asked, C.picked('[{"id": "K1", "pick": "open", "why": "the edition is not held"}]', asked, lambda *a: True), [], [])["beside"]


def test_t9_what_gives_way_needs_two_sessions_and_never_on_safety(library, on):
    turned = [full(choice(readings=READINGS)), full(choice(readings=READINGS, used=2))]

    def session(says):
        says = list(says)

        def run(system, task, reader, *, step, **kw):
            seen.append((step, task))
            reader.call("read_pages", {"document_id": "spec", "first_page": 1})
            text = json.dumps([LESS]) if step == C.R.STEP else letters.pop(0) if step == "tq-direct" else json.dumps([pick(says.pop(0), c) for c in put(task)])
            return claude_session.Answer(text=text, ended=claude_session.FINISHED, model="m", seconds=10.0)

        return run

    for says, letters_used in ((["Plan 11", "Plan 11"], 2), (["Plan 11", "Plan 53B"], 1), (["Plan 53B"], 1)):
        seen, letters = [], list(turned)
        made = draft(*library, session(says))
        given = [task for step, task in seen if step == C.STEP]
        assert len(given) == len(says) and len([s for s, _t in seen if s == "tq-direct"]) == letters_used
        assert any(C.SPLIT in x for x in notes_of(made)) is (says == ["Plan 11", "Plan 53B"])
    seen, letters = [], [full(choice(readings=READINGS, asked="hazard")), turned[1]]
    made = draft(*library, session(["Plan 11", "Plan 11"]))
    assert len(letters) == 1 and any("was not sent to the writer" in x for x in notes_of(made))


def test_t9_a_letter_that_already_asks_less_is_confirmed_by_two():
    asked = C.choices([choice(readings=READINGS, used=2)], [])
    picks = C.picked(json.dumps([pick("Plan 11", asked[0])]), asked, lambda *a: True)
    (again,) = C.giving_way(asked, picks)
    assert [o["says"] for o in again["options"]] == [o["says"] for o in asked[0]["options"]][::-1]
    same = C.picked(json.dumps([pick("Plan 11", again)]), [again], lambda *a: True)
    assert C.agreed(picks, [again], same) == picks and C.agreed(picks, [again], {})["K1"]["option"] is None
    assert C.settled(asked, C.agreed(picks, [again], {}), [], [])["hold"]


def test_t9_an_id_given_to_another_question_is_not_followed():
    drain = choice(id="D1", question="Is a drain needed at the skid?", readings=[{"says": "It is required", "asks": "more"}])
    assert not C.followed([{"decision": "d1", "question": "Which way does the tank breathe?", "theirs": {"says": "It is required"}}], [drain])


def test_t10_an_easier_answer_never_wins_beside_an_unsafe_point():
    for named in ("D1", ""):
        raw = [point(better="a gas detector within the clearance", decision=named, effect="unsafe"), {**LESS, "better": "a clearance of 2 m"}]
        points = C.R.objections(json.dumps(raw), lambda *a: True)[0]
        asked = C.choices([choice(readings=CLEARANCE)], points)
        picks = C.picked(json.dumps([pick("2 m", c) for c in asked if any("2 m" in o["says"] for o in c["options"])]), asked, lambda *a: True)
        out = C.settled(asked, picks, points, ["the unsafe point", "the other point"])
        assert not out["changed"] and not out["back"] and "d1" not in out["decided"] and any(C.LESS_SAFE in x for x in out["hold"])


def test_t10_two_answers_for_one_decision_go_nowhere():
    raw = [{**LESS, "effect": "wrong", "asks": "more", "better": x} for x in ("a clearance of 4 m", "a clearance of 5 m")]
    _points, _asked, out = rounds([choice(readings=CLEARANCE)], raw, ["4 m", "5 m", "2 m"])
    assert not [c for c in out["changed"] if c["decision"]] and not out["back"] and len(out["hold"]) >= 2 and "d1" not in out["decided"]


@pytest.mark.parametrize("before, now, holds", [("two coats of paint", "a second coat of paint", False), ("the valve fails open", "the valve fails closed", True), ("a gap of 3 m", "a gap of 4 m", True),
                                                ("the bypass is accepted", "the bypass is not accepted", True), ("a drip pan that is accepted", "COMPANY accepts a drip pan", False)])  # fmt: skip
def test_t11_other_words_alone_are_an_ordinary_note(before, now, holds):
    first, second = ([choice(asked="yes", readings=[{"says": x, "asks": "same"}])] for x in (before, now))
    (note,) = C.R.changes(first, second, {}).values()
    assert C.R.weighs(note) is holds


def test_t11_cost_and_what_cannot_be_compared_always_hold(library, on):
    cost = choice(id="D4", question="Who bears the cost?", asked="yes", readings=[{"says": "COMPANY bears it", "asks": "same"}])
    paint = choice(id="D5", question="Which paint?", asked="yes", readings=[{"says": "grey", "asks": "same"}])
    one, two = C.R.changes([choice()], [choice(), paint, cost], {}).values()
    assert C.R.COST in one and C.R.weighs(one) and not C.R.weighs(two) and C.R.weighs(C.R.NOT_COMPARED)
    _seen, made = play(library, [full(choice(readings=READINGS)), full(choice(readings=READINGS), paint, cost)], [point(decision="D1")])
    text = made["result"]["answer"]
    assert any("bears the cost" in x and "Decide this first" in x for x in text.splitlines()) and any("Which paint" in x and "Decide this first" not in x for x in text.splitlines())


def test_t11_an_easier_answer_is_never_put_to_rest():
    asked = C.choices([choice(readings=READINGS, used=2)], points := C.R.objections(json.dumps([point(better="Plan 53B with a pressurised barrier", decision="D1", effect="wrong")]), lambda *a: True)[0])
    out = C.settled(asked, C.picked(json.dumps([pick("Plan 11", c) for c in asked]), asked, lambda *a: True), points, ["the point"])
    assert any(C.STRICTER in x for x in out["hold"]) and "the point" in out["hold"] and not out["beside"]


def test_t12_one_point_is_one_line_and_says_what_is_not_in_the_letter(library, on, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_chooser_enabled", False)
    raw = point(decision="D1", effect="unsafe", better="a wall for 2 psig on three sides")
    for says, missing in (("a wall for 2 psig on three sides", False), ("a wall", True)):
        after = choice(asked="hazard", readings=[*choice()["readings"], {"says": says, "asks": "more"}], used=3)
        _seen, made = play(library, [full(choice(asked="hazard")), full(after, evaluation=f"COMPANY requires {says} [S1].")], [raw])
        lines = [x for x in notes_of(made) if "may be unsafe" in x]
        assert len(lines) == 1 and C.R.NOW.strip() in lines[0] and (f"{C.R.NOT_THERE}: 2" in lines[0]) is missing
        assert not any("answers this question otherwise" in x for x in notes_of(made))


def test_t12_not_there_reads_whole_figures_and_words():
    unsafe = {"effect": "unsafe", "better": "a gap of 2 m"}
    assert C.R.not_there(unsafe, "a gap of 12 m and 2.5 bar") and not C.R.not_there(unsafe, "a gap of 2 m.") and not C.R.not_there({**unsafe, "effect": "wrong"}, "")
    vent = {"effect": "unsafe", "better": "route the vent to a safe place"}
    assert C.R.not_there(vent, "The seal is double.") and not C.R.not_there(vent, "CONTRACTOR shall route the vent to a safe place outside.")
