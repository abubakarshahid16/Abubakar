"""Which pages of the paper were NOT read, said plainly (order 14, #1905 picture pages).

A page counts as read only when text came back for it: the PDF's text layer, or a picture reading (the app's local recognition,
`ocr`, of a scan or of a page that is a picture). A page with neither is NOT read, and the review says so on the results page and
on the team file; it is never silently left out. A page whose picture reading has not run yet is only NAMED as waiting (the upload's
own recognition reads it; the review never runs recognition itself). A Word file is counted from the file itself, whatever any
switch says (`docx_unread`): a picture with no stored reading, a drawn shape or chart, the words of a text box, an equation and
the body of a footnote or endnote are each a part not read.

A part not read is TOLD to the AI reader (`block`, in front of the paper's text), and a point whose answer may sit in such a
part is held for the engineer by code (`claim_notes`), never sent as the author's omission (owner rule). With the page-pictures switch on (`aim_review.pictures`, owner 26 Nov 2026), a review on
Claude first reads the paper's no-text pages as pictures inside its run; this list then names only what is still not read.

The record is ids and codes only ("page 7: no_text"), never document text. No model, no network.
"""

from __future__ import annotations

import contextlib
import logging
import re

from .. import docx_signs

log = logging.getLogger(__name__)

#: A page with fewer characters than this has no text for a reader to use (a bare page number is not a page read).
MIN_PAGE_CHARS = 20

NO_TEXT, WAITING, FAILED, NO_TEXT_AFTER = (
    "no_text",
    "waiting_for_picture_reading",
    "picture_reading_failed",
    "picture_reading_no_text",
)
PICTURE_NOT_READ, PICTURE_FAILED = "picture_not_read", "picture_reading_failed"
#: A Word file's other parts the reader does not read (`docx_unread`, counted from the file alone).
PICTURE_LINKED, PICTURE_NO_IMAGE, TEXT_BOX_NOT_READ = (
    "picture_linked",
    "picture_no_image",
    "text_box_not_read",
)
EQUATION_NOT_READ, NOTE_NOT_READ = "equation_not_read", "note_not_read"
#: A page Claude's picture reading was not given: past the per-review limit, or refused (a cap, the lane, the approval).
CAPPED, REFUSED = "picture_reading_capped", "picture_reading_refused"
#: A page the upload's picture stage was reading while the review started (`picture_stage.reading_now`; lead-4, 26 Nov 2026).
BEING_READ = "picture_being_read_at_upload"

#: The plain words of each code (the same on the page and in the file).
WHY_WORDS = {
    NO_TEXT: "it has no text, or almost none (fewer than 20 characters), and no picture reading came back",
    WAITING: "its picture reading has not run yet",
    FAILED: "its picture reading failed",
    NO_TEXT_AFTER: "its picture reading came back with no text",
    PICTURE_NOT_READ: "no picture reading came back",
    PICTURE_FAILED: "its picture reading failed",
    PICTURE_LINKED: "the image is linked from outside the file, so it is not in the file to read",
    PICTURE_NO_IMAGE: "it is a drawn shape, chart or object: it holds no image to read",
    TEXT_BOX_NOT_READ: "it is a text box: the words inside it were not read",
    "picture_format": "its format cannot be opened on this computer (an old vector picture)",
    EQUATION_NOT_READ: "it is an equation: equations of a Word file are not read",
    NOTE_NOT_READ: "the body of a footnote or endnote of a Word file is not read",
    CAPPED: "it is past the limit of pages Claude reads as pictures in one review",
    REFUSED: "Claude's picture reading of it was refused (a spending cap, the lane or the approval)",
    BEING_READ: "it is being read at upload, not read in this review",
    # a DRAWING page (update 13, `drawing_pages`): picture only, or read on its text and title block with its drawing not read
    "drawing_picture_only": "it holds only a few words of text (under 50 characters): the drawing is a picture, and its picture reading has not run",
    "picture_part_not_read": "its text and title block were read; the drawing itself (its lines and symbols) was not",
    "figure_part_not_read": "its text was read; what it shows as a picture (a drawing, a diagram, a graph, an image or equations) was not",
    # a drawing page whose connections were not read (`pid_pages`): what it joins is unknown, never missing
    "connections_not_read": "it holds no drawn lines (a scan or a picture), so what it joins was not read: unknown, never missing",
    "connections_too_dense": "it holds too many drawn lines to read their connections, so what it joins is unknown, never missing",
    "connections_not_read_yet": "it was not looked at for connections yet (past this review's limit of pages or time), so what it "
    "joins is unknown, never missing",
}
#: Entries whose page WAS read (its text came back), only its drawing was not: said apart, never counted as a page not read.
PART_READ = frozenset({"picture_part_not_read", "figure_part_not_read"})
#: Entries whose page's text was read and only its CONNECTIONS were not (`pid_pages`): said in their own words, never as a picture
#: part not read, and never counted as a page not read.
CONNECTIONS = frozenset(
    {"connections_not_read", "connections_too_dense", "connections_not_read_yet"}
)

