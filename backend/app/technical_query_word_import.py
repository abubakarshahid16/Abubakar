"""A CORRECTED WORD REPLY PUT INTO ITS QUERY'S RECORD, AND ITS E-MAIL FOR INTERNAL ENGINEERING REVIEW (owner, 23 Dec 2026: "Import the
corrected Word responses into their corresponding live application records"; "Distinguish between sending a draft for internal engineering
review and issuing a final approved response to the contractor").

THE FILE IS THE REPLY. The Word file a person loads is matched to its query by the number printed in the file itself, never by a guess.
Its two COMPANY boxes are read and stored as a NEW version of the reply; the file's own bytes are kept with that version, in the database,
and are what the page opens, what is downloaded and what an e-mail carries. Earlier versions stay in the history.
  * REFUSED, with the reason in words: a file without a query number, or with several; a query the person may not see; a reply that is
    approved, sent or closed; a reply an engineer typed; an empty COMPANY box; a check mark or an AI program's name left in the boxes; a
    file the safety check does not pass. The same file loaded twice changes nothing.
  * HONEST: the version keeps the model of the reply it corrects (or says the model was not recorded), so it stays "AI, to be checked"
    until an engineer approves it. Lines outside the COMPANY boxes that differ from the contractor's form are counted and said.
  * NOT WRITTEN OVER: `KEPT` keeps the automatic runs (a new search rule, a new question reader) from putting such a reply back to drafting.
  * THE INTERNAL REVIEW is its own step with its own record (`query_internal_reviews`), apart from the approval and from anything sent to a
    contractor. The e-mail file has no recipient: the person writes the engineer's address in their own mail program. The app sends nothing.
No network, no AI, no text in a log.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
from collections import Counter
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate
from pathlib import Path
from typing import Any

from . import technical_query_clean as C
from . import technical_query_return as R
from . import tq_form_boxes as B

log = logging.getLogger(__name__)

PROMPT_VERSION = "word-import-1"
NO_MODEL = "AI draft corrected in Word (model not recorded)"
LOADED_EVENT, REVIEW_EVENT = "word_reply_loaded", "internal_review"
HEADER = "Corrected in Word. An engineer checks and approves it before it is sent."
OPEN_STATES = ("received", "triage", "drafting", "awaiting_review", "changes_requested")
MAX_BYTES = 40 * 1024 * 1024
#: The condition every automatic step adds before it puts a waiting reply back to drafting: never one loaded from a Word file.
KEPT = (" AND NOT EXISTS (SELECT 1 FROM query_drafts wd WHERE wd.query_id=technical_queries.id AND wd.prompt_version LIKE 'word-import-%'"
        " AND wd.version=(SELECT MAX(we.version) FROM query_drafts we WHERE we.query_id=wd.query_id))")  # fmt: skip
#: A check mark of the app, or a source mark, that has no place in a finished letter.
_MARKS = re.compile(r"to be checked|no source given|the source says|cited words|needs confirmation|\[S\d{1,3}", re.IGNORECASE)
_BULLET = re.compile(r"[\u2022\u00b7\u25aa\uf0b7][ \t\u00a0]*")
_BOLD_ON = re.compile(r"<w:b(?:\s[^<>]{0,100}w:val=\"(?:1|true|on)\"[^<>]{0,60})?\s{0,3}/>")
_RUN = re.compile(r"<w:r(?:\s[^<>]{0,300})?>((?:[^<]|<(?!/?w:r[\s>])){0,40000}?)</w:r>")
_WORDS = re.compile(r"<w:t(?:\s[^<>]{0,200})?>([^<]*)</w:t>|<w:(?:tab|br)(?:\s[^<>]{0,200})?/>")


class Refused(ValueError):
    """Nothing was stored; the message is the plain reason shown on screen."""


def create_tables(conn) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS query_reply_files (
        draft_id TEXT PRIMARY KEY REFERENCES query_drafts(id) ON DELETE CASCADE,
        query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
        attachment_id TEXT, filename TEXT NOT NULL, sha256 TEXT NOT NULL, answer_sha256 TEXT NOT NULL, data BLOB NOT NULL,
        loaded_by TEXT REFERENCES users(id) ON DELETE SET NULL, loaded_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS query_internal_reviews (
        draft_id TEXT PRIMARY KEY REFERENCES query_drafts(id) ON DELETE CASCADE,
        query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
        prepared_by TEXT REFERENCES users(id) ON DELETE SET NULL, prepared_at TEXT NOT NULL,
        sent_by TEXT REFERENCES users(id) ON DELETE SET NULL, sent_at TEXT
    );
    """)


