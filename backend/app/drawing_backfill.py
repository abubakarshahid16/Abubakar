"""DRAWING PAGES THE BACK-FILL STILL OWES, AND THE P&ID PAGES AMONG THEM (owner priority, 8 Dec 2026: "only 7 of about 247 drawing
pages have a picture reading, the back-fill runs only when an admin calls the read-now API, and no screen offers it").

What it adds to the idle line of `drawing_pictures` (nothing else is new: no table, no switch, no outbound path):

  1. DRAWING PAGES. A document whose first pass is finished still holds drawing pages the pass did not reach (past its page limit,
     or given way for a review) or that the page finder only knows now. This module finds them (`drawing_pictures.drawing_pages`
     minus the text pages, as the pass itself does), and hands them ONE PAGE AT A TIME to `drawing_pictures.read_document`
     (`pages={n}`), so every page passes exactly the gate a pass does: the block file, who may open it, the consent record, the app's
     own send gate (`claude_approved.refusal` inside `claude_app_lane`). A blocked or refused file is counted, never named.
  2. P&ID PAGES. A page whose picture reading says it is a piping and instrument diagram gets its structured reading
     (`pid_reading.read_page`: code's part always, the picture's part through the same lane and the same gate), one page at a time.
  3. NEVER READ AGAIN. A page whose reading of the file's CURRENT checksum is stored (read, or nothing more than its text, or too
     large) is never asked again; a page the gate refused is never asked again for that file; a page asked once in this run of the
     server and not answered is not asked again until the server restarts. A new version of the file is read afresh.
  4. IT NEVER DELAYS A PERSON. The line gives way before every page and during one: any review step, query draft or chat answer
     waiting for the app (`drawing_pictures.others_waiting`) stops it (the page in hand is stored as "tried again later").
  5. WHEN. With LIBRARY_PICTURES_AUTO_ENABLED (the existing switch) the line looks for this work in idle time. A document an
     administrator asked for with "Read drawings as pictures" is done with the switch off too (`ask`), and only that document.

All of it only through the connected Claude app (USD 0, never the Claude API). `status` gives the honest counts for one document:
drawing pages found, read, not read with the reason, and the P&ID pages with their structured readings. Counts and codes only.
"""

from __future__ import annotations

import logging
import threading
import time

from . import claude_host
from . import document_parts as DP

log = logging.getLogger(__name__)

WHY_PID = "read P&ID page (back-fill)"
#: What the picture reading says first when the app called the page a piping and instrument diagram (`part_reading.KINDS`).
PID_KIND = "what it is: piping and instrument diagram"
NOT_TRIED = "not tried yet"
PICTURE, PID, PASS = "picture", "pid", "pass"
#: States that are final for a file (a page read, a page with nothing more than its text, a sheet too large to hand over).
SETTLED = (DP.READ, DP.NO_TEXT, DP.NOT_READABLE)
#: Documents looked at (drawing pages worked out) in one look for work: the rest wait for the next look.
SCAN_PER_LOOK = 25
_KEEP = 3000
#: A count that failed is tried again after this many seconds (a file that did not open once may open later), never on every look.
FOUND_RETRY_SECONDS = 600.0

_lock = threading.Lock()
#: {(document, file checksum): {page: why}} the drawing pages found; kept in memory, worked out again after a restart.
_FOUND: dict[tuple[str, str], dict[int, str] | None] = {}
#: {(document, file checksum): monotonic time its count failed}: a failed count is retried after FOUND_RETRY_SECONDS.
_FAILED_AT: dict[tuple[str, str], float] = {}
#: (kind, document, page) being read right now: never started a second time.
_INFLIGHT: set[tuple[str, str, int]] = set()
#: One unit at a time in this process, whichever line asks (a stopped line and its successor never overlap).
_RUN = threading.Lock()
#: (document, checksum) known to owe nothing: not looked at again until the file changes.
_CLEAN: set[tuple[str, str]] = set()
#: (kind, document, checksum, page) asked in this run of the server: not asked a second time here.
_TRIED: set[tuple[str, str, str, int]] = set()
#: Documents an administrator asked for: {document: user id}.
_ASKED: dict[str, str | None] = {}


def has_asked() -> bool:
    return bool(_ASKED)


def ask(document_id: str, user_id: str | None) -> bool:
    """An administrator asked for this document's drawing pages (and its P&ID pages) to be read: done on the background line.
    False when it was already asked and is still being done (a second start does not queue it twice)."""
    with _lock:
        again = str(document_id) in _ASKED
        _ASKED[str(document_id)] = user_id
        for key in [k for k in _CLEAN if k[0] == str(document_id)]:
            _CLEAN.discard(key)
    from . import drawing_pictures

    drawing_pictures.kick()
    return not again


