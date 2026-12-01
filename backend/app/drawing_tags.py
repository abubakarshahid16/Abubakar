"""TAGS ON A DRAWING, WITH WHERE THEY STAND (owner's permanent multimodal direction, 2 Dec 2026; package 010, milestone 4).

Measured before (2 Dec 2026, an invented vector P&ID): the app's own tag reader (`classification._tag_hits`) found 0 tags on a
drawing, because it reads a tag only after a "Tag No." label; an instrument circle's letters and number are two words ("FIC" above
"101"), so "FIC-101" stood nowhere in the text; and no position of any word of a vector drawing was kept.

This module reads the TEXT LAYER of a vector PDF page (the author's own text, read by code; never a picture reading, never an AI's
words) with each word's rectangle, and keeps the tags it finds, per page, with their positions:

  * line      a line number led by its size: 6"-P-1001-A1A, 2-CW-2003-B1 (the size first sets it apart from a document number);
  * instrument  letters and a loop number: FIC-101 printed as one word, or JOINED BY CODE from an instrument circle's letters above
              its number (two words, one centred above the other, close together), or side by side on one line; the join is said;
  * equipment one or two letters and a number: P-101A, V-2001, E-301A/B.
The kind is read from the letters (a guess, said as one: "TK-101" a tank, "TT-101" a transmitter); a tag's text is always printed
as it stands on the page (a joined one as its two words joined by a hyphen, and said).

Stored per document and file (`drawing_tags`, `drawing_tag_reads`): a new file of the document is read again, an old reading is never
served. A page with no text layer (a scan) is counted "no text layer: not read here", never "no tag". Read on demand: a search asks
only documents whose page text holds the tag's letters and digits, and reads those not read yet (`find`).

PERMISSIONS (CLAUDE.md rule 5): every search is limited to the documents the caller may read (an intersection). Nothing here sends
anything or calls a model. The way-back switch: `DRAWING_TAGS_ENABLED`.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

log = logging.getLogger(__name__)

READ_VERSION = "drawing-tags-1"
FROM_TEXT = "read from the drawing's text layer by code"
JOINED = "joined by code from the instrument circle's letters and number"
SIDE_BY_SIDE = "joined by code from letters and a number side by side"

_LINE = re.compile(r'^\d{1,2}(?:\.\d)?(?:"|”|in)?-[A-Z]{1,4}-\d{3,6}(?:-[A-Z0-9]{1,8}){0,4}$')
_INSTRUMENT_WORD = re.compile(r"^([A-Z]{2,4})-?(\d{2,5}[A-Z]?)$")
_EQUIPMENT = re.compile(r"^(?:\d{1,3}-)?([A-Z]{1,2})-(\d{2,5}[A-Z]?(?:/[A-Z])?)$")
_LETTERS = re.compile(r"^[A-Z]{2,4}$")
_LOOP = re.compile(r"^\d{2,5}[A-Z]?$")
#: The measured-variable first letters and the function last letters of an instrument tag (ISA 5.1); two-letter equipment codes
#: that would read as one are listed.
_FIRST = frozenset("AFPTLHDSZKWQEVJMBUX")
_LAST = frozenset("TICVEGYRSLHAZKQXO")
_EQUIPMENT_CODES = frozenset({"TK", "PK", "HX", "AC", "CT", "AG", "MX", "BL"})
_TRIM = ".,;:()[]{}"


@dataclass(frozen=True)
class Tag:
    tag: str
    kind: str
    rect: tuple[float, float, float, float]
    how: str


def norm(tag: str) -> str:
    """The tag for matching: letters and digits, upper case ("fic 101" = "FIC-101")."""
    return re.sub(r"[^A-Z0-9]", "", str(tag or "").upper().replace("”", '"'))


def _instrument(letters: str) -> bool:
    return letters not in _EQUIPMENT_CODES and letters[0] in _FIRST and letters[-1] in _LAST


def kind_of(word: str) -> str | None:
    """The kind of ONE word that is a whole tag, or None."""
    if _LINE.match(word):
        return "line"
    m = _INSTRUMENT_WORD.match(word)
    if m and _instrument(m.group(1)):
        return "instrument"
    if _EQUIPMENT.match(word):  # one or two letters (TK-101: two letters that are an equipment code)
        return "equipment"
    return None


def _union(a, b) -> tuple[float, float, float, float]:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _lone(items: list, i: int, height: float) -> bool:
    """No other word on the same line within two heights of word `i` (a table's header row is no instrument circle)."""
    r0 = items[i][0]
    return not any(
        k != i and abs(r[1] - r0[1]) <= 0.3 * height and (r0[0] - 2 * height <= r[2] <= r0[0] or r0[2] <= r[0] <= r0[2] + 2 * height)
        for k, (r, _w) in enumerate(items)
    )


def _alone(items: list, i: int, j: int, height: float) -> bool:
    """No other word on the same line within two heights before the letters or after the number."""
    (ra, _a), (rb, _b) = items[i], items[j]
    for k, (r, _w) in enumerate(items):
        if k in (i, j) or abs(r[1] - ra[1]) > 0.3 * height:
            continue
        if ra[0] - 2 * height <= r[2] <= ra[0] or rb[2] <= r[0] <= rb[2] + 2 * height:
            return False
    return True


def read_words(words: list[tuple]) -> list[Tag]:
    """The tags among a page's words (`page.get_text("words")`: x0, y0, x1, y1, text, ...). Pure: no file, no database."""
    items = [((float(w[0]), float(w[1]), float(w[2]), float(w[3])), str(w[4]).strip(_TRIM)) for w in words]
    tags: list[Tag] = []
    used: set[int] = set()
    # an instrument circle: letters with a loop number just below them (centred) or just after them on the same line
    for i, (ra, a) in enumerate(items):
        if not _LETTERS.match(a) or not _instrument(a):
            continue
        height = max(1.0, ra[3] - ra[1])
        best = None
        for j, (rb, b) in enumerate(items):
            if j == i or j in used or not _LOOP.match(b):
                continue
            centre_a, centre_b = (ra[0] + ra[2]) / 2, (rb[0] + rb[2]) / 2
            width = max(ra[2] - ra[0], rb[2] - rb[0], 1.0)
            below = (0 <= rb[1] - ra[3] <= 1.5 * height and abs(centre_a - centre_b) <= 0.6 * width
                     and _lone(items, i, height) and _lone(items, j, height))  # each alone on its line, as in a circle
            beside = (abs(rb[1] - ra[1]) <= 0.3 * height and 0 <= rb[0] - ra[2] <= height
                      and _alone(items, i, j, height))  # a pair alone on its line: never two words of a sentence ("1 TO 100")
            if below or beside:
                gap = (rb[1] - ra[3]) if below else (rb[0] - ra[2])
                if best is None or gap < best[0]:
                    best = (gap, j, JOINED if below else SIDE_BY_SIDE)
        if best is not None:
            _gap, j, how = best
            used |= {i, j}
            tags.append(Tag(f"{a}-{items[j][1]}", "instrument", _union(ra, items[j][0]), how))
    for i, (r, word) in enumerate(items):
        if i in used:
            continue
        kind = kind_of(word)
        if kind:
            tags.append(Tag(word, kind, r, FROM_TEXT))
    return tags


# ------------------------------------------------------------------ the store

_SCHEMA = """
CREATE TABLE IF NOT EXISTS drawing_tags (
    document_id TEXT NOT NULL, file_sha256 TEXT NOT NULL, page_no INTEGER NOT NULL, tag TEXT NOT NULL, norm TEXT NOT NULL,
    kind TEXT NOT NULL, x0 REAL NOT NULL, y0 REAL NOT NULL, x1 REAL NOT NULL, y1 REAL NOT NULL, how TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_drawing_tags_norm ON drawing_tags(norm);
CREATE INDEX IF NOT EXISTS idx_drawing_tags_doc ON drawing_tags(document_id);
CREATE TABLE IF NOT EXISTS drawing_tag_reads (
    document_id TEXT PRIMARY KEY, file_sha256 TEXT NOT NULL, version TEXT NOT NULL, pages_read INTEGER NOT NULL,
    pages_no_text INTEGER NOT NULL, tags INTEGER NOT NULL, state TEXT NOT NULL, read_at TEXT NOT NULL);
"""


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "drawing_tags_enabled", True))


