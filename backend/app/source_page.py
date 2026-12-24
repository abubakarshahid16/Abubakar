"""Opening a cited source, for every query alike: the right page, or one plain sentence saying why there is none.

Four faults of the live app are answered here once (owner, 23 Dec 2026: "page sources are not opening sometimes"):

  * a file name with a character a header cannot hold (a long dash, an Arabic letter) made the original answer 500: `disposition`;
  * a stored file that is gone, damaged or not a PDF made the page picture answer 500: `cannot_draw`;
  * a stated page that is missing, past the end or one off showed no page or the wrong one: `quoted_page` looks the quoted words up in
    the document's own stored page texts. The WHOLE quote must stand on a page, never a part of it: never a guess;
  * an app address opened by itself in a new tab showed raw JSON: `plain_page_for_a_tab`.

Read only: no model, no network. Every caller has already checked that the person may read the document.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from urllib.parse import quote as percent

from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from . import stored_paths, word_render
from .datasheet_inputs import KIND_DOCX, office_kind
from .db import connect
from .number_pictures import readings

FILE_GONE = "the stored original is no longer on disk"
NO_PAGES = "this kind of file has no printed pages to show"
DAMAGED = "the stored file could not be read as a PDF"

#: Fewer letters and digits than this stand on too many pages to say which one was meant.
_QUOTE_MIN = 20
_NOT_A_LETTER = re.compile(r"[\W_]+")


def disposition(kind: str, filename: str) -> str:
    """`Content-Disposition` for any stored file name: the plain name, and the full one (RFC 5987) when the plain one cannot hold it."""
    name = re.sub(r"[\x00-\x1f\x7f]", " ", str(filename)).replace('"', "'")
    plain = name.encode("ascii", "replace").decode("ascii").replace("?", "_")
    whole = "" if plain == name else f"; filename*=UTF-8''{percent(name, safe='')}"
    return f'{kind}; filename="{plain}"{whole}'


def cannot_draw(stored_path: str | None) -> str | None:
    """Why no page of this stored file can be drawn, in words, or None when it is a PDF on disk. Read from its bytes, never its name."""
    path = Path(stored_paths.local(stored_path) or "")
    if not path.is_file():
        return FILE_GONE
    with path.open("rb") as fh:
        return None if b"%PDF-" in fh.read(1024) else NO_PAGES


def is_word(doc: dict) -> bool:
    """A Word file, by its record or (a row stored before the record said so) by its bytes."""
    return doc.get("pagination") == "flow" or office_kind(stored_paths.local(doc.get("stored_path")) or "") == KIND_DOCX


def word_page(doc: dict, stated: int | None, quote: str | None, find: bool) -> word_render.Drawn:
    """The Word file's page to draw; for a link in a reply that states no page and whose words are not found, its first page, said so."""
    drawn = word_render.draw(doc, stated, quote)
    if drawn.doc is None and find and stated is None and not drawn.disabled:
        first = word_render.draw(doc, 1, None)
        if first.doc is not None:
            return word_render.Drawn(doc=first.doc, page=1, note=moved_note(None, None))
    return drawn


def _letters(text: str | None) -> str:
    return _NOT_A_LETTER.sub("", text or "").casefold()


def quoted_page(document_id: str, stated: int | None, quote: str | None) -> int | None:
    """The page that holds the whole quote: the stated page when it does, else the nearest one that does, else None."""
    words = _letters(quote)
    if len(words) < _QUOTE_MIN:
        return None
    try:
        rows = connect().execute(
            "SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY ABS(page_no - ?), page_no", (document_id, stated or 1))
        return next((int(r["page_no"]) for r in rows if any(words in _letters(t) for t in readings(r["text"]))), None)
    except sqlite3.OperationalError:  # the page texts cannot be read now: the stated page is shown as before
        return None


def moved_note(stated: int | None, found: int | None) -> str | None:
    """One sentence when the page shown is not simply the page the source states."""
    if found is None:
        return None if stated else "The source states no page, so the first page is shown."
    if stated is None:
        return f"The source states no page. The quoted words are on page {found}."
    return None if found == stated else f"The quoted words are on page {found} of the file, not page {stated}."


_TAB_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>This file did not open</title></head><body style="font:18px/1.6 sans-serif;color:#111;background:#fff;max-width:40rem;margin:4rem auto;padding:0 1rem">
<h1 style="font-size:1.4rem">This file did not open</h1><p>{why}</p><p><a href="/">Open the app</a></p></body></html>"""
_ANY = "You may be signed out, the file may not be there any more, or you may not be allowed to read it. Open the app, sign in, and press the link there."
_FILE_ADDRESS = re.compile(r"^/api/(?:documents|technical-queries)/.+/(?:original|original\.eml|returned-document(?:/[a-z-]+)?|image)$|^/api/technical-queries/[^/]+/response\.docx$")


async def plain_page_for_a_tab(request: Request, call_next) -> Response:
    """A file's address opened by itself in a browser tab: a refusal is one plain sentence, not raw JSON. The status is unchanged and
    the sentence is the same for every refusal, so it never says whether a file exists. The app's own requests are never touched."""
    response: Response = await call_next(request)
    by_itself = request.method == "GET" and request.headers.get("accept", "").startswith("text/html")
    if response.status_code < 400 or not by_itself or not _FILE_ADDRESS.match(request.url.path):
        return response
    return HTMLResponse(_TAB_PAGE.format(why=_ANY), status_code=response.status_code, headers={"Cache-Control": "no-store"})
