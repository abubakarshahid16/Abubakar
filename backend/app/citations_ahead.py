"""The standards each paper names, read ahead on a background line, so nobody waits for the missing-standards list.

WHY (24 Dec 2026). `standards_inventory` reads a paper's text once and remembers the standards it names. After a restart nothing is
remembered: on the live app the first opening of the list read every contract and took 75 seconds, and its waiting requests held other
pages up. Here the papers are read as soon as the app is open, and again within a minute when a paper or a rule book was added.

Nothing is written and nothing is shown from here: names only, remembered per paper; each caller's own scope still chooses the papers
(`standards_inventory._citing_papers`). The reading itself runs in the look-up process (`helper_process.LOOKUP`), one paper at a time with a
pause, so a page that needs the look-up process gets its turn. Off with the background jobs (`startup_warmup`).
"""

from __future__ import annotations

import logging
import threading

from . import db, standards, standards_inventory
from .config import settings

log = logging.getLogger("uvicorn.error")

#: Seconds between two looks for new papers or rule books.
LOOK_AGAIN_SECONDS = 60.0
#: The pause after each paper read.
PAUSE_SECONDS = 0.02

_stop = threading.Event()
_thread: threading.Thread | None = None


def _library_mark() -> tuple:
    """Changes when a paper, a passage or a role was added or removed (cheap: no text is read). A change it misses costs only the wait:
    the list itself always checks each paper's own mark."""
    return tuple(
        db.connect()
        .execute(
            "SELECT (SELECT COUNT(*) FROM documents WHERE status = 'ready'), (SELECT MAX(rowid) FROM chunks),"
            " (SELECT group_concat(r) FROM (SELECT document_role || ':' || COUNT(*) AS r FROM document_classification GROUP BY document_role))"
        )
        .fetchone()
    )


def read_ahead(stop: threading.Event | None = None) -> int:
    """Read every citing paper not read yet; how many were looked at. Ends early when `stop` is set."""
    everything = frozenset(
        r[0] for r in db.connect().execute("SELECT id FROM documents").fetchall()
    )
    library = standards.list_standards(
        allowed_document_ids=everything, include_superseded=True
    )
    families = standards_inventory.held_families(library)
    looked = 0
    for row in standards_inventory._citing_papers(everything):
        if stop is not None and stop.is_set():
            break
        if (
            standards_inventory._cited_in(
                row["id"], (row["chunk_signature"], row["held"]), families
            )[1]
            and stop is not None
        ):
            stop.wait(PAUSE_SECONDS)
        looked += 1
    return looked


def start() -> threading.Thread | None:
    global _thread
    if not settings.startup_warmup:
        return None
    if _thread is not None and _thread.is_alive():
        return _thread
    _stop.clear()

    def loop() -> None:
        seen: tuple | None = None
        try:
            while not _stop.is_set():
                try:
                    mark = _library_mark()
                    if mark != seen:
                        read_ahead(_stop)
                        seen = mark
                except Exception as exc:  # noqa: BLE001 - the list is then read when it is opened, as before
                    if not _stop.is_set():
                        log.warning(
                            "reading the papers' standards ahead failed (%s); tried again in a minute",
                            type(exc).__name__,
                        )
                _stop.wait(LOOK_AGAIN_SECONDS)
        finally:
            db.close_thread_connection()

    _thread = threading.Thread(target=loop, name="citations-ahead", daemon=True)
    _thread.start()
    return _thread


def stop() -> None:
    _stop.set()
