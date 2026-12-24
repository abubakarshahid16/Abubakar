"""A technical query's OWN attachments are read in a benchmark too, every skip of the picture pass is stored and logged, and a query
opened by a person catches up on attachments never read (fix of 15 Dec 2026). Before it: a benchmark query with no date of its own
held out every correspondence item, its own attachments included, so the pass read nothing and said nothing. Still never another
query's attachment, never a filed one the caller may not read, never a blocked one. Invented values (TQ-90012, ZQ); no network."""

from __future__ import annotations

import logging

from app import (
    correspondence_store,
    db,
    technical_query_material,
    technical_query_pictures,
)
from app.aim_review import parts
from app.config import settings
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    draft_ready,
    storage,
)
from tests.test_wp007_tq_material import (  # noqa: F401 - app_lane: the fixture
    _attach,
    _mark,
    app_lane,
)
from tests.test_wp007_tq_pictures import _app, _fake_parts_read

ALLOWED = frozenset({"d1"})
READING = {
    "kind": "drawing",
    "reading": "Invented sketch: nozzle ZQ-1.",
    "not_understood": "",
}


def _correspondence(doc: str, reference: str | None, state: str = "unanswered") -> None:
    """A correspondence row as the recogniser stores one for every query attachment (no dates: the query cannot be dated)."""
    with db.connect() as conn:
        correspondence_store.ensure(conn)
        conn.execute(
            "INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) "
            "VALUES (?,'invented-item.pdf',?,1,'invented-item.pdf','ready','x')",
            (doc, doc.ljust(64, "0")),
        )
        conn.execute(
            "INSERT OR REPLACE INTO correspondence_items(document_id,kind,reference,number,state,read_from,recogniser_version,"
            "recognised_at,numbers) VALUES (?,?,?,?,?,'name','v','x',?)",
            (
                doc,
                "TQ" if reference else "other",
                reference,
                "90012" if reference else None,
                state,
                reference or "",
            ),
        )


def _benchmark_query(monkeypatch, ref_key: str | None = None):
    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    if ref_key:
        with db.connect() as conn:
            conn.execute(
                "UPDATE technical_queries SET ref_key=?, ref_type='TQ', ref_number='90012' WHERE id=?",
                (ref_key, item["id"]),
            )
    return item


def test_a_benchmark_query_without_a_date_keeps_its_own_attachments(monkeypatch):
    item = _benchmark_query(
        monkeypatch
    )  # no ref_key: the query's own date cannot be known
    _attach(item["id"], "att-own")
    _correspondence("att-own", None)
    _correspondence("other-item", "PRJ-ZQ-TQ-90013")
    with db.connect() as conn:
        # the rest of the correspondence is still held out by the dated rule (the evidence search's leak guard is unchanged)
        assert "att-own" in correspondence_store.benchmark_out_ids(conn, None)
        ids, record = technical_query_material.own_attachment_scope(
            conn, item["id"], ALLOWED
        )
        text, carried = technical_query_material.material(conn, item["id"], ALLOWED)
    assert ids == frozenset({"att-own"}) and carried == frozenset({"att-own"})
    assert record == {
        "benchmark policy": "operational",
        "query date": technical_query_material.NO_DATE,
    }
    assert "Attachment 1" in text


def test_a_benchmark_still_holds_out_the_tested_querys_own_answer_and_says_why(
    monkeypatch,
):
    item = _benchmark_query(monkeypatch, "PRJ-ZQ-TQ-90012")
    _attach(item["id"], "att-question")
    _attach(item["id"], "att-answer", filename="invented-reply.pdf", sha="cd" * 32)
    _correspondence(
        "att-answer", "PRJ-ZQ-TQ-90012", state="approved"
    )  # carries the tested number: its own answer
    _correspondence("att-question", None)
    with db.connect() as conn:
        ids, record = technical_query_material.own_attachment_scope(
            conn, item["id"], ALLOWED
        )
        text, carried = technical_query_material.material(conn, item["id"], ALLOWED)
    assert ids == frozenset({"att-question"}) and carried == frozenset({"att-question"})
    assert record["held out of its own attachments"] == 1
    assert (
        "the benchmark holds them out" in text and "you may not read them" not in text
    )
    monkeypatch.setattr(settings, "search_holdout_policy", "normal")
    with db.connect() as conn:
        assert technical_query_material.own_attachment_scope(
            conn, item["id"], ALLOWED
        ) == (
            frozenset({"att-question", "att-answer"}),
            {},
        )


