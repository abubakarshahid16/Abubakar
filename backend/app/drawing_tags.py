"""TAGS ON A DRAWING, WITH WHERE THEY STAND (owner's permanent multimodal direction, 2 Dec 2026; package 010, milestone 4).

Measured before (2 Dec 2026, an invented vector P&ID): the app's own tag reader (`classification._tag_hits`) found 0 tags on a
drawing, because it reads a tag only after a "Tag No." label; an instrument circle's letters and number are two words ("FIC" above
"101"), so "FIC-101" stood nowhere in the text; and no position of any word of a vector drawing was kept.

This module reads the TEXT LAYER of a vector PDF page (the author's own text, read by code; never a picture reading, never an AI's
words) with each word's rectangle, and keeps the tags it finds, per page, with their positions:

  * line      a line number led by its size: 6"-P-1001-A1A, 2-CW-2003-B1 (the size first sets it apart from a document number), or by
              its plant and unit numbers and then its size or, with no size, ended by a piping class (`_PLANT_LINE`);
  * instrument  letters and a loop number: FIC-101 printed as one word, or JOINED BY CODE from an instrument circle's letters above
              its number (two words, one centred above the other, close together), or side by side on one line; the join is said;
  * equipment one or two letters and a number: P-101A, V-2001, E-301A/B.
The kind is read from the letters (a guess, said as one: "TK-101" a tank, "TT-101" a transmitter); a tag's text is always printed
as it stands on the page (a joined one as its two words joined by a hyphen, and said).

DRAWING SHEETS PER PAGE (goal 11 step 1, 16 Dec 2026): while a document is read, each page is judged a drawing sheet or not by its
own features (`drawing_sheet`: size and orientation, drawn lines, picture share, no text layer, tags and P&ID or title-block words in
the text layer OR the recognised text); the sheets are kept (`drawing_sheet_pages`, reason codes only) and the line reader reads them
(`pages_to_read`). A document is a drawing when it is named one, passes the tag test, or holds a sheet; a document that is none of
these keeps no tag ("not a drawing"); one that is a drawing only by its sheets keeps the tags of its sheets only.

Stored per document and file (`drawing_tags`, `drawing_tag_reads`, `drawing_sheet_pages`): a new file of the document is read again, an old reading is never
served. A page with no text layer (a scan) is counted "no text layer: not read here", never "no tag". READ AT INGESTION ONLY (review
A of 29539505): after a document is ready, on the ingestion worker's line, one document at a time, and only a document that looks like
a drawing (`on_indexed`); or one document on request. A search looks up STORED tags only and counts the drawings not read yet; it
never reads a file inside a chat turn or a request. A word shaped like a tag that is a standard, material, rating, sensor type or a
header word is never a tag (`not_a_tag`). The kind is a guess from the letters, said as one ("looks like an instrument tag").

PERMISSIONS (CLAUDE.md rule 5): every search is limited to the documents the caller may read (an intersection). Nothing here sends
anything or calls a model. The way-back switch: `DRAWING_TAGS_ENABLED`.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from . import drawing_sheet

log = logging.getLogger(__name__)

READ_VERSION = "drawing-tags-4"  # 3: drawing sheets chosen per page (`drawing_sheet`); 4: pages stored turned, line numbers led by plant and unit
FROM_TEXT = "read from the drawing's text layer by code"
JOINED = "joined by code from the instrument circle's letters and number"
SIDE_BY_SIDE = "joined by code from letters and a number side by side"

_LINE = re.compile(r'^\d{1,2}(?:\.\d)?(?:"|”|in)?-[A-Z]{1,4}-\d{3,6}(?:-[A-Z0-9]{1,8}){0,4}$')
#: A line number led by its plant and unit numbers: 1200-55-3"-CW-9901-4AB5C06, or with no size when its last part is a piping class
#: (rating, material, digit, letter, digits: 1200-55-FL-9903-6XY7Z08). Without a size any other ending (a sheet, "REV1", "001A") is a
#: document's or a part's number, never a line.
_PLANT_LINE = re.compile(
    r'^(?:\d{2,4}-){1,3}(?:\d{1,2}(?:\.\d)?(?:"|”|in)-[A-Z]{1,4}-\d{3,6}(?:-[A-Z0-9]{1,8}){0,4}'
    r'|[A-Z]{1,4}-\d{3,6}-\d{1,2}[A-Z]{1,3}\d[A-Z]\d{1,2})$')
_INSTRUMENT_WORD = re.compile(r"^([A-Z]{2,4})-?(\d{2,5}[A-Z]?)$")
_EQUIPMENT = re.compile(r"^(?:\d{1,3}-)?([A-Z]{1,2})-(\d{2,5}[A-Z]?(?:/[A-Z])?)$")
_LETTERS = re.compile(r"^[A-Z]{2,4}$")
_LOOP = re.compile(r"^\d{2,5}[A-Z]?$")
#: The measured-variable first letters and the function last letters of an instrument tag (ISA 5.1); two-letter equipment codes
#: that would read as one are listed.
_FIRST = frozenset("AFPTLHDSZKWQEVJMBUX")
_LAST = frozenset("TICVEGYRSLHAZKQXO")
_EQUIPMENT_CODES = frozenset({"TK", "PK", "HX", "AC", "CT", "AG", "MX", "BL"})
_TRIM = ".,;:()[]{}?!'\""
#: Words that LOOK like a tag and are not one (review A of 29539505, rule 4): a standard (API-610, IS-2062), a material or grade
#: (SS316), a rating or size (PN16, DN50, CL150), a drawing's own header words (DWG-, SH-, QTY-, REV, ITEM, NO ...): a word led by
#: one of these letters is never a tag, and never joined to a number.
_NOT_TAG_LETTERS = frozenset(["API", "ASME", "ASTM", "ISO", "EN", "IS", "DIN", "BS", "JIS", "NACE", "SAES", "SAEP", "SAMSS", "IEC", "NFPA", "MSS", "AWS", "ANSI", "IEEE", "UL", "NEMA", "AISC", "ABS", "DNV", "GB", "GOST", "SANS", "SS", "CS", "DSS", "SDSS", "UNS", "GR", "GRD", "WCB", "WCC", "LCB", "CF", "CA", "SA", "SB", "PN", "DN", "CL", "NB", "NPS", "SCH", "NPT", "BSP", "ANSI", "DWG", "DRG", "SH", "SHT", "QTY", "REV", "ITEM", "NO", "NOS", "FIG", "TAB", "TBL", "PAGE", "DOC", "SEC", "CL", "CLS", "ZONE", "AREA", "STD", "SPEC", "TYPE", "SIZE", "PO", "NOTE", "HOLD", "MOD"])
#: A resistance thermometer's type (PT100, PT-1000, NI100, CU50): a sensor, never a loop number.
_SENSOR_TYPE = re.compile(r"^(?:PT|NI|CU)-?(?:50|100|500|1000)$")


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


def not_a_tag(word: str) -> bool:
    """A standard, material, rating, sensor type or header word shaped like a tag (`_NOT_TAG_LETTERS`, `_SENSOR_TYPE`)."""
    word = word.upper()
    if _SENSOR_TYPE.match(word):
        return True
    lead = re.match(r"^(?:\d{2,4}-){0,3}(?:\d{1,3}(?:\.\d)?(?:\"|”|IN)?-)?([A-Z]+)", word)
    return bool(lead) and lead.group(1) in _NOT_TAG_LETTERS


def kind_of(word: str) -> str | None:
    """The kind of ONE word that is a whole tag, or None (never a word `not_a_tag` names)."""
    if not_a_tag(word):
        return None
    if _LINE.match(word) or _PLANT_LINE.match(word):
        return "line"
    m = _INSTRUMENT_WORD.match(word)
    if m and _instrument(m.group(1)):
        return "instrument"
    if _EQUIPMENT.match(word):  # one or two letters (TK-101: two letters that are an equipment code)
        return "equipment"
    return None


def _union(a, b) -> tuple[float, float, float, float]:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


#: The alarm and trip levels printed at a circle's shoulder (high, low, high-high, low-low; ISA 5.1).
_ALARM = frozenset({"H", "HH", "HHH", "L", "LL", "LLL"})


def _near(items: list, i: int, height: float) -> list[int]:
    """The other words on word `i`'s line within two heights of it."""
    r0 = items[i][0]
    return [
        k
        for k, (r, _w) in enumerate(items)
        if k != i and abs(r[1] - r0[1]) <= 0.3 * height and (r0[0] - 2 * height <= r[2] <= r0[0] or r0[2] <= r[0] <= r0[2] + 2 * height)
    ]


