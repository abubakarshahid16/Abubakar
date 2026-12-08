"""DRAWING AND SKETCH PAGES READ AS PICTURES BY THE CONNECTED CLAUDE APP, AT INGESTION AND IN IDLE TIME (owner order, 2 Dec 2026, after
the live test: "Every page that is mainly a drawing or sketch (datasheet sketches, P&ID pages, figures in standards) must be read as
a picture by the Claude app at ingestion, and the picture reading stored with its page, so chat, TQ and reviews can use it.
Back-fill existing documents."; CLAUDE.md rule 1: owner decisions of 1 Dec 2026 21:43 / 21:45 PKT and WORK PACKAGE 007).

WHICH PAGES: the pages of a PDF that hold more than their text (`aim_review.figure_pages.candidates`: a drawing or sketch drawn as
lines, a picture covering a real share of the page, a page with no text), and the pictures stored in a Word file. Among them the
DRAWING pages (`drawing_pages`: a document classed as a drawing, a sheet too dense for the line reader, and, in a document of any
kind, a page with no text layer after a page headed as drawings or shaped as a drawing sheet, `picture_drawing_pages`) are read
first in a pass. Code finds them locally; the review's own reader asks the app (`aim_review.parts.read`, reused as it is), so a page read here is never asked again by
a review, and a review's readings are never asked again here. Each reading is kept in the common store (`document_parts`, kind
page_picture / picture, method claude_mcp, labelled as an AI reading to be checked) with its page; chat, technical queries and the
review find it there (`part_search`, `aim_review.parts`).

WHAT MAY GO (CLAUDE.md rule 1): only through the connected Claude app (`claude_host.HostProvider`, feature LIBRARY, USD 0), never
the Claude API. Before a document is read: it is in the library (never an unfiled query attachment, never held out), someone may
open it (the person who asked, else its uploader, else an administrator; `who`), and the consent record is written (`record`: who,
why, ids only). Every request then passes the app's own send gate (`claude_approved.refusal` inside `claude_app_lane.app_request`):
the block file wins, the document counts as consented only for the app (`claude_app_lane.library_documents`).

WHEN: the automatic lines (a new upload queued at ingestion, the idle back-fill) are OFF until the owner turns them on
(LIBRARY_PICTURES_AUTO_ENABLED; owner, 2 Dec 2026: "Do the full back-fill only after the Sunday allowance reset, unless I add
usage"); an administrator's "read drawing pages now" (one document, or chosen pages) always runs. LARGE AND DENSE SHEETS are read
IN PARTS (`read_in_parts`; owner: "split each page into tiles"): overlapping parts rendered at TILE_DPI so small tags can be read,
one request a part, kept as ONE reading per page with each part's place on the sheet.

BOUNDS: one request at a time on one background line; a pass reads at most `figure_pages.MAX_PAGES` pages of one document (the
automatic limit; an administrator's "read drawing pages now" reads the next ones) and at most `BUDGET_SECONDS`; it gives way at once
when any other request waits for the app (a review step, a query draft, a chat answer) and is tried again later. With no app
connected nothing is sent and the pages say "not read yet (Claude app not connected)". The way back: LIBRARY_PICTURES_ENABLED=false.
Nothing here logs document text.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

from . import claude_host
from .config import settings

log = logging.getLogger(__name__)

STEP = "library_page_picture"
WHY_INGESTION, WHY_BACKFILL, WHY_ASKED = (
    "ingestion picture reading",
    "backfill picture reading",
    "read drawing pages now (administrator)",
)
NOT_CONNECTED = "not read yet (Claude app not connected)"
WHY_LATER = (
    "not read yet: the picture reading gave way to a review, a query or a chat answer using the Claude app, or was stopped; it is "
    "tried again in idle time"
)
PAST_LIMIT = (
    "not read yet: past the automatic limit of pages read as pictures in one document; an administrator can read the next pages "
    '("read drawing pages now")'
)
#: The longest one pass may spend asking the app, how long the line rests after giving way, and after a request the app left unanswered.
BUDGET_SECONDS, YIELD_SECONDS, PAUSE_SECONDS = 600.0, 60.0, 600.0
#: What the app is asked to give for a drawing or a sketch (added to the reader's own instructions).
DRAWING_NOTE = (
    " If it is a drawing, a sketch, a P&ID (also one pasted as a picture into a form), a datasheet sketch or a figure: give, "
    "described plainly, its symbols and their tags, the nozzles (with their marks, sizes and ratings where shown), levels, "
    "dimensions, notes, the line numbers, the connections (what joins what) and the flow arrows where they are visible. Write "
    '"not readable" for any part you cannot read clearly; never guess a value.'
)
#: Why a page goes to the picture lane although the page finder did not measure it so.
WHY_DENSE, WHY_CLASS = (
    "drawing: too many lines for the code's line reader",
    "drawing: its document is classed as a drawing",
)
SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string"},
        "reading": {"type": "string"},
        "not_understood": {"type": "string"},
    },
    "required": ["kind", "reading", "not_understood"],
}
DONE, WAITING, SKIPPED = "done", "waiting", "skipped"
_SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS picture_reading_passes (document_id TEXT PRIMARY KEY, file_sha256 TEXT NOT NULL, state TEXT NOT "
    "NULL, reason TEXT NOT NULL DEFAULT '', at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS picture_reading_consent (id TEXT PRIMARY KEY, document_id TEXT NOT NULL, user_id TEXT, who TEXT "
    "NOT NULL, why TEXT NOT NULL, created_at TEXT NOT NULL)",
)
_paused_until = 0.0
#: Documents whose pass broke unexpectedly: not asked again for an hour (in memory; a restart asks again).
_BACK_OFF: dict[str, float] = {}
BACK_OFF_SECONDS = 3600.0


def on() -> bool:
    return bool(getattr(settings, "library_pictures_enabled", True))


def auto_on() -> bool:
    """The automatic lines (a new upload queued at ingestion, the idle back-fill): OFF until the owner turns them on (owner, 2 Dec
    2026: "Do the full back-fill only after the Sunday allowance reset, unless I add usage"). An administrator's read-now always runs."""
    return on() and bool(getattr(settings, "library_pictures_auto_enabled", False))


def ensure(conn) -> None:
    for statement in _SCHEMA_SQL:
        conn.execute(statement)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ------------------------------------------------------------------ who may have it read, and the consent record


