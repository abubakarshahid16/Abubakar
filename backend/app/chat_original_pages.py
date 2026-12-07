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

from . import document_parts
from .config import settings

log = logging.getLogger(__name__)

MAX_PAGES = 3
#: A document class (`document_classification.doc_class`) that is a drawing by itself.
_DRAWING_CLASSES = ("P&ID", "SLD", "DRAWING", "PFD", "LAYOUT", "GA", "ISOMETRIC")
#: Only words of SEEING ("give me", "send me", "get", "find", "where is" ask for a file or a place, not to see a picture), and no
#: "sheet(s)" or "layout(s)" ("the sheet 2 values", "the layout requirement", "the data sheet for P-101" are about content).
_SEE = r"(?:show|display|open|see|view|pull\s+up|bring\s+up|look\s+at|let\s+me\s+see|i\s+(?:want|need)\s+to\s+see)"
_THING = r"(?:drawings?|p\s?&\s?ids?|pids?|figures?|sketch(?:es)?|diagrams?|plot\s+plans?|schematics?)"
#: "show me the drawing in the contract", "let me see the P&ID of the cooling system", "where is the figure for the flush plan"
_ASKS = re.compile(rf"\b{_SEE}\b[^?.!]{{0,50}}?\b{_THING}\b", re.IGNORECASE)
_THING_ONLY = re.compile(rf"\b{_THING}\b", re.IGNORECASE)
_STOP = frozenset("show display open see view pull up bring give send get where is find look at let me i want need to the a an of from in for "
                  "please contract document documents drawing drawings p&id pid figure figures sketch diagram layout sheet".split())
SKETCH_LEFT_OUT = "(A sketch was not drawn: the original page of the drawing is shown below.)"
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


def _drawing_page(conn, doc_class: str | None, doc_id: str, page: int, text: str, parts: dict) -> str | None:
    """Why this page is a drawing page (a short phrase), or None. ONLY (1) a stored picture reading that says it is a drawing or
    diagram, or (2) a picture-only / low-text page of a document classed as a drawing. A page whose TEXT merely mentions or is headed
    by drawings is never one (a procedure page that talks about P&IDs, a table of contents, a cover page)."""
    reading = parts.get((doc_id, page))
    if reading is not None and _SAYS_DRAWING.search(str(reading.get("text") or "")):
        return "a picture reading says it is a drawing"
    if (doc_class and any(c in doc_class.upper() for c in _DRAWING_CLASSES) and len((text or "").strip()) < LOW_TEXT_CHARS
            and not _FRONT_MATTER.search(text or "")):
        return "a picture-only page of a drawing document"
    return None


def is_drawing_page(conn, doc_id: str, page: int) -> bool:
    """The same decision for one stored page (the document must be ready)."""
    if not page or conn.execute("SELECT 1 FROM documents WHERE id = ? AND status = 'ready'", (doc_id,)).fetchone() is None:
        return False
    parts = {(doc_id, int(x["page_no"])): x for x in document_parts.of(conn, doc_id)
             if x.get("kind") == "page_picture" and x.get("state") == document_parts.READ and x.get("page_no")}
    row = conn.execute("SELECT doc_class FROM document_classification WHERE document_id = ?", (doc_id,)).fetchone()
    text = conn.execute("SELECT text FROM pages WHERE document_id = ? AND page_no = ?", (doc_id, int(page))).fetchone()
    return _drawing_page(conn, row[0] if row else None, doc_id, int(page), str(text[0] or "") if text else "", parts) is not None


def _name(conn, doc_id: str) -> str:
    row = conn.execute("SELECT filename FROM documents WHERE id = ?", (doc_id,)).fetchone()
    return str(row[0]) if row else doc_id


def find(conn, question: str, *, allowed: frozenset[str], passages: list[dict] | None = None, wants_contract: bool = False) -> list[dict]:
    """At most `MAX_PAGES` {document_id, page, name, why} drawing pages among the documents the person may read, best first: pages the
    answer itself used, then the library's search hits for the question. Only documents in `allowed`; none is named otherwise."""
    from . import search as search_mod

    candidates: list[tuple[str, int]] = []
    cited_pages: set[tuple[str, int]] = set()
    for p in passages or []:
        if isinstance(p, dict) and str(p.get("document_id") or "") in allowed and p.get("page_start"):  # only what the person may read
            candidates.append((str(p["document_id"]), int(p["page_start"])))
            cited_pages.add((str(p["document_id"]), int(p["page_start"])))
    topic = " ".join(w for w in re.findall(r"[\w&./-]+", question or "") if w.lower() not in _STOP)
    try:
        hits = search_mod.search(f"{topic} drawing".strip(), limit=20, allowed_document_ids=allowed).get("hits", [])
    except Exception as exc:  # noqa: BLE001 - a fault in the search is "no page found", never a chat error
        log.debug("chat_original_pages: search failed (%s)", type(exc).__name__)
        hits = []
    for h in hits:
        if str(h.get("document_id") or "") in allowed and h.get("page_start"):
            candidates.append((str(h["document_id"]), int(h["page_start"])))
    out: list[dict] = []
    seen: set[tuple[str, int]] = set()
    parts_by_doc: dict[str, dict] = {}
    classes: dict[str, tuple[str | None, str | None]] = {}
    for doc, page in candidates:
        if (doc, page) in seen:
            continue
        seen.add((doc, page))
        if doc not in parts_by_doc:
            parts_by_doc[doc] = {(doc, int(x["page_no"])): x for x in document_parts.of(conn, doc)
                                 if x.get("kind") == "page_picture" and x.get("state") == document_parts.READ and x.get("page_no")}
            row = conn.execute("SELECT doc_class, document_role FROM document_classification WHERE document_id = ?", (doc,)).fetchone()
            classes[doc] = (row[0], row[1]) if row else (None, None)
        ready = conn.execute("SELECT 1 FROM documents WHERE id = ? AND status = 'ready'", (doc,)).fetchone()
        if ready is None:  # a page of a document still being read, or one that failed, is never shown as "the drawing"
            continue
        row = conn.execute("SELECT text FROM pages WHERE document_id = ? AND page_no = ?", (doc, page)).fetchone()
        why = _drawing_page(conn, classes[doc][0], doc, page, str(row[0] or "") if row else "", parts_by_doc[doc])
        if why:
            contract = (classes[doc][1] or "") == "CONTRACT_DOCUMENT"
            out.append({"document_id": doc, "page": page, "name": _name(conn, doc), "why": why,
                        "_rank": (0 if (doc, page) in cited_pages else 1, 0 if (doc, page) in parts_by_doc[doc] else 1,
                                  0 if (contract or not wants_contract) else 1)})  # the pages the answer cites first, picture readings first
    out.sort(key=lambda x: x["_rank"])
    return [{k: v for k, v in x.items() if k != "_rank"} for x in out[:MAX_PAGES]]


def wants_contract(question: str) -> bool:
    return bool(re.search(r"\bcontract\b", question or "", re.IGNORECASE))


def notice(pages: list[dict]) -> str:
    """Which document and page, in code's words."""
    if len(pages) == 1:
        return f"Showing the original page, not a sketch: {pages[0]['name']}, page {pages[0]['page']}."
    where = "; ".join(f"{p['name']}, page {p['page']}" for p in pages)
    return f"Showing the original pages, not sketches: {where}."


NOT_FOUND = ("No drawing page was found among the documents you may read, so nothing is shown. Name the document or the drawing "
             "number and ask again.")
