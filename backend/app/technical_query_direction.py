"""WHO ASKS WHOM: A QUERY'S DIRECTION, DECIDED BEFORE ITS REPLY IS DRAFTED (IQ benchmark diagnosis, 16 Dec 2026).

The reply prompt had ONE frame: COMPANY ruling on its own contractor's technical query (TQ) or conflict finding clarification (CFC).
An interface query (IQ) from ANOTHER party (a neighbouring project or another contractor proposing a change at a shared interface and
asking the receiving side to confirm it) was drafted in that frame: COMPANY "accepted" the other party's proposal and instructed its
own contractor, and the impact questions an engineer of the receiving side would ask were never asked.

So the direction is decided first, and the reply frame is picked from it (`answer.query_reply(direction)`):

  * BY CODE, from what is stored: the query's type from its number (`ref_type`, else the TQ / CFC / IQ reference in its subject,
    `technical_query_subject.REF`). TQ and CFC: the contractor's query to COMPANY. IQ: an interface query from another party.
  * ELSE BY THE AI, on the connected Claude app only (step `technical_query_direction`, inside the reply's own lane and send gate;
    `claude_host.HostProvider` asks the gate before the request and again after any wait for the app): it reads the query's own
    subject and question (nothing else, declared as carrying no document) and answers ONE JSON object from fixed words
    (`SCHEMA`), read by the review steps' own reader (`host_model.parse_json`). A subject naming more than one reference is
    never decided by a number guess.
    The way back: TECHNICAL_QUERY_DIRECTION_AI_ENABLED=false (`ai_enabled`): the number decides, else the contractor frame.
  * ELSE, or when that step fails, the contractor frame, as before, and the failure is said beside the draft (`FAILED_WORDS`): a
    failed AI step is disclosed and never changes the frame by itself.

What is stored with the draft (`query_drafts.direction_json`) is fixed words only (direction, type, party, how it was decided):
never document text. The draft's header shows it in plain words (`words`).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

log = logging.getLogger(__name__)

CONTRACTOR = "contractor_to_company"
INTERFACE = "interface"
DIRECTIONS = (CONTRACTOR, INTERFACE)
#: Who asks, in general words (never a name).
PARTIES = {
    "contractor": "the contractor",
    "another_project_contractor": "another project's contractor",
    "another_project": "another project",
    "another_contractor": "another contractor",
    "other_party": "another party",
}
BY_CODE, BY_AI, BY_DEFAULT = "code", "claude", "default"
STEP = "technical_query_direction"

#: Said beside a draft when the AI could not read the direction (a failed AI step is disclosed; the frame stays the contractor's).
FAILED_WORDS = ("The AI could not read who asks whom in this query: the reply was drafted as a contractor's query to COMPANY. "
                "Check the frame before signing.")

SCHEMA = {
    "type": "object",
    "required": ["direction", "asking_party"],
    "properties": {
        "direction": {"type": "string", "enum": list(DIRECTIONS),
                      "description": "contractor_to_company: our own contractor asks COMPANY for a ruling or clarification (TQ/CFC). "
                                     "interface: another party (another project, its contractor, another contractor) sends an "
                                     "interface query or proposal at a shared interface and asks the receiving side to confirm."},
        "asking_party": {"type": "string", "enum": list(PARTIES)},
    },
}
KEYS = frozenset(SCHEMA["required"])

SYSTEM = (
    "You read ONE engineering query and say who asks whom. Answer only with the JSON object asked for. "
    "Choose 'interface' when the query comes from a party other than the receiving side's own contractor (another project, that "
    "project's contractor, or another contractor) about a shared interface (tie-ins, battery limits, interface agreement, interface "
    "register) and asks the receiving side to confirm or accept something. Choose 'contractor_to_company' when the receiving side's "
    "own contractor asks COMPANY for a ruling, clarification or approval. Words that only name an interface point inside a "
    "contractor's own query do not make it an interface query."
)
#: The most characters of the query's own words the step reads (its subject and question only).
MAX_CHARS = 6_000


def ai_enabled() -> bool:
    """The way-back switch of the AI reading (TECHNICAL_QUERY_DIRECTION_AI_ENABLED; off: the number decides, else the contractor frame)."""
    from .config import settings

    return bool(getattr(settings, "technical_query_direction_ai_enabled", True))


def _type_from(query: dict[str, Any]) -> str | None:
    stored = str(query.get("ref_type") or "").strip().upper()
    if stored in ("TQ", "CFC", "IQ"):
        return stored
    from .technical_query_subject import REF

    # a subject naming MORE than one reference ("Re: IQ-1 reply to TQ-2") is never decided by a number guess: undecided (#2306 A)
    found = list(REF.finditer(str(query.get("subject") or "")[:500]))
    return found[0].group("type").upper() if len(found) == 1 else None


def by_code(query: dict[str, Any]) -> dict[str, Any] | None:
    """The direction from the query's stored type or the reference in its subject; None when neither says it."""
    kind = _type_from(query)
    if kind in ("TQ", "CFC"):
        return {"direction": CONTRACTOR, "type": kind, "party": "contractor", "by": BY_CODE}
    if kind == "IQ":
        return {"direction": INTERFACE, "type": kind, "party": "other_party", "by": BY_CODE}
    return None


