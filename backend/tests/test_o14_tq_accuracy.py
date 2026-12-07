# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""Technical-query reply accuracy (7 Dec 2026, from the blind benchmark's drafts and logs; invented forms, numbers and words only):

1. a reply is a signed COMPANY reply only when the COMPANY reply section ITSELF carries a name, a date or a signature: the query's
   originator / approval rows, which carry the contractor's short name, never sign it (owner's finding, 7 Dec 2026); a printed note
   under the reply does not hide the section's own sign-off;
2. stored items read by the older recogniser are read again once (state only; the work queue is never touched);
3. a Claude-app reply that hit a fault it is never shown with was refused at once, losing a whole look-through: it now gets the one
   correction retry the system draft has; a reply that stopped before its end is shown with a mark instead of refused;
4. the reply rule asks for COMPANY's position on every request and for the earlier ruling, and the look-through for both."""

from __future__ import annotations

import json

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
#: the reply section's signature table: the contractor's own rows (originator, approver, with its short mark) and COMPANY's row
CONTRACTOR_ROWS = "discipline engineer (ctr)\ninvented originator\n11/28/26\nengineering manager (ctr)\ninvented approver\n11/29/26\n"
BLOCK = (
    "position\nname\ndate\nsignature\n"
    + CONTRACTOR_ROWS
    + "company rep.\ninvented person\n11/30/26\n"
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


def test_a_note_under_the_reply_does_not_hide_the_company_rows_own_sign_off():
    assert (
        correspondence.recognise(NAME, _pages(NOTE, FORM_LINE, BLOCK)).state
        == "approved"
    )
    item = correspondence.recognise(NAME, _pages(BLOCK))
    assert (item.state, item.reply_date) == (
        "approved",
        "2026-11-30",
    )  # COMPANY's own date, never the contractor's rows'


def test_the_contractors_own_rows_never_sign_the_reply():
    # the contractor's originator and approval rows filled and dated, COMPANY's row empty: unsigned
    empty = "position\nname\ndate\nsignature\n" + CONTRACTOR_ROWS + "company rep.\n"
    assert correspondence.recognise(NAME, _pages(empty)).state == "reply_unsigned"
    # the query's own originator block (Prepared / Approved) filled before the reply, the reply's section empty: unsigned
    originator = "prepared\napproved\ntitle: invented engineer\nname: invented originator\ndate: 11/18/26\nsignature:\n"
    pages = [
        HEADER + QUESTION + originator + "company evaluation\n" + REPLY + "\n" + empty
    ]
    assert correspondence.recognise(NAME, pages).state == "reply_unsigned"
    # a role that does not name COMPANY proves nothing, even filled; and an "approved" block under the reply ends its section
    other = "position\nname\ndate\nsignature\nsuperintendent\ninvented person\n11/30/26\ncompany rep.\n"
    assert correspondence.recognise(NAME, _pages(other)).state == "reply_unsigned"
    assert (
        correspondence.recognise(
            NAME, _pages("approved\nname: invented approver\ndate: 11/30/26\n")
        ).state
        == "reply_unsigned"
    )
    # a COMPANY row carrying the contractor's mark, or a blank placeholder, signs nothing
    marked = "position\nname\ndate\nsignature\ncompany rep. (ctr)\ninvented person\n11/30/26\n"
    assert correspondence.recognise(NAME, _pages(marked)).state == "reply_unsigned"
    blank = "position\nname\ndate\nsignature\ncompany rep.\nxxxxxx\n"
    assert correspondence.recognise(NAME, _pages(blank)).state == "reply_unsigned"


def test_the_reply_sections_own_name_or_date_signs_it():
    table = "position\nname\ndate\nsignature\ncompany rep.\n"
    assert (
        correspondence.recognise(NAME, _pages(table + "invented person\n")).state
        == "approved"
    )  # a name
    assert (
        correspondence.recognise(NAME, _pages(table + "11/30/26\n")).state == "approved"
    )  # a date
    fields = "name: invented person\ndate: 11/30/26\n"
    assert (
        correspondence.recognise(NAME, _pages(fields)).state == "approved"
    )  # the section's own labelled fields
    # both filled: the contractor's rows and COMPANY's row
    assert correspondence.recognise(NAME, _pages(BLOCK)).state == "approved"


def test_a_reply_section_on_page_two_is_signed_only_by_its_own_fields():
    originator = "prepared\napproved\nname: invented originator\ndate: 11/18/26\nsignature:\npage 1 of 2\n"
    first = HEADER + QUESTION + originator
    second = HEADER + "company evaluation\n" + REPLY + "\n"
    empty = "position\nname\ndate\nsignature\n" + CONTRACTOR_ROWS + "company rep.\n"
    assert (
        correspondence.recognise(NAME, [first, second + empty]).state
        == "reply_unsigned"
    )
    assert correspondence.recognise(NAME, [first, second + BLOCK]).state == "approved"


def test_a_sign_off_on_a_later_page_than_the_reply_is_not_taken():
    # the block opening the next page after a footer: the section's own sign-off is not proven (a known weakness, on the safe side)
    assert (
        correspondence.recognise(
            NAME, _pages(NOTE + FORM_LINE, BLOCK, split=True)
        ).state
        == "reply_unsigned"
    )


def test_past_a_note_a_date_counts_only_after_the_blocks_own_labels():
    # a print date between the note and the block is not a signature; with no dated block the reply stays unsigned
    undated = BLOCK.replace("invented person\n11/30/26\n", "")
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


EMPTY_BLOCK = "position\nname\ndate\nsignature\n"
_HEAD = HEADER + QUESTION + "company evaluation\n" + REPLY + "\n"

#: review A of the first fix (7 Dec 2026): after a note or a page footer ANY later label switched the block on, so these unsigned
#: layouts read "approved". Each must stay unsigned: a date only counts inside a real COMPANY block, with nothing else first.
UNSIGNED_LAYOUTS = {
    "empty block, then an attachment page with a date": [
        _HEAD + "note: invented note.\n" + EMPTY_BLOCK,
        "invented sketch\nDATE\n12-03-2026\ndrawn by xy\n",
    ],
    "page footer, then a transmittal's date": [
        _HEAD + "note: invented note.\npage 1 of 2\n",
        "transmittal\ndate: 03/04/2026\nattached sketch\n",
    ],
    "an attached letter's date": [
        _HEAD + "note: invented note.\n",
        "invented letter\ndate: 5 march 2026\ndear sir\n",
    ],
    "empty block, then another form's date on the next page": [
        _HEAD + "note: invented note.\n" + EMPTY_BLOCK,
        "invented inspection record\nname\ndate\n01/02/2026\n",
    ],
    "a heading, a page footer, then a date label": [
        _HEAD + "approved\npage 1 of 2\n",
        "date\n01/02/2026\n",
    ],
    "the note's own next line holds a date": [
        _HEAD + "note: invented note continues\ndate 01/02/2026\n"
    ],
    "another party's name and date": [
        _HEAD
        + "note: invented note.\nname: invented checker (third party)\ndate: 01/02/2026\n"
    ],
    "a date above the block on the next page": [
        _HEAD + "note: invented note.\npage 1 of 2\n",
        "date: 01/02/2026\ninvented continuation sheet\n" + EMPTY_BLOCK,
    ],
    # no note at all: an empty block, then an attachment's date (read approved on main before this change)
    "empty block, no note, then an attachment's date": [
        _HEAD + EMPTY_BLOCK,
        "invented sketch\nDATE\n12-03-2026\n",
    ],
    "the note's next line, then another line, then a dated block": [
        _HEAD + "note: invented note.\n" + FORM_LINE + "invented second line\n" + BLOCK
    ],
    "an empty block, then a date after a second note": [
        _HEAD + EMPTY_BLOCK + "note: invented note.\n11/30/26\n"
    ],
}


@pytest.mark.parametrize("layout", sorted(UNSIGNED_LAYOUTS))
def test_an_unsigned_layout_never_reads_signed(layout):
    assert (
        correspondence.recognise(NAME, UNSIGNED_LAYOUTS[layout]).state
        == "reply_unsigned"
    )


def test_signed_layouts_still_read_signed():
    # positive controls: the note's own next line, then the table, COMPANY's row dated
    signed = EMPTY_BLOCK + "company rep.\ninvented person\n11/30/26\n"
    assert (
        correspondence.recognise(
            NAME, [_HEAD + "note: invented note.\n" + signed]
        ).state
        == "approved"
    )
    # one block line with all four labels, COMPANY's row under it
    one_line = "position | name | date | signature\ncompany representative\ninvented person\n30 nov 2026\n"
    assert correspondence.recognise(NAME, [_HEAD + NOTE + one_line]).state == "approved"
    assert correspondence.recognise(NAME, _pages(BLOCK)).state == "approved"


def test_a_block_whose_date_is_on_a_later_page_is_not_signed():
    undated = BLOCK.replace("invented person\n11/30/26\n", "")
    pages = [_HEAD + NOTE + undated + "page 1 of 2\n", "11/30/26\n"]
    assert correspondence.recognise(NAME, pages).state == "reply_unsigned"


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


def test_the_refresh_may_downgrade_a_reply_only_the_contractors_rows_signed(
    monkeypatch,
):
    # read "approved" by an older recogniser from the contractor's own rows: read again, it is unsigned, and no longer citable
    from app import technical_query_contracts as TC

    monkeypatch.setattr(correspondence_store, "enabled", lambda: True)
    contractor_only = (
        "position\nname\ndate\nsignature\n" + CONTRACTOR_ROWS + "company rep.\n"
    )
    _stored("doc_was_signed", _pages(contractor_only), "approved", "corr-3")
    assert TC.approved_reply_ids(frozenset({"doc_was_signed"})) == ["doc_was_signed"]
    assert correspondence_store.refresh_states() == {"read": 1, "changed": 1}
    with db.connect() as conn:
        row = conn.execute(
            "SELECT state, reply_date FROM correspondence_items WHERE document_id='doc_was_signed'"
        ).fetchone()
    assert tuple(row) == ("reply_unsigned", None)
    assert TC.approved_reply_ids(frozenset({"doc_was_signed"})) == []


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


# ---- 2b. a benchmark cites an earlier reply only when it is dated BEFORE the tested query (second reviewer of #2181)


def test_a_date_is_read_both_ways_round_when_it_can_be():
    assert [d.isoformat() for d in correspondence.date_readings("03/04/2026")] == [
        "2026-03-04",
        "2026-04-03",
    ]
    assert [d.isoformat() for d in correspondence.date_readings("11/30/26")] == [
        "2026-11-30"
    ]
    assert [
        d.isoformat() for d in correspondence.date_readings("signed 30 nov 2026")
    ] == ["2026-11-30"]
    assert (
        correspondence.date_readings("rev. 00") == []
        and correspondence.date_readings("13/13/2026") == []
    )


def test_a_form_carries_its_earliest_raise_date_and_its_latest_reply_date():
    head = HEADER.replace("rev. 00\n", "rev. 00\ndate: 03/04/2026\n")
    pages = [
        head
        + QUESTION
        + "company evaluation\n"
        + REPLY
        + "\n"
        + BLOCK.replace("11/30/26", "05/06/2026")
    ]
    item = correspondence.recognise(NAME, pages)
    assert (item.state, item.form_date, item.reply_date) == (
        "approved",
        "2026-03-04",
        "2026-06-05",
    )
    unsigned = correspondence.recognise(
        NAME, [head + QUESTION + "company evaluation\n" + REPLY + "\n"]
    )
    assert (unsigned.state, unsigned.form_date, unsigned.reply_date) == (
        "reply_unsigned",
        "2026-03-04",
        None,
    )


def _reply_row(doc: str, state: str, reference: str, form_date, reply_date) -> None:
    with db.connect() as conn:
        correspondence_store.ensure(conn)
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')",
            (doc, NAME, doc.ljust(64, "0"), NAME),
        )
        conn.execute(
            "INSERT INTO correspondence_items(document_id,kind,reference,number,state,reply_chars,read_from,recogniser_version,"
            "recognised_at,numbers,form_date,reply_date) VALUES (?,'CFC',?,'1',?,10,'pages','v','x',?,?,?)",
            (doc, reference, state, reference, form_date, reply_date),
        )


