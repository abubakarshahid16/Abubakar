"""THE KEPT READINGS OF A DRAWING'S LINES, AND HOW MUCH ONE READ MAY COST (`pid_graph`; owner priority 3, 2 Dec 2026).

Per document and file (`pid_graph_reads`, `pid_graph_pages`, `pid_graph_nodes`, `pid_graph_links`): a new file of the document is
read again and an old file's reading is never served; only a WHOLE reading ("read") is served.

COST IS BOUNDED. A dense CAD sheet can take many seconds, so a document is never read in one go on a shared line:
  * the idle backfill (`backfill_one`, on the ingestion worker's line only when no document waits) reads at most
    BACKFILL_SECONDS per step, gives way between pages as soon as real work waits, and KEEPS what it read: the next step goes on
    from the next page ("reading" record with its next page), so a long set is finished over several idle steps;
  * nothing is read at ingestion itself: a new drawing is picked up by the backfill once its tags are read;
  * a review never writes: it reads in memory at most REVIEW_PAGES pages within REVIEW_SECONDS (`read_file`, honouring the run's
    cancel), and names the pages past that limit "not read for connections yet" (`aim_review.pid_pages`).
A read whose record cannot be written is recorded as failed, else set aside for an hour, so it never heads the queue forever.
The backfill's page work runs in the low-priority reading process (`helper_process.READING`), never inside the server: 561 drawings
kept one core of the server busy for hours, and every page of the app waited beside it (24 Dec 2026).
All PDF work goes through `pdf_guard`, one page under the lock at a time. Local only, no model, nothing sent.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from datetime import UTC, datetime

from . import pid_graph as G

log = logging.getLogger(__name__)

READING, INTERRUPTED, NOT_PDF = "reading", "interrupted", "not a PDF drawing"
SET_ASIDE = "set aside"  # the document ended the reading process: what was read is kept and it waits an hour
BACKFILL_SECONDS = 20.0
SLICE_SECONDS = 2.0  # of one request to the reading process
REVIEW_PAGES, REVIEW_SECONDS = 20, 30.0
#: Documents whose record could not even be written: not asked again for an hour (in memory; a restart asks again).
_BACK_OFF: dict[str, float] = {}
BACK_OFF_SECONDS = 3600.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pid_graph_reads (
    document_id TEXT PRIMARY KEY, file_sha256 TEXT NOT NULL, version TEXT NOT NULL, state TEXT NOT NULL,
    next_page INTEGER NOT NULL DEFAULT 1, read_at TEXT NOT NULL, relaxed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pid_graph_pages (
    document_id TEXT NOT NULL, page_no INTEGER NOT NULL, state TEXT NOT NULL, loose_tags INTEGER NOT NULL DEFAULT 0,
    dense_tiles INTEGER NOT NULL DEFAULT 0, words_from TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (document_id, page_no));
CREATE TABLE IF NOT EXISTS pid_graph_nodes (
    document_id TEXT NOT NULL, page_no INTEGER NOT NULL, node_no INTEGER NOT NULL, tag TEXT NOT NULL, kind TEXT NOT NULL,
    shape TEXT NOT NULL, x0 REAL NOT NULL, y0 REAL NOT NULL, x1 REAL NOT NULL, y1 REAL NOT NULL,
    PRIMARY KEY (document_id, page_no, node_no));
CREATE TABLE IF NOT EXISTS pid_graph_links (
    document_id TEXT NOT NULL, page_no INTEGER NOT NULL, link_no INTEGER NOT NULL, kind TEXT NOT NULL, members TEXT NOT NULL,
    line_numbers TEXT NOT NULL, PRIMARY KEY (document_id, page_no, link_no));
"""


