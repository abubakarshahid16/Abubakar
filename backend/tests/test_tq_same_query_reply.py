"""An earlier COMPANY reply to the SAME query number is never support for that query's reply (22 Dec 2026 walk: circular citing; review A
of #2340). Each place that could let it in has its own test, so removing the exclusion from any one of them fails a test. Invented
numbers only."""

from __future__ import annotations

import pytest

from app import db
from app import technical_query_auto as auto
from app import technical_query_rulings as R
from tests.test_tq_earlier_rulings import (
    PAGE,
    VIS,
    _library_reply,
    _query,
)
from tests.test_tq_g_feature_off import on, storage  # noqa: F401

PRE = "ZQP-INVCON-INVCO-"
OWN = f"{PRE}TQ-00007"
OTHER = f"{PRE}TQ-90008"


def _setup(monkeypatch, subject=f"{OWN} invented flange"):
    on(monkeypatch)
    item = _query("m-s1", subject, "which invented flange rating applies?")
    assert item["ref_type"] == "TQ" and str(item["ref_number"]) == "7"
    _library_reply("d-same", OWN, page=PAGE.replace("90007", "00007"))
    _library_reply("d-other", OTHER, page=PAGE.replace("90007", "90008"))
    return {**item, "proposed_question": "Which invented flange rating applies to the invented line?"}  # as the evidence job gives it


def _find(item, allowed, search=False):
    with db.connect() as conn:
        return R.find(conn, item, frozenset(allowed), unrestricted=False, visible=VIS, search=search)


# ---- the normaliser


def test_number_styles_are_one_number(monkeypatch):
    on(monkeypatch)
    item = _query("m-s2", "TQ-7 invented flange", "which invented flange rating applies?")
    for style, doc in (("TQ-00007", "d1"), ("TQ-7", "d2"), (OWN, "d3")):
        _library_reply(doc, style)
    with db.connect() as conn:
        assert R.same_query_reply_ids(conn, item) == frozenset({"d1", "d2", "d3"})


def test_a_signed_reply_read_as_unanswered_or_by_an_older_reader_is_kept_from_its_own_query(monkeypatch):
    on(monkeypatch)
    item = _query("m-s9", f"{OWN} invented flange", "which invented flange rating applies?")
    _library_reply("d-scan", OWN, state="unanswered")
    _library_reply("d-linked", "ZQP-INVCON-INVCO-TQ-00055", state="no_form")
    _library_reply("d-other", OTHER, state="unanswered")
    with db.connect() as conn:
        conn.execute("UPDATE correspondence_items SET recogniser_version='old' WHERE document_id='d-scan'")
        conn.execute("UPDATE correspondence_items SET query_id=? WHERE document_id='d-linked'", (item["id"],))
        assert R.same_query_reply_ids(conn, item) == frozenset({"d-scan", "d-linked"})
        assert "d-scan" not in R.reply_rows(conn)


def test_a_paper_without_identity_goes_by_its_file_name_and_a_contract_paper_stays_usable(monkeypatch):
    on(monkeypatch)
    item = _query("m-s10", f"{OWN} invented flange", "which invented flange rating applies?")
    for doc, name in (("d-n1", "TQ-00007 signed reply.pdf"), ("d-n2", f"{OWN} and {OTHER}.pdf"), ("d-n3", "TQ-8 signed reply.pdf"), ("d-n4", "Schedule C.pdf"), ("d-n5", "TQ 7 signed.pdf"),
                      ("d-n6", "TQ_00007 reply.pdf"), ("d-n7", f"Signed-{OWN}.pdf"), ("d-n8", "TQ-70 and TQ-17.pdf"), ("d-n9", "CFC-7.pdf")):
        _library_reply(doc, None, state="no_form")
        with db.connect() as conn:
            conn.execute("UPDATE documents SET filename=? WHERE id=?", (name, doc))
            conn.execute("UPDATE correspondence_items SET numbers='TQ-7' WHERE document_id=?", (doc,))
    _library_reply("d-contract", OWN, state="no_form")
    _library_reply("d-reply", OWN)
    with db.connect() as conn:
        for doc in ("d-contract", "d-reply"):
            conn.execute("INSERT INTO document_classification(document_id,document_role,suggested_by) VALUES (?,'CONTRACT_DOCUMENT','x')", (doc,))
        assert R.same_query_reply_ids(conn, item) == frozenset({"d-n1", "d-n2", "d-n5", "d-n6", "d-n7", "d-reply"})