#: The consent record's role when no person asked and no uploader may open the document (the automatic lines only).
AUTOMATIC = "automatic, owner order of 2 Dec 2026, checked against administrator access"


def who(
    conn, document_id: str, user_id: str | None = None
) -> tuple[str | None, str] | None:
    """(user id, in what role) of someone who may open the document, or None (then nothing is read). Never an unfiled query
    attachment or a held-out document (no scope holds them). Sign-in off: the local scope. Else the person who asked, else the
    uploader, else an administrator."""
    from . import access

    if settings.auth_mode == access.AUTH_DISABLED:
        return (
            (None, "sign-in off")
            if access.unrestricted_scope().may_read(document_id)
            else None
        )
    if user_id:
        return (
            (user_id, "the person who asked")
            if access.scope_for_user(user_id).may_read(document_id)
            else None
        )
    uploader = conn.execute(
        "SELECT created_by FROM jobs WHERE document_id = ? AND created_by IS NOT NULL ORDER BY started_at LIMIT 1",
        (document_id,),
    ).fetchone()
    if uploader and access.scope_for_user(uploader[0]).may_read(document_id):
        return uploader[0], "uploader"
    admins = conn.execute(
        "SELECT ur.user_id FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE r.kind = 'capability' AND r.name = ? "
        "ORDER BY ur.user_id",
        (access.ADMIN_CAPABILITY,),
    ).fetchall()  # fmt: skip
    for (admin,) in admins:
        if access.scope_for_user(admin).may_read(document_id):
            # no person asked: recorded as automatic, never in an administrator's name
            return None, AUTOMATIC
    return None


def not_eligible(conn, document_id: str) -> str | None:
    """Why this document is never read here, or None. Only a READY document (`states.ANSWERABLE_STATES`) that is not a merged file
    kept apart (`merged_state.kept_apart_sql`: split into its parts, or being split): such a file is read through its parts, each a
    document of its own with its own name, checksum and block check; its own pages are never rendered and sent."""
    from . import merged_state, states

    row = conn.execute(
        "SELECT status FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    if row is None:
        return "not in the library"
    apart = merged_state.not_kept_apart(conn, "id")
    if (
        apart
        and conn.execute(
            f"SELECT 1 FROM documents WHERE id = ?{apart}", (document_id,)
        ).fetchone()
        is None
    ):
        return "a merged file read through its parts"
    if row[0] not in states.ANSWERABLE_STATES:
        return "not ready"
    return None


def record(conn, document_id: str, user_id: str | None, role: str, why: str) -> str:
    """The consent record, BEFORE anything is handed over: which document, who, in what role, why. Ids only."""
    ensure(conn)
    consent_id = str(uuid.uuid4())
    with conn:
        conn.execute(
            "INSERT INTO picture_reading_consent(id,document_id,user_id,who,why,created_at) VALUES (?,?,?,?,?,?)",
            (consent_id, document_id, user_id, role, why, _now()),
        )
    return consent_id


def _pass(conn, document_id: str, sha: str, state: str, reason: str = "") -> None:
    ensure(conn)
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO picture_reading_passes(document_id,file_sha256,state,reason,at) VALUES (?,?,?,?,?)",
            (document_id, sha, state, reason[:300], _now()),
        )


# ------------------------------------------------------------------ the reader: the review's picture-reader contract, answered by the app


class _Unanswered(Exception):
    """The app did not answer, or answered with something that is not a reading: the pass ends (the page is tried later)."""


class _AppReader:
    """`ask`, `meter`, `engine` as `aim_review.parts.read` expects, answered by the connected Claude app for ONE library document."""

    def __init__(
        self,
        stopped,
        *,
        schema: dict | None = None,
        note: str | None = None,
        step: str | None = None,
    ) -> None:
        from .aim_review import host_model

        # another library reading on the same lane (`pid_reading`) asks for its own answer shape; the gate is the same
        self.schema = SCHEMA if schema is None else schema
        self.note = DRAWING_NOTE if note is None else note
        self.step = STEP if step is None else step

        self.engine = (
            host_model.ENGINE
        )  # the reuse of `parts.read` asks the app only for this engine
        self.meter = SimpleNamespace(calls=[])
        self.cancel = SimpleNamespace(is_set=stopped)  # Stop ends a waiting request too
        self.unanswered = False
        self.refused = (
            False  # the app's own send gate refused the document: final for this file
        )

    def ask(self, *, step: str, model: str, system: str, cached: str | None, prompt: str, carries, max_tokens: int,
            effort: str | None = None, images: tuple[bytes, ...] = ()):  # fmt: skip
        from . import claude_app_lane, claude_approved, claude_spend
        from . import reasoning_provider as rp
        from . import technical_query_pictures as tqp

        del model, effort, step
        docs = frozenset(str(c) for c in carries or ())
        # fail closed: the gate is always told which document a picture belongs to
        if not docs:
            self.refused = True
            raise _Unanswered("no document declared")
        packet = rp.Packet(prompt=prompt, system=system + self.note + (cached or ""), num_ctx=8192, num_predict=int(max_tokens),
                           step=self.step, images=tuple(tqp._image(i) for i in images), json_schema=self.schema)  # fmt: skip
        try:
            with (
                claude_approved.carrying(docs),
                claude_app_lane.library_documents(docs),
            ):
                response = claude_host.HostProvider(
                    claude_host.LIBRARY, step=self.step
                ).reason(packet, cancel=self.cancel)
        except claude_host.HostRefused as exc:
            self.unanswered = True
            raise _Unanswered("the Claude app did not answer") from exc
        except claude_spend.DocumentNotApproved as exc:
            self.refused = True
            raise _Unanswered("the send gate refused it") from exc
        if response.finish_reason == "cancelled":
            raise _Unanswered("stopped")
        self.meter.calls.append(
            SimpleNamespace(model=response.model_tag, step=self.step, ok=True)
        )
        try:
            answer = json.loads(response.text)
        except (
            ValueError
        ) as exc:  # not a reading: never stored as "nothing to read"; tried again later
            raise _Unanswered("the answer was not a reading") from exc
        if not isinstance(answer, dict):
            raise _Unanswered("the answer was not a reading")
        return answer


def others_waiting() -> bool:
    """Another request waits for the connected app (a review step, a query draft, a chat answer): this line gives way."""
    from .aim_review import host_queue

    root = claude_host.queue_dir()
    for rid in host_queue.pending(root):
        body = host_queue._read(root / "requests" / f"{rid}.json") or {}
        if (
            body.get("feature") != claude_host.LIBRARY
        ):  # never its own request, which waits while it is answered
            return True
    return False


