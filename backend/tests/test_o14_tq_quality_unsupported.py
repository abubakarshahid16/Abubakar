# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""A SENTENCE THE APP'S OWN CHECK FOUND UNSUPPORTED NEVER STANDS IN THE REPLY AS FACT (independent live read of 22 Dec 2026: 11 of 12
replies kept such sentences; "COMPANY confirms" with no support; an abbreviation given an invented meaning credited to its source).
Labelled in place, never rewritten; approval held until an engineer edits or removes it. Invented values; no model."""

from __future__ import annotations

import json
import re
import time

from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_jobs as J
from app import technical_query_letter as letter
from app import technical_query_unsupported as US
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)
from tests.test_u16_tq_ready import _run, query  # noqa: F401 - the ready-query fixture

REPLY = ("COMPANY has reviewed the invented request. Clause 7.1 requires invented flange class 300 [S1]. "
         "The invented licensor has approved the invented alternative design for all invented services [S2].")  # fmt: skip


def _without_labels(text: str) -> str:
    for pattern in (US.UNSUPPORTED_LOOSE, US.POSITION_LOOSE, US.ABBREVIATION_LOOSE):
        text = pattern.sub("", text)
    return re.sub(r" +", " ", text).replace(" .", ".").strip()


def test_an_unsupported_sentence_is_labelled_in_place_and_no_word_of_the_ai_changes():
    bad = "The invented licensor has approved the invented alternative design for all invented services [S2]."
    text, marks = US.label(REPLY, [bad], [])
    assert bad + " " + US.UNSUPPORTED_LABEL in text
    assert text.count(US.UNSUPPORTED_LABEL) == 1 and "Clause 7.1 requires invented flange class 300 [S1]. The" in text
    assert _without_labels(text) == REPLY  # labelled, never moved, cut or rewritten
    assert marks and marks[0].startswith(US.MARK_START) and "1 sentence whose source does not say it" in marks[0]
    assert US.label(text, [bad], [])[0].count(US.UNSUPPORTED_LABEL) == 1  # labelled once


def test_a_company_position_with_no_source_is_labelled_one_with_a_source_is_not():
    text, marks = US.label("COMPANY confirms the invented coating is acceptable. COMPANY accepts the invented flange class [S1].", [], [])
    assert "COMPANY confirms the invented coating is acceptable. " + US.POSITION_LABEL in text
    assert "COMPANY accepts the invented flange class [S1]." in text and text.count(US.POSITION_LABEL) == 1
    assert "1 COMPANY position with no source" in marks[0]


def test_an_abbreviation_given_a_meaning_no_source_holds_is_flagged():
    reply = "The invented line needs a PIB (Positive Isolation Barrier) before entry [S1]."
    text, marks = US.label(reply, [], ["Invented clause: provide a PIB before vessel entry."])
    assert "(Positive Isolation Barrier) (meaning of PIB not found in the sources - to be checked)" in text
    assert "abbreviation meaning" in marks[0]
    # the meaning stands in a source (or the query's own words): nothing said
    assert US.label(reply, [], ["PIB means Positive Isolation Barrier."])[0] == reply
    # the meaning written first, the abbreviation after
    text, _ = US.label("Fit an invented Positive Isolation Barrier (PIB) [S1].", [], [])
    assert "(PIB) (meaning of PIB not found in the sources - to be checked)" in text


def test_each_label_holds_approval_with_its_own_reason():
    for label, reason in ((US.UNSUPPORTED_LABEL, auto.UNSUPPORTED_REASON), (US.POSITION_LABEL, auto.POSITION_REASON),
                          (US.ABBREVIATION_LABEL.format(abbr="PIB"), auto.ABBREVIATION_REASON)):  # fmt: skip
        draft = {"answer": f"Invented sentence [S1]. {label}", "model": "invented-model", "citations_json": "[]"}
        reasons = auto.approval_reasons(draft)
        assert reasons == [reason], reasons  # its own reason, never doubled as "still marked to be checked"
        assert auto.approval_refusal(draft)
    # an engineer who pastes the labelled text back is held the same way
    assert auto.approval_reasons({"answer": f"Typed [S1]. {US.UNSUPPORTED_LABEL}", "model": None}) == [auto.UNSUPPORTED_REASON]


def test_the_letter_shows_the_labelled_sentence_flagged_never_as_plain_fact_and_carries_no_source_marks():
    bad = "The invented licensor has approved the invented alternative design for all invented services [S2]."
    text, _marks = US.label(REPLY, [bad], [])
    split = letter.split({"answer": text, "model": "invented-model", "citations_json": json.dumps([])}, [])
    assert split is not None
    assert "[S" not in split["text"] and "to be checked" not in split["text"]
    flagged = [e for e in split["evidence"] if e.get("flag")]
    assert any("licensor has approved" in e["sentence"] for e in flagged)


def test_the_system_draft_labels_the_sentence_its_source_does_not_say(query, monkeypatch):
    item, scope, _asked = query
    monkeypatch.setattr("app.answer.answer", lambda q, **k: {
        "answer_type": "generated", "model": "synthetic-local", "cited": [1],
        "answer": "1. COMPANY confirms the invented licensor approved the invented alternative compressor design [S1].",
        "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": "Invented clause 7.1: the flange rating shall be class 300."}]})  # fmt: skip
    monkeypatch.setattr("app.technical_query_source_fit._shown", lambda claim, source: False)  # the judge: the source does not say it
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    draft = tq.get(item["id"], "u1", False, False)["drafts"][-1]
    assert US.UNSUPPORTED_LABEL in draft["answer"]
    marks = json.loads(draft["unresolved_json"])
    assert any(m.startswith(US.MARK_START) for m in marks)
    assert auto.UNSUPPORTED_REASON in auto.approval_reasons(draft)
    assert any(m.startswith(US.MARK_START) for m in auto.stored_reply_marks(draft))


def test_label_patterns_read_long_runs_once():
    hostile = " " * 50_000 + "x"
    started = time.perf_counter()
    US.label(hostile, [hostile], [hostile])
    US.label("A" + " " * 50_000 + "(x", [], [])
    US.label("Abc" + " a" * 25_000 + " (AB)", [], [])
    for pattern in (US.UNSUPPORTED_LOOSE, US.POSITION_LOOSE, US.ABBREVIATION_LOOSE):
        pattern.search("(" + hostile)
    assert time.perf_counter() - started < 2.0
