"""A HARD TIME LIMIT PER STEP (owner, 7 Dec 2026: "add a hard time limit per step so one document can never freeze the server again").

WHY A CHILD PROCESS. A general review used to run on the server's review thread. One paper sent a step into a long loop in pure
Python; the loop held the interpreter's lock, so every request of the server waited behind it (the health check took 8 to 50 s, every
page said "Loading", Cancel hung) until the server was restarted. A Python thread cannot be stopped from outside, and a loop that holds
the lock cannot even be asked. So the review's work now runs in a CHILD PROCESS (`multiprocessing`, "spawn", in its own process group):
the server's threads keep their own interpreter, and the review worker, which only waits, can stop the child, and any reading pool the
child started, at any moment.

WHAT THE WORKER DOES WHILE IT WAITS (`supervise`), with no lock held across the child's work:
  * relays the child's beats to the review lane's heartbeat (the health badge), and its local model calls through the ONE local model
    gate of the server (`local_model_gate`: the child asks, the worker holds the gate for it), so the upload lane and the review never
    run two large models;
  * reads the job row: the step the child reached (`progress_label`, which the child writes as before) and the Cancel
    (`cancel_requested`). A Cancel stops the child at once (terminate, then kill), and the run ends cancelled; a Cancel that comes in
    the counts step, when the points are being stored, is honoured by the run's own Stop and the stored points are kept (the run says
    so);
  * times each step against its limit (`limit_minutes`). Past the limit the child is stopped and the run ends FAILED with one plain
    sentence (`timed_out_words`), recorded as a failed step on the run (a failed AI step is shown and never raises confidence). Nothing
    of a stopped run is stored as its result: its lines are written only at the run's end, in one transaction.

WHAT THE CLOCK DOES NOT COUNT. Time while ANY thread of the step waits for the connected Claude app's answer, or for the local model
gate (the upload lane holding the one large model), is not counted: the step is waiting on something outside it, not stuck. The pause
covers the whole step while any one wait is open (a judge runs several calls side by side), so a thread stuck in a loop beside a
waiting one is not timed for that while. It is still bounded: each app wait ends at `aim_mcp_host_timeout_seconds`, each gate wait at
`local_model_gate.WAIT_SECONDS`, the step's limit counts again as soon as no wait is open, and Cancel always stops the child at once.

HONEST ABOUT WHAT LEFT. "Nothing was sent" only when no request was written for the Claude app (every wait the child reported,
including one reported in its last moment, and every request file of the run found waiting after the stop), and no Claude API ledger
line names the run; any doubt (a ledger that cannot be read) says it may have gone.

The child runs `aim_review_jobs.run` exactly as the thread did, on its own database connection, with the same settings as the server
(a copy), the same transports and the same gates (`reader_transport`, `claude_spend` caps with their own file lock across processes,
`model_transport`, the Claude app's file queue). No socket is opened here: the two lines to the child are plain pipes. PDF work in the
child goes through `pdf_guard` in the child (one review runs at a time, so there is one review process). If the worker goes away, the
child's pipe closes and the child ends itself.

THE WAY BACK: `aim_review_child_process_enabled=false` runs the review on the worker's thread as before (`run_guarded`). Nothing here
logs or stores document text: ids, step names, counts, fault class names and fixed words only.
"""

from __future__ import annotations

import contextlib
import json
import logging
import multiprocessing
import os
import signal
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import job_queue
from .config import settings
from .db import connect

log = logging.getLogger(__name__)

#: The settings field of each step's limit (minutes).
LIMIT_FIELDS = {
    "read the paper": "aim_step_minutes_read",
    "name the paper": "aim_step_minutes_name",
    "checklist": "aim_step_minutes_checklist",
    "judge": "aim_step_minutes_judge",
    "counts": "aim_step_minutes_counts",
    "answer the questions": "aim_step_minutes_questions",  # a question set's answers (`aim_review.question_set`)
}
#: Each step in everyday words, for the sentence a stopped run shows.
PLAIN_STEP = {
    "read the paper": "reading the paper",
    "name the paper": "naming the paper",
    "checklist": "writing the checklist",
    "judge": "the judging step",
    "counts": "checking the counts",
    "answer the questions": "answering the questions of a question set",
}
#: How often the worker looks at the child, the job row and the clock.
TICK_SECONDS = 0.25
#: How long a stopped child is given to end after terminate, before kill.
TERMINATE_GRACE_SECONDS = 3.0
#: How often the worker refreshes the job's claim while the child works (the worker is alive, so the claim is).
CLAIM_REFRESH_SECONDS = 60.0
#: The worker's own database fault, ticks in a row, before it gives up watching and ends the run failed.
DB_FAULTS_IN_A_ROW = 40
#: How many times the run's end is written before the worker gives up (a database that stays faulty this long is a server fault).
END_ATTEMPTS = 15
TIMEOUT_CODE = "StepTimeLimit"
#: The failed step's row in the run's calls ("Steps that did not run": `faults.NOT_APPLIED_WORDS`).
TIME_LIMIT_STEP = "aim_time_limit"
DIED_CODE = "ReviewProcessEnded"
FAULT_CODE = "ReviewProcessFault"
WATCH_CODE = "ReviewWatchFault"
#: The run's outcome note when a Cancel came while the points were being stored.
CANCEL_AFTER_POINTS = "Cancel came while the points were being stored; the review finished and its points are kept."


