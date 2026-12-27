"""What code sees in the sentences of a letter (invented letters)."""

import pytest

from app import letter_sentences as S


@pytest.mark.parametrize("sentence", [
    "CONTRACTOR has no right to more time and bears the whole cost.", "COMPANY pays the invoice in full within 7 days.",
    "COMPANY orders no change, but CONTRACTOR may begin with the pump.", "COMPANY has no objection to the vendor."])  # fmt: skip
def test_a_firm_sentence_without_a_source_is_found(sentence):
    assert S.alone(f"The list was read. [S1]\n\n{sentence}") == [sentence]


@pytest.mark.parametrize("sentence", [
    "COMPANY pays the invoice in full within 7 days. [S1]", "COMPANY orders no change and accepts no request for more cost or time.",
    "COMPANY keeps its rights.", "[COMPANY to decide: approved or not approved]", "CONTRACTOR sends the data sheets.", "The work remains as it is."])  # fmt: skip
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
