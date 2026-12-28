"""A .ZIP AN E-MAIL BROUGHT IS OPENED, and the Word and PDF forms inside are read like any other attachment (live, 23 Dec 2026: twenty
queries came in one evening, each with its form in a .zip, and the app said "no question was found").

WHAT IS MADE: one attachment row per file inside (`from_zip` names the zip's own row), in the zip's order. A Word or PDF file goes through the
very same safety check and library door as one attached directly (`gmail_worker.take_in`). Any other file, a zip inside the zip included, is
listed and never opened. The zip's row says `OPENED`, or `NOT_OPENED` with the reason in plain words.

SAFETY: nothing is unpacked to disk; no name inside is ever used as a path; every file is read to a limit counted on the bytes that really come
out, never on what the zip says of itself; a zip with a password, too many files or too much content is not opened at all.

A stop half way is taken up again: the rows are written in one step, and a row already filled is passed over. For e-mails stored before this
(`open_stored`) the zip is read again from the original e-mail kept on this computer, so nobody has to send it twice; a query a person has
worked on is left as it is. Nothing is deleted and nothing is sent."""

from __future__ import annotations

import hashlib
import io
import logging
import threading
import uuid
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any

from .db import connect

log = logging.getLogger(__name__)

OPENED = "zip_opened"
NOT_OPENED = "zip_not_opened"
MAX_ZIP_BYTES = 60_000_000
MAX_FILES = 100
#: Entries of the zip and of the Word files stored in it, counted before the zip's list is read.
MAX_ENTRIES = 20_000
MAX_FILE_BYTES = 100_000_000
MAX_TOTAL_BYTES = 200_000_000
#: The pieces a computer adds by itself: never listed.
_JUNK = ("__macosx/", ".ds_store", "thumbs.db", "desktop.ini")
_TYPES = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
_ONE = threading.Lock()


class Refused(ValueError):
    """The zip is not opened; the message is the reason the page shows."""


def is_zip(filename: str | None) -> bool:
    return str(filename or "").lower().endswith(".zip")


def _name(inside: str) -> str:
    """The file's bare name: no folder, no control character."""
    last = inside.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    clean = " ".join("".join(c if c.isprintable() else " " for c in last).split())
    if len(clean) > 200:
        clean = clean[:190] + Path(clean).suffix[:10]
    return clean or "file without a name"


def files_in(content: bytes) -> list[tuple[str, bytes | None]]:
    """(name, bytes) of every file in the zip, in its order; None for one that is only listed or is damaged. Raises `Refused`."""
    if len(content) > MAX_ZIP_BYTES:
        raise Refused("it is too large")
    if content.count(b"PK\x01\x02") > MAX_ENTRIES:
        raise Refused("it holds too many files")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as package:
            infos = [i for i in package.infolist() if not i.is_dir() and not _junk(i.filename)]
            if not infos:
                raise Refused("it is empty")
            if len(infos) > MAX_FILES:
                raise Refused("it holds too many files")
            if any(i.flag_bits & 0x1 for i in infos):
                raise Refused("it is locked with a password")
            out: list[tuple[str, bytes | None]] = []
            total = 0
            for info in infos:
                name = _name(info.filename)
                data = _read(package, info, min(MAX_FILE_BYTES, MAX_TOTAL_BYTES - total)) if _readable(name) else None
                total += len(data or b"")
                out.append((name, data))
            return out
    except Refused:
        raise
    except Exception as exc:  # noqa: BLE001 - not a zip, damaged: logged by its class only
        log.info("technical query: a zip could not be opened (%s)", type(exc).__name__)
        raise Refused("it is damaged or not a real zip file") from exc


def _junk(inside: str) -> bool:
    low = inside.replace("\\", "/").lower()
    return low.startswith(_JUNK[0]) or f"/{_JUNK[0]}" in low or low.rsplit("/", 1)[-1] in _JUNK[1:]


def _readable(name: str) -> bool:
    return name.lower().endswith(tuple(_TYPES))


def _read(package: zipfile.ZipFile, info: zipfile.ZipInfo, room: int) -> bytes | None:
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        return None
    try:
        with package.open(info) as stream:
            data = stream.read(room + 1)
    except Exception as exc:  # noqa: BLE001 - this one file is damaged; the others are still read
        log.info("technical query: a file in a zip could not be read (%s)", type(exc).__name__)
        return None
    if len(data) > room:
        raise Refused("its content is too large")
    return data


def _close(attachment_id: str, status: str, why: str | None = None) -> None:
    with connect() as conn:
        conn.execute("UPDATE query_attachments SET scan_status=?, scan_detail=? WHERE id=?", (status, why, attachment_id))


def _rows(zip_row: dict[str, Any], files: list[tuple[str, bytes | None]]) -> list[dict[str, Any]]:
    """One attachment row per file, written once; the same rows when a stop is taken up again."""
    from . import technical_queries as tq

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM query_attachments WHERE from_zip=?", (zip_row["id"],)).fetchone() is None:
            conn.executemany(
                "INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,sha256,created_at,from_zip) VALUES (?,?,?,?,?,?,?,?)",
                [
                    (str(uuid.uuid4()), zip_row["message_id"], name, _TYPES.get(Path(name).suffix.lower(), "application/octet-stream"),
                     len(data or b""), hashlib.sha256(data).hexdigest() if data is not None else None, tq.now(), zip_row["id"])
                    for name, data in files
                ],
            )  # fmt: skip
        conn.execute("COMMIT")
        return [dict(r) for r in conn.execute("SELECT * FROM query_attachments WHERE from_zip=? ORDER BY rowid", (zip_row["id"],))]