def _lone(items: list, i: int, height: float) -> bool:
    """No other word on the same line within two heights of word `i` (a table's header row is no instrument circle). An alarm level
    printed beside a circle (`_ALARM`) is part of it, or of the circle next to it; two levels next to each other are a table's columns
    (a circle's own stand one above the other)."""
    return all(
        items[k][1] in _ALARM and not any(items[n][1] in _ALARM for n in _near(items, k, height))
        for k in _near(items, i, height)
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


#: A pressure gauge's words on the page: with them, a low-numbered PG tag is a gauge; without, "PG-12" is a page marker.
_GAUGE = re.compile(r"\bgauges?\b|\bgages?\b|\bpressure\s+indicat", re.IGNORECASE)
_PG = re.compile(r"^PG-?(\d+)")


def _page_marker(tag: str, gauge_words: bool) -> bool:
    """"PG-12" below 200 on a page with no gauge words: a page marker, never a pressure gauge (review of e7294840)."""
    m = _PG.match(tag)
    return bool(m) and int(m.group(1)) < 200 and not gauge_words


def _as_shown(r, turn: int) -> tuple[float, float, float, float]:
    """A word's rectangle as the reader of a page stored turned by `turn` degrees sees it (only where words stand to one another counts)."""
    x0, y0, x1, y1 = r
    return {90: (-y1, x0, -y0, x1), 180: (-x1, -y1, -x0, -y0), 270: (y0, -x1, y1, -x0)}.get(turn % 360, r)


def read_words(words: list[tuple], turn: int = 0) -> list[Tag]:
    """The tags among a page's words (`page.get_text("words")`: x0, y0, x1, y1, text, ...). Pure: no file, no database. `turn` is the
    page's own rotation (`page.rotation`): PyMuPDF gives the words of a turned page in the page's unturned frame, where a circle's number
    stands BESIDE its letters, so letters and numbers are joined as the page is shown; a tag's rectangle stays in the frame it came in."""
    given = [(float(w[0]), float(w[1]), float(w[2]), float(w[3])) for w in words]
    items = [(_as_shown(r, turn), str(w[4]).strip(_TRIM)) for r, w in zip(given, words, strict=True)]
    tags: list[Tag] = []
    used: set[int] = set()
    # an instrument circle: letters with a loop number just below them (centred) or just after them on the same line
    for i, (ra, a) in enumerate(items):
        # never "QTY", "SH" or "REV" with a number, and never an alarm level ("LL"): it stands beside a circle, it does not name one
        if not _LETTERS.match(a) or not _instrument(a) or a in _NOT_TAG_LETTERS or a in _ALARM:
            continue
        height = max(1.0, ra[3] - ra[1])
        best = None
        for j, (rb, b) in enumerate(items):
            if j == i or j in used or not _LOOP.match(b) or _SENSOR_TYPE.match(f"{a}{b}"):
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
            tags.append(Tag(f"{a}-{items[j][1]}", "instrument", _union(given[i], given[j]), how))
    for i, (_r, word) in enumerate(items):
        if i in used:
            continue
        kind = kind_of(word)
        if kind:
            tags.append(Tag(word, kind, given[i], FROM_TEXT))
    gauge_words = bool(_GAUGE.search(" ".join(w for _r, w in items)))
    return [t for t in tags if not _page_marker(t.tag, gauge_words)]


# ------------------------------------------------------------------ the store

_SCHEMA = """
CREATE TABLE IF NOT EXISTS drawing_tags (
    document_id TEXT NOT NULL, file_sha256 TEXT NOT NULL, page_no INTEGER NOT NULL, tag TEXT NOT NULL, norm TEXT NOT NULL,
    kind TEXT NOT NULL, x0 REAL NOT NULL, y0 REAL NOT NULL, x1 REAL NOT NULL, y1 REAL NOT NULL, how TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_drawing_tags_norm ON drawing_tags(norm);
CREATE INDEX IF NOT EXISTS idx_drawing_tags_doc ON drawing_tags(document_id);
CREATE TABLE IF NOT EXISTS drawing_tag_reads (
    document_id TEXT PRIMARY KEY, file_sha256 TEXT NOT NULL, version TEXT NOT NULL, pages_read INTEGER NOT NULL,
    pages_no_text INTEGER NOT NULL, tags INTEGER NOT NULL, state TEXT NOT NULL, read_at TEXT NOT NULL,
    drawing INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS drawing_sheet_pages (
    document_id TEXT NOT NULL, file_sha256 TEXT NOT NULL, page_no INTEGER NOT NULL, why TEXT NOT NULL,
    PRIMARY KEY (document_id, page_no));
"""


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "drawing_tags_enabled", True))


