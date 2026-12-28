"""THE LETTERS OF THE PROJECT AND THEIR ANSWERS (owner, 25 Dec 2026: letters live on the TQ and CFC page, tracked, never answered by the app).

ITS OWN TABLES. A letter is never a row of `technical_queries`: no count, draft, approval or sending of a TQ or CFC can see it, and nothing
here writes a reply. A letter's file is an ordinary paper of the library; this module reads its number, dates and kind (`letter_reader`),
keeps the person's own Excel log beside it (`letter_log`) and says where each letter stands.

WHO WROTE IT is read from the numbers themselves: "<project>-<contractor>-<company>-L-<n>" comes to the company whose code begins the other
series. A letter whose side cannot be told is shown as such.

THE LINK to the answer: a number printed in the reply is a PROPOSAL until a person confirms it. A log line is the person's own record and counts
as confirmed. A reply still waiting for a signature answers nothing yet.

DAYS LATE count from the day the letter asks for, else from the log's own due date, and the row says which. The contract gives no reply time
for letters, so nothing here says "late by contract".

WHAT IS A LETTER: a paper that reads as one (`letter_reader.is_letter`), a line of the log, an e-mail kept with a letter, a reply a person
confirmed. These say which series of numbers are letters. A paper that only carries such a number in its name (a poor scan, an attachment)
counts, with what could be read of it, when its series is known; else it may be a drawing, and is named as unsure.

ACCESS (rule 5): a letter is shown only to who may open its file; one known only from the log, only to an administrator. What is not shown is
counted. Nothing is deleted: a link a person refuses is kept as refused.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import UTC, date, datetime
from itertools import pairwise
from typing import Any

from . import (
    access,
    correspondence_store,
    letter_reader,
    letter_stages,
    technical_queries,
)
from .db import connect

log_ = logging.getLogger(__name__)

IN, OUT = "in", "out"
OPEN, WRITTEN, CONFIRM, ANSWERED, CLOSED, NOTHING_ASKED = (
    "No reply yet",
    "Reply written, not sent",
    "Reply found, to confirm",
    "Answered",
    "Closed in the log",
    "No reply needed",
)
#: Still ours to work on. A written reply that is not sent is a list of its own (owner, 25 Dec 2026): not our
#: writing work, yet the contractor has no answer, so its days past the date are still counted.
WAITING = (OPEN, CONFIRM)
PROPOSED, CONFIRMED, REFUSED = "proposed", "confirmed", "refused"
NAME_MAX = 80
#: A gap this wide in the numbers is another series ("...-L-20001"), not a missing letter.
_GAP = 25
_SCHEMA = """
CREATE TABLE IF NOT EXISTS letter_files (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE, letter TEXT, is_letter INTEGER NOT NULL DEFAULT 0, facts TEXT, reader INTEGER NOT NULL, read_at TEXT NOT NULL,
    name TEXT, pictures INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_letter_files_letter ON letter_files(letter);
CREATE TABLE IF NOT EXISTS letter_log (letter TEXT PRIMARY KEY, facts TEXT NOT NULL, loaded_by TEXT, loaded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS letter_links (
    reply TEXT NOT NULL, letter TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN ('confirmed','refused')), set_by TEXT, set_at TEXT NOT NULL,
    PRIMARY KEY (reply, letter)
);
CREATE TABLE IF NOT EXISTS letter_choices (letter TEXT PRIMARY KEY, kind TEXT, person TEXT, set_by TEXT, set_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS letter_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, letter TEXT NOT NULL, what TEXT NOT NULL, set_by TEXT, set_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS letter_mail (
    mailbox_id TEXT NOT NULL, provider_message_id TEXT NOT NULL, thread_id TEXT, letter TEXT NOT NULL, subject TEXT, received_at TEXT,
    reference TEXT NOT NULL, body TEXT, left_out TEXT NOT NULL, raw_hash TEXT NOT NULL, raw_ref TEXT NOT NULL, kept_at TEXT NOT NULL, PRIMARY KEY (mailbox_id, provider_message_id)
);
"""
#: Raised when the reader changes what it reads: every file is then read again.
READER = 6
#: What a file's name must hold to be looked at; the reader then decides.
_NAMED = " OR ".join(f"n LIKE '%-{word}-%'" for word in ("L", "LTR", "LET"))


def ensure(conn) -> None:
    conn.executescript(_SCHEMA)
    held = {r["name"] for r in conn.execute("PRAGMA table_info(letter_files)")}
    if "pictures" not in held:  # a table made before the file's own name was kept
        conn.execute("ALTER TABLE letter_files ADD COLUMN name TEXT")
        conn.execute("ALTER TABLE letter_files ADD COLUMN pictures INTEGER NOT NULL DEFAULT 0")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def key(reference: str) -> str:
    """One identity for a number written with more or fewer zeros ("L-0001" and "L-00001")."""
    m = re.fullmatch(r"(.+-L-)(\d+)(-\d{2})?", reference.upper())
    return f"{m[1]}{int(m[2])}{m[3] or ''}" if m else reference.upper()


def _parts(letter: str) -> tuple[str, int]:
    m = re.fullmatch(r"(.+)-L-(\d+)(?:-\d{2})?", letter)
    return (m[1], int(m[2])) if m else (letter, 0)


def _of_the_project(letter: str) -> bool:
    """Three parts before the L, as the reader asks. An earlier reader kept standards' numbers too: their rows are passed over."""
    return _parts(letter)[0].count("-") >= 2


def _tables(conn) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='letter_files'"
        ).fetchone()
    )


