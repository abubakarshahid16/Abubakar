"""REDRAFT THE REPLIES THE LOCAL MODEL WROTE, ON THE CLAUDE APP (independent live read of 22 Dec 2026: the local model wrote 71 of 73
stored replies; owner, 16 Dec 2026: every reasoning step on Claude, through the Claude app on this computer, USD 0).

An administrator's action, never automatic (nothing here runs at install or at server start). One run takes up to `MAX_PER_RUN`
queries whose LATEST reply was written by a model on this computer (a model name that is not Claude's), that no engineer approved or
closed, and that have no reply by the Claude app; then, ONE QUERY AT A TIME:
  1. the query's sources are found again (the evidence job: the question read from every page, the rule books the form names, a
     clarification entry whole, the newest revision first), as "Find the sources" does;
  2. the reply is written by the Claude app through its existing line (`technical_query_app_draft.write`: the same route, consent
     record, gate and checks as a person's "Write the reply"); the earlier reply stays as an earlier version (`add_draft` adds one).
The AI on this computer never writes a reply here. When the Claude app is not ready, the run stops at that query and says
`WAITING_WORDS`; Resume continues from there. Cancel stops after the query in hand. A server stop leaves the run "stopped" (Resume).
The run keeps ids and counts only (no subject, no text); the query keeps its own notes.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from typing import Any

from .db import connect

log = logging.getLogger(__name__)

RUNS = "tq_redraft_runs"
ITEMS = "tq_redraft_items"
#: The most queries one run takes (a person starts the next run when this one ends).
MAX_PER_RUN = 25
#: How long one query's preparation may take before the run says so and goes on (seconds; the evidence job's own state is read).
PREPARE_WAIT = 30 * 60
POLL_SECONDS = 2.0

WAITING_WORDS = "Waiting for the Claude app. Open the Claude app on this computer and try again."
LANE_OFF_WORDS = ("Replies are not written by the Claude app now (its switch is off), so nothing was redrafted. The AI on this "
                  "computer never redrafts them.")  # fmt: skip
STOPPED_WORDS = "Stopped when the server stopped. Press Resume to go on."
ITEM_WORDS = {
    "queued": "waiting its turn",
    "preparing": "finding its sources again",
    "writing": "the Claude app is writing the reply",
    "redrafted": "redrafted by the Claude app; the earlier reply is kept as an earlier version",
    "skipped": "skipped",
    "not_written": "the Claude app did not write a reply; the query says why",
    "waiting_app": "waiting for the Claude app",
    "cancelled": "not done: the run was cancelled",
}

_lock = threading.Lock()
_thread: threading.Thread | None = None
_cancel = threading.Event()


def create_tables(conn) -> None:
    """Made at start (`technical_queries.ensure_schema`), never by a GET."""
    conn.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS {RUNS} (
            id TEXT PRIMARY KEY,
            state TEXT NOT NULL CHECK(state IN ('running','waiting_app','cancelled','done','stopped')),
            caller_json TEXT NOT NULL, cap INTEGER NOT NULL,
            created_by TEXT REFERENCES users(id) ON DELETE SET NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS {ITEMS} (
            run_id TEXT NOT NULL REFERENCES {RUNS}(id) ON DELETE CASCADE,
            query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('queued','preparing','writing','redrafted','skipped','not_written','waiting_app','cancelled')),
            reason TEXT, previous_draft_id TEXT, new_draft_id TEXT, updated_at TEXT NOT NULL,
            PRIMARY KEY(run_id, query_id)
        );
        """
    )


def _now() -> str:
    from .technical_queries import now

    return now()


def _have_tables(conn) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (RUNS,)).fetchone() is not None


_LATEST = ("SELECT d.{col} FROM query_drafts d WHERE d.query_id=q.id ORDER BY d.version DESC LIMIT 1")
#: A reply written by Claude (the Claude app's "claude (through MCP) ..." or the Claude API's model id).
_CLAUDE = "lower(coalesce(d2.model,'')) LIKE 'claude%'"


