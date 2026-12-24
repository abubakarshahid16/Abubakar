"""Decided first, then written (`technical_query_decide`). Invented words only."""

from __future__ import annotations

import json

import pytest

from app import answer as A
from app import chat_model
from app import claude_host as H
from app import technical_query_auto as T
from app import technical_query_cost as K
from app import technical_query_decide as D
from app import technical_query_reply_format as F
from app import technical_query_rule_fit as R
from app import technical_query_second_look as S
from app.config import settings
from tests.test_tq_second_look import _app_writes

PROMPT = "[S1] (book, page 1)\nEvery invented lid shall be at least 900 mm wide.\n\n[S2] (book, page 2)\nLids are designed by CONTRACTOR at its own cost.\n\nQuestion: May the lid be shorter?"
WIDE, OWN = '[S1 "invented lid shall be at least 900 mm wide"]', '[S2 "designed by CONTRACTOR at its own cost"]'
SHEET = {
    "papers": [{"paper": "Book", "written_for": "lids", "fits": "whole"}],
    "conflict": {"asked": False, "answer": "none", "text": "There is no conflict."},
    "duty": {"whose": "contractor", "text": f"The contractor designs the lids {OWN}."},
    "cost": {"needed": True, "answer": "depends", "text": f"{K.COST_OPEN}."},
    "requests": [{"asks": "a shorter lid", "stance": "not_accepted", "decision": f"The shorter lid is not accepted, every lid is at least 900 mm wide {WIDE}.",
                  "conditions": [], "to_do": [f"Draw the lid at least 900 mm wide {WIDE}."], "to_submit": []}],
    "not_there": [], "notes": ["Compare the lid drawing."],
}  # fmt: skip
LETTER = {
    "evaluation": [f"The shorter lid is not accepted, every lid is at least 900 mm wide {WIDE}."],
    "resolution": [f"Draw the lid at least 900 mm wide {WIDE}.", f"The contractor designs the lids {OWN}."],
    "position": {"proposal": f"{K.COST_OPEN}.", "basis": f"Book {OWN}"},
    "next_step": None, "basis": [f"Book {WIDE}"], "information_required": [], "notes": ["Compare the lid drawing."],
    "stances": [{"paragraph": 1, "stance": "not_accepted", "sources": [1]}],
}  # fmt: skip
CARRIED = [
    {"id": "R1", "sentences": LETTER["evaluation"], "answer": "not_accepted"},
    {"id": "R1.T1", "sentences": LETTER["resolution"][:1], "answer": "point"},
    {"id": "K", "sentences": [LETTER["position"]["proposal"]], "answer": "depends"},
    {"id": "D", "sentences": LETTER["resolution"][1:], "answer": "point"},
]
LETTER["carried"] = CARRIED
FITS = {"decisions": [], "unproven": []}
#: A mark whose words are proof only, as it stands in the reply's text.
PROOF = ' : \\"'


def _named(**changed):
    """CARRIED with some entries changed (None: taken out); "__" stands for the dot of an id."""
    changed = {k.replace("__", "."): v for k, v in changed.items()}
    return [{**c, **(changed.get(c["id"]) or {})} for c in CARRIED if changed.get(c["id"], {}) is not None]


def _compared(sheet, letter):
    left, turned = D.compared(D.numbered(sheet)[1], letter, letter.get("carried"))
    return [p.id for p in left], [p.id for p in turned]


def _asks(*answers):
    """(the requests as told, the app that gives these answers in turn; an exception is raised)."""
    told, left = [], list(answers)

    def ask(_rules, request, _schema):
        told.append(request)
        got = left.pop(0)
        if isinstance(got, Exception):
            raise got
        return json.dumps(got)

    return told, ask


def _app(monkeypatch, *letters, check=None, decide=SHEET, calls=None):
    """The app by the task it is given: the rule check runs beside the writing, so the order of the requests is not fixed."""
    asked, _host = _app_writes(monkeypatch)
    _told, ask = _asks(*letters)
    calls = [] if calls is None else calls

    def generate(rules, prompt, **kw):
        task = "decide" if rules.startswith(D.DECIDE[:60]) else "check" if rules.startswith(R.SYSTEM[:60]) else "write"
        asked.append(task)
        calls.append((rules, prompt, kw))
        if task == "write":
            return {"response": ask(rules, prompt, None)}
        got = decide if task == "decide" else check() if callable(check) else check or {"decisions": [], "unproven": []}
        if isinstance(got, Exception):
            raise got
        return {"response": json.dumps(got)}

    monkeypatch.setattr(chat_model, "generate", generate)
    return asked


def _held(reply: dict | str) -> list[str]:
    return T.approval_reasons({"answer": F.assemble(reply if isinstance(reply, str) else json.dumps(reply))})


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(settings, "technical_query_decide_first_enabled", True)


def test_the_reply_is_decided_from_the_sources_and_written_from_the_decisions_only(monkeypatch):
    asked: list = []
    _app(monkeypatch, LETTER, check=FITS, calls=asked)
    host = chat_model.provider()
    with A.query_reply(None):
        reply = A._call_model(PROMPT)["response"]
    assert "not accepted" in F.letter_part(reply) and "Compare the lid drawing." not in F.letter_part(reply) and "Compare the lid drawing." in reply
    (rules, prompt, kw), (rules2, prompt2, kw2), look = sorted(asked, key=lambda c: (c[0] != asked[0][0], c[0] != D.WRITE))
    assert rules.startswith(D.DECIDE) and prompt == PROMPT and kw["json_schema"] is D.SHEET and kw["engine"] is host
    assert rules2 == D.WRITE and "carried" in kw2["json_schema"]["required"] and "[S1] (book" not in prompt2 and prompt2.startswith("THE QUERY:\nMay the lid be shorter?")
    assert look[0] == R.SYSTEM + R.PROVED and look[2]['engine'] is host  # the look whether each rule fits still runs; nothing is written a second time


