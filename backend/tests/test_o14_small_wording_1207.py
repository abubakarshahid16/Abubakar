"""Small wording follow-ups of 7 Dec 2026 (invented values only: XW pump ZQ-100, ZQ-SPEC-1). Wording and counts only: no verdict, no sending."""

from __future__ import annotations

import sqlite3

import pytest

from app import aim_review_book_why as W
from app import aim_review_sheet as SH
from app import chat_contracts, chat_original_pages
from app.aim_review import QUOTE_NOT_FOUND, comment_bar
from app.aim_review import listed_papers as LP
from tests.test_aim_listed_papers import (  # noqa: F401  (the fixture and helpers of the listed-papers tests)
    BOOKS,
    CALC,
    DS,
    SPEC,
    _run,
    _shown,
    world,
)


def _run_record(world, run_id, allowed, shown_extra=()):
    _shown(world, run_id, set(allowed) | set(shown_extra))
    r, _m = _run(world, run_id, allowed)
    return {"run_id": run_id, "paper_document_id": DS, "listed_papers": r.listed_papers}, r


# ------------------------------------------------------------------ item 1: listed papers


def test_one_other_paper_is_counted_apart_with_a_singular_verb(world):
    run, _ = _run_record(world, "run_sw_1", BOOKS | {SPEC})
    sentence = W.listed_and_used(world, run, sorted(BOOKS))["sentence"]
    assert "the 1 other paper listed is counted apart" in sentence
    assert "are counted apart" not in sentence


def test_two_other_papers_are_counted_apart_with_a_plural_verb(world):
    run, _ = _run_record(world, "run_sw_2", BOOKS | {SPEC, CALC})
    sentence = W.listed_and_used(world, run, sorted(BOOKS))["sentence"]
    assert "the 2 other papers listed are counted apart" in sentence


def test_cited_sentence_says_a_quote_code_did_not_find_was_not_cited(world):
    _, r = _run_record(world, "run_sw_3", BOOKS | {SPEC})
    sentence = LP.summary(r.listed_papers)["sentence"]
    assert "word for word" in sentence and "a quote code did not find was not cited" in sentence
    assert "with the quote found word for word by code." not in sentence


def test_an_empty_record_never_counts_a_non_rule_book_as_a_rule_book(world):
    _shown(world, "run_sw_4", set(BOOKS) | {SPEC})
    run = {"run_id": "run_sw_4", "paper_document_id": DS, "listed_papers": []}
    got = W.listed_and_used(world, run, sorted(BOOKS))
    assert got["listed"] == len(BOOKS)  # SPEC is a specification: no rule book
    assert got["other"] == 1


def test_a_missing_record_keeps_the_old_sentence(world):
    _shown(world, "run_sw_5", set(BOOKS) | {SPEC})
    run = {"run_id": "run_sw_5", "paper_document_id": DS}
    got = W.listed_and_used(world, run, sorted(BOOKS))
    assert "other" not in got and "rule book" not in got["sentence"]


# ------------------------------------------------------------------ item 2: the comment bar's note


def test_the_raw_quote_key_is_never_in_the_words_a_person_reads():
    raw = f"{QUOTE_NOT_FOUND}: {comment_bar.NO_QUOTE_REASON}; observation: no defect found"
    words = comment_bar.plain_note(raw)
    assert QUOTE_NOT_FOUND not in words
    assert "quote not found on the page by code, for the engineer to check" in words
    assert "observation: no defect found" in words
    assert raw.startswith(QUOTE_NOT_FOUND)  # the stored note keeps its key


def test_a_note_without_the_key_is_returned_unchanged():
    assert comment_bar.plain_note("edited: repeats line 3") == "edited: repeats line 3"
    assert comment_bar.plain_note(None) is None


def test_the_all_points_sheet_row_shows_plain_words_not_the_key():
    p = {"n": 1, "item_id": "I1", "field": "design pressure", "page": 1, "shown_label": "Question", "topic": "", "comment": "Please state it.",
         "quote": "", "quote_unverified": True, "code_note": f"{QUOTE_NOT_FOUND}: {comment_bar.NO_QUOTE_REASON}", "standard": "ZQ-SPEC-1",
         "clause": "4.1", "source": "", "ask": None, "deferred": False, "numbers": None}  # fmt: skip
    row = SH.point_rows({"points": [p], "mark": "AI, to be checked"})[0]
    assert QUOTE_NOT_FOUND not in " ".join(str(x) for x in row)
    assert "quote not found on the page by code" in " ".join(str(x) for x in row)
    assert p["code_note"].startswith(QUOTE_NOT_FOUND)


# ------------------------------------------------------------------ item 3: chat


@pytest.mark.parametrize("q", ["tell me about the whole contract, please", "tell me about the full contracts", "Tell me about the entire contracts, please.",
                               "tell me about the complete contract please"])
def test_bare_whole_contract_requests_with_please_or_plural_sweep(q):
    assert chat_contracts.asks(q)


@pytest.mark.parametrize("q", ["tell me about the whole contract regarding insurance, please", "tell me about the full contracts and the payment terms",
                               "tell me about the whole contracts on ZQ-100 pumps"])
def test_a_topic_after_it_still_does_not_sweep(q):
    assert not chat_contracts.asks(q)


def _pages_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pages (document_id TEXT, page_no INTEGER, text TEXT)")
    conn.execute("INSERT INTO pages VALUES ('d1', 1, 'XW pump ZQ-100 design pressure is stated here')")
    conn.execute("INSERT INTO pages VALUES ('d1', 2, 'The ZQ-SPEC-1 casing shall be carbon steel for every pump')")
    return conn


def test_a_quote_of_four_words_picks_its_page():
    assert chat_original_pages._quoted_page(_pages_conn(), "d1", 1, 2, ["casing shall be carbon steel"]) == (2, False)


def test_a_quote_shorter_than_four_words_keeps_the_first_page_onward():
    assert chat_original_pages._quoted_page(_pages_conn(), "d1", 1, 2, ["carbon steel"]) == (1, True)
    assert chat_original_pages._quoted_page(_pages_conn(), "d1", 1, 2, ["casing shall be"]) == (1, True)
