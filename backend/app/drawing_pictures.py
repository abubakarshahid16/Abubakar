"""DRAWING AND SKETCH PAGES READ AS PICTURES BY THE CONNECTED CLAUDE APP, AT INGESTION AND IN IDLE TIME (owner order, 2 Dec 2026, after
the live test: "Every page that is mainly a drawing or sketch (datasheet sketches, P&ID pages, figures in standards) must be read as
a picture by the Claude app at ingestion, and the picture reading stored with its page, so chat, TQ and reviews can use it.
Back-fill existing documents."; CLAUDE.md rule 1: owner decisions of 1 Dec 2026 21:43 / 21:45 PKT and WORK PACKAGE 007).

WHICH PAGES: the pages of a PDF that hold more than their text (`aim_review.figure_pages.candidates`: a drawing or sketch drawn as
lines, a picture covering a real share of the page, a page with no text), and the pictures stored in a Word file. Code finds them
locally; the review's own reader asks the app (`aim_review.parts.read`, reused as it is), so a page read here is never asked again by
a review, and a review's readings are never asked again here. Each reading is kept in the common store (`document_parts`, kind
page_picture / picture, method claude_mcp, labelled as an AI reading to be checked) with its page; chat, technical queries and the
review find it there (`part_search`, `aim_review.parts`).

WHAT MAY GO (CLAUDE.md rule 1): only through the connected Claude app (`claude_host.HostProvider`, feature LIBRARY, USD 0), never
the Claude API. Before a document is read: it is in the library (never an unfiled query attachment, never held out), someone may
open it (the person who asked, else its uploader, else an administrator; `who`), and the consent record is written (`record`: who,
why, ids only). Every request then passes the app's own send gate (`claude_approved.refusal` inside `claude_app_lane.app_request`):
the block file wins, the document counts as consented only for the app (`claude_app_lane.library_documents`).

BOUNDS: one request at a time on one background line; a pass reads at most `figure_pages.MAX_PAGES` pages of one document (the
automatic limit; an administrator's "read drawing pages now" reads the next ones) and at most `BUDGET_SECONDS`; it gives way at once
when any other request waits for the app (a review step, a query draft, a chat answer) and is tried again later. With no app
connected nothing is sent and the pages say "not read yet (Claude app not connected)". The way back: LIBRARY_PICTURES_ENABLED=false.
Nothing here logs document text.
"""

from __future__ import annotations

import json
import logging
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