STEP = "aim_unread_pages"
#: The run's calls row when the check itself failed (`faults`); its own step, so `record_state` still reads "not checked".
CHECK_STEP, PICTURES_STEP = "aim_unread_check", "aim_picture_readings"
#: The record's code when every page had text or a picture reading, and when the check did not run (an older review, a failed check, a missing file).
NONE, NOT_CHECKED = "none", "not_checked"
LISTED, ALL_READ, NOT_RECORDED = "listed", "all_read", "not_recorded"


def with_unread(conn, paper_id: str, paper, _reload, cancelled=None):
    """The paper with its `unread` list filled: a PDF's pages with no usable text (waiting pages are named, not read here), or a Word
    file's pictures with no reading. `_reload` is kept for the caller's signature (the review no longer reloads the paper). Never raises."""
    try:
        ref = _ref(conn, paper_id)
        if ref is None:
            return paper
        if ref["word"]:
            from . import parts

            paper.unread = parts.still_unread(paper, _word_unread(conn, ref["path"], paper))  # fmt: skip
            paper.unread_checked = (
                ref["path"] is not None
            )  # a Word file that was not found was not checked
            return paper
        # 7a: a page waiting for the upload's own picture reading is only NAMED (WAITING); the review never runs recognition itself
        paper.unread = _pdf_unread(conn, paper_id, paper, ref["pages"])
        from . import (
            drawing_pages,
        )  # a paper an engineer confirmed as a drawing: its pages' picture part (update 13); any other paper: nothing

        paper.unread += drawing_pages.marks(
            conn, paper_id, paper, ref["path"], MIN_PAGE_CHARS
        )
        from . import parts

        paper.unread = parts.still_unread(
            paper, paper.unread
        )  # a scan page read as a picture in this review is read
        named = {
            (i["where"], i["why"]) for i in paper.unread
        }  # a PDF page whose picture part has no reading
        paper.unread += [i for i in getattr(paper, "figure_unread", []) if (i["where"], i["why"]) not in named]  # fmt: skip
        # a drawing's symbols and connections; its pages with no lines (`pid_pages`)
        from . import pid_pages

        pid_pages.add(conn, paper_id, paper, ref["path"], cancelled)
        paper.unread_checked = True
    except Exception as exc:  # noqa: BLE001 - never a failed review: the pages are not claimed, and the run says the check failed
        from . import faults

        faults.record(CHECK_STEP, "the unread-pages check", exc)
    return paper


def _ref(conn, paper_id: str) -> dict | None:
    from app import agent_review_pages
    from app.config import settings

    row = conn.execute(
        "SELECT page_count, stored_path, pagination, filename FROM documents WHERE id = ?",
        (paper_id,),
    ).fetchone()
    if row is None:
        return None
    word = (
        str(row["filename"] or "").lower().endswith((".docx", ".dotx"))
        or (row["pagination"] or "") == "flow"
    )
    path = None
    try:  # the stored file: a Word file's pictures are read from it, a PDF's unread pages are rendered from it
        path = agent_review_pages.pdf_path(
            {"stored_path": row["stored_path"]}, settings.data_dir
        )
    except agent_review_pages.PageImageUnavailable:
        path = None
    return {"word": word, "path": path, "pages": int(row["page_count"] or 0)}


