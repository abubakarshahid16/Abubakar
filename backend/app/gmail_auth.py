"""Gmail OAuth preparation; no account is contacted until the callback is used."""

from __future__ import annotations

import os
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx

from . import gmail_credentials
from .config import settings
from .db import connect
from .gmail_client import GmailApiClient
from .technical_queries import now, require_enabled

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
#: READ ONLY: what connecting a mailbox asks. Sending is a separate consent (owner, 25 Nov 2026).
SCOPES = ("https://www.googleapis.com/auth/gmail.readonly",)
#: Asked ONLY by a separate re-grant of a mailbox already connected (`start(..., sending_for=...)`), with the test-send switch on (owner,
#: 26 Nov 2026: a test send to the owner's own mailbox). What may be sent, and to whom, is `technical_query_send`.
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


#: What Google says when a Workspace company's admin has not allowed this app (the token step's error, or the return address's `error`).
ADMIN_BLOCKS = frozenset({"admin_policy_enforced", "org_internal", "access_blocked", "app_not_allowed"})
ADMIN_WORDS = "Your company's Google admin must allow this app."


class CompanyAdminMustAllow(ValueError):
    """Google refused the connection because the company's Google admin has not allowed this app (said in one plain line, never a raw error)."""


#: Google's answer at the token step when the mailbox's grant is gone: consent withdrawn, the account's password changed, or a grant
#: that ended by itself (a Google app still in "Testing" gives grants that end after 7 days). Waiting never helps: connect it again.
GRANT_GONE = "invalid_grant"


class GrantWithdrawn(RuntimeError):
    """The mailbox's grant is gone (`GRANT_GONE`): the mailbox is marked "revoked" and the screen asks to connect it again (walk of
    6 Dec 2026: every check since 3 Dec failed with HTTP 400 at the token step while the page still said "Mailbox connected")."""


def _oauth_error(response: httpx.Response) -> str:
    """Google's error code at the token step (a fixed word such as "invalid_grant"; never a token or a message text), or ""."""
    try:
        return str(response.json().get("error") or "")
    except ValueError:
        return ""


def _config() -> tuple[str, str]:
    client_id = (os.environ.get("GMAIL_CLIENT_ID") or settings.gmail_client_id).strip()
    redirect_uri = (
        os.environ.get("GMAIL_REDIRECT_URI") or settings.gmail_redirect_uri
    ).strip()
    parsed = urlparse(redirect_uri)
    loopback = parsed.scheme == "http" and parsed.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
    }
    secure = parsed.scheme == "https" and bool(parsed.hostname)
    if not client_id or not redirect_uri or not (secure or loopback):
        raise RuntimeError(
            "Gmail OAuth requires HTTPS or a local loopback redirect URI"
        )
    return client_id, redirect_uri


def connection_ready() -> None:
    _config()
    if not _client_secret():
        raise RuntimeError("Gmail OAuth client secret is not configured")
    gmail_credentials._keyring()


def _client_secret() -> str:
    return (
        os.environ.get("GMAIL_CLIENT_SECRET") or settings.gmail_client_secret
    ).strip()


def _granted(tokens: dict[str, Any]) -> frozenset[str]:
    """The scopes Google says it gave (the token answer's own `scope`); empty when it does not say."""
    return frozenset(str(tokens.get("scope") or "").split())


def may_send(mailbox: Any) -> bool:
    """True when the stored grant of this mailbox row holds the send permission."""
    return SEND_SCOPE in str(mailbox["granted_scopes"] or "").split()


def forget_send_permission(mailbox_id: str) -> None:
    """Google said the send permission is gone: the screen offers it again. Reading is not touched."""
    with connect() as conn:
        row = conn.execute("SELECT granted_scopes FROM gmail_mailboxes WHERE id=?", (mailbox_id,)).fetchone()
        if row is not None:
            left = [s for s in str(row["granted_scopes"] or "").split() if s != SEND_SCOPE]
            conn.execute("UPDATE gmail_mailboxes SET granted_scopes=? WHERE id=?", (" ".join(left), mailbox_id))


def _regrant_mailbox(mailbox_id: str, user_id: str | None):
    """The connected mailbox a send permission may be asked for: this person's own, and connected now. Else a plain refusal."""
    with connect() as conn:
        box = conn.execute(
            "SELECT id,email FROM gmail_mailboxes WHERE id=? AND owner_user_id=? AND connection_state IN ('active','needs_label')",
            (mailbox_id, user_id),
        ).fetchone()
    if box is None:
        raise ValueError("Only the person who connected this mailbox can give the send permission, while the mailbox is connected.")
    return box


