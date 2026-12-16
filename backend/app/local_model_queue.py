"""ONE FAIR QUEUE IN FRONT OF THE LOCAL MODEL FOR CHAT TURNS (goal 7: 20 people at once; owner rule: one local model at a time).

Measured on a practice copy (16 Dec 2026): a Chat question on the local engine makes up to two local model calls (the intent step and
a general-knowledge answer when the documents do not answer it), each ~6 s alone. Twenty people asking at once sent all of them to the
engine together, unordered: every request thread sat on the engine's own queue for 1-3 minutes and some timed out, with no word to the
person. The engine answers one question at a time, so more parallel calls cannot help; the fix is order and honesty:

  * one call at a time from the chat turns of this server (`SLOTS`), in a FAIR order: a person's second waiting call goes after
    everybody else's first (round robin by person), so one busy person never holds the others back;
  * every waiting call knows its place: "N questions ahead, about X s" (X from the measured length of the recent calls);
  * a turn has a WAIT BUDGET (`asking`): when its place means it cannot start inside the budget, it does not wait at all and the turn
    says so in plain words (`Busy`), instead of a request that hangs and times out. A streamed turn shows its place live and waits
    longer (`STREAM_WAIT_SECONDS`); its Stop ends the wait at once.

Only calls inside `asking` (a chat turn) pass this queue; a worker lane keeps its own gate (`local_model_gate`) and every other caller
is unchanged. Nothing here reads, logs or sends document content: the queue holds only person ids (in memory), counts and times.
"""

from __future__ import annotations

import itertools
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass

#: Calls of chat turns sent to the local engine at once. One: the engine answers one at a time; a second parallel call only waits
#: inside the engine, where nobody can see its place.
SLOTS = 1
#: How long a plain (not streamed) chat request waits for its turn at the model before it answers "busy" with its place.
ASK_WAIT_SECONDS = 4.0
#: A streamed turn shows its place live, so it may wait longer; its Stop ends the wait.
STREAM_WAIT_SECONDS = 180.0
#: The length of one call before any was measured (seconds): a 9B model's short chat answer on this Mac.
FIRST_GUESS_SECONDS = 8.0
#: Weight of the newest call in the running average of call lengths.
_ALPHA = 0.3


class Busy(RuntimeError):
    """The model could not start this call inside the turn's wait budget. `ahead`: questions before it; `eta_s`: about how long."""

    def __init__(self, ahead: int, eta_s: float) -> None:
        self.ahead = int(ahead)
        self.eta_s = float(eta_s)
        super().__init__(words(self.ahead, self.eta_s))


def words(ahead: int, eta_s: float) -> str:
    """The plain sentence a person reads (counts and seconds only)."""
    n = max(1, ahead)
    q = "question" if n == 1 else "questions"
    return (
        f"The local model is answering other people's questions: {n} {q} ahead of yours, about {_seconds(eta_s)}. "
        "Ask again then, or choose a document so the answer can be quoted from it without the model."
    )


def waiting_words(ahead: int, eta_s: float) -> str:
    n = max(0, ahead)
    q = "question" if n == 1 else "questions"
    return f"Waiting for the local model: {n} {q} ahead, about {_seconds(eta_s)}"


def _seconds(eta_s: float) -> str:
    s = max(1, round(eta_s))
    return f"{s} s" if s < 90 else f"{round(s / 60)} min"


@dataclass
class _Ask:
    user: str
    wait_seconds: float
    deadline: float
    on_wait: Callable[[int, float], None] | None
    cancelled: Callable[[], bool] | None


_ASK: ContextVar[_Ask | None] = ContextVar("local_model_queue_ask", default=None)


@dataclass(order=True)
class _Ticket:
    rank: int  # how many of this person's calls were already waiting when it came (round robin by person)
    seq: int
    user: str = ""


