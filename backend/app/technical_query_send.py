"""A TEST COPY OF AN APPROVED TECHNICAL QUERY OR CFC REPLY, SENT TO THE ENGINEER'S OWN MAILBOX (owner, 26 Nov 2026: "When you are
sending the email back to me then there is no problem in it") OR TO THE ONE STORED TEST ADDRESS (owner, 22 Dec 2026).

THE ONE HOME of who a reply may be emailed to, and of the send itself.
  * WHO: only the exact address of the connected mailbox this query was imported from, or exactly the one test address an administrator
    stored (`query_test_address`, empty by default; read from the database, never from the request). One To; never a Cc or a Bcc.
    `recipient_refusal` is the one policy: sending to a contractor, or to any other address, stays off until the owner writes "sending
    approved", which takes a code change here. A test address on a mail domain seen in the query emails is refused when it is set, and
    not used if such an email arrives later (`domain_refusal`).
  * CHECKED THREE TIMES: before the message is built (`technical_query_eml.build_test_copy`), on the finished bytes read back
    (`check_bytes`), and inside `GmailApiClient.send_raw` against the address Google itself gives for the token used and
    the test address stored at that moment.
  * WHAT: the approved reply version only, built by `technical_query_eml` (the letter, the contractor's form with the reply), its subject
    marked "[TEST] Re: ...". It never joins the contractor's thread, and it never changes the query's status: nobody was answered.
  * ONCE: a `query_sends` row is written before Google is called ("sending"), then "sent", "failed" (nothing left) or "uncertain" (Google
    may have it). The same press repeated gives the same row's answer; another press for the same version and address is refused until
    the person confirms it.
  * RECORD: one history row with ids and counts. No address, subject or text in it or in a log.
Behind `TECHNICAL_QUERY_TEST_SEND_ENABLED` (off by default), with `TECHNICAL_QUERIES_ENABLED` on as well, and a separate Google consent for
that mailbox (`gmail_auth.start(..., sending_for=...)`). This module opens no socket: `gmail_client` and `gmail_auth` do.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email import policy
from email.parser import BytesParser
from typing import Any

import httpx

from . import technical_query_eml as E
from . import technical_query_return as R
from .db import connect
from .technical_queries import PUBLIC_MAIL_DOMAINS

log = logging.getLogger(__name__)

SWITCH_OFF_WORDS = "Sending a test copy is switched off on this computer (TECHNICAL_QUERY_TEST_SEND_ENABLED)."
OTHER_ADDRESS_WORDS = "Sending to a contractor or any other address stays off until the owner approves sending."
NO_COPY_WORDS = f"A test copy goes to one address only, with no Cc and no Bcc. {OTHER_ADDRESS_WORDS}"
NOT_APPROVED_WORDS = "A reply can be sent to your mailbox after an engineer approves it."
OLD_VERSION_WORDS = "The reply has changed since this page was opened. Reload the page and check the reply again."
NOT_PERMITTED_WORDS = "Only a technical-query reviewer or the engineer assigned to this query may send the test copy."
NO_MAILBOX_WORDS = "This query did not come from a mailbox that is connected now, so there is no mailbox to send the test copy to."
NO_PERMISSION_WORDS = "Google has not yet given the app permission to send from this mailbox."
BUSY_WORDS = "This reply is being sent now. Wait a moment, then reload the page."
KEY_USED_WORDS = "This press was already used for another reply. Reload the page and try again."
UNCERTAIN_WORDS = "It is not known whether the test copy was sent. Look in your mailbox before you send it again."
BAD_ADDRESS_WORDS = "Write one plain email address, with no name and no second address."
QUERY_DOMAIN_WORDS = (
    "This address cannot be the test address: its mail domain appears in the emails of the technical queries, so it may be a contractor's."
)
AUDIT_EVENT = "reply_test_send"
ROUTED_WORDS = "This address belongs to a contractor in the app's own list, so no test copy goes there."
TICK_WORDS = "Tick that this is your own team's address, not a contractor's, to use it."
SEEN_WORDS = "This address is in a query email, so it may be a contractor's. It cannot be the test address. Give an address no query email holds."
AGAIN_HINT = "Confirm to send it again."

SENDING, SENT, FAILED, UNCERTAIN = "sending", "sent", "failed", "uncertain"
#: A row still "sending" after this long belongs to a press that never finished (the app was stopped): its outcome is not known.
STALE_AFTER = timedelta(minutes=5)
#: The only header lines the message may carry; any other (a Cc, a Bcc, a Reply-To, a Resent line) refuses it.
_ALLOWED_HEADERS = frozenset({"to", "subject", "date", "mime-version", "content-type", "content-transfer-encoding"})
#: Public mail services: an address here says nothing about whose company it is. Every other domain seen in a query email is refused.
_PUBLIC_DOMAINS = PUBLIC_MAIL_DOMAINS | frozenset({"gmail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com", "googlemail.com", "me.com", "mac.com", "live.com", "msn.com", "ymail.com",
                             "proton.me", "protonmail.com"})
_ONE_ADDRESS = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}")


class SendRefused(ValueError):
    """Nothing was sent and nothing was recorded; the message is the plain reason."""

    def __init__(self, words: str, *, status: int = 409, needs_confirm: bool = False):
        super().__init__(words)
        self.status = status
        self.needs_confirm = needs_confirm


class NotSent(RuntimeError):
    """The send stopped before the send request was made: nothing left the computer."""


# ------------------------------------------------------------------------------------------------------------ the switch


def enabled() -> bool:
    from . import technical_queries
    from .config import settings

    return technical_queries.enabled() and bool(settings.technical_query_test_send_enabled)


def require_on() -> None:
    from . import technical_queries

    technical_queries.require_enabled()
    if not enabled():
        raise technical_queries.FeatureOff(SWITCH_OFF_WORDS)


# --------------------------------------------------------------------------------------------------- the one test address


#: Every place of a query email that can hold a contractor's address: a forwarded query and a signature hold it only in the text.
#: Its attachments are not read here.
_IN_QUERIES = "SELECT from_address,to_addresses,cc_addresses,subject,body FROM query_messages"
_UNSEEN = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")
#: Marks that turn the writing direction (Arabic mails): read as nothing, and as a break between two words.
_TURNS = re.compile("[\u202a-\u202e\u2066-\u2069]")
#: Mail domains of one mailbox service.
_SAME_DOMAINS = {"me.com": "icloud.com", "mac.com": "icloud.com", "protonmail.com": "proton.me", "pm.me": "proton.me", "googlemail.com": "gmail.com"}


def _query_texts(conn):
    """The words of every query email in which an address is looked for. The asked address is searched in them, not the other way round: an
    address with anything stuck to it ("bob@a.com.Regards", "bob@a.com-055") still counts, and one refused too many does no harm."""
    for row in conn.execute(_IN_QUERIES):
        text = " ".join(_UNSEEN.sub("", " ".join(str(v or "") for v in row)).split()).lower()
        for written in ("%40", "\uff20", "&#64;", "&#x40;", "(at)", "[at]"):
            text = text.replace(written, "@")
        # with and without the stars a mail puts round bold words, and the direction marks
        for read in {text, text.replace("*", ""), _TURNS.sub("", text), _TURNS.sub("", text.replace("*", ""))}:
            yield read.replace(" @", "@").replace("@ ", "@").replace('"@', "@")


def domain_refusal(address: str) -> str | None:
    """The plain reason when the address is on a company mail domain (or one above or below it) seen in any query email, else None."""
    domain = address.rpartition("@")[2].lower()
    if domain in _PUBLIC_DOMAINS:
        return None  # an address of a public service: judged whole (`seen_in_queries`)
    labels = domain.split(".")
    above = [d for n in range(1, len(labels) - 1) if (d := ".".join(labels[n:])) not in _PUBLIC_DOMAINS]
    seen = re.compile("|".join([rf"@(?:[a-z0-9-]{{1,63}}\.){{0,8}}{re.escape(domain)}", *(f"@{re.escape(d)}" for d in above)]))
    with connect() as conn:
        return QUERY_DOMAIN_WORDS if any(seen.search(text) for text in _query_texts(conn)) else None


def _same_box(address: str) -> str:
    """The address as its mail service reads it: lower case; for Gmail without dots or a "+tag", googlemail.com as gmail.com."""
    name, _at, domain = address.strip().lower().rpartition("@")
    name = name.strip("'_-.")  # marks a text puts round an address; an address that differs only in them is refused too
    domain = _SAME_DOMAINS.get(domain, domain)
    if domain == "gmail.com":
        return f"{name.split('+', 1)[0].replace('.', '')}@gmail.com"
    return f"{name.split('+', 1)[0]}@{domain}"


def seen_in_queries(address: str) -> bool:
    """This very address stands in a query email (From, To, Cc, subject or its text): it may be a contractor's, so it is never used."""
    box = _same_box(address)
    service = box.rpartition("@")[2]
    domains = [service, *(d for d, same in _SAME_DOMAINS.items() if same == service)]
    seen = re.compile(rf"([a-z0-9._%+'-]{{1,64}})@(?:{'|'.join(map(re.escape, domains))})")
    with connect() as conn:  # "Email-bob@gmail.com", "+966-bob@gmail.com": a name, or a part of it between plus signs, that ENDS as the asked one
        return any(_same_box(f"{part}@{service}").endswith(box) for text in _query_texts(conn) for m in seen.finditer(text) for part in (m.group(1), *re.split(r"\+|%2b", m.group(1))))


