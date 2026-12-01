"""Unquoted sentences that state no fact about a source are not dropped as 'a figure, code or abbreviation with no quoted source' (blind
CFC benchmark, 1 Dec 2026: replies lost half their points and started mid-list): item labels, contract role words, and identifiers the
question itself contains. A real value, unit, clause number or code still needs its quote. Invented values only."""

from __future__ import annotations

from app.answer_structure import checkable


def test_item_labels_role_words_and_the_questions_own_identifiers_are_not_facts():
    q = "Please confirm items 1 to 3 for invented query ZQ-TQ-00042 and drawing ZQ-DWG-0007."
    assert not checkable("Item 2 (invented line sizing)**", q)
    assert not checkable("Items 1, 3 and 4 (invented subjects)", q)
    assert not checkable(
        "COMPANY confirms that CONTRACTOR shall follow the approved procedure.", q
    )
    assert not checkable("The documents provided do not mention ZQ-DWG-0007.", q)


def test_a_value_a_unit_a_clause_or_a_code_still_needs_its_quote():
    q = "Please confirm item 1 for invented query ZQ-TQ-00042."
    assert checkable("The design pressure is 19 barg.", q)
    assert checkable("Clause 7.1 requires a hydrotest.", q)
    assert checkable("Use API 2000 for the venting.", q)
    assert checkable(
        "COMPANY requires the ZQ-STD-0100 coating.", q
    )  # a code the question does not contain
    assert checkable("Item 2 needs 3 sets.", q)  # the label goes, the figure stays


def test_a_plain_number_or_an_acronym_from_the_question_is_still_a_fact():
    q = "Is the invented design pressure 19 barg for the MEG unit, item 1?"
    assert checkable("The design pressure is 19 barg.", q)
    assert checkable("The MEG unit is covered.", q)
