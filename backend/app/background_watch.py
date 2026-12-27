"""A STOPPED JOB IS SEEN, SAID AND STARTED AGAIN (owner, 27 Dec 2026).

The app does much of its work on lines of its own beside the pages: it reads the mailbox, prepares replies, looks for risks. A line is a
thread, and one error nobody expected (a database that was locked for a moment) ends it for good: the pages go on working, no mail is read
any more, and nothing says so. Once a minute this module looks at each of them:

  * a line that ended by itself is started again with its own `start`, at most `MOST_AGAIN` times in an hour, and that is written down;
  * what cannot be started again here (the reading of papers) and what keeps stopping is a problem;
  * so is a mailbox nobody has read for `MAIL_QUIET`, and what the server's keeper wrote down (`scripts/server_keeper.py`: an old or failed
    backup, a full disk).

`state()` tells it to an administrator (`api/running.py`, Administration and the menu's foot): fixed words, times and counts, no document.

NEVER TWICE AT ONCE. The line that hands out the TQ and CFC preparations keeps its list of what is being prepared in its own memory. While a
preparation it handed out is still at work (`workers`) it is not started again, or the same reply would be written twice side by side. A
line that does its jobs itself died with its job in hand: that job is released first (`recover`), as at a start of the server.

ENDED BY ITSELF is: its module still holds the thread, the thread is dead, and nobody asked it to stop (`_stop`). A line that was never
started, or whose own `start` declines, because its switch is off or no mailbox is connected, is no problem.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from importlib import import_module
from typing import Any

from .config import settings
from .db import connect

log = logging.getLogger("uvicorn.error")

EVERY = 60.0
MOST_AGAIN = 5
HOUR = 3600.0
MAIL_QUIET = timedelta(
    minutes=30
)  # twice the longest wait of `gmail_sync` while Google is away
KEEPER_QUIET = timedelta(minutes=10)  # it looks every minute
NOT_FINISHED = "The last backup did not finish."


@dataclass
class Line:
    module: str
    words: str
    start: str = "start"
    #: The function that releases a job left in hand. Only for a line that works on one thread: nothing of it is alive then.
    recover: str | None = None
    #: The name of the threads it hands its jobs to.
    workers: str | None = None
    again: list[float] = field(default_factory=list)
    #: The dead thread for which `start` declined: nothing to do now, so no problem.
    not_wanted: threading.Thread | None = None

    def ended(self) -> bool:
        module = import_module(f"app.{self.module}")
        thread = module._thread
        return (
            thread is not None and not thread.is_alive() and not module._stop.is_set()
        )

    def declined(self) -> bool:
        """Its own `start` said there is nothing to do. It is asked again every round: a mailbox can come back."""
        return import_module(f"app.{self.module}")._thread is self.not_wanted

    def still_working(self) -> bool:
        return self.workers is not None and any(
            t.name == self.workers for t in threading.enumerate()
        )

    def start_again(self) -> None:
        module = import_module(f"app.{self.module}")
        dead = module._thread
        self.again = [*self.lately(), time.time()]  # a try that fails counts too
        if self.recover:
            getattr(module, self.recover)()
        getattr(module, self.start)()
        if module._thread is dead:
            self.again.pop()
            self.not_wanted = dead
            return
        log.warning(
            "a background job had stopped and was started again: %s", self.module
        )

    def lately(self) -> list[float]:
        return [t for t in self.again if time.time() - t < HOUR]


LINES = (
    Line("gmail_sync", "Reading the mailbox"),
    Line(
        "gmail_import_jobs",
        "Bringing e-mails into the app",
        recover="recover_interrupted",
    ),
    Line(
        "technical_query_jobs",
        "Preparing the TQ and CFC replies",
        workers="technical-query-prepare",
    ),
    Line(
        "technical_query_check_mail", "Sending finished replies to the review address"
    ),
    Line("risks", "Looking for risks", "start_background_detection"),
    Line("morning", "The morning reading"),
    Line(
        "chat_contract_jobs",
        "Reading a whole contract for Chat",
        recover="recover_interrupted",
    ),
    Line("citations_ahead", "Finding the standards that papers name"),
)

_stop = threading.Event()
_thread: threading.Thread | None = None


def look() -> None:
    """One round: what ended by itself is started again."""
    for line in LINES:
        if _stop.is_set():
            return
        try:
            if (
                line.ended()
                and len(line.lately()) < MOST_AGAIN
                and not line.still_working()
            ):
                line.start_again()
        except Exception as exc:  # noqa: BLE001 - one line's trouble never keeps the others from being looked at
            log.warning(
                "a background job could not be started again: %s (%s)",
                line.module,
                type(exc).__name__,
            )


def _loop() -> None:
    while not _stop.wait(EVERY):
        look()


def start() -> None:
    global _thread
    if settings.startup_warmup and (_thread is None or not _thread.is_alive()):
        _stop.clear()
        _thread = threading.Thread(target=_loop, daemon=True, name="background-watch")
        _thread.start()


def stop() -> None:
    """At the server's end, before the lines themselves are stopped: a round under way ends first, so it starts nothing afterwards."""
    _stop.set()
    if _thread is not None and _thread.is_alive():
        _thread.join(timeout=5)


