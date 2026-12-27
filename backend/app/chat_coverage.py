"""Chat with SEVERAL selected papers (owner's own use, planner 25 Nov 2026 23:35, note A): ten attached papers could not all be
read or answered, because one search returned 6 passages for all of them and a turn allowed 6 tool calls.

By code, no model:
  * `selected_block`: the first message lists every selected paper (title, status, pages) and asks for ONE pass PER PAPER, so
    Claude opens each of them; a paper still being read is named as such and is not opened.
  * `tool_cap`: a turn on N selected papers allows at least N + 2 tool calls (at most `MAX_TOOL_CALLS`).
  * `coverage`: the line under the answer, "Passages read from 8 of 10 selected papers; 2 still processing", from what the
    turn's tools actually returned (a paper counts only when a tool brought back some of its text), never from the model's
    words. Above `MAX_PAPERS` it says the per-paper pass did not apply, with no count.
  * `review_offer`: "review / check these" offers the real Review engine for each selected paper (the comment sheet), never a
    chat summary in its place.
Only the papers the caller selected AND may read are ever named (rule 5: the caller's selection narrows, never widens). No
document text is read or kept here: titles, statuses and counts.
"""

from __future__ import annotations

import re

from .db import connect

#: The largest selection this pass covers in one turn, and the most tool calls one turn may make.
MAX_PAPERS = 20
MAX_TOOL_CALLS = 24
#: A selection this size or more gets the per-paper pass.
MIN_PAPERS = 2

_REVIEW_WORDS = re.compile(
    r"\b(?:review|check|assess|evaluate|audit)\b(?!\s+(?:of|the\s+summary))",
    re.IGNORECASE,
)


def _rows(ids) -> list[dict]:
    ids = sorted({str(i) for i in ids})
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = (
        connect()
        .execute(
            f"SELECT id, filename, status, page_count FROM documents WHERE id IN ({marks}) ORDER BY filename",
            ids,
        )
        .fetchall()
    )
    return [dict(r) for r in rows]


def _processing(status: str) -> bool:
    from . import states

    return status not in states.TERMINAL_STATES | {states.PARTIALLY_SEARCHABLE}


def applies(selected) -> bool:
    return MIN_PAPERS <= len(selected or ()) <= MAX_PAPERS


def tool_cap(base: int, selected) -> int:
    """The tool calls one turn may make: the setting, or N + 2 for N selected papers (one read each, two spare)."""
    if not applies(selected):
        return int(base)
    return min(MAX_TOOL_CALLS, max(int(base), len(selected) + 2))


#: THE MCP LANE (restrictions inventory of 6 Dec 2026, row 9): chat's tool calls and page pictures per answer were set as a
#: cost ceiling of the paid Claude API (`chat_tool_max_calls` 6, `chat_vision_max_pages_per_answer` 4). Through the connected
#: Claude app (`claude_host.HostProvider`, USD 0) a turn may make MCP_TOOL_CALLS calls (two per selected paper and two spare when
#: that is more, up to MCP_MAX_TOOL_CALLS) and look at MCP_PAGES pages; each request still hands over only the newest four
#: pictures (`claude_host.conversation` says so). Each round is one request under the app's own timeout. The Claude API keeps
#: its settings.
MCP_TOOL_CALLS, MCP_MAX_TOOL_CALLS, MCP_PAGES = 16, 40, 12


def _on_host(engine) -> bool:
    from .claude_host import HostProvider

    return isinstance(engine, HostProvider)


def lane_tool_cap(engine, selected) -> int:
    """The tool calls one turn may make on `engine`'s lane: `tool_cap` of the setting, larger through the connected app."""
    from .config import settings

    if not _on_host(engine):
        return tool_cap(settings.chat_tool_max_calls, selected)
    papers = len(selected) if applies(selected) else 0
    return min(MCP_MAX_TOOL_CALLS, max(MCP_TOOL_CALLS, 2 * papers + 2))


class PagesUsed(list):
    """The pages a turn looked at, with the most it may look at (`chat_tools.run_look_at_page` reads `limit`)."""

    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = int(limit)


def pages_used(engine) -> list:
    """The turn's page list: the setting's limit (read when a page is asked, as before), MCP_PAGES through the connected app."""
    return PagesUsed(MCP_PAGES) if _on_host(engine) else []


def _state_words(status) -> str:
    """What the model is told about a named paper's reading: never open one whose pages are not all read in (rule 4: an unread
    page is never treated as absent)."""
    status = str(status or "")
    if status == "stopped":  # a person stopped its reading (#2052)
        return "stopped: read it again first; do not open it"
    return "still being read in: do not open it" if _processing(status) else "ready"


