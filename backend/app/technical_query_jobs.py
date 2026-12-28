"""Preparing a technical query's evidence runs as a JOB with progress, not inside the web request (reviewer's R6).

It reads each attachment page with the local model and searches every readable contract (dense + rerank): minutes of work that also
needs the one local model. So the request only queues the job and returns at once; each job runs on its own thread, up to `AT_ONCE`
side by side while the Claude app reads the questions (one at a time with the local model); it WAITS while a review is running (one big local model at a time) and says so in its progress label; the screen polls the query and shows
"N of M". The job runs with the permissions the person had when they asked (their readable documents are stored with the job), and a job
that was running when the server stopped is marked failed, never silently lost.

The shared `jobs` table is bound to a library document and to the review worker's claim and heartbeat rules, so this feature keeps its own
small table (`query_evidence_jobs`) instead of adding a stage to that worker.
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import threading
import uuid
from collections.abc import Collection

from . import technical_queries
from .db import connect

log = logging.getLogger(__name__)

TABLE = "query_evidence_jobs"
WAITING_WORDS = (
    "waiting for a running review to finish (the local model runs one job at a time)"
)
INTERRUPTED_WORDS = (
    "the server stopped while this was running; prepare the evidence again"
)
#: The label while the job writes its own draft: its search has finished (a reply asked for now is not "unfinished").
DRAFTING_LABEL = "writing the draft with the local model"

#: False in tests, which run a job by hand (`run_job`) instead of on the thread.
AUTO_START = True
#: The rules that propose a query's question: 2 = the mail's introduction, greetings and pointers to the attachment are never the question;
#: the attached form's own question field is (lead-4, 26 Nov 2026). A query prepared under older rules with no confirmed question is
#: prepared again by "Prepare evidence for all".
#: 3 = a cover line whatever its punctuation, boilerplate and links ask nothing, the form's question SECTION, why nothing was proposed
#: (lead-4's live walk on update 13): the queries re-proposed under 2 are proposed again.
#: 4 = every page of an attachment is read (up to 60, was 5) and the papers of a LATER mail of the thread too (builder H, update 15;
#: lead-4's live walk, 26 Nov 2026: queries prepared before them kept the old proposals): those prepared under 3 are proposed again.
#: 5 = a lead-in line ("... the following two points:") is an unnumbered lead, never an item; a request that points back ("... on the
#: above understanding") brings the statement it points to; an answer-choice cell is never a question (#2009, the owner's 15:18 fault;
#: lead-5, 27 Nov 2026: the 34 live queries must get it, not only new ones): those prepared under 4 are proposed again at the next start.
QUESTION_RULES = 5

_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None
_lock = threading.Lock()
#: The jobs in hand now. Of the module, not of the line: a line started again after a fault must not take a query whose worker still runs.
_taken: set[str] = set()


def create_table(conn) -> None:
    conn.execute(
        f"CREATE TABLE IF NOT EXISTS {TABLE} (id TEXT PRIMARY KEY, query_id TEXT NOT NULL, state TEXT NOT NULL, "
        "progress_done INTEGER NOT NULL DEFAULT 0, progress_total INTEGER NOT NULL DEFAULT 0, label TEXT, error TEXT, "
        "caller_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    columns = {r["name"] for r in conn.execute(f"PRAGMA table_info({TABLE})")}
    # when the preparation itself began (waiting in the queue is not counted): the measured minutes per query come from it
    if "started_at" not in columns:
        conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN started_at TEXT")
    # the question rules a preparation ran under (QUESTION_RULES); older ones are proposed again (an engineer's confirmed question never)
    if "question_rules" not in columns:
        conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN question_rules INTEGER")


def enqueue(
    query_id: str,
    allowed_document_ids,
    user_id,
    is_admin: bool,
    unrestricted: bool,
    *,
    start_thread: bool = True,
    automatic: bool = False,
    no_local_draft: bool = False,
    rulings_viewer: dict | None = None,
    follow_up: bool = False,
) -> str:
    """Queue the preparation; one active job per query (the same one is returned while it is queued or running). `start_thread=False`
    (the automatic preparation after an import) only queues it: the app's one job thread, started with the app, takes it in turn.
    `follow_up`: for a new e-mail, which a preparation that runs already does not know; this one waits until that one has ended."""
    with connect() as conn:
        create_table(conn)
        active = conn.execute(
            f"SELECT id, state, caller_json FROM {TABLE} WHERE query_id=? AND (state='queued' OR (state='running' AND ?=0)) "
            "ORDER BY (? AND (json_extract(caller_json,'$.user_id') IS NOT ? OR json_extract(caller_json,'$.rulings_viewer') IS NOT NULL)), created_at LIMIT 1",  # for a new e-mail: this person's own waiting one first
            (query_id, int(follow_up), int(follow_up), user_id),
        ).fetchone()
        if active:
            waiting = json.loads(active["caller_json"]) if active["state"] == "queued" else {}
            if waiting and waiting.get("user_id") == user_id and not (rulings_viewer or waiting.get("rulings_viewer")):  # the same person may read files that came in since (a zip just opened)
                waiting["allowed"] = sorted(allowed_document_ids)
                if follow_up:
                    waiting["follow_up"] = True
                kept = conn.execute(f"UPDATE {TABLE} SET caller_json=? WHERE id=? AND state='queued'", (json.dumps(waiting), active["id"])).rowcount
                follow_up = follow_up and not kept  # it began this moment, without the new e-mail: another one follows it
            # for a new e-mail, another person's waiting preparation stays theirs, with their rights: this one follows it (28 Dec 2026: no new reply was made)
            if not follow_up:
                return active["id"]
        job_id, at = str(uuid.uuid4()), technical_queries.now()
        caller = {
            "allowed": sorted(allowed_document_ids),
            "user_id": user_id,
            "is_admin": bool(is_admin),
            "unrestricted": bool(unrestricted),
        }
        if automatic:  # queued by the system itself, no person asked (`prepare_unowned`): its history says so
            caller["auto"] = True
        if no_local_draft:  # the redraft on the Claude app (`technical_query_redraft`): the AI on this computer never writes its reply
            caller["no_local_draft"] = True
        if follow_up:
            caller["follow_up"] = True
        if rulings_viewer:  # earlier rulings looked up only among the queries this person may see too (`technical_queries.rulings_as`)
            caller["rulings_viewer"] = {"user_id": rulings_viewer.get("user_id"), "is_admin": bool(rulings_viewer.get("is_admin"))}
            caller["within"] = caller["allowed"]  # a reply that follows this preparation reads no more than it did (`technical_query_app_draft._scope`)
        conn.execute(
            f"INSERT INTO {TABLE}(id,query_id,state,label,caller_json,created_at,updated_at,question_rules) "
            "VALUES (?,?,'queued','queued',?,?,?,?)",
            (job_id, query_id, json.dumps(caller), at, at, QUESTION_RULES),
        )
    _wake.set()
    if AUTO_START and start_thread:
        start()
    return job_id


def latest(conn, query_id: str) -> dict | None:
    """The newest job of the query, or None. Reads only: a GET never creates the table (it is made at start, by `ensure_schema`)."""
    if (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
        ).fetchone()
        is None
    ):
        return None
    row = conn.execute(
        f"SELECT id,state,progress_done,progress_total,label,error,created_at,updated_at FROM {TABLE} WHERE query_id=? "
        "ORDER BY created_at DESC, rowid DESC LIMIT 1",  # two jobs of one second (a refresh right after a preparation): the later one
        (query_id,),
    ).fetchone()
    return dict(row) if row else None


#: The ids of the queries whose draft is being written inside a request right now (the draft button: no job row exists for it).
#: This server process only; a query in it is never shown as waiting for a person.
_DRAFTING_NOW: dict[str, int] = {}
_DRAFTING_LOCK = threading.Lock()


@contextlib.contextmanager
def drafting_now(query_id: str):
    with _DRAFTING_LOCK:
        _DRAFTING_NOW[query_id] = _DRAFTING_NOW.get(query_id, 0) + 1
    try:
        yield
    finally:
        with _DRAFTING_LOCK:
            left = _DRAFTING_NOW.get(query_id, 1) - 1
            if left > 0:
                _DRAFTING_NOW[query_id] = left
            else:
                _DRAFTING_NOW.pop(query_id, None)


def is_drafting(query_id: str) -> bool:
    """True while a person's request is writing a reply for this query (`drafting_now`): the background draft leaves it alone."""
    with _DRAFTING_LOCK:
        return _DRAFTING_NOW.get(query_id, 0) > 0


