"""A REMARK OF COMPANY'S ENGINEER ON CLAUDE'S REPLY (25 Dec 2026): "that sentence is wrong because ...", and Claude writes the letter again with it.

The corrected letter stays Claude's own draft: checked like every reply and waiting for approval. Before this, a correction could only be
typed into the reply, which made the text the signed-in person's own whoever had worked it out.

The remark is kept in the query's history (`query_events`), tied to the reply version it speaks of. Whatever writes the next reply (the press
itself, or the waiting line after a restart) finds it there; once a newer reply stands, it is done."""

from __future__ import annotations

from typing import Any

EVENT = "remark_on_reply"
MAX_CHARS = 2000

TASK = """THE PRESENT REPLY, which COMPANY's engineer has read:
{reply}

THE ENGINEER'S REMARK ON IT:
{remark}

Write the whole reply again with this remark. Keep every decision and sentence the remark does not touch. Open the pages again that you cite. Where a page says otherwise than the remark, follow the page and say so in the first note, in a line that begins with "Decide first:"."""
ALONE = """THE ENGINEER'S REMARK for this reply:
{remark}

Follow it. Where a page says otherwise, follow the page and say so in the first note, in a line that begins with "Decide first:"."""


def _latest(item: dict[str, Any]) -> dict[str, Any]:
    return (item.get("drafts") or [{}])[-1]


def may(item: dict[str, Any]) -> bool:
    """Only a reply Claude wrote is written again on a remark; a person's own words, or a corrected Word file, are changed by a person."""
    from .technical_query_word_import import is_import

    latest = _latest(item)
    return item.get("status") in ("awaiting_review", "drafting", "changes_requested") and "claude" in str(latest.get("model") or "").lower() and not is_import(latest)


def keep(conn, item: dict[str, Any], remark: str, user_id: str | None) -> None:
    from .technical_queries import _event

    _event(conn, item["id"], EVENT, user_id, f"draft={_latest(item)['id']}; {remark.strip()}")


def of(item: dict[str, Any]) -> str | None:
    """The newest remark on the reply that stands now."""
    head = f"draft={_latest(item).get('id')}; "
    said = [str(e["detail"]) for e in item.get("events") or [] if e.get("event") == EVENT and str(e.get("detail") or "").startswith(head)]
    return said[-1][len(head):] if said else None


def task(item: dict[str, Any], gate) -> str:
    """What the writer is told of it, or "". The present reply goes with it only when every paper it cites may go out for this person."""
    import json

    if (remark := of(item)) is None or not may(item):
        return ""
    latest = _latest(item)
    try:
        cited = latest.get("citations") if latest.get("citations") is not None else json.loads(latest.get("citations_json") or "[]")
        papers = frozenset(c["document_id"] for c in cited if c.get("document_id"))
    except (TypeError, ValueError, KeyError, AttributeError):
        return ALONE.format(remark=remark)
    if not papers or gate(papers) != papers:
        return ALONE.format(remark=remark)
    return TASK.format(reply=latest["answer"], remark=remark)
