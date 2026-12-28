"""WRITE THE MISSING, OLD AND LONG REPLIES (AGAIN), ON THE CLAUDE APP (independent live read of 22 Dec 2026: the local model wrote 71 of 73
stored replies; owner, 16 Dec 2026: every reasoning step on Claude, through the Claude app on this computer, USD 0).

An administrator's action, never automatic (nothing here runs at install or at server start). One run takes up to `MAX_PER_RUN`
queries that have no reply, or whose LATEST reply was written by a model on this computer, answers an earlier wording of the question, or
is a long letter from before the engineer's notes (`why_again`; owner, 23 Dec 2026: one list held three kinds of reply), and that no
engineer approved, closed or wrote; then, up to `AT_ONCE` queries side by side (one of the app's
sessions is left free for a person: `at_once`), for each query:
  1. the query's sources are found again (the evidence job, which never writes a reply for a redraft: `no_local_draft`);
  2. the reply is written by the Claude app through its existing line (`technical_query_app_draft.write`: the same route, consent
     record, gate and checks as a person's "Write the reply"); the earlier reply stays as an earlier version (`add_draft` adds one).
SCOPE (rule 5, review A of #2329): a query with an assigned engineer is prepared and written in what BOTH the pressing administrator and
that engineer may read (intersection, never wider), so the new reply is never hidden from that engineer; a query nobody is assigned to
is written in the administrator's own scope (said per query).
The AI on this computer never writes a reply here. When the Claude app is not ready (before or after the sources are found), the query
is not written, it goes back to the state it had, and the run stops saying `WAITING_WORDS`; Resume continues. Cancel stops after the
queries in hand. A server stop leaves the run "stopped": Resume (or a new run) first puts back any query the stop left half done.
The run keeps ids and counts only (no subject, no text); the query keeps its own notes.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .db import connect

log = logging.getLogger(__name__)

RUNS = "tq_redraft_runs"
ITEMS = "tq_redraft_items"
#: The most queries one run takes (a person starts the next run when this one ends).
MAX_PER_RUN = 100
#: The most queries written side by side (owner, 22 Dec 2026: 71 replies one after the other took hours). How many really are: the
#: app's own sessions less one (`at_once`; the sessions are set on this computer, `host_queue`).
AT_ONCE = 8
#: How long a query waits while every session of the app is answering something else, before the run waits for a Resume (seconds).
BUSY_WAIT = 15 * 60
#: How long one query's preparation may take before the run says so and goes on (seconds; the evidence job's own state is read).
PREPARE_WAIT = 30 * 60
POLL_SECONDS = 2.0

WAITING_WORDS = "Waiting for the Claude app. Open the Claude app on this computer and try again."
LANE_OFF_WORDS = ("Replies are not written by the Claude app now (its switch is off), so nothing was redrafted. The AI on this "
                  "computer never redrafts them.")  # fmt: skip
STOPPED_WORDS = "Stopped when the server stopped. Press Resume to go on."
ADMIN_SCOPE_WORDS = "written in your own access: no engineer is assigned to this query"
ITEM_WORDS = {
    "queued": "waiting its turn",
    "preparing": "finding its sources again",
    "writing": "the Claude app is writing the reply",
    "redrafted": "redrafted by the Claude app; the earlier reply is kept as an earlier version",
    "skipped": "skipped",
    "not_written": "not written; the query is back as it was",
    "waiting_app": "waiting for the Claude app",
    "cancelled": "not done: the run was cancelled",
}
#: A query this run is working on now (a server stop here leaves it half done: `_repair`).
_IN_HAND = ("preparing", "writing")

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
            reason TEXT, previous_draft_id TEXT, new_draft_id TEXT, prev_status TEXT, updated_at TEXT NOT NULL,
            PRIMARY KEY(run_id, query_id)
        );
        """
    )
    if "prev_status" not in {r[1] for r in conn.execute(f"PRAGMA table_info({ITEMS})")}:  # a table made before this column
        conn.execute(f"ALTER TABLE {ITEMS} ADD COLUMN prev_status TEXT")