REFUSED_WORDS = "not read: the send gate refused it for the Claude app (a blocked file, or not allowed); not asked again for this file"


def _relabel(conn, document_id: str, since: str, refused: bool = False) -> None:
    """The rows this pass stored as stopped or past the review's page limit say, for the library, why and when they are read."""
    from . import document_parts as DP

    DP.create_table(conn)  # a document with nothing to read has stored nothing yet
    with conn:
        conn.execute(
            f"UPDATE {DP.TABLE} SET reason = ? WHERE document_id = ? AND state = ? AND method = ? AND at >= ? "
            "AND (reason LIKE 'not read: the review was stopped%' OR reason LIKE 'not read: the picture reader stopped%')",
            (
                REFUSED_WORDS if refused else WHY_LATER,
                document_id,
                DP.REFUSED,
                DP.CLAUDE_MCP,
                since,
            ),
        )
        conn.execute(
            f"UPDATE {DP.TABLE} SET reason = ? WHERE document_id = ? AND state = ? AND method = ? AND at >= ? "
            "AND reason LIKE 'past the limit of %'",
            (PAST_LIMIT, document_id, DP.REFUSED, DP.CLAUDE_MCP, since),
        )


def drawing_pages(conn, document_id: str, path=None) -> dict[int, str]:
    """{page: why} of the pages that go to the picture lane AS DRAWINGS although the page finder may not flag them so (live finding,
    2 Dec 2026: the code's line reader read 0 of the client's drawings): a page too dense for the line reader (`pid_graph_store`,
    too_many_lines), every page of a document classed as a drawing (its recorded class P&ID, SLD or plot plan, or an engineer
    confirmed it as a drawing), whose drawing is usually a picture pasted into a form, and, with the file's `path`, a page with no
    text layer that is a drawing by its place or its shape (`picture_drawing_pages`), in a document of any kind."""
    from . import pid_graph_store
    from .aim_review import drawing_pages as DWG
    from .pid_graph import TOO_DENSE

    out: dict[int, str] = {}
    row = conn.execute(
        "SELECT doc_class FROM document_classification WHERE document_id = ?",
        (document_id,),
    ).fetchone()
    if DWG.is_drawing(conn, document_id) or (
        row is not None and str(row[0] or "").upper() in DRAWING_CLASSES
    ):
        out.update(
            {
                int(r[0]): WHY_CLASS
                for r in conn.execute(
                    "SELECT page_no FROM pages WHERE document_id = ?", (document_id,)
                )
            }
        )
    for n, graph in (pid_graph_store.current_pages(conn, document_id) or {}).items():
        if graph.state == TOO_DENSE:
            out[n] = WHY_DENSE
    if path is not None:
        for n, why in picture_drawing_pages(conn, document_id, path).items():
            out.setdefault(n, why)
    return out


_KEPT: dict[tuple[str, str, str], dict[int, str]] = {}
_KEPT_MOST = 3000
_KEPT_LOCK = threading.Lock()  # page reads run on several threads: an insert while another thread evicts must not raise


def drawing_pages_kept(conn, document_id: str, sha: str, path) -> dict[int, str]:
    """`drawing_pages`, worked out once for a file checksum (a page-by-page read must not measure every page again each time)."""
    if not sha:  # no checksum, no way to know the file is the same one: never kept
        return drawing_pages(conn, document_id, path)
    key = (document_id, sha, str(path))  # the file (its place) and its checksum, not the document alone
    with _KEPT_LOCK:
        got = _KEPT.get(key)
    if got is None:
        got = drawing_pages(conn, document_id, path)  # the slow part runs outside the lock
        with _KEPT_LOCK:
            while len(_KEPT) >= _KEPT_MOST:
                _KEPT.pop(next(iter(_KEPT), None), None)
            _KEPT[key] = got
    return got


# ------------------------------------------------------------------ drawing pages that have no text layer, found by a general rule

#: A page with no text layer, or near none (the page model's own verdict at upload, `ocr.route_decision`, kept in `pages.needs_ocr`;
#: a row without it: fewer than `ocr_min_usable_chars` characters) is a DRAWING page, in a document of any kind (owner's second
#: reviewer, 6 Dec 2026: a contract part's P&ID markup sheets are picture-only pages after a page headed as P&ID markups; the drawing
#: reader had looked at 71 of 628 documents), when
#:   HEADED  it follows, alone or in an unbroken run of such pages, a page whose heading (its first HEADING_LINES lines) names
#:           drawings: P&ID, drawing, schematic, layout, sketch, isometric, plot plan, single line, general arrangement. A heading
#:           naming a LIST of drawings ("drawing list", "list of drawings", "drawing register") or a field label ("Drawing No.") does
#:           not count;
#:   SHEET   the page model says it is shaped as a drawing sheet: a large sheet (a side of LARGE_SHEET_PT points or more: A3 and
#:           larger), or lines drawn as a drawing (`figure_pages.MIN_DRAWN_STROKES` slanted or curved strokes AND MIN_RULED_LINES
#:           long level or upright lines; a text page whose letters were turned into outlines has only short curves).
#: Either way the page must hold something: a picture covering MIN_PICTURE_SHARE of it, or drawn strokes; a blank page is never a
#: drawing. A scanned TEXT page (no such heading before it, an A4 or letter sheet, no drawn lines; or a picture of text lines,
#: `scanned_text`, under either rule) is not a drawing page: it stays an
#: ordinary picture page (`figure_pages.candidates`, "no text"). Found locally by code; nothing is sent here.
WHY_HEADED = "drawing: a page with no text layer after a page headed as drawings"
WHY_SHEET = "drawing: a page with no text layer, shaped as a drawing sheet"
HEADING_LINES, LARGE_SHEET_PT, MIN_RULED_LINES, RULED_LINE_PT = 6, 1150.0, 20, 50.0
_DRAWINGS_HEADING = re.compile(
    r"p\s*&\s*i\s*ds?\b|\bp\.?i\.?d\.?s?\b|\bdrawings?\b|\bdwgs?\b|\bschematics?\b|\blayouts?\b|\bsketch(?:es)?\b|\bisometrics?\b"
    r"|\bplot\s+plans?\b|\bsingle[\s-]+line\b|\bgeneral\s+arrangements?\b",
    re.IGNORECASE,
)
_NOT_DRAWINGS_HEADING = re.compile(
    r"\b(?:list|index|register|schedule|log)\s+of\s+(?:drawings?|dwgs?)\b|\b(?:drawings?|dwgs?|drgs?)\s+(?:list|index|register|schedule|log)\b"
    r"|\b(?:drawing|dwg|drg)\.?\s*(?:no|nr|number|ref)\b",
    re.IGNORECASE,
)