# ------------------------------------------------------------------------------------------------------------- reading the files


def _facts(found: letter_reader.Letter) -> dict[str, Any]:
    return {
        "reference": found.reference,
        "subject": found.subject,
        "dated": found.dated.isoformat() if found.dated else None,
        "dated_said": found.dated_said,
        "date_doubt": found.date_doubt,
        "answers": list(found.answers),
        "mentions": list(found.mentions),
        "wanted": found.reply_wanted,
        "reply_by": found.reply_by.isoformat() if found.reply_by else None,
        "reply_by_said": found.reply_by_said,
        "soon": found.reply_soon,
        "kind": found.kind,
        "signs": list(found.signs),
    }


#: How much of a paper the app has read so far: more of it is a reason to look again.
_PAGES = "((SELECT COUNT(*) FROM pages p WHERE p.document_id = d.id) + (SELECT COUNT(*) FROM page_ocr o WHERE o.document_id = d.id))"


def note_file(document_id: str, name: str, actor: str | None) -> str | None:
    """A letter's file is in the library: it stands in the list from now on, under the name it came with (the library may hold the same file
    under another), whether or not it can be read later. A file so far known only as a question's attachment becomes a library paper.
    Returns another letter's number when the file already stands under that one."""
    named = letter_reader.numbers(name.replace("_", " "))
    if not named:
        return None
    technical_queries.ensure_ready()
    with connect() as conn:
        ensure(conn)
        technical_queries.mark_filed(conn, document_id, actor)
        kept = conn.execute("SELECT letter FROM letter_files WHERE document_id=?", (document_id,)).fetchone()
        if kept and kept["letter"] and not _of_the_project(kept["letter"]):
            conn.execute("UPDATE letter_files SET letter=NULL WHERE document_id=?", (document_id,))
        conn.execute(
            "INSERT INTO letter_files(document_id,letter,is_letter,facts,reader,read_at,name) VALUES (?,?,0,NULL,0,?,?)"
            " ON CONFLICT(document_id) DO UPDATE SET letter=excluded.letter, reader=0, name=excluded.name WHERE letter_files.letter IS NULL",
            (document_id, key(named[0]), now(), name),
        )
        held = conn.execute(
            "SELECT letter FROM letter_files WHERE document_id=?", (document_id,)
        ).fetchone()["letter"]
    return None if held == key(named[0]) else held


def for_register(conn, ids: set[str]) -> dict[str, dict[str, tuple[str, str]]]:
    """{document id: {field: (value, where)}}: a letter's own number, subject and date, for the Documents page, so both pages say the same.
    Reads only; the caller passes the papers the person may open and never puts these over a value a person or the register holds."""
    if not ids or not _tables(conn):
        return {}
    out = {}
    series = {_parts(x)[0] for x in _told(conn, _log_lines(conn))}
    for r in conn.execute("SELECT document_id, letter, facts FROM letter_files WHERE facts IS NOT NULL"):
        if r["document_id"] not in ids or _parts(r["letter"])[0] not in series:
            continue
        said = json.loads(r["facts"])
        dated = None if said["date_doubt"] else said["dated"]
        fields = {"number": said["reference"], "title": said["subject"], "date": dated}
        out[r["document_id"]] = {k: (v, "the letter itself (shown only, not stored)") for k, v in fields.items() if v}
    return out


def reads_as_letter(conn, document_id: str, name: str) -> bool:
    """Is this paper a letter by its name and its first pages? For one `read_files` has not come to yet. It raises when it cannot tell."""
    if not letter_reader.numbers(name.replace("_", " ")):
        return False
    pages = correspondence_store.page_texts(conn, document_id, 6)
    return letter_reader.is_letter(letter_reader.read("\n\f".join(pages), name))