def _routed(address: str) -> bool:
    """The address, or its company's mail domain (or one above or below it), stands in the app's own list of contractors
    (`query_routing_rules`); a listed address speaks for its whole company unless it is on a public mail service."""
    box, domain = _same_box(address), address.rpartition("@")[2].lower()
    with connect() as conn:
        for kind, value in conn.execute("SELECT match_type, match_value FROM query_routing_rules"):
            # a rule typed with two addresses, as "Bob <bob@company.test>", with a last full stop or as a web address: every reading of
            # it counts, so no way of writing a rule lets its contractor through
            text = str(value or "").strip().lower()
            readings = {text.lstrip("@"), re.sub(r"^[a-z]{1,8}://|[/:].*$", "", text).lstrip("@"), *_ONE_ADDRESS.findall(text)}
            for value in filter(None, {*readings, *(r.strip(". ") for r in readings)}):
                if kind == "address" and _same_box(value) == box:
                    return True
                listed = value.rpartition("@")[2]
                if not listed or (kind == "address" and listed in _PUBLIC_DOMAINS):
                    continue
                if f".{domain}".endswith(f".{listed}") or f".{listed}".endswith(f".{domain}"):
                    return True
    return False


def address_refusal(row: dict[str, Any]) -> str | None:
    """Why the stored address is not used now: a query email's company domain, a listed contractor, or an address the
    administrator has not said is their own team's."""
    why = domain_refusal(row["address"])
    if why is None and _routed(row["address"]):
        return ROUTED_WORDS
    if why is None and seen_in_queries(row["address"]):
        return SEEN_WORDS  # never, whatever was ticked (CLAUDE.md, privacy rule 1: "never an address ... seen in a query email")
    if why is None and not row.get("not_contractor"):
        return TICK_WORDS  # every address: the app cannot know every contractor or every public mail service
    return why


