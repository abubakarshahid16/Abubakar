"""A query whose stored status says `drafting` although nothing is queued or running, and whose draft (or the note why none was written,
or the needs-a-person mark) is there, WAITS FOR A PERSON: the list and the detail say so with `waiting_on_person`, worked out at read
time. The stored status is never changed, and a GET writes nothing. Invented mail and numbers only (TQ-90012)."""

from __future__ import annotations

from app import db
from app import technical_queries as tq
from app import technical_query_jobs as J
from app.access import AccessScope
from app.api import technical_queries as api
from tests.test_technical_queries import envelope
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage is the autouse database fixture
    REVIEWER,
    on,
    storage,
)

SCOPE = AccessScope("u1", frozenset(), capabilities=REVIEWER)


_NUMBERS = iter(
    range(90012, 99999)
)  # one invented query number per query: two mails of one number are one query


def _query(mid: str, status: str = "drafting", *, numbered: bool = True) -> str:
    data = envelope(mid)
    data.update(
        provider_thread_id=mid,
        subject=f"PRJ-ABC-OWN-TQ-{next(_NUMBERS)} - {mid}"
        if numbered
        else f"Invented subject {mid}",
    )
    item, _ = tq.import_message(data, "u1", False, False)
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET status=? WHERE id=?", (status, item["id"])
        )
    return item["id"]


def _draft(query_id: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO query_drafts(id,query_id,version,answer,created_at) VALUES (?,?,1,'Invented reply.','2026-01-01T00:00:00Z')",
            (f"d-{query_id}", query_id),
        )


def _job(query_id: str, state: str) -> None:
    with db.connect() as conn:
        J.create_table(conn)
        conn.execute(
            f"INSERT INTO {J.TABLE}(id,query_id,state,caller_json,created_at,updated_at) VALUES (?,?,?,'{{}}','2026-01-02','2026-01-02')",
            (f"j-{query_id}-{state}", query_id, state),
        )


def _listed() -> dict[str, dict]:
    return {row["id"]: row for row in api.list_technical_queries(scope=SCOPE)["items"]}


def test_drafting_with_a_draft_and_a_finished_job_waits_for_a_person(monkeypatch):
    on(monkeypatch)
    qid = _query("m-done")
    _draft(qid)
    _job(qid, "done")
    row = _listed()[qid]
    assert row["waiting_on_person"] is True
    assert row["status"] == "drafting"  # the stored status is said as it is
    assert api.get_technical_query(qid, scope=SCOPE)["waiting_on_person"] is True


def test_drafting_with_a_job_queued_or_running_is_still_in_progress(monkeypatch):
    on(monkeypatch)
    for state in ("queued", "running"):
        qid = _query(f"m-{state}")
        _draft(qid)
        _job(qid, "done")  # an older finished job beside the active one
        _job(qid, state)
        assert _listed()[qid]["waiting_on_person"] is False
        assert api.get_technical_query(qid, scope=SCOPE)["waiting_on_person"] is False


def test_needs_person_or_a_note_why_no_draft_was_written_waits_too(monkeypatch):
    on(monkeypatch)
    marked = _query(
        "m-person", numbered=False
    )  # no full query number: the import marks it
    noted = _query("m-note")
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT needs_person FROM technical_queries WHERE id=?", (marked,)
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT needs_person FROM technical_queries WHERE id=?", (noted,)
            ).fetchone()[0]
            == 0
        )
        conn.execute(
            "UPDATE technical_queries SET draft_note='Invented reason.' WHERE id=?",
            (noted,),
        )
    rows = _listed()
    assert (
        rows[marked]["waiting_on_person"] is True
        and rows[noted]["waiting_on_person"] is True
    )


def test_drafting_with_nothing_done_yet_is_not_waiting(monkeypatch):
    on(monkeypatch)
    qid = _query("m-fresh")  # no draft, no note, no mark, no job
    assert _listed()[qid]["waiting_on_person"] is False
    assert api.get_technical_query(qid, scope=SCOPE)["waiting_on_person"] is False


def test_every_other_status_is_untouched(monkeypatch):
    on(monkeypatch)
    others = sorted(set(tq.STATUSES) - {"drafting"})
    assert len(others) >= 10
    for status in others:
        qid = _query(
            f"m-{status}", status, numbered=False
        )  # marked needs_person, with a draft and a finished job
        _draft(qid)
        _job(qid, "done")
        row = _listed()[qid]
        assert (row["status"], row["waiting_on_person"]) == (status, False), status


def _stored() -> tuple[list, list, list]:
    with db.connect() as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
        ]
        queries = [
            tuple(r)
            for r in conn.execute("SELECT * FROM technical_queries ORDER BY id")
        ]
        columns = [
            r["name"] for r in conn.execute("PRAGMA table_info(technical_queries)")
        ]
    return tables, queries, columns


def test_reading_changes_no_stored_row(monkeypatch):
    on(monkeypatch)
    qid = _query("m-read")
    _draft(qid)
    with (
        db.connect() as conn
    ):  # a data folder from before the job table: reading must not make it
        conn.execute(f"DROP TABLE IF EXISTS {J.TABLE}")
    before = _stored()
    assert J.TABLE not in before[0]
    assert _listed()[qid]["waiting_on_person"] is True
    assert api.get_technical_query(qid, scope=SCOPE)["waiting_on_person"] is True
    assert _stored() == before
    assert (
        "waiting_on_person" not in before[2]
    )  # worked out at read time, never a stored column


def test_a_draft_being_written_by_the_button_is_not_waiting_for_a_person():
    """The draft button writes inside the request, with no job row: while it runs the query is busy, afterwards it waits again."""
    import sqlite3

    from app import technical_query_jobs as J

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE query_drafts (query_id TEXT)")
    conn.execute("INSERT INTO query_drafts VALUES ('q-invented-1')")
    rows = [
        {
            "id": "q-invented-1",
            "status": "drafting",
            "draft_note": None,
            "needs_person": 0,
        }
    ]
    with J.drafting_now("q-invented-1"):
        assert J.waiting_on_person(conn, rows) == set()
    assert J.waiting_on_person(conn, rows) == {"q-invented-1"}
