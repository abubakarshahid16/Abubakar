"""W18 live defect: "Show me a P&ID drawing from the contract documents" showed pages that were not the one the answer cited.
DESIGN (REVIEW.md: text rules about what a page IS keep failing): the pictures are EXACTLY the pages the answer's verified claims cite, in
citation order; code makes no claim about what a page shows. Invented documents only; no model, no network.
"""

from __future__ import annotations

import pytest

from app import chat, chat_original_pages, chat_reference, db
from tests.test_chat import temp_storage  # noqa: F401 - the fixture
from tests.test_w18_chat_understanding import ALLOWED, ask, library  # noqa: F401 - the fixtures of the chat tests

pytestmark = pytest.mark.usefixtures("temp_storage")

# pages a word-matching classifier was fooled by (the reviewer's inputs): readings with negations or mere mentions, scanned prose,
# a revision block, "Sheet 2 of 5", "General notes"
TRICKY = ["no drawing on this page", "not a diagram", "a table, not a drawing", "table listing drawing numbers", "drawing index",
          "revision block of the drawing", "Sheet 2 of 5", "General notes", "REV A 01/02 issued for review"]


def passage(doc, page):
    return {"document_id": doc, "page_start": page, "page_end": page, "text": f"{doc} page {page}", "chunk_id": f"{doc}-{page}"}


def result(passages, claim_numbers, kind="generated"):
    return {"answer_type": kind, "passages": passages, "claims": [{"n": n, "quote": "x"} for n in claim_numbers]}


@pytest.fixture
def docs():
    from tests.test_w18_chat_understanding import _doc

    with db.connect() as conn:
        _doc(conn, "ctr", "INV-CTR-100.pdf", "CONTRACT_DOCUMENT", [t for t in TRICKY], doc_class="DRAWING")
        _doc(conn, "other", "INV-OTHER-2.pdf", "CONTRACT_DOCUMENT", ["page one", "page two", "page three"])
        _doc(conn, "outside", "INV-OUT-9.pdf", "CONTRACT_DOCUMENT", ["secret"])
        yield conn


def test_exactly_the_cited_pages_in_citation_order_and_nothing_else(docs):
    used = [passage("ctr", 1), passage("other", 2), passage("ctr", 5), passage("other", 3)]
    got = chat_original_pages.cited_pages(result(used, [3, 1]), docs, allowed=ALLOWED | {"other"})  # claims 3 then 1; 2 and 4 are not cited
    assert [(p["document_id"], p["page"]) for p in got] == [("ctr", 5), ("ctr", 1)]
    assert {p["why"] for p in got} == {"page cited by the answer"}


def test_a_passage_the_answer_used_but_no_verified_claim_cites_is_never_shown(docs):
    used = [passage("ctr", 1), passage("ctr", 2)]
    assert chat_original_pages.cited_pages(result(used, []), docs, allowed=ALLOWED) == []
    assert chat_original_pages.cited_pages(result(used, [2]), docs, allowed=ALLOWED)[0]["page"] == 2


def test_a_page_is_deduplicated_and_an_outside_or_unready_document_is_never_shown(docs):
    docs.execute("UPDATE documents SET status = 'processing' WHERE id = 'other'")
    used = [passage("ctr", 2), passage("ctr", 2), passage("outside", 1), passage("other", 1)]
    got = chat_original_pages.cited_pages(result(used, [1, 2, 3, 4]), docs, allowed=frozenset({"ctr", "other"}))
    assert [(p["document_id"], p["page"]) for p in got] == [("ctr", 2)]


def test_a_quoted_answer_cites_the_passages_it_quotes(docs):
    got = chat_original_pages.cited_pages({"answer_type": "extract", "answer_passages": [passage("other", 2)]}, docs, allowed=ALLOWED | {"other"})
    assert [(p["document_id"], p["page"]) for p in got] == [("other", 2)]


@pytest.mark.parametrize("page", range(1, len(TRICKY) + 1))
def test_code_never_calls_a_page_a_drawing_whatever_its_words(docs, page):
    """The reviewer's inputs (negations, mentions, scanned prose, revision block, "Sheet 2 of 5", "General notes") are shown only if the
    answer cited them, and are then labelled as cited, never as "the drawing" (no classifier is left to be fooled)."""
    got = chat_original_pages.cited_pages(result([passage("ctr", page)], [1]), docs, allowed=ALLOWED)
    assert len(got) == 1 and got[0]["why"] == "page cited by the answer"
    words = (got[0]["why"] + " " + chat_original_pages.notice(got)).lower()
    assert not any(n in words for n in ("is a drawing", "the drawing", "not a sketch"))
    assert not hasattr(chat_original_pages, "_drawing_page") and not hasattr(chat_original_pages, "find")


