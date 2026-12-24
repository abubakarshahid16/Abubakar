"""A contract clause that says who bears the cost gives the letter its position, held until a person confirms it; without one the position stays open. Invented text only."""

from __future__ import annotations

import json

import pytest

from app import technical_query_cost as K
from app import technical_query_decide as D
from app import technical_query_reply_format as F
from tests.test_tq_decide_first import LETTER, PROMPT, SHEET, _asks, _held, _on  # noqa: F401 - fixture

FREE = "Where the design package holds the stricter lid, CONTRACTOR shall follow it at no additional cost to COMPANY."
PAID = "Where COMPANY selects another lid, the difference is settled by a Change Order."
SOURCES = PROMPT.replace("\n\nQuestion:", f"\n\n[S3] (terms, page 6; contract requirement)\n{FREE} {PAID}\n\n[S4] (book, page 9; company standard)\n{FREE}\n\nQuestion:")
MARK = '[S3 "CONTRACTOR shall follow it at no additional cost to COMPANY"]'
SAID = f"The stricter lid is part of the design package, so it applies at no additional cost to COMPANY {MARK}."


def _sheet(answer: str = "no_impact", text: str = SAID, **more) -> dict:
    return {**SHEET, "conflict": {"asked": True, "answer": "none", "text": "There is no conflict."}, "cost": {"needed": True, "answer": answer, "text": text, "notice": "Notice within 14 days.", **more}}


@pytest.mark.parametrize("answer", ["no_impact", "contractor"])
def test_a_clause_that_decides_the_cost_gives_the_position(answer):
    got = D.settled(_sheet(answer), SOURCES)
    assert got["cost"]["text"] == SAID and got["cost"]["answer"] == answer
    assert got["notes"][0] == f"{D.COST_BY_CLAUSE}Notice within 14 days."


def test_the_other_way_round_it_is_said_too():
    text = 'The other lid is settled by a Change Order [S3 "the difference is settled by a Change Order"].'
    assert D.settled(_sheet("company", text), SOURCES)["cost"]["text"] == text


@pytest.mark.parametrize(("answer", "text"), [
    ("company", SAID),  # the clause says the opposite of the answer
    ("depends", SAID),
    ("no_impact", SAID.replace("[S3", "[S4")),  # the words of a standard, not of the contract
    ("no_impact", SAID.replace("follow it at", "follow the lid at")),  # words that do not stand in the source
    ("no_impact", SAID.replace("[S3", "[S9")),
    ("no_impact", SAID.replace("cost to COMPANY [S3", "cost and no extension of time [S3")),  # time, on words that speak of cost only
    ("no_impact", "It applies at no additional cost to COMPANY [S3]."),  # no words quoted
    ("no_impact", "It applies at no additional cost to COMPANY."),
    ("contractor", 'The stricter lid governs, so CONTRACTOR pays [S1 "Every invented lid shall be at least 900 mm wide"].'),
])  # fmt: skip
def test_without_such_words_it_stays_open(answer, text):
    got = D.settled(_sheet(answer, text), SOURCES)
    assert got["cost"]["text"] == f"{K.COST_OPEN}." and got["cost"]["answer"] == "depends" and got["notes"][0].startswith(D.COST_WAS)


@pytest.mark.parametrize("quote", [
    "The price of the lid includes all of its bolts", "The higher document governs", "COMPANY may select the lid", "The schedule of lids is attached", "CONTRACTOR shall submit its costs within 14 days"])  # fmt: skip
def test_words_on_a_price_or_on_precedence_decide_nothing(quote):
    assert not any(K.clause_decides(answer, "It is at no cost.", quote) for answer in ("no_impact", "contractor", "company"))


def test_the_letter_says_it_and_a_person_still_confirms_it():
    sheet = _sheet()
    letter = {**LETTER, "evaluation": ["There is no conflict.", *LETTER["evaluation"]], "position": {"proposal": SAID, "basis": "terms"}}
    letter["carried"] = [*(c for c in LETTER["carried"] if c["id"] != "K"), {"id": "K", "sentences": [SAID], "answer": "no_impact"}, {"id": "C", "sentences": ["There is no conflict."], "answer": "none"}]
    reply = D.written("q", SOURCES, _asks(sheet, letter, letter)[1])
    assert "at no additional cost to COMPANY" in F.letter_part(F.assemble(reply)) and K.COST_OPEN not in reply
    assert json.loads(reply)["notes"] and any("cost" in reason.casefold() for reason in _held(reply))


def test_with_a_position_the_letter_asks_for_no_claim():
    sheet = _sheet()
    sheet["requests"] = [{**SHEET["requests"][0], "to_submit": ["Submit a separate cost claim.", "Send the lid list."]}]
    got = D.without_claims(D.settled(sheet, SOURCES))
    assert got["requests"][0]["to_submit"] == ["Send the lid list."] and any(D.ASIDE in n for n in got["notes"])