def read_files() -> int:
    """Read the ready papers whose name carries a letter's number: those not read yet, and those that said nothing before the app had read
    their scanned pages. Returns how many were read; one that cannot be read is marked and never stops the others."""
    with connect() as conn:
        ensure(conn)
        todo = conn.execute(
            f"SELECT d.id, COALESCE(f.name, d.filename) AS n, {_PAGES} AS pictures"
            " FROM documents d LEFT JOIN letter_files f ON f.document_id = d.id WHERE d.status IN ('ready','no_searchable_content','failed','stopped')"
            f" AND ({_NAMED.replace('n LIKE', 'COALESCE(f.name, d.filename) LIKE')})"
            " AND (f.document_id IS NULL OR f.reader <> ? OR (f.is_letter = 0 AND f.pictures <>"
            f" {_PAGES}))",
            (READER,),
        ).fetchall()
    for doc in todo:
        named = letter_reader.numbers(doc["n"].replace("_", " "))
        with connect() as conn:
            found = None
            if named:
                try:
                    pages = correspondence_store.page_texts(conn, doc["id"], 6)
                    found = letter_reader.read("\n\f".join(pages), doc["n"])
                except Exception as exc:  # noqa: BLE001 - this one is listed as not read; the others go on
                    log_.warning("a letter could not be read (%s)", type(exc).__name__)
                    # what an earlier reader read stays; it is not asked again by this one
                    if conn.execute("UPDATE letter_files SET reader=?, pictures=? WHERE document_id=? AND facts IS NOT NULL", (READER, doc["pictures"], doc["id"])).rowcount:
                        continue
            # an attachment carries its letter's number in its name but has none of its own on the page
            sure = bool(found and letter_reader.is_letter(found))
            own = bool(found and found.reference and found.subject)
            letter = found.reference if own else named[0] if named else None
            conn.execute(
                "INSERT INTO letter_files(document_id,letter,is_letter,facts,reader,read_at,pictures) VALUES (?,?,?,?,?,?,?) ON CONFLICT(document_id)"
                " DO UPDATE SET letter=excluded.letter, is_letter=excluded.is_letter, facts=excluded.facts, reader=excluded.reader,"
                # read again by a newer reader: it keeps its place among the copies, or a stored reply would stand on another file
                " read_at=CASE WHEN letter_files.facts IS NULL THEN excluded.read_at ELSE letter_files.read_at END, pictures=excluded.pictures",
                (
                    doc["id"],
                    key(letter) if letter else None,
                    sure,
                    json.dumps(_facts(found)) if own else None,
                    READER,
                    now(),
                    doc["pictures"],
                ),
            )
    from . import admin_only_papers

    admin_only_papers.close_new_letters()  # in every round: one that could not be closed the last time is asked again
    return len(todo)


def load_log(rows: list, actor: str | None) -> int:
    """Keep the log's rows; a newer log replaces the line of the same letter, and a line it no longer has stays."""
    with connect() as conn:
        ensure(conn)
        lines: dict[str, dict] = {}
        for row in rows:
            facts = {
                "reference": row.reference,
                "subject": row.subject,
                "dated": row.dated.isoformat() if row.dated else None,
                "wanted": row.reply_wanted,
                "due": row.due.isoformat() if row.due else None,
                "by_whom": row.by_whom,
                "answers": list(row.answers),
                "replies": list(row.replies),
                "replied_on": row.replied_on.isoformat() if row.replied_on else None,
                "status": row.status,
                "stage": row.stage,
                "their_status": row.their_status,
                "sent_to": row.sent_to,
                "came_back": row.came_back,
            }
            # a letter with two lines: the later one goes before, but never empties what the first one says
            old = lines.get(key(row.reference), {})
            # a line that is cancelled or a duplicate never ends the live line of the same number
            if old and _log_says(facts, _DROPPED) != _log_says(old, _DROPPED):
                if _log_says(facts, _DROPPED):
                    facts, old = old, {}
                else:
                    old = {}
            lines[key(row.reference)] = {
                **facts,
                **{k: v for k, v in old.items() if facts[k] in (None, [])},
                "replies": list(
                    dict.fromkeys([*old.get("replies", []), *facts["replies"]])
                ),
            }
        for letter, facts in lines.items():
            conn.execute(
                "INSERT INTO letter_log(letter,facts,loaded_by,loaded_at) VALUES (?,?,?,?) ON CONFLICT(letter) DO UPDATE"
                " SET facts=excluded.facts, loaded_by=excluded.loaded_by, loaded_at=excluded.loaded_at",
                (letter, json.dumps(facts), actor, now()),
            )
    return len(lines)


# ------------------------------------------------------------------------------------------------------------- what a person decides


def known(conn, letter: str) -> bool:
    ensure(conn)
    return bool(
        conn.execute(
            "SELECT 1 FROM letter_files WHERE letter=? UNION SELECT 1 FROM letter_log WHERE letter=? UNION SELECT 1 FROM letter_mail WHERE letter=?",
            (letter, letter, letter),
        ).fetchone()
    )


def choose(
    letter: str,
    actor: str | None,
    *,
    kind: str | None = None,
    person: str | None = None,
) -> None:
    """A person sets the kind or the name; an empty name takes it away, kind "" goes back to what the app reads."""
    said = " ".join((person or "").split())
    if len(said) > NAME_MAX:
        raise ValueError(f"a name has at most {NAME_MAX} letters")
    if kind and kind not in letter_reader.KINDS:
        raise ValueError("this kind is not known")
    with connect() as conn:
        if not known(conn, letter):
            raise LookupError(letter)
        old = conn.execute(
            "SELECT kind, person FROM letter_choices WHERE letter=?", (letter,)
        ).fetchone()
        new = (
            old["kind"] if old and kind is None else kind or None,
            old["person"] if old and person is None else said or None,
        )
        conn.execute(
            "INSERT INTO letter_choices(letter,kind,person,set_by,set_at) VALUES (?,?,?,?,?) ON CONFLICT(letter) DO UPDATE"
            " SET kind=excluded.kind, person=excluded.person, set_by=excluded.set_by, set_at=excluded.set_at",
            (letter, *new, actor, now()),
        )
        _note(
            conn,
            letter,
            f"kind: {new[0] or 'as read'}"
            if kind is not None
            else f"person: {new[1] or 'none'}",
            actor,
        )