def test_the_pass_reads_a_benchmark_querys_own_attachment_and_records_the_pass(
    app_lane, monkeypatch, caplog
):
    item = _benchmark_query(monkeypatch)
    _attach(item["id"], "att-own")
    _correspondence("att-own", None)
    monkeypatch.setattr(parts, "read", _fake_parts_read)
    seen: list = []
    stop = _app(app_lane, seen, READING)
    try:
        with caplog.at_level(logging.INFO, logger=technical_query_pictures.log.name):
            counts = technical_query_pictures.read(item["id"], ALLOWED, "u1")
    finally:
        stop.set()
    assert counts["picture read"] == 1 and len(seen) == 1
    with db.connect() as conn:
        last = technical_query_pictures.last_pass(conn, item["id"])
    assert (
        last["state"] == technical_query_pictures.DONE
        and last["counts"]["picture read"] == 1
    )
    assert last["read"] == frozenset({"att-own"})
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert (
        item["id"] in logged and "Invented" not in logged
    )  # ids and counts only, never text


def test_every_skip_is_stored_and_logged(app_lane, monkeypatch, caplog):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    monkeypatch.setattr(settings, "technical_query_pictures_enabled", False)
    with caplog.at_level(logging.INFO, logger=technical_query_pictures.log.name):
        assert technical_query_pictures.enqueue(item["id"], ALLOWED, "u1") is False
    with db.connect() as conn:
        last = technical_query_pictures.last_pass(conn, item["id"])
    assert (
        last["state"] == technical_query_pictures.SKIPPED
        and "switched off" in last["reason"]
    )
    assert any("skipped" in r.getMessage() for r in caplog.records)
    monkeypatch.setattr(settings, "technical_query_pictures_enabled", True)
    monkeypatch.setattr(
        settings, "technical_query_mcp_enabled", False
    )  # the app lane is off: said, not silent
    assert technical_query_pictures.enqueue(item["id"], ALLOWED, "u1") is False
    with db.connect() as conn:
        assert (
            "switched off"
            in technical_query_pictures.last_pass(conn, item["id"])["reason"]
        )


def test_another_querys_attachment_an_unreadable_filed_one_and_a_blocked_one_are_never_read(
    app_lane, monkeypatch
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    from app import technical_queries as tq
    from tests.test_technical_queries import envelope

    other, _ = tq.import_message(
        {
            **envelope("other-zq"),
            "provider_thread_id": "thread-zq",
            "subject": "Invented ZQ query",
        },
        "u1",
        False,
        False,
    )  # a second query (another e-mail thread)
    assert other["id"] != item["id"]
    _attach(other["id"], "att-other")
    _attach(item["id"], "att-filed", filename="invented-filed.pdf", sha="ee" * 32)
    _attach(item["id"], "att-marked", filename="invented-marked.pdf", sha="99" * 32)
    _mark("invented-marked")
    with (
        db.connect() as conn
    ):  # an engineer filed this one into the library: the library's grants govern it, and u1 has none
        conn.execute(
            "UPDATE query_attachments SET filed_at='x', filed_by='u1' WHERE document_id='att-filed'"
        )
    asked: list = []
    monkeypatch.setattr(parts, "read", lambda conn, doc, *a, **k: asked.append(doc))
    result = technical_query_pictures.read(item["id"], ALLOWED, "u1")
    assert (
        asked == []
        and result["skipped"] == "no attachment to read"
        and result["blocked attachments"] == 1
    )
    with db.connect() as conn:
        assert (
            technical_query_pictures.last_pass(conn, item["id"])["state"]
            == technical_query_pictures.SKIPPED
        )


def _inbound(
    query_id: str, message: str, received_at: str, doc: str, reference: str | None
) -> None:
    """A later e-mail in the same thread, with one attachment (invented)."""
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO query_messages(id,query_id,provider,provider_message_id,from_address,to_addresses,cc_addresses,subject,body,"
            "received_at,is_inbound,created_at) VALUES (?,?,'manual',?,'contractor@example.test','[]','[]','Re: invented',"
            "'Invented later e-mail.',?,1,'x')",
            (message, query_id, message, received_at),
        )
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) "
                     "VALUES (?,'invented-later.pdf',?,1,'invented-later.pdf','ready','x')", (doc, "77" * 32))  # fmt: skip
        conn.execute("INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,document_id,created_at) "
                     "VALUES (?,?,'invented-later.pdf','application/pdf',1,?,'x')", (f"a-{doc}", message, doc))  # fmt: skip
    _correspondence(doc, reference, state="approved")


