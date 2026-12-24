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

ACCESS (rule 5): a letter is shown only to who may open its file; one known only from the log, only to an administrator. What is not shown is
counted. Nothing is deleted: a link a person refuses is kept as refused.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime
from itertools import pairwise
from typing import Any

from . import access, correspondence_store, letter_reader
from .db import connect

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
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE, letter TEXT, is_letter INTEGER NOT NULL DEFAULT 0, facts TEXT, reader INTEGER NOT NULL, read_at TEXT NOT NULL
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
    left_out TEXT NOT NULL, raw_hash TEXT NOT NULL, raw_ref TEXT NOT NULL, kept_at TEXT NOT NULL, PRIMARY KEY (mailbox_id, provider_message_id)
);
"""
#: Raised when the reader changes what it reads: every file is then read again.
READER = 2


def ensure(conn) -> None:
    conn.executescript(_SCHEMA)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def key(reference: str) -> str:
    """One identity for a number written with more or fewer zeros ("L-0001" and "L-00001")."""
    m = re.fullmatch(r"(.+-L-)(\d+)(-\d{2})?", reference.upper())
    return f"{m[1]}{int(m[2])}{m[3] or ''}" if m else reference.upper()


def _parts(letter: str) -> tuple[str, int]:
    m = re.fullmatch(r"(.+)-L-(\d+)(?:-\d{2})?", letter)
    return (m[1], int(m[2])) if m else (letter, 0)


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
        "date_doubt": found.date_doubt,
        "answers": list(found.answers),
        "wanted": found.reply_wanted,
        "reply_by": found.reply_by.isoformat() if found.reply_by else None,
        "reply_by_said": found.reply_by_said,
        "soon": found.reply_soon,
        "kind": found.kind,
        "signs": list(found.signs),
    }


def read_files() -> int:
    """Read the ready papers not read yet whose name carries a letter's number. Returns how many were read."""
    with connect() as conn:
        ensure(conn)
        todo = conn.execute(
            "SELECT d.id, d.filename FROM documents d LEFT JOIN letter_files f ON f.document_id = d.id AND f.reader = ?"
            " WHERE f.document_id IS NULL AND d.status IN ('ready','no_searchable_content') AND d.filename LIKE '%-L-%'",
            (READER,),
        ).fetchall()
        for doc in todo:
            named = letter_reader.numbers(doc["filename"].replace("_", " "))
            found = (
                letter_reader.read(
                    "\n\f".join(correspondence_store.page_texts(conn, doc["id"], 6)),
                    doc["filename"],
                )
                if named
                else None
            )
            # an attachment carries its letter's number in its name but has none of its own on the page
            own = bool(found and found.reference and found.subject)
            letter = found.reference if own else named[0] if named else None
            conn.execute(
                "INSERT INTO letter_files(document_id,letter,is_letter,facts,reader,read_at) VALUES (?,?,?,?,?,?) ON CONFLICT(document_id) DO UPDATE"
                " SET letter=excluded.letter, is_letter=excluded.is_letter, facts=excluded.facts, reader=excluded.reader, read_at=excluded.read_at",
                (
                    doc["id"],
                    key(letter) if letter else None,
                    own,
                    json.dumps(_facts(found)) if own else None,
                    READER,
                    now(),
                ),
            )
    return len(todo)


def load_log(rows: list, actor: str | None) -> int:
    """Keep the log's rows; a newer log replaces the line of the same letter, and a line it no longer has stays."""
    with connect() as conn:
        ensure(conn)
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
            }
            conn.execute(
                "INSERT INTO letter_log(letter,facts,loaded_by,loaded_at) VALUES (?,?,?,?) ON CONFLICT(letter) DO UPDATE"
                " SET facts=excluded.facts, loaded_by=excluded.loaded_by, loaded_at=excluded.loaded_at",
                (key(row.reference), json.dumps(facts), actor, now()),
            )
    return len({key(r.reference) for r in rows})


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


def link(letter: str, reply: str, agreed: bool, actor: str | None) -> None:
    """A person confirms, makes or refuses the link between a letter and a reply."""
    with connect() as conn:
        if letter == reply or not known(conn, letter) or not known(conn, reply):
            raise LookupError(letter)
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


def _step(status: str | None) -> str | None:
    """A reply's own line in the log says it waits for a signature or is signed and not sent: it answers nothing yet."""
    return WRITTEN if "sign" in (status or "").lower() else None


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


def _state(facts: dict, line: dict, replies: list[dict]) -> str:
    done = [r for r in replies if r["link"] == CONFIRMED and not r["step"]]
    closed = str(line.get("status") or "").lower() in (
        "closed",
        "withdrawn",
        "info",
        "n/a",
    )
    if done:
        return ANSWERED
    if closed:
        return CLOSED
    if any(r["step"] and r["link"] == CONFIRMED for r in replies):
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


def _read_all(conn, scope: access.AccessScope):
    """(files by letter, their document, the log, the choices, the links, how many letters the caller may not see)."""
    files: dict[str, dict] = {}
    papers: dict[str, list[str]] = defaultdict(list)
    twice: set[str] = set()
    hidden: set[str] = set()
    for r in conn.execute(
        "SELECT document_id, letter, is_letter, facts FROM letter_files WHERE letter IS NOT NULL ORDER BY read_at, document_id"
    ):
        if not (scope.unrestricted or scope.may_read(r["document_id"])):
            hidden.add(r["letter"])
            continue
        if not r["is_letter"]:
            papers[r["letter"]].append(r["document_id"])
            continue
        facts = json.loads(r["facts"])
        old = files.get(r["letter"])
        if old and _same(old["subject"]) != _same(facts["subject"]):
            twice.add(r["letter"])
        files.setdefault(r["letter"], facts)
        papers[r["letter"]].insert(0, r["document_id"])
    log = {
        r["letter"]: json.loads(r["facts"])
        for r in conn.execute("SELECT letter, facts FROM letter_log")
    }
    if not scope.is_admin:  # the log is not a paper anybody was granted: its words go only with a letter the caller may open
        hidden |= set(log) - set(files)
        log = {k: v for k, v in log.items() if k in files}
    return files, papers, log, twice, hidden - set(files)