def _stored_row() -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute("SELECT address,set_by,set_at,not_contractor FROM query_test_address WHERE id=1").fetchone()
    return dict(row) if row is not None else {"address": None, "set_by": None, "set_at": None, "not_contractor": 0}


def test_address() -> str | None:
    """The one stored test address as it stands NOW, or None: none is set, or a query email from its domain has arrived since."""
    row = _stored_row()
    address = row["address"]
    return address if address and _ONE_ADDRESS.fullmatch(address) and address_refusal(row) is None else None


def test_address_setting() -> dict[str, Any]:
    """What the administrator sees: the stored address, who set or cleared it and when, and why it is not used (None: it is)."""
    row = _stored_row()
    return {**row, "not_contractor": bool(row["not_contractor"]), "problem": address_refusal(row) if row["address"] else None}


def set_test_address(address: str | None, user_id: str, not_contractor: bool = False) -> dict[str, Any]:
    """Store or clear the one test address; the route has checked that `user_id` is an administrator. Raises `SendRefused`. Clearing works
    with the switch off too. The audit row says who and when, never the address."""
    from .admin import _audit
    from .technical_queries import now

    value = str(address or "").strip()
    if value:
        if not enabled():
            raise SendRefused(SWITCH_OFF_WORDS)
        if not _ONE_ADDRESS.fullmatch(value):
            raise SendRefused(BAD_ADDRESS_WORDS, status=422)
        why = address_refusal({"address": value, "not_contractor": not_contractor})
        if why is not None:
            raise SendRefused(why)
    with connect() as conn:
        conn.execute(
            "INSERT INTO query_test_address(id,address,set_by,set_at,not_contractor) VALUES (1,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET address=excluded.address,set_by=excluded.set_by,set_at=excluded.set_at,not_contractor=excluded.not_contractor",
            (value or None, user_id, now(), int(bool(value and not_contractor))),
        )
        action = "technical_query_test_address_set" if value else "technical_query_test_address_cleared"
        said = "the administrator says it is not a contractor's address" if value and not_contractor else None
        _audit(action, {"id": user_id, "email": None}, "setting", "technical_query_test_address", detail=said, conn=conn)
    return test_address_setting()


