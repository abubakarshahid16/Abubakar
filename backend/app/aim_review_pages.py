"""Page by page: what a general review understood of its paper, what it did not and why (owner objective 7, "universal review").

READ-ONLY and built only from what is already stored; no model, no network, no new record:
  * the run's own list of pages not read (`aim_review.unread`, from the run's calls) and its plain reasons (`WHY_WORDS`);
  * how a read page was read: its text layer (`page_ledger.native_status`), the local recognition (`page_ocr`, a row without an error),
    or a picture reading (`document_parts`, `page_picture_reads`), and whether the drawing's tags were read (`drawing_tag_reads`);
  * what the review used the page for: the comments it sent that cite the page (`aim_review_view.comments_and_confirmations`).

HONESTY: a page counts as read only if text or a picture reading came back. A page the run's list does not name but that has no text and
no reading in the library is NOT read, never "empty". A run whose record of unread pages is missing (an older run) says so and does not
call its pages read: each page then shows what the library holds for it, labelled as not recorded by that run.
"""

from __future__ import annotations

import contextlib
import sqlite3

from . import aim_review_local_view, aim_review_store, aim_review_view, document_parts as DP, picture_stage
from .aim_review import unread

#: How a page was read, in the words of the screen.
TEXT_LAYER, RECOGNISED, PICTURE, TEXT_ONLY, NOT_READ = "text layer", "recognised text", "picture reading", "text", "not read"
HOW_WORDS = {
    TEXT_LAYER: "read from its text",
    RECOGNISED: "read from text the local recognition took off the picture",
    PICTURE: "read as a picture (AI reading of the picture, to be checked)",
    TEXT_ONLY: "read from its text",
}
#: Reasons that mean no picture reading came back; on a local-only review no page picture is ever sent, and the page says so.
_PICTURE_GAPS = frozenset({unread.NO_TEXT, unread.WAITING, unread.NO_TEXT_AFTER, unread.PICTURE_NOT_READ, "drawing_picture_only"})
LOCAL_WORDS = "this review ran on the local model, so no page picture was sent to be read"


def _rows(conn, sql: str, args=()) -> list:
    try:
        return conn.execute(sql, args).fetchall()
    except sqlite3.Error:  # an older database without the table: nothing was recorded there
        return []


def _library(conn, paper_id: str) -> dict:
    """What the library holds for the paper's pages: text lengths, ledger status, recognition rows, picture readings, tags."""
    text = {int(r["page_no"]): len(str(r["text"] or "").strip()) for r in _rows(conn, "SELECT page_no, text FROM pages WHERE document_id = ?", (paper_id,))}
    native = {int(r["page_no"]): str(r["native_status"] or "") for r in _rows(conn, "SELECT page_no, native_status FROM page_ledger WHERE document_id = ?", (paper_id,))}
    ocr = {int(r["page_no"]): (r["error"], int(r["char_count"] or 0)) for r in _rows(conn, "SELECT page_no, error, char_count FROM page_ocr WHERE document_id = ?", (paper_id,))}
    pictures = {n for n, st in picture_stage.recorded(conn, paper_id).items() if st == picture_stage.READ}
    with contextlib.suppress(sqlite3.Error):
        pictures |= {int(p["page_no"]) for p in DP.current(conn, paper_id) if p["state"] == DP.READ and str(p["text"]).strip() and p["page_no"] is not None and p["kind"] not in DP.TABLE_KINDS}
    partly: dict[int, str] = {}
    with contextlib.suppress(sqlite3.Error):  # a sheet read as a picture in parts, some of them not read (`drawing_pictures`)
        partly = {int(p["page_no"]): str(p["reason"]) for p in DP.current(conn, paper_id)
                  if p["state"] == DP.READ and p["page_no"] is not None and str(p["reason"]).startswith("read in ")
                  and "not read" in str(p["reason"])}  # fmt: skip
    tags: dict[int, int] = {}
    reads = _rows(conn, "SELECT state, file_sha256 FROM drawing_tag_reads WHERE document_id = ?", (paper_id,))
    if reads and str(reads[0]["state"]) == "read":
        for r in _rows(conn, "SELECT page_no, COUNT(*) AS n FROM drawing_tags WHERE document_id = ? AND file_sha256 = ? GROUP BY page_no", (paper_id, reads[0]["file_sha256"])):
            tags[int(r["page_no"])] = int(r["n"])
    return {"text": text, "native": native, "ocr": ocr, "pictures": pictures, "tags": tags, "partly": partly}


def _how(n: int, lib: dict) -> str:
    """How page `n` was read, or NOT_READ when neither text nor a picture reading is held for it."""
    chars = lib["text"].get(n, 0)
    ocr_error, ocr_chars = lib["ocr"].get(n, ("no row", 0))
    if lib["native"].get(n) == "text" and chars >= unread.MIN_PAGE_CHARS:
        return TEXT_LAYER
    if ocr_error is None and ocr_chars >= unread.MIN_PAGE_CHARS:
        return RECOGNISED
    if n in lib["pictures"]:
        return PICTURE
    return TEXT_ONLY if chars >= unread.MIN_PAGE_CHARS else NOT_READ


