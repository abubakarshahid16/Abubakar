# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""Technical-query reply accuracy (7 Dec 2026, from the blind benchmark's drafts and logs; invented forms, numbers and words only):

1. a signed and dated COMPANY reply whose form prints a note under the reply, or starts its COMPANY block on the next page, was read
   as UNSIGNED, so the earlier ruling never reached a later query's evidence or look-through (only signed replies may be cited);
2. stored items read by the older recogniser are read again once (state only; the work queue is never touched);
3. a Claude-app reply that hit a fault it is never shown with was refused at once, losing a whole look-through: it now gets the one
   correction retry the system draft has; a reply that stopped before its end is shown with a mark instead of refused;
4. the reply rule asks for COMPANY's position on every request and for the earlier ruling, and the look-through for both."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import correspondence, correspondence_store, db
from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_reply_checks as RC
from app.api import technical_queries as api
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)
from tests.test_u16_tq_ready import (  # noqa: F401 - the ready-query fixture
    QUOTE,
    query,
)

HEADER = "invented works project\nconflict finding clarification\ncode: PRJ-CTR-CMP-CFC-00042\nrev. 00\nsubject: invented layout finding\n"
QUESTION = "contractor requests company to confirm whether the invented pump spacing may be kept as shown on the invented layout.\n"
REPLY = "company does not accept the reduced spacing; the invented layout standard governs and the layout shall be revised."
NOTE = 'note: "invented reference 1.2.3 does not apply to this form." x1y2\n'
FORM_LINE = "this invented form is issued under invented procedure rev 2.\n"
BLOCK = (
    "position\nname\ndate\nsignature\ninvented engineer (cmp)\nsr. engineer\n11/30/26\n"
)
NAME = "CFC CFC-00042 - PRJ-CTR-CMP-CFC-00042.pdf"


def _pages(*after_reply: str, split: bool = False) -> list[str]:
    head = HEADER + QUESTION + "company evaluation\n" + REPLY + "\n"
    if split:  # the COMPANY block starts on the next page, after the page footer
        return [
            head + after_reply[0] + "page 1 of 2\n",
            HEADER + "".join(after_reply[1:]),
        ]
    return [head + "".join(after_reply)]


# ---- 1. the recogniser


def test_a_note_under_the_reply_does_not_hide_the_signed_and_dated_company_block():
    assert (
        correspondence.recognise(NAME, _pages(NOTE, FORM_LINE, BLOCK)).state
        == "approved"
    )


def test_a_company_block_on_the_next_page_is_still_the_replys_block():
    assert (
        correspondence.recognise(
            NAME, _pages(NOTE + FORM_LINE, BLOCK, split=True)
        ).state
        == "approved"
    )


def test_past_a_note_a_date_counts_only_after_the_blocks_own_labels():
    # a print date between the note and the block is not a signature; with no dated block the reply stays unsigned
    undated = BLOCK.replace("11/30/26\n", "")
    assert (
        correspondence.recognise(NAME, _pages(NOTE, "12/01/26\n", undated)).state
        == "reply_unsigned"
    )
    # a note AFTER the block's labels is the form's footer: a date after it is not the block's
    assert (
        correspondence.recognise(NAME, _pages(undated, NOTE, "12/01/26\n")).state
        == "reply_unsigned"
    )
    # the contractor's section still ends the COMPANY block wherever it is
    assert (
        correspondence.recognise(
            NAME, _pages(NOTE, "contractor acknowledgement\n", BLOCK)
        ).state
        == "reply_unsigned"
    )
    # the older footers still end it at once
    assert (
        correspondence.recognise(
            NAME, _pages("docusign envelope id: invented-1\n", BLOCK)
        ).state
        == "reply_unsigned"
    )


# ---- 2. stored items read again once