# ------------------------------------------------------------------------------------------------- who it may be sent to


def _listed(value: Any) -> list[Any]:
    if value is None or value == "":
        return []
    return list(value) if isinstance(value, (list, tuple, set, frozenset)) else [value]


def recipient_refusal(
    own_address: str | None, *, to: Any, cc: Any = None, bcc: Any = None, test_address: str | None = None
) -> str | None:
    """THE ONE POLICY: None when the message may go, else the plain reason. `own_address` is the address of the connected mailbox the query
    was imported from, `test_address` the stored one (None: none is set); the one To must be exactly one of them (upper and lower case
    alike), and Cc and Bcc must be empty."""
    own = R._address(own_address)
    if own is None:
        return NO_MAILBOX_WORDS
    recipients = _listed(to)
    if _listed(cc) or _listed(bcc) or len(recipients) != 1:
        return NO_COPY_WORDS
    if stored_form(own, test_address, recipients[0]) is None:
        return OTHER_ADDRESS_WORDS
    return None


def stored_form(own_address: str | None, test_address: str | None, to: Any) -> str | None:
    """The stored address that `to` names (the own mailbox's or the test address), or None when it names neither."""
    recipients = _listed(to)
    asked = R._address(recipients[0]) if len(recipients) == 1 else None
    for stored in (R._address(own_address), R._address(test_address)):
        if asked is not None and stored is not None and asked.lower() == stored.lower():
            return stored
    return None


def own_mailbox(query: dict[str, Any]) -> dict[str, Any] | None:
    """The connected Gmail mailbox this query was imported from (its first received email), read from the database; else None."""
    inbound = [m for m in query.get("messages") or [] if m.get("is_inbound", 1)]
    first = inbound[0] if inbound else {}
    if first.get("provider") != "gmail" or not first.get("mailbox_id"):
        return None
    with connect() as conn:
        row = conn.execute(
            "SELECT id,owner_user_id,email,connection_state,granted_scopes FROM gmail_mailboxes WHERE id=? AND connection_state IN ('active','needs_label')",
            (first["mailbox_id"],),
        ).fetchone()
    return dict(row) if row is not None and R._address(row["email"]) else None


def is_test_copy_subject(subject: Any) -> bool:
    return str(subject or "").strip().startswith(f"{E.TEST_MARK} Re:")


