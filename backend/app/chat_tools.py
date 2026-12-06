"""Claude-first chat (2026-09-27): the tools Claude may call.

Claude is the conversation brain; these are its hands. Every tool here is
CALLER-PERMISSION-SCOPED FIRST, before anything else runs - a tool never
returns a document the caller may not read, the same "not found" a direct
request for it would get (CLAUDE.md rule 5: intersection, never union).

Nothing here talks to the network except `web_search`, and that one never
sends anything either: calling it only opens the SAME consent turn
`chat_web.consent` already builds for the router path (`chat_web.py`,
`chat_claude_first.py`'s docstring explains why a tool call cannot bypass
consent). `look_at_page` renders a page image locally and hands it back as
part of the tool result; nothing about calling it costs money by itself,
only the Claude turn that reads the image does, exactly like any other
Claude call, and it is charged the same way.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from . import applicability, datasheets, document_names, standards, stored_paths
from . import search as search_mod
from .db import connect
from .pdf_guard import open_pdf

log = logging.getLogger(__name__)

#: Anthropic tool-use definitions. `web_search` and `look_at_page` are added
#: by the caller only when that lane is actually usable this turn
#: (`chat_claude_first.available_tools`).
SEARCH_DOCUMENTS = {
    "name": "search_documents",
    "description": (
        "Search the user's own documents for passages relevant to a query. "
        "Use this for any question about what a document, standard or "
        "submittal says. Returns numbered passages with page numbers; quote "
        "them exactly when you cite one."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What to search for."},
            "document_ids": {
                "type": "array", "items": {"type": "string"},
                "description": "Optional: restrict the search to these document ids.",
            },
        },
        "required": ["query"],
    },
}

READ_DOCUMENT = {
    "name": "read_document",
    "description": (
        "Read a document's title, revision and headings, plus the text of "
        "specific pages (or, with no pages given, the first few pages and "
        "every heading) - for questions like 'tell me about this document' "
        "or 'what does this cover'."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "document_id": {"type": "string"},
            "pages": {"type": "array", "items": {"type": "integer"},
                     "description": "Optional: specific page numbers, 1-based."},
        },
        "required": ["document_id"],
    },
}

GET_DATASHEET_FIELDS = {
    "name": "get_datasheet_fields",
    "description": (
        "The extracted submittal facts (field, value, unit, page) already "
        "read from a contractor datasheet, with page numbers - use this "
        "before re-reading pages by hand."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"document_id": {"type": "string"}},
        "required": ["document_id"],
    },
}

LIST_CITED_STANDARDS = {
    "name": "list_cited_standards",
    "description": (
        "The standards a submittal cites, and for each: whether it is held "
        "in this library (and can be quoted) or missing (cited but not "
        "available here)."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"document_id": {"type": "string"}},
        "required": ["document_id"],
    },
}

WEB_SEARCH = {
    "name": "web_search",
    "description": (
        "Search the public web for background information NOT in the "
        "user's documents (e.g. whether a standard has a newer edition). "
        "Calling this ALWAYS asks the user to approve the exact phrase "
        "first; it never sends anything itself. Only call it when the user "
        "turned the Web switch on and asked something the documents cannot "
        "answer."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    },
}

LOOK_AT_PAGE = {
    "name": "look_at_page",
    "description": (
        "See the rendered IMAGE of one page - use this for a drawing, a "
        "stamp, a table whose layout matters, or anything read_document's "
        "text did not capture cleanly. Expensive: use it only when the text "
        "is not enough, and only for pages you specifically need."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "document_id": {"type": "string"},
            "page": {"type": "integer"},
        },
        "required": ["document_id", "page"],
    },
}

#: Every source the toolset can offer, before any per-turn filtering.
ALL_TOOLS = (SEARCH_DOCUMENTS, READ_DOCUMENT, GET_DATASHEET_FIELDS, LIST_CITED_STANDARDS)


class ConsentRequired(Exception):
    """`web_search` was called: stop the loop and ask the user first."""

    def __init__(self, query: str) -> None:
        super().__init__(query)
        self.query = query


@dataclass
class ToolRun:
    """One call, what it returned, and the numbered sources it added -
    exactly what "How I got this" shows, in plain words, never raw JSON."""

    name: str
    input: dict
    label: str
    ok: bool
    sources_added: list[dict] = field(default_factory=list)
    #: CONTEXT, NEVER A SOURCE (owner's decision, 2 Dec 2026): the readings of pictures, each under its AI mark, handed to the model
    #: to read and never numbered, cited or quoted as a claim; `context_documents` are the documents they come from (declared).
    context: list[str] = field(default_factory=list)
    context_documents: list[str] = field(default_factory=list)
    note: str = ""
    #: A sentence the model must ALWAYS read with this result, whatever it found (rule 4: "N drawing(s) not read for tags yet"
    #: beside tag places, so a tag absent from them is never taken as absent). Second review of #2058.
    caveat: str = ""


def _readable(document_id: str, *, allowed_document_ids: frozenset[str]) -> dict | None:
    """The document row, or None - a document outside the caller's grants is
    indistinguishable from one that does not exist."""
    if document_id not in allowed_document_ids:
        return None
    row = connect().execute(
        "SELECT d.*, c.title, c.revision, c.document_number, c.doc_class, c.document_role "
        "FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id "
        "WHERE d.id = ?", (document_id,)).fetchone()
    return dict(row) if row else None


def _display_name(doc: dict) -> str:
    """The document's title if it has one, else its filename stem - never
    the raw filename with its extension in front of an engineer."""
    title = (doc.get("title") or "").strip()
    if title:
        return title
    stem = (doc.get("filename") or doc["id"]).rsplit(".", 1)[0]
    return stem


def _id_list(value) -> list[str] | None:
    """A model-supplied list of document ids, or None when it is not one.
    Checked, never trusted: `[["x"]]` used to reach `frozenset()` and raise
    out of the chat (audit 2026-09-30)."""
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return value
    return None


def _page_list(value) -> list[int] | None:
    """A model-supplied list of 1-based page numbers, or None when it is not one."""
    if (isinstance(value, list)
            and all(isinstance(v, int) and not isinstance(v, bool) and v >= 1 for v in value)):
        return value
    return None


#: Several picked papers: passages per paper, and in all (one turn's prompt stays bounded).
PER_PAPER, MAX_PASSAGES = 3, 40


def run_search_documents(input: dict, *, allowed_document_ids: frozenset[str]) -> ToolRun:
    query = str(input.get("query") or "").strip()
    raw_picked = input.get("document_ids")
    if raw_picked not in (None, []) and _id_list(raw_picked) is None:
        return ToolRun("search_documents", input, "Searched your documents", False,
                       note="invalid input: document_ids must be a list of document id strings")
    picked = raw_picked or None
    scope = (allowed_document_ids & frozenset(picked)) if picked else allowed_document_ids
    if not query:
        return ToolRun("search_documents", input, "Searched your documents", False,
                       note="no query given")
    if picked and len(scope) > 1:
        # several picked papers: each is searched on its own, so one paper never crowds the others out of six passages
        # (planner 25 Nov 2026 23:35, note A: ten attached papers, six passages for all of them)
        hits = [h for doc in sorted(scope)
                for h in (search_mod.search(query, limit=PER_PAPER, allowed_document_ids=frozenset({doc}))
                          .get("hits") or [])[:PER_PAPER]][:MAX_PASSAGES]
    else:
        hits = search_mod.search(query, limit=6, allowed_document_ids=scope).get("hits") or []
    sources = [{
        "chunk_id": h["chunk_id"], "document_id": h["document_id"], "filename": h["filename"],
        "page_start": h["page_start"], "page_end": h["page_end"], "section": h.get("section"),
        "text": h["text"], "score": h.get("score") or 0.0,
    } for h in hits]
    readings = picture_readings(scope, query=query)
    tags = drawing_tag_sources(query, scope)
    unread = drawing_tags_unread(query, scope) or ""
    notes = [f"{len(readings)} passage(s) read from pictures, each an AI's reading to be checked" if readings else "",
             f"{len(tags)} place(s) where a tag of the query stands, read from the text layer by code" if tags else "", unread]
    return ToolRun("search_documents", input, "Searched your documents", True, sources + tags + readings,
                   note="; ".join(n for n in notes if n),
                   context_documents=sorted({r["document_id"] for r in readings}), caveat=unread)


#: The most picture readings one search hands back (package 009: chat reads what was read from a paper's pictures).
MAX_READINGS = 3


#: The most characters of one reading a numbered source holds (a long reading is cut at a line and is several sources).
READING_PIECE = 1400
#: The most pieces of readings one search or read hands back.
MAX_PIECES_SEARCH, MAX_PIECES_READ = 6, 14
#: What a person reads beside a reading used as a source (the part store's own words for a code reading otherwise).
AI_READING_WORDS = "AI reading of the picture, to be checked"


def _pieces(text: str, size: int = READING_PIECE) -> list[str]:
    """A reading cut at line ends into pieces of at most `size` characters (a longer line is cut hard)."""
    out: list[str] = []
    current = ""
    for line in str(text or "").splitlines() or [""]:
        while len(line) > size:
            if current:
                out.append(current)
                current = ""
            out.append(line[:size])
            line = line[size:]
        if current and len(current) + len(line) + 1 > size:
            out.append(current)
            current = ""
        current = f"{current}\n{line}" if current else line
    if current.strip():
        out.append(current)
    return [p for p in out if p.strip()]


def _reading_sources(hit: dict, words: list[str] | None = None) -> list[dict]:
    """One stored reading (`part_search.as_hit`, whole) as numbered SOURCES for the model, a piece each, scored by the question's
    words when given. An AI's reading carries `ai_reading` (the evidence class "AI reading": it never states a requirement) and says
    what it is in its section; a quote from it is checked against the reading's OWN text (`answer.verify_claims`), never the page's
    text layer. A reading code made from the file itself (an equation, a note) says so instead."""
    from . import part_search

    ai = hit.get("origin") == part_search.AI_INTERPRETATION
    page = hit.get("page_no")
    out = []
    for i, piece in enumerate(_pieces(hit["text"])):
        low = piece.lower()
        score = sum(1.0 for w in (words or []) if w in low)
        out.append({
            "chunk_id": f"reading:{hit['document_id']}:{hit['kind']}-{hit['part_no']}:{i}", "document_id": hit["document_id"],
            "filename": _filename(hit["document_id"]), "page_start": page, "page_end": page,
            "section": AI_READING_WORDS if ai else "read from the file by code",
            # each piece opens with the store's own label (a sheet read in part says how many parts were not read)
            "text": f"{hit['label']}\\n{piece}", "score": score,
            "ai_reading": ai, "reading_origin": hit.get("origin"), "reading_label": hit["label"],
        })  # fmt: skip
    return out


MAX_TAG_PLACES = 6


def drawing_tag_sources(query: str, allowed_document_ids: frozenset[str]) -> list[dict]:
    """Where the tags a query names stand, among the tags already read from the caller's documents (`drawing_tags`; nothing is read
    here): each place a source saying the tag, its kind as a guess and where it was found, read from the document's own text layer by
    code (never an AI reading); its box is drawn on the page (`highlight.for_tag`). A query word counts only when it is ITSELF a tag
    by the drawing reader's rules (never a standard, material or rating code). Never stops the search: a fault gives nothing."""
    from . import drawing_tags, highlight

    if not drawing_tags.enabled():
        return []
    out: list[dict] = []
    try:
        conn = connect()
        words = [w.strip(drawing_tags._TRIM).upper() for w in (query or "").split()]
        for word in dict.fromkeys(w for w in words if drawing_tags.kind_of(w)):
            for hit in drawing_tags.find(conn, word, allowed_document_ids, limit=MAX_TAG_PLACES)["hits"]:
                text = f"{hit['tag']} ({drawing_tags.kind_words(hit['kind'])}) {drawing_tags.where_words(hit)}"
                out.append({"chunk_id": f"{highlight.TAG_CHUNK}{hit['page_no']}:{hit['tag']}", "document_id": hit["document_id"],
                            "filename": _filename(hit["document_id"]), "page_start": hit["page_no"], "page_end": hit["page_no"],
                            "section": "tag on the drawing" if hit.get("drawing") else f"tag on page {hit['page_no']}", "text": text, "score": 1.0, "highlight": [0, len(hit["tag"])]})  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - the tags are an extra; the search's own answer stands
        log.info("chat tools: drawing tags not searched (%s)", type(exc).__name__)
        return []
    return out[:MAX_TAG_PLACES]