def _stored(
    doc: str, pages: list[str], state: str, version: str, read_from: str = "pages"
) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')",
            (doc, NAME, doc.ljust(64, "0"), NAME),
        )
        for n, text in enumerate(pages, 1):
            conn.execute(
                "INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                (doc, n, text, len(text)),
            )
        correspondence_store.ensure(conn)
        conn.execute(
            "INSERT INTO correspondence_items(document_id,kind,reference,number,state,reply_chars,read_from,recogniser_version,"
            "recognised_at) VALUES (?,'CFC','PRJ-CTR-CMP-CFC-42','42',?,10,?,?,'x')",
            (doc, state, read_from, version),
        )


def test_items_read_by_an_older_recogniser_get_their_state_again_and_nothing_else(
    monkeypatch,
):
    monkeypatch.setattr(correspondence_store, "enabled", lambda: True)
    _stored("doc_old", _pages(NOTE, FORM_LINE, BLOCK), "reply_unsigned", "corr-1")
    _stored(
        "doc_name",
        _pages(NOTE, FORM_LINE, BLOCK),
        "reply_unsigned",
        "corr-1",
        read_from="name",
    )
    assert correspondence_store.refresh_states() == {"read": 1, "changed": 1}
    with db.connect() as conn:
        rows = dict(
            conn.execute(
                "SELECT document_id, state FROM correspondence_items"
            ).fetchall()
        )
        versions = {
            r[0]
            for r in conn.execute(
                "SELECT recogniser_version FROM correspondence_items WHERE read_from='pages'"
            )
        }
        queue = conn.execute("SELECT query_id, queue_action FROM correspondence_items WHERE query_id IS NOT NULL OR queue_action"
                             " IS NOT NULL").fetchall()  # fmt: skip
    assert (
        queue == []
    )  # the work queue is never touched: no query opened, linked or closed
    assert rows == {
        "doc_old": "approved",
        "doc_name": "reply_unsigned",
    }  # a name-only item has no page reading to redo
    assert versions == {correspondence_store.RECOGNISER_VERSION}
    assert correspondence_store.refresh_states() == {
        "read": 0,
        "changed": 0,
    }  # once per version


def test_the_refresh_does_nothing_with_the_way_back_switch_off(monkeypatch):
    monkeypatch.setattr(correspondence_store, "enabled", lambda: False)
    assert correspondence_store.refresh_states() == {"read": 0, "changed": 0}


def test_a_now_signed_earlier_reply_is_offered_as_an_earlier_company_reply(monkeypatch):
    from app import technical_query_contracts as C

    monkeypatch.setattr(correspondence_store, "enabled", lambda: True)
    _stored("doc_old", _pages(NOTE, FORM_LINE, BLOCK), "reply_unsigned", "corr-1")
    assert C.approved_reply_ids(frozenset({"doc_old"})) == []
    correspondence_store.refresh_states()
    assert C.approved_reply_ids(frozenset({"doc_old"})) == ["doc_old"]


# ---- 3. a reply that stopped early, and the one correction retry of the requested reply


GOOD = "1. Class 300 applies [S1]."


