"""THE ORIGINAL PAGE, NOT A SKETCH (W18 e). A request to SEE a drawing, a P&ID or a figure of a document is answered with the picture
of the document's own page, through the existing access-checked page-image route (`GET /api/documents/{id}/pages/{n}/image`), and
says which document and which page it is. The AI's own `diagram` block is never drawn for such a request: a sketch of a drawing is
not the drawing.

Nothing here is an engine and nothing leaves the machine, and there is no drawing classifier: it shows ONLY the pages the answer's own
verified claims cite (a quoted answer: the passages it quotes), among the documents the person may read (`allowed`, an intersection with
their grants) and that are ready, in citation order. A cited passage that spans several pages shows the page its quote is found on in the
stored page text when that is exactly one page; otherwise it keeps the passage's first page and says "from page N onward" - a page is
never guessed. A document outside the grants is never opened or named.
The way back: CHAT_ORIGINAL_PAGES_ENABLED=false (the answer is then written as before, sketch and all).
"""

from __future__ import annotations

import logging
import re

from .config import settings
from .number_pictures import readings

log = logging.getLogger(__name__)

MAX_PAGES = 6
#: Only words of SEEING ("give me", "send me", "get", "find", "where is" ask for a file or a place, not to see a picture), and no
#: "sheet(s)" or "layout(s)" ("the sheet 2 values", "the layout requirement", "the data sheet for P-101" are about content).
_SEE = r"(?:show|display|open|see|view|pull\s+up|bring\s+up|look\s+at|let\s+me\s+see|i\s+(?:want|need)\s+to\s+see)"
_THING = r"(?:drawings?|p\s?&\s?ids?|pids?|figures?|sketch(?:es)?|diagrams?|plot\s+plans?|schematics?)"
#: "show me the drawing in the contract", "let me see the P&ID of the cooling system", "where is the figure for the flush plan"
_ASKS = re.compile(rf"\b{_SEE}\b[^?.!]{{0,50}}?\b{_THING}\b", re.IGNORECASE)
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


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


#: A quote shorter than this many words never picks a page of a spanning passage.
MIN_QUOTE_WORDS = 4


def _quoted_page(conn, doc: str, start: int, end, quotes: list[str]) -> tuple[int, bool]:
    """(page, onward). A passage on one page is that page. A passage spanning pages shows the page where a claim's quote is found in the
    stored page text, only if it is on exactly one page of the span; otherwise the first page, with onward=True (never a guess)."""
    try:
        last = int(end) if end else start
    except (TypeError, ValueError):
        last = start
    if last <= start:
        return start, False
    texts = {int(r[0]): [_squash(t) for t in readings(str(r[1] or ""))] for r in conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? AND page_no BETWEEN ? AND ?", (doc, start, last))}
    for q in quotes:
        needle = _squash(q)
        if len(needle.split()) < MIN_QUOTE_WORDS:
            continue  # a short quote can sit on several pages by chance: it never picks a page
        found = [pg for pg, t in texts.items() if needle and any(needle in one for one in t)]
        if len(found) == 1:
            return found[0], False
    return start, True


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
    quotes: dict[int, list[str]] = {}
    for c in result.get("claims") or []:
        if isinstance(c, dict) and isinstance(c.get("n"), int) and isinstance(c.get("quote"), str) and c["quote"].strip():
            quotes.setdefault(c["n"], []).append(c["quote"])
    out: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for n in numbers:
        if not 1 <= n <= len(used):
            continue
        p = used[n - 1]
        doc, page = str(p.get("document_id") or ""), p.get("page_start")
        if not doc or doc not in allowed or not page:
            continue
        if conn.execute("SELECT 1 FROM documents WHERE id = ? AND status = 'ready'", (doc,)).fetchone() is None:
            continue  # a document still being read, or one that failed, is never shown
        page, onward = _quoted_page(conn, doc, int(page), p.get("page_end"), quotes.get(n, []))
        if (doc, page) in seen:
            continue
        seen.add((doc, page))
        name = conn.execute("SELECT filename FROM documents WHERE id = ?", (doc,)).fetchone()
        out.append({"document_id": doc, "page": page, "name": str(name[0]) if name else doc, "why": "page cited by the answer", "onward": onward})
    return out


def notice(pages: list[dict]) -> str:
    """Which document and page, in code's words (it says the answer cited them, not what they show)."""
    def at(p: dict) -> str:
        return f"{p['name']}, page {p['page']}" + (" onward" if p.get("onward") else "")

    if len(pages) == 1:
        return f"Showing the original page the answer cites: {at(pages[0])}."
    where = "; ".join(at(p) for p in pages)
    return f"Showing the original pages the answer cites: {where}."


NO_PAGE_CITED = "No drawing page was cited; ask about a specific document or page."