def drawing_tags_unread(query: str, allowed_document_ids: frozenset[str]) -> str | None:
    """When the query names a tag: the sentence saying how many of the caller's drawings were not (wholly) read for tags yet, so a tag
    not found among the places is never taken as absent (rule 4); None when none is unread or no tag is named. A fault says so."""
    from . import drawing_tags

    if not drawing_tags.enabled() or not drawing_tags.names_a_tag(query):
        return None
    try:
        return drawing_tags.unread_words(drawing_tags.not_read_yet(connect(), frozenset(allowed_document_ids)))
    except Exception as exc:  # noqa: BLE001 - never stops the search; it is said instead of silence
        log.info("chat tools: drawings not read for tags not counted (%s)", type(exc).__name__)
        return "the drawings not read for tags yet could not be counted: a tag not found here may still stand on them"


def _filename(document_id: str) -> str:
    row = connect().execute(f"SELECT {document_names.shown_sql('')} AS filename FROM documents WHERE id = ?", (document_id,)).fetchone()
    return str(row["filename"]) if row else ""


def picture_readings(allowed_document_ids: frozenset[str], *, query: str | None = None, document_id: str | None = None,
                     pages: set[int] | None = None) -> list[dict]:  # fmt: skip
    """What was read from the pictures, equations and notes of the caller's documents (`document_parts`), as labelled sources: by
    words for a search, or one document's readings (of `pages` when given) for a read. Only documents the caller may read; only
    readings of the document's current file. Never stops a tool: a store it cannot read gives nothing."""
    from . import document_parts as DP
    from . import part_search

    words = part_search.terms(query or "")
    try:
        conn = connect()
        if document_id is not None:
            hits = part_search.readings_of(conn, document_id, allowed_document_ids, full=True)
            if pages is not None:
                hits = [h for h in hits if h.get("page_no") in pages]
        else:
            hits = part_search.search(conn, query or "", allowed_document_ids, limit=MAX_READINGS,
                                      exclude_kinds=DP.TABLE_KINDS, full=True)
    except Exception as exc:  # noqa: BLE001 - the readings are an extra; the tool's own answer stands
        log.info("chat tools: picture readings not read (%s)", type(exc).__name__)
        return []
    # a reading whose page was not found is left out: every chat source names its page
    pieces = [s for h in hits if h.get("page_no") is not None for s in _reading_sources(h, words)]
    if document_id is not None:
        return pieces[:MAX_PIECES_READ]
    # a search: the pieces that hold the question's words, best first (a long reading's title block, not only its start)
    best = sorted((p for p in pieces if p["score"] > 0), key=lambda p: -p["score"])[:MAX_PIECES_SEARCH]
    return sorted(best, key=lambda p: (p["document_id"], p["page_start"] or 0, p["chunk_id"]))


