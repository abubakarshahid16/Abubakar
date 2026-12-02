"""The chat's web lane: ask first, send one phrase, cite what came back.

OWNER ORDER 2026-09-26 (chat redesign PR 6, section 2d). A chat question may
be checked on the public web - "is there a newer edition of X online?" - but
only through the lane that already exists for exactly this and is already
held to its promise (market_phrase, market_providers, market_transport):

  * OFF UNLESS THREE SWITCHES ARE ON: `chat_web_enabled` here, and the market
    lane's own two egress flags. The composer's "Web" toggle is a fourth,
    per-question choice by the reader; it can only turn the lane off.
  * ASK FIRST. A web question produces a CONSENT turn, and nothing leaves:
    it shows the exact phrase that would be sent. Only "Search once" sends it.
  * THE PHRASE SENT IS THE PHRASE APPROVED, WHITELISTED, AND NOTHING ELSE.
    The consent turn builds it on the server - from the reader's question
    (router path) or from the query Claude asked the web_search tool for
    (Claude-first path) - through `market_phrase`, which strips the caller's
    corpus filenames and drops any word it cannot vouch for, and STORES that
    exact phrase with the consent. "Search once" sends exactly the stored
    phrase, never a client-supplied string and never a phrase rebuilt from
    something else (FOUND 2026-09-30: it used to rebuild the phrase from the
    stored user question, so on the Claude-first path the reader approved
    one phrase and a different one was sent). The stored phrase is put
    through the whitelist again before it leaves and must come back
    unchanged, or nothing is sent. None means "do not search", and then
    nothing is offered.
  * A CONSENT IS USED ONCE, ATOMICALLY: it is claimed by one conditional
    UPDATE before anything is sent, so two quick "Search once" clicks cannot
    both send.
  * EVERY QUERY IS AUDITED in `audit_events`, as the market route does.
  * THE ANSWER CITES THE WEB AS THE WEB: site, title, date, link, and
    "unverified" - never a document chip, never a finding.
"""
from __future__ import annotations

import json
import time

from . import market_phrase, market_providers, market_transport
from .config import settings
from .db import connect

CONSENT = "web_consent"
WEB = "web"


class NotFound(LookupError):
    """No web question with that id in this conversation."""


class Refused(ValueError):
    """The lane is off, the phrase is unsafe, or it was already searched."""


def _not_searched(question: str) -> dict:
    """The fields every answer carries, stating that no DOCUMENT was searched."""
    return {"question": question, "retrieval_mode": "not_searched", "reranked": False,
            "timings": {}, "candidates_considered": 0, "passages": [], "examples": [],
            "input_kind": "web_question"}


def available() -> tuple[bool, str | None]:
    """Whether a chat web search could send anything, and why not."""
    if not settings.chat_web_enabled:
        return False, "web search is switched off for chat on this system"
    if not market_providers.live_enabled():
        return False, "this system does not permit outbound web searches"
    if not market_providers.tiers_configured():
        return False, "no web search provider is configured"
    return True, None


def filenames(allowed_document_ids: frozenset[str]) -> list[str]:
    """The names the phrase must never carry: every file the caller may read."""
    ids = sorted(allowed_document_ids)
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    out: list[str] = []
    for r in connect().execute(f"SELECT filename, display_name FROM documents WHERE id IN ({marks})", ids):
        # BOTH names (WP011): a person types the SHOWN name, so it is stripped from an outbound phrase like the automatic one
        out.extend(n for n in (r["filename"], r["display_name"]) if n)
    return out


def sendable_phrase(text: str, *, allowed_document_ids: frozenset[str]) -> str | None:
    """The whitelisted phrase for `text`, or None when nothing may be sent.

    A phrase that the whitelist would change again is refused rather than
    offered: what the reader approves must be exactly what "Search once"
    can send, and `search` re-checks the stored phrase the same way."""
    names = filenames(allowed_document_ids)
    phrase = market_phrase.market_phrase(text, names)
    if phrase is None or market_phrase.market_phrase(phrase, names) != phrase:
        return None
    return phrase


def consent(question: str, *, allowed_document_ids: frozenset[str]) -> dict:
    """The consent turn: the exact phrase that would be sent, and nothing sent.

    `question` is the text the phrase is built from - the reader's message on
    the router path, Claude's web_search query on the Claude-first path. The
    phrase is stored with the turn (`web_phrase`) and is what `search` sends."""
    phrase = sendable_phrase(question, allowed_document_ids=allowed_document_ids)
    ok, why = available()
    base = {**_not_searched(question), "answer_type": CONSENT, "reason": None,
            "cited": [], "rejected_citations": [], "seconds": 0.0,
            "web_phrase": phrase, "web_available": ok}
    if not ok:
        return {**base, "web_phrase": None, "answer": (
            f"I can't check the web here: {why}. I can answer from your documents or "
            "from general knowledge instead.")}
    if phrase is None:
        return {**base, "answer": (
            "Nothing in that question is safe to send to a web search - document names "
            "and unrecognised terms are removed - so I won't search. Ask with public "
            "terms, such as a standard's number, and I'll offer the search again.")}
    return {**base, "answer": (
        f'I can search the web for "{phrase}". Only this phrase is sent - nothing from '
        "your documents or this conversation. Search once?")}


