"""THE REVIEW READS THE PAPER'S PARTS THAT ARE NOT PLAIN TEXT (owner, 1 Dec 2026: "complete document understanding ... not
merely identifying unread content"; image content through the MCP connection, on the subscription, no paid API).

At the start of a review, for the PAPER UNDER REVIEW only:
  1. what code can read from the file is read locally and stored (`part_reading.read_file_parts`: equations, text boxes, notes);
  2. in a run the connected Claude app answers (`host_model`, engine "claude_mcp"), each picture stored in the file is handed to
     it as an image with the step `part_reading.STEP`, through `HostModel.ask`: the app's own send gate decides first for the
     paper (the block list, the list shown before the start, contracts), exactly as for its text; a refused picture is
     stored as refused and stays "not read". No Claude API call is made here and no money is booked. A Local only run, or a
     run on the Claude API, reads no picture here (the API lane keeps its own page-picture rule, `pictures`);
  3. the readings are added to the page they sit on, each under a line that says what it is and how it was read
     (`document_parts.label`). A picture's reading is an AI's words, not the author's: `qualify` marks every line whose quote
     lies in one, and such a line is never a verdict (Met / Not met become a Question for the engineer's eye).

The way back: AIM_PART_READING_ENABLED=false, and a review is the review it was. Nothing here logs document text.
"""

from __future__ import annotations

import logging

from app import document_parts as DP
from app import part_reading as PR

from .verify import norm

log = logging.getLogger(__name__)

#: `code_note` part of a line whose paper quote lies in a picture read by AI (not the author's own words, not verified by code).
AI_READ = "the quote is from a picture read by AI: not the paper's own text"
READ_STEP = "aim_parts_read"


def on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_part_reading_enabled", True))


def read(conn, paper_id: str, paper, model):
    """The paper with its parts read and added to its pages (`paper.parts`: the stored rows; `paper.ai_read`: the texts read by
    AI, for `qualify`; `paper.figure_unread`: a PDF's pages whose picture part has no reading). Never raises: a break is a
    recorded fault and the paper goes on as it was."""
    if not on():
        return paper
    try:
        from app import word_pictures

        from . import figure_pages, host_model, unread

        ref = unread._ref(conn, paper_id)
        if ref is None or ref["path"] is None:
            return paper  # a file that is not found is said by the unread check
        sha = word_pictures._sha256(ref["path"])
        by_host = (
            getattr(model, "engine", "") == host_model.ENGINE
            or host_model.in_host_run()
        )  # the run's model is wrapped
        counts: dict = {}
        if ref["word"]:
            found = PR.read_file_parts(conn, paper_id, ref["path"], paper.pages, sha)
            counts = (
                _pictures(conn, paper_id, ref["path"], found, model, sha)
                if by_host
                else {}
            )
        else:
            paper.figure_unread = figure_pages.read(
                conn, paper_id, ref["path"], paper, model, sha, by_host
            )
        rows = DP.of(conn, paper_id, sha)
        _merge(paper, rows)
        _record(model, rows, counts)
    except Exception as exc:  # noqa: BLE001 - never a failed review: the parts stay "not read" and the run says so
        from . import faults

        faults.record(
            READ_STEP, "reading the paper's pictures, equations and notes", exc
        )
    return paper


def _pictures(conn, paper_id: str, path, found: list[dict], model, sha: str) -> dict:
    """The file's pictures given to the connected Claude app. {} when the file holds no picture with an image."""
    if not any(p["kind"] == "picture" and p["target"] for p in found):
        return {}

    def ask(png: bytes, name: str):
        answer = model.ask(step=PR.STEP, model="", system=PR.SYSTEM, cached=None, prompt=f"This is {name} of the paper. Read it.",
                           carries={paper_id}, max_tokens=PR.MAX_OUTPUT_TOKENS, images=(png,))  # fmt: skip
        return answer, (model.meter.calls[-1].model if model.meter.calls else "")

    return PR.read_pictures(
        conn, paper_id, path, found, ask, method=DP.CLAUDE_MCP, sha=sha
    )


def _merge(paper, rows: list[dict]) -> None:
    """Each read part's labelled text at the end of its page (a part whose place was not found: at the end of the last page).
    A page with no text of its own (a scan) is not among the pages yet: its reading makes it one."""
    paper.parts, paper.ai_read = rows, []
    last = max(paper.pages) if paper.pages else 1
    for page, text in DP.as_page_text(rows).items():
        n = page if isinstance(page, int) and page >= 1 else last
        paper.pages[n] = (str(paper.pages.get(n) or "").rstrip() + "\n" + text).strip()
    paper.ai_read = [norm(str(r["text"])) for r in rows
                     if r["state"] == DP.READ and r["method"] in (DP.CLAUDE_MCP, DP.CLAUDE_API, DP.LOCAL_OCR)]  # fmt: skip


