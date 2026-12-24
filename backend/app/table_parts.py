"""TABLES AND FORMULAS AS STRUCTURED, SEARCHABLE EVIDENCE (owner priority 2: complete multimodal RAG).

A table that is chunked as running text separates a value from its header ("12 bar" from "Design pressure"). Here each ROW of
each table the file holds (a PDF's ruled tables, a Word file's tables) is stored as ONE part of the common store
(`document_parts`, kind "table_row", method FILE: code read it from the file, no model) with its header cells and its page:

    Design pressure: 12 bar | Material: A105 | Rating: 150

A formula the text states ("t = P * D / (2 * S)") with the meaning of its variables where the text defines them ("where P is
the design pressure") is stored the same way (kind "formula"). Both are found by `part_search` (a search by a value or a header
word), say what they are ("table row, page 3", "formula, page 2"), and are never folded into the main text index: the table's own
chunk is already there, and ordinary search results must not change.

A page with no text layer (a scan) cannot give its tables to code: it is stored as "not read" (kind "table_unread") with its
reason, so a table that may stand on it is never taken as absent.

Reading runs once per file at ingestion (`read_document`, before chunking) and never raises: a break is logged by class and the
document is chunked as before. All PDF work goes through `pdf_guard` (via `tables.parse_page_tables`). No model, no socket, no
document text in a log. The way back: TABLE_FORMULA_READING_ENABLED=false.
"""

from __future__ import annotations

import logging
import re

from . import document_parts as DP

log = logging.getLogger(__name__)

KIND_ROW, KIND_FORMULA, KIND_UNREAD, KIND_DONE = (
    "table_row",
    "formula",
    "table_unread",
    "table_read_done",
)
#: The kinds this module writes. They are searched (`part_search`) but kept out of the text index, the review's readings and a
#: whole-document dump of readings: their words are already in the document's own text.
KINDS = DP.TABLE_KINDS
SEARCH_KINDS = (KIND_ROW, KIND_FORMULA)
#: Per document: at most this many PDF pages are searched for tables, and this many rows / formulas stored; the rest is said.
MAX_PAGES, MAX_ROWS, MAX_FORMULAS = 300, 5000, 300
MAX_CELL = 300
WHY_SCAN = "this page is a scan (no text layer): a table on it is not read"
WHY_BLANK = "no text on this page: a table on it, if any, is not read"
WHY_LEGACY = "tables of this page were not read (extracted before tables were stored)"
WHY_FAILED = "the table reader failed on this page: a table on it may be missing"
WHY_CAP = f"past the limit of {MAX_PAGES} pages read for tables: a table on {{where}} is not read"
_LETTER = re.compile(r"[A-Za-z]")
_DIGIT = re.compile(r"\d")


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "table_formula_reading_enabled", True))


def says(kind: str, page_no) -> str:
    """What a hit is, in plain words: "table row, page 3"."""
    name = {KIND_ROW: "table row", KIND_FORMULA: "formula"}.get(
        kind, kind.replace("_", " ")
    )
    return f"{name}, page {page_no}" if page_no else f"{name}, page not found"


# ------------------------------------------------------------------------------------------------------------- tables


def _cell(value) -> str:
    return " ".join(str(value or "").split())[:MAX_CELL]


def split_header(rows: list[list[str]]) -> tuple[list[str] | None, list[list[str]]]:
    """(header, data rows). The first row is a header when every filled cell carries a letter and it is not a label / value pair
    ("Rating | 150"). A header that runs over several lines folds as the table reader folds it (`tables._compose_header`)."""
    from . import tables

    clean = [[_cell(c) for c in r] for r in rows if any(_cell(c) for c in r)]
    if len(clean) < 2:
        return None, clean
    first = [c for c in clean[0] if c]
    if not first or not all(_LETTER.search(c) for c in first):
        return None, clean
    if len(clean[0]) == 2 and _DIGIT.search(clean[0][1] or ""):
        return None, clean
    header, data = tables._compose_header(clean)
    return header, data


def row_text(header: list[str] | None, row: list[str]) -> str:
    """One row with its header cells: "Header: value | Header: value". Without a header, a two-cell row reads "label: value"."""
    cells = [_cell(c) for c in row]
    if header:
        pairs = [
            f"{h}: {c}" if h else c for h, c in zip(header, cells, strict=False) if c
        ]
        pairs += [c for c in cells[len(header) :] if c]
        return " | ".join(pairs)
    filled = [c for c in cells if c]
    if len(cells) == 2 and len(filled) == 2:
        return f"{cells[0]}: {cells[1]}"
    return " | ".join(filled)