def _replies_in_app(conn) -> tuple[set[str], set[str]]:
    """(letters whose linked reply stands in the app as a file and is not shown as waiting, letters whose linked reply the log shows as sent)."""
    log = _log_lines(conn)
    rows = conn.execute(
        "SELECT k.letter, k.reply, EXISTS (SELECT 1 FROM letter_files f WHERE f.letter = k.reply AND f.is_letter = 1) AS filed FROM letter_links k WHERE k.state=?",
        (CONFIRMED,),
    ).fetchall()
    signed = {r["letter"] for r in rows if r["filed"] and not _reply_step(log.get(r["reply"], {}))}
    sent = {r["letter"] for r in rows if sent_by(log.get(r["reply"], {}).get("status")) and not _reply_step(log.get(r["reply"], {}))}
    return signed, sent


def _app_step(written: dict[str, int], signed: set[str], sent: set[str], mine: dict, line: dict, letter: str) -> int:
    """The furthest step that can be seen: issued (the log says so), signed reply loaded, words written or approved, reply needed."""
    if letter_stages.log_step(line.get("stage")) == 7 or line.get("replied_on") or letter in sent:
        return 7
    if letter in signed:
        return 6
    return max(written.get(letter, 0), 4 if mine.get("reply_needed") else 0)


def stage(letter: str, actor: str | None, change: dict) -> None:
    """A person marks where a letter stands: its step, set aside, reply needed, next date, note. Each change goes into its history."""
    with connect() as conn:
        if not known(conn, letter):
            raise LookupError(letter)
        letter_stages.ensure(conn)
        mine = letter_stages.kept(conn).get(letter, {})
        seen = _app_step(letter_stages.events(conn), *_replies_in_app(conn), mine, _log_lines(conn).get(letter, {}), letter)
        for line in letter_stages.set_for(conn, letter, actor, now(), change, seen):
            _note(conn, letter, line, actor)


def link(letter: str, reply: str, agreed: bool, actor: str | None) -> None:
    """A person confirms, makes or refuses the link between a letter and a reply."""
    with connect() as conn:
        if letter == reply or not known(conn, letter) or not known(conn, reply):
            raise LookupError(letter)
        if agreed and _parts(letter)[0] == _parts(reply)[0]:
            raise ValueError("a reply comes from the other side: this number is of the same series as the letter, so it was not linked")
        state = CONFIRMED if agreed else REFUSED
        conn.execute(
            "INSERT INTO letter_links(reply,letter,state,set_by,set_at) VALUES (?,?,?,?,?) ON CONFLICT(reply,letter) DO UPDATE"
            " SET state=excluded.state, set_by=excluded.set_by, set_at=excluded.set_at",
            (reply, letter, state, actor, now()),
        )
        _note(conn, letter, f"reply {reply}: {state}", actor)


def _note(conn, letter: str, what: str, actor: str | None) -> None:
    conn.execute(
        "INSERT INTO letter_history(letter,what,set_by,set_at) VALUES (?,?,?,?)",
        (letter, what, actor, now()),
    )


# ------------------------------------------------------------------------------------------------------------- the list


def sides(letters) -> dict[str, str]:
    """{series: in / out}. The company's code ends the contractor's series and begins its own."""
    series = {_parts(x)[0] for x in letters}
    company = {s.split("-")[-1] for s in series} & {s.split("-")[0] for s in series}
    out = {}
    for s in series:
        first, last = s.split("-")[0], s.split("-")[-1]
        if (first in company) != (last in company):
            out[s] = OUT if first in company else IN
    return out


def _named_only(line: dict) -> str | None:
    """A reply only the log names, with no line or file of its own: with its date it went out; without one a person looks."""
    return None if line.get("replied_on") else "In your log without a date"


#: A status of the log, read for one question: did the answer go out? Words that say a step is still to do before it goes win over all.
#: "awaiting reply", "approved" or "for review" behind "sent" or "open" speak of what comes after, so they do not.
_STILL = re.compile(r"\b(?:draft\w*|unsent|cancel\w*|intern\w*|wip|preparation|to send)\b|(?:\b(?:not|never|cannot|yet|to|will)|n[\x27\u2019]t)(?: (?:yet|to|be|been|\w+ly))*[ -](?:re-?)?(?:sent|issued|transmitted|delivered|signed)\b|\bon ?hold\b(?! lifted)|^\W*(?:hold|held)\b")
_SENT = re.compile(r"\b(?:closed|open|issued|sent|transmitted|delivered)\b")
_WAITS = re.compile(r"\b(?:review|pending|await\w*|approv\w*|to be|yet)\b")
_SIGNED_AND_SENT = re.compile(r"\W*(?:under )?signed\W+(?:and\W+)?(?:sent|issued)(?:\W+(?:on\W+\d|to contractor\b|by (?:e-?mail|hand|courier)\b)(?!.*\b(?:for|approval|signature|hold)\b).*)?\W*")


def sent_by(status: str | None) -> bool | None:
    """True gone out, False a step still to do, None it does not say (second audit of 28 Dec 2026: "Draft" closed the contractor's letter). What a
    reply may quote as sent has its own, stricter rule (`letter_reply_checks.shown_as_sent`)."""
    said = (status or "").lower()
    if _STILL.search(said):
        return False
    if _SIGNED_AND_SENT.fullmatch(said):  # only the plain words clear "sign": "sent for signature" and "signed, will be sent" still wait
        return True
    if "sign" in said:
        return False
    if _SENT.search(said):
        return True
    return False if _WAITS.search(said) else None


