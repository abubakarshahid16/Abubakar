"""Defects of the live walk of release d17e373a, on invented values: one query number for screen and letter, the Evidence line of the
letter, and the findings boundary stated (the management report: test_management_report.py)."""

from __future__ import annotations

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


def test_boundary_sentence_states_its_rule():
    from app.api import deliverables as api

    import inspect

    source = inspect.getsource(api.management_summary)
    assert "rule-check review" in source and "points of general reviews are not counted here" in source
