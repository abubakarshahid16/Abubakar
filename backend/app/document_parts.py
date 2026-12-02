"""THE COMMON STORE OF WHAT WAS READ FROM A DOCUMENT'S NON-TEXT PARTS, with where each part sits and how it was read.

One row for one part of one document: a picture, an equation, a text box, a footnote or endnote, a page read as a picture.
Every feature that reads a document (the review, technical queries, chat, the standards library, a comparison of documents)
asks THIS module, so a part read once is read for all of them, and each of them can say where the words came from.

    kind, part_no    which part ("picture" 3, "equation" 1, "footnote" 2, "page_picture" 7)
    page_no          the page (or reading part) the part sits on; NULL when its place was not found
    method           HOW it was read, never left out: FILE (code read it from the file itself), LOCAL_OCR (the local
                     recogniser), CLAUDE_MCP (the Claude app connected to this computer read its picture), CLAUDE_API
    state            READ (text came back) or why not: NO_TEXT, FAILED, REFUSED, NOT_READABLE
    text             the reading; "" unless READ. A picture's reading is an AI's or a recogniser's words, not the author's:
                     `as_page_text` always labels it, with the method.
    file_sha256      the file the reading belongs to: a new version of the document is never served an old reading

The store is LOCAL (the app's own database). Nothing here sends anything, logs document text or reads a model. A reading
leaves this computer only as part of its own document, through that document's own send gate (the text of a paper under
review, as before).
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime

log = logging.getLogger(__name__)

TABLE = "document_parts"
FILE, LOCAL_OCR, CLAUDE_MCP, CLAUDE_API = (
    "file",
    "local_ocr",
    "claude_mcp",
    "claude_api",
)
READ, NO_TEXT, FAILED, REFUSED, NOT_READABLE = (
    "read",
    "no_text",
    "failed",
    "refused",
    "not_readable",
)
#: How each method is said to a person (the same words on the page, in the file and in front of a reading).
METHOD_WORDS = {
    FILE: "read from the file by code",
    LOCAL_OCR: "read by the local picture recogniser",
    CLAUDE_MCP: "read from its picture by Claude (through MCP), AI, to be checked",
    CLAUDE_API: "read from its picture by Claude, AI, to be checked",
}
#: Parts of tables and formulas (`table_parts`): searched by `part_search`, but kept out of the text index, the review's readings
#: and a whole-document dump of readings (their words are already in the document's own text).
TABLE_KINDS = ("table_row", "formula", "table_unread", "table_read_done")
#: A state that is asked again by a later pass (a failure, a refusal); the others are final for that file.
RETRY = (FAILED, REFUSED)


def create_table(conn) -> None:
    conn.execute(
        f"""CREATE TABLE IF NOT EXISTS {TABLE} (
               document_id TEXT NOT NULL, kind TEXT NOT NULL, part_no INTEGER NOT NULL, page_no INTEGER,
               method TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
               text TEXT NOT NULL DEFAULT '', file_sha256 TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
               PRIMARY KEY (document_id, kind, part_no))"""
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def put(conn, document_id: str, kind: str, part_no: int, *, method: str, state: str, text: str = "", page_no: int | None = None,
        model: str = "", reason: str = "", file_sha256: str = "") -> None:  # fmt: skip
    """Keep one part's reading (it replaces an older one of the same part). `text` is kept only for a READ part."""
    if method not in METHOD_WORDS:
        raise ValueError("a reading always says how it was read")
    create_table(conn)
    conn.execute(
        f"INSERT OR REPLACE INTO {TABLE} (document_id, kind, part_no, page_no, method, model, state, reason, text, file_sha256, at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (document_id, kind, int(part_no), page_no, method, model[:80], state, reason[:300], text if state == READ else "",
         file_sha256, _now()),
    )  # fmt: skip


def of(conn, document_id: str, file_sha256: str | None = None) -> list[dict]:
    """The document's stored parts, in order of page then kind then number. With `file_sha256`: only readings of that file."""
    try:
        rows = conn.execute(
            f"SELECT kind, part_no, page_no, method, model, state, reason, text, file_sha256, at FROM {TABLE}"
            " WHERE document_id = ? ORDER BY COALESCE(page_no, 1000000), kind, part_no",
            (document_id,),
        ).fetchall()
    except sqlite3.Error as exc:  # only "the table was never made" is nothing stored
        if "no such table" in str(exc):
            return []
        raise
    keys = (
        "kind",
        "part_no",
        "page_no",
        "method",
        "model",
        "state",
        "reason",
        "text",
        "file_sha256",
        "at",
    )
    out = [dict(zip(keys, tuple(r), strict=True)) for r in rows]
    return [p for p in out if file_sha256 is None or p["file_sha256"] == file_sha256]


def state_of(parts: list[dict]) -> dict[tuple[str, int], dict]:
    return {(p["kind"], int(p["part_no"])): p for p in parts}


