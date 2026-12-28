"""What code sees in the sentences of a letter (invented letters)."""

import pytest

from app import letter_sentences as S


@pytest.mark.parametrize("sentence", [
    "CONTRACTOR has no right to more time and bears the whole cost.", "COMPANY pays the invoice in full within 7 days.",
    "COMPANY orders no change, but CONTRACTOR may begin with the pump.", "COMPANY has no objection to the vendor.",
    "Any further user needs COMPANY's prior approval.", "It may bid."])  # fmt: skip
def test_a_firm_sentence_without_a_source_is_found(sentence):
    assert S.alone(f"The list was read. [S1]\n\n{sentence}") == [sentence]


@pytest.mark.parametrize("sentence", [
    "COMPANY pays the invoice in full within 7 days. [S1]", "COMPANY orders no change and accepts no request for more cost or time.",
    "COMPANY keeps its rights.", "[COMPANY to decide: approved or not approved]", "CONTRACTOR sends the data sheets.", "The work remains as it is.",
    "This letter approves nothing.", "COMPANY decides it at its sole discretion.", "The vendor stands in the Approved Vendors List.", "The vendor stands in the COMPANY Approved Vendors List.", "COMPANY refuses the visit. Clause 7.1 rules it. [S1]"])  # fmt: skip
def test_a_sentence_with_a_source_or_that_gives_nothing_away_is_not_named(sentence):
    assert S.alone(sentence) == []


def test_the_first_sentence_that_sums_up_a_marked_one_is_not_named_but_its_opposite_is():
    marked = "\n\n1. COMPANY does not approve the pump vendor before the audit report under 7.1. [S1]"
    assert S.alone(f"COMPANY does not approve the pump vendor.{marked}") == []
    assert S.alone(f"COMPANY approves the pump vendor.{marked}") == ["COMPANY approves the pump vendor."]


def test_what_went_and_what_came_is_said_and_the_same_in_other_words_is_not():
    first = "COMPANY agrees when CONTRACTOR sends the bond by 5 November 2031. COMPANY keeps its right to suspend under Clause 9.2. [S1]"
    second = "COMPANY agrees when the bond is sent by CONTRACTOR by 5 November 2031. [S1]\n\nCONTRACTOR may order the pump first. [S2]"
    went, came = S.compared(first, second)
    assert went == ["COMPANY keeps its right to suspend under Clause 9.2."] and came == ["CONTRACTOR may order the pump first."]
    assert S.weighty(went, came) == (went, came) and S.weighty(["COMPANY thanks for the visit."], ["COMPANY does not approve it."]) == ([], [])


def test_a_number_with_its_abbreviation_and_a_mark_behind_the_stop_stay_in_one_sentence():
    assert S.split("See No. 12 of the list. [S1] It stays.\nNext.") == ["See No. 12 of the list. [S1]", "It stays.", "Next."]


def test_a_permission_is_not_covered_by_the_source_of_the_next_sentence():
    assert S.alone("CONTRACTOR may deal with the vendor directly. Formal notices go to COMPANY. [S1]") == ["CONTRACTOR may deal with the vendor directly."]


def test_a_semicolon_inside_brackets_ends_no_sentence():
    assert S.alone("COMPANY approves the pump (type A; in steel). [S1]") == []


def test_an_initial_ends_no_sentence():
    assert S.split("Mr. G. Invented and Sr. Engineer B. Other may bid. It stays.") == ["Mr. G. Invented and Sr. Engineer B. Other may bid.", "It stays."]


@pytest.mark.parametrize(("first", "second"), [
    ("COMPANY keeps its right to suspend the work and to deduct the cost.", "COMPANY keeps its right to suspend. The work and the cost: COMPANY keeps its right to deduct."),
    ("Nothing.", "The work permit is asked for at the gate office."), ("Nothing.", "COMPANY may inspect the shop."),
    ("The firm may bid for pipes (not US made).", "The firm may bid for pipes."), ("CONTRACTOR shall hand in before the visit:", "Nothing.")])  # fmt: skip
def test_what_is_no_loss_and_no_new_permission(first, second):
    assert S.weighty(*S.compared(first, second)) == ([], [])


def test_a_lowest_level_that_goes_is_a_loss():
    assert S.weighty(["No inspection level may be lower than the one of the attachment."], [])[0]