def forget_asked() -> None:
    """The administrator's Stop (`drawing_pictures.stop`): what was asked for is dropped."""
    with _lock:
        _ASKED.clear()


def running(document_id: str) -> bool:
    return str(document_id) in _ASKED


# ------------------------------------------------------------------ what there is to read


def _path_of(conn, document_id: str):
    from .aim_review import unread

    ref = unread._ref(conn, document_id)
    return None if ref is None or ref["word"] else ref["path"]


def found(conn, document_id: str, sha: str) -> dict[int, str] | None:
    """{page: why} of the drawing pages of a PDF (the pass's own finder, without the pages that are text), or None when the
    document is a Word file or its file cannot be opened. Kept for the file's checksum."""
    from . import drawing_pictures

    key = (document_id, sha)
    with _lock:
        if key in _FOUND:
            failed = _FAILED_AT.get(key)
            if _FOUND[key] is not None or (
                failed is not None and time.monotonic() - failed < FOUND_RETRY_SECONDS
            ):
                return _FOUND[key]
            _FOUND.pop(key, None)  # a failed count that is due: tried again now
            _FAILED_AT.pop(key, None)
    path = _path_of(conn, document_id)
    if path is None:
        return None
    try:
        text = drawing_pictures.text_pages(conn, document_id, path)
        got = {
            n: w
            for n, w in drawing_pictures.drawing_pages_kept(
                conn, document_id, sha, path
            ).items()
            if n not in text
        }
    except Exception as exc:  # noqa: BLE001 - counted as "could not be counted", never a failed request
        log.info("drawing back-fill: pages not counted (%s)", type(exc).__name__)
        _remember(key, None)  # failed for this checksum: not measured again on every look, but retried after a while
        return None
    _remember(key, got)
    return got


def _remember(key: tuple[str, str], got: dict[int, str] | None) -> None:
    """Keep a count (or a failed count) under the cap: the oldest are dropped first, on the failure path too."""
    with _lock:
        while len(_FOUND) >= _KEEP and key not in _FOUND:
            old = next(iter(_FOUND))
            _FOUND.pop(old, None)
            _FAILED_AT.pop(old, None)
        _FOUND[key] = got
        if got is None:
            _FAILED_AT[key] = time.monotonic()
        else:
            _FAILED_AT.pop(key, None)


def _rows(conn, document_id: str, sha: str) -> dict[int, dict]:
    from .aim_review import figure_pages

    return {
        int(r["page_no"]): r
        for r in DP.of(conn, document_id, sha)
        if r["kind"] == figure_pages.KIND and r["page_no"]
    }


def _owed(row: dict | None) -> bool:
    """A page with no settled reading that is not final for this file (a gate refusal is final)."""
    from . import drawing_pictures

    if row is None:
        return True
    if row["state"] in SETTLED:
        return False
    return row["reason"] != drawing_pictures.REFUSED_WORDS


def owed_pages(conn, document_id: str, sha: str) -> list[int]:
    """The drawing pages still to read for this file, in page order, never one asked already in this run of the server."""
    got = found(conn, document_id, sha)
    if not got:
        return []
    rows = _rows(conn, document_id, sha)
    return sorted(
        n
        for n in got
        if _owed(rows.get(n))
        and (PICTURE, document_id, sha, n) not in _TRIED
        and (PICTURE, document_id, n) not in _INFLIGHT
    )


def pid_pages(conn, document_id: str, sha: str) -> list[int]:
    """The pages whose picture reading (this file's) says a piping and instrument diagram, in page order."""
    return sorted(
        n
        for n, r in _rows(conn, document_id, sha).items()
        if r["state"] == DP.READ and PID_KIND in str(r["text"]).lower()
    )


def pid_owed(conn, document_id: str, sha: str) -> list[int]:
    from . import pid_reading

    pid_reading.ensure(conn)
    have = set(pid_reading.pages_of(conn, document_id))
    out = []
    for n in pid_pages(conn, document_id, sha):
        if (PID, document_id, sha, n) in _TRIED or (PID, document_id, n) in _INFLIGHT:
            continue
        if n in have and _pid_complete(pid_reading.stored(conn, document_id, n)):
            continue
        out.append(n)
    return out


