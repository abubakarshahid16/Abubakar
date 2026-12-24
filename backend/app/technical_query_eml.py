"""THE READY-TO-SEND REPLY FILE (.eml) OF AN APPROVED TECHNICAL QUERY OR CFC REPLY (owner order 14, 22 Dec 2026).

WHAT IT IS: a message file the engineer opens in their OWN mail program (Outlook, Apple Mail, Thunderbird), checks and sends there.
THE APP SENDS NOTHING: no Gmail sending, no SMTP, no socket, no AI; the file is built on this computer from stored data.
  * To = the exact address of the ORIGINAL sender of the query (the first email received on it), and nothing else. A Cc, a Bcc, a
    second To or any address other than that sender is REFUSED in code (`build`), whoever asks.
  * Subject = "Re: " + the original subject (earlier "Re:" marks taken off; every control character and line break taken out).
  * Body = the clean reply letter; the contractor's own form (Word or PDF, `technical_query_return`) is attached.
  * Only for an APPROVED reply version (`technical_query_return.is_approved_version`); else a plain refusal.
  * "X-Draft: yes" and the draft words at the top of the body when the file the query returns is labelled a draft.
  * Completeness: the file is read back and compared with what went in (one To, no Cc/Bcc, every paragraph of the reply in the
    body, one attachment byte for byte); any difference refuses the download and says what differs.
Who may make it: a technical-query reviewer, or the query's own assigned engineer, who may also open the query (`may_export`).
The one other user of the message built here is the test copy to the engineer's OWN mailbox or the one stored test address
(`build_test_copy`): its address is decided by `technical_query_send`, never by the caller, and that module does the sending.
Behind its own way-back switch `TQ_EML_EXPORT_ENABLED` (on by default since 23 Dec 2026). Every download writes an audit row (ids and counts only).
"""

from __future__ import annotations

import hashlib
import re
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate
from pathlib import Path
from typing import Any

from . import document_register_shown
from . import technical_query_clean as C
from . import technical_query_return as R

SWITCH_OFF_WORDS = (
    "The reply email file is switched off on this computer (TQ_EML_EXPORT_ENABLED)."
)
NOT_APPROVED_WORDS = "The reply email is made after an engineer approves the reply."
NOT_PERMITTED_WORDS = "Only a technical-query reviewer or the engineer assigned to this query may make the reply email file."
NOT_SENT_WORDS = "This file is a draft email for you to check. The app has not sent it; nothing is sent until you press Send in your mail program."
NO_SENDER_WORDS = (
    "The original sender's address could not be read from the received email, so no reply email file is made. "
    "Write the reply in your mail program."
)
AUDIT_EVENT = "reply_email_file"
#: The front of a test copy's subject: every reader of the thread knows it by this (`technical_query_rulings._TEST_SUBJECT`).
TEST_MARK = "[TEST]"
_MARK_PREFIX = re.compile(
    r"^(?:[ \t]{0,5}(?:re|aw|fw|fwd)[ \t]{0,3}:[ \t]{0,5}){1,10}", re.IGNORECASE
)


class EmlRefused(ValueError):
    """The file is not made; the message is the plain reason shown on screen."""


def enabled() -> bool:
    from .config import settings

    return bool(settings.tq_eml_export_enabled)


def may_export(
    capabilities, unrestricted: bool, user_id: str | None, query: dict[str, Any]
) -> bool:
    """A reviewer (or an unrestricted local session), or the query's own assigned engineer. Access to the query itself is checked
    by the route before this (`_reply_item`)."""
    from . import technical_queries

    if technical_queries.is_reviewer(capabilities, unrestricted):
        return True
    assignee = query.get("assignee_user_id")
    return bool(user_id) and assignee == user_id


def original_sender(query: dict[str, Any], attachment_id: str | None = None) -> str | None:
    """The one plain address of the email the reply answers (`technical_query_return.source_mail`), or None."""
    return R._address(R.source_mail(query, attachment_id).get("from_address"))


_NO_REPLY = re.compile(
    r"^(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|donotreply|mailer-daemon|postmaster)",
    re.IGNORECASE,
)
CAUTION_NO_REPLY = "The original sender's address looks like one nobody reads (no-reply or mail system). Check where the reply should go before you send it."
CAUTION_COMPANY = "This is a COMPANY address, not the contractor's: the form came by a COMPANY person's e-mail. Put the contractor's address in before you send it."
CAUTION_OTHER_SENDER = (
    "Another email on this query came from a different address. The file is addressed to the original sender only; "
    "check that this is who should get the reply."
)
CAUTION_REVIEWER = (
    "This is the address the internal review went to. The query was forwarded from it, so it may not be the contractor's. "
    "Check who should get the reply before you send it."
)