def test_a_later_inbound_reply_under_another_number_stays_held_out_in_a_benchmark(
    app_lane, monkeypatch
):
    item = _benchmark_query(monkeypatch)  # no date of its own
    _attach(item["id"], "att-own")
    _correspondence("att-own", None)
    _inbound(
        item["id"], "m-later", "2999-01-01T00:00:00Z", "att-later", "PRJ-ZQ-TQ-90077"
    )
    with db.connect() as conn:
        ids, _record = technical_query_material.own_attachment_scope(
            conn, item["id"], ALLOWED
        )
        text, carried = technical_query_material.material(conn, item["id"], ALLOWED)
    assert ids == frozenset({"att-own"}) and carried == frozenset({"att-own"})
    assert "att-later" not in text and "Attachment 2" not in text
    monkeypatch.setattr(parts, "read", _fake_parts_read)
    seen: list = []
    stop = _app(app_lane, seen, READING)
    try:
        counts = technical_query_pictures.read(item["id"], ALLOWED, "u1")
    finally:
        stop.set()
    assert (
        counts["picture read"] == 1 and len(seen) == 1
    )  # the originating attachment only
    with db.connect() as conn:
        assert technical_query_pictures.last_pass(conn, item["id"])[
            "read"
        ] == frozenset({"att-own"})
    monkeypatch.setattr(
        settings, "search_holdout_policy", "normal"
    )  # everyday use: the later attachment is the query's too
    with db.connect() as conn:
        assert technical_query_material.own_attachment_ids(
            conn, item["id"], ALLOWED
        ) == frozenset({"att-own", "att-later"})


def test_opening_a_query_catches_up_once_and_again_when_an_attachment_is_added(
    app_lane, monkeypatch
):
    from app.api import technical_queries as api

    item, scope = draft_ready(monkeypatch, docs=("d1",))
    queued: list = []
    monkeypatch.setattr(
        technical_query_pictures, "enqueue", lambda q, *a, **k: queued.append(q) or True
    )
    api.get_technical_query(item["id"], scope)
    assert queued == []  # no attachment: nothing to read, nothing queued
    _attach(item["id"], "att1")
    api.get_technical_query(item["id"], scope)
    assert queued == [
        item["id"]
    ]  # never read before: queued with the person's own access
    technical_query_pictures.note(item["id"], {"picture read": 1}, {"att1"})
    with db.connect() as conn:  # long ago: a finished pass is still never asked again
        conn.execute("UPDATE query_picture_passes SET at='2026-01-01T00:00:00+00:00'")
    api.get_technical_query(item["id"], scope)
    assert queued == [item["id"]]  # read: not asked again
    _attach(item["id"], "att2", filename="invented-second.pdf", sha="12" * 32)
    api.get_technical_query(item["id"], scope)
    assert queued == [
        item["id"],
        item["id"],
    ]  # a new attachment: read again (what is read is never asked again)
    technical_query_pictures.note(
        item["id"], {"skipped": "the Claude app is not connected"}
    )
    api.get_technical_query(item["id"], scope)
    assert (
        len(queued) == 2
    )  # a recent skip waits PAUSE_SECONDS before it is tried again