def under_way(conn, ids: list[str]) -> set[str]:
    """The ids whose preparation or reply is queued or running now. Reads only: a GET never creates the table."""
    marks = ",".join("?" * len(ids))
    has_jobs = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
    ).fetchone()
    busy = {
        r[0] for r in conn.execute(f"SELECT DISTINCT query_id FROM {TABLE} WHERE state IN ('queued','running') AND query_id IN ({marks})", ids)
    } if has_jobs else set()  # fmt: skip
    with _DRAFTING_LOCK:
        busy |= set(_DRAFTING_NOW)
    return busy


def waiting_on_person(conn, rows) -> set[str]:
    """The ids, among `rows` (query rows as dicts), of the queries that WAIT FOR A PERSON although their stored status still says
    `drafting`: no job of theirs is queued or running, and the system has done its part (a draft is held, or it noted why it wrote
    none, or the query is marked as needing a person). Worked out at read time for the screen's words only: the stored status is
    never changed. Reads only: a GET never creates the table."""
    ids = [r["id"] for r in rows if r.get("status") == "drafting"]
    if not ids:
        return set()
    busy = under_way(conn, ids)
    marks = ",".join("?" * len(ids))
    drafted = {
        r[0]
        for r in conn.execute(
            f"SELECT DISTINCT query_id FROM query_drafts WHERE query_id IN ({marks})",
            ids,
        )
    }
    return {
        r["id"]
        for r in rows
        if r["id"] in set(ids) - busy
        and (r["id"] in drafted or r.get("draft_note") or r.get("needs_person"))
    }