def ensure(conn) -> None:
    """The tables (statement by statement: `executescript` would commit a caller's open transaction)."""
    for statement in _SCHEMA.split(";"):
        if statement.strip():
            conn.execute(statement)
    # a table made before `next_page` existed (an early build of this store) gets the column; its rows are of an older version
    # and are read again
    have = {r[1] for r in conn.execute("PRAGMA table_info(pid_graph_reads)")}
    if "next_page" not in have:
        conn.execute(
            "ALTER TABLE pid_graph_reads ADD COLUMN next_page INTEGER NOT NULL DEFAULT 1"
        )
    # a pages table made before dense sheets were read tile by tile gets the column (its rows are read again: an older version)
    if "dense_tiles" not in {
        r[1] for r in conn.execute("PRAGMA table_info(pid_graph_pages)")
    }:
        conn.execute(
            "ALTER TABLE pid_graph_pages ADD COLUMN dense_tiles INTEGER NOT NULL DEFAULT 0"
        )
    if "words_from" not in {r[1] for r in conn.execute("PRAGMA table_info(pid_graph_pages)")}:
        # where a page's words came from (its text layer, or recognised text): rows made before are of an older version
        conn.execute("ALTER TABLE pid_graph_pages ADD COLUMN words_from TEXT NOT NULL DEFAULT ''")
    if (
        "relaxed" not in have
    ):  # read as a single-line or loop diagram (`plain_diagram`) when it was read
        conn.execute(
            "ALTER TABLE pid_graph_reads ADD COLUMN relaxed INTEGER NOT NULL DEFAULT 0"
        )


#: A single-line or loop diagram by its recorded class, title or file name: its runs are said as "line", never "process line", and a
#: connection need not hold a valve, vessel, pump or other equipment (`pid_graph.graph_of(relaxed=True)`).
_PLAIN_NAME = re.compile(
    r"single[\s_-]*line|(?<![a-z])sld(?![a-z])|(?<![a-z])loop[\s_-]*(?:diagram|drawing|sheet)",
    re.IGNORECASE,
)


def plain_diagram(conn, document_id: str) -> bool:
    row = conn.execute(
        "SELECT d.filename, c.doc_class, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id "
        "WHERE d.id = ?",
        (document_id,),
    ).fetchone()  # fmt: skip
    if row is None:
        return False
    return str(row[1] or "").upper() == "SLD" or bool(
        _PLAIN_NAME.search(f"{row[0] or ''} {row[2] or ''}")
    )


def read_file(
    path,
    *,
    start: int = 1,
    should_stop=None,
    max_pages=None,
    max_seconds=None,
    relaxed: bool = False,
    only=None,
    ocr_words=None,
    paused=None,
) -> tuple[str, dict, int, int]:
    """(state, {page: its graph}, next page, page count) of a PDF file from page `start`, one page under the PDF lock at a time;
    nothing is stored. `ocr_words(page)`: the recognised words of a page that holds lines but no text layer (its text drawn as
    lines), asked outside the PDF lock; None (a review) asks nothing. `paused()` (a review job runs or waits) is asked BEFORE each
    page is loaded: yes stops the read there (INTERRUPTED, that page next), nothing of it parsed. `only`: read just these pages (`drawing_tags.pages_to_read`), the others are passed over unread. Stopped between pages (never before the first) by `should_stop()`, `max_pages` or `max_seconds`:
    INTERRUPTED with the pages read so far and the next page. A file that cannot be opened or breaks part-way: ("failed: <class>",
    {}, start, 0), never "no connection"."""
    from . import pdf_guard

    pages: dict[int, G.PageGraph] = {}
    began, n, total = time.monotonic(), start, 0
    try:
        with pdf_guard.opened(str(path)) as pdf:
            with pdf_guard.held():
                total = pdf.page_count
            for n in range(start, total + 1):
                if only is not None and n not in only:
                    continue
                if paused is not None and paused():  # before the page is loaded: nothing parsed under the lock
                    return INTERRUPTED, pages, n, total
                if pages and (
                    (should_stop is not None and should_stop())
                    or (max_pages is not None and len(pages) >= max_pages)
                    or (
                        max_seconds is not None
                        and time.monotonic() - began >= max_seconds
                    )
                ):
                    return INTERRUPTED, pages, n, total
                with pdf_guard.held():
                    raw = G.raw_page(pdf.load_page(n - 1))
                if ocr_words is not None and _text_drawn_as_lines(raw):
                    words = ocr_words(n)
                    if words:
                        raw["words"], raw["words_from"] = words, G.OCR
                pages[n] = G.graph_of(raw, relaxed)
    except Exception as exc:  # noqa: BLE001 - said truthfully; nothing of a broken read is kept as current
        log.info("pid graph: a document could not be read (%s)", type(exc).__name__)
        return f"failed: {type(exc).__name__}", {}, start, 0
    return G.READ, pages, total + 1, total


