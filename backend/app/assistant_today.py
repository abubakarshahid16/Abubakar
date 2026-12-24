"""WHAT SHOULD I DECIDE TODAY (owner, 25 Dec 2026: the Dashboard's counts add no value for a manager). One press asks the assistant's analyst
(`chat_analyst`) one fixed question; its newest answer stands on the Dashboard with its time. Nothing runs by itself.

It is an ordinary question of the person who pressed, asked in a conversation of their own through `chat.ask`: the same rights, send gate and
checks, USD 0, and the whole answer with its evidence can be opened there. This module keeps only where that answer stands and how each
question it names stood, in a card or in any sentence. A person sees it who may see every contractor question and every paper it rests on (`chat_analyst.still_open`). A card
whose question changed since is left out and counted; then every sentence over all of them is left out too, because it may rest on that card.
What code could not prove or count stands in the note."""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, datetime
from typing import Any

from . import chat, chat_analyst, claude_session
from .access import AccessScope
from .db import connect

log = logging.getLogger(__name__)

QUESTION = "What should I decide today, and why?"
TITLE = "What to decide today"
TABLE = "assistant_today"
NOT_GIVEN = "Claude could not answer this now. The counted figures still stand. Try again later."
CHANGED = "A question changed since this was written, so part of it is left out. Ask again for a new answer."

#: One at a time for the whole app, however many people press.
_lock = threading.Lock()
_running: threading.Thread | None = None
_failed: str | None = None


def allowed(scope: AccessScope) -> bool:
    """Only who may see every contractor question: a part of them could name the wrong decision as the first."""
    return scope.is_admin and chat_analyst.enabled() and claude_session.program() is not None


def _create(conn) -> None:
    conn.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (id INTEGER PRIMARY KEY, made_at TEXT NOT NULL, message_id TEXT NOT NULL, stamps TEXT NOT NULL)")


def _stamps(scope: AccessScope) -> dict[str, str]:
    """{question id: how it stands now}: another status, reply, e-mail, deadline or confirmed question makes another stamp."""
    from . import chat_queries

    with connect() as conn:
        newest = {r["query_id"]: r["n"] for r in conn.execute("SELECT query_id, MAX(version) AS n FROM query_drafts GROUP BY query_id")}
        mails = {r["query_id"]: r["n"] for r in conn.execute("SELECT query_id, COUNT(*) AS n FROM query_messages GROUP BY query_id")}
    rows = chat_queries._rows(scope.user_id, scope.is_admin, scope.readable_with_attachments)
    return {r.row["id"]: "|".join(str(v) for v in (r.status, newest.get(r.row["id"]), mails.get(r.row["id"]), r.line["deadline"], r.row.get("due_at"), r.row.get("proposed_question"), r.row.get("confirmed_question"))) for r in rows}


def start(scope: AccessScope) -> None:
    """Ask it, unless it is being asked."""
    global _running, _failed
    with _lock:
        if _running is not None and _running.is_alive():
            return
        _failed = None
        _running = threading.Thread(target=_ask, args=(scope,), daemon=True, name="assistant-today")
        _running.start()


def _ask(scope: AccessScope) -> None:
    global _failed
    try:
        before = _stamps(scope)
        made = chat.create_conversation(TITLE, owner_user_id=scope.user_id)["id"]
        message = chat.ask(made, QUESTION, tier="generated", model="claude", allowed_document_ids=scope.allowed_document_ids, query_attachment_ids=scope.query_attachment_ids,
                           include_unowned_records=scope.is_admin, asker_user_id=scope.user_id, asker_unrestricted=scope.unrestricted, analyst=True)["assistant_message"]  # fmt: skip
        if not message.get("analysis"):
            _failed = str(message.get("text") or "") if message.get("answer_type") == "guidance" else NOT_GIVEN
            return
        with connect() as conn:
            _create(conn)
            conn.execute(f"INSERT INTO {TABLE}(made_at, message_id, stamps) VALUES (?,?,?)", (datetime.now(UTC).isoformat(timespec="seconds"), message["id"], json.dumps(before)))
    except Exception as exc:  # noqa: BLE001 - said on the page; only the kind of fault is logged
        _failed = NOT_GIVEN
        log.warning("assistant today: no answer (%s)", type(exc).__name__)


def _newest(scope: AccessScope) -> tuple[str, dict[str, Any], dict[str, str]] | None:
    with connect() as conn:
        _create(conn)
        row = conn.execute(f"SELECT t.made_at, t.stamps, m.payload FROM {TABLE} t JOIN messages m ON m.id = t.message_id ORDER BY t.id DESC LIMIT 1").fetchone()
    payload = json.loads(row["payload"]) if row and row["payload"] else {}
    if not payload.get("analysis") or not chat_analyst.still_open(payload, user_id=scope.user_id, is_admin=scope.is_admin, readable=scope.readable_with_attachments):
        return None
    return row["made_at"], payload["analysis"], json.loads(row["stamps"])


def shown(scope: AccessScope) -> dict[str, Any]:
    if not allowed(scope):
        return {"allowed": False, "state": "none"}
    running, failed = _running is not None and _running.is_alive(), _failed
    out: dict[str, Any] = {"allowed": True, "state": "running" if running else "failed" if failed else "none", "note": None if running else failed}
    if (kept := _newest(scope)) is None or running or failed:
        return out
    made_at, analysis, stood = kept
    now = _stamps(scope)

    names = analysis.get("names") or {}
    changed = {ref for ref, i in names.items() if i not in now or now[i] != stood.get(i)}

    cards = [c for c in analysis["cards"] if not changed & {*c.get("names", names), *(q["ref"] for q in c["questions"])}]
    whole = not changed
    doubtful = [*analysis["unchecked"], *analysis["uncounted"]]
    settled = [s for s in analysis["settled"] if s not in changed]
    since = sum(now.get(i) != stamp for i, stamp in stood.items()) + sum(i not in stood for i in now)
    return out | {
        "state": "ready", "made_at": made_at, "dropped": len(analysis["cards"]) - len(cards),
        "cards": [{k: c[k] for k in ("title", "text", "tone", "questions", "proven")} for c in cards],
        "headline": analysis["headline"] if whole else None, "decide": analysis["decide"] if whole and analysis["decide"]["what"] else None,
        "against": (analysis["against"] or None) if whole else None, "limits": (analysis["limits"] or None) if whole else None,
        "note": " ".join(p for p in (
            None if whole else CHANGED, f"{since} contractor question{' has' if since == 1 else 's have'} changed or come in since." if since else None, f"Not proven, check before using: {', '.join(doubtful)}." if doubtful else None,
            f"Already approved, sent, closed or answered by a KJO reply on record: {', '.join(settled)}." if settled else None, chat_analyst.LABEL, analysis.get("check_first")) if p),
    }  # fmt: skip
