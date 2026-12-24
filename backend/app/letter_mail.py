"""A letter that comes by e-mail goes to the letters list, never among the contractor's questions (owner, 25 Dec 2026: "there will be new
letters"). The rule leans to the questions: only an e-mail whose every paper carries a letter's number is taken. One that names a TQ,
CFC, IQ or RFI anywhere (subject, text, file names), has no paper, belongs to a question's thread or was held as a question before stays with
the questions exactly as it was; so does one whose files the app may not take. The e-mail's words stand beside the letter, for an
administrator, so nothing written in it is out of sight. Nothing is answered or sent.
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
_KINDS = (
    r"(?<![A-Za-z0-9])(?:TQs?|CFCs?|IQs?|RFIs?)(?![A-Za-z0-9])|technical\s+quer|conflict\s+finding|clarification\s+request"
    r"|request\s+for\s+(?:information|clarification)"
)
#: What makes an e-mail a question: in its text only the names of the forms, in its subject and file names also the plain words.
_QUESTION_TEXT = re.compile(_KINDS, re.IGNORECASE)
_QUESTION = re.compile(rf"{_KINDS}|\bquer(?:y|ies)\b|\bquestions?\b", re.IGNORECASE)


def _numbers(text: str | None) -> tuple[str, ...]:
    return letter_reader.numbers((text or "").replace("_", " "))


def _asks(text: str | None, words: re.Pattern[str] = _QUESTION) -> bool:
    said = (text or "").replace("_", " ")
    return bool(technical_query_subject.REF.search(said) or words.search(said))


def _held(conn, message, mailbox_id: str) -> tuple[bool, str | None]:
    """(it belongs to a question, the letter this very e-mail is already kept with)."""
    letters.ensure(conn)
    question = conn.execute(
        "SELECT 1 FROM query_messages WHERE COALESCE(mailbox_id,'')=? AND (provider_message_id=? OR provider_thread_id=?)",
        (mailbox_id, message.provider_message_id, message.thread_id),
    ).fetchone()
    kept = conn.execute(
        "SELECT letter FROM letter_mail WHERE mailbox_id=? AND provider_message_id=?",
        (mailbox_id, message.provider_message_id),
    ).fetchone()
    return question is not None, kept["letter"] if kept else None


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
        row, _, known = upload_mod.ingest(
            BytesIO(data), name, split_merged=False, grants=grants
        )
    except upload_mod.UploadError as exc:
        return False, exc.message
    letters.note_file(row["id"], name, actor)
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
    if any(_asks(t) for t in (message.subject, *names)) or _asks(
        message.body, _QUESTION_TEXT
    ):
        return None
    with connect() as conn:
        question, kept_with = _held(conn, message, mailbox_id)
    if question:
        return None
    if kept_with:
        return {"letter": kept_with, "duplicate": True}
    if not any(technical_query_zip.is_zip(n) or _numbers(n) for n in names):
        return None
    files = _files(message, fetch)
    papers = [(name, data) for name, data in files if data is not None]
    # every paper must carry a letter's number: one without may be a question's form, and an e-mail without a paper may ask anything
    if (
        not papers
        or not all(_numbers(name) for name, _ in papers)
        or any(_asks(name) for name, _ in files)
    ):
        return None
    about = (*_numbers(message.subject), *_numbers(papers[0][0]))[0]
    left = [name for name, data in files if data is None]
    refused = [
        name for name, data in papers if not store(name, data, admin_role, actor)[0]
    ]
    if len(refused) == len(papers):
        return None
    digest, ref = raw()
    with connect() as conn:
        letters.ensure(conn)
        conn.execute(
            "INSERT OR IGNORE INTO letter_mail(mailbox_id,provider_message_id,thread_id,letter,reference,subject,received_at,body,left_out,raw_hash,raw_ref,kept_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                mailbox_id,
                message.provider_message_id,
                message.thread_id,
                letters.key(about),
                about,
                message.subject,
                message.received_at,
                message.body,
                json.dumps([*left, *refused]),
                digest,
                ref,
                letters.now(),
            ),
        )
    return {"letter": letters.key(about), "duplicate": False}
