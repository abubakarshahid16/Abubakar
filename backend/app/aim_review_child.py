"""A HARD TIME LIMIT PER STEP (owner, 7 Dec 2026: "add a hard time limit per step so one document can never freeze the server again").

WHY A CHILD PROCESS. A general review used to run on the server's review thread. One paper sent a step into a long loop in pure
Python; the loop held the interpreter's lock, so every request of the server waited behind it (the health check took 8 to 50 s, every
page said "Loading", Cancel hung) until the server was restarted. A Python thread cannot be stopped from outside, and a loop that holds
the lock cannot even be asked. So the review's work now runs in a CHILD PROCESS (`multiprocessing`, "spawn"): the server's threads keep
their own interpreter, and the review worker, which only waits, can stop the child at any moment.

WHAT THE WORKER DOES WHILE IT WAITS (`supervise`), with no lock held across the child's work:
  * relays the child's beats to the review lane's heartbeat (the health badge), and its local model calls through the ONE local model
    gate of the server (`local_model_gate`: the child asks, the worker holds the gate for it), so the upload lane and the review never
    run two large models;
  * reads the job row: the step the child reached (`progress_label`, which the child writes as before) and the Cancel
    (`cancel_requested`). A Cancel stops the child at once (terminate, then kill), and the run ends cancelled;
  * times each step against its limit (`limit_minutes`). Time while the step waits for the connected Claude app is not counted (each
    such wait has its own limit, `aim_mcp_host_timeout_seconds`). Past the limit the child is stopped and the run ends FAILED with one
    plain sentence (`timed_out_words`), recorded as a failed step on the run (a failed AI step is shown and never raises confidence).
    Nothing of a stopped run is stored as its result: its lines are written only at the run's end, in one transaction.

The child runs `aim_review_jobs.run` exactly as the thread did, on its own database connection, with the same settings as the server
(a copy), the same transports and the same gates (`reader_transport`, `claude_spend` caps with their own file lock across processes,
`model_transport`, the Claude app's file queue). No socket is opened here: the two lines to the child are plain pipes. PDF work in the
child goes through `pdf_guard` in the child (one review runs at a time, so there is one review process).

THE WAY BACK: `aim_review_child_process_enabled=false` runs the review on the worker's thread as before (`run_guarded`). Nothing here
logs or stores document text: ids, step names, counts and fixed words only.
"""

from __future__ import annotations

import contextlib
import json
import logging
import multiprocessing
import os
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
}
#: How often the worker looks at the child, the job row and the clock.
TICK_SECONDS = 0.25
#: How long a stopped child is given to end after terminate, before kill.
TERMINATE_GRACE_SECONDS = 3.0
#: How often the worker refreshes the job's claim while the child works (the worker is alive, so the claim is).
CLAIM_REFRESH_SECONDS = 60.0
TIMEOUT_CODE = "StepTimeLimit"
#: The failed step's row in the run's calls ("Steps that did not run": `faults.NOT_APPLIED_WORDS`).
TIME_LIMIT_STEP = "aim_time_limit"
DIED_CODE = "ReviewProcessEnded"


class _Stop(Exception):
    pass


def limit_minutes(step: str) -> float:
    return float(
        getattr(settings, LIMIT_FIELDS.get(step, "aim_step_minutes_judge"), 0) or 0
    )


def _minutes(m: float) -> str:
    return f"{m:g} minute" + ("" if m == 1 else "s")


def timed_out_words(step: str, minutes: float, sent: bool) -> str:
    tail = (
        "some of this review's material had already gone to Claude before it stopped"
        if sent
        else "nothing was sent"
    )
    return f"Step '{step}' took longer than {_minutes(minutes)} and was stopped; {tail}. Start the review again."


