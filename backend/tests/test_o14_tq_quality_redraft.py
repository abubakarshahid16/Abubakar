# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""REDRAFT THE REPLIES THE LOCAL MODEL WROTE, ON THE CLAUDE APP (independent live read of 22 Dec 2026: 71 of 73 stored replies were the
local model's). An administrator's action: one query at a time, sources found again, the reply written by the Claude app's own line,
the earlier reply kept; never the local model; waits for the app; cancellable; resumable; nothing at install or start. Invented
queries; no model, no network."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import answer as answer_module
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
    assert run["state"] == "done" and run["words"] == "1 of 1 redrafted"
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
    assert got["run"]["words"] == "0 of 1 redrafted, 1 still to do (waiting for the Claude app)"
    assert prepared == [] and written == []
    assert tq.get(item["id"], "u1", False, False)["drafts"][-1]["model"] == "synthetic-local"  # unchanged, nothing local written
    monkeypatch.setattr("app.claude_host.state", lambda feature, root=None: "ready")
    back = R.status()  # the app is back: the waiting sentence is gone, Resume is offered
    assert back["app"] is None and back["run"]["note"] == "The Claude app is ready again. Press Resume to go on."
    R.resume(_caller())
    _finish()
    assert R.status()["run"]["words"] == "1 of 1 redrafted" and len(written) == 1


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


def test_a_run_takes_at_most_its_cap(local_reply, monkeypatch):
    monkeypatch.setattr(R, "_launch", lambda run_id: None)
    got = R.start(_caller(), cap=500)
    assert got["run"]["cap"] == R.MAX_PER_RUN == 100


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
_real_write = app_draft.write
_real_answer = answer_module.answer


# ------------------------------------------------------------------ review A of #2329: the lane switched off mid-query, earlier state


def _enqueue_and_run(monkeypatch):
    real_enqueue = J.enqueue

    def enqueue_and_run(*a, **k):
        job = real_enqueue(*a, **k)
        J.run_job(job, wait_for_review=False)
        return job

    monkeypatch.setattr(J, "enqueue", enqueue_and_run)


def test_the_switch_turned_off_while_the_sources_are_found_writes_no_local_reply_and_puts_the_query_back(local_reply, monkeypatch):
    item, _p, written = local_reply
    lane = {"on": True}
    monkeypatch.setattr(app_draft, "claude_only", lambda: lane["on"])

    def prepare(*a, **k):  # the sources are found ... and meanwhile the switch goes off
        lane["on"] = False

    monkeypatch.setattr(tq, "prepare_evidence", prepare)
    monkeypatch.setattr("app.technical_query_auto.write_draft", lambda *a, **k: pytest.fail("never a local reply for a redraft"))
    _enqueue_and_run(monkeypatch)
    monkeypatch.setattr(R, "_prepare", _real_prepare)
    monkeypatch.setattr(R, "_launch", lambda run_id: R.run(run_id))
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='changes_requested' WHERE id=?", (item["id"],))
    R.start(_caller())
    got = tq.get(item["id"], "u1", False, False)
    assert written == [] and got["drafts"][-1]["model"] == "synthetic-local"
    assert got["status"] == "changes_requested"  # back as it was, never "awaiting review"
    run = R.status()["run"]
    assert run["state"] == "waiting_app" and run["counts"]["not_written"] == 1
    assert R.LANE_OFF_WORDS in run["items"][0]["words"]


def test_a_query_a_server_stop_left_half_done_is_put_back_before_the_run_goes_on(local_reply, monkeypatch):
    item, _p, written = local_reply
    monkeypatch.setattr(R, "_launch", lambda run_id: None)  # the run is made, then the server "stops"
    R.start(_caller())
    with db.connect() as conn:
        draft = conn.execute("SELECT id FROM query_drafts WHERE query_id=?", (item["id"],)).fetchone()[0]
        conn.execute(f"UPDATE {R.ITEMS} SET state='preparing', prev_status='awaiting_review', previous_draft_id=?", (draft,))
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (item["id"],))
    assert R._repair() == 1
    assert tq.get(item["id"], "u1", False, False)["status"] == "awaiting_review"
    monkeypatch.setattr(R, "_launch", lambda run_id: R.run(run_id))
    R.resume(_caller())
    assert R.status()["run"]["counts"]["redrafted"] == 1 and len(written) == 1