def test_a_decision_the_letter_leaves_out_goes_back_once_and_then_holds_approval():
    short = {**LETTER, "position": None}
    told, ask = _asks(SHEET, short, LETTER)
    assert _held(D.written("q", PROMPT, ask)) == [] and f"K: {K.COST_OPEN}" in told[-1]
    got = json.loads(D.written("q", PROMPT, _asks(SHEET, short, short)[1]))
    assert got["notes"][0].startswith(D.HELD) and K.COST_OPEN in got["notes"][0] and "carried" not in got
    assert _held(got) == [T.DECIDED_REASON]


def test_a_reversed_decision_goes_back_and_then_holds_approval():
    text = f"The shorter lid is accepted, every lid is at least 900 mm wide {WIDE}."
    honest = {**LETTER, "evaluation": [text], "stances": [{"paragraph": 1, "stance": "confirmed", "sources": [1]}],
              "carried": _named(R1={"sentences": [text], "answer": "confirmed"})}  # fmt: skip
    only_words = {**LETTER, "evaluation": [text], "carried": _named(R1={"sentences": [text]})}
    only_stance = {**LETTER, "stances": honest["stances"]}
    for turned in (honest, only_words, only_stance, {**LETTER, "stances": []}):
        assert _compared(SHEET, turned) == ([], ["R1"])
    assert _compared(SHEET, LETTER) == ([], [])
    told, ask = _asks(SHEET, honest, honest)
    got = json.loads(D.written("q", PROMPT, ask))
    assert "Said another way than it was decided" in told[-1] and got["notes"][0].startswith(D.HELD) and _held(got) == [T.DECIDED_REASON]


def test_the_conflict_and_the_cost_are_compared_yes_with_yes():
    clash = {**SHEET, "conflict": {"asked": True, "answer": "none", "text": "There is no conflict between the two books."}}
    said = "There is a conflict between the two books."
    letter = {**LETTER, "evaluation": [said, *LETTER["evaluation"]], "stances": [{"paragraph": 1, "stance": "information_only", "sources": []}, {**LETTER["stances"][0], "paragraph": 2}],
              "carried": [*_named(K={"answer": "company"}), {"id": "C", "sentences": [said], "answer": "real"}]}  # fmt: skip
    assert _compared(clash, letter) == ([], ["C", "K"])


def test_a_condition_and_a_second_decision_that_vanish_are_found_whatever_source_they_share():
    first = {**SHEET["requests"][0], "to_do": [], "conditions": [f"Hinges are made of brass {WIDE}."]}
    second = {"asks": "a blue lid", "stance": "confirmed", "decision": "The blue lid is accepted.", "conditions": [], "to_do": []}
    sheet = {**SHEET, "requests": [first, second]}
    base = {**LETTER, "resolution": LETTER["resolution"][1:]}
    assert _compared(sheet, {**base, "carried": _named(R1__T1=None)}) == (["R1.C1", "R2"], [])
    # named for a sentence that does not say it, or for one that is not in the letter
    claimed = [*_named(R1__T1=None), {"id": "R1.C1", "sentences": LETTER["evaluation"], "answer": "point"}, {"id": "R2", "sentences": ["The blue lid is accepted."], "answer": "confirmed"}]
    assert _compared(sheet, {**base, "carried": claimed}) == (["R1.C1", "R2"], [])
    got = json.loads(D.written("q", PROMPT, _asks(sheet, {**base, "carried": claimed}, {**base, "carried": claimed})[1]))
    assert sum(n.startswith(D.HELD) for n in got["notes"]) == 2 and _held(got) == [T.DECIDED_REASON]
    whole = {**base, "evaluation": [LETTER["evaluation"][0] + f" Hinges are made of brass {WIDE}.", "The blue lid is accepted."],
             "stances": [*LETTER["stances"], {"paragraph": 2, "stance": "confirmed", "sources": []}],
             "carried": [*claimed[:-2], {**claimed[-2], "sentences": [f"Hinges are made of brass {WIDE}."]}, claimed[-1]]}  # fmt: skip
    assert _compared(sheet, whole) == ([], [])


@pytest.mark.parametrize("position", [LETTER["position"]["proposal"], [LETTER["position"]["proposal"]], {"text": LETTER["position"]["proposal"], "basis": "Book"}])
def test_a_cost_position_in_another_form_is_never_dropped(position):
    told, ask = _asks(SHEET, {**LETTER, "position": position})
    got = D.written("q", PROMPT, ask).replace(PROOF, ' \\"')
    assert json.loads(got)["position"]["proposal"] == LETTER["position"]["proposal"] and len(told) == 2
    assert K.COST_OPEN in F.letter_part(F.assemble(got))


def test_a_decision_without_a_sentence_and_the_cost_of_a_conflict_query_are_still_asked_for():
    empty = {**SHEET, "conflict": {"asked": True, "answer": "none", "text": ""}, "cost": {"needed": False, "answer": "no_impact", "text": ""}}
    assert {"C", "K"} <= {p.id for p in D.numbered(empty)[1]}
    assert "K" not in {p.id for p in D.numbered({**SHEET, "cost": {"needed": False, "answer": "no_impact", "text": ""}})[1]}