def _paper_line(r: dict) -> str:
    """One named paper: id, file name, pages and its state (`_state_words`)."""
    pages = f"{r['page_count']} pages" if r.get("page_count") else "pages not known"
    return f"- {r['id']}: {r['filename']} ({pages}; {_state_words(r['status'])})"


def selected_block(selected) -> str:
    """The part of the first message that names the selected papers. Empty for fewer than `MIN_PAPERS`."""
    if not applies(selected):
        return ""
    lines = [_paper_line(r) for r in _rows(selected)]
    return (
        f"THE READER SELECTED {len(lines)} PAPERS. Answer from EVERY ready paper, one pass per paper: open each with "
        "read_document (or search_documents with its id), note what it says with pages, then answer from all of them. "
        "Say which paper each point comes from.\n" + "\n".join(lines)
    )


def one_paper_block(selected) -> str:
    """The first message's line naming the ONE paper in scope by its id (live walk of 6 Dec 2026: with one paper picked the model was
    never told its id, asked the tools for it by its file name, and the turn failed). Empty unless exactly one paper is in scope."""
    rows = _rows(selected) if len(selected or ()) == 1 else []
    if not rows:
        return ""
    # its state too, as `selected_block` says it: a paper still being read in or stopped is not opened (rule 4)
    return "THE PAPER IN SCOPE (give the tools its id, never its file name):\n" + _paper_line(rows[0])


#: Above `MAX_PAPERS` the per-paper pass does not apply; the answer says so instead of counting (review of update 12, N8).
OVER_LIMIT = (
    "You selected {n} papers. Up to {most} are each searched on their own; with more, this answer is one search over all of them, "
    "so it does not count which papers it read."
)


def coverage(selected, read_ids) -> dict | None:
    """{"selected", "read", "processing", "not_read": [ids], "sentence"} for N selected papers (the answer's `paper_coverage`);
    None for fewer than two. The count is of papers passages were READ from (a search brings back a few passages of each, not
    the whole paper: review of update 12, N8). Above `MAX_PAPERS`: the sentence says the pass did not apply, with no count."""
    if len(selected or ()) > MAX_PAPERS:
        n = len(selected)
        return {"selected": n, "read": None, "processing": None, "not_read": [],
                "sentence": OVER_LIMIT.format(n=n, most=MAX_PAPERS)}  # fmt: skip
    if not applies(selected):
        return None
    rows = _rows(selected)
    processing = [r["id"] for r in rows if _processing(str(r["status"] or ""))]
    read = [
        r["id"] for r in rows if r["id"] in set(read_ids) and r["id"] not in processing
    ]
    not_read = [
        r["id"] for r in rows if r["id"] not in read and r["id"] not in processing
    ]
    sentence = f"Passages read from {len(read)} of {len(rows)} selected papers"
    if processing:
        sentence += f"; {len(processing)} still processing"
    if not_read:
        sentence += f"; {len(not_read)} not opened in this answer"
    return {
        "selected": len(rows),
        "read": len(read),
        "processing": len(processing),
        "not_read": not_read,
        "sentence": sentence + ".",
    }


REVIEW_WORDS = (
    "To review these papers against the standards, use Review on each one: the Review engine writes the comment sheet. "
    "A chat answer is no review."
)


def review_offer(question: str, selected) -> list[dict]:
    """The papers to offer the real Review for, when the question asks to review or check the selected papers."""
    if not selected or not _REVIEW_WORDS.search(question or ""):
        return []
    return [
        {"document_id": r["id"], "title": r["filename"], "status": r["status"]}
        for r in _rows(selected)
    ]


def sources_of(result: dict) -> list[dict]:
    """The passages an answer READ: its searched passages and the passages it quotes (an extract answer quotes from
    `answer_passages` and may leave `passages` empty: counting only those said "read from 0 of 10" under a quoted answer)."""
    return [*(result.get("passages") or []), *(result.get("answer_passages") or [])]


def attach(result: dict, question: str, selected, sources: list[dict]) -> dict:
    """The finished answer with its coverage line and, for "review these", the offer of the real Review (both by code)."""
    read_ids = {
        str(src.get("document_id")) for src in sources or [] if src.get("document_id")
    }
    # an answer that lists the papers it opened with their pages says it itself (`chat_analyst`): it brings no passages to count here
    cov = None if (result.get("analysis") or {}).get("read") else coverage(selected, read_ids)
    offer = review_offer(question, selected) if applies(selected) else []
    if cov is None and not offer:
        return result
    notices = list(result.get("notices") or [])
    if cov is not None:
        result["paper_coverage"] = cov
        notices.append(cov["sentence"])
    if offer:
        result["review_offer"] = offer
        notices.append(REVIEW_WORDS)
    result["notices"] = notices
    return result