def check_bytes(raw: bytes, own_address: str | None, test_address: str | None = None) -> None:
    """Read back the exact bytes about to be sent and ask the policy again of what they say; raise `NotSent` on any difference."""
    from .technical_query_rulings import _TEST_SUBJECT

    msg = BytesParser(policy=policy.default).parsebytes(raw)
    names = [str(name).lower() for name in msg]
    if msg.defects or set(names) - _ALLOWED_HEADERS or len(names) != len(set(names)):
        raise NotSent(f"Nothing was sent: the message carries a line the app never writes. {NO_COPY_WORDS}")
    to = msg["To"]
    found = [a.addr_spec for a in to.addresses] if to is not None and not to.defects else []
    why = recipient_refusal(own_address, to=found, test_address=test_address)
    if why is not None:
        raise NotSent(f"Nothing was sent. {why}")
    if not _TEST_SUBJECT.search(str(msg["Subject"] or "")) or not is_test_copy_subject(msg["Subject"]):
        raise NotSent("Nothing was sent: the subject is not marked as a test.")


# --------------------------------------------------------------------------------------------------- what the screen shows


def _refusal(query: dict[str, Any], made: dict[str, Any], permitted: bool, box: dict[str, Any] | None) -> tuple[str, int] | None:
    """Why this reply cannot be sent now (words, HTTP status), or None. The screen and the send ask the same question."""
    from . import gmail_auth

    if not R.is_approved_version(query) or not made.get("approved") or made.get("label"):
        return NOT_APPROVED_WORDS, 409
    if not permitted:
        return NOT_PERMITTED_WORDS, 403
    if box is None:
        return NO_MAILBOX_WORDS, 409
    if not gmail_auth.may_send(box):
        return NO_PERMISSION_WORDS, 409
    return None


def _state(row: Any) -> str:
    """The row's state as it stands now: a press that never finished is "uncertain"."""
    if row["state"] == SENDING and _age(row["created_at"]) > STALE_AFTER:
        return UNCERTAIN
    return str(row["state"])


def _age(at: str) -> timedelta:
    return datetime.now(UTC) - datetime.fromisoformat(str(at).replace("Z", "+00:00"))


def _outcome(row: Any) -> dict[str, Any]:
    state = _state(row)
    words = {
        SENT: "Sent as a test. The contractor was not emailed.",
        SENDING: BUSY_WORDS,
        UNCERTAIN: UNCERTAIN_WORDS,
        "confirmed_not_sent": "An administrator confirmed that the test copy was not sent.",
    }.get(state) or str(row["error"] or "The test copy was not sent.")
    return {"send_id": row["id"], "state": state, "words": words, "at": row["finished_at"] or row["created_at"]}


def _rows_to(conn: sqlite3.Connection, query_id: str, draft_id: str, address: str) -> list[Any]:
    """The test sends of this version to this address, newest first."""
    rows = conn.execute(
        "SELECT * FROM query_sends WHERE query_id=? AND draft_id=? AND is_test=1 ORDER BY created_at DESC, rowid DESC",
        (query_id, draft_id),
    ).fetchall()
    return [r for r in rows if [str(a).lower() for a in json.loads(r["to_addresses"] or "[]")] == [address.lower()]]


def state(query: dict[str, Any], made: dict[str, Any], *, permitted: bool, user_id: str | None, is_admin: bool) -> dict[str, Any] | None:
    """What the screen needs: can it be sent, to which addresses, why not, and the last result of this version for each. None: the
    switch is off."""
    from . import gmail_auth

    if not enabled():
        return None
    box = own_mailbox(query) if permitted else None
    why = _refusal(query, made, permitted, box)
    needs_permission = box is not None and not gmail_auth.may_send(box)
    own = R._address(box["email"]) if box else None
    test = test_address() if own else None
    if test and own and test.lower() == own.lower():
        test = None  # one address, offered once
    last: dict[str, dict[str, Any]] = {}
    with connect() as conn:
        for address in (own, test):
            rows = _rows_to(conn, query["id"], made["draft_id"], address) if address else []
            if address and rows:
                last[address] = _outcome(rows[0])
    return {
        "ready": why is None,
        "why_not": why[0] if why else None,
        "to": own,
        "test_to": test,
        "subject": E.reply_subject(query, made["attachment_id"], own_mailbox_test=True),
        "attachment": R._header(made["filename"], 120),
        "mailbox_id": box["id"] if box else None,
        "draft_id": made["draft_id"],
        "needs_permission": needs_permission,
        "can_grant": needs_permission and is_admin and bool(user_id) and box["owner_user_id"] == user_id,
        "last": last.get(own or ""),
        "test_last": last.get(test or ""),
        "can_set_test_address": is_admin and bool(user_id),
    }