def _bare(chars, needs_ocr) -> bool:
    """A page with no text layer or near none, by the page model's stored verdict (a row without one: by its characters)."""
    return int(needs_ocr or 0) == 1 or int(chars or 0) < int(
        getattr(settings, "ocr_min_usable_chars", 100)
    )


def names_drawings(text: str) -> bool:
    """The page's heading (its first HEADING_LINES non-empty lines) names drawings, not a list of them or a drawing-number field."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    heading = _NOT_DRAWINGS_HEADING.sub(" ", " ".join(lines[:HEADING_LINES]))
    return bool(_DRAWINGS_HEADING.search(heading))


def _stored(conn, document_id: str) -> dict[int, tuple[bool, str]]:
    """{page: (no text layer?, the start of its stored text)} of one document; the text only of the pages with no text layer and of
    the page before each (a heading is looked for nowhere else)."""
    bare = {int(r[0]): _bare(r[1], r[2]) for r in conn.execute(
        "SELECT page_no, char_count, needs_ocr FROM pages WHERE document_id = ?", (document_id,))}  # fmt: skip
    wanted = {n for n, b in bare.items() if b}
    wanted |= {n - 1 for n in wanted if n - 1 in bare}
    texts: dict[int, str] = {}
    if wanted:
        texts = {int(r[0]): str(r[1] or "") for r in conn.execute(
            "SELECT page_no, substr(text, 1, 2000) FROM pages WHERE document_id = ? AND page_no BETWEEN ? AND ?",
            (document_id, min(wanted), max(wanted))) if int(r[0]) in wanted}  # fmt: skip
    return {n: (b, texts.get(n, "")) for n, b in bare.items()}


def headed_pages(conn, document_id: str, stored=None) -> set[int]:
    """The pages with no text layer that follow, alone or in an unbroken run, a page headed as drawings (a divider page with a short
    heading has no text layer by the page model either: the run goes on after it). Stored pages only, no file is opened."""
    stored = _stored(conn, document_id) if stored is None else stored
    out: set[int] = set()
    led, last = False, None
    for n in sorted(n for n, (bare, _t) in stored.items() if bare):
        if last is None or n != last + 1:  # a new run: led by the page before it
            led = n - 1 in stored and names_drawings(stored[n - 1][1])
        led = led or names_drawings(stored[n][1])
        if led:
            out.add(n)
        last = n
    return out


def _shape(page) -> tuple[float, int, int]:
    """(share of the page covered by pictures, slanted or curved strokes, long level or upright lines) of one page; the counts stop
    once both reach their thresholds (a dense CAD sheet is not counted to the end)."""
    from .aim_review import figure_pages

    rect = page.rect
    area = abs(rect.width * rect.height) or 1.0
    share = 0.0
    for img in page.get_images(full=True):
        for r in page.get_image_rects(img[0]):
            r = r & rect
            if not r.is_empty:
                share += r.width * r.height / area
    strokes = ruled = 0
    for path in page.get_cdrawings():  # raw tuples, as the page finder reads them
        for it in path.get("items", ()):
            if it[0] == "c":
                a, b = it[1], it[4]
            elif it[0] == "l":
                a, b = it[1], it[2]
                dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
                if dx <= 1 or dy <= 1:
                    ruled += 1 if max(dx, dy) >= RULED_LINE_PT else 0
                    continue
            else:
                continue
            if abs(a[0] - b[0]) + abs(a[1] - b[1]) >= figure_pages.MIN_STROKE_PT:
                strokes += 1
        if strokes >= figure_pages.MIN_DRAWN_STROKES and ruled >= MIN_RULED_LINES:
            break
    return min(share, 1.0), strokes, ruled


#: A page that is only a picture (no drawn strokes) and shows SCANNED TEXT is never a drawing page, under either rule (a scanned
#: letter after a drawings heading, a scanned A3 text sheet): rendered at 72 dpi (a point a pixel), it shows at least TEXT_LINES
#: bands of text-line height (TEXT_LINE_PX), nearly all of one height (LINE_REGULAR of them within 35% of their median), and no
#: band taller than MAX_BLOCK of the page (a drawing's lines join its rows into tall blocks). Measured on the backup copy of live
#: (6 Dec 2026): it drops none of the drawing pages found there, and reads 55 of 292 other picture-only pages as scanned text.
TEXT_LINES, TEXT_LINE_PX, LINE_REGULAR, MAX_BLOCK, INK = 25, (4, 30), 0.8, 0.15, 140
_DARK = bytes(1 if v < INK else 0 for v in range(256))


def scanned_text(page) -> bool:
    """The page's picture shows lines of text (see TEXT_LINES), measured on a greyscale rendering; no model, nothing sent."""
    import statistics

    import pymupdf

    pix = page.get_pixmap(matrix=pymupdf.Matrix(1, 1), colorspace=pymupdf.csGRAY)
    w, h, data = pix.width, pix.height, pix.samples
    if not w or not h:
        return False
    runs, start = [], None
    for y in range(h + 1):
        ink = (
            y < h
            and data[y * pix.stride : y * pix.stride + w].translate(_DARK).count(1)
            > 0.004 * w
        )
        if ink and start is None:
            start = y
        elif not ink and start is not None:
            runs.append(y - start)
            start = None
    lines = [r for r in runs if TEXT_LINE_PX[0] <= r <= TEXT_LINE_PX[1]]
    if len(lines) < TEXT_LINES or max(runs) > MAX_BLOCK * h:
        return False
    median = statistics.median(lines)
    return sum(
        1 for r in lines if abs(r - median) <= 0.35 * median
    ) >= LINE_REGULAR * len(lines)


