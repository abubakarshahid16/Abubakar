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


def own() -> frozenset[str]:
    """This query's own attachments, for a request going to the connected Claude app only (else none)."""
    return _ATTACHMENTS.get() if _APP_REQUEST.get() else frozenset()


def held_back() -> frozenset[str]:
    """A query's own attachments when the request is NOT going to the app: never consented to there."""
    return _ATTACHMENTS.get() - own()


def register_allowed() -> bool:
    """The client's deliverables register may go to the connected Claude app (owner, #1584, 1 Dec 2026 21:45 PKT: "All documents in
    the library may be used by Claude through MCP on my subscription, including the deliverables register. The register block is
    lifted."): only inside a request to the app, and only while the way-back switch CLAUDE_APP_REGISTER_ALLOWED is on. Files the
    owner marks in the block file stay blocked; the Claude API keeps the block."""
    from .config import settings

    return _APP_REQUEST.get() and bool(getattr(settings, "claude_app_register_allowed", True))
