"""Queries the library opens by itself are prepared by themselves, and IQ is a third query kind (lead, 16 Dec 2026).

A query the library opens from an open form has no owner, so before this change nothing queued its preparation (a mailed query is queued
with its mailbox owner's scope) and the start-up backlog skipped it: it stayed empty until an administrator pressed the button. Now it is
queued with the admin button's own scope, idempotently, never re-drafting a query awaiting review or decided; with no administrator its
history says why. What is SHOWN stays filtered by each viewer's own access (rule 5). Invented numbers, documents and wording only.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from app import (
    chat_counts,
    correspondence,
    correspondence_store,
    db,
    technical_query_status,
    technical_query_subject,
)
from app import correspondence_queue as queue
from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_jobs as J
from app.access import AccessScope
from app.api import technical_queries as api
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage is the autouse database fixture
    REVIEWER,
    on,
    storage,
)

NOW = "2026-01-01T00:00:00Z"
REF = "PRJ-CTR-CMP-TQ-90012"


def _doc(doc_id: str, filename: str | None = None) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready',?)",
            (
                doc_id,
                filename or f"{doc_id}.pdf",
                doc_id.encode().hex().ljust(64, "0")[:64],
                f"{doc_id}.pdf",
                NOW,
            ),
        )


def _user(
    user_id: str,
    *,
    admin: bool = False,
    reads: tuple[str, ...] = (),
    created: str = NOW,
) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES (?,?,?,'x',?)",
            (user_id, f"{user_id}@example.test", user_id, created),
        )
        if admin:
            conn.execute(
                "INSERT OR IGNORE INTO roles(id,name,description,kind,created_at) VALUES ('r-admin','admin','x','capability',?)",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO user_roles(user_id,role_id,granted_at) SELECT ?, id, ? FROM roles WHERE name='admin'",
                (user_id, NOW),
            )
        if reads:
            role = f"r-{user_id}"
            conn.execute(
                "INSERT INTO roles(id,name,description,kind,created_at) VALUES (?,?,'x','discipline',?)",
                (role, f"invented-{user_id}", NOW),
            )
            conn.execute(
                "INSERT INTO user_roles(user_id,role_id,granted_at) VALUES (?,?,?)",
                (user_id, role, NOW),
            )
            for doc in reads:
                conn.execute(
                    "INSERT INTO document_role_access(document_id,role_id,granted_at) VALUES (?,?,?)",
                    (doc, role, NOW),
                )


def _open(doc: str = "form", reference: str = REF) -> str:
    _doc(doc, f"{reference}.pdf")
    with db.connect() as conn:
        correspondence_store.ensure(conn)
    return queue._open(doc, SimpleNamespace(reference=reference), [])


def _jobs(query_id: str) -> list[dict]:
    with db.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT id, state, caller_json FROM query_evidence_jobs WHERE query_id=? ORDER BY created_at",
                (query_id,),
            )
        ]


def _events(query_id: str, event: str) -> list[dict]:
    with db.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT event, detail FROM query_events WHERE query_id=? AND event=?",
                (query_id, event),
            )
        ]


@pytest.fixture
def library(monkeypatch):
    on(monkeypatch)
    _doc("d-open")
    _doc("d-secret")
    _doc("form", f"{REF}.pdf")
    _user("u-admin", admin=True, reads=("d-open", "d-secret", "form"))
    _user("u-viewer", reads=("d-open",))


# ---------------------------------------------------------------- (1) prepared by itself, with the admin button's own scope


def test_a_query_the_library_opens_is_queued_at_once_with_the_admin_buttons_scope(
    library,
):
    qid = _open()
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT owner_user_id FROM technical_queries WHERE id=?", (qid,)
            ).fetchone()[0]
            is None
        )
    jobs = _jobs(qid)
    assert len(jobs) == 1 and jobs[0]["state"] == "queued"
    caller = json.loads(jobs[0]["caller_json"])
    button = J.admin_scope()  # what the button gets when that administrator presses it: access.scope_for_user, no new scope
    assert caller == {"allowed": sorted(button.readable_with_attachments), "user_id": "u-admin", "is_admin": True,
                      "unrestricted": False, "auto": True}  # fmt: skip
    assert set(caller["allowed"]) == {
        "d-open",
        "d-secret",
        "form",
    }  # the admin's own grants, nothing wider


def test_preparing_again_reuses_the_same_job(library):
    qid = _open()
    first = _jobs(qid)[0]["id"]
    assert J.prepare_unowned(qid) == "has_job"
    queue._prepare(qid)
    auto.queue_backlog()
    assert [j["id"] for j in _jobs(qid)] == [first]


def test_with_no_administrator_nothing_is_queued_and_the_history_says_why_once(
    monkeypatch,
):
    on(monkeypatch)
    qid = _open()
    assert _jobs(qid) == []
    assert J.prepare_unowned(qid) == "skipped"
    auto.queue_backlog()
    assert _events(qid, J.AUTO_SKIP_EVENT) == [
        {"event": J.AUTO_SKIP_EVENT, "detail": J.NO_ADMIN_SKIP}
    ]


def test_the_start_up_backlog_prepares_unowned_queries_but_never_one_awaiting_review_or_decided(
    library, monkeypatch
):
    monkeypatch.setattr(
        queue, "_prepare", lambda _qid: None
    )  # opened as before this change: nothing queued
    empty = _open("f1", "PRJ-CTR-CMP-TQ-90013")
    reviewed = _open("f2", "PRJ-CTR-CMP-TQ-90014")
    decided = _open("f3", "PRJ-CTR-CMP-TQ-90015")
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET status='awaiting_review' WHERE id=?",
            (reviewed,),
        )
        conn.execute(
            "INSERT INTO query_drafts(id,query_id,version,answer,assumptions_json,unresolved_json,citations_json,model,prompt_version,"
            "created_by,created_at) VALUES ('dr1',?,1,'Invented reply.','[]','[]','[]','synthetic-local','v1',NULL,?)",
            (reviewed, NOW),
        )
        conn.execute(
            "UPDATE technical_queries SET status='changes_requested' WHERE id=?",
            (decided,),
        )
        conn.execute("INSERT INTO query_decisions(id,query_id,decision,created_at) VALUES ('x1',?,'request_changes',?)",
                     (decided, NOW))  # fmt: skip
    queued = auto.queue_backlog()
    assert [j["state"] for j in _jobs(empty)] == ["queued"]
    assert _jobs(reviewed) == [] and _jobs(decided) == [] and queued == 1
    # asked directly too (the backlog may list an older system draft awaiting review): never queued, never sent back to drafting
    assert (
        J.prepare_unowned(reviewed) == "not_preparable"
        and J.prepare_unowned(decided) == "not_preparable"
    )
    assert _jobs(reviewed) == [] and _jobs(decided) == []
    with db.connect() as conn:  # never sent back to drafting
        assert (
            conn.execute(
                "SELECT status FROM technical_queries WHERE id=?", (reviewed,)
            ).fetchone()[0]
            == "awaiting_review"
        )


def test_a_fault_while_queueing_never_stops_the_library_opening_the_query(
    library, monkeypatch
):
    def boom(_qid):
        raise RuntimeError("invented fault")

    monkeypatch.setattr(J, "prepare_unowned", boom)
    assert _open()  # the query is opened; the backlog and the button still prepare it


# ---------------------------------------------------------------- rule 5: what is shown stays the viewer's own


def test_a_viewer_without_access_to_an_evidence_document_does_not_see_it(
    library, monkeypatch
):
    qid = _open()
    seen = []

    def prepared(
        query_id, allowed, user_id, is_admin, unrestricted, actor, *, progress=None
    ):
        seen.append((user_id, set(allowed)))
        with db.connect() as conn:
            for n, doc in enumerate(("d-open", "d-secret")):
                conn.execute(
                    "INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,exact_quote,quote_hash,evidence_state,"
                    "supersession_state,created_at,rank_score) VALUES (?,?,?,1,1,?,?,'proposed','unknown',?,1.0)",
                    (f"e{n}", query_id, doc, f"Invented passage {n}.", f"h{n}", NOW),
                )
            conn.execute(
                "UPDATE technical_queries SET status='drafting' WHERE id=?", (query_id,)
            )

    monkeypatch.setattr(tq, "prepare_evidence", prepared)
    monkeypatch.setattr(auto, "write_draft", lambda *a, **k: None)
    monkeypatch.setattr("app.technical_query_pictures.enqueue", lambda *a, **k: None)
    J.run_job(_jobs(qid)[0]["id"], wait_for_review=False)
    assert seen == [("u-admin", {"d-open", "d-secret", "form"})]
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET assignee_user_id='u-viewer' WHERE id=?",
            (qid,),
        )
    viewer = AccessScope("u-viewer", frozenset({"d-open"}))
    shown = api.get_technical_query(qid, viewer)
    assert {e["document_id"] for e in shown["evidence"]} == {
        "d-open"
    }  # d-secret is never shown to the viewer
    assert shown["drafts"] == [] and shown["source_access_revoked"] is True
    admin = AccessScope(
        "u-admin", frozenset({"d-open", "d-secret", "form"}), capabilities=REVIEWER
    )
    assert {
        e["document_id"] for e in api.get_technical_query(qid, admin)["evidence"]
    } == {"d-open", "d-secret"}


# ---------------------------------------------------------------- an approved reply still closes a query only the system worked on


def _system_drafted(qid: str, automatic: bool = True) -> None:
    """A model's draft on the query: by a preparation no person asked for (`automatic`), or by an engineer's own Prepare / Write press."""
    token = tq.AUTOMATIC.set(
        "automatic preparation (admin scope of u-admin)" if automatic else None
    )
    try:
        _drafted(qid)
    finally:
        tq.AUTOMATIC.reset(token)


def _drafted(qid: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET status='awaiting_review' WHERE id=?", (qid,)
        )
        conn.execute(
            "INSERT INTO query_drafts(id,query_id,version,answer,assumptions_json,unresolved_json,citations_json,model,prompt_version,"
            "created_by,created_at) VALUES (?,?,1,'Invented reply.','[]','[]','[]','synthetic-local','v1','u-admin',?)",
            (f"dr-{qid}", qid, NOW),
        )
        tq._event(conn, qid, "evidence_prepared", "u-admin", "x")
        tq._event(conn, qid, "draft_created", "u-admin", "x")


def _close(reference: str) -> str:
    with db.connect() as conn:
        return queue._close_answered(conn, queue._existing(conn, reference))


def test_a_query_only_the_system_prepared_is_closed_by_an_approved_reply(library):
    qid = _open()
    _system_drafted(qid)
    assert _close(REF) == "closed_answered"
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT status FROM technical_queries WHERE id=?", (qid,)
            ).fetchone()[0]
            == "resolved"
        )


@pytest.mark.parametrize(
    "work", ["typed", "event", "assigned", "running", "engineer_pressed"]
)
def test_a_query_a_person_worked_on_or_still_preparing_is_never_closed(library, work):
    qid = _open()
    _system_drafted(qid, automatic=work != "engineer_pressed")
    with db.connect() as conn:
        if work == "typed":
            conn.execute("UPDATE query_drafts SET model='' WHERE query_id=?", (qid,))
        elif work == "event":
            tq._event(conn, qid, "question_edited", "u-viewer", "chars=3")
        elif work == "assigned":
            conn.execute(
                "UPDATE technical_queries SET assignee_user_id='u-viewer' WHERE id=?",
                (qid,),
            )
        elif work == "running":
            conn.execute(
                "UPDATE query_evidence_jobs SET state='running' WHERE query_id=?",
                (qid,),
            )
    assert _close(REF) == "linked"
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT status FROM technical_queries WHERE id=?", (qid,)
            ).fetchone()[0]
            == "awaiting_review"
        )


# ---------------------------------------------------------------- (2) IQ, a third kind


@pytest.mark.parametrize(
    "subject, reference, number",
    [("PRJ-CTR-CMP-IQ-00012 - MECH_Invented title", "PRJ-CTR-CMP-IQ-12", "12"),
     ("Re: PRJ-CTR-CMP-IQ-A-7 invented", "PRJ-CTR-CMP-IQ-7", "7"),
     ("iq-3 bare", "IQ-3", "3")],
)  # fmt: skip
def test_an_iq_number_is_read_from_a_subject(subject, reference, number):
    ref = technical_query_subject.parse(subject)
    assert (
        ref["type"] == "IQ"
        and ref["reference"] == reference
        and ref["number"] == number
    )
    assert "IQ" in technical_query_subject.TYPES


def test_a_letter_after_the_type_is_only_an_iq_shape():
    assert technical_query_subject.parse("PRJ-CTR-CMP-TQ-A-7") is None
    assert technical_query_subject.parse("PRJ-CTR-CMP-CFC-B-7") is None


def test_the_subject_and_the_library_reader_give_an_iq_the_same_identity():
    name = "PRJ-CTR-CMP-IQ-A-00031 - invented.pdf"
    item = correspondence.recognise(name, ["Invented page text"])
    assert (
        item.kind == "IQ"
        and item.reference
        == technical_query_subject.parse(name)["reference"]
        == "PRJ-CTR-CMP-IQ-31"
    )


def test_the_iq_pattern_stays_fast_on_long_blank_text():
    started = time.monotonic()
    technical_query_subject.parse(" " * 50_000 + "x")
    list(technical_query_subject.REF.finditer("-" * 50_000 + "x"))
    assert time.monotonic() - started < 1.0


def test_iq_queries_are_filtered_and_counted(monkeypatch):
    on(monkeypatch)
    for n, subject in enumerate(
        ("PRJ-CTR-CMP-TQ-1 a", "PRJ-CTR-CMP-CFC-2 b", "PRJ-CTR-CMP-IQ-3 c", "no number")
    ):
        item, _ = tq.import_message(
            {**_envelope(f"m{n}"), "subject": subject}, "u1", False, False
        )
        assert item
    rows = tq.list_queries("u1", False, False, None, ref_type="iq")
    assert [r["subject"] for r in rows] == ["PRJ-CTR-CMP-IQ-3 c"]
    with db.connect() as conn:
        box = technical_query_status.counts(conn)["mailboxes"][0]
    assert (box["tq"], box["cfc"], box["iq"], box["needs_a_person"]) == (1, 1, 1, 1)
    with db.connect() as conn:
        line = chat_counts._queries(conn, "u1", False, None)
        assert chat_counts._queries(conn, "u1", False, "IQ").startswith(
            "1 IQ you may see"
        )
    assert line.endswith(": 1 TQ, 1 CFC, 1 IQ and 1 not marked TQ, CFC or IQ.")


def _envelope(message_id: str) -> dict:
    from tests.test_technical_queries import envelope

    return {**envelope(message_id), "provider_thread_id": f"thread-{message_id}"}


def test_closing_stops_a_preparation_still_waiting_in_the_queue(library):
    qid = _open()
    assert [j["state"] for j in _jobs(qid)] == ["queued"]
    _system_drafted(qid)
    assert _close(REF) == "closed_answered"
    with db.connect() as conn:
        job = conn.execute(
            "SELECT state, error FROM query_evidence_jobs WHERE query_id=?", (qid,)
        ).fetchone()
    assert tuple(job) == ("failed", queue.CLOSED_BEFORE_PREPARED)


@pytest.mark.parametrize("automatic", [True, False])
def test_an_automatic_preparation_names_no_person_and_tags_its_lines(
    library, monkeypatch, automatic
):
    qid = _open()
    if not automatic:  # the admin button pressed by a person: the same steps, the plain names, the person as actor
        with db.connect() as conn:
            conn.execute("DELETE FROM query_evidence_jobs WHERE query_id=?", (qid,))
        scope = J.admin_scope()
        J.enqueue(
            qid,
            scope.readable_with_attachments,
            scope.user_id,
            True,
            False,
            start_thread=False,
        )

    def prepared(
        query_id, allowed, user_id, is_admin, unrestricted, actor, *, progress=None
    ):
        with db.connect() as conn:
            tq._event(conn, query_id, "evidence_prepared", actor, "passages=0")

    def drafted(query_id, *a, **k):
        with db.connect() as conn:
            tq._event(conn, query_id, "draft_created", None, "draft=x")

    monkeypatch.setattr(tq, "prepare_evidence", prepared)
    monkeypatch.setattr(auto, "write_draft", drafted)
    monkeypatch.setattr("app.technical_query_pictures.enqueue", lambda *a, **k: None)
    J.run_job(_jobs(qid)[-1]["id"], wait_for_review=False)
    with db.connect() as conn:
        rows = [
            tuple(r)
            for r in conn.execute(
                "SELECT event, actor_user_id, detail FROM query_events WHERE query_id=? AND event<>'received' ORDER BY id",
                (qid,),
            )
        ]
    if automatic:
        assert rows == [
            (
                "auto_evidence_prepared",
                None,
                "automatic preparation (admin scope of u-admin); passages=0",
            ),
            (
                "auto_draft_created",
                None,
                "automatic preparation (admin scope of u-admin); draft=x",
            ),
        ]
    else:
        assert rows == [
            ("evidence_prepared", "u-admin", "passages=0"),
            ("draft_created", None, "draft=x"),
        ]
    assert tq.AUTOMATIC.get() is None  # never left set on the thread