def ensure(conn) -> None:
    conn.executescript(_SCHEMA)


def _document(conn, document_id: str):
    return conn.execute(
        "SELECT id, filename, sha256, stored_path, pagination FROM documents WHERE id = ?", (document_id,)
    ).fetchone()


def read_state(conn, document_id: str) -> dict | None:
    ensure(conn)
    row = conn.execute("SELECT * FROM drawing_tag_reads WHERE document_id = ?", (document_id,)).fetchone()
    return dict(row) if row else None


def read_document(conn, document_id: str) -> dict:
    """Read one document's tags from its text layer and keep them (replacing an older reading). A document that is no PDF, or whose
    file cannot be opened, is recorded with its state, never as "no tag"."""
    from . import pdf_guard, stored_paths

    ensure(conn)
    doc = _document(conn, document_id)
    if doc is None:
        return {"state": "missing"}
    sha = str(doc["sha256"] or "")
    state, pages_read, pages_no_text, found = "read", 0, 0, []
    if not str(doc["filename"] or "").lower().endswith(".pdf") or (dict(doc).get("pagination") == "flow"):
        state = "not a PDF drawing"
    else:
        try:
            with pdf_guard.open_pdf(stored_paths.local(doc["stored_path"])) as pdf:
                for index in range(pdf.page_count):
                    words = pdf.load_page(index).get_text("words")
                    if not words:
                        pages_no_text += 1  # a scan, or a blank page: not read here, never "no tag"
                        continue
                    pages_read += 1
                    found += [(index + 1, t) for t in read_words(words)]
        except Exception as exc:  # noqa: BLE001 - a file that cannot be opened is recorded as such, never as "no tag"
            log.info("drawing tags: a document could not be read (%s)", type(exc).__name__)
            state = "could not be opened"
    with conn:
        conn.execute("DELETE FROM drawing_tags WHERE document_id = ?", (document_id,))
        conn.executemany(
            "INSERT INTO drawing_tags(document_id,file_sha256,page_no,tag,norm,kind,x0,y0,x1,y1,how) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(document_id, sha, page, t.tag, norm(t.tag), t.kind, *t.rect, t.how) for page, t in found],
        )
        conn.execute(
            "INSERT OR REPLACE INTO drawing_tag_reads(document_id,file_sha256,version,pages_read,pages_no_text,tags,state,read_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (document_id, sha, READ_VERSION, pages_read, pages_no_text, len(found), state, datetime.now(UTC).isoformat(timespec="seconds")),
        )
    return {"state": state, "pages_read": pages_read, "pages_no_text": pages_no_text, "tags": len(found)}


