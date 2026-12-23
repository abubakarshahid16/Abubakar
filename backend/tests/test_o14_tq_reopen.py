"""Reopen for review (owner request, 7 Dec 2026): items treated as answered under an earlier rule are offered to an engineer, who reopens
each by a click. Invented numbers and words only; no Gmail call, no paid call."""

from __future__ import annotations

import time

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


# ---- a number that already has a query is linked, never joined or duplicated (final review of #2185)


def _other_query(
    reference: str, provider: str, mailbox: str, status: str, reason: str | None = None
) -> str:
    from tests.test_technical_queries import envelope

    env = {
        **envelope(f"m-{provider}-{mailbox}"),
        "provider": provider,
        "mailbox_id": mailbox,
        "provider_thread_id": f"t-{mailbox}",
        "subject": f"{reference} invented question",
    }
    query, _dup = tq.import_message(env, None, True, True)
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET status=?, resolution_reason=?, resolved_at=? WHERE id=?",
            (
                status,
                reason,
                "2026-12-01T00:00:00+00:00" if status == "resolved" else None,
                query["id"],
            ),
        )
    return query["id"]


@pytest.mark.parametrize(
    ("provider", "mailbox", "status", "reason"),
    [
        ("manual", "", "resolved", "answered by phone"),
        ("manual", "", "sent", None),
        ("gmail", "mbx-other", "triage", None),
    ],
)
def test_a_number_with_a_query_already_is_linked_and_that_query_is_left_as_it_is(
    monkeypatch, provider, mailbox, status, reason
):
    on(monkeypatch)
    ref = "PRJ-CTR-CMP-CFC-90031"
    _item("d_link", ref, "reply_unsigned", "answered_in_library")
    qid = _other_query(ref, provider, mailbox, status, reason)
    with db.connect() as conn:
        before = conn.execute(
            "SELECT status, resolution_reason, updated_at FROM technical_queries WHERE id=?",
            (qid,),
        ).fetchone()
        msgs = conn.execute("SELECT COUNT(*) FROM query_messages").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0]
    scope = AccessScope("u1", frozenset({"d_link"}), capabilities=REVIEWER)
    out = api.reopen_for_review("d_link", scope)
    assert out == {"result": "linked", "query_id": qid}
    with db.connect() as conn:
        after = conn.execute(
            "SELECT status, resolution_reason, updated_at FROM technical_queries WHERE id=?",
            (qid,),
        ).fetchone()
        assert tuple(after) == tuple(before)
        assert conn.execute("SELECT COUNT(*) FROM query_messages").fetchone()[0] == msgs
        assert (
            conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0]
            == total
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM query_events WHERE event='reopened'"
            ).fetchone()[0]
            == 0
        )
        assert tuple(
            conn.execute(
                "SELECT queue_action, query_id FROM correspondence_items WHERE document_id='d_link'"
            ).fetchone()
        ) == ("linked", qid)
    assert "d_link" not in {i["document_id"] for i in api.reopen_offers(scope)["items"]}
    assert api.reopen_for_review("d_link", scope)["result"] == "nothing_to_do"


def test_a_row_read_by_an_older_recogniser_never_counts_as_an_earlier_reply(
    monkeypatch,
):
    from app import correspondence_queue as queue
    from app import technical_query_contracts as TC

    on(monkeypatch)
    _item("d_new", "PRJ-CTR-CMP-CFC-90041", "approved", "linked")
    _item("d_old", "PRJ-CTR-CMP-CFC-90042", "approved", "linked")
    with db.connect() as conn:
        conn.execute(
            "UPDATE correspondence_items SET recogniser_version='corr-5' WHERE document_id='d_new'"
        )
        conn.execute(
            "UPDATE correspondence_items SET recogniser_version='corr-4' WHERE document_id='d_old'"
        )
        _item("d_asker", "PRJ-CTR-CMP-CFC-90042", "unanswered", None)
    assert TC.approved_reply_ids(frozenset({"d_new", "d_old"})) == ["d_new"]
    with db.connect() as conn:
        assert not queue._answered_elsewhere(conn, "d_asker", "PRJ-CTR-CMP-CFC-90042")


# ---- one entry per query reference (follow-up of #2185)

REF = "PRJ-CTR-CMP-CFC-90051"


def _two_items(monkeypatch, second_state="reply_unsigned"):
    on(monkeypatch)
    _item("d_form", REF, "unanswered", "answered_in_library")
    _item("d_copy", REF, second_state, "answered_in_library")


