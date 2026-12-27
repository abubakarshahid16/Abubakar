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
    "The new lid is at the cost of CONTRACTOR.", "No time is added.", "CONTRACTOR accepted the lid without any cost and schedule impact.", "The extra lid is for CONTRACTOR to fund.", "The lids are paid by the CONTRACTOR.",
    "The contractor bears the cost.", "This is for the CONTRACTOR's account.", "CONTRACTOR shall do this at its own expense.", "This does not affect cost or schedule.",
    "The CONTRACT price remains unchanged.", "The lid is within the lump sum.", "The change is cost neutral.", "No time extension is given.", "There is no cost or schedule impact.",
    "The lid is fitted at no additional cost to COMPANY.", "CONTRACTOR is responsible for all costs.", "All costs are the CONTRACTOR's responsibility.",
    "The CONTRACTOR bears all associated costs.", "The CONTRACTOR covers the cost.", "The costs lie with the CONTRACTOR.", "This is at the CONTRACTOR's risk and cost.",
    "The bolts are included in the CONTRACT price.", "COMPANY will not pay for the additional bolts.", "The bolts are given free of charge.", "The project schedule is unaffected.",
    "The schedule remains unchanged.", "Costs will not increase.", "The completion date does not change.", "There is no delay to the project.", "This is not a variation.",
    "This does not constitute a change to the CONTRACT."])  # fmt: skip
def test_a_cost_position_is_seen_however_it_is_worded(words):
    assert K.unproved(words) and K.unproved(f"{words[:-1]} {TECH} [S1].")
    assert K.unproved(f"{words[:-1]} {PRICE} [S1].")  # words on a price do not show who pays here: a person confirms it
    said = L.split({"answer": f"The lid has eight bolts. {words}", "citations": [], "model": "m"}, [])
    assert any(e["flag"] and e["why"] == L.COST_WHY for e in said["evidence"])
    assert T.COST_REASON in T.approval_reasons({"answer": f"The lid has eight bolts {TECH} [S1]. {words}", "citations": [], "model": "m"})


@pytest.mark.parametrize("words", ["The coating schedule stays.", "The pipe is schedule 80.", "Schedule A governs.", "The lid carries the load.", "No bolt is needed.", "The wind load is borne by the base plate.",
    "The pump shall not be changed and the price list shall be sent.", "No change to the schedule of rates is asked.",
    "CONTRACTOR shall submit the lid drawing without delay.", "This reply does not decide any cost or schedule impact.", f"Item 2: {K.COST_OPEN}.", f"{K.COST_OPEN}.",
    "Any cost or schedule impact is not confirmed by this reply."])  # fmt: skip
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


@pytest.mark.parametrize("answer", ["no_impact", "contractor", "company"])
def test_a_position_with_contract_words_on_a_price_is_the_engineers_too(answer):
    got = D.settled({"conflict": {"asked": True}, "requests": [], "notes": [], "cost": {"needed": True, "answer": answer, "text": 'As put [S1 "The price of the lid includes all of its bolts"].'}})
    assert got["cost"]["text"] == f"{K.COST_OPEN}." and "The price of the lid" in got["notes"][0]


def test_a_cost_the_ai_calls_not_needed_is_not_let_through():
    sheet = {"conflict": {"asked": False}, "requests": [], "notes": [], "cost": {"needed": False, "answer": "contractor", "text": "The contractor bears the cost."}}
    got = D.settled(sheet)
    assert got["cost"]["text"] == f"{K.COST_OPEN}." and "bears the cost" in got["notes"][0]
    kept = D.settled({**sheet, "cost": {"needed": False, "answer": "no_impact", "text": "", "notice": ["Within 14 days."]}})
    assert "Within 14 days." in kept["notes"][0]


@pytest.mark.parametrize("words", ["so there is no cost or schedule impact", "and all costs are the CONTRACTOR's responsibility", "at no additional cost to COMPANY"])
def test_a_technical_quote_behind_a_cost_position_is_shown_and_holds_approval(words):
    """The quotation was dropped where the sentence says its words itself, and nothing told that it speaks of the lid alone (review of 23 Dec 2026)."""
    with A.query_material("Which lid?", ""):
        shown = A.verify_claims(f'1. The lid shall have eight bolts, {words} [S1 "The lid shall have eight bolts"].', [LID], question="Which lid?", label_failed=True)[0]
        proved = A.verify_claims('1. The bolts are included in the price of the lid [S1 "The price of the lid includes all of its bolts"].', [LID], question="Which lid?", label_failed=True)[0]
    assert T.COST_REASON in T.approval_reasons({"answer": shown, "citations": [], "model": "m"})
    assert T.COST_REASON in T.approval_reasons({"answer": proved, "citations": [], "model": "m"})


