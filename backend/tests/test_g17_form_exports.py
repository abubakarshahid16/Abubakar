"""Goal 17, the FORM of two exports (invented values only; no model, no network): the technical query's Word reply reads as a
professional technical reply, and the management PDF carries the dashboard's own figures with a boundary, a stamp and page numbers."""

from __future__ import annotations

import json
import re
import zipfile
from xml.etree import ElementTree as ET

import pymupdf

from app import technical_query_docx as D
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _query(**over):
    cite = {"label": "S1", "document_id": "d1", "page": 4, "exact_quote": "Flanges shall be class 300.", "evidence_kind": None}
    base = {
        "id": "q-inv-1", "status": "awaiting_review", "subject": "ABC-CTR-CMP-TQ-12 Flange rating", "ref_key": "ABC-CTR-CMP-TQ-12",
        "received_at": "2026-12-01T09:00:00Z", "evidence": [], "attachment_context": [],
        "extracted_question_main": "What flange rating applies to the inlet line?",
        "drafts": [{
            "version": 2, "assumptions_json": json.dumps(["Design pressure is **40 bar**"]), "unresolved_json": "[]",
            "citations_json": json.dumps([cite]),
            "answer": "## Answer\n**Class 300** applies [S1].\n- first *point*\n- second point\n1. step one\n\nPlain line one\nPlain line two",
        }],
    }
    return {**base, **over}


def _read(path):
    z = zipfile.ZipFile(path)
    for name in z.namelist():
        if name.endswith(".xml") or name.endswith(".rels"):
            ET.fromstring(z.read(name))  # every part is well-formed
    return z, ET.fromstring(z.read("word/document.xml"))