def table_rows(rows: list[list[str]]) -> list[str]:
    header, data = split_header(rows)
    return [t for t in (row_text(header, r) for r in data) if t]


# ----------------------------------------------------------------------------------------------------------- formulas

_SYM = r"[A-Za-z][A-Za-z0-9_]{0,7}"
#: A formula line: a symbol, "=", then an expression that holds an operator or a bracket (not "Label: value", not a bare value).
_FORMULA = re.compile(
    rf"^\s*({_SYM}(?:\s*[_^]\s*\{{?[A-Za-z0-9]+\}}?)?)\s*=\s*(.+?)\s*$"
)
#: A real operator between operands: * ^ + x / (anywhere), a minus or slash set apart by spaces, or an unspaced slash between two
#: short symbols ("F/A", "PD/2S"; never "N/A", a tag "P-101A/B" or a unit "m3/h"). A bracket alone is not one.
_OPERATOR = re.compile(r"[*^+\u00d7\u00f7]|\s[-/]\s")
_SLASH = re.compile(
    r"(?<![\w.\-])(?:\d+)?([A-Za-z]{1,2})\s*/\s*(?:\d+)?([A-Za-z]{1,2})(?![\w])"
)
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
#: Function words a formula may hold.
FUNCTIONS = frozenset(
    ["pi", "sqrt", "log", "ln", "exp", "sin", "cos", "tan", "min", "max", "abs"]
)
#: Words that are units or plain words, never a variable of a formula.
UNITS = frozenset(
    [
        "m",
        "mm",
        "cm",
        "km",
        "h",
        "hr",
        "s",
        "sec",
        "min",
        "kg",
        "g",
        "t",
        "bar",
        "barg",
        "bara",
        "pa",
        "kpa",
        "mpa",
        "psi",
        "psig",
        "psia",
        "c",
        "f",
        "k",
        "in",
        "ft",
        "l",
        "kw",
        "w",
        "hz",
        "v",
        "rpm",
        "mol",
        "m2",
        "m3",
        "nm",
        "mw",
        "kv",
        "ma",
        "deg",
        "degc",
        "degf",
        "ph",
        "at",
        "of",
        "to",
        "by",
        "and",
        "or",
        "the",
        "for",
    ]
)


def _has_operator(rhs: str) -> bool:
    if _OPERATOR.search(rhs):
        return True
    return any((m.group(1) + m.group(2)).upper() != "NA" for m in _SLASH.finditer(rhs))


def is_formula_expression(rhs: str) -> bool:
    """True when the right side of "X = ..." states a calculation: a real operator between operands, at least one symbol that is
    not a unit, and nothing in it that is a material, a standard or a designation. A word set right after a number is its unit
    ("46 C", "3.2 m"); a unit word next to an operator is a symbol ("m * c^2") unless it continues a unit already begun
    ("50 m3 / h"). A long word ("Stellite"), a letter with several digits ("A105") and a word followed by a number ("API 610")
    are names and designations, never operands. "120 m3/h", "2 in (DN50)", "P-101A/B", "-46 C / -50 F", "SS + Stellite" and
    "API 610 / ISO 13709" are values, not formulas."""
    if not _has_operator(rhs):
        return False
    symbol = False
    unit_end = -1  # where the last unit that follows a number ended
    for m in _WORD.finditer(rhs):
        word, before, after = m.group(0), rhs[: m.start()], rhs[m.end() :]
        low = word.lower()
        if re.search(r"[\d.]\s*$", before):
            unit_end = m.end()
            continue  # a unit, set after its number
        if re.search(r"[A-Za-z]\d{2,}", word) or re.match(r"\s+\d", after):
            return False  # a designation ("A105", "API 610")
        if len(word) >= 4 and low not in UNITS and low not in FUNCTIONS:
            return False  # a name ("Stellite")
        if low in FUNCTIONS:
            continue
        if low in UNITS:
            beside = re.search(r"[*^+/\u00d7\u00f7]\s*$", before) or re.match(
                r"\s*[*^+/\u00d7\u00f7]", after
            )
            if not beside or (
                unit_end >= 0 and re.fullmatch(r"\s*[/*]\s*", rhs[unit_end : m.start()])
            ):
                continue  # a unit, alone or continuing one
        symbol = True
    return symbol