def test_two_items_of_one_reference_are_one_entry_one_query_and_both_marked(monkeypatch):
    _two_items(monkeypatch)
    scope = AccessScope("u1", frozenset({"d_form", "d_copy"}), capabilities=REVIEWER)
    out = api.reopen_offers(scope)["items"]
    assert len(out) == 1 and out[0]["reference"] == REF
    assert sorted(out[0]["document_ids"]) == ["d_copy", "d_form"]
    first = api.reopen_for_review(out[0]["document_id"], scope)
    assert first["result"] == "reopened" and first["query_id"]
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0] == 1
        rows = conn.execute("SELECT queue_action, query_id FROM correspondence_items").fetchall()
        assert {tuple(r) for r in rows} == {("reopened", first["query_id"])}
        n = conn.execute(
            "SELECT COUNT(*) FROM query_events WHERE event='reopened' AND actor_user_id='u1'"
        ).fetchone()[0]
    assert n == 1
    assert api.reopen_offers(scope)["items"] == []
    # a second click, on either item, does nothing
    for d in ("d_form", "d_copy"):
        assert api.reopen_for_review(d, scope)["result"] == "nothing_to_do"
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0] == 1


def test_one_closed_item_and_one_library_item_of_a_reference_reopen_the_one_query(monkeypatch):
    on(monkeypatch)
    _item("d_closed", REF, "unanswered", "closed_answered")
    qid = _closed_query(REF, "d_closed")
    with db.connect() as conn:
        conn.execute("UPDATE correspondence_items SET query_id=? WHERE document_id='d_closed'", (qid,))
    _item("d_lib", REF, "reply_unsigned", "answered_in_library")
    scope = AccessScope("u1", frozenset({"d_closed", "d_lib"}), capabilities=REVIEWER)
    out = api.reopen_offers(scope)["items"]
    assert len(out) == 1 and out[0]["what_happened"] == "query_closed"
    # clicking through the library item reopens the closed query, opens no second one
    assert api.reopen_for_review("d_lib", scope) == {"result": "reopened", "query_id": qid}
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0] == 1
        assert conn.execute("SELECT status FROM technical_queries WHERE id=?", (qid,)).fetchone()[0] == "received"
        rows = conn.execute("SELECT queue_action, query_id FROM correspondence_items").fetchall()
        assert {tuple(r) for r in rows} == {("reopened", qid)}
    assert api.reopen_for_review("d_closed", scope)["result"] == "nothing_to_do"


def test_an_entry_is_hidden_when_the_caller_reads_none_of_its_items_and_lists_only_readable_ids(monkeypatch):
    _two_items(monkeypatch)
    blind = AccessScope("u1", frozenset({"d_unrelated"}), capabilities=REVIEWER)
    assert api.reopen_offers(blind)["items"] == []
    one = AccessScope("u1", frozenset({"d_copy"}), capabilities=REVIEWER)
    out = api.reopen_offers(one)["items"]
    assert len(out) == 1 and out[0]["document_ids"] == ["d_copy"] and out[0]["document_id"] == "d_copy"
    # the query is opened through the readable item; the unreadable one is marked with the same query
    res = api.reopen_for_review("d_copy", one)
    assert res["result"] == "reopened"
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0] == 1
        assert {r[0] for r in conn.execute("SELECT query_id FROM correspondence_items")} == {res["query_id"]}
    with pytest.raises(HTTPException) as exc:
        api.reopen_for_review("d_form", one)
    assert exc.value.status_code == 403


def test_a_plain_user_cannot_reopen_a_grouped_query(monkeypatch):
    _two_items(monkeypatch)
    plain = AccessScope("u1", frozenset({"d_form", "d_copy"}), capabilities=frozenset())
    for call in (lambda: api.reopen_for_review("d_form", plain), lambda: api.reopen_offers(plain)):
        with pytest.raises(HTTPException) as exc:
            call()
        assert exc.value.status_code == 403
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0] == 0
        assert {r[0] for r in conn.execute("SELECT queue_action FROM correspondence_items")} == {"answered_in_library"}


def test_a_reference_with_an_existing_query_links_every_item_and_opens_none(monkeypatch):
    _two_items(monkeypatch)
    qid = _other_query(REF, "manual", "", "sent")
    scope = AccessScope("u1", frozenset({"d_form", "d_copy"}), capabilities=REVIEWER)
    assert api.reopen_for_review("d_form", scope) == {"result": "linked", "query_id": qid}
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM technical_queries").fetchone()[0] == 1
        assert {tuple(r) for r in conn.execute("SELECT queue_action, query_id FROM correspondence_items")} == {("linked", qid)}


