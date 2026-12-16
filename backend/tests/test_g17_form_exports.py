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
    assert "clause 5.2, p4" in src[1][1][2] and "verified; current" in src[1][1][3]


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
    assert "Use 2*DN and 3*DN and bold." not in text and "Use 2*DN and 3*DN and " in text
    root = _read(D.render(q, tmp_path / "h.docx"))[1]
    assert any("".join(t.text for t in r.iter(W + "t")) == "bold" for r in root.iter(W + "r") if r.find(W + "rPr") is not None and r.find(W + "rPr").find(W + "b") is not None)