def _mails(conn, scope: access.AccessScope, files: dict) -> dict[str, list[dict]]:
    """The e-mails kept with each letter, the newest first; like the log, their words go only with a letter the caller may open."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='letter_mail'"
    ).fetchone():
        return {}
    out: dict[str, list[dict]] = defaultdict(list)
    for r in conn.execute(
        "SELECT letter, subject, received_at, left_out FROM letter_mail ORDER BY received_at DESC"
    ):
        if scope.is_admin or r["letter"] in files:
            out[r["letter"]].append(
                {
                    "at": r["received_at"],
                    "subject": r["subject"],
                    "left_out": json.loads(r["left_out"]),
                }
            )
    return dict(out)


def _same(subject: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (subject or "").lower())[:40]


def _missing(letters, log: dict, files: dict) -> dict[str, list[str]]:
    """What does not fit between the numbers, the log and the files; each list names letters, never a guess of why."""
    by_series: dict[str, list[int]] = defaultdict(list)
    for x in letters:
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
        "no_file": sorted((x for x in log if x not in files), key=_parts),
        "not_in_log": sorted((x for x in files if x not in log), key=_parts)
        if log
        else [],
    }


def overview(scope: access.AccessScope, today: date) -> dict[str, Any]:
    """Every letter the caller may see, the newest first, with where it stands, and what does not fit."""
    with connect() as conn:
        if not _tables(conn):
            return {
                "rows": [],
                "counts": {},
                "late": 0,
                "hidden": 0,
                "problems": {},
                "log_loaded_at": None,
            }
        files, papers, log, twice, hidden = _read_all(conn, scope)
        mails = _mails(conn, scope, files)
        choices = {
            r["letter"]: r
            for r in conn.execute("SELECT letter, kind, person FROM letter_choices")
        }
        decided = {
            (r["reply"], r["letter"]): r["state"]
            for r in conn.execute("SELECT reply, letter, state FROM letter_links")
        }
        loaded = (
            conn.execute("SELECT MAX(loaded_at) FROM letter_log").fetchone()[0]
            if scope.is_admin
            else None
        )
    letters = set(files) | set(log) | set(mails)
    side, linked = sides(letters), _links(files, log, decided)
    shown = {
        x: (files.get(x) or log.get(x) or {}).get("reference") or x for x in letters
    }
    rows = []
    for x in letters:
        facts, choice, mail = files.get(x, {}), choices.get(x), mails.get(x, [])
        # a letter known only by its e-mail (its file is still being read, or could not be) stands in the list from the first minute
        first = mail[-1] if mail else {}
        line = log.get(x) or {
            "subject": first.get("subject"),
            "dated": str(first.get("at") or "")[:10] or None,
        }
        replies = [
            {
                "letter": r,
                "reference": shown[r],
                "link": state,
                "step": _step(log.get(r, {}).get("status")),
                "document_id": next(iter(papers.get(r, [])), None),
            }
            for r, state in sorted(linked.get(x, {}).items())
            if r in letters
        ]
        where = side.get(_parts(x)[0])
        state = (
            _step(line.get("status")) if where == OUT else _state(facts, line, replies)
        )
        due, due_from = _due(facts, line)
        dated = facts.get("dated") or line.get("dated")
        # a reply can't be asked for before the letter was written: one date is wrong, so nothing is late by it until a person settles it
        due_doubt = bool(due and dated and due < dated and where != OUT)
        late = (
            (today - date.fromisoformat(due)).days
            if due and not due_doubt and state in (*WAITING, WRITTEN) and where != OUT
            else 0
        )
        read_kind = facts.get("kind") or _kind_of_log(line)
        rows.append(
            {
                "letter": x,
                "reference": shown[x],
                "side": where,
                "subject": facts.get("subject") or line.get("subject"),
                "dated": dated,
                "date_doubt": bool(facts.get("date_doubt")),
                "kind": (choice["kind"] if choice else None) or read_kind,
                "kind_by_person": bool(choice and choice["kind"]),
                "signs": facts.get("signs", []),
                "person": (choice["person"] if choice else None) or line.get("by_whom"),
                "state": state,
                "soon": bool(facts.get("soon")),
                "due": due,
                "due_from": due_from,
                "due_doubt": due_doubt,
                "days_late": max(late, 0),
                "replies": replies,
                "document_id": next(iter(papers.get(x, [])), None)
                if x in files
                else None,
                "attachments": len(papers.get(x, [])) - (x in files),
                "in_log": x in log,
                "log_status": line.get("status"),
                "mails": mail,
            }
        )
    rows.sort(key=lambda r: (r["dated"] or "", _parts(r["letter"])), reverse=True)
    came = [r for r in rows if r["side"] != OUT]
    counts: dict[str, int] = defaultdict(int)
    for r in came:
        counts[r["state"]] += 1
    return {
        "rows": rows,
        "counts": dict(counts),
        "late": sum(1 for r in came if r["days_late"] and r["state"] in WAITING),
        "hidden": len(hidden),
        "problems": {
            **_missing(letters, log, files),
            "used_twice": sorted(twice, key=_parts),
            "due_before_dated": sorted(
                (r["letter"] for r in rows if r["due_doubt"]), key=_parts
            ),
        }
        if scope.is_admin
        else {},
        "log_loaded_at": loaded,
    }