def read_slice(path: str, start: int, only, relaxed: bool, ask_words: bool, words: list | None = None) -> tuple[dict, int, int, bool]:
    """(pages read, next page, page count, whether that next page needs its text recognised first): the pages from `start` on for about
    SLICE_SECONDS, in the reading process, the file opened once. `words`: what was recognised on page `start` (empty: nothing)."""
    from . import pdf_guard

    pages: dict[int, G.PageGraph] = {}
    began = time.monotonic()
    with pdf_guard.opened(path) as pdf:
        with pdf_guard.held():
            total = pdf.page_count
        for n in range(start, total + 1):
            if only is not None and n not in only:
                continue
            if pages and time.monotonic() - began >= SLICE_SECONDS:
                return pages, n, total, False
            with pdf_guard.held():
                raw = G.raw_page(pdf.load_page(n - 1))
            if ask_words and _text_drawn_as_lines(raw):
                if n != start or words is None:
                    return pages, n, total, True
                if words:
                    raw["words"], raw["words_from"] = words, G.OCR
            pages[n] = G.graph_of(raw, relaxed)
    return pages, total + 1, total, False


def pages_to_read(document_id: str) -> frozenset[int] | None:
    """`drawing_tags.pages_to_read` (it reads the text of every page of the document) in the reading process."""
    from . import drawing_tags
    from .db import connect

    return drawing_tags.pages_to_read(connect(), document_id)


def read_file_apart(path, *, start=1, should_stop=None, max_seconds=None, relaxed=False, only=None, ocr_words=None,
                    paused=None) -> tuple[str, dict, int, int]:  # fmt: skip
    """`read_file` for the idle backfill: the same answer, with the pages read in the low-priority reading process, a slice at a time.
    Between slices `paused()`, `should_stop()` and `max_seconds` are asked; a server that is stopping is INTERRUPTED at that page."""
    from . import helper_process

    pages: dict[int, G.PageGraph] = {}
    began, n, total, needs = time.monotonic(), start, None, False
    try:
        while total is None or n <= total:
            if paused is not None and paused():
                return INTERRUPTED, pages, n, total or 0
            if pages and ((should_stop is not None and should_stop())
                          or (max_seconds is not None and time.monotonic() - began >= max_seconds)):  # fmt: skip
                return INTERRUPTED, pages, n, total
            words = (ocr_words(n) or []) if needs else None  # recognised in a process of its own
            read, n, total, needs = helper_process.READING.run(read_slice, str(path), n, only, relaxed, ocr_words is not None, words)
            pages.update(read)
    except helper_process.ServerStopping:
        return INTERRUPTED, pages, n, total or 0
    except helper_process.HelperStopped:  # this page ended the reading process: what was read stays, the document waits an hour
        return SET_ASIDE, pages, n, total or 0
    except Exception as exc:  # noqa: BLE001 - as `read_file`: said truthfully, nothing of a broken read is kept
        log.info("pid graph: a document could not be read (%s)", type(exc).__name__)
        return f"failed: {type(exc).__name__}", {}, start, 0
    return G.READ, pages, n, total