def _benchmark_library():
    _reply_row(
        "tested_answer", "approved", "PRJ-CTR-CMP-CFC-90001", "2026-02-01", "2026-03-01"
    )
    _reply_row(
        "earlier", "approved", "PRJ-CTR-CMP-CFC-90002", "2026-01-01", "2026-01-20"
    )
    _reply_row(
        "same_day", "approved", "PRJ-CTR-CMP-CFC-90003", "2026-01-25", "2026-02-01"
    )
    _reply_row("later", "approved", "PRJ-CTR-CMP-CFC-90004", "2026-02-02", "2026-03-01")
    _reply_row("undated", "reply_unsigned", "PRJ-CTR-CMP-CFC-90005", "2026-01-01", None)
    _reply_row("a_question", "unanswered", "PRJ-CTR-CMP-CFC-90006", "2026-01-01", None)


@pytest.mark.parametrize("policy", ["operational", "strict"])
def test_in_a_benchmark_only_replies_dated_before_the_tested_query_are_seen(
    monkeypatch, policy
):
    monkeypatch.setattr(correspondence_store.settings, "search_holdout_policy", policy)
    _benchmark_library()
    with db.connect() as conn:
        out = correspondence_store.benchmark_out_ids(
            conn, "PRJ-CTR-CMP-CFC-90001", "CFC", "90001", "2026-12-07T10:00:00"
        )
    # the query's date is its own form's raise date (2026-02-01): its own answer, a reply of the same day, a later one and an
    # unsigned one (date not known) are out; the earlier ruling and a plain question stay
    assert out == {"tested_answer", "same_day", "later", "undated"}
    item = {
        "ref_key": "PRJ-CTR-CMP-CFC-90001",
        "ref_type": "CFC",
        "ref_number": "90001",
        "received_at": "2026-12-07T10:00:00",
    }
    assert {"tested_answer", "same_day", "later", "undated"} <= auto._held_out(item)
    assert "earlier" not in auto._held_out(item)