# ---------------------------------------------------------------------------------------------------------------- the send


def _register(query_id: str, draft_id: str, to: str, key: str, send_again: bool) -> tuple[str | None, dict[str, Any] | None]:
    """The row written BEFORE Google is called, in one transaction with the look for an earlier press: (new send id, None), or (None, the
    answer of the row this same press already has). An earlier press counts for the same version AND address."""
    from .technical_queries import now

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        same = conn.execute("SELECT * FROM query_sends WHERE idempotency_key=?", (key,)).fetchone()
        if same is not None:
            if all(row["id"] != same["id"] for row in _rows_to(conn, query_id, draft_id, to)):
                raise SendRefused(KEY_USED_WORDS)
            return None, {**_outcome(same), "provider_message_id": same["provider_message_id"]}
        states = [_state(row) for row in _rows_to(conn, query_id, draft_id, to)]
        if SENDING in states:
            raise SendRefused(BUSY_WORDS)
        if not send_again and UNCERTAIN in states:
            raise SendRefused(f"{UNCERTAIN_WORDS} {AGAIN_HINT}", needs_confirm=True)
        if not send_again and SENT in states:
            raise SendRefused(f"This reply was already sent to this address. {AGAIN_HINT}", needs_confirm=True)
        send_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO query_sends(id,query_id,draft_id,idempotency_key,to_addresses,cc_addresses,state,created_at,is_test) VALUES (?,?,?,?,?,?,?,?,1)",
            (send_id, query_id, draft_id, key, json.dumps([to]), "[]", SENDING, now()),
        )
    return send_id, None


def _finish(query_id: str, send_id: str, draft_id: str, user_id: str | None, end: tuple[str, str | None, str | None], info: dict[str, Any]) -> dict[str, Any]:
    from . import technical_queries

    outcome, provider_id, error = end
    with connect() as conn:
        conn.execute(
            "UPDATE query_sends SET state=?,provider_message_id=?,error=?,finished_at=? WHERE id=?",
            (outcome, provider_id, error, technical_queries.now(), send_id),
        )
        technical_queries._event(
            conn,
            query_id,
            AUDIT_EVENT,
            user_id,
            f"send={send_id}; draft={draft_id}; outcome={outcome}; recipients=1 ({info['to_kind']}); paragraphs={info['paragraphs']}; "
            f"attachment={info['attachment_sha']}",
        )
        row = conn.execute("SELECT * FROM query_sends WHERE id=?", (send_id,)).fetchone()
    return {**_outcome(row), "provider_message_id": provider_id}


def _permission_gone(response: httpx.Response) -> bool:
    """Google's own fixed word for "this token may not send" (never its message text)."""
    try:
        error = response.json().get("error") or {}
        reasons = {str(e.get("reason")) for k in ("errors", "details") for e in error.get(k) or []}
    except (ValueError, AttributeError):
        return False
    return bool(reasons & {"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"})


def _still_approved(query_id: str, draft_id: str) -> bool:
    """The reply is still approved and still the newest version, read now."""
    from .technical_query_docx import APPROVED_STATES

    with connect() as conn:
        row = conn.execute(
            "SELECT q.status, (SELECT id FROM query_drafts d WHERE d.query_id=q.id ORDER BY version DESC LIMIT 1) AS newest"
            " FROM technical_queries q WHERE q.id=?", (query_id,)).fetchone()  # fmt: skip
    return row is not None and row["status"] in APPROVED_STATES and row["newest"] == draft_id


