"""TECHNICAL-QUERY REPLIES ARE WRITTEN BY CLAUDE, THROUGH THE CONNECTED CLAUDE APP, ONLY (owner, 16 Dec 2026: "Claude-only reasoning is
now an explicit owner requirement across the entire application, not just TQ/CFC"; lead's decisions on #2294).

While the Claude app lane is switched on (`claude_host.lane_on`), a reply is written by the Claude app and by nothing else:
  * the FIRST reply of a NEW query (created within NEW_HOURS, never drafted) is queued here when its preparation ends, in the scope of
    the person the preparation was asked by (exactly as their "Write the reply" press: `api.technical_queries.generate_query_draft`,
    its consent record, send gate and checks). Never in bulk: an existing query is never handed to the app automatically
    (`NOT_AUTOMATIC`: the page offers "Write the reply");
  * a person's press while the app is away or answering a review step is queued here too, instead of being refused.
The line writes as many replies side by side as a redraft run does (`technical_query_redraft.at_once`: the app's sessions less one, kept
for a person), on its own threads (never the evidence thread: a look-through may take minutes), and only when the app is ready
(`claude_host.state`); one query is never written twice at once, and every request queues behind interactive work in the app's own queue. While a reply waits, the query
says so (`WAITING_NOTE`, its draft note; the page words it as "not connected" when the app is away). When the app is back, the waiting
replies are written by themselves. When the app answers but writes no reply (a refusal, no sources), the query says why
(`NOT_WRITTEN`) and the page offers "Write this reply with Claude" again. The AI on this computer never writes a reply on this path.
A server stop loses the line in memory: at the next start every query still waiting is queued again (`recover`), in the scope of the
oldest active administrator (`technical_query_jobs.admin_scope`), as a query nobody owns is prepared.
The way back: TECHNICAL_QUERY_MCP_ENABLED=false (or AIM_MCP_HOST_ENABLED=false): the lane is closed and the AI on this computer writes
as before (`technical_query_auto.write_draft`), its replies labelled as its own.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import sqlite3
import threading
from datetime import UTC, datetime, timedelta

from .db import connect
from .technical_query_files import ANSWERED_NOTE

log = logging.getLogger(__name__)

#: A query this young (from its creation) with no draft yet is NEW: its first reply is written by the app by itself.
NEW_HOURS = 24
#: How long the line waits before it looks at the app again while it is away or busy (seconds).
RETRY_SECONDS = 30
#: The query's draft note while its reply waits for the app (`technical_query_auto` reads it as "waiting_app").
from .technical_query_auto import _APP_WAITING as WAITING_NOTE  # noqa: E402 - one wording, shown by readiness as "waiting_app"

#: Said when the AI on this computer is asked while the Claude app lane is on.
CLAUDE_ONLY_WORDS = ("Replies are written by Claude, through the Claude app connected to this computer (owner's decision of 16 Dec "
                     "2026). Press Write the reply: when the app is not connected, the reply waits and is written when it reconnects.")  # fmt: skip
#: The line's own request when the app dropped or got busy since the line looked: the line waits and tries again.
APP_NOT_READY = "The Claude app is not ready now (not connected, or answering a review step); the reply waits for it."
#: The draft note of an existing query whose reply is not written by itself (never in bulk).
NOT_AUTOMATIC = "Not written by itself: only a new query's first reply is. Press Write the reply: the Claude app writes it"
#: The draft note when the app answered but wrote no reply; the reason follows.
NOT_WRITTEN = "The Claude app did not write the reply"
#: No reply by itself: the writer would have read COMPANY's own words (`technical_query_company_words`).
NOT_APART = f"{NOT_WRITTEN}: words in COMPANY's boxes of this form could not be told apart from the contractor's for certain; read the form first"

_lock = threading.Lock()
_wake = threading.Event()
_pending: dict[str, dict] = {}
#: The queries this line is writing now.
_writing: set[str] = set()
_threads: list[threading.Thread] = []
#: Set while this line itself asks the draft route (so a busy app never sends the request back onto the line it came from).
_ON_LINE: contextvars.ContextVar[bool] = contextvars.ContextVar("tq_app_draft_on_line", default=False)


def on_line() -> bool:
    return _ON_LINE.get()


def claude_only() -> bool:
    """True while replies are written by the Claude app only (the app lane is switched on)."""
    from . import claude_host

    return claude_host.lane_on(claude_host.TECHNICAL_QUERY)


def _new(query_id: str) -> bool:
    with connect() as conn:
        row = conn.execute("SELECT created_at FROM technical_queries WHERE id=?", (query_id,)).fetchone()
        drafted = conn.execute("SELECT 1 FROM query_drafts WHERE query_id=? LIMIT 1", (query_id,)).fetchone()
    if row is None or drafted is not None:
        return False
    try:
        created = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
    except ValueError:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    return datetime.now(UTC) - created <= timedelta(hours=NEW_HOURS)


def after_preparation(query_id: str, caller: dict) -> bool:
    """When a preparation ends: True when this module took the reply (Claude only); False when the lane is off (the AI on this computer
    writes it, the way back). A new query is queued; an existing one gets `NOT_AUTOMATIC` unless it already has a reply."""
    if not claude_only():
        return False
    from . import technical_query_company_words, technical_query_files

    # a form that already holds COMPANY's words gets our own reply too (owner, 24 Dec 2026): the writer never sees those words, the page shows them beside the
    # reply. Where they cannot be told from the contractor's for certain, no reply is written by itself: a form that reads as answered shows COMPANY's words
    if _new(query_id) and not technical_query_company_words.certain(query_id):
        _note(query_id, ANSWERED_NOTE if technical_query_files.given_answer(query_id) else NOT_APART)
        return True
    if caller.get("user_id") and _new(query_id):
        enqueue(query_id, caller)
        return True
    if caller.get("follow_up") and caller.get("user_id"):
        from . import technical_query_follow_up

        if technical_query_follow_up.to_write(query_id) and technical_query_company_words.certain(query_id):  # a new e-mail: the app's own reply is written again
            enqueue(query_id, caller)
            return True
    # stored on a drafted query too: the start-up backlog then counts it as tried and never searches it again at every start
    _note(query_id, NOT_AUTOMATIC)
    return True


def need_not_wait(query_id: str) -> bool:
    """A new query's reply that opens the papers itself starts as soon as the question is known. One to another project's contractor is written from the
    sources found, so where the number does not say who asks, it waits for the search."""
    from . import technical_query_direct, technical_query_direction

    if not (technical_query_direct.enabled() and _new(query_id)):
        return False
    with connect() as conn:
        row = conn.execute("SELECT * FROM technical_queries WHERE id=?", (query_id,)).fetchone()
    direction = technical_query_direction.by_code(dict(row)) if row else None
    return direction is not None and not technical_query_direction.is_interface(direction)


def caller_of(scope) -> dict:
    """The caller record of a person's press (the same shape the evidence job stores)."""
    return {"allowed": sorted(scope.allowed_document_ids), "user_id": scope.user_id, "is_admin": bool(getattr(scope, "is_admin", False)),
            "unrestricted": bool(scope.unrestricted)}  # fmt: skip


