"""A CLARIFICATION PASSAGE IS KEPT WHOLE, WITH COMPANY'S ANSWER (independent live read of 22 Dec 2026: a reply told the contractor its
reading was "incorrect" while the bid clarification it cited answers that the reading is CORRECT: the found passage stopped before
COMPANY's answer, so the bidder's request read as the ruling).

A found passage of a clarification record (a page holding an answer label such as "COMPANY response" or "Owner's reply", in a
document whose title or page reads as a clarification record) is widened to its WHOLE ENTRY before it is kept: from the line that
starts the entry (an entry number: "12", "12.", "Q 12", "Item 12", "No. 12") down through COMPANY's answer to the line that starts the
next entry, onto the next page when the entry runs on. Verbatim lines only (the quote check reads it on its pages); at most
MAX_ENTRY_CHARS, and widened only when the entry then holds an answer label (a passage with no answer in reach is kept as found).
Code only; text handling on this computer; nothing is sent.
"""

from __future__ import annotations

import re
from typing import Any

#: The longest entry kept (a longer one keeps its start, and its answer is said to run on: the passage is kept as found).
MAX_ENTRY_CHARS = 3000
#: How far up the entry's start is looked for, and how many lines of the next page are read for its end.
LINES_UP = 15
LINES_ON = 40
#: COMPANY's answer label in a clarification record.
_ANSWER = re.compile(
    r"\b(?:company|owner|client|employer|purchaser)(?:['’]s)?[ \t]{1,3}(?:response|reply|answer|comments?|clarification|position)\b",
    re.IGNORECASE,
)
#: A request label (the bidder's or contractor's side of an entry).
_REQUEST = re.compile(r"\b(?:bidder|tenderer|contractor|vendor)(?:['’]s)?[ \t]{1,3}(?:query|question|request|clarification|comment)s?\b"
                      r"|\b(?:query|question|clarification request)\b", re.IGNORECASE)  # fmt: skip
#: A record of clarifications by its title (a record's own name; never a query form or a log of open items alone).
_RECORD_TITLE = re.compile(r"\bclarifications?\b|\bq ?& ?a\b|\bquestions? (?:and|&) answers?\b|\bresponses? to (?:bidders?|tenderers?)\b",
                           re.IGNORECASE)  # fmt: skip
#: A line that starts an entry: its number alone on the line, or before its text ("12.", "12)", "12 Bidder ...", "Q 12", "Item 12",
#: "No. 12"). A number before a lower-case word ("150 mm ...") is a value, not an entry.
_ENTRY_START = re.compile(
    r"^[ \t]{0,8}(?:(?i:q|item|no\.?|query|clarification)[ \t]{0,3}\d{1,3}\b"
    r"|\(?\d{1,3}(?:\.\d{1,3})?(?:[.)](?:[ \t]|$)|[ \t]+[A-Z]|[ \t]*$))"
)


def _squash(text: str) -> str:
    return " ".join((text or "").split())


def is_labelled(page_text: str) -> bool:
    """An answer label and a request label stand on the page (once, as a table's heading, is enough)."""
    return bool(_ANSWER.search(page_text or "") and _REQUEST.search(page_text or ""))


def is_record(title: str | None, page_text: str) -> bool:
    """A clarification record's page: an answer label and a request label on the page, and the record's own title (or, with no
    title, a second answer label on the page: a table of answers)."""
    if not is_labelled(page_text):
        return False
    return bool(_RECORD_TITLE.search(title or "")) or len(_ANSWER.findall(page_text or "")) >= 2


def _locate(lines: list[str], text: str) -> tuple[int, int] | None:
    """(first line, last line) of `text` in `lines`, compared with layout whitespace squashed; None when it is not there."""
    want = _squash(text)
    if not want:
        return None
    flat, starts = "", []
    for line in lines:
        starts.append(len(flat))
        flat += _squash(line) + " "
    at = flat.find(want)
    if at < 0:
        return None
    end = at + len(want) - 1
    first = max(n for n, s in enumerate(starts) if s <= at)
    last = max(n for n, s in enumerate(starts) if s <= end)
    return first, last


def whole_entry(pages: list[tuple[int, str]], page_start: int, text: str, title: str | None = None) -> dict[str, Any] | None:
    """`{"text", "page_start", "page_end"}`: the passage widened to its whole clarification entry with COMPANY's answer, or None when
    the page is not a clarification record, the passage is not found on it, or no answer label comes within reach. `pages`: the
    document's (page, text) in order."""
    by_page = dict(pages)
    page_text = by_page.get(page_start)
    if page_text is None or not is_record(title, page_text):
        return None
    lines = page_text.splitlines()
    where = _locate(lines, text)
    if where is None:
        return None
    first, last = where
    start = next((n for n in range(first, max(-1, first - LINES_UP), -1) if _ENTRY_START.match(lines[n])), first)
    answered = False
    end_page = page_start
    out: list[str] = []
    ended = False
    for at in range(start, len(lines)):
        line = lines[at]
        if at > max(last, start) and _ENTRY_START.match(line):  # the next entry starts: this one ends (its answer never borrowed)
            ended = True
            break
        out.append(line)
        answered = answered or bool(_ANSWER.search(line))
    following = by_page.get(page_start + 1)
    if not ended and following is not None:  # the page ended inside the entry: it runs on to the next page
        for line in following.splitlines()[:LINES_ON]:
            if _ENTRY_START.match(line):
                break
            out.append(line)
            end_page = page_start + 1
            answered = answered or bool(_ANSWER.search(line))
    while out and not out[-1].strip():
        out.pop()
    widened = "\n".join(out)
    if not answered or len(widened) > MAX_ENTRY_CHARS or _squash(widened) == _squash(text):
        return None
    return {"text": widened, "page_start": page_start, "page_end": end_page}


def widened(conn, passage: dict[str, Any]) -> dict[str, Any]:
    """`passage` widened to its whole clarification entry (`whole_entry`) when it is one, else `passage` unchanged."""
    from .technical_queries import _page_text, _source_pages

    doc, start = passage.get("document_id"), passage.get("page_start")
    if not doc or start is None or passage.get("evidence_kind"):
        return passage
    rows = _source_pages(conn, doc, start, start + 1)
    pages = [(r["page_no"], _page_text(r)) for r in rows]
    if not pages:
        return passage
    row = conn.execute(
        "SELECT d.filename, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?",
        (doc,),
    ).fetchone()
    title = " ".join(str(x or "") for x in (row or ()))
    whole = whole_entry(pages, int(start), str(passage.get("text") or ""), title)
    if whole is None:
        return passage
    return {**passage, **whole, "whole_entry": True}