def _answer(text: str, **extra) -> dict:
    return {"answer_type": "generated", "answer": text, "cited": [1], "model": "synthetic-local",
            "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE}], **extra}  # fmt: skip


def _evidence():
    return [
        {
            "id": "e1",
            "document_id": "d1",
            "page_start": 3,
            "page_end": 3,
            "exact_quote": QUOTE,
        }
    ]


def test_a_reply_that_ran_out_of_room_loses_only_its_unfinished_line_and_says_so():
    result, citations, _advice, fault = auto.checked_reply(_answer(GOOD + "\n2. The invented coating shall be", truncated=True),
                                                           _evidence(), "1. Rating?\n2. Coating?")  # fmt: skip
    assert (
        fault is None
        and result["answer"] == GOOD
        and citations
        and citations[0]["evidence_id"] == "e1"
    )
    assert RC.CUT_OFF_MARK in auto.reply_marks(result, None)


def test_a_last_line_ending_mid_sentence_is_kept_whole_and_marked():
    text = GOOD + "\n2. Not found in the documents searched for the invented coating"
    result, _citations, _advice, fault = auto.checked_reply(
        _answer(text), _evidence(), "1. Rating?\n2. Coating?"
    )
    assert fault is None and result["answer"] == text
    assert RC.MID_SENTENCE_MARK in auto.reply_marks(result, None)
    assert RC.MID_SENTENCE_MARK in auto.stored_reply_marks(
        {"model": "m", "unresolved_json": f'["{RC.MID_SENTENCE_MARK}"]'}
    )


def test_a_reply_that_stopped_before_any_whole_line_is_still_not_shown():
    _r, _c, _a, fault = auto.checked_reply(
        _answer("1. The invented coating shall be", truncated=True),
        _evidence(),
        "Coating?",
    )
    assert fault == RC.CUT_OFF_NOTE


def _prepared(query, monkeypatch):
    """The query after its own preparation (question proposed, a source found, the system draft written)."""
    from tests.test_u16_tq_ready import _run
    from app import technical_query_jobs as J

    item, scope, _asked = query
    monkeypatch.setattr("app.answer.answer", lambda q, **k: _answer(GOOD))
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    return item, scope


def test_the_requested_reply_gets_one_correction_retry_and_a_second_fault_still_stops_it(
    query, monkeypatch
):
    item, scope = _prepared(query, monkeypatch)
    bad = _answer('1. The contract requires "an invented phrase nobody wrote" [S1].')
    answers = [bad, _answer(GOOD)]
    monkeypatch.setattr("app.answer.answer", lambda q, **k: answers.pop(0))
    out = api.generate_query_draft(
        item["id"], scope, api.GenerateDraftIn(engine="local")
    )
    assert answers == [] and out["drafts"][-1]["answer"] == GOOD
    calls = []
    monkeypatch.setattr("app.answer.answer", lambda q, **k: calls.append(1) or bad)
    with (
        db.connect() as conn
    ):  # the reply above awaits review; a new one may replace a model's draft
        conn.execute(
            "UPDATE technical_queries SET status='drafting' WHERE id=?", (item["id"],)
        )
    with pytest.raises(HTTPException) as refused:
        api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    assert "quotation marks" in str(refused.value.detail) and len(calls) == 2


def test_the_requested_reply_that_stopped_early_is_kept_with_its_mark(
    query, monkeypatch
):
    item, scope = _prepared(query, monkeypatch)
    monkeypatch.setattr(
        "app.answer.answer",
        lambda q, **k: _answer(GOOD + "\n2. The invented", truncated=True),
    )
    out = api.generate_query_draft(
        item["id"], scope, api.GenerateDraftIn(engine="local")
    )
    draft = out["drafts"][-1]
    assert draft["answer"] == GOOD
    stored = tq.get(item["id"], "u1", False, False)["drafts"][-1]
    assert RC.CUT_OFF_MARK in auto.stored_reply_marks(stored)


# ---- 4. the rules the reply and the look-through are written under


def test_the_reply_rule_asks_for_a_position_per_request_and_the_earlier_ruling():
    from app import answer as A

    with A.query_reply():
        fitted = A._fit(A.SYSTEM_PROMPT)
    assert (
        "Open each request with COMPANY's position" in fitted
        and "never guess one" in fitted
    )
    assert "earlier approved COMPANY reply on the same matter" in fitted
    assert A._fit(A.SYSTEM_PROMPT) == A.SYSTEM_PROMPT  # chat unchanged


def test_the_look_through_asks_for_earlier_rulings_and_the_clause_deciding_a_change():
    from app import technical_query_agent as G

    assert "call earlier_replies for every subject" in G.SYSTEM
    assert "who bears its cost and schedule" in G.SYSTEM
    assert G.Investigation.PROMPT_VERSION == "tq-investigation-v4"
