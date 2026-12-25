"""WHAT SHOULD I DECIDE TODAY (owner, 25 Dec 2026: the Dashboard's counts add no value for a manager). One press asks the assistant's analyst
(`chat_analyst`) one fixed question; its newest answer stands on the Dashboard with its time. Nothing runs by itself.

It is an ordinary question of the person who pressed, asked in a conversation of their own through `chat.ask`: the same rights, send gate and
checks, USD 0, and the whole answer with its evidence can be opened there. This module keeps only where that answer stands and how each
question it names stood, in a card or in any sentence. A person sees it who may see every contractor question and every paper it rests on (`chat_analyst.still_open`). A card
whose question changed since is left out and counted; then every sentence over all of them is left out too, because it may rest on that card.
What code could not prove or count stands in the note. Another fixed question (`money_terms.READING`) has its own place and table (`Fixed`)."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from . import chat, chat_analyst, chat_model, claude_session
from .access import AccessScope
from .db import connect

log = logging.getLogger(__name__)

QUESTION = "What should I decide today, and why?"
TITLE = "What to decide today"
TABLE = "assistant_today"
NOT_GIVEN = "Claude could not answer this now. The counted figures still stand. Try again later."
AWAY = "Claude is not connected to the app now, so nobody was asked. Ask an administrator to connect it, then try again."
CHANGED = "A question changed since this was written, so part of it is left out. Ask again for a new answer."

#: One at a time for the whole app, however many people press.
_lock = threading.Lock()
#: Two fixed questions pressed together are read one after the other: the analyst takes one at a time and would refuse the second.
_turn = threading.Lock()


@dataclass
class Fixed:
    """One fixed question with a place of its own on the Dashboard, and where its newest answer stands."""

    question: str
    title: str
    table: str
    #: what code knows for certain and the reader should start from, for the person who asks
    #: (its words, the papers they come from)
    facts: Callable[[AccessScope], tuple[str, frozenset[str]]] | None = None
    #: who checks this reading
    label: str = chat_analyst.LABEL
    running: threading.Thread | None = None
    failed: str | None = None

    def busy(self) -> bool:
        return self.running is not None and self.running.is_alive()


TODAY = Fixed(QUESTION, TITLE, TABLE)


def allowed(scope: AccessScope) -> bool:
    """Only who may see every contractor question: a part of them could name the wrong decision as the first."""
    return scope.is_admin and chat_analyst.enabled() and claude_session.program() is not None


def _create(conn, table: str) -> None:
    conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY, made_at TEXT NOT NULL, message_id TEXT NOT NULL, stamps TEXT NOT NULL)")


def _stamps(scope: AccessScope) -> dict[str, str]:
    """{question id: how it stands now}: another status, reply, e-mail, deadline or confirmed question makes another stamp."""
    from . import chat_queries

    with connect() as conn:
        newest = {r["query_id"]: r["n"] for r in conn.execute("SELECT query_id, MAX(version) AS n FROM query_drafts GROUP BY query_id")}
        mails = {r["query_id"]: r["n"] for r in conn.execute("SELECT query_id, COUNT(*) AS n FROM query_messages GROUP BY query_id")}
    rows = chat_queries._rows(scope.user_id, scope.is_admin, scope.readable_with_attachments)
    return {r.row["id"]: "|".join(str(v) for v in (r.status, newest.get(r.row["id"]), mails.get(r.row["id"]), r.line["deadline"], r.row.get("due_at"), r.row.get("proposed_question"), r.row.get("confirmed_question"))) for r in rows}


def start(scope: AccessScope, about: Fixed = TODAY) -> None:
    """Ask it, unless it is being asked."""
    with _lock:
        if about.busy():
            return
        about.failed = None
        about.running = threading.Thread(target=_ask, args=(scope, about), daemon=True, name=about.table)
        about.running.start()


def _ask(scope: AccessScope, about: Fixed) -> None:
    if chat_model.unavailable_words() == chat_model.APP_AWAY_WORDS:  # said at once: the ways below would search for a minute first
        about.failed = AWAY
        return
    with _turn:
        _ask_now(scope, about)


def _ask_now(scope: AccessScope, about: Fixed) -> None:
    try:
        before = _stamps(scope)
        made = chat.create_conversation(about.title, owner_user_id=scope.user_id)["id"]
        known, papers = about.facts(scope) if about.facts else ("", frozenset())
        message = chat.ask(made, f"{about.question}\n\n{known}" if known else about.question, tier="generated", model="claude", allowed_document_ids=scope.allowed_document_ids, query_attachment_ids=scope.query_attachment_ids,
                           include_unowned_records=scope.is_admin, asker_user_id=scope.user_id, asker_unrestricted=scope.unrestricted, analyst=True)["assistant_message"]  # fmt: skip
        if not message.get("analysis"):
            about.failed = str(message.get("text") or "") if message.get("answer_type") == "guidance" else NOT_GIVEN
            return
        with connect() as conn:
            _create(conn, about.table)
            if papers or about.label != chat_analyst.LABEL:
                payload = json.loads(conn.execute("SELECT payload FROM messages WHERE id=?", (message["id"],)).fetchone()["payload"])
                payload["notices"] = [about.label if n == chat_analyst.LABEL else n for n in payload.get("notices") or []]
                # the answer rests on these papers too: a right taken away later withholds it
                payload["context_document_ids"] = sorted(papers | set(payload.get("context_document_ids") or ()))
                conn.execute("UPDATE messages SET payload=? WHERE id=?", (json.dumps(payload), message["id"]))
            conn.execute(f"INSERT INTO {about.table}(made_at, message_id, stamps) VALUES (?,?,?)", (datetime.now(UTC).isoformat(timespec="seconds"), message["id"], json.dumps(before)))
    except Exception as exc:  # noqa: BLE001 - said on the page; only the kind of fault is logged
        about.failed = NOT_GIVEN
        log.warning("%s: no answer (%s)", about.table, type(exc).__name__)


def _newest(scope: AccessScope, about: Fixed) -> tuple[str, dict[str, Any], dict[str, str]] | None:
    with connect() as conn:
        _create(conn, about.table)
        row = conn.execute(f"SELECT t.made_at, t.stamps, m.payload FROM {about.table} t JOIN messages m ON m.id = t.message_id ORDER BY t.id DESC LIMIT 1").fetchone()
    payload = json.loads(row["payload"]) if row and row["payload"] else {}
    if not payload.get("analysis") or not chat_analyst.still_open(payload, user_id=scope.user_id, is_admin=scope.is_admin, readable=scope.readable_with_attachments):
        return None
    return row["made_at"], payload["analysis"], json.loads(row["stamps"])


def _papers(card: dict[str, Any], analysis: dict[str, Any]) -> list[dict[str, Any]]:
    """The papers a card rests on: only pages on which code found the words it quotes."""
    behind = [e for e in analysis["evidence"] if e["found"] and e.get("document_id") and e["n"] in (card.get("sources") or [])]
    return [{k: e[k] for k in ("document_id", "name", "page", "quote")} for e in behind]


def _answered(card: dict[str, Any]) -> list[str]:
    """The questions a card speaks of that KJO has answered already: said on the card, whatever its words advise."""
    if "answered" in card:  # a reading of the morning of 25 Dec 2026 kept too many: only what the card shows counts
        seen = {*(q["ref"] for q in card["questions"]), *chat_analyst.named_in(f"{card['title']} {card.get('text') or ''} {card.get('tag') or ''} {card.get('short') or ''} {card.get('do') or ''}")}
        return [s for s in card["answered"] if s.upper() in {n.upper() for n in seen}]  # `named_in` writes in capitals
    return sorted(q["ref"] for q in card["questions"] if q.get("status") in chat_analyst.ANSWERED)  # a reading made before the card kept them


def shown(scope: AccessScope, about: Fixed = TODAY) -> dict[str, Any]:
    if not allowed(scope):
        return {"allowed": False, "state": "none"}
    running, failed = about.busy(), about.failed
    out: dict[str, Any] = {"allowed": True, "state": "running" if running else "failed" if failed else "none", "note": None if running else failed}
    if (kept := _newest(scope, about)) is None or running or failed:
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
        "cards": [{k: c[k] for k in ("title", "text", "tone", "questions", "proven")} | {"tag": c.get("tag"), "short": c.get("short") or None, "do": c.get("do") or None, "papers": _papers(c, analysis), "answered": _answered(c)} for c in cards],
        "headline": analysis["headline"] if whole else None, "decide": analysis["decide"] if whole and analysis["decide"]["what"] else None,
        "against": (analysis["against"] or None) if whole else None, "limits": (analysis["limits"] or None) if whole else None,
        "note": " ".join(p for p in (
            None if whole else CHANGED, f"{since} contractor question{' has' if since == 1 else 's have'} changed or come in since." if since else None, f"Not proven, check before using: {', '.join(doubtful)}." if doubtful else None,
            f"Already approved, sent, closed or answered by a KJO reply on record: {', '.join(settled)}." if settled else None, about.label, analysis.get("check_first") if about.label == chat_analyst.LABEL else None) if p),
    }  # fmt: skip