def _sending_offered() -> None:
    """The send permission is asked for only while one of the two lanes that use it is open: the engineer's check, switched on by an administrator, or the test copy."""
    from . import technical_query_check_mail, technical_query_send

    if not technical_query_check_mail.switched_on():
        technical_query_send.require_on()


def start(user_id: str | None, sending_for: str | None = None) -> str:
    """The address of Google's consent page. `sending_for` (a mailbox already connected) asks for the send permission as well, only with
    a lane that sends open (`_sending_offered`); without it the request is read only, always."""
    client_id, redirect_uri = _config()
    scopes, hint = SCOPES, {}
    if sending_for is not None:
        _sending_offered()
        scopes = (*SCOPES, SEND_SCOPE)
        hint = {"login_hint": _regrant_mailbox(sending_for, user_id)["email"]}
    state = secrets.token_urlsafe(32)
    with connect() as conn:
        conn.execute(
            "INSERT INTO gmail_oauth_states(state,user_id,created_at) VALUES (?,?,?)",
            (state, user_id, now()),
        )
        if sending_for is not None:
            conn.execute("UPDATE gmail_oauth_states SET sending_for=? WHERE state=?", (sending_for, state))
    return (
        AUTH_ENDPOINT
        + "?"
        + urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(scopes),
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
                **hint,
            }
        )
    )


def consume_state(state: str) -> str | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT user_id,used_at,created_at FROM gmail_oauth_states WHERE state=?",
            (state,),
        ).fetchone()
        if row is None or row["used_at"] is not None:
            return None
        created = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
        if created < datetime.now(UTC) - timedelta(minutes=10):
            return None
        changed = conn.execute(
            "UPDATE gmail_oauth_states SET used_at=? WHERE state=? AND used_at IS NULL",
            (now(), state),
        )
        if changed.rowcount != 1:
            return None
        return row["user_id"]


def _sending_for(state: str) -> str | None:
    """The mailbox this consent was started to give the send permission to, or None for an ordinary connection."""
    with connect() as conn:
        row = conn.execute("SELECT sending_for FROM gmail_oauth_states WHERE state=?", (state,)).fetchone()
    return row["sending_for"] if row is not None else None


def validate_state(state: str) -> str | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT user_id,used_at FROM gmail_oauth_states WHERE state=?", (state,)
        ).fetchone()
        return None if row is None or row["used_at"] is not None else row["user_id"]


def _exchange(data: dict[str, str]) -> dict[str, Any]:
    require_enabled()  # a real call to Google only while the feature's switch is on
    response = httpx.post(
        TOKEN_ENDPOINT,
        data=data,
        timeout=20,
        follow_redirects=False,
        trust_env=False,
    )
    if response.status_code >= 400:
        reason = _oauth_error(response)
        if reason in ADMIN_BLOCKS:
            raise CompanyAdminMustAllow(ADMIN_WORDS)
    response.raise_for_status()
    return response.json()


def _without_token_here(address: str, user_id: str, store: Any) -> Any:
    """This person's mailbox whose token is not in THIS computer's Keychain: the app's data came from another Mac, the token did not (it
    never does). None when there is no such mailbox, or when its token is here."""
    with connect() as conn:
        box = conn.execute(
            "SELECT id,label_id FROM gmail_mailboxes WHERE lower(email)=? AND owner_user_id=?", (address, user_id)
        ).fetchone()
    if box is None:
        return None
    try:
        store.get_refresh_token(box["id"])
    except gmail_credentials.CredentialMissing:
        return box
    return None