class _Queue:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._waiting: list[_Ticket] = []
        self.running = 0
        self.avg_s = FIRST_GUESS_SECONDS
        self._seq = itertools.count()
        self.served = 0
        self.refused = 0

    def ahead_of(self, ticket: _Ticket) -> int:
        return sum(1 for t in self._waiting if t < ticket) + self.running

    def eta(self, ahead: int) -> float:
        return ahead * self.avg_s

    def enter(self, ask: _Ask) -> None:
        with self._cond:
            rank = sum(1 for t in self._waiting if t.user == ask.user)
            ticket = _Ticket(rank, next(self._seq), ask.user)
            self._waiting.append(ticket)
            self._waiting.sort()
            shown = None
            try:
                while True:
                    if self.running < SLOTS and self._waiting[0] is ticket:
                        self._waiting.pop(0)
                        self.running += 1
                        self.served += 1
                        return
                    ahead = self.ahead_of(ticket)
                    eta = self.eta(ahead)
                    now = time.monotonic()
                    # it cannot start inside the budget: say so now rather than wait for nothing
                    if now >= ask.deadline or now + eta > ask.deadline + self.avg_s:
                        self.refused += 1
                        raise Busy(ahead, eta)
                    if ask.cancelled is not None and ask.cancelled():
                        raise Busy(ahead, eta)
                    if ask.on_wait is not None and shown != ahead:
                        shown = ahead
                        with suppress(
                            Exception
                        ):  # a display step never stops the queue
                            ask.on_wait(ahead, eta)
                    self._cond.wait(min(1.0, max(0.05, ask.deadline - now)))
            except BaseException:
                if ticket in self._waiting:
                    self._waiting.remove(ticket)
                self._cond.notify_all()
                raise

    def leave(self, seconds: float) -> None:
        with self._cond:
            self.running = max(0, self.running - 1)
            if seconds > 0:
                self.avg_s = (1 - _ALPHA) * self.avg_s + _ALPHA * seconds
            self._cond.notify_all()

    def state(self) -> dict:
        with self._cond:
            return {
                "waiting": len(self._waiting),
                "running": self.running,
                "avg_s": round(self.avg_s, 1),
                "served": self.served,
                "refused": self.refused,
                "cache_hits": _CACHE_HITS[0],
            }


_QUEUE = _Queue()


@contextmanager
def asking(
    user: str | None,
    *,
    wait_seconds: float = ASK_WAIT_SECONDS,
    on_wait: Callable[[int, float], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
):
    """Run a chat turn: its local model calls pass the fair queue, waiting at most `wait_seconds` (from the turn's start) for their
    place; `on_wait(ahead, eta_s)` is told each new place; `cancelled()` true ends the wait."""
    ask = _Ask(
        user or "-", wait_seconds, time.monotonic() + wait_seconds, on_wait, cancelled
    )
    token = _ASK.set(ask)
    try:
        yield ask
    finally:
        _ASK.reset(token)


@contextmanager
def holding():
    """Around ONE local model call. Inside `asking`: waits for its fair place (or raises `Busy`) and frees it after; else passes at
    once (every other caller unchanged)."""
    ask = _ASK.get()
    if ask is None:
        yield
        return
    _QUEUE.enter(ask)
    started = time.monotonic()
    try:
        yield
    finally:
        _QUEUE.leave(time.monotonic() - started)


#: Answers of DETERMINISTIC calls (temperature 0) made inside chat turns, by the hash of the exact request: the same request again
#: (the intent step of the same words over the same conversation) is answered from memory, never asked of the model twice. In
#: memory only, never written or logged; the key is a hash, the value the engine's own answer to that exact request.
CACHE_SIZE = 256
_CACHE: dict[str, object] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_HITS = [0]


def cache_key(path: str, body: dict) -> str | None:
    """The key of a call whose answer is fixed by its request (inside a chat turn, temperature 0, not streamed); else None."""
    import hashlib
    import json

    if _ASK.get() is None or body.get("stream"):
        return None
    options = body.get("options") or {}
    if options.get("temperature", None) not in (0, 0.0):
        return None
    raw = json.dumps(
        {"path": path, "body": {k: v for k, v in body.items() if k != "keep_alive"}},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def cache_get(key: str | None):
    if key is None:
        return None
    with _CACHE_LOCK:
        hit = _CACHE.pop(key, None)
        if hit is not None:
            _CACHE[key] = hit  # newest last
            _CACHE_HITS[0] += 1
        return hit


def cache_put(key: str | None, value) -> None:
    if key is None or value is None:
        return
    with _CACHE_LOCK:
        _CACHE.pop(key, None)
        _CACHE[key] = value
        while len(_CACHE) > CACHE_SIZE:
            _CACHE.pop(next(iter(_CACHE)))


def state() -> dict:
    """Counts only: calls waiting and running, the average call length, served and answered-busy since start."""
    return _QUEUE.state()


def _reset_for_tests() -> None:
    global _QUEUE
    _QUEUE = _Queue()
    with _CACHE_LOCK:
        _CACHE.clear()
        _CACHE_HITS[0] = 0