def ensure(conn) -> None:
    conn.executescript(_SCHEMA)


#: Names that say a document is a drawing (its recorded class, its title or its file name).
_DRAWING_CLASSES = frozenset({"P&ID", "SLD", "PLOT PLAN"})
_DRAWING_NAME = re.compile(r"p\s?&\s?id|\bpids?\b|drawing|\bdwg\b|\bdrg\b|layout|isometric|\biso\b|arrangement|plot\s+plan|\bsld\b"
                           r"|single\s+line|diagram|schematic|hook.?up|loop", re.IGNORECASE)  # fmt: skip


def named_drawing(conn, document_id: str) -> bool:
    """The document's recorded class, title or file name says it is a drawing (cheap: no page is read)."""
    row = conn.execute(
        "SELECT d.filename, c.doc_class, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id "
        "WHERE d.id = ?", (document_id,),
    ).fetchone()  # fmt: skip
    return _named_row(row)


def _named_row(row) -> bool:
    if row is None or not str(row["filename"] or "").lower().endswith(".pdf"):
        return False
    if str(row["doc_class"] or "").upper() in _DRAWING_CLASSES:
        return True
    return bool(_DRAWING_NAME.search(f"{row['filename'] or ''} {row['title'] or ''}"))


#: A document whose drawing pages begin within its first LOOK_PAGES pages (or that is named a drawing) is a drawing SET: its lines are
#: read on every page. A longer document whose drawing pages all stand past them (a contract or a procedure with drawings attached)
#: is read for lines on those pages only (`pages_to_read`): reading a 1,000-page text document line by line costs minutes for nothing.
LOOK_PAGES = 20