def run_read_document(input: dict, *, allowed_document_ids: frozenset[str]) -> ToolRun:
    document_id = str(input.get("document_id") or "")
    doc = _readable(document_id, allowed_document_ids=allowed_document_ids)
    if doc is None:
        return ToolRun("read_document", input, "Read the document", False, note="not found")
    raw_pages = input.get("pages")
    if raw_pages not in (None, []) and _page_list(raw_pages) is None:
        return ToolRun("read_document", input, "Read the document", False,
                       note="invalid input: pages must be a list of page numbers (1-based integers)")
    pages = raw_pages or None
    rows = connect().execute(
        "SELECT id, ordinal, page_start, page_end, section, text FROM chunks "
        "WHERE document_id = ? AND retrievable = 1 ORDER BY ordinal", (document_id,)).fetchall()
    headings = []
    seen = set()
    for r in rows:
        if r["section"] and r["section"] not in seen:
            seen.add(r["section"])
            headings.append(r["section"])
    if pages:
        wanted = {int(p) for p in pages}
        chosen = [r for r in rows if any(
            r["page_start"] <= p <= (r["page_end"] or r["page_start"]) for p in wanted)]
        label = f"Read pages {sorted(wanted)} of {doc['page_count'] or '?'}"
    else:
        chosen = rows[:8]
        label = f"Read the whole document · {doc['page_count'] or len(rows)} pages" \
            if len(rows) <= 8 else f"Read the first pages · {doc['page_count']} pages"
    sources = [{
        "chunk_id": r["id"], "document_id": document_id, "filename": doc["filename"],
        "page_start": r["page_start"], "page_end": r["page_end"], "section": r["section"],
        "text": r["text"], "score": 1.0,
    } for r in chosen]
    note = (f"title={_display_name(doc)!r} revision={doc.get('revision')!r} "
           f"headings={headings[:20]!r}")
    # what was read from the pictures on these pages (all of them for a whole-document read), labelled with the AI mark (aim_review_gate.AI_MARK)
    if pages:
        shown = {int(p) for p in pages}
    elif len(rows) > 8:
        shown = {p for r in chosen for p in range(r["page_start"], (r["page_end"] or r["page_start"]) + 1)}
    else:
        shown = None  # the whole document was read: all of its readings
    readings = picture_readings(allowed_document_ids, document_id=document_id, pages=shown)
    if readings:
        note += f" picture_readings={len(readings)} (sources: an AI's reading of the pictures, to be checked)"
    return ToolRun("read_document", input, label, True, sources + readings, note=note,
                   context_documents=sorted({r["document_id"] for r in readings}))


