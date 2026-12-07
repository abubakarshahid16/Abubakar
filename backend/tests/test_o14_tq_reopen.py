"""Reopen for review (owner request, 7 Dec 2026): items treated as answered under an earlier rule are offered to an engineer, who reopens
each by a click. Invented numbers and words only; no Gmail call, no paid call."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import correspondence_reopen as R
from app import correspondence_store, db
from app import technical_queries as tq
from app.access import AccessScope
from app.api import technical_queries as api
from tests.test_tq_g_feature_off import (  # noqa: F401 - the autouse database fixture
    REVIEWER,
    on,
    storage,
)

NAME = "CFC CFC-90042 - PRJ-CTR-CMP-CFC-90042.pdf"


def _item(
    doc: str, reference: str, state: str, action: str | None, query_id=None
) -> None:
    with db.connect() as conn:
        correspondence_store.ensure(conn)
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')",
            (doc, f"{reference}.pdf", doc.ljust(64, "0"), NAME),
        )
        conn.execute(
            "INSERT INTO correspondence_items(document_id,kind,reference,number,state,subject,reply_chars,read_from,recogniser_version,"
            "recognised_at,query_id,queue_action) VALUES (?,'CFC',?,'1',?,'invented subject',10,'pages','corr-5','x',?,?)",
            (doc, reference, state, query_id, action),
        )


def _closed_query(reference: str, doc: str) -> str:
    """A query the library opened and an earlier rule closed untouched (what `_close_answered` did)."""
    from types import SimpleNamespace

    from app import correspondence_queue as queue

    qid = queue._open(doc, SimpleNamespace(reference=reference), [])
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET status='resolved', resolved_at='x', resolution_reason=? WHERE id=?",
            (R.CLOSED_REASON, qid),
        )
    return qid


def _library(monkeypatch):
    on(monkeypatch)
    _item("d_none", "PRJ-CTR-CMP-CFC-90001", "reply_unsigned", "answered_in_library")
    _item("d_closed", "PRJ-CTR-CMP-CFC-90002", "unanswered", "closed_answered")
    qid = _closed_query("PRJ-CTR-CMP-CFC-90002", "d_closed")
    with db.connect() as conn:
        conn.execute(
            "UPDATE correspondence_items SET query_id=? WHERE document_id='d_closed'",
            (qid,),
        )
    _item(
        "d_still", "PRJ-CTR-CMP-CFC-90003", "approved", "answered_in_library"
    )  # still approved: not offered
    _item(
        "d_open", "PRJ-CTR-CMP-CFC-90004", "unanswered", "opened"
    )  # never answered: not offered
    return qid


REV = AccessScope(
    "u1", frozenset({"d_none", "d_closed", "d_still", "d_open"}), capabilities=REVIEWER
)


def test_offers_are_the_items_answered_under_the_earlier_rule_and_no_longer_approved(
    monkeypatch,
):
    _library(monkeypatch)
    out = api.reopen_offers(REV)["items"]
    assert {(i["document_id"], i["what_happened"]) for i in out} == {
        ("d_none", "no_query_opened"),
        ("d_closed", "query_closed"),
    }
    assert {i["reference"] for i in out} == {
        "PRJ-CTR-CMP-CFC-90001",
        "PRJ-CTR-CMP-CFC-90002",
    }
    # a document the person may not read is not mentioned
    narrow = AccessScope("u1", frozenset({"d_none"}), capabilities=REVIEWER)
    assert [i["document_id"] for i in api.reopen_offers(narrow)["items"]] == ["d_none"]


def test_a_number_still_answered_by_an_approved_document_is_not_offered(monkeypatch):
    _library(monkeypatch)
    _item("d_other", "PRJ-CTR-CMP-CFC-90001", "approved", "answered_in_library")
    assert "d_none" not in {i["document_id"] for i in api.reopen_offers(REV)["items"]}


def test_reopening_with_no_query_opens_one_and_a_second_click_does_nothing(monkeypatch):
    _library(monkeypatch)
    scope = AccessScope("u1", frozenset({"d_none"}), capabilities=REVIEWER)
    first = api.reopen_for_review("d_none", scope)
    assert first["result"] == "reopened" and first["query_id"]
    with db.connect() as conn:
        row = conn.execute(
            "SELECT query_id, queue_action FROM correspondence_items WHERE document_id='d_none'"
        ).fetchone()
        events = conn.execute(
            "SELECT event, detail, actor_user_id FROM query_events WHERE query_id=?",
            (first["query_id"],),
        ).fetchall()
        n = conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0]
    assert tuple(row) == (first["query_id"], "reopened")
    assert ("reopened", R.EVENT_DETAIL, "u1") in {tuple(e) for e in events}
    second = api.reopen_for_review("d_none", scope)
    assert second["result"] == "nothing_to_do"
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0] == n
    assert "d_none" not in {i["document_id"] for i in api.reopen_offers(scope)["items"]}


def test_reopening_a_closed_query_opens_it_clears_the_resolution_and_is_idempotent(
    monkeypatch,
):
    qid = _library(monkeypatch)
    out = api.reopen_for_review("d_closed", REV)
    assert out == {"result": "reopened", "query_id": qid}
    with db.connect() as conn:
        q = conn.execute(
            "SELECT status, resolved_at, resolution_reason FROM technical_queries WHERE id=?",
            (qid,),
        ).fetchone()
        ev = conn.execute(
            "SELECT detail, actor_user_id FROM query_events WHERE query_id=? AND event='reopened'",
            (qid,),
        ).fetchall()
    assert tuple(q) == ("received", None, None) and [tuple(e) for e in ev] == [
        (R.EVENT_DETAIL, "u1")
    ]
    assert api.reopen_for_review("d_closed", REV)["result"] == "nothing_to_do"
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM query_events WHERE query_id=? AND event='reopened'",
                (qid,),
            ).fetchone()[0]
            == 1
        )


def test_a_query_a_person_closed_is_never_reopened(monkeypatch):
    qid = _library(monkeypatch)
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET resolution_reason='closed by an engineer' WHERE id=?",
            (qid,),
        )
    assert api.reopen_for_review("d_closed", REV)["result"] == "nothing_to_do"
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT status FROM technical_queries WHERE id=?", (qid,)
            ).fetchone()[0]
            == "resolved"
        )


def test_a_plain_user_or_an_unreadable_document_is_refused_and_nothing_changes(
    monkeypatch,
):
    _library(monkeypatch)
    plain = AccessScope("u1", frozenset({"d_none"}), capabilities=frozenset())
    for call in (
        lambda: api.reopen_for_review("d_none", plain),
        lambda: api.reopen_offers(plain),
    ):
        with pytest.raises(HTTPException) as exc:
            call()
        assert exc.value.status_code == 403
    blind = AccessScope("u1", frozenset(), capabilities=REVIEWER)
    with pytest.raises(HTTPException) as exc:
        api.reopen_for_review("d_none", blind)
    assert exc.value.status_code == 403
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT queue_action FROM correspondence_items WHERE document_id='d_none'"
            ).fetchone()[0]
            == "answered_in_library"
        )


def test_the_item_still_approved_is_not_reopened(monkeypatch):
    _library(monkeypatch)
    assert api.reopen_for_review("d_still", REV)["result"] == "nothing_to_do"
    assert api.reopen_for_review("d_open", REV)["result"] == "nothing_to_do"


def test_start_up_and_the_re_derive_reopen_nothing(monkeypatch):
    _library(monkeypatch)
    monkeypatch.setattr(correspondence_store, "enabled", lambda: True)
    correspondence_store.refresh_states()
    tq.ensure_schema()
    with db.connect() as conn:
        actions = dict(
            conn.execute(
                "SELECT document_id, queue_action FROM correspondence_items"
            ).fetchall()
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM query_events WHERE event='reopened'"
            ).fetchone()[0]
            == 0
        )
    assert (
        actions["d_none"] == "answered_in_library"
        and actions["d_closed"] == "closed_answered"
    )