def _note(query_id: str, note: str | None) -> None:
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET draft_note=? WHERE id=?", (note, query_id))


def enqueue(query_id: str, caller: dict) -> None:
    """Put the query on the app's line and say so on the query (a newer request for the same query replaces a waiting one)."""
    _note(query_id, WAITING_NOTE)
    from .technical_query_redraft import (
        AT_ONCE,  # not the sessions of this moment: right after a start the app may still say one; `_take` asks
    )

    with _lock:
        if not (caller.get("follow_up") and str(query_id) in _pending):  # a person's waiting press reads the new e-mail too, with their own rights
            _pending[str(query_id)] = dict(caller)
        _threads[:] = [t for t in _threads if t.is_alive()]
        if len(_threads) < min(AT_ONCE, len(_pending) + len(_writing)):
            _threads.append(threading.Thread(target=_loop, name=f"tq-app-draft-{len(_threads) + 1}", daemon=True))
            _threads[-1].start()
    _wake.set()


def _at_once() -> int:
    from . import technical_query_redraft

    return technical_query_redraft.at_once()


def written(query_id: str) -> bool:
    """A reply was just saved for this query (by a press or by this line): it leaves the line and this module's notes are cleared.
    True when a note was cleared."""
    with _lock:
        if (_pending.get(str(query_id)) or {}).get("follow_up"):  # that reply was begun without the new e-mail: its turn decides (`write`)
            return False
        _pending.pop(str(query_id), None)
    with connect() as conn:
        changed = conn.execute(
            "UPDATE technical_queries SET draft_note=NULL WHERE id=? AND (draft_note=? OR draft_note=? OR draft_note=? OR draft_note LIKE ?)",
            (query_id, WAITING_NOTE, NOT_AUTOMATIC, ANSWERED_NOTE, NOT_WRITTEN + "%"),
        ).rowcount
    return bool(changed)


def waiting() -> list[str]:
    with _lock:
        return list(_pending)