def _pid_complete(got: dict | None) -> bool:
    """A structured reading that is not asked again: its picture part was read whole, or the gate refused it (final). One whose
    picture part was cut short (the app left it unanswered, or the line gave way) is read again once in this run."""
    if got is None:
        return False
    reason = str(got.get("reason") or "")
    cut = reason.startswith("the picture was not read") or (
        reason.startswith("picture read in") and "not read" in reason
    )
    return not cut


def _has_pass(conn, document_id: str, sha: str) -> bool:
    from . import drawing_pictures

    drawing_pictures.ensure(conn)
    row = conn.execute(
        "SELECT file_sha256, state FROM picture_reading_passes WHERE document_id = ?",
        (document_id,),
    ).fetchone()
    return row is not None and str(row[0]) == sha and row[1] == drawing_pictures.DONE


# ------------------------------------------------------------------ the next unit of work


def _asked_unit(conn, document_id: str, user_id: str | None):
    from . import drawing_pictures

    if drawing_pictures.not_eligible(conn, document_id):
        return "drop"
    sha = DP.file_sha(conn, document_id) or ""
    if (
        not _has_pass(conn, document_id, sha)
        and (PASS, document_id, sha, 0) not in _TRIED
    ):
        return (
            document_id,
            drawing_pictures.WHY_ASKED,
            user_id,
            None,
        )  # the whole first pass, as before
    owed = owed_pages(conn, document_id, sha)
    if owed:
        return (document_id, drawing_pictures.WHY_ASKED, user_id, frozenset({owed[0]}))
    left = pid_owed(conn, document_id, sha)
    if left:
        return (document_id, WHY_PID, user_id, frozenset({left[0]}))
    return "drop"


def _candidates(conn) -> list[tuple[str, str]]:
    """Ready PDFs whose first pass is finished, drawings and datasheets first, the newest first: (document, checksum)."""
    from . import drawing_pictures, merged_state, states

    drawing_pictures.ensure(conn)
    marks = ",".join("?" * len(states.ANSWERABLE_STATES))
    apart = merged_state.not_kept_apart(conn, "d.id")
    rows = conn.execute(
        f"""SELECT d.id, COALESCE(d.sha256, '') FROM documents d JOIN picture_reading_passes p ON p.document_id = d.id
            LEFT JOIN document_kinds k ON k.document_id = d.id
            WHERE d.status IN ({marks}) AND LOWER(d.filename) LIKE '%.pdf' AND p.file_sha256 = COALESCE(d.sha256, '') AND p.state = ?
              AND COALESCE(d.sha256, '') != ''{apart}
            ORDER BY CASE WHEN LOWER(COALESCE(k.kind, '')) IN ('drawing', 'datasheet') THEN 0 ELSE 1 END, d.uploaded_at DESC, d.id""",
        (*sorted(states.ANSWERABLE_STATES), drawing_pictures.DONE),
    ).fetchall()  # fmt: skip
    now = time.monotonic()
    return [
        (r[0], r[1])
        for r in rows
        if drawing_pictures._BACK_OFF.get(r[0], 0.0) <= now
        and (r[0], r[1]) not in _CLEAN
    ]


def next_unit(conn, auto: bool):
    """(document, why, user id, pages) of the next piece of work, or None. Asked documents first (with the switch off too); then,
    only with the automatic lines on, the other documents. Pages are handed over ONE at a time."""
    while _ASKED:
        document_id, user_id = next(iter(_ASKED.items()))
        unit = _asked_unit(conn, document_id, user_id)
        if unit == "drop":
            with _lock:
                _ASKED.pop(document_id, None)
            continue
        return unit
    if not auto:
        return None
    looked, pid_first = 0, None
    for document_id, sha in _candidates(conn):
        if (document_id, sha) not in _FOUND:
            if looked >= SCAN_PER_LOOK:
                break
            looked += 1
        owed = owed_pages(conn, document_id, sha)
        if owed:
            from . import drawing_pictures

            return (
                document_id,
                drawing_pictures.WHY_BACKFILL,
                None,
                frozenset({owed[0]}),
            )
        if pid_first is None:
            left = pid_owed(conn, document_id, sha)
            if left:
                pid_first = (document_id, WHY_PID, None, frozenset({left[0]}))
            else:
                with _lock:
                    _CLEAN.add((document_id, sha))
    return pid_first


# ------------------------------------------------------------------ doing it