def _tag_count(text: str) -> int:
    """The number of DIFFERENT tags on a sparse page (400 words or fewer), never counting PG markers (a page number "PG-12" is no
    sign of a drawing); 0 for a page of more words."""
    words = str(text or "").split()
    if not 0 < len(words) <= 400:
        return 0
    return len({w.strip(_TRIM) for w in words if kind_of(w.strip(_TRIM)) and not _PG.match(w.strip(_TRIM))})


#: The tag test alone calls a document a drawing only on a stronger sign than one page of three tags (7 Dec 2026, review: on a live
#: copy 12 of 16 documents so found were company standards, one text page of 200 to 370 words holding three tag-like words):
#: two or more pages that pass, or one page with at least this many different tags.
STRONG_PAGE_TAGS = 4


def _passing(conn, document_id: str):
    """(page_no, different tags) for each page that passes the test (three different tags on a sparse page), in page order."""
    row = conn.execute("SELECT filename FROM documents WHERE id = ?", (document_id,)).fetchone()
    if row is None or not str(row["filename"] or "").lower().endswith(".pdf"):
        return
    for page in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,)):
        n = _tag_count(page["text"])
        if n >= 3:
            yield int(page["page_no"]), n


def drawing_text_pages(conn, document_id: str, *, first: bool = False) -> list[int]:
    """The pages of a PDF whose text is sparse and holds at least three different tags (a drawing is words placed on a picture; a
    specification is paragraphs), over ALL its pages (owner's second reviewer, 6 Dec 2026: drawing pages deep inside a long document
    were never looked at when only the first 20 pages were). `first`: stop at the first such page."""
    out = []
    for n, _tags in _passing(conn, document_id):
        out.append(n)
        if first:
            break
    return out


def tag_test_says_drawing(conn, document_id: str) -> bool:
    """The tag test alone: two or more passing pages, or one page with STRONG_PAGE_TAGS or more different tags."""
    seen = 0
    for _n, tags in _passing(conn, document_id):
        seen += 1
        if seen >= 2 or tags >= STRONG_PAGE_TAGS:
            return True
    return False


def looks_like_drawing(conn, document_id: str) -> bool:
    """A PDF named a drawing, or one the tag test says is a drawing (`tag_test_says_drawing`)."""
    return named_drawing(conn, document_id) or tag_test_says_drawing(conn, document_id)


def sheet_pages(conn, document_id: str) -> dict[int, str]:
    """{page: why} of the pages of the document's CURRENT file judged drawing sheets by their own features (`drawing_sheet`), as the
    last whole look at it by this version kept them; {} when it was not looked at yet."""
    try:
        rows = conn.execute(
            "SELECT s.page_no, s.why FROM drawing_sheet_pages s JOIN documents d ON d.id = s.document_id "
            "JOIN drawing_tag_reads r ON r.document_id = s.document_id "
            "WHERE s.document_id = ? AND s.file_sha256 = COALESCE(d.sha256, '') AND r.file_sha256 = s.file_sha256 AND r.version = ?",
            (document_id, READ_VERSION),
        ).fetchall()  # fmt: skip
    except sqlite3.OperationalError as exc:  # a database never looked at (a review never writes): no sheet known
        if "no such table" in str(exc):
            return {}
        raise
    return {int(r[0]): str(r[1]) for r in rows}


def pages_to_read(conn, document_id: str) -> frozenset[int] | None:
    """The pages whose LINES are read (`pid_graph_store`): the pages that pass the tag test together with the pages judged drawing
    sheets by their own features (`sheet_pages`), when the tag test's pages do not begin within the first LOOK_PAGES pages of a
    document not named a drawing; else None, every page (a drawing set, a document named a drawing, or one a caller chose to read
    with no page selected)."""
    if named_drawing(conn, document_id):
        return None
    pages = drawing_text_pages(conn, document_id)
    if pages and pages[0] <= LOOK_PAGES:
        return None
    chosen = set(pages) | set(sheet_pages(conn, document_id))
    return frozenset(chosen) if chosen else None