def _consent_turn(conversation_id: str, message_id: str) -> tuple[dict, str]:
    conn = connect()
    row = conn.execute(
        "SELECT * FROM messages WHERE id = ? AND conversation_id = ?",
        (message_id, conversation_id)).fetchone()
    if row is None or row["role"] != "assistant" or row["answer_type"] != CONSENT:
        raise NotFound(message_id)
    asked = conn.execute(
        """SELECT text FROM messages WHERE conversation_id = ? AND role = 'user'
           AND ordinal < ? ORDER BY ordinal DESC LIMIT 1""",
        (conversation_id, row["ordinal"])).fetchone()
    if asked is None or not asked["text"]:
        raise NotFound(message_id)
    payload = json.loads(row["payload"] or "{}") or {}
    return payload, asked["text"]


def _release(message_id: str) -> None:
    conn = connect()
    with conn:
        conn.execute(
            "UPDATE messages SET payload = json_set(payload, '$.web_searched', json('false')) WHERE id = ?",
            (message_id,))


def search(conversation_id: str, consent_message_id: str, *,
           allowed_document_ids: frozenset[str]) -> tuple[dict, list[dict]]:
    """Run the one approved search. Returns (answer result, audit rows)."""
    payload, question = _consent_turn(conversation_id, consent_message_id)
    if payload.get("web_searched"):
        raise Refused("this search has already been run")
    ok, why = available()
    if not ok:
        raise Refused(why or "web search is switched off")
    # THE PHRASE THE READER APPROVED, exactly - stored with the consent turn
    # by this server, never taken from the client. It goes through the
    # whitelist once more against the caller's CURRENT filenames and must
    # come back unchanged: a phrase that would now be altered (a document
    # granted since, a stored value that is not whitelist-clean) is refused,
    # because sending anything but the approved phrase breaks the consent.
    approved = payload.get("web_phrase")
    if not isinstance(approved, str) or not approved:
        raise Refused("nothing in the question is safe to send")
    if sendable_phrase(approved, allowed_document_ids=allowed_document_ids) != approved:
        raise Refused("the approved phrase is no longer safe to send - ask again")
    phrase = approved
    # CLAIMED BEFORE ANYTHING IS SENT, in one conditional UPDATE: of two
    # quick clicks only one changes the row, and the other is refused. The
    # old read-check-then-write let both pass the check and both send.
    conn = connect()
    with conn:
        claimed = conn.execute(
            """UPDATE messages SET payload = json_set(COALESCE(payload, '{}'), '$.web_searched', json('true'))
               WHERE id = ? AND COALESCE(json_extract(payload, '$.web_searched'), 0) = 0""",
            (consent_message_id,)).rowcount
    if claimed != 1:
        raise Refused("this search has already been run")
    started = time.monotonic()
    try:
        result = market_providers.search_all(phrase, fetch=market_transport.transport())
    except BaseException:
        _release(consent_message_id)
        raise
    seconds = round(time.monotonic() - started, 3)
    if not result.get("tiers_answered"):
        # USED ONCE IT ANSWERED. A search every provider refused (a rate
        # limit, the network) releases the claim, so the reader can try
        # again rather than being locked out by a failure that sent
        # nothing useful.
        _release(consent_message_id)
    rows = [r for r in (result.get("rows") or []) if not r.get("is_sample")][:5]
    sources = [{
        "n": i, "kind": "web", "document_id": None,
        "display_name": r.get("publisher") or "Web source",
        "document_number": None, "page": None, "page_end": None,
        "clause": r.get("published"), "text_source": None, "ocr_min_conf": None,
        "url": r.get("url"), "cited": True, "quotes": [], "rows": [],
    } for i, r in enumerate(rows, start=1)]
    if rows:
        lines = [f"{i}. {(r.get('text') or '').strip()[:300]} ({r.get('publisher') or 'web'})"
                 for i, r in enumerate(rows, start=1)]
        answer = (f'What a public web search for "{phrase}" returned. These are web pages, '
                  "not your documents, and nothing here has been checked:\n\n" + "\n".join(lines))
    elif result.get("failure"):
        answer = (f'The web search for "{phrase}" did not complete: {result["failure"]}. '
                  "You can try the search again.")
    else:
        answer = f'A public web search for "{phrase}" found nothing.'
    used = f'Searched the web for "{phrase}" · only this phrase was sent'
    return ({
        **_not_searched(question), "answer_type": WEB, "answer": answer, "reason": None,
        "cited": [], "rejected_citations": [], "seconds": seconds,
        "answer_kind": WEB, "used_line": used, "sources": sources, "verification": None,
        "steps": [], "suggestions": [], "draft": None,
        "notices": ["Web results are unverified. Your contract baseline is the edition it names, "
                    "whatever a website says."],
        "web_phrase": phrase,
    }, list(result.get("audit") or []))