def _comment_pages(comments: list[dict]) -> dict[int, int]:
    """page -> how many SENT comments cite it (a comment citing several pages counts once on each)."""
    out: dict[int, int] = {}
    for c in comments:
        pages = c.get("pages") or ([c["page"]] if isinstance(c.get("page"), int) else [])
        for n in {p for p in pages if isinstance(p, int)}:
            out[n] = out.get(n, 0) + 1
    return out


def _sentence(n: int, how: str, why: str | None, code: str | None, comments: int, part: str | None, local: bool) -> str:
    if how == NOT_READ:
        tail = f" ({LOCAL_WORDS})" if local and code in _PICTURE_GAPS else ""
        return f"Page {n}: not read: {why}{tail}"
    used = f"{comments} comment{'s' if comments != 1 else ''} come{'' if comments != 1 else 's'} from it" if comments else "no comment comes from it"
    return f"Page {n}: {HOW_WORDS[how]}; {used}" + (f". Its picture part was not read: {part}" if part else "")


def build(conn, run: dict, scope=None) -> dict:
    """The page-by-page answer for ONE stored general run (the caller has already checked the run and the paper are readable)."""
    if aim_review_view._SHOWN_STATUS.get(str(run.get("status") or "")) is None:
        raise aim_review_view.NotFinished(aim_review_view.NOT_FINISHED_WORDS)
    paper_id = str(run["paper_document_id"])
    calls = run.get("calls") if isinstance(run.get("calls"), list) else aim_review_view._json(run.get("calls_json"), [])
    record = unread.record_state(calls)
    items = unread.from_calls(calls)
    by_page = {int(i["where"].split()[1]): i for i in items if i["where"].startswith("page ")}
    other = [{"where": i["where"], "why": i["why"], "sentence": i["sentence"]} for i in items if not i["where"].startswith("page ")]
    doc = conn.execute("SELECT page_count FROM documents WHERE id = ?", (paper_id,)).fetchone()
    lib = _library(conn, paper_id)
    last = max([int((doc["page_count"] if doc else 0) or 0), *lib["text"], *by_page, 0])
    points = [aim_review_view.line_view(r, i) for i, r in enumerate(aim_review_store.lines(conn, run["run_id"]), 1)]
    comments, _confirmations = aim_review_view.comments_and_confirmations(points)
    cited = _comment_pages(comments)
    local = bool(aim_review_local_view.engine_of(conn, run).get("local"))
    pages = []
    for n in range(1, last + 1):
        item = by_page.get(n)
        part = item["why"] if item and item["why"] in unread.PART_READ else None
        recorded_unread = item is not None and part is None and item["why"] not in unread.CONNECTIONS
        how = NOT_READ if recorded_unread else _how(n, lib)
        why = None
        if how == NOT_READ:
            code = item["why"] if item else unread.NO_TEXT
            why = unread.WHY_WORDS.get(code, "no reading came back")
        else:
            code = None
        part_words = unread.WHY_WORDS[part] if part else None
        if part_words is None and n in lib.get("partly", {}):  # read as a picture in parts, some of them not
            part_words = f"its picture was {lib['partly'][n]}"
        pages.append({
            "page": n, "how": how, "why": why, "why_code": code if how == NOT_READ else None, "part_not_read": part_words,
            "comments": cited.get(n, 0), "tags": lib["tags"].get(n, 0),
            "not_recorded_by_run": record == unread.NOT_RECORDED and item is None,
            "sentence": _sentence(n, how, why, code, cited.get(n, 0), part_words, local)
            + (" (this review did not record it)" if record == unread.NOT_RECORDED and item is None else ""),
        })  # fmt: skip
    read = [p for p in pages if p["how"] != NOT_READ]
    return {
        "run_id": run["run_id"], "paper_document_id": paper_id, "record": record,
        "record_words": ("This review did not record which pages it could not read (an older review, or the check did not run). "
                         "Each page shows what the library holds for it; none is claimed as read by this review." if record == unread.NOT_RECORDED else None),
        "pages": pages, "other_parts_not_read": other,
        # a run that recorded nothing about its unread pages has no "read by this review": the counts are then the LIBRARY's, and say so
        "totals_are": "the library's" if record == unread.NOT_RECORDED else "this review's",
        "totals": {
            "pages": len(pages), "read": len(read), "not_read": len(pages) - len(read),
            "read_by": {k: sum(1 for p in read if p["how"] == k) for k in (TEXT_LAYER, TEXT_ONLY, RECOGNISED, PICTURE)},
            "picture_part_not_read": sum(1 for p in pages if p["part_not_read"]),
            "comments_on_pages": sum(p["comments"] for p in pages), "comments_sent": len(comments),
            "comments_without_page": sum(1 for c in comments if not (c.get("pages") or isinstance(c.get("page"), int))),
        },
        "engine_local": local,
    }  # fmt: skip
