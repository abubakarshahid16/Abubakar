"""What a query is about, in one line, when its subject is only a number or a file name (owner, 22 Dec 2026: the screen must be easy to
read; about fifty rows of the live list all read as the same project code).

The words are the contractor's own: the first numbered request, else the sentence that asks. Only the polite opening ("The contractor
kindly requests COMPANY to") is taken off, and a long line is cut at a word with a visible mark. Pure code: no AI, nothing is stored. A
line built from an attachment is given only to a person who may read that attachment (rule 5), by `lines` and by the caller of `line`."""

from __future__ import annotations

import re
from typing import Any

#: The longest line shown.
MAX_CHARS = 120

_FILE_END = re.compile(r"\.(?:pdf|docx?|xlsx?|msg|eml|zip|txt|png|jpe?g|tiff?)\b", re.IGNORECASE)
#: A project's query number ("90000-ABC-XYZ-TQ-00012"), a short one ("TQ 12") or the bare type. A project prefix is a number and one or two
#: short all-capital parts joined by hyphens or underscores, nothing looser: "4500 psi relief valve TQ-00012" keeps its words.
_PROJECT = re.compile(r"(?<![A-Za-z0-9])\d{3,}(?:[-_][A-Z0-9]{2,5}){1,2}[-_](?=(?:TQ|CFC|IQ)(?![A-Za-z]))")
_QUERY_REF = re.compile(r"(?<![A-Za-z0-9])(?:TQ|CFC|IQ)(?:[-_ ][A-Z](?=[-_ ]*\d))?(?:[-_ ]*\d+)?(?![A-Za-z0-9])", re.IGNORECASE)
_MAIL = re.compile(r"^\s*(?:(?:fw|fwd|re)\s*:\s*)+", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]{3,}")
_ASKS = re.compile(r"\?|\b(?:requests?|asks?|clarify|clarification|confirm|confirmation|advise|approve|whether|provide)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.?!])\s+(?=[A-Z(])")
_POLITE = re.compile(
    r"^(?:(?:the\s+)?contractor\s+(?:hereby\s+|therefore\s+)?(?:kindly\s+)?(?:asks?|requests?)\s+(?:to\s+)?(?:the\s+)?company(?:'s|\u2019s)?\s+(?:to\s+)?"
    r"|(?:kindly|please),?\s+)(?:kindly\s+|please\s+)?",
    re.IGNORECASE,
)
_LABEL = re.compile(r"^about .{0,300}?, the contractor asks for the following:?\s*$|^the contractor asks for the following:?\s*$", re.IGNORECASE)


def only_a_number(subject: str | None) -> bool:
    """True when nothing readable is left of a subject once its query numbers and file endings are taken off."""
    left = _FILE_END.sub(" ", _MAIL.sub("", str(subject or "")))
    left = _QUERY_REF.sub(" ", _PROJECT.sub(" ", left)).replace("_", " ")
    return not _WORD.search(left)


def a_file_name(subject: str | None) -> bool:
    """True when a subject ends as a file's name does ("TQ-00012 - Pump seal_signed.pdf"): it names a file, not what the query is about."""
    return bool(re.search(_FILE_END.pattern + r"\W*$", str(subject or ""), re.IGNORECASE))


def of_question(question: str | None) -> str | None:
    """One line saying what a question asks, in its own words; None when it holds none."""
    from .technical_query_items import items_of

    text = "\n".join(ln for ln in str(question or "").splitlines() if not _LABEL.match(ln.strip()))
    items = items_of(text)
    text = re.sub(r"(?m)^[ \t]*\(?\d{1,2}[.):][ \t]+", "\n", text)  # one numbered request: its number goes, its paragraph stays
    if items:
        said = items[0]
    else:
        sentences = [s.strip() for p in re.split(r"\n\s*\n", text) for s in _SENTENCE.split(" ".join(p.split())) if s.strip()]
        said = next((s for s in sentences if _ASKS.search(s)), sentences[0] if sentences else "")
    said = _POLITE.sub("", " ".join(said.split())).strip(" -\u2013:;.")
    if not _WORD.search(said):
        return None
    if len(said) > MAX_CHARS:
        said = said[:MAX_CHARS].rsplit(" ", 1)[0].rstrip(" ,;:-") + " \u2026"
    return said[0].upper() + said[1:]


def line(item: dict[str, Any]) -> str | None:
    """The line for one query the caller has already been cleared for; None when its own subject says what it is about."""
    title = str(item.get("title_short") or "").strip()  # often the file name itself ("TQ-00012 - 90000-ABC-TQ-00012.pdf")
    if (title and not only_a_number(title)) or not only_a_number(item.get("subject")):
        return None
    # the engineer's own wording first, in the order the evidence search uses
    return of_question(item.get("confirmed_question") or item.get("edited_question") or item.get("proposed_question") or item.get("extracted_question"))


def lines(rows: list[dict[str, Any]], readable: frozenset[str] | None) -> dict[str, str]:
    """{query id: its line} for a list. `readable` is None for a person who may read everything; else a query with an attachment outside
    it gets no line, because its question may have been read from that attachment."""
    wanted = {row["id"]: said for row in rows if (said := line(row))}
    if not wanted or readable is None:
        return wanted
    from .db import connect

    with connect() as conn:
        held = conn.execute(
            "SELECT m.query_id AS query_id, a.document_id AS document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id "
            "WHERE a.document_id IS NOT NULL"
        ).fetchall()
    closed = {r["query_id"] for r in held if r["document_id"] not in readable}
    return {key: said for key, said in wanted.items() if key not in closed}