def _step(status: str | None) -> str | None:
    """A reply's own line in the log says it still waits: it answers nothing yet."""
    return WRITTEN if sent_by(status) is False else None


def first_order(rows: list[dict]) -> list[dict]:
    """Which open letter comes first across all kinds: contract, money and claims, then the most days past the date, then the nearest date.
    Whoever puts another letter first says why beside it. The Letters page sorts the same way inside each kind."""
    return sorted(
        rows,
        key=lambda r: (
            r["kind"] != "contract",
            -r["days_late"],
            r["due"] or "9999",
            r["reference"],
        ),
    )


def _links(files: dict, log: dict, decided: dict) -> dict[str, dict[str, str]]:
    """{letter: {reply: proposed / confirmed}}; a person's word goes before the log's, the log's before the printed number."""
    out: dict[str, dict[str, str]] = defaultdict(dict)
    for reply, facts in files.items():
        for n in facts["answers"]:
            out[key(n)][reply] = PROPOSED
    for letter, facts in log.items():
        for n in facts["replies"]:
            out[letter][key(n)] = CONFIRMED
        for n in facts["answers"]:
            out[key(n)][letter] = CONFIRMED
    for (reply, letter), state in decided.items():
        if state == REFUSED:
            out[letter].pop(reply, None)
        else:
            out[letter][reply] = CONFIRMED
    # a sender's own later letter that names an earlier one is a reminder, never the answer to it
    return {
        x: {r: how for r, how in found.items() if _parts(r)[0] != _parts(x)[0]}
        for x, found in out.items()
    }


def _whole_subject(subject: str | None) -> str:
    """For "the same subject": every word of it, and at least three, so that two letters called "Reminder" are not one matter."""
    words = re.findall(r"[a-z0-9]+", (subject or "").lower())
    return " ".join(words) if len(words) > 2 else ""


def _came_after(rows: list[dict], files: dict, log: dict, linked: dict[str, dict[str, str]], today: date) -> None:
    """`newer`: for a letter whose reply is written and not sent, the contractor's later letters on the matter that this reply does not answer:
    they name the letter or its reply, or have the same subject. Such a reply can be out of date before it goes (live, 27 Dec 2026).
    `later`: the same for every letter of the contractor, seen from its own date: the app's own text for it may not know them (`letter_reply`)."""
    names = {
        r["letter"]: {key(n) for n in (*(files.get(r["letter"]) or {}).get("answers", ()), *(files.get(r["letter"]) or {}).get("mentions", ()), *(log.get(r["letter"]) or {}).get("answers", ()))}
        for r in rows
    }  # fmt: skip
    for x in rows:
        x["newer"], x["later"] = [], []
        if x["side"] == OUT:
            continue
        waits = {r for r in linked.get(x["letter"], {}) if _reply_step(log.get(r) or {}) == WRITTEN}
        dates = [d for r in waits for f in (files.get(r) or {}, log.get(r) or {}) if (d := f.get("dated")) and not f.get("date_doubt") and (x["dated"] or "") <= d <= today.isoformat()]
        since, subject = min(dates, default=x["dated"]), _whole_subject(x["subject"])  # of two dates the earlier one: rather one letter too many
        found = [
            {"letter": y["letter"], "reference": y["reference"], "dated": y["dated"]}
            for y in rows
            if y["side"] == x["side"] and y["letter"] != x["letter"] and y["dated"] and not y["date_doubt"] and (x["dated"] or since or "9999") < y["dated"] <= today.isoformat()
            and not (_parts(y["letter"])[0] == _parts(x["letter"])[0] and _parts(y["letter"]) < _parts(x["letter"]))  # a lower number of the series is no later letter
            and not waits & set(linked.get(y["letter"], {})) and (names[y["letter"]] & {x["letter"], *waits} or (subject and subject == _whole_subject(y["subject"])))
        ]  # fmt: skip
        x["later"] = [{k: y[k] for k in ("letter", "reference")} for y in found]
        if x["state"] == WRITTEN:
            x["newer"] = [{k: y[k] for k in ("letter", "reference")} for y in found if since and since < y["dated"]]


#: A line of the log that is dropped or parked, read from its status or stage cell by one rule each.
#: DROPPED: the cell OPENS with "cancelled" or "duplicate" (after a step number, "letter" or "request"); what follows only says why.
#: PARKED: the cell opens with "hold" or "held", or says "on hold" anywhere, unless that hold is negated or itself lifted. A parked letter is
#: still unanswered, but no day of it counts as late.
_DROPPED = re.compile(r"(?:\d+\W+)?(?:(?:letter|request) )?(?:cancell?ed|duplicated?)\b.*")
_HELD = re.compile(r"(?:(?:\d+\W+)?(?:hold|held)\b|.*\bon[ -]?hold\b).*")
#: A lift counts anywhere after the hold, unless the words between say it is still to come ("until data is released").
_NOT_HELD = re.compile(
    r"\b(?:not|no longer)(?: \w+)? on[ -]?hold\b"
    r"|\b(?:released|removed) from (?:on[ -]?)?hold\b"
    r"|^(?:(?!\b(?:hold|held)\b).)*\b(?:hold|held)\b(?:(?!\b(?:until|till|unless|when|once|pending|await\w*|to be|not|for)\b).)*\b(?:lifted|released|removed)\b"
)


