"""The marks a reply was drafted WITH reach the page (builder H, 27 Nov 2026, on live: 11 of 33 replies held "The AI could not show where
[Sn] says this" in their stored list, and no screen read it; the advice and cost words taken out of a reply were "beside" nothing).
Invented query and wording; no model, no network."""

from __future__ import annotations

import json

from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_reply_checks as RC
from app.technical_query_source_fit import MARK, NOT_CHECKED
from tests.test_technical_queries import envelope
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage is the autouse database fixture
    on,
    storage,
)

FIT = MARK.format(tags="source 2")
ADVICE = RC.ADVICE_MARK + "Invented advice for the engineer."
QUESTION_MARK = "The AI suggested this question. Nobody has confirmed it yet."


def _draft(monkeypatch, unresolved, model):
    on(monkeypatch)
    item, _ = tq.import_message(envelope("marks-1"), "u1", False, False)
    tq.add_draft(item["id"], "COMPANY confirms the invented flange rating [S2].", [], unresolved, None, "u1", False, False,
                 model=model, prompt_version=auto.SYSTEM_DRAFT, question="1. What flange rating applies?")  # fmt: skip
    return auto.ready(tq.get(item["id"], "u1", False, False))["marks"]


def test_an_ai_replys_stored_marks_are_shown_once(monkeypatch):
    stored = [QUESTION_MARK, ADVICE, RC.COST_MARK + "Invented cost words.", RC.UNSOURCED_MARK, FIT, NOT_CHECKED, FIT]
    marks = _draft(monkeypatch, stored, "invented-local-model")
    for mark in (ADVICE, RC.COST_MARK + "Invented cost words.", RC.UNSOURCED_MARK, FIT, NOT_CHECKED):
        assert marks.count(mark) == 1
    # the question's own marks are worked out fresh, never read back from an old draft
    assert marks.count(QUESTION_MARK) <= 1


def test_an_engineers_own_reply_carries_no_stored_ai_marks(monkeypatch):
    marks = _draft(monkeypatch, [FIT, ADVICE], None)
    assert FIT not in marks and ADVICE not in marks


def test_a_stored_list_that_cannot_be_read_shows_nothing_from_it():
    assert auto.stored_reply_marks({"model": "m", "unresolved_json": "not json"}) == []
    assert auto.stored_reply_marks(None) == []


OLD_MARKS = [
    "The AI also gave advice. It is not part of the reply to the contractor: invented advice",
    "The AI also wrote about cost or schedule with no source. It is not part of the reply: invented words",
    "A COMPANY position in this reply cites no source. Check it before you approve.",
    "Sentences of the AI's reply were removed because their quoted words were not found on the cited page: 1 removed.",
    "A conclusion in this reply cites no source, so it is not a finding until an engineer checks it: invented.",
    "The AI ran out of room before the end of its reply: its unfinished last line was taken out.",
    "The reply's last line ends mid-sentence: the AI may have stopped early.",
    "The AI could not show where [S2] says this. Check it before you approve.",
]


def test_marks_stored_in_the_older_wording_still_show():
    got = auto.stored_reply_marks({"model": "m", "unresolved_json": json.dumps(OLD_MARKS)})
    assert got == OLD_MARKS


def test_the_new_marks_are_short_and_plain():
    import re

    new = [RC.ADVICE_MARK, RC.COST_MARK, RC.UNSOURCED_MARK, RC.REMOVED_MARK, RC.CONCLUSION_MARK, RC.CUT_OFF_MARK, RC.MID_SENTENCE_MARK,
           FIT, NOT_CHECKED]  # fmt: skip
    for mark in new:
        assert len(mark.split()) <= 15, mark
        assert not re.search(r"\[S\d|\bS\d\b|basis", mark), mark
