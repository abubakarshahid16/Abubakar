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
Behind its own way-back switch `TQ_EML_EXPORT_ENABLED` (off by default). Every download writes an audit row (ids and counts only).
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


def original_sender(query: dict[str, Any]) -> str | None:
    """The one plain address of the FIRST email received on the query, or None."""
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    return R._address((inbound[0] if inbound else {}).get("from_address"))


_NO_REPLY = re.compile(
    r"^(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|donotreply|mailer-daemon|postmaster)",
    re.IGNORECASE,
)
CAUTION_NO_REPLY = "The original sender's address looks like one nobody reads (no-reply or mail system). Check where the reply should go before you send it."
CAUTION_OTHER_SENDER = (
    "A later email on this query came from a different address. The file is addressed to the original sender only; "
    "check that this is who should get the reply."
)


def caution(query: dict[str, Any]) -> str | None:
    """One plain line when the address deserves a second look (the app still sends nothing), else None."""
    sender = original_sender(query)
    if sender is None:
        return None
    if _NO_REPLY.match(sender.split("@", 1)[0]):
        return CAUTION_NO_REPLY
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    others = {R._address(m.get("from_address")) for m in inbound[1:]}
    if any(a is not None and a.lower() != sender.lower() for a in others) or any(
        m.get("from_address") and R._address(m.get("from_address")) is None
        for m in inbound[1:]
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
    sender = original_sender(query)
    if sender is None:
        raise EmlRefused(NO_SENDER_WORDS)
    if to is not None and R._header(to, 320).lower() != sender.lower():
        raise EmlRefused(
            "the reply email goes to the original sender of the query only"
        )
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    subject = _MARK_PREFIX.sub(
        "",
        R._header(
            (inbound[0] if inbound else {}).get("subject") or query.get("subject"), 250
        ).replace("=?", " "),
    )
    ids = [R._header(m.get("internet_message_id"), 260) for m in inbound]
    ids = [i for i in ids if R._MESSAGE_ID.fullmatch(i)]
    draft = (query.get("drafts") or [None])[-1] or {}
    paras = result.get("paras") or R.reply_paragraphs(query, draft)
    label = result.get("label")
    attached_word = "letter" if result["kind"] == "letter" else "form"
    body = R.reply_text(paras, attached_word)
    if label:
        body = f"{R._header(label, 120)}. Not for sending until an engineer approves it.\n\n{body}"
    message = EmailMessage()
    message["To"] = sender
    message["Subject"] = f"Re: {subject}" if subject else "Re: your technical query"
    message["Date"] = formatdate(localtime=True)
    message["X-Unsent"] = (
        "1"  # Outlook opens it as a message to send, not as one received
    )
    message["X-Not-Sent-By-App"] = "yes"
    if label:
        message["X-Draft"] = "yes"
    if ids:
        message["In-Reply-To"] = ids[-1]
        message["References"] = " ".join(ids[-20:])
    message.set_content(body)
    data = Path(result["path"]).read_bytes()
    subtype = "pdf" if result["kind"] == "pdf" else R.WORD_MEDIA.split("/", 1)[1]
    name = R._header(result["filename"], 120)
    message.add_attachment(data, maintype="application", subtype=subtype, filename=name)
    raw = message.as_bytes()
    checks = verify(
        raw,
        sender=sender,
        paras=paras,
        attachment=data,
        filename=name,
        draft=bool(label),
    )
    return raw, {
        "to": sender,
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
) -> dict[str, Any]:
    """Read the finished file back and compare it with what went in; raise `EmlRefused` naming what differs (completeness)."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    tos = msg.get_all("To") or []
    if len(tos) != 1 or str(tos[0]).strip().lower() != sender.lower():
        raise EmlRefused(
            "the file was not made: its To line is not the original sender alone"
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
    if not str(msg["Subject"] or "").startswith("Re:"):
        raise EmlRefused("the file was not made: the subject does not start with Re:")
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