# ------------------------------------------------------------------ what is told


def _since(at: Any, now: datetime) -> timedelta | None:
    try:
        then = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return None
    return now - (then if then.tzinfo else then.replace(tzinfo=UTC))


def _long(time_: timedelta) -> str:
    minutes = int(time_.total_seconds() // 60)
    if minutes < 120:
        return f"{minutes} minutes"
    return f"{minutes // 60} hours" if minutes < 2880 else f"{minutes // 1440} days"


def _jobs(_now: datetime) -> list[str]:
    found = []
    for line in LINES:
        if line.ended() and not line.declined():
            if len(line.lately()) >= MOST_AGAIN:
                what = "stopped, and it stops again each time it is started."
            elif line.still_working():
                what = "stopped. It is started again when the replies in hand are done."
            else:
                what = "stopped. It is started again within a minute."
            found.append(f"{line.words}: {what}")
    return found


def _papers(_now: datetime) -> list[str]:
    from . import ingest

    worker = ingest.get_worker()
    reasons = worker.status()["stalled_reasons"]
    if not reasons:
        return []
    if "worker_not_running" in reasons:
        return ["Reading new papers: stopped. Restart the app."]
    if "review_lane_not_running" in reasons:
        return ["Reviews: stopped. Restart the app."]
    return ["Reading papers or a review: no progress for a while."]


def _mail(now: datetime) -> list[str]:
    from . import gmail_sync

    if not gmail_sync.enabled():
        return []
    rows = (
        connect()
        .execute(
            "SELECT connection_state, connected_at, MAX(COALESCE(last_checked_at, ''), updated_at) AS looked FROM gmail_mailboxes"
        )
        .fetchall()
    )
    found = []
    newest = max(
        (r["connected_at"] for r in rows if r["connection_state"] == "active"),
        default="",
    )
    # one that a mailbox connected later has taken the place of is no news
    if any(
        r["connection_state"] in ("revoked", "error") and r["connected_at"] > newest
        for r in rows
    ):
        found.append(
            "A mailbox is not read any more. The person who connected it can connect it again on the TQ and CFC page."
        )
    quiet = [
        q
        for r in rows
        if r["connection_state"] == "active"
        and (q := _since(r["looked"], now)) is not None
        and q > MAIL_QUIET
    ]
    if quiet:
        found.append(f"The mailbox has not been read for {_long(max(quiet))}.")
    return found


def _kept(name: str) -> dict[str, Any]:
    try:
        value = json.loads(
            (settings.data_dir / "server_keeper" / name).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _keeper(now: datetime) -> list[str]:
    seen = _kept("watch.json")
    quiet = _since(seen.get("at"), now)
    if quiet is None:
        return []  # not used on this computer
    if quiet > KEEPER_QUIET:
        return [
            f"The program that starts the app again after a stop has not looked for {_long(quiet)}."
        ]
    kept = [str(p) for p in seen.get("problems") or []]
    return [
        NOT_FINISHED  # the keeper names the step and the kind of error, for the log
        if p.startswith("backup: the last one failed")
        else f"{p[:1].upper()}{p[1:]}."
        for p in kept
        if p.startswith(("backup:", "disk:"))
    ]


def _backup() -> str:
    made = _kept("backup.json")
    if not made.get("at"):
        return "The backup of every night is not switched on for this computer."
    if made.get("failed"):
        return NOT_FINISHED
    return "The last backup was made and checked."


def state(now: datetime | None = None) -> dict[str, Any]:
    """What an administrator should know. A part that cannot be looked at is a problem itself, never a silent "all is well"."""
    now = now or datetime.now(UTC)
    problems: list[str] = []
    parts: tuple[tuple[str, Callable[[datetime], list[str]]], ...] = (
        ("The background jobs", _jobs),
        ("The reading of papers", _papers),
        ("The mailbox", _mail),
        ("The keeper", _keeper),
    )
    for words, part in parts:
        try:
            problems += part(now)
        except Exception as exc:  # noqa: BLE001 - said as a problem, named by its class in the log
            log.warning("the state of a job could not be read (%s)", type(exc).__name__)
            problems.append(f"{words}: could not be looked at.")
    return {
        "problems": problems,
        "started_again": [
            {
                "what": line.words,
                "times": len(times),
                "last": datetime.fromtimestamp(times[-1], UTC).isoformat(
                    timespec="seconds"
                ),
            }
            for line in LINES
            if (times := line.lately()) and not line.ended()
        ],
        "backup": _backup(),
        "backup_at": _kept("backup.json").get("at"),
    }
