"""NO QUESTION WAITS UNSEEN IN THE INBOX (live, 25 Dec 2026: an e-mail with five CFCs lay there without the chosen label, and the app said
nothing). The poll reads the mails under the chosen label, as before; this module looks at the other new mails of the inbox:

- one that names a TQ, a CFC or a letter in its subject or in the name of a file (a file inside a .zip too), or that goes on in the thread of a
  question the app holds, is taken in by the very same door as a labelled one (`gmail_worker.process_history`);
- any other new mail from a person, or with a paper attached, is said on the page with its subject until somebody presses "Read it in" or "No
  question". An advertisement or a notice of a service without a paper is passed over.

The first time (and after Google has forgotten the app's place) the mails already in the inbox are looked at once: those that name a question
are only said, never read in by themselves, since an old one would start a reply. Of a mail that is not taken in, only its subject and its
time are kept. Nothing is labelled, moved, answered or deleted at Google. Way back: GMAIL_INBOX_LOOK_ENABLED=false."""

from __future__ import annotations

import logging

from . import (
    gmail_import_jobs,
    gmail_worker,
    letter_reader,
    letters,
    technical_query_files,
    technical_query_subject,
    technical_query_zip,
)
from .config import settings
from .db import connect
from .technical_queries import now

log = logging.getLogger(__name__)

INBOX = "INBOX"
#: Where Gmail itself puts advertisements and notices of services.
_MACHINES = frozenset({"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_UPDATES", "CATEGORY_FORUMS"})
_PAPERS = (".pdf", ".docx", ".doc", ".zip")
#: The mails of the first look, the newest first.
MAX_FIRST_LOOK = 1000
#: Later than every mail: in the first look all of them are old.
ALL_OLD = "9999"
#: A full inbox must not stop the poll.
NO_LIMIT = 1_000_000