def is_import(draft: dict[str, Any] | None) -> bool:
    return str((draft or {}).get("prompt_version") or "").startswith("word-import-")


# ------------------------------------------------------------------------------------------------------------ reading the file


def _document(data: bytes) -> str:
    try:
        with R.open_word(data) as book:
            return book.read("word/document.xml").decode("utf-8")
    except (R.FormError, KeyError, UnicodeDecodeError, OSError, RuntimeError, ValueError) as exc:
        raise Refused(str(exc) if isinstance(exc, R.FormError) else "the Word file could not be opened (it may be damaged or locked)") from exc


def _filled(xml: str) -> dict[str, list[Any]]:
    """{box: its paragraphs} for the two titled COMPANY boxes: the box beside or directly under its title, or the lines under the title in
    the same box. Two boxes with one title, or none, gives nothing for it: never a guess."""
    found: dict[str, list[list[Any]]] = {B.EVALUATION: [], B.RESOLUTION: []}

    def walk(nodes: list[Any]) -> None:
        for node in nodes:
            if node.kind != "tbl":
                walk(node.children)
                continue
            grid = [R._kids(row, "tc") for row in R._kids(node, "tr")]
            for i, cells in enumerate(grid):
                for k, cell in enumerate(cells):
                    paras = R._kids(cell, "p")
                    kind = B.label_kind(paras[0].text()) if paras else None
                    if kind in found:
                        rest = [p for p in paras[1:] if p.text().strip()]
                        if not rest and k + 1 < len(cells):
                            rest = R._kids(cells[k + 1], "p")
                        elif not rest and len(cells) == 1 and i + 1 < len(grid) and len(grid[i + 1]) == 1:
                            rest = R._kids(grid[i + 1][0], "p")
                        found[kind].append(rest)
                    walk([c for c in cell.children if c.kind == "tbl"])

    walk(R._tree(xml))
    return {kind: boxes[0] if len(boxes) == 1 else [] for kind, boxes in found.items()}


def _line(xml: str, para: Any) -> str:
    """One paragraph as a line of the stored reply: bold kept when the whole line is bold, a list mark as the reply writes it."""
    import html

    raw = xml[para.start : para.end]
    words, bold = "", True
    for run in _RUN.finditer(raw):
        said = "".join(html.unescape(m.group(1)) if m.group(1) is not None else " " for m in _WORDS.finditer(run.group(1)))
        words += said
        bold = bold and (not said.strip() or bool(_BOLD_ON.search(run.group(1))))
    if "".join(words.split()) != "".join(para.text().split()):  # words outside plain runs (a link, a field): the paragraph's own text
        words, bold = para.text(), False
    words = " ".join(words.split())
    if not words:
        return ""
    if m := _BULLET.match(words):
        return f"- {words[m.end():]}"
    if R._NUMPR.search(raw):
        return f"- {words}"
    return f"**{words}**" if bold and "*" not in words else words


def read_reply(data: bytes) -> str:
    """The reply's text from the two COMPANY boxes, in the form every stored reply has."""
    from .technical_query_reply_format import HEADINGS

    xml = _document(data)
    try:
        boxes = _filled(xml)
    except R.FormError as exc:
        raise Refused(str(exc)) from exc
    parts = {kind: [_line(xml, p) for p in paras] for kind, paras in boxes.items()}
    for kind, lines in parts.items():
        if not any(lines):
            raise Refused(f"the {R._part_name(kind)} box of this file is empty or was not found")
    said = "\n".join(line for lines in parts.values() for line in lines)
    if left := _MARKS.search(said):
        raise Refused(f"the reply in this file still holds a check mark (\u201c{left.group(0)}\u201d): take it out and load the file again")
    if names := C.names_left(said):
        raise Refused(f"the reply in this file names an AI program (\u201c{names[0]}\u201d): take it out and load the file again")
    first, second, _basis = HEADINGS["contractor"]
    body = [first, *parts[B.EVALUATION], "", second, *parts[B.RESOLUTION]]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(body)).strip()