def test_a_query_with_an_engineer_is_redrafted_in_what_both_may_read(local_reply, monkeypatch):
    item, _p, _w = local_reply
    from app import access

    with db.connect() as conn:
        conn.execute("INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES ('u2','u2@example.test','U2','x','x')")
        conn.execute("UPDATE technical_queries SET assignee_user_id='u2' WHERE id=?", (item["id"],))
    monkeypatch.setattr(access, "scope_for_user", lambda uid: AccessScope(uid, frozenset({"d1"}) if uid == "u2" else frozenset({"d1", "d9"}),
                                                                         capabilities=frozenset() if uid == "u2" else REVIEWER))  # fmt: skip
    mine, note = R.caller_for(item["id"], {**_caller(), "allowed": ["d1", "d9"]})
    assert mine["allowed"] == ["d1"] and mine["within"] == ["d1"] and note is None
    # earlier rulings: only among the queries the engineer may see too (review A of #2329, round 2), in the job and in the write
    assert mine["rulings_viewer"] == {"user_id": "u2", "is_admin": False}
    assert tq.rulings_visible("u1", True, False) == ("", [])  # the administrator alone: every query
    with tq.rulings_as(mine["rulings_viewer"]):
        assert tq.rulings_visible("u1", True, False) == (" WHERE (owner_user_id = ? OR assignee_user_id = ?)", ["u2", "u2"])
        where, args = tq.rulings_visible("u3", False, False)  # a narrower caller: both filters, never wider
        assert args == ["u3", "u3", "u2", "u2"] and where.count("owner_user_id") == 2 and " AND " in where
    seen: list = []
    monkeypatch.setattr(tq, "prepare_evidence", lambda *a, **k: seen.append(tq.rulings_visible("u1", True, False)))
    job = J.enqueue(item["id"], frozenset(mine["allowed"]), "u1", True, False, no_local_draft=True, rulings_viewer=mine["rulings_viewer"])
    J.run_job(job, wait_for_review=False)
    assert seen == [(" WHERE (owner_user_id = ? OR assignee_user_id = ?)", ["u2", "u2"])]
    scope = app_draft._scope(mine)  # the reply is written in that narrower scope (intersection, never wider)
    assert scope.allowed_document_ids == frozenset({"d1"}) and scope.user_id == "u1" and scope.is_admin
    # nobody assigned: the administrator's own access, said
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET assignee_user_id=NULL WHERE id=?", (item["id"],))
    mine, note = R.caller_for(item["id"], {**_caller(), "allowed": ["d1", "d9"]})
    assert mine["allowed"] == ["d1", "d9"] and note == R.ADMIN_SCOPE_WORDS


def test_the_real_write_path_opens_no_socket_and_never_the_paid_api(local_reply, monkeypatch):
    """The Claude app's own line, end to end, with every socket refused: the reply is the app's (USD 0), never the API, never local."""
    import socket

    import httpx

    from app import chat_model, claude_host
    from app import reasoning_provider as rp
    from tests.test_tq_readable_claude_only import APP_FIELDS, CHATTER
    from tests.test_u16_tq_ready import QUOTE

    item, _p, _w = local_reply

    def no_socket(*_a, **_k):
        raise AssertionError("a socket would have been opened")

    monkeypatch.setattr(socket, "socket", no_socket)
    monkeypatch.setattr(socket, "create_connection", no_socket)
    monkeypatch.setattr(httpx, "Client", no_socket)
    monkeypatch.setattr(httpx, "post", no_socket)
    monkeypatch.setattr(rp.ClaudeProvider, "__init__", lambda *a, **k: pytest.fail("the paid API is never taken"))
    monkeypatch.setattr(claude_host, "lane_on", lambda _f: True)
    monkeypatch.setattr(claude_host, "ready", lambda _f, root=None: (True, None))
    app = claude_host.HostProvider.__new__(claude_host.HostProvider)
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: app)
    fields = APP_FIELDS.replace("COMPANY does not accept the invented reduced height [S1].",
                                'The flange rating shall be class 300 [S1 \\"the flange rating shall be class 300\\"].')  # the page's words
    asked: list[str] = []

    def app_answers(system, prompt, **kw):
        asked.append(type(kw.get("engine")).__name__)
        return {"response": f"{CHATTER[0]}\n```json\n{fields}\n```\n{CHATTER[1]}", "model": "claude (through MCP) invented-9"}

    monkeypatch.setattr(chat_model, "generate", app_answers)
    monkeypatch.setattr(app_draft, "write", _real_write)
    monkeypatch.setattr(R, "_launch", lambda run_id: R.run(run_id))
    # the best source found for the question (the search itself is the evidence job's, tested on its own): the held page
    monkeypatch.setattr("app.technical_query_auto.app_passages", lambda item, allowed, att: [
        {"id": "e-invented", "document_id": "d1", "page_start": 3, "page_end": 3, "locator": "Invented clause 7.1", "exact_quote": QUOTE}])
    # the shared answer pipeline, for real (the fixture bars it for the local model's writes): every model call is the app's
    monkeypatch.setattr("app.answer.answer", _real_answer)
    R.start(_caller())
    run = R.status()["run"]
    drafts = tq.get(item["id"], "u1", False, False)["drafts"]
    assert run["counts"]["redrafted"] == 1, tq.get(item["id"], "u1", False, False).get("draft_note")
    assert drafts[-1]["model"].startswith("claude (through MCP)") and len(drafts) == 2
    assert asked and set(asked) == {"HostProvider"}  # the app's provider only, USD 0
    assert not any(c in drafts[-1]["answer"] for c in CHATTER)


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
    assert again.value.status_code == 409 and "No missing, old or long reply" in str(again.value.detail)