def run_get_datasheet_fields(input: dict, *, allowed_document_ids: frozenset[str]) -> ToolRun:
    document_id = str(input.get("document_id") or "")
    doc = _readable(document_id, allowed_document_ids=allowed_document_ids)
    if doc is None:
        return ToolRun("get_datasheet_fields", input, "Read the extracted fields", False,
                       note="not found")
    facts = datasheets.list_facts(document_id, allowed_document_ids=allowed_document_ids)
    sources = [{
        "chunk_id": f.get("chunk_id") or f"fact_{f['id']}",
        "document_id": document_id, "filename": doc["filename"],
        "page_start": f["page"], "page_end": f["page"], "section": f.get("field_label"),
        "score": 1.0,
        "text": f"{f.get('field_label') or f.get('field_name')}: "
                f"{f.get('raw_value') or f.get('field_value') or '(blank)'} "
                f"{f.get('raw_unit') or f.get('unit') or ''}".strip(),
    } for f in facts if not f.get("is_blank") and f.get("page") is not None]
    return ToolRun("get_datasheet_fields", input, "Read the extracted fields", True, sources,
                  note=f"{len(sources)} of {len(facts)} fields have a value")


def run_list_cited_standards(input: dict, *, allowed_document_ids: frozenset[str]) -> ToolRun:
    document_id = str(input.get("document_id") or "")
    doc = _readable(document_id, allowed_document_ids=allowed_document_ids)
    if doc is None:
        return ToolRun("list_cited_standards", input, "Checked cited standards", False,
                       note="not found")
    rows = connect().execute(
        "SELECT text FROM chunks WHERE document_id = ? AND retrievable = 1", (document_id,)
    ).fetchall()
    text = " ".join((r["text"] or "") for r in rows)
    cited = datasheets.referenced_standards(text)
    library = standards.list_standards(allowed_document_ids=allowed_document_ids,
                                       include_superseded=True)
    held, missing = [], []
    for identifier in cited:
        # ONE lookup (#452). This used to read `_match_referenced(...)` - a
        # dict keyed by DOCUMENT ID - with an identifier key, which never
        # matched, so every cited standard was listed "cited but not held".
        entry = applicability.find_standard(library, identifier)
        if entry:
            held.append({"identifier": identifier, "held": True,
                        "standard_document_id": entry.get("id"), "filename": entry.get("filename")})
        else:
            missing.append({"identifier": identifier, "held": False})
    # #702: a standard numbered outside the built-in families is found by the
    # library's own identifiers; a title or file-name match is only "possible".
    seen = {h["standard_document_id"] for h in held}
    possible = []
    for std_id, hit in applicability.library_citations(library, text).items():
        if std_id in seen:
            continue
        entry = next((e for e in library if e.get("id") == std_id), {})
        if hit["method"] == applicability.METHOD_REFERENCED:
            held.append({"identifier": hit["identifier"], "held": True,
                         "standard_document_id": std_id, "filename": entry.get("filename")})
        else:
            possible.append({"identifier": hit["identifier"] or entry.get("title"),
                             "filename": entry.get("filename")})
    lines = [f"{h['identifier']}: held ({h['filename']})" for h in held]
    lines += [f"{p['identifier']}: possible match, engineer to confirm ({p['filename']})"
              for p in possible]
    lines += [f"{m['identifier']}: cited but not held in this library" for m in missing]
    return ToolRun("list_cited_standards", input, "Checked cited standards", True,
                   _cited_standard_sources(doc, document_id, cited, held,
                                           allowed_document_ids=allowed_document_ids),
                   note="\n".join(lines) or "no standards cited")


