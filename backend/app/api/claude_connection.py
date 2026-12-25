"""Is Claude connected to this computer, and the Connect / Disconnect buttons (CLAUDE THROUGH MCP, owner, 30 Nov 2026).

    GET  /api/reviews/claude-connection               {enabled, connected, state, words, since}: reads two files, writes nothing
    POST /api/reviews/claude-connection/connect       the supervisor starts the host now (the disconnect file goes)
    POST /api/reviews/claude-connection/disconnect    the supervisor stops the host and keeps it stopped

Signed-in users only; Disconnect is for the system owner (15 Dec 2026: chat shows the status to everyone, and one person must not
stop the AI for all; 25 Dec 2026: only the system owner is told which engine it is, so everybody else reads "the AI"). No document is involved: being connected sends nothing (`claude_connection`'s docstring).
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import access, schemas, system_owner
from .. import claude_connection as connection
from ..api_utils import _require_identity_to_write, reject_unknown_params

router = APIRouter()

#: The engine's name in the app's own sentences ("the Claude app", "Claude")
_NAME = re.compile(r"\bClaude(?: app| Code| Desktop)?\b")
_PLAIN = {"connected": "The AI is connected.", "starting": "The AI is starting. This takes up to a few minutes."}


class ClaudeConnectionOut(BaseModel):
    enabled: bool
    connected: bool
    state: str
    words: str
    since: str | None = None
    #: Claude-only reasoning (owner, 16 Dec 2026): how many AI steps wait for the Claude app now, and the sentence the screen shows
    waiting: int = 0
    waiting_words: str | None = None
    #: The place in the app's line of the review asked about (`run_id`) or of the caller's own waiting question; None: not waiting
    place_words: str | None = None
    #: The one who asks is the system owner: the engine is named, and it can be disconnected here
    manages: bool = False
    #: The one who asks may start it again: everybody signed in, but nobody undoes a Disconnect except the system owner
    may_connect: bool = False


def _owner(scope: access.AccessScope) -> bool:
    return scope.unrestricted or system_owner.is_owner(scope.user_id)


def _for_reader(state: dict, scope: access.AccessScope) -> dict:
    """What the page shows: the engine's name and how to repair it are the system owner's; everybody else reads whether the AI works."""
    if _owner(scope):
        return {**state, "manages": True, "may_connect": True}
    said = {k: _NAME.sub("AI", v) if isinstance(v, str) and k.endswith("words") else v for k, v in state.items() if k != "engine_words"}
    if state["state"] in _PLAIN or not state["connected"]:
        said["words"] = _PLAIN.get(state["state"], "The AI is not available now.")
    stopped = connection.switched_off()
    if stopped:
        said["words"] = "The AI is switched off. The system owner can switch it on again."
    return {**said, "may_connect": not stopped}


@router.get(
    "/api/reviews/claude-connection",
    response_model=ClaudeConnectionOut,
    responses={**schemas.ERRORS_401, **schemas.ERRORS_404},
)
def claude_connection_state(
    request: Request, scope: access.AccessScope = Depends(access.current_scope)
):
    """Whether Claude is connected to this computer, in one plain sentence; with `run_id`, that review's place in the app's line
    (a count only), else the caller's own waiting question's place."""
    _require_identity_to_write(scope)  # signed in: the same 401 as everywhere
    reject_unknown_params(request, {"run_id"})
    run_id = (request.query_params.get("run_id") or "").strip()[:80] or None
    if run_id is not None:  # the same check as the run's own page: a run the caller may not open is "not found"
        from .. import errors
        from .. import submittal_review as submittal_review_mod

        if submittal_review_mod.get_review_run(run_id, allowed_document_ids=scope.allowed_document_ids) is None:
            raise HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, "no review run with that id"))
    return _for_reader(connection.state_of(run_id=run_id, user_id=scope.user_id), scope)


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
    # a Disconnect of the system owner is undone by the system owner only
    return _for_reader(connection.connect(keep_disconnect=not _owner(scope)), scope)


@router.post(
    "/api/reviews/claude-connection/disconnect",
    response_model=ClaudeConnectionOut,
    responses={**schemas.ERRORS_401, 403: {"model": schemas.ErrorEnvelope, "description": "Not an administrator"}},
)
def claude_disconnect(
    request: Request, scope: access.AccessScope = Depends(access.current_scope)
):
    """Stop Claude on this computer and keep it stopped until Connect Claude (the system owner only)."""
    _require_identity_to_write(scope)
    if not _owner(scope):
        raise HTTPException(status_code=403, detail="only the system owner can disconnect the AI")
    reject_unknown_params(request, set())
    return _for_reader(connection.disconnect(), scope)