def _set(job_id: str, **fields) -> None:
    sets = ",".join(f"{k}=?" for k in fields) + ",updated_at=?"
    with connect() as conn:
        conn.execute(
            f"UPDATE {TABLE} SET {sets} WHERE id=?",
            (*fields.values(), technical_queries.now(), job_id),
        )


def _review_running() -> bool:
    try:
        from . import ingest

        return bool(ingest.get_worker().in_review())
    except Exception as exc:  # noqa: BLE001 - when the worker cannot be asked, go ahead; logged, never a stopped job
        log.debug("technical query job: review state not read (%s)", type(exc).__name__)
        return False


#: How long a preparation waits for its query's papers to be read, and what it says meanwhile.
READING_WAIT = 30 * 60
READING_WORDS = "waiting for the query's attachments to be read"


def _attachments_reading(query_id: str) -> bool:
    """True while a paper this query took in (not a signature picture) is still being read by the ingest worker."""
    from . import states

    # STOPPED is a finished state: a stopped paper settles at once, and the draft's material says "this attachment was stopped before it was
    # fully read" (`technical_query_material`, #2052). PARTIALLY_SEARCHABLE is not: a scan is recognised in it, and the preparation takes no
    # paper from it (audit of 28 Dec 2026: the form's question stayed empty and nothing prepared the query again)
    settled = sorted(states.TERMINAL_STATES)
    with connect() as conn:
        return (
            conn.execute(
                "SELECT 1 FROM query_attachments a JOIN query_messages m ON m.id=a.message_id JOIN documents d ON d.id=a.document_id "
                f"WHERE m.query_id=? AND (d.status NOT IN ({','.join('?' * len(settled))})"
                # WP008: a bundle already split is read through its parts: still reading while one of them is
                " OR EXISTS (SELECT 1 FROM merged_pdf_parts p JOIN documents c ON c.id = p.child_id"
                f" WHERE p.parent_id = d.id AND c.status NOT IN ({','.join('?' * len(settled))}))) LIMIT 1",
                (query_id, *settled, *settled),
            ).fetchone()
            is not None
        )


def papers_read_later() -> list[str]:
    """The queries prepared again because a paper of theirs was read, or linked, after their last preparation began (audit of 28 Dec 2026: a
    restart in the middle of an import, or a reading longer than READING_WAIT, left the reply without the form). Only a preparation that keeps what
    was read then (`read`) is looked at, so no older query is prepared again. Where a person has worked on it nothing is started: the page says it."""
    from . import access, technical_query_follow_up

    again = []
    with connect() as conn:
        rows = conn.execute(
            f"SELECT j.id, j.query_id, j.caller_json, q.status, EXISTS (SELECT 1 FROM query_drafts d WHERE d.query_id=q.id) AS replied FROM {TABLE} j "
            "JOIN technical_queries q ON q.id=j.query_id WHERE j.state IN ('done','failed') AND json_extract(j.caller_json,'$.read') IS NOT NULL "
            f"AND NOT EXISTS (SELECT 1 FROM {TABLE} n WHERE n.query_id=j.query_id AND (n.created_at>j.created_at OR (n.created_at=j.created_at AND n.rowid>j.rowid)))"
        ).fetchall()
        for row in rows:
            caller = json.loads(row["caller_json"])
            read = technical_query_follow_up.papers_read(conn, row["query_id"])
            if read - set(caller["read"]) and not _attachments_reading(row["query_id"]):
                again.append((row, caller, read))
    for row, caller, read in again:
        query_id = row["query_id"]
        with connect() as conn:
            technical_queries._event(conn, query_id, technical_query_follow_up.PAPER_EVENT, None, "a paper was read after the preparation had begun")
            conn.execute(f"UPDATE {TABLE} SET caller_json=? WHERE id=?", (json.dumps({**caller, "read": sorted(read)}), row["id"]))  # told once
        if row["status"] not in PREPARABLE if not row["replied"] else not technical_query_follow_up.to_write(query_id):
            continue
        allowed, viewer = access.scope_for_user(caller["user_id"]).readable_with_attachments, caller.get("rulings_viewer")
        if viewer:  # written for another person: only from what that person may read too, as the first time (`technical_query_redraft.caller_for`)
            allowed = allowed & access.scope_for_user(viewer.get("user_id")).readable_with_attachments
        enqueue(query_id, allowed, caller["user_id"], caller["is_admin"], caller["unrestricted"], start_thread=False, follow_up=True,
                automatic=bool(caller.get("auto")), no_local_draft=bool(caller.get("no_local_draft")), rulings_viewer=viewer)  # fmt: skip
    return [row["query_id"] for row, _caller, _read in again]