#: The state kept for a document the idle backfill looked at and found no drawing (asked again only for a new file). The older state
#: of a document judged by its first 20 pages only is never written now: such a document is looked at again, over all its pages.
NOT_A_DRAWING = "not a drawing: not read"
NOT_A_DRAWING_FIRST_PAGES = "not a drawing by its first 20 pages: not read"


def _pending(conn, limit: int = 20) -> list[str]:
    """Ready PDFs whose current file has no tag record yet, or was judged by its first 20 pages only (oldest first): what the idle
    backfill still has to look at."""
    from . import states

    ensure(conn)
    marks = ",".join("?" * len(states.ANSWERABLE_STATES))
    rows = conn.execute(
        f"""SELECT d.id FROM documents d LEFT JOIN drawing_tag_reads r ON r.document_id = d.id
            WHERE d.status IN ({marks}) AND LOWER(d.filename) LIKE '%.pdf'
              AND (r.document_id IS NULL OR r.file_sha256 != COALESCE(d.sha256, '') OR r.version != ? OR r.state = ?)
            ORDER BY d.uploaded_at, d.id LIMIT ?""",
        (*sorted(states.ANSWERABLE_STATES), READ_VERSION, NOT_A_DRAWING_FIRST_PAGES, int(limit) + len(_BACK_OFF)),
    ).fetchall()
    now = time.monotonic()
    return [r[0] for r in rows if _BACK_OFF.get(r[0], 0.0) <= now][: int(limit)]


def work_waiting(conn) -> bool:
    """A document waits for ingestion (any not-settled state): the idle backfill gives way at once."""
    from . import states

    settled = sorted(states.TERMINAL_STATES | {states.PARTIALLY_SEARCHABLE})
    return conn.execute(f"SELECT 1 FROM documents WHERE status NOT IN ({','.join('?' * len(settled))}) LIMIT 1", settled).fetchone() is not None


def backfill_one(conn=None) -> bool:
    """ONE step of the idle-time backfill (the ingestion worker calls it only when no document waits, at the lowest priority, and
    checks for real work again after each step): the oldest ready PDF not looked at yet is looked at page by page (`read_document`:
    each page judged a drawing sheet or not by its own features, `drawing_sheet`); one with no drawing page is recorded as no
    drawing (so it is not looked at again until its file changes). False: nothing left, or switched off."""
    if not enabled():
        return False
    from .db import connect

    conn = conn or connect()
    pending = _pending(conn, limit=1)
    if not pending:
        return False
    # every page is looked at for its own features (a drawing sheet deep inside a contract, or a sheet whose text is drawn as lines,
    # is found); a document with no drawing page is recorded as no drawing; gives way between slices when real work arrives
    from . import helper_process

    try:
        state = helper_process.READING.run(read_waiting, pending[0])["state"] if helper_process.apart() else \
            read_document(conn, pending[0], should_stop=lambda: work_waiting(conn), by_pages=True)["state"]  # fmt: skip
    except helper_process.ServerStopping:
        return False
    except helper_process.HelperStopped as exc:  # this file ended the reading process: not again at once, or nothing else is read
        log.warning("drawing tags: a document was set aside for an hour (%s)", exc)
        state = "failed"
    if state == "failed" and not _current(conn, pending[0]):
        _BACK_OFF[pending[0]] = time.monotonic() + BACK_OFF_SECONDS
    return True


def read_waiting(document_id: str) -> dict:
    """The backfill's reading of one document, in the reading process: page by page, giving way when a document waits to be read in."""
    from .db import connect

    conn = connect()
    return read_document(conn, document_id, should_stop=lambda: work_waiting(conn), by_pages=True)


def backfill_progress(conn) -> dict:
    """{"looked_at", "drawings_read", "tags", "pending"}: counts over the whole library (for an administrator), never a name."""
    ensure(conn)
    rows = conn.execute(
        "SELECT r.state, r.tags FROM drawing_tag_reads r JOIN documents d ON d.id = r.document_id "
        "WHERE r.file_sha256 = COALESCE(d.sha256, '') AND r.version = ?", (READ_VERSION,),
    ).fetchall()  # fmt: skip
    return {"looked_at": len(rows), "drawings_read": sum(1 for r in rows if r["state"] == "read"),
            "not_a_drawing_by_first_20_pages": sum(1 for r in rows if r["state"] == NOT_A_DRAWING_FIRST_PAGES),
            "failed": sum(1 for r in rows if str(r["state"]).startswith("failed")),
            "tags": sum(int(r["tags"] or 0) for r in rows), "pending": len(_pending(conn, limit=1_000_000))}  # fmt: skip