def limit_minutes(step: str) -> float:
    return float(
        getattr(settings, LIMIT_FIELDS.get(step, "aim_step_minutes_judge"), 0) or 0
    )


def _minutes(m: float) -> str:
    return f"{m:g} minute" + ("" if m == 1 else "s")


def _sent_tail(sent: bool) -> str:
    return (
        "some of this review's material had already gone to Claude before it stopped"
        if sent
        else "nothing was sent"
    )


def timed_out_words(step: str, minutes: float, sent: bool) -> str:
    plain = PLAIN_STEP.get(step, step)
    return (
        f"{plain[:1].upper()}{plain[1:]} took longer than {_minutes(minutes)} and was stopped; {_sent_tail(sent)}. "
        "Start the review again."
    )


def died_words(sent: bool) -> str:
    return (
        f"The review's own process ended unexpectedly, so the review was stopped and not retried (a retry would pay again); "
        f"{_sent_tail(sent)}. Start it again."
    )


def fault_words(kind: str, sent: bool) -> str:
    return (
        f"The review stopped on an unexpected fault in its own process ({kind}) and was not retried (a retry would pay again); "
        f"{_sent_tail(sent)}. Start it again."
    )


def watch_words(sent: bool) -> str:
    return (
        "The review was stopped because the server could not keep watching it (a fault of its own); it was not retried "
        f"(a retry would pay again); {_sent_tail(sent)}. Start it again."
    )


# ------------------------------------------------------------------ the Claude app wait (called in host_model, a no-op outside a child)

#: Set only in a review's child process: told when a step starts and ends a wait for the connected Claude app.
_LISTENER = None


@contextmanager
def waiting_on_app():
    """Around one wait for the connected Claude app's answer: the step's clock stops while it waits."""
    listener = _LISTENER
    if listener is None:
        yield
        return
    listener(+1)
    try:
        yield
    finally:
        listener(-1)


# ------------------------------------------------------------------ the entry point the worker calls


def run_guarded(
    job_id: str, worker_id: str, heartbeat=None, *, model_factory=None
) -> str:
    """Run one claimed general review job to its end; its final state. Switch on: in a child process under the step limits.
    `model_factory`: tests pass a module-level function that makes the method's fake model in the child; the shipped worker passes
    nothing."""
    from . import aim_review_jobs

    if not bool(getattr(settings, "aim_review_child_process_enabled", False)):
        model = model_factory() if model_factory is not None else None
        return aim_review_jobs.run(job_id, worker_id, heartbeat, model=model)
    return supervise(job_id, worker_id, heartbeat, model_factory=model_factory)


# ------------------------------------------------------------------ the child


class _Link:
    """The child's two pipes to the worker: messages up (one lock, many threads), replies down (one reader thread)."""

    def __init__(self, up, down) -> None:
        self._up, self._down = up, down
        self._lock = threading.Lock()
        self._seq = 0
        self._waiting: dict[int, list] = {}
        self._cond = threading.Condition()
        threading.Thread(
            target=self._read, name="review-child-replies", daemon=True
        ).start()

    def send(self, *msg) -> None:
        with self._lock:
            self._up.send(msg)

    def beat(self) -> None:
        self.send("beat")

    def ask(self, kind: str, *args):
        with self._cond:
            self._seq += 1
            seq = self._seq
            self._waiting[seq] = []
        self.send(kind, seq, *args)
        with self._cond:
            while not self._waiting[seq]:
                self._cond.wait()
            return self._waiting.pop(seq)[0]

    def _read(self) -> None:
        while True:
            try:
                seq, answer = self._down.recv()
            except (EOFError, OSError):
                # the worker is gone (the server stopped or was killed): this review must not go on writing on its own
                os._exit(3)
            with self._cond:
                if seq in self._waiting:
                    self._waiting[seq].append(answer)
                    self._cond.notify_all()