def test_with_no_date_for_the_query_every_reply_is_out_and_normal_use_holds_nothing(
    monkeypatch,
):
    _benchmark_library()
    monkeypatch.setattr(
        correspondence_store.settings, "search_holdout_policy", "operational"
    )
    with db.connect() as conn:
        assert correspondence_store.not_dated_before_ids(conn, None) == {
            "tested_answer",
            "earlier",
            "same_day",
            "later",
            "undated",
        }
        # the arrival date counts when it is earlier than any raise date
        assert "earlier" in correspondence_store.benchmark_out_ids(
            conn, "PRJ-CTR-CMP-CFC-99999", "CFC", "99999", "2026-01-10"
        )
    monkeypatch.setattr(
        correspondence_store.settings, "search_holdout_policy", "normal"
    )
    with db.connect() as conn:
        assert (
            correspondence_store.benchmark_out_ids(
                conn, "PRJ-CTR-CMP-CFC-90001", "CFC", "90001", None
            )
            == frozenset()
        )


def test_the_refresh_also_stores_the_two_dates(monkeypatch):
    monkeypatch.setattr(correspondence_store, "enabled", lambda: True)
    _stored("doc_old", _pages(NOTE, FORM_LINE, BLOCK), "reply_unsigned", "corr-1")
    correspondence_store.refresh_states()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT state, reply_date FROM correspondence_items WHERE document_id='doc_old'"
        ).fetchone()
    assert tuple(row) == ("approved", "2026-11-30")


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
    # the line taken out is shown beside the mark in full, never cut without a trace (owner, 15 Nov 2026)
    marks = auto.reply_marks(result, None)
    assert RC.cut_off_mark("2. The invented coating shall be") in marks
    assert (
        marks[0].startswith(RC.CUT_OFF_MARK)
        and "2. The invented coating shall be" in marks[0]
    )
    assert (
        auto.stored_reply_marks({"model": "m", "unresolved_json": json.dumps(marks)})
        == marks
    )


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
    from app import technical_query_jobs as J
    from tests.test_u16_tq_ready import _run

    item, scope, _asked = query
    monkeypatch.setattr("app.answer.answer", lambda q, **k: _answer(GOOD))
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    return item, scope