def on_indexed(document_id: str) -> None:
    """After a document is ready, on the ingestion worker's own line (one document at a time): a document that looks like a drawing
    has its tags read and kept. Never raises into the worker; never reads inside a chat turn or a request."""
    if not enabled():
        return
    try:
        from .db import connect

        conn = connect()
        if looks_like_drawing(conn, document_id):
            read_document(conn, document_id)
    except Exception as exc:  # noqa: BLE001 - logged by type only; a fault here never fails the ingestion worker
        log.warning("drawing tags: not read after indexing (%s)", type(exc).__name__)


def _document(conn, document_id: str):
    return conn.execute(
        "SELECT id, filename, sha256, stored_path, pagination, page_count FROM documents WHERE id = ?", (document_id,)
    ).fetchone()


def read_state(conn, document_id: str) -> dict | None:
    ensure(conn)
    row = conn.execute("SELECT * FROM drawing_tag_reads WHERE document_id = ?", (document_id,)).fetchone()
    return dict(row) if row else None


#: Pages read under the PDF lock at a time; the lock is released between slices (review of e7294840: a 3,000-page file held every PDF
#: read and new uploads for minutes).
SLICE_PAGES = 50
INTERRUPTED = "interrupted"
#: Documents whose tag record could not even be written: not asked again for an hour (kept in memory; a restart asks again).
_BACK_OFF: dict[str, float] = {}
BACK_OFF_SECONDS = 3600.0


def _write(conn, document_id: str, sha: str, found: list, pages_read: int, pages_no_text: int, state: str, drawing: int,
           sheets: dict | None = None) -> None:
    with conn:
        conn.execute("DELETE FROM drawing_tags WHERE document_id = ?", (document_id,))
        conn.execute("DELETE FROM drawing_sheet_pages WHERE document_id = ?", (document_id,))
        conn.executemany("INSERT INTO drawing_sheet_pages(document_id,file_sha256,page_no,why) VALUES (?,?,?,?)",
                         [(document_id, sha, n, why) for n, why in sorted((sheets or {}).items())])  # fmt: skip
        conn.executemany(
            "INSERT INTO drawing_tags(document_id,file_sha256,page_no,tag,norm,kind,x0,y0,x1,y1,how) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(document_id, sha, page, t.tag, norm(t.tag), t.kind, *t.rect, t.how) for page, t in found],
        )
        _state_row(conn, document_id, sha, pages_read, pages_no_text, len(found), state, drawing)


def _state_row(conn, document_id: str, sha: str, pages_read: int, pages_no_text: int, tags: int, state: str, drawing: int) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO drawing_tag_reads(document_id,file_sha256,version,pages_read,pages_no_text,tags,state,read_at,drawing)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (document_id, sha, READ_VERSION, pages_read, pages_no_text, tags, state, datetime.now(UTC).isoformat(timespec="seconds"), drawing),
    )