_WHERE = re.compile(r"^\s*where\b[:\s]*(.*)$", re.IGNORECASE)
_DEF = re.compile(rf"\b({_SYM})\s+(?:is|are|=|:|-|\u2013)\s+([^;\n]+)")
#: Lines after a formula looked at for its "where" paragraph, and lines a definition list may run.
LOOK_AHEAD, MAX_DEF_LINES = 4, 12


def _definitions(lines: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in lines:
        for part in re.split(r";|\s{3,}", line):
            m = _DEF.search(part)
            if m and m.group(1) not in out:
                meaning = re.sub(
                    r"^(?:the|a|an)\s+",
                    "",
                    m.group(2).strip(" .,"),
                    flags=re.IGNORECASE,
                )
                if meaning and len(meaning) <= 160:
                    out[m.group(1)] = meaning
    return out


def formulas_in(text: str) -> list[dict]:
    """The formulas a page's text states, each {expression, variables {symbol: meaning}}. A formula is a line "X = <expression with
    an operator or a bracket>" (a "label: value" line and a bare value are not); its variables are the meanings of a "where ..."
    paragraph that follows it within a few lines. A formula with no definition is still a formula (variables {})."""
    lines = str(text or "").split("\n")
    out: list[dict] = []
    for i, line in enumerate(lines):
        m = _FORMULA.match(line)
        if (
            not m
            or ":" in line.split("=")[0]
            or not is_formula_expression(m.group(2))
            or len(line) > 200
        ):
            continue
        defs: dict[str, str] = {}
        for j in range(i + 1, min(i + 1 + LOOK_AHEAD, len(lines))):
            w = _WHERE.match(lines[j])
            if w:
                block = [w.group(1), *lines[j + 1 : j + MAX_DEF_LINES]]
                taken = []
                for b in block:
                    if _FORMULA.match(b) and not _DEF.search(b):
                        break
                    taken.append(b)
                defs = _definitions(taken)
                break
            if lines[j].strip() and not _DEF.search(lines[j]) and j > i + 1:
                break
        out.append({"expression": " ".join(line.split()), "variables": defs})
    return out


def formula_text(f: dict) -> str:
    """The stored reading of a formula: its expression, then one line per variable ("P: design pressure")."""
    lines = [f["expression"]] + [f"{k}: {v}" for k, v in f["variables"].items()]
    return "\n".join(lines)


def variables_of(text: str) -> dict[str, str]:
    """The variables back out of a stored formula reading."""
    out = {}
    for line in str(text or "").split("\n")[1:]:
        k, _, v = line.partition(": ")
        if k and v:
            out[k] = v
    return out


# ------------------------------------------------------------------------------------------------------------ reading


def _keep(conn, doc_id: str, sha: str, found: dict) -> dict:
    """Store what was found. `found`: {"rows": [(page, text)], "formulas": [(page, dict)], "unread": [(page, why)]}."""
    DP.drop(conn, doc_id, KINDS)
    counts = {"rows": 0, "formulas": 0, "unread": 0}
    with conn:
        for n, (page, text) in enumerate(found["rows"][:MAX_ROWS], 1):
            DP.put(
                conn,
                doc_id,
                KIND_ROW,
                n,
                method=DP.FILE,
                state=DP.READ,
                text=text,
                page_no=page,
                file_sha256=sha,
            )
            counts["rows"] += 1
        for n, (page, f) in enumerate(found["formulas"][:MAX_FORMULAS], 1):
            DP.put(
                conn,
                doc_id,
                KIND_FORMULA,
                n,
                method=DP.FILE,
                state=DP.READ,
                text=formula_text(f),
                page_no=page,
                file_sha256=sha,
            )
            counts["formulas"] += 1
        for page, why in found["unread"]:
            DP.put(
                conn,
                doc_id,
                KIND_UNREAD,
                int(page),
                method=DP.FILE,
                state=DP.NOT_READABLE,
                reason=why,
                page_no=page,
                file_sha256=sha,
            )
            counts["unread"] += 1
        capped = len(found["rows"]) > MAX_ROWS or len(found["formulas"]) > MAX_FORMULAS
        note = f"{counts['rows']} table rows, {counts['formulas']} formulas" + (
            "; the rest was past the limit" if capped else ""
        )
        DP.put(
            conn,
            doc_id,
            KIND_DONE,
            0,
            method=DP.FILE,
            state=DP.NO_TEXT,
            reason=note,
            file_sha256=sha,
        )
    return counts


def read_pdf(
    pages: dict[int, str],
    stored: dict[int, str | None] | None = None,
    scans: frozenset[int] = frozenset(),
    legacy: frozenset[int] = frozenset(),
) -> dict:
    """The tables, formulas and unread pages of a PDF, from what extraction already stored (no PDF is opened here): `pages` the
    page texts, `stored` each page's `tables_json` (the same tables the chunker reads), `scans` the pages routed to recognition."""
    import json

    found: dict = {"rows": [], "formulas": [], "unread": []}
    stored = stored or {}
    for n in sorted(pages):
        if n > MAX_PAGES:
            last = max(pages)
            where = f"page {n}" if last == n else f"pages {n} to {last}"
            found["unread"].append((n, WHY_CAP.format(where=where)))
            break
        text = str(pages[n] or "")
        if len(text.strip()) < 20:
            found["unread"].append((n, WHY_SCAN if n in scans else WHY_BLANK))
            continue
        found["formulas"] += [(n, f) for f in formulas_in(text)]
        if not stored.get(n) and n in legacy:
            found["unread"].append(
                (n, WHY_LEGACY)
            )  # no table state was stored for this page: never taken as "no table"
        try:
            record = json.loads(stored.get(n) or "{}")
        except ValueError:
            record = {}
        if not isinstance(record, dict):
            record = {}
        if record.get("failed"):
            found["unread"].append((n, WHY_FAILED))
        for table in record.get("tables") or []:
            rows = [[_cell(c) for c in r] for r in table.get("rows") or []]
            found["rows"] += [(n, t) for t in table_rows(rows)]
    return found


def read_word(path: str) -> dict:
    """The tables and formulas of a Word file, by the structure reader (a row carries its reading page)."""
    from . import docx_reader

    st = docx_reader.read_structure(path)
    found: dict = {"rows": [], "formulas": [], "unread": []}
    for b in st.blocks:
        if b.kind != docx_reader.KIND_TABLE or not b.rows:
            continue
        # a row's page is matched to the row BEFORE empty rows are dropped, and the dropped rows leave with their pages
        pairs = [
            (r, b.row_pages[i] if b.row_pages and i < len(b.row_pages) else b.page)
            for i, r in enumerate(b.rows)
            if any(_cell(c) for c in r)
        ]
        header, data = split_header([r for r, _p in pairs])
        skip = len(pairs) - len(data)
        for r, (_row, page) in zip(data, pairs[skip:], strict=True):
            t = row_text(header, r)
            if t:
                found["rows"].append((page, t))
    for n, text in enumerate(st.pages, 1):
        found["formulas"] += [(n, f) for f in formulas_in(text)]
    return found


def read_document(doc_id: str) -> dict | None:
    """Read and store one document's tables and formulas once per file (a marker row says it was done). Never raises."""
    if not enabled():
        return None
    try:
        from . import stored_paths
        from .db import connect

        conn = connect()
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if doc is None or not doc["stored_path"]:
            return None
        sha = str(doc["sha256"] or "")
        done = [
            p
            for p in DP.of(conn, doc_id, sha)
            if p["kind"] == KIND_DONE and p["state"] != DP.FAILED
        ]  # a failed reading is asked again
        if done:
            return None
        path = stored_paths.local(doc["stored_path"])
        if dict(doc).get("pagination") == "flow" or str(
            doc["filename"] or ""
        ).lower().endswith(".docx"):
            found = read_word(path)
        elif str(doc["filename"] or "").lower().endswith(".pdf") or str(
            path
        ).lower().endswith(".pdf"):
            rows = conn.execute(
                "SELECT page_no, text, tables_json, needs_ocr, ocr_route_version FROM pages WHERE document_id = ? ORDER BY page_no",
                (doc_id,),
            ).fetchall()
            found = read_pdf(
                {r["page_no"]: r["text"] for r in rows},
                {r["page_no"]: r["tables_json"] for r in rows},
                frozenset(r["page_no"] for r in rows if r["needs_ocr"]),
                frozenset(r["page_no"] for r in rows if r["ocr_route_version"] is None),
            )
        else:
            return None
        return _keep(conn, doc_id, sha, found)
    except Exception as exc:  # noqa: BLE001 - tables are an extra: the document is chunked as it always was
        log.info("table parts: not read (%s)", type(exc).__name__)
        return None


def not_read(conn, doc_id: str) -> list[dict]:
    """The pages whose tables could not be read, each {page, why}: said in a screen or a reply, never taken as "no table"."""
    return [
        {"page": p["page_no"], "why": p["reason"]}
        for p in DP.current(conn, doc_id)
        if p["kind"] == KIND_UNREAD
    ]


# ------------------------------------------------------------------------- chat, the local engine reads the rows

#: Table rows given to a question at most, and the share of the question's words a row must hold to be given.
MAX_QUESTION_ROWS, MIN_ROW_SCORE = 3, 0.5
#: A first passage shorter than this is a title line, not an answer to a table question.
TITLE_LINE_CHARS = 200
ROW_CHUNK = "table-row:"


def question_hits(
    conn, question: str, allowed, document_id: str | None = None
) -> list[dict]:
    """The stored table rows and formulas that hold the question's words, as search passages (the shape `search.search` returns),
    each saying what it is: "(table row, page 2) Item: ... | Design pressure: 12 bar". Only documents the caller may read; none
    when the switch is off or nothing holds half the question's words. The chunk id is not a chunk: a passage the page shows as it
    is. Never raises."""
    if not enabled():
        return []
    try:
        from . import document_names, part_search

        scope = (
            frozenset(allowed) & frozenset({document_id})
            if document_id
            else frozenset(allowed)
        )
        hits = part_search.search(
            conn,
            question,
            scope,
            limit=MAX_QUESTION_ROWS * 2,
            origins=(part_search.AUTHOR_FILE,),
            only_kinds=SEARCH_KINDS,
        )
        out = []
        for h in [h for h in hits if h["score"] >= MIN_ROW_SCORE][:MAX_QUESTION_ROWS]:
            row = conn.execute(
                f"SELECT {document_names.shown_sql('')} AS n FROM documents WHERE id = ?",
                (h["document_id"],),
            ).fetchone()
            out.append({
                "chunk_id": f"{ROW_CHUNK}{h['document_id']}:{h['kind']}:{h['part_no']}",
                "document_id": h["document_id"], "filename": row["n"] if row else "", "section": h["says"],
                "page_start": h["page_no"], "page_end": h["page_no"], "locator": None,
                "text": f"({h['says']}) {h['text']}", "score": 1.0 + h["score"], "identifier_hits": [], "numeric_hits": [],
                "phrase_hits": [], "text_source": "extracted", "ocr_min_conf": None, "ocr_alphabet_violations": 0,
                "ocr_alphabet_sample": None, "context": "", "kind": "table",
            })  # fmt: skip
        return out
    except Exception as exc:  # noqa: BLE001 - the rows are an extra: the search's own answer stands
        log.info("table parts: question rows not searched (%s)", type(exc).__name__)
        return []


#: Words of a question that ask for a table's values: a table, a datasheet, a row or a column, or a field a datasheet holds.
_TABLE_QUESTION = re.compile(
    r"\b(?:tables?|data\s*sheets?|rows?|columns?|schedules?|ratings?|orifice|set\s+pressure|design\s+(?:pressure|temperature)|"
    r"operating\s+(?:pressure|temperature)|capacity|flow\s*rate|size|diameter|material|weight|power|speed|rpm|flange|class|"
    r"model|tag|dimensions?|connection)\b",
    re.IGNORECASE,
)
_FINITE = re.compile(
    r"\b(?:shall|must|should|will|may|can|is|are|was|were|be|has|have)\b", re.IGNORECASE
)


def looks_like_title(text: str) -> bool:
    """A title or heading: a short line of at most twelve words, no sentence end, no finite verb ("shall", "is", "are" ...)."""
    t = " ".join(str(text or "").split())
    return (
        bool(t)
        and len(t) < TITLE_LINE_CHARS
        and len(t.split()) <= 12
        and not t.endswith((".", "!", "?"))
        and not _FINITE.search(t)
    )


def cannot_read(
    conn, allowed, document_id: str | None, lead_text: str, question: str = ""
) -> str | None:
    """When a question that asks for a table's values (its words point to a table or a datasheet field) found no table row, for one
    to three documents: a plain sentence saying what could not be read (a reading that failed, pages with no table state or scans,
    a table never read, no table in it). "Only a title line matched" is said only when the first passage really is a title or
    heading. None for any other question or a first passage that is prose, a wider scope, or when nothing is to be said. Never
    raises."""
    if not enabled() or not _TABLE_QUESTION.search(str(question or "")):
        return None
    lead = str(lead_text or "").strip()
    if lead and not looks_like_title(lead):
        return None  # a real passage came back: no table notice
    try:
        scope = (
            sorted(frozenset(allowed) & frozenset({document_id}))
            if document_id
            else sorted(allowed)
        )
        if not scope or len(scope) > 3:
            return None
        said = []
        for doc in scope:
            parts = DP.current(conn, doc)
            rows = sum(1 for p in parts if p["kind"] == KIND_ROW)
            unread = sorted(
                {
                    p["page_no"]
                    for p in parts
                    if p["kind"] == KIND_UNREAD and p["page_no"]
                }
            )
            markers = [p for p in parts if p["kind"] == KIND_DONE]
            if not markers:
                said.append("its tables have not been read yet")
            elif any(
                m["state"] == DP.FAILED or str(m["reason"]).startswith("not read")
                for m in markers
            ):
                said.append("its tables could not be read")
            elif unread:
                said.append(
                    f"its tables on page{'s' if len(unread) > 1 else ''} {', '.join(str(n) for n in unread[:8])} could not be read"
                )
            elif rows:
                said.append(
                    f"none of its {rows} table rows holds the words of your question"
                )
            else:
                said.append("no table was found in it")
        return (
            "No table row could be given for this question: "
            + "; ".join(dict.fromkeys(said))
            + (". Only a title line matched." if lead else ".")
        )
    except Exception as exc:  # noqa: BLE001
        log.info("table parts: no sentence made (%s)", type(exc).__name__)
        return None


# ---------------------------------------------------------------------- backfill: documents held before tables were read


#: A reading that failed is asked again once, after this long; a second failure is final for that file.
RETRY_AFTER_SECONDS, MAX_ATTEMPTS = 3600, 2


def backfill_one() -> bool:
    """ONE step of the idle backfill: the newest ready PDF or Word document with no table reading for its file is read from what
    extraction already stored (`pages.tables_json`, or the Word structure): never re-chunked, never re-extracted. A reading that
    FAILS is kept as a failure (state failed, never as "no table"), asked again once after an hour, and final after the second
    failure. True when one was tried; False when none waits or the switch is off. The worker calls it only when no document
    waits, one document per step, so a stop is honoured between documents. Never raises."""
    if not enabled():
        return False
    try:
        from datetime import UTC, datetime, timedelta

        from . import states
        from .db import connect

        conn = connect()
        DP.create_table(conn)
        cutoff = (datetime.now(UTC) - timedelta(seconds=RETRY_AFTER_SECONDS)).isoformat(
            timespec="seconds"
        )
        mark = f"SELECT 1 FROM {DP.TABLE} p WHERE p.document_id = d.id AND p.kind = ? AND p.file_sha256 = d.sha256"
        row = conn.execute(
            "SELECT d.id, d.sha256 FROM documents d WHERE d.status = ? AND d.stored_path IS NOT NULL"
            " AND (LOWER(d.filename) LIKE '%.pdf' OR LOWER(d.filename) LIKE '%.docx')"
            f" AND NOT EXISTS ({mark} AND p.state != ?)"
            f" AND NOT EXISTS ({mark} AND p.state = ? AND (p.part_no >= ? OR p.at > ?))"
            " ORDER BY d.uploaded_at DESC LIMIT 1",
            (
                states.READY,
                KIND_DONE,
                DP.FAILED,
                KIND_DONE,
                DP.FAILED,
                MAX_ATTEMPTS,
                cutoff,
            ),
        ).fetchone()
        if row is None:
            return False
        from . import helper_process

        try:
            read = helper_process.READING.run(read_document, row["id"])
        except helper_process.ServerStopping:
            return False
        except helper_process.HelperStopped:  # this file ended the reading process: a failed try, so the others get their turn
            read = None
        if read is None:
            tries = [
                p["part_no"]
                for p in DP.of(conn, row["id"])
                if p["kind"] == KIND_DONE and p["state"] == DP.FAILED
            ]
            DP.drop(conn, row["id"], (KIND_DONE,))
            with conn:
                DP.put(conn, row["id"], KIND_DONE, (max(tries) if tries else 0) + 1, method=DP.FILE, state=DP.FAILED,
                       reason="not read: the file could not be read for tables", file_sha256=str(row["sha256"] or ""))  # fmt: skip
        return True
    except Exception as exc:  # noqa: BLE001 - an idle extra never stops the worker
        log.info("table parts: backfill step failed (%s)", type(exc).__name__)
        return False