def _log_says(line: dict, words: re.Pattern) -> bool:
    cells = (str(line.get(k) or "").strip().lower() for k in ("status", "stage"))
    return any(words.fullmatch(c) and not (words is _HELD and _NOT_HELD.search(c)) for c in cells)


def _reply_step(line: dict) -> str | None:
    """A reply's own line: its status, and a stage that parks it, say it still waits."""
    return WRITTEN if _log_says(line, _HELD) else _step(line.get("status"))


def _state(facts: dict, line: dict, replies: list[dict]) -> str:
    done = [r for r in replies if r["link"] == CONFIRMED and not r["step"]]
    closed = str(line.get("status") or "").lower() in (
        "closed",
        "withdrawn",
        "info",
        "n/a",
    ) or _log_says(line, _DROPPED)
    if done:
        return ANSWERED
    if closed:
        return CLOSED
    if any(r["step"] == WRITTEN and r["link"] == CONFIRMED for r in replies):
        return WRITTEN
    if replies:
        return CONFIRM
    wanted = (
        line.get("wanted") if line.get("wanted") is not None else facts.get("wanted")
    )
    return NOTHING_ASKED if wanted is False else OPEN


def _kind_of_log(line: dict) -> str:
    """The log's subject alone can say a vendor list or a claim, never that a letter is only technical."""
    kind = letter_reader.kind_of(line.get("subject") or "", "")[0]
    return "unsure" if kind == "technical" else kind


def _due(facts: dict, line: dict) -> tuple[str | None, str | None]:
    if facts.get("reply_by"):
        return facts["reply_by"], "the letter asks for it"
    return (line["due"], "your log") if line.get("due") else (None, None)


def _log_lines(conn) -> dict[str, dict]:
    return {
        r["letter"]: json.loads(r["facts"])
        for r in conn.execute("SELECT letter, facts FROM letter_log")
        if _of_the_project(r["letter"])
    }


def _told(conn, log: dict[str, dict]) -> set[str]:
    """The numbers known to be letters: one that reads as a letter, the log, an e-mail, or a person says so."""
    told = {r["letter"] for r in conn.execute("SELECT letter FROM letter_files WHERE is_letter=1")}
    told |= {r["letter"] for r in conn.execute("SELECT letter FROM letter_mail")} | set(log)
    told |= {key(n) for line in log.values() for n in (*line["replies"], *line["answers"])}
    told |= {x for r in conn.execute("SELECT reply, letter FROM letter_links WHERE state=?", (CONFIRMED,)) for x in (r["reply"], r["letter"])}
    return {x for x in told if _of_the_project(x)}


#: A file of more pages holds more than the letter.
BUNDLE = 10


def _read_all(conn, scope: access.AccessScope):
    """Everything the project holds, whoever asks: where a letter stands is one truth for all. Beside it, which letters the caller may see
    (`seen`), and which files. Only `overview` turns this into what is shown."""
    files: dict[str, dict] = {}
    papers: dict[str, list[str]] = defaultdict(list)
    twice: set[str] = set()
    opened: set[str] = set()
    rows = [
        (r, scope.unrestricted or scope.may_read_attachment(r["document_id"]))
        for r in conn.execute(
            "SELECT f.document_id, f.letter, f.is_letter, f.facts, f.reader, d.page_count, d.filename FROM letter_files f JOIN documents d ON d.id = f.document_id WHERE f.letter IS NOT NULL ORDER BY f.read_at, f.document_id"
        )
        if _of_the_project(r["letter"])
    ]
    log = _log_lines(conn)
    told = _told(conn, log)
    series = {_parts(x)[0] for x in told}
    # the caller's own files first; of two copies of a letter the one with a page of its own stands in front at the end. A paper that surely
    # is a letter stands before one that only has the number and a subject; of these the PDF, for the Word file is not the signed one; then
    # one that is not a thick bundle: an invoice or another firm's letter behind it stood in front for three of 76 letters (27 Dec 2026)
    def front(x) -> tuple:
        r, mine = x
        return not mine, scope.may_read(r["document_id"]), bool(r["is_letter"]), (r["filename"] or "").lower().endswith(".pdf"), 0 < (r["page_count"] or 0) <= BUNDLE

    for r, mine in sorted(rows, key=front):
        x = r["letter"]
        reads = r["is_letter"] or (r["facts"] and _parts(x)[0] in series)
        if mine:
            opened.add(x) if reads else None
            papers[x].insert(0 if reads else len(papers[x]), r["document_id"])
        if not reads:
            continue
        facts = json.loads(r["facts"])
        if (
            x in files
            and mine
            and _same(files[x]["subject"]) != _same(facts["subject"])
        ):
            twice.add(x)
        if mine or x not in opened:  # its subject and dates come from the paper that stands in front
            files[x] = facts | {"read_from": r["document_id"]}
    held = {r["letter"] for r, _ in rows}
    # a number in a file's name alone is no letter yet; a paper the app has still to read is only counted
    read = {r["letter"] for r, _ in rows if r["reader"]}
    named = (held & told) | {x for x in read if _parts(x)[0] in series}
    waiting = held - read - named
    # the log and the e-mails were granted to nobody: an administrator reads them, others only the line of a letter they may open. A
    # letter whose file somebody may not open is shut to them, log or no log
    closed = {r["letter"] for r, mine in rows if not mine}
    shut = {
        x for x in held if x not in opened and (x in closed or not papers.get(x))
    }
    return files, papers, log, twice, opened, named, shut, held, waiting