def test_what_no_decision_says_and_a_long_letter_go_back_and_what_stays_is_a_note():
    more = {**LETTER, "resolution": [*LETTER["resolution"], 'Ask the licensor first [S7 "ask the licensor first"].', "Fit a bolt of 12 mm."]}
    assert len(D.added(SHEET, more)) == 2 and D.added(SHEET, LETTER) == []
    assert D.added({**SHEET, "cost": {"needed": False, "answer": "no_impact", "text": ""}}, LETTER) == [LETTER["position"]["proposal"]]
    got = json.loads(D.written("q", PROMPT, _asks(SHEET, more, more)[1]))
    assert sum(n.startswith(D.ADDED) for n in got["notes"]) == 2 and T.DECIDED_REASON not in _held(got)
    told, ask = _asks(SHEET, {**LETTER, "evaluation": [LETTER["evaluation"][0], "word " * 200]}, LETTER)
    D.written("q", PROMPT, ask)
    assert "too long" in told[-1]
    told, ask = _asks(SHEET, {**LETTER, "evaluation": [LETTER["evaluation"][0], "word " * 70]})
    D.written("q", PROMPT, ask)
    assert len(told) == 2  # a little too long: used as it is, never written a second time for that alone


def test_a_thing_to_do_or_a_duty_that_is_not_said_is_a_note_and_a_duty_alone_is_not_asked_for_again():
    told, ask = _asks(SHEET, {**LETTER, "carried": _named(D=None)})
    got = json.loads(D.written("q", PROMPT, ask))
    assert len(told) == 2 and got["notes"][0].startswith(D.LEFT_OUT) and _held(got) == []


def test_an_app_that_does_not_answer_in_time_is_not_asked_again(monkeypatch):
    late = H.HostTimeout("late")
    with pytest.raises(H.HostTimeout):
        D.written("q", PROMPT, _asks(late)[1])
    short = {**LETTER, "position": None}
    assert D.HELD in D.written("q", PROMPT, _asks(SHEET, short, late)[1])  # the first letter is used, with what is missing said

    asked = _app(monkeypatch, decide=late)
    with A.query_reply(None), pytest.raises(H.HostTimeout):
        A._call_model(PROMPT)
    assert len(asked) == 1  # never the old long request after it
    asked = _app(monkeypatch, short, late, check=late)
    with A.query_reply(None):
        reply = A._call_model(PROMPT)["response"]
    assert T.RULE_NOT_RUN_REASON in _reasons(reply)  # a check that did not finish is said
    assert sorted(asked) == ["check", "decide", "write", "write"] and D.HELD.strip() in reply


def test_a_decision_its_source_does_not_prove_is_found_in_the_same_request_and_holds_approval(monkeypatch):
    asked = _app(monkeypatch, LETTER, check={"decisions": [], "unproven": [{"n": 1, "why": "The words are about a door."}]})
    with A.query_reply(None):
        reply = A._call_model(PROMPT)["response"]
    assert len(asked) == 3 and S.UNPROVEN.strip() in reply and "about a door" in reply and T.UNPROVEN_REASON in _reasons(reply)
    _app(monkeypatch, LETTER, check={"decisions": []})  # not answered: not finished, never silent
    with A.query_reply(None):
        assert T.RULE_NOT_RUN_REASON in _reasons(A._call_model(PROMPT)["response"])
    unseen = f"There is no conflict, as the lid drawing was not seen {WIDE}."
    got = D.written("q", PROMPT, _asks(SHEET, *[{**LETTER, "resolution": [*LETTER["resolution"], unseen]}] * 2)[1])
    assert T.UNPROVEN_REASON in _held(got)


def _reasons(reply: str) -> list[str]:
    return T.approval_reasons({"answer": reply})


@pytest.mark.parametrize("letter,again", [
    (["Book QX-7 and the lid do not conflict.", "According to the contractor, the door is blue."], True),
    (["According to the contractor, book QX-7 asks for a blue lid.", "Book QX-7 and the lid do not conflict."], False),
    (["According to the contractor, book QX-7 and the lid do not conflict."], False),
])  # fmt: skip
def test_only_a_sentence_on_that_paper_shows_whose_report_a_decision_rests_on(letter, again):
    n = next(n for n, s in enumerate(letter, 1) if "do not conflict" in s)
    answer = {"decisions": [{"n": n, "rule_words": "", "case_words": "", "fits": "not_shown", "why": "It is not held.", "missing": "the text of book QX-7"}]}
    reply = {**LETTER, "evaluation": letter, "resolution": ["The invented clause applies."], "position": None}
    assert bool(R.look(json.dumps(reply), "q", PROMPT, lambda *_a: json.dumps(answer))[3]) is again


@pytest.mark.parametrize("bad", [["no object"], [{"requests": [], "conflict": {}}], [SHEET, ["no"], ["no"]]])
def test_a_step_that_gives_nothing_leaves_the_reply_to_the_old_way(bad):
    answers = [json.dumps(a) for a in bad]
    assert D.written("q", PROMPT, lambda *_a: answers.pop(0)) is None
    assert D.written("q", PROMPT, lambda *_a: 1 / 0) is None


def test_a_correction_an_interface_reply_and_the_way_back_are_as_before(monkeypatch):
    from app import technical_query_direction as Q

    assert A._decides_first()
    with A.without_second_look():
        assert not A._decides_first()
    monkeypatch.setattr(Q, "is_interface", lambda _d: True)
    assert not A._decides_first()
    monkeypatch.undo()
    monkeypatch.setattr(settings, "technical_query_decide_first_enabled", False)
    assert not A._decides_first()


