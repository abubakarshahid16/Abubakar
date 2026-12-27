"""Background ingestion worker.

There was never a worker. Upload wrote a job row with state='running' and
nothing ran, so uploaded documents sat at `queued` forever while the API
reported a job id that meant nothing. That is fixed here, and the API can now
tell the difference between "waiting its turn" and "stalled".

Ingestion order is deliberate: the keyword index is built BEFORE embedding, so
a document becomes answerable as soon as extraction and chunking finish.
Embedding then upgrades it from keyword-only to hybrid in the background, and
the document is not called `ready` until that completes.
"""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone

from . import acronyms as acronyms_mod
from . import claude_auto_approve
from . import doc_router, document_kind, errors, intake, job_queue, page_ledger, sheet_chunks, states, startup_repairs
from . import intake_blocks, merged_split, picture_stage, reading_control, table_parts
from .chunker import chunk_document
from . import reading_state, telemetry
from .config import settings
from .db import connect
from . import fts_index
from . import helper_process, vector_store
from . import ocr
from .extract import extract_document
from .embedder import Embedder, EmbedderConfig, embedding_tag, searchable_tags
from .worker_review import ReviewDrain

import logging

_log = logging.getLogger(__name__)

# A worker with no heartbeat for this long has died or hung.
STALL_AFTER_SECONDS = 120
# Work is waiting but nothing has completed for this long: the queue is stuck
# even though the worker is alive and looping.
NO_PROGRESS_SECONDS = 180

_worker: IngestionWorker | None = None
_worker_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def pending_documents_clause() -> tuple[str, tuple]:
    """What "a document still needing work" means, as a WHERE clause.

    One home for it: the worker's backlog and the admin queue counts
    (`metrics._queue`, #177) both read this rather than each keeping a copy.
    """
    terminal = sorted(states.TERMINAL_STATES)
    return (
        f"(status NOT IN ({','.join('?' * len(terminal))})"
        " OR (status = ? AND (embedded_count < chunk_count OR indexed_at IS NULL)))",
        (*terminal, states.PARTIALLY_SEARCHABLE),
    )


def _stuck_reason(conn, doc_id: str, row, status: str) -> str:
    """Say what actually stopped, not that a loop noticed.

    "state machine did not settle" names the mechanism that detected the
    problem and nothing about the problem, which is the same defect the status
    honesty audit catalogues: a message derived from something adjacent to the
    truth. The stage that is stuck, and what it was still waiting for, is what
    an operator needs.
    """
    detail = f"stalled in {status!r} with no further progress"
    try:
        pending = conn.execute(
            """SELECT COUNT(*) c FROM pages p
               LEFT JOIN page_ocr o ON o.document_id = p.document_id
                                   AND o.page_no = p.page_no
               WHERE p.document_id = ? AND p.needs_ocr = 1 AND o.page_no IS NULL""",
            (doc_id,),
        ).fetchone()["c"]
        if pending:
            detail = (f"recognition stalled in {status!r}: {pending} scanned "
                      f"page(s) still unread and no round is making progress")
        elif row["chunk_count"] and row["embedded_count"] < row["chunk_count"]:
            detail = (f"embedding stalled in {status!r}: "
                      f"{row['chunk_count'] - row['embedded_count']} of "
                      f"{row['chunk_count']} chunks still have no vector")
        elif not row["chunk_count_total"]:
            detail = (f"stalled in {status!r}: the document produced no chunks")
    except Exception as exc:  # noqa: BLE001 - a diagnostic must never mask the failure
        _log.warning("the stall diagnosis for %s could not be worked out (%s)",
                     doc_id, type(exc).__name__)
    return detail


def _tag_marks() -> str:
    """SQL placeholders for `searchable_tags()` - one per tag."""
    return ",".join("?" * len(searchable_tags()))


#: A retrievable chunk of document ? whose vector is missing or not in
#: today's tag (?). Read by `embed_pending` and by its gate `_needs_embedding`.
_NOT_CURRENT = ("c.document_id = ? AND c.retrievable = 1"
                " AND (v.chunk_id IS NULL OR v.model IS NOT ?)")


def _passage_text(embedder, row) -> str:
    """What one chunk is embedded from (context-v1): its heading chain and
    body; the section and body when the chain would push the input over the
    model's limit; the body alone when even that would. Never a cut body."""
    body = row["text"]
    chain = row["context"] if "context" in row.keys() else None
    if chain:
        text = embedder.passage_input(chain, body)
        if text != body:
            return text
    return embedder.passage_input(row["section"], body)


def _route_document_kind(doc_id: str, result: dict) -> None:
    """Suggest a document type once the text is chunked. A routing failure must
    never fail ingestion (the type is advice), but it is not silent: it is
    logged and recorded in the result, and the document stays unrouted."""
    try:
        routing = doc_router.route_document(doc_id)
        if routing is not None:
            result["route_kind"] = routing.state
    except Exception as exc:  # noqa: BLE001 - advice must not block ingestion
        _log.warning("document type routing failed for %s: %s", doc_id, type(exc).__name__)
        result["route_kind_error"] = type(exc).__name__


