"""Defects of the live walk of release d17e373a, on invented values: one query number for screen and letter, the Evidence line of the
letter, the management report's long row wrapped inside the page, and the findings boundary stated."""

from __future__ import annotations

import pymupdf

from app import db, deliverables, pdf_guard
from app.config import settings
from app.technical_query_docx import NO_NUMBER, _query_number, no_evidence_line
from app.technical_query_subject import display_number

SUBJECT = "Re: PRJ-CTR-CMP-TQ-00078 - PIPING_x_Invented coating question"


def test_one_number_for_screen_and_letter():
    stored = {"subject": SUBJECT, "ref_key": "PRJ-CTR-CMP-TQ-78", "ref_type": "TQ", "ref_number": "78"}
    assert display_number(stored) == "PRJ-CTR-CMP-TQ-00078"  # as the contractor wrote it, zeros kept
    assert _query_number(stored) == display_number(stored)  # the letter prints the same
    assert _query_number({**stored, "ref_display": "PRJ-CTR-CMP-TQ-00078"}) == "PRJ-CTR-CMP-TQ-00078"


def test_number_fallbacks_and_other_number_in_subject():
    assert display_number({"subject": "no number here", "ref_key": "A-B-C-TQ-5"}) == "A-B-C-TQ-5"
    assert display_number({"subject": "x", "ref_type": "CFC", "ref_number": "7"}) == "CFC-7"
    assert display_number({"subject": "x"}) is None
    assert _query_number({"subject": "x"}) == NO_NUMBER
    # a subject naming another query's number first does not replace the stored key
    other = {"subject": "A-B-C-TQ-0009 see also", "ref_key": "A-B-C-TQ-5"}
    assert display_number(other) == "A-B-C-TQ-5"


def test_evidence_line_follows_the_cited_sources():
    assert no_evidence_line([], []).startswith("No verified source evidence is recorded")
    cited = [{"evidence_id": f"e{i}"} for i in range(4)]
    assert no_evidence_line(cited, []).startswith("4 sources cited; none verified by the quote check")
    assert no_evidence_line(cited[:1], [{"id": "e0", "evidence_state": "unverified"}]).startswith("1 source cited; none verified by the quote check")
    assert no_evidence_line(cited, [{"id": "e1", "evidence_state": "verified"}]).startswith("4 sources cited; 1 verified by the quote check")


def test_long_boundary_row_is_wrapped_inside_the_page(tmp_path, monkeypatch):
    boundary = "the latest rule-check review of each of 6 papers, the papers with a rule-check review (general reviews hold no findings), and findings that belong to no run; earlier runs are not counted"
    figures = {
        "boundary": "of the documents you may read",
        "reviews": None,
        "queries": None,
        "findings": {"total": 3, "by_status": {"open": 2}, "boundary": boundary, "escalated": 0},
        "deliverables": {"total": 1, "overdue_alerts": 0},
    }
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    path = deliverables.render_management_report(figures=figures)

    @pdf_guard.guarded
    def read():
        doc = pymupdf.open(path)
        try:
            return [(w[2], w[4]) for page in doc for w in page.get_text("words")], doc[0].rect.width
        finally:
            doc.close()

    words, width = read()
    db.reset_connection()
    assert max(x1 for x1, _ in words) <= width - 20  # nothing runs off the right edge
    text = " ".join(w for _, w in words)
    assert "not counted" in text and "papers" in text  # nothing cut either


def test_wrap_never_exceeds_width():
    lines = deliverables._wrap("word " * 40 + "x" * 80, 200)
    assert all(pymupdf.get_text_length(line, fontname="helv", fontsize=10) <= 200 for line in lines)
    assert deliverables._wrap("", 200) == [""]


def test_boundary_sentence_states_its_rule():
    from app.api import deliverables as api

    import inspect

    source = inspect.getsource(api.management_summary)
    assert "rule-check review" in source and "general reviews hold no findings" in source