def test_the_offer_ignores_an_approved_row_of_an_older_recogniser(monkeypatch):
    _two_items(monkeypatch)
    _item("d_old_ok", REF, "approved", "linked")
    with db.connect() as conn:
        conn.execute("UPDATE correspondence_items SET recogniser_version='corr-4' WHERE document_id='d_old_ok'")
    scope = AccessScope("u1", frozenset({"d_form", "d_copy"}), capabilities=REVIEWER)
    assert len(api.reopen_offers(scope)["items"]) == 1
    with db.connect() as conn:
        conn.execute("UPDATE correspondence_items SET recogniser_version=? WHERE document_id='d_old_ok'", (R.RECOGNISER_VERSION,))
    assert api.reopen_offers(scope)["items"] == []


def test_a_number_already_waiting_in_the_queries_list_is_not_offered(monkeypatch):
    """24 Dec 2026: six of nineteen offers stood in the list already, waiting for review: "closed" was not true of them."""
    from types import SimpleNamespace

    from app import correspondence_queue as queue

    _library(monkeypatch)
    queue._open("d_none", SimpleNamespace(reference="PRJ-CTR-CMP-CFC-90001"), [])
    assert [i["reference"] for i in api.reopen_offers(REV)["items"]] == ["PRJ-CTR-CMP-CFC-90002"]


def test_the_title_shown_is_the_best_one_any_readable_copy_holds(monkeypatch):
    """24 Dec 2026: one form is stored twice and the poorer scan's title was shown, with the document number in front."""
    _library(monkeypatch)
    _item("d_copy", "PRJ-CTR-CMP-CFC-90001", "reply_unsigned", "answered_in_library")
    words = {"d_none": "ABC DOC-X1-AB-01 6!N~x1-rSd 0oe z-0", "d_copy": "AB_CD_DOC-X1-AB-01 Invented Shed Lid Material", "d_hidden": "Words nobody may read here at all"}
    with db.connect() as conn:
        for doc, subject in words.items():
            conn.execute("UPDATE correspondence_items SET subject=? WHERE document_id=?", (subject, doc))
    scope = AccessScope("u1", frozenset({"d_none", "d_copy", "d_closed"}), capabilities=REVIEWER)
    shown = {i["reference"]: i["subject"] for i in api.reopen_offers(scope)["items"]}
    assert shown["PRJ-CTR-CMP-CFC-90001"] == "AB CD DOC-X1-AB-01 Invented Shed Lid Material"


@pytest.mark.parametrize("stored,shown", [
    ("SHED DOC-X1-AB-01 ABCD Blue Lid", "SHED DOC-X1-AB-01 ABCD Blue Lid"),
    ("NO HOT WORK near the lid", "NO HOT WORK near the lid"),
    ("PUMP P-101-A-B seal leak", "PUMP P-101-A-B seal leak"),
    ("6-P-7-A1A support clash", "6-P-7-A1A support clash"),
    ("Lid 12.5mm x 3.0mm", "Lid 12.5mm x 3.0mm"),
    ("Change of valve XV-7-A material", "Change of valve XV-7-A material"),
    ("P&ID mismatch", "P&ID mismatch"), ("Vendor's datasheet", "Vendor's datasheet"), ("Shed\u2019s P&ID notes", "Shed\u2019s P&ID notes"), ('Lid 10" wide, hinge\u2019s pin', 'Lid 10" wide, hinge\u2019s pin'),
    ("AB_CD_Shed Paint", "AB CD Shed Paint"), ("6!N~x1-rSa-00z oe", None), (None, None),
])
def test_a_title_reads_plainly_or_is_left_out(stored, shown):
    assert R.plain_title(stored) == shown


@pytest.mark.parametrize("status", ["duplicate", "cancelled"])
def test_a_query_that_is_shut_does_not_hide_the_offer(monkeypatch, status):
    from types import SimpleNamespace

    from app import correspondence_queue as queue

    _library(monkeypatch)
    qid = queue._open("d_none", SimpleNamespace(reference="PRJ-CTR-CMP-CFC-90001"), [])
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status=? WHERE id=?", (status, qid))
    assert "PRJ-CTR-CMP-CFC-90001" in [i["reference"] for i in api.reopen_offers(REV)["items"]]


def test_a_long_run_of_numbers_is_judged_at_once():
    started = time.monotonic()
    R.plain_title("1." * 199 + "1!")
    assert time.monotonic() - started < 1.0