class IngestionWorker(ReviewDrain):
    """The worker: the UPLOAD lane (this class's own thread: documents one at a time, then rule extraction of new standards) and
    the REVIEW lane (`worker_review.ReviewDrain`, its own thread). One large local model at a time: `local_model_gate`."""

    def __init__(self, poll_seconds: float = 1.0) -> None:
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._review_thread: threading.Thread | None = None
        self.last_review_beat: float = time.time()
        self.current_document: str | None = None
        self.last_beat: float = time.time()
        # Last time a document actually reached a terminal state. Heartbeat
        # freshness only proves the loop is spinning, not that work is moving.
        self.last_progress: float = time.time()
        # Distinct documents that have reached a terminal state since this
        # worker started. Counting transitions instead inflated the number
        # every time a stage was re-run on an already-finished document.
        self._completed: set[str] = set()
        # Response-safe only: code, short message, document id, timestamp.
        # The full traceback goes to the local log, never to the API.
        self.last_error: dict | None = None
        # The name this worker claims documents under (#177). Random - never
        # the host name or pid - and never put in a response.
        self.worker_id = f"ingest-{uuid.uuid4().hex[:12]}"

    # ------------------------------------------------------------- lifecycle

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ingestion", daemon=True)
        self._thread.start()
        if not self.review_alive:
            self._review_thread = threading.Thread(target=self._review_run, name="review", daemon=True)
            self._review_thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        for thread in (self._thread, self._review_thread):
            if thread:
                thread.join(timeout=timeout)

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @property
    def documents_completed(self) -> int:
        """Distinct documents finished, not stage invocations."""
        return len(self._completed)

    def backlog(self) -> tuple[int, float | None]:
        """How much non-terminal work is waiting, and how old the oldest is."""
        clause, args = pending_documents_clause()
        row = connect().execute(
            f"SELECT COUNT(*) AS n, MIN(uploaded_at) AS oldest FROM documents"
            f" WHERE {clause}", args,
        ).fetchone()
        pending = row["n"] or 0
        if not pending or not row["oldest"]:
            return pending, None
        try:
            oldest = datetime.fromisoformat(row["oldest"].replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - oldest).total_seconds()
        except ValueError:
            return pending, None
        return pending, round(age, 1)

    def status(self) -> dict:
        """Health that reflects whether work is MOVING, not just whether the
        loop is spinning.

        An alive worker ignoring a full queue previously reported
        `stalled: false`. Heartbeat freshness proves only that the thread is
        running; it says nothing about progress. Stalled now means: there is
        work waiting AND nothing has completed for a while.
        """
        now = time.time()
        beat_age = now - self.last_beat
        progress_age = now - self.last_progress
        pending, oldest_age = self.backlog()
        if oldest_age is not None:  # a quiet evening is not a standstill: work that came in just now has waited only since then
            progress_age = min(progress_age, max(oldest_age, 0.0))

        from . import local_model_gate

        dead = not self.alive
        # The upload lane waits for the model only while the review lane holds it (`local_model_gate`): waiting, not hung.
        waits = local_model_gate.blocked(local_model_gate.UPLOAD)
        hung = beat_age > STALL_AFTER_SECONDS and not waits
        # A review that reports nothing past `REVIEW_SILENCE_SECONDS` is hung (the badge turns red), on its own lane.
        review_silent = self.review_silent_for()
        ignoring_work = pending > 0 and progress_age > NO_PROGRESS_SECONDS and not waits

        reasons = []
        if dead:
            reasons.append("worker_not_running")
        if self.alive and self._review_thread is not None and not self.review_alive:
            reasons.append("review_lane_not_running")  # the review thread was started and has died
        if hung:
            reasons.append(f"no_heartbeat_for_{beat_age:.0f}s")
        if review_silent is not None:
            reasons.append(f"no_heartbeat_for_{review_silent:.0f}s_in_review")
        if ignoring_work:
            reasons.append(f"{pending}_pending_but_no_progress_for_{progress_age:.0f}s")

        return {
            "alive": self.alive,
            "current_document": self.current_document,
            "reviewing": self.in_review(),
            # uploads that wait now because the review lane holds the local model (the Dashboard's "N uploads waiting")
            "uploads_waiting_for_review": pending if waits and self.in_review() else 0,
            "seconds_since_heartbeat": round(beat_age, 1),
            "seconds_since_progress": round(progress_age, 1),
            "documents_completed": len(self._completed),
            # WP008: a merged PDF's parts done of N, counts only
            "splitting": merged_split.progress(),
            "pending_count": pending,
            "oldest_pending_age_seconds": oldest_age,
            "stalled": dead or hung or ignoring_work or review_silent is not None or "review_lane_not_running" in reasons,
            "stalled_reasons": reasons,
            "last_error": self.last_error,
        }

    # ------------------------------------------------------------------ loop

    def _next_document(self) -> str | None:
        """Next document needing work.

        Includes any status this build does not recognise - a database written
        by an earlier build can hold a retired status like 'embedding', and a
        document must never be stranded because the state machine changed.
        """
        # Derived from states.py, never hand-maintained. A previous version
        # listed (ready, failed, partially_searchable) literally, so when
        # no_searchable_content was added later it was NOT excluded: the
        # worker re-selected such a document forever, held it as
        # current_document, and kept pending_count at 1 - which disabled the
        # stall detector built to catch exactly that.
        #
        # CLAIMED, NOT MERELY READ (#177). This was a plain SELECT, so two
        # worker instances on one database were both handed the same
        # document. Each candidate class below is now taken with ONE
        # conditional UPDATE that writes this worker's name onto the row only
        # if nobody live holds it, and RETURNING says whether this call won.
        # A claim this worker already holds is returned again (the loop polls
        # every pass); a claim not refreshed for `job_queue.
        # CLAIM_STALE_SECONDS` belongs to a dead worker and may be taken over
        # - which is how a restart mid-document resumes it exactly once.
        #
        # ORDER: priority first, then oldest (#177). An interactive upload
        # outranks a watched-folder backfill; see `upload.ingest`.
        settled = tuple(sorted(states.TERMINAL_STATES | {states.PARTIALLY_SEARCHABLE}))
        marks = {f"s{i}": s for i, s in enumerate(settled)}
        candidates = (
            (f"d.status NOT IN ({','.join(':' + k for k in marks)})", marks),
            # Answerable documents that are not finished: vectors still
            # outstanding, or never stamped terminal at all (a document with
            # zero retrievable chunks has nothing to embed but is finished).
            ("d.status = :partial AND (d.embedded_count < d.chunk_count"
             " OR d.indexed_at IS NULL)", {"partial": states.PARTIALLY_SEARCHABLE}),
            # A failed document whose retry is due (#177). Left `failed`
            # while it waits: that is what its last attempt did, and the job
            # row says `retrying` and when.
            ("d.status = :failed AND EXISTS (SELECT 1 FROM jobs j"
             " WHERE j.document_id = d.id AND j.stage IN ('extract', 'chunk')"
             " AND j.state = :retrying AND j.next_attempt_at <= :now)",
             {"failed": states.FAILED, "retrying": job_queue.RETRYING}),
            # WP008: a merged file whose offer to split a person accepted, whatever its state (a failed split
            # waits for its retry above; with the switch off nothing is taken)
            (
                # a STOPPED document is never split: a person stopped its reading (#2052 F2)
                "d.status != :failed AND d.status != :stopped AND :split_on = 1"
                " AND EXISTS (SELECT 1 FROM merged_pdf_plans m"
                " WHERE m.document_id = d.id AND m.outcome = 'merged' AND m.finished_at IS NULL"
                " AND m.error IS NULL AND m.accepted_at IS NOT NULL)",
                {
                    "failed": states.FAILED,
                    "stopped": states.STOPPED,
                    "split_on": int(settings.merged_pdf_split_enabled),
                },
            ),
        )
        for condition, extra in candidates:
            doc_id = self._claim(condition, extra)
            if doc_id is not None:
                return doc_id
        return None

    def _claim(self, condition: str, extra: dict) -> str | None:
        """Atomically claim the best document matching `condition`, or None."""
        # Stated twice - once for the pick, once re-checked on the row being
        # written - because the re-check is what makes the claim atomic: the
        # pick alone is the old read-then-act race.
        free_d = ("(d.claimed_by IS NULL OR d.claimed_by = :me"
                  " OR d.claimed_at IS NULL OR d.claimed_at < :stale)")
        free = ("(claimed_by IS NULL OR claimed_by = :me"
                " OR claimed_at IS NULL OR claimed_at < :stale)")
        now = _now()
        params = {"me": self.worker_id, "now": now,
                  "stale": job_queue.stale_cutoff(), **extra}
        conn = connect()
        with conn:
            row = conn.execute(
                f"""UPDATE documents SET claimed_by = :me, claimed_at = :now
                    WHERE id = (SELECT d.id FROM documents d
                                WHERE {condition} AND {free_d}
                                ORDER BY d.priority DESC, d.uploaded_at LIMIT 1)
                      AND {free}
                    RETURNING id, status""", params).fetchone()
            if row is None:
                return None
            if row["status"] == states.FAILED:
                # Reviving a due retry, in the SAME transaction as the claim so
                # no other worker can see it half-revived. EXTRACTING is the
                # universal resume point: extraction is checkpointed per batch
                # and chunking skips unchanged content, so work already done
                # is not redone. The document's old error is cleared because
                # it is being retried; the job row keeps it until success.
                conn.execute(
                    "UPDATE documents SET status = ?, error_code = NULL,"
                    " error_message = NULL WHERE id = ?",
                    (states.EXTRACTING, row["id"]))
                conn.execute(
                    "UPDATE jobs SET state = ?, updated_at = ?"
                    " WHERE document_id = ? AND stage IN ('extract', 'chunk')"
                    " AND state = ?",
                    (job_queue.RUNNING, now, row["id"], job_queue.RETRYING))
        return row["id"]

    def _touch_claim(self, doc_id: str) -> None:
        """Refresh this worker's claim so it is never mistaken for a dead one's."""
        conn = connect()
        with conn:
            conn.execute(
                "UPDATE documents SET claimed_at = ? WHERE id = ? AND claimed_by = ?",
                (_now(), doc_id, self.worker_id))

    def _beat(self, doc_id: str) -> None:
        """A long step (a merged PDF's split) proves this worker alive and keeps its claim."""
        self.last_beat = time.time()
        self._touch_claim(doc_id)

    def _apart(self, doc_id: str, fn, *args, **kwargs):
        """One heavy step of a paper in the reading process (`helper_process`): the pages do not wait for it. The function and its
        answer are the same as when it ran here."""
        def beat() -> None:
            try:
                self._beat(doc_id)
            except sqlite3.OperationalError:  # the step is writing just now: the claim is refreshed at the next beat
                _log.debug("claim not refreshed while a step writes")

        return helper_process.READING.run(fn, *args, beat=beat, **kwargs)

    def _read_tables(self, doc_id: str) -> None:
        """An optional extra: a paper whose tables end the reading process is still cut into passages and searchable."""
        try:
            self._apart(doc_id, table_parts.read_document, doc_id)
        except helper_process.ServerStopping:
            raise
        except helper_process.HelperStopped as exc:
            _log.warning("a paper's tables were not read (%s)", exc)

    def _split(self, doc_id: str, result: dict) -> bool:
        """WP008 (`merged_split`): detect, and split a merged PDF. True when the worker is stopping mid-split.
        Not merged: the plan says so and the next pass reads the file in as before; split: the file is settled."""
        result["split"] = merged_split.run(
            doc_id, beat=lambda: self._beat(doc_id), stopping=self._stop.is_set
        )
        result["stages"].append("split")
        return bool(result["split"]["merged"] and self._stop.is_set())

    def _release(self, doc_id: str) -> None:
        """Give up this worker's claim. Never touches another worker's.

        A stop a person asked for while this worker held the document is written here, in the SAME
        transaction as the release (`reading_control`): the request either finds the claim still held (and
        leaves the stop to this) or finds it released (and stops the document itself). Never both, never
        neither."""
        conn = connect()
        with conn:
            held = conn.execute("SELECT 1 FROM documents WHERE id = ? AND claimed_by = ?",
                                (doc_id, self.worker_id)).fetchone()
            if held is not None and not reading_control.apply(conn, doc_id):
                reading_control.clear_request(conn, doc_id)
            conn.execute(
                "UPDATE documents SET claimed_by = NULL, claimed_at = NULL"
                " WHERE id = ? AND claimed_by = ?", (doc_id, self.worker_id))

    def _drain_standard_extraction(self) -> bool:
        """Run one queued standards extraction. True when one was run.

        Imported inside the method rather than at module scope: `standards`
        imports `submittal_review`, which imports `review`, and a top-level
        import here would make the ingestion worker depend on the whole review
        surface just to poll a queue that is usually empty.

        A failure is swallowed into the job row by `run_extraction_job` and
        never raised here - a bad standard must not stop document ingestion,
        which is the higher-priority work.
        """
        try:
            from . import standards
            document_id = standards.next_extraction_job()
            if document_id is None:
                return False
            standards.run_extraction_job(document_id)
            return True
        except Exception as exc:  # noqa: BLE001
            self.last_error = errors.record_failure(exc, stage="standard_extraction")
            return False

    def _drain_re_embed(self) -> bool:
        """ONE re-embed job of the library health check (`library_health.run_one`): a READY document whose vectors dense search
        cannot use gets them again from this worker's own `embed_pending`. True when one was taken; never raises."""
        try:
            from . import library_health

            return library_health.run_one(self) is not None
        except Exception as exc:  # noqa: BLE001
            self.last_error = errors.record_failure(exc, stage="re_embed")
            return False

    def _drain_drawing_tags(self) -> bool:
        """ONE step of the drawing-tag backfill (`drawing_tags.backfill_one`), else of the drawing-lines backfill
        (`pid_graph_store.backfill_one`), when nothing else waits; never raises."""
        try:
            from . import drawing_tags, pid_graph_store

            from . import drawing_pictures

            drawing_pictures.kick()  # its own line reads pictures in idle time; never on this worker's line
            return drawing_tags.backfill_one() or pid_graph_store.backfill_one()
        except Exception as exc:  # noqa: BLE001
            self.last_error = errors.record_failure(exc, stage="drawing_tags_backfill")
            return False

    def _drain_table_parts(self) -> bool:
        """ONE step of the table-row backfill (`table_parts.backfill_one`) for documents held before tables were read, when
        nothing else waits; never raises."""
        try:
            return table_parts.backfill_one()
        except Exception as exc:  # noqa: BLE001
            self.last_error = errors.record_failure(exc, stage="table_parts_backfill")
            return False

    def _drain_paper_covers(self) -> bool:
        """ONE paper's scope line and the papers it names (`paper_covers.backfill_one`), when nothing else waits; never raises."""
        try:
            from . import paper_covers

            return paper_covers.backfill_one()
        except Exception as exc:  # noqa: BLE001
            self.last_error = errors.record_failure(exc, stage="paper_covers_backfill")
            return False

    def _drain_clear_standards(self) -> bool:
        """New standards whose number and edition are clear come into use (`company_standard_clear.step`); never raises."""
        from . import company_standard_clear

        return company_standard_clear.step()

    def _run(self) -> None:
        from . import local_model_gate

        with local_model_gate.lane(local_model_gate.UPLOAD):
            self._upload_run()

    def _upload_run(self) -> None:
        """The upload lane's loop: documents first, then rule extraction of new standards, then an idle wait. Reviews run on
        their own lane (`_review_run`), so nothing here waits behind one."""
        while not self._stop.is_set():
            self.last_beat = time.time()
            try:
                doc_id = self._next_document()
                if doc_id is None:
                    self.current_document = None
                    # LOWEST PRIORITY, ON THE SAME WORKER. Master plan section
                    # 24 puts "background standard reprocessing" last in the
                    # job priority list and allows one ingestion/review worker,
                    # so standards extraction is drained HERE - only when no
                    # document needs work - rather than from a second thread
                    # that would compete for the same 16 GB.
                    # Reviews run on their own lane (update 7, #1913): extraction of a new standard never waits behind one.
                    if self._drain_standard_extraction():
                        continue
                    # THEN one READY document whose vectors dense search cannot use (library health, 16 Dec 2026)
                    if self._drain_re_embed():
                        continue
                    # What each paper covers and names, from its stored text: about 0.03 s a paper, so it goes before the drawings, whose
                    # lines take minutes each (24 Dec 2026: on live it stood behind them and had not begun)
                    if self._drain_paper_covers():
                        continue
                    if self._drain_clear_standards():
                        continue
                    # LOWER STILL: one already-held document looked at for drawing tags, then back to real work first
                    if self._drain_drawing_tags():
                        continue
                    # AND LAST: one held document gets its table rows (stored tables only; never re-chunked)
                    if self._drain_table_parts():
                        continue
                    self._stop.wait(self.poll_seconds)
                    continue
                self.current_document = doc_id
                try:
                    before = self._is_finished(doc_id)
                    self.process(doc_id)
                    if not before and self._is_finished(doc_id):
                        self.last_progress = time.time()
                        self._completed.add(doc_id)
                finally:
                    # Released even on a crash of this pass, so the next pass
                    # - or another worker - can take it without waiting out
                    # the stale-claim margin.
                    self._release(doc_id)
            except Exception as exc:  # noqa: BLE001
                self.last_error = errors.record_failure(exc, stage="worker_loop")
                self._stop.wait(self.poll_seconds)
            finally:
                self.last_beat = time.time()

    # --------------------------------------------------------------- stages

    def process(self, doc_id: str) -> dict:
        """Drive one document forward from wherever it currently is.

        Written as a loop over the CURRENT status rather than a fall-through
        chain, so every non-terminal state is resumable. A document abandoned
        mid-pipeline - at chunking, at indexing, part-way through embedding -
        is picked up and finished, not stranded. An earlier version only
        recovered *unrecognised* statuses, which meant a recognised one that
        was interrupted fell straight through and never resumed.
        """
        conn = connect()
        result: dict = {"document_id": doc_id, "stages": []}
        # CHURN, NOT ITERATIONS. The old guard counted loop passes and allowed
        # about ten, which was right when every document walked the states once
        # and wrong the moment OCR arrived: one recognition round costs three
        # passes (partially_searchable -> chunking -> indexing_keyword -> back),
        # and ocr.round_size doubles each round, so a heavily scanned document
        # legitimately needs far more than ten. A document that was progressing
        # correctly reached `failed` after three rounds, and the recorded reason
        # blamed the state machine without ever naming OCR.
        #
        # The guard still has to catch a real non-settling loop, so the fix is
        # not a bigger number - it is telling PROGRESS from CHURN. A pass that
        # advanced the document's measurable work is progress and costs nothing.
        # A pass that returns to a (status, work) signature already seen has
        # done nothing, and only those count against the budget. A genuine loop
        # repeats a signature immediately and still trips in a few passes.
        seen: set[tuple] = set()
        churn = 0
        churn_budget = len(states.ALL_STATES) + 2

        try:
            while True:
                row = conn.execute(
                    "SELECT * FROM documents WHERE id = ?", (doc_id,)
                ).fetchone()
                if row is None:
                    return {"document_id": doc_id, "error": "unknown document"}
                status = row["status"]
                # Every pass proves this worker is alive to any other worker
                # deciding whether the claim is stale (#177). A no-op when
                # this worker holds no claim (a manual route calling process).
                self._touch_claim(doc_id)

                signature = (
                    status,
                    row["pages_done"],
                    row["chunk_count"],
                    row["chunk_count_total"],
                    row["embedded_count"],
                    row["recognised_pages"] if "recognised_pages" in row.keys() else 0,
                )
                if signature in seen:
                    churn += 1
                    if churn > churn_budget:
                        raise RuntimeError(_stuck_reason(conn, doc_id, row, status))
                else:
                    seen.add(signature)

                # "Stop reading this document" (owner order of 2 Dec 2026): honoured at the top of every pass,
                # so the reading stops after the stage that was running (a page batch at most for extraction).
                if status in states.STOPPABLE_STATES and row["stop_requested_at"] is not None:
                    with conn:
                        stopped = reading_control.apply(conn, doc_id)
                    if stopped:
                        result["stages"].append(states.STOPPED)
                        return result

                # A status this build does not know (written by an earlier
                # build) restarts from extraction. Extraction is resumable, so
                # nothing already done is recomputed.
                if status not in states.ALL_STATES:
                    with conn:
                        conn.execute(
                            "UPDATE documents SET status = ? WHERE id = ?",
                            (states.EXTRACTING, doc_id),
                        )
                    result["stages"].append(f"unknown_status:{status}->extracting")
                    continue

                # WP008: a new PDF is checked first; a split decided (automatic, or an offer a person accepted) is
                # carried out from whatever state the merged file is in
                if status != states.STOPPED and merged_split.wanted(row):
                    if self._split(doc_id, result):
                        return result
                    continue

                if status in states.NOT_SEARCHABLE_STATES:  # failed, none, not indexed
                    result["stages"].append(status)
                    return result

                if status == states.QUEUED:
                    self._set_state(doc_id, states.EXTRACTING)
                    continue

                if status == states.EXTRACTING:
                    result["extract"] = extract_document(doc_id)
                    telemetry.record(
                        telemetry.EXTRACT,
                        result["extract"].get("pages_extracted_this_run", 0),
                        result["extract"].get("seconds", 0.0),
                        doc_id,
                    )
                    result["stages"].append("extract")
                    continue

                if status == states.CHUNKING:
                    self._read_tables(doc_id)  # table rows and formulas with their headers (never raises; switch inside)
                    result["chunk"] = self._apart(doc_id, chunk_document, doc_id)
                    _route_document_kind(doc_id, result)
                    document_kind.after_read_in(doc_id)  # order 14 lane E: suggested kind and role, switch inside
                    intake_blocks.refresh(doc_id)
                    telemetry.record(
                        telemetry.CHUNK,
                        result["chunk"].get("chunks_this_run", 0),
                        result["chunk"].get("seconds", 0.0),
                        doc_id,
                    )
                    result["stages"].append("chunk")
                    continue

                if status == states.INDEXING_KEYWORD:
                    # Keyword search needs no vectors, so it is built FIRST and
                    # the document becomes answerable here - seconds after
                    # upload rather than after the whole corpus is embedded.
                    # The index write and the state advance happen in ONE
                    # transaction: a stage that finishes its work without
                    # advancing the state strands the document, which is how a
                    # fully searchable 1,200-page index sat at
                    # `indexing_keyword` with embedding never starting.
                    result["keyword_index"] = self._apart(
                        doc_id, fts_index.index_document, doc_id,
                        advance_to=states.PARTIALLY_SEARCHABLE,
                        expect_status=states.INDEXING_KEYWORD,
                    )
                    fts_index.reset_vocabulary_cache()  # this process's own term list: the index was written by the reading process
                    telemetry.record(
                        telemetry.KEYWORD_INDEX,
                        result["keyword_index"].get("indexed", 0),
                        result["keyword_index"].get("seconds", 0.0),
                        doc_id,
                    )
                    result["stages"].append("keyword_index")
                    continue

                if status == states.PARTIALLY_SEARCHABLE:
                    # OCR runs HERE - after the keyword index, never before it.
                    # A text document must stay answerable in ~13 seconds, so
                    # recognition can never sit in front of the first answer.
                    #
                    # One ROUND per pass, then back through chunking and the
                    # keyword index, so a scanned document becomes
                    # progressively searchable: page 40 answerable while page
                    # 900 is still being read. The round doubles because re-chunking
                    # is whole-document: re-indexing each batch would cost more.
                    pending = ocr.pending_pages(doc_id)
                    if pending:
                        already = conn.execute(
                            "SELECT COUNT(*) c FROM page_ocr WHERE document_id = ?",
                            (doc_id,),
                        ).fetchone()["c"]
                        result["ocr"] = ocr.recognise_document(
                            doc_id, max_pages=ocr.round_size(already))
                        intake_blocks.refresh(doc_id)
                        telemetry.record(
                            telemetry.OCR,
                            result["ocr"].get("pages_recognised", 0),
                            result["ocr"].get("seconds", 0.0),
                            doc_id,
                        )
                        result["stages"].append("ocr")
                        if self._stop.is_set():
                            return result
                        # Recognised text changes the chunk signature, so going
                        # back through CHUNKING makes the new pages searchable.
                        if result["ocr"].get("pages_with_text"):
                            self._set_state(doc_id, states.CHUNKING)
                            continue
                        if result["ocr"].get("pages_remaining"):
                            # This round found only blank pages. They are
                            # consumed either way, so the next round makes
                            # progress - but falling through here would embed
                            # and mark the document ready with scanned pages
                            # still unread.
                            continue

                    # PICTURE READING (order 14, #1905): a page local recognition could not read is transcribed from its picture by
                    # Claude, once, here, never inside a review. Behind VISION_READER_ENGINE and the gate; otherwise nothing runs.
                    if picture_stage.wanted(doc_id):
                        result["picture"] = picture_stage.run(doc_id)
                        intake_blocks.refresh(doc_id)
                        _refresh_page_ledger(doc_id)
                        result["stages"].append("picture")
                        if self._stop.is_set():
                            return result
                        if result["picture"].get("read"):
                            self._set_state(doc_id, states.CHUNKING)  # the new text is chunked and searchable like a recognised scan
                            continue

                    # never trust the stored count as the gate on its own repair.
                    # The gate is "a retrievable chunk has no CURRENT vector",
                    # not "embedded < chunk_count": a legacy-format vector
                    # (heading-v1) counts as embedded, so the count gate never
                    # upgraded it unless some other chunk had no vector at all.
                    self._recount_embedded(doc_id)
                    if self._needs_embedding(doc_id):
                        result["embedded"] = self.embed_pending(doc_id)
                        result["stages"].append("embed")
                        if self._stop.is_set():
                            return result
                    self._finish_if_embedded(doc_id)
                    vector_store.keep_level()  # its vectors go into the search index now, not at the next question or start
                    after = conn.execute(
                        "SELECT status FROM documents WHERE id = ?", (doc_id,)
                    ).fetchone()["status"]
                    if after == states.PARTIALLY_SEARCHABLE:  # nothing more to do now
                        return result
                    continue

                if status == states.READY:
                    result["stages"].append("ready")
                    return result

        except helper_process.ServerStopping:  # not this paper's failure: it keeps its state and goes on after the next start
            result["stages"].append("server_stopping")
            return result
        except Exception as exc:  # noqa: BLE001 - the record must capture anything
            self.last_error = errors.record_failure(
                exc, code=errors.INTERNAL, document_id=doc_id, stage="process"
            )
            code, safe_message = intake.refusal_of(exc, self.last_error)
            with conn:
                conn.execute(
                    "UPDATE documents SET status = ?, error_code = ?, error_message = ?"
                    " WHERE id = ?",
                    (states.FAILED, code, safe_message, doc_id),
                )
                # RETRIED, THEN POISONED (#177) - on the document's INGESTION
                # job only. This used to mark every job row of the document
                # 'failed', which also clobbered an unrelated queued
                # standards extraction; and `jobs.retries` existed with no
                # reader, so a failure simply sat. The document is `failed`
                # either way (that is what this attempt did); the job row says
                # whether another attempt is scheduled and when, and
                # `_next_document` revives it once due. A document with no
                # ingestion job row (inserted outside `upload.ingest`) has
                # nothing to schedule on and stays failed, as before.
                job = conn.execute(
                    "SELECT id FROM jobs WHERE document_id = ?"
                    " AND stage IN ('extract', 'chunk')"
                    " ORDER BY started_at DESC LIMIT 1", (doc_id,)).fetchone()
                if job is not None:
                    result["job_state"] = job_queue.fail(
                        conn, job["id"], code=code, message=safe_message)
                # A guarded re-chunk can refuse replacement after the old
                # index is still complete. Restore the document to a usable
                # searchable state and leave the refusal visible to the user.
                if startup_repairs.restore_blocked_refresh(conn, doc_id):
                    result["job_state"] = "cancelled"
            result["error"] = self.last_error
            return result

    def embed_pending(self, doc_id: str, batch: int = 64) -> int:
        """Embed retrievable chunks that have no CURRENT vector yet.

        Runs AFTER the document is already answerable, and updates
        embedded_count as it goes so the UI can show honest progress.

        A vector whose `model` tag is not today's `embedding_tag()` is STALE
        (another model, or another input format) and is re-embedded here: the
        vector store already leaves it out of dense search, so without this
        the chunk would be keyword-only for ever (P2-11). A LEGACY input
        format of the same model (`searchable_tags`) is still searched, and
        is upgraded here too - the only place it ever is - whenever the
        document is processed: `process` calls this whenever
        `_needs_embedding` says any retrievable chunk lacks a CURRENT vector,
        a legacy one included. A READY document is not processed again on its
        own; re-processing it (scripts/reindex_chunking.py) is what upgrades it.
        """
        conn = connect()
        rows = conn.execute(
            f"""SELECT c.id, c.section, c.context, c.text FROM chunks c
               LEFT JOIN chunk_vectors v ON v.chunk_id = c.id
               WHERE {_NOT_CURRENT}
               ORDER BY c.ordinal""",
            (doc_id, embedding_tag()),
        ).fetchall()
        if not rows:
            return 0

        embedder = Embedder.instance(EmbedderConfig())
        done = 0
        # Timed per batch, not per call: a call that embeds 1400 chunks over
        # several minutes while the laptop throttles is one useless average,
        # where per-batch samples give a median that survives a throttle.
        batch_timer = time.time()
        for start in range(0, len(rows), batch):
            if self._stop.is_set() or reading_control.requested(conn, doc_id):
                break
            window = rows[start:start + batch]
            # B6B E1: heading + body, never the body cut for the heading -
            # see Embedder.passage_input. The stored chunk text is untouched.
            # context-v1: the heading is the chunk's heading chain when it has
            # one; if the chain would not fit, the section alone, as before.
            vectors = embedder.embed_passages(
                [_passage_text(embedder, r) for r in window])
            with conn:
                conn.executemany(
                    """INSERT OR REPLACE INTO chunk_vectors
                       (chunk_id, document_id, dim, vector, model, created_at)
                       SELECT ?, ?, ?, ?, ?, ?  -- not for a chunk withdrawn meanwhile
                       WHERE EXISTS (SELECT 1 FROM chunks WHERE id = ?1)""",
                    [
                        (r["id"], doc_id, int(v.shape[0]), v.astype("float32").tobytes(),
                         embedding_tag(embedder.config.model_file), _now())
                        for r, v in zip(window, vectors)
                    ],
                )
                conn.execute(
                    f"""UPDATE documents SET embedded_count =
                       (SELECT COUNT(*) FROM chunk_vectors v
                        JOIN chunks c ON c.id = v.chunk_id AND c.retrievable = 1
                        WHERE v.document_id = ? AND v.model IN ({_tag_marks()}))
                       WHERE id = ?""",
                    (doc_id, *searchable_tags(), doc_id),
                )
            done += len(window)
            now = time.time()
            telemetry.record(
                telemetry.EMBED, len(window), now - batch_timer, doc_id
            )
            batch_timer = now
            self.last_beat = now
            self._touch_claim(doc_id)
        return done

    def _is_finished(self, doc_id: str) -> bool:
        row = connect().execute(
            "SELECT status, indexed_at FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if row is None:
            return True
        if row["status"] in (states.FAILED, states.NO_SEARCHABLE_CONTENT):
            return True
        return row["status"] == states.READY and row["indexed_at"] is not None

    def _no_content_reason(self, doc_id: str) -> str:
        """Why this document produced nothing searchable - stated, not implied."""
        conn = connect()
        doc = conn.execute(
            "SELECT page_count, needs_ocr_pages, recognised_pages,"
            " chunk_count_total FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        pages = doc["page_count"] or 0
        if pages and doc["needs_ocr_pages"] >= pages:
            # "OCR is not implemented" was true when this string was written
            # and is now false. The reason must distinguish recognition having
            # not run from recognition having run and found nothing - those are
            # different facts and an operator needs to know which one they
            # have. See ADR-0006.
            unread = conn.execute(
                "SELECT COUNT(*) c FROM page_ocr WHERE document_id = ?", (doc_id,)
            ).fetchone()["c"]
            if unread == 0:
                return (
                    f"all {pages} pages are scanned images with no extractable "
                    "text; recognition has not run on them yet"
                )
            return reading_state.recognised_nothing_words(doc_id, pages, unread)
        if doc["chunk_count_total"]:
            top = conn.execute(
                """SELECT rule, COUNT(*) n FROM exclusions
                   WHERE document_id = ? GROUP BY rule ORDER BY n DESC LIMIT 1""",
                (doc_id,),
            ).fetchone()
            rule = top["rule"] if top else "unknown"
            return (
                f"all {doc['chunk_count_total']} chunks were excluded from search "
                f"(most common rule: {rule}); see /excluded"
            )
        return "the document produced no chunks at all"

    def _set_state(self, doc_id: str, nxt: str) -> None:
        conn = connect()
        cur = conn.execute(
            "SELECT status FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()["status"]
        if cur == nxt:
            return
        states.check_transition(cur, nxt)
        with conn:
            conn.execute("UPDATE documents SET status = ? WHERE id = ?", (nxt, doc_id))

    def _needs_embedding(self, doc_id: str) -> bool:
        """Does any retrievable chunk lack a vector in TODAY's tag? The same
        predicate `embed_pending` selects on, so the gate and the work can
        never disagree about what is pending."""
        return connect().execute(
            f"""SELECT 1 FROM chunks c
               LEFT JOIN chunk_vectors v ON v.chunk_id = c.id
               WHERE {_NOT_CURRENT} LIMIT 1""",
            (doc_id, embedding_tag()),
        ).fetchone() is not None

    def _recount_embedded(self, doc_id: str) -> int:
        """Recompute embedded_count from the vectors that actually exist.

        The stored value can be stale-high after a re-chunk (vectors orphaned
        by new chunk ids), and because it is itself the gate on whether
        embedding re-runs, a stale-high value permanently blocks its own
        correction. Derive it from the join before trusting it.

        Only vectors of RETRIEVABLE chunks count: `chunk_count` (what this is
        compared against) is the retrievable count, so a vector kept for a
        chunk that is no longer retrievable must not stand in for one a
        retrievable chunk is missing - that would mark a document READY with a
        searchable chunk that dense search cannot see.
        """
        conn = connect()
        actual = conn.execute(
            f"""SELECT COUNT(*) FROM chunk_vectors v
               JOIN chunks c ON c.id = v.chunk_id AND c.retrievable = 1
               WHERE v.document_id = ? AND v.model IN ({_tag_marks()})""",
            (doc_id, *searchable_tags()),
        ).fetchone()[0]
        with conn:
            conn.execute(
                "UPDATE documents SET embedded_count = ? WHERE id = ?", (actual, doc_id)
            )
        return actual

    def _finish_if_embedded(self, doc_id: str) -> None:
        """A document is ready only when every retrievable chunk has a vector."""
        conn = connect()
        self._recount_embedded(doc_id)
        row = conn.execute(
            "SELECT status, chunk_count, embedded_count FROM documents WHERE id = ?",
            (doc_id,),
        ).fetchone()
        if row["status"] != states.PARTIALLY_SEARCHABLE:
            return
        # A document with no retrievable chunks is finished, but calling it
        # "ready" tells an operator it is usable when it can answer nothing.
        # A fully scanned PDF, or one whose every chunk was excluded, gets its
        # own terminal state and a reason.
        if row["chunk_count"] == 0:
            reason = self._no_content_reason(doc_id)
            with conn:
                conn.execute(
                    "UPDATE documents SET status = ?, indexed_at = ?,"
                    " error_code = ?, error_message = ? WHERE id = ? AND status = ?",
                    (states.NO_SEARCHABLE_CONTENT, _now(),
                     errors.NO_SEARCHABLE_CONTENT, reason, doc_id,
                     states.PARTIALLY_SEARCHABLE),
                )
                _finish_ingestion_jobs(conn, doc_id)
            _refresh_page_ledger(doc_id)
            _recognise_correspondence(doc_id)
            _read_register(doc_id)  # a scan with no text: the register still reads its file name
            _close_new_contract_paper(doc_id)
            return

        if row["embedded_count"] >= row["chunk_count"]:
            finish = reading_state.finish_status(doc_id)
            with conn:
                # Recount and advance in ONE transaction, guarded by the status we expect,
                # so the stamp can never rest on a count that changed underneath it.
                conn.execute(
                    f"""UPDATE documents SET
                         embedded_count = (SELECT COUNT(*) FROM chunk_vectors v
                                           JOIN chunks c ON c.id = v.chunk_id
                                                AND c.retrievable = 1
                                           WHERE v.document_id = ? AND v.model IN ({_tag_marks()})),
                         status = ?, indexed_at = ?
                       WHERE id = ? AND status = ?""",
                    (doc_id, *searchable_tags(), finish, _now(), doc_id,
                     states.PARTIALLY_SEARCHABLE),
                )
                _finish_ingestion_jobs(conn, doc_id)
            # The document's text is now searchable, so its acronym map changed:
            # rebuild it in the background, never inside the next request.
            acronyms_mod.warm_in_background()
            _queue_extraction_if_standard(doc_id)
            _classify_equipment_type_if_contractor_submittal(doc_id)  # R1: BEFORE facts
            _classify_metadata_if_contractor_submittal(doc_id)
            _extract_facts_if_contractor_submittal(doc_id)
            # LAST, after fact extraction, so the ledger carries its outcome.
            _refresh_page_ledger(doc_id)
            _recognise_correspondence(doc_id)
            _read_drawing_tags(doc_id)
            _read_register(doc_id)
            _close_new_contract_paper(doc_id)
            _queue_drawing_pictures(doc_id)


def _recognise_correspondence(doc_id: str) -> None:
    """A TQ, CFC, IQ or letter is recognised and an open TQ / CFC joins the work queue (`correspondence_store`; it never raises)."""
    from . import correspondence_store

    correspondence_store.on_indexed(doc_id)


def _read_register(doc_id: str) -> None:
    """The document register reads the number, title, revision, type, discipline, originator, status and date from the file name
    and first page, fills only empty fields and links the number's revisions (`document_register_store`; it never raises)."""
    from . import document_register_store

    document_register_store.on_indexed(doc_id)


def _close_new_contract_paper(doc_id: str) -> None:
    """A new contract paper or letter starts closed to the teams, once the register knows what it is (`admin_only_papers`; it never raises)."""
    from . import admin_only_papers

    admin_only_papers.on_indexed(doc_id)


def _read_drawing_tags(doc_id: str) -> None:
    """A document that looks like a drawing has its tags read and kept, on this worker's line, one at a time (`drawing_tags`; it
    never raises)."""
    from . import drawing_tags

    drawing_tags.on_indexed(doc_id)


def _queue_drawing_pictures(doc_id: str) -> None:
    """Its drawing and sketch pages are queued to be read as pictures by the connected Claude app on their own background line
    (`drawing_pictures`; never read here, it never raises)."""
    from . import drawing_pictures

    drawing_pictures.on_indexed(doc_id)


def _finish_ingestion_jobs(conn, doc_id: str) -> None:
    """Mark the document's INGESTION job(s) done - and nothing else.

    This used to be `UPDATE jobs SET state='done' WHERE document_id = ?`,
    which also stamped `done` on every other job of the document: a failed
    `extract_facts`, a queued or retrying `extract_requirements`. The failure
    path (`process`) already scopes to these stages; finishing now matches.
    """
    conn.execute(
        "UPDATE jobs SET state = 'done', updated_at = ?"
        " WHERE document_id = ? AND stage IN ('extract', 'chunk')",
        (_now(), doc_id),
    )


def on_role_changed(document_id: str, *, classify: bool = True) -> None:
    """#195: THE READY HOOKS, FOR A ROLE SET AFTER READY.

    The hooks at the end of ingestion ask what a document IS at the moment it
    becomes READY. For an upload the role is usually NULL then and assigned
    afterwards, so a document that became a CONTRACTOR_SUBMITTAL after READY
    got no facts, no equipment type and no title-block metadata - ever - and
    a COMPANY_STANDARD was covered only by its own one-off helper. One hook now
    covers both orders: `set_role` and `confirm` call this, and it runs the SAME
    hooks, in the same order, as the ingest worker. Each does its own role gate
    and records its own failure, so this never raises.

    Only when READY: a document still ingesting reaches the ingest hooks on its
    own, and reading one with no chunks yet would read nothing and report success.

    `classify=False` is for `confirm`: the person has just filled the form,
    and that IS the classification. The two classifiers skip a confirmed
    record, but with authentication off `confirmed_by` can be NULL, and a
    classifier must not overwrite what was typed a moment ago.
    """
    claude_auto_approve.on_upload(document_id)  # #1584: before the READY gate
    try:
        row = sheet_chunks.status_after_role(document_id)  # #525: a workbook's role
    except Exception as exc:  # noqa: BLE001 - assigning a role must not fail here
        errors.record_failure(exc, document_id=document_id, stage="role_changed")
        return
    if row is None or not reading_state.hooks_may_run(document_id, row["status"]):
        return
    _queue_extraction_if_standard(document_id)
    if classify:  # BEFORE the facts are read (order 211, audit R1)
        _classify_equipment_type_if_contractor_submittal(document_id)
        _classify_metadata_if_contractor_submittal(document_id)
    _extract_facts_if_contractor_submittal(document_id)
    _refresh_page_ledger(document_id)


def _refresh_page_ledger(document_id: str) -> None:
    """B3: account for every page of a finished document.

    Best effort, like the other READY hooks: the ledger is rebuildable from
    the stage tables, so a failure here is logged and left for the next
    refresh (a review refreshes it too) rather than failing an ingest whose
    evidence is already stored.
    """
    try:
        page_ledger.refresh(document_id)
    except Exception as exc:  # noqa: BLE001 - recorded, never fatal
        errors.record_failure(exc, document_id=document_id, stage="page_ledger")


def _queue_extraction_if_standard(document_id: str) -> None:
    """Queue rule extraction when a COMPANY_STANDARD finishes ingesting.

    THE STEP THAT WAS NEVER CONNECTED. `standards.enqueue_extraction` had
    exactly one caller - the admin endpoint - so a standard nobody pressed
    the button for stayed searchable and ruleless forever. On 2026-09-20
    that was 252 of 272 standards: the database held 274 jobs with stage
    'chunk' and 5 with stage 'extract_requirements'. Nothing had failed.
    The work was never asked for. A standard whose text is indexed but
    whose obligations were never read looks entirely successful on the
    Documents page and cannot answer one compliance question.

    Imported inside the function for the reason `_drain_standard_extraction`
    already gives: `standards` pulls in the whole review surface, and
    ingestion must not depend on it merely to enqueue.

    Swallows its own failure. Extraction is downstream work, and a standard
    that could not be queued must not un-ingest a document that indexed
    correctly. `enqueue_extraction` is idempotent per document, so a retry,
    or an admin pressing Extract later, costs nothing.
    """
    try:
        from . import classification
        record = classification.of_document(document_id)
        role = (record or {}).get("document_role")
        if role != "COMPANY_STANDARD":
            return
        from . import standards
        standards.enqueue_extraction(document_id)
    except Exception as exc:  # noqa: BLE001 - see docstring
        errors.record_failure(exc, stage="standard_extraction_enqueue")


def _extract_facts_if_contractor_submittal(document_id: str) -> None:
    """B19's other half: read a submittal's facts the moment it becomes READY.

    `datasheets.extract_facts` had exactly one caller in the whole app -
    `submittal_review.create_review_run`, reachable only when a human presses
    "run review" - so a submittal that arrived by upload or the watched
    folder sat fully searchable with zero facts until somebody asked for a
    review. Both paths funnel into this same worker (`upload.ingest`, called
    from both `main.upload_document` and `watcher.FolderWatcher._handle`), so
    one hook here covers both.

    Only for CONTRACTOR_SUBMITTAL. A COMPANY_STANDARD is read by
    `_queue_extraction_if_standard` instead - the datasheet extractor reads a
    vendor's data fields, which is not what a standard's clauses are. A
    document with no role yet (NULL, the common case right after upload -
    `classification.py` notes a role is usually assigned afterwards) is left
    alone: nothing here guesses what an unclassified document is. A document
    classified AFTER it is already READY reaches this through
    `on_role_changed` (#195).

    `ensure_facts_extracted` is the SAME guard `_extract_facts_if_none` (the
    review-run path) uses - CLAUDE.md rule 8: one guard, not two that can
    drift. `review_run_id=None` is a first-class case, not a workaround:
    `submittal_facts.review_run_id` is nullable for exactly this, facts read
    outside any review run.

    Extraction is deterministic PyMuPDF/regex work over chunks already on
    disk - no OCR wait, no model call - so it runs synchronously in the same
    pass that marks the document READY, the same way `_queue_extraction_if_
    standard` runs synchronously at this point (that one only enqueues a job
    another worker drains; this one has no such worker to hand off to, and
    needs none, since the work itself is already fast and local).

    ERRORS ARE RECORDED, NOT SILENTLY DROPPED. A `jobs` row is written
    (stage='extract_facts', state='failed') the same visible mechanism
    `standards.run_extraction_job` uses for ITS downstream stage, so an
    operator can find the failure with `SELECT * FROM jobs WHERE stage =
    'extract_facts'` rather than only in the rotating log file. The document
    itself is left READY: it ingested correctly, and a fact-extraction
    failure must not un-ingest a document that indexed and embedded fine.
    """
    from . import classification
    record = classification.of_document(document_id)
    role = (record or {}).get("document_role")
    if role != "CONTRACTOR_SUBMITTAL":
        return
    from . import submittal_review
    every_document = frozenset(
        r["id"] for r in connect().execute("SELECT id FROM documents"))
    try:
        submittal_review.ensure_facts_extracted(
            document_id, every_document, review_run_id=None)
    except Exception as exc:  # noqa: BLE001 - recorded below, never re-raised
        safe = errors.record_failure(exc, document_id=document_id, stage="extract_facts")
        import uuid as _uuid
        job_id = f"job_{_uuid.uuid4().hex[:12]}"
        now = _now()
        conn = connect()
        with conn:
            conn.execute(
                "INSERT INTO jobs (id, document_id, stage, state, error_code,"
                " error_message, started_at, updated_at)"
                " VALUES (?, ?, 'extract_facts', 'failed', ?, ?, ?, ?)",
                (job_id, document_id, safe["code"], safe["message"], now, now))


def _classify_equipment_type_if_contractor_submittal(document_id: str) -> None:
    """B9: infer `equipment_type` for a submittal from its OWN TEXT, once READY.

    THE SAME HOOK SHAPE AS `_extract_facts_if_contractor_submittal` immediately
    above, for the same reason: both `main.upload_document` and
    `watcher.FolderWatcher._handle` funnel into this one worker, so wiring the
    call in exactly once here covers upload and the watched folder together.

    Reads chunks ALREADY ON DISK - the same text `_extract_facts_if_
    contractor_submittal` and this document's own search results use - rather
    than re-opening the PDF. `classification.classify_equipment_type_for_
    submittal` does its own CONTRACTOR_SUBMITTAL gate (a document with no role
    yet, or COMPANY_STANDARD, is left alone) and its own "nothing matched,
    leave it NULL" guard, so this wrapper's only job is to run it once per
    landing on READY and to record - never raise on - a failure.

    ERRORS ARE RECORDED, NOT SILENTLY DROPPED, the same visible `jobs` row
    mechanism `_extract_facts_if_contractor_submittal` uses for its own stage.
    The document is left READY: a classification failure must not un-ingest a
    document that indexed and embedded correctly.
    """
    from . import classification
    try:
        classification.classify_equipment_type_for_submittal(document_id)
    except Exception as exc:  # noqa: BLE001 - recorded below, never re-raised
        safe = errors.record_failure(
            exc, document_id=document_id, stage="equipment_type_classify")
        import uuid as _uuid
        job_id = f"job_{_uuid.uuid4().hex[:12]}"
        now = _now()
        conn = connect()
        with conn:
            conn.execute(
                "INSERT INTO jobs (id, document_id, stage, state, error_code,"
                " error_message, started_at, updated_at)"
                " VALUES (?, ?, 'equipment_type_classify', 'failed', ?, ?, ?, ?)",
                (job_id, document_id, safe["code"], safe["message"], now, now))


def _classify_metadata_if_contractor_submittal(document_id: str) -> None:
    """#176: the title-block fields (number, revision, project, service,
    tags, discipline) for a submittal, from its OWN page text, once READY.

    The same hook shape as `_classify_equipment_type_if_contractor_submittal`
    above, for the same reasons: one worker covers upload and the watched
    folder, the classifier does its own role/confirmed/no-evidence guards,
    and a failure is RECORDED as a visible `jobs` row - never raised, never
    silently dropped - while the document stays READY.
    """
    from . import submittal_fill  # the classifier, then the heading fill (206.1)
    try:
        submittal_fill.classify(document_id)
    except Exception as exc:  # noqa: BLE001 - recorded below, never re-raised
        safe = errors.record_failure(
            exc, document_id=document_id, stage="submittal_metadata_classify")
        import uuid as _uuid
        job_id = f"job_{_uuid.uuid4().hex[:12]}"
        now = _now()
        conn = connect()
        with conn:
            conn.execute(
                "INSERT INTO jobs (id, document_id, stage, state, error_code,"
                " error_message, started_at, updated_at)"
                " VALUES (?, ?, 'submittal_metadata_classify', 'failed',"
                " ?, ?, ?, ?)",
                (job_id, document_id, safe["code"], safe["message"], now, now))


def get_worker() -> IngestionWorker:
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = IngestionWorker()
        return _worker


def start_worker() -> IngestionWorker:
    reading_state.release_held()
    w = get_worker()
    w.start()
    return w


def stop_worker() -> None:
    global _worker
    with _worker_lock:
        if _worker is not None:
            _worker.stop()
            _worker = None
