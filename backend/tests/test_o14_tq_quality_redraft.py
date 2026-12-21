# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""REDRAFT THE REPLIES THE LOCAL MODEL WROTE, ON THE CLAUDE APP (independent live read of 22 Dec 2026: 71 of 73 stored replies were the
local model's). An administrator's action: one query at a time, sources found again, the reply written by the Claude app's own line,
the earlier reply kept; never the local model; waits for the app; cancellable; resumable; nothing at install or start. Invented
queries; no model, no network."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import db
from app import technical_queries as tq
from app import technical_query_app_draft as app_draft
from app import technical_query_jobs as J
from app import technical_query_redraft as R
from app.access import AccessScope
from app.api import technical_queries as api
from tests.test_tq_g_feature_off import (
    REVIEWER,
    storage,  # noqa: F401 - the autouse database fixture
)
from tests.test_u16_tq_ready import _run, query  # noqa: F401 - the ready-query fixture

ADMIN = AccessScope("u1", frozenset({"d1"}), capabilities=REVIEWER)


@pytest.fixture
def local_reply(query, monkeypatch):
    """A query whose reply the local model wrote (the Claude app lane was off), then the lane switched on and the app ready."""
    item, scope, asked = query
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    got = tq.get(item["id"], "u1", False, False)
    assert got["status"] == "awaiting_review" and got["drafts"][-1]["model"] == "synthetic-local"
    monkeypatch.setattr(app_draft, "claude_only", lambda: True)
    monkeypatch.setattr("app.claude_host.state", lambda feature, root=None: "ready")
    monkeypatch.setattr("app.answer.answer", lambda *a, **k: pytest.fail("the local model never writes a redraft"))
    prepared, written = [], []
    def prepare(query_id, caller):  # as the evidence job leaves it: back to drafting, sources found
        prepared.append(query_id)
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (query_id,))

    monkeypatch.setattr(R, "_prepare", prepare)

    def app_writes(query_id, caller):
        written.append((query_id, caller["user_id"]))
        tq.add_draft(query_id, "1. Invented reply by the Claude app [S1].", [], [], None, "u1", False, False,
                     model="claude (through MCP) invented-model")  # fmt: skip
        return "claude"

    monkeypatch.setattr(app_draft, "write", app_writes)
    return item, prepared, written


def _caller():
    return {**app_draft.caller_of(ADMIN), "allowed": ["d1"]}


def _finish():
    assert R._thread is not None
    R._thread.join(10)
    assert not R.running()


def test_a_local_reply_is_redrafted_on_the_app_and_the_earlier_one_is_kept(local_reply):
    item, prepared, written = local_reply
    with db.connect() as conn:
        assert R.candidates(conn) == [item["id"]]
    before = tq.get(item["id"], "u1", False, False)["drafts"]
    R.start(_caller())
    _finish()
    after = tq.get(item["id"], "u1", False, False)["drafts"]
    assert prepared == [item["id"]] and written == [(item["id"], "u1")]
    assert len(after) == len(before) + 1 and after[0]["id"] == before[0]["id"]  # the earlier reply stays, as an earlier version
    assert after[-1]["model"].startswith("claude (through MCP)")
    run = R.status()["run"]
    assert run["state"] == "done" and run["words"] == "1 of 1 redrafted, 0 waiting for the Claude app"
    assert run["items"][0]["previous_draft_id"] == before[-1]["id"] and run["items"][0]["new_draft_id"] == after[-1]["id"]
    with db.connect() as conn:  # a query with a reply by the Claude app is never taken again
        assert R.candidates(conn) == []


def test_an_engineers_own_reply_an_approved_one_and_a_claude_one_are_never_taken(local_reply):
    item, _p, _w = local_reply
    with db.connect() as conn:
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,created_at) VALUES ('x1',?,NULL,'u1','approve','x')",
                     (item["id"],))  # fmt: skip
        assert R.candidates(conn) == []
        conn.execute("DELETE FROM query_decisions")
        conn.execute("UPDATE query_drafts SET model=NULL WHERE query_id=?", (item["id"],))  # an engineer's own reply
        assert R.candidates(conn) == []
        conn.execute("UPDATE query_drafts SET model='claude-invented-api' WHERE query_id=?", (item["id"],))
        assert R.candidates(conn) == []


