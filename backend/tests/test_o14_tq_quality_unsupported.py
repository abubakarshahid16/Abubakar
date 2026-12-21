# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""A SENTENCE THE APP'S OWN CHECK FOUND UNSUPPORTED NEVER STANDS IN THE REPLY AS FACT (independent live read of 22 Dec 2026: 11 of 12
replies kept such sentences; "COMPANY confirms" with no support; an abbreviation given an invented meaning credited to its source).
Labelled in place, never rewritten; approval held until an engineer edits or removes it. Invented values; no model."""

from __future__ import annotations

import json
import re
import time

import pytest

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
    # the AI's own expansion, to be checked (never called unsupported), labelled at the END of its sentence
    assert text == reply + " (meaning of PIB: the AI's expansion, not in the sources - to be checked)"
    assert "abbreviation meaning" in marks[0] and "unsupported" not in text
    # the meaning stands in a source (or the query's own words): nothing said
    assert US.label(reply, [], ["PIB means Positive Isolation Barrier."])[0] == reply
    # the meaning written first, the abbreviation after
    text, _ = US.label("Fit an invented Positive Isolation Barrier (PIB) [S1].", [], [])
    assert text.endswith("(PIB) [S1]. (meaning of PIB: the AI's expansion, not in the sources - to be checked)")


def test_each_label_holds_approval_naming_its_sentence():
    for label, reason in ((US.UNSUPPORTED_LABEL, auto.UNSUPPORTED_REASON), (US.POSITION_LABEL, auto.POSITION_REASON),
                          (US.ABBREVIATION_LABEL.format(abbr="PIB"), auto.ABBREVIATION_REASON)):  # fmt: skip
        draft = {"answer": f"Invented first sentence [S1]. Invented sentence [S1]. {label}", "model": "invented-model",
                 "citations_json": "[]"}  # fmt: skip
        reasons = auto.approval_reasons(draft)
        # its own reason naming WHICH sentence, never doubled as "still marked to be checked"
        assert reasons == [f"{reason}. Point 1: “Invented sentence.”."], reasons
        assert auto.approval_refusal(draft)
    # an engineer who pastes the labelled text back is held the same way
    assert auto.approval_reasons({"answer": f"Typed [S1]. {US.UNSUPPORTED_LABEL}", "model": None}) == [
        f"{auto.UNSUPPORTED_REASON}. Point 1: “Typed.”."]


# ------------------------------------------------------------------ review A of #2329: found on the unlabelled reply, inserted in one pass


@pytest.mark.parametrize("positions", [1, 2, 3])
def test_every_company_position_after_an_unsupported_sentence_is_labelled(positions):
    bad = "The invented spacing is 4 inch [S2]."
    reply = bad + "".join(f" COMPANY confirms the invented spacing number {n}." for n in range(positions))
    text, marks = US.label(reply, [bad], [])
    assert text.count(US.POSITION_LABEL) == positions and text.count(US.UNSUPPORTED_LABEL) == 1
    assert f"{positions} COMPANY position" in marks[0]
    assert bad + " " + US.UNSUPPORTED_LABEL + " COMPANY confirms" in text
    split = letter.split({"answer": text, "model": "invented-model", "citations_json": "[]"}, [])
    flagged = [e["sentence"] for e in split["evidence"] if e.get("flag")]
    assert sum("COMPANY confirms" in s for s in flagged) == positions  # never plain letter text


def test_mixed_kinds_on_one_line_each_get_their_own_label_once():
    bad = "The invented licensor approved the invented design [S1]."
    reply = f"{bad} Company does not accept the invented ESD (Emergency Shut Down) layout. COMPANY accepts the invented ring [S2]."
    text, marks = US.label(reply, [bad], [])
    assert text.count(US.UNSUPPORTED_LABEL) == 1 and text.count(US.POSITION_LABEL) == 1  # lower-case "Company" too
    assert "layout. " + US.POSITION_LABEL + " (meaning of ESD" in text
    assert "ring [S2]." in text and text.endswith("ring [S2].")
    assert US.label(text, [bad], [])[0] == text  # labelled once: a second pass adds nothing


def test_a_request_and_a_position_whose_source_follows_are_not_held():
    reply = "COMPANY requires the CONTRACTOR to state the invented flange rating. COMPANY accepts the invented deviation. See [S1]."
    text, marks = US.label(reply, [], [])
    assert text == reply and marks == []
    # a position that is a position, with "requires" of its own
    assert US.POSITION_LABEL in US.label("COMPANY requires an invented hydrotest at site.", [], [])[0]


def test_one_click_resolutions():
    text, _ = US.label("COMPANY confirms the invented spacing. The invented ring is fitted [S1].", ["The invented ring is fitted [S1]."], [])
    holds = US.holds(text)
    assert [(h["n"], h["kind"]) for h in holds] == [(1, US.POSITION), (2, US.UNSUPPORTED)]
    assert holds[0]["sentence"] == "COMPANY confirms the invented spacing." and holds[1]["sentence"] == "The invented ring is fitted [S1]."
    assert US.resolve(text, 1, US.IS_REQUEST) == "COMPANY confirms the invented spacing. The invented ring is fitted [S1]. " + US.UNSUPPORTED_LABEL
    assert US.resolve(text, 2, US.REMOVE) == "COMPANY confirms the invented spacing. " + US.POSITION_LABEL
    assert US.resolve(text, 2, US.CONFIRMED).endswith("fitted [S1].")
    with pytest.raises(ValueError):
        US.resolve(text, 2, US.IS_REQUEST)  # only a position can be a request
    with pytest.raises(ValueError):
        US.resolve(text, 9, US.REMOVE)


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
    assert any(r.startswith(auto.UNSUPPORTED_REASON) for r in auto.approval_reasons(draft))
    assert any(m.startswith(US.MARK_START) for m in auto.stored_reply_marks(draft))
    # the one check a letter release calls: False while the hold stands
    assert auto.letter_may_be_released(tq.get(item["id"], "u1", False, False)) is False

    # one click, with a recorded reason: a new version (the earlier kept), the label gone, the history says who, which point and why
    from fastapi import HTTPException

    from app import db
    from app.api import technical_queries as api

    listed = api._safe_item(tq.get(item["id"], "u1", False, False), scope)["reply_holds"]
    assert listed["draft_id"] == draft["id"] and [p["kind"] for p in listed["points"]] == [US.UNSUPPORTED]
    assert [a["words"] for a in listed["points"][0]["actions"]] == ["Confirmed with this source", "Remove sentence"]
    assert "[S" not in listed["points"][0]["sentence"]
    with pytest.raises(HTTPException) as no_reason:
        api.resolve_query_hold(item["id"], draft["id"], 1, api.HoldIn(action="confirmed_with_source"), scope)
    assert no_reason.value.status_code == 422
    got = api.resolve_query_hold(item["id"], draft["id"], 1, api.HoldIn(action="confirmed_with_source", reason="invented clause 7.1"),
                                 scope)  # fmt: skip
    assert len(got["drafts"]) == 2 and US.UNSUPPORTED_LABEL not in got["drafts"][-1]["answer"]
    assert got["drafts"][0]["answer"] == draft["answer"]  # the earlier version stays
    assert got["reply_holds"]["draft_id"] == got["drafts"][-1]["id"] and got["reply_holds"]["points"] == []
    assert not any(r.startswith(auto.UNSUPPORTED_REASON) for r in auto.approval_reasons(got["drafts"][-1]))
    with db.connect() as conn:
        event = conn.execute("SELECT actor_user_id, detail FROM query_events WHERE query_id=? AND event='reply_point_resolved'",
                             (item["id"],)).fetchone()  # fmt: skip
    assert event["actor_user_id"] == "u1" and "action=confirmed_with_source" in event["detail"] and "invented clause 7.1" in event["detail"]
    with pytest.raises(HTTPException) as stale:  # an older version is never resolved
        api.resolve_query_hold(item["id"], draft["id"], 1, api.HoldIn(action="remove_sentence"), scope)
    assert stale.value.status_code == 409


def test_letter_may_be_released_is_false_while_any_hold_stands():
    clean = {"answer": "COMPANY accepts the invented ring [S1].", "model": None, "citations_json": "[]"}
    assert auto.letter_may_be_released({"drafts": [clean]}) is True
    assert auto.letter_may_be_released({"drafts": []}) is False
    for label in (US.UNSUPPORTED_LABEL, US.POSITION_LABEL, US.ABBREVIATION_LABEL.format(abbr="ESD"), "(invented - to be checked)"):
        assert auto.letter_may_be_released({"drafts": [{**clean, "answer": clean["answer"] + " " + label}]}) is False


def test_label_patterns_read_long_runs_once():
    hostile = " " * 50_000 + "x"
    started = time.perf_counter()
    US.label(hostile, [hostile], [hostile])
    US.label("A" + " " * 50_000 + "(x", [], [])
    US.label("Abc" + " a" * 25_000 + " (AB)", [], [])
    for pattern in (US.UNSUPPORTED_LOOSE, US.POSITION_LOOSE, US.ABBREVIATION_LOOSE):
        pattern.search("(" + hostile)
    assert time.perf_counter() - started < 2.0
