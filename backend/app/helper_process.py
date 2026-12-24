"""Heavy text work in a process of its own, so the app's pages stay quick while papers are read (owner, 24 Dec 2026).

WHY. Python runs one thread at a time in one process. The reading of a paper (cutting its text into passages, its table rows, its
keyword index, the rules of a standard) is pure Python and used to run on a thread INSIDE the server, so every page waited for it.
Measured on the live app while 800 papers were read: lists that take under 0.2 s took 20 to 53 s, all at the same moment.

WHAT. `HelperProcess.run(fn, *args)` runs one module-level function in ONE long-lived child process of low priority and waits for
its answer without holding the server's interpreter. The functions are the same ones as before: they read and write the database
themselves and return counts. One call at a time per helper.

WHERE IT RUNS IN THIS PROCESS INSTEAD: when the switch is off (`READING_PROCESS_ENABLED=false`, the way back), when this process is not
the server (a script that passed `live_guard.prepare_live_write` is cleared for itself only, never for a child), and inside a helper.

A FAILURE IS THE CALLER'S, AS BEFORE. An exception of the function is raised here with its own type. A child that dies (killed, a native
crash) raises `HelperStopped`: the server lives on, and the caller's own retry applies. The next call starts a new child.

A STOP OF THE SERVER IS NOBODY'S FAILURE. `close_all` (the server's own shutdown) ends the children at once and a waiting caller gets
`ServerStopping`: the paper keeps its state and goes on after the next start. A server that is killed takes its children with it: each
child watches for the server's end and ends itself, so nothing goes on writing the database alone.
"""

from __future__ import annotations

import contextlib
import logging
import multiprocessing
import os
import pickle
import signal
import threading
import traceback
from collections.abc import Callable
from typing import Any

from . import live_guard
from .config import settings

log = logging.getLogger("uvicorn.error")

#: A helper with nothing to do for this long ends, and gives its memory back.
IDLE_SECONDS = 300.0
#: How often a caller that waits says it is alive (`beat`).
BEAT_SECONDS = 5.0
#: Lower than the server's own priority, so a page is served first when the machine is busy.
NICE = 10

_TAKEN, _DONE, _FAILED = "taken", "done", "failed"
_in_helper = False


class HelperStopped(RuntimeError):
    """The helper process ended before it answered."""


class ServerStopping(HelperStopped):
    """The server is shutting down: the work was not done, and nothing is wrong with it."""


_closing = threading.Event()


def apart() -> bool:
    """Whether work given to `run` goes to a process of its own (see the module docstring)."""
    return (
        bool(settings.reading_process_enabled)
        and live_guard.is_server_process()
        and not _in_helper
    )


def _portable(exc: BaseException) -> BaseException:
    """The exception itself when it survives the trip between processes, else a plain one that names its type."""
    try:
        if type(pickle.loads(pickle.dumps(exc))) is type(exc):
            return exc
    except Exception:  # noqa: BLE001 - an exception with its own constructor: named instead, below
        log.debug(
            "helper process: %s does not travel; its name is sent", type(exc).__name__
        )
    return RuntimeError(f"{type(exc).__name__}: {exc}")


def _function(module: str, name: str) -> Callable:
    import importlib

    return getattr(importlib.import_module(module), name)


def _end_with_the_server() -> None:
    """The child's own watch: a killed server cannot end its children, so this one ends itself (an open write is rolled back)."""
    server = multiprocessing.parent_process()
    if server is not None:
        server.join()
        os._exit(3)


def _serve(conn, idle_seconds: float) -> None:
    """The child: one request at a time until nothing comes for `idle_seconds` or the server is gone."""
    global _in_helper
    _in_helper = True
    signal.signal(
        signal.SIGINT, signal.SIG_IGN
    )  # Ctrl+C is the server's to handle; it ends this child itself
    threading.Thread(
        target=_end_with_the_server, name="server-watch", daemon=True
    ).start()
    if hasattr(os, "nice"):
        with contextlib.suppress(OSError):
            os.nice(NICE)
    with contextlib.suppress(
        EOFError, BrokenPipeError, ConnectionResetError
    ):  # the server is gone: nothing left to do
        while conn.poll(idle_seconds):
            module, name, args, kwargs, values = conn.recv()
            conn.send((_TAKEN, None))
            try:
                for (
                    field,
                    value,
                ) in values.items():  # the server's settings as they are now, not as the env file had them
                    if getattr(settings, field) != value:
                        setattr(settings, field, value)
                answer = (_DONE, _function(module, name)(*args, **kwargs))
            except Exception as exc:  # noqa: BLE001 - raised again in the server, by its own type
                kept = _portable(exc)
                kept.add_note("in the helper process:\n" + traceback.format_exc())
                answer = (_FAILED, kept)
            conn.send(answer)


