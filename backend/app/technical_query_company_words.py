"""COMPANY'S OWN WORDS, TAKEN OUT ONCE, before anything reads a query (two reviews of 24 Dec 2026: the writer did not see them, but the step that reads the
question, a second copy of the form, an e-mail that carried the box and the search for sources still did).

A form that comes in with COMPANY's boxes already written gets the app's own reply (owner, 24 Dec 2026, "Draft a reply every time"), decided from the contract
alone. So every step that reads the query reads it through this module: the pages stored with the query (`context`), the attachments and e-mails given to the
writer (`attachment`, `mail`), and the page pictures (`written`). A person still sees COMPANY's words on the page (`technical_query_files.with_answer`).

Whose box it is: a form that prints ANOTHER query's number is an earlier ruling and is given whole. The query's own form is read by `correspondence.own_reply`,
whatever the words are ("Use the red lid." is no reply to a machine, and still COMPANY's). In a paper without a number, and in an e-mail, only a title that names
COMPANY's evaluation, resolution or reply is such a box. One thing stays when it is unsure: text on a page of its own that follows an empty title at the foot of
the page before, when it does not read like a reply; it may be the contractor's question that runs on, and a lost request is worse."""

from __future__ import annotations

import logging
import re
from typing import Any

log = logging.getLogger(__name__)

#: A quoted older message in an e-mail begins here: a box above it does not run into it.
_QUOTED = re.compile(r"^(?=[>\s]*(?:From:\s|-{3,}\s?(?:Original|Forwarded)))", re.IGNORECASE | re.MULTILINE)


def names_box(line: str) -> bool:
    """The line is the title of a box only COMPANY writes in."""
    from . import tq_form_boxes as T

    low = str(line or "").casefold()
    if "company" not in low:
        return False
    kind = T.label_kind(line) or T.label_kind(line.partition(":")[0])
    return kind in (T.EVALUATION, T.REPLY) or (kind == T.RESOLUTION and "resolution" in low)


def _boxed(pages: list[str]) -> bool:
    return any(names_box(line) for page in pages for line in page.splitlines())


def _empty_word_form(document_id: str) -> bool:
    """A Word form whose own places say that every COMPANY box is empty: what stands there is the form's print."""
    import zipfile

    from . import technical_query_return as R
    from . import tq_form_boxes as T

    try:
        with R.open_word(R._stored_bytes(document_id) or b"") as book:
            found = R.locate_word(book.read("word/document.xml").decode("utf-8", "replace"))
    except (R.FormError, KeyError, zipfile.BadZipFile):
        return False
    return len(found.places) >= max(found.labels[T.EVALUATION] + found.labels[T.RESOLUTION], 1)


def without(pages: list[str], *, own_form: bool) -> list[str]:
    """The pages with COMPANY's words replaced by one line that says so; the same pages when there are none."""
    from . import correspondence as C

    if not own_form and not _boxed(pages):
        return pages
    said, rest, ended = C.own_reply(pages)
    judged = C.reply_state(pages)[0] in ("approved", "reply_unsigned")
    if not said:
        if not (own_form and judged):
            return pages
        lines = {line.strip() for line in C.reply_text(pages).splitlines() if line.strip()}
        return ["\n".join(line for line in page.splitlines() if line.strip() not in lines) for page in pages]
    if ended or judged:
        return rest
    kept = ["\n".join(line for line in now.splitlines() if line != C.REPLY_HIDDEN) for now in rest]
    # a page that lost no word of its own, or one without a title of a box: it stays whole
    return [now if C.REPLY_HIDDEN in now and bare != "\n".join(was.splitlines()) else was for was, now, bare in zip(pages, rest, kept, strict=True)]


def attachment(document_id: str | None, filename: str, pages: list[str], own: str | None) -> list[str]:
    """One attachment's pages as every step reads them. `own`: the query's number."""
    from . import technical_query_files as F

    if not str(filename).lower().endswith((".pdf", ".docx")) or not any("company" in p.casefold() or "response" in p.casefold() or "reply" in p.casefold() for p in pages):
        return pages
    number, _printed, several = F.number_of(filename, pages)
    if number and own and not F.same_number(number, own):
        return pages  # an earlier query's form: a ruling the contractor sent along
    out = without(pages, own_form=bool(number) or several)
    if out != pages and document_id and str(filename).lower().endswith(".docx") and _empty_word_form(document_id):
        return pages
    return out


def written(document_id: str, filename: str, pages: list[str], own: str | None) -> bool:
    """COMPANY has written in this attachment: its page pictures are not shown to the one who writes."""
    return attachment(document_id, filename, pages, own) != pages


def mail(body: str | None) -> str:
    """An e-mail's own text without what stands in a COMPANY box pasted into it."""
    text = str(body or "")
    if "company" not in text.casefold():
        return text
    parts = _QUOTED.split(text)
    return "".join(p if (kept := without([p], own_form=False)) == [p] else kept[0] + "\n" for p in parts)


def context(entries: list[dict[str, Any]], own: str | None, documents: list[str] | None = None) -> list[dict[str, Any]]:
    """The query's stored pages [{filename, page, text}] without COMPANY's words, and without a page that held nothing else. An older query's pages were stored
    with them: they are taken out whenever they are read, so nothing stored is changed."""
    from . import correspondence as C

    files: dict[tuple[str, str], list[int]] = {}
    for n, entry in enumerate(entries):
        if isinstance(entry, dict):
            files.setdefault((documents[n] if documents else "", str(entry.get("filename") or "")), []).append(n)
    out: list[Any] = list(entries)
    for (document_id, filename), places in files.items():
        was = [str(entries[n].get("text") or "") for n in places]
        now = attachment(document_id or None, filename, was, own)
        if now is was:
            continue
        for n, before, after in zip(places, was, now, strict=True):
            if after != before:
                out[n] = {**entries[n], "text": "\n".join(line for line in after.splitlines() if line.strip() != C.REPLY_HIDDEN)}
    return out


def closed_parts(document_id: str, pages: list[str]) -> set[tuple[str, int]] | None:
    """The pictures, equations and text boxes of a Word form that stand in a COMPANY box: straight under its title or after COMPANY's own words. None when the
    file cannot be read: none of them is given then."""
    from . import correspondence as C
    from . import docx_unread, stored_paths
    from .db import connect

    def squash(text: str) -> str:
        return " ".join(text.split()).casefold()

    said = squash(C.own_reply(pages)[0])
    try:
        with connect() as conn:
            row = conn.execute("SELECT stored_path FROM documents WHERE id=?", (document_id,)).fetchone()
        found = docx_unread.parts(str(stored_paths.local(row[0])))
    except Exception as exc:  # noqa: BLE001 - whatever stops the reading, what is not known to be the contractor's is not given
        log.warning("a Word form's pictures were not placed (%s): none is given", type(exc).__name__)
        return None
    return {(p.kind, p.no) for p in found if (before := squash(p.before)) and (names_box(p.before) or before in said)}