def test_a_rule_for_another_case_is_a_note_that_holds_approval_and_never_a_second_decision(monkeypatch):
    wrong = {"decisions": [{"n": 1, "rule_words": "invented lid shall be at least 900 mm wide", "case_words": "Lids are designed by CONTRACTOR", "fits": "no",
                            "why": "It is for another lid.", "missing": ""}], "unproven": []}  # fmt: skip
    asked = _app(monkeypatch, LETTER, check=wrong)
    with A.query_reply(None):
        reply = A._call_model(PROMPT)["response"]
    assert len(asked) == 3 and K.COST_OPEN in F.letter_part(reply)
    assert S.UNPROVEN.strip() in reply and "It is for another lid." in reply and "It is for another lid." not in F.letter_part(reply)


def test_code_puts_the_mark_on_each_deciding_paper():
    points = D.numbered(SHEET)[1]
    lines = [{"paper": "Book, clause 4.", "source": 1}, {"paper": "Other", "source": 9}, f"Book {OWN}", {"paper": f"Book {OWN}", "source": 1}, {"paper": " ", "source": 5}]
    assert D._with_basis({"basis": lines}, points)["basis"] == [f"Book, clause 4 {WIDE}", "Other", f"Book {OWN}", f"Book {OWN}"]
    assert D._with_basis({"basis": None}, points)["basis"] == [] and D._with_basis({"basis": "Book"}, points)["basis"] == ["Book"]
    _told, ask = _asks(SHEET, {**LETTER, "basis": [{"paper": "Book, clause 4", "source": 1}]})
    assert json.loads(D.written("May the lid be shorter?", PROMPT, ask))["basis"] == [f"Book, clause 4 {WIDE}"]


def test_a_background_line_gets_no_answer_and_is_named_to_the_engineer():
    told = {"asks": "The invented lid was drawn in May.", "kind": "background", "stance": "information_only", "decision": "", "conditions": [], "to_do": []}
    sheet = {**SHEET, "requests": [told, {**SHEET["requests"][0], "kind": "asks_company"}, told]}
    listed, points = D.numbered(sheet)
    assert [r["asks"] for r in listed["requests"]] == ["a shorter lid"] and {p.id for p in points} == {"D", "K", "R1", "R1.T1"}
    assert D.most_words(sheet) == D.ONE_REQUEST and len(D.numbered({**SHEET, "requests": [told]})[0]["requests"]) == 1
    said, ask = _asks(sheet, LETTER)
    notes = json.loads(D.written("May the lid be shorter?", PROMPT, ask))["notes"]
    assert notes[-1] == D.BACKGROUND + told["asks"] and "drawn in May" not in said[1]


def test_a_conflict_or_a_cost_that_was_found_but_not_asked_for_is_told():
    ids = lambda sheet: {p.id for p in D.numbered(sheet)[1]}  # noqa: E731
    found = {**SHEET, "conflict": {"asked": False, "answer": "real", "text": "The two books conflict."}, "cost": {"needed": False, "answer": "company", "text": "COMPANY pays."}}
    assert {"C", "K"} <= ids(found) and not {"C", "K"} & ids({**SHEET, "cost": {"needed": False, "answer": "no_impact", "text": ""}})


@pytest.mark.parametrize(("condition", "said"), [("It is accepted only for indoor lids", "It is accepted for indoor lids"), ("The lid is not made of tin", "The lid is made of tin")])
def test_a_condition_without_its_limit_holds_approval(condition, said):
    sheet = {**SHEET, "requests": [{**SHEET["requests"][0], "conditions": [f"{condition} {WIDE}."]}]}
    letter = {**LETTER, "resolution": [*LETTER["resolution"], f"{said} {WIDE}."], "carried": [*CARRIED, {"id": "R1.C1", "sentences": [f"{said} {WIDE}."], "answer": "point"}]}
    left, turned = _compared(sheet, letter)
    assert [*left, *turned] == ["R1.C1"]
    whole = {**letter, "resolution": [*LETTER["resolution"], f"{condition} {WIDE}."], "carried": [*CARRIED, {"id": "R1.C1", "sentences": [f"{condition} {WIDE}."], "answer": "point"}]}
    assert _compared(sheet, whole) == ([], [])


@pytest.mark.parametrize("decided,said,lost", [
    ("Work may proceed only after COMPANY approves the test.", "Work may proceed after COMPANY approves the test.", True),
    ("Accepted unless the first test fails.", "Accepted, the first test fails.", True),
    ("Only Grade B bolts may be used after heat treatment.", "Grade B bolts may be used after heat treatment.", True),
    ("Fit the lid after the test.", "Fit the lid and do the test.", True),
    ("Work may proceed only after the test.", "Work may not proceed before the test.", False),
    ("Fit the lid after the test.", "After the test, fit the lid.", False),
])  # fmt: skip
def test_a_condition_that_lost_its_only_or_its_time_is_seen(decided, said, lost):
    assert D._loses_a_limit(decided, said) is lost


def test_two_papers_of_one_package_are_settled_by_the_contracts_own_rule_first():
    assert "are no `real` conflict when a rule of the contract itself settles such a difference" in D.DECIDE


def test_a_letter_that_only_says_all_that_was_decided_is_never_sent_back_as_too_long():
    duties = [f"Draw invented part {chr(65 + n)} of the lid with every one of its bolts, rings, seals and covers in the invented list of the shed {WIDE}." for n in range(14)]
    sheet = {**SHEET, "requests": [{**SHEET["requests"][0], "to_do": duties}]}
    points = D.numbered(sheet)[1]
    assert S.words([p.text for p in points]) > D.most_words(sheet) * D.FAR_TOO_LONG
    carried = [*LETTER["carried"], *({"id": p.id, "sentences": [p.text], "answer": "point"} for p in points if ".T" in p.id)]
    told, ask = _asks(sheet, {**LETTER, "resolution": duties, "carried": carried})
    D.written("q", PROMPT, ask)
    assert not any("too long" in t for t in told)