def _mails(conn) -> dict[str, list[dict]]:
    """The e-mails kept with each letter, the newest first."""
    out: dict[str, list[dict]] = defaultdict(list)
    for r in conn.execute(
        "SELECT letter, reference, subject, received_at, body, left_out FROM letter_mail ORDER BY received_at DESC"
    ):
        if not _of_the_project(r["letter"]):
            continue
        out[r["letter"]].append(
            {
                "reference": r["reference"],
                "at": r["received_at"],
                "subject": r["subject"],
                "body": r["body"],
                "left_out": json.loads(r["left_out"]),
            }
        )
    return dict(out)


def _same(subject: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (subject or "").lower())[:40]


def _missing(letters, seen: set, log: dict, named: set, held: set) -> dict[str, list[str]]:
    """What does not fit between the numbers, the log and the files; each list names letters, never a guess of why."""
    by_series: dict[str, list[int]] = defaultdict(list)
    for x in letters | held:  # a number still being read, or in a file the caller may not open, is not missing
        series, n = _parts(x)
        by_series[series].append(n)
    gaps = []
    for series, found in sorted(by_series.items()):
        found = sorted(set(found))
        for a, b in pairwise(found):
            if 1 < b - a <= _GAP:
                gaps += [f"{series}-L-{n}" for n in range(a + 1, b)]
    return {
        "number_missing": gaps,
        "no_file": sorted((x for x in log if x in seen and x not in held), key=_parts),
        "not_in_log": sorted(
            (x for x in named if x in seen and x not in log), key=_parts
        )
        if log
        else [],
    }