def execute(item, stopped) -> dict:
    """Do one unit from `next_unit`: the first pass, one page as a picture, or one P&ID page. {"waiting": why} when it gave way
    or the app is busy (asked again later), else what was done. Never raises."""
    from . import drawing_pictures
    from .db import connect

    document_id, why, user_id, pages = item
    page = next(iter(pages)) if pages else 0
    kind = PID if why == WHY_PID else (PICTURE if pages else PASS)
    flight = (kind, document_id, page)
    if not _RUN.acquire(blocking=False):
        return {"waiting": "another drawing page is being read"}
    try:
        with _lock:
            if flight in _INFLIGHT:
                return {"waiting": "this page is already being read"}
            _INFLIGHT.add(flight)
        try:
            with connect() as conn:
                sha = DP.file_sha(conn, document_id) or ""
            if kind == PID:
                got = _run_pid(document_id, page, user_id, stopped)
            else:
                got = drawing_pictures.read_document(
                    document_id, why=why, user_id=user_id, stop=stopped, pages=pages
                )
            if "waiting" not in got:
                with _lock:
                    _TRIED.add((kind, document_id, sha, page))
            return got
        finally:
            with _lock:
                _INFLIGHT.discard(flight)
    finally:
        _RUN.release()


def _run_pid(document_id: str, page: int, user_id: str | None, stopped) -> dict:
    from . import drawing_pictures, pid_reading

    if (
        time.monotonic() < drawing_pictures._paused_until
        or drawing_pictures.others_waiting()
    ):
        return {"waiting": "the Claude app is busy or did not answer a moment ago"}

    def stop() -> bool:
        return bool(
            stopped()
            or drawing_pictures.others_waiting()
            or not claude_host.ready(claude_host.LIBRARY)[0]
        )

    got = pid_reading.read_page(document_id, page, user_id=user_id, stop=stop)
    if str(got.get("skipped", "")).startswith("another drawing page"):
        return {"waiting": got["skipped"]}
    if stop() and got.get("state") != pid_reading.DONE:
        return {
            "waiting": "gave way to another request"
        }  # the page is asked again; code's part was stored
    return got


# ------------------------------------------------------------------ honest counts for one document


def plain_reason(row: dict | None) -> str:
    """Why a drawing page is not read, in plain words for the screen (never a raw state code, never the send gate's own words)."""
    from . import drawing_pictures, part_reading

    if row is None:
        return NOT_TRIED
    reason = str(row["reason"] or "")
    if reason == drawing_pictures.REFUSED_WORDS:
        return "this file may not be shown to the Claude app, so it is not read"
    if reason.startswith("past the limit") or reason == drawing_pictures.PAST_LIMIT:
        return "more pages than one automatic reading takes; they are read one by one"
    if (
        reason == drawing_pictures.WHY_LATER
        or reason.startswith("not read: the review was stopped")
        or reason.startswith("not read: the picture reader stopped")
    ):
        return "waiting: it gave way to someone else using the Claude app, and is tried again later"
    if reason == drawing_pictures.NOT_CONNECTED:
        return "waiting: the Claude app is not connected"
    if reason == part_reading.WHY_HUGE or row["state"] == DP.NOT_READABLE:
        return "the page is too large to be handed over as a picture"
    return "could not be read this time; tried again later"


def status(conn, document_id: str) -> dict:
    """Counts for one document, never a name: drawing pages found / read / not read (with the reason), the P&ID pages and how many
    have a structured reading. `found` is None when the pages could not be counted (a Word file, or a file that does not open)."""
    from . import pid_reading

    sha = DP.file_sha(conn, document_id) or ""
    got = found(conn, document_id, sha) if sha else None
    out: dict = {
        "found": None if got is None else len(got),
        "read": 0,
        "not_read": 0,
        "reasons": [],
        "pid_pages": 0,
        "pid_read": 0,
    }
    rows = _rows(conn, document_id, sha)
    if got is not None:
        reasons: dict[str, int] = {}
        for n in got:
            row = rows.get(n)
            if row is not None and row["state"] in (DP.READ, DP.NO_TEXT):
                out["read"] += 1
                continue
            out["not_read"] += 1
            why = plain_reason(row)  # the screen's plain sentence, never the stored reason or a state code (review B of #2235)
            reasons[why] = reasons.get(why, 0) + 1
        out["reasons"] = [
            {"reason": k, "pages": v}
            for k, v in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
    pids = pid_pages(conn, document_id, sha)
    pid_reading.ensure(conn)
    have = set(pid_reading.pages_of(conn, document_id))
    out["pid_pages"], out["pid_read"] = len(pids), len([n for n in pids if n in have])
    return out