def ensure(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS gmail_not_taken(mailbox_id TEXT NOT NULL, provider_message_id TEXT NOT NULL, subject TEXT, received_at TEXT, "
        "state TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(mailbox_id, provider_message_id))"
    )
    conn.execute("CREATE TABLE IF NOT EXISTS gmail_inbox_looked(mailbox_id TEXT PRIMARY KEY, looked_at TEXT NOT NULL)")


def _question(text: str | None) -> bool:
    """A whole TQ or CFC number (project, contractor, company), as a contractor writes it."""
    found = [technical_query_subject.parse(m.group(0)) for m in technical_query_subject.REF.finditer(text or "")]
    return any(p and technical_query_files.whole_number(p["reference"]) for p in found)


def _names(message, fetch) -> list[str]:
    """The names of the attached papers; of a .zip the names inside as well."""
    names: list[str] = []
    for source in message.attachments:
        if source.get("inline_picture"):
            continue
        names.append(source["filename"])
        if technical_query_zip.is_zip(source["filename"]):
            try:
                names += [name for name, _ in technical_query_zip.files_in(fetch(source) or b"")]
            except technical_query_zip.Refused:  # it cannot be opened: the mail is said on the page
                log.info("gmail inbox look: a .zip was not opened")
    return names


def _held(conn, mailbox_id: str, message) -> tuple[bool, bool]:
    """(this very mail is in the app, its thread belongs to a question)."""
    letters.ensure(conn)
    mail = (mailbox_id, message.provider_message_id)
    held = conn.execute("SELECT 1 FROM query_messages WHERE mailbox_id=? AND provider_message_id=?", mail).fetchone() or conn.execute(
        "SELECT 1 FROM letter_mail WHERE mailbox_id=? AND provider_message_id=?", mail
    ).fetchone()
    thread = message.thread_id and conn.execute(
        "SELECT 1 FROM query_messages WHERE mailbox_id=? AND provider_thread_id=?", (mailbox_id, message.thread_id)
    ).fetchone()
    return bool(held), bool(thread)


def _say(mailbox_id: str, message) -> None:
    with connect() as conn:
        ensure(conn)
        conn.execute(
            "INSERT OR IGNORE INTO gmail_not_taken(mailbox_id,provider_message_id,subject,received_at,state,updated_at) VALUES (?,?,?,?,'new',?)",
            (mailbox_id, message.provider_message_id, message.subject, message.received_at, now()),
        )


def _is_ours(client, mailbox_id: str, message) -> bool | None:
    """True: it names a question or a letter; False: it may be one, a person looks; None: nothing to do or to say."""
    with connect() as conn:
        held, thread = _held(conn, mailbox_id, message)
    if held:
        return None
    if thread or _question(message.subject):
        return True
    names = _names(message, lambda source: gmail_worker._content(client, message, source))
    if any(_question(n) or letter_reader.numbers(n.replace("_", " ")) for n in names):
        return True
    return False if any(n.lower().endswith(_PAPERS) for n in names) or not _MACHINES & set(message.label_ids) else None


def _look(client, mailbox, ids: list[str], since: str | None) -> list[str]:
    """The mails to take in; the others that count are said on the page. One that came before `since` (it was moved, or marked, only now) is
    old: said when it names a question, never read in by itself."""
    take = []
    for message_id in ids:
        try:
            message = client.message(message_id)
            if mailbox["label_id"] in message.label_ids or gmail_worker.skip_reason(message, None, mailbox["email"]):
                continue
            ours = _is_ours(client, mailbox["id"], message)
        except Exception as exc:  # noqa: BLE001 - an outage is tried again; a mail that is gone, or that cannot be looked at, never stops the poll
            if gmail_worker.is_transient(exc) or gmail_import_jobs._outage(exc):  # Google does not answer now: that says nothing about the mail
                raise
            if not gmail_worker.is_gone(client, message_id, exc):
                log.warning("gmail inbox: a mail could not be looked at (%s)", type(exc).__name__)
                gmail_worker.give_up(mailbox["id"], message_id, exc)
            continue
        old = bool(since) and (message.received_at or "")[:19] < since[:19]
        if ours and not old:
            take.append(message_id)
        elif ours or (ours is False and not old):
            _say(mailbox["id"], message)
    return take


def new_mails(client, mailbox, cursor: str, labelled: list[str], cursor_lost: bool) -> list[str]:
    """The mails of the inbox to take in besides the labelled ones. `mailbox`: its id, label_id and email."""
    if not settings.gmail_inbox_look_enabled:
        return []
    box, started = mailbox["id"], now()  # before Google is asked: a mail that comes meanwhile is a new one at the next poll
    with connect() as conn:
        ensure(conn)
        letters.ensure(conn)
        conn.execute(  # labelled after all, and read in
            "DELETE FROM gmail_not_taken WHERE mailbox_id=? AND provider_message_id IN (SELECT provider_message_id FROM query_messages WHERE mailbox_id=? "
            "UNION SELECT provider_message_id FROM letter_mail WHERE mailbox_id=?)", (box, box, box))  # fmt: skip
        listed = dict(conn.execute("SELECT provider_message_id, state FROM gmail_not_taken WHERE mailbox_id=?", (box,)).fetchall())
        looked = conn.execute("SELECT looked_at FROM gmail_inbox_looked WHERE mailbox_id=?", (box,)).fetchone()
    asked = [m for m, state in listed.items() if state == "take"]
    done = {*labelled, *listed}  # what is listed is said already, or a person has looked at it
    since = looked["looked_at"] if looked else None
    new = [] if cursor_lost else client.history_delta(cursor, INBOX)[0]
    found = _look(client, mailbox, [m for m in new if m not in done], since)
    if looked is None or cursor_lost:
        done |= {*new, *client.list_message_ids(mailbox["label_id"], limit=NO_LIMIT)}
        rest = [m for m in client.list_message_ids(INBOX, limit=NO_LIMIT) if m not in done]
        found += _look(client, mailbox, rest[:MAX_FIRST_LOOK], since or ALL_OLD)
        with connect() as conn:
            conn.execute("INSERT OR REPLACE INTO gmail_inbox_looked(mailbox_id,looked_at) VALUES (?,?)", (box, started))
    return [*asked, *found]


def taken(mailbox_id: str, message_ids: list[str]) -> None:
    """They went through the door: not said any more (one that failed there is said by the list of failed mails)."""
    with connect() as conn:
        ensure(conn)
        conn.executemany("DELETE FROM gmail_not_taken WHERE mailbox_id=? AND provider_message_id=?", [(mailbox_id, m) for m in message_ids])


def not_taken(conn, mailbox_id: str) -> list[dict]:
    """The mails a person has to look at, the newest first. Reads only."""
    if not settings.gmail_inbox_look_enabled or conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gmail_not_taken'").fetchone() is None:
        return []
    return [dict(r) for r in conn.execute(
        "SELECT provider_message_id AS id, subject, received_at FROM gmail_not_taken WHERE mailbox_id=? AND state='new' ORDER BY received_at DESC", (mailbox_id,))]  # fmt: skip


def decide(mailbox_id: str, message_id: str, take: bool) -> bool:
    """A person has looked: read it in (the next poll does), or it is no question. False when it is not on the list."""
    with connect() as conn:
        ensure(conn)
        return conn.execute(
            "UPDATE gmail_not_taken SET state=?, updated_at=? WHERE mailbox_id=? AND provider_message_id=? AND state='new'",
            ("take" if take else "seen", now(), mailbox_id, message_id),
        ).rowcount == 1