@pytest.mark.parametrize("sentence", [
    "CONTRACTOR may work from 7 a.m. to 4 p.m. on Friday. [S1]", "COMPANY approves Pumps Co. Ltd. for the valves. [S1]", "COMPANY pays items 1 to 4 etc. and the rest. [S1]",
    "COMPANY pays per Sect. 7.1 in Jan. and Feb. 2031. [S1]", "COMPANY approves the pump; the bond is due then. [S1]", "COMPANY approves\nthe pump. [S1]",
    "COMPANY received the price list.", "The letter dated 5 May 2031 speaks of delay.", "In May 2031 the visit takes place.", "CONTRACTOR sends the approved drawing."])  # fmt: skip
def test_no_untrue_word_about_a_sentence(sentence):
    assert S.alone(sentence) == []


@pytest.mark.parametrize(("one", "other"), [
    ("CONTRACTOR sends the bond by 5 November 2031.", "CONTRACTOR sends the bond by 9 December 2031."), ("CONTRACTOR sends it within 14 days.", "CONTRACTOR sends it within 28 days."),
    ("COMPANY pays 10% of the test.", "COMPANY pays 90% of the test."), ("CONTRACTOR pays the cost of the test.", "COMPANY pays the cost of the test.")])  # fmt: skip
def test_another_date_quantity_or_payer_is_said(one, other):
    assert S.facts(one, other) == ([one], [other]) and S.facts(one, f"{one} [S1]") == ([], [])


def test_the_same_quantity_in_other_writing_is_no_change():
    assert S.facts("Within 14 (fourteen) days. At 10 % and USD 1,000.", "Within fourteen (14) days. At 10% and USD 1000.") == ([], [])


@pytest.mark.parametrize("sentence", [
    "The request for more time is refused.", "The work can go ahead.", "The deviation is granted.", "CONTRACTOR is free to use the other vendor.", "The completion date moves to 5 May 2032.",
    "COMPANY will settle the invoice this month.", "CONTRACTOR shall carry all costs.", "COMPANY confirms the appointment of the manager.", "The vendor is acceptable to COMPANY.",
    "CONTRACTOR shall proceed with the order.", "No payment is due.", "The request is declined."])  # fmt: skip
def test_a_position_is_found_whatever_its_subject(sentence):
    assert S.alone(f"The list was read. [S1]\n\n{sentence}") == [sentence]


@pytest.mark.parametrize("sentence", [
    "COMPANY refers to the letter of 4 November 2031.", "CONTRACTOR sends the data sheets first.", "COMPANY received the letter.", "This letter does not change the contract.", "CONTRACTOR shall also state the delivery date."])
def test_a_request_or_a_plain_fact_is_no_position(sentence):
    assert S.alone(f"The list was read. [S1]\n\n{sentence}") == []


FIRST = "COMPANY agrees when CONTRACTOR sends the pump data sheets first. [S1] The pump is ordered only after the approval of COMPANY."


@pytest.mark.parametrize(("old", "new"), [
    ("first. [S1]", "first, and CONTRACTOR may order the pump. [S1]"), ("agrees when", "agrees and"), ("agrees when CONTRACTOR sends", "does not agree until CONTRACTOR sends"), ("only after", "before"),
    ("CONTRACTOR sends", "COMPANY sends"), ("sheets first", "sheets later")])  # fmt: skip
def test_a_sentence_that_stays_and_turns_on_something_else_is_said(old, new):
    second = FIRST.replace(old, new)
    ((was, now),) = S.turned(FIRST, second)
    assert was != now and now in S._plain(second)


@pytest.mark.parametrize("second", [
    FIRST, FIRST.replace("agrees when CONTRACTOR sends", "agrees once CONTRACTOR has sent"), FIRST.replace("[S1]", "[S2]"),
    "The pump is ordered only after the approval of COMPANY. COMPANY agrees when CONTRACTOR first sends the pump data sheets. [S1]"])  # fmt: skip
def test_the_same_condition_in_other_words_or_another_order_is_not_said(second):
    assert S.turned(FIRST, second) == []


@pytest.mark.parametrize("came", ["CONTRACTOR is free to start the work.", "The order goes ahead now.", "COMPANY waives the test.", "CONTRACTOR is not required to send the bond."])
def test_a_new_leave_in_any_words_is_said(came):
    assert S.weighty(*S.compared(FIRST, f"{FIRST}\n\n{came}")) == ([], [came])


def test_the_items_of_a_list_that_a_line_asks_for_are_no_positions_but_one_that_pays_is():
    text = "The list was read. [S1]\n\nCONTRACTOR sends for each person:\n- current position and duties;\n- years at the firm.\n- pays the test.\n\nThe vendor is acceptable."
    assert S.alone(text) == ["- pays the test.", "The vendor is acceptable."]