def test_the_requested_reply_gets_one_correction_retry_and_a_second_fault_still_stops_it(
    query, monkeypatch
):
    from app import technical_query_jobs as J

    item, scope = _prepared(query, monkeypatch)
    bad = _answer('1. The contract requires "an invented phrase nobody wrote" [S1].')
    answers = [bad, _answer(GOOD)]
    held = []  # ONE "being written" span over both attempts: the background draft never slips in between them

    def asked(q, **k):
        held.append(J.is_drafting(item["id"]))
        return answers.pop(0)

    spans = []
    real = J.drafting_now
    monkeypatch.setattr(J, "drafting_now", lambda qid: spans.append(qid) or real(qid))
    monkeypatch.setattr("app.answer.answer", asked)
    out = api.generate_query_draft(
        item["id"], scope, api.GenerateDraftIn(engine="local")
    )
    assert answers == [] and out["drafts"][-1]["answer"] == GOOD
    assert (
        held == [True, True] and spans == [item["id"]] and not J.is_drafting(item["id"])
    )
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
    assert RC.cut_off_mark("2. The invented") in auto.stored_reply_marks(stored)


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


# ---- 5. the source check never rests on the local AI alone, and is never skipped silently (second reviewer of #2181)

OFF_TOPIC = {
    2: "Invented clause 9.2: invoices are paid within thirty days of receipt by the paying office."
}
HYDRO = "1. The pump casing hydrotest pressure is one and a half times the design pressure [S2]."