def picture_drawing_pages(conn, document_id: str, path) -> dict[int, str]:
    """{page: WHY_HEADED or WHY_SHEET} of the document's pages with no text layer that are drawings (see WHY_HEADED), measured
    locally under the PDF guard; {} for a file that is not a PDF or cannot be opened."""
    from . import pdf_guard
    from .aim_review import figure_pages

    stored = _stored(conn, document_id)
    bare = sorted(n for n, (no_layer, _t) in stored.items() if no_layer)
    if not bare or path is None:
        return {}
    headed = headed_pages(conn, document_id, stored)
    out: dict[int, str] = {}
    try:
        with pdf_guard.opened(str(path)) as pdf:
            for n in bare:
                with pdf_guard.held():
                    if not 1 <= n <= pdf.page_count:
                        continue
                    page = pdf.load_page(n - 1)
                    side = max(abs(page.rect.width), abs(page.rect.height))
                    share, strokes, ruled = _shape(page)
                    drawn = strokes >= figure_pages.MIN_DRAWN_STROKES
                    if share < MIN_PICTURE_SHARE and not drawn:
                        continue  # nothing on it: a blank page is never a drawing
                    if (
                        not drawn
                        and (n in headed or side >= LARGE_SHEET_PT)
                        and scanned_text(page)
                    ):
                        continue  # a picture of text lines: a scanned text page, never a drawing
                if n in headed:
                    out[n] = WHY_HEADED
                elif side >= LARGE_SHEET_PT or (drawn and ruled >= MIN_RULED_LINES):
                    out[n] = WHY_SHEET
    except Exception as exc:  # noqa: BLE001 - a file that cannot be measured adds no drawing page (the page finder still sees it)
        log.info(
            "library pictures: drawing pages not measured (%s)", type(exc).__name__
        )
        return {}
    return out


def headed_documents(conn, ids) -> set[str]:
    """Of `ids`, the documents holding a page with no text layer after a page headed as drawings (stored pages only)."""
    ids = list(ids)
    if not ids:
        return set()
    with_bare = set()
    for k in range(0, len(ids), 500):
        part = ids[k : k + 500]
        with_bare |= {r[0] for r in conn.execute(
            f"SELECT DISTINCT document_id FROM pages WHERE document_id IN ({','.join('?' * len(part))}) "
            "AND (needs_ocr = 1 OR char_count < ?)", (*part, int(getattr(settings, "ocr_min_usable_chars", 100))))}  # fmt: skip
    return {d for d in with_bare if headed_pages(conn, d)}


#: A page holding this much text, fewer drawn items than FEW_PATHS and no picture covering MIN_PICTURE_SHARE of it is a TEXT page:
#: never sent unless a person chose it (a class P&ID document's answer pages, a standard's clause pages with an equation or two).
TEXT_HEAVY_CHARS, FEW_PATHS, MIN_PICTURE_SHARE = 3000, 300, 0.25


def text_pages(conn, document_id: str, path) -> set[int]:
    """The document's text pages (see TEXT_HEAVY_CHARS), measured locally under the PDF guard."""
    from . import pdf_guard

    heavy = [int(r[0]) for r in conn.execute(
        "SELECT page_no FROM pages WHERE document_id = ? AND COALESCE(char_count, 0) >= ?", (document_id, TEXT_HEAVY_CHARS))]  # fmt: skip
    out: set[int] = set()
    if not heavy or path is None:
        return out
    with pdf_guard.opened(str(path)) as pdf:
        for n in heavy:
            if not 1 <= n <= pdf.page_count:
                continue
            with pdf_guard.held():
                page = pdf.load_page(n - 1)
                items = sum(len(p.get("items") or ()) for p in page.get_cdrawings())
                area = abs(page.rect.width * page.rect.height) or 1.0
                share = (
                    sum(
                        (r & page.rect).width * (r & page.rect).height
                        for img in page.get_images(full=True)
                        for r in page.get_image_rects(img[0])
                    )
                    / area
                )
            if items < FEW_PATHS and share < MIN_PICTURE_SHARE:
                out.add(n)
    return out


#: The recorded classes that make every page of a document a drawing page.
DRAWING_CLASSES = frozenset({"P&ID", "SLD", "PLOT PLAN"})


#: A large or dense sheet is read as a picture IN PARTS (owner, 2 Dec 2026: "split each page into tiles"): each part about TILE_PT
#: points a side (an A1 sheet: 4 x 3 parts), overlapping by TILE_OVERLAP so a tag cut at one edge is whole in the next, rendered at
#: TILE_DPI so small tags can be read; at most MAX_TILES parts a page and MAX_TILED_PAGES such pages a pass (one request a part).
TILE_PT, TILE_OVERLAP, TILE_DPI, MAX_TILES, MAX_TILED_PAGES, LARGE_PT = (
    700.0,
    0.08,
    150,
    12,
    5,
    1300.0,
)
TILE_NOTE = (
    " This picture is PART {k} of {total} of page {n} of the paper (x {x0:.0f}-{x1:.0f}% and y {y0:.0f}-{y1:.0f}% of the sheet). "
    "The parts overlap a little: a tag cut at an edge is whole in the next part. Read only what this part shows."
)
WHY_PARTS = "read in {total} parts"
PARTS_MISSED = ", {missed} not read"


def tiles(rect) -> list[tuple[float, float, float, float]]:
    """The overlapping parts of a sheet (x0, y0, x1, y1 in points), row by row: about TILE_PT a side, at most MAX_TILES."""
    import math

    side = TILE_PT
    while math.ceil(rect.width / side) * math.ceil(rect.height / side) > MAX_TILES:
        side *= 1.15
    cols, rows = (
        max(1, math.ceil(rect.width / side)),
        max(1, math.ceil(rect.height / side)),
    )
    w, h = rect.width / cols, rect.height / rows
    pad_w, pad_h = w * TILE_OVERLAP, h * TILE_OVERLAP
    return [(max(rect.x0, rect.x0 + c * w - pad_w), max(rect.y0, rect.y0 + r * h - pad_h),
             min(rect.x1, rect.x0 + (c + 1) * w + pad_w), min(rect.y1, rect.y0 + (r + 1) * h + pad_h))
            for r in range(rows) for c in range(cols)]  # fmt: skip


def _tile_png(path, page_no: int, box) -> tuple[bytes | None, tuple]:
    """(PNG of one part of the page at TILE_DPI, the page's rectangle), under the PDF guard."""
    import pymupdf

    from . import part_reading as PR
    from . import pdf_guard

    with pdf_guard.opened(str(path)) as pdf, pdf_guard.held():
        page = pdf.load_page(page_no - 1)
        png = page.get_pixmap(clip=pymupdf.Rect(*box), dpi=TILE_DPI).tobytes("png")
        rect = page.rect
    return PR.to_png(png)[0], (rect.x0, rect.y0, rect.width or 1.0, rect.height or 1.0)