class _RemoteGate:
    """The child's local model gate: each call asks the worker, which holds the server's one gate for it."""

    def __init__(self, link: _Link) -> None:
        self._link = link

    def enter(self, lane: str, wait_seconds: float) -> None:
        from .local_model_gate import LocalModelBusy

        answer = self._link.ask("gate_enter", lane, float(wait_seconds))
        if answer != "ok":
            raise LocalModelBusy(str(answer))

    def leave(self) -> None:
        self._link.send("gate_leave")

    def blocked(self, lane: str) -> bool:
        del lane
        return False


def _child_main(
    up, down, snapshot: dict, job_id: str, worker_id: str, model_factory
) -> None:
    """The review's own process: its own process group (a stop reaches every reading pool it starts), the server's settings, the gate
    and the heartbeat through the worker, then `aim_review_jobs.run`. A fault outside the run's own handling is recorded by its class
    (`errors.record_failure`; never a traceback with document text on the server's output) and reported by its class name only."""
    with contextlib.suppress(OSError):
        os.setpgrp()
    link = _Link(up, down)
    state, fault = None, None
    try:
        from .config import settings as child_settings

        for name, value in snapshot.items():
            setattr(child_settings, name, value)
        global _LISTENER
        _LISTENER = lambda delta: link.send("app_wait", delta)  # noqa: E731
        from . import aim_review_jobs, local_model_gate, model_metrics, worker_review

        local_model_gate._GATE = _RemoteGate(link)
        worker_review._ACTIVITY.set(link.beat)
        model = model_factory() if model_factory is not None else None
        with (
            local_model_gate.lane(local_model_gate.REVIEW),
            model_metrics.collect() as bucket,
        ):
            try:
                state = aim_review_jobs.run(
                    job_id, worker_id, heartbeat=link.beat, model=model
                )
            finally:
                model_metrics.store_for_job(job_id, bucket)
    except BaseException as exc:  # noqa: BLE001 - recorded by class, reported to the worker, which ends the run truthfully
        fault = type(exc).__name__
        with contextlib.suppress(Exception):
            from . import errors

            errors.record_failure(exc, stage="aim_review_child")
    finally:
        link.send("end", state, fault)


# ------------------------------------------------------------------ the worker's side


class _Clock:
    """The step's clock: wall time since the step began, less the time any of its threads waited on something outside it (the
    connected Claude app, the local model gate). Thread safe: gate waits are reported from the worker's gate threads."""

    def __init__(self, step: str) -> None:
        self._lock = threading.Lock()
        self.step = step
        self.started = time.monotonic()
        self.paused = 0.0
        self.waits = 0
        self.wait_began: float | None = None

    def move_to(self, step: str) -> None:
        with self._lock:
            if step == self.step:
                return
            self.step = step
            self.started = time.monotonic()
            self.paused = 0.0
            self.wait_began = self.started if self.waits else None

    def pause(self, delta: int) -> None:
        with self._lock:
            now = time.monotonic()
            if delta > 0:
                if self.waits == 0:
                    self.wait_began = now
                self.waits += 1
            else:
                self.waits = max(0, self.waits - 1)
                if self.waits == 0 and self.wait_began is not None:
                    self.paused += now - self.wait_began
                    self.wait_began = None

    app_wait = pause

    def counted(self) -> float:
        with self._lock:
            now = time.monotonic()
            waiting = now - self.wait_began if self.wait_began is not None else 0.0
            return now - self.started - self.paused - waiting


class _Gates:
    """The gate entries the worker holds for its child; every one is given back when the child ends, however it ends. The time a
    call waits at the gate is not counted against the step (`clock`)."""

    def __init__(self, reply, clock: _Clock | None = None) -> None:
        self._reply = reply
        self._clock = clock
        self._lock = threading.Lock()
        self.held = 0
        self.closed = False

    def enter(self, seq: int, lane: str, wait: float) -> None:
        from . import local_model_gate

        def go() -> None:
            if self._clock is not None:
                self._clock.pause(+1)
            try:
                local_model_gate._GATE.enter(lane, wait)
            except local_model_gate.LocalModelBusy as exc:
                self._reply(seq, str(exc))
                return
            finally:
                if self._clock is not None:
                    self._clock.pause(-1)
            with self._lock:
                if self.closed:
                    local_model_gate._GATE.leave()
                    return
                self.held += 1
            self._reply(seq, "ok")

        threading.Thread(target=go, name="review-child-gate", daemon=True).start()

    def leave(self) -> None:
        from . import local_model_gate

        with self._lock:
            if self.held <= 0:
                return
            self.held -= 1
        local_model_gate._GATE.leave()

    def close(self) -> None:
        from . import local_model_gate

        with self._lock:
            self.closed = True
            held, self.held = self.held, 0
        for _ in range(held):
            local_model_gate._GATE.leave()


