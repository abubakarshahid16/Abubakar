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


def test_letter_segment_and_prefix_suffix_cases():
    iq = {"subject": "PRJ-CTR-CMP-IQ-A-0005 - x", "ref_key": "PRJ-CTR-CMP-IQ-5", "ref_type": "IQ", "ref_number": "5"}
    assert display_number(iq) == "PRJ-CTR-CMP-IQ-A-0005"  # the letter is kept as written
    # same running number, other prefix: never shown for this query
    assert display_number({"subject": "OTHER-CTR-CMP-TQ-0078", "ref_key": "PRJ-CTR-CMP-TQ-78"}) == "PRJ-CTR-CMP-TQ-78"
    # the subject's number is a longer number that ends like the stored one (TQ-178 vs TQ-78)
    assert display_number({"subject": "PRJ-CTR-CMP-TQ-0178", "ref_key": "PRJ-CTR-CMP-TQ-78"}) == "PRJ-CTR-CMP-TQ-78"
    # a list row carries no key: type and number must agree
    assert display_number({"subject": "PRJ-TQ-0078", "ref_type": "TQ", "ref_number": "78"}) == "PRJ-TQ-0078"
    assert display_number({"subject": "PRJ-TQ-0079", "ref_type": "TQ", "ref_number": "78"}) == "TQ-78"


def test_evidence_line_follows_the_cited_sources():
    assert no_evidence_line([]).startswith("No verified source evidence is recorded")
    cited = [{"evidence_id": f"e{i}"} for i in range(4)]
    assert no_evidence_line(cited).startswith("4 sources cited; none marked verified by an engineer")
    assert no_evidence_line(cited[:1]).startswith("1 source cited; none marked verified by an engineer")


def test_text_box_never_drops_text():
    @pdf_guard.guarded
    def draw():
        doc = pymupdf.open()
        try:
            page = doc.new_page()
            text = "word " * 120 + "END"
            deliverables._box_text(page, pymupdf.Rect(50, 50, 200, 80), text, fontsize=9, fontname="helv", color=(0, 0, 0))
            return page.get_text()
        finally:
            doc.close()

    got = draw()
    assert got.count("word") == 120 and "END" in got


def test_long_alert_line_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    deliverables.create(
        {"wbs_code": "9.9", "title": "Invented long title " * 12 + "ENDMARK", "deliverable_type": "report",
         "due_date": "2020-01-01", "status": "under_review"}, created_by="owner-1",
    )
    path = deliverables.render_management_report()

    @pdf_guard.guarded
    def read():
        doc = pymupdf.open(path)
        try:
            return " ".join(page.get_text() for page in doc)
        finally:
            doc.close()

    text = read()
    db.reset_connection()
    assert "ENDMARK" in text


def test_long_boundary_row_is_wrapped_inside_the_page(tmp_path, monkeypatch):
    boundary = "the latest rule-check review of each of 6 papers, the papers with a rule-check review (points of general reviews are not counted here), and findings that belong to no run; earlier runs are not counted"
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
    assert "rule-check review" in source and "points of general reviews are not counted here" in source
