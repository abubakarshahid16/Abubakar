"""Step 2 - resumable page-batch extraction.

PyMuPDF is not thread-safe; the official guidance is multiprocessing. Batches
are dispatched to at most two worker processes, but committed strictly in
order, so `jobs.last_completed_batch` is always a contiguous high-water mark
that a restart can trust.

Page rows are keyed on (document_id, page_no) and written with INSERT OR
REPLACE, so re-running a batch after a crash replaces rather than duplicates.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import logging
import os
from datetime import datetime, timezone

import pymupdf  # PyMuPDF

from . import number_pictures, ocr, reading_control, states
from . import stored_paths
from .config import settings
from .pdf_guard import open_pdf
from .quality import normalise_text
from . import tables as tables_mod
from .db import connect
from .rates import Timer, rate

log = logging.getLogger(__name__)

# Which pages go to recognition is decided HERE, per page, by
# `ocr.route_page` (audit F6) - detection only at this stage; ocr.py later
# consumes the flag via idx_pages_ocr. It used to be "fewer than 100 usable
# characters" alone, which never read a scanned page carrying a digital
# header, footer or DCC stamp (238 chars) and recorded nothing about it. The
# character floor is now `settings.ocr_min_usable_chars`, one rule of several,
# and the reason for every decision is stored on the page.
# A page this dense in mathematical symbols extracts as prose ABOUT maths with
# the maths missing. Flagged rather than silently degraded.
EQUATION_MARKERS = set("∫∑∏√±≤≥≠≈∞∂∇αβγδεθλμπρσφψωΓΔΘΛΞΠΣΦΨΩ")
# Proportion of tokens that look like broken maths before a page is flagged.
EQUATION_PAGE_RATIO = 0.25


def equation_density(text: str) -> float:
    """How much of this page reads as mathematical notation rather than words.

    PyMuPDF drops '=' and '+' from equations and flattens sub/superscripts, so
    an equation-dense page becomes prose ABOUT maths with the maths missing.
    Flagged the way needs_ocr is, so it is visible rather than quietly useless.
    """
    tokens = text.split()
    if not tokens:
        return 0.0
    hits = 0
    for t in tokens:
        if any(ch in EQUATION_MARKERS for ch in t):
            hits += 1
        elif len(t) <= 6 and any(ch.isdigit() for ch in t) and any(ch.isalpha() for ch in t):
            # "x2", "hm3", "ea1s" - a letter/digit blend left by a broken formula
            hits += 1
    return hits / len(tokens)



def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def page_count(pdf_path: str) -> int:
    with open_pdf(pdf_path) as doc:
        return doc.page_count


# ------------------------------------------------------------------ tables
#
# RULED TABLES ARE READ BY GEOMETRY, HERE, ONCE (audit 2026-09-27 F1).
# `get_text("text")` emits a table one CELL per line with no row or column
# structure, so the chunker saw "3.0" (a corrosion allowance) above
# "Hydrocarbon" (the next row's service) and read the pair as clause heading
# "3.0 Hydrocarbon"; the quality gate then dropped the rows as debris. The
# page text itself is NOT changed - classification, comparison and the page
# viewer all read `pages.text` - the table is stored BESIDE it, as rows plus
# the indices of the text lines it covers, so the chunker can emit the table
# as one structured block and keep its cells out of the prose.

#: Bump when what `page_tables` stores changes. Part of the chunk signature
#: through `pages.tables_json`, so a re-extraction is detected as new input.
#: 2 (2026-09-30, reading audit): tables on pages rotated 90/180/270 are
#: kept, their box and rows in the unrotated space the text is read in.
TABLE_READER_VERSION = "2"

#: A page with fewer vector paths than this has no ruling to find. Checked
#: first because `get_drawings` costs about a millisecond and `find_tables`
#: about 150 ms - measured on the synthetic corpus and the audit specs.
MIN_TABLE_PATHS = 6


def _raw_lines(page) -> tuple[list[str], list[tuple[float, float, float, float]]]:
    """Each text line of the page, IN THE ORDER `get_text("text")` emits them,
    with its bounding box. Verified line-for-line against the plain text on
    the audit and synthetic corpora; a page where the two disagree is caught
    by the caller and stores no tables rather than a wrong mapping."""
    texts: list[str] = []
    boxes: list[tuple[float, float, float, float]] = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            texts.append("".join(span["text"] for span in line["spans"]))
            boxes.append(tuple(line["bbox"]))
    return texts, boxes


# ROTATED PAGES (audit 2026-09-30, reading finding 1). `find_tables` works
# in the DISPLAYED page's coordinates - after /Rotate is applied - while
# `get_text("dict")` reports line boxes in the UNROTATED page space. On a page
# with rotation 90 or 270 the table box therefore never contained a single
# text line and every table on the page was discarded. Both are brought into
# the unrotated space, the one the text is read in: the box through
# `page.derotation_matrix`, and the rows rebuilt from each cell's derotated
# position so they read in the same order as the text lines (on a 90-degree
# page the displayed rows are the text's columns).


def _unrotated_bbox(bbox, derotate) -> tuple[float, float, float, float]:
    """`bbox` in the unrotated page space; unchanged when `derotate` is None."""
    if derotate is None:
        return tuple(bbox)
    r = pymupdf.Rect(bbox) * derotate
    r.normalize()
    return (r.x0, r.y0, r.x1, r.y1)


def _unrotated_rows(table, cells: list[list], derotate) -> list[list]:
    """The table's cell texts laid out as rows and columns of the UNROTATED
    page: each displayed cell is placed by its derotated top-left corner.
    A merged or missing cell leaves an empty string, as `extract()` does."""
    placed: list[tuple[float, float, str | None]] = []
    for i, row in enumerate(table.rows):
        for j, box in enumerate(row.cells):
            if box is None or i >= len(cells) or j >= len(cells[i]):
                continue
            x0, y0, _x1, _y1 = _unrotated_bbox(box, derotate)
            placed.append((round(y0, 1), round(x0, 1), cells[i][j]))
    ys = sorted({y for y, _x, _t in placed})
    xs = sorted({x for _y, x, _t in placed})
    grid: list[list] = [[None] * len(xs) for _ in ys]
    for y, x, text in placed:
        grid[ys.index(y)][xs.index(x)] = text
    return grid


def page_tables(page, raw_text: str) -> list[dict]:
    """`page_tables_checked(...)[0]` - the tables, for callers that do not ask why none."""
    return page_tables_checked(page, raw_text)[0]


def page_tables_checked(page, raw_text: str) -> tuple[list[dict], str | None]:
    """(tables, why not): `why not` is a slug when the reader FAILED on this
    page (#918: it used to return [] and nothing said it had failed), else None.

    Every ruled table on `page`: its rows and the text lines it covers.

    Each entry is {"bbox", "rows", "lines"}: `rows` are cell texts (the
    tables.py guards drop 1xN strips, character fragmentation and 50-column
    letter grids), `lines` the 0-based indices into `raw_text.split("\n")`
    whose centre lies inside the table. An empty list when the page has no
    ruling, no table, or a line mapping that cannot be trusted.
    """
    try:
        paths = page.get_drawings()
    except Exception as exc:  # noqa: BLE001 - geometry that defeats the reader
        log.debug("extract: get_drawings failed; no table (%s)", type(exc).__name__)
        return [], "table_get_drawings_failed"
    if len(paths) < MIN_TABLE_PATHS:
        return [], None
    try:
        found = page.find_tables(strategy="lines").tables
    except Exception as exc:  # noqa: BLE001 - same: no table rather than no page
        log.debug("extract: find_tables failed; no table (%s)", type(exc).__name__)
        return [], "table_find_failed"
    if not found:
        return [], None
    texts, boxes = _raw_lines(page)
    plain = raw_text.split("\n")
    if plain and plain[-1] == "":
        plain = plain[:-1]
    if plain != texts:
        return [], "table_line_mapping_untrusted"
    out: list[dict] = []
    claimed: set[int] = set()
    derotate = page.derotation_matrix if page.rotation % 360 else None
    for table in found:
        try:
            cells = table.extract()
            if derotate is not None:
                cells = _unrotated_rows(table, cells, derotate)
            rows = [[tables_mod._clean(normalise_text(c or "")) for c in row]
                    for row in cells]
        except Exception as exc:  # noqa: BLE001
            log.debug("extract: cells unreadable; skipped (%s)", type(exc).__name__)
            continue
        rows = [row for row in rows if any(cell for cell in row)]
        if not rows:
            continue
        width = max(len(r) for r in rows)
        if len(rows) < tables_mod.MIN_ROWS or width < tables_mod.MIN_COLUMNS:
            continue
        if width > tables_mod.MAX_COLUMNS or tables_mod._is_fragmented(rows):
            continue
        x0, y0, x1, y1 = _unrotated_bbox(table.bbox, derotate)
        lines = [
            i for i, (bx0, by0, bx1, by1) in enumerate(boxes)
            if i not in claimed
            and x0 - 1 <= (bx0 + bx1) / 2 <= x1 + 1
            and y0 - 1 <= (by0 + by1) / 2 <= y1 + 1
        ]
        if not lines:
            continue
        claimed.update(lines)
        out.append({"bbox": [round(v, 1) for v in (x0, y0, x1, y1)],
                    "rows": rows, "lines": lines})
    return out, None


def _tables_json(page, raw_text: str, text: str) -> str | None:
    """The page's tables as stored, or None. The line indices address the
    NORMALISED text the chunker reads, so normalisation must not have changed
    the line count - if it did, no mapping is stored."""
    if raw_text.count("\n") != text.count("\n"):
        return None
    found, failed = page_tables_checked(page, raw_text)
    if failed:
        # #918: the failure is stored with the page, so the chunker records it.
        return json.dumps({"v": TABLE_READER_VERSION, "tables": [], "failed": failed},
                          ensure_ascii=False, separators=(",", ":"))
    if not found:
        return None
    return json.dumps({"v": TABLE_READER_VERSION, "tables": found},
                      ensure_ascii=False, separators=(",", ":"))


def extract_batch(pdf_path: str, first_page: int, last_page: int
                  ) -> list[tuple[int, str, bool, bool, str | None, str | None]]:
    """Extract [first_page, last_page] inclusive, 1-based.

    Runs in a worker process. Opens the document itself - a pymupdf.Document
    cannot cross a process boundary. Returns plain tuples so the payload
    pickles cheaply: (page_no, text, needs_ocr, equation_heavy, ocr_route,
    tables_json).
    """
    out: list[tuple[int, str, bool, bool, str | None, str | None]] = []
    with open_pdf(pdf_path) as doc:
        for pno in range(first_page - 1, min(last_page, doc.page_count)):
            page = doc.load_page(pno)
            raw = page.get_text("text") or ""
            # Normalise here, once, so symbol-font control characters never
            # reach chunking. Leaving them in made real content look like
            # gibberish to the quality gate and silently excluded it.
            text = number_pictures.text_with_numbers(page, raw, normalise_text(raw), _raw_lines)
            route = ocr.route_page(page, text)
            eq_heavy = equation_density(text) >= EQUATION_PAGE_RATIO
            out.append((pno + 1, text, route.needs_ocr, eq_heavy, route.reason,
                        _tables_json(page, raw, text)))
    return out


def _office_rows(path: str) -> list[tuple] | None:
    """`extract_batch`-shaped rows for an office datasheet; None for a PDF.

    `needs_ocr` is False (there is no image to recognise), no routing reason
    is claimed (none was decided), and the rows are stored as the page's
    tables (`datasheet_inputs.tables_json`) so the chunker keeps them. A file
    `datasheet_inputs` refuses (a DOCTYPE, a bomb) RAISES, and the worker
    records the document as failed with that reason.
    """
    from . import datasheet_inputs

    if datasheet_inputs.office_kind(path) is None:
        return None
    reading = datasheet_inputs.read(path)
    if reading.notes:
        # Counts and positions only - never document text.
        log.info("office datasheet read with %d note(s): %s",
                 len(reading.notes), "; ".join(reading.notes[:10]))
    rows = []
    for p in reading.pages:
        text = normalise_text(p.text)
        rows.append((p.page_no, text, False, False, None,
                     datasheet_inputs.tables_json(p, text)))
    return rows


def _docx_rows(path: str) -> list[tuple] | None:
    """`extract_batch`-shaped rows for a Word document; None for anything else.

    W5b-01 (#525): a Word file is read by `docx_reader` with its structure
    kept. Its "pages" are reading units (an explicit page or section break, or
    a long stretch cut at a block boundary), numbered 1..n so every page-keyed
    table works unchanged; the CITATION of a Word chunk is its locator
    ("4.2 > para 3"), not that number. A file `docx_reader` refuses (a
    DOCTYPE, a bomb, not a Word document) RAISES; the worker records the
    document as failed with that reason.
    """
    from . import datasheet_inputs, docx_reader

    if datasheet_inputs.office_kind(path) != datasheet_inputs.KIND_DOCX:
        return None
    structure = docx_reader.read_structure(path)
    if structure.notes:
        # Counts only - never document text.
        log.info("word document read with %d note(s): %s", len(structure.notes),
                 "; ".join(structure.notes[:10]))
    return [(i, normalise_text(text), False, False, None, None)
            for i, text in enumerate(structure.pages, start=1)]


def _non_pdf_rows(path: str, doc_id: str | None = None) -> tuple[list[tuple] | None, bool]:
    """(rows, flow) for a workbook or Word document; (None, False) for a PDF.

    ONE_INTAKE_ENABLED: `intake.read` decides, and refuses what it cannot read
    (IntakeRefused: the worker records the document as failed with that
    reason). Off: the DATASHEET_OFFICE_INPUT / DOCX_INPUT_ENABLED seams as
    before. With DATASHEET_OFFICE_INPUT on, a Word file keeps the datasheet
    reader's own pages (its facts cite them); otherwise it is read with its
    structure. A PDF never takes this branch.

    WORD_PAGE_MARKERS_ENABLED: one numbering wherever a Word file is read, and its
    pictures go to the local OCR engine first, so their text is on the pages below.
    """
    if settings.word_page_markers_enabled and doc_id:
        from . import datasheet_inputs, word_pictures

        if datasheet_inputs.office_kind(path) == datasheet_inputs.KIND_DOCX:
            word_pictures.read_document(path)
    if settings.one_intake_enabled:
        from . import intake

        if intake.detect(path) == intake.KIND_PDF:
            return None, False
        result = intake.read(path)
        if doc_id:  # what was not read, or only partly, is stored with the document
            intake.store(doc_id, result)
        return intake.as_rows(result), result.flow
    docx_rows = (
        _docx_rows(path)
        if settings.docx_input_enabled
        and (settings.word_page_markers_enabled or not settings.datasheet_office_input)
        else None
    )
    if docx_rows is not None:
        return docx_rows, True
    return (_office_rows(path) if settings.datasheet_office_input else None), False


def _batches(total_pages: int, size: int, start_batch: int) -> list[tuple[int, int, int]]:
    """(batch_no, first_page, last_page), 0-based batch numbers, 1-based pages."""
    result = []
    n = 0
    page = 1
    while page <= total_pages:
        last = min(page + size - 1, total_pages)
        if n >= start_batch:
            result.append((n, page, last))
        page = last + 1
        n += 1
    return result


def _commit_batch(doc_id: str, job_id: str, batch_no: int, rows: list[tuple]) -> None:
    """Persist one batch and advance the checkpoint atomically.

    A row without a routing reason (a 4-tuple from an older caller) stores
    NULL reason and version, which reads as "not decided by the current
    rule" - stale, never as a decision nobody made. The tables element is
    optional too: a row from a caller that reads no tables (a test
    stand-in, an older worker) stores none.
    """
    conn = connect()
    payload = []
    for p, t, o, e, *rest in rows:
        reason = rest[0] if len(rest) > 0 else None
        tables = rest[1] if len(rest) > 1 else None
        payload.append((doc_id, p, t, len(t.strip()), int(o), int(e), batch_no, reason,
                        ocr.OCR_ROUTE_VERSION if reason is not None else None, tables))
    with conn:
        conn.executemany(
            """INSERT OR REPLACE INTO pages
               (document_id, page_no, text, char_count, needs_ocr, equation_heavy,
                batch_no, ocr_route, ocr_route_version, tables_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            payload,
        )
        done = conn.execute(
            "SELECT COUNT(*) AS c, COALESCE(SUM(needs_ocr),0) AS o,"
            " COALESCE(SUM(equation_heavy),0) AS e FROM pages WHERE document_id = ?",
            (doc_id,),
        ).fetchone()
        conn.execute(
            "UPDATE jobs SET last_completed_batch = ?, pages_done = ?, updated_at = ? WHERE id = ?",
            (batch_no, done["c"], _now(), job_id),
        )
        conn.execute(
            "UPDATE documents SET pages_done = ?, needs_ocr_pages = ?, status = ? WHERE id = ?",
            (done["c"], done["o"], "extracting", doc_id),
        )


#: The job stages this module owns: 'extract' while pages are read, 'chunk'
#: once it hands over (the same pair `ingest` resumes and reports on).
EXTRACT_STAGES = ("extract", "chunk")
_STAGE_MARKS = ",".join("?" * len(EXTRACT_STAGES))


def _mark_flow(conn, doc_id: str, pages: int) -> None:
    """A Word document is flow. WORD_PAGE_MARKERS_ENABLED: a file read before the
    switch held reading parts; its pages are now the file's own, and no row of the
    old numbering may stay behind."""
    with conn:
        conn.execute("UPDATE documents SET pagination = 'flow' WHERE id = ?", (doc_id,))
        if settings.word_page_markers_enabled:
            conn.execute(
                "UPDATE documents SET page_count = ? WHERE id = ?", (pages, doc_id)
            )
            conn.execute(
                "DELETE FROM pages WHERE document_id = ? AND page_no > ?",
                (doc_id, pages),
            )


def extract_document(doc_id: str, progress=None) -> dict:
    """Extract one document, resuming from its last completed batch.

    `progress` is called as progress(pages_done, total_pages) after each batch.
    """
    conn = connect()
    doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if doc is None:
        raise ValueError(f"unknown document {doc_id}")
    job = conn.execute(
        # #473 (DB-M3): THIS STAGE'S JOB, not the document's newest job. A
        # document also gets rows for later stages (a review, the facts
        # reader's failure marker, a standards extraction); the newest row
        # used to be taken whatever its stage, and this run's page progress
        # and 'done' were then written onto that other job.
        f"SELECT * FROM jobs WHERE document_id = ? AND stage IN ({_STAGE_MARKS})"
        " ORDER BY started_at DESC LIMIT 1", (doc_id, *EXTRACT_STAGES)
    ).fetchone()
    if job is None:
        raise ValueError(f"no extract job for {doc_id}")

    pdf_path = stored_paths.local(doc["stored_path"])
    if not os.path.exists(pdf_path):
        # Row survived but the bytes did not. Fail loudly in the record
        # rather than crashing the worker mid-queue.
        with conn:
            conn.execute(
                "UPDATE documents SET status='failed', error_code='extract_failed',"
                " error_message='stored file is missing' WHERE id = ?", (doc_id,))
            conn.execute(
                "UPDATE jobs SET state='failed', error_code='extract_failed',"
                " error_message='stored file is missing', updated_at=? WHERE id = ?",
                (_now(), job["id"]))
        return {"document_id": doc_id, "filename": doc["filename"], "pages_total": None,
                "pages_extracted": 0, "pages_extracted_this_run": 0, "needs_ocr": 0,
                "seconds": 0.0, "pages_per_sec": None, "resumed_from_batch": 0,
                "error": "stored file is missing"}

    office_rows, flow = _non_pdf_rows(pdf_path, doc_id)
    if flow:
        _mark_flow(conn, doc_id, len(office_rows))
    total = (len(office_rows) if office_rows is not None
             else doc["page_count"] or page_count(pdf_path))
    if doc["page_count"] is None:
        with conn:
            conn.execute("UPDATE documents SET page_count = ? WHERE id = ?", (total, doc_id))
            conn.execute("UPDATE jobs SET pages_total = ? WHERE id = ?", (total, job["id"]))

    start_batch = 0 if job["last_completed_batch"] is None else job["last_completed_batch"] + 1
    todo = _batches(total, settings.page_batch_size, start_batch)
    timer = Timer()
    pages_this_run = 0
    stopped = False

    if todo and office_rows is not None:
        _commit_batch(doc_id, job["id"], 0, office_rows)
        pages_this_run = len(office_rows)
        if progress:
            progress(len(office_rows), total)
    elif todo:
        # Two processes, never threads. Commit strictly in order so the
        # checkpoint stays a contiguous high-water mark.
        with cf.ProcessPoolExecutor(max_workers=settings.extract_processes) as pool:
            inflight: dict[int, cf.Future] = {}
            queue = list(todo)
            while queue or inflight:
                if reading_control.requested(conn, doc_id):
                    # "Stop reading this document": every committed batch is kept (the checkpoint), the rest
                    # is not started, and the state is left for the worker to write `stopped`.
                    for future in inflight.values():
                        future.cancel()
                    stopped = True
                    break
                while queue and len(inflight) < settings.extract_processes:
                    bno, first, last = queue.pop(0)
                    inflight[bno] = pool.submit(extract_batch, pdf_path, first, last)
                nxt = min(inflight)
                rows = inflight.pop(nxt).result()
                _commit_batch(doc_id, job["id"], nxt, rows)
                pages_this_run += len(rows)
                if progress:
                    cur = conn.execute(
                        "SELECT pages_done FROM documents WHERE id = ?", (doc_id,)
                    ).fetchone()["pages_done"]
                    progress(cur, total)

    elapsed = timer.seconds()
    if stopped:
        return {"document_id": doc_id, "filename": doc["filename"], "pages_total": total,
                "pages_extracted_this_run": pages_this_run, "seconds": elapsed,
                "pages_per_sec": rate(pages_this_run, elapsed), "resumed_from_batch": start_batch,
                "stopped": True}
    final = conn.execute(
        "SELECT COUNT(*) AS c, COALESCE(SUM(needs_ocr),0) AS o,"
        " COALESCE(SUM(equation_heavy),0) AS e FROM pages WHERE document_id = ?",
        (doc_id,),
    ).fetchone()
    with conn:
        # Extraction complete; chunking is step 3, so the document is not
        # "ready" - it has no searchable chunks yet.
        conn.execute(
            "UPDATE documents SET pages_done = ?, needs_ocr_pages = ?,"
            " equation_pages = ?, status = 'chunking' WHERE id = ?",
            (final["c"], final["o"], final["e"], doc_id),
        )
        conn.execute(
            "UPDATE jobs SET stage = 'chunk', state = 'done', pages_done = ?, updated_at = ? WHERE id = ?",
            (final["c"], _now(), job["id"]),
        )
    return {
        "document_id": doc_id,
        "filename": doc["filename"],
        "pages_total": total,
        "pages_extracted": final["c"],
        "needs_ocr": final["o"],
        "equation_heavy_pages": final["e"],
        "pages_extracted_this_run": pages_this_run,
        "seconds": elapsed,
        "pages_per_sec": rate(pages_this_run, elapsed),
        "resumed_from_batch": start_batch,
    }


#: Statuses a re-route may send back through the pipeline when it finds a
#: page that now needs recognition. READY and NO_SEARCHABLE_CONTENT may go to
#: CHUNKING (states.py); chunking skips unchanged text by its signature, so
#: the worker's cost is the new pages' recognition and whatever they change.
_REROUTE_RESUMABLE = (states.READY, states.NO_SEARCHABLE_CONTENT)


def reroute_document(doc_id: str, *, apply: bool = True) -> dict:
    """Re-decide OCR routing for an ALREADY-EXTRACTED document.

    Re-opens the stored PDF and runs `ocr.route_page` on each page against
    the text already stored in `pages` - nothing is re-extracted, re-chunked
    or re-embedded here. Pages whose decision is unchanged only get their
    reason and version recorded. When a page newly needs recognition and has
    none yet, a finished document is moved to CHUNKING so the ingestion
    worker picks it up: chunking is skipped as unchanged, the keyword index
    is rebuilt, and the OCR stage reads only the newly routed pages.

    `apply=False` computes the same answer and writes nothing (the estimate
    `scripts/reroute_ocr.py` prints by default). Counts only, never text.
    """
    conn = connect()
    doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if doc is None:
        raise ValueError(f"unknown document {doc_id}")
    result = {"document_id": doc_id, "pages": 0, "stale": 0, "newly_needs_ocr": 0,
              "no_longer_needs_ocr": 0, "requeued": False, "routes": {}, "error": None}
    if not os.path.exists(stored_paths.local(doc["stored_path"]) or ""):
        result["error"] = "stored file is missing"
        return result
    rows = conn.execute(
        "SELECT page_no, text, needs_ocr, ocr_route_version FROM pages"
        " WHERE document_id = ? ORDER BY page_no", (doc_id,)).fetchall()
    recognised = {r["page_no"] for r in conn.execute(
        "SELECT page_no FROM page_ocr WHERE document_id = ?", (doc_id,))}
    updates = []
    newly_pending = 0
    with open_pdf(stored_paths.local(doc["stored_path"])) as pdf:
        for r in rows:
            if not 1 <= r["page_no"] <= pdf.page_count:
                continue
            route = ocr.route_page(pdf.load_page(r["page_no"] - 1), r["text"] or "")
            result["pages"] += 1
            result["routes"][route.code] = result["routes"].get(route.code, 0) + 1
            if r["ocr_route_version"] != ocr.OCR_ROUTE_VERSION:
                result["stale"] += 1
            if route.needs_ocr and not r["needs_ocr"]:
                result["newly_needs_ocr"] += 1
                if r["page_no"] not in recognised:
                    newly_pending += 1
            elif r["needs_ocr"] and not route.needs_ocr:
                result["no_longer_needs_ocr"] += 1
            updates.append((int(route.needs_ocr), route.reason, ocr.OCR_ROUTE_VERSION,
                            doc_id, r["page_no"]))
    requeue = newly_pending > 0 and doc["status"] in _REROUTE_RESUMABLE
    result["requeued"] = requeue
    if not apply:
        return result
    with conn:
        conn.executemany(
            "UPDATE pages SET needs_ocr = ?, ocr_route = ?, ocr_route_version = ?"
            " WHERE document_id = ? AND page_no = ?", updates)
        conn.execute(
            "UPDATE documents SET needs_ocr_pages ="
            " (SELECT COALESCE(SUM(needs_ocr), 0) FROM pages WHERE document_id = ?)"
            " WHERE id = ?", (doc_id, doc_id))
        if requeue:
            states.check_transition(doc["status"], states.CHUNKING)
            conn.execute(
                "UPDATE documents SET status = ?, error_code = NULL, error_message = NULL"
                " WHERE id = ? AND status = ?", (states.CHUNKING, doc_id, doc["status"]))
    return result