def test_a_choice_that_became_an_answer_is_said_and_an_added_only_is_not():
    assert S.turned("Second pass for the site: [COMPANY to decide: issued or not].", "The second pass for the site is issued.")
    assert S.turned("The bond is due under Article 5.", "The bond is due under Article 5 only.") == [] and S.turned("Only the pump of type A is bought.", "The pump of type A is bought.")
    assert S.turned("The visit stands: [COMPANY to decide: yes or no], from [COMPANY to fill in: date].", "The visit stands, from [COMPANY to fill in: date].")
    assert S.turned("The visit follows the list (COMPANY's letter 12).", "The visit follows the list of COMPANY's letter 12.") == []


def test_a_letter_named_in_brackets_is_no_place_to_fill_in_and_a_lettered_item_is_one_of_the_list():
    assert S.alone("Read. [S1]\n\nThe deviation is granted (COMPANY's letter 12).") == ["The deviation is granted (COMPANY's letter 12)."]
    assert S.alone("Read. [S1]\n\nCONTRACTOR sends:\n(a) current duties;\nb) years at the firm.") == []


@pytest.mark.parametrize("sentence", [
    "- the night shift is accepted.", "- the standby crane is free of charge.", "a) the delay is approved.", "- the claim is rejected.", "The method statement received on 3 May is approved.",
    "CONTRACTOR shall submit the plan and can start on Monday.", "CONTRACTOR shall submit the plan and COMPANY will reimburse it."])  # fmt: skip
def test_a_plain_word_for_leave_or_money_is_hidden_by_nothing(sentence):
    assert S.alone(f"The list was read. [S1]\n\nCOMPANY replies as follows:\n{sentence}")


@pytest.mark.parametrize("came", [
    "COMPANY keeps its rights and accepts the new paint vendor.", "CONTRACTOR shall submit the invoice and COMPANY will issue the payment.", "COMPANY will issue the certificate that is named in the plan.",
    "COMPANY will provide the crane and issue the permit."])  # fmt: skip
def test_a_new_promise_beside_a_right_or_a_request_is_said(came):
    assert S.weighty([], [came])[1] == [came]


@pytest.mark.parametrize(("one", "other"), [("The test is done at CONTRACTOR's cost.", "The test is done at COMPANY's cost."), ("The longer date for the pump is refused.", "The longer date for the pump is granted.")])
def test_who_pays_and_a_refusal_that_became_a_yes_are_said(one, other):
    assert S.turned(one, other) == [(one, other)]


def test_two_very_long_letters_are_compared_in_time():
    import time

    one = " ".join(f"COMPANY accepts item {n} when CONTRACTOR sends paper {n * 7} of the pump list." for n in range(800))
    began = time.monotonic()
    S.turned(one, one.replace("when", "and"))
    assert time.monotonic() - began < 5


def test_a_name_that_became_a_place_to_confirm_is_said():
    assert S.turned("The visit is led by Mr. Invented of the pump team.", "The visit is led by [COMPANY to confirm: A or B] of the pump team.")


@pytest.mark.parametrize(("first", "second"), [
    ("The crane is moved only once the ground is tested.", "The crane is moved next week."), ("COMPANY agrees to the plan.", "COMPANY regrets the plan."), ("Use the second gate.", "Use the third gate."),
    ("The night shift needs a pass.", "The night shift needs a pass, and the day shift needs none."), ("The wall is 1.5 m.", "The wall is 15 m."), ("The limit is +5.", "The limit is -5.")])  # fmt: skip
def test_every_sentence_that_is_not_the_same_is_listed_whatever_its_words(first, second):
    same = "The visit goes on. [S1]"
    assert S.differs(f"{same}\n\n{first} [S2]", f"{same}\n\n{second} [S3]") == ([first], [second])
    assert S.differs(f"{first} {same}", f"{first}\n{same.replace('[S1]', '[S4]')}") == ([], [])


def test_sentences_that_change_places_and_one_said_once_less_are_listed():
    one = "COMPANY approves:\n1. The crane.\nCOMPANY refuses:\n1. The barge."
    went, came = S.differs(one, one.replace("crane", "x").replace("barge", "crane").replace("x", "barge"))
    assert went and came
    assert S.differs("It holds. We agree. It holds.", "It holds. We agree.") == (["It holds."], [])