def _eligible_sql() -> str:
    latest_model = _LATEST.format(col="model")
    return (
        f"SELECT q.id FROM technical_queries q WHERE q.status IN ('drafting','awaiting_review','changes_requested') "
        f"AND ({latest_model}) IS NOT NULL AND lower(({latest_model})) NOT LIKE 'claude%' "
        f"AND NOT EXISTS (SELECT 1 FROM query_drafts d2 WHERE d2.query_id=q.id AND {_CLAUDE}) "
        "AND NOT EXISTS (SELECT 1 FROM query_decisions x WHERE x.query_id=q.id AND x.decision IN ('approve','close')) "
    )


def candidates(conn) -> list[str]:
    """The queries a run would take, oldest first: the latest reply by a model on this computer (an engineer's own reply has no model
    and is never replaced), no reply by Claude, never approved or closed, still being drafted or reviewed."""
    return [r[0] for r in conn.execute(_eligible_sql() + "ORDER BY q.created_at, q.id")]


def still_eligible(conn, query_id: str) -> bool:
    return conn.execute(_eligible_sql() + "AND q.id=?", (query_id,)).fetchone() is not None


def _latest_draft_id(conn, query_id: str) -> str | None:
    row = conn.execute("SELECT id FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
    return row[0] if row else None


def _app_words() -> str | None:
    """None when the Claude app can take a reply now; else why not, in plain words."""
    from . import claude_host, technical_query_app_draft

    if not technical_query_app_draft.claude_only():
        return LANE_OFF_WORDS
    if claude_host.state(claude_host.TECHNICAL_QUERY) != "ready":
        return WAITING_WORDS
    return None


def _set_run(conn, run_id: str, state: str) -> None:
    conn.execute(f"UPDATE {RUNS} SET state=?, updated_at=? WHERE id=?", (state, _now(), run_id))


def _set_item(run_id: str, query_id: str, state: str, reason: str | None = None, **fields) -> None:
    extra = "".join(f", {k}=?" for k in fields)
    with connect() as conn:
        conn.execute(f"UPDATE {ITEMS} SET state=?, reason=?, updated_at=?{extra} WHERE run_id=? AND query_id=?",
                     (state, reason, _now(), *fields.values(), run_id, query_id))  # fmt: skip


def running() -> bool:
    return _thread is not None and _thread.is_alive()


def status() -> dict[str, Any]:
    """The latest run in counts and query ids (no subject, no text), what a new run would take, and whether the app can write now.
    Reads only."""
    with connect() as conn:
        waiting_now = len(candidates(conn))
        if not _have_tables(conn):
            return {"run": None, "candidates": waiting_now, "max_per_run": MAX_PER_RUN, "app": _app_words()}
        run = conn.execute(f"SELECT id,state,cap,created_at,updated_at FROM {RUNS} ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
        if run is None:
            return {"run": None, "candidates": waiting_now, "max_per_run": MAX_PER_RUN, "app": _app_words()}
        items = [dict(r) for r in conn.execute(f"SELECT query_id,state,reason,previous_draft_id,new_draft_id FROM {ITEMS} WHERE run_id=? "
                                                "ORDER BY position", (run["id"],))]  # fmt: skip
    state = run["state"]
    if state == "running" and not running():  # this server never ran it (it stopped meanwhile)
        state = "stopped"
    counts = {k: sum(1 for i in items if i["state"] == k) for k in ITEM_WORDS}
    total, done = len(items), counts["redrafted"]
    waiting_app = counts["waiting_app"] + (counts["queued"] if state == "waiting_app" else 0)
    words = f"{done} of {total} redrafted, {waiting_app} waiting for the Claude app"
    if counts["skipped"] or counts["not_written"]:
        words += f", {counts['skipped']} skipped, {counts['not_written']} not written"
    note = {"waiting_app": WAITING_WORDS, "stopped": STOPPED_WORDS}.get(state)
    for i in items:
        i["words"] = ITEM_WORDS[i["state"]] + (f" ({i['reason']})" if i.get("reason") else "")
        i.pop("reason", None)
    return {"run": {"id": run["id"], "state": state, "cap": run["cap"], "total": total, "counts": counts, "words": words, "note": note,
                    "created_at": run["created_at"], "updated_at": run["updated_at"], "items": items},
            "candidates": waiting_now, "max_per_run": MAX_PER_RUN, "app": _app_words()}  # fmt: skip


def start(caller: dict, cap: int | None = None) -> dict[str, Any]:
    """Start a run in the pressing administrator's scope (`caller`: ids only). Raises ValueError (plain words) when the Claude app lane
    is off or a run is going; a run with nothing to take is never made."""
    from . import technical_query_app_draft

    if not technical_query_app_draft.claude_only():
        raise ValueError(LANE_OFF_WORDS)
    take = max(1, min(int(cap or MAX_PER_RUN), MAX_PER_RUN))
    with _lock:
        if running():
            raise ValueError("A redraft run is going already. Cancel it or wait for it to end.")
        with connect() as conn:
            ids = candidates(conn)[:take]
            if not ids:
                raise ValueError("No reply written by the AI on this computer is waiting to be written again.")
            run_id, at = str(uuid.uuid4()), _now()
            for old in conn.execute(f"SELECT id FROM {RUNS} WHERE state IN ('running','waiting_app')"):  # an earlier run left behind
                _set_run(conn, old[0], "stopped")
            conn.execute(f"INSERT INTO {RUNS}(id,state,caller_json,cap,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                         (run_id, "running", json.dumps(caller), take, caller.get("user_id"), at, at))  # fmt: skip
            conn.executemany(f"INSERT INTO {ITEMS}(run_id,query_id,position,state,previous_draft_id,updated_at) VALUES (?,?,?,?,?,?)",
                             [(run_id, q, n, "queued", _latest_draft_id(conn, q), at) for n, q in enumerate(ids)])  # fmt: skip
        _launch(run_id)
    return status()


def resume(caller: dict) -> dict[str, Any]:
    """Go on with the latest run that waited for the app, was stopped by a server stop, or was cancelled before its end; in the
    pressing administrator's scope."""
    from . import technical_query_app_draft

    if not technical_query_app_draft.claude_only():
        raise ValueError(LANE_OFF_WORDS)
    with _lock:
        if running():
            raise ValueError("A redraft run is going already.")
        with connect() as conn:
            if not _have_tables(conn):
                raise ValueError("There is no redraft run to resume.")
            run = conn.execute(f"SELECT id FROM {RUNS} ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
            if run is None:
                raise ValueError("There is no redraft run to resume.")
            left = conn.execute(f"UPDATE {ITEMS} SET state='queued', reason=NULL, updated_at=? WHERE run_id=? "
                                "AND state IN ('queued','preparing','writing','waiting_app','cancelled')", (_now(), run[0])).rowcount  # fmt: skip
            if not left:
                raise ValueError("Every query of the last run is finished. Start a new run.")
            conn.execute(f"UPDATE {RUNS} SET state='running', caller_json=?, updated_at=? WHERE id=?", (json.dumps(caller), _now(), run[0]))
        _launch(run[0])
    return status()


def cancel() -> dict[str, Any]:
    """Stop after the query in hand; the rest are marked not done (Resume takes them up again)."""
    _cancel.set()
    with connect() as conn:
        if _have_tables(conn):
            run = conn.execute(f"SELECT id FROM {RUNS} WHERE state IN ('running','waiting_app') ORDER BY created_at DESC LIMIT 1").fetchone()
            if run is not None:
                conn.execute(f"UPDATE {ITEMS} SET state='cancelled', updated_at=? WHERE run_id=? AND state IN ('queued','waiting_app')",
                             (_now(), run[0]))  # fmt: skip
                if not running():
                    _set_run(conn, run[0], "cancelled")
    return status()


def _launch(run_id: str) -> None:
    global _thread
    _cancel.clear()
    _thread = threading.Thread(target=run, args=(run_id,), name="tq-redraft", daemon=True)
    _thread.start()


def _prepare(query_id: str, caller: dict) -> str | None:
    """Find the query's sources again with the one evidence job (as "Find the sources"); None when done, else why not."""
    from . import technical_query_jobs as J

    with connect() as conn:  # a query awaiting review goes back to drafting first, so the job may prepare it (as `queue_all`)
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'", (query_id,))
    job_id = J.enqueue(query_id, frozenset(caller["allowed"]), caller["user_id"], caller["is_admin"], caller["unrestricted"])
    waited = 0.0
    while waited < PREPARE_WAIT:
        with connect() as conn:
            row = conn.execute(f"SELECT state,error FROM {J.TABLE} WHERE id=?", (job_id,)).fetchone()
        if row is None or row["state"] == "done":
            return None
        if row["state"] == "failed":
            return "its sources could not be found again"
        if _cancel.wait(POLL_SECONDS):
            return "cancelled"
        waited += POLL_SECONDS
    return "finding its sources took longer than 30 minutes"


def _back_to_review(query_id: str) -> None:
    """A query this run moved to drafting and that got no new reply goes back to awaiting review (its earlier reply stands)."""
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET status='awaiting_review' WHERE id=? AND status='drafting' "
                     "AND EXISTS (SELECT 1 FROM query_drafts WHERE query_id=?)", (query_id, query_id))  # fmt: skip


def run(run_id: str) -> None:
    """The run's queries, one at a time, to its end, a wait for the app, or a cancel. Used by the thread and by tests."""
    from . import technical_query_app_draft

    with connect() as conn:
        caller = json.loads(conn.execute(f"SELECT caller_json FROM {RUNS} WHERE id=?", (run_id,)).fetchone()[0])
        queue = [r[0] for r in conn.execute(f"SELECT query_id FROM {ITEMS} WHERE run_id=? AND state='queued' ORDER BY position",
                                            (run_id,))]  # fmt: skip
    final = "done"
    for query_id in queue:
        if _cancel.is_set():
            _set_item(run_id, query_id, "cancelled")
            final = "cancelled"
            continue
        with connect() as conn:
            fit = still_eligible(conn, query_id)
        if not fit:
            _set_item(run_id, query_id, "skipped", "an engineer approved it or a reply by Claude exists now")
            continue
        away = _app_words()
        if away:  # never the local model: the run waits for the app (Resume)
            _set_item(run_id, query_id, "waiting_app")
            final = "waiting_app"
            break
        _set_item(run_id, query_id, "preparing")
        try:
            why = _prepare(query_id, caller)
        except Exception as exc:  # noqa: BLE001 - the run goes on; logged by type, no text
            log.warning("redraft: preparation failed (%s)", type(exc).__name__)
            why = "its sources could not be found again"
        if why == "cancelled":
            _back_to_review(query_id)
            _set_item(run_id, query_id, "cancelled")
            final = "cancelled"
            continue
        if why:
            _back_to_review(query_id)
            _set_item(run_id, query_id, "not_written", why)
            continue
        _set_item(run_id, query_id, "writing")
        try:
            outcome = technical_query_app_draft.write(query_id, caller)
        except Exception as exc:  # noqa: BLE001 - the run goes on; the query says it was not written
            log.warning("redraft: the Claude app line failed (%s)", type(exc).__name__)
            outcome = "not_written"
        if outcome == "claude":
            with connect() as conn:
                _set_item(run_id, query_id, "redrafted", new_draft_id=_latest_draft_id(conn, query_id))
            continue
        _back_to_review(query_id)
        if outcome == "wait":
            _set_item(run_id, query_id, "waiting_app")
            final = "waiting_app"
            break
        _set_item(run_id, query_id, "skipped" if outcome == "skipped" else "not_written",
                  "a person is writing its reply now" if outcome == "skipped" else None)  # fmt: skip
    with connect() as conn:
        _set_run(conn, run_id, final)
