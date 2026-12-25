"""A letter that comes by e-mail goes to the letters list, never among the contractor's questions (owner, 25 Dec 2026: "there will be new
letters"). The rule is a short list of what IS a letter's e-mail, not of
what a question looks like (three reviews showed that no such list is ever complete): every file is a PDF or Word paper that carries a
letter's number and can be read at once, one of them reads as the letter, none names a question's form, and the text says only that a letter
comes. Every other e-mail goes the way it always did, and a letter in it still stands in the letters list, read from its file. The e-mail's
words stand beside the letter, for an administrator. Nothing is answered or sent.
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
#: The names of the question forms, however written ("TQ00004", "T.Q. 4", "TQNo4", "R.F.I. 12").
_FORMS = (
    r"(?<![A-Za-z0-9])(?:T[\s.-]{0,2}Q|C[\s.-]{0,2}F[\s.-]{0,2}C|I\.?Q|R[\s.-]{0,2}F[\s.-]{0,2}I)s?(?:\.|\d+|no\b|no\.?\s*\d+)?(?![A-Za-z])"
    r"|technical\s+quer|conflict\s+finding|\brequests?\s+for\s+(?:information|clarification)"
)
_FORM = re.compile(_FORMS, re.IGNORECASE)
_QUESTION = re.compile(
    rf"{_FORMS}|\bclarif\w*|\bquer(?:y|ies)\b|\bquestions?\b|\b[ei]nquir\w*|\?",
    re.IGNORECASE,
)
#: The only words a covering text is made of. One word more, and somebody may be asking something: the e-mail stays with the questions.
_COVER = frozenset(
    ["a", "above", "acknowledge", "all", "an", "and", "attached", "attachment", "attachments", "company", "contractor", "copy", "dated", "dear", "document", "documents", "enclosed", "find", "file", "files", "following", "for", "forwarded", "from", "fw", "fwd", "good", "hello", "herewith", "hi", "hereby", "in", "afternoon", "day", "evening", "kindly", "letter", "letters", "madam", "mentioned", "morning", "new", "no", "number", "of", "on", "our", "official", "pdf", "please", "re", "receipt", "record", "records", "ref", "reference", "regarding", "see", "signed", "sir", "sirs", "subject", "submitted", "team", "the", "their", "this", "to", "transmittal", "transmitted", "we", "with", "you", "your"]
)
#: The words of a greeting and of a signature. A name in them must be the sender's own, or stand behind a title: no other word is taken for one.
_MANNERS = frozenset(
    ["best", "control", "controller", "coordinator", "director", "eng", "engineer", "faithfully", "gentlemen", "head", "kind", "ltd", "manager",
     "many", "project", "regards", "sincerely", "thank", "thanks", "truly", "warm", "yours"]
)  # fmt: skip
_TITLED = re.compile(r"\b(?:mr|mrs|dr)\b\.?[ ]?[^\W\d_]{2,20}\b", re.IGNORECASE)
#: "contract" and "contracts" are covering words only in somebody's title.
_CONTRACTS_PERSON = re.compile(r"\bcontracts?[ ]+(?:administrator|control(?:ler)?|coordinator|director|engineer|head|manager)\b", re.IGNORECASE)
#: Words that ask for something: never taken from the sender's name or address ("approvals@...").
_ASKING = re.compile(r"repl(?:y|ies)|respon\w*|review\w*|approv\w*|invoic\w*|pay\w*|claims?|confirm\w*|advis\w*|urgent\w*|action\w*|comment\w*|submi\w*|provid\w*|need\w*")
_PHONE = re.compile(r"\b(?:tel|phone|mobile|mob|fax)\b[ .:]{0,3}\+?[\d ()-]{6,20}", re.IGNORECASE)
#: The lawyers' sentence under a company's e-mails: one sentence, never what follows it.
_DISCLAIMER = re.compile(
    r"^(?=[^.\n]*\bconfidential)(?=[^.\n]*\brecipient)\s*(?:this|the)\s+(?:e-?mail|message|communication)\b[^.\n?!:;]*(?:[.!:;]|$)",
    re.IGNORECASE | re.MULTILINE,
)


def _numbers(text: str | None) -> tuple[str, ...]:
    return letter_reader.numbers((text or "").replace("_", " "))


def _asks(text: str | None) -> bool:
    said = (text or "").replace("_", " ")
    return bool(technical_query_subject.REF.search(said) or _QUESTION.search(said))


def _covers(text: str | None, sender: str | None = None) -> bool:
    """The text says nothing but that a letter comes with it: every word of it, greeting and signature too, is known beforehand, a number of a
    letter, or a word of the sender's own name and address."""
    said = (text or "").replace("_", " ")
    if len(said) > 4000 or _asks(said):
        return False
    said = _DISCLAIMER.sub("", said)
    for number in _numbers(said):
        said = re.sub(re.escape(number), " ", said, flags=re.IGNORECASE)
    said = _PHONE.sub(" ", _TITLED.sub(" ", _CONTRACTS_PERSON.sub(" ", said)))
    known = _COVER | _MANNERS | {w for w in re.findall(r"\w+", (sender or "").lower()) if not _ASKING.fullmatch(w)}
    return all(w in known for w in re.findall(r"\w+", said.lower()))


def _pages(name: str, data: bytes) -> list[str]:
    """The text of a paper: a PDF's first pages, a Word file with its headers and footers first (a form's number stands there)."""
    if name.lower().endswith(".pdf"):
        with pdf_guard.open_pdf(stream=data, filetype="pdf") as doc:
            return [doc[n].get_text() for n in range(min(len(doc), 6))]
    with zipfile.ZipFile(BytesIO(data)) as book:
        parts = [x for x in book.namelist() if re.fullmatch(r"word/(?:header|footer)\d*\.xml", x)]
        xml = "\n".join(book.read(x).decode("utf-8", "replace") for x in (*parts, "word/document.xml"))
    return [html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</w:p>|<w:br/>|<w:tab/>", "\n", xml)))]


def _is_the_letter(name: str, pages: list[str]) -> bool:
    return letter_reader.is_letter(letter_reader.read("\n\f".join(pages), name))


def _all_letter(papers: list[tuple[str, bytes]]) -> bool:
    """Every paper can be read here and now (a scan cannot), none names a question's form, and one of them is the letter itself."""
    read = [(name, _pages(name, data)) for name, data in papers]
    return all(
        "".join(pages).strip()
        and not any(_FORM.search(p) or technical_query_subject.REF.search(p) for p in pages)
        for _, pages in read
    ) and any(_is_the_letter(name, pages) for name, pages in read)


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
    # the subject may name the letter by its title; without a letter's number it may say only that a letter comes
    named = bool(_numbers(message.subject)) and not _asks(message.subject)
    blank = bool(message.body) and not message.body.strip()  # its words may stand in a part the app did not take
    if (
        blank
        or not (named or _covers(message.subject))
        or not _covers(message.body, message.from_address)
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
    # a file that is not read, or a paper without a letter's number, may be a question's: then all of it stays with the questions
    if (
        not papers
        or len(papers) < len(files)
        or not all(_numbers(name) for name, _ in papers)
        or any(_asks(name) for name in names)
        or any(_asks(name) for name, _ in files)
        or not _all_letter(papers)
    ):
        return None
    # the letter it brings, not one it only answers: a number of the subject counts when a paper carries it
    brought = [n for name, _ in papers for n in _numbers(name)]
    about = next((n for n in _numbers(message.subject) if n in brought), brought[0])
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
                json.dumps(refused),
                digest,
                ref,
                letters.now(),
            ),
        )
    return {"letter": letters.key(about), "duplicate": False}