def run_job(job_id: str, *, wait_for_review: bool = True) -> None:
    """Do one job to its end (state done or failed). Used by the thread and by tests."""
    with connect() as conn:
        create_table(conn)
        row = conn.execute(
            f"SELECT query_id FROM {TABLE} WHERE id=?", (job_id,)
        ).fetchone()
    if row is None:
        return
    while wait_for_review and _review_running() and not _stop.is_set():
        _set(job_id, state="queued", label=WAITING_WORDS)
        _stop.wait(5)
    _set(job_id, state="running", label="starting", started_at=technical_queries.now())
    with connect() as conn:  # read once it runs: until then a new e-mail may have changed what it is asked for (`enqueue`)
        caller = json.loads(conn.execute(f"SELECT caller_json FROM {TABLE} WHERE id=?", (job_id,)).fetchone()[0])
        from . import technical_query_follow_up

        caller["read"] = sorted(technical_query_follow_up.papers_read(conn, row["query_id"]))  # what is read later is seen by it (`papers_read_later`)
        conn.execute(f"UPDATE {TABLE} SET caller_json=? WHERE id=?", (json.dumps(caller), job_id))

    def progress(done: int, total: int, label: str) -> None:
        _set(job_id, progress_done=done, progress_total=total, label=label)

    automatic = technical_queries.AUTOMATIC.set(
        f"automatic preparation (admin scope of {caller['user_id']})" if caller.get("auto") else None
    )
    try:
        if not _prepare_and_draft(job_id, row["query_id"], caller, progress):
            return
    finally:
        technical_queries.AUTOMATIC.reset(automatic)
    # then, on their own background line, the attachments' pictures read once by the connected Claude app for its replies (owner,
    # 1 Dec 2026, package 007): the query is ready meanwhile and the next preparation never waits for them
    from . import technical_query_pictures

    technical_query_pictures.enqueue(row["query_id"], frozenset(caller["allowed"]), caller["user_id"], stop=_stop.is_set)


def _prepare_and_draft(job_id: str, query_id: str, caller: dict, progress) -> bool:
    """The job's two steps; False when the preparation failed (the job says why)."""
    row = {"query_id": query_id}
    if caller.get("follow_up"):
        from . import technical_query_follow_up

        if not technical_query_follow_up.take_up(query_id):  # a person has taken the query up since the e-mail came
            _set(job_id, state="done", label="done")
            return False
    from . import technical_query_app_draft, technical_query_auto

    begun = []

    def write_now() -> None:  # the reply opens the papers itself: two minutes of search were waited for and not read (27 Dec 2026)
        begun.append(technical_query_app_draft.after_preparation(query_id, caller))

    early = {"on_question": write_now} if not caller.get("no_local_draft") and technical_query_app_draft.need_not_wait(query_id) else {}
    try:
        with technical_queries.rulings_as(caller.get("rulings_viewer")):
            technical_queries.prepare_evidence(
                row["query_id"],
                frozenset(caller["allowed"]),
                caller["user_id"],
                caller["is_admin"],
                caller["unrestricted"],
                caller["user_id"],
                progress=progress,
                **early,
            )
    except (
        ValueError
    ) as exc:  # a plain reason the engineer can act on (state, no question)
        _set(job_id, state="failed", error=str(exc), label="stopped")
        return False
    except Exception as exc:  # noqa: BLE001 - logged by type; the job says it failed, never a hung "running"
        log.warning("technical query job: failed (%s)", type(exc).__name__)
        _set(
            job_id,
            state="failed",
            error="the evidence could not be prepared; try again",
            label="stopped",
        )
        return False
    # the proposed reply follows at once, written by the LOCAL model, so the query opens ready (owner, 26 Nov 2026 21:36); a draft that
    # cannot be written leaves its reason on the query and the job still ends done (the evidence is there)
    _set(job_id, label=DRAFTING_LABEL)
    # CLAUDE ONLY (owner, 16 Dec 2026): while the Claude app lane is on, a NEW query's first reply waits on the app's own line, one at a
    # time, and is written when the app can take it; an existing one is never re-drafted in bulk (technical_query_app_draft). The local
    # AI below writes only with that lane switched off (the way back).
    if any(begun) or technical_query_app_draft.after_preparation(row["query_id"], caller):
        _set(job_id, state="done", label="done")
        if any(begun):
            technical_query_app_draft.again_for_new_words(query_id, caller)  # corrected after the reply was saved, while the search still ran
        return True
    if caller.get("no_local_draft"):  # the lane was switched off meanwhile: a redraft never falls back to the AI on this computer
        _set(job_id, state="done", label="done")
        return True
    try:
        technical_query_auto.write_draft(row["query_id"], frozenset(caller["allowed"]), caller["user_id"], caller["is_admin"],
                                         caller["unrestricted"])  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - logged by type; the evidence stays, the draft can be generated by hand
        log.warning("technical query job: draft not written (%s)", type(exc).__name__)
    _set(job_id, state="done", label="done")
    return True