def _outside(xml: str) -> Counter:
    """The words of every paragraph outside the two COMPANY boxes, the app's own draft line left out."""
    boxes = [p for paras in _filled(xml).values() for p in paras]
    out: Counter = Counter()

    def walk(nodes: list[Any]) -> None:
        for node in nodes:
            if node.kind == "p":
                words = " ".join(node.text().split())
                if words and not any(node.start == b.start for b in boxes) and words != R.DRAFT_TOP and words != R.draft_top():
                    out[words] += 1
            else:
                walk(node.children)

    walk(R._tree(xml))
    return out


def without_draft_line(data: bytes) -> bytes:
    """The file as it goes out once an engineer approved it: the app's own red draft line at the top is taken off, nothing else."""
    import zipfile

    xml = _document(data)
    first = next((n for n in R._tree(xml) if n.kind in ("p", "tbl")), None)
    if first is None or first.kind != "p" or " ".join(first.text().split()) not in (R.DRAFT_TOP, R.draft_top()):
        return data
    new = xml[: first.start] + xml[first.end :]
    R._well_formed(new.encode("utf-8"))
    out = io.BytesIO()
    with R.open_word(data) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            dst.writestr(info, new.encode("utf-8") if info.filename == "word/document.xml" else src.read(info.filename))
    return out.getvalue()


# ------------------------------------------------------------------------------------------------------------ loading it


def number_in(filename: str, data: bytes) -> str:
    """The one query number of the file, as a key: printed in it, else in its name."""
    import tempfile

    from . import technical_query_files

    with tempfile.NamedTemporaryFile(suffix=".docx") as kept:
        kept.write(data)
        kept.flush()
        try:
            pages = technical_query_files.word_pages(kept.name)
        except R.FormError as exc:
            raise Refused(str(exc)) from exc
    key, _printed, several = technical_query_files.number_of(filename, pages)
    if several:
        raise Refused("this file prints several query numbers, so it is not clear which query it answers")
    if not key:
        raise Refused("no TQ or CFC number was found in this file or in its name")
    return key


def query_for(key: str, visible: tuple[Any, ...]) -> str:
    """The one query with this number that the person may see."""
    from . import technical_queries as tq
    from .db import connect
    from .technical_query_files import same_number

    where, args = tq._visible_where(*visible)
    with connect() as conn:
        rows = [r for r in conn.execute(f"SELECT id, ref_key, status FROM technical_queries{where}", args) if r["ref_key"]]
    for found in ([r for r in rows if r["ref_key"] == key], [r for r in rows if same_number(key, r["ref_key"])]):
        live = [r for r in found if r["status"] not in ("duplicate", "cancelled")] or found
        if len(live) == 1:
            return live[0]["id"]
        if live:
            raise Refused("more than one query has this number: open the query and settle that first")
    raise Refused("no query with this number is in your list")


def _own_form(item: dict[str, Any], data: bytes, may_read) -> tuple[dict[str, Any] | None, int]:
    """(the contractor's Word form this file was made from, how many lines outside the COMPANY boxes differ from it): the form with the
    fewest differences, the newest e-mail's first."""
    from . import technical_query_files

    offered = R.choices(item, may_read)
    others = technical_query_files.other_forms(item, offered)
    order = {a["id"]: n for n, m in enumerate(item.get("messages") or []) for a in m.get("attachments") or []}
    ours = _outside(_document(data))
    best = None
    for one in sorted((c for c in offered if c["kind"] == "word" and c["attachment_id"] not in others), key=lambda c: -order.get(c["attachment_id"], 0)):
        stored = R._stored_bytes(one["document_id"])
        if stored is None:
            continue
        try:
            theirs = _outside(_document(stored))
        except (Refused, R.FormError):
            continue
        apart = sum(((ours - theirs) + (theirs - ours)).values())
        if best is None or apart < best[1]:
            best = (one, apart)
    return best or (None, 0)


