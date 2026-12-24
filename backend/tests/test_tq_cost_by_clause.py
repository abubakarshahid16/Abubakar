"""A contract clause that says who bears the cost gives the letter its position, held until a person confirms it; without one the position stays open. Invented text only."""

from __future__ import annotations

import pytest

from app import technical_query_auto as T
from app import technical_query_cost as K
from app import technical_query_decide as D
from app import technical_query_reply_format as F
from tests.test_tq_decide_first import (  # noqa: F401 - fixture
    LETTER,
    PROMPT,
    SHEET, WIDE,
    _asks,
    _held,
    _on,
)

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


def _letter_of(said: str) -> dict:
    """The writer's letter for `_sheet`, with its cost sentence as it worded it."""
    letter = {**LETTER, "evaluation": ["There is no conflict.", *LETTER["evaluation"]], "position": {"proposal": said, "basis": "terms"},
              "stances": [{**LETTER["stances"][0], "paragraph": 2}]}  # fmt: skip
    letter["carried"] = [*(c for c in LETTER["carried"] if c["id"] != "K"), {"id": "K", "sentences": [said], "answer": "no_impact"}, {"id": "C", "sentences": ["There is no conflict."], "answer": "none"}]
    return letter


def _written(said: str) -> dict:
    """That letter as a stored AI draft."""
    letter = _letter_of(said)
    return {"answer": F.assemble(D.written("q", SOURCES, _asks(_sheet(), letter, letter)[1])), "citations": [], "model": "m"}


def test_the_letter_says_it_and_a_person_still_confirms_it():
    draft = _written(SAID)
    assert "at no additional cost to COMPANY" in F.letter_part(draft["answer"]) and K.COST_OPEN not in draft["answer"]
    assert T.COST_REASON in T.approval_reasons(draft) and T.DECIDED_REASON not in T.approval_reasons(draft)


@pytest.mark.parametrize("said", [
    f"The design package holds the stricter lid, so this clause applies {MARK}.", f"CONTRACTOR takes the difference {MARK}.",
    f"The stricter lid was included in the design package. CONTRACTOR has to pay the difference {MARK}.", f"The stricter lid is within the design package. CONTRACTOR takes the cost difference {MARK}."])  # fmt: skip
def test_the_writers_own_wording_of_the_position_is_never_used(said):
    draft = _written(said)
    assert "at no additional cost to COMPANY" in F.letter_part(draft["answer"]) and said.split(" [")[0] not in draft["answer"]
    assert T.COST_REASON in T.approval_reasons(draft) and T.DECIDED_REASON not in T.approval_reasons(draft)


def test_a_condition_the_writer_put_into_the_replaced_sentence_is_seen_to_be_missing():
    sheet = _sheet()
    sheet["requests"] = [{**SHEET["requests"][0], "conditions": [f"The lid shall have two locks {WIDE}."]}]
    both = f"The lid shall have two locks {WIDE} and it applies at no additional cost to COMPANY {MARK}."
    letter = _letter_of(both)
    letter["carried"].append({"id": "R1.C1", "sentences": [both], "answer": "point"})
    draft = {"answer": F.assemble(D.written("q", SOURCES, _asks(sheet, letter, letter)[1])), "citations": [], "model": "m"}
    assert T.DECIDED_REASON in T.approval_reasons(draft) and "two locks" in draft["answer"]


def test_another_word_on_who_pays_elsewhere_in_the_letter_is_told():
    letter = _letter_of(SAID)
    other = f"COMPANY takes the difference {MARK}."
    letter["evaluation"] = [*letter["evaluation"], other]
    letter["position"] = None
    letter["carried"] = [*(c for c in letter["carried"] if c["id"] != "K"), {"id": "K", "sentences": [other], "answer": "no_impact"}]
    assert "COMPANY takes the difference" in D.written("q", SOURCES, _asks(_sheet(), letter, letter)[1]).split('"notes"')[1]


@pytest.mark.parametrize("said", [
    "The Time for Completion of the Works remains unchanged.", "There is no impact on the time for completion of the Works.", "There is no effect on the time to complete the Works."])  # fmt: skip
def test_a_position_on_the_time_of_the_works_is_held(said):
    assert K.unproved(said)
    assert T.approval_reasons({"answer": said, "model": "m"})