def next_ready(conn, taken: Collection[str] = ()) -> str | None:
    """The next queued job, one of a query that came in the last day before any older one, else in the order they were asked for: one whose query's papers are read, or which has waited READING_WAIT for them; a job still waiting for its papers
    is passed over (it says so) and taken again on a later turn, so it never holds back the queries behind it (recheck of update 12, R5)."""
    from datetime import UTC, datetime, timedelta

    create_table(conn)
    cutoff, today = ((datetime.now(UTC) - ago).strftime("%Y-%m-%dT%H:%M:%S") for ago in (timedelta(seconds=READING_WAIT), timedelta(days=1)))
    for row in conn.execute(
        f"SELECT j.id, j.query_id, j.created_at FROM {TABLE} j LEFT JOIN technical_queries q ON q.id = j.query_id WHERE j.state='queued' "
        f"AND NOT EXISTS (SELECT 1 FROM {TABLE} r WHERE r.query_id=j.query_id AND r.state='running') "
        "ORDER BY COALESCE(q.received_at, '') > ? DESC, j.created_at", (today,)  # fmt: skip
    ).fetchall():
        if row["id"] in taken:  # a line of this server has it already, also while it waits for a review to end
            continue
        if (row["created_at"] or "") <= cutoff or not _attachments_reading(
            row["query_id"]
        ):
            return row["id"]
        _set(row["id"], label=READING_WORDS)
    return None


#: Preparations side by side while the connected Claude app reads the questions (twenty e-mails came at once and the last waited 13 minutes for
#: its turn, 23 Dec 2026). The AI on this computer runs one job at a time.
AT_ONCE = 3


def _width() -> int:
    from . import claude_only, technical_query_app_draft

    return AT_ONCE if technical_query_app_draft.claude_only() and claude_only.on() else 1


def _one(job_id: str, taken: set[str]) -> None:
    try:
        run_job(job_id)
    except Exception as exc:  # noqa: BLE001 - logged by its class; the job says it failed and the line goes on
        log.warning("technical query job: stopped by an error (%s)", type(exc).__name__)
        with contextlib.suppress(Exception):
            _set(job_id, state="failed", error="the evidence could not be prepared; try again", label="stopped")
    finally:
        with _lock:
            taken.discard(job_id)
        _wake.set()


def _loop() -> None:
    from . import technical_query_bundle, technical_query_files, technical_query_zip

    try:
        technical_query_zip.open_stored(_stop.is_set)  # once per stored zip: the forms inside are read, nobody sends the e-mail twice
        technical_query_files.split_stored(_stop.is_set)  # once per stored e-mail: one with a file per form gives each its own query
        technical_query_bundle.split_stored(_stop.is_set)  # once per stored attachment: a file of many forms gives each its own query
    except Exception as exc:  # noqa: BLE001 - logged by its class; the preparations below go on
        log.warning("technical query: stored files were not checked for several forms (%s)", type(exc).__name__)
    taken = _taken
    while not _stop.is_set():
        with _lock:
            full, busy = len(taken) >= _width(), frozenset(taken)
        if full:
            _wake.wait(15)
            _wake.clear()
            continue
        try:
            technical_query_files.check_stored(_stop.is_set)  # a paper from the library comes without the upload's safety check
        except Exception as exc:  # noqa: BLE001 - logged by its class; an unchecked paper stays closed, the preparations go on
            log.warning("technical query: stored files were not safety checked (%s)", type(exc).__name__)
        try:
            papers_read_later()
        except Exception as exc:  # noqa: BLE001 - logged by its class; the preparations go on
            log.warning("technical query: papers read later were not looked for (%s)", type(exc).__name__)
        with connect() as conn:
            nxt = next_ready(conn, busy)
        if nxt is None:
            _wake.wait(
                15
            )  # nothing ready: a new job or a paper read in a moment wakes the turn again
            _wake.clear()
            continue
        with _lock:
            taken.add(nxt)
        try:
            threading.Thread(target=_one, args=(nxt, taken), daemon=True, name="technical-query-prepare").start()
        except RuntimeError as exc:  # no thread to be had now: the job stays queued and is taken on a later turn
            log.warning("technical query job: no thread for it now (%s)", type(exc).__name__)
            with _lock:
                taken.discard(nxt)
            _stop.wait(15)