def _scope(caller: dict):
    """The scope the person has NOW (their grants, read again), or the recorded one in development."""
    import dataclasses

    from . import access

    if caller.get("unrestricted"):
        return access.AccessScope(user_id=caller["user_id"], allowed_document_ids=frozenset(caller.get("allowed") or ()),
                                  unrestricted=True)  # fmt: skip
    scope = access.scope_for_user(caller["user_id"])
    within = caller.get("within")
    if within is None:
        return scope
    # NARROWED (rule 5: intersection only, never wider): the redraft writes in what both the pressing administrator and the query's
    # engineer may read, so the reply is never hidden from that engineer (review A of #2329)
    keep = frozenset(str(d) for d in within)
    return dataclasses.replace(scope, allowed_document_ids=scope.allowed_document_ids & keep,
                               query_attachment_ids=scope.query_attachment_ids & keep)  # fmt: skip


def _drafts(query_id: str) -> int:
    with connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM query_drafts WHERE query_id=?", (query_id,)).fetchone()[0])


#: Searches done again side by side: each uses this computer's own search models.
_SEARCHES = threading.BoundedSemaphore(2)


def _for_older_words(query_id: str) -> bool:
    """The latest reply is the app's own, waits for a decision, and answers another wording than the one the query has now: a person corrected or confirmed the
    question while it was being written (a reply begins before the search ends, so there is more time for that)."""
    from .technical_query_auto import working
    from .technical_query_word_import import is_import

    with connect() as conn:
        row = conn.execute("SELECT * FROM technical_queries WHERE id=?", (query_id,)).fetchone()
        last = conn.execute("SELECT * FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
    if row is None or last is None or not last["model"] or is_import(dict(last)) or row["status"] not in ("drafting", "awaiting_review"):
        return False
    now, wrote_for = working(dict(row))[0], (last["question"] or "").strip()
    return bool(now and wrote_for and now != wrote_for)


def again_for_new_words(query_id: str, caller: dict) -> bool:
    """The reply is written once more when it answers an older wording; True when it is on the line."""
    from . import technical_query_redraft

    if not _for_older_words(query_id):  # pressed again on the same words: the finished reply waits for its engineer
        technical_query_redraft.left_drafting(query_id)
        return False
    if not caller.get("user_id"):
        return False
    enqueue(query_id, {**{k: v for k, v in caller.items() if k != "follow_up"}, "reworded": True})
    return True


def _search_again(query_id: str, caller: dict) -> None:
    """The query's sources found again just before its reply is written, when they were found by an older search or in another library than today's
    (audit of 23 Dec 2026). The question stays as it is; when it fails, the reply is written from the sources found before."""
    from . import (
        technical_queries,
        technical_query_agent,
        technical_query_items,
        technical_query_jobs,
        technical_query_redraft,
        technical_query_word_import,
        technical_query_wording,
    )
    from .technical_query_auto import evidence_outdated

    before = None
    try:
        with connect() as conn:
            if (technical_query_jobs.latest(conn, query_id) or {}).get("state") == "running":
                return  # its own search is on the way (`need_not_wait`)
        if technical_query_agent.enabled():
            technical_query_wording.renew(query_id)  # the wording first: the search is for it
        with connect() as conn:
            row = conn.execute("SELECT status, evidence_question, evidence_search_version, evidence_library FROM technical_queries WHERE id=?", (query_id,)).fetchone()
            if row is None or not row["evidence_question"] or (not evidence_outdated(dict(row)) and row["evidence_library"] == technical_query_items.library_stamp(conn)):
                return
            if row["status"] not in (*technical_query_jobs.PREPARABLE, "awaiting_review"):
                return
            latest = conn.execute("SELECT id, model, prompt_version FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
            if row["status"] == "awaiting_review" and latest is not None and (not latest["model"] or technical_query_word_import.is_import(dict(latest))):
                return  # an engineer's own reply waits for approval: nothing of it is touched
            before = (row["status"], latest["id"] if latest else None)
        with _SEARCHES, technical_query_jobs.drafting_now(query_id), technical_queries.rulings_as(caller.get("rulings_viewer")):
            with connect() as conn:
                conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'" + technical_query_word_import.KEPT, (query_id,))
            scope = _scope(caller)
            technical_queries.prepare_evidence(query_id, frozenset(scope.allowed_document_ids), caller["user_id"], bool(getattr(scope, "is_admin", False)),
                                               bool(scope.unrestricted), caller["user_id"], keep_question=True)
    except Exception as exc:  # noqa: BLE001 - logged by type; the sources found before stand
        log.warning("technical query: its sources were not found again before the reply (%s)", type(exc).__name__)
    finally:  # the search changes no state: what a new reply reopens is decided where it is written
        if before is not None:
            technical_query_redraft._put_back(query_id, *before)


def write(query_id: str, caller: dict) -> str:
    """Write the query's reply with the app. Returns "claude" (a reply was written), "wait" (the app is away or busy: still queued),
    "skipped" (a person is writing it now) or "not_written" (the app answered without a reply; the query says why)."""
    from fastapi import HTTPException

    from . import claude_host, technical_query_jobs
    from .api import technical_queries as api

    if caller.get("reworded") and not _for_older_words(query_id):
        _note(query_id, None)
        return "skipped"
    if caller.get("follow_up"):
        from . import technical_query_follow_up

        if technical_query_jobs.is_drafting(query_id):  # the reply being written may not know the new e-mail: seen when it is saved
            return "wait"
        if not technical_query_follow_up.to_write(query_id):
            _note(query_id, None)
            return "skipped"
    if technical_query_jobs.is_drafting(query_id):  # a person's own press is writing it now: theirs stands
        _note(query_id, None)
        return "skipped"
    if not claude_only():  # switched off meanwhile (the way back): said, never left waiting
        _note(query_id, NOT_AUTOMATIC)
        return "not_written"
    if claude_host.state(claude_host.TECHNICAL_QUERY) != "ready":
        return "wait"
    before = _drafts(query_id)
    from . import technical_queries, technical_query_direct

    _search_again(query_id, caller)
    if technical_query_jobs.is_drafting(query_id):  # a person began to write it during the search
        _note(query_id, None)
        return "skipped"
    token = _ON_LINE.set(True)
    try:
        with technical_queries.rulings_as(caller.get("rulings_viewer")):  # a redraft: earlier rulings the engineer may see too
            api.generate_query_draft(query_id, _scope(caller), api.GenerateDraftIn(engine="claude", document_ids=[]))
    except HTTPException as exc:  # refused or not answered: the reason is said on the query (no document text in the log)
        log.info("technical query: the Claude app wrote no reply (%s)", exc.status_code)
        if claude_host.state(claude_host.TECHNICAL_QUERY) != "ready" or APP_NOT_READY in str(exc.detail):  # it went away: wait again
            return "wait"
        if technical_query_direct.BUSY in str(exc.detail):  # another press began meanwhile: its reply stands
            _note(query_id, None)
            return "skipped"
        detail = exc.detail if isinstance(exc.detail, str) else (exc.detail or {}).get("message") if isinstance(exc.detail, dict) else None
        _note(query_id, f"{NOT_WRITTEN}: {str(detail or 'no reason was given').rstrip('.')}")
        return "not_written"
    finally:
        _ON_LINE.reset(token)
    if _drafts(query_id) > before:
        _note(query_id, None)
        again_for_new_words(query_id, caller)
        return "claude"
    _note(query_id, f"{NOT_WRITTEN}: no reply came back")
    return "not_written"


def _take() -> tuple[str, dict] | None:
    """The next query of the line, marked as being written; None when nothing waits or as many are being written as the app takes now (its
    sessions can become fewer). A query being written is left on the line until that reply ends."""
    most = _at_once()
    with _lock:
        if len(_writing) >= most:
            return None
        item = next(((q, caller) for q, caller in _pending.items() if q not in _writing), None)
        if item is not None:
            del _pending[item[0]]
            _writing.add(item[0])
        return item


def _loop() -> None:
    while True:
        item = _take()
        if item is None:
            _wake.wait(RETRY_SECONDS)
            _wake.clear()
            continue
        outcome = None
        try:
            outcome = write(*item)
        except Exception as exc:  # noqa: BLE001 - logged by type; the line keeps going and the query says it was not written
            log.warning("technical query: the app draft line failed (%s)", type(exc).__name__)
            with contextlib.suppress(sqlite3.Error):
                _note(item[0], f"{NOT_WRITTEN}: it failed ({type(exc).__name__}); press Write this reply with Claude")
        finally:
            with _lock:
                _writing.discard(item[0])
                if outcome == "wait":  # back on the line, behind any newer request for the same query, and looked at again later
                    _pending.setdefault(item[0], item[1])
        if outcome == "wait":
            _wake.wait(RETRY_SECONDS)
            _wake.clear()


def recover() -> int:
    """At server start: every query still waiting for the app is queued again (module note). Returns how many."""
    from . import technical_query_jobs

    try:
        with connect() as conn:
            ids = [r[0] for r in conn.execute("SELECT id FROM technical_queries WHERE draft_note=?", (WAITING_NOTE,))]
    except sqlite3.OperationalError as exc:  # no technical-query table yet
        log.info("technical query: waiting app drafts not recovered (%s)", type(exc).__name__)
        return 0
    if not ids:
        return 0
    scope = technical_query_jobs.admin_scope()
    if scope is None or not claude_only():
        for query_id in ids:
            _note(query_id, NOT_AUTOMATIC)
        return 0
    caller = {"allowed": sorted(scope.readable_with_attachments), "user_id": scope.user_id, "is_admin": bool(scope.is_admin),
              "unrestricted": bool(scope.unrestricted)}  # fmt: skip
    for query_id in ids:
        enqueue(query_id, caller)
    return len(ids)
