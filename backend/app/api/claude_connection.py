"""Is Claude connected to this computer, and the Connect / Disconnect buttons (CLAUDE THROUGH MCP, owner, 30 Nov 2026).

    GET  /api/reviews/claude-connection               {enabled, connected, state, words, since}: reads two files, writes nothing
    POST /api/reviews/claude-connection/connect       the supervisor starts the host now (the disconnect file goes)
    POST /api/reviews/claude-connection/disconnect    the supervisor stops the host and keeps it stopped

Signed-in users only; Disconnect is for an administrator (15 Dec 2026: chat shows the status to everyone, and one person must not
stop the Claude app for all). No document is involved: being connected sends nothing (`claude_connection`'s docstring).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import access, schemas
from .. import claude_connection as connection
from ..api_utils import _require_identity_to_write, reject_unknown_params

router = APIRouter()


class ClaudeConnectionOut(BaseModel):
    enabled: bool
    connected: bool
    state: str
    words: str
    since: str | None = None
    #: Claude-only reasoning (owner, 16 Dec 2026): how many AI steps wait for the Claude app now, and the sentence the screen shows
    waiting: int = 0
    waiting_words: str | None = None


@router.get(
    "/api/reviews/claude-connection",
    response_model=ClaudeConnectionOut,
    responses={**schemas.ERRORS_401},
)
def claude_connection_state(
    request: Request, scope: access.AccessScope = Depends(access.current_scope)
):
    """Whether Claude is connected to this computer, in one plain sentence."""
    _require_identity_to_write(scope)  # signed in: the same 401 as everywhere
    reject_unknown_params(request, set())
    return connection.state_of()


@router.post(
    "/api/reviews/claude-connection/connect",
    response_model=ClaudeConnectionOut,
    responses={**schemas.ERRORS_401},
)
def claude_connect(
    request: Request, scope: access.AccessScope = Depends(access.current_scope)
):
    """Start Claude on this computer now (also after a sign-in, a limit or several stops)."""
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    return connection.connect()


@router.post(
    "/api/reviews/claude-connection/disconnect",
    response_model=ClaudeConnectionOut,
    responses={**schemas.ERRORS_401, 403: {"model": schemas.ErrorEnvelope, "description": "Not an administrator"}},
)
def claude_disconnect(
    request: Request, scope: access.AccessScope = Depends(access.current_scope)
):
    """Stop Claude on this computer and keep it stopped until Connect Claude (an administrator only)."""
    _require_identity_to_write(scope)
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="only an administrator can disconnect Claude")
    reject_unknown_params(request, set())
    return connection.disconnect()