def load(query_id: str, filename: str, data: bytes, *, user_id: str | None, visible: tuple[Any, ...], may_read) -> dict[str, Any]:
    """Store the file as the query's newest reply version. Returns {query_id, reference, state: loaded | same, words}."""
    from . import attachment_safety
    from . import technical_queries as tq
    from .db import connect

    if len(data) > MAX_BYTES:
        raise Refused("the Word file is too large")
    checked = attachment_safety.check_before_library(io.BytesIO(data))
    if checked["status"] != attachment_safety.CLEAN:
        raise Refused("the file was not accepted: the safety check found active content in it or could not read it")
    answer = read_reply(data)
    item = tq.get(query_id, *visible)
    if item is None:
        raise Refused("no query with this number is in your list")
    reference = item.get("ref_display") or item.get("ref_key")
    latest = (item.get("drafts") or [None])[-1]
    digest = hashlib.sha256(data).hexdigest()
    with connect() as conn:
        same = conn.execute("SELECT 1 FROM query_reply_files WHERE draft_id=? AND sha256=?", ((latest or {}).get("id"), digest)).fetchone()
    if same and item["status"] != "changes_requested":
        return {"query_id": query_id, "reference": reference, "state": "same", "words": "This file is the reply already."}
    if item["status"] not in OPEN_STATES:
        raise Refused("the reply of this query is approved, sent or closed already: it is not changed")
    if latest and not latest.get("model"):
        raise Refused("an engineer wrote the reply of this query: it is not replaced")
    form, apart = _own_form(item, data, may_read)
    if form is None:
        raise Refused("this query has no Word form of the contractor to compare the file with")
    told = ["This reply was corrected in Word and loaded from that file. Its clauses are named in the text; read them before you approve."]
    if apart:
        told.append(f"{apart} line{'s' if apart != 1 else ''} outside the COMPANY boxes differ from the contractor's form: compare the two files.")

    def keep(conn, draft_id: str) -> None:
        conn.execute("INSERT INTO query_reply_files(draft_id,query_id,attachment_id,filename,sha256,answer_sha256,data,loaded_by,loaded_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (draft_id, query_id, form["attachment_id"], form["filename"] or Path(filename).name, digest,
                      hashlib.sha256(answer.encode()).hexdigest(), data, user_id, tq.now()))  # fmt: skip
        tq._event(conn, query_id, LOADED_EVENT, user_id, f"draft={draft_id};file={digest[:16]};lines_apart={apart}")

    tq.add_draft(query_id, answer, [], told, user_id, *visible, citations=[], model=(latest or {}).get("model") or NO_MODEL,
                 prompt_version=PROMPT_VERSION, from_word=keep)  # fmt: skip
    log.info("technical query: a corrected Word reply was loaded")
    return {"query_id": query_id, "reference": reference, "state": "loaded",
            "words": "Loaded. It waits for an engineer's approval." + (f" {told[1]}" if apart else "")}  # fmt: skip


def stored(draft: dict[str, Any] | None) -> dict[str, Any] | None:
    """The Word file of this version, checked against its own digest and the version's text; None for every other reply."""
    from .db import connect

    if not is_import(draft):
        return None
    with connect() as conn:
        row = conn.execute("SELECT attachment_id,filename,sha256,answer_sha256,data FROM query_reply_files WHERE draft_id=?", (draft["id"],)).fetchone()
    if row is None:
        return None
    if hashlib.sha256(row["data"]).hexdigest() != row["sha256"] or hashlib.sha256(str(draft.get("answer") or "").encode()).hexdigest() != row["answer_sha256"]:
        raise ValueError("the stored Word file does not match the reply: load the file again")
    return dict(row)


# ------------------------------------------------------------------------------------------------------------ the internal review

REVIEW_BODY = (
    "Dear Sir,\n\nPlease find attached the draft COMPANY response to {name} for internal engineering review.\n\n"
    "This is a draft. It has not been approved and has not been issued to the contractor. Please confirm the response, or mark your "
    "corrections in the attached {file}.\n\nRegards\n"
)
NO_ADDRESS = "No address is set. Write the reviewing engineer's address in your mail program."
LOCKED = "The app does not send this e-mail: sending is switched off until the owner approves it. Download it, write the address, check it and send it from your mail program."


def _message_of(item: dict[str, Any], attachment_id: str | None) -> dict[str, Any]:
    """The received e-mail that brought the form the reply is written in (a query can hold an older e-mail too), else the newest one."""
    inbound = [m for m in item.get("messages") or [] if m.get("is_inbound", 1)]
    for message in reversed(inbound):
        if any(a.get("id") == attachment_id for a in message.get("attachments") or []):
            return message
    return inbound[-1] if inbound else {}