def test_in_the_chat_a_request_to_see_a_drawing_shows_only_what_the_answer_cited(library):  # noqa: F811
    convo = chat.create_conversation()["id"]
    out = ask(convo, "Show me a P&ID drawing from the contract documents")
    assert [(p["document_id"], p["page"]) for p in out["page_pictures"]] == [("ctr", 2), ("ctr", 4)]  # what the stub answer cites
    assert all(p["why"] == "page cited by the answer" for p in out["page_pictures"])
    assert all(q_allowed <= ALLOWED for _q, q_allowed in library["search"])  # no search for "drawing pages" is made here any more


def test_with_no_citation_nothing_is_shown_and_the_plain_sentence_is_said(library, monkeypatch):  # noqa: F811
    real = library
    monkeypatch.setattr(chat, "_document_answer", lambda cid, resolved, understood, **kw: (
        {"retrieval_mode": "hybrid", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "generated",
         "answer": "The contract has drawings.", "reason": None, "passages": [], "claims": [], "provider": "ollama"}, resolved))
    out = ask(chat.create_conversation()["id"], "Show me a P&ID drawing from the contract documents")
    assert not out.get("page_pictures")
    assert "No drawing page was cited; ask about a specific document or page." in out["notices"]
    assert real["search"] == [] or all(q_allowed <= ALLOWED for _q, q_allowed in real["search"])


def previous(cited):
    return {"sources": [{"document_id": "ctr", "page": 5, "display_name": "C", "cited": cited}],
            "page_pictures": [{"document_id": "ctr", "page": 1, "name": "C"}, {"document_id": "ctr", "page": 2, "name": "C"}]}


def test_that_drawing_is_the_first_page_the_answer_cited_never_the_shown_order():
    got = chat_reference.resolve("that drawing", previous(True), allowed=frozenset({"ctr"}))
    assert got["item"]["page"] == 5 and "cited" in got["assumption"]
    got = chat_reference.resolve("that page", previous(True), allowed=frozenset({"ctr"}))
    assert got["item"]["page"] == 5


def test_a_pointer_when_the_answer_cited_nothing_asks_which_page_with_no_fallback_to_the_shown_order():
    got = chat_reference.resolve("that drawing", previous(False), allowed=frozenset({"ctr"}))
    assert "item" not in got and "Which page do you mean?" in got["clarify"]


def test_ordinals_keep_the_shown_order():
    got = chat_reference.resolve("show me the second one", previous(True), allowed=frozenset({"ctr"}))
    assert got["item"]["page"] == 2 and "item 2" in got["assumption"]


def _span(doc, a, b):
    return {"document_id": doc, "page_start": a, "page_end": b, "text": "x", "chunk_id": f"{doc}-{a}"}


def _spanned(conn, texts):
    from tests.test_w18_chat_understanding import _doc

    _doc(conn, "xw", "XW-pump-ZQ-100.pdf", "CONTRACT_DOCUMENT", texts)


def test_a_spanning_passage_shows_the_page_its_quote_is_on(docs):
    _spanned(docs, ["intro of XW pump", "the ZQ-100 seal flush plan is 11", "closing words"])
    res = {"answer_type": "generated", "passages": [_span("xw", 1, 3)], "claims": [{"n": 1, "quote": "the ZQ-100   seal flush\nplan is 11"}]}
    got = chat_original_pages.cited_pages(res, docs, allowed=frozenset({"xw"}))
    assert [(p["page"], p["onward"]) for p in got] == [(2, False)]
    assert chat_original_pages.notice(got).endswith("XW-pump-ZQ-100.pdf, page 2.")


def test_a_spanning_passage_with_no_single_page_for_its_quote_says_onward_and_never_guesses(docs):
    _spanned(docs, ["the TQ-90012 line", "the TQ-90012 line again", "end"])
    for quote in ("the TQ-90012 line", "words found on no page"):  # on two pages / on none
        res = {"answer_type": "generated", "passages": [_span("xw", 1, 3)], "claims": [{"n": 1, "quote": quote}]}
        got = chat_original_pages.cited_pages(res, docs, allowed=frozenset({"xw"}))
        assert [(p["page"], p["onward"]) for p in got] == [(1, True)]
        assert "page 1 onward" in chat_original_pages.notice(got)


def test_a_one_page_passage_is_never_labelled_onward(docs):
    got = chat_original_pages.cited_pages(result([passage("ctr", 2)], [1]), docs, allowed=ALLOWED)
    assert got[0]["onward"] is False and "onward" not in chat_original_pages.notice(got)


def test_the_dead_drawing_classifier_names_are_gone():
    src = open(chat_original_pages.__file__, encoding="utf-8").read()
    for name in ("_SAYS_DRAWING", "LOW_TEXT_CHARS", "_FRONT_MATTER", "_THING_ONLY"):
        assert name not in src and not hasattr(chat_original_pages, name)
