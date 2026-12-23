"""Decided first, then written (`technical_query_decide`). Invented words only."""

from __future__ import annotations

import json

import pytest

from app import answer as A
from app import technical_query_decide as D
from app import technical_query_reply_format as F
from app import technical_query_rule_fit as R
from app.config import settings
from tests.test_tq_second_look import _app_writes

PROMPT = "[S1] (book, page 1)\nEvery invented lid shall be at least 900 mm wide.\n\n[S2] (book, page 2)\nLids are designed by CONTRACTOR at its own cost.\n\nQuestion: May the lid be shorter?"
WIDE, OWN = '[S1 "invented lid shall be at least 900 mm wide"]', '[S2 "designed by CONTRACTOR at its own cost"]'
SHEET = {
    "papers": [{"paper": "Book", "written_for": "lids", "fits": "whole"}],
    "conflict": {"asked": False, "answer": "none", "text": "There is no conflict."},
    "duty": {"whose": "contractor", "text": f"The contractor designs the lids {OWN}."},
    "cost": {"needed": True, "answer": "contractor", "text": f"This is at the contractor's cost {OWN}."},
    "requests": [{"asks": "a shorter lid", "stance": "not_accepted", "decision": f"The shorter lid is not accepted, every lid is at least 900 mm wide {WIDE}.",
                  "conditions": [], "to_do": [f"Draw the lid at least 900 mm wide {WIDE}."], "to_submit": []}],
    "not_there": [], "notes": ["Compare the lid drawing."],
}  # fmt: skip
LETTER = {
    "evaluation": [f"The shorter lid is not accepted, every lid is at least 900 mm wide {WIDE}."],
    "resolution": [f"Draw the lid at least 900 mm wide {WIDE}."],
    "position": {"proposal": f"This is at the contractor's cost {OWN}.", "basis": f"Book {OWN}"},
    "next_step": None, "basis": [f"Book {WIDE}"], "information_required": [], "notes": ["Compare the lid drawing."],
    "stances": [{"paragraph": 1, "stance": "not_accepted", "sources": [1]}],
}  # fmt: skip
FITS = {"decisions": []}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(settings, "technical_query_decide_first_enabled", True)


def test_the_reply_is_decided_from_the_sources_and_written_from_the_decisions_only(monkeypatch):
    asked, host = _app_writes(monkeypatch, SHEET, LETTER, FITS)
    with A.query_reply(None):
        reply = A._call_model(PROMPT)["response"]
    assert "not accepted" in F.letter_part(reply) and "Compare the lid drawing." not in F.letter_part(reply) and "Compare the lid drawing." in reply
    (rules, prompt, kw), (rules2, prompt2, kw2) = asked[:2]
    assert rules.startswith(D.DECIDE) and prompt == PROMPT and kw["json_schema"] is D.SHEET and kw["engine"] is host
    assert rules2 == D.WRITE and kw2["json_schema"] is F.SCHEMA and "[S1] (book" not in prompt2 and prompt2.startswith("THE QUERY:\nMay the lid be shorter?")
    assert len(asked) == 3 and asked[2][0] == R.SYSTEM  # the look whether each rule fits still runs; nothing is written a second time


def test_a_decision_the_letter_leaves_out_goes_back_once_and_then_stands_as_the_first_note():
    short = {**LETTER, "position": None}
    told: list[str] = []

    def ask(answers):
        left = [json.dumps(a) for a in answers]

        def one(_rules, request, _schema):
            told.append(request)
            return left.pop(0)

        return one

    assert "position" in D.written("q", PROMPT, ask([SHEET, short, LETTER])) and "contractor's cost" in told[-1]
    got = json.loads(D.written("q", PROMPT, ask([SHEET, short, short])))
    assert got["notes"][0].startswith(D.LEFT_OUT) and "contractor's cost" in got["notes"][0]


def test_what_no_decision_says_and_a_long_letter_go_back():
    more = {**LETTER, "resolution": [*LETTER["resolution"], 'Ask the licensor first [S7 "ask the licensor first"].', "Fit a bolt of 12 mm."]}
    assert len(D.added(SHEET, more)) == 2 and D.added(SHEET, LETTER) == [] and D.missing(SHEET, LETTER) == []
    seen: list[str] = []
    answers = [json.dumps(a) for a in (SHEET, {**LETTER, "evaluation": [LETTER["evaluation"][0], "word " * 200]}, LETTER)]
    D.written("q", PROMPT, lambda _r, request, _s: seen.append(request) or answers.pop(0))
    assert "too long" in seen[-1]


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


def test_a_rule_for_another_case_is_decided_again_with_what_was_found(monkeypatch):
    wrong = {"decisions": [{"n": 1, "rule_words": "invented lid shall be at least 900 mm wide", "case_words": "Lids are designed by CONTRACTOR", "fits": "no",
                            "why": "It is for another lid.", "missing": ""}]}  # fmt: skip
    asked, _host = _app_writes(monkeypatch, SHEET, LETTER, wrong, SHEET, LETTER, FITS)
    with A.query_reply(None):
        A._call_model(PROMPT)
    assert len(asked) == 6 and asked[3][0].startswith(D.DECIDE) and "It is for another lid." in asked[3][1] and asked[3][1].startswith(PROMPT)