def read_document(conn, document_id: str, *, should_stop=None, by_pages: bool = False) -> dict:
    """Read one document's tags from its text layer and keep them (replacing an older reading), SLICE_PAGES pages at a time with the
    PDF lock released between slices. `should_stop()` (the idle backfill: real work is waiting) is asked between slices: when it says
    yes, nothing is kept and {"state": "interrupted"} comes back (the document is read again from its start later). A document that
    is no PDF, or whose file cannot be opened, is recorded with its state, never as "no tag"; when even the record cannot be written,
    a "failed" record is tried, else the document is set aside for an hour, so it never heads the queue forever. Each page is judged a
    drawing sheet or not (`drawing_sheet`) and the sheets are kept. `by_pages` (the idle backfill, nobody asked for this document):
    a document neither named a drawing nor passing the tag test keeps the tags of its sheets only, and with no sheet it is recorded
    as no drawing with no tag kept."""
    from . import pdf_guard, stored_paths

    ensure(conn)
    doc = _document(conn, document_id)
    if doc is None:
        return {"state": "missing"}
    sha = str(doc["sha256"] or "")
    state, pages_read, pages_no_text, found, sheets = "read", 0, 0, [], {}
    if not str(doc["filename"] or "").lower().endswith(".pdf") or (dict(doc).get("pagination") == "flow"):
        state = "not a PDF drawing"
    else:
        opened, page_at = False, 0
        try:
            recognised = _recognised_texts(conn, document_id)
            with pdf_guard.opened(stored_paths.local(doc["stored_path"])) as pdf:
                opened = True
                with pdf_guard.held():
                    total = pdf.page_count
                for start in range(0, total, SLICE_PAGES):
                    page_at = start + 1
                    if start and should_stop is not None and should_stop():
                        return {"state": INTERRUPTED, "pages_read": pages_read}
                    slice_words = []
                    for n in range(start, min(total, start + SLICE_PAGES)):
                        page_at = n + 1
                        with pdf_guard.held():  # one page under the lock at a time (counting a sheet's lines takes a moment)
                            page = pdf.load_page(n)
                            words, turn = page.get_text("words"), page.rotation
                            why = drawing_sheet.decide(drawing_sheet.measure(page, words, recognised.get(n + 1, "")))
                        slice_words.append((n + 1, words, turn))
                        if why:
                            sheets[n + 1] = why
                    for page_no, words, turn in slice_words:
                        if not words:
                            pages_no_text += 1  # a scan, or a blank page: not read here, never "no tag"
                            continue
                        pages_read += 1
                        found += [(page_no, t) for t in read_words(words, turn)]
        except Exception as exc:  # noqa: BLE001 - recorded truthfully, never as "no tag"; nothing of a broken read is kept as current
            log.info("drawing tags: a document could not be read (%s)", type(exc).__name__)
            # review of f8ca4745 (rule 4): the tags of the slices before the fault are NOT kept, or the pages after it would read as
            # holding no tag; the record says where the read stopped
            state = f"stopped at page {page_at} ({type(exc).__name__})" if opened else "could not be opened"
            found, pages_read, sheets = [], 0, {}
    try:
        by_name_or_tags = named_drawing(conn, document_id) or looks_like_drawing(conn, document_id)
        drawing = 1 if by_name_or_tags or sheets else 0
        if by_pages and state == "read" and not drawing:
            state = NOT_A_DRAWING  # every page was looked at: no drawing page, no tag kept
            found = []
        elif by_pages and not by_name_or_tags:
            found = [(n, t) for n, t in found if n in sheets]  # a contract's drawing sheets: only their tags are kept
        _write(conn, document_id, sha, found, pages_read, pages_no_text, state, drawing, sheets)
    except Exception as exc:  # noqa: BLE001 - the record could not be written: a failed record, else an hour's back-off
        log.warning("drawing tags: the reading could not be kept (%s)", type(exc).__name__)
        try:
            with conn:
                _state_row(conn, document_id, sha, 0, 0, 0, f"failed: {type(exc).__name__}", 0)
        except Exception as again:  # noqa: BLE001 - not even that: set aside in memory
            log.warning("drawing tags: the failure could not be recorded either (%s)", type(again).__name__)
            _BACK_OFF[document_id] = time.monotonic() + BACK_OFF_SECONDS
        return {"state": "failed", "pages_read": pages_read, "pages_no_text": pages_no_text, "tags": 0}
    return {"state": state, "pages_read": pages_read, "pages_no_text": pages_no_text, "tags": len(found)}


def _recognised_texts(conn, document_id: str) -> dict[int, str]:
    """{page: its recognised (OCR) text}, kept locally by the recogniser (`page_ocr`); {} when none."""
    try:
        return {int(r[0]): str(r[1] or "") for r in conn.execute(
            "SELECT page_no, text FROM page_ocr WHERE document_id = ?", (document_id,))}  # fmt: skip
    except sqlite3.OperationalError:
        return {}


def _current(conn, document_id: str) -> bool:
    doc = _document(conn, document_id)
    state = read_state(conn, document_id)
    return bool(doc and state and state["file_sha256"] == str(doc["sha256"] or "") and state["version"] == READ_VERSION)


def _unread_drawing(conn, document_id: str) -> bool:
    """A drawing-like document whose current record is not a whole reading: no record yet (a named drawing), or a read that failed,
    could not open the file or stopped part-way. A document recorded as no drawing is not one."""
    state = read_state(conn, document_id) if _current(conn, document_id) else None
    if state is None:
        return named_drawing(conn, document_id)
    said = str(state["state"] or "")
    return said != "read" and not said.startswith("not a")  # "not a drawing ...", "not a PDF drawing": no drawing to read