def drop(conn, document_id: str, kinds) -> None:
    """Remove the stored parts of the given kinds of one document (a part kind is read again from the whole file)."""
    marks = ",".join("?" for _ in kinds)
    try:
        with conn:
            conn.execute(f"DELETE FROM {TABLE} WHERE document_id = ? AND kind IN ({marks})", (document_id, *kinds))
    except sqlite3.Error as exc:  # only "the table was never made" is nothing to remove
        if "no such table" not in str(exc):
            raise


def label(part: dict) -> str:
    """The line in front of a reading wherever it is shown or given to a reader: what it is and how it was read."""
    if part["kind"] in TABLE_KINDS and part.get("page_no"):
        return f"[{part['kind'].replace('_', ' ')} {part['part_no']}, page {part['page_no']}, {METHOD_WORDS.get(part['method'], part['method'])}]"
    return f"[{part['kind'].replace('_', ' ')} {part['part_no']}, {METHOD_WORDS.get(part['method'], part['method'])}]"


def as_page_text(parts: list[dict]) -> dict[int | None, str]:
    """{page: the READ parts of that page as labelled text}, for a reader of the document's pages (key None: place not found)."""
    out: dict[int | None, list[str]] = {}
    for p in parts:
        if p["state"] == READ and str(p["text"]).strip():
            out.setdefault(p["page_no"], []).append(
                f"{label(p)}\n{str(p['text']).strip()}"
            )
    return {page: "\n".join(lines) for page, lines in out.items()}


def counts(parts: list[dict]) -> dict[str, dict[str, int]]:
    """{kind: {state: n}}: what was understood and what was not, by kind (counts only)."""
    out: dict[str, dict[str, int]] = {}
    for p in parts:
        by = out.setdefault(p["kind"], {})
        by[p["state"]] = by.get(p["state"], 0) + 1
    return out


# ------------------------------------------------------------------ the readings in the search index (chat, queries, standards)


def file_sha(conn, document_id: str) -> str | None:
    row = conn.execute(
        "SELECT sha256 FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    return str(row[0]) if row and row[0] else None


def current(conn, document_id: str) -> list[dict]:
    """The stored parts that belong to the document's file as it is now (a reading of an older file is never served)."""
    sha = file_sha(conn, document_id)
    return [
        p
        for p in of(conn, document_id)
        if not p["file_sha256"] or p["file_sha256"] == sha
    ]


def folded(
    conn, document_id: str, pages: list[tuple[int, str]]
) -> list[tuple[int, str]]:
    """The document's pages for the search index (`chunker._load_pages`) with each READ part's labelled text at the end of its
    page (a part whose page was not found: at the end of the last page), so every feature that searches finds it, with its page
    and with the line that says how it was read (the parts code read from the file: notes, text boxes, equations). READ-ONLY: nothing is written here. No part stored: `pages` as it is."""
    try:
        # ONLY what code read from the file itself goes into the index. An AI's reading of a picture stays out of it for now:
        # the index also feeds code that decides things from a document's text (its equipment type, its kind), and an AI's
        # words must never decide those. The picture readings are served by this store and by the reading route.
        parts = [
            p
            for p in current(conn, document_id)
            if p["state"] == READ and p["method"] == FILE and p["kind"] not in TABLE_KINDS
        ]
    except Exception as exc:  # noqa: BLE001 - the index is never stopped by this store; the pages go in as they are
        log.info("document parts: not folded into the index (%s)", type(exc).__name__)
        return pages
    if not parts or not pages:
        return pages
    known = {n for n, _t in pages}
    last = max(known)
    add: dict[int, list[str]] = {}
    for page, text in as_page_text(parts).items():
        add.setdefault(page if page in known else last, []).append(text)
    return [
        (
            n,
            (str(t or "").rstrip() + "\n" + "\n".join(add[n])).strip()
            if n in add
            else t,
        )
        for n, t in pages
    ]


def request_index(conn, document_id: str) -> bool:
    """A READY document with a reading newer than its search index goes back to indexing (the upload worker re-reads its pages
    through `folded`), as a recognised scan does. True when it was sent back."""
    try:
        newest = conn.execute(
            f"SELECT MAX(at) FROM {TABLE} WHERE document_id = ? AND state = ? AND method = ?"
            f" AND kind NOT IN ({','.join('?' for _ in TABLE_KINDS)})",
            (document_id, READ, FILE, *TABLE_KINDS),
        ).fetchone()[0]
    except sqlite3.Error as exc:  # only "the table was never made" is nothing to index
        if "no such table" in str(exc):
            return False
        raise
    if not newest:
        return False
    from . import states

    row = conn.execute(
        "SELECT status, indexed_at FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    if (
        row is None
        or row[0] != states.READY
        or (row[1] and _when(row[1]) >= _when(newest))
    ):
        return False
    with conn:
        cur = conn.execute(
            "UPDATE documents SET status = ? WHERE id = ? AND status = ?",
            (states.CHUNKING, document_id, states.READY),
        )
    return cur.rowcount == 1


def _when(stamp: str) -> datetime:
    """A stored time as a moment (the app writes "...Z" and "+00:00" forms); one that cannot be read is the oldest."""
    try:
        got = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)
    return got if got.tzinfo else got.replace(tzinfo=UTC)
