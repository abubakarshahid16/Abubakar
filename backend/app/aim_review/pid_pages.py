"""A DRAWING PAGE'S SYMBOLS AND CONNECTIONS IN THE REVIEW (owner priority 3, 2 Dec 2026; `app.pid_graph`).

For the PAPER UNDER REVIEW, when it is a PDF: its pages' graphs (symbols, tags and the runs of line that join them, read by code
from the drawing's own vector lines) are taken from the store (`pid_graph_store`, filled by the idle backfill), or, when the
paper's current file has no whole reading and the paper looks like a drawing (`drawing_tags.looks_like_drawing`, or as below),
read now IN MEMORY within a small budget (`pid_graph_store.REVIEW_PAGES` pages, `REVIEW_SECONDS`, the run's cancel honoured;
nothing is written: a review run never writes the database; no model, no network, USD 0). Then:

  * a page where a process drawing was read gets its process-flow summary as a READING (`paper.readings`), under the label "read
    by code from the drawing's lines, AI, to be checked": it is shown to the reviewer with the page and never joins
    `paper.pages`, so no quote check, number reading or code-made line rests on it, and a quote taken from it is never a verdict
    (`parts.qualify` gives it its own reason, `FROM_LINES`);
  * on a paper that is a drawing (a page of it was read as one, or an engineer confirmed it as a drawing, or its recorded class
    is P&ID), a page whose connections were not read is named in the not-read list with its own code and words (`unread`'s
    CONNECTIONS, never the "picture part not read" sentence): no drawn lines (a scan or a picture), too many lines to follow,
    or past this review's budget ("not read for connections yet"). So the reviewer is told what it does not have and never
    takes a connection it could not see as one the contractor left out. A page whose PICTURE was read in this run (`parts`),
    and a page already named as not read in any way, is not named; a page with text and no drawing is never named;
  * one row of the run's calls says which pages were read for connections and which were not (page numbers and codes only).

Any other paper is untouched: no reading, no not-read line, no call row. A failure is a recorded fault (`faults`), never a failed
review. The way back: PID_GRAPH_ENABLED=false.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

STEP = "aim_pid_graph"
#: The not-read codes of a drawing page whose connections were not read (`unread.CONNECTIONS` holds their words).
NO_LINES, TOO_MANY, NOT_YET = (
    "connections_not_read",
    "connections_too_dense",
    "connections_not_read_yet",
)
#: The `code_note` of a line whose quote stands in a page's code-made summary (not the author's text, never a verdict).
FROM_LINES = "the quote is from the drawing's lines as code summarised them: not the paper's own text"
WHAT = "reading the drawing's lines"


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


#: A single-line or loop diagram by its recorded class, title or file name: its runs are said as "line", never "process line".
_PLAIN_NAME = re.compile(
    r"single[\s_-]*line|\bsld\b|\bloop[\s_-]*(?:diagram|drawing|sheet)", re.IGNORECASE
)


def _plain(conn, paper_id: str) -> bool:
    row = conn.execute(
        "SELECT d.filename, c.doc_class, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id "
        "WHERE d.id = ?",
        (paper_id,),
    ).fetchone()  # fmt: skip
    if row is None:
        return False
    return str(row[1] or "").upper() == "SLD" or bool(
        _PLAIN_NAME.search(f"{row[0] or ''} {row[2] or ''}")
    )


def add(conn, paper_id: str, paper, path, cancelled=None) -> None:
    """The paper with its drawing pages' summaries and its pages not read for connections (see the module). Never raises, never
    writes the database: a file with no whole stored reading is read in memory from `path`, within the review's budget."""
    from app import pid_graph as G
    from app import pid_graph_store as S
    from app.drawing_tags import looks_like_drawing

    if not G.enabled():
        return
    try:
        drawing = _drawing_paper(conn, paper_id)
        graphs, later = S.current_pages(conn, paper_id), []
        if graphs is None:
            if not (drawing or looks_like_drawing(conn, paper_id)):
                return
            state, graphs, next_page, total = (
                S.read_file(path, should_stop=cancelled, max_pages=S.REVIEW_PAGES, max_seconds=S.REVIEW_SECONDS)
                if path is not None
                else ("failed: no file", {}, 1, 0)
            )  # fmt: skip
            if state.startswith("failed"):  # said in the run, never "no connection"
                from . import faults

                faults.record(STEP, WHAT, state.split(": ", 1)[-1])
                return
            # past the budget, or the run was cancelled
            later = list(range(next_page, total + 1))
        read = sorted(n for n, g in graphs.items() if g.state == G.READ)
        if not read and not drawing:
            return
        _apply(paper, graphs, read, later, _plain(conn, paper_id))
    except Exception as exc:  # noqa: BLE001 - never a failed review: the run records that the lines were not read
        from . import faults

        faults.record(STEP, WHAT, exc)


def _apply(
    paper, graphs: dict, read: list[int], later: list[int], plain: bool = False
) -> None:
    from app import document_parts as DP
    from app import pid_graph as G

    spans = list(getattr(paper, "read_spans", None) or [])
    for n in read:
        said = G.summary(graphs[n], plain)
        before = paper.readings.get(n)
        paper.readings[n] = f"{before}\n{said}" if before else said
        spans.append((n, said, FROM_LINES))
    paper.read_spans = spans
    # a page whose picture was read in this run has a reading of what it shows: it is not said to be without content
    pictured = {int(r["part_no"]) for r in getattr(paper, "parts", None) or []
                if r.get("kind") == "page_picture" and r.get("state") == DP.READ}  # fmt: skip
    codes = {G.NO_VECTORS: NO_LINES, G.TOO_DENSE: TOO_MANY}
    missed = [
        (n, codes[g.state]) for n, g in sorted(graphs.items()) if g.state in codes
    ]
    missed = [
        (n, c)
        for n, c in [*missed, *((n, NOT_YET) for n in later)]
        if n not in pictured
    ]
    named = {i["where"] for i in paper.unread}
    paper.unread += [
        {"where": f"page {n}", "why": c} for n, c in missed if f"page {n}" not in named
    ]
    said = ", ".join(f"{n} {c}" for n, c in missed) or "none"
    paper.pid_note = f"pages read for connections: {', '.join(map(str, read)) or 'none'}; pages not read for connections: {said}"


def call_rows(paper) -> list:
    """The run's calls row of this step: [] when the paper was not looked at as a drawing."""
    from .engine import CallRecord

    note = getattr(paper, "pid_note", "")
    if not note:
        return []
    return [CallRecord(step=STEP, model="code", prompt_chars=0, code=note)]
