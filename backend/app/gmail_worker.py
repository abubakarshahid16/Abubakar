"""Retry-safe Gmail notification worker boundary."""

from __future__ import annotations

import base64
import hashlib
import logging
import os
from email.utils import parseaddr
from io import BytesIO
from typing import Any

import httpx

from . import access, attachment_safety, letter_mail, technical_query_bundle, technical_query_files, technical_query_zip
from . import upload as upload_mod
from .config import settings
from .db import connect
from .gmail_client import GmailApiClient
from .technical_queries import (
    import_message,
    link_attachment,
    mark_filed,
    now,
    unfiled_attachment_ids,
)
from .technical_query_replies import ALREADY, ATTACHED, NO_QUERY
from .technical_query_replies import attach as attach_reply
from .technical_query_replies import held as replies_held

log = logging.getLogger(__name__)


def _store_raw_email(raw: bytes) -> tuple[str, str]:
    if not raw or len(raw) > 50_000_000:
        raise ValueError("the original email is empty or too large")
    digest = hashlib.sha256(raw).hexdigest()
    folder = settings.data_dir / "technical_query_mail"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    path = folder / f"{digest}.eml"
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return digest, str(path)
    with os.fdopen(descriptor, "wb") as output:
        output.write(raw)
    return digest, str(path)


#: Why a listed message is not imported (the import job counts each, so the screen never says "imported" of one that was not).
OWN_MAIL = "sent from this mailbox (your own replies)"
#: The app's own test copy (`technical_query_send`) read back: it answered nobody, so it is never kept as a reply "sent by us".
TEST_COPY = "a test copy the app sent to this mailbox"
OTHER_LABEL = "not under the chosen label"
DRAFT_MAIL = "a draft that was not sent"
#: A reply the app sent to COMPANY's own engineer for a check, or that engineer's answer (`technical_query_check_mail`): no query.
CHECK_MAIL = "a check by COMPANY's own engineer"


def skip_reason(
    message, label_id: str | None, mailbox_address: str | None
) -> str | None:
    """`OTHER_LABEL`, `CHECK_MAIL`, `OWN_MAIL`, `TEST_COPY`, or None for a message to import (the one rule `_process_message` and the import job's count share)."""
    if label_id and label_id not in message.label_ids:
        return OTHER_LABEL
    if "DRAFT" in message.label_ids:  # not sent yet: when it goes, Gmail puts another message in its place
        return DRAFT_MAIL
    from . import letter_check_mail, technical_query_check_mail

    if any(m.ours(getattr(message, "thread_id", None), message.subject, message.from_address) for m in (technical_query_check_mail, letter_check_mail)):
        return CHECK_MAIL
    if (
        mailbox_address
        and parseaddr(message.from_address)[1].casefold() == mailbox_address.casefold()
    ):
        from .technical_query_send import is_test_copy_subject

        return TEST_COPY if is_test_copy_subject(message.subject) else OWN_MAIL
    return None


def attach_own(
    client, message_id: str, message, mailbox_id: str, actor_user_id: str | None
) -> str:
    """Our own reply attached to its query, marked sent by us (`technical_query_replies`): `ATTACHED`, or `NO_QUERY` when no query of
    its number or thread is held yet (nothing stored; the import tries it again once the other messages are in)."""
    data = {
        "provider": "gmail", "mailbox_id": mailbox_id, "provider_message_id": message.provider_message_id,
        "provider_thread_id": message.thread_id, "from_address": message.from_address, "to_addresses": message.to_addresses,
        "cc_addresses": message.cc_addresses, "subject": message.subject, "body": message.body, "received_at": message.received_at,
    }  # fmt: skip
    if replies_held(
        data
    ):  # read again: already stored with its query, nothing is added
        return ALREADY
    kept = attach_reply(
        data,
        actor_user_id,
        raw=lambda: _store_raw_email(client.raw_message(message_id)),
    )
    return ATTACHED if kept else NO_QUERY