def start() -> None:
    """Start the line that hands the jobs out (idempotent). Only while the feature is switched on."""
    global _thread
    if not technical_queries.enabled():
        return
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(
            target=_loop, daemon=True, name="technical-query-evidence"
        )
        _thread.start()


def stop() -> None:
    global _thread
    _stop.set()
    _wake.set()
    with _lock:
        thread, _thread = _thread, None
    if thread is not None:
        thread.join(timeout=2)


def recover_interrupted() -> int:
    """At server start: a job left `running` by a stopped server is marked failed (and said so); queued jobs are picked up again."""
    with connect() as conn:
        create_table(conn)
        for row in conn.execute(f"SELECT id, caller_json FROM {TABLE} WHERE state='running'").fetchall():
            caller = json.loads(row["caller_json"])
            if caller.get("follow_up"):  # done once more, else an earlier preparation would hide that the new e-mail is not taken in
                if not caller.get("follow_up_again"):
                    conn.execute(f"UPDATE {TABLE} SET state='queued',label='queued',caller_json=? WHERE id=?", (json.dumps({**caller, "follow_up_again": True}), row["id"]))
        changed = conn.execute(
            f"UPDATE {TABLE} SET state='failed',error=?,label='stopped',updated_at=? WHERE state='running'",
            (INTERRUPTED_WORDS, technical_queries.now()),
        ).rowcount
    from . import (
        technical_query_app_draft,  # a reply left waiting for the Claude app is queued for it again
    )

    technical_query_app_draft.recover()
    from . import technical_query_redraft

    technical_query_redraft.left_drafting()
    return int(changed or 0)


#: The states a query can be prepared in (as `technical_queries.prepare_evidence` accepts).
PREPARABLE = ("received", "triage", "drafting", "changes_requested")


def unprepared(conn) -> list[str]:
    """The queries in a state that can be prepared with no preparation queued, running or done (a failed one counts as unprepared); a
    preparation done under older question rules counts as not done when no engineer has confirmed the question (re-proposed)."""
    create_table(conn)
    out = [
        r[0]
        for r in conn.execute(
            f"SELECT q.id FROM technical_queries q WHERE q.status IN ({','.join('?' * len(PREPARABLE))}) AND NOT EXISTS "
            f"(SELECT 1 FROM {TABLE} j WHERE j.query_id=q.id AND (j.state IN ('queued','running') OR (j.state='done' AND "
            "(COALESCE(j.question_rules,1) >= ? OR COALESCE(q.confirmed_question,'') != '')))) ORDER BY q.received_at",
            (*PREPARABLE, QUESTION_RULES),
        )
    ]
    # AWAITING REVIEW on a MODEL's reply prepared under older question rules (lead-5, 27 Nov 2026: rules 5 must reach the 34 live
    # queries, and 20 of them await review): proposed again too, with the draft redo's guards - no engineer decision, no confirmed
    # question, the latest draft written by a model (never an engineer's own typed reply). The start-up backlog sends it back to drafting.
    from . import technical_query_app_draft

    if technical_query_app_draft.claude_only():
        # a reply that waits for its engineer keeps its state at a start: the question and its sources are renewed when a new reply is asked for
        # (`technical_query_app_draft._search_again`; 23 Dec 2026: an install put a finished reply back to drafting)
        return [qid for qid in out if not _only_rules_4(conn, qid) or question_would_change(conn, qid)]
    seen = set(out)
    try:
        awaiting = conn.execute(
            f"SELECT q.id FROM technical_queries q WHERE q.status='awaiting_review' AND COALESCE(q.confirmed_question,'')='' "
            "AND NOT EXISTS (SELECT 1 FROM query_decisions x WHERE x.query_id=q.id) "
            "AND COALESCE((SELECT d.model FROM query_drafts d WHERE d.query_id=q.id ORDER BY d.version DESC LIMIT 1),'') != '' "
            f"AND NOT EXISTS (SELECT 1 FROM {TABLE} j WHERE j.query_id=q.id AND (j.state IN ('queued','running') OR (j.state='done' AND "
            "COALESCE(j.question_rules,1) >= ?))) "
            f"AND EXISTS (SELECT 1 FROM {TABLE} j WHERE j.query_id=q.id AND j.state='done') ORDER BY q.received_at",
            (QUESTION_RULES,),
        ).fetchall()
    except sqlite3.OperationalError:  # the drafts or decisions table not made yet (a fresh database): nothing awaits review
        awaiting = []
    for r in awaiting:
        if r[0] not in seen:
            out.append(r[0])
            seen.add(r[0])
    # RULES 5 CHANGES ONLY HOW THE STORED PROPOSALS ARE TIDIED (A's read of #2016, 27 Nov 2026: of the 34 live queries only 7 would show
    # another question; re-preparing the other 27 would throw away good replies for nothing). A query whose last preparation ran under
    # rules 4 is prepared again ONLY when tidying its stored proposals against their own page text, with no model call, changes the
    # question the page shows. Older rules, and a query never prepared or whose preparation failed, are prepared again as before.
    return [
        qid
        for qid in out
        if not _only_rules_4(conn, qid) or question_would_change(conn, qid)
    ]


