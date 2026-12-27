"""EVERY MORNING BY ITSELF (owner, 25 Dec 2026: how is the business insight updated every day?). Once a day, from 07:00 PKT on, the server looks for
public news (`project_news`) and has the Dashboard's two readings made again (`assistant_today`: what to decide today, then money and risk), one
after the other, in the name of the administrator who had the last one made, with that person's rights and the same checks as a press.

It keeps Claude's use low: a reading is made again only when a contractor question or a paper came in or changed since the last one, when the day
it wants its step done by is over (`_day_passed`), or when it is older than `STALE` days; else the page says that nothing changed. A computer that slept at seven does it when it wakes. What fails is tried
`TRIES` times that day, an hour apart, is said on the page, and leaves the last good reading with its own time."""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

from . import (
    access,
    assistant_today,
    chat_analyst,
    chat_model,
    money_terms,
    project_news,
)
from .config import settings
from .db import connect

log = logging.getLogger(__name__)

#: The owner's own clock; the pages show Saudi time (07:00 there is 05:00 on the page).
PKT = timezone(timedelta(hours=5))
HOUR = 7
TRIES, AGAIN = 3, timedelta(hours=1)
#: A reading speaks of today: days pass also when no record changes.
STALE = 3
POLL = 60.0
#: A reading that never ends holds up nothing but this line.
LONGEST = 20 * 60.0

DONE, SAME, TROUBLE = "done", "same", "trouble"
#: Noted before a part begins, so a restart in the middle has used one of the tries.
BEGUN = "begun"
CUT_OFF = timedelta(hours=1)
#: So long the AI may still be connecting before the page says that it is away (after a restart of the app it is, for some minutes).
CONNECTING = timedelta(minutes=30)
_away_since: datetime | None = None
_stop = threading.Event()
_thread: threading.Thread | None = None


