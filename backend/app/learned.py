"""What the assistant learned from people (owner, 25 Dec 2026: "it does not learn from your corrections yet").

A person who presses "No" on an answer of the analyst (`chat_analyst`) may write what is right. An administrator's correction is in use at once; anyone
else's waits until an administrator approves it. Later questions get the corrections in use as a person's word, apart from the papers: a figure that
stands only there is not "found", and a paper that says otherwise is named beside it. The answer shows which corrections it was given. Each is on one
list, with who wrote it and when, and can be taken back; nothing is deleted.

RIGHTS: a correction can repeat what its answer said, so it is given only where the person may see everything that answer rested on, and only where the
app may have those papers now. COUNTS never learn: they come from the records, and the record is what must be put right.

A person may also say how they like their answers. That is theirs alone, and it changes the words, never a fact, a warning or the form.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

from .config import settings
from .db import connect

log = logging.getLogger(__name__)

IN_USE, WAITS, TAKEN_BACK = "in use", "waits", "taken back"
LONGEST = 600
WAY_LONGEST = 300
#: given with one question: all while there are few, else the nearest by their words
GIVEN = 12
#: what may wait from one person at a time
WAITING_MOST = 20

_SMALL = frozenset(["the", "a", "an", "of", "in", "on", "to", "is", "are", "was", "were", "be", "what", "which", "who", "when", "where", "why", "how", "do", "does", "did", "we", "our", "us", "you", "your", "it", "this", "that", "and", "or", "for", "with", "from", "by", "at", "as", "not", "no", "can", "may", "must", "should", "have", "has", "had", "any", "all", "about", "there"])


class Refused(ValueError):
    """Plain words for the person."""


def enabled() -> bool:
    from . import chat_analyst

    return bool(settings.assistant_learning_enabled) and chat_analyst.enabled()


def _tables(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS assistant_lessons (id INTEGER PRIMARY KEY, message_id TEXT NOT NULL, question TEXT NOT NULL, said TEXT NOT NULL, rests_on TEXT NOT NULL, "
                 "state TEXT NOT NULL, made_by TEXT NOT NULL, made_at TEXT NOT NULL, changed_by TEXT, changed_at TEXT)")  # fmt: skip
    conn.execute("CREATE TABLE IF NOT EXISTS assistant_ways (user_key TEXT PRIMARY KEY, said TEXT NOT NULL, set_at TEXT NOT NULL)")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _clean(text: str, most: int) -> str:
    said = " ".join((text or "").encode("utf-8", "ignore").decode().split())
    if len(said) > most:
        raise Refused(f"Please keep it under {most} characters.")
    return said


def conversation_of(message_id: str) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT conversation_id FROM messages WHERE id=?", (message_id,)).fetchone()
    return row["conversation_id"] if row else None


def correct(conversation_id: str, message_id: str, said: str, *, user_id: str | None, is_admin: bool) -> dict[str, Any]:
    """Keep what a person says is right about one answer. The caller has checked that the conversation is theirs."""
    from . import chat_analyst

    text = _clean(said, LONGEST)
    if len(text) < 5:
        raise Refused("Write in a few words what is right.")
    with connect() as conn:
        _tables(conn)
        row = conn.execute("SELECT ordinal, payload FROM messages WHERE id=? AND conversation_id=? AND role='assistant'", (message_id, conversation_id)).fetchone()
        payload = json.loads(row["payload"] or "{}") if row else {}
        if not payload.get("analysis"):
            raise Refused("Only an answer the AI wrote can be corrected here. A count comes from the app's records: correct the record itself.")
        asked = conn.execute("SELECT text FROM messages WHERE conversation_id=? AND role='user' AND ordinal<? ORDER BY ordinal DESC LIMIT 1", (conversation_id, row["ordinal"])).fetchone()
        rests = json.dumps({"context_document_ids": sorted(chat_analyst._papers(payload)), "analysis": {"given": payload["analysis"].get("given") or []}})
        me, now, state = user_id or "", _now(), IN_USE if is_admin else WAITS
        # said again about the same answer: the newer words stand; approved ones stay in use until the newer ones are approved
        conn.execute("UPDATE assistant_lessons SET state=?, changed_by=?, changed_at=? WHERE message_id=? AND made_by=? AND state IN (?,?)", (TAKEN_BACK, me, now, message_id, me, WAITS, state))
        if state == WAITS and conn.execute("SELECT COUNT(*) n FROM assistant_lessons WHERE made_by=? AND state=?", (me, WAITS)).fetchone()["n"] >= WAITING_MOST:
            raise Refused("Many of your corrections still wait for an administrator. Please ask them to look first.")
        new = conn.execute("INSERT INTO assistant_lessons(message_id, question, said, rests_on, state, made_by, made_at) VALUES (?,?,?,?,?,?,?)",
                           (message_id, (asked["text"] or "")[:500] if asked else "", text, rests, state, me, now)).lastrowid  # fmt: skip
    return {"id": int(new or 0), "state": state}


def change(lesson_id: int, state: str, *, user_id: str | None, is_admin: bool) -> bool:
    """An administrator puts one in use or takes it back; its writer may take it back. False: there is none this person may change."""
    if state not in (IN_USE, TAKEN_BACK) or (state == IN_USE and not is_admin):
        return False
    with connect() as conn:
        _tables(conn)
        row = conn.execute("SELECT made_by, message_id FROM assistant_lessons WHERE id=?", (lesson_id,)).fetchone()
        if row is None or not (is_admin or row["made_by"] == (user_id or "")):
            return False
        if state == IN_USE:  # one word of a person about one answer
            conn.execute("UPDATE assistant_lessons SET state=?, changed_by=?, changed_at=? WHERE message_id=? AND made_by=? AND state=? AND id<>?", (TAKEN_BACK, user_id or "", _now(), row["message_id"], row["made_by"], IN_USE, lesson_id))
        conn.execute("UPDATE assistant_lessons SET state=?, changed_by=?, changed_at=? WHERE id=?", (state, user_id or "", _now(), lesson_id))
    return True


def _names(conn) -> dict[str, str]:
    return {r["id"]: r["display_name"] for r in conn.execute("SELECT id, display_name FROM users")}


def shown(scope) -> dict[str, Any]:
    """The list for the screen: an administrator sees all, anyone else their own."""
    with connect() as conn:
        _tables(conn)
        rows = conn.execute("SELECT * FROM assistant_lessons ORDER BY state=? DESC, id DESC", (WAITS,)).fetchall()
        names = _names(conn)
    me = scope.user_id or ""
    return {"on": enabled(), "may_approve": scope.is_admin, "way": way(me),
            "lessons": [{"id": r["id"], "question": r["question"], "said": r["said"], "state": r["state"], "by": names.get(r["made_by"]), "mine": r["made_by"] == me, "at": r["made_at"], "changed_at": r["changed_at"]}
                        for r in rows if scope.is_admin or r["made_by"] == me][:200]}  # fmt: skip


def way(user_key: str | None) -> str:
    with connect() as conn:
        _tables(conn)
        row = conn.execute("SELECT said FROM assistant_ways WHERE user_key=?", (user_key or "",)).fetchone()
    return row["said"] if row else ""


def set_way(said: str, user_key: str | None) -> None:
    text = _clean(said, WAY_LONGEST)
    with connect() as conn:
        _tables(conn)
        conn.execute("INSERT INTO assistant_ways(user_key, said, set_at) VALUES (?,?,?) ON CONFLICT(user_key) DO UPDATE SET said=excluded.said, set_at=excluded.set_at", (user_key or "", text, _now()))


def _words(text: str) -> frozenset[str]:
    return frozenset(w[:6] for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _SMALL and (len(w) > 2 or w.isdigit()))


def for_question(question: str, *, user_id: str | None, is_admin: bool, readable: frozenset[str], files: frozenset[str], every: bool = False) -> tuple[list[dict[str, Any]], frozenset[str], frozenset[str]]:
    """(the corrections in use that bear on the question, the papers and the contractor questions their answers rested on). `files`: attachments given
    with the words of their own question."""
    from . import chat_analyst

    if not enabled():
        return [], frozenset(), frozenset()
    with connect() as conn:
        _tables(conn)
        rows = conn.execute("SELECT id, question, said, rests_on, made_at FROM assistant_lessons WHERE state=? ORDER BY id DESC LIMIT 500", (IN_USE,)).fetchall()
    asked = _words(question)
    near = sorted(rows, key=lambda r: -len(asked & _words(f"{r['question']} {r['said']}")))  # the newest first among equals
    if len(rows) > GIVEN and not every:
        near = [r for r in near if asked & _words(f"{r['question']} {r['said']}")]
    out, papers, given = [], set(), set()
    for r in near:
        rests = json.loads(r["rests_on"])
        behind = frozenset(rests["context_document_ids"])
        if not chat_analyst.still_open(rests, user_id=user_id, is_admin=is_admin, readable=readable) or chat_analyst._refused(behind - files):
            continue
        out.append({"id": r["id"], "question": r["question"], "said": r["said"], "day": r["made_at"][:10]})
        papers |= behind
        given |= set(rests["analysis"]["given"])
        if len(out) == GIVEN and not every:
            break
    return out, frozenset(papers), frozenset(given)


def in_use(**rights) -> int:
    """How many corrections in use this person may see the ground of. A fault here never costs the answer it stands beside."""
    try:
        return len(for_question("", every=True, **rights)[0])
    except Exception as exc:  # noqa: BLE001
        log.warning("learned: not counted (%s)", type(exc).__name__)
        return 0


def beside(question: str, *, user_id: str | None, **rights) -> tuple[list[dict[str, Any]], frozenset[str], frozenset[str], str]:
    """`for_question` and this person's own way. A help for the answer, never its condition: a fault here leaves the answer without them."""
    try:
        return (*for_question(question, user_id=user_id, **rights), way(user_id) if enabled() else "")
    except Exception as exc:  # noqa: BLE001
        log.warning("learned: not given (%s)", type(exc).__name__)
        return [], frozenset(), frozenset(), ""