def _snapshot() -> dict:
    return {name: getattr(settings, name) for name in type(settings).model_fields}


def _signal_group(proc, sig) -> None:
    """`sig` to the child's whole process group (the child and any reading pool it started); the child alone if it has no group."""
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError, OSError):
        with contextlib.suppress(ProcessLookupError, OSError):
            os.kill(proc.pid, sig)


def _stop_child(proc) -> None:
    """Terminate, then kill, the child and its process group. Run on every end (a pool worker left over is stopped too)."""
    if proc.pid is None:
        return
    if proc.is_alive():
        _signal_group(proc, signal.SIGTERM)
        proc.join(TERMINATE_GRACE_SECONDS)
    if proc.is_alive():
        _signal_group(proc, signal.SIGKILL)
        proc.join(TERMINATE_GRACE_SECONDS)
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        os.killpg(
            proc.pid, signal.SIGKILL
        )  # what is left of its group (a pool worker), the child itself already gone


def _job_row(conn, job_id: str):
    return conn.execute(
        "SELECT state, progress_label, cancel_requested, review_run_id, document_id FROM jobs WHERE id = ?",
        (job_id,),
    ).fetchone()


class _Watch:
    """What the worker saw of the child: how it ended, why it was stopped, how many requests it wrote for the Claude app."""

    def __init__(self) -> None:
        self.ended: tuple | None = None
        self.stop: str | None = None  # "cancel" | "timeout" | "watch"
        self.app_requests = 0
        self.cancel_in_counts = False

    def take(self, msg, clock: _Clock, gates: _Gates, heartbeat) -> None:
        kind = msg[0]
        if kind == "beat":
            if heartbeat is not None:
                heartbeat()
        elif kind == "app_wait":
            clock.pause(int(msg[1]))
            self.app_requests += 1 if int(msg[1]) > 0 else 0
        elif kind == "gate_enter":
            gates.enter(int(msg[1]), str(msg[2]), float(msg[3]))
        elif kind == "gate_leave":
            gates.leave()
        elif kind == "end":
            self.ended = msg


def _drain(up_r, watch: _Watch, clock: _Clock, gates: _Gates, heartbeat) -> None:
    """Every message the child sent before it stopped (a request it wrote for the Claude app in its last moment counts as sent)."""
    with contextlib.suppress(EOFError, OSError):
        while up_r.poll(0):
            msg = up_r.recv()
            if msg[0] in ("gate_enter",):
                continue  # the child is gone: no gate is taken for it any more
            watch.take(msg, clock, gates, heartbeat)


def _watch_child(conn, proc, up_r, job_id, worker_id, watch, clock, gates, heartbeat):
    """The worker's loop: messages, the job row, the clock, the claim. Returns when the child ended or must be stopped."""
    refreshed = time.monotonic()
    db_faults = 0
    while True:
        try:
            while up_r.poll(TICK_SECONDS):
                watch.take(up_r.recv(), clock, gates, heartbeat)
                if watch.ended is not None:
                    return
        except (EOFError, OSError):
            time.sleep(
                TICK_SECONDS
            )  # the child's end of the pipe closed: it is ending (looked at below)
        try:
            row = _job_row(conn, job_id)
            db_faults = 0
        except sqlite3.Error as exc:  # a busy or faulty database for one tick: the child is still timed, looked at again
            db_faults += 1
            log.warning(
                "general review job %s: the job row could not be read (%s)",
                job_id,
                type(exc).__name__,
            )
            if db_faults >= DB_FAULTS_IN_A_ROW:
                watch.stop = "watch"
                return
            row = None
        if row is not None and row["progress_label"] in LIMIT_FIELDS:
            clock.move_to(row["progress_label"])
        if row is not None and row["cancel_requested"]:
            if clock.step == "counts":
                # the points are being stored: the run's own Stop ends its last passes, and nothing stored is thrown away
                watch.cancel_in_counts = True
            else:
                watch.stop = "cancel"
                return
        limit = limit_minutes(clock.step)
        if limit > 0 and clock.counted() > limit * 60:
            watch.stop = "timeout"
            return
        if not proc.is_alive():
            return
        if time.monotonic() - refreshed >= CLAIM_REFRESH_SECONDS:
            refreshed = time.monotonic()
            try:
                with conn:
                    conn.execute(
                        "UPDATE jobs SET claimed_at = ? WHERE id = ? AND state = 'running' AND claimed_by = ?",
                        (job_queue.now_iso(), job_id, worker_id),
                    )
            except sqlite3.Error as exc:
                log.warning(
                    "general review job %s: the claim was not refreshed (%s)",
                    job_id,
                    type(exc).__name__,
                )


