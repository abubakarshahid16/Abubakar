"""WHERE A LETTER STANDS IN THE OFFICE (owner, 28 Dec 2026): the seven steps between receiving a contractor's letter and issuing the reply.

A step moves by itself where the app can know it happened: the letter is registered (1), the reply is being prepared (4: "reply needed" is yes,
or a text is written), the words are approved (5), the signed reply is loaded and linked (6). What happens outside the app (forwarded to the
project team, signed, issued) a person marks. A person can always correct a step, also backwards: what a person set stands until something
NEW happens that reaches a FURTHER step than the app had seen when they set it. Every change by a person is in the letter's history with who and when. Nothing here sends anything.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

STEPS = {
    1: "Received",
    2: "In evaluation, document control",
    3: "In evaluation, project team",
    4: "Preparing the reply",
    5: "Under signature",
    6: "Signed reply received",
    7: "Reply issued",
}
#: A letter set aside: a cancelled or duplicate one is closed, one on hold is never counted late.
ASIDE = {"hold": "On hold", "cancelled": "Cancelled", "duplicate": "Duplicate"}
NOTE_MAX = 300

SCHEMA = """
CREATE TABLE IF NOT EXISTS letter_stages (
    letter TEXT PRIMARY KEY, step INTEGER, seen_then INTEGER, aside TEXT, reply_needed INTEGER, next_date TEXT, note TEXT, set_by TEXT, set_at TEXT NOT NULL
);
"""


def ensure(conn) -> None:
    conn.executescript(SCHEMA)


def _tabled(conn, name: str) -> bool:
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def kept(conn) -> dict[str, dict[str, Any]]:
    """What a person set, by letter."""
    if not _tabled(conn, "letter_stages"):
        return {}
    return {r["letter"]: dict(r) for r in conn.execute("SELECT * FROM letter_stages")}


def events(conn) -> dict[str, int]:
    """{letter: the furthest step its own texts reached}: written 4, approved 5."""
    if not _tabled(conn, "letter_replies"):
        return {}
    # the newest text of each letter alone: an approval of an older text says nothing of the one that replaced it
    rows = conn.execute("SELECT letter, kind, approved_at, MAX(version) FROM letter_replies GROUP BY letter")
    return {r["letter"]: 5 if r["approved_at"] else 4 for r in rows if r["kind"] != "check"}


def log_step(said: str | None) -> int | None:
    """The number a log's stage cell begins with ("5. Under Sign")."""
    m = re.match(r"\s*([1-7])\s*[.)\-:]", said or "")
    return int(m[1]) if m else None


def step_of(mine: dict[str, Any], seen: int, logged: int | None) -> int:
    """The step shown: what a person set, unless the app has since seen something further; else the furthest of the log, the app and "received"."""
    if mine.get("step"):
        return seen if seen > max(mine["step"], mine.get("seen_then") or 0) else mine["step"]
    return max(1, logged or 1, seen)


def set_for(conn, letter: str, actor: str | None, now: str, change: dict[str, Any], seen: int = 0) -> list[str]:
    """Keep what a person changed; only the keys given are touched. Returns the lines for the history. Raises ValueError with a plain reason."""
    ensure(conn)
    old = conn.execute("SELECT * FROM letter_stages WHERE letter=?", (letter,)).fetchone()
    new = dict(old) if old else dict.fromkeys(("step", "seen_then", "aside", "reply_needed", "next_date", "note"))
    said: list[str] = []
    if "step" in change:
        step = change["step"]
        if step is not None and step not in STEPS:
            raise ValueError("this step is not known")
        new["step"], new["seen_then"] = step, seen
        said.append(f"step: {STEPS[step]}" if step else "step: as the app sees it")
    if "aside" in change:
        aside = change["aside"] or None
        if aside is not None and aside not in ASIDE:
            raise ValueError("this is not known")
        new["aside"] = aside
        said.append(f"set aside: {ASIDE[aside].lower()}" if aside else "no longer set aside")
    if "reply_needed" in change:
        needed = change["reply_needed"]
        new["reply_needed"] = None if needed is None else int(bool(needed))
        said.append("reply needed: " + ("not decided" if needed is None else "yes" if needed else "no"))
    if "next_date" in change:
        day = (change["next_date"] or "").strip() or None
        if day:
            try:
                day = date.fromisoformat(day).isoformat()
            except ValueError as exc:
                raise ValueError("the date is not a date") from exc
        new["next_date"] = day
        said.append(f"next date: {day or 'none'}")
    if "note" in change:
        note = " ".join((change["note"] or "").split())
        if len(note) > NOTE_MAX:
            raise ValueError(f"a note has at most {NOTE_MAX} letters")
        new["note"] = note or None
        said.append(f"note: {note or 'removed'}")
    if said:
        conn.execute(
            "INSERT OR REPLACE INTO letter_stages(letter,step,seen_then,aside,reply_needed,next_date,note,set_by,set_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (letter, new["step"], new["seen_then"], new["aside"], new["reply_needed"], new["next_date"], new["note"], actor, now),
        )
    return said


def history(conn, letter: str) -> list[dict[str, Any]]:
    """What happened to one letter, the newest first, with who did it."""
    if not _tabled(conn, "letter_history"):
        return []
    rows = conn.execute(
        "SELECT h.what, h.set_at, u.display_name AS by_name FROM letter_history h LEFT JOIN users u ON u.id = h.set_by WHERE h.letter=? ORDER BY h.id DESC LIMIT 100",
        (letter,),
    )
    return [{"what": r["what"], "at": r["set_at"], "by": r["by_name"]} for r in rows]

