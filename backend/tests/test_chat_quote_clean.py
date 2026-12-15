"""A chat answer whose quotes the quote check could not find never leaves a broken sentence (found on live, 15 Dec 2026: "It names,,,,
and." in 5 of 20 answers: the quotes WERE the sentence's nouns and were cut out). Invented passages only.

  C1 a quote that is part of the sentence keeps its words, without quotation marks, labelled "(quote not found in the source -
     to be checked)" in place; no doubled separator, no dangling conjunction;
  C2 a quote that was found, in a sentence that failed for another reason, keeps its words with no label;
  C3 a quote that is evidence after a finished clause or after a lead-in ("as stated in") goes as before;
  C4 the clean-up never adds words of its own and is linear on 50,000 spaces and 50,000 commas.
"""

from __future__ import annotations

import time

import pytest

from app import answer, answer_sections
from tests.test_w19_p9_3_evidence_labels import check

LABEL = answer_sections.QUOTE_NOT_FOUND
P = [
    {"text": "The ZQ-7 skid holds the feed pump, the booster pump and the dosing pump.", "document_id": "doc-zq-9",
     "page_start": 2, "page_end": 2},
]  # fmt: skip


def test_c1_a_quote_in_the_sentence_keeps_its_words_labelled_never_dangling_punctuation():
    clean = check(
        'The skid names [S1 "the cooling fan"], [S1 "the lube pump"], [S1 "the filter"] and [S1 "the heater"].',
        P,
    )[0]
    assert ",," not in clean and ", and." not in clean and " and." not in clean
    assert clean == (
        f"The skid names the cooling fan {LABEL}, the lube pump {LABEL}, the filter {LABEL} and the heater {LABEL}."
    )
    assert (
        '"' not in clean and "“" not in clean and "[S1" not in clean
    )  # never shown as the document's words


def test_c1_a_bullet_that_is_only_a_missing_quote_keeps_it_labelled():
    assert (
        check('- [S1 "the cooling fan of the ZQ-7 skid"]', P)[0]
        == f"- the cooling fan of the ZQ-7 skid {LABEL}"
    )


def test_c2_a_found_quote_in_a_failed_sentence_keeps_its_words_unlabelled():
    clean = check(
        'The skid holds 4 pumps: [S1 "the feed pump"], [S1 "the booster pump"] and [S1 "the spare pump"].',
        P,
    )[0]
    assert (
        clean
        == f"The skid holds 4 pumps: the feed pump, the booster pump and the spare pump {LABEL}."
    )


@pytest.mark.parametrize(
    "given, want",
    [
        (
            'The skid holds a spare pump [S1 "a spare pump on the skid"].',
            "The skid holds a spare pump.",
        ),
        (
            'The skid holds a spare pump as stated in [S1 "a spare pump on the skid"].',
            "The skid holds a spare pump.",
        ),
        (
            'The skid holds a spare pump (see [S1 "a spare pump on the skid"]).',
            "The skid holds a spare pump.",
        ),
    ],
)
def test_c3_evidence_after_a_finished_clause_goes_as_before(given, want):
    assert check(given, P)[0] == want


def test_c4_the_clean_up_adds_no_words_and_tidies_what_is_left():
    cite = answer._QUOTED_CITATION
    assert (
        answer_sections.without_citations("It names [S9], [S9] and [S9].", cite)
        == "It names."
    )
    assert (
        answer_sections.without_citations("- , [S9] the pump runs.", cite)
        == "- the pump runs."
    )
    assert (
        answer_sections.without_citations("Pumps A,, B ; ; and C.", cite)
        == "Pumps A, B; and C."
    )


@pytest.mark.parametrize(
    "line",
    [
        " " * 50_000 + "x",
        "," * 50_000,
        "," * 50_000 + "x",
        " ," * 25_000 + "x",
        "and" + " " * 50_000 + "x",
    ],
)
def test_c4_linear_on_long_runs(line):
    started = time.perf_counter()
    answer_sections.without_citations(line, answer._QUOTED_CITATION)
    answer_sections.without_citations(
        'names [S1 "' + line[:1000] + '"]' + line,
        answer._QUOTED_CITATION,
        found=lambda m: False,
    )
    assert time.perf_counter() - started < 0.2