def _text_drawn_as_lines(raw: dict) -> bool:
    """A page with lines enough to follow and no text layer: its words, if any, are drawn as lines."""
    return (G.MIN_VECTOR_ITEMS <= int(raw.get("items", 0)) <= G.MAX_ITEMS and int(raw.get("chars", 0)) < G.MIN_PAGE_CHARS
            and not raw.get("words"))  # fmt: skip


def ocr_enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "pid_ocr_words_enabled", True))


def review_waiting(conn) -> bool:
    """A review job is queued, running or retrying (the review-job check `rule_second_import.review_running` uses)."""
    from .rule_second_import import review_running

    try:
        return review_running(conn)
    except sqlite3.Error:
        return False


def recognised_words(stored_path: str, sha256: str):
    """`ocr_words` for `read_file`: one page's recognised lines (`ocr.page_lines`: the local recogniser in a child process, one
    page, nothing sent) cut into word boxes (`drawing_sheet.line_words`); None when the recogniser could not run (said as the
    page's own state: no tag read, never a tag absent)."""
    from . import drawing_sheet, ocr

    def words(page_no: int):
        try:
            return drawing_sheet.line_words(ocr.page_lines(stored_path, sha256, page_no))
        except ocr.PageLinesUnavailable as exc:
            log.info("pid graph: page not recognised (%s)", type(exc).__name__)
            return None

    return words


def _record(
    conn, document_id: str, sha: str, state: str, next_page: int, relaxed: bool = False
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO pid_graph_reads(document_id,file_sha256,version,state,next_page,read_at,relaxed) VALUES (?,?,?,?,?,?,?)",
        (document_id, sha, G.READ_VERSION, state, int(next_page), datetime.now(UTC).isoformat(timespec="seconds"), int(relaxed)),
    )  # fmt: skip


def _write(
    conn,
    document_id: str,
    sha: str,
    state: str,
    next_page: int,
    pages: dict,
    fresh: bool,
    relaxed: bool = False,
) -> None:
    """Keep the pages read (`fresh`: the document's older rows are cleared first) and the record."""
    with conn:
        if fresh:
            for table in ("pid_graph_pages", "pid_graph_nodes", "pid_graph_links"):
                conn.execute(
                    f"DELETE FROM {table} WHERE document_id = ?", (document_id,)
                )
        for n, g in pages.items():
            conn.execute("INSERT OR REPLACE INTO pid_graph_pages(document_id,page_no,state,loose_tags,dense_tiles,words_from) "
                         "VALUES (?,?,?,?,?,?)", (document_id, n, g.state, g.loose_tags, g.dense_tiles, g.words_from))  # fmt: skip
            conn.executemany(
                "INSERT OR REPLACE INTO pid_graph_nodes(document_id,page_no,node_no,tag,kind,shape,x0,y0,x1,y1) VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(document_id, n, x.no, x.tag, x.kind, x.shape, *x.rect) for x in g.nodes],
            )  # fmt: skip
            conn.executemany(
                "INSERT OR REPLACE INTO pid_graph_links(document_id,page_no,link_no,kind,members,line_numbers) VALUES (?,?,?,?,?,?)",
                [(document_id, n, k.no, k.kind, json.dumps(k.members), json.dumps(k.line_numbers)) for k in g.links],
            )  # fmt: skip
        _record(conn, document_id, sha, state, next_page, relaxed)


def _state(conn, document_id: str):
    try:
        return conn.execute(
            "SELECT r.file_sha256, r.version, d.sha256, r.state, r.next_page, r.relaxed FROM pid_graph_reads r JOIN documents d "
            "ON d.id = r.document_id WHERE r.document_id = ?",
            (document_id,),
        ).fetchone()  # fmt: skip
    except sqlite3.OperationalError as exc:
        # no table yet, or a table of an early build without `next_page` (a review never alters it): no reading
        if "no such table" in str(exc) or "no such column" in str(exc):
            return None
        raise


def _set_aside(document_id: str) -> None:
    """Not again for an hour, or a document that ends the reading process keeps the others from being read."""
    log.warning("pid graph: a document was set aside for an hour")
    _BACK_OFF[document_id] = time.monotonic() + BACK_OFF_SECONDS