def test_a_waiting_or_running_pass_is_not_queued_again_and_an_unchanged_skip_refreshes_its_time(
    app_lane, monkeypatch
):
    from app.api import technical_queries as api

    item, scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    monkeypatch.setattr(
        technical_query_pictures, "_pending", {}
    )  # this test's queue only
    monkeypatch.setattr(
        technical_query_pictures, "_loop", lambda: None
    )  # the line never starts: the pass stays waiting
    assert technical_query_pictures.enqueue(item["id"], ALLOWED, "u1") is True
    queued: list = []
    monkeypatch.setattr(
        technical_query_pictures, "enqueue", lambda q, *a, **k: queued.append(q) or True
    )
    for _ in range(3):
        api.get_technical_query(item["id"], scope)
    assert queued == []  # waiting: three opens queue nothing more
    technical_query_pictures.note(item["id"], {"running": "reading now"})
    api.get_technical_query(item["id"], scope)
    assert queued == []
    technical_query_pictures.note(
        item["id"], {"skipped": "the Claude app is not connected"}
    )
    with db.connect() as conn:
        conn.execute("UPDATE query_picture_passes SET at='2026-01-01T00:00:00+00:00'")
    technical_query_pictures.note(
        item["id"], {"skipped": "the Claude app is not connected"}
    )  # the same skip again
    with db.connect() as conn:
        assert (
            technical_query_pictures.last_pass(conn, item["id"])["at"]
            > "2026-01-01T00:00:00+00:00"
        )


def test_a_pass_under_narrower_access_does_not_stop_a_wider_one(app_lane, monkeypatch):
    from app.access import AccessScope
    from app.api import technical_queries as api

    item, scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    _attach(item["id"], "att-filed", filename="invented-filed.pdf", sha="ee" * 32)
    with (
        db.connect() as conn
    ):  # filed into the library: only a person with a grant on it may send it
        conn.execute(
            "UPDATE query_attachments SET filed_at='x', filed_by='u1' WHERE document_id='att-filed'"
        )
    technical_query_pictures.note(
        item["id"], {"picture read": 1}, {"att1"}
    )  # read under u1's narrower access
    queued: list = []
    monkeypatch.setattr(
        technical_query_pictures,
        "enqueue",
        lambda q, allowed, *a, **k: queued.append(set(allowed)) or True,
    )
    api.get_technical_query(item["id"], scope)
    assert queued == []  # u1 may send only att1, and it was read
    wide = AccessScope(
        "u1", frozenset({"d1", "att-filed"}), capabilities=scope.capabilities
    )
    api.get_technical_query(item["id"], wide)
    assert queued == [
        {"d1", "att-filed"}
    ]  # the newly readable attachment is read, with the wider person's access


def test_an_attachment_not_reached_is_not_counted_as_read(app_lane, monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att-a")
    _attach(item["id"], "att-b", filename="invented-b.pdf", sha="34" * 32)
    calls: list = []

    def one_then_stop(conn, doc, paper, model, cancelled=None, skip=()):
        paper = _fake_parts_read(conn, doc, paper, model, cancelled)
        calls.append(doc)  # the first attachment is read to the end, then Stop
        return paper

    monkeypatch.setattr(parts, "read", one_then_stop)
    seen: list = []
    stop = _app(app_lane, seen, READING)
    try:
        counts = technical_query_pictures.read(
            item["id"], ALLOWED, "u1", stop=lambda: len(calls) >= 1
        )
    finally:
        stop.set()
    assert calls == ["att-a"] and counts[technical_query_pictures.NOT_REACHED] == 1
    with db.connect() as conn:
        last = technical_query_pictures.last_pass(conn, item["id"])
    assert last["state"] == technical_query_pictures.UNFINISHED and last[
        "read"
    ] == frozenset({"att-a"})


def test_an_attachment_stopped_half_way_is_not_counted_as_read(app_lane, monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att-a")
    calls: list = []

    def stopped_inside(conn, doc, paper, model, cancelled=None, skip=()):
        calls.append(
            doc
        )  # Stop comes while this attachment is being read: its part is stored as stopped
        return _fake_parts_read(conn, doc, paper, model, cancelled)

    monkeypatch.setattr(parts, "read", stopped_inside)
    technical_query_pictures.read(
        item["id"], ALLOWED, "u1", stop=lambda: len(calls) >= 1
    )
    with db.connect() as conn:
        last = technical_query_pictures.last_pass(conn, item["id"])
    assert (
        last["state"] == technical_query_pictures.UNFINISHED
        and last["read"] == frozenset()
    )
