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


OLD_UNKNOWN = (
    "The AI named source number(s) it was not given (S9): each is replaced in the reply by \u201c(source not given to the AI - to be "
    "checked)\u201d. Give each such sentence its real source, or take it out, and remove the label: the reply cannot be approved while one stands."
)
OLD_BARE = "A request is answered with only \u201cYes\u201d or \u201cNo\u201d. Add its basis (the clause or document): the reply cannot be approved while one stands."


def test_a_draft_stored_with_the_old_unknown_source_mark_is_still_held():
    """f030e9b9 held it; the rewrite of the mark's start must not let `decide` approve it."""
    draft = {"model": "m", "answer": "Rating is class 300.", "unresolved_json": json.dumps([OLD_UNKNOWN, OLD_BARE])}
    assert auto.approval_hold(draft) == auto.SOURCE_HOLD
    assert auto._stored_has(draft, auto._UNKNOWN_SOURCE_STARTS)
    assert auto.stored_reply_marks(draft) == [OLD_UNKNOWN, OLD_BARE]
    new = {"model": "m", "answer": "Rating is class 300.", "unresolved_json": json.dumps([auto.UNKNOWN_SOURCE_MARK.format(tags="source 9")])}
    assert auto.approval_hold(new) == auto.SOURCE_HOLD


def test_ready_sends_the_hold_for_a_held_draft_and_none_for_a_clean_one(monkeypatch):
    on(monkeypatch)
    for n, (unresolved, answer, expected) in enumerate((
        ([OLD_UNKNOWN], "Rating is class 300.", auto.SOURCE_HOLD),
        ([auto.UNKNOWN_SOURCE_MARK.format(tags="source 9")], "Rating is class 300.", auto.SOURCE_HOLD),
        ([], "1. No.\n2. Rating is class 300 [S1].", auto.BARE_HOLD),
        ([], "1. Rating is class 300 [S1].", None),
    )):
        item, _ = tq.import_message(envelope(f"hold-{n}"), "u1", False, False)
        tq.add_draft(item["id"], answer, [], unresolved, None, "u1", False, False, model="invented-local-model",
                     prompt_version=auto.SYSTEM_DRAFT, question="1. What flange rating applies?")  # fmt: skip
        assert auto.ready(tq.get(item["id"], "u1", False, False))["approval_hold"] == expected


def test_every_mark_is_fifteen_words_or_fewer_and_plain():
    import re

    from app import technical_query_source_fit as F

    marks = [RC.ADVICE_MARK, RC.COST_MARK, RC.UNSOURCED_MARK, RC.REMOVED_MARK, RC.CONCLUSION_MARK, RC.CUT_OFF_MARK, RC.MID_SENTENCE_MARK,
             RC.FIRST_PERSON_MARK, F.MARK.format(tags="source 2"), F.NOT_CHECKED, F.PAST_LIMIT.format(n=3, limit=20), auto.FALSE_QUOTE_MARK,
             auto.UNKNOWN_SOURCE_MARK.format(tags="source 9"), auto.BARE_MARK, auto.SOURCE_HOLD, auto.BARE_HOLD, auto.OUTDATED_MARK,
             auto.quote_check_mark({"points": 12, "quotes": 14, "found": 9, "not_found": 5})]  # fmt: skip
    for mark in marks:
        assert len(mark.split()) <= 15, mark
        assert not re.search(r"\[?\bS\d|basis", mark), mark
