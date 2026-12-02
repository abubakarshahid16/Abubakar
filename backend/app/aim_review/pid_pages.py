"""A DRAWING PAGE'S SYMBOLS AND CONNECTIONS IN THE REVIEW (owner priority 3, 2 Dec 2026; `app.pid_graph`).

For the PAPER UNDER REVIEW, when it is a PDF: its pages' graphs (symbols, tags and the runs of line that join them, read by code
from the drawing's own vector lines) are taken from the store, or, when the paper's current file has no reading yet and the paper
looks like a drawing (`drawing_tags.looks_like_drawing`, or as below), read now IN MEMORY (on the review's own line, through
`pdf_guard`; nothing is written: a review run never writes the database; the store is filled at ingestion and by the idle
backfill; no model, no network, USD 0). Then:

  * a page where a process drawing was read gets its process-flow summary as a READING (`paper.readings`), under the label "read
    by code from the drawing's lines, AI, to be checked": it is shown to the reviewer with the page and never joins
    `paper.pages`, so no quote check, number reading or code-made line rests on it, and a quote taken from it is never a verdict
    (`parts.qualify` gives it its own reason, `FROM_LINES`);
  * on a paper that is a drawing (a page of it was read as one, or an engineer confirmed it as a drawing, or its recorded class
    is P&ID), a page with no drawn lines (a scan or a picture) is named "connections_not_read" in the not-read list, so the
    reviewer is told what it does not have and never takes a connection it could not see as one the contractor left out. A page
    already named as not read in any way is not named twice;
  * one row of the run's calls says which pages were read for connections and which were not (page numbers and codes only).

Any other paper is untouched: no reading, no not-read line, no call row. A failure is a recorded fault (`faults`), never a failed
review. The way back: PID_GRAPH_ENABLED=false.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

STEP = "aim_pid_graph"
NOT_READ = "connections_not_read"
#: The `code_note` of a line whose quote stands in a page's code-made summary (not the author's text, never a verdict).
FROM_LINES = "the quote is from the drawing's lines as code summarised them: not the paper's own text"


def _drawing_paper(conn, paper_id: str) -> bool:
    """An engineer confirmed the paper as a drawing, or its recorded class is P&ID (never a name or a guess)."""
    from .drawing_pages import is_drawing

    if is_drawing(conn, paper_id):
        return True
    row = conn.execute(
        "SELECT doc_class FROM document_classification WHERE document_id = ?",
        (paper_id,),
    ).fetchone()
    return row is not None and str(row[0] or "").upper() == "P&ID"


def add(conn, paper_id: str, paper, path) -> None:
    """The paper with its drawing pages' summaries and its pages not read for connections (see the module). Never raises, never
    writes the database (a review run writes nothing): a file with no stored reading is read in memory from `path`."""
    from app import pid_graph as G
    from app.drawing_tags import looks_like_drawing

    if not G.enabled():
        return
    try:
        drawing = _drawing_paper(conn, paper_id)
        graphs = G.current_pages(conn, paper_id)
        # never read for this file: read now, in memory (on the review's line), a paper that looks like a drawing
        if graphs is None:
            if not (drawing or looks_like_drawing(conn, paper_id)):
                return
            state, graphs = (
                G.read_file(path) if path is not None else ("failed: no file", {})
            )
            if (
                state != "read"
            ):  # the file could not be read: said in the run, never "no connection"
                from . import faults

                faults.record(
                    STEP,
                    "reading the drawing's process lines",
                    state.split(": ", 1)[-1],
                )
                return
        read = sorted(n for n, g in graphs.items() if g.state == G.READ)
        if not read and not drawing:
            return
        _apply(paper, graphs, read)
    except Exception as exc:  # noqa: BLE001 - never a failed review: the run records that the lines were not read
        from . import faults

        faults.record(STEP, "reading the drawing's process lines", exc)


def _apply(paper, graphs: dict, read: list[int]) -> None:
    from app import pid_graph as G

    spans = list(getattr(paper, "read_spans", None) or [])
    for n in read:
        said = G.summary(graphs[n])
        before = paper.readings.get(n)
        paper.readings[n] = f"{before}\n{said}" if before else said
        spans.append((n, said, FROM_LINES))
    paper.read_spans = spans
    named = {i["where"] for i in paper.unread}
    missed = [
        n
        for n, g in sorted(graphs.items())
        if g.state in (G.NO_VECTORS, G.TOO_DENSE) and f"page {n}" not in named
    ]
    paper.unread += [{"where": f"page {n}", "why": NOT_READ} for n in missed]
    unread = [
        n for n, g in sorted(graphs.items()) if g.state in (G.NO_VECTORS, G.TOO_DENSE)
    ]
    paper.pid_note = (
        f"pages read for connections: {', '.join(map(str, read)) or 'none'}; "
        f"pages not read for connections: {', '.join(map(str, unread)) or 'none'}"
    )


def call_rows(paper) -> list:
    """The run's calls row of this step: [] when the paper was not looked at as a drawing."""
    from .engine import CallRecord

    note = getattr(paper, "pid_note", "")
    if not note:
        return []
    return [CallRecord(step=STEP, model="code", prompt_chars=0, code=note)]