def _now() -> str:
    from .technical_queries import now

    return now()


def _have_tables(conn) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (RUNS,)).fetchone() is not None


#: A reply by Claude longer than this, with no engineer's notes of its own, is one of the long letters written before the notes existed.
LONG_WORDS = 250
#: Runs started from this day on write the short letter: what they wrote is not written again for its length.
SHORT_SINCE = "2026-12-22T22"
_ROWS = (
    "SELECT q.id, q.confirmed_question, q.edited_question, q.proposed_question, d.id AS draft, d.model, d.answer, d.question "
    "FROM technical_queries q LEFT JOIN query_drafts d ON d.id=(SELECT id FROM query_drafts WHERE query_id=q.id ORDER BY version DESC LIMIT 1) "
    "WHERE q.status IN ('drafting','awaiting_review','changes_requested') "
    "AND NOT EXISTS (SELECT 1 FROM query_decisions x WHERE x.query_id=q.id AND x.decision IN ('approve','close')) "
    "AND COALESCE(d.prompt_version,'') NOT LIKE 'word-import-%' "  # a corrected Word reply stands until a person changes it
)


def why_again(row) -> str | None:
    """Why this query's reply is to be written (again) by the Claude app: "missing", "local" (by a model on this computer), "earlier" (it
    answers an earlier wording of the question) or "long" (a letter from before the engineer's notes); None when it stands. An engineer's
    own reply (no model) always stands."""
    from . import technical_query_auto
    from .technical_query_reply_format import NOTES_HEADING, letter_part

    question = technical_query_auto.working(dict(row))[0]
    if not question:
        return None  # nothing to answer yet
    if row["draft"] is None:
        return "missing"
    if not (row["model"] or "").strip():
        return None
    if "claude" not in row["model"].lower():
        return "local"
    if (row["question"] or "").strip() and " ".join(row["question"].split()) != " ".join(question.split()):
        return "earlier"
    answer = row["answer"] or ""
    return "long" if NOTES_HEADING not in answer and len(letter_part(answer).split()) > LONG_WORDS else None


def candidates(conn) -> list[str]:
    """The queries a run would take, oldest first (`why_again`): never one approved or closed, never an engineer's own reply. A form COMPANY
    has answered (found so before) takes no place in a run, and a reply a run has written is not written again for its length."""
    from .technical_query_files import ANSWERED_NOTE

    written = {r[0] for r in conn.execute(f"SELECT i.new_draft_id FROM {ITEMS} i JOIN {RUNS} r ON r.id=i.run_id WHERE i.new_draft_id IS NOT NULL "
                                          "AND r.created_at>=?", (SHORT_SINCE,))} if _have_tables(conn) else set()  # fmt: skip
    rows = conn.execute(_ROWS + "AND COALESCE(q.draft_note,'')<>? ORDER BY q.created_at, q.id", (ANSWERED_NOTE,))
    return [r["id"] for r in rows if (why := why_again(r)) and not (why == "long" and r["draft"] in written)]


def still_eligible(conn, query_id: str) -> bool:
    row = conn.execute(_ROWS + "AND q.id=?", (query_id,)).fetchone()
    return row is not None and why_again(row) is not None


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


def at_once() -> int:
    """How many queries are written side by side now: the app's sessions less one (left for a person's own press or question)."""
    from . import claude_host
    from .aim_review import host_queue

    return max(1, min(AT_ONCE, host_queue.capacity(claude_host.queue_dir()) - 1))


def _app_words_after_busy() -> str | None:
    """`_app_words`, after waiting while the app is only busy (every session answering): a full line is no reason to stop a run."""
    from . import claude_host, technical_query_app_draft

    until = time.monotonic() + BUSY_WAIT
    while (technical_query_app_draft.claude_only() and claude_host.state(claude_host.TECHNICAL_QUERY) == "busy"
           and time.monotonic() < until and not _cancel.wait(POLL_SECONDS)):  # fmt: skip
        pass
    return _app_words()