def test_a_refusal_stays_open_while_its_clause_has_an_exception_nobody_settled():
    mark = '[S1 "The lid shall have eight bolts"]'
    ask = {"items": [1], "asks": "Two lids?", "kind": "asks_company", "stance": "not_accepted", "decision": f"Two lids are not accepted {mark}.", "their_reasons": f"The lid list does not allow it {mark}.",
           "conditions": ["The lid is red."], "to_do": [{"text": "Take the second lid off the drawing.", "is": D.DO}], "to_submit": ["The lid list."]}  # fmt: skip
    sheet = {"exceptions": [{"clause": "LID-1 4.2", "words": "except as required by this paper", "here": "open", "text": f"No clause seen {mark}."}], "requests": [ask, {**ask, "stance": "confirmed"}],
             "conflict": {"asked": True, "answer": "none", "text": f"There is no conflict {mark}."}, "notes": "Compare the lids."}  # fmt: skip
    got = D.kept_open(sheet)
    first, second = got["requests"]
    assert (first["stance"], first["decision"], first["to_do"], first["conditions"], first["their_reasons"]) == ("not_yet_confirmed", f"{D.NOT_YET} {mark}.", [{"text": D.WAIT, "is": D.DO}], ["The lid is red."], [])
    assert second["stance"] == "confirmed" and got["conflict"]["answer"] == "either_way"
    assert "Two lids are not accepted" in got["notes"][0] and "Take the second lid off" in got["notes"][0] and got["notes"][-1] == "Compare the lids."
    for here in ("does_not_change_it", "applies", "paper_not_held"):
        settled = {**sheet, "exceptions": [{**sheet["exceptions"][0], "here": here}]}
        assert D.kept_open(settled) is settled
    other = {**sheet, "exceptions": [{"clause": "LID-9 7.7", "words": 'except red ones [S4 "except the red ones here"]', "here": "open"}]}
    assert D.kept_open(other) is other


@pytest.mark.parametrize("words", ["Late lids are not a basis for delay.", "The waiver time shall not be a basis for delay.", "The contractor pays for this.", "The completion date moves by two weeks.",
    "The price is adjusted.", "This is a change in scope.", "Submit the second lid at no additional cost.", "There is no cost impact, while the schedule impact is not yet decided.", "CONTRACTOR is not entitled to extra cost although the time effect is not yet assessed.",
    "This reply does not decide the price but CONTRACTOR's claim for extension of time is rejected.", "CONTRACTOR shall provide the lid and COMPANY will reimburse the additional cost.", "CONTRACTOR to provide the spare lid, with compensation due from COMPANY.",
    "Provide the lid under a change order.", "The schedule of works has no impact.", "No position is given on the price, however CONTRACTOR's claim is rejected.", "The programme is not affected.", "There is no delay to the programme.",
    "No extension is granted.", "The CONTRACTOR shall pay.", "The completion date is maintained.", "The financial consequences rest with CONTRACTOR.", "COMPANY funds the extra lids.", f"{K.COST_OPEN}, but there is no impact.", f"{K.COST_OPEN}, but CONTRACTOR shall absorb it.", f"{K.COST_OPEN}; no extension applies.", f"{K.COST_OPEN}, and nothing extra is owed.", "Cost impact is not confirmed by this reply, but CONTRACTOR shall absorb it.",
    "Schedule impact is not decided by this reply, but the finish date is unchanged.", "The impact testing will not delay the works.", "The impact load change gives no extension.", "CONTRACTOR shall bear the extra cost study.",
    "CONTRACTOR is entitled to the payment schedule.", "Any cost or schedule impact is not confirmed by this reply, but CONTRACTOR shall bear it.", "CONTRACTOR shall submit its claim and is not entitled to extra cost."])  # fmt: skip
def test_the_positions_the_stored_replies_worded_otherwise_are_seen(words):
    assert K.states(words)


@pytest.mark.parametrize("words", ["The contractor raised no claim, so no cost position is given.", "Item 2: CONTRACTOR shall submit any claim with its contractual basis and proof of timely notice.",
    "CONTRACTOR shall submit any claim with its contractual basis and proof of timely notice for COMPANY's separate review."])  # fmt: skip
def test_a_request_for_a_figure_or_a_claim_decides_nothing(words):
    assert not K.states(words)


def test_a_long_line_of_signs_takes_no_time():
    import time

    start = time.monotonic()
    for sign in "-.* ,;":
        assert not K.states(sign * 40_000) and not K.states("The lid is red" + sign * 40_000 + "x")
    assert time.monotonic() - start < 8


def test_the_open_cost_sentence_never_contradicts_words_on_cost_above_it():
    import json

    from app.technical_query_reply_format import assemble

    def reply(said):
        return assemble(json.dumps({"evaluation": [said], "resolution": ["Use the round lid [S1]."], "position": {"proposal": f"{K.COST_OPEN}.", "basis": "Book"}}))

    beside = reply("The CONTRACT asks for this at no additional cost [S1].")
    assert K.COST_OPEN_BESIDE in beside and K.COST_OPEN not in beside
    assert K.is_open(f"2. {K.COST_OPEN_BESIDE}.") and not K.states(f"{K.COST_OPEN_BESIDE}.") and K.states(f"{K.COST_OPEN_BESIDE}, but CONTRACTOR shall pay.")
    plain = reply('The lid is round [S1 "at no additional cost"].')
    assert K.COST_OPEN in plain and K.COST_OPEN_BESIDE not in plain