def test_queries_are_written_side_by_side_one_session_left_for_a_person(monkeypatch):
    """Owner, 22 Dec 2026: 71 replies one after the other took hours. As many at once as the app has sessions, less one."""
    import threading

    from app.aim_review import host_queue

    for sessions, together in ((1, 1), (2, 1), (4, 3), (R.AT_ONCE + 1, R.AT_ONCE), (30, R.AT_ONCE)):
        monkeypatch.setattr(host_queue, "capacity", lambda root, n=sessions: n)
        assert R.at_once() == together
    monkeypatch.setattr(host_queue, "capacity", lambda root: 4)
    ids = [f"r{n}" for n in range(6)]
    with db.connect() as conn:
        R.create_tables(conn)
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(f"INSERT INTO {R.RUNS}(id,state,caller_json,cap,created_at,updated_at) VALUES ('run','running','{{}}',9,'t','t')")
        conn.executemany(f"INSERT INTO {R.ITEMS}(run_id,query_id,position,state,updated_at) VALUES ('run',?,?,'queued','t')",
                         [(q, n) for n, q in enumerate(ids)])  # fmt: skip
    gate, seen, lock = threading.Barrier(3, timeout=10), [], threading.Lock()

    def one(run_id, query_id, caller):
        gate.wait()  # passes only when three are in hand together
        with lock:
            seen.append(query_id)

    monkeypatch.setattr(R, "_one", one)
    R._cancel.clear()
    R.run("run")
    assert sorted(seen) == ids
    with db.connect() as conn:
        assert conn.execute(f"SELECT state FROM {R.RUNS} WHERE id='run'").fetchone()[0] == "done"


def test_a_busy_app_is_waited_for_and_never_ends_the_run(monkeypatch):
    states = iter(["busy", "busy", "ready", "ready", "ready"])
    monkeypatch.setattr(R, "POLL_SECONDS", 0.0)
    monkeypatch.setattr(app_draft, "claude_only", lambda: True)
    monkeypatch.setattr("app.claude_host.state", lambda feature, root=None: next(states))
    R._cancel.clear()
    assert R._app_words_after_busy() is None