def _call(mailbox_id: str, raw: bytes, own: str, client_for: Callable[[str], Any], still: Callable[[], bool]) -> tuple[str, str | None, str | None]:
    """One send, no retry: (state, Google's message id, plain reason). "failed" only when nothing can have left; anything after the send
    request that is not a clear answer is "uncertain"."""
    from . import gmail_auth, technical_queries

    try:
        client = client_for(mailbox_id)
    except gmail_auth.GrantWithdrawn:
        return FAILED, None, "Nothing was sent: Google no longer lets the app use this mailbox. Connect it again."
    except Exception as exc:  # noqa: BLE001 - the token step only: no message was handed over; named by its class, never its text
        log.warning("technical query test send: no access token (%s)", type(exc).__name__)
        return FAILED, None, "Nothing was sent: Gmail could not be reached. Try again in a moment."
    try:
        if not still():
            return FAILED, None, f"Nothing was sent. {NOT_APPROVED_WORDS}"
        test = test_address()  # as stored now: cleared or changed since the press sends nothing
        check_bytes(raw, own, test)
        answer = client.send_raw(raw, mailbox_address=own, test_address=test, still=still)
    except NotSent as exc:
        return FAILED, None, str(exc)
    except technical_queries.FeatureOff:  # switched off meanwhile: asked before every request
        return FAILED, None, f"Nothing was sent. {SWITCH_OFF_WORDS}"
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        log.warning("technical query test send: Google answered HTTP %s", code)
        if not 400 <= code < 500 or code == 408:
            return UNCERTAIN, None, UNCERTAIN_WORDS
        if _permission_gone(exc.response):
            gmail_auth.forget_send_permission(mailbox_id)
            return FAILED, None, f"Nothing was sent. {NO_PERMISSION_WORDS}"
        if code == 413:
            return FAILED, None, "Nothing was sent: the attached file is too large for Gmail."
        return FAILED, None, f"Nothing was sent: Google refused the message (HTTP {code})."
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return FAILED, None, "Nothing was sent: Gmail could not be reached. Try again in a moment."
    except Exception as exc:  # noqa: BLE001 - a timeout, a cut line, an unreadable answer: Google may have the message
        log.warning("technical query test send: outcome not known (%s)", type(exc).__name__)
        return UNCERTAIN, None, UNCERTAIN_WORDS
    provider_id = str(answer.get("id") or "") if isinstance(answer, dict) else ""
    return (SENT, provider_id, None) if provider_id else (UNCERTAIN, None, UNCERTAIN_WORDS)


def _gmail(mailbox_id: str) -> Any:
    from . import gmail_auth
    from .gmail_client import GmailApiClient

    return GmailApiClient(gmail_auth.access_token(mailbox_id))


def send(
    query: dict[str, Any],
    made: dict[str, Any],
    *,
    to: Any,
    draft_id: str,
    mailbox_id: str,
    idempotency_key: str,
    permitted: bool,
    user_id: str | None,
    cc: Any = None,
    bcc: Any = None,
    send_again: bool = False,
    client_for: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Send the approved reply to the own mailbox or the stored test address, once. `query` and `made` passed the route's access checks. Every refusal raises
    `SendRefused` before a row is written or Google is called."""
    if not enabled():
        raise SendRefused(SWITCH_OFF_WORDS)
    box = own_mailbox(query)
    why = _refusal(query, made, permitted, box)
    if why is not None:
        raise SendRefused(why[0], status=why[1])
    if box["id"] != mailbox_id:
        raise SendRefused(OTHER_ADDRESS_WORDS)
    if draft_id != made["draft_id"]:
        raise SendRefused(OLD_VERSION_WORDS)
    try:
        raw, info = E.build_test_copy(query, made, to=to, cc=cc, bcc=bcc)
        check_bytes(raw, box["email"], test_address())
    except (E.EmlRefused, NotSent) as exc:
        raise SendRefused(str(exc)) from exc
    try:
        send_id, repeated = _register(query["id"], draft_id, info["to"], idempotency_key, send_again)
    except sqlite3.IntegrityError as exc:  # the same key written by a press at the same moment
        raise SendRefused(BUSY_WORDS) from exc
    if send_id is None:
        return repeated or {}
    info["to_kind"] = "own mailbox" if info["to"].lower() == R._address(box["email"]).lower() else "test address"
    end = _call(box["id"], raw, box["email"], client_for or _gmail, lambda: _still_approved(query["id"], draft_id))
    return _finish(query["id"], send_id, draft_id, user_id, end, info)
