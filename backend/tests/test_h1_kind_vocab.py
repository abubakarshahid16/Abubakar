"""HAZOP worksheets, schedules and letters are kinds of their own (owner's universal review). Conservative: a title or several
signals together, never one word; always unscored (a draft). Invented pages only; pure, no database."""

from __future__ import annotations

import pytest

from app import kind_review_table, paper_kind


def _kind(first_page: str, second: str = ""):
    pages = [{"page_no": 1, "text": first_page}] + ([{"page_no": 2, "text": second}] if second else [])
    got = paper_kind.decide_paper_kind(pages)
    return got.paper_kind, got.method, got.guess


HAZOP_BODY = "Node 1 invented line. Guide word: more. Deviation: more flow. Cause: valve opens. Consequence: spill. Safeguard: relief."
SCHEDULE_BODY = (
    "Activity | Start | Finish | Duration | Milestone\n"
    "A invented | 2026-01-05 | 2026-01-19 | 14 d | no\nB invented | 2026-01-20 | 2026-02-03 | 14 d | yes\n"
)
LETTER_BODY = "Our ref: X-1\nSubject: invented request\nDear invented reader,\nWe write about the invented item.\nYours sincerely,\nA. Invented\n"


@pytest.mark.parametrize(
    "page,kind",
    [
        ("HAZOP WORKSHEET\n" + HAZOP_BODY, "hazop"),
        ("Hazard and Operability Worksheet\nNode 1", "hazop"),
        ("Project Schedule Rev B\nActivity A", "schedule"),
        ("Construction Programme\nActivity A", "schedule"),
        ("LETTER\n" + LETTER_BODY, "letter"),
    ],
)
def test_a_heading_names_the_kind(page, kind):
    assert _kind(page)[0] == kind


@pytest.mark.parametrize(
    "page,kind",
    [(HAZOP_BODY, "hazop"), (SCHEDULE_BODY, "schedule"), (LETTER_BODY, "letter")],
)
def test_signals_together_name_the_kind_as_a_guess_when_no_title_does(page, kind):
    got = _kind("INVENTED COVER LINE\n" + page)
    assert got[0] == kind and got[1] == "body_signals" and got[2] is True


@pytest.mark.parametrize(
    "page",
    [
        "OPERATING PROCEDURE\nStep 1 any deviation from the invented range shall be recorded by the operator.",
        "HAZOP PROCEDURE\n" + HAZOP_BODY,  # a procedure about HAZOP is a procedure
        "PUMP DATA SHEET\nDear invented reader\n1 Rated flow 100 m3/h",
        "Dear invented reader,\nplease note the invented change.",  # a salutation alone
        "Our ref: X-1\nSubject: invented\nDear reader\n",  # no closing
        "INVENTED COVER LINE\nDeviation: more flow. Cause: valve.",  # two of six words
        "INVENTED COVER LINE\nActivity, start, finish, duration, milestone are defined below.",  # words, no dates
        "Schedule of Rates\nItem 1 invented 2026-01-05",  # a contract table, not a programme
        "Letter of Intent\nbetween invented parties",  # not a letter
        "DRAWING SCHEDULE\nActivity A",  # an older cue (drawing) wins
        "HAZOP Report\nNode 1",
        "HAZOP Close-out Report",
        "Minutes of HAZOP meeting 3",
        "HAZOP Action Register",
        "Pre-HAZOP checklist",
        "HAZOP Study Terms of Reference",
        "HAZOP recommendations closed out",
        "Engineering Program",
        "Delivery Schedule",
        "Procurement Schedule",
        "Work Schedule",
        "Execution Schedule",
        "Construction Program",
        "QWERTY ZORP\nPlink the blorf with an invented gleep.",
    ],
)
def test_near_misses_are_never_one_of_the_new_kinds(page):
    assert _kind(page)[0] not in ("hazop", "schedule", "letter")


def test_the_new_kinds_are_unscored_drafts_and_not_reviewed_with_rules():
    for kind in ("hazop", "schedule", "letter"):
        assert kind in paper_kind.PAPER_KINDS
        row = kind_review_table.row(kind)
        assert row["scored"] is False and row["review"] == "none"


def test_a_bare_hazop_title_is_never_a_decision():
    got = _kind("HAZOP\nNode 1 invented")
    assert got[0] not in ("hazop",) or got[2] is True


def test_a_bare_correspondence_heading_is_a_guess_not_a_decision():
    got = _kind("CORRESPONDENCE\nInvented note about an invented item.")
    assert got[0] == "letter" and got[1] == "body_signals" and got[2] is True