def _pdf_unread(conn, paper_id: str, paper, total: int) -> list[dict]:
    last = max([total, *paper.pages])
    state = {
        int(r["page_no"]): (int(r["needs_ocr"] or 0), None)
        for r in conn.execute(
            "SELECT page_no, needs_ocr FROM pages WHERE document_id = ?", (paper_id,)
        )
    }
    recognised: dict[int, object] = {}
    with contextlib.suppress(
        Exception
    ):  # an old database without the table: nothing was recognised
        recognised = {
            int(r["page_no"]): r["error"]
            for r in conn.execute(
                "SELECT page_no, error FROM page_ocr WHERE document_id = ?", (paper_id,)
            )
        }
    from app import picture_stage

    looked_at = picture_stage.recorded(
        conn, paper_id
    )  # the upload's own picture reading (never run inside a review)
    busy = picture_stage.reading_now(paper_id)  # the upload is reading it now
    out = []
    for n in range(1, last + 1):
        if len(str(paper.pages.get(n) or "").strip()) >= MIN_PAGE_CHARS:
            continue
        if busy and n not in looked_at:
            why = BEING_READ
        elif n in looked_at and looked_at[n] != picture_stage.READ:
            why = {
                picture_stage.FAILED: PICTURE_FAILED,
                picture_stage.REFUSED: REFUSED,
                picture_stage.CAPPED: CAPPED,
            }.get(looked_at[n], NO_TEXT_AFTER)
        elif n in recognised:
            why = FAILED if recognised[n] else NO_TEXT_AFTER
        elif state.get(n, (0, None))[0]:
            why = WAITING
        else:
            why = NO_TEXT
        out.append({"where": f"page {n}", "why": why})
    return out


def _word_unread(conn, path, paper=None) -> list[dict]:
    """A Word file's parts the reader did not read (`docx_unread`: counted from the file, whatever any switch says). A picture
    with a stored reading is read only while the Word-pages switch merges readings into the text at upload. Each entry carries
    the page its place was found on ("page": None when it was not found)."""
    if path is None:
        return []
    from app import docx_unread

    found = docx_unread.parts(path)
    walked = _walked_pictures(conn, path)
    if (
        walked is not None
    ):  # the switch is on: the pictures as the upload's walk numbers them (a stored reading has that number)
        found = [p for p in found if p.kind != docx_unread.PICTURE]
    out, at = list(walked or []), 1
    for p in found:
        page = _page_of(p.before, paper, at)
        at = page or at
        out.append({"where": f"{p.kind} {p.no}", "why": p.why, "page": page})
    return out


def _walked_pictures(conn, path) -> list[dict] | None:
    """With the Word-pages switch on: every picture the upload's own walk numbers (`docx_pages.PageWalk`, the numbers the stored
    readings carry) that has no stored reading, with why. None with the switch off (no reading reaches the text: the file's own
    count is the list)."""
    from app import docx_pages, docx_reader
    from app.config import settings

    if not settings.word_page_markers_enabled:
        return None
    pictures = docx_reader.read_structure(path, picture_readings={}).pictures
    read = _read_pictures(conn, path) if pictures else {}
    whys = {docx_pages.PICTURE_LINKED: PICTURE_LINKED, docx_pages.PICTURE_SHAPE: PICTURE_NO_IMAGE}  # fmt: skip
    out = []
    for p in pictures:
        why = whys.get(p.kind)
        if (
            why is None
        ):  # an image stored in the file: read only when its reading is stored
            if read.get(p.no) == "read":
                continue
            why = PICTURE_FAILED if read.get(p.no) == "failed" else PICTURE_NOT_READ
        out.append({"where": f"picture {p.no}", "why": why, "page": None})
    return out