def _local_down(monkeypatch):
    calls = []

    def down(*_a, **_k):
        calls.append(1)
        raise RuntimeError("local AI away")

    monkeypatch.setattr("app.chat_model.generate", down)
    return calls


def test_when_the_local_ai_is_away_the_connected_app_judges_and_code_checks_its_copy(
    monkeypatch,
):
    from app import technical_query_source_fit as F

    local = _local_down(monkeypatch)
    asked = []

    def app(system, prompt, tags):
        asked.append(tags)
        return "1: invoices are paid within thirty days"  # words that ARE in the source: shown, no mark

    assert F.marks(
        HYDRO + " " + HYDRO.replace("[S2]", "[S2] ").replace("1.", "2."),
        OFF_TOPIC,
        app=app,
    ) == [F.NOT_CHECKED]
    assert asked == [[2]] and local == [
        1
    ]  # ONE app request for every unjudged sentence; the away local AI asked once
    asked.clear()
    assert F.marks(HYDRO, OFF_TOPIC, app=app) == [] and asked == [[2]]
    # a copy that is NOT in the source is not taken: marked, as the local AI's
    assert F.marks(
        HYDRO, OFF_TOPIC, app=lambda *_a: "1: the hydrotest pressure is 1.5 times"
    ) == [F.MARK.format(tags="[S2]")]
    assert F.marks(HYDRO, OFF_TOPIC, app=lambda *_a: "1: NONE") == [
        F.MARK.format(tags="[S2]")
    ]


def test_when_no_ai_answers_the_reply_says_source_check_not_run(monkeypatch):
    from app import technical_query_source_fit as F

    _local_down(monkeypatch)

    def app_away(*_a):
        raise RuntimeError("app away")

    for app in (None, app_away, lambda *_a: "no numbered lines at all"):
        out = F.marks(HYDRO, OFF_TOPIC, app=app)
        assert out == [F.NOT_CHECKED] and out[0].startswith("Source check not run")


def test_sentences_past_the_limit_are_labelled_not_run(monkeypatch):
    from app import technical_query_source_fit as F

    monkeypatch.setattr(
        "app.chat_model.generate",
        lambda *_a, **_k: {"response": "invoices are paid within thirty days"},
    )
    many = "\n".join(
        HYDRO.replace("1.", f"{n}.", 1) for n in range(1, F.MAX_JUDGED + 3)
    )
    assert F.marks(many, OFF_TOPIC) == [F.PAST_LIMIT.format(n=2, limit=F.MAX_JUDGED)]


