"""A letter that comes by e-mail goes to the letters list, never among the contractor's questions (owner, 25 Dec 2026: "there will be new
letters"). The rule leans to the questions: an e-mail that names a TQ, CFC or IQ anywhere, belongs to a question's thread, or was held as a
question before, stays with the questions exactly as it was; so does one whose files the app may not take. Nothing is answered or sent.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from io import BytesIO

from . import (
    attachment_safety,
    letter_reader,
    letters,
    technical_query_subject,
    technical_query_zip,
)
from . import upload as upload_mod
from .db import connect

#: Why the import does not count it among the questions.
IN_LETTERS = "kept in the letters list"
_QUESTION = re.compile(
    r"(?<![A-Za-z0-9])(?:TQs?|CFCs?|IQs?)(?![A-Za-z0-9])|technical\s+quer|conflict\s+finding|clarification\s+request",
    re.IGNORECASE,
)


def _numbers(text: str | None) -> tuple[str, ...]:
    return letter_reader.numbers((text or "").replace("_", " "))


def _asks(text: str | None) -> bool:
    said = (text or "").replace("_", " ")
    return bool(technical_query_subject.REF.search(said) or _QUESTION.search(said))


def _held(conn, message, mailbox_id: str) -> tuple[bool, str | None, bool]:
    """(it belongs to a question, the letter its thread is about, this very message is already kept)."""
    letters.ensure(conn)
    ids = (mailbox_id, message.provider_message_id, message.thread_id)
    question = conn.execute(
        "SELECT 1 FROM query_messages WHERE COALESCE(mailbox_id,'')=? AND (provider_message_id=? OR provider_thread_id=?)",
        ids,
    ).fetchone()
    kept = conn.execute(
        "SELECT letter, provider_message_id FROM letter_mail WHERE mailbox_id=? AND (provider_message_id=? OR thread_id=?)"
        " ORDER BY provider_message_id=? DESC",
        (*ids, message.provider_message_id),
    ).fetchone()
    return (
        question is not None,
        kept["letter"] if kept else None,
        bool(kept and kept["provider_message_id"] == message.provider_message_id),
    )


def store(
    name: str, data: bytes, admin_role: str | None, actor: str | None
) -> tuple[bool, str]:
    """One letter's file into the library, for administrators only: (the app now holds it, what happened in words)."""
    if (
        attachment_safety.check_before_library(BytesIO(data))["status"]
        != attachment_safety.CLEAN
    ):
        return False, "the safety check did not pass this file"
    grants = upload_mod.UploadGrants(admin_role, [], actor) if actor else None
    try:
        _, _, known = upload_mod.ingest(
            BytesIO(data), name, split_merged=False, grants=grants
        )
    except upload_mod.UploadError as exc:
        return False, exc.message
    return (
        True,
        "the app already holds this file" if known else "loaded; the app reads it now",
    )


def _files(
    message, fetch: Callable[[dict], bytes | None]
) -> list[tuple[str, bytes | None]]:
    """Every file of the e-mail, those of a zip one by one; None beside one that is not read."""
    out: list[tuple[str, bytes | None]] = []
    for source in message.attachments:
        if source.get("inline_picture"):
            continue
        name = source["filename"]
        if technical_query_zip.is_zip(name):
            try:
                out += technical_query_zip.files_in(fetch(source) or b"")
            except technical_query_zip.Refused:
                out.append((name, None))
        else:
            out.append(
                (
                    name,
                    fetch(source) if name.lower().endswith((".pdf", ".docx")) else None,
                )
            )
    return out


def take(
    message,
    mailbox_id: str,
    actor: str | None,
    admin_role: str | None,
    fetch: Callable[[dict], bytes | None],
    raw: Callable[[], tuple[str, str]],
) -> dict | None:
    """The e-mail kept with its letter, or None: it is not surely about a letter, and goes the way of every other e-mail."""
    names = [a["filename"] for a in message.attachments if not a.get("inline_picture")]
    if any(_asks(t) for t in (message.subject, *names)):
        return None
    in_subject = _numbers(message.subject)
    with connect() as conn:
        question, thread_letter, again = _held(conn, message, mailbox_id)
        known = bool(in_subject) and letters.known(conn, letters.key(in_subject[0]))
    if question:
        return None
    if again:
        return {"letter": thread_letter, "duplicate": True}
    zipped = any(technical_query_zip.is_zip(n) for n in names)
    if not (in_subject or thread_letter or zipped or any(map(_numbers, names))):
        return None
    files = _files(message, fetch)
    if any(_asks(name) for name, _ in files):
        return None
    papers = [(name, data) for name, data in files if data is not None]
    numbered = [n for name, _ in papers for n in _numbers(name)]
    about = in_subject[0] if in_subject else thread_letter or next(iter(numbered), None)
    if not about or not (
        (numbered and (in_subject or all(_numbers(name) for name, _ in papers)))
        or thread_letter
        or (known and not papers)
    ):
        return None  # a file without a number, and nothing that says it belongs to a letter
    kept, left = 0, [name for name, data in files if data is None]
    for name, data in papers:
        # a file that does not carry its letter's number is filed under it, its own name kept
        ok, _ = store(
            name if _numbers(name) else f"{about} {name}", data, admin_role, actor
        )
        kept += ok
        left += [] if ok else [name]
    if papers and not kept:
        return None
    digest, ref = raw()
    with connect() as conn:
        letters.ensure(conn)
        conn.execute(
            "INSERT OR IGNORE INTO letter_mail(mailbox_id,provider_message_id,thread_id,letter,subject,received_at,left_out,raw_hash,raw_ref,kept_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                mailbox_id,
                message.provider_message_id,
                message.thread_id,
                letters.key(about),
                message.subject,
                message.received_at,
                json.dumps(left),
                digest,
                ref,
                letters.now(),
            ),
        )
    return {"letter": letters.key(about), "duplicate": False}