def test_a_sentence_decided_under_another_request_is_not_told_as_undecided():
    letter = _letter_of(SAID)
    kept = next(c["sentences"][0] for c in letter["carried"] if c["id"] == "R1")
    letter["carried"] = [*(c for c in letter["carried"] if c["id"] != "K"), {"id": "K", "sentences": [SAID, kept], "answer": "no_impact"}]
    assert D._with_decided_cost(D.settled(_sheet(), SOURCES), letter, letter["carried"])[2] == []


@pytest.mark.parametrize("said", [
    "The stricter lid was included in the design package. CONTRACTOR has to pay the difference", "The stricter lid is within the design package. CONTRACTOR takes the cost difference",
    "There is no additional cost to COMPANY. The lid is stricter"])  # fmt: skip
def test_a_position_in_two_sentences_stays_open(said):
    assert D.settled(_sheet("contractor", f"{said} {MARK}."), SOURCES)["cost"]["text"] == f"{K.COST_OPEN}."


def test_a_not_that_the_quoted_words_left_out_is_seen():
    source = SOURCES.replace(PAID, "CONTRACTOR shall not be entitled to a Change Order.")
    got = D.settled(_sheet("company", 'COMPANY bears the cost by a Change Order [S3 "be entitled to a Change Order"].'), source)
    assert got["cost"]["text"] == f"{K.COST_OPEN}."


@pytest.mark.parametrize(("answer", "said", "quote"), [
    ("company", "CONTRACTOR bears the cost", "COMPANY shall issue a Change Order"), ("no_impact", "COMPANY shall bear the additional cost", "at no additional cost to COMPANY"),
    ("no_impact", "There is no additional cost", "No additional time shall be granted"), ("no_impact", "There is no additional cost and no change to the Time for Completion", "at no additional cost to COMPANY"),
    ("company", "COMPANY bears the cost", "COMPANY may change the Work at any time by Change Order"), ("company", "COMPANY bears the cost", "CONTRACTOR shall request it through a Change Order"),
    ("contractor", "CONTRACTOR bears the cost", "at no additional cost to CONTRACTOR"), ("contractor", "CONTRACTOR bears the cost", "COMPANY shall supply the lid at its own expense"),
    ("contractor", "CONTRACTOR bears the cost", "CONTRACTOR bears no additional cost"), ("no_impact", "There is no additional cost", "COMPANY shall not refuse the additional costs"),
])  # fmt: skip
def test_the_sentence_and_its_words_have_to_say_the_same(answer, said, quote):
    assert not K.clause_decides(answer, said, quote)


def test_dates_that_do_not_move_are_a_position_that_a_person_confirms():
    assert K.unproved("This response is not a Change and gives no adjustment of the Critical Milestone Dates or the Scheduled Completion Date.")


@pytest.mark.parametrize("said", ["The design package holds the stricter lid, so this clause applies", "The stricter lid is within the CONTRACTOR's scope"])
def test_a_text_that_is_no_position_by_its_own_words_stays_open(said):
    assert D.settled(_sheet("contractor", f"{said} {MARK}."), SOURCES)["cost"]["text"] == f"{K.COST_OPEN}."


@pytest.mark.parametrize(("answer", "quote"), [
    ("company", "COMPANY shall not pay any additional cost"), ("company", "COMPANY shall not bear the cost"), ("company", "no adjustment shall be made by Change Order"),
    ("company", "COMPANY shall pay invoices within 30 days"), ("contractor", "CONTRACTOR shall not bear any additional costs"), ("no_impact", "CONTRACTOR shall not be liable for additional costs"),
    ("no_impact", "if there is no increase in cost COMPANY may approve"), ("no_impact", "not entitled to additional cost unless notice is given within 14 days"),
])  # fmt: skip
def test_the_other_party_or_a_condition_decides_nothing(answer, quote):
    assert not K.clause_decides(answer, "It is at no additional cost to COMPANY.", quote)


@pytest.mark.parametrize(("answer", "quote"), [
    ("no_impact", "at no cost to COMPANY"), ("no_impact", "without cost or schedule impact to COMPANY"), ("no_impact", "No Change Order shall be issued"), ("no_impact", "The Contract Price shall not be adjusted"), ("contractor", "all costs shall be borne by CONTRACTOR"),
    ("no_impact", "CONTRACTOR shall not be entitled to a Change Order"), ("contractor", "correct its design at its own expense"), ("company", "COMPANY shall issue a Change Order"),
    ("company", "COMPANY shall bear the additional cost"),
])  # fmt: skip
def test_the_usual_contract_wordings_decide(answer, quote):
    assert K.clause_decides(answer, "COMPANY bears the cost." if answer == "company" else "It is at no additional cost to COMPANY.", quote)