def test_the_not_run_labels_are_read_back_for_the_screen_old_and_new():
    from app import technical_query_source_fit as F

    older = F.OLDER_NOT_CHECKED + ": the AI on this computer did not answer."
    past = F.PAST_LIMIT.format(n=3, limit=F.MAX_JUDGED)
    draft = {
        "model": "m",
        "unresolved_json": json.dumps(
            [F.NOT_CHECKED, past, older, "the question's own mark"]
        ),
    }
    assert auto.stored_reply_marks(draft) == [F.NOT_CHECKED, past, older]


def test_a_requested_reply_with_no_ai_for_the_check_stores_and_shows_the_label(
    query, monkeypatch
):
    from app import technical_query_source_fit as F

    item, scope = _prepared(query, monkeypatch)
    off_topic = "1. The invented pump casing hydrotest pressure is one and a half times its design pressure [S1]."
    monkeypatch.setattr("app.answer.answer", lambda q, **k: _answer(off_topic))
    _local_down(monkeypatch)
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    current = tq.get(item["id"], "u1", False, False)
    assert F.NOT_CHECKED in json.loads(
        current["drafts"][-1]["unresolved_json"]
    )  # stored with the draft
    assert F.NOT_CHECKED in auto.stored_reply_marks(
        current["drafts"][-1]
    )  # read back for the screen beside the reply
    assert F.NOT_CHECKED in str(auto.ready(current))  # and in what the TQ page is given


def test_the_app_judge_is_offered_only_for_an_app_reply_and_carries_only_the_checked_sources(
    monkeypatch,
):
    import contextlib

    from app import claude_approved, claude_host

    lanes, carried, engines = [], [], []
    monkeypatch.setattr(claude_host, "ready", lambda feature: (True, None))
    result = {"passages": [{"document_id": "doc_a"}, {"document_id": "doc_b"}]}
    assert (
        api._source_check_app(False, result, contextlib.nullcontext) is None
    )  # a local reply: the local AI only

    @contextlib.contextmanager
    def lane():
        lanes.append(1)
        yield

    @contextlib.contextmanager
    def carrying(ids):
        carried.append(set(ids))
        yield

    monkeypatch.setattr(claude_approved, "carrying", carrying)
    monkeypatch.setattr(
        "app.chat_model.generate",
        lambda s, p, **k: engines.append(k["engine"]) or {"response": "1: x"},
    )
    ask = api._source_check_app(True, result, lane)
    assert ask("system", "prompt", [2]) == "1: x"
    assert lanes == [1] and carried == [{"doc_b"}]
    assert isinstance(
        engines[0], claude_host.HostProvider
    )  # the connected app, never the Claude API
    monkeypatch.setattr(claude_host, "ready", lambda feature: (False, "away"))
    assert api._source_check_app(True, result, lane) is None


def test_a_refused_quote_is_logged_by_its_kind_and_masked_shape_never_its_words(caplog):
    sources = {
        1: "Invented clause 4.1: the flange rating shall be Class 300.",
        2: "Invented clause 7.2: paint to system B.",
    }
    kinds = auto.false_quote_kinds(
        '1. The rating is "paint to system B" [S1].\n2. It says "the  FLANGE rating shall" [S1].\n'
        '3. It says "rating shall flange be" [S1].\n4. It says "nothing like this at all" [S1].',
        sources,
    )
    assert [k["kind"] for k in kinds] == [
        "other_source",
        "case_or_spacing",
        "words_all_there",
        "not_there",
    ]
    assert all(
        set(k["shape"]) <= set("xX9 .:-") for k in kinds
    )  # no letter or digit survives
    with caplog.at_level("WARNING"):
        _r, _c, _a, fault = auto.checked_reply(_answer('1. The contract says "an invented phrase nobody wrote" [S1].'),
                                               _evidence(), "1. Rating?")  # fmt: skip
    assert fault == auto.FALSE_QUOTE
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "not_there" in logged and "invented phrase" not in logged
