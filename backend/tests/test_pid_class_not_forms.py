"""A form that only cites a P&ID is not a P&ID; a P&ID-shaped page still is (invented text)."""
import time

from app import classification

FORM = (
    "TECHNICAL QUERY FORM\nQuery No: TQ-90012\nSubject: Clarification request\n"
    "Reference drawing: P&ID ZQ-PID-100 rev 2\nQuestion: please confirm the vent size.\n"
)
FORM_CFC = "COMMENT FOR CLARIFICATION\nSee P&ID ZQ-PID-100 and line 6\"-PL-1001 for the set point.\n"
PID_PAGE = (
    "PIPING AND INSTRUMENTATION DIAGRAM\nZQ-PID-100 SHEET 1 OF 2\n"
    '6"-PL-1001-A1A  8"-PL-1002-A1A  3"-DR-2001-B1B\nPT-101  FIC-102  LV-103\n'
)


def _cls(filename, body):
    return classification.suggest(filename, body, None).doc_class


def test_form_citing_pid_is_not_pid():
    assert _cls("zq-form-1.pdf", FORM) != "P&ID"
    assert _cls("zq-form-2.pdf", FORM_CFC) != "P&ID"


def test_pid_shaped_page_still_pid():
    assert _cls("zq-sheet-1.pdf", PID_PAGE) == "P&ID"


def test_filename_naming_pid_still_pid():
    assert _cls("ZQ Hot Oil System P&ID.pdf", "") == "P&ID"
    assert _cls("zq-hot-oil-pid.pdf", FORM) == "P&ID"


def test_form_falls_through_to_other_class():
    assert _cls("zq-form-3.pdf", FORM + "This datasheet is attached.") == "DATASHEET"


def test_regex_is_fast_on_spaces():
    t0 = time.perf_counter()
    classification.body_reads_as_pid_drawing(" " * 50000 + "x")
    classification.body_reads_as_pid_drawing("a " * 3000)
    assert time.perf_counter() - t0 < 0.1
