"""The whole-contract investigation (`chat_contracts`) runs as a BACKGROUND JOB, not inside the chat request (owner, 7 Dec 2026: "reuse the
existing background job infrastructure", "without freezing the application").

It follows the pattern of `technical_query_jobs` (one small table of its own, one job thread started with the app, a job found `running`
after a restart marked failed and said so): the chat turn only queues the job and returns at once with a placeholder answer that carries
the job's id; the screen polls the job (`GET /api/chat/contract-jobs/{id}`: "Contract documents: batch 3 of 16; documents investigated
18 of 91"), shows Stop, and reloads the conversation when the job ends. Closing or refreshing the page does not end the job; Stop does.
When the job ends, the placeholder turn is replaced in place by the finished answer (`chat.complete_background`), so a reopened chat
shows it.

  * ONE sweep at a time per person (a second request returns the running job's progress, never a second job). Only one job thread runs
    in the app, and `chat_agentic.SLOTS` still bounds the app's concurrent investigations.
  * the job runs with the documents the person could read when they asked (stored with the job); every stored answer is withheld later
    when a grant of a document it names is revoked (`chat.referenced_document_ids`).
  * the server stays responsive: the job's waits for the connected app are file waits in its own thread (`claude_host`); it holds no lock
    across a request; each batch is bounded (`chat_contracts.BATCH_MINUTES`), so is the whole run (`TOTAL_MINUTES`).
  * only the connected Claude app (USD 0); no document text is stored here (ids, counts and a progress label).
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid

from . import chat_agentic, chat_contracts
from .db import connect

log = logging.getLogger(__name__)

TABLE = "chat_contract_jobs"
ACTIVE = ("queued", "running")
INTERRUPTED_WORDS = "The server stopped while this investigation was running. Ask the question again to start it again."
STARTED_WORDS = ("I started investigating the whole contract collection in the background. You can close this page or go to another "
                 "one; the progress is shown here and the answer replaces this message when it is ready.")  # fmt: skip
ALREADY_WORDS = ("A contract investigation of yours is already running (progress below). One runs at a time: wait for it, or press Stop, "
                 "then ask again.")  # fmt: skip

#: False in tests, which run a job by hand (`run_job`) instead of on the thread.
AUTO_START = True

_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None
_lock = threading.Lock()
_CANCELS: dict[str, threading.Event] = {}


def create_table(conn) -> None:
    conn.execute(
        f"CREATE TABLE IF NOT EXISTS {TABLE} (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, owner_key TEXT NOT NULL, "
        "state TEXT NOT NULL, batch_i INTEGER NOT NULL DEFAULT 0, batch_n INTEGER NOT NULL DEFAULT 0, "
        "docs_done INTEGER NOT NULL DEFAULT 0, docs_total INTEGER NOT NULL DEFAULT 0, label TEXT, error TEXT, question TEXT NOT NULL, "
        "allowed_json TEXT NOT NULL, cancel INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
        "started_at TEXT)"
    )


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _set(job_id: str, **fields) -> None:
    sets = ",".join(f"{k}=?" for k in fields) + ",updated_at=?"
    with connect() as conn:
        conn.execute(f"UPDATE {TABLE} SET {sets} WHERE id=?", (*fields.values(), _now(), job_id))


def _public(row) -> dict:
    return {"job_id": row["id"], "state": row["state"], "batch": row["batch_i"], "batches": row["batch_n"],
            "documents_investigated": row["docs_done"], "documents_total": row["docs_total"], "label": row["label"],
            "error": row["error"]}  # fmt: skip


DEV_OWNER = "unrestricted-dev"  # the owner key of the unauthenticated development mode (never an empty key)


def begin(conversation_id: str, question: str, allowed, owner: str | None) -> dict | None:
    """Queue the investigation and return the placeholder answer of this turn (a result `chat.ask` stores), or None to leave the question
    to the ordinary path (the switch is off, or the connected app is not ready)."""
    from . import chat_answers

    if not chat_contracts.enabled() or not chat_agentic.enabled():
        return None
    key = owner or ""
    if not key:
        return None  # a job always belongs to the person who asked: no asker, no job (the ordinary path answers)
    with connect() as conn:
        create_table(conn)
        active = conn.execute(f"SELECT * FROM {TABLE} WHERE owner_key=? AND state IN ('queued','running') ORDER BY created_at LIMIT 1",
                              (key,)).fetchone()  # fmt: skip
        if active is not None:
            job = {"job_id": active["id"], "state": "already"}
            words = ALREADY_WORDS
        else:
            job_id, at = str(uuid.uuid4()), _now()
            conn.execute(f"INSERT INTO {TABLE}(id,conversation_id,owner_key,state,label,question,allowed_json,created_at,updated_at) "
                         "VALUES (?,?,?,'queued','queued',?,?,?,?)",
                         (job_id, conversation_id, key, question, json.dumps(sorted(allowed)), at, at))  # fmt: skip
            job = {"job_id": job_id, "state": "running"}
            words = STARTED_WORDS
    if active is None:
        _wake.set()
        if AUTO_START:
            start()
    return {**chat_answers._base(question, "contract_sweep"), "answer_type": "guidance", "answer": words, "reason": None,
            "examples": [], "seconds": 0.0, "contract_job": job}  # fmt: skip


def status(job_id: str, *, owner: str | None, unrestricted: bool = False) -> dict | None:
    """The job's progress, or None when it does not exist or is someone else's (the same answer: an id cannot be probed)."""
    with connect() as conn:
        create_table(conn)
        row = conn.execute(f"SELECT * FROM {TABLE} WHERE id=?", (job_id,)).fetchone()
    if row is None or (not unrestricted and row["owner_key"] != (owner or "")):
        return None
    return _public(row)


def cancel(job_id: str, *, owner: str | None, unrestricted: bool = False) -> bool:
    """Stop the job: the batch running ends at its next request, what was done is kept and said. False: not found or not yours."""
    if status(job_id, owner=owner, unrestricted=unrestricted) is None:
        return False
    with connect() as conn:
        conn.execute(f"UPDATE {TABLE} SET cancel=1, label=CASE WHEN state IN ('queued','running') THEN 'stopping' ELSE label END, "
                     "updated_at=? WHERE id=?", (_now(), job_id))  # fmt: skip
    with _lock:
        event = _CANCELS.get(job_id)
    if event is not None:
        event.set()
    _wake.set()
    return True


def run_job(job_id: str, *, provider=None) -> None:
    """Run one queued job to its end (the job thread's work; a test calls it directly)."""
    from . import chat

    with connect() as conn:
        create_table(conn)
        row = conn.execute(f"SELECT * FROM {TABLE} WHERE id=? AND state='queued'", (job_id,)).fetchone()
        if row is None:
            return
        conn.execute(f"UPDATE {TABLE} SET state='running', started_at=?, updated_at=?, label='starting' WHERE id=?", (_now(), _now(), job_id))
    stored = frozenset(json.loads(row["allowed_json"]))

    def allowed_now() -> frozenset[str]:
        """What the asker may read NOW (stored list narrowed by their current grants), asked before every batch and at job start."""
        from . import access
        from .config import settings

        if row["owner_key"] == DEV_OWNER:  # the development key counts only while sign-in is really off (checked now, every time)
            return stored if settings.auth_mode == access.AUTH_DISABLED else frozenset()

        return stored & access.scope_for_user(row["owner_key"]).allowed_document_ids

    cancel_event = threading.Event()
    if row["cancel"]:
        cancel_event.set()
    with _lock:
        _CANCELS[job_id] = cancel_event
    told: list[str] = []

    def progress(batch: int, batches: int, done: int, total: int, label: str) -> None:
        if not _conversation_exists(row["conversation_id"]):
            cancel_event.set()  # the chat was deleted: no batch is started for nobody
        _set(job_id, batch_i=batch, batch_n=batches, docs_done=done, docs_total=total, label=label)

    result, error = None, None
    try:
        result = chat_contracts.answer(row["question"], allowed_document_ids=allowed_now(), key=job_id,
                                       provider=provider, allowed_now=allowed_now, cancel=cancel_event, on_fallback=lambda words, _skip: told.append(words),
                                       progress=progress)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - a fault ends this job only, said in the chat, never a hung card
        log.info("contract investigation job failed (%s)", type(exc).__name__)
        error = "The investigation failed before it could finish."
    finally:
        with _lock:
            _CANCELS.pop(job_id, None)
    stopped = cancel_event.is_set()
    try:
        if result is not None:
            stored_ok = chat.complete_background(row["conversation_id"], job_id, result, allowed=stored)
            if not stored_ok:  # the chat or its placeholder is gone: nothing was shown, so it is never marked done
                _set(job_id, state="cancelled", label="stopped", error="The chat was deleted before the answer could be stored.")
                return
            _set(job_id, state="cancelled" if stopped else "done", label="stopped" if stopped else "finished")
            return
        words = (error or (told[-1] if told else None)
                 or ("You stopped the investigation before any batch finished." if stopped else
                     "The investigation could not be done: there is no contract document you may read, or the Claude app did not answer."))
        chat.complete_background(row["conversation_id"], job_id, {"answer_type": "guidance", "answer": words, "reason": None, "examples": [],
                                                                  "retrieval_mode": "not_searched", "reranked": False, "timings": {},
                                                                  "passages": [], "candidates_considered": 0, "input_kind": "contract_sweep",
                                                                  "question": row["question"], "seconds": 0.0}, allowed=frozenset())  # fmt: skip
        _set(job_id, state="cancelled" if stopped else "failed", label="stopped" if stopped else "failed", error=None if stopped else words)
    except Exception as exc:  # noqa: BLE001 - the answer could not be stored: the job says so
        log.info("contract investigation job: answer not stored (%s)", type(exc).__name__)
        _set(job_id, state="failed", label="failed", error="The answer could not be stored.")


def _conversation_exists(conversation_id: str) -> bool:
    with connect() as conn:
        return conn.execute("SELECT 1 FROM conversations WHERE id=?", (conversation_id,)).fetchone() is not None


def _loop() -> None:
    while not _stop.is_set():
        with connect() as conn:
            create_table(conn)
            row = conn.execute(f"SELECT id FROM {TABLE} WHERE state='queued' ORDER BY created_at LIMIT 1").fetchone()
        if row is None:
            _wake.wait(15)
            _wake.clear()
            continue
        run_job(row["id"])


def start() -> None:
    """Start the one job thread (idempotent)."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        if _thread is not None:  # it ended by itself: the job it had in hand would stay "running" until the app is started again
            try:
                recover_interrupted()
            except Exception as exc:  # noqa: BLE001 - logged by its class; the line starts all the same
                log.warning("a job left running was not put back (%s)", type(exc).__name__)
        _stop.clear()
        _thread = threading.Thread(target=_loop, daemon=True, name="chat-contract-investigation")
        _thread.start()


def stop() -> None:
    global _thread
    _stop.set()
    _wake.set()
    with _lock:
        thread, _thread = _thread, None
        for event in _CANCELS.values():
            event.set()
    if thread is not None:
        thread.join(timeout=2)


def recover_interrupted() -> int:
    """At server start: a job left `running` by a stopped server is marked failed and its placeholder says so; queued ones run again."""
    from . import chat

    changed = 0
    with connect() as conn:
        create_table(conn)
        rows = conn.execute(f"SELECT id, conversation_id, question FROM {TABLE} WHERE state='running'").fetchall()
        for r in rows:
            conn.execute(f"UPDATE {TABLE} SET state='failed', error=?, label='stopped', updated_at=? WHERE id=?",
                         (INTERRUPTED_WORDS, _now(), r["id"]))  # fmt: skip
            changed += 1
    for r in rows:
        try:
            chat.complete_background(r["conversation_id"], r["id"], {"answer_type": "guidance", "answer": INTERRUPTED_WORDS, "reason": None,
                                                                     "examples": [], "retrieval_mode": "not_searched", "reranked": False,
                                                                     "timings": {}, "passages": [], "candidates_considered": 0,
                                                                     "input_kind": "contract_sweep", "question": r["question"],
                                                                     "seconds": 0.0}, allowed=frozenset())  # fmt: skip
        except Exception as exc:  # noqa: BLE001 - the job is already marked failed; the placeholder keeps its words
            log.info("contract investigation job: interrupted placeholder not updated (%s)", type(exc).__name__)
    return changed