def test_other_project_prefix_is_another_query(monkeypatch):
    on(monkeypatch)
    item = _query("m-s3", f"{OWN} invented flange", "which invented flange rating applies?")
    _library_reply("d-x", "ZZZ-OTHER-OTHER-TQ-00007")
    with db.connect() as conn:
        assert R.same_query_reply_ids(conn, item) == frozenset()


def test_a_bare_number_either_side_is_possibly_the_same_query_both_ways(monkeypatch):
    on(monkeypatch)
    prefixed = _query("m-s4", f"{OWN} invented flange", "which invented flange rating applies?")
    bare = _query("m-s5", "TQ-7 invented bracket", "which invented bracket applies?")
    _library_reply("d-bare", "TQ-00007")
    _library_reply("d-pre", "ZZZ-OTHER-OTHER-TQ-00007")
    with db.connect() as conn:
        rows = R.reply_rows(conn)
    # a prefixed query and a bare-number reply: possibly the same
    assert R.same_query_split(rows, prefixed) == (frozenset(), frozenset({"d-bare"}))
    # a bare-number query and prefixed replies: possibly the same (any project's)
    assert R.same_query_split(rows, bare) == (frozenset(), frozenset({"d-bare", "d-pre"}))


def test_the_number_pattern_is_linear_on_50000_zeros(monkeypatch):
    from tests.timing_guard import assert_linear

    rows = {"d": {"reference": f"{PRE}TQ-" + "0" * 40 + "7"}}
    item = {"ref_type": "TQ", "ref_number": "7", "ref_key": "TQ-7"}
    assert_linear(lambda n: R.same_query_split({"d": {"reference": "TQ-" + "0" * n + "x"}}, item), 5000, 50000, "zeros")
    assert R.same_query_split(rows, item)[1] == frozenset({"d"})  # zeros are ignored: the number is 7


# ---- each place the exclusion lives


def test_find_with_search_on_never_offers_the_same_number_reply_to_the_search(monkeypatch):
    item = _setup(monkeypatch)
    seen = []

    def library(conn, refs, within, question, search, own=frozenset()):
        seen.append(frozenset(within))
        return [], set()

    monkeypatch.setattr(R, "_library", library)
    _find(item, {"d-same", "d-other"}, search=True)
    assert seen and "d-same" not in seen[0] and "d-other" in seen[0]  # `find` subtracts the query's own replies


def test_library_drops_the_same_number_reply_even_when_the_search_would_return_it(monkeypatch):
    item = _setup(monkeypatch)
    monkeypatch.setattr(R, "_search", lambda text, within: [{"document_id": d, "rerank_score": 1.0} for d in sorted(within)])
    with db.connect() as conn:
        passages, _ = R._library(conn, [], frozenset({"d-same", "d-other"}), "which invented flange rating applies? flange", True,
                                 frozenset({"d-same"}))
    docs = {p["document_id"] for p in passages}
    assert "d-same" not in docs and "d-other" in docs


def test_the_found_replies_end_to_end_with_search_on(monkeypatch):
    item = _setup(monkeypatch)
    monkeypatch.setattr(R, "_search", lambda text, within: [{"document_id": d, "rerank_score": 1.0} for d in sorted(within)])
    found = _find(item, {"d-same", "d-other"}, search=True)
    assert {p["document_id"] for p in found.passages} == {"d-other"}


def test_the_draft_sources_leave_out_the_same_number_reply(monkeypatch):
    item = _setup(monkeypatch)
    evidence = [{"document_id": d, "evidence_state": "verified", "supersession_state": "current", "exact_quote": "x"}
                for d in ("d-same", "d-other")]
    rows = auto._readable({**item, "evidence": evidence}, {"d-same", "d-other"}, frozenset(), True)
    assert [e["document_id"] for e in rows] == ["d-other"]