def _record(model, rows: list[dict], counts: dict) -> None:
    """One row of the run's calls: how many parts of each kind were read and how (counts and codes only)."""
    from .engine import CallRecord

    said = "; ".join(f"{kind}: " + ", ".join(f"{n} {state}" for state, n in sorted(by.items()))
                     for kind, by in sorted(DP.counts(rows).items()))  # fmt: skip
    model.meter.calls.append(CallRecord(step=READ_STEP, model="code", prompt_chars=0, code=said or "no part to read",
                                        note="pictures asked in this run: " + (str(sum(counts.values())) if counts else "0")))  # fmt: skip


#: The not-read reason of a picture that was asked or tried and has no reading (`unread.WHY_WORDS`), by its stored state.
_WHY = {DP.NOT_READABLE: "picture_format", DP.REFUSED: "picture_reading_refused", DP.FAILED: "picture_reading_failed",
        DP.NO_TEXT: "picture_reading_no_text"}  # fmt: skip


def still_unread(paper, items: list[dict]) -> list[dict]:
    """The not-read list without the parts that now have a reading; a part that was tried and not read says why."""
    rows = {
        (r["kind"], int(r["part_no"])): r for r in getattr(paper, "parts", None) or []
    }
    out = []
    for i in items:
        kind, _, no = i["where"].rpartition(" ")
        row = rows.get((kind, int(no))) if no.isdigit() else None
        if row is not None and row["state"] == DP.READ:
            continue
        out.append(
            {**i, "why": _WHY.get(row["state"], i["why"])} if row is not None else i
        )
    return out


def plan_block(conn, paper_id: str) -> dict | None:
    """{"pictures" | "pages", "sentence"} for the plan of a run the connected Claude app answers: the paper's own pictures (a
    Word file) or pages (a PDF) that will be handed to it as images (those with no reading yet). None when there is none, the
    switch is off, or the file cannot be read."""
    if not on():
        return None
    try:
        from app import docx_unread, word_pictures

        from . import figure_pages, unread
        from .paper import load_paper

        ref = unread._ref(conn, paper_id)
        if ref is None or ref["path"] is None:
            return None
        done = DP.state_of(DP.of(conn, paper_id, word_pictures._sha256(ref["path"])))
        final = (DP.READ, DP.NO_TEXT, DP.NOT_READABLE)
        if ref["word"]:
            nos = [p.no for p in docx_unread.parts(ref["path"]) if p.kind == "picture" and p.target
                   and done.get(("picture", p.no), {}).get("state") not in final][: PR.MAX_PICTURES]  # fmt: skip
            word, what = "pictures", "Pictures inside this paper"
        else:
            pages = load_paper(conn, paper_id).pages
            nos = [n for n, _why in figure_pages.candidates(conn, paper_id, ref["path"], pages)
                   if done.get((figure_pages.KIND, n), {}).get("state") not in final][: figure_pages.MAX_PAGES]  # fmt: skip
            word, what = (
                "pages",
                "Pages of this paper (a drawing, a diagram, a graph, a picture, equations or a scan)",
            )
    except Exception as exc:  # noqa: BLE001 - the plan never fails on this list; nothing is promised then
        log.info("parts plan: not listed (%s)", type(exc).__name__)
        return None
    if not nos:
        return None
    return {word: nos, "sentence": f"{what} that the connected Claude will read as images: {len(nos)} "
            f"({word[:-1]}{'s' if len(nos) > 1 else ''} {', '.join(str(n) for n in nos)}). They go with the paper."}  # fmt: skip


def qualify(line: dict, paper) -> dict:
    """A line whose quote lies in a picture read by AI: marked, and never a verdict (the words are an AI's reading of a
    picture, not the paper's own text that code verified)."""
    spans = getattr(paper, "ai_read", None)
    quote = norm(str(line.get("quote") or ""))
    if not spans or not quote or not any(quote in s for s in spans):
        return line
    code = "; ".join(x for x in (str(line.get("code") or ""), AI_READ) if x)
    label = "Question" if line.get("label") in ("Met", "Not met") else line.get("label")
    return {
        **line,
        "code": code,
        "label": label,
        **({"ask": "concern"} if label != line.get("label") else {}),
    }


def after_run(conn, paper_id: str) -> None:
    """After a review: a reading this review added is put into the search index (the upload worker re-indexes the paper), so
    chat, technical queries and the standards search find it too. Never raises."""
    if not on():
        return
    try:
        if DP.request_index(conn, paper_id):
            log.info("parts: the paper goes back to indexing with its new readings")
    except Exception as exc:  # noqa: BLE001 - the review is done; the index is the upload worker's and can be asked again
        log.info("parts: the index was not asked (%s)", type(exc).__name__)
