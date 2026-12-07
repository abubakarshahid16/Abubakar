"""THE ORIGINAL PAGE, NOT A SKETCH (W18 e). A request to SEE a drawing, a P&ID or a figure of a document is answered with the picture
of the document's own page, through the existing access-checked page-image route (`GET /api/documents/{id}/pages/{n}/image`), and
says which document and which page it is. The AI's own `diagram` block is never drawn for such a request: a sketch of a drawing is
not the drawing.

Nothing here is an engine and nothing leaves the machine: it only chooses pages among the documents the person may read
(`allowed`, an intersection with their grants), by what the library already stores - a stored picture reading of the page
(`document_parts`) that says the page is a drawing or diagram, or a picture-only page of a document classed as a drawing / P&ID; a page whose
TEXT only mentions or is headed by drawings never counts. The pages the answer itself cites come first. It reads page text only to decide that. A document outside the grants is never opened or named.
The way back: CHAT_ORIGINAL_PAGES_ENABLED=false (the answer is then written as before, sketch and all).
"""

from __future__ import annotations

import logging
import re

from .config import settings

log = logging.getLogger(__name__)

MAX_PAGES = 6
#: Only words of SEEING ("give me", "send me", "get", "find", "where is" ask for a file or a place, not to see a picture), and no
#: "sheet(s)" or "layout(s)" ("the sheet 2 values", "the layout requirement", "the data sheet for P-101" are about content).
_SEE = r"(?:show|display|open|see|view|pull\s+up|bring\s+up|look\s+at|let\s+me\s+see|i\s+(?:want|need)\s+to\s+see)"
_THING = r"(?:drawings?|p\s?&\s?ids?|pids?|figures?|sketch(?:es)?|diagrams?|plot\s+plans?|schematics?)"
#: "show me the drawing in the contract", "let me see the P&ID of the cooling system", "where is the figure for the flush plan"
_ASKS = re.compile(rf"\b{_SEE}\b[^?.!]{{0,50}}?\b{_THING}\b", re.IGNORECASE)
_THING_ONLY = re.compile(rf"\b{_THING}\b", re.IGNORECASE)
SKETCH_LEFT_OUT = "(A sketch was not drawn: the pages this answer cites are shown below.)"
_DIAGRAM = re.compile(r"^ *``` *diagram *\n.*?^ *``` *$", re.DOTALL | re.MULTILINE | re.IGNORECASE)


def on() -> bool:
    return bool(getattr(settings, "chat_original_pages_enabled", True))


def sees(question: str) -> bool:
    """The question has a word of seeing in it ("show me the second one": the item it points at was a page picture)."""
    return bool(re.search(rf"\b{_SEE}\b", question or "", re.IGNORECASE))


def asks(question: str) -> bool:
    """The question asks to SEE a drawing, P&ID or figure (not to explain or compare one)."""
    return bool(_ASKS.search(question or ""))


def without_sketch(answer: str) -> tuple[str, int]:
    """The answer with every ```diagram block replaced by a plain line (the page is shown instead); how many were replaced."""
    from . import chat_visual_blocks

    text = chat_visual_blocks.normalise(answer or "")
    out, n = _DIAGRAM.subn(SKETCH_LEFT_OUT, text)
    return (out, n) if n else (answer, 0)


#: What a stored picture reading must say for the page to count as a drawing (the reading is the app's own words about the picture).
_SAYS_DRAWING = re.compile(r"\b(?:drawings?|diagrams?|p\s?&\s?ids?|pids?|schematics?|isometrics?|plot\s+plans?|flow\s+sheets?|single[- ]line)\b",
                           re.IGNORECASE)
#: A page of a drawing document with fewer characters than this is picture-only (a drawing sheet), not a page of prose.
LOW_TEXT_CHARS = 200
#: A short page of a drawing set that is the set's own front matter (cover, contents, index, list, revisions, transmittal) is not "the drawing".
_FRONT_MATTER = re.compile(r"\b(?:cover|contents|index|list\s+of|revision\s+(?:history|table)|transmittal|title\s+page|notes?\s+page)\b", re.IGNORECASE)


def cited_pages(result: dict, conn, *, allowed: frozenset[str]) -> list[dict]:
    """The pages the answer's VERIFIED claims cite, in citation order: {document_id, page, name, why}, at most `MAX_PAGES`, only documents
    the person may read and that are ready. A quoted answer (extract) cites the passages it quotes. Nothing else is ever a page here."""
    from . import chat_presentation

    used = chat_presentation.used_passages(result)
    numbers: list[int] = []
    if result.get("answer_type") == "extract":
        numbers = list(range(1, len(used) + 1))
    else:
        for c in result.get("claims") or []:
            if isinstance(c, dict) and isinstance(c.get("n"), int) and c["n"] not in numbers:
                numbers.append(c["n"])
    out: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for n in numbers:
        if not 1 <= n <= len(used):
            continue
        p = used[n - 1]
        doc, page = str(p.get("document_id") or ""), p.get("page_start")
        if not doc or doc not in allowed or not page or (doc, int(page)) in seen:
            continue
        if conn.execute("SELECT 1 FROM documents WHERE id = ? AND status = 'ready'", (doc,)).fetchone() is None:
            continue  # a document still being read, or one that failed, is never shown
        seen.add((doc, int(page)))
        name = conn.execute("SELECT filename FROM documents WHERE id = ?", (doc,)).fetchone()
        out.append({"document_id": doc, "page": int(page), "name": str(name[0]) if name else doc, "why": "page cited by the answer"})
    return out


def notice(pages: list[dict]) -> str:
    """Which document and page, in code's words (it says the answer cited them, not what they show)."""
    if len(pages) == 1:
        return f"Showing the original page the answer cites: {pages[0]['name']}, page {pages[0]['page']}."
    where = "; ".join(f"{p['name']}, page {p['page']}" for p in pages)
    return f"Showing the original pages the answer cites: {where}."


NO_PAGE_CITED = "No drawing page was cited; ask about a specific document or page."