@pytest.mark.parametrize("answer", ["contractor", "no_impact", "company", "depends", None])
def test_a_cost_position_is_never_concluded_from_the_technical_decision(answer):
    """Owner, 23 Dec 2026: that a requirement governs does not say who pays; entitlement and notice are looked at on their own."""
    asked = {"asked": True, "answer": "none", "text": f"There is no conflict {WIDE}."}
    was = f"There is no cost impact, the stricter lid governs {WIDE}."  # its proof speaks of the lid, not of cost
    sheet = {**SHEET, "conflict": asked, "cost": {"needed": True, "answer": answer, "text": was, "notice": "Notice within 14 days."}}
    got = D.settled(sheet)
    assert got["cost"]["text"] == f"{K.COST_OPEN}." and got["cost"]["answer"] == "depends"
    assert got["notes"][0] == f"{D.COST_WAS}{was} Notice within 14 days." and got["notes"][1:] == SHEET["notes"]
    for conflict in ({"asked": True, "answer": "real"}, {"asked": False, "answer": "none"}):  # the same for every kind of query
        assert D.settled({**sheet, "conflict": conflict})["cost"]["text"] == f"{K.COST_OPEN}."
    own = {**sheet, "cost": {"needed": True, "answer": answer, "text": f"The lids are at the contractor's cost {OWN}."}}
    got = D.settled(own)
    assert got["cost"]["text"] == f"{K.COST_OPEN}." and got["notes"][0].startswith(D.COST_WAS) and "at the contractor's cost" in got["notes"][0]


def test_a_query_that_raises_no_cost_says_nothing_of_it():
    quiet = {**SHEET, "cost": {"needed": False, "answer": "no_impact", "text": ""}}
    assert D.settled(quiet) is quiet and "cost" not in D.numbered(quiet)[0]
    nothing = D.settled({**SHEET, "conflict": {"asked": True, "answer": "none"}, "cost": None})
    assert nothing["cost"]["text"] == f"{K.COST_OPEN}." and "nothing was found" in nothing["notes"][0]


def test_the_notes_say_once_that_they_have_no_source_and_the_letter_keeps_its_labels():
    label = A.QUERY_NO_SOURCE_LABEL
    reply = f"The lid is 900 mm. {label}\n\n{F.NOTES_HEADING}\n- Compare the lid. {label}\n- {S.UNPROVEN}The lid is dry. {label}\n- {label}\n- A quote {T.QUOTE_LABEL}\n"
    got = F.plain_notes(reply)
    assert got.count(label) == 1 and label in F.letter_part(got) and got.count(F.NOTES_ARE_THE_AIS) == 1
    assert T.QUOTE_LABEL in got and S.UNPROVEN in got and F.letter_part(got) == F.letter_part(reply)
    assert T.approval_reasons({"answer": got}) == T.approval_reasons({"answer": reply}) and F.plain_notes(got) == got
    assert F.plain_notes(F.letter_part(reply)) == F.letter_part(reply)


def test_the_letter_has_every_thing_to_do_its_decision_needs_and_the_engineer_reads_the_rest():
    def thing(text, kind):
        return {"text": text, "is": kind}

    own = [thing(t, D.DO) for t in ("one", "two", "three", "four", "five")]
    rest = [thing(f"Not needed {n}.", kind) for n, kind in enumerate(D._KINDS[2:])]
    request = {"asks": "a", "kind": "asks_company", "stance": "not_accepted", "decision": "The lid is not accepted.", "conditions": ["Only dry."],
               "to_do": [*own, *rest, "six", thing("Ask for a waiver.", D.OWN_CHOICE), thing("No waiver before approval.", D.OWN_CHOICE)], "to_submit": ["The sheet."]}  # fmt: skip
    got = D.needed_things({"requests": [request], "notes": ["old"]})
    assert got["requests"] == [{**request, "to_do": ["one", "two", "three", "four", "five", "six", "Ask for a waiver."]}]  # no limit; one of no kind stays
    assert got["notes"] == ["old", *(D.FURTHER + t for t in ("Not needed 0.", "Not needed 1.", "Not needed 2.", "No waiver before approval."))]
    only = D.needed_things({"requests": [{**request, "to_do": [thing("Keep the red lid on the list.", D.AGAIN), thing("Ask for a waiver.", D.OWN_CHOICE)]}], "notes": []})
    assert only["requests"][0]["to_do"] == ["Keep the red lid on the list.", "Ask for a waiver."]  # else the answer would say nothing to do
    kept = D.needed_things({"requests": [{**request, "to_do": [thing("Update the lid sheet.", D.DO), thing("Keep the red lid.", D.AGAIN)]}], "notes": []})
    assert kept["requests"][0]["to_do"] == ["Keep the red lid.", "Update the lid sheet."]
    accepted = D.needed_things({"requests": [{**request, "stance": "confirmed"}], "notes": []})
    assert "Ask for a waiver." not in accepted["requests"][0]["to_do"] and D.FURTHER + "Ask for a waiver." in accepted["notes"]


