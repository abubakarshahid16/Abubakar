"""SEARCHING WHAT WAS READ FROM PICTURES, EQUATIONS AND NOTES (package 007, milestone 1: "make existing AI picture readings
available across all relevant features"; "preserve original author content separately from AI interpretations").

The main search index holds the AUTHOR's text (and what code read from the file itself, `document_parts.folded`). An AI's reading
of a picture stays OUT of that index on purpose: the index also feeds code that decides a document's type and equipment, and an
AI's words must never decide those. This module is the second, separate door: a small keyword search over the READ parts of the
common store (`document_parts`), for the features that answer people (chat, technical queries, the evidence viewer).

Every hit carries what it is and how it was read, so no caller can pass an AI's words off as the author's:
    origin   "author_file" (code read it from the file: an equation, a text box, a note) or "ai_interpretation"
    method   the store's method (file, local_ocr, claude_mcp, claude_api) and `how` in plain words
    label    "[picture 3, read from its picture by Claude (through MCP), AI, to be checked]"
    status   the app's AI mark (`aim_review_gate.AI_MARK`) for an interpretation (never verified by code); "read from the file by
             code" otherwise
plus the document id, the file's checksum (its revision), the page and the part.

PERMISSIONS (CLAUDE.md rule 5): the caller gives the documents the person may read; a hit is only ever from those (an
intersection, never a widening). Only readings of the document's CURRENT file are served. Read-only: nothing is written or sent.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time

from . import document_parts as DP
from . import table_parts
from .aim_review_gate import AI_MARK as AI_STATUS

AI_INTERPRETATION, AUTHOR_FILE = "ai_interpretation", "author_file"
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
_STOP = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the this to was were what which with how does do "
    "show shows shown please tell me about any all".split()
)
MAX_TEXT = 1500
#: How a page read as a picture is said to the people who use it (owner, 2 Dec 2026).
PICTURE_WORDS = "AI reading of the picture, to be checked"


def terms(text: str) -> list[str]:
    seen: list[str] = []
    for w in _WORD.findall(str(text or "").lower()):
        w = w.strip("._/-")
        if len(w) >= 2 and w not in _STOP and w not in seen:
            seen.append(w)
    return seen


def origin_of(method: str) -> str:
    return AUTHOR_FILE if method == DP.FILE else AI_INTERPRETATION


def _partly(part: dict) -> str:
    """ "; read in 12 parts, 3 not read" for a sheet read in parts of which some were not read; "" otherwise."""
    reason = str(part.get("reason") or "")
    return (
        f"; {reason}" if reason.startswith("read in ") and "not read" in reason else ""
    )


def as_hit(
    document_id: str, part: dict, *, score: float = 0.0, sha: str | None = None, full: bool = False
) -> dict:
    """One stored part as a labelled passage any feature can show or hand on."""
    origin = origin_of(part["method"])
    text = str(part.get("text") or "").strip()
    return {
        "document_id": document_id,
        "file_sha256": sha or part.get("file_sha256") or "",
        "page_no": part.get("page_no"),
        "part": f"{str(part['kind']).replace('_', ' ')} {part['part_no']}",
        "kind": part["kind"],
        "says": table_parts.says(part["kind"], part.get("page_no"))
        if part["kind"] in DP.TABLE_KINDS
        else None,
        "part_no": int(part["part_no"]),
        "method": part["method"],
        "how": DP.METHOD_WORDS.get(part["method"], part["method"]),
        "model": part.get("model") or "",
        "origin": origin,
        "status": AI_STATUS
        if origin == AI_INTERPRETATION
        else DP.METHOD_WORDS[DP.FILE],
        # a page read as a picture says so with its page (owner, 2 Dec 2026); every other part keeps the store's own label
        "label": f"[picture reading, page {part.get('page_no')}, {PICTURE_WORDS}{_partly(part)}]"
        if part["kind"] == "page_picture"
        else DP.label(part),
        "text": text
        if full
        else text[:MAX_TEXT] + (" [cut here: the reading is longer]" if len(text) > MAX_TEXT else ""),
        "score": round(float(score), 3),
    }


#: Load (goal 7, 20 users): every search read ALL the read parts of every document the caller may open from the database, each time
#: (42 thousand rows, 8 MB of text), and twenty people at once made that the slowest thing in the app (the rows pass through the
#: interpreter lock one by one: 0.3 s alone, 15 s with eight at once). The rows are the same for everyone: they are read once,
#: kept `CORPUS_KEPT_SECONDS` while the table's own fingerprint is unchanged, and each caller's access is applied to them in memory
#: (the same documents, the same order of the same rows; Rule 5 is unchanged: a caller only ever gets rows of documents they may read).
CORPUS_KEPT_SECONDS = 60.0
#: ONE base copy only (no filter in its key: the origin and kind filters are applied per request on it), so the memory kept is one
#: copy of the table's text (about 40 MB at 42 thousand parts), never one per filter combination. A caller with a few documents who
#: finds nothing kept reads just those documents and does not load the whole table.
SMALL_SCOPE_DOCUMENTS = 25
_corpus_kept: dict[str, tuple[float, tuple, list]] = {}
_corpus_lock = threading.Lock()
_corpus_load = threading.Lock()
_COLUMNS = (
    "SELECT p.document_id, p.kind, p.part_no, p.page_no, p.method, p.model, p.state, p.reason, p.text, p.file_sha256, "
    f"p.at, d.sha256 FROM {DP.TABLE} p JOIN documents d ON d.id = p.document_id WHERE p.state = ? AND p.text != ''"
)


def _fresh(hit, sig) -> bool:
    return hit is not None and hit[1] == sig and time.monotonic() - hit[0] < CORPUS_KEPT_SECONDS


def _corpus(conn, allowed: frozenset[str], sql_filter: str = "", sql_args: tuple = ()) -> list[tuple]:
    """The read parts of the documents in `allowed` (unfiltered by origin or kind), in document and row order."""
    path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    sig = tuple(conn.execute(f"SELECT COUNT(*), MAX(rowid), MAX(at) FROM {DP.TABLE}").fetchone())
    with _corpus_lock:
        hit = _corpus_kept.get(path)
    if not _fresh(hit, sig):
        if len(allowed) <= SMALL_SCOPE_DOCUMENTS:
            out: list[tuple] = []
            for doc in sorted(allowed):
                out += [tuple(r) for r in conn.execute(_COLUMNS + sql_filter + " AND p.document_id = ? ORDER BY p.rowid", (DP.READ, *sql_args, doc)).fetchall()]
            return out
        with _corpus_load:  # callers who find it missing at the same moment wait for one read
            with _corpus_lock:
                hit = _corpus_kept.get(path)
            if not _fresh(hit, sig):
                rows = [tuple(r) for r in conn.execute(_COLUMNS + " ORDER BY p.document_id, p.rowid", (DP.READ,)).fetchall()]
                hit = (time.monotonic(), sig, rows)
                with _corpus_lock:
                    _corpus_kept.clear()
                    _corpus_kept[path] = hit
    return [r for r in hit[2] if r[0] in allowed]


def search(conn, question: str, allowed_document_ids, *, limit: int = 8, origins=(AI_INTERPRETATION, AUTHOR_FILE),
           document_ids=None, exclude_kinds=(), only_kinds=(), full: bool = False) -> list[dict]:  # fmt: skip
    """The READ parts whose text holds the question's words, best first, from the documents the caller may read (and, when
    `document_ids` is given, only those). A part scores by the share of the question's words it holds (an identifier-like word,
    with a digit, counts double); a part holding none is never returned."""
    allowed = frozenset(str(d) for d in (allowed_document_ids or ()))
    if document_ids is not None:
        allowed &= frozenset(str(d) for d in document_ids)
    words = terms(question)
    if not allowed or not words:
        return []
    weight = {w: (2.0 if any(c.isdigit() for c in w) else 1.0) for w in words}
    total = sum(weight.values())
    rows: list[tuple]
    # the origin and kind filters are applied to the kept rows (the same filters the SQL used to make)
    sql_filter, sql_args = "", []  # a small scope reads only what the filters allow (a search for AI readings never loads the file-read parts)
    if AUTHOR_FILE not in origins:
        sql_filter += " AND p.method != ?"
        sql_args.append(DP.FILE)
    if AI_INTERPRETATION not in origins:
        sql_filter += " AND p.method = ?"
        sql_args.append(DP.FILE)
    if only_kinds:
        sql_filter += f" AND p.kind IN ({','.join('?' for _ in only_kinds)})"
        sql_args += list(only_kinds)
    if exclude_kinds:
        sql_filter += f" AND p.kind NOT IN ({','.join('?' for _ in exclude_kinds)})"
        sql_args += list(exclude_kinds)
    try:
        rows = _corpus(conn, allowed, sql_filter, tuple(sql_args))
    except sqlite3.Error as exc:
        if "no such table" in str(exc):
            return []
        raise
    if AUTHOR_FILE not in origins:
        rows = [r for r in rows if r[4] != DP.FILE]
    if AI_INTERPRETATION not in origins:
        rows = [r for r in rows if r[4] == DP.FILE]
    if only_kinds:
        rows = [r for r in rows if r[1] in only_kinds]
    if exclude_kinds:
        rows = [r for r in rows if r[1] not in exclude_kinds]
    hits = []
    for r in rows:
        (
            doc,
            kind,
            no,
            page,
            method,
            model,
            _state,
            reason,
            text,
            sha_part,
            _at,
            sha_doc,
        ) = tuple(r)
        if sha_part and sha_doc and sha_part != sha_doc:
            continue  # a reading of an older file of the document is never served
        if origin_of(method) not in origins:
            continue
        low = str(text).lower()
        got = sum(weight[w] for w in words if w in low)
        if got <= 0:
            continue
        part = {"kind": kind, "part_no": no, "page_no": page, "method": method, "model": model, "text": text,
                "file_sha256": sha_part, "reason": reason}  # fmt: skip
        hits.append(as_hit(doc, part, score=got / total, sha=sha_doc, full=full))
    hits.sort(
        key=lambda h: (-h["score"], h["document_id"], h["page_no"] or 0, h["part"])
    )
    return hits[: max(0, int(limit))]


def readings_of(conn, document_id: str, allowed_document_ids, *, full: bool = False) -> list[dict]:
    """Every READ part of ONE document the caller may read, labelled (the evidence viewer, a comparison of documents)."""
    if str(document_id) not in frozenset(str(d) for d in (allowed_document_ids or ())):
        return []
    sha = DP.file_sha(conn, document_id)
    return [
        as_hit(document_id, p, sha=sha, full=full)
        for p in DP.current(conn, document_id)
        if p["state"] == DP.READ
        and str(p["text"]).strip()
        and p["kind"] not in DP.TABLE_KINDS
    ]


def as_context(hits: list[dict]) -> str:
    """The hits as text for a model's material: each labelled with what it is, how it was read and its status, so a model told
    to answer from them cannot mistake an interpretation for the author's words."""
    lines = []
    for h in hits:
        page = f"page {h['page_no']}" if h.get("page_no") else "page not found"
        lines.append(
            f"{h['label']} (document {h['document_id']}, {page}; {h['status']})\n{h['text']}"
        )
    return "\n\n".join(lines)