def test_the_agent_neither_reads_nor_cites_nor_searches_the_same_number_reply(monkeypatch):
    from app import technical_query_agent as TA

    item = _setup(monkeypatch)
    run = TA.Investigation(item["id"], "which invented flange rating applies?", allowed=frozenset({"d-same", "d-other"}),
                           attachment_documents=frozenset(), user_id="u1", provider=None, item=item)
    assert "d-same" not in run.readable and "d-same" not in run.authority  # not read as context, not citable
    assert "d-other" in run.readable
    asked = []
    monkeypatch.setattr(run, "_search", lambda text, replies: asked.append(frozenset(replies)) or [])
    with db.connect() as conn:
        run.tool_replies(conn, {"query": "invented flange"})
    assert asked and "d-same" not in asked[0] and "d-other" in asked[0]  # the replies tool never searches it


# ---- the line beside the draft: counted for a person who may not read it, never named


def test_the_line_names_only_what_the_person_may_read_and_counts_the_rest(monkeypatch):
    item = _setup(monkeypatch)
    readable_found = _find(item, {"d-same", "d-other"})
    assert readable_found.same_query == [OWN] and readable_found.hidden == 0
    lines = R.marks(readable_found)
    assert any("same query" in line and "not used as support" in line and OWN in line for line in lines)
    # a person who may not read it: no name anywhere, a count
    hidden_found = _find(item, {"d-other"})
    assert hidden_found.same_query == [] and hidden_found.hidden == 1
    lines = R.marks(hidden_found)
    assert not any("00007" in line for line in lines)
    assert any("may not read: 1" in line for line in lines)


def test_the_line_lists_up_to_five_references_then_counts():
    found = R.Found(same_query=[f"{PRE}TQ-{n:05d}" for n in range(1, 8)])
    line = next(x for x in R.marks(found) if "same query" in x)
    assert "TQ-00005" in line and "TQ-00006" not in line and "and 2 more" in line


def test_a_possible_match_is_said_as_possible(monkeypatch):
    found = R.Found(possibly_same=["TQ-00007"])
    line = next(x for x in R.marks(found) if "possibly" in x)
    assert "TQ-00007" in line and "not used as support" in line


# ---- the viewer's page and the Word table


def test_the_viewer_gets_the_page_the_code_stored_not_one_read_from_a_sentence(monkeypatch):
    from app import technical_query_return as TR

    monkeypatch.setattr(TR, "_view", lambda result: {"pages": [], "total_pages": 0, "html": None, "note": None})
    # a field label that says "page 9" must not matter: only the stored number counts
    assert TR.view({"where": "the form field 'see page 9' on page 2 of the contractor's PDF", "page": 2})["reply_page"] == 2
    assert TR.view({"where": "the end of the contractor's Word form", "page": None})["reply_page"] is None
    assert TR.view({"where": "the form field 'see page 9'"})["reply_page"] is None


def test_the_word_evidence_table_has_no_doubled_page_word(monkeypatch, tmp_path):
    from app import technical_query_docx as D
    from tests.test_g17_form_exports import _query as form_query
    from tests.test_g17_form_exports import _read, _text

    monkeypatch.setattr(D, "_document_names", lambda ids: {"d1": "SYN_A_B.pdf"})
    ev = {"document_id": "d1", "page_start": 1, "locator": "Invented sheet page", "pages_label": "page 5", "exact_quote": "invented words",
          "evidence_state": "verified", "supersession_state": "current"}
    text = _text(_read(D.render(form_query(evidence=[ev]), tmp_path / "t.docx"))[1])
    assert "Invented sheet page 5" in text and "page, page" not in text and "page page" not in text
    assert D.shown_place("pages 4-5") == "pages 4-5"


def test_new_patterns_stay_linear_on_layout_spaces():
    from app import technical_query_docx as D
    from tests.timing_guard import assert_linear

    def run(n):
        D.shown_place("page" + " " * n + "x")
        D.shown_place(" " * n + "page")

    assert_linear(run, 5000, 50000, "docx pattern")