def open_attachment(query_id: str, attachment_id: str, content: bytes, actor_user_id: str | None, admin_role, after=lambda: None) -> bool:
    """Open one zip row of a query and take in the forms it holds, then do `after`; only then is it marked opened, so a stop anywhere is
    taken up again. True when it was opened by this call."""
    from . import attachment_safety, gmail_worker
    from .upload import UploadError

    with _ONE:
        with connect() as conn:
            row = conn.execute("SELECT * FROM query_attachments WHERE id=?", (attachment_id,)).fetchone()
        if row is None or row["scan_status"] in (OPENED, NOT_OPENED):
            return False
        try:
            files = files_in(content)
        except Refused as why:
            _close(attachment_id, NOT_OPENED, str(why))
            return False
        failed: Exception | None = None
        for stored, (name, data) in zip(_rows(dict(row), files), files, strict=True):
            if stored["document_id"] or (stored["scan_status"] != "pending" and not gmail_worker._given_up(stored)):
                continue
            if is_zip(name):
                _close(stored["id"], NOT_OPENED, "a zip inside a zip is not opened")
            if not _readable(name):
                continue
            if not data:
                _close(stored["id"], attachment_safety.UNREADABLE)
                continue
            try:
                gmail_worker.take_in(query_id, stored["id"], name, data, actor_user_id, admin_role)
            except UploadError as exc:  # this one file is no real PDF or Word file; the others go on
                log.info("technical query: a file in a zip was not accepted (%s)", type(exc).__name__)
                _close(stored["id"], attachment_safety.UNREADABLE, exc.message)
            except Exception as exc:  # noqa: BLE001 - it may go at the next try; the others go on
                log.warning("technical query: a file in a zip was not stored (%s)", type(exc).__name__)
                failed = failed or exc
        if failed:
            raise failed
        after()
        _close(attachment_id, OPENED)
        return True


def _from_mail(row) -> bytes | None:
    """The zip as it stands in the original e-mail kept on this computer; None when that e-mail is not there or is not the one stored."""
    from . import stored_paths

    path = stored_paths.stored_mail(row["raw_storage_ref"])
    if path is None:
        return None
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != row["raw_message_hash"]:
        return None
    found = [
        (part.get_filename(), part.get_payload(decode=True) or b"")
        for part in BytesParser(policy=policy.default).parsebytes(raw).walk()
        if not part.is_multipart() and is_zip(part.get_filename())
    ]
    found = [(name, data) for name, data in found if not row["size_bytes"] or len(data) == row["size_bytes"]]
    named = [data for name, data in found if name == row["filename"]] or [data for _name, data in found]  # a name can be decoded two ways
    return named[0] if len(set(named)) == 1 else None


def open_stored(stopping=lambda: False) -> int:
    """The zips of e-mails stored before the app could open them: each is opened once and its query prepared again."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT a.id, a.filename, a.size_bytes, a.message_id, m.query_id, m.raw_storage_ref, m.raw_message_hash, q.owner_user_id"
            " FROM query_attachments a JOIN query_messages m ON m.id=a.message_id JOIN technical_queries q ON q.id=m.query_id"
            " WHERE lower(a.filename) LIKE '%.zip' AND a.from_zip IS NULL AND a.scan_status='pending' AND m.is_inbound=1"
            " AND m.raw_storage_ref IS NOT NULL AND q.status IN ('received','triage','drafting','awaiting_review') ORDER BY m.received_at, a.rowid"
        ).fetchall()
    opened = 0
    for row in rows:
        if stopping():
            break
        try:
            opened += _open_stored(row)
        except Exception as exc:  # noqa: BLE001 - logged by its class; the next start tries this one again
            log.warning("technical query: a stored zip was not opened (%s)", type(exc).__name__)
    return opened


def _open_stored(row) -> bool:
    from . import access, technical_query_bundle, technical_query_files
    from .config import settings

    with connect() as conn:
        if conn.execute(technical_query_bundle._UNTOUCHED, (row["query_id"],)).fetchone() is None:
            return False  # a person works on it: its reply stays as it is
    content = _from_mail(row)
    if content is None:
        _close(row["id"], NOT_OPENED, "the original e-mail is no longer on this computer: send it again")
        return False
    admin_role = None
    if settings.auth_mode != access.AUTH_DISABLED:
        admin_role, held = access.upload_admin_role(row["owner_user_id"])
        if not held:
            raise PermissionError("the query's owner must hold the administrator role")

    def prepare() -> None:
        with connect() as conn:  # its files are looked at again: a form may belong to another number
            conn.execute("UPDATE query_messages SET files_checked_at=NULL WHERE id=?", (row["message_id"],))
        technical_query_files.split_query(row["query_id"])
        technical_query_bundle.split_query(row["query_id"])
        if not technical_query_files.closed(row["query_id"]):
            technical_query_bundle._write_again(row)

    return open_attachment(row["query_id"], row["id"], content, row["owner_user_id"], admin_role, prepare)