def _cited_standard_sources(doc: dict, document_id: str, cited: list[str], held: list[dict], *,
                            allowed_document_ids: frozenset[str]) -> list[dict]:
    """#454 (audit B04): the passages a "which standards does it cite" answer
    rests on, with their DOCUMENT IDS. Before, this tool returned only text, so
    an answer from it alone lost every citation and read as general knowledge.

    For each citation, the submittal's own printed line and its page
    (`applicability.citation_evidence`, read under the caller's grants); for
    each HELD standard, that standard's first readable passage. A citation
    whose page cannot be found gets no source - never a guessed page."""
    sources: list[dict] = []
    for i, identifier in enumerate(cited):
        page, quote = applicability.citation_evidence(document_id, identifier, allowed_document_ids)
        if page is None or not quote:
            continue
        sources.append({"chunk_id": f"cite_{document_id}_{i}", "document_id": document_id,
                        "filename": doc["filename"], "page_start": page, "page_end": page,
                        "section": f"cites {identifier}", "text": quote, "score": 1.0})
    for h in held:
        std_id = h.get("standard_document_id")
        std = _readable(std_id or "", allowed_document_ids=allowed_document_ids)
        if std is None:
            continue
        row = connect().execute(
            "SELECT id, page_start, page_end, section, text FROM chunks WHERE document_id = ?"
            " AND retrievable = 1 ORDER BY ordinal LIMIT 1", (std_id,)).fetchone()
        if row is None:
            continue
        sources.append({"chunk_id": row["id"], "document_id": std_id, "filename": std["filename"],
                        "page_start": row["page_start"], "page_end": row["page_end"],
                        "section": row["section"], "text": row["text"], "score": 1.0})
    return sources