def take_in(
    query_id: str, attachment_id: str, filename: str, content: bytes, actor_user_id: str | None, admin_role
) -> dict[str, Any] | None:
    """One Word or PDF file of an e-mail: checked, stored in the library and linked to its attachment row. None when it was not linked."""
    checked = attachment_safety.check_before_library(content)
    if (
        checked["status"] != attachment_safety.CLEAN
    ):  # flagged or unreadable: it never enters the library
        with connect() as conn:
            conn.execute(
                "UPDATE query_attachments SET scan_status=?,scan_detail=? WHERE id=?",
                (
                    checked["status"],
                    ", ".join(checked["findings"]) or None,
                    attachment_id,
                ),
            )
        return None
    with connect() as conn:
        flagged_before = unfiled_attachment_ids(conn)
    row, _, duplicate_of = upload_mod.ingest(
        BytesIO(content), filename, split_merged=False
    )
    if duplicate_of is not None and settings.auth_mode != access.AUTH_DISABLED:
        if not access.scope_for_user(actor_user_id).may_read_attachment(row["id"]):
            raise PermissionError(
                "the duplicate attachment document is not readable"
            )
    elif admin_role is not None:
        access.grant_uploaded_document_to_admin(
            row["id"], admin_role, actor_user_id
        )
    item = link_attachment(
        query_id, attachment_id, row["id"], actor_user_id, actor_user_id, False, settings.auth_mode == access.AUTH_DISABLED
    )
    if duplicate_of is not None and row["id"] not in flagged_before:
        with (
            connect() as conn
        ):  # a paper the library already held is not hidden by being attached to a query
            mark_filed(conn, row["id"], actor_user_id)
    return item


def _content(client, message, source: dict[str, Any]) -> bytes | None:
    """An attachment's bytes; None when the message does not give them."""
    if source.get("attachment_id"):
        content = client.attachment(message.provider_message_id, source["attachment_id"])
    elif source.get("inline_data"):
        encoded = source["inline_data"]
        content = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    else:
        return None
    if source["size_bytes"] and len(content) != source["size_bytes"]:
        raise ValueError("the Gmail attachment size did not match its metadata")
    return content


#: Why a file is not in the library although nothing is known to be wrong with it: importing its e-mail again tries it once more.
GIVEN_UP = "It could not be fetched or stored"


def _not_stored(attachment_id: str, why: str) -> None:
    """A file of an e-mail that is not in the library (or a zip, with its files that are not): the page names it with the reason, and
    nothing waits for it any more."""
    with connect() as conn:
        conn.execute(
            "UPDATE query_attachments SET scan_status=?, scan_detail=? WHERE (id=? OR from_zip=? AND scan_status='pending') AND document_id IS NULL",
            (attachment_safety.UNREADABLE, why, attachment_id, attachment_id),
        )


def _given_up(attachment: dict[str, Any]) -> bool:
    return not attachment.get("document_id") and attachment.get("scan_status") == attachment_safety.UNREADABLE and attachment.get("scan_detail") == GIVEN_UP


def _papers_in(message_id: str) -> tuple[set[str], bool]:
    """The files of an e-mail that are in the library, those of its zips too, and whether one was given up."""
    with connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT id, document_id, split_at, scan_status, scan_detail FROM query_attachments WHERE message_id=?", (message_id,))]
    return {r["id"] for r in rows if r["document_id"] or r["split_at"]}, any(_given_up(r) for r in rows)


def _prepared_since(query_id: str, at: str | None) -> bool:
    """The query was prepared after this e-mail was stored: without the files that were still to come."""
    from . import technical_query_jobs

    with connect() as conn:
        job = technical_query_jobs.latest(conn, query_id)
    return bool(job and at and str(job["created_at"]) >= str(at))


#: The e-mails whose papers Google did not hand over once, while the app looked for a letter.
_WAITED: set[tuple[str, str]] = set()