def _current(conn, document_id: str) -> bool:
    doc = _document(conn, document_id)
    state = read_state(conn, document_id)
    return bool(doc and state and state["file_sha256"] == str(doc["sha256"] or "") and state["version"] == READ_VERSION)


def _candidates(conn, wanted: str, allowed: frozenset[str]) -> list[str]:
    """The readable documents whose page text holds the tag's letters and its digits (the only ones worth reading for it)."""
    letters = re.findall(r"[A-Z]+", wanted)
    digits = re.findall(r"\d+", wanted)
    if not digits or not allowed:
        return []
    terms = [t for t in [*letters, *digits] if t]
    ids = sorted(allowed)
    out: list[str] = []
    for i in range(0, len(ids), 500):
        part = ids[i : i + 500]
        where = " AND ".join("UPPER(p.text) LIKE ?" for _ in terms)
        rows = conn.execute(
            f"SELECT DISTINCT p.document_id FROM pages p WHERE p.document_id IN ({','.join('?' * len(part))}) AND {where}",
            (*part, *[f"%{t}%" for t in terms]),
        ).fetchall()
        out += [r[0] for r in rows]
    return out


def find(conn, tag: str, allowed, *, limit: int = 50) -> dict:
    """{"tag", "hits": [{document_id, page_no, tag, kind, rect, how}], "read_now", "documents_not_read": [...]}: where `tag` stands on
    the drawings the caller may read. "P-101" also finds "P-101A" and "P-101B" (a train's members); "FIC-101" finds the joined circle.
    Documents not read yet that may hold it are read first."""
    ensure(conn)
    wanted = norm(tag)
    allowed = frozenset(str(d) for d in (allowed or ()))
    if len(wanted) < 3 or not re.search(r"\d", wanted) or not enabled():
        return {"tag": tag, "hits": [], "read_now": 0, "documents_not_read": []}
    read_now, not_read = 0, []
    for doc in _candidates(conn, wanted, allowed):
        if not _current(conn, doc):
            state = read_document(conn, doc)
            read_now += 1
            if state["state"] not in ("read",):
                not_read.append({"document_id": doc, "why": state["state"]})
    ids = sorted(allowed)
    hits: list[dict] = []
    for i in range(0, len(ids), 500):
        part = ids[i : i + 500]
        rows = conn.execute(
            f"SELECT t.*, d.sha256 FROM drawing_tags t JOIN documents d ON d.id = t.document_id WHERE t.document_id IN "
            f"({','.join('?' * len(part))}) AND (t.norm = ? OR (t.norm LIKE ? AND t.norm GLOB ?)) ORDER BY t.document_id, t.page_no",
            (*part, wanted, f"{wanted}%", f"{wanted}[A-Z]*"),
        ).fetchall()
        hits += [_hit(r) for r in rows if r["file_sha256"] == str(r["sha256"] or "")]
    return {"tag": tag, "hits": hits[: max(0, int(limit))], "read_now": read_now, "documents_not_read": not_read}


