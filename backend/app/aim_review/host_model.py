"""CLAUDE THROUGH MCP: one more adapter of the model socket (owner, 30 Nov 2026, #1584).

The general review asks its model one step at a time (`engine.ClaudeModel.ask`'s contract). This adapter hands each step to a
Claude app connected to this computer's MCP server (`scripts/mcp_review_server.py`) and waits for its answer. The method, the
checklist, the code checks of quotes, clauses, numbers and units, the comment sheet and the counts are the SAME code: only who
answers a step changes. No Claude API call is made by this adapter and no money is booked (USD 0).

HOW A STEP TRAVELS (no socket: files in the data folder, `<data>/mcp_host/`):
  requests/<id>.json   written here: the step's name, its instructions and its material (this holds document text: it is removed
                       as soon as the step is answered, failed or timed out);
  answers/<id>.json    written by the MCP server when the Claude app answers: {"text": ..., "host_model": ...};
  alive                touched by the MCP server whenever the Claude app asks for work: a step is refused at once
                       ("host_not_connected") when no app has asked within `ALIVE_SECONDS`.
  images/<id>.<n>.png  a step's pictures (a page or a picture of the SAME paper, owner 1 Dec 2026: image content through the
                       MCP connection, on the subscription): written with the request, named in it ("images"), handed to
                       the Claude app with the step, and removed with it. The same send gate decides first.

THE SEND GATE IS THE APP'S OWN (CLAUDE.md rule 1): before a step's material is written, `claude_approved.refusal()` is asked for
the documents it carries: the block list (the register, any marked file), the list shown before the start, contracts without a
recorded yes and the approved list all decide exactly as for the Claude API. A refused step writes nothing. The run itself is
barred from the Claude API for its whole length (`review_engine.barring`, raised by the job), so no other step can spend API
credit; the gate is asked in a copy of the context with that bar lifted, because the bar answers "nothing is sent" first.

No document text is logged here. A request file is never left behind by a finished call.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from .engine import CallRecord, Meter, StepFailed
from .host_queue import (  # noqa: F401 - the queue's two sides share one home; re-exported for the callers of this module
    ALIVE_SECONDS,
    PRIORITY_INTERACTIVE,
    _read,
    _write_atomic,
    handed_at,
    host_alive,
    next_request,
    pending,
    priority_of,
    submit_answer,
    touch_alive,
    working,
    write_images,
)
from .prompts import ANSWER_KEYS, parse_json

log = logging.getLogger(__name__)

ENGINE = "claude_mcp"
#: The model name recorded when the Claude app did not say which model answered.
UNNAMED_HOST = "claude (through MCP; model not reported)"
NOTE = "answered by the Claude app through MCP: no Claude API call, USD 0"
POLL_SECONDS = 0.5


def queue_dir(data_dir=None) -> Path:
    if data_dir is None:
        from app.config import settings

        data_dir = settings.data_dir
    return Path(data_dir) / "mcp_host"


#: True inside a run that the connected Claude app answers (`host_run`): the engine's own "may this book be sent" question
#: (`engine.gate_checker`) is then asked through `gate_refusal`, because the run's API bar would answer "nothing is sent" for all.
_HOST_RUN: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "aim_host_run", default=False
)


def in_host_run() -> bool:
    return _HOST_RUN.get()


@contextlib.contextmanager
def host_run():
    token = _HOST_RUN.set(True)
    try:
        yield
    finally:
        _HOST_RUN.reset(token)


def book_gate():
    """`engine.gate_checker`'s answer, `gate_ok(doc_id) -> None | refusal code`. On the local model nothing is sent, so every book
    may be read. In a run the connected Claude app answers: the app's own send gate, asked with the run's API bar lifted in a copy
    of the context (the bar would answer "nothing is sent" for every book, and the review would lose its rule books). Otherwise
    the gate as it is (`claude_approved.refusal` for a prompt that carries that one book)."""
    from app import claude_approved

    from . import budget

    if budget.is_local():
        return lambda _doc_id: None

    def gate_ok(doc_id: str) -> str | None:
        if in_host_run():
            r = gate_refusal([doc_id])
        else:
            with claude_approved.carrying([doc_id]):
                r = claude_approved.refusal()
        return None if r is None else r[0]

    return gate_ok


def gate_refusal(carries) -> tuple[str, str] | None:
    """The app's own send gate for these documents, asked with the run's API bar lifted in a COPY of the context (the bar itself
    stays raised for the run). None: the material may go to the connected Claude app."""

    def ask():
        from app import claude_approved, review_engine

        if in_host_run():  # only the bar this run raised on itself; any other bar stays and the gate says "nothing is sent"
            review_engine._BARRED.set(False)  # this copy only
        from app import claude_app_lane

        with (
            claude_approved.carrying(sorted(str(c) for c in carries or ())),
            claude_app_lane.app_request(),
        ):
            return claude_approved.refusal()

    return contextvars.copy_context().run(ask)


class HostModel:
    """The general review's model when the Claude app connected through MCP answers. Same `ask` contract as `ClaudeModel`."""

    dry = False
    engine = ENGINE

    def __init__(self, meter: Meter | None = None, *, root: Path | None = None, timeout: float | None = None,
                 run_id: str = "", lane: str = "", stop=None) -> None:  # fmt: skip
        self.meter = meter or Meter(cap=0.0)
        self.root = Path(root) if root is not None else queue_dir()
        if timeout is None:
            from app.config import settings

            timeout = float(
                getattr(settings, "aim_mcp_host_timeout_seconds", 1200) or 1200
            )
        self.timeout = float(timeout)
        self.run_id = str(run_id or "")
        #: "task" (`host_queue.TASK_LANE`): a step of a review that is no longer running (the CRS editor pass run on a stored review,
        #: `scripts/run_crs_editor_pass.py`); the MCP server hands it over until its deadline instead of only while the run's job runs.
        self.lane = str(lane or "")
        #: The run's Stop, asked while waiting (the CRS editor pass, which runs after the run shows done); None: as before.
        self.stop = stop
        self._seq = 0
        self._lock = threading.Lock()

    def names(self) -> list[str]:
        return sorted(
            {c.model for c in self.meter.calls if c.engine == ENGINE and c.model}
        )

    def _fail(self, rec: CallRecord, step: str, code: str, t0: float):
        rec.ok, rec.code, rec.seconds = False, code, round(time.time() - t0, 2)
        self.meter.charge(rec)
        raise StepFailed(f"{step}: {code}")

    def ask(self, *, step: str, model: str, system: str, cached: str | None, prompt: str, carries: set[str],
            max_tokens: int, effort: str | None = None, images: tuple[bytes, ...] = ()):  # fmt: skip
        del (
            model,
            effort,
        )  # the connected app answers with its own model; its name is recorded from its answer
        t0 = time.time()
        chars = len(system) + len(cached or "") + len(prompt)
        rec = CallRecord(
            step=step, model=UNNAMED_HOST, prompt_chars=chars, engine=ENGINE, note=NOTE
        )
        from app import aim_review_gate

        if (
            not aim_review_gate.mcp_host_on()
        ):  # the lane was switched off while the run was going: nothing more is written
            self._fail(rec, step, "stop mcp_switched_off", t0)
        if (
            cached and not carries
        ):  # material that declares no document is never written (review of #2113)
            self._fail(rec, step, "undeclared_paper", t0)
        if (
            gate_refusal(carries) is not None
        ):  # nothing was written: nothing left this computer
            self._fail(rec, step, "gate_closed", t0)
        if not host_alive(self.root):
            if not self._app_back(step):
                self._fail(rec, step, "stop host_not_connected" + self._gave_up, t0)
            if (
                gate_refusal(carries) is not None
            ):  # it waited: the gate again (a block or revoked grant meanwhile stops it)
                self._fail(rec, step, "gate_closed", t0)
        with self._lock:
            self._seq += 1
            rid = f"{int(t0 * 1000):013d}-{self._seq:04d}-{uuid.uuid4().hex[:8]}"
        request = self.root / "requests" / f"{rid}.json"
        answer = self.root / "answers" / f"{rid}.json"
        pictures = write_images(self.root, rid, images)
        try:
            _write_atomic(request, {
                "id": rid, "run_id": self.run_id, "step": step, "instructions": system, "material": cached or "",
                "question": prompt, "max_tokens": int(max_tokens), "answer_keys": sorted(ANSWER_KEYS.get(step) or ()),
                "images": [p.name for p in pictures],
                **({"lane": self.lane, "deadline": t0 + self.timeout} if self.lane else {}),
            })  # fmt: skip
            from app import aim_review_child

            with (
                aim_review_child.waiting_on_app()
            ):  # the step's time limit does not count this wait (it has its own)
                body = self._wait(answer, t0, rid)
        finally:  # the step's material, its pictures and its handed-over marker never stay on disk after the call
            for f in (request, answer, *pictures, self.root / "handed" / f"{rid}.json"):
                f.unlink(missing_ok=True)
        if body is None:
            self._fail(
                rec,
                step,
                "stop cancelled" if self._stopped() else "stop host_timeout",
                t0,
            )
        rec.model = str(body.get("host_model") or "").strip()[:80] or UNNAMED_HOST
        rec.seconds = round(time.time() - t0, 2)
        text = body.get("text")
        text = (
            text
            if isinstance(text, str)
            else json.dumps(text)
            if text is not None
            else ""
        )
        rec.output_tokens = (
            max(1, len(text) // 4) if text else 0
        )  # an estimate from the answer's length: the app reports none
        out = parse_json(text, ANSWER_KEYS.get(step))
        if out is None:
            rec.ok, rec.code = False, "no_json"
            self.meter.charge(rec)
            raise StepFailed(f"{step}: no_json")
        self.meter.charge(rec)
        return out

    def _app_back(self, step: str) -> bool:
        """CLAUDE-ONLY REASONING (owner, 16 Dec 2026): the app is away when a step is due. The step WAITS for it (said on the screen
        through `claude_only.waiting_words`; the run's Stop honoured; the step's own clock stopped) and the review goes on when the
        app is back. True when it is back. With the way back LOCAL_REASONING_ENABLED on, the run stops at once, as before."""
        from app import aim_review_child, claude_only

        if not claude_only.on():
            return False
        self._gave_up = ""

        # the caller's Stop, or Cancel pressed on this run's job (read only)
        def stop() -> bool:
            return self._stopped() or _run_cancelled(self.run_id)

        # the step's time limit does not count this wait (it has its own)
        with aim_review_child.waiting_on_app():
            back = claude_only.wait_for_app(
                self.root, step=step, feature="review", stop=stop
            )
        if not back and claude_only.lane_on() and not stop():
            self._gave_up = f" ({claude_only.gave_up_words()})"
        return back

    #: Said after "stop host_not_connected" when the step waited its whole limit for the app (`_app_back`)
    _gave_up = ""

    def _stopped(self) -> bool:
        try:
            return bool(self.stop is not None and self.stop())
        except (
            sqlite3.Error,
            OSError,
            ValueError,
            TypeError,
            RuntimeError,
        ) as exc:  # a Stop that cannot be read is not a Stop
            log.debug("the Stop could not be read (%s)", type(exc).__name__)
            return False

    def _wait(self, answer: Path, t0: float, rid: str = "") -> dict | None:
        """The answer, or None at the time limit T (`self.timeout`).
        * Once the app is handed the step, the step has a full T from that moment, whenever it came.
        * Before that, it waits T from when it was written. If at T it waits behind another request (the app works on one, or a
          person's chat question is ahead of it: `host_queue.PRIORITY_INTERACTIVE`), that wait is not the step's: it keeps waiting,
          and keeps that extension even while the app is between two requests, up to 2T from when it was written.
        * So the longest a step can take is 3T (2T in the queue, then T once handed over). Chat priority yields to a step that has
          waited `host_queue.YIELD_SECONDS`, or after `MAX_CHAT_STREAK` chats in a row, so a steady run of chats cannot hold it.
        * A step the app is never handed while nothing is ahead of it has T from when it was written, as before."""
        extended = False
        while not self._stopped():
            if answer.exists():  # an answer that came is taken, even at the limit
                try:
                    body = json.loads(answer.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    body = None  # being written
                if body is not None:
                    return body if isinstance(body, dict) else {"text": body}
            now = time.time()
            handed = handed_at(self.root, rid) if rid else None
            if handed:
                if now >= handed + self.timeout:
                    break
            elif now - t0 >= self.timeout:
                if not extended and (
                    working(self.root, now) is not None or _ahead_of(self.root, rid)
                ):
                    extended = True
                if not extended or now - t0 >= 2 * self.timeout:
                    break
            time.sleep(POLL_SECONDS)
        return None


def _run_cancelled(run_id: str) -> bool:
    """Cancel was pressed on a job of this review run (read only; any fault reading it is not a Cancel)."""
    if not run_id:
        return False
    try:
        from app.db import connect

        with connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM jobs WHERE review_run_id = ? AND cancel_requested = 1 LIMIT 1",
                (run_id,),
            ).fetchone()
        return row is not None
    except (sqlite3.Error, OSError) as exc:
        log.debug("the run's Cancel could not be read (%s)", type(exc).__name__)
        return False


def _ahead_of(root: Path, rid: str) -> bool:
    """A person's chat question waits in the queue ahead of this step."""
    for other in pending(root):
        if other == rid:
            return False
        if (
            priority_of(_read(Path(root) / "requests" / f"{other}.json"))
            >= PRIORITY_INTERACTIVE
        ):
            return True
    return False


def host_of(mdl):
    """The connected-app model under the run's wrappers (`_Carried`, the nine-role wrap), or None."""
    for _ in range(4):
        if getattr(mdl, "engine", "") == "claude_mcp":
            return mdl
        mdl = getattr(mdl, "model", None)
    return None


def with_maker(checklist: dict, mdl) -> dict:
    """A checklist written in a run the connected Claude app answers, with who wrote and attacked it (package 007, reviewer
    B: a saved checklist is reused by later reviews of the type, so its maker is kept with it). Any other run: unchanged."""
    host = host_of(mdl)
    if host is None:
        return checklist
    return {**checklist, "made_with": {"engine": ENGINE, "models": host.names()}}