def _process_message(
    client: GmailApiClient,
    message_id: str,
    *,
    mailbox_id: str,
    actor_user_id: str,
    admin_role,
    label_id: str | None,
    mailbox_address: str | None,
    message=None,
    last_try: bool = False,
) -> dict[str, Any] | None:
    """Import one message with its PDF attachments. None when it is not one to import (another label, or the mailbox's own mail).
    `message` is the already fetched message (the import job fetches it first so a failure can be named by its subject).
    `last_try`: nobody comes back for this message by itself, so a file that fails now is named and the query is prepared without it."""
    message = message or client.message(message_id)
    why = skip_reason(message, label_id, mailbox_address)
    if (
        why == OWN_MAIL
    ):  # our own reply: kept with the query it answers, never a new query
        return {
            "message_id": message_id,
            "duplicate": True,
            "own_reply": attach_own(
                client, message_id, message, mailbox_id, actor_user_id
            ),
        }
    if why:
        return None
    from .gmail_import_jobs import _outage

    fetched: dict[int, bytes | None] = {}

    def content_of(source: dict[str, Any]) -> bytes | None:  # asked for twice, fetched once
        if id(source) not in fetched:
            fetched[id(source)] = _content(client, message, source)
        return fetched[id(source)]

    try:  # a letter is no question: it goes to the letters list
        letter = letter_mail.take(message, mailbox_id, actor_user_id, admin_role, content_of, lambda: _store_raw_email(client.raw_message(message_id)))
    except Exception as exc:  # noqa: BLE001 - whatever fails there, the e-mail goes the way it always did
        if is_transient(exc) and (mailbox_id, message_id) not in _WAITED:
            _WAITED.add((mailbox_id, message_id))  # Google did not answer: one more try, then it is stored among the questions, never left out
            raise
        log.warning("letter mail: not taken as a letter (%s)", type(exc).__name__)
        letter = None
    if letter:
        return {"message_id": message_id, **letter}
    raw_hash, raw_ref = _store_raw_email(client.raw_message(message_id))
    item, duplicate = import_message(
        {
            "provider": "gmail",
            "mailbox_id": mailbox_id,
            "provider_message_id": message.provider_message_id,
            "provider_thread_id": message.thread_id,
            "from_address": message.from_address,
            "to_addresses": message.to_addresses,
            "cc_addresses": message.cc_addresses,
            "subject": message.subject,
            "body": message.body,
            "received_at": message.received_at,
            "raw_message_hash": raw_hash,
            "raw_storage_ref": raw_ref,
            "attachments": message.attachments,
        },
        actor_user_id,
        False,
        settings.auth_mode == access.AUTH_DISABLED,
    )
    stored_message = next(
        row
        for row in item["messages"]
        if row["provider_message_id"] == message.provider_message_id
    )
    failed: Exception | None = None
    before, waited = _papers_in(stored_message["id"])
    for source, stored in zip(
        message.attachments, [a for a in stored_message["attachments"] if not a.get("split_from") and not a.get("from_zip")], strict=True
    ):
        # a PDF or a Word (.docx) attachment is read, also inside a .zip; a picture, a macro file or another format is not (the page names each one not read)
        if (
            stored["document_id"]
            or stored.get("split_at")
            or source.get("inline_picture")
            or not source["filename"].lower().endswith((".pdf", ".docx", ".zip"))
            or stored.get("scan_status") in (technical_query_zip.OPENED, technical_query_zip.NOT_OPENED)
        ):
            continue
        late = _given_up(stored)
        try:  # one file that cannot be stored never stops the others (28 Dec 2026: the good form behind it was lost)
            content = content_of(source)
            if content is None:
                _not_stored(stored["id"], "The e-mail holds no content for it")
            elif technical_query_zip.is_zip(source["filename"]):  # the forms inside are read like any other attachment
                technical_query_zip.open_attachment(item["id"], stored["id"], content, actor_user_id, admin_role)
            else:
                item = take_in(item["id"], stored["id"], source["filename"], content, actor_user_id, admin_role) or item
        except upload_mod.UploadError as exc:  # no real PDF or Word file: trying again gives the same
            log.info("gmail import: an attachment was not accepted (%s)", exc.code)
            _not_stored(stored["id"], exc.message)
        except Exception as exc:  # noqa: BLE001 - tried again with the message; at its last try the file is named and the query goes on
            if _outage(exc) or not (late or last_try or _tries(mailbox_id, message_id) >= MAX_TRIES - 1):
                failed = failed or exc
            else:
                log.warning("gmail import: an attachment was not stored (%s)", type(exc).__name__)
                _not_stored(stored["id"], GIVEN_UP)
    # a file came that a reply was prepared without: the e-mail is looked at again
    came_late = bool(_papers_in(stored_message["id"])[0] - before) and (waited or _prepared_since(item["id"], stored_message.get("created_at")))
    if failed and not came_late:  # the other files are in; the reply is prepared when this one is too
        raise failed
    if came_late:
        with connect() as conn:
            conn.execute("UPDATE query_messages SET files_checked_at=NULL WHERE id=?", (stored_message["id"],))
    if item.get("id"):  # a file holding many query forms gives each form its own query; a fault never stops the import
        technical_query_files.split_query(item["id"])  # and so does an e-mail with one file per form
        technical_query_bundle.split_query(item["id"])
    if not technical_query_files.closed(item.get("id")):  # a repeated import (a file could not be fetched the first time): only for a new e-mail
        if not (came_late and technical_query_bundle.prepare_again(item["id"])):
            auto_prepare(item.get("id"), actor_user_id, repeated=duplicate)
    if failed:
        raise failed
    return {"query_id": item.get("id"), "duplicate": duplicate}