def caution(query: dict[str, Any], attachment_id: str | None = None) -> str | None:
    """One plain line when the address deserves a second look (the app still sends nothing), else None."""
    sender = original_sender(query, attachment_id)
    if sender is None:
        return None
    if _NO_REPLY.match(sender.split("@", 1)[0]):
        return CAUTION_NO_REPLY
    if sender.lower().rpartition("@")[2] in document_register_shown.company_mail_domains():
        return CAUTION_COMPANY
    reviewers = {(R._address(a) or "").lower() for m in query.get("messages") or [] if m.get("internal_review") for a in m.get("to_addresses") or []}
    if sender.lower() in reviewers:
        return CAUTION_REVIEWER
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    others = {R._address(m.get("from_address")) for m in inbound}
    if any(a is not None and a.lower() != sender.lower() for a in others) or any(
        m.get("from_address") and R._address(m.get("from_address")) is None
        for m in inbound
    ):
        return CAUTION_OTHER_SENDER
    return None


def _norm(text: str) -> str:
    return " ".join(str(text or "").split())


def build(
    query: dict[str, Any],
    result: dict[str, Any],
    *,
    to: str | None = None,
    cc: Any = None,
    bcc: Any = None,
    other: Any = None,
) -> tuple[bytes, dict[str, Any]]:
    """The .eml bytes and what was checked. `to` (optional) must equal the original sender; `cc`, `bcc` and `other` recipients must be
    empty: anything else is refused here, before a file exists."""
    if not R.is_approved_version(query) or not result.get("approved"):
        raise EmlRefused(NOT_APPROVED_WORDS)
    if cc or bcc or other:
        raise EmlRefused(
            "the reply email goes to the original sender only: no Cc, no Bcc and no other address"
        )
    sender = original_sender(query, result.get("attachment_id"))
    if sender is None:
        raise EmlRefused(NO_SENDER_WORDS)
    if to is not None and R._header(to, 320).lower() != sender.lower():
        raise EmlRefused(
            "the reply email goes to the original sender of the query only"
        )
    return _compose(query, result, to=sender, own_mailbox_test=False)


def build_test_copy(
    query: dict[str, Any], result: dict[str, Any], *, to: Any, cc: Any = None, bcc: Any = None
) -> tuple[bytes, dict[str, Any]]:
    """The same message as a TEST to the connected mailbox the query was imported from or to the one stored test address, and to no
    other: the one policy (`technical_query_send.recipient_refusal`) is asked here with both addresses read from the database, so no
    caller can widen it."""
    from . import technical_query_send

    if not R.is_approved_version(query) or not result.get("approved") or result.get("label"):
        raise EmlRefused(NOT_APPROVED_WORDS)
    box = technical_query_send.own_mailbox(query)
    own = box["email"] if box else None
    test = technical_query_send.test_address()
    why = technical_query_send.recipient_refusal(own, to=to, cc=cc, bcc=bcc, test_address=test)
    if why is not None:
        raise EmlRefused(why)
    # the address as stored, never as typed in the request
    return _compose(query, result, to=technical_query_send.stored_form(own, test, to), own_mailbox_test=True)


def reply_subject(query: dict[str, Any], attachment_id: str | None = None, *, own_mailbox_test: bool = False) -> str:
    """"Re: " and the original subject, cleaned; the test copy carries the test mark in front (`technical_query_rulings._TEST_SUBJECT`)."""
    subject = _MARK_PREFIX.sub(
        "",
        R._header(
            R.source_mail(query, attachment_id).get("subject") or query.get("subject"), 250
        ).replace("=?", " "),
    )
    line = f"Re: {subject}" if subject else "Re: your technical query"
    return f"{TEST_MARK} {line}" if own_mailbox_test else line


