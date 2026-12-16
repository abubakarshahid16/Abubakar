"""LIBRARY HEALTH: ready documents whose vectors dense search cannot use are re-queued for the app's own embed step, and the
classification gaps are counted for the Administration page (owner, 16 Dec 2026; read-only check of the live library the same day).

WHY. Dense search uses a vector only when its tag (`chunk_vectors.model`) is one of `embedder.searchable_tags()`. Vectors written by
an older build carry another tag (the model name with no input-format suffix), so dense search never finds their chunks. The repair
(`IngestionWorker.embed_pending`) existed, but its gate (`_needs_embedding`) runs only when the worker visits a document, and a READY
document is never visited again: such a document stayed keyword-only for ever.

WHAT THIS DOES. `stale_documents` finds every READY document with a retrievable chunk whose vector is missing or carries a tag dense
search does not accept. `queue_stale` writes ONE job row (stage `re_embed`) per such document that has no open one: idempotent, at
most `MAX_QUEUE` per call, counts logged. It runs at server start and from the Administration page. The ingestion worker takes ONE such
job at a time, in idle time only (`IngestionWorker._drain_re_embed`, after the upload queue and rule extraction), checks again that the
document is still READY and still stale, and runs the app's own `embed_pending` on it, which writes vectors in today's tag. The
document's status, chunks and text are never changed; nothing is deleted. A document that is gone (deleted meanwhile), not READY,
held by a live claim or asked to stop is left untouched and its job closed. A failure is retried, then poisoned (`job_queue.fail`).

CLASSIFICATION IS NOT ACCESS CONTROL (rule 5): the counts below are counts of the whole library for an administrator; they grant and
narrow nothing. Ids and counts only, never a title or document text.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid

from . import job_queue, states
from .db import connect
from .embedder import searchable_tags

log = logging.getLogger(__name__)

STAGE = "re_embed"
#: At most this many documents are queued by one call (the rest are queued by the next one).
MAX_QUEUE = 500
_OPEN = ("queued", "running", "retrying")


def _tags_sql() -> tuple[str, tuple[str, ...]]:
    tags = searchable_tags()
    return ",".join("?" * len(tags)), tags


def _stale_clause(alias: str = "d") -> tuple[str, tuple]:
    """A retrievable chunk of the document whose vector is missing or not in a searchable tag."""
    marks, tags = _tags_sql()
    return (
        f"EXISTS (SELECT 1 FROM chunks c LEFT JOIN chunk_vectors v ON v.chunk_id = c.id"
        f" WHERE c.document_id = {alias}.id AND c.retrievable = 1"
        f" AND (v.chunk_id IS NULL OR v.model IS NULL OR v.model NOT IN ({marks})))",
        tags,
    )


def _has_stop_column(conn) -> bool:
    return any(r[1] == "stop_requested_at" for r in conn.execute("PRAGMA table_info(documents)"))


def _eligible_clause(conn, alias: str = "d") -> tuple[str, tuple]:
    """READY, no stop asked, not held by a live claim (a worker processing it, or another step on it)."""
    stop = f" AND {alias}.stop_requested_at IS NULL" if _has_stop_column(conn) else ""
    return (
        f"{alias}.status = ?{stop}"
        f" AND ({alias}.claimed_by IS NULL OR {alias}.claimed_at IS NULL OR {alias}.claimed_at < ?)",
        (states.READY, job_queue.stale_cutoff()),
    )


def stale_documents(conn=None, limit: int | None = None) -> list[str]:
    """Ids of READY documents dense search cannot fully use, oldest first."""
    conn = conn or connect()
    ok, ok_args = _eligible_clause(conn)
    stale, stale_args = _stale_clause()
    sql = f"SELECT d.id FROM documents d WHERE {ok} AND {stale} ORDER BY d.uploaded_at, d.id"
    args: tuple = (*ok_args, *stale_args)
    if limit is not None:
        sql += " LIMIT ?"
        args = (*args, int(limit))
    return [r[0] for r in conn.execute(sql, args)]


def is_stale(conn, document_id: str) -> bool:
    ok, ok_args = _eligible_clause(conn)
    stale, stale_args = _stale_clause()
    return conn.execute(
        f"SELECT 1 FROM documents d WHERE d.id = ? AND {ok} AND {stale}", (document_id, *ok_args, *stale_args)
    ).fetchone() is not None


def queue_stale(*, actor_user_id: str | None = None, limit: int = MAX_QUEUE, why: str = "check") -> dict:
    """Queue one `re_embed` job per stale READY document that has none open. Counts only; never raises on an empty library."""
    conn = connect()
    found = stale_documents(conn, limit=limit)
    queued = already = 0
    now = job_queue.now_iso()
    for document_id in found:
        with job_queue.immediate(conn):
            open_job = conn.execute(
                f"SELECT id FROM jobs WHERE document_id = ? AND stage = ? AND state IN ({','.join('?' * len(_OPEN))})",
                (document_id, STAGE, *_OPEN),
            ).fetchone()
            if open_job is not None:
                already += 1
                continue
            if conn.execute("SELECT 1 FROM documents WHERE id = ?", (document_id,)).fetchone() is None:
                continue  # deleted meanwhile
            job_id = f"job_{uuid.uuid4().hex[:12]}"
            conn.execute(
                "INSERT INTO jobs (id, document_id, stage, state, started_at, updated_at, priority, created_by)"
                " VALUES (?, ?, ?, 'queued', ?, ?, ?, ?)",
                (job_id, document_id, STAGE, now, now, job_queue.PRIORITY_BACKFILL, actor_user_id),
            )
            job_queue.audit(conn, "job.queued", job_id, actor_user_id=actor_user_id, detail=f"stage={STAGE}")
            queued += 1
    out = {"stale_documents": len(found), "queued": queued, "already_queued": already}
    log.info("library health (%s): %d stale ready document(s), %d queued for re-embedding, %d already queued",
             why, out["stale_documents"], queued, already)
    return out


_CLAIMABLE = (
    "(state = 'queued' OR (state = 'retrying' AND next_attempt_at IS NOT NULL AND next_attempt_at <= :now)"
    " OR (state = 'running' AND (claimed_at IS NULL OR claimed_at < :stale)))"
)


def claim_next(worker_id: str) -> tuple[str, str] | None:
    """CLAIM the next re-embed job: (job id, document id), or None. One conditional UPDATE, so two workers never take one job."""
    conn = connect()
    params = {"me": worker_id, "now": job_queue.now_iso(), "stale": job_queue.stale_cutoff(), "stage": STAGE}
    with conn:
        row = conn.execute(
            f"""UPDATE jobs SET state = 'running', claimed_by = :me, claimed_at = :now, updated_at = :now
                WHERE id = (SELECT id FROM jobs WHERE stage = :stage AND {_CLAIMABLE}
                            ORDER BY priority DESC, started_at LIMIT 1)
                  AND {_CLAIMABLE}
                RETURNING id, document_id""",
            params,
        ).fetchone()
    return (row["id"], row["document_id"]) if row else None


def _close(conn, job_id: str, state: str, note: str | None = None) -> None:
    with conn:
        conn.execute(
            "UPDATE jobs SET state = ?, error_code = NULL, error_message = ?, updated_at = ?, next_attempt_at = NULL"
            " WHERE id = ?",
            (state, note, job_queue.now_iso(), job_id),
        )


def run_one(worker) -> dict | None:
    """ONE re-embed job on `worker` (an `IngestionWorker`): its own `embed_pending` and `_recount_embedded`. None when no job
    waits. The document is checked again first: gone, not READY, claimed or asked to stop = closed untouched (`skipped`)."""
    claimed = claim_next(worker.worker_id)
    if claimed is None:
        return None
    job_id, document_id = claimed
    conn = connect()
    if not is_stale(conn, document_id):
        _close(conn, job_id, job_queue.DONE, "nothing to re-embed now (already current, gone, not ready or in use)")
        log.info("library health: re-embed job %s closed untouched", job_id)
        return {"job_id": job_id, "document_id": document_id, "state": "skipped", "embedded": 0}
    try:
        embedded = worker.embed_pending(document_id)
        worker._recount_embedded(document_id)
    except Exception as exc:  # noqa: BLE001 - recorded on the job row (retried, then poisoned), never raised into the worker
        with conn:
            state = job_queue.fail(conn, job_id, code="re_embed_failed", message=type(exc).__name__)
        log.warning("library health: re-embed job %s failed (%s), now %s", job_id, type(exc).__name__, state)
        return {"job_id": job_id, "document_id": document_id, "state": state, "embedded": 0}
    if is_stale(conn, document_id) and getattr(worker, "_stop", None) is not None and worker._stop.is_set():
        # stopped part way: the job goes back to the queue and the next pass goes on where this one ended
        with conn:
            conn.execute("UPDATE jobs SET state = 'queued', claimed_by = NULL, claimed_at = NULL, updated_at = ? WHERE id = ?",
                         (job_queue.now_iso(), job_id))
        return {"job_id": job_id, "document_id": document_id, "state": "queued", "embedded": embedded}
    _close(conn, job_id, job_queue.DONE)
    log.info("library health: re-embed job %s done, %d vector(s) written", job_id, embedded)
    return {"job_id": job_id, "document_id": document_id, "state": job_queue.DONE, "embedded": embedded}


def queue_at_startup() -> dict | None:
    """The check at server start. Never raises: a failed check must not stop boot (it is logged)."""
    try:
        return queue_stale(why="server start")
    except Exception as exc:  # noqa: BLE001 - see docstring
        log.warning("library health: the check at server start failed (%s)", type(exc).__name__)
        return None


# ------------------------------------------------------------------ the Administration page's counts (whole library, ids never)


def counts(conn=None) -> dict:
    """Counts of the whole library: stale vectors, the re-embed queue, kinds and classification gaps. Every count says its boundary
    (`of_documents`: every document held). A table not yet created counts as nothing done (never as an error)."""
    conn = conn or connect()
    total = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    marks, tags = _tags_sql()
    stale_vectors = conn.execute(
        f"SELECT COUNT(*) FROM chunks c JOIN documents d ON d.id = c.document_id AND d.status = ?"
        f" LEFT JOIN chunk_vectors v ON v.chunk_id = c.id"
        f" WHERE c.retrievable = 1 AND (v.chunk_id IS NULL OR v.model IS NULL OR v.model NOT IN ({marks}))",
        (states.READY, *tags),
    ).fetchone()[0]
    stale_docs = len(stale_documents(conn))
    queue = {
        r[0]: r[1]
        for r in conn.execute("SELECT state, COUNT(*) FROM jobs WHERE stage = ? GROUP BY state", (STAGE,))
    }

    def one(sql: str, args: tuple = ()) -> int | None:
        try:
            return int(conn.execute(sql, args).fetchone()[0])
        except Exception as exc:  # noqa: BLE001 - a table an older database lacks: not counted, said as null
            log.debug("library health: a count was not read (%s)", type(exc).__name__)
            return None

    def empty(column: str) -> int | None:
        return one(
            "SELECT COUNT(*) FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"
            f" WHERE c.document_id IS NULL OR c.{column} IS NULL OR TRIM(c.{column}) = '' OR c.{column} = '[]'"
        )

    return {
        "of_documents": total,
        "stale_vector_documents": stale_docs,
        "stale_vectors": stale_vectors,
        "re_embed_queue": {"queued": queue.get("queued", 0) + queue.get("retrying", 0), "running": queue.get("running", 0),
                           "done": queue.get("done", 0), "poisoned": queue.get("poisoned", 0)},  # fmt: skip
        "kind_not_routed": one(
            "SELECT COUNT(*) FROM documents d WHERE NOT EXISTS (SELECT 1 FROM document_kinds k WHERE k.document_id = d.id)"
        ),
        "kind_needs_engineer": one(
            "SELECT COUNT(*) FROM documents d JOIN document_kinds k ON k.document_id = d.id WHERE k.state = 'needs_engineer'"
        ),
        "kind_suggested": one(
            "SELECT COUNT(*) FROM documents d JOIN document_kinds k ON k.document_id = d.id WHERE k.state = 'suggested'"
        ),
        "kind_confirmed": one(
            "SELECT COUNT(*) FROM documents d JOIN document_kinds k ON k.document_id = d.id WHERE k.state = 'confirmed'"
        ),
        "no_subjects": one(
            "SELECT COUNT(*) FROM documents d WHERE NOT EXISTS (SELECT 1 FROM document_subjects s WHERE s.document_id = d.id)"
        ),
        "no_equipment_type": empty("equipment_type"),
        "no_equipment_tags": empty("equipment_tags"),
        "no_discipline": empty("discipline"),
        "no_standard_family": empty("standard_family"),
    }


# ------------------------------------------------------------------ the page's answer: cached, counted in the background
#
# WHY (walk W1, 17 Dec 2026): `counts()` joins every chunk to its vector row, and the vector row holds the whole vector, so the
# count reads gigabytes on a real library and, while the start-up re-embed writes, waits behind it. The route answered after
# minutes. The route now answers at once from the last finished count; ONE background thread (its own connection) refreshes it.

#: A finished count is shown as it is for this long, and a new count (a failed one included) starts at most once per this long, however
#: often the page asks: the page's asking only READS the cache.
CACHE_SECONDS = 60.0
_cache: dict = {"value": None, "at": 0.0, "running": False, "started": None, "gen": 0, "failed": None}
_cache_lock = threading.Lock()


def _close_thread_connection() -> None:
    """The count runs on its own thread with its own connection: close it when the count ends (never leave it open)."""
    from . import db

    conn = getattr(db._local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        finally:
            db._local.conn = None


def _refresh(compute, gen: int) -> None:
    value, failure = None, None
    try:
        value = compute()
    except Exception as exc:  # noqa: BLE001 - kept as a type name only (never a message: it could carry text)
        failure = type(exc).__name__
        log.warning("library health: the background count failed (%s)", failure)
    finally:
        _close_thread_connection()
        with _cache_lock:
            if gen == _cache["gen"]:  # an action of the page (forget) meanwhile: this answer is out of date and is dropped
                if failure is None:
                    _cache["value"], _cache["at"], _cache["failed"] = value, time.monotonic(), None
                else:
                    _cache["failed"] = {"reason": failure, "at": time.monotonic(), "wall": time.time()}
            else:
                _cache["started"] = None  # dropped on purpose: the next ask may start the count that is wanted
            _cache["running"] = False


def cached(compute, *, now: float | None = None) -> tuple[dict | None, bool, dict | None]:
    """(the last finished count or None, whether a count is running, the last failure or None). Never waits for the count. It starts
    ONE background thread when there is no fresh count and the last start was at least CACHE_SECONDS ago."""
    now = time.monotonic() if now is None else now
    with _cache_lock:
        value, age = _cache["value"], now - _cache["at"]
        floor_passed = _cache["started"] is None or now - _cache["started"] >= CACHE_SECONDS
        start = not _cache["running"] and floor_passed and (value is None or age > CACHE_SECONDS)
        gen = _cache["gen"]
        if start:
            _cache["running"], _cache["started"] = True, now
        running, failed = _cache["running"], _cache["failed"]
    if start:
        threading.Thread(target=_refresh, args=(compute, gen), name="library-health-count", daemon=True).start()
    return value, running, failed


def forget() -> None:
    """After an action of the page: the shown count is out of date. A count in progress that started before this is dropped when it
    ends (its generation is old). The shown count stays until a new one is ready."""
    with _cache_lock:
        _cache["gen"] += 1
        _cache["at"] = 0.0
        _cache["failed"] = None
        if not _cache["running"]:
            _cache["started"] = None


def reset() -> None:
    """Forget everything (tests)."""
    with _cache_lock:
        _cache.update({"value": None, "at": 0.0, "started": None, "failed": None})
        _cache["gen"] += 1
