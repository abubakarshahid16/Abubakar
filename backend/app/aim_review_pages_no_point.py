"""The pages of a reviewed paper that were READ but carry no point of the review (builder's live walk of 6 Dec 2026: a datasheet's
welding page got 0 of 77 points while the sheet said only "Pages not read: none"). Said on the review page and on the Summary sheet,
never silent; shown only for a review that takes the card rule `aim_review_card.RULE_PAGES_WITHOUT_POINTS`."""

from __future__ import annotations

import json
import re
import sqlite3

from .aim_review import unread
from .aim_review_card import RULE_PAGES_WITHOUT_POINTS as RULE
from .aim_review_card import RULE_WORD_PAGES_WITHOUT_POINTS as WORD_RULE


def _calls(run: dict) -> list:
    raw = run.get("calls_json")
    try:
        got = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    return got if isinstance(got, list) else []


#: The sentence for the pages of the paper that were read but carry no point of this review (`pages`).
WORDS = "{pages} {verb} read, but no point of this review is on {it}: nothing on {it} was checked against a rule or by the AI."


#: Added for a Word file, whose "pages" are reading units of the stored text, not print pages.
WORD_NOTE = (
    " (A Word file has no fixed pages: page numbers are this app's reading units.)"
)


def _flowing(pagination, filename) -> bool:
    """A Word file (flowing text): its page count and page numbers are an estimate, the same test `aim_review.unread` uses."""
    return (pagination or "") == "flow" or str(filename or "").lower().endswith(
        (".docx", ".dotx")
    )


def pages(conn, run: dict, points: list[dict], rules=(RULE,)) -> dict | None:
    """{"pages": [...], "sentence": ...} for the paper's pages that were read (not listed as unread) and on which no point of this
    review sits; None when every read page has a point, or when the paper's page count or the points' pages are not known (never a
    guess), and None for a review whose card rules do not take this line (signed before it: its file stays byte for byte). Counted
    over this paper and this review."""
    if RULE not in rules:
        return None
    try:
        row = conn.execute(
            "SELECT page_count, pagination, filename FROM documents WHERE id=?",
            (run["paper_document_id"],),
        ).fetchone()
    except sqlite3.Error:  # an older database: nothing is said, nothing is guessed
        return None
    # A Word file is judged by the SAME rule as a PDF (live walk of 7 Dec 2026: pages 10, 17 and 24 of a Word procedure held text and
    # no point, and the line was missing). Its page numbers are the app's own reading units, the numbers every point, quote and
    # "not read" line of the review already uses, so the same numbers are named here; the sentence says so.
    word = bool(row) and _flowing(row[1], row[2])
    if (
        word and WORD_RULE not in rules
    ):  # a Word review signed before this rule keeps its file byte for byte
        return None
    count = row[0] if row else None
    if not isinstance(count, int) or count <= 0 or count > 2000:
        return None
    with_points = {p["page"] for p in points if isinstance(p.get("page"), int)}
    if not with_points:  # no point names a page: the pages cannot be told apart
        return None
    unread_pages: set[int] = set()
    for item in unread.from_calls(_calls(run)):
        for n in re.findall(
            r"\bpages? (\d+)(?:\s*(?:to|-)\s*(\d+))?", str(item.get("where") or "")
        ):
            lo = int(n[0])
            hi = int(n[1]) if n[1] else lo
            unread_pages.update(range(lo, hi + 1))
    pages = [
        n for n in range(1, count + 1) if n not in with_points and n not in unread_pages
    ]
    if not pages:
        return None
    one = len(pages) == 1
    words = WORDS.format(
        pages=("Page " if one else "Pages ") + ", ".join(str(n) for n in pages),
        verb="was" if one else "were",
        it="it" if one else "them",
    )
    if word:
        words += WORD_NOTE
    return {"pages": pages, "sentence": words}
