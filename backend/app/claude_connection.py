"""Is Claude connected to this computer (CLAUDE THROUGH MCP, owner, 30 Nov 2026)? One plain answer, and the Connect / Disconnect
requests.

The Claude host (the Claude Code program on the owner's subscription) is kept running by `scripts/mcp_host_supervisor.py`, which
writes `<data>/mcp_host/host_status.json`. "Connected" is the queue's own test (`host_queue.host_alive`: the host asked for work
within `ALIVE_SECONDS`). Connect and Disconnect only write or remove two files the supervisor watches:

    <data>/mcp_host/disconnect           the supervisor stops the host and does not start it while this file exists
    <data>/mcp_host/connect_requested    the supervisor removes it, resets its failure count and starts the host now

BEING CONNECTED SENDS NOTHING. No document id and no document text is involved here: a document leaves this computer only as a
review step's material, written by `aim_review.host_model` after the app's own send gate (`claude_approved.refusal`) says yes,
for a review started with the one Review button. This module opens no socket and reads or writes no database: files only.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import aim_review_gate
from .aim_review import host_queue
from .config import settings

STATES = (
    "starting",
    "running",
    "disconnected",
    "sign_in_needed",
    "limit_reached",
    "stopped_after_failures",
    "claude_not_found",
    "stopped",
)
NOT_INSTALLED = "not_installed"

WORDS = {
    "connected": "Claude is connected.",
    "switched_off": "Claude through this computer is switched off.",
    "disconnected": "Claude is disconnected. Press Connect Claude.",
    "sign_in_needed": "Claude's sign-in has expired. Open Terminal, run claude, and sign in; then press Connect Claude.",
    "limit_reached": "Claude's usage limit is reached. It will work again when the limit resets.",
    "stopped_after_failures": "Claude stopped several times. Press Connect Claude to try again.",
    "claude_not_found": "Claude is not set up on this computer yet.",
    NOT_INSTALLED: "Claude is not set up on this computer yet.",
    "starting": "Claude is starting. This takes up to a few minutes.",
    "stopped": "The helper that keeps Claude connected is not running on this computer.",
}


def _running(pid) -> bool:
    """Does a process with this id exist (the supervisor that wrote the status)? Unknown counts as yes."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def root(data_dir=None) -> Path:
    return Path(data_dir if data_dir is not None else settings.data_dir) / "mcp_host"


def _status(folder: Path) -> dict | None:
    try:
        body = json.loads((folder / "host_status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def _words(enabled: bool, connected: bool, state: str) -> str:
    if not enabled:
        return WORDS["switched_off"]
    if connected:
        return WORDS["connected"]
    return (
        WORDS.get(state) or WORDS["starting"]
    )  # "starting" or "running" while the host has not asked for work yet


def place_words(ahead: int | None, whose: str) -> str | None:
    """`whose` ("this review's next step", "your question") place in the Claude app's line, in plain words; None when not waiting."""
    if ahead is None:
        return None
    if ahead == 0:
        return f"Claude app: {whose} is next in line."
    return f"Claude app: {ahead} request{'s' if ahead != 1 else ''} ahead of {whose}."


def state_of(data_dir=None, now: float | None = None, *, run_id: str | None = None, user_id: str | None = None) -> dict:
    """{enabled, connected, state, words, since, waiting, waiting_words, place_words}. Reads files; writes nothing (a waiting notice
    left by an ended process is removed). `run_id`: the place of that review's next step in the app's line; `user_id`: the place of
    the caller's own waiting question (a count only, never what the others asked)."""
    folder = root(data_dir)
    enabled = aim_review_gate.mcp_host_on()
    # a host that asked for work in the last minutes is not "connected" once Disconnect was pressed (its last ask stays fresh
    # for `ALIVE_SECONDS` while the supervisor stops it)
    connected = (
        host_queue.host_alive(folder, now) and not (folder / "disconnect").exists()
    )
    body = _status(folder)
    state = str((body or {}).get("state") or "")
    if state not in STATES:
        state = NOT_INSTALLED
    elif not _running((body or {}).get("supervisor_pid")):
        state = "stopped"  # the status was written by a supervisor that is gone: never "starting" or "running" for ever
    elif state in ("starting", "running") and (folder / "disconnect").exists():
        state = "disconnected"
    since = (body or {}).get("since") if body is not None else None
    from . import claude_only

    # CLAUDE-ONLY REASONING (owner, 16 Dec 2026): work waiting for the app is said here, in one sentence with its count (step names
    # and counts only are held for it, never a document)
    waiting = claude_only.waiting_now(folder)
    return {
        "enabled": enabled,
        "connected": connected,
        "state": state,
        "words": _words(enabled, connected, state),
        "since": since if isinstance(since, str) else None,
        "waiting": len(waiting),
        "waiting_words": claude_only.waiting_words(folder) if waiting else None,
        "place_words": _place(folder, run_id, user_id),
        # Claude-only reasoning: which engine answers the AI steps now ("Claude app (<model>)" / "waiting for the Claude app")
        "engine_words": claude_only.engine_words(
            enabled=enabled, connected=connected, model=host_queue.last_model(folder)
        ),
    }


def _place(folder, run_id: str | None, user_id: str | None) -> str | None:
    from . import claude_host

    if run_id:
        return place_words(host_queue.place_of(folder, run_id=run_id), "this review's next step")
    if user_id:
        return place_words(host_queue.place_of(folder, person=claude_host._tag(user_id)), "your question")
    return None


def switched_off(data_dir=None) -> bool:
    """A person pressed Disconnect, and nobody has pressed Connect since."""
    return (root(data_dir) / "disconnect").exists()


def connect(data_dir=None, *, keep_disconnect: bool = False) -> dict:
    """Ask the supervisor to start the host now: the disconnect file goes, a connect request is written.

    `keep_disconnect` (chat's own reconnection, owner 15 Dec 2026): a person's Disconnect is never undone. Nothing is written while
    the disconnect file is there, and it is asked again after the request is written: a Disconnect pressed meanwhile takes the
    request back (the supervisor also reads the disconnect file first)."""
    folder = root(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    if not keep_disconnect:
        (folder / "disconnect").unlink(missing_ok=True)
    elif (folder / "disconnect").exists():
        return state_of(data_dir)
    (folder / "connect_requested").write_text("connect", encoding="utf-8")
    if keep_disconnect and (folder / "disconnect").exists():
        (folder / "connect_requested").unlink(missing_ok=True)
    return state_of(data_dir)


def disconnect(data_dir=None) -> dict:
    """Ask the supervisor to stop the host and keep it stopped: the disconnect file is written."""
    folder = root(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "connect_requested").unlink(missing_ok=True)
    (folder / "disconnect").write_text("disconnect", encoding="utf-8")
    return state_of(data_dir)