def _to_tile(path, extra: dict, only) -> list[int]:
    """The pages read in parts: a sheet too dense for the line reader, or a large sheet (a side over LARGE_PT points) among the pages
    a person chose or the pages of a document classed as a drawing."""
    from . import pdf_guard

    wanted = sorted(set(only) if only is not None else set(extra))
    out = []
    with pdf_guard.opened(str(path)) as pdf:
        for n in wanted:
            if not 1 <= n <= pdf.page_count:
                continue
            with pdf_guard.held():
                rect = pdf.load_page(n - 1).rect
            if extra.get(n) == WHY_DENSE or max(rect.width, rect.height) > LARGE_PT:
                out.append(n)
    return out


def read_in_parts(
    conn, document_id: str, sha: str, extra: dict, only, reader, stopped
) -> frozenset[int]:
    """Read large and dense sheets as pictures in overlapping parts (`tiles`), one request a part, and keep ONE reading per page:
    each part's reading under its place on the sheet. The pages handled here (read, or left for the next pass) are returned, so the
    whole-page reader skips them. A page already read is never asked again."""
    from . import document_parts as DP
    from .aim_review import figure_pages, unread

    ref = unread._ref(conn, document_id)
    if ref is None or ref["path"] is None or ref["word"]:
        return frozenset()
    have = DP.state_of(DP.of(conn, document_id, sha))
    todo = [n for n in _to_tile(ref["path"], extra, only)
            if have.get((figure_pages.KIND, n), {}).get("state") not in (DP.READ, DP.NO_TEXT, DP.NOT_READABLE)]  # fmt: skip
    for count, n in enumerate(todo):
        if count >= MAX_TILED_PAGES or stopped():
            reason = WHY_LATER if stopped() else PAST_LIMIT
            with conn:
                DP.put(conn, document_id, figure_pages.KIND, n, method=DP.CLAUDE_MCP, state=DP.REFUSED, page_no=n,
                       reason=reason, file_sha256=sha)  # fmt: skip
            continue
        _read_one_in_parts(conn, document_id, sha, ref["path"], n, reader, stopped)
    return frozenset(todo)


def _read_one_in_parts(
    conn, document_id: str, sha: str, path, n: int, reader, stopped
) -> None:
    import pymupdf

    from . import document_parts as DP
    from . import part_reading as PR
    from . import pdf_guard
    from .aim_review import figure_pages

    with pdf_guard.opened(str(path)) as pdf, pdf_guard.held():
        rect = pdf.load_page(n - 1).rect
    boxes = tiles(pymupdf.Rect(rect))
    said, used, read, missed = [], "", 0, 0
    for k, box in enumerate(boxes, 1):
        if stopped():
            with conn:
                DP.put(conn, document_id, figure_pages.KIND, n, method=DP.CLAUDE_MCP, state=DP.REFUSED, page_no=n,
                       reason=WHY_LATER, file_sha256=sha)  # fmt: skip
            return
        png, (x0, y0, w, h) = _tile_png(path, n, box)
        place = {"x0": (box[0] - x0) / w * 100, "x1": (box[2] - x0) / w * 100, "y0": (box[1] - y0) / h * 100,
                 "y1": (box[3] - y0) / h * 100}  # fmt: skip
        if png is None:
            missed += 1
            said.append(f"[part {k} of {len(boxes)}: x {place['x0']:.0f}-{place['x1']:.0f}%, y {place['y0']:.0f}-{place['y1']:.0f}%] "
                        "not read: the part could not be made into a picture small enough to hand over")  # fmt: skip
            continue
        note = TILE_NOTE.format(k=k, total=len(boxes), n=n, **place)
        try:
            answer = reader.ask(step=PR.STEP, model="", system=PR.SYSTEM + note, cached=None, carries={document_id},
                                prompt=f"This is part {k} of {len(boxes)} of page {n} of the paper. Read it.",
                                max_tokens=PR.MAX_OUTPUT_TOKENS, images=(png,))  # fmt: skip
        except _Unanswered:
            with conn:
                DP.put(conn, document_id, figure_pages.KIND, n, method=DP.CLAUDE_MCP, state=DP.REFUSED, page_no=n,
                       reason=REFUSED_WORDS if reader.refused else WHY_LATER, file_sha256=sha)  # fmt: skip
            return
        text, _kind = PR.said(answer)
        read += 1 if text else 0
        used = reader.meter.calls[-1].model if reader.meter.calls else used
        said.append(f"[part {k} of {len(boxes)}: x {place['x0']:.0f}-{place['x1']:.0f}%, y {place['y0']:.0f}-{place['y1']:.0f}%]\n"
                    + (text or "nothing more than its text"))  # fmt: skip
    if not read:  # no part read: never stored as read; a sheet whose parts could not be handed over says so
        state = DP.NOT_READABLE if missed == len(boxes) else DP.NO_TEXT
        reason = (
            PR.WHY_HUGE
            if state == DP.NOT_READABLE
            else "the page's picture holds nothing more than its text"
        )
        with conn:
            DP.put(conn, document_id, figure_pages.KIND, n, method=DP.CLAUDE_MCP, state=state, page_no=n, model=used,
                   reason=reason, file_sha256=sha)  # fmt: skip
        return
    words = WHY_PARTS.format(total=len(boxes)) + (
        PARTS_MISSED.format(missed=missed) if missed else ""
    )
    with conn:
        DP.put(conn, document_id, figure_pages.KIND, n, method=DP.CLAUDE_MCP, state=DP.READ, page_no=n, model=used,
               text="\n\n".join(said), reason=words, file_sha256=sha)  # fmt: skip