def read_document(
    conn, document_id: str, *, should_stop=None, max_seconds=None, drawing: bool | None = None, paused=None, apart: bool = False
) -> dict:
    """Read one document's lines and keep them, going on from where an unfinished reading of the SAME file stopped. Stopped by
    `should_stop()` or `max_seconds`: what was read is kept and the record says "reading" with its next page. A file that cannot be
    read is recorded as failed (no page kept); a record that cannot be written is tried as a failed record, else set aside for an
    hour. `drawing`: an engineer confirmed the document as a drawing (or its class is P&ID): it is read on ALL its pages, never only
    the pages that pass the tag test (None: looked up here, as the review's own step does). `apart`: read in the
    reading process (`read_file_apart`)."""
    from . import stored_paths

    ensure(conn)
    doc = conn.execute(
        "SELECT filename, sha256, stored_path, pagination FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    if doc is None:
        return {"state": "missing"}
    sha, row = str(doc["sha256"] or ""), _state(conn, document_id)
    relaxed = plain_diagram(conn, document_id)
    resume = (
        row is not None
        and row[0] == sha
        and row[1] == G.READ_VERSION
        and row[3] == READING
        and bool(row[5]) == relaxed
    )
    start = int(row[4]) if resume else 1
    state, pages, next_page = NOT_PDF, {}, 1
    if (
        str(doc["filename"] or "").lower().endswith(".pdf")
        and dict(doc).get("pagination") != "flow"
    ):
        from . import drawing_tags, helper_process

        if drawing is None:
            from .aim_review.pid_pages import _drawing_paper

            drawing = _drawing_paper(conn, document_id)
        ocr_words = recognised_words(doc["stored_path"], sha) if ocr_enabled() else None
        read, only = read_file_apart if apart else read_file, None
        try:
            if not drawing:
                only = helper_process.READING.run(pages_to_read, document_id) if apart else drawing_tags.pages_to_read(conn, document_id)
        except helper_process.ServerStopping:
            return {"state": INTERRUPTED}  # nothing was read or written
        except helper_process.HelperStopped:
            _set_aside(document_id)
            return {"state": SET_ASIDE}
        state, pages, next_page, _total = read(stored_paths.local(doc["stored_path"]), start=start, should_stop=should_stop,
                                               max_seconds=max_seconds, relaxed=relaxed, only=only, ocr_words=ocr_words,
                                               paused=paused)  # fmt: skip
    if state == SET_ASIDE:
        _set_aside(document_id)
    kept = READING if state in (INTERRUPTED, SET_ASIDE) else state
    try:
        _write(conn, document_id, sha, kept, next_page, {} if kept.startswith("failed") else pages, fresh=not resume or kept.startswith("failed"), relaxed=relaxed)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - the record could not be written: a failed record, else an hour's back-off
        log.warning("pid graph: the reading could not be kept (%s)", type(exc).__name__)
        try:
            with conn:
                _record(conn, document_id, sha, f"failed: {type(exc).__name__}", 1)
        except Exception as again:  # noqa: BLE001 - not even that: set aside in memory
            log.warning(
                "pid graph: the failure could not be recorded either (%s)",
                type(again).__name__,
            )
            _BACK_OFF[document_id] = time.monotonic() + BACK_OFF_SECONDS
        return {"state": "failed"}
    read = sum(1 for g in pages.values() if g.state == G.READ)
    return {
        "state": kept,
        "pages": len(pages),
        "with_connections": read,
        "next_page": next_page,
    }


def current_pages(conn, document_id: str) -> dict[int, G.PageGraph] | None:
    """{page: its graph} of the document's CURRENT file, only for a WHOLE reading; None when it was never (wholly) read for that
    file or by this version, or the read failed. READ-ONLY: a database without the tables has no reading (a review never writes)."""
    row = _state(conn, document_id)
    if (
        row is None
        or row[0] != str(row[2] or "")
        or row[1] != G.READ_VERSION
        or row[3] != G.READ
        # its class changed since (a single-line or loop diagram now, or no longer): read again
        or bool(row[5]) != plain_diagram(conn, document_id)
    ):
        return None
    pages = {int(r[0]): G.PageGraph(r[1], loose_tags=int(r[2]), dense_tiles=int(r[3] or 0), words_from=str(r[4] or ""))
             for r in conn.execute("SELECT page_no, state, loose_tags, dense_tiles, words_from FROM pid_graph_pages "
                                   "WHERE document_id = ?", (document_id,))}  # fmt: skip
    for r in conn.execute("SELECT page_no,node_no,tag,kind,shape,x0,y0,x1,y1 FROM pid_graph_nodes WHERE document_id = ? "
                          "ORDER BY page_no, node_no", (document_id,)):  # fmt: skip
        if int(r[0]) in pages:
            pages[int(r[0])].nodes.append(
                G.Node(int(r[1]), r[2], r[3], r[4], (r[5], r[6], r[7], r[8]))
            )
    for r in conn.execute("SELECT page_no,link_no,kind,members,line_numbers FROM pid_graph_links WHERE document_id = ? "
                          "ORDER BY page_no, link_no", (document_id,)):  # fmt: skip
        if int(r[0]) in pages:
            pages[int(r[0])].links.append(
                G.Link(int(r[1]), r[2], json.loads(r[3]), json.loads(r[4]))
            )
    return pages


def backfill_one(conn=None) -> bool:
    """ONE step of the idle backfill: the oldest drawing whose tags were read for its current file and whose lines are not wholly
    read is read for at most BACKFILL_SECONDS, giving way between pages when real work waits (what it read is kept). False: nothing
    left, or switched off."""
    if not G.enabled():
        return False
    from . import drawing_tags
    from .db import connect

    conn = conn or connect()
    if review_waiting(conn):
        # a review job runs or waits: the line reader (and its recogniser) never competes with it; nothing is read or written and
        # the worker goes to its idle wait (False), so it never loops; the reading goes on from where it stopped afterwards
        return False
    ensure(conn)
    drawing_tags.ensure(conn)
    rows = conn.execute(
        "SELECT t.document_id FROM drawing_tag_reads t JOIN documents d ON d.id = t.document_id "
        "LEFT JOIN pid_graph_reads g ON g.document_id = t.document_id "
        "WHERE t.drawing = 1 AND t.state = 'read' AND t.file_sha256 = COALESCE(d.sha256, '') "
        "AND (g.document_id IS NULL OR g.file_sha256 != COALESCE(d.sha256, '') OR g.version != ? OR g.state = ?) "
        "ORDER BY d.uploaded_at, d.id LIMIT ?",
        (G.READ_VERSION, READING, 1 + len(_BACK_OFF)),
    ).fetchall()  # fmt: skip
    # a drawing read whole whose class changed since (a single-line or loop diagram now, or no longer): read again
    changed = [r[0] for r in conn.execute(
        "SELECT g.document_id, g.relaxed FROM pid_graph_reads g JOIN documents d ON d.id = g.document_id "
        "WHERE g.state = ? AND g.version = ? AND g.file_sha256 = COALESCE(d.sha256, '') ORDER BY d.uploaded_at, d.id",
        (G.READ, G.READ_VERSION)) if bool(r[1]) != plain_diagram(conn, r[0])]  # fmt: skip
    now = time.monotonic()
    pending = [
        d for d in [r[0] for r in rows] + changed if _BACK_OFF.get(d, 0.0) <= now
    ]
    if not pending:
        return False
    read_document(
        conn,
        pending[0],
        should_stop=lambda: drawing_tags.work_waiting(conn),
        max_seconds=BACKFILL_SECONDS,
        paused=lambda: review_waiting(conn),
        apart=True,
    )
    return True