def test_a_figure_that_the_decisions_prove_elsewhere_gets_that_mark_and_no_other():
    prompt = ("Sources:\n\n[S1] (contract document: order.pdf)\nThe lid order ranks the lid book above the data sheet.\n\n[S2] (standard: LID-BOOK-001.pdf)\nThe lid load is at least 1.2 kPa.\n\n"
              "[S3] (standard: other.pdf)\nThe hinge load is 7 kPa.\n\nQuestion: q")
    order, load = '[S1 "ranks the lid book above the data sheet"]', '[S2 "at least 1.2 kPa"]'

    def told(reason, decision=f"The lid load of 1.2 kPa applies {order}."):
        sheet = {"conflict": {"text": f"There is no conflict {order}."}, "notes": ["7 kPa"], "requests": [{"decision": decision, "conditions": [f"The load is at least 1.2 kPa {load}."], "their_reasons": [reason]}]}
        return D.with_known_marks(sheet, prompt, "q")["requests"][0]

    got = told(f"The hinge load of 7 kPa is not used {order}.")
    assert got["decision"] == f"The lid load of 1.2 kPa applies {order} {load}."
    assert got["their_reasons"] == [f"The hinge load of 7 kPa is not used {order}."]  # no mark of the decisions has it: it stays, and its label with it
    cell = prompt.replace("The lid load is at least 1.2 kPa.", "1.2 kPa (25 psf)")
    row = {"conflict": {}, "requests": [{"decision": f"The lid load of 1.2 kPa applies {order}.", "conditions": ['The lid load is at least 1.2 kPa [S2 "1.2 kPa (25 psf)"].']}]}
    assert '[S2 "1.2 kPa (25 psf)"]' in D.with_known_marks(row, cell, "q")["requests"][0]["decision"]  # a cell of a table: the sentence that rests on it names the subject
    assert told("x", f"The hinge bolts carry 1.2 kPa {order}.")["decision"] == f"The hinge bolts carry 1.2 kPa {order}."  # the same figure of another thing proves nothing
    assert told("x", f"The lid load is not 1.2 kPa {order}.")["decision"] == f"The lid load is not 1.2 kPa {order}."
    assert told("x", f"The lid load of 1.3 kPa applies {order}.")["decision"] == f"The lid load of 1.3 kPa applies {order}."
    assert told("x", "The lid load of 1.2 kPa applies.")["decision"] == "The lid load of 1.2 kPa applies."  # no mark of its own: nothing is guessed


def test_the_rule_check_runs_while_the_letter_is_written_and_reads_every_decision(monkeypatch):
    import threading

    begun, seen = threading.Event(), []
    asked = _app(monkeypatch, LETTER, check=lambda: begun.set() or {"decisions": [], "unproven": []})
    before = chat_model.generate

    def generate(rules, prompt, **kw):
        if rules == D.WRITE:
            assert begun.wait(10)  # the letter is not answered before the check has begun
        elif rules.startswith(R.SYSTEM[:60]):
            seen.append(prompt)
        return before(rules, prompt, **kw)

    monkeypatch.setattr(chat_model, "generate", generate)
    with A.query_reply(None):
        reply = A._call_model(PROMPT)["response"]
    assert sorted(asked) == ["check", "decide", "write"] and K.COST_OPEN in F.letter_part(reply)
    assert all(S._plain(p.text).rstrip(".") in S._plain(seen[0]) for p in D.numbered(D.settled(SHEET))[1])


def test_a_letter_that_rests_on_a_rule_no_decision_named_is_held_as_not_looked_at():
    finish = R.beside(json.dumps({"evaluation": ["The lid is blue."], "resolution": []}), "q", PROMPT, None)
    assert D.HELD not in finish(json.dumps(LETTER)) and R.NOT_RUN.split(". ")[0] in finish(json.dumps({**LETTER, "evaluation": ["The most stringent paper governs."]}))


@pytest.mark.parametrize("said", [
    "The most stringent requirement governs {WIDE}.", "The shorter lid is not accepted, the stricter paper applies {WIDE}.", "A waiver is needed.", "The contractor has to request a change order for the wider lid {OWN}.",
    "The contractor may claim compensation {OWN}.", "The contractor is entitled to more time {OWN}.", "The door sheet applies instead of the lid book {WIDE}.",
    "The lid book takes precedence over the door sheet.", "The lid follows API 650.",
])  # fmt: skip
def test_a_rule_the_writer_brings_in_is_held_although_the_decisions_were_looked_at(monkeypatch, said):
    said = said.replace("{WIDE}", WIDE).replace("{OWN}", OWN)
    _app(monkeypatch, *[{**LETTER, "evaluation": [f"{LETTER['evaluation'][0]} {said}"]}] * 2, check=FITS)
    with A.query_reply(None):
        assert T.RULE_REASON in _reasons(A._call_model(PROMPT)["response"])


def test_a_rule_the_decisions_have_is_looked_at_once_whatever_word_says_it():
    decisions = json.dumps({"evaluation": ["The lid book governs over the door sheet for this lid.", "The stricter value in the lid book applies."], "resolution": []})

    def found(line):
        return R._undecided(json.dumps({"evaluation": [line], "resolution": []}), decisions)

    assert not found("The lid book takes precedence over the door sheet.") and not found("The lid is blue.") and not found("The most stringent value in the lid book applies.")
    assert found("The door sheet takes precedence over the lid book.") and found("The most stringent paper governs.")


def test_what_stands_only_in_the_notes_was_not_decided_for_the_letter():
    note = 'A change order needs a notice in 14 days [S9 "a notice in 14 days"].'
    assert note in D.added({**SHEET, "notes": [note]}, {**LETTER, "resolution": [note]})