def _not_connected(conn, document_id: str, sha: str) -> int:
    """With no app connected: each candidate page without a final reading says "not read yet (Claude app not connected)" (nothing is
    sent). The number of pages marked."""
    from . import document_parts as DP
    from .aim_review import figure_pages, unread

    ref = unread._ref(conn, document_id)
    if ref is None or ref["path"] is None or ref["word"]:
        return 0
    pages = {
        int(r[0]): str(r[1] or "")
        for r in conn.execute(
            "SELECT page_no, text FROM pages WHERE document_id = ?", (document_id,)
        )
    }
    have = DP.state_of(DP.of(conn, document_id, sha))
    marked = 0
    for n, _why in figure_pages.candidates(
        conn,
        document_id,
        ref["path"],
        pages,
        drawing_pages(conn, document_id, ref["path"]),
    ):
        if have.get((figure_pages.KIND, n), {}).get("state") in (
            DP.READ,
            DP.NO_TEXT,
            DP.NOT_READABLE,
        ):
            continue
        with conn:
            DP.put(conn, document_id, figure_pages.KIND, n, method=DP.CLAUDE_MCP, state=DP.REFUSED, page_no=n,
                   reason=NOT_CONNECTED, file_sha256=sha)  # fmt: skip
        marked += 1
    return marked


def read_document(
    document_id: str,
    *,
    why: str = WHY_INGESTION,
    user_id: str | None = None,
    stop=None,
    pages=None,
) -> dict:
    """One pass over one document: counts of what was asked and stored, or {"skipped": why} / {"waiting": why}. Never raises."""
    global _paused_until
    from . import document_parts as DP
    from .aim_review import parts
    from .db import connect

    if not on():
        return {"skipped": "reading drawing pages as pictures is switched off"}
    if not parts.on():
        return {"skipped": "picture reading is switched off"}
    try:
        with connect() as conn:
            apart = not_eligible(conn, document_id)
            if apart:
                return {
                    "skipped": apart
                }  # nothing marked, nothing recorded, nothing sent
            sha = DP.file_sha(conn, document_id) or ""
            ready, why_not = claude_host.ready(claude_host.LIBRARY)
            if not ready:
                marked = (
                    _not_connected(conn, document_id, sha)
                    if why_not == claude_host.WHY["not_connected"]
                    else 0
                )
                _pass(conn, document_id, sha, WAITING, why_not or "")
                return {"waiting": why_not, "pages marked not read yet": marked}
            from . import technical_query_material

            if technical_query_material._blocked(
                conn, document_id
            ):  # the block file wins on every route (the app's own rules)
                _pass(conn, document_id, sha, SKIPPED, "blocked")
                return {"skipped": "blocked: never handed to the Claude app"}
            reader_of = who(conn, document_id, user_id)
            if reader_of is None:
                _pass(conn, document_id, sha, SKIPPED, "no one who may open it")
                return {
                    "skipped": "no one who may open this document (or it is not filed into the library)"
                }
            if time.monotonic() < _paused_until or others_waiting():
                _pass(conn, document_id, sha, WAITING, WHY_LATER)
                return {
                    "waiting": "the Claude app is busy or did not answer a moment ago"
                }
            record(
                conn, document_id, reader_of[0], reader_of[1], why
            )  # before anything is handed over
        deadline = time.monotonic() + BUDGET_SECONDS

        def stopped() -> bool:
            return (
                not on()
                or reader.unanswered  # the app left a request unanswered: nothing more is asked in this pass
                or reader.refused
                or time.monotonic() > deadline
                or (stop is not None and stop())
                or others_waiting()
                or not claude_host.ready(claude_host.LIBRARY)[
                    0
                ]  # the app was disconnected (Settings, Disconnect)
            )

        reader = _AppReader(stopped)
        since = _now()
        with connect() as conn:
            before = {
                (r["kind"], r["part_no"]): (r["state"], r["at"], r["reason"])
                for r in DP.of(conn, document_id, sha)
            }
        only = frozenset(pages) if pages else None
        with connect() as conn:
            texts = {int(r[0]): str(r[1] or "") for r in conn.execute(
                "SELECT page_no, text FROM pages WHERE document_id = ?", (document_id,))}  # fmt: skip
            from .aim_review import unread

            ref = unread._ref(conn, document_id)
            pdf_path = ref["path"] if ref and not ref["word"] else None
            prose = text_pages(conn, document_id, pdf_path) if only is None else set()
            # a read of chosen pages (one page at a time in the back-fill) never measures the whole document again
            measured = (
                drawing_pages_kept(conn, document_id, sha, pdf_path)
                if only is not None and pdf_path is not None
                else drawing_pages(conn, document_id, pdf_path)
            )
            extra = {n: w for n, w in measured.items() if n not in prose}
            tiled = read_in_parts(conn, document_id, sha, extra, only, reader, stopped)
            parts.read(conn, document_id, SimpleNamespace(pages=texts), reader, cancelled=stopped, extra=extra, only=only,
                       skip=tiled | prose)  # fmt: skip
            _relabel(conn, document_id, since, reader.refused)
            counts: dict = {}
            for row in DP.of(conn, document_id, sha):
                if row["method"] == DP.CLAUDE_MCP and before.get(
                    (row["kind"], row["part_no"])
                ) != (row["state"], row["at"], row["reason"]):
                    key = f"{row['kind']} {row['state']}"
                    counts[key] = counts.get(key, 0) + 1
            later = any(
                r["reason"] == WHY_LATER
                for r in DP.of(conn, document_id, sha)
                if r["state"] == DP.REFUSED
            )
            if reader.unanswered:
                _paused_until = time.monotonic() + PAUSE_SECONDS
                counts["paused"] = "the Claude app did not answer"
            if reader.refused:
                _pass(conn, document_id, sha, SKIPPED, "the send gate refused it")
                return {**counts, "refused": "the send gate refused it"}
            _pass(
                conn,
                document_id,
                sha,
                WAITING if (later or reader.unanswered) else DONE,
                WHY_LATER if later else "",
            )
        return counts
    except Exception as exc:  # noqa: BLE001 - never a failed upload: the pages stay "not read" and say why
        log.warning("library pictures: pass stopped (%s)", type(exc).__name__)
        _BACK_OFF[document_id] = (
            time.monotonic() + BACK_OFF_SECONDS
        )  # never heads the line again for an hour
        return {"skipped": f"stopped ({type(exc).__name__})"}


# ------------------------------------------------------------------ the background line: new uploads first, then the back-fill