class HelperProcess:
    """One child process, started at its first use and again after it ended."""

    def __init__(self, name: str, idle_seconds: float = IDLE_SECONDS) -> None:
        self.name = name
        self.idle_seconds = idle_seconds
        self._lock = threading.Lock()
        self._process: Any = None
        self._conn: Any = None

    def _start(self) -> None:
        context = multiprocessing.get_context("spawn")
        ours, theirs = context.Pipe()
        # daemon: never outlives the server (see also `_end_with_the_server`)
        process = context.Process(
            target=_serve, args=(theirs, self.idle_seconds), name=self.name, daemon=True
        )
        try:
            process.start()
        except BaseException:
            ours.close()
            raise
        finally:
            theirs.close()  # so the end of the child is seen here at once
        self._process, self._conn = process, ours  # kept only once it runs
        if _closing.is_set():  # `close_all` came while it started and could not see it
            process.terminate()

    def _end(self) -> None:
        if self._conn is not None:
            self._conn.close()
        if self._process is not None:
            self._process.join(timeout=5)
            if self._process.is_alive():
                self._process.terminate()
        self._process = self._conn = None

    def _give(self, request: tuple) -> bool:
        """Hand the request over: whether a child took it. One that ended while idle never did, so it goes to a new one, once."""
        for _ in range(2):
            if _closing.is_set():
                break
            try:
                if self._process is None or not self._process.is_alive():
                    self._end()
                    self._start()
                self._conn.send(request)
                self._conn.recv()  # taken
                return True
            except (EOFError, OSError) as exc:
                log.debug(
                    "the %s process did not take a request (%s)",
                    self.name,
                    type(exc).__name__,
                )
                self._end()
        return False

    def run(
        self,
        fn: Callable,
        *args: Any,
        beat: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> Any:
        """`fn(*args, **kwargs)` in the helper process, or here (`apart`). `fn` is a module-level function whose arguments and answer
        are plain values. `beat` is called every few seconds while the caller waits."""
        if not apart():
            return fn(*args, **kwargs)
        values = {
            field: getattr(settings, field) for field in type(settings).model_fields
        }
        with self._lock:
            if _closing.is_set():
                raise ServerStopping("the server is stopping")
            taken = self._give((fn.__module__, fn.__name__, args, kwargs, values))
            if (
                not taken and not _closing.is_set()
            ):  # no work was begun: done here, slower for the pages, never lost
                log.warning(
                    "the %s process could not be started; its work runs inside the server",
                    self.name,
                )
                return fn(*args, **kwargs)
            if not taken:
                raise ServerStopping("the server is stopping")
            try:
                while not self._conn.poll(BEAT_SECONDS):
                    if beat is not None:
                        beat()
                state, answer = self._conn.recv()
            except (EOFError, OSError) as exc:
                self._end()
                if _closing.is_set():
                    raise ServerStopping("the server is stopping") from exc
                raise HelperStopped(
                    f"the {self.name} process ended before it answered"
                ) from exc
            except BaseException:  # the caller gives up: a late answer must never be taken for the next call's
                self.end_now()
                self._end()
                raise
        if state == _FAILED:
            raise answer
        return answer

    def end_now(self) -> None:
        """End the child without waiting for its work (a waiting caller is told at once)."""
        process = self._process
        if process is not None:
            with contextlib.suppress(
                ValueError, AttributeError
            ):  # it was ended meanwhile
                process.terminate()

    def stop(self) -> None:
        with self._lock:
            self._end()


#: The reading of papers and the rules of new standards (the worker's upload lane).
READING = HelperProcess("reading")
#: Look-ups over the whole library that a page asks for (the missing standards).
LOOKUP = HelperProcess("library-lookup")
#: Writing the table of the search by meaning (`vector_table`).
TABLE = HelperProcess("search-table")


def open_all() -> None:
    """The server starts: work may be given away."""
    _closing.clear()


def close_all() -> None:
    """The server stops: no new work, and the children end now (the callers get `ServerStopping`)."""
    _closing.set()
    for helper in (READING, LOOKUP, TABLE):
        helper.end_now()
