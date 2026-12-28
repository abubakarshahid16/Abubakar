"""WHAT OF A QUERY'S OWN MAIL AND PAPERS NOBODY HAS READ, said to the AI that writes and to the engineer (28 Dec 2026).

A part that is not read was often not named: an empty scanned page counted as read, a sketch pasted into the mail was called a signature,
the words of a text box came only after the reply. One home for these lines, so both hear the same. What code can read by itself (text
boxes, foot and end notes, equations of a Word file) is read before the reply is written (`read_by_code`); no model is asked here.

Counts, page numbers and file names only; the lines of one query are shown only to those who may open it."""

from __future__ import annotations

import logging
import re

from . import document_parts as DP

log = logging.getLogger(__name__)

NOT_YET = "not read yet: the pictures of a query's papers are read after its first reply"
#: A picture in the mail body smaller than this is an icon, not a sketch (bytes).
ICON = 8_000
_DECORATION = re.compile(r"what it is: (?:logo or decoration|photo)\b")


def _numbers(found: list[int]) -> str:
    """ "2, 5 to 9" """
    runs: list[list[int]] = []
    for n in sorted(set(found)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(str(a) if a == b else f"{a} to {b}" for a, b in runs)


def pages(found: list[int]) -> str:
    return f"page{'s' if len(set(found)) > 1 else ''} {_numbers(found)}"


def _papers(conn, query_id: str) -> list[tuple[str, str]]:
    return [(str(r[0]), str(r[1] or "")) for r in conn.execute(
        "SELECT a.document_id, MIN(a.filename) FROM query_attachments a JOIN query_messages m ON m.id = a.message_id WHERE m.query_id = ? AND m.is_inbound = 1 "
        "AND a.document_id IS NOT NULL AND a.split_at IS NULL GROUP BY a.document_id ORDER BY MIN(a.rowid)", (query_id,))]  # fmt: skip


def read_by_code(conn, query_id: str) -> None:
    """Read what code can read of the query's Word files and keep it with its place; a picture nobody has read yet is kept as such. Once per
    file. A file that cannot be opened stops nothing (its text was not read either, and that is said elsewhere)."""
    from . import docx_unread, part_reading, stored_paths

    for doc, name in _papers(conn, query_id):
        row = conn.execute("SELECT stored_path, sha256 FROM documents WHERE id = ?", (doc,)).fetchone()
        if row is None or not row[0] or not name.lower().endswith(".docx"):
            continue
        try:
            sha = str(row[1] or "")
            have = DP.state_of(DP.of(conn, doc, sha))
            texts = {int(r[0]): str(r[1] or "") for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ?", (doc,))}
            found = docx_unread.parts(str(stored_paths.local(row[0])))
            with conn:
                at = 1  # parts come in the order of the paper, the notes last
                for p in found:
                    note = p.kind in (docx_unread.FOOTNOTE, docx_unread.ENDNOTE)
                    page = part_reading.page_of(p.before, texts, 1 if note else at)
                    at = at if note else (page or at)
                    if (p.kind, p.no) in have:
                        continue
                    seen = {"text": p.text, "state": DP.READ} if p.text else {"reason": NOT_YET, "state": DP.REFUSED}
                    DP.put(conn, doc, p.kind, p.no, method=DP.FILE, page_no=page, file_sha256=sha, **seen)
        except Exception as exc:  # noqa: BLE001 - by its class only
            log.warning("technical query: the parts of a Word file were not read (%s)", type(exc).__name__)


def blank_pages(conn, document_id: str) -> list[int]:
    """The pages without a word: neither the file nor the app's own reading of the scan nor a reading of its picture gave any."""
    seen = {p["page_no"] for p in DP.current(conn, document_id) if p["state"] == DP.READ and p["kind"] == "page_picture"}
    return [int(r[0]) for r in conn.execute(
        "SELECT p.page_no FROM pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id AND o.page_no = p.page_no "
        "WHERE p.document_id = ? AND TRIM(COALESCE(p.text, ''), ' ' || char(9, 10, 12, 13, 160)) = '' AND TRIM(COALESCE(o.text, ''), ' ' || char(9, 10, 12, 13, 160)) = '' "
        "ORDER BY p.page_no", (document_id,)) if int(r[0]) not in seen]  # fmt: skip


def of_paper(conn, document_id: str) -> str:
    """What of one paper is not read: "page 2 (no word could be read there), 2 pictures"; "" when nothing is known to be missing."""
    out = [f"{pages(blank)} (no word could be read there: empty, or a scan not read)"] if (blank := blank_pages(conn, document_id)) else []
    left: dict[str, int] = {}
    for p in DP.current(conn, document_id):
        if p["state"] in (DP.REFUSED, DP.FAILED, DP.NOT_READABLE) and p["kind"] not in DP.TABLE_KINDS and "too small" not in p["reason"]:
            left[p["kind"]] = left.get(p["kind"], 0) + 1
    out += [f"{n} {kind.replace('_', ' ')}{'s' if n > 1 else ''}" for kind, n in left.items()]
    return ", ".join(out)


def sketches(conn, query_id: str) -> list[str]:
    """The files of pictures that stand in the mail itself and are neither icons nor a signature: a signature comes with the mails of other
    queries too (all six kinds held on 28 Dec 2026 did), a sketch does not."""
    return [str(r[0]) for r in conn.execute(
        "SELECT a.filename FROM query_attachments a JOIN query_messages m ON m.id = a.message_id WHERE m.query_id = ? AND m.is_inbound = 1 "
        "AND a.inline_picture = 1 AND a.document_id IS NULL AND a.size_bytes >= ? AND NOT EXISTS (SELECT 1 FROM query_attachments b JOIN query_messages n "
        "ON n.id = b.message_id WHERE b.inline_picture = 1 AND b.size_bytes = a.size_bytes AND n.query_id <> m.query_id) "
        "GROUP BY a.size_bytes ORDER BY MIN(a.rowid)", (query_id, ICON))]  # fmt: skip


def sketch_line(n: int) -> str:
    return (f"{n} picture{'s stand' if n > 1 else ' stands'} in the e-mail itself and {'were' if n > 1 else 'was'} not read: "
            "open the e-mail and look, it may be a sketch that belongs to the question.")  # fmt: skip


def after(conn, query_id: str, day: str | None) -> int:
    """How many of the query's papers came first with a later e-mail than the first one, on the day of the reply on record or after it (any
    day when that reply has no date)."""
    return len(conn.execute(
        "SELECT a.document_id FROM query_attachments a JOIN query_messages m ON m.id = a.message_id WHERE m.query_id = ? AND m.is_inbound = 1 "
        "AND a.document_id IS NOT NULL AND a.split_at IS NULL GROUP BY a.document_id HAVING MIN(SUBSTR(m.received_at, 1, 10)) >= ? "
        "AND MIN(m.received_at) > (SELECT MIN(received_at) FROM query_messages WHERE query_id = ? AND is_inbound = 1)",
        (query_id, day or "", query_id)).fetchall())  # fmt: skip


def mail_cut(conn, query_id: str) -> str | None:
    """A point for the engineer who decides, beside the reply: part of the e-mails was not given to the AI (28 Dec 2026: it stood two folds deep)."""
    from . import technical_query_material as M

    left = M.mail_left_out(conn, query_id, M.SESSION_ROOM[1])
    return f"The e-mails are longer than the AI is given: the newest are given first, {left} characters of the others were left out." if left else None


#: An attached picture of this size is no logo, also when two queries bring it (bytes).
LOGO = 200_000
#: Files that a mail program adds by itself: a digital signature, a contact card, a meeting.
_ADDED = (".p7s", ".p7m", ".asc", ".sig", ".vcf", ".ics")
_PICTURE = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".heic")


def _unread(conn, a) -> bool:
    """True for a file nobody has read and that is not on its way. A very small picture, or a rather small one that comes with other queries
    too, is a logo; one in a zip was sent on purpose (and its size is not known)."""
    name = str(a["filename"]).lower()
    if a["document_id"]:
        return a["paper"] in ("failed", "stored_not_indexed", "stopped")
    if name.endswith((".pdf", ".docx", ".zip")):
        return a["scan_status"] != "pending"  # pending: it is still to come
    if name.endswith(_PICTURE) or str(a["media_type"] or "").startswith("image/"):
        size = a["size_bytes"] or 0
        return bool(a["from_zip"]) or size >= LOGO or (size >= ICON and conn.execute(
            "SELECT 1 FROM query_attachments b JOIN query_messages n ON n.id = b.message_id WHERE b.size_bytes = ? AND n.query_id <> ? AND (b.inline_picture = 1 "
            "OR b.media_type = ?)", (size, a["query_id"], a["media_type"])).fetchone() is None)  # fmt: skip
    return not name.endswith(_ADDED)


def files_missing(conn, query_id: str) -> str | None:
    """A point for the engineer who decides, beside the reply: every file of the e-mails nobody has read, whatever its kind (an Excel file was
    named only in the list of files until 28 Dec 2026). A form that came with others in one e-mail names what that e-mail brought besides.
    Names only: what stands in it goes nowhere."""
    names = [str(a["filename"]) for a in conn.execute(
        "SELECT a.*, m.query_id, d.status AS paper FROM query_attachments a JOIN query_messages m ON m.id = a.message_id LEFT JOIN documents d ON d.id = a.document_id "
        "WHERE (m.query_id = ? OR m.id IN (SELECT w.message_id FROM query_attachments p JOIN query_messages pm ON pm.id = p.message_id "
        "JOIN query_attachments w ON w.id = p.split_from WHERE pm.query_id = ?)) AND m.is_inbound = 1 AND COALESCE(a.inline_picture, 0) = 0 AND a.split_at IS NULL AND a.scan_status <> 'zip_opened' "
        "AND NOT EXISTS (SELECT 1 FROM query_attachments b JOIN query_messages n ON n.id = b.message_id WHERE n.query_id = m.query_id AND n.is_inbound = 1 "
        "AND n.received_at > m.received_at AND b.filename = a.filename AND (b.document_id IS NOT NULL OR b.scan_status = 'zip_opened')) ORDER BY a.rowid",
        (query_id, query_id)) if _unread(conn, a)]  # fmt: skip
    out = [f"Not read, so this reply does not know what stands in it: {', '.join(dict.fromkeys(names))}. Open it yourself."] if names else []
    if conn.execute(  # beside a person's work nothing is written again by itself
            "SELECT 1 FROM query_events WHERE query_id = ? AND event = 'attachment_linked' AND created_at > (SELECT MAX(created_at) FROM query_drafts WHERE query_id = ?)",
            (query_id, query_id)).fetchone():  # fmt: skip
        out.append("A file of the e-mail was added after this reply was written: this reply does not know it.")
    return " ".join(out) or None


def lines(conn, item: dict) -> list[str]:
    """What the engineer is told beside the papers of a query."""
    from . import technical_query_company_words as company
    from . import technical_query_material as M
    from . import technical_query_records

    query_id, out = item["id"], []
    drafts = [d.get("created_at") for d in item.get("drafts") or [] if d.get("created_at")]
    written = DP._when(max(drafts, key=DP._when)) if drafts else None
    late = 0
    for doc, name in _papers(conn, query_id):
        if missing := of_paper(conn, doc):
            out.append(f"{name}: not read: {missing}.")
        if company.ticks_held_back(name, [str(r[0] or "") for r in conn.execute("SELECT text FROM pages WHERE document_id = ? ORDER BY page_no", (doc,))]):
            out.append(f"{name}: some of its ticked boxes were not given to the AI, because they stand near words that may be COMPANY's own part. "
                       "Look at the boxes in the form.")  # fmt: skip
        late += sum(p["kind"] == "picture" and p["state"] == DP.READ and p["method"] != DP.FILE and not _DECORATION.match(p["text"]) and written is not None
                    and DP._when(p["at"]) > written for p in DP.current(conn, doc))  # fmt: skip
    if late:
        out.append(f"{late} picture{'s' if late > 1 else ''} of the Word papers {'were' if late > 1 else 'was'} read only after this reply was written. "
                   "Write the reply again if that matters for the question.")  # fmt: skip
    if n := len(sketches(conn, query_id)):
        out.append(sketch_line(n))
    known = technical_query_records.for_email(item) or {}
    day = known.get("replied_on")
    if known.get("state") == technical_query_records.REPLIED and (n := after(conn, query_id, day)):
        when = f", on or after the day of the reply on record ({day})" if day else ", and the reply on record has no date"
        out.append(f"{n} paper{'s' if n > 1 else ''} came with a later e-mail{when}. {'They were' if n > 1 else 'It was'} not given to the AI, "
                   "because a later paper may hold that reply. Look whether the contractor sent a new or changed form.")  # fmt: skip
    return out