def pending(conn, limit: int = 1) -> list[str]:
    """Ready documents (PDF or Word) whose current file has no finished pass: a document holding pages with no text layer after a
    page headed as drawings first (`headed_documents`), then drawings and datasheets by kind, then the newest."""
    from . import merged_state, states

    ensure(conn)
    marks = ",".join("?" * len(states.ANSWERABLE_STATES))
    apart = merged_state.not_kept_apart(
        conn, "d.id"
    )  # a merged file is read through its parts
    rows = conn.execute(
        f"""SELECT d.id FROM documents d LEFT JOIN picture_reading_passes p ON p.document_id = d.id
            LEFT JOIN document_kinds k ON k.document_id = d.id
            WHERE d.status IN ({marks})
              AND (LOWER(d.filename) LIKE '%.pdf' OR LOWER(d.filename) LIKE '%.docx' OR LOWER(d.filename) LIKE '%.dotx')
              AND (p.document_id IS NULL OR p.file_sha256 != COALESCE(d.sha256, '') OR p.state = ?){apart}
            ORDER BY CASE WHEN LOWER(COALESCE(k.kind, '')) IN ('drawing', 'datasheet') THEN 0 ELSE 1 END, d.uploaded_at DESC, d.id""",
        (*sorted(states.ANSWERABLE_STATES), WAITING),
    ).fetchall()  # fmt: skip
    now = time.monotonic()
    found = [r[0] for r in rows if _BACK_OFF.get(r[0], 0.0) <= now]
    # a document holding drawing pages with no text layer after a page headed as drawings comes first, whatever its kind
    headed = headed_documents(conn, found)
    return sorted(found, key=lambda d: d not in headed)[: int(limit)]


_queue: dict[str, tuple[str, str | None, frozenset[int] | None]] = {}
_lock = threading.Lock()
_wake = threading.Event()
_thread: threading.Thread | None = None
#: Each start of the line is one generation; `stop` ends the current one (its pass stops after the request in hand). A line started
#: after a stop first waits for the stopped one to end, so there is never more than one request at a time and nothing queued after
#: a stop is stranded.
_gen = 0


def enqueue(
    document_id: str,
    *,
    why: str = WHY_INGESTION,
    user_id: str | None = None,
    pages=None,
) -> bool:
    """Queue one document (`pages`: only those) on the background line (never on the caller's line). False when switched off."""
    if not on():
        return False
    with _lock:
        _queue[str(document_id)] = (
            why,
            user_id,
            frozenset(int(n) for n in pages) if pages else None,
        )
    kick()
    return True


def kick() -> None:
    """Start the background line if it is not running for the current generation, and wake it (the ingestion worker calls this when it
    is idle). Nothing is started while nothing is asked and the automatic lines are off."""
    global _thread
    if not on():
        return
    from . import drawing_backfill

    with _lock:
        if not _queue and not auto_on() and not drawing_backfill.has_asked():
            return
        if (
            _thread is None
            or not _thread.is_alive()
            or getattr(_thread, "gen", None) != _gen
        ):
            old = _thread
            _thread = threading.Thread(
                target=_loop, args=(_gen, old), name="library-pictures", daemon=True
            )
            _thread.gen = _gen  # type: ignore[attr-defined]
            _thread.start()
    _wake.set()


def stop() -> None:
    """Stop the background line after the request in hand (a waiting request is cancelled) and drop what is queued: an administrator's
    Stop (`POST /api/library/drawing-pictures/stop`). A later read-now starts a new line."""
    global _gen
    from . import drawing_backfill

    drawing_backfill.forget_asked()
    with _lock:
        _gen += 1
        _queue.clear()
    _wake.set()


def _next() -> tuple[str, str, str | None, frozenset[int] | None] | None:
    with _lock:
        item = next(iter(_queue.items()), None)
        if item is not None:
            del _queue[item[0]]
            return item[0], *item[1]
    from . import drawing_backfill

    if not (auto_on() or drawing_backfill.has_asked()):
        return None  # the back-fill runs only when it is switched on (or an administrator asked for a document)
    if not claude_host.ready(claude_host.LIBRARY)[0] or others_waiting():
        return None  # and the app is there and idle
    from .db import connect

    with connect() as conn:
        found = pending(conn) if auto_on() else []
        if found:
            return (found[0], WHY_BACKFILL, None, None)
        # the drawing pages a finished pass left, then the P&ID pages among them: one page at a time (`drawing_backfill`)
        return drawing_backfill.next_unit(conn, auto_on())


def _loop(gen: int, old: threading.Thread | None = None) -> None:
    global _thread
    from . import drawing_backfill

    if old is not None:
        old.join()  # the stopped line finishes its request first: one request at a time
    current = threading.current_thread()

    def stopped() -> bool:
        return gen != _gen

    while not stopped() and on():
        item = _next()
        if item is None:
            with _lock:  # decided under the lock: an item queued now starts a new line (`kick` sees this one gone)
                if not _queue and not auto_on() and not drawing_backfill.has_asked():
                    if _thread is current:
                        _thread = None
                    return
            _wake.wait(YIELD_SECONDS)
            _wake.clear()
            continue
        doc, why, user_id, pages = item
        try:
            got = drawing_backfill.execute((doc, why, user_id, pages), stopped)
        except Exception as exc:  # noqa: BLE001 - the line keeps running for the next document
            log.warning("library pictures: pass failed (%s)", type(exc).__name__)
            _wake.wait(YIELD_SECONDS)  # a failure that repeats never spins the line
            _wake.clear()
            continue
        if "waiting" in got:
            _wake.wait(YIELD_SECONDS)  # gave way, or no app: rest before the next try
            _wake.clear()


def on_indexed(document_id: str) -> None:
    """After a document is ready (the ingestion worker's line): queued for the background line, never read here. Never raises."""
    if not auto_on():
        return  # the automatic lines are off: read on an administrator's request only
    try:
        enqueue(document_id, why=WHY_INGESTION)
    except Exception as exc:  # noqa: BLE001 - logged by type only; never fails the ingestion worker
        log.warning("library pictures: not queued (%s)", type(exc).__name__)


def progress(conn) -> dict:
    """Counts over the whole library for an administrator (never a name): passes by state, pages read as pictures, consent rows."""
    from . import document_parts as DP

    ensure(conn)
    by_state = {
        r[0]: r[1]
        for r in conn.execute(
            "SELECT state, COUNT(*) FROM picture_reading_passes GROUP BY state"
        )
    }
    read = conn.execute(f"SELECT COUNT(*) FROM {DP.TABLE} WHERE method = ? AND state = ?", (DP.CLAUDE_MCP, DP.READ)).fetchone()[0] \
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (DP.TABLE,)).fetchone() else 0  # fmt: skip
    return {
        "passes": by_state,
        "parts_read_by_the_app": int(read),
        "waiting_in_queue": len(_queue),
        "pending": len(pending(conn, 1_000_000)),
    }