def test_app_away_the_run_waits_and_says_so_and_never_falls_back_then_resumes(local_reply, monkeypatch):
    item, prepared, written = local_reply
    monkeypatch.setattr("app.claude_host.state", lambda feature, root=None: "not_connected")
    R.start(_caller())
    _finish()
    got = R.status()
    assert got["run"]["state"] == "waiting_app" and got["run"]["note"] == R.WAITING_WORDS
    assert got["app"] == "Waiting for the Claude app. Open the Claude app on this computer and try again."
    assert got["run"]["words"] == "0 of 1 redrafted, 1 waiting for the Claude app"
    assert prepared == [] and written == []
    assert tq.get(item["id"], "u1", False, False)["drafts"][-1]["model"] == "synthetic-local"  # unchanged, nothing local written
    monkeypatch.setattr("app.claude_host.state", lambda feature, root=None: "ready")
    R.resume(_caller())
    _finish()
    assert R.status()["run"]["words"] == "1 of 1 redrafted, 0 waiting for the Claude app" and len(written) == 1


def test_the_app_line_answering_wait_stops_the_run_and_the_query_goes_back_to_review(local_reply, monkeypatch):
    item, _p, _w = local_reply
    monkeypatch.setattr(app_draft, "write", lambda query_id, caller: "wait")
    R.start(_caller())
    _finish()
    assert R.status()["run"]["state"] == "waiting_app"
    assert tq.get(item["id"], "u1", False, False)["status"] == "awaiting_review"


def test_lane_off_nothing_starts_and_the_local_model_is_never_asked(local_reply, monkeypatch):
    monkeypatch.setattr(app_draft, "claude_only", lambda: False)
    with pytest.raises(ValueError, match="never redrafts"):
        R.start(_caller())
    assert R.status()["run"] is None


def test_cancel_stops_before_the_next_query_and_resume_takes_it_up(local_reply, monkeypatch):
    item, _p, written = local_reply
    R._cancel.set()  # cancelled before the run reaches its query
    monkeypatch.setattr(R, "_launch", lambda run_id: R.run(run_id))  # the run on this thread
    R.start(_caller())
    assert written == []
    R.cancel()
    run = R.status()["run"]
    assert run["state"] == "cancelled" and run["counts"]["cancelled"] == 1
    R._cancel.clear()
    R.resume(_caller())
    assert R.status()["run"]["counts"]["redrafted"] == 1 and len(written) == 1


def test_a_run_takes_at_most_its_cap_and_one_at_a_time(local_reply, monkeypatch):
    monkeypatch.setattr(R, "_launch", lambda run_id: None)
    got = R.start(_caller(), cap=500)
    assert got["run"]["cap"] == R.MAX_PER_RUN == 25


def test_nothing_runs_at_install_or_start_and_a_left_run_reads_stopped(local_reply):
    tq.ensure_schema()  # what a start does: tables only
    assert R.status()["run"] is None and not R.running()
    with db.connect() as conn:
        conn.execute(f"INSERT INTO {R.RUNS}(id,state,caller_json,cap,created_by,created_at,updated_at) VALUES ('r0','running','{{}}',1,'u1','x','x')")
    assert R.status()["run"]["state"] == "stopped" and R.status()["run"]["note"] == R.STOPPED_WORDS


def test_the_real_preparation_runs_the_one_evidence_job_and_writes_no_local_reply(local_reply, monkeypatch):
    item, _p, written = local_reply
    monkeypatch.setattr(tq, "prepare_evidence", lambda *a, **k: None)
    real_enqueue = J.enqueue

    def enqueue_and_run(*a, **k):
        job = real_enqueue(*a, **k)
        J.run_job(job, wait_for_review=False)
        return job

    monkeypatch.setattr(J, "enqueue", enqueue_and_run)
    assert _real_prepare(item["id"], _caller()) is None
    with db.connect() as conn:
        assert J.latest(conn, item["id"])["state"] == "done"
    assert tq.get(item["id"], "u1", False, False)["drafts"][-1]["model"] == "synthetic-local"  # no local reply on the way


_real_prepare = R._prepare


def test_the_routes_are_for_an_administrator_and_the_status_reads_only(local_reply, monkeypatch):
    monkeypatch.setattr(R, "_launch", lambda run_id: None)
    reader = AccessScope("u2", frozenset({"d1"}), capabilities=frozenset({tq.REVIEWER_CAPABILITY}))
    for call in (lambda: api.redraft_local_status(reader), lambda: api.redraft_local_start(None, reader),
                 lambda: api.redraft_local_cancel(reader), lambda: api.redraft_local_resume(reader)):  # fmt: skip
        with pytest.raises(HTTPException) as refused:
            call()
        assert refused.value.status_code == 403
    assert api.redraft_local_status(ADMIN)["candidates"] == 1
    got = api.redraft_local_start(api.RedraftIn(cap=1), ADMIN)
    assert got["run"]["total"] == 1
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET model=NULL")  # nothing left to take
    with pytest.raises(HTTPException) as again:  # said, no empty run
        api.redraft_local_start(None, ADMIN)
    assert again.value.status_code == 409 and "No reply written by the AI on this computer" in str(again.value.detail)