def ensure(conn) -> None:
    for statement in _SCHEMA_SQL:
        conn.execute(statement)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ------------------------------------------------------------------ who may have it read, and the consent record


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
            return admin, "administrator"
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

    def __init__(self, stopped) -> None:
        from .aim_review import host_model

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
        packet = rp.Packet(prompt=prompt, system=system + DRAWING_NOTE + (cached or ""), num_ctx=8192, num_predict=int(max_tokens),
                           step=STEP, images=tuple(tqp._image(i) for i in images), json_schema=SCHEMA)  # fmt: skip
        try:
            with (
                claude_approved.carrying(docs),
                claude_app_lane.library_documents(docs),
            ):
                response = claude_host.HostProvider(
                    claude_host.LIBRARY, step=STEP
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
            SimpleNamespace(model=response.model_tag, step=STEP, ok=True)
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


def drawing_pages(conn, document_id: str) -> dict[int, str]:
    """{page: why} of the pages that go to the picture lane although the page finder may not flag them (live finding, 2 Dec 2026:
    the code's line reader read 0 of the client's drawings): a page too dense for the line reader (`pid_graph_store`,
    too_many_lines), and every page of a document classed as a drawing (its recorded class P&ID, SLD or plot plan, or an engineer
    confirmed it as a drawing), whose drawing is usually a picture pasted into a form."""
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
    return out


#: The recorded classes that make every page of a document a drawing page.
DRAWING_CLASSES = frozenset({"P&ID", "SLD", "PLOT PLAN"})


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
        conn, document_id, ref["path"], pages, drawing_pages(conn, document_id)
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
    document_id: str, *, why: str = WHY_INGESTION, user_id: str | None = None, stop=None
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
                or time.monotonic() > deadline
                or (stop is not None and stop())
                or others_waiting()
            )

        reader = _AppReader(stopped)
        since = _now()
        with connect() as conn:
            before = {
                (r["kind"], r["part_no"]): (r["state"], r["at"], r["reason"])
                for r in DP.of(conn, document_id, sha)
            }
        with connect() as conn:
            pages = {int(r[0]): str(r[1] or "") for r in conn.execute(
                "SELECT page_no, text FROM pages WHERE document_id = ?", (document_id,))}  # fmt: skip
            parts.read(
                conn,
                document_id,
                SimpleNamespace(pages=pages),
                reader,
                cancelled=stopped,
                extra=drawing_pages(conn, document_id),
            )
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
    """Ready documents (PDF or Word) whose current file has no finished pass: drawings first, then the newest."""
    from . import states

    ensure(conn)
    marks = ",".join("?" * len(states.ANSWERABLE_STATES))
    rows = conn.execute(
        f"""SELECT d.id FROM documents d LEFT JOIN picture_reading_passes p ON p.document_id = d.id
            LEFT JOIN document_kinds k ON k.document_id = d.id
            WHERE d.status IN ({marks})
              AND (LOWER(d.filename) LIKE '%.pdf' OR LOWER(d.filename) LIKE '%.docx' OR LOWER(d.filename) LIKE '%.dotx')
              AND (p.document_id IS NULL OR p.file_sha256 != COALESCE(d.sha256, '') OR p.state = ?)
            ORDER BY CASE WHEN LOWER(COALESCE(k.kind, '')) IN ('drawing', 'datasheet') THEN 0 ELSE 1 END, d.uploaded_at DESC, d.id
            LIMIT ?""",
        (*sorted(states.ANSWERABLE_STATES), WAITING, int(limit) + len(_BACK_OFF)),
    ).fetchall()  # fmt: skip
    now = time.monotonic()
    return [r[0] for r in rows if _BACK_OFF.get(r[0], 0.0) <= now][: int(limit)]


_queue: dict[str, tuple[str, str | None]] = {}
_lock = threading.Lock()
_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None


def enqueue(
    document_id: str, *, why: str = WHY_INGESTION, user_id: str | None = None
) -> bool:
    """Queue one document on the background line (never on the caller's line). False when switched off."""
    if not on():
        return False
    with _lock:
        _queue[str(document_id)] = (why, user_id)
    kick()
    return True


def kick() -> None:
    """Start the background line if it is not running, and wake it (the ingestion worker calls this when it is idle)."""
    global _thread
    if not on():
        return
    with _lock:
        if _thread is None or not _thread.is_alive():
            _stop.clear()
            _thread = threading.Thread(
                target=_loop, name="library-pictures", daemon=True
            )
            _thread.start()
    _wake.set()


def stop() -> None:
    """Stop the background line after the request in hand (a waiting request is cancelled)."""
    _stop.set()
    _wake.set()


def _next() -> tuple[str, str, str | None] | None:
    with _lock:
        item = next(iter(_queue.items()), None)
        if item is not None:
            del _queue[item[0]]
            return item[0], item[1][0], item[1][1]
    if not claude_host.ready(claude_host.LIBRARY)[0] or others_waiting():
        return None  # the back-fill runs only when the app is there and idle
    from .db import connect

    with connect() as conn:
        found = pending(conn)
    return (found[0], WHY_BACKFILL, None) if found else None


def _loop() -> None:
    while not _stop.is_set() and on():
        item = _next()
        if item is None:
            _wake.wait(YIELD_SECONDS)
            _wake.clear()
            continue
        doc, why, user_id = item
        try:
            got = read_document(doc, why=why, user_id=user_id, stop=_stop.is_set)
        except Exception as exc:  # noqa: BLE001 - the line keeps running for the next document
            log.warning("library pictures: pass failed (%s)", type(exc).__name__)
            continue
        if "waiting" in got:
            _wake.wait(YIELD_SECONDS)  # gave way, or no app: rest before the next try
            _wake.clear()


def on_indexed(document_id: str) -> None:
    """After a document is ready (the ingestion worker's line): queued for the background line, never read here. Never raises."""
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