def test_a_part_of_the_contract_named_schedule_is_not_time():
    said = "The stricter lid of Schedule B 4.3 applies at no additional cost to COMPANY"
    assert K.clause_decides("no_impact", said, "at no additional cost to COMPANY")
    assert not K.clause_decides("no_impact", f"{said} and with no extension of time", "As Schedule B requires, at no additional cost to COMPANY")


def test_a_condition_beside_the_words_used_is_told_and_an_open_exception_keeps_it_open():
    more = SOURCES.replace(FREE + " " + PAID, FREE + " This does not apply if the lid is supplied by others.")
    got = D.settled(_sheet(), more)
    assert got["cost"]["text"] == SAID and got["notes"][0].startswith(D.COST_CONDITION) and "supplied by others" in got["notes"][0]
    still = {**_sheet(), "exceptions": [{"here": "open", "words": MARK, "text": "Nobody knows.", "clause": "2.2"}]}
    assert D.settled(still, SOURCES)["cost"]["text"] == f"{K.COST_OPEN}."


def test_a_position_given_as_a_list_is_told_as_a_sentence():
    assert D.settled(_sheet(text=[SAID]), SOURCES)["cost"]["text"] == SAID


def test_with_a_position_the_letter_asks_for_no_claim():
    sheet = {**_sheet("contractor"), "conflict": {"asked": True, "answer": "real", "text": "There is a conflict."}}
    sheet["requests"] = [{**SHEET["requests"][0], "to_submit": ["Submit a separate cost claim.", "Send the lid list."]}]
    got = D.without_claims(D.settled(sheet, SOURCES))
    assert got["requests"][0]["to_submit"] == ["Send the lid list."] and any(D.ASIDE in n for n in got["notes"])


def test_a_change_order_to_ask_for_stays_when_company_bears_it():
    sheet = _sheet("company", 'The other lid is settled by a Change Order [S3 "the difference is settled by a Change Order"].')
    sheet["requests"] = [{**SHEET["requests"][0], "to_do": ["Request a Change Order before the work starts."]}]
    assert D.without_claims(D.settled(sheet, SOURCES))["requests"][0]["to_do"] == ["Request a Change Order before the work starts."]


def test_the_words_beside_a_held_cost_never_say_a_named_clause_is_missing():
    from app import technical_query_checked as C

    why = dict(C._WHY)["cost"]
    assert "without a source" not in why and "no source" not in T.COST_REASON
    assert "its contract clause" in why and "its contract clause" in T.COST_REASON


def test_each_sentence_on_the_cost_is_judged_by_itself():
    reason = f"The lid layout is only indicative, so it is CONTRACTOR's own design work {WIDE}."
    got = D.settled(_sheet(text=f"{reason} {SAID}"), SOURCES)
    assert got["cost"]["text"] == SAID and f"{D.COST_BESIDE}{reason}" in got["notes"]
    timed = D.settled(_sheet(text=f"{SAID} There is no effect on the completion date."), SOURCES)
    assert timed["cost"]["text"] == f"{SAID} {D.TIME_LEFT_OPEN}" and K.unproved(SAID) and not K.unproved(D.TIME_LEFT_OPEN)


@pytest.mark.parametrize("more", [
    "COMPANY pays for the bolts.", "COMPANY funds the delay.", "The delay is compensated by COMPANY.", "This holds only for the first lid.", "CONTRACTOR is granted an extension of time.", "The completion date moves by two weeks.", "The completion date moves by not more than two weeks.", "The deadline is extended.", "CONTRACTOR is granted 14 additional days.", "COMPANY shall grant an extension of time by a Change Order.", "The bolts are at no extra charge.", "This holds unless the lid is supplied by others."])  # fmt: skip
def test_another_position_or_a_condition_beside_it_leaves_all_of_it_open(more):
    for text in (f"{SAID} {more}", f"{more} {SAID}"):
        assert D.settled(_sheet(text=text), SOURCES)["cost"]["text"] == f"{K.COST_OPEN}."


def test_costing_a_party_nothing_is_a_position():
    said = f"The lid costs COMPANY nothing in money {MARK}."
    assert K.unproved(said) and D.settled(_sheet(text=said), SOURCES)["cost"]["text"] == said


def test_a_position_with_the_time_left_open_is_whole_in_the_letter():
    said = f"{SAID} There is no effect on the completion date."
    letter = _letter_of(said)
    draft = {"answer": F.assemble(D.written("q", SOURCES, _asks(_sheet(text=said), letter, letter)[1])), "citations": [], "model": "m"}
    shown = F.letter_part(draft["answer"])
    assert "at no additional cost to COMPANY" in shown and D.TIME_LEFT_OPEN in shown and "completion date" not in shown
    assert T.COST_REASON in T.approval_reasons(draft) and T.DECIDED_REASON not in T.approval_reasons(draft)


