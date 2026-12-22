"""TQ / CFC RETRIEVAL (independent live read of 22 Dec 2026): (a) the rule book the contractor's own form names in its BODY was missed in
5 of 12 replies: the look-up read only the form's reference lines; (b) a bid clarification passage was cut before COMPANY's answer, so
the reply read the bidder's request as the ruling. Invented books and forms only; no model, no network (the reranker is a stand-in)."""

from __future__ import annotations

import time

from app import db
from app import technical_query_cited as CI
from app import technical_query_contracts as C
from app import technical_query_entries as E
from tests.test_tq_g_feature_off import (  # noqa: F401 - helpers, fixture
    draft_ready,
    hold_contract,
    on,
    storage,
)
from tests.test_u15_tq_cited_every_part import COATING, _hold_standard, _page, _reranker

FORM = ("INVENTED TECHNICAL QUERY FORM\nREF.1 Schedule B\n\n"
        "CONTRACTOR proposes the invented coating thickness for the invented tank, as API 9999 clause 6.1 sets it out.\n"
        "The invented roof seal follows API 8888.\n")  # fmt: skip


def test_a_rule_book_named_in_the_body_of_the_form_is_looked_up_first():
    assert CI.cited_standard_refs([FORM]) == []  # the reference lines name no rule book: before, nothing was looked up
    assert CI.cited_standard_refs([FORM], body=True) == [("API 9999", "6.1"), ("API 8888", None)]


def test_held_is_looked_up_first_and_named_but_not_held_is_said(monkeypatch):
    on(monkeypatch)
    _reranker(monkeypatch, 1.0)
    _hold_standard("std-pub", "API 9999", None, {6: "Invented preface.\n" + COATING})
    standards = C.standard_entries(frozenset({"std-pub"}))
    got = CI.cited_first([FORM], [], "invented coating question", lambda doc: [], standards)
    assert [(h["document_id"], h["page_start"]) for h in got["hits"]] == [("std-pub", 6)]
    assert "API 9999 clause 6.1: found on page 6" in got["said"]
    assert "API 8888: named in the query, not held among the standards you may read" in got["said"]


def test_a_book_the_caller_may_not_open_is_withheld_by_id_and_said_in_the_same_words(monkeypatch):
    on(monkeypatch)
    _reranker(monkeypatch, 1.0)
    _hold_standard("std-pub", "API 9999", None, {6: "Invented preface.\n" + COATING})
    _hold_standard("std-other", "API 7777", None, {1: "Invented other book.\n"})
    standards = C.standard_entries(frozenset({"std-other"}))  # the caller may read API 7777 only (rule 5: grants decide)
    got = CI.cited_first([FORM], [], "invented coating question", lambda doc: [{"document_id": doc, "page_start": 1, "text": "x"}],
                         standards)  # fmt: skip
    assert "std-pub" not in {h["document_id"] for h in got["hits"]}
    # the same words as a book not held at all: the held book is never told apart, the name is the query's own
    assert "API 9999 clause 6.1: named in the query, not held among the standards you may read" in got["said"]


def test_a_company_standard_named_in_the_body_is_read_only_for_a_family_held(monkeypatch):
    on(monkeypatch)
    _reranker(monkeypatch, 1.0)
    _hold_standard("std-co", "ZQ-MECH-STD-104", "COMPANY_STANDARD", {2: "Invented preface.\n" + COATING})
    standards = C.standard_entries(frozenset({"std-co"}))
    form = "INVENTED FORM\n\nThe invented coating follows ZQ-MECH-STD-104 clause 6.1 and QQ-MECH-STD-200.\n"
    got = CI.cited_first([form], [], "q", lambda doc: [], standards)
    assert [h["document_id"] for h in got["hits"]] == ["std-co"]
    assert not any("QQ-MECH-STD-200" in s for s in got["said"])  # a family the library does not hold is not read as a book by shape


CLARIFICATIONS = """INVENTED BID CLARIFICATIONS
No. Bidder query COMPANY response
11 Bidder asks whether the invented flare stack is in scope.
COMPANY response: The invented flare stack is in scope.
12 Bidder understands that the invented tie-ins to the existing invented plant are excluded from its scope.
Bidder requests confirmation of this understanding.
COMPANY response: Bidder's understanding is correct. The invented tie-ins are by others.
13 Bidder asks whether invented spares are included.
COMPANY response: Invented spares are included."""


def test_a_clarification_passage_cut_before_company_s_answer_is_kept_whole():
    cut = ("12 Bidder understands that the invented tie-ins to the existing invented plant are excluded from its scope.\n"
           "Bidder requests confirmation of this understanding.")  # fmt: skip
    whole = E.whole_entry([(4, CLARIFICATIONS)], 4, cut, "Invented bid clarifications")
    assert whole is not None and whole["page_start"] == whole["page_end"] == 4
    assert whole["text"].endswith("COMPANY response: Bidder's understanding is correct. The invented tie-ins are by others.")
    assert whole["text"].startswith("12 Bidder understands")
    assert "13 Bidder" not in whole["text"] and "11 Bidder" not in whole["text"]  # the next entry's answer is never borrowed
    # a passage that starts mid-entry is widened back to the entry's start
    mid = E.whole_entry([(4, CLARIFICATIONS)], 4, "Bidder requests confirmation of this understanding.", "Invented bid clarifications")
    assert mid is not None and mid["text"].startswith("12 Bidder understands")


