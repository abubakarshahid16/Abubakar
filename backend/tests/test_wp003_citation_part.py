"""A citation whose part is no number ("Part XX" as a placeholder, "Part A") reads no part and never raises (1 Dec 2026: one such
citation in a paper emptied its whole list of documents before a review, so the review could not start). Invented values only."""

from __future__ import annotations

from app import standard_ids


def test_a_part_that_is_no_number_reads_no_part_and_never_raises():
    assert standard_ids._arabic("XX") is None
    assert standard_ids._arabic("A") is None
    assert (
        standard_ids._arabic("xiii") is None
    )  # outside the listed numerals: no part, never a guess


def test_the_listed_numerals_and_plain_numbers_read_as_before():
    assert standard_ids._arabic("II") == "2" and standard_ids._arabic("xii") == "12"
    assert standard_ids._arabic("3") == "3" and standard_ids._arabic("10") == "10"
    assert standard_ids._arabic(None) is None and standard_ids._arabic("") is None
