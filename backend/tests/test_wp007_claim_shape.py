"""Unquoted sentences that state no fact about a source are not dropped as 'a figure, code or abbreviation with no quoted source' (blind
CFC benchmark, 1 Dec 2026), and everything that IS a fact still is (reviewer probes on 96b892f0). Invented values only."""

from __future__ import annotations

import pytest

from app.answer_structure import checkable

Q = "Please confirm items 1 to 3 for invented query ZQ-TQ-00042 and drawing ZQ-DWG-0007. Can we use SS316L at 19barg per API-610?"


@pytest.mark.parametrize("sentence", [
    "**Item 2 (invented line sizing)**", "Items 1, 3 and 4:", "Request No. 3", "Item 2", "**Items 1–3 (invented subjects)**",
    "COMPANY confirms that CONTRACTOR shall follow the approved procedure.", "COMPANY's position is unchanged.",
    "The documents provided do not mention ZQ-DWG-0007.", "ZQ-TQ-00042 is not found in the sources.",
])  # fmt: skip
def test_structure_role_words_and_named_documents_in_absence_sentences_are_not_facts(
    sentence,
):
    assert not checkable(sentence, Q)


@pytest.mark.parametrize("sentence", [
    "The design pressure is 19 barg.", "Clause 7.1 requires a hydrotest.", "Use API 2000 for the venting.",
    "COMPANY requires the ZQ-STD-0100 coating.", "Item 2 needs 3 sets.", "Item 2 - 3 sets are required.", "Item 4, 10 spares are required.",
    "The relief set point 5 barg is required.", "Flash point 60 C minimum.", "COMPANY accepts SS316L.", "Design pressure is 19barg.",
    "API-610 applies.", "ZQ-DWG-0007 shows the layout.", "**Item 2 (per API 2000)**", "The MEG unit is covered.",
    "COMPANY-STD applies.",
])  # fmt: skip
def test_a_value_unit_clause_grade_standard_code_or_acronym_still_needs_its_quote(
    sentence,
):
    assert checkable(sentence, Q)


def test_without_a_question_nothing_from_a_question_is_set_aside():
    assert checkable("The documents provided do not mention ZQ-DWG-0007.", None)
    assert not checkable("COMPANY confirms the procedure.", None)


@pytest.mark.parametrize("sentence", [
    "ZQ-DWG-0007 is not mentioned, so ZQ-DWG-0007 governs.", "ZQ-DWG-0007 is not in the scope of CONTRACTOR.",
    "ZQ-DWG-0007 does not include an exemption for hydrotest.",
])  # fmt: skip
def test_a_claim_about_a_named_document_is_still_a_fact(sentence):
    """Reviewer A on ed5f9761: only a named document that is itself said to be missing is set aside."""
    assert checkable(sentence, Q)
