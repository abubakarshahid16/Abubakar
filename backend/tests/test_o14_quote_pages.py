"""A technical-query citation carries the pages the quote check actually matched (found by the goal-2 check on live, 16 Dec 2026:
a quote running from one page onto the next showed only the start page). Invented pages only.

  P1 a quote that runs from page 12 onto page 13 gives pages 12-13; one wholly on page 13 gives page 13; one page gives that page;
  P2 a quote not found by the exact reading keeps its stored pages (nothing guessed);
  P3 the draft's citation and the Word letter print the span, and an older draft with no span reads it from its source row.
"""

from __future__ import annotations

import json
import sqlite3
import zipfile

from app import technical_queries as TQ
from app import technical_query_auto as auto
from app import technical_query_docx as docx

PAGES = {
    12: "Section 4 coating. The external coating shall be applied in two coats and the total dry film",
    13: "thickness shall be not less than 240 micrometres. Section 5 testing starts here.",
    14: "Section 6 holiday detection is carried out on every coated joint before backfill.",
}


def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript("CREATE TABLE pages(document_id TEXT, page_no INT, text TEXT, needs_ocr INT DEFAULT 0);"
                    "CREATE TABLE page_ocr(document_id TEXT, page_no INT, text TEXT);")
    for n, t in PAGES.items():
        c.execute("INSERT INTO pages(document_id,page_no,text) VALUES ('doc-a',?,?)", (n, t))
    return c


def test_p1_the_span_is_where_the_quote_stands():
    c = conn()
    across = "total dry film thickness shall be not less than 240 micrometres"
    assert TQ.quote_span(c, "doc-a", 12, 14, across) == (12, 13)
    assert TQ.quote_span(c, "doc-a", 12, 14, "Section 5 testing starts here.") == (13, 13)
    assert TQ.quote_span(c, "doc-a", 12, 14, "holiday detection is carried out") == (14, 14)
    assert TQ.quote_span(c, "doc-a", 12, 12, "Section 4 coating.") == (12, 12)
    assert (TQ.pages_words(12, 13), TQ.pages_words(13, 13), TQ.pages_words(None)) == ("pages 12-13", "page 13", "page unknown")


def test_p2_not_found_keeps_the_stored_pages():
    assert TQ.quote_span(conn(), "doc-a", 12, 13, "words that are nowhere in the paper") == (12, 13)


def evidence_row(**extra):
    return {"id": "ev-1", "document_id": "doc-a", "page_start": 12, "page_end": 14, "exact_quote": "total dry film thickness",
            **extra}


def test_p3_the_citation_carries_the_span():
    row = evidence_row(quote_page_start=12, quote_page_end=13)
    result = {"passages": [{"document_id": "doc-a", "page_start": 12, "page_end": 14, "text": "x total dry film thickness y"}], "cited": [1]}
    [cite] = auto.citations_of(result, [row])
    assert (cite["page"], cite["page_end"], cite["pages"]) == (12, 13, "pages 12-13")
    [old] = auto.citations_of(result, [evidence_row()])  # a row with no span: its stored pages
    assert old["pages"] == "pages 12-14" and old["page"] == 12


def letter_text(query, tmp_path) -> str:
    path = docx.render(query, tmp_path / "letter.docx")
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml").decode("utf-8")


def test_p3_the_word_letter_prints_the_span(tmp_path, monkeypatch):
    monkeypatch.setattr(docx, "_document_names", lambda ids: {i: "Invented Spec" for i in ids})
    cite = {"label": "S1", "evidence_id": "ev-1", "document_id": "doc-a", "page": 12, "exact_quote": "total dry film thickness"}
    older = {"label": "S2", "evidence_id": "ev-1", "document_id": "doc-a", "page": 12, "exact_quote": "total dry film thickness"}
    ev = {**evidence_row(quote_page_start=12, quote_page_end=13, pages_label="pages 12-13"), "evidence_state": "verified",
          "supersession_state": "current"}
    query = {"id": "q-1", "status": "draft", "evidence": [ev], "subject": "Re: invented",
             "drafts": [{"version": 1, "answer": "Two coats [S1].", "citations_json": json.dumps([{**cite, "pages": "pages 12-13"}, older])}]}
    try:
        xml = letter_text(query, tmp_path)
    except Exception as exc:  # the renderer needs more of a real query than this stand-in has: say which part
        raise AssertionError(f"stand-in query too small for the renderer: {exc!r}") from exc
    assert xml.count("pages 12-13") >= 2  # the new citation, the older one read from its source row, and the evidence table
    assert "p12" not in xml


def test_p4_the_span_matches_on_word_boundaries():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript("CREATE TABLE pages(document_id TEXT, page_no INT, text TEXT, needs_ocr INT DEFAULT 0);"
                    "CREATE TABLE page_ocr(document_id TEXT, page_no INT, text TEXT);")
    c.execute("INSERT INTO pages(document_id,page_no,text) VALUES ('d',1,'The pressure is 110 bar at inlet and')")
    c.execute("INSERT INTO pages(document_id,page_no,text) VALUES ('d',2,'then 10 bar at inlet stays.')")
    assert TQ.quote_span(c, "d", 1, 2, "10 bar at inlet") == (2, 2)  # not the "110 bar at inlet" on page 1