def overview(scope: access.AccessScope, today: date, hidden: list[str] | None = None) -> dict[str, Any]:
    """Every letter the caller may see, the newest first, with where it stands, and what does not fit. `hidden`, when given, receives the
    numbers of the letters the caller may not open: for code alone, never written out."""
    with connect() as conn:
        if not _tables(conn):
            return {
                "rows": [],
                "counts": {},
                "late": 0,
                "hidden": 0,
                "problems": {},
                "waiting": 0,
                "log_loaded_at": None,
            }
        files, papers, log, twice, opened, named, shut, held, waiting = _read_all(conn, scope)
        mails = _mails(conn)
        choices = {
            r["letter"]: r
            for r in conn.execute("SELECT letter, kind, person FROM letter_choices")
        }
        decided = {
            (r["reply"], r["letter"]): r["state"]
            for r in conn.execute("SELECT reply, letter, state FROM letter_links")
        }
        set_by_person, written = letter_stages.kept(conn), letter_stages.events(conn)
        signed, sent = _replies_in_app(conn)
        loaded = (
            conn.execute("SELECT MAX(loaded_at) FROM letter_log").fetchone()[0]
            if scope.is_admin
            else None
        )

    def _open(held: list[str] | None) -> str | None:
        return held[0] if held and scope.may_read(held[0]) else None

    letters = named | set(log) | set(mails)
    unsure, kept = held - letters - waiting, letters | shut
    series = {_parts(x)[0] for x in letters}
    seen = {x for x in letters if x in opened or (scope.is_admin and x not in shut)}
    if hidden is not None:
        hidden.extend((letters | shut) - seen)
    side, linked = sides(letters), _links(files, log, decided)
    shown = {
        x: (files.get(x) or log.get(x) or {}).get("reference")
        or (mails[x][0]["reference"] if x in mails else x)
        for x in letters
    }
    rows = []
    for x in seen:
        facts, choice, mail = files.get(x, {}), choices.get(x), mails.get(x, [])
        line = log.get(x, {})
        replies = [
            {
                "letter": r if r in seen or r not in kept else f"hidden-{n}",
                # that an answer exists is said to everybody who may open the letter; which one, only to who may open that too
                "reference": shown.get(r, r)
                if r in seen or r not in kept
                else "A reply you may not open",
                # the log alone links them, and neither line says that the answer went out: a person is asked
                "link": PROPOSED if state == CONFIRMED and r in letters and (r, x) not in decided and sent_by(log.get(r, {}).get("status")) is None and not line.get("replied_on") else state,
                "step": _reply_step(log.get(r, {}))
                if r in letters
                else _named_only(line),
                "document_id": _open(papers.get(r))
                if r in seen
                else None,
                # a file with its number is held, but no letter was read in it: a scan not read yet, or only its attachment
                "unread": r in seen and r in named and r not in files,
                # read, but only as the file of a TQ or CFC e-mail: nothing opens it from here
                "with_question": r in seen
                and r in files
                and bool(papers.get(r))
                and not _open(papers.get(r)),
            }
            for n, (r, state) in enumerate(sorted((r, s) for r, s in linked.get(x, {}).items() if not _log_says(log.get(r, {}), _DROPPED)))
        ]
        where = side.get(_parts(x)[0])
        mine = {} if where == OUT else set_by_person.get(x, {})
        needed = line.get("wanted") if mine.get("reply_needed") is None else bool(mine["reply_needed"])
        state = (
            _step(line.get("status")) if where == OUT else _state(facts, {**line, "wanted": needed}, replies)
        )
        logged = letter_stages.log_step(line.get("stage"))
        step, followed = None, False
        if where != OUT:
            followed = bool(mine.get("step")) or mine.get("reply_needed") is not None or x in written  # the office follows this letter here: nothing is answered before the reply is issued
            step = letter_stages.step_of(mine, _app_step(written, signed, sent, mine, line, x), logged)
            if state != NOTHING_ASKED and (mine.get("step") or (followed and x in signed)):
                if step == 7:
                    state = ANSWERED
                elif state == ANSWERED or (step in (5, 6) and state in WAITING):
                    state = WRITTEN
        aside = mine.get("aside")
        if aside in ("cancelled", "duplicate") and state != ANSWERED:
            state = CLOSED
        # a finished letter shows no step, unless the office or the log gave it one, or it was followed to its issue
        if state in (CLOSED, NOTHING_ASKED, ANSWERED) and not mine.get("step") and not logged and not (followed and step == 7):
            step = None
        due, due_from = _due(facts, line)
        on_hold = (aside == "hold" or _log_says(line, _HELD)) and state in (*WAITING, WRITTEN)
        dated = facts.get("dated") or line.get("dated")
        # a reply can't be asked for before the letter was written: one date is wrong, so nothing is late by it until a person settles it
        due_doubt = bool(
            due
            and where != OUT
            and ((dated and due < dated) or facts.get("date_doubt"))
        )
        late = (
            (today - date.fromisoformat(due)).days
            if due and not on_hold and not due_doubt and state in (*WAITING, WRITTEN) and where != OUT
            else 0
        )
        read_kind = facts.get("kind") or _kind_of_log(line)
        rows.append(
            {
                "letter": x,
                "reference": shown[x],
                "side": where,
                "subject": facts.get("subject")
                or line.get("subject")
                or (mail[-1]["subject"] if mail else None),
                "unread": x in named and x not in files,
                "dated": dated,
                "date_doubt": bool(facts.get("date_doubt")),
                # dates that stand in the letter and could not be read: shown, so that nobody takes the letter as having none
                "unread_dates": [f"{head}: {said}" for head, said in (("Date", facts.get("dated_said")), ("Reply date", None if facts.get("reply_by") else facts.get("reply_by_said"))) if said and letter_reader.FIGURES.search(said)],
                "kind": (choice["kind"] if choice else None) or read_kind,
                "kind_by_person": bool(choice and choice["kind"]),
                "signs": facts.get("signs", []),
                "person": (choice["person"] if choice else None) or line.get("by_whom"),
                "person_from_log": bool(line.get("by_whom")) and not (choice and choice["person"]),
                "state": state,
                "soon": bool(facts.get("soon")),
                "due": due,
                "due_from": due_from,
                "due_doubt": due_doubt,
                "days_late": max(late, 0),
                "replies": replies,
                "document_id": _open(papers.get(x)) if x in seen else None,
                # the copy its subject and dates were read from: of two copies it can be the other one
                "read_from": facts.get("read_from") if x in seen else None,
                # its file is only an attachment of a question so far: read, but no paper of the library with a page of its own
                "with_question": x in seen
                and bool(papers.get(x))
                and not _open(papers.get(x)),
                "attachments": len(papers.get(x, [])) - (x in opened),
                "in_log": x in log,
                "log_status": line.get("status"),
                "log_stage": line.get("stage"),
                "their_status": line.get("their_status"),
                "sent_to": line.get("sent_to"),
                "came_back": line.get("came_back"),
                "on_hold": on_hold,
                "step": step,
                "step_name": letter_stages.STEPS.get(step),
                "aside": aside,
                "reply_needed": needed,
                "next_date": mine.get("next_date") if scope.is_admin else None,
                "note": mine.get("note") if scope.is_admin else None,
                "mails": mail if scope.is_admin else [],
            }
        )
    rows.sort(key=lambda r: (r["dated"] or "", _parts(r["letter"])), reverse=True)
    _came_after(rows, files, log, linked, today)
    came = [r for r in rows if r["side"] != OUT]
    counts: dict[str, int] = defaultdict(int)
    for r in came:
        counts[r["state"]] += 1
    return {
        "rows": rows,
        "counts": dict(counts),
        "late": sum(1 for r in came if r["days_late"] and r["state"] in WAITING),
        "hidden": len(letters - seen) + len(waiting & shut),
        "problems": {
            **_missing(letters, seen, log, named, {x for x in held if _parts(x)[0] in series}),
            "unsure": sorted(unsure - shut, key=_parts),
            "not_read": sorted((r["letter"] for r in rows if r["unread"]), key=_parts),
            "used_twice": sorted(twice, key=_parts),
            "due_before_dated": sorted(
                (r["letter"] for r in rows if r["due_doubt"] and not r["date_doubt"]),
                key=_parts,
            ),
        }
        if scope.is_admin
        else {},
        "waiting": len(waiting - shut),
        "log_loaded_at": loaded,
    }