def test_an_entry_whose_answer_runs_onto_the_next_page_is_kept_whole():
    page_4 = CLARIFICATIONS.split("COMPANY response: Bidder's")[0].rstrip()
    page_5 = "COMPANY response: Bidder's understanding is correct.\n13 Bidder asks whether invented spares are included."
    whole = E.whole_entry([(4, page_4), (5, page_5)], 4, "Bidder requests confirmation of this understanding.", "Invented clarifications")
    assert whole is not None and whole["page_end"] == 5
    assert whole["text"].endswith("COMPANY response: Bidder's understanding is correct.")


def test_a_page_that_is_no_clarification_record_is_kept_as_found():
    clause = "7.2 Invented Scope\nThe CONTRACTOR shall provide the invented tie-ins.\n7.3 Invented Spares\nInvented."
    assert E.whole_entry([(1, clause)], 1, "The CONTRACTOR shall provide the invented tie-ins.", "Invented Schedule B") is None


def test_the_widened_entry_is_what_is_stored_and_it_stands_on_its_pages(monkeypatch):
    on(monkeypatch)
    from app import technical_queries as T

    hold_contract("clar", "invented-bid-clarifications.pdf")
    _page("clar", 4, CLARIFICATIONS)
    with db.connect() as conn:
        passage = {"document_id": "clar", "page_start": 4, "page_end": 4,
                   "text": "Bidder requests confirmation of this understanding."}  # fmt: skip
        wide = E.widened(conn, passage)
        assert wide["whole_entry"] and "understanding is correct" in wide["text"]
        assert T._verbatim_quote(conn, "clar", wide["page_start"], wide["page_end"], wide["text"]) == wide["text"]


def test_entry_patterns_read_long_runs_once():
    hostile = " " * 50_000 + "x"
    started = time.perf_counter()
    E.whole_entry([(1, "Bidder query COMPANY response COMPANY reply\n" + hostile)], 1, "x", "clarifications")
    E._ENTRY_START.match(hostile)
    E.is_record("clarifications", hostile)
    CI.cited_standard_refs([hostile], body=True)
    CI._RESTS_ON_A_DOCUMENT.search("clause " + hostile)
    CI.coverage_for({"line": CI.LOOKED_UP + hostile, "cited_first": [hostile]}, lambda d: True)
    assert time.perf_counter() - started < 2.0


# ------------------------------------------------------------------ review A of #2329 (rule 5): looked-up lines written per viewer

STORED = {
    "line": "3 of 3 contracts searched." + CI.LOOKED_UP + "ZQ-STD-1 clause 4.2: found on page 6; ZQ-STD-9: " + CI.NOT_HELD
            + "; ZQ-GC clause 7: found on page 2. Invented floor note.",
    "line_base": "3 of 3 contracts searched.",
    "cited_first": ["ZQ-STD-1 clause 4.2: found on page 6", "ZQ-STD-9: " + CI.NOT_HELD, "ZQ-GC clause 7: found on page 2"],
    "cited_first_docs": [["std-hidden"], [], ["gc-ok"]],
}


def test_a_line_resting_on_a_book_the_viewer_may_not_open_is_left_out_and_counted():
    got = CI.coverage_for(STORED, lambda d: d == "gc-ok")
    assert got["cited_first"] == ["ZQ-STD-9: " + CI.NOT_HELD, "ZQ-GC clause 7: found on page 2"]
    assert "ZQ-STD-1" not in got["line"] and "page 6" not in got["line"]
    assert got["line"] == ("3 of 3 contracts searched." + CI.LOOKED_UP + "ZQ-STD-9: " + CI.NOT_HELD + "; ZQ-GC clause 7: found on page 2."
                           " Invented floor note. 1 more looked-up line rests on a document you may not open.")
    assert "cited_first_docs" not in got and got["cited_first_withheld"] == 1
    # the reader of everything sees every line
    assert CI.coverage_for(STORED, lambda d: True)["cited_first"] == STORED["cited_first"]


def test_an_older_row_with_no_ids_shows_only_the_lines_that_rest_on_no_document():
    old = {k: v for k, v in STORED.items() if k not in ("cited_first_docs", "line_base")}
    got = CI.coverage_for(old, lambda d: True)
    assert got["cited_first"] == ["ZQ-STD-9: " + CI.NOT_HELD] and got["cited_first_withheld"] == 2
    assert CI.coverage_for(old, lambda d: False, unrestricted=True)["cited_first"] == STORED["cited_first"]


def test_the_query_route_serves_each_viewer_their_own_lines(monkeypatch):
    import json

    from app import technical_queries as tq
    from app.access import AccessScope
    from app.api import technical_queries as api

    item, wide = draft_ready(monkeypatch, docs=("gc-ok", "std-hidden"))
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET evidence_coverage=? WHERE id=?", (json.dumps(STORED), item["id"]))
    narrow = AccessScope("u1", frozenset({"gc-ok"}), capabilities=wide.capabilities)
    shown = api._safe_item(tq.get(item["id"], "u1", True, False), narrow)
    assert "ZQ-STD-1" not in json.dumps(shown["evidence_coverage"]) and "ZQ-STD-1" not in json.dumps(shown["ready"].get("cited"))
    assert "std-hidden" not in json.dumps(shown["evidence_coverage"])
    full = api._safe_item(tq.get(item["id"], "u1", True, False), wide)
    assert "ZQ-STD-1 clause 4.2: found on page 6" in full["evidence_coverage"]["cited_first"]


def test_each_looked_up_line_carries_the_documents_it_rests_on():
    got = CI.cited_first(["References: ZQ-STD-1 clause 4.2"], [], "Invented question?", lambda doc: [], [], None)
    assert len(got["said"]) == len(got["said_docs"])