def supervise(
    job_id: str, worker_id: str, heartbeat=None, *, model_factory=None
) -> str:
    """Start the child, wait on it under the step limits and the Cancel, and end the run truthfully however the child ends."""
    from . import aim_review_jobs

    conn = connect()
    job = conn.execute(
        "SELECT review_run_id, document_id FROM jobs WHERE id = ? AND state = 'running' AND claimed_by = ? AND stage = ?",
        (job_id, worker_id, aim_review_jobs.STAGE),
    ).fetchone()
    if job is None:
        return "not_claimed"
    run_id = job["review_run_id"]
    ctx = multiprocessing.get_context("spawn")
    up_r, up_w = ctx.Pipe(duplex=False)  # plain pipes: no socket is opened
    down_r, down_w = ctx.Pipe(duplex=False)
    send_lock = threading.Lock()

    def reply(seq: int, answer) -> None:
        with send_lock, contextlib.suppress(OSError, ValueError):  # the child is gone
            down_w.send((seq, answer))

    clock = _Clock(aim_review_jobs.STEPS[0])
    gates = _Gates(reply, clock)
    watch = _Watch()
    proc = ctx.Process(
        target=_child_main,
        args=(up_w, down_r, _snapshot(), job_id, worker_id, model_factory),
        name=f"aim-review-{job_id[:8]}",
        daemon=False,  # a review may start its own reading pool (`word_pictures`, `ocr`); it ends with the worker (`_Link`)
    )
    try:
        proc.start()
        up_w.close()
        down_r.close()
        _watch_child(
            conn, proc, up_r, job_id, worker_id, watch, clock, gates, heartbeat
        )
    except Exception as exc:  # noqa: BLE001 - a fault of the watching itself: the child is stopped and the run ends failed below
        log.warning(
            "general review %s: the watch failed (%s)", run_id, type(exc).__name__
        )
        watch.stop = "watch"
    finally:
        if watch.ended is not None and watch.stop is None:
            proc.join(
                TERMINATE_GRACE_SECONDS
            )  # it said it ended: a moment to close, then stopped all the same
        _stop_child(proc)
        _drain(up_r, watch, clock, gates, heartbeat)
        gates.close()
        for end in (up_r, down_w):
            end.close()
    return _end(conn, job_id, run_id, proc, watch, clock)


def _end(conn, job_id: str, run_id: str, proc, watch: _Watch, clock: _Clock) -> str:
    """The run's end in the database, from what the worker saw. Written again on a database fault: a run is never left running
    (a running job left behind would be queued again by the startup sweep and pay again)."""
    from . import aim_review_jobs

    ended = watch.ended
    if ended is not None and ended[1] is not None:
        if watch.cancel_in_counts:
            _note_cancel_after_points(conn, run_id)
        return str(ended[1])
    removed = (
        _remove_waiting_app_steps(run_id)
        if (watch.stop is not None or ended is None or ended[1] is None)
        else 0
    )
    last: Exception | None = None
    for _attempt in range(END_ATTEMPTS):
        try:
            row = _job_row(conn, job_id)
            if row is None or row["state"] != job_queue.RUNNING:
                # the child ended the run itself before it stopped
                return row["state"] if row is not None else "not_claimed"
            if watch.stop == "cancel":
                return aim_review_jobs._cancelled(conn, job_id, run_id)
            sent = _sent(run_id, watch.app_requests + removed)
            if watch.stop == "timeout":
                words = timed_out_words(clock.step, limit_minutes(clock.step), sent)
                log.warning(
                    "general review %s: step '%s' passed its limit and was stopped",
                    run_id,
                    clock.step,
                )
                return _failed(conn, job_id, run_id, TIMEOUT_CODE, words)
            if watch.stop == "watch":
                return _failed(conn, job_id, run_id, WATCH_CODE, watch_words(sent))
            fault = ended[2] if ended is not None and len(ended) > 2 else None
            if fault:
                log.warning(
                    "general review %s: its process stopped on %s", run_id, fault
                )
                return _failed(
                    conn, job_id, run_id, FAULT_CODE, fault_words(str(fault), sent)
                )
            log.warning(
                "general review %s: its process ended with code %s",
                run_id,
                proc.exitcode,
            )
            return _failed(conn, job_id, run_id, DIED_CODE, died_words(sent))
        except sqlite3.Error as exc:
            last = exc
            log.warning(
                "general review %s: its end was not written (%s); again",
                run_id,
                type(exc).__name__,
            )
            time.sleep(2.0)
    raise RuntimeError("the general review's end could not be written") from last