DIED_WORDS = (
    "The review's own process ended unexpectedly, so the review was stopped and not retried (a retry would pay again); "
    "start it again."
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
    """The review's own process: the server's settings, the gate and the heartbeat through the worker, then `aim_review_jobs.run`."""
    from .config import settings as child_settings

    for name, value in snapshot.items():
        setattr(child_settings, name, value)
    link = _Link(up, down)
    global _LISTENER
    _LISTENER = lambda delta: link.send("app_wait", delta)  # noqa: E731
    from . import aim_review_jobs, local_model_gate, model_metrics, worker_review

    local_model_gate._GATE = _RemoteGate(link)
    worker_review._ACTIVITY.set(link.beat)
    model = model_factory() if model_factory is not None else None
    state = None
    try:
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
    finally:
        link.send("end", state)


# ------------------------------------------------------------------ the worker's side


class _Gates:
    """The gate entries the worker holds for its child; every one is given back when the child ends, however it ends."""

    def __init__(self, reply) -> None:
        self._reply = reply
        self._lock = threading.Lock()
        self.held = 0
        self.closed = False

    def enter(self, seq: int, lane: str, wait: float) -> None:
        from . import local_model_gate

        def go() -> None:
            try:
                local_model_gate._GATE.enter(lane, wait)
            except local_model_gate.LocalModelBusy as exc:
                self._reply(seq, str(exc))
                return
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


def _stop_child(proc) -> None:
    if not proc.is_alive():
        proc.join(0)
        return
    proc.terminate()
    proc.join(TERMINATE_GRACE_SECONDS)
    if proc.is_alive():
        proc.kill()
        proc.join(TERMINATE_GRACE_SECONDS)


def _job_row(conn, job_id: str):
    return conn.execute(
        "SELECT state, progress_label, cancel_requested, review_run_id, document_id FROM jobs WHERE id = ?",
        (job_id,),
    ).fetchone()


class _Clock:
    """The step's clock: wall time since the step began, less the time it waited for the connected Claude app."""

    def __init__(self, step: str) -> None:
        self.step = step
        self.started = time.monotonic()
        self.paused = 0.0
        self.waits = 0
        self.wait_began: float | None = None

    def move_to(self, step: str) -> None:
        if step != self.step:
            waits = self.waits
            self.__init__(step)
            self.waits = waits
            if waits:
                self.wait_began = self.started

    def app_wait(self, delta: int) -> None:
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

    def counted(self) -> float:
        now = time.monotonic()
        waiting = now - self.wait_began if self.wait_began is not None else 0.0
        return now - self.started - self.paused - waiting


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
        with (
            send_lock,
            contextlib.suppress(OSError, ValueError),
        ):  # OSError / ValueError: the child is gone
            down_w.send((seq, answer))

    gates = _Gates(reply)
    proc = ctx.Process(
        target=_child_main,
        args=(up_w, down_r, _snapshot(), job_id, worker_id, model_factory),
        name=f"aim-review-{job_id[:8]}",
        daemon=False,  # a review may start its own reading pool (`word_pictures`, `ocr`); it ends with the worker (`_Link`)
    )
    proc.start()
    up_w.close()
    down_r.close()
    clock = _Clock(aim_review_jobs.STEPS[0])
    app_requests = 0
    ended: tuple | None = None
    stop: str | None = None  # "cancel" | "timeout"
    refreshed = time.monotonic()
    try:
        while True:
            try:
                while up_r.poll(TICK_SECONDS):
                    msg = up_r.recv()
                    kind = msg[0]
                    if kind == "beat":
                        if heartbeat is not None:
                            heartbeat()
                    elif kind == "app_wait":
                        clock.app_wait(int(msg[1]))
                        app_requests += 1 if int(msg[1]) > 0 else 0
                    elif kind == "gate_enter":
                        gates.enter(int(msg[1]), str(msg[2]), float(msg[3]))
                    elif kind == "gate_leave":
                        gates.leave()
                    elif kind == "end":
                        ended = msg
                        break
            except (EOFError, OSError):
                time.sleep(
                    TICK_SECONDS
                )  # the child's end of the pipe closed: it is ending (looked at below)
            if ended is not None:
                break
            row = _job_row(conn, job_id)
            if row is not None and row["progress_label"] in LIMIT_FIELDS:
                clock.move_to(row["progress_label"])
            if row is not None and row["cancel_requested"]:
                stop = "cancel"
                break
            limit = limit_minutes(clock.step)
            if limit > 0 and clock.counted() > limit * 60:
                stop = "timeout"
                break
            if not proc.is_alive():
                break
            if time.monotonic() - refreshed >= CLAIM_REFRESH_SECONDS:
                refreshed = time.monotonic()
                with conn:
                    conn.execute(
                        "UPDATE jobs SET claimed_at = ? WHERE id = ? AND state = 'running' AND claimed_by = ?",
                        (job_queue.now_iso(), job_id, worker_id),
                    )
    finally:
        if ended is not None and stop is None:
            proc.join(
                TERMINATE_GRACE_SECONDS
            )  # it said it ended: a moment to close, then stopped all the same
        _stop_child(proc)
        gates.close()
        for end in (up_r, down_w):
            end.close()
    if ended is not None and ended[1] is not None:
        return str(ended[1])
    if stop is not None or ended is None:
        _remove_waiting_app_steps(run_id)
    row = _job_row(conn, job_id)
    if row is None or row["state"] != job_queue.RUNNING:
        return (
            row["state"] if row is not None else "not_claimed"
        )  # the child ended the run itself before it stopped
    if stop == "cancel":
        return aim_review_jobs._cancelled(conn, job_id, run_id)
    if stop == "timeout":
        minutes = limit_minutes(clock.step)
        words = timed_out_words(clock.step, minutes, _sent(run_id, app_requests))
        log.warning(
            "general review %s: step '%s' passed its limit and was stopped",
            run_id,
            clock.step,
        )
        return _failed(conn, job_id, run_id, clock.step, TIMEOUT_CODE, words)
    log.warning(
        "general review %s: its process ended with code %s", run_id, proc.exitcode
    )
    return _failed(conn, job_id, run_id, clock.step, DIED_CODE, DIED_WORDS)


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


def _failed(conn, job_id: str, run_id: str, step: str, code: str, words: str) -> str:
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
    del step  # named in `words`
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


def _remove_waiting_app_steps(run_id: str) -> None:
    """A stopped child leaves no step waiting for the connected Claude app: its request files (and their pictures) are removed, so
    nothing of a stopped review is handed over. Only the run id is read from each file."""
    from .aim_review import host_model

    root = host_model.queue_dir()
    folder = Path(root) / "requests"
    if not folder.is_dir():
        return
    for path in folder.glob("*.json"):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(body, dict) or str(body.get("run_id") or "") != str(run_id):
            continue
        rid = str(body.get("id") or path.stem)
        path.unlink(missing_ok=True)
        (Path(root) / "answers" / f"{rid}.json").unlink(missing_ok=True)
        for pic in (Path(root) / "images").glob(f"{rid}.*.png"):
            pic.unlink(missing_ok=True)