@pytest.mark.parametrize("decided,said,lost", [
    ("The lid is not less than 9 mm.", "The lid is at least 9 mm.", False), ("Keep it not below 9 mm.", "Keep it at or above 9 mm.", False),
    ("It shall not exceed 9 mm.", "It is at most 9 mm.", False), ("The lid is at least 9 mm.", "The lid is 9 mm.", True),
    ("It shall not exceed 9 mm.", "It is at least 9 mm.", True), ("Not before the test, at least 9 mm.", "At least 9 mm.", True),
    ("Only at least 9 mm.", "At least 9 mm.", True),
])  # fmt: skip
def test_a_limit_said_the_other_way_is_kept_and_one_that_is_gone_is_found(decided, said, lost):
    assert D._loses_a_limit(decided, said) is lost


def test_the_mark_of_the_cost_may_stand_in_its_basis_and_an_absent_clause_is_added_without_a_second_letter():
    absent = "Clause 9.9 is not found in the contract documents held."
    cost = SHEET["cost"]["text"]
    bare = {**LETTER, "position": {"proposal": S._plain(cost), "basis": OWN}, "carried": [{**c, "sentences": [S._plain(cost)]} if c["id"] == "K" else c for c in LETTER["carried"]]}
    told, ask = _asks({**SHEET, "not_there": [absent]}, bare)
    got = json.loads(D.written("q", PROMPT, ask))
    assert len(told) == 2 and got["evaluation"][-1].endswith(absent) and not any(D.LEFT_OUT in n or D.HELD in n for n in got["notes"])


def test_the_letter_never_asks_the_contractor_for_a_claim():
    r = {**SHEET["requests"][0], "to_do": ["Update the study.", "Raise a change order for the credit."], "to_submit": ["The data.", "The basis of any cost or schedule claim."]}
    sheet = {**SHEET, "conflict": {"asked": True, "answer": "none"}, "cost": {"answer": "no_impact"}, "requests": [r], "notes": []}
    got = D.without_claims(sheet)
    assert (got["requests"][0]["to_do"], got["requests"][0]["to_submit"]) == (["Update the study."], ["The data."])
    assert got["notes"] == [D.ASIDE + r["to_do"][1], D.ASIDE + r["to_submit"][1]]
    assert D.without_claims({**sheet, "cost": {"answer": "depends", "text": f"{K.COST_OPEN}."}})["requests"] == got["requests"]
    for other in ({"cost": {"answer": "company"}}, {"conflict": {"asked": True, "answer": "real"}}, {"conflict": {"asked": False, "answer": "none"}}):
        assert D.without_claims({**sheet, **other})["requests"] == [r]


def test_a_conflict_that_is_none_is_not_recorded_or_settled_by_the_contractor():
    keep = ["Record the lid width on the drawing.", 'Follow the lid order [S1 "settle each conflict by the order of lids"].', "Send the settled lid list."]
    keep += ["Submit the corrected lid sheet that closes the discrepancy.", "Report any later discrepancy between drawings.", "Submit the lid list and resolve conflicts with piping."]
    aside = ["Record this conflict in the lid register.", "Settle the lid conflict by the order of lids."]
    sheet = {**SHEET, "conflict": {"asked": True, "answer": "none"}, "cost": {"answer": "depends"}, "requests": [{**SHEET["requests"][0], "to_do": keep + aside}], "notes": []}
    got = D.without_claims(sheet)
    assert got["requests"][0]["to_do"] == keep and got["notes"] == [D.NO_SUCH + t for t in aside]
    assert D.without_claims({**sheet, "conflict": {"asked": True, "answer": "real"}}) == {**sheet, "conflict": {"asked": True, "answer": "real"}}


def test_every_reason_of_the_contractor_is_answered_in_the_letter():
    reasons = [f"The note the contractor quotes does not change this, every lid is at least 900 mm wide {WIDE}.", f"The second note is about another lid {OWN}."]
    sheet = {**SHEET, "requests": [{**SHEET["requests"][0], "their_reasons": reasons}]}
    listed, points = D.numbered(sheet)
    assert listed["requests"][0]["their_reasons"] == [{"id": "R1.A1", "text": reasons[0]}, {"id": "R1.A2", "text": reasons[1]}]
    assert not any(".A" in p.id for p in D.numbered(SHEET)[1]) and set(reasons) <= set(json.loads(D.as_letter(points))["evaluation"])


def test_a_small_point_the_letter_left_out_is_put_in_by_code_without_a_second_letter():
    r = {**SHEET["requests"][0], "to_do": [*SHEET["requests"][0]["to_do"], "Send the lid drawing again."], "to_submit": ["The lid weight."], "their_reasons": [f"The second note is about another lid {OWN}."]}
    told, ask = _asks({**SHEET, "requests": [r]}, LETTER)
    got = json.loads(D.written("q", PROMPT, ask))
    assert len(told) == 2 and got["resolution"][-1] == "Send the lid drawing again." and got["information_required"] == ["The lid weight."]
    assert got["evaluation"][0].endswith(r["their_reasons"][0]) and not any(D.LEFT_OUT in n or D.HELD in n for n in got["notes"])


def test_the_words_of_a_mark_are_proof_and_are_printed_only_where_the_sentence_needs_them():
    """A badly read scan stood in a letter as a quotation (23 Dec 2026)."""
    rows = ['Keep the red lid [S1 "LDS. CS NNF zV RED AR DISTRIBUTION"].', 'The lid is accepted [S2 "only when the hinge is steel"].', 'The lid is wide [S1 "at least 900 mm wide"].',
            'The book says [S1 "every lid shall be wide"].', 'Keep the lid [S1 "the lid stays as drawn"]. Send the sheet [S2 "send the sheet to COMPANY"].']  # fmt: skip
    kept = D._proof_only({"resolution": rows, "notes": [rows[0]]})
    assert kept["resolution"][0] == 'Keep the red lid [S1 : "LDS. CS NNF zV RED AR DISTRIBUTION"].' and kept["notes"] == [rows[0]]
    assert kept["resolution"][1:4] == rows[1:4]
    assert kept["resolution"][4].count(' : "') == 2