def _read_pictures(conn, path) -> dict[int, str]:
    """{picture number: "read" | "failed"} of the stored readings (asked only while the Word-pages switch is on)."""
    from app import word_pictures

    try:
        rows = conn.execute(
            "SELECT picture_no, status FROM word_picture_readings WHERE file_sha256 = ?",
            (word_pictures._sha256(path),),
        ).fetchall()
    except Exception as exc:  # noqa: BLE001 - no reading: every picture is named as not read
        if "no such table" in str(exc):  # an older database: no picture was ever read
            log.debug("general review: no stored picture readings (%s)", type(exc).__name__)  # fmt: skip
        else:  # a store that holds readings but cannot be read: the run says so
            from . import faults

            faults.record(PICTURES_STEP, "reading the stored picture readings", exc)
        return {}
    words = {word_pictures.STATUS_READ: "read", word_pictures.STATUS_FAILED: "failed"}
    return {int(r[0]): words.get(r[1], "") for r in rows}


def _page_of(before: str, paper, start: int) -> int | None:
    """The first page, from `start` on (parts come in document order), whose text holds the words just before the part."""
    if len(" ".join(str(before or "").split())) < 12 or paper is None or not (key := docx_signs.squash(str(before))[:80]):
        return None
    for n in sorted(paper.pages):
        if n >= start and key in docx_signs.squash(str(paper.pages[n] or "")):
            return n
    return None


# ------------------------------------------------------------------ the record and its words


def note(items: list[dict]) -> str:
    """The run record's code note: "page 7: no_text; page 9: waiting_for_picture_reading" (codes only)."""
    return "; ".join(f"{i['where']}: {i['why']}" for i in items)


_KINDS = ("page", "picture", "equation", "footnote", "endnote")
_ITEM = re.compile(rf"^(?P<where>(?:{'|'.join(_KINDS)}) \d+): (?P<why>[a-z_]+)$")


def from_calls(calls) -> list[dict]:
    """[{where, why, sentence}] read back from the run's calls (`STEP`), in order; nothing for a run that read every page."""
    out: list[dict] = []
    for c in calls if isinstance(calls, list) else []:
        if not isinstance(c, dict) or c.get("step") != STEP:
            continue
        for part in str(c.get("code") or "").split("; "):
            m = _ITEM.match(part.strip())
            if m:
                out.append(
                    {**m.groupdict(), "sentence": sentence(m["where"], m["why"])}
                )
    return out


def record_state(calls) -> str:
    """What the run's record says about unread pages: LISTED (some were not read), ALL_READ (the check ran: none), NOT_RECORDED (an older
    review, or the check did not run). Never "all read" for a review that was not checked."""
    code = None
    for c in calls if isinstance(calls, list) else []:
        if isinstance(c, dict) and c.get("step") == STEP:
            code = str(c.get("code") or "")
    if code is None or code == NOT_CHECKED:
        return NOT_RECORDED
    return ALL_READ if code == NONE else LISTED


def sentence(where: str, why: str) -> str:
    if why in CONNECTIONS:
        return f"{where[0].upper()}{where[1:]}: its connections were not read ({WHY_WORDS[why]})."
    if why in PART_READ:
        return f"{where[0].upper()}{where[1:]}: the picture part was not read ({WHY_WORDS[why]})."
    return f"{where[0].upper()}{where[1:]} was not read: {WHY_WORDS.get(why, 'no reading came back')}."