def _only_rules_4(conn, query_id: str) -> bool:
    """The query's latest finished preparation ran under rules 4 (the rules just before today's)."""
    row = conn.execute(
        f"SELECT MAX(COALESCE(question_rules,1)) FROM {TABLE} WHERE query_id=? AND state='done'",
        (query_id,),
    ).fetchone()
    return bool(row) and row[0] == QUESTION_RULES - 1


def question_would_change(conn, query_id: str) -> bool:
    """Would today's rules show another proposed question? (`composed_question` against the stored one.) An engineer's own saved wording
    is what the page shows, so a query with one never changes; an unreadable stored proposal is prepared again, as before."""
    row = conn.execute("SELECT proposed_question, edited_question FROM technical_queries WHERE id=?", (query_id,)).fetchone()
    if row is None or (row[1] or "").strip():
        return False
    composed = composed_question(conn, query_id)
    return composed is None or composed != (row[0] or "")


def composed_question(conn, query_id: str) -> str | None:
    """The question today's rules make: the STORED proposals tidied again against their OWN stored page text
    (`technical_query_questions.tidy`, `technical_query_wording.settled`; no model call), composed as the page composes them
    (`technical_queries.propose_question`). None when what is stored cannot be read."""
    from . import technical_queries, technical_query_wording
    from . import technical_query_questions as tqq

    row = conn.execute(
        "SELECT extracted_question, attachment_context, proposed_question, proposed_questions, edited_question, title_short, subject, ref_key "
        "FROM technical_queries WHERE id=?",
        (query_id,),
    ).fetchone()
    if row is None:
        return None
    from . import technical_query_company_words as company

    try:
        context = json.loads(row[1] or "[]")
        proposals = json.loads(row[3] or "[]")
    except ValueError:
        return None
    raw = technical_query_wording.pages_of(context)[1]
    context = company.context(context, row[7])
    pages, files = technical_query_wording.pages_of(context)
    tidied: list[dict] = []
    seen: set[str] = set()
    proposals = [p for p in proposals if isinstance(p, dict)] if isinstance(proposals, list) else []
    asked = [str(p.get("question") or "") for p in proposals]
    for p in proposals:
        stored, page_text = str(p.get("question") or ""), pages.get((p.get("filename"), p.get("page")), "")
        in_file = files.get(p.get("filename"), "")
        printed = tqq._squash(in_file)
        if (asks := tqq._squash(stored)) in tqq._squash(raw.get(p.get("filename"), "")) and asks not in printed:
            continue  # an older reading took it from COMPANY's own words
        # a cut request is read whole again first; what then stands nowhere in its file is kept as it was stored, never dropped
        for item in tqq.tidy([technical_query_wording.whole(stored, in_file, asked)], page_text):
            if printed and tqq._squash(item["question"]) not in printed:
                item = {"question": stored}
            key = tqq._squash(item["question"])
            if key and key not in seen:
                seen.add(key)
                tidied.append({**p, **item})
    fallback = "" if tidied else tqq.form_question(context)
    return technical_queries.propose_question(
        company.mail(row[0]) or fallback, technical_query_wording.settled(tidied, context), tqq.topic(row[5] or row[6], context)
    )