def preview(query: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """The contractor's e-mail as `build` will write it, to be read before the approval: subject, body, and whether it joins the thread."""
    draft = (query.get("drafts") or [None])[-1] or {}
    paras = result.get("paras") or R.reply_paragraphs(query, draft)
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    ids = [R._header(m.get("internet_message_id") or _stored_message_id(m), 260) for m in inbound]
    return {"subject": reply_subject(query, result.get("attachment_id")), "body": R.reply_text(paras, "letter" if result["kind"] == "letter" else "form"),
            "in_thread": any(R._MESSAGE_ID.fullmatch(i) for i in ids)}  # fmt: skip


def _newest_ids(ids: list[str]) -> list[str]:
    """The newest ids of the thread that fit one header line."""
    kept: list[str] = []
    for one in reversed(ids[-20:]):
        if sum(len(k) + 1 for k in kept) + len(one) > 950:
            break
        kept.insert(0, one)
    return kept


def _stored_message_id(message: dict[str, Any]) -> str | None:
    """The Message-ID of the original email as it is kept on this computer: the mailbox import never recorded it in the row (walk of 23 Dec
    2026), and without it the reply does not join the email's thread. None when the file is not there or is not the one that was stored."""
    from .config import settings

    folder = (settings.data_dir / "technical_query_mail").resolve()
    try:
        path = Path(message.get("raw_storage_ref") or "").resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            return None
        raw = path.read_bytes()
    except (OSError, ValueError):
        return None
    if hashlib.sha256(raw).hexdigest() != message.get("raw_message_hash"):
        return None
    return str(BytesParser(policy=policy.compat32).parsebytes(raw, headersonly=True).get("Message-ID") or "").strip().encode("ascii", "ignore").decode() or None


def _compose(
    query: dict[str, Any], result: dict[str, Any], *, to: str, own_mailbox_test: bool
) -> tuple[bytes, dict[str, Any]]:
    """The message itself. PRIVATE: `to` was decided by one of the two builders above, each with its own refusal of any other address."""
    sender = to
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    ids = [R._header(m.get("internet_message_id") or _stored_message_id(m), 260) for m in inbound]
    ids = [i for i in ids if R._MESSAGE_ID.fullmatch(i)]
    draft = (query.get("drafts") or [None])[-1] or {}
    paras = result.get("paras") or R.reply_paragraphs(query, draft)
    label = result.get("label")
    attached_word = "letter" if result["kind"] == "letter" else "form"
    body = R.reply_text(paras, attached_word)
    if label:
        body = f"{R._header(label, 120)}. Not for sending until an engineer approves it.\n\n{body}"
    subject = reply_subject(query, result.get("attachment_id"), own_mailbox_test=own_mailbox_test)
    try:
        C.refuse_words(f"{subject}\n{body}", C.known_words(query))
    except C.NameLeft as exc:
        raise EmlRefused(str(exc)) from exc
    message = EmailMessage()
    message["To"] = sender
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    if not own_mailbox_test:
        message["X-Unsent"] = (
            "1"  # Outlook opens it as a message to send, not as one received
        )
        message["X-Not-Sent-By-App"] = "yes"
    if label:
        message["X-Draft"] = "yes"
    if ids and not own_mailbox_test:  # a test copy never joins the contractor's thread
        message["In-Reply-To"] = ids[-1]
        message["References"] = " ".join(_newest_ids(ids))
    message.set_content(body)
    data = Path(result["path"]).read_bytes()
    subtype = "pdf" if result["kind"] == "pdf" else R.WORD_MEDIA.split("/", 1)[1]
    name = R._header(result["filename"], 120)
    message.add_attachment(data, maintype="application", subtype=subtype, filename=name)
    # one header line up to the standard's 998 characters: a folded Message-ID can be written as an encoded word, which no mail program joins to its thread
    raw = message.as_bytes(policy=policy.EmailPolicy(max_line_length=998))
    checks = verify(
        raw,
        sender=sender,
        paras=paras,
        attachment=data,
        filename=name,
        draft=bool(label),
        subject_start=f"{TEST_MARK} Re:" if own_mailbox_test else "Re:",
    )
    return raw, {
        "to": sender,
        "filename": name,
        "attachment_sha": hashlib.sha256(data).hexdigest()[:16],
        "paragraphs": checks["paragraphs"],
        "draft": bool(label),
    }


def verify(
    raw: bytes,
    *,
    sender: str,
    paras: list,
    attachment: bytes,
    filename: str,
    draft: bool,
    subject_start: str = "Re:",
) -> dict[str, Any]:
    """Read the finished file back and compare it with what went in; raise `EmlRefused` naming what differs (completeness)."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    tos = msg.get_all("To") or []
    if len(tos) != 1 or str(tos[0]).strip().lower() != sender.lower():
        raise EmlRefused(
            "the file was not made: its To line is not the one allowed address alone"
        )
    for name in (
        "Cc",
        "Bcc",
        "Resent-To",
        "Resent-Cc",
        "Resent-Bcc",
        "Reply-To",
        "From",
        "Sender",
    ):
        if msg.get_all(name):
            raise EmlRefused(
                f"the file was not made: it carries a {name} line the app never writes"
            )
    if not str(msg["Subject"] or "").startswith(subject_start):
        raise EmlRefused(
            f"the file was not made: the subject does not start with {subject_start}"
        )
    if draft != (msg["X-Draft"] is not None):
        raise EmlRefused(
            "the file was not made: the draft mark does not match the document's label"
        )
    text = _norm(msg.get_body(preferencelist=("plain",)).get_content())
    wanted = [_norm(p.text()) for p in paras if _norm(p.text())]
    missing = [i + 1 for i, line in enumerate(wanted) if line not in text]
    if missing:
        raise EmlRefused(
            f"the file was not made: {len(missing)} of {len(wanted)} reply paragraphs are missing from the email body"
        )
    attached = list(msg.iter_attachments())
    if (
        len(attached) != 1
        or attached[0].get_content() != attachment
        or attached[0].get_filename() != filename
        or not attachment
    ):
        raise EmlRefused(
            "the file was not made: the attached document differs from the contractor's form with the reply"
        )
    return {"paragraphs": len(wanted)}