def _parts(item: dict[str, Any], made: dict[str, Any]) -> dict[str, Any]:
    from . import technical_query_eml as E

    source = _message_of(item, made.get("attachment_id"))
    subject = E._MARK_PREFIX.sub("", R._header(source.get("subject") or item.get("subject"), 250).replace("=?", " "))
    thread = R._header(source.get("internet_message_id") or E._stored_message_id(source), 260)
    name = R._header(item.get("ref_display") or item.get("ref_key") or "this query", 120)
    return {"subject": f"Re: {subject}" if subject else f"Re: {name}", "thread": thread if R._MESSAGE_ID.fullmatch(thread) else None,
            "body": REVIEW_BODY.format(name=name, file="PDF" if made["kind"] == "pdf" else "Word file"), "attachment": R._header(made["filename"], 120)}  # fmt: skip


def review_state(item: dict[str, Any], made: dict[str, Any], *, permitted: bool) -> dict[str, Any]:
    """What the page shows of the internal-review e-mail before anything leaves: no recipient, subject, body, file, thread and its record."""
    from .db import connect

    parts = _parts(item, made)
    with connect() as conn:
        row = conn.execute("SELECT prepared_at, sent_at FROM query_internal_reviews WHERE draft_id=?", (made["draft_id"],)).fetchone()
    sent = row["sent_at"] if row else None
    return {"to": None, "to_words": NO_ADDRESS, "subject": parts["subject"], "body": parts["body"], "attachment": parts["attachment"],
            "in_thread": parts["thread"] is not None, "permitted": permitted, "locked": LOCKED, "draft_id": made["draft_id"],
            "status": "Sent for internal review" if sent else "Prepared, not sent" if row else "Not prepared", "sent_at": sent}  # fmt: skip


def review_email(item: dict[str, Any], made: dict[str, Any]) -> bytes:
    """The e-mail file for the internal review: no To, no Cc, no Bcc and no From; the reply's own file attached, read back before it is given."""
    parts = _parts(item, made)
    message = EmailMessage()
    message["Subject"] = parts["subject"]
    message["Date"] = formatdate(localtime=True)
    message["X-Unsent"] = "1"
    message["X-Not-Sent-By-App"] = "yes"
    if parts["thread"]:
        message["In-Reply-To"] = parts["thread"]
        message["References"] = parts["thread"]
    message.set_content(parts["body"])
    data = Path(made["path"]).read_bytes()
    message.add_attachment(data, maintype="application", subtype="pdf" if made["kind"] == "pdf" else R.WORD_MEDIA.split("/", 1)[1], filename=parts["attachment"])
    raw = message.as_bytes(policy=policy.EmailPolicy(max_line_length=998))
    back = BytesParser(policy=policy.default).parsebytes(raw)
    files = list(back.iter_attachments())
    if any(back.get_all(h) for h in ("To", "Cc", "Bcc", "From", "Reply-To")) or len(files) != 1 or files[0].get_payload(decode=True) != data:
        raise Refused("the e-mail file was not made: what was read back differs from the reply")
    return raw


def record_review(query_id: str, draft_id: str, user_id: str | None, *, sent: bool) -> bool:
    """One record per reply version. `sent`: the person says they sent it from their own mail program; True only the first time."""
    from . import technical_queries as tq
    from .db import connect

    with connect() as conn:
        latest = conn.execute("SELECT id FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
        if latest is None or latest["id"] != draft_id:
            raise Refused("the reply has changed since this page was opened: load the page again")
        conn.execute("INSERT INTO query_internal_reviews(draft_id,query_id,prepared_by,prepared_at) VALUES (?,?,?,?) ON CONFLICT(draft_id) DO NOTHING",
                     (draft_id, query_id, user_id, tq.now()))  # fmt: skip
        if not sent:
            tq._event(conn, query_id, REVIEW_EVENT, user_id, f"draft={draft_id};prepared;not sent by the app")
            return True
        first = conn.execute("UPDATE query_internal_reviews SET sent_by=?,sent_at=? WHERE draft_id=? AND sent_at IS NULL", (user_id, tq.now(), draft_id)).rowcount
        if first:
            tq._event(conn, query_id, REVIEW_EVENT, user_id, f"draft={draft_id};sent by the person from their own mail program")
        return bool(first)


