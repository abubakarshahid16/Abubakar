"""A letter that comes by e-mail goes to the letters list, never among the contractor's questions (owner, 25 Dec 2026: "there will be new
letters"). The rule leans to the questions: an e-mail is taken only when every paper carries a letter's number, none is a question's
form inside, and neither subject, text nor file names ask anything. Every other one (also in a question's thread, held as a question before,
without a paper, or with files the app may not take) goes the way it always did. The e-mail's words stand beside the letter, for an
administrator. Nothing is answered or sent.
"""

from __future__ import annotations

import html
import json
import re
import zipfile
from collections.abc import Callable
from io import BytesIO

from . import (
    attachment_safety,
    correspondence,
    letter_reader,
    letters,
    pdf_guard,
    technical_query_subject,
    technical_query_zip,
)
from . import upload as upload_mod
from .db import connect

#: Why the import does not count it among the questions.
IN_LETTERS = "kept in the letters list"
#: The names of the question forms, however written ("TQ00004", "T.Q. 4", "RFI-12").
_FORMS = (
    r"(?<![A-Za-z0-9])(?:T\.?\s?Q|CFC|I\.?Q|RFI)s?(?:\.|\d+)?(?![A-Za-z])|technical\s+quer|conflict\s+finding"
    r"|\bclarif\w*|\bquer(?:y|ies)\b|\bquestions?\b|\b[ei]nquir\w*|\brequests?\s+for\s+information|\?"
)
_QUESTION = re.compile(_FORMS, re.IGNORECASE)
#: What the text of a mail says when it wants an answer of its own, beside the letter it brings.
_REQUEST = re.compile(
    rf"{_FORMS}|\b(?:confirm|advise|explain|which|what|whether|how|inform\s+us|let\s+us\s+know|answer|respond|response|urgent\w*)\b"
    r"|\bplease\s+(?:provide|send|give|reply|tell|state|specify)\b",
    re.IGNORECASE,
)
#: The title of a question's form, on a line of its own.
_FORM_TITLE = re.compile(
    r"^\s*(?:technical\s+query|conflict\s+finding\s+clarification|information\s+query|request\s+for\s+(?:information|clarification))"
    r"(?:\s+form)?\s*(?:\([^)\n]{1,12}\))?\s*$",
    re.IGNORECASE | re.MULTILINE,
)
#: What every covering mail says, and a link: neither asks anything.
_POLITE = re.compile(
    r"https?://\S+|\b(?:confirm|acknowledge)\s+(?:the\s+|its\s+|your\s+|safe\s+)?receipt\b"
    r"|\b(?:should|if)\s+you\s+(?:have|need|require)\s+any[^.\n?]*|\b(?:do\s+not|don.t)\s+hesitate[^.\n?]*",
    re.IGNORECASE,
)


def _numbers(text: str | None) -> tuple[str, ...]:
    return letter_reader.numbers((text or "").replace("_", " "))


def _asks(text: str | None) -> bool:
    said = (text or "").replace("_", " ")
    return bool(technical_query_subject.REF.search(said) or _QUESTION.search(said))


def _wants_an_answer(body: str | None) -> bool:
    said = _POLITE.sub(" ", body or "")
    return _asks(said) or bool(_REQUEST.search(said))


def _is_form(name: str, data: bytes) -> bool:
    """The paper itself is a TQ, CFC or IQ form, whatever its file is called (`correspondence.recognise`, the one judge of that)."""
    if name.lower().endswith(".pdf"):
        with pdf_guard.open_pdf(stream=data, filetype="pdf") as doc:
            pages = [doc[n].get_text() for n in range(min(len(doc), 3))]
    else:
        with zipfile.ZipFile(BytesIO(data)) as book:
            xml = book.read("word/document.xml").decode("utf-8", "replace")
        pages = [html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</w:p>|<w:br/>", "\n", xml)))]
    return any(
        _FORM_TITLE.search(pages[n])
        or correspondence.recognise("", pages[n:]).kind in ("TQ", "CFC", "IQ")
        for n in range(len(pages))
    )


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
    other = letters.note_file(row["id"], name, actor)
    if other:
        return True, f"the app already holds this file as letter {other}"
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
    if any(_asks(t) for t in (message.subject, *names)) or _wants_an_answer(
        message.body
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
        or any(_is_form(name, data) for name, data in papers)
    ):
        return None
    # the letter it brings, not one it only answers: a number of the subject counts when a paper carries it
    brought = [n for name, _ in papers for n in _numbers(name)]
    about = next((n for n in _numbers(message.subject) if n in brought), brought[0])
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