#: words of nearly every question here: two of them shared say nothing
_EVERYWHERE = _words("contract contractor company project KJO paper papers document question answer reply says gives needs days page clause")


def bearing_on(lessons: list[dict[str, Any]], answered: str) -> list[dict[str, Any]]:
    """Of the corrections given, the ones to show under the answer: those that share two telling words, or a number of two figures, with the question and its answer. All, when
    the answer says it rests on one and none is found this way. (Trial, 25 Dec 2026: a word on forklifts stood under an answer on insurance.)"""
    words = _words(answered) - _EVERYWHERE

    def figures(text: str) -> frozenset[str]:
        return frozenset(n for n in re.findall(r"\d{2,}", text) if not re.fullmatch(r"(?:19|20)\d\d", n))  # a year is in every paper

    def bears(x: dict[str, Any]) -> bool:
        own = _words(f"{x['question']} {x['said']}") - _EVERYWHERE
        return len(words & own) >= min(2, max(1, len(own) // 2)) or bool(figures(answered) & figures(x["said"]))

    return [x for x in lessons if bears(x)] or (lessons if re.search(r"(?i)\b(?:as corrected|corrected (?:on|by)|a person\W?s word)\b", answered) else [])


def as_way(way: str) -> str:
    """A person's way as the reader is told it. "Short" alone changed nothing (214 words against 217, trial of 25 Dec 2026), so it gets its measure."""
    short = re.search(r"(?i)\b(?:short(?:er|ly)?|brief(?:er|ly)?|concise(?:ly)?|few(?:er)? words|less (?:text|words))\b", way) and not re.search(r"(?i)(?:\b(?:not|never|less|too|avoid|no|without)|n[\u2019']t|\bdont)\s+(?:\w+\s+){0,2}(?:short|brief|concise)", way)
    first = ". What this person wants first is in the headline; when the papers do not give it, the headline says so" if re.search(r"(?i)\bfirst\b", way) else ""
    return way + first + (". SHORT means here: a headline of at most 20 words, at most 2 cards (in a summary of several papers still one for each) of at most 14 words, \"why\" empty, "
                  "\"decide\" only when there is a decision to make, \"against\" at most 20 words, \"limits\" at most 15. A warning that could change the decision always stays." if short else "")


def as_told(lessons: list[dict[str, Any]]) -> str:
    return "\n".join(f"- ({x['day']}) asked: \u201c{x['question']}\u201d; the person says: {x['said']}" for x in lessons)