def run_look_at_page(input: dict, *, allowed_document_ids: frozenset[str],
                     pages_used: list) -> tuple[ToolRun, object | None]:
    """Returns (ToolRun, PageImage|None). The image rides back to the caller
    so it can be embedded in the tool_result Claude actually sees; the
    ToolRun's `sources_added` carries the SAME entry text-only, for
    "How I got this" and for `verify_claims` (an image-only citation is kept
    unverified there, then labelled by
    `chat_claude_first._relabel_image_only_citations`)."""
    from . import vision_reader
    from .config import settings

    document_id = str(input.get("document_id") or "")
    page_no = input.get("page")
    doc = _readable(document_id, allowed_document_ids=allowed_document_ids)
    if doc is None or not isinstance(page_no, int) or page_no < 1:
        return ToolRun("look_at_page", input, "Looked at a page", False, note="not found"), None
    if len(pages_used) >= settings.chat_vision_max_pages_per_answer:
        return ToolRun("look_at_page", input, "Looked at a page", False,
                       note=f"page limit reached ({settings.chat_vision_max_pages_per_answer} "
                            "per answer)"), None
    try:
        with open_pdf(stored_paths.local(doc["stored_path"])) as pdf:
            if not (1 <= page_no <= pdf.page_count):
                return ToolRun("look_at_page", input, "Looked at a page", False,
                               note="page out of range"), None
            image = vision_reader.render(pdf[page_no - 1])
    except Exception as exc:  # noqa: BLE001 - a page that cannot render is reported, not raised
        log.info("chat_tools: look_at_page render failed (%s)", type(exc).__name__)
        return ToolRun("look_at_page", input, "Looked at a page", False,
                       note=f"could not render this page: {type(exc).__name__}"), None
    pages_used.append((document_id, page_no))
    text_rows = connect().execute(
        "SELECT text FROM chunks WHERE document_id = ? AND retrievable = 1 "
        "AND page_start <= ? AND page_end >= ? ORDER BY ordinal",
        (document_id, page_no, page_no)).fetchall()
    real_text = " ".join(r["text"] for r in text_rows if r["text"]).strip() or None
    source = {"chunk_id": f"image_{document_id}_{page_no}", "document_id": document_id,
             "filename": doc["filename"],
             "page_start": page_no, "page_end": page_no, "section": "(image)",
             "text": real_text or f"[page {page_no} of {_display_name(doc)}, read from image - "
                                  "no text layer, describe what you see]",
             "read_from_image": True, "has_text_layer": bool(real_text), "score": 1.0}
    return ToolRun("look_at_page", input, f"Looked at page {page_no}", True, [source]), image