def _tables(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS morning_runs (id INTEGER PRIMARY KEY, day TEXT NOT NULL, part TEXT NOT NULL, at TEXT NOT NULL, ended TEXT NOT NULL)")


def _runs(day: date, part: str) -> list[dict[str, Any]]:
    with connect() as conn:
        _tables(conn)
        return [dict(r) for r in conn.execute("SELECT at, ended FROM morning_runs WHERE day=? AND part=? ORDER BY id", (day.isoformat(), part))]


def _note(day: date, part: str, ended: str, now: datetime) -> int:
    with connect() as conn:
        _tables(conn)
        return int(conn.execute("INSERT INTO morning_runs(day, part, at, ended) VALUES (?,?,?,?)", (day.isoformat(), part, now.astimezone(UTC).isoformat(timespec="seconds"), ended)).lastrowid or 0)


def _over(run: int, ended: str | None, now: datetime) -> None:
    """How it ended; None: there was nothing to do, so nothing is noted."""
    with connect() as conn:
        if ended is None:
            conn.execute("DELETE FROM morning_runs WHERE id=?", (run,))
        else:
            conn.execute("UPDATE morning_runs SET ended=?, at=? WHERE id=?", (ended, now.astimezone(UTC).isoformat(timespec="seconds"), run))


def due(part: str, now: datetime) -> bool:
    here = now.astimezone(PKT)
    if here.hour < HOUR:
        return False
    runs = _runs(here.date(), part)
    if not runs:
        return True
    return runs[-1]["ended"] in (TROUBLE, BEGUN) and len(runs) < TRIES and now - datetime.fromisoformat(runs[-1]["at"]) >= AGAIN


def person(table: str = assistant_today.TABLE) -> access.AccessScope | None:
    """The administrator the readings are made for: who had the last one made; with none yet, the one who signed in last. Their rights of now."""
    if settings.auth_mode == access.AUTH_DISABLED:
        return access.unrestricted_scope()
    with connect() as conn:
        assistant_today._create(conn, table)
        last = conn.execute(f"SELECT c.owner_user_id AS id FROM {table} t JOIN messages m ON m.id = t.message_id JOIN conversations c ON c.id = m.conversation_id ORDER BY t.id DESC LIMIT 1").fetchone()
        active = [r["id"] for r in conn.execute("SELECT id FROM users WHERE is_active = 1 ORDER BY last_login_at IS NULL, last_login_at DESC")]
    for who in dict.fromkeys([last["id"] if last else None, *active]):
        if who in active and assistant_today.allowed(scope := access.scope_for_user(who)):
            return scope
    return None


def _away(about: assistant_today.Fixed, now: datetime) -> bool:
    """Is the AI away? Then no try is used: the line looks again every minute and makes the reading when it is back (live, 25 Dec 2026: tried
    in the minute after a restart, and a red box stood there until somebody pressed)."""
    global _away_since
    if chat_model.unavailable_words() != chat_model.APP_AWAY_WORDS:
        _away_since = None
        return False
    _away_since = _away_since or now
    if now - _away_since >= CONNECTING and not about.busy():
        about.failed = about.failed or assistant_today.AWAY  # what went wrong before stays said
    return True


def _day_passed(since: dict[str, Any]) -> bool:
    """The day the reading wants its step done by was still to come when it was made, and is over now: "by today, 26 December" stood on the
    Dashboard on the 27th (live, 27 Dec 2026). A day already over when it was made says nothing of its age."""
    from .technical_query_inbox import SAUDI

    made = datetime.fromisoformat(since["at"]).astimezone(SAUDI).date()
    days = [d for d in chat_analyst.days_in(since["by"]) if d >= made]
    return bool(days) and max(days) < datetime.now(SAUDI).date()


def _reading(about: assistant_today.Fixed, now: datetime) -> str | None:
    """One reading, when something changed; None: there is nobody to make it for."""
    from . import technical_queries

    if technical_queries.enabled():
        technical_queries.ensure_ready()
    if (scope := person()) is None:
        return None
    since = assistant_today.since(scope, about)
    if since and not since["questions"] and not since["papers"] and not _day_passed(since) and now - datetime.fromisoformat(since["at"]) < timedelta(days=STALE):
        return SAME
    if _away(about, now):
        return None
    assistant_today.start(scope, about)
    if about.running is not None:
        end = time.monotonic() + LONGEST
        while about.running.is_alive() and time.monotonic() < end and not _stop.wait(0.2):
            pass
        if about.running.is_alive():
            return TROUBLE
    return TROUBLE if about.failed else DONE


def _news(_now: datetime) -> str | None:
    if not project_news.words() or not project_news.enabled():
        return None
    return TROUBLE if project_news.look() else DONE


PARTS = {"news": _news, assistant_today.TABLE: lambda now: _reading(assistant_today.TODAY, now), money_terms.READING.table: lambda now: _reading(money_terms.READING, now)}


def run_once(now: datetime | None = None) -> list[str]:
    """Whatever is due now, one after the other. What there is nobody or nothing for is asked again at the next look and noted nowhere."""
    did = []
    for part, make in PARTS.items():
        now_ = now or datetime.now(UTC)
        if _stop.is_set() or not due(part, now_):
            continue
        day = now_.astimezone(PKT).date()
        run = _note(day, part, BEGUN, now_)
        try:
            ended = make(now_)
        except Exception as exc:  # noqa: BLE001 - the other parts go on; named by its class
            log.warning("morning: %s failed (%s)", part, type(exc).__name__)
            ended = TROUBLE
        if _stop.is_set():
            break
        _over(run, ended, now or datetime.now(UTC))
        if ended is not None:
            did.append(f"{part}: {ended}")
    return did


def mend(now: datetime | None = None) -> None:
    """A reading that says "the AI is not connected" (a press, or a long absence) is made by itself once the AI is back; when nothing changed since
    the last good one, the words go away. Nobody has to press again (owner's screen, 25 Dec 2026)."""
    global _away_since
    if chat_model.unavailable_words() == chat_model.APP_AWAY_WORDS:
        return
    _away_since = None  # the next absence is counted from its own start
    now_ = now or datetime.now(UTC)
    for about in (assistant_today.TODAY, money_terms.READING):
        if about.failed == assistant_today.AWAY and not about.busy() and not _stop.is_set() and _reading(about, now_) == SAME:
            about.failed = None


def last(part: str) -> dict[str, Any] | None:
    """How the newest morning run of this part went."""
    with connect() as conn:
        _tables(conn)
        rows = conn.execute("SELECT at, ended FROM morning_runs WHERE part=? ORDER BY id DESC LIMIT 5", (part,)).fetchall()
    for row in rows:
        if row["ended"] != BEGUN:
            return dict(row)
        if datetime.now(UTC) - datetime.fromisoformat(row["at"]) > CUT_OFF:
            return {"at": row["at"], "ended": TROUBLE}  # begun and never ended: the app was stopped in the middle
    return None


def enabled() -> bool:
    return bool(settings.assistant_morning_enabled) and bool(settings.startup_warmup)  # never in a test or a copy with its background jobs off


def _loop() -> None:
    while not _stop.wait(POLL):
        try:
            run_once()
            mend()
        except Exception as exc:  # noqa: BLE001 - the line goes on
            log.warning("morning: the line failed (%s)", type(exc).__name__)


def start() -> None:
    global _thread
    if enabled() and (_thread is None or not _thread.is_alive()):
        _stop.clear()
        _thread = threading.Thread(target=_loop, daemon=True, name="assistant-morning")
        _thread.start()


def stop() -> None:
    _stop.set()