def test_a_time_that_the_clause_covers_is_not_left_open_beside_it_and_an_open_exception_is_seen_in_any_sentence():
    duty = "CONTRACTOR shall check the lid design with no cost or schedule impact"
    source = SOURCES.replace(FREE, f"{duty}.", 1)
    said = f'There is no cost or schedule impact [S3 "{duty}"].'
    got = D.settled(_sheet(text=f"{said} The completion date is unchanged."), source)
    assert got["cost"]["text"] == said and any("completion date is unchanged" in n for n in got["notes"])
    still = {**_sheet(text=f"Clause 5.2.1 puts this on CONTRACTOR. {SAID}"), "exceptions": [{"here": "open", "clause": "5.2.1", "words": "", "text": ""}]}
    assert D.settled(still, SOURCES)["cost"]["text"] == f"{K.COST_OPEN}."


DUTY = "CONTRACTOR shall check and endorse the invented design and accept it as its own, without any cost and schedule impact."
OWN = "The lid is CONTRACTOR's own design work, so there are no grounds for a cost impact"


@pytest.mark.parametrize(("clause", "quote", "decided"), [
    (DUTY, "without any cost and schedule impact", True), (DUTY, DUTY.rstrip("."), True),
    (DUTY.replace("impact.", "impact to COMPANY."), "without any cost and schedule impact to COMPANY", True),
    (DUTY.replace(", without", ", unless COMPANY changes it, without"), "without any cost and schedule impact", False),  # a condition outside the quoted words
    (DUTY.replace("shall check", "shall not check"), "without any cost and schedule impact", False),
    ("Queries without any cost and schedule impact are answered in 14 days.", "without any cost and schedule impact", False),
    (DUTY, "accept it as its own", False),  # the quoted words do not speak of cost
    (f"Queries without any cost impact are answered first. {DUTY}", "without any cost impact", False),  # another sentence of the same source
])  # fmt: skip
def test_the_end_of_the_clause_is_read_with_its_whole_sentence(clause, quote, decided):
    sources = SOURCES.replace(f"{FREE} {PAID}\n\n[S4]", f"{clause}\n\n[S4]")
    got = D.settled(_sheet("contractor", f'{OWN} [S3 "{quote}"].'), sources)
    assert (got["cost"]["answer"] == "contractor") is decided, got["notes"][0]


FEED = "CONTRACTOR shall verify and complete the invented design{} without any cost and schedule impact{}."


@pytest.mark.parametrize("whole", [False, True])
@pytest.mark.parametrize("clause", [
    FEED.format(", excluding the lid data given by COMPANY,", ""), FEED.format("", ", but errors in COMPANY data are compensated by a Change Order"),
    FEED.format("", " and COMPANY shall bear the additional cost of errors in the lid data"), "COMPANY does not require that " + FEED.format("", ""),
    FEED.format(", apart from the hinges,", ""), FEED.format(", save for the hinges,", ""), FEED.format("", " when the difference is less than 5 percent"),
    "CONTRACTOR shall design the lid to let COMPANY add hinges without any cost and schedule impact.",
    "If COMPANY supplies the lid data:\n" + FEED.format("", "")])  # fmt: skip
def test_a_duty_with_a_limit_or_a_part_for_company_decides_nothing(clause, whole):
    sources = SOURCES.replace(f"{FREE} {PAID}\n\n[S4]", f"{clause}\n\n[S4]")
    quote = clause.split("\n")[-1].rstrip(".") if whole else "without any cost and schedule impact"
    assert D.settled(_sheet("contractor", f'{OWN} [S3 "{quote}"].'), sources)["cost"]["answer"] == "depends"


@pytest.mark.parametrize("clause", ["CONTRACTOR shall verify, without delay, the invented design without any cost impact.", "CONTRACTOR shall verify the lid in line with the project schedule without any cost impact."])
def test_time_in_another_part_of_the_clause_decides_no_time(clause):
    sources = SOURCES.replace(f"{FREE} {PAID}\n\n[S4]", f"{clause}\n\n[S4]")
    got = D.settled(_sheet("no_impact", 'There is no cost or schedule impact [S3 "without any cost impact"].'), sources)
    assert got["cost"]["answer"] == "depends"