def _note_cancel_after_points(conn, run_id: str) -> None:
    """The run says that a Cancel came while its points were stored, and that they were kept."""
    try:
        row = conn.execute(
            "SELECT outcome_json FROM review_runs WHERE id = ?", (run_id,)
        ).fetchone()
        outcome = json.loads(row["outcome_json"] or "{}") if row else {}
        outcome["cancel_note"] = CANCEL_AFTER_POINTS
        with conn:
            conn.execute(
                "UPDATE review_runs SET outcome_json = ? WHERE id = ?",
                (json.dumps(outcome), run_id),
            )
    except (sqlite3.Error, ValueError, TypeError) as exc:
        log.warning(
            "general review %s: the cancel note was not written (%s)",
            run_id,
            type(exc).__name__,
        )


def _sent(run_id: str, app_requests: int) -> bool:
    """Did anything of this run leave the computer: a request written for the connected Claude app, or a Claude API ledger line?"""
    if app_requests:
        return True
    from . import claude_spend

    try:
        return any(e.get("run") == run_id for e in claude_spend.entries())
    except Exception as exc:  # noqa: BLE001 - a ledger that cannot be read: say it may have been sent, never "nothing"
        log.warning(
            "general review %s: the spend ledger could not be read (%s)",
            run_id,
            type(exc).__name__,
        )
        return True


def _failed(conn, job_id: str, run_id: str, code: str, words: str) -> str:
    """The run ends FAILED as a failed step: the job poisoned (never retried: a retry would pay again), the run row and the general
    run's row say the sentence, and the run's calls carry the step that did not finish (shown under "Steps that did not run")."""
    import dataclasses

    from . import aim_review_jobs
    from .aim_review.engine import CallRecord

    now = job_queue.now_iso()
    with conn:
        conn.execute(
            "UPDATE jobs SET state = ?, next_attempt_at = NULL, error_code = ?, error_message = ?, updated_at = ? WHERE id = ?",
            (job_queue.POISONED, code, words, now, job_id),
        )
        job_queue.audit(conn, "job.poisoned", job_id, detail=f"error={code}")
        conn.execute(
            "UPDATE review_runs SET status = 'failed', outcome_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps({"general_review": True, "error": words}), now, run_id),
        )
    call = dataclasses.asdict(
        CallRecord(
            step=TIME_LIMIT_STEP,
            model="code",
            prompt_chars=0,
            ok=False,
            code=f"{TIME_LIMIT_STEP} not applied: {words}",
        )
    )
    try:
        aim_review_jobs._store_end(conn, run_id, "failed", words, {"calls": [call]})
    except Exception as exc:  # noqa: BLE001 - the run row above already says failed
        log.warning("general review: run row not closed (%s)", type(exc).__name__)
    return job_queue.POISONED


def _remove_waiting_app_steps(run_id: str) -> int:
    """A stopped child leaves no step waiting for the connected Claude app: its request files (and their answers and pictures) are
    removed, so nothing of a stopped review is handed over. How many requests were found: each one may already have been read by the
    app, so it counts as sent. Only the run id is read from each file."""
    from .aim_review import host_model

    root = Path(host_model.queue_dir())
    folder = root / "requests"
    if not folder.is_dir():
        return 0
    removed = 0
    for path in folder.glob("*.json"):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(body, dict) or str(body.get("run_id") or "") != str(run_id):
            continue
        rid = str(body.get("id") or path.stem)
        path.unlink(missing_ok=True)
        removed += 1
        (root / "answers" / f"{rid}.json").unlink(missing_ok=True)
        for pic in (root / "images").glob(f"{rid}.*.png"):
            pic.unlink(missing_ok=True)
    return removed
