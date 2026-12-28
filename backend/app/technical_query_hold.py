"""AN OPEN POINT HOLDS THE E-MAIL OF AN APPROVED REPLY (25 Dec 2026): after an approval somebody saw a pressure the reply does not mention. The
approval stays what it was; the e-mail to the contractor is not prepared until a person says that the point is settled.

A SOURCE REPLACED SINCE (audit of 28 Dec 2026) holds the e-mail the same way, worked out when it is asked: a paper the approved reply cites is
now marked as replaced by a newer one. A person who has looked says it is settled; another paper replaced later holds it again. Where a
person's own point holds it too, that one is shown and settled first, and then this one is asked by itself (E11).

Kept in the query's history (`query_events`): who, when, why, and the reply version it speaks of. A newer reply needs its own approval, so a
hold ends with the reply it was put on. Nothing is sent from here, and no AI step."""

from __future__ import annotations

import json
from typing import Any

HELD_EVENT = "reply_email_held"
SETTLED_EVENT = "reply_email_hold_settled"
MAX_CHARS = 500
REPLACED = "a paper this reply cites has been replaced by a newer one since. Read the newer one before the reply goes out"
WORDS = "Held until this point is settled: {why}"


def _head(row: dict[str, Any]) -> str:
    return f"draft={((row.get('drafts') or [{}])[-1]).get('id')}; "


def replaced(row: dict[str, Any]) -> list[str]:
    """The cited sources of the reply that stands now which are marked as replaced and nobody has settled (ids)."""
    try:
        cites = json.loads(((row.get("drafts") or [{}])[-1]).get("citations_json") or "[]")
    except ValueError:
        return []
    cited = {c.get("evidence_id") for c in cites if isinstance(c, dict)}
    old = [str(e["id"]) for e in row.get("evidence") or [] if e.get("id") in cited and e.get("supersession_state") == "superseded"]
    head = _head(row)
    settled = " ".join(str(e.get("detail")) for e in row.get("events") or [] if e.get("event") == SETTLED_EVENT and str(e.get("detail") or "").startswith(head))
    return [i for i in old if i not in settled]


def why(row: dict[str, Any]) -> str | None:
    """The open point on the reply that stands now, or None."""
    return _put(row) or (REPLACED if replaced(row) else None)


def _put(row: dict[str, Any]) -> str | None:
    head, found = _head(row), None
    for event in row.get("events") or []:
        detail = str(event.get("detail") or "")
        if event.get("event") in (HELD_EVENT, SETTLED_EVENT) and detail.startswith(head):
            found = detail[len(head):] if event["event"] == HELD_EVENT else None
    return found


def email_hold(row: dict[str, Any]) -> str | None:
    found = why(row)
    return None if found is None else WORDS.format(why=found)


def put(conn, row: dict[str, Any], reason: str | None, user_id: str | None) -> None:
    """Hold the e-mail for `reason`; None: the point is settled (nothing is written when none was open)."""
    from .technical_queries import _event

    if reason is not None:
        _event(conn, row["id"], HELD_EVENT, user_id, _head(row) + " ".join(reason.split()))
    elif why(row) is not None:
        _event(conn, row["id"], SETTLED_EVENT, user_id, _head(row) + ("" if _put(row) is not None else " ".join(replaced(row))))
