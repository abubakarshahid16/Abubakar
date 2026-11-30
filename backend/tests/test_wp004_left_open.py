"""A stated value or a statement of who acts is never read as "left open by the vendor" (1 Dec 2026, found by two scored reviews
of invented papers: an insurance amount and a signed record, both compliant, were labelled "left open"). Invented values only."""

from __future__ import annotations

import pytest

from app import blank_markers as B


@pytest.mark.parametrize("text", [
    "11 Insurance: the supplier shall hold liability insurance of 2.5 million USD.",
    "The invented supplier will hold the certificates for five years",
    "15 Records: the test record shall be signed by the contractor and by the company witness.",
    "The record is signed by the contractor",
    "Drawings approved by the vendor",
    "The contractor shall submit the record within 7 days",
])  # fmt: skip
def test_a_sentence_that_states_a_value_or_who_acts_leaves_nothing_open(text):
    assert B.value_left_open(text) is False


@pytest.mark.parametrize("text", [
    "Noise level of the invented item: to be advised by the vendor later",
    "Set pressure: By Contractor",
    "Rated capacity: by vendor",
    "Design pressure: 25 bar gauge (HOLD)",
    "Set pressure: HOLD",
    "Design code: as per Code",
    "Flow: TBA",
])  # fmt: skip
def test_a_value_really_left_open_is_still_read_as_open(text):
    assert B.value_left_open(text) is True


def test_a_figure_beside_a_who_supplies_note_is_still_a_stated_figure():
    assert B.value_left_open("Set pressure: 345 psig (By Contractor)") is False
    assert B.is_provisional_figure("Set pressure: 345 psig (By Contractor)") is True
