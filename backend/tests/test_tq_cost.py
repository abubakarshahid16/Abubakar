"""Who pays is never concluded from a technical decision (owner, 23 Dec 2026). Invented words only."""

import pytest

from app import answer as A
from app import technical_query_auto as T
from app import technical_query_cost as K
from app import technical_query_decide as D
from app import technical_query_letter as L

LID = {"label": "S1", "document_id": "d1", "page_start": 1, "page_end": 1, "document_title": "Lids",
       "text": "The lid shall have eight bolts. The price of the lid includes all of its bolts."}  # fmt: skip
TECH, PRICE = "\u201cThe lid shall have eight bolts\u201d", "\u201cThe price of the lid includes all of its bolts\u201d"


@pytest.mark.parametrize("words", [
    "The contractor bears the cost.", "This is for the CONTRACTOR's account.", "CONTRACTOR shall do this at its own expense.", "This does not affect cost or schedule.",
    "The CONTRACT price remains unchanged.", "The lid is within the lump sum.", "The change is cost neutral.", "No time extension is given.", "There is no cost or schedule impact.",
    "The lid is fitted at no additional cost to COMPANY."])  # fmt: skip
def test_a_cost_position_is_seen_however_it_is_worded(words):
    assert K.unproved(words) and K.unproved(f"{words[:-1]} {TECH} [S1].")  # words on the lid alone prove nothing about who pays
    assert not K.unproved(f"{words[:-1]} {PRICE} [S1].")
    said = L.split({"answer": f"The lid has eight bolts. {words}", "citations": [], "model": "m"}, [])
    assert any(e["flag"] and e["why"] == L.COST_WHY for e in said["evidence"])
    assert T.COST_REASON in T.approval_reasons({"answer": f"The lid has eight bolts {TECH} [S1]. {words}", "citations": [], "model": "m"})


@pytest.mark.parametrize("words", ["The coating schedule stays.", "The pipe is schedule 80.", "Schedule A governs.", "The lid carries the load.", "No bolt is needed.", f"{K.COST_OPEN}."])
def test_other_words_are_no_cost_position(words):
    assert not K.states(words)


def test_the_neutral_sentence_takes_no_position_so_nothing_asks_for_its_source():
    text = f"1. The lid shall have eight bolts [S1].\n2. {K.COST_OPEN}."
    with A.query_material("Which lid?", ""):
        shown = A.verify_claims(text, [LID], question="Which lid?", label_failed=True)[0]
    line = next(ln for ln in shown.splitlines() if K.COST_OPEN in ln)
    assert line.strip(" 2.") == K.COST_OPEN
    assert not any(e["flag"] for e in L.split({"answer": f"{K.COST_OPEN}.", "citations": [], "model": "m"}, [])["evidence"])
    assert T.COST_REASON not in T.approval_reasons({"answer": f"{K.COST_OPEN}.", "citations": [], "model": "m"})


def test_a_cost_the_ai_calls_not_needed_is_not_let_through():
    sheet = {"conflict": {"asked": False}, "requests": [], "notes": [], "cost": {"needed": False, "answer": "contractor", "text": "The contractor bears the cost."}}
    got = D.settled(sheet)
    assert got["cost"]["text"] == f"{K.COST_OPEN}." and "bears the cost" in got["notes"][0]
    kept = D.settled({**sheet, "cost": {"needed": False, "answer": "no_impact", "text": "", "notice": ["Within 14 days."]}})
    assert "Within 14 days." in kept["notes"][0]