def test_a_small_point_said_without_its_value_takes_the_decided_words_and_is_never_said_twice():
    r = {**SHEET["requests"][0], "to_do": [*SHEET["requests"][0]["to_do"], "Send the lid drawing within 14 days."]}
    letter = {**LETTER, "resolution": [*LETTER["resolution"], "Send the lid drawing soon."], "carried": [*CARRIED, {"id": "R1.T2", "sentences": ["Send the lid drawing soon."], "answer": "point"}]}
    told, ask = _asks({**SHEET, "requests": [r]}, letter)
    got = json.loads(D.written("q", PROMPT, ask).replace(PROOF, ' \\"'))
    assert len(told) == 2 and got["resolution"] == [*LETTER["resolution"], "Send the lid drawing within 14 days."]


def test_a_request_no_entry_answers_is_asked_for_once_more_and_then_holds_approval():
    asked = "Please confirm:\n1. May the lid be shorter?\n2. May the lid be red?"
    sheet = {**SHEET, "requests": [{**SHEET["requests"][0], "items": [1]}]}
    told, ask = _asks(sheet, sheet, LETTER)
    got = json.loads(D.written(asked, PROMPT, ask))
    assert "2. May the lid be red?" in told[1].split(D.MISSED)[1] and "May the lid be shorter" not in told[1].split(D.MISSED)[1]
    assert got["notes"][0] == D.NOT_DECIDED + "2. May the lid be red?" and any("was not decided" in r for r in _reasons(json.dumps(got)))
    whole = {**SHEET, "requests": [{**SHEET["requests"][0], "items": [1, 2]}]}
    told, ask = _asks(sheet, whole, LETTER)
    assert D.NOT_DECIDED not in D.written(asked, PROMPT, ask) and len(told) == 3
    assert D.not_decided(SHEET, "May the lid be shorter?") == [] and "2. May the lid be red?" in told[0]
    told, ask = _asks(sheet, TimeoutError("late"), LETTER)
    assert json.loads(D.written(asked, PROMPT, ask))["notes"][0].startswith(D.NOT_DECIDED)  # the first decisions stand


def test_an_exception_of_a_deciding_clause_that_nobody_settled_holds_approval(monkeypatch):
    prompt = "[S1] (Book.pdf, page 1)\nEvery lid shall be at least 900 mm wide, except as required by this invented book.\n\n[S2] (Book.pdf, page 2)\nThe lids are red.\n\nQuestion: q"
    sheet = {**SHEET, "requests": [{**SHEET["requests"][0], "decision": 'It is not accepted [S1 "Every lid shall be at least 900 mm wide"].'}], "duty": {}}
    (found,) = D.open_exceptions(sheet, prompt)
    assert "except as required" in found
    entry = {"clause": "Book 1", "words": '[S1 "except as required by this invented book"]', "here": "does_not_change_it"}
    assert D.open_exceptions({**sheet, "exceptions": [entry]}, prompt) == []
    assert D.open_exceptions({**sheet, "exceptions": [{**entry, "words": "except as required by this invented book"}]}, prompt) == []
    (said,) = D.open_exceptions({**sheet, "exceptions": [{**entry, "here": "open"}]}, prompt)
    assert said == 'Book 1: "except as required by this invented book"'
    assert D.open_exceptions({**sheet, "requests": [{**sheet["requests"][0], "decision": 'It is red [S2 "The lids are red"].'}]}, prompt) == []
    assert any("exception" in r for r in _reasons(json.dumps({**LETTER, "notes": [D.EXCEPTION_OPEN + found]})))
    from app import technical_query_complete as C

    for truly in (True, False):  # the owner's rule of 23 Dec 2026: a paper that is not held is no fault; one that is held and was not found is
        monkeypatch.setattr(C, "truly_not_held", lambda _p, truly=truly: truly)
        assert bool(D.open_exceptions({**sheet, "exceptions": [{**entry, "here": "paper_not_held", "paper": "Lid Philosophy"}]}, prompt)) is not truly


def test_a_bare_pointer_to_a_paper_is_no_open_exception(monkeypatch):
    from app import technical_query_complete as C

    monkeypatch.setattr(C, "truly_not_held", lambda _p: False)
    entry = {"clause": "Book 1", "words": "Lids shall follow standard ZQ-1", "here": "paper_not_held", "paper": "ZQ-1"}
    assert D.open_exceptions({"exceptions": [entry]}, "") == []
    for held in ({**entry, "here": "open"}, {**entry, "here": None}, {**entry, "words": ""}, {**entry, "words": "Lids follow ZQ-1 unless painted"},
                 {**entry, "words": "In the absence of such data, use the table of ZQ-1"}):
        assert D.open_exceptions({"exceptions": [held]}, ""), held


def test_an_exception_that_applies_is_told_to_the_engineer():
    told, ask = _asks({**SHEET, "exceptions": [{"words": "except hot lids", "here": "applies", "text": "Hot lids stay blue."}]}, LETTER)
    assert D.EXCEPTION_APPLIES + "Hot lids stay blue." in json.loads(D.written("q", PROMPT, ask))["notes"]