def auto_prepare(query_id: str | None, actor_user_id: str | None, repeated: bool = False) -> None:
    """A NEW query's evidence is prepared at once, in the background, one query at a time (the evidence job's one thread), with the mailbox
    owner's read scope, so an engineer opens a query that is already prepared (lead-4 and the planner, 26 Nov 2026). A query prepared
    already is prepared again only for an e-mail that came since (`technical_query_follow_up`); a fault here never stops the import (the engineer can still press "Prepare evidence")."""
    from . import technical_query_app_draft, technical_query_follow_up, technical_query_jobs

    if not query_id:
        return
    try:
        with connect() as conn:
            job = technical_query_jobs.latest(conn, query_id)
            # a repeated import of an old query without a job prepares nothing; one whose first import broke off is still new
            if (job is None and repeated and not technical_query_app_draft._new(query_id)) or job is not None and not technical_query_follow_up.came_after(conn, query_id, job["created_at"]):
                return
        scope = access.scope_for_user(actor_user_id)
        technical_query_jobs.enqueue(
            query_id,
            scope.readable_with_attachments,
            scope.user_id,
            scope.is_admin,
            scope.unrestricted,
            start_thread=False,
            follow_up=job is not None,
        )
    except Exception as exc:  # noqa: BLE001 - logged by its class; the import goes on, and the query's history says so (D2)
        log.info(
            "technical query: evidence not queued after import (%s)", type(exc).__name__
        )
        _evidence_not_queued(query_id, actor_user_id, exc)


MAX_TRIES = 3


def is_transient(exc: BaseException) -> bool:
    """A failure that says nothing about the message: the network, a Google 429 or a Google 5xx. Retried later (with a longer wait), never counted."""
    if isinstance(exc, httpx.TransportError):
        return True
    return isinstance(exc, httpx.HTTPStatusError) and (
        exc.response.status_code == 429 or exc.response.status_code >= 500
    )


def is_gone(client, message_id: str, exc: BaseException) -> bool:
    """Google says twice that this very message does not exist any more. A missing attachment of a mail that is there is a failure, and said."""
    if not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code != 404:
        return False
    try:
        client.message(message_id)
    except httpx.HTTPStatusError as again:
        return again.response.status_code == 404
    except Exception:  # noqa: BLE001 - not known: it is counted as a failure
        return False
    return False


def _tries(mailbox_id: str, message_id: str) -> int:
    """How often the poll failed on this message so far."""
    with connect() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gmail_failed_messages'").fetchone() is None:
            return 0
        row = conn.execute("SELECT tries FROM gmail_failed_messages WHERE mailbox_id=? AND provider_message_id=?", (mailbox_id, message_id)).fetchone()
    return int(row[0]) if row else 0


def _note_failure(mailbox_id: str, message_id: str, exc: Exception, gone: bool = False) -> int:
    """Count one failed import of this message and say why in plain words (the exception type only, never its text). Returns the tries."""
    with connect() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS gmail_failed_messages(mailbox_id TEXT NOT NULL, provider_message_id TEXT NOT NULL, tries INTEGER NOT NULL, "
            "reason TEXT NOT NULL, state TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(mailbox_id, provider_message_id))"
        )
        row = conn.execute(
            "SELECT tries FROM gmail_failed_messages WHERE mailbox_id=? AND provider_message_id=?",
            (mailbox_id, message_id),
        ).fetchone()
        tries = (row["tries"] if row else 0) + 1
        state = "gone" if gone else "failed" if tries >= MAX_TRIES else "retrying"
        conn.execute(
            "INSERT OR REPLACE INTO gmail_failed_messages(mailbox_id,provider_message_id,tries,reason,state,updated_at) VALUES (?,?,?,?,?,?)",
            (
                mailbox_id,
                message_id,
                tries,
                f"the message could not be imported ({type(exc).__name__})",
                state,
                now(),
            ),
        )
    return tries


def give_up(mailbox_id: str, message_id: str, exc: Exception) -> None:
    """A mail that cannot even be looked at is said on the page at once."""
    while _note_failure(mailbox_id, message_id, exc) < MAX_TRIES:
        pass


