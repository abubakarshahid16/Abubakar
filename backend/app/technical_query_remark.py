"""A REMARK OF COMPANY'S ENGINEER ON CLAUDE'S REPLY (25 Dec 2026): "that sentence is wrong because ...", and Claude writes the letter again with it.

The corrected letter stays Claude's own draft: checked like every reply and waiting for approval. Before this, a correction could only be
typed into the reply, which made the text the signed-in person's own whoever had worked it out.

The remark is kept in the query's history (`query_events`), tied to the reply version it speaks of. Whatever writes the next reply (the press
itself, or the waiting line after a restart) finds it there; once a newer reply stands, it is done."""

from __future__ import annotations

import json
import re
from typing import Any

EVENT = "remark_on_reply"
MAX_CHARS = 2000
_MARK = re.compile(r"[ \t]*\[S\d+\]")

TASK = """THE PRESENT REPLY, which COMPANY's engineer has read:
{reply}

THE ENGINEER'S REMARK ON IT:
{remark}

Write the whole reply again with this remark. Keep every decision and sentence the remark does not touch. Open the pages again that you cite. Where a page says otherwise than the remark, follow the page and say so in the first note, in a line that begins with "Decide first:". Its source marks are taken out above: number and list your sources afresh. In the notes, speak of "the engineer's remark", never of "your remark"."""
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


def of(item: dict[str, Any], by: str | None = None) -> str | None:
    """The newest remark on the reply that stands now; `by`: only one this person wrote."""
    head = f"draft={_latest(item).get('id')}; "
    said = [str(e["detail"]) for e in item.get("events") or [] if e.get("event") == EVENT and str(e.get("detail") or "").startswith(head)
            and (by is None or e.get("actor_user_id") == by)]  # fmt: skip
    return said[-1][len(head):] if said else None


def rests_on(draft: dict[str, Any]) -> tuple[frozenset[str], frozenset[str]] | None:
    """(every paper the reply rests on, those of them that are COMPANY's earlier replies): what it cites, what it only names or read from a
    picture (`named`, kept with each reply of the direct way) and earlier replies. None when that is not fully known: then it is not handed on."""
    from . import technical_query_direct as D

    try:
        cited = draft.get("citations") if draft.get("citations") is not None else json.loads(draft.get("citations_json") or "[]")
        refs = json.loads(draft.get("earlier_rulings_json") or "{}") or {}
        papers = {str(c["document_id"]) for c in cited}
        earlier = {str(d) for d in refs.get("documents") or []}
        if refs.get("queries"):
            return None
        if "named" not in refs and any(opening in str(draft.get("unresolved_json") or draft.get("unresolved") or "") for opening in (D.PICTURE_NOTE[:30], D.CONTEXT_NOTE[:30])):
            return None
        papers |= earlier | {str(d) for d in refs.get("named") or []}
    except (TypeError, ValueError, KeyError, AttributeError):
        return None
    return (frozenset(papers), frozenset(earlier)) if papers else None


def _letter(answer: str) -> str:
    """The reply without its source marks and its list of sources, which the new reply makes afresh."""
    from . import technical_query_choice
    from .technical_query_reply_format import HEADINGS, NOTES_HEADING

    basis, kept, skip = HEADINGS["contractor"][2], [], False
    for line in technical_query_choice.as_asked(answer).splitlines():
        skip = line.strip() == basis or (skip and line.strip() not in (NOTES_HEADING, "Choices for COMPANY"))
        if not skip:
            kept.append(line)
    return _MARK.sub("", "\n".join(kept)).strip()


def task(item: dict[str, Any], gate, user_id: str | None = None) -> tuple[str, frozenset[str], frozenset[str]]:
    """(what the writer is told of it or "", the papers behind the reply handed over with it, the earlier replies among them). The present
    reply goes with it only when every paper it rests on may go out for this person; without it, only this person's own remark goes."""
    none: frozenset[str] = frozenset()
    if not may(item) or (remark := of(item)) is None:
        return "", none, none
    from .technical_query_approval import working_notes

    latest = _latest(item)
    papers = None if working_notes(latest) else rests_on(latest)  # an old letter with working notes in it is no pattern for the new one
    if papers is None or gate(papers[0]) != papers[0]:
        own = of(item, user_id) if user_id else None
        return (ALONE.format(remark=own) if own else ""), none, none
    return TASK.format(reply=_letter(latest["answer"]), remark=remark), *papers