def default() -> dict[str, Any]:
    return {"direction": CONTRACTOR, "type": None, "party": "contractor", "by": BY_DEFAULT}


def parse(text: str) -> dict[str, Any] | None:
    """The app's answer as a direction, or None when it holds no object with known words (never guessed from prose)."""
    from .aim_review.host_model import parse_json

    obj = parse_json(text or "", KEYS)
    if not isinstance(obj, dict):
        return None
    direction = str(obj.get("direction") or "").strip().lower()
    party = str(obj.get("asking_party") or "").strip().lower()
    if direction not in DIRECTIONS:
        return None
    if direction == CONTRACTOR:
        return {"direction": CONTRACTOR, "type": None, "party": "contractor", "by": BY_AI}
    return {"direction": INTERFACE, "type": None, "party": party if party in PARTIES and party != "contractor" else "other_party",
            "by": BY_AI}


def _prompt(query: dict[str, Any]) -> str:
    """ONLY the query's own words: its subject and the wording the system works from (no document, attachment or earlier reply)."""
    from .technical_query_auto import working

    question = working(query)[0] or query.get("extracted_question") or ""
    return f"Subject: {query.get('subject') or ''}\n\nQuery:\n{question}"[:MAX_CHARS]


def decide(query: dict[str, Any], *, ask=None) -> tuple[dict[str, Any], str | None]:
    """(the direction, a line to say beside the draft or None). Code first; else `ask(system, prompt) -> text` (the connected Claude
    app, inside the reply's lane; None when the app does not write this reply); else the contractor frame."""
    found = by_code(query)
    if found is not None:
        return found, None
    if ask is None:
        return default(), None
    try:
        got = parse(ask(SYSTEM + "\n\nANSWER: ONE JSON object: " + json.dumps(SCHEMA), _prompt(query)))
    except Exception as exc:  # noqa: BLE001 - logged by its class only; the frame stays the contractor's and the draft says so
        log.info("technical query: direction not read (%s)", type(exc).__name__)
        got = None
    return (got, None) if got is not None else (default(), FAILED_WORDS)


def is_interface(direction: dict[str, Any] | None) -> bool:
    return bool(direction) and direction.get("direction") == INTERFACE


def party_words(direction: dict[str, Any] | None) -> str:
    return PARTIES.get(str((direction or {}).get("party") or ""), PARTIES["other_party"])


_HOW = {BY_CODE: "read from its number", BY_AI: "read by the AI, to be checked", BY_DEFAULT: "not read; drafted as the contractor's"}


def words(direction: dict[str, Any] | None) -> str | None:
    """The draft header's line: "Interface query from another project's contractor (read by the AI, to be checked)"; None when the
    draft has no stored direction (a draft written before this, or an engineer's own reply)."""
    if not isinstance(direction, dict) or direction.get("direction") not in DIRECTIONS:
        return None
    how = _HOW.get(str(direction.get("by")), "")
    if is_interface(direction):
        head = f"Interface query from {party_words(direction)}"
    else:
        head = {"CFC": "Contractor's clarification request to COMPANY"}.get(str(direction.get("type")), "Contractor's query to COMPANY")
    return f"{head} ({how})" if how else head


def stored(raw: str | None) -> dict[str, Any] | None:
    """A draft's stored direction (`direction_json`), or None. Only the known fixed words are kept."""
    try:
        obj = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    if not isinstance(obj, dict) or obj.get("direction") not in DIRECTIONS:
        return None
    kind = obj.get("type") if obj.get("type") in ("TQ", "CFC", "IQ") else None
    party = obj.get("party") if obj.get("party") in PARTIES else None
    by = obj.get("by") if obj.get("by") in _HOW else None
    return {"direction": obj["direction"], "type": kind, "party": party, "by": by}


def dumps(direction: dict[str, Any] | None) -> str:
    return json.dumps(stored(json.dumps(direction or {})) or {})


#: The heading of the reply's "information required" list (`technical_query_reply_format`); its numbered lines are requests to the
#: asking party, never the query's own numbered items answered (`technical_query_auto.answered_items` reads up to it only).
INFO_HEAD = re.compile(r"^\*\*Information required from [^*\n]{1,80}\*\*[ \t]*$", re.MULTILINE)


def before_information(answer: str) -> str:
    """The reply up to its "information required" heading (the whole reply when it has none)."""
    found = INFO_HEAD.search(answer or "")
    return (answer or "")[: found.start()] if found else (answer or "")