def _text(root):
    return "\n".join("".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p"))


def test_the_reply_has_the_header_block_styles_and_page_numbers(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {"d1": "SYN-SPEC-001.pdf"})
    z, root = _read(D.render(_query(), tmp_path / "a.docx"))
    text = _text(root)
    for needle in ("ABC", "ABC-CTR-CMP-TQ-12", "Flange rating", "Draft 2", "DRAFT - AI, to be checked - not for issue until an engineer approves"):
        assert needle in text
    styles = {s.get(W + "val") for s in root.iter(W + "pStyle")}
    assert {"Title", "Heading1", "Heading3", "ListBullet", "ListNumber", "Banner"} <= styles
    assert 'w:styleId="Heading1"' in z.read("word/styles.xml").decode()
    footer = z.read("word/footer1.xml").decode()
    assert "PAGE" in footer and "NUMPAGES" in footer and " of " in footer
    assert "DRAFT - AI, to be checked" in z.read("word/header1.xml").decode()
    assert "headerReference" in z.read("word/document.xml").decode()


def test_markdown_is_rendered_never_literal(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {"d1": "SYN-SPEC-001.pdf"})
    _, root = _read(D.render(_query(), tmp_path / "b.docx"))
    text = _text(root)
    assert "*" not in text and "#" not in text
    bold = [r for r in root.iter(W + "r") if r.find(W + "rPr") is not None and r.find(W + "rPr").find(W + "b") is not None]
    assert any("".join(t.text for t in r.iter(W + "t")) == "Class 300" for r in bold)
    assert any("".join(t.text for t in r.iter(W + "t")) == "point" for r in root.iter(W + "r") if r.find(W + "rPr") is not None and r.find(W + "rPr").find(W + "i") is not None)
    assert "Plain line one" in text and "Plain line two" in text


def test_the_question_is_the_extracted_one_and_the_raw_text_goes_to_an_appendix(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {})
    raw = [{"filename": "q.pdf", "page": 1, "text": "Distribution: A, B, C. Signed: X. Envelope 99"}]
    text = _text(_read(D.render(_query(attachment_context=raw), tmp_path / "c.docx"))[1])
    question, appendix = text.split("Appendix A. Original query text (as received)")
    assert "What flange rating applies to the inlet line?" in question
    assert "Distribution" not in question
    assert "Distribution: A, B, C." in appendix
    # no extracted question: one line says so, the raw text is only in the appendix
    text = _text(_read(D.render(_query(extracted_question_main="", attachment_context=raw), tmp_path / "d.docx"))[1])
    question, appendix = text.split("Appendix A. Original query text (as received)")
    assert "No question could be extracted from the email text" in question and "Distribution" not in question
    assert "Distribution" in appendix


def test_signature_block_and_numbered_sources_table(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {"d1": "SYN-SPEC-001.pdf"})
    ev = {"document_id": "d1", "page_start": 4, "exact_quote": "Flanges shall be class 300.", "evidence_state": "verified",
          "supersession_state": "current", "locator": "clause 5.2"}
    _, root = _read(D.render(_query(evidence=[ev]), tmp_path / "e.docx"))
    tables = [[["".join(t.text or "" for t in c.iter(W + "t")) for c in tr.iter(W + "tc")] for tr in tbl.iter(W + "tr")] for tbl in root.iter(W + "tbl")]
    sign = next(t for t in tables if t[0] == ["Role", "Name", "Signature", "Date"])
    assert [r[0] for r in sign[1:]] == ["Prepared", "Checked", "Approved"] and all(not any(r[1:]) for r in sign[1:])
    src = [t for t in tables if t[0][0] == "No."]
    assert len(src) == 2 and src[0][1][0] == "1" and "SYN-SPEC-001.pdf" in src[0][1][1] and src[0][1][2] == "page 4"
    assert "clause 5.2, page 4" in src[1][1][2] and "verified; current" in src[1][1][3]


def test_an_approved_reply_carries_no_draft_words(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {"d1": "SYN-SPEC-001.pdf"})
    z, root = _read(D.render(_query(status="approved"), tmp_path / "f.docx"))
    assert "DRAFT" not in _text(root) and "DRAFT" not in z.read("word/header1.xml").decode()
    assert re.search(r"\*\*|__", _text(root)) is None


def test_the_management_report_has_the_dashboard_figures_a_stamp_and_page_numbers(monkeypatch):
    from app import access, deliverables, management_figures

    scope = access.AccessScope("u1", frozenset(), unrestricted=True, capabilities=frozenset({"admin"}))
    fake_reviews = {"reviews_awaiting_decision": 3, "reviews_running": 2, "reviews_signed": 7, "papers_with_a_review": 11}
    from app import main

    monkeypatch.setattr(main, "review_dashboard_figures", lambda s: fake_reviews)
    monkeypatch.setattr(management_figures.tq, "metrics", lambda *a, **k: {
        "total": 20, "awaiting_review": 4, "approved": 1, "send_pending": 0, "changes_requested": 2, "resolved": 9, "overdue": 1,
        "open_with_due_date": 5})
    figures = management_figures.collect(scope)
    assert figures["reviews"]["waiting"] == 5 and figures["reviews"]["done"] == 7
    assert figures["queries"] == {**figures["queries"], "waiting": 5, "drafted": 7, "answered": 9}
    path = deliverables.render_management_report(allowed_document_ids=scope.allowed_document_ids, figures=figures)
    doc = pymupdf.open(str(path))
    text = "\n".join(p.get_text() for p in doc)
    assert "waiting (running or awaiting a decision)" in text and "5  (2 running, 3 awaiting a decision)" in text
    assert "done (signed by an engineer)" in text and "waiting for a person" in text and "answered (resolved)" in text
    assert "Review findings" in text and "of the documents you may read" in text
    assert re.search(r"Generated: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", text)
    assert f"Page 1 of {len(doc)}" in text
    doc.close()


def test_an_unreadable_figure_is_said_never_shown_as_zero(monkeypatch):
    from app import access, deliverables, main, management_figures

    def boom(s):
        raise ValueError("x")

    monkeypatch.setattr(main, "review_dashboard_figures", boom)
    scope = access.AccessScope("u1", frozenset(), unrestricted=True)
    figures = management_figures.collect(scope)
    assert figures["reviews"] is None
    doc = pymupdf.open(str(deliverables.render_management_report(figures=figures)))
    assert "could not be read" in doc[0].get_text()
    doc.close()


def test_the_report_figures_equal_the_dashboard_routes_own_figures():
    from app import access, main, management_figures
    from app import technical_queries as tq

    scope = access.AccessScope("u1", frozenset(), unrestricted=True, capabilities=frozenset({"admin"}))
    tq.ensure_schema()
    dash = main.review_dashboard_figures(scope)
    got = management_figures.collect(scope)
    assert got["reviews"]["done"] == dash["reviews_signed"]
    assert got["reviews"]["waiting"] == dash["reviews_awaiting_decision"] + dash["reviews_running"]
    assert got["queries"]["total"] == tq.metrics("u1", True, True)["total"]


def test_quotes_and_appendix_are_character_for_character_but_the_answer_renders(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {"d1": "SYN_A_B.pdf"})
    quote = "Use 2*DN and 3*DN, `x`, **y**"
    cite = {"label": "S1", "document_id": "d1", "page": 1, "exact_quote": quote}
    ev = {"document_id": "d1", "page_start": 1, "exact_quote": quote, "evidence_state": "verified", "supersession_state": "current"}
    q = _query(evidence=[ev], attachment_context=[{"filename": "q.pdf", "page": 1, "text": quote}])
    q["drafts"][0].update(citations_json=json.dumps([cite]), answer="Use 2*DN and 3*DN and **bold**.")
    text = _text(_read(D.render(q, tmp_path / "g.docx"))[1])
    assert text.count(quote) == 3  # cited passages, evidence list, appendix
    assert "Use 2*DN and 3*DN and bold." in text  # stars kept, ** rendered
    root = _read(D.render(q, tmp_path / "h.docx"))[1]
    assert any("".join(t.text for t in r.iter(W + "t")) == "bold" for r in root.iter(W + "r") if r.find(W + "rPr") is not None and r.find(W + "rPr").find(W + "b") is not None)


# ---- live read of 16 Dec 2026: the PDF held no figure (one page of text, 0 image objects); the Word reply was no letter


def _images(doc) -> int:
    return sum(len(p.get_images(full=True)) for p in doc)


def test_the_management_report_draws_its_figures_as_pictures_when_there_is_data(monkeypatch):
    from app import access, deliverables, main, management_figures

    scope = access.AccessScope("u1", frozenset(), unrestricted=True, capabilities=frozenset({"admin"}))
    monkeypatch.setattr(main, "review_dashboard_figures", lambda s: {
        "reviews_awaiting_decision": 3, "reviews_running": 2, "reviews_signed": 7, "papers_with_a_review": 11})
    monkeypatch.setattr(management_figures.tq, "metrics", lambda *a, **k: {"total": 20, "awaiting_review": 4, "resolved": 9})
    figures = management_figures.collect(scope)
    doc = pymupdf.open(str(deliverables.render_management_report(allowed_document_ids=None, figures=figures)))
    assert _images(doc) >= 2  # reviews and queries drawn
    text = "\n".join(p.get_text() for p in doc)
    assert "No figure: no data" in text  # the deliverables chart: none held in this empty database, said in its place
    doc.close()
    png = deliverables.chart_png("Document reviews", [("Running", 2), ("Signed", 7)])
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_the_management_report_says_no_figure_when_there_is_no_data(monkeypatch):
    from app import access, deliverables, main, management_figures

    def boom(s):
        raise ValueError("x")

    monkeypatch.setattr(main, "review_dashboard_figures", boom)
    monkeypatch.setattr(management_figures.tq, "metrics", lambda *a, **k: {"total": 0})
    figures = management_figures.collect(access.AccessScope("u1", frozenset(), unrestricted=True))
    doc = pymupdf.open(str(deliverables.render_management_report(figures=figures)))
    text = "\n".join(p.get_text() for p in doc)
    assert _images(doc) == 0
    # a figure the report could not read gets no new box (its lines say so); one read with every count 0 says so in its place
    assert "Document reviews\nNo figure" not in text and "the figure could not be read" not in text
    assert "No figure: no data (every count is 0)" in text
    doc.close()
    # no figures at all: nothing new is drawn but the deliverables' own chart box
    assert [c["title"] for c in deliverables.chart_series(None, [])] == ["Deliverables by status"]


def test_each_chart_says_whose_items_it_counts_as_of_when_and_what_it_leaves_out():
    from app import deliverables

    figures = {"boundary": "of the documents you may read", "queries": {"waiting": 1, "drafted": 2, "answered": 3},
               "findings": {"by_status": {f"s{n}": n + 1 for n in range(8)}, "boundary": "the findings of the papers you may read"},
               "reviews": {"running": 1}}  # read, but missing counts: charted as a box with its reason
    charts = {c["title"]: c for c in deliverables.chart_series(figures, [], "2026-12-16T09:00:00Z")}
    assert charts["Technical queries and CFCs"]["note"] == "Queries you may see. As of 2026-12-16T09:00:00Z (UTC)."
    f = charts["Review findings by status"]
    assert len(f["bars"]) == 6 and f["note"].endswith("Top 6 of 8 statuses; others not shown.") and "As of" in f["note"]
    assert charts["Document reviews"]["bars"] is None and charts["Document reviews"]["why"] == "its figures could not be charted"
    assert "counts of the documents you may read" in charts["Document reviews"]["note"]


def test_the_reply_is_a_letter_with_an_addressee_a_readable_subject_and_a_closing(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {"d1": "SYN-SPEC-001.pdf"})
    q = _query(subject="ABC-CTR-CMP-TQ-12 - MEC_Pump_Flange_rating.pdf", title_short="Flange_rating.pdf")
    _z, root = _read(D.render(q, tmp_path / "l.docx"))
    text = _text(root)
    assert "Subject\nFlange rating\n" in text and "Flange_rating" not in text
    assert "To\nCTR [contractor code from the query number" in text and D.ATTENTION_PLACEHOLDER in text
    assert "Dear Sir or Madam," in text and "Yours faithfully," in text and "[Name - engineer to complete]" in text
    assert text.index("Yours faithfully,") < text.index("4. Approval")
    # a stored organisation is the addressee; nothing stored: a placeholder the engineer completes
    _z, root = _read(D.render(_query(contractor_name="Invented Builders Ltd"), tmp_path / "m.docx"))
    assert "Invented Builders Ltd" in _text(root)
    _z, root = _read(D.render(_query(subject="hello", ref_key=None, ref_type="TQ", ref_number="7"), tmp_path / "n.docx"))
    assert D.TO_PLACEHOLDER in _text(root)


def test_the_subject_is_never_a_file_name():
    assert D.letter_subject({"subject": "SCAN_20261201_0012.pdf", "ref_type": "TQ", "ref_number": "7"}) == "Technical query TQ-7"
    assert D.letter_subject({"subject": "Re: ABC-CTR-CMP-TQ-12", "ref_key": "ABC-CTR-CMP-TQ-12", "ref_type": "TQ"}) == (
        "Technical query ABC-CTR-CMP-TQ-12")
    assert D.letter_subject({"subject": "Flange_rating_query.docx"}) == "Flange rating query"
    assert D.letter_subject({"subject": "x", "title_short": "Seal plan for P-101"}) == "Seal plan for P-101"
    assert D.letter_subject({"id": "q-internal-9", "subject": "SCAN_0012.pdf"}) == "Technical query (no number)"


def test_with_no_query_number_the_internal_id_never_reaches_the_letter(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {})
    for status in ("approved", "awaiting_review"):
        q = _query(id="q-internal-77", status=status, ref_key=None, subject="SCAN_0012.pdf")
        z, root = _read(D.render(q, tmp_path / f"{status}.docx"))
        text = _text(root) + z.read("word/header1.xml").decode() + z.read("word/footer1.xml").decode()
        assert "q-internal-77" not in text, status
        assert "Query number\n(no number)" in text and "With reference to your query, " in text


def test_an_answer_that_hands_the_request_back_is_labelled_in_the_file_never_rewritten(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {})
    back = "The Contractor shall confirm the flange rating of the inlet line [S1]."
    q = _query()
    q["drafts"][0]["answer"] = back
    _z, root = _read(D.render(q, tmp_path / "b.docx"))
    text = _text(root)
    assert back.replace(" [S1]", "") in text or back in text  # the AI's words stay as written
    assert "Check before issue: Word check, to be checked: this answer may only ask the contractor" in text


def test_with_no_question_in_the_email_the_question_read_from_the_attachment_is_shown_labelled(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {})
    q = _query(extracted_question_main="", proposed_question="Which coating system applies to the pipe supports?")
    _z, root = _read(D.render(q, tmp_path / "p.docx"))
    text = _text(root)
    assert "not yet confirmed by an engineer" in text and "Which coating system applies to the pipe supports?" in text


def test_the_team_file_says_how_many_found_sources_the_draft_was_not_given(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {})
    mark = "2 of the 5 found sources you can see were not given to the draft (not on the question's subject, by a word check)."
    assert mark in _text(_read(D.render(_query(off_subject_mark=mark), tmp_path / "o.docx"))[1])
    assert mark not in _text(_read(D.render(_query(off_subject_mark=mark, status="approved"), tmp_path / "o2.docx"))[1])


def test_an_approved_letter_never_carries_the_hand_back_check(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_document_names", lambda ids: {})
    q = _query(status="approved")
    q["drafts"][0]["answer"] = "The Contractor shall confirm the flange rating of the inlet line [S1]."
    text = _text(_read(D.render(q, tmp_path / "ok.docx"))[1])
    assert "Check before issue" not in text and "Word check" not in text and "DRAFT" not in text