def forget_failure(mailbox_id: str, message_id: str | None = None, up_to: str | None = None) -> None:
    """A failed message was read after all; with no message: a person has looked at every one that was given up (until `up_to`, the newest the page showed)."""
    with connect() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gmail_failed_messages'").fetchone() is None:
            return
        if message_id is not None:
            conn.execute("DELETE FROM gmail_failed_messages WHERE mailbox_id=? AND provider_message_id=?", (mailbox_id, message_id))
        else:
            conn.execute("UPDATE gmail_failed_messages SET state='seen' WHERE mailbox_id=? AND state='failed' AND (? IS NULL OR updated_at<=?)", (mailbox_id, up_to, up_to))


def given_up(conn, mailbox_id: str) -> list[str]:
    """When the poll gave up on a message (the newest first): each may be a new query that is in no list. Said on the page until it is read or a person has looked."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gmail_failed_messages'").fetchone() is None:
        return []
    return [r["updated_at"] for r in conn.execute(
        "SELECT f.updated_at FROM gmail_failed_messages f WHERE f.mailbox_id=? AND f.state='failed' AND NOT EXISTS (SELECT 1 FROM query_messages m WHERE m.mailbox_id=f.mailbox_id AND m.provider_message_id=f.provider_message_id) "
        "ORDER BY f.updated_at DESC", (mailbox_id,))]  # fmt: skip


def set_aside_gone(client: GmailApiClient, mailbox_id: str) -> int:
    """A person asked to read the given-up messages again: one that Google says twice does not exist any more is kept as `gone`, so the page stops
    asking for it (25 Dec 2026: two old numbers of our own changed drafts stood there after every new try). Returns how many."""
    with connect() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gmail_failed_messages'").fetchone() is None:
            return 0
        ids = [r[0] for r in conn.execute("SELECT provider_message_id FROM gmail_failed_messages WHERE mailbox_id=? AND state='failed'", (mailbox_id,))]
    aside = 0
    for message_id in ids:
        try:
            client.message(message_id)
        except httpx.HTTPError as exc:  # anything but a double 404 is not known now: the page goes on saying it
            if not is_gone(client, message_id, exc):
                continue
            with connect() as conn:
                aside += conn.execute("UPDATE gmail_failed_messages SET state='gone' WHERE mailbox_id=? AND provider_message_id=? AND state='failed'",
                                      (mailbox_id, message_id)).rowcount  # fmt: skip
    return aside


def process_history(
    client: GmailApiClient,
    history_id: str,
    actor_user_id: str,
    *,
    mailbox_id: str,
    message_ids: list[str] | None = None,
    label_id: str | None = None,
    mailbox_address: str | None = None,
) -> list[dict[str, Any]]:
    from .gmail_import_jobs import _outage

    if not actor_user_id or not mailbox_id:
        raise ValueError("a mailbox owner and mailbox identity are required")
    admin_role = None
    if settings.auth_mode != access.AUTH_DISABLED:
        admin_role, held = access.upload_admin_role(actor_user_id)
        if not held:
            raise PermissionError("the mailbox owner must hold the administrator role")
    results = []
    for message_id in (
        message_ids if message_ids is not None else client.history(history_id, label_id)
    ):
        try:
            result = _process_message(
                client,
                message_id,
                mailbox_id=mailbox_id,
                actor_user_id=actor_user_id,
                admin_role=admin_role,
                label_id=label_id,
                mailbox_address=mailbox_address,
            )
        except Exception as exc:  # noqa: BLE001 - one bad message is counted, marked and, after MAX_TRIES, stepped over; never logged by text
            if is_gone(client, message_id, exc):  # a draft that went out, a deleted mail: nothing to read. Kept as a trace, and the poll goes on
                log.info("gmail import: a message is not in the mailbox any more")
                _note_failure(mailbox_id, message_id, exc, gone=True)
                continue
            log.warning("gmail import: a message failed (%s)", type(exc).__name__)
            if is_transient(exc) or _outage(exc):
                raise  # an outage, a grant withdrawn (401, 403), a refusal to answer now (429) or a Google fault (5xx): the message is fine, so it is not counted as bad
            if _note_failure(mailbox_id, message_id, exc) < MAX_TRIES:
                raise  # the cursor stays: it is tried again at the next poll
            continue
        if result is not None:
            results.append(result)
    # our own replies that came before the message they answer: tried once more now that the rest is in
    for n, result in enumerate(results):
        if result.get("own_reply") == NO_QUERY:
            message = client.message(result["message_id"])
            results[n] = {
                **result,
                "own_reply": attach_own(
                    client, result["message_id"], message, mailbox_id, actor_user_id
                ),
            }
    return [
        r for r in results if r.get("own_reply") != NO_QUERY
    ]  # a reply of ours with no query was not stored


def poll_mailbox(
    client: GmailApiClient, mailbox_id: str, actor_user_id: str
) -> list[dict[str, Any]]:
    """Advance the cursor only after every changed message is persisted."""
    with connect() as conn:
        mailbox = conn.execute(
            "SELECT id,owner_user_id,email,last_history_id,label_id,connection_state FROM gmail_mailboxes WHERE id=?",
            (mailbox_id,),
        ).fetchone()
    if (
        mailbox is None
        or mailbox["owner_user_id"] != actor_user_id
        or mailbox["connection_state"] != "active"
        or not mailbox["label_id"]
    ):
        raise PermissionError("mailbox is not active for this user")
    old_cursor = mailbox["last_history_id"]
    cursor_lost = False
    try:
        message_ids, next_cursor = client.history_delta(old_cursor, mailbox["label_id"])
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 404:
            raise
        # Gmail expires history cursors. Capture a new cursor before listing
        # current labelled mail so arrivals during the full scan are replayed.
        next_cursor = str(client.profile().get("historyId") or "")
        if not next_cursor:
            raise RuntimeError("Gmail did not return a recovery cursor") from exc
        message_ids = client.list_message_ids(mailbox["label_id"])
        cursor_lost = True
    results = process_history(
        client,
        old_cursor,
        actor_user_id,
        mailbox_id=mailbox_id,
        message_ids=message_ids,
        label_id=mailbox["label_id"],
        mailbox_address=mailbox["email"],
    )
    from . import gmail_inbox_look

    # after the labelled mails, so that nothing here holds one of them back; the cursor waits for both
    if others := gmail_inbox_look.new_mails(client, mailbox, old_cursor, message_ids, cursor_lost):
        results += process_history(client, old_cursor, actor_user_id, mailbox_id=mailbox_id, message_ids=others, mailbox_address=mailbox["email"])
        gmail_inbox_look.taken(mailbox_id, others)
    with connect() as conn:
        updated = conn.execute(
            "UPDATE gmail_mailboxes SET last_history_id=?,updated_at=? WHERE id=? AND last_history_id=? AND connection_state='active'",
            (next_cursor, now(), mailbox_id, old_cursor),
        )
        if updated.rowcount != 1:
            raise RuntimeError("mailbox cursor changed during processing; retry safely")
    return results


def activate_label(
    client: GmailApiClient, mailbox_id: str, actor_user_id: str, label_id: str
) -> list[dict[str, Any]]:
    """Import the selected label once, then enable incremental polling."""
    with connect() as conn:
        mailbox = conn.execute(
            "SELECT owner_user_id,email,last_history_id,connection_state FROM gmail_mailboxes WHERE id=?",
            (mailbox_id,),
        ).fetchone()
    if (
        mailbox is None
        or mailbox["owner_user_id"] != actor_user_id
        or mailbox["connection_state"] != "needs_label"
    ):
        raise PermissionError("mailbox is not awaiting label selection")
    if label_id not in {label.get("id") for label in client.labels()}:
        raise ValueError("select a user-created Gmail label")
    ids = client.list_message_ids(label_id)
    results = process_history(
        client,
        mailbox["last_history_id"],
        actor_user_id,
        mailbox_id=mailbox_id,
        message_ids=ids,
        label_id=label_id,
        mailbox_address=mailbox["email"],
    )
    with connect() as conn:
        changed = conn.execute(
            "UPDATE gmail_mailboxes SET label_id=?,connection_state='active',updated_at=? "
            "WHERE id=? AND connection_state='needs_label'",
            (label_id, now(), mailbox_id),
        )
        if changed.rowcount != 1:
            raise RuntimeError("mailbox activation changed; retry safely")
    return results


#: The query history's event when its evidence could not be prepared after the import (the engineer presses "Prepare evidence").
EVIDENCE_NOT_QUEUED = "evidence_not_prepared_after_import"


def _evidence_not_queued(query_id: str, actor_user_id, exc: BaseException) -> None:
    """One event on the query (its history on the page): the class of the fault only, never its text."""
    from . import technical_queries

    try:
        with connect() as conn:
            technical_queries._event(
                conn, query_id, EVIDENCE_NOT_QUEUED, actor_user_id, type(exc).__name__
            )
    except Exception as again:  # noqa: BLE001 - the event itself could not be written: logged by class
        log.warning(
            "technical query: the evidence fault was not recorded (%s)",
            type(again).__name__,
        )