def summary(items: list[dict]) -> str:
    """One line for the page and the file: how many were not read and which ("Not read: pages 7, 9; picture 3")."""
    part = [
        i["where"].split()[1]
        for i in items
        if i.get("why") in PART_READ and i["where"].startswith("page")
    ]
    joined = [i["where"].split()[1] for i in items if i.get("why") in CONNECTIONS]
    items = [i for i in items if i.get("why") not in PART_READ | CONNECTIONS]
    tail = (
        f" Picture part not read (text and title block read): page{'s' if len(part) > 1 else ''} {', '.join(part)}."
        if part
        else ""
    )
    if joined:
        tail += f" Connections not read: page{'s' if len(joined) > 1 else ''} {', '.join(joined)}."
    if not items:
        return tail.strip()
    parts = []
    for kind in _KINDS:
        nos = [i["where"].split()[1] for i in items if i["where"].split()[0] == kind]
        if nos:
            parts.append(f"{kind}{'s' if len(nos) > 1 else ''} " + ", ".join(nos))
    plain = all(i["where"].split()[0] in ("page", "picture") for i in items)
    return (
        (
            "Not read (no text and no picture reading came back, or it has not run): "
            if plain
            else "Not read: "
        )
        + "; ".join(parts)
        + "."
        + tail
    )


def read_calls(paper):
    """The run-record entries for the paper: where each page's text came from, and (only when some were not read) which were not."""
    from .engine import CallRecord

    calls = [
        CallRecord(
            step="aim_read_pages",
            model="code",
            prompt_chars=0,
            code=paper.source_note(),
        )
    ]
    # ALWAYS written: "none" only when the check really ran and found every page read; "not_checked" when it did not run or failed
    code = (
        note(paper.unread)
        if getattr(paper, "unread", None)
        else (NONE if getattr(paper, "unread_checked", False) else NOT_CHECKED)
    )
    calls.append(CallRecord(step=STEP, model="code", prompt_chars=0, code=code))
    from .pid_pages import call_rows

    return calls + call_rows(paper)


# ------------------------------------------------------------------ told to the AI reader; a point that may sit there is held

BLOCK = (
    "PARTS OF THIS PAPER THAT WERE NOT READ. You do not have their content; what they show is unknown to you:\n%s\n"
    "Never say or imply that the paper lacks, omits, does not include or does not show something that could be in one of these "
    "parts (a figure, a table kept as a picture, a formula, a note, a whole page). For such a point give the label "
    '"Question" with "unread": true in its judgment, name the part, and ask only what could not be checked. A point the text '
    "you were given settles is judged as usual.\n\n"
)


#: The notice names at most this many parts, then says how many more (a file may hold thousands of small drawings).
BLOCK_LINES = 60


def block(paper) -> str:
    """The reader's notice of the parts not read, for the front of the paper's text; "" when every part was read (the paper is
    then given exactly as before)."""
    items = getattr(paper, "unread", None) or []
    if not items:
        return ""
    lines = []
    for i in items:
        near = f" (near page {i['page']})" if i.get("page") and not i["where"].startswith("page") else ""  # fmt: skip
        lines.append(
            f"- {i['where']}{near}: {WHY_WORDS.get(i['why'], 'no reading came back')}"
        )
    more = len(lines) - BLOCK_LINES
    if more > 0:  # a cut with its mark: the run's record keeps every part
        lines = [*lines[:BLOCK_LINES], f"- and {more} more parts that were not read (the full list is in the review's record)"]  # fmt: skip
    return BLOCK % "\n".join(lines)


def claim_notes(paper, j: dict, label: str, quoted: bool, deferred: bool) -> list[str]:
    """`MAY_BE_UNREAD` for a Question or an AI opinion on a paper with parts not read, when the READER ITSELF marked it
    ("unread": true: it was told which parts were not read and judges whether the answer could sit in one): the engineer checks
    it and it is not sent by itself. Only the reader's own Question or opinion: a finding code turned into a Question (its
    quote was not found) stays a comment. Never for a value the vendor left open, never for a verdict. Nothing is held on the
    mere presence of an unread part: a paper with one small picture keeps its other "not stated" questions."""
    from . import MAY_BE_UNREAD

    del quoted  # tried and dropped (review of a24a7849): holding every unquoted Question emptied the comments of most papers
    own = j.get("label") == label and label in ("Question", "AI opinion")
    if not own or deferred or j.get("unread") is not True:
        return []
    return [MAY_BE_UNREAD] if getattr(paper, "unread", None) else []