def test_every_query_is_still_written_when_the_sessions_drop_to_one_during_the_run(monkeypatch):
    import threading

    from app.aim_review import host_queue

    sessions = [4]
    monkeypatch.setattr(host_queue, "capacity", lambda root: sessions[0])
    monkeypatch.setattr(R, "POLL_SECONDS", 0.005)
    ids = [f"d{n}" for n in range(9)]
    with db.connect() as conn:
        R.create_tables(conn)
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(f"INSERT INTO {R.RUNS}(id,state,caller_json,cap,created_at,updated_at) VALUES ('drop','running','{{}}',9,'t','t')")
        conn.executemany(f"INSERT INTO {R.ITEMS}(run_id,query_id,position,state,updated_at) VALUES ('drop',?,?,'queued','t')",
                         [(q, n) for n, q in enumerate(ids)])  # fmt: skip
    seen, now_in, together, lock = [], set(), [], threading.Lock()

    def one(run_id, query_id, caller):
        with lock:
            sessions[0] = 1
            seen.append(query_id)
            now_in.add(query_id)
            if len(seen) > 3:
                together.append(len(now_in))
        threading.Event().wait(0.02)
        with lock:
            now_in.discard(query_id)

    monkeypatch.setattr(R, "_one", one)
    R._cancel.clear()
    R.run("drop")
    assert sorted(seen) == ids and max(together) == 1


def test_a_missing_an_earlier_and_a_long_claude_reply_are_taken_and_a_short_one_with_notes_is_not(local_reply):
    """Owner, 23 Dec 2026: one list held old local replies, long letters and queries without a reply."""
    from app.technical_query_reply_format import NOTES_HEADING

    item, _p, _w = local_reply
    asked = tq.get(item["id"], "u1", False, False)["drafts"][-1]["question"]

    def reads(answer, question=asked, model="claude (through MCP) invented"):
        with db.connect() as conn:
            conn.execute("UPDATE query_drafts SET model=?, answer=?, question=? WHERE query_id=?", (model, answer, question, item["id"]))
            row = conn.execute(R._ROWS + "AND q.id=?", (item["id"],)).fetchone()
            return R.why_again(row)

    long = "The pump stays as drawn. " * 80
    assert reads(long) == "long" and reads("The pump stays as drawn.") is None
    assert reads(f"{long}\n\n{NOTES_HEADING}\n- One note.") is None  # the new form: never written again and again
    assert reads("The pump stays as drawn.", question="Another question?") == "earlier"
    assert reads(long, model=None) is None  # an engineer's own words stand, however long
    assert reads(long) == "long"
    with db.connect() as conn:
        draft = conn.execute("SELECT id FROM query_drafts WHERE query_id=?", (item["id"],)).fetchone()[0]
        assert R.candidates(conn) == [item["id"]]
        conn.execute(f"INSERT INTO {R.RUNS}(id,state,caller_json,cap,created_at,updated_at) VALUES ('r','done','{{}}',1,'2027-01-01','t')")
        conn.execute(f"INSERT INTO {R.ITEMS}(run_id,query_id,position,state,new_draft_id,updated_at) VALUES ('r',?,0,'redrafted',?,'t')", (item["id"], draft))
        assert R.candidates(conn) == []  # a run wrote this one: not again for its length
        conn.execute("DELETE FROM query_drafts WHERE query_id=?", (item["id"],))
        assert R.candidates(conn) == [item["id"]]
        conn.execute("UPDATE technical_queries SET draft_note='COMPANY has already answered this form' WHERE id=?", (item["id"],))
        assert R.candidates(conn) == []  # COMPANY's own answer stands: no place in a run
        conn.execute("UPDATE technical_queries SET draft_note=NULL WHERE id=?", (item["id"],))
        conn.execute("UPDATE technical_queries SET confirmed_question=NULL, edited_question=NULL, proposed_question=NULL WHERE id=?", (item["id"],))
        assert R.candidates(conn) == []  # nothing to answer


def test_a_form_company_has_answered_is_never_written(local_reply, monkeypatch):
    item, prepared, written = local_reply
    monkeypatch.setattr("app.technical_query_files.given_answer", lambda q: "Invented words of COMPANY.")
    R.start(_caller())
    _finish()
    assert not prepared and not written and R.status()["run"]["counts"]["skipped"] == 1


def test_an_old_local_reply_is_not_approved_while_claude_writes_the_replies(monkeypatch):
    from app import technical_query_auto as A

    monkeypatch.setattr(app_draft, "claude_only", lambda: True)
    old = {"answer": "The invented pump stays as drawn.", "model": "synthetic-local"}
    assert A.approval_hold(old) == A.LOCAL_HOLD
    assert A.approval_hold({**old, "model": None}) is None and A.approval_hold({**old, "model": "claude (through MCP) invented"}) is None
    monkeypatch.setattr(app_draft, "claude_only", lambda: False)
    assert A.approval_hold(old) is None