#: The tools that read the reader's documents (`dispatch`): with NO documents in scope they say so, never "no results".
DOCUMENT_TOOLS = frozenset({"search_documents", "read_document", "get_datasheet_fields", "list_cited_standards",
                            "look_at_page"})
#: The step shown, and what the model is told, when a document tool had no documents to read (planner 19 Nov 02:05: Claude
#: mode with no document chosen answered "I searched your documents and found nothing" while the library held hundreds).
NO_DOCUMENTS_LABEL = "No documents were given to search"
NO_DOCUMENTS_NOTE = (
    "No documents were given to search: the reader chose no documents for this question, so nothing was searched. "
    "Do not say the documents hold nothing. Tell the reader that no documents were given to search for this question, and "
    "that they can choose documents with @ or ask about their documents directly."
)


def dispatch(name: str, input: dict, *, allowed_document_ids: frozenset[str],
             pages_used: list) -> tuple[ToolRun, object | None]:
    """One tool call, permission-checked, to (ToolRun, image|None).

    A malformed input (not an object, a wrong type inside it) comes back as a
    failed ToolRun the model is told about - never an exception. A document
    tool with no documents in scope reads nothing and says so (`NO_DOCUMENTS_NOTE`)."""
    if not isinstance(input, dict):
        return ToolRun(str(name), {}, "Used a tool", False,
                       note="invalid input: the tool input must be an object"), None
    if name in DOCUMENT_TOOLS and not allowed_document_ids:
        return ToolRun(str(name), input, NO_DOCUMENTS_LABEL, False, note=NO_DOCUMENTS_NOTE), None
    if name == "search_documents":
        return run_search_documents(input, allowed_document_ids=allowed_document_ids), None
    if name == "read_document":
        return run_read_document(input, allowed_document_ids=allowed_document_ids), None
    if name == "get_datasheet_fields":
        return run_get_datasheet_fields(input, allowed_document_ids=allowed_document_ids), None
    if name == "list_cited_standards":
        return run_list_cited_standards(input, allowed_document_ids=allowed_document_ids), None
    if name == "web_search":
        raise ConsentRequired(str(input.get("query") or ""))
    if name == "look_at_page":
        return run_look_at_page(input, allowed_document_ids=allowed_document_ids,
                               pages_used=pages_used)
    return ToolRun(name, input, "Used a tool", False, note="unknown tool"), None
