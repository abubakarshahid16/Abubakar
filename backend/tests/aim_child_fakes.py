"""Model factories for `test_aim_review_child.py`: module-level, so a review's child process (spawn) can import and call them.
Invented behaviour only; nothing here opens a socket or reads a real document."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

from app import local_model_gate
from app.aim_review.engine import FakeModel

KIND, SUBJECT = "datasheet", "dry_datasheet"


def _spin() -> None:
    """For ever in C code that holds the interpreter's lock (what froze the server on 7 Dec 2026), unless a plant run bounds it
    (STUCK_TEST_SECONDS) so a failing run ends instead of hanging the session."""
    until = time.monotonic() + float(os.environ.get("STUCK_TEST_SECONDS") or "inf")
    while time.monotonic() < until:
        sum(range(300_000_000))  # one builtin call holds the lock for about a second


def normal() -> FakeModel:
    return FakeModel(kind=KIND, subject_key=SUBJECT)


class _Stuck(FakeModel):
    """Naming the paper never ends."""

    def ask(self, *, step: str, **kwargs):
        if step == "aim_identify":
            _spin()
        return super().ask(step=step, **kwargs)


def stuck() -> FakeModel:
    return _Stuck(kind=KIND, subject_key=SUBJECT)


class _Gated(FakeModel):
    """Naming the paper makes one local model call: it passes the local model gate and holds it for a moment."""

    def ask(self, *, step: str, **kwargs):
        if step == "aim_identify":
            with local_model_gate.holding():
                time.sleep(float(os.environ.get("GATE_HOLD_SECONDS") or "2"))
        return super().ask(step=step, **kwargs)


def gated() -> FakeModel:
    return _Gated(kind=KIND, subject_key=SUBJECT)


class _AppLane(FakeModel):
    """Naming the paper asks the connected Claude app (the real file queue, `host_model.HostModel`), with one invented picture.

    mode "wait": waits for the app (a test cancels it meanwhile); "answered_then_stuck": the app answers, then the step never ends;
    "silent_then_dies": the request is written without telling the worker, and the process dies a moment later."""

    def __init__(self, run_id: str, mode: str) -> None:
        super().__init__(kind=KIND, subject_key=SUBJECT)
        self.run_id, self.mode = run_id, mode

    def _ask_app(self) -> None:
        from app.aim_review import host_model

        host_model.gate_refusal = lambda carries: (
            None
        )  # this child's own send gate: the invented paper is on no list
        app_model = host_model.HostModel(timeout=120, run_id=self.run_id)
        try:
            app_model.ask(step="aim_identify", model="m", system="Say what the paper is.", cached=None, prompt="Answer in JSON.",
                          carries=set(), max_tokens=500, images=(b"invented picture bytes",))  # fmt: skip
        except Exception:  # noqa: BLE001 - the invented answer is not the step's JSON; only the request matters here
            return

    def ask(self, *, step: str, **kwargs):
        if step == "aim_identify":
            if self.mode == "silent_then_dies":
                from app import aim_review_child

                aim_review_child._LISTENER = None
                threading.Thread(target=self._ask_app, daemon=True).start()
                time.sleep(2.0)
                os._exit(1)
            self._ask_app()
            if self.mode == "answered_then_stuck":
                _spin()
        return super().ask(step=step, **kwargs)


def app_lane(run_id: str, mode: str) -> FakeModel:
    return _AppLane(run_id, mode)


class _WithPool(FakeModel):
    """Naming the paper starts a helper process of its own (as a reading pool does), writes its pid, then never ends."""

    def ask(self, *, step: str, **kwargs):
        if step == "aim_identify":
            from app.config import settings

            helper = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(300)"]
            )
            (settings.data_dir / "helper.pid").write_text(
                str(helper.pid), encoding="utf-8"
            )
            _spin()
        return super().ask(step=step, **kwargs)


def with_pool() -> FakeModel:
    return _WithPool(kind=KIND, subject_key=SUBJECT)


def broken() -> FakeModel:
    raise RuntimeError("an invented fault before the review began")


def sleeper() -> FakeModel:
    while True:
        time.sleep(1)


def cancelled_while_counting() -> FakeModel:
    """In the child: once the points are stored (the counts step), an engineer presses Cancel, and the last check takes a moment."""
    from app import aim_review_completeness, db

    real = aim_review_completeness.record_after_run

    def late(run_id):
        with db.connect() as conn:
            conn.execute(
                "UPDATE jobs SET cancel_requested = 1 WHERE review_run_id = ?",
                (run_id,),
            )
        time.sleep(3)
        return real(run_id)

    aim_review_completeness.record_after_run = late
    return normal()


def _slow_question_list(step: str, cached: str, prompt: str) -> dict:
    """The check for numbered questions answers after QUESTION_LIST_SECONDS: one invented question, named a question set."""
    time.sleep(float(os.environ.get("QUESTION_LIST_SECONDS") or "0"))
    return {
        "question_set": True,
        "questions": [
            {"no": 1, "page": 1, "quote": "Invented question one about the flow?"}
        ],
    }


def slow_questions() -> FakeModel:
    """A paper the code's look takes for a question set (made so in the child: no invented page asks), whose question listing
    is slow: the step 'answer the questions' runs on its own clock, and its own deadline comes before the answers."""
    from app.aim_review import question_set

    question_set.candidate = lambda pages: True
    return FakeModel(
        kind=KIND,
        subject_key=SUBJECT,
        answers={question_set.STEP_LIST: _slow_question_list},
    )