def minutes_each(conn) -> int | None:
    """Whole minutes one preparation took, the median of the last 10 finished ones (from start to end, waiting not counted), or None."""
    create_table(conn)
    rows = conn.execute(
        f"SELECT (julianday(updated_at) - julianday(started_at)) * 1440 FROM {TABLE} "
        "WHERE state='done' AND started_at IS NOT NULL ORDER BY updated_at DESC LIMIT 10"
    ).fetchall()
    spans = sorted(r[0] for r in rows if r[0] is not None and r[0] >= 0)
    return max(1, round(spans[len(spans) // 2])) if spans else None


def all_plan(conn) -> dict:
    """What "Prepare evidence for all unprepared queries" would do, and how far a started round has got (counts only)."""
    create_table(conn)
    waiting = conn.execute(
        f"SELECT COUNT(*) FROM {TABLE} WHERE state IN ('queued','running')"
    ).fetchone()[0]
    from . import technical_query_auto

    return {
        "unprepared": len(technical_query_auto.backlog(conn)),
        "minutes_each": minutes_each(conn),
        "waiting_or_running": waiting,
    }


def queue_all(
    allowed_document_ids, user_id, is_admin: bool, unrestricted: bool
) -> dict:
    """Queue every unprepared query (one at a time, by the one evidence thread), with the pressing administrator's read scope."""
    from . import technical_query_auto, technical_query_word_import

    with connect() as conn:
        ids = technical_query_auto.backlog(
            conn
        )  # never prepared, prepared with no draft and no reason why, or an older system draft
        # EVERY queued query awaiting review goes back to drafting first, as the start-up backlog does (H's note on #2016: rules 5's
        # awaiting-review queries come from `unprepared`, not `stale_system_drafts`, and passed the same guards)
        for query_id in ids:  # back to drafting, so the job may prepare and draft again
            conn.execute(
                "UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'" + technical_query_word_import.KEPT,
                (query_id,),
            )
    for query_id in ids:
        enqueue(query_id, allowed_document_ids, user_id, is_admin, unrestricted)
    with connect() as conn:
        return {**all_plan(conn), "queued_now": len(ids)}


#: The history line of a query nobody owns that could not be prepared by itself (no administrator account to prepare it with).
AUTO_SKIP_EVENT = "auto_prepare_skipped"
NO_ADMIN_SKIP = (
    "Not prepared by itself: nobody owns this query and there is no administrator account to find its sources with. An administrator "
    "can press Find the sources for every query not prepared yet."
)


def admin_scope():
    """The read scope the "Find the sources for every query not prepared yet" button (`queue_all`) is pressed with: an active
    administrator's own scope from the grant tables (`access.scope_for_user`, what `access.current_scope` gives that administrator), never
    a wider one. The oldest active administrator, so every automatic preparation uses the same scope. None when there is none."""
    from . import access

    with connect() as conn:
        row = conn.execute(
            "SELECT u.id FROM users u JOIN user_roles ur ON ur.user_id=u.id JOIN roles r ON r.id=ur.role_id "
            "WHERE r.name=? AND r.kind='capability' AND u.is_active=1 ORDER BY u.created_at, u.id LIMIT 1",
            (access.ADMIN_CAPABILITY,),
        ).fetchone()
    if row is None:
        return None
    scope = access.scope_for_user(row[0])
    return scope if scope.is_admin and scope.user_id else None


def prepare_unowned(query_id: str) -> str:
    """A query nobody owns (one the library opened from an open form) is prepared by itself, as the admin button would prepare it: queued
    with `admin_scope()` on the one evidence thread. Never a query awaiting review, closed, or with an engineer's decision (an approved
    reply is never drafted again); a query with a queued or running job keeps that job. What is SHOWN later stays filtered by each
    viewer's own access (the query routes' `_safe_item`). Returns "queued", "has_job", "not_preparable" or "skipped" (no administrator:
    the query's history says so once, in plain words)."""
    with connect() as conn:
        create_table(conn)
        row = conn.execute(
            "SELECT status FROM technical_queries WHERE id=?", (query_id,)
        ).fetchone()
        if row is None or row["status"] not in PREPARABLE:
            return "not_preparable"
        if conn.execute(
            "SELECT 1 FROM query_decisions WHERE query_id=? LIMIT 1", (query_id,)
        ).fetchone():
            return "not_preparable"
        if conn.execute(
            f"SELECT 1 FROM {TABLE} WHERE query_id=? AND state IN ('queued','running') LIMIT 1",
            (query_id,),
        ).fetchone():
            return "has_job"
    scope = admin_scope()
    if scope is None:
        with connect() as conn:
            last = conn.execute(
                "SELECT event FROM query_events WHERE query_id=? ORDER BY id DESC LIMIT 1",
                (query_id,),
            ).fetchone()
            if last is None or last["event"] != AUTO_SKIP_EVENT:
                technical_queries._event(conn, query_id, AUTO_SKIP_EVENT, None, NO_ADMIN_SKIP)
        log.info("technical query: not prepared by itself (no administrator)")
        return "skipped"
    enqueue(
        query_id,
        scope.readable_with_attachments,
        scope.user_id,
        scope.is_admin,
        scope.unrestricted,
        start_thread=False,
        automatic=True,
    )
    return "queued"
