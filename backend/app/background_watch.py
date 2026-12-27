"""A STOPPED JOB IS SEEN, SAID AND STARTED AGAIN (owner, 27 Dec 2026).

The app does much of its work on lines of its own beside the pages: it reads the mailbox, prepares replies, looks for risks. A line is a
thread, and one error nobody expected (a database that was locked for a moment) ends it for good: the pages go on working, no mail is read
any more, and nothing says so. Once a minute this module looks at each of them:

  * a line that ended by itself is started again with its own `start`, at most `MOST_AGAIN` times in an hour, and that is written down;
  * what cannot be started again here (the reading of papers) and what keeps stopping is a problem;
  * so is a mailbox nobody has read for `MAIL_QUIET`, and what the server's keeper wrote down (`scripts/server_keeper.py`: an old or failed
    backup, a full disk).

`state()` tells it to an administrator (`api/running.py`, Administration and the menu's foot): fixed words, times and counts, no document.

ENDED BY ITSELF is: its module still holds the thread, the thread is dead, and nobody asked it to stop (`_stop`). A line that was never
started, because its switch is off or no mailbox is connected, is no problem.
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


@dataclass
class Line:
    module: str
    words: str
    start: str = "start"
    again: list[float] = field(default_factory=list)

    def ended(self) -> bool:
        module = import_module(f"app.{self.module}")
        thread = module._thread
        return (
            thread is not None and not thread.is_alive() and not module._stop.is_set()
        )

    def start_again(self) -> None:
        getattr(import_module(f"app.{self.module}"), self.start)()

    def lately(self) -> list[float]:
        return [t for t in self.again if time.time() - t < HOUR]


LINES = (
    Line("gmail_sync", "Reading the mailbox"),
    Line("gmail_import_jobs", "Bringing e-mails into the app"),
    Line("technical_query_jobs", "Preparing the TQ and CFC replies"),
    Line(
        "technical_query_check_mail", "Sending finished replies to the review address"
    ),
    Line("risks", "Looking for risks", "start_background_detection"),
    Line("morning", "The morning reading"),
    Line("chat_contract_jobs", "Reading a whole contract for Chat"),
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
            if not line.ended() or len(line.lately()) >= MOST_AGAIN:
                continue
            line.again = [*line.lately(), time.time()]
            log.warning(
                "a background job had stopped and is started again: %s", line.module
            )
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
    _stop.set()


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
        if line.ended():
            found.append(
                f"{line.words}: stopped, and it stops again each time it is started."
                if len(line.lately()) >= MOST_AGAIN
                else f"{line.words}: stopped. It is started again within a minute."
            )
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
            "SELECT last_checked_at FROM gmail_mailboxes WHERE connection_state='active'"
        )
        .fetchall()
    )
    quiet = [
        q
        for r in rows
        if (q := _since(r["last_checked_at"], now)) is not None and q > MAIL_QUIET
    ]
    return [f"The mailbox was last read {_long(max(quiet))} ago."] if quiet else []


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
    return [
        f"{str(p)[:1].upper()}{str(p)[1:]}."
        for p in seen.get("problems") or []
        if str(p).startswith(("backup:", "disk:"))
    ]


def _backup() -> str:
    made = _kept("backup.json")
    if not made.get("at"):
        return "The backup of every night is not switched on for this computer."
    if made.get("failed"):
        return "The last backup did not finish."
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
                "times": len(line.lately()),
                "last": datetime.fromtimestamp(line.lately()[-1], UTC).isoformat(
                    timespec="seconds"
                ),
            }
            for line in LINES
            if line.lately()
        ],
        "backup": _backup(),
        "backup_at": _kept("backup.json").get("at"),
    }