def complete(
    code: str,
    state: str,
    *,
    exchange: Callable[[dict[str, str]], dict[str, Any]] = _exchange,
    profile: Callable[[str], dict[str, Any]] | None = None,
    store: Any = gmail_credentials,
) -> dict[str, str]:
    """Exchange one consent code and store the refresh token in Keychain."""
    user_id = consume_state(state)
    if not user_id or not code:
        raise ValueError("Gmail authorization state is invalid or expired")
    sending_for = _sending_for(state)
    if sending_for is not None:
        _sending_offered()
    client_id, redirect_uri = _config()
    client_secret = _client_secret()
    if not client_secret:
        raise RuntimeError("Gmail OAuth client secret is not configured")
    tokens = exchange(
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    )
    refresh_token = tokens.get("refresh_token")
    access_token_value = tokens.get("access_token")
    if not refresh_token or not access_token_value:
        raise RuntimeError("Gmail did not grant offline access")
    mailbox_profile = (
        profile(access_token_value)
        if profile
        else GmailApiClient(access_token_value).profile()
    )
    address = str(mailbox_profile.get("emailAddress") or "").strip().lower()
    history_id = str(mailbox_profile.get("historyId") or "").strip()
    if not address or "@" not in address or not history_id:
        raise RuntimeError("Gmail mailbox identity could not be verified")
    if sending_for is not None:
        return _complete_regrant(sending_for, user_id, address, refresh_token, _granted(tokens), store)
    scopes = " ".join(sorted(_granted(tokens) or SCOPES))
    moved = _without_token_here(address, user_id, store)
    if moved is not None:
        store.save_refresh_token(moved["id"], refresh_token)
        connected = "active" if moved["label_id"] else "needs_label"
        with connect() as conn:  # the label and the cursor stay: the mail that came in during the move is still fetched
            conn.execute(
                "UPDATE gmail_mailboxes SET connection_state=?,status_note=NULL,granted_scopes=?,updated_at=? WHERE id=?",
                (connected, scopes, now(), moved["id"]),
            )
        return {"mailbox_id": moved["id"], "email": address, "connection_state": connected}
    with connect() as conn:  # connecting again a mailbox that was revoked or in error: the same row takes the new token and chooses its label again
        again = conn.execute(
            "SELECT id FROM gmail_mailboxes WHERE lower(email)=? AND owner_user_id=? AND connection_state IN ('revoked','error')", (address, user_id)
        ).fetchone()
    if again is not None:
        store.save_refresh_token(again["id"], refresh_token)
        with connect() as conn:
            conn.execute(
                "UPDATE gmail_mailboxes SET connection_state='needs_label',label_id=NULL,last_history_id=?,status_note=NULL,granted_scopes=?,updated_at=? WHERE id=?",
                (history_id, scopes, now(), again["id"]),
            )
        return {"mailbox_id": again["id"], "email": address, "connection_state": "needs_label"}
    mailbox_id = str(uuid.uuid4())
    store.save_refresh_token(mailbox_id, refresh_token)
    try:
        with connect() as conn:
            conn.execute(
                "INSERT INTO gmail_mailboxes(id,owner_user_id,email,last_history_id,connection_state,connected_at,updated_at,granted_scopes) VALUES (?,?,?,?,?,?,?,?)",
                (mailbox_id, user_id, address, history_id, "needs_label", now(), now(), scopes),
            )
    except Exception:
        store.delete_refresh_token(mailbox_id)
        raise
    return {
        "mailbox_id": mailbox_id,
        "email": address,
        "connection_state": "needs_label",
    }


def _complete_regrant(
    mailbox_id: str, user_id: str, address: str, refresh_token: str, granted: frozenset[str], store: Any
) -> dict[str, str]:
    """The end of "let the app send to this mailbox". The new token replaces the old one ONLY when Google's account is the same mailbox and
    both permissions were given: in every other case nothing is stored, so reading mail goes on with the token already held."""
    box = _regrant_mailbox(mailbox_id, user_id)
    if address != str(box["email"]).strip().lower():
        raise ValueError(
            "You signed in to Google with a different account. Nothing was changed. Start again and choose the connected mailbox."
        )
    if SEND_SCOPE not in granted or not set(SCOPES) <= granted:
        raise ValueError("The send permission was not given. Nothing was changed; the app still reads this mailbox as before.")
    store.save_refresh_token(mailbox_id, refresh_token)
    with connect() as conn:  # the label, the cursor and the connection state stay as they are
        conn.execute(
            "UPDATE gmail_mailboxes SET granted_scopes=?,updated_at=? WHERE id=?", (" ".join(sorted(granted)), now(), mailbox_id)
        )
        state = conn.execute("SELECT connection_state FROM gmail_mailboxes WHERE id=?", (mailbox_id,)).fetchone()[0]
    return {"mailbox_id": mailbox_id, "email": address, "connection_state": state}


def access_token(
    mailbox_id: str,
    *,
    exchange: Callable[[dict[str, str]], dict[str, Any]] = _exchange,
) -> str:
    with connect() as conn:
        mailbox = conn.execute(
            "SELECT connection_state FROM gmail_mailboxes WHERE id=?", (mailbox_id,)
        ).fetchone()
    if mailbox is None or mailbox["connection_state"] not in {"active", "needs_label"}:
        raise PermissionError("Gmail mailbox is not active")
    client_id, _ = _config()
    client_secret = _client_secret()
    if not client_secret:
        raise RuntimeError("Gmail OAuth client secret is not configured")
    try:
        refreshed = exchange(
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": gmail_credentials.get_refresh_token(mailbox_id),
                "grant_type": "refresh_token",
            }
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 400 and _oauth_error(exc.response) == GRANT_GONE:
            raise GrantWithdrawn("the mailbox's Google grant is gone") from None
        raise
    token = refreshed.get("access_token")
    if not token:
        raise RuntimeError("Gmail access could not be refreshed")
    return str(token)