def not_read_yet(conn, allowed: frozenset[str]) -> int:
    """How many documents the caller may read are drawings whose tags were not (wholly) read for their current file: every lookup
    says so ("N drawing(s) not read for tags yet"), so a tag not found there is never presented as absent."""
    ensure(conn)
    ids = sorted(str(d) for d in allowed)
    total = 0
    for i in range(0, len(ids), 500):  # two joined lookups in one query per 500 documents, not several queries per document
        part = ids[i : i + 500]
        rows = conn.execute(
            "SELECT d.filename, d.sha256, c.doc_class, c.title, r.file_sha256, r.version, r.state "
            "FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id "
            "LEFT JOIN drawing_tag_reads r ON r.document_id = d.id "
            f"WHERE d.id IN ({','.join('?' * len(part))})", part,
        ).fetchall()  # fmt: skip
        for row in rows:
            current = row["state"] is not None and row["file_sha256"] == str(row["sha256"] or "") and row["version"] == READ_VERSION
            if not current:
                total += _named_row(row)
                continue
            said = str(row["state"] or "")
            total += said != "read" and not said.startswith("not a")
    return total


def unread_words(n: int) -> str | None:
    """THE one sentence every tag lookup adds when drawings were not (wholly) read for tags yet (rule 4: a tag not found there is
    never presented as absent): the tag route, chat and the query look-through. None when every drawing was read."""
    return f"{n} drawing(s) not read for tags yet: a tag not found here may still stand on them" if n else None


def names_a_tag(text: str) -> bool:
    """`text` names at least one word that is itself a tag by the drawing reader's rules."""
    return any(kind_of(w.strip(_TRIM).upper()) for w in (text or "").split())


def find(conn, tag: str, allowed, *, limit: int = 50) -> dict:
    """{"tag", "hits": [{document_id, page_no, tag, kind, rect, how, drawing}], "not_read_yet"}: where `tag` stands, among the STORED
    tags of the documents the caller may read (nothing is read here: tags are read at ingestion or on request). The tag is matched
    as a whole token: "fic 101" = "FIC-101"; a base tag finds its train's members ("P-101" -> "P-101A", "P-101B"), never a longer
    number. A word that is a standard, material or rating code is no tag."""
    ensure(conn)
    wanted = norm(tag)
    allowed = frozenset(str(d) for d in (allowed or ()))
    if len(wanted) < 3 or not re.search(r"\d", wanted) or not enabled() or not_a_tag(tag.strip(_TRIM)):
        return {"tag": tag, "hits": [], "not_read_yet": 0}
    ids = sorted(allowed)
    hits: list[dict] = []
    for i in range(0, len(ids), 500):
        part = ids[i : i + 500]
        rows = conn.execute(
            f"SELECT t.*, d.sha256, r.drawing FROM drawing_tags t JOIN documents d ON d.id = t.document_id "
            f"LEFT JOIN drawing_tag_reads r ON r.document_id = t.document_id WHERE t.document_id IN "
            f"({','.join('?' * len(part))}) AND (t.norm = ? OR t.norm GLOB ?) ORDER BY t.document_id, t.page_no",
            (*part, wanted, f"{wanted}[A-Z]"),
        ).fetchall()
        hits += [_hit(r) for r in rows if r["file_sha256"] == str(r["sha256"] or "")]
    return {"tag": tag, "hits": hits[: max(0, int(limit))], "not_read_yet": not_read_yet(conn, allowed)}


def _hit(r) -> dict:
    keys = r.keys()
    return {"document_id": r["document_id"], "page_no": r["page_no"], "tag": r["tag"], "kind": r["kind"],
            "rect": [round(r["x0"], 1), round(r["y0"], 1), round(r["x1"], 1), round(r["y1"], 1)], "how": r["how"],
            "drawing": bool(r["drawing"]) if "drawing" in keys and r["drawing"] is not None else False}  # fmt: skip


def kind_words(kind: str) -> str:
    """The kind as the guess it is (read from the letters): "looks like an instrument tag"."""
    return f"looks like {'an' if kind[0] in 'aeiou' else 'a'} {kind} tag"


def where_words(hit: dict) -> str:
    """"found on the drawing at x 286-308, y 193-213 of page 1 (...)"; on a document that is no drawing, "found on page 1 at x .., y ..".
    """
    x0, y0, x1, y1 = hit["rect"]
    at = f"x {x0:.0f}-{x1:.0f}, y {y0:.0f}-{y1:.0f}"
    place = f"found on the drawing at {at} of page {hit['page_no']}" if hit.get("drawing") else f"found on page {hit['page_no']} at {at}"
    return f"{place} ({hit['how']})"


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
            "SELECT t.*, d.sha256, r.drawing FROM drawing_tags t JOIN documents d ON d.id = t.document_id "
            "LEFT JOIN drawing_tag_reads r ON r.document_id = t.document_id WHERE t.document_id = ? ORDER BY t.page_no, t.y0, t.x0",
            (document_id,),
        ).fetchall()
    except sqlite3.Error:
        return []
    return [_hit(r) for r in rows if r["file_sha256"] == str(r["sha256"] or "")]