def _hit(r) -> dict:
    return {"document_id": r["document_id"], "page_no": r["page_no"], "tag": r["tag"], "kind": r["kind"],
            "rect": [round(r["x0"], 1), round(r["y0"], 1), round(r["x1"], 1), round(r["y1"], 1)], "how": r["how"]}  # fmt: skip


def where_words(hit: dict) -> str:
    """"found on the drawing at x 286-308, y 193-213 of page 1 (read from the drawing's text layer by code)"."""
    x0, y0, x1, y1 = hit["rect"]
    return f"found on the drawing at x {x0:.0f}-{x1:.0f}, y {y0:.0f}-{y1:.0f} of page {hit['page_no']} ({hit['how']})"


def rects_of(conn, document_id: str, page_no: int, tag: str) -> list[tuple[float, float, float, float]]:
    """The rectangles of `tag` on one page of one document (its current file), for the page viewer's box."""
    ensure(conn)
    doc = _document(conn, document_id)
    if doc is None:
        return []
    rows = conn.execute(
        "SELECT x0,y0,x1,y1 FROM drawing_tags WHERE document_id = ? AND page_no = ? AND norm = ? AND file_sha256 = ?",
        (document_id, int(page_no), norm(tag), str(doc["sha256"] or "")),
    ).fetchall()
    return [(r[0], r[1], r[2], r[3]) for r in rows]


def tags_of(conn, document_id: str) -> list[dict]:
    """Every tag read on one document (its current file), page by page."""
    ensure(conn)
    try:
        rows = conn.execute(
            "SELECT t.*, d.sha256 FROM drawing_tags t JOIN documents d ON d.id = t.document_id WHERE t.document_id = ? "
            "ORDER BY t.page_no, t.y0, t.x0",
            (document_id,),
        ).fetchall()
    except sqlite3.Error:
        return []
    return [_hit(r) for r in rows if r["file_sha256"] == str(r["sha256"] or "")]
