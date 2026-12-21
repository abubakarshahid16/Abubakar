"""WHICH ATTACHMENTS A REQUEST TO THE CONNECTED CLAUDE APP MAY CARRY (owner, 1 Dec 2026, WORK PACKAGE 007 AUTHORIZATION, purpose 2;
CLAUDE.md rule 1).

A technical query's own attachments may go to that query's Claude draft as context, through the Claude app connected to this
computer (MCP) and never through the Claude API. Two facts decide it, both held here for `claude_approved` to ask:
  * `attachments(ids)`: set by `claude_approved.technical_query_lane` for THIS query's own attachments;
  * `app_request()`: set only by `claude_host.HostProvider` around its own gate check: the request is going to the app.
`own()` is those attachments only while both hold; else none, whatever else is set. The block list (the client's register) is
asked before this and wins. Nothing here sends, writes or logs.
"""

from __future__ import annotations

import contextlib
from contextvars import ContextVar

_ATTACHMENTS: ContextVar[frozenset[str]] = ContextVar(
    "claude_app_lane_attachments", default=frozenset()
)
_APP_REQUEST: ContextVar[bool] = ContextVar("claude_app_lane_request", default=False)
#: The documents ONE agentic chat answer hands to the connected Claude app (`chat_agentic`); consented only inside an app request.
_CHAT: ContextVar[frozenset[str]] = ContextVar(
    "claude_app_lane_chat", default=frozenset()
)


#: A refusal inside a request to the connected Claude app (owner's corrective action 1, 2 Dec 2026): through the app every document
#: the person may open may be read, so only a blocked or unfiled file, or one outside their access, is refused; never "the cloud".
NOT_ALLOWED_WORDS = (
    "a document this answer needs may not be read by the Claude app on this computer (it is blocked, not filed into "
    "the library, or outside what you may open), so nothing was handed to it; ask an administrator to file or "
    "unblock the document, or pick another one"
)


#: The same refusal under Claude-only reasoning (owner, 16 Dec 2026): the AI on this computer is not offered instead.
NOT_ALLOWED_WORDS_CLAUDE_ONLY = (
    "a document this answer needs may not be read by the Claude app on this computer (it is blocked, not filed into "
    "the library, or outside what you may open), so nothing was handed to it"
)


def not_allowed_words() -> str:
    """The refusal's words: the AI on this computer is suggested only while the way back LOCAL_REASONING_ENABLED is on."""
    from . import claude_only

    return NOT_ALLOWED_WORDS if claude_only.local_allowed() else NOT_ALLOWED_WORDS_CLAUDE_ONLY


@contextlib.contextmanager
def attachments(document_ids):
    token = _ATTACHMENTS.set(frozenset(str(d) for d in (document_ids or ()) if d))
    try:
        yield
    finally:
        _ATTACHMENTS.reset(token)


@contextlib.contextmanager
def app_request():
    token = _APP_REQUEST.set(True)
    try:
        yield
    finally:
        _APP_REQUEST.reset(token)


def in_app_request() -> bool:
    """True inside a request to the connected Claude app (`app_request`), never on the Claude API."""
    return bool(_APP_REQUEST.get())


def own() -> frozenset[str]:
    """This query's own attachments, for a request going to the connected Claude app only (else none)."""
    return _ATTACHMENTS.get() if _APP_REQUEST.get() else frozenset()


@contextlib.contextmanager
def chat_documents(document_ids):
    """The documents one agentic chat answer carries to the connected Claude app (`chat_agentic`; owner, #1584, 1 Dec 2026 21:43 PKT:
    "For technical query and CFC replies, chat and reviews, Claude through MCP on my subscription may use every project document held
    in the library"). Already narrowed by the caller to the person's grants and, when they picked documents, to that selection; the
    block list is asked before this and wins. They count as consented only inside a request to the app (`chat_consented`), never on
    the Claude API."""
    token = _CHAT.set(frozenset(str(d) for d in (document_ids or ()) if d))
    try:
        yield
    finally:
        _CHAT.reset(token)


def chat_consented() -> frozenset[str]:
    """The agentic chat answer's documents, for a request going to the connected Claude app only (else none)."""
    return _CHAT.get() if _APP_REQUEST.get() else frozenset()


#: The library document ONE background picture-reading pass hands to the connected Claude app (`drawing_pictures`); its consent record
#: is written first, and it counts as consented only inside an app request.
_LIBRARY: ContextVar[frozenset[str]] = ContextVar(
    "claude_app_lane_library", default=frozenset()
)


@contextlib.contextmanager
def library_documents(document_ids):
    """The library documents a picture-reading pass carries to the connected Claude app (owner, 2 Dec 2026: "Every page that is
    mainly a drawing or sketch ... must be read as a picture by the Claude app at ingestion"; owner decisions of 1 Dec 2026 21:43 and
    21:45 PKT on #1584). Already checked by the caller: in the library, and someone who may open it is recorded. The block list is
    asked before this and wins. Consented only inside a request to the app (`library_consented`), never on the Claude API."""
    token = _LIBRARY.set(frozenset(str(d) for d in (document_ids or ()) if d))
    try:
        yield
    finally:
        _LIBRARY.reset(token)


def library_consented() -> frozenset[str]:
    """The picture-reading pass's document, for a request going to the connected Claude app only (else none)."""
    return _LIBRARY.get() if _APP_REQUEST.get() else frozenset()


def held_back() -> frozenset[str]:
    """A query's own attachments when the request is NOT going to the app: never consented to there."""
    return _ATTACHMENTS.get() - own()


def register_allowed() -> bool:
    """The client's deliverables register may go to the connected Claude app (owner, #1584, 1 Dec 2026 21:45 PKT: "All documents in
    the library may be used by Claude through MCP on my subscription, including the deliverables register. The register block is
    lifted."): only inside a request to the app, and only while the way-back switch CLAUDE_APP_REGISTER_ALLOWED is on. Files the
    owner marks in the block file stay blocked; the Claude API keeps the block."""
    from .config import settings

    return _APP_REQUEST.get() and bool(
        getattr(settings, "claude_app_register_allowed", True)
    )


def auto_register_hashes(rows, hashes: dict, marked: frozenset) -> frozenset:
    """Of `rows` (id, filename) and their `hashes`, the register-named files blocked ONLY by the automatic name rule on the approved
    list (`claude_auto_approve`, blocked_by "auto: ..."): their block is lifted for the app with the register's. Never a hash the owner
    wrote in the block file, never a file whose name the owner marked."""
    from . import claude_approved as ca
    from .claude_auto_approve import AUTO_BY

    path = ca.block_file_path()
    owner_file = (
        frozenset(
            str(h).strip().lower()
            for h in (ca._read_block_file(path).get("blocked_sha256") or [])
        )
        if ca._present(path)
        else frozenset()
    )
    auto = {
        str(r.get("sha256") or "").strip().lower()
        for r in ca.read_list_strict()["documents"]
        if r.get("status") == ca.BLOCKED
        and str(r.get("blocked_by") or "").startswith(AUTO_BY)
    }
    out = set()
    for r in rows:
        sha, key = hashes.get(r["id"]), ca.name_key(r["filename"])
        if (
            sha
            and sha in auto
            and sha not in owner_file
            and ca.REGISTER_NAME_KEY in key
            and not any(m in key for m in marked)
        ):
            out.add(sha)
    return frozenset(out)
