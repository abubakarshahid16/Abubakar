"""AN OPEN POINT HOLDS THE E-MAIL OF AN APPROVED REPLY (25 Dec 2026): after an approval somebody saw a pressure the reply does not mention. The
approval stays what it was; the e-mail to the contractor is not prepared until a person says that the point is settled.

Kept in the query's history (`query_events`): who, when, why, and the reply version it speaks of. A newer reply needs its own approval, so a
hold ends with the reply it was put on. Nothing is sent from here, and no AI step."""

from __future__ import annotations

from typing import Any

HELD_EVENT = "reply_email_held"
SETTLED_EVENT = "reply_email_hold_settled"
MAX_CHARS = 500
WORDS = "Held until this point is settled: {why}"


def _head(row: dict[str, Any]) -> str:
    return f"draft={((row.get('drafts') or [{}])[-1]).get('id')}; "


def why(row: dict[str, Any]) -> str | None:
    """The open point on the reply that stands now, or None."""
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
        _event(conn, row["id"], SETTLED_EVENT, user_id, _head(row))