def _set_run(conn, run_id: str, state: str) -> None:
    conn.execute(f"UPDATE {RUNS} SET state=?, updated_at=? WHERE id=?", (state, _now(), run_id))


def _set_item(run_id: str, query_id: str, state: str, reason: str | None = None, **fields) -> None:
    extra = "".join(f", {k}=?" for k in fields)
    with connect() as conn:
        conn.execute(f"UPDATE {ITEMS} SET state=?, reason=?, updated_at=?{extra} WHERE run_id=? AND query_id=?",
                     (state, reason, _now(), *fields.values(), run_id, query_id))  # fmt: skip


def _put_back(query_id: str, prev_status: str | None, previous_draft_id: str | None) -> None:
    """A query this run touched and that got no new reply goes back to the state it had (awaiting review, changes requested, ...)."""
    if not prev_status:
        return
    with connect() as conn:
        if _latest_draft_id(conn, query_id) != previous_draft_id:
            return  # a reply was written meanwhile: it stands, and its own state with it
        conn.execute("UPDATE technical_queries SET status=? WHERE id=? AND status='drafting'", (prev_status, query_id))


def left_drafting(only: str | None = None) -> int:
    """At server start, or for one query when its search ends beside a finished reply: a query a stop or a failed search left in "drafting" beside a finished reply waits for its engineer again (audit of
    28 Dec 2026). Not where a preparation or a reply is still to come, a new e-mail came, or the question was changed since. Returns how many."""
    from . import technical_query_auto, technical_query_follow_up, technical_query_jobs
    from .technical_query_app_draft import WAITING_NOTE

    changed = 0
    with connect() as conn:
        rows = conn.execute(
            "SELECT q.*, d.id AS draft_id, d.question AS answered, d.created_at AS written, d.unresolved_json AS notes FROM technical_queries q JOIN query_drafts d "
            "ON d.query_id=q.id AND d.version=(SELECT MAX(version) FROM query_drafts x WHERE x.query_id=q.id) WHERE q.status='drafting' "
            f"AND COALESCE(q.draft_note,'')<>? AND NOT EXISTS (SELECT 1 FROM {technical_query_jobs.TABLE} j WHERE j.query_id=q.id AND j.state IN ('queued','running'))",
            (WAITING_NOTE,)).fetchall()  # fmt: skip
        for row in rows:
            if (only is not None and row["id"] != only) or technical_query_jobs.is_drafting(row["id"]):  # a person's press writes the next reply just now
                continue
            if (row["answered"] or "") != technical_query_auto.working(dict(row))[0]:
                continue
            if technical_query_follow_up.KEPT in (row["notes"] or "") or technical_query_follow_up.came_after(conn, row["id"], row["written"]):
                continue
            last = conn.execute("SELECT decision FROM query_decisions WHERE query_id=? AND draft_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (row["id"], row["draft_id"])).fetchone()
            if last is None or last[0] == "request_changes":
                changed += conn.execute("UPDATE technical_queries SET status=CASE WHEN ? THEN 'changes_requested' ELSE 'awaiting_review' END WHERE id=? AND status='drafting'", (last is not None, row["id"])).rowcount
    return changed


def _repair(conn_run_id: str | None = None) -> int:
    """Put back every query a server stop left half done (its item still "preparing" or "writing" while no run is going): its state as
    it was, the item queued again. Returns how many."""
    with connect() as conn:
        if not _have_tables(conn):
            return 0
        rows = conn.execute(f"SELECT run_id, query_id, prev_status, previous_draft_id FROM {ITEMS} WHERE state IN ('preparing','writing')"
                            + (" AND run_id=?" if conn_run_id else ""), ((conn_run_id,) if conn_run_id else ())).fetchall()  # fmt: skip
    for row in rows:
        _put_back(row["query_id"], row["prev_status"], row["previous_draft_id"])
        _set_item(row["run_id"], row["query_id"], "queued")
    return len(rows)


def _repair_one(run_id: str, query_id: str) -> None:
    with connect() as conn:
        row = conn.execute(f"SELECT prev_status, previous_draft_id FROM {ITEMS} WHERE run_id=? AND query_id=? AND state IN "
                           "('preparing','writing')", (run_id, query_id)).fetchone()  # fmt: skip
    if row is not None:
        _put_back(query_id, row["prev_status"], row["previous_draft_id"])
    _set_item(run_id, query_id, "not_written", "it failed; the query is back as it was")


def running() -> bool:
    return _thread is not None and _thread.is_alive()


def status() -> dict[str, Any]:
    """The latest run in counts and query ids (no subject, no text), what a new run would take, and whether the app can write now.
    Reads only. The counts add up to the run's total."""
    with connect() as conn:
        waiting_now = len(candidates(conn))
        run = None
        if _have_tables(conn):
            run = conn.execute(f"SELECT id,state,cap,created_at,updated_at FROM {RUNS} ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
        if run is None:
            return {"run": None, "candidates": waiting_now, "max_per_run": MAX_PER_RUN, "app": _app_words()}
        items = [dict(r) for r in conn.execute(f"SELECT query_id,state,reason,previous_draft_id,new_draft_id FROM {ITEMS} WHERE run_id=? "
                                                "ORDER BY position", (run["id"],))]  # fmt: skip
    state = run["state"]
    if state == "running" and not running():  # this server never ran it (it stopped meanwhile)
        state = "stopped"
    counts = {k: sum(1 for i in items if i["state"] == k) for k in ITEM_WORDS}
    total = len(items)
    in_hand = counts["preparing"] + counts["writing"]
    to_do = counts["queued"] + counts["waiting_app"] + counts["cancelled"]
    parts = [f"{counts['redrafted']} of {total} redrafted"]
    if in_hand:
        parts.append(f"{in_hand} in hand")
    if to_do:
        parts.append(f"{to_do} still to do" + (" (waiting for the Claude app)" if state == "waiting_app" else ""))
    if counts["skipped"]:
        parts.append(f"{counts['skipped']} skipped")
    if counts["not_written"]:
        parts.append(f"{counts['not_written']} not written")
    app_now = _app_words()
    # the waiting sentence only while the app is still away (review B of #2329: it stayed beside active buttons once the app was back)
    note = {"waiting_app": WAITING_WORDS if app_now else "The Claude app is ready again. Press Resume to go on.",
            "stopped": STOPPED_WORDS}.get(state)  # fmt: skip
    for i in items:
        i["words"] = ITEM_WORDS[i["state"]] + (f" ({i['reason']})" if i.get("reason") else "")
        i.pop("reason", None)
    return {"run": {"id": run["id"], "state": state, "cap": run["cap"], "total": total, "counts": counts, "words": ", ".join(parts),
                    "note": note, "created_at": run["created_at"], "updated_at": run["updated_at"], "items": items},
            "candidates": waiting_now, "max_per_run": MAX_PER_RUN, "app": app_now}  # fmt: skip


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
        _repair()
        with connect() as conn:
            ids = candidates(conn)[:take]
            if not ids:
                raise ValueError("No missing, old or long reply is waiting to be written.")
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
    pressing administrator's scope. A query a stop left half done is put back first."""
    from . import technical_query_app_draft

    if not technical_query_app_draft.claude_only():
        raise ValueError(LANE_OFF_WORDS)
    with _lock:
        if running():
            raise ValueError("A redraft run is going already.")
        _repair()
        with connect() as conn:
            if not _have_tables(conn):
                raise ValueError("There is no redraft run to resume.")
            run = conn.execute(f"SELECT id FROM {RUNS} ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
            if run is None:
                raise ValueError("There is no redraft run to resume.")
            # the queries still to do, and one that was not written only because the app went away meanwhile
            left = conn.execute(f"UPDATE {ITEMS} SET state='queued', reason=NULL, updated_at=? WHERE run_id=? AND (state IN "
                                "('queued','waiting_app','cancelled') OR (state='not_written' AND reason IN (?,?)))",
                                (_now(), run[0], WAITING_WORDS, LANE_OFF_WORDS)).rowcount  # fmt: skip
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


def _busy() -> bool:
    from . import claude_host

    return claude_host.state(claude_host.TECHNICAL_QUERY) == "busy"


def caller_for(query_id: str, caller: dict) -> tuple[dict, str | None]:
    """(the scope this query is redrafted in, a note or None): what both the pressing administrator and the query's assigned engineer
    may read (rule 5: intersection only), else the administrator's own scope, said."""
    from . import access

    with connect() as conn:
        row = conn.execute("SELECT assignee_user_id FROM technical_queries WHERE id=?", (query_id,)).fetchone()
    assignee = row[0] if row else None
    if not assignee or assignee == caller.get("user_id") or caller.get("unrestricted"):
        return dict(caller), (None if assignee else ADMIN_SCOPE_WORDS)
    their_scope = access.scope_for_user(assignee)
    within = sorted(set(caller.get("allowed") or ()) & set(their_scope.readable_with_attachments))
    # earlier rulings too: looked up only among the queries the engineer may see (review A of #2329, round 2)
    viewer = {"user_id": assignee, "is_admin": bool(their_scope.is_admin)}
    return {**caller, "allowed": within, "within": within, "rulings_viewer": viewer}, None


def _prepare(query_id: str, caller: dict) -> str | None:
    """Find the query's sources again with the one evidence job (as "Find the sources"), which never writes a local reply for this
    run; None when done, else why not."""
    from . import technical_query_jobs as J
    from .technical_query_word_import import KEPT

    with connect() as conn:  # a query awaiting review goes back to drafting first, so the job may prepare it (as `queue_all`)
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'" + KEPT, (query_id,))
    job_id = J.enqueue(query_id, frozenset(caller["allowed"]), caller["user_id"], caller["is_admin"], caller["unrestricted"],
                       no_local_draft=True, rulings_viewer=caller.get("rulings_viewer"))  # fmt: skip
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


def _one(run_id: str, query_id: str, caller: dict) -> str | None:
    """One query, to its end. Returns "waiting_app" (the run stops), "cancelled", or None (go on)."""
    from . import technical_query_app_draft, technical_query_files

    with connect() as conn:
        if not still_eligible(conn, query_id):
            _set_item(run_id, query_id, "skipped", "an engineer approved it or a reply by Claude exists now")
            return None
        prev = conn.execute("SELECT status FROM technical_queries WHERE id=?", (query_id,)).fetchone()[0]
        before = _latest_draft_id(conn, query_id)
    away = _app_words_after_busy()
    if _cancel.is_set():
        _set_item(run_id, query_id, "cancelled")
        return "cancelled"
    if away:  # never the local model: the run waits for the app (Resume)
        _set_item(run_id, query_id, "waiting_app")
        return "waiting_app"
    if technical_query_files.given_answer(query_id):  # COMPANY's own answer stands in the form: shown instead
        technical_query_app_draft._note(query_id, technical_query_files.ANSWERED_NOTE)
        _set_item(run_id, query_id, "skipped", technical_query_files.ANSWERED_NOTE)
        return None
    with connect() as conn:  # asked again: an engineer may have approved it, or loaded a corrected Word reply, while the app was waited for
        if not still_eligible(conn, query_id):
            _set_item(run_id, query_id, "skipped", "an engineer approved it or a newer reply exists now")
            return None
    mine, scope_note = caller_for(query_id, caller)
    _set_item(run_id, query_id, "preparing", scope_note, prev_status=prev, previous_draft_id=before)
    try:
        why = _prepare(query_id, mine)
    except Exception as exc:  # noqa: BLE001 - the run goes on; logged by type, no text
        log.warning("redraft: preparation failed (%s)", type(exc).__name__)
        why = "its sources could not be found again"
    if why:
        _put_back(query_id, prev, before)
        _set_item(run_id, query_id, "cancelled" if why == "cancelled" else "not_written", None if why == "cancelled" else why)
        return "cancelled" if why == "cancelled" else None
    away = _app_words_after_busy()
    if _cancel.is_set():
        _put_back(query_id, prev, before)
        _set_item(run_id, query_id, "cancelled")
        return "cancelled"
    if away:  # the app went away (or its switch went off) while the sources were found: this query is not written, said
        _put_back(query_id, prev, before)
        _set_item(run_id, query_id, "not_written", WAITING_WORDS if away == WAITING_WORDS else LANE_OFF_WORDS)
        return "waiting_app"
    _set_item(run_id, query_id, "writing", scope_note)
    try:
        outcome = technical_query_app_draft.write(query_id, mine)
        while outcome == "wait" and not _cancel.is_set() and _busy() and not _app_words_after_busy():
            outcome = technical_query_app_draft.write(query_id, mine)  # another request took the last free session meanwhile
    except Exception as exc:  # noqa: BLE001 - the run goes on; the query says it was not written
        log.warning("redraft: the Claude app line failed (%s)", type(exc).__name__)
        outcome = "not_written"
    if outcome == "claude":
        with connect() as conn:
            _set_item(run_id, query_id, "redrafted", scope_note, new_draft_id=_latest_draft_id(conn, query_id))
        return None
    _put_back(query_id, prev, before)
    if outcome == "wait":
        _set_item(run_id, query_id, "not_written", WAITING_WORDS)
        return "waiting_app"
    _set_item(run_id, query_id, "skipped" if outcome == "skipped" else "not_written",
              "a person is writing its reply now" if outcome == "skipped" else "the Claude app wrote no reply; the query says why")  # fmt: skip
    return None


def run(run_id: str) -> None:
    """The run's queries, `at_once` side by side, to its end, a wait for the app, or a cancel. Used by the thread and by tests."""
    with connect() as conn:
        caller = json.loads(conn.execute(f"SELECT caller_json FROM {RUNS} WHERE id=?", (run_id,)).fetchone()[0])
        queue = [r[0] for r in conn.execute(f"SELECT query_id FROM {ITEMS} WHERE run_id=? AND state='queued' ORDER BY position",
                                            (run_id,))]  # fmt: skip
    ends: set[str] = set()
    side_by_side = at_once()
    turn, going = threading.Lock(), set()

    def my_turn(query_id: str) -> bool:
        with turn:  # asked again for each query: a usage limit may leave fewer sessions than when the run began
            if len(going) < at_once():
                going.add(query_id)
            return query_id in going

    def one(query_id: str) -> None:
        while not my_turn(query_id) and "waiting_app" not in ends and not _cancel.wait(POLL_SECONDS):
            pass
        try:
            write(query_id)
        finally:
            going.discard(query_id)

    def write(query_id: str) -> None:
        if "waiting_app" in ends:  # the app went away: the rest stay queued for Resume
            return
        if _cancel.is_set():
            _set_item(run_id, query_id, "cancelled")
            ends.add("cancelled")
            return
        try:
            ends.add(_one(run_id, query_id, caller) or "")
        except Exception as exc:  # noqa: BLE001 - one query's fault never stops the others; it is put back at the next start or Resume
            log.warning("redraft: a query failed (%s)", type(exc).__name__)
            with contextlib.suppress(Exception):  # put back now, not at the next start
                _repair_one(run_id, query_id)

    if side_by_side == 1:
        for query_id in queue:
            one(query_id)
    else:
        with ThreadPoolExecutor(max_workers=side_by_side, thread_name_prefix="tq-redraft") as pool:
            list(pool.map(one, queue))
    final = "waiting_app" if "waiting_app" in ends else "cancelled" if "cancelled" in ends else "done"
    with connect() as conn:
        _set_run(conn, run_id, final)
