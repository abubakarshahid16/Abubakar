"""ONE FILE HOLDING MANY QUERIES IS SPLIT, one query per form (live read of 22 Dec 2026: one e-mail's 41-page PDF held 20 conflict
clarification forms and the app kept them as ONE query: 17 had no entry of their own, four got no answer, and the reply did not say
which form each answer was for).

HOW A FORM IS KNOWN, by code: a page prints its own full number beside a number label near its top ("Code:
<project>-<contractor>-<company>-CFC-<n>", `own_numbers`). A number met in a sentence or on a reference line never starts a form.

ONLY A CLEAR FILE IS SPLIT (review of 22 Dec 2026: a guess hid a covering letter's question): `MIN_FORMS` or more different numbers, and
EVERY page prints exactly one number of its own, all of one kind. A covering letter, a scanned page, a page with two numbers or a number
this code cannot read leaves the whole file with the e-mail's query, and the query's history says how many forms were seen and which pages were not clear.
A file the owner blocked is never split: its parts would be new files the block does not name.

WHAT IS MADE, for each number: a PDF of its own pages (copied page for page under `pdf_guard`; the e-mail's file is only read), taken in
through the same `upload.ingest` as every attachment, readable by exactly those who read the e-mail's file.
  * a number with no query yet: a new query in the same mailbox, from the same sender, with its own form attached. It says which e-mail,
    file and pages it came from, and is prepared like any other. The stored e-mail itself stays with its own query only.
  * a number that has a query already: when that query's own papers hold these words, nothing is added. When they do not (a revised
    form), the form joins it like a follow-up e-mail, but only while no person has worked on it.
  * the query the e-mail made: it reads its own form from now on; the whole file stays listed, marked `split_at`, and is no longer read
    for its question. A form no other query reads (its query is worked on by a person and holds other words) stays here with its pages,
    and the history names it. Only while no person has worked on it, checked again in the one transaction that changes it.

Runs after an e-mail is imported and, once per stored attachment, for those already held (`split_stored`); one split at a time. A stop in
the middle is taken up where it stopped (`_open_query` finishes its own half-made query). A part is readable by nobody but an
administrator until it is attached to its query. Nothing is deleted and nothing is sent. The way back:
TECHNICAL_QUERY_BUNDLE_SPLIT_ENABLED=false.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import threading
import uuid
from difflib import SequenceMatcher

from .db import connect

log = logging.getLogger(__name__)

MIN_FORMS = 3
#: The form's number stands in its header: a number line further down names another paper.
HEADER_LINES = 25
_ONE_SPLIT = threading.Lock()
#: A line that names the form's own number. "Reference" is not one: a form's reference line names other papers.
_LABEL = re.compile(
    r"^[ \t]{0,20}(?:(?:document|doc\.?|form|technical|conflict|finding|query|clarification|tq|cfc|iq)[ \t]{1,4}){0,4}"
    r"(?:code|no\.?|number|nr\.?)[ \t]{0,4}[:.\-]?[ \t]{0,20}(?P<rest>.{0,120})$",
    re.IGNORECASE,
)
#: A heading over other papers' numbers: a number line under it is not the page's own.
_OTHERS = re.compile(r"\b(?:previous|earlier|related|refer(?:ence[sd]?|red)?|parent|original|register|log|list|see also|supersede[sd]?)\b", re.IGNORECASE)
#: A number line this code cannot read ("CFC-OO904"): the page may be another form's.
_LIKE_A_NUMBER = re.compile(r"-[ \t]{0,2}(?:TQ|CFC|IQ)[ \t]{0,2}[-_ ]", re.IGNORECASE)
_TITLE = re.compile(r"^[ \t]{0,20}(?:subject|title)[ \t]{0,4}:[ \t]{0,20}(?P<rest>.{0,200})$", re.IGNORECASE)
_TAIL = re.compile(r"(?:[-_ ]{0,2}R\d{1,2})?[ \t]{0,20}(?:[|,][ \t]{0,4})?(?:(?:rev(?:ision)?\.?|page|date|sheet)\b.{0,60})?", re.IGNORECASE)


def enabled() -> bool:
    from .config import settings

    return bool(settings.technical_query_bundle_split_enabled)


def own_numbers(text: str) -> list[tuple[str, str]]:
    """[(the number's key, the number as printed)] of the form(s) this page says it is, from the number lines of its header."""
    from . import technical_query_subject as S

    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    out: dict[str, str] = {}
    for i, line in enumerate(lines[:HEADER_LINES]):
        if _OTHERS.search(line):
            break
        label = _LABEL.match(line)
        if not label:
            continue
        rest = label.group("rest").strip() or (lines[i + 1][:160] if i + 1 < len(lines) else "")
        found = S.REF.match(rest)
        if found is None or not _TAIL.fullmatch(rest[found.end() :]):
            continue
        parsed = S.parse(found.group(0))
        if parsed and parsed["prefixed"]:
            out.setdefault(parsed["reference"], found.group(0))
    return list(out.items())


def another_form(text: str, own: str) -> bool:
    """A number line ANYWHERE on the page names another query, or one this code cannot read: the page may hold a second form."""
    from . import technical_query_subject as S

    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for i, line in enumerate(lines):
        label = _LABEL.match(line)
        if not label:
            continue
        rest = label.group("rest").strip() or (lines[i + 1][:160] if i + 1 < len(lines) else "")
        found = S.REF.match(rest)
        parsed = S.parse(found.group(0)) if found else None
        if (parsed and parsed["reference"] != own) or (found is None and _LIKE_A_NUMBER.search(rest)):
            return True
    return False


def title(text: str) -> str:
    """The form's own subject line, or ""."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for i, line in enumerate(lines):
        if found := _TITLE.match(line):
            said = found.group("rest").strip() or (lines[i + 1] if i + 1 < len(lines) else "")
            return "" if said.endswith(":") else said[:150]  # a header read column by column gives the next label, not the subject
    return ""


def forms(pages: list[str]) -> tuple[list[dict], list[int]]:
    """([{"reference", "number", "title", "pages": [1-based]}] in reading order, the pages that do not print exactly one number of their own)."""
    out: dict[str, dict] = {}
    unclear: list[int] = []
    for page_no, text in enumerate(pages, 1):
        numbers = own_numbers(text)
        if len(numbers) != 1 or another_form(text, numbers[0][0]):
            unclear.append(page_no)
        for reference, number in numbers:
            form = out.setdefault(reference, {"reference": reference, "number": number, "title": "", "pages": []})
            form["title"] = form["title"] or title(text)
            form["pages"].append(page_no)
    return list(out.values()), unclear


def _texts(path: str) -> list[str]:
    """The text of each page; `technical_query_return.FormError` when a page draws too much to be read safely (`readable`)."""
    from . import pdf_guard, technical_query_return

    with pdf_guard.opened(path) as pdf:
        with pdf_guard.held():
            count = pdf.page_count
        texts = []
        for n in range(count):
            with pdf_guard.held():
                page = pdf.load_page(n)
                technical_query_return.readable(page)
                texts.append(page.get_text("text") or "")
    return texts


def _own_pdf(path: str, pages: list[int]) -> bytes:
    import pymupdf

    from . import pdf_guard

    with pdf_guard.opened(path) as pdf, pdf_guard.held():
        out = pymupdf.open()
        try:
            for page_no in pages:
                out.insert_pdf(pdf, from_page=page_no - 1, to_page=page_no - 1)
            return out.tobytes(garbage=1, deflate=True, no_new_id=True)  # the same pages give the same bytes: a repeat finds the same file
        finally:
            out.close()


def said_pages(pages: list[int]) -> str:
    """"page 4" / "pages 4 to 6" / "pages 4, 9"."""
    if len(pages) == 1:
        return f"page {pages[0]}"
    if pages == list(range(pages[0], pages[-1] + 1)):
        return f"pages {pages[0]} to {pages[-1]}"
    return "pages " + ", ".join(str(p) for p in pages)


def _blocked(document_id: str) -> bool:
    """The owner's block list holds the file (or the list cannot be read: then it is treated as blocked)."""
    from . import claude_approved

    ids = frozenset({document_id})
    try:
        return bool(claude_approved._blocked_ids(claude_approved._hashes_of(ids)))
    except claude_approved.BlockListUnreadable:
        return True


def _part(row, form: dict) -> dict | None:
    """The form's own PDF, checked; None when it did not pass the safety check."""
    from . import attachment_safety, stored_paths

    content = _own_pdf(str(stored_paths.local(row["stored_path"])), form["pages"])
    if attachment_safety.check_before_library(content)["status"] != attachment_safety.CLEAN:
        return None
    return {"content": content, "filename": f"{form['number']}.pdf", "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}


def _stored(part: dict) -> str | None:
    """The part as a stored document nobody is given yet; None when the library holds this very file as somebody's paper."""
    from . import upload

    doc, _job, duplicate_of = upload.ingest(io.BytesIO(part["content"]), part["filename"], split_merged=False)
    if duplicate_of is None:
        return doc["id"]
    with connect() as conn:  # a part stored just before a stop: no reader and no query yet, under the same name
        used = conn.execute(
            "SELECT 1 FROM document_role_access WHERE document_id=? UNION SELECT 1 FROM query_attachments WHERE document_id=?", (doc["id"], doc["id"])
        ).fetchone()
    return doc["id"] if used is None and doc["filename"] == part["filename"] else None


def _attach(conn, row, attachment_id: str, document_id: str) -> None:
    """In the caller's one transaction: the part is its query's attachment, and gets exactly the readers of the e-mail's file (`split_from`:
    a reader added to or removed from that file later reaches its parts by the triggers in `technical_queries`)."""
    from . import access
    from . import technical_queries as tq

    scan = tq._static_check_for(conn, document_id)
    conn.execute(
        "UPDATE query_attachments SET document_id=?, scan_status=?, scan_detail=?, parse_status='pending', split_from=? WHERE id=?",
        (document_id, scan["status"], json.dumps(scan["findings"]), row["id"], attachment_id),
    )
    access.copy_grants(conn, row["document_id"], document_id)


def _open_query(row, form: dict) -> str | None:
    """A query of its own for `form` (made, or finished when an earlier run stopped half way); its id, or None when it was not made."""
    from . import technical_queries as tq
    from .gmail_worker import auto_prepare

    owner = row["owner_user_id"]
    part = _part(row, form)
    if part is None:
        return None
    item, _again = tq.import_message(
        {
            "provider": row["provider"], "mailbox_id": row["mailbox_id"], "provider_message_id": _message_id(row, form),
            "from_address": row["from_address"], "to_addresses": [], "cc_addresses": [], "received_at": row["received_at"], "sent_at": row["sent_at"],
            # a dash after the number would make the title's first word read as a discipline code
            "subject": f"{form['number']}: {form['title']}".rstrip(": "),
            "body": f"This query is {said_pages(form['pages'])} of the file {row['filename']}, which came with the e-mail “{row['subject']}”.",
            "attachments": [{"filename": part["filename"], "media_type": "application/pdf", "size_bytes": part["size"], "sha256": part["sha256"]}],
        },
        owner, True, True, join_if=_UNTOUCHED)  # fmt: skip
    message = next(m for m in item["messages"] if m["provider_message_id"] == _message_id(row, form))
    attachment = message["attachments"][0]
    joined = len(item["messages"]) > 1
    if attachment.get("split_at"):  # a person took the joined query up before the form was attached: it is not read there
        return None
    if not attachment["document_id"]:
        document_id = _stored(part)
        if document_id is None:
            return None
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            free = not joined or conn.execute(_UNTOUCHED, (item["id"],)).fetchone()
            _attach(conn, row, attachment["id"], document_id)
            if not free:
                conn.execute("UPDATE query_attachments SET split_at=? WHERE id=?", (tq.now(), attachment["id"]))
            tq._event(conn, item["id"], "attachment_linked", None, f"attachment={attachment['id']};document={document_id}")
        if not free:
            return None
    if joined:  # it joined a query already there: that one is prepared again, with the new form
        _write_again({"query_id": item["id"], "owner_user_id": item["owner_user_id"]})
    else:
        auto_prepare(item["id"], owner)
    return item["id"]


def _message_id(row, form: dict) -> str:
    return f"{row['provider_message_id']}#{form['reference']}"


#: No person has worked on the query: no wording of theirs, no decision, no typed or edited reply; not approved, sent or closed.
_UNTOUCHED = (
    "SELECT 1 FROM technical_queries q WHERE q.id=? AND q.status IN ('received','triage','drafting','awaiting_review')"
    " AND COALESCE(q.confirmed_question,'')='' AND COALESCE(q.edited_question,'')=''"
    " AND NOT EXISTS (SELECT 1 FROM query_decisions x WHERE x.query_id=q.id)"
    " AND NOT EXISTS (SELECT 1 FROM query_drafts d WHERE d.query_id=q.id AND COALESCE(d.model,'')='')"
)


def _narrow(row, form: dict) -> bool:
    """The e-mail's own query reads its own form instead of the whole file. True when it does from now on."""
    from . import technical_queries as tq

    with connect() as conn:
        if conn.execute("SELECT split_at FROM query_attachments WHERE id=?", (row["id"],)).fetchone()[0]:  # stopped after the change
            return _write_again(row)
        if conn.execute(_UNTOUCHED, (row["query_id"],)).fetchone() is None:
            return False
    part = _part(row, form)
    if part is None:
        return False
    with connect() as conn:  # the same file sent again: the query reads this very form already
        again = conn.execute(
            "UPDATE query_attachments SET split_at=? WHERE id=? AND EXISTS (SELECT 1 FROM query_attachments o JOIN query_messages m ON m.id=o.message_id"
            " WHERE m.query_id=? AND o.sha256=? AND o.split_from IS NOT NULL AND o.split_at IS NULL AND o.document_id IS NOT NULL)",
            (tq.now(), row["id"], row["query_id"], part["sha256"]),
        ).rowcount
    if again:
        return _write_again(row)
    document_id = _stored(part)
    if document_id is None:
        return False
    from .technical_query_word_import import KEPT

    conn = connect()
    conn.execute("BEGIN IMMEDIATE")
    try:  # asked again and changed in one step: a person who approved or wrote meanwhile keeps everything as it was
        free = conn.execute(_UNTOUCHED, (row["query_id"],)).fetchone() and conn.execute(
            "UPDATE query_attachments SET split_at=? WHERE id=? AND split_at IS NULL", (tq.now(), row["id"])
        ).rowcount
        new_id = str(uuid.uuid4())
        conn.execute(  # not free: the part is still recorded with its e-mail, so it is never a loose library paper
            "INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,sha256,created_at,split_from) VALUES (?,?,?,?,?,?,?,?)",
            (new_id, row["message_id"], part["filename"], "application/pdf", part["size"], part["sha256"], tq.now(), row["id"]),
        )
        _attach(conn, row, new_id, document_id)
        if free:  # a reply written for the whole file can no longer be approved, whatever stops next
            conn.execute("UPDATE technical_queries SET status='drafting',updated_at=? WHERE id=? AND status='awaiting_review'" + KEPT, (tq.now(), row["query_id"]))
        else:
            conn.execute("UPDATE query_attachments SET split_at=? WHERE id=?", (tq.now(), new_id))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return _write_again(row) if free else False


def _write_again(row) -> bool:
    """A query whose papers changed here is prepared again. Repeated after a stop; a query a person took up meanwhile is left alone."""
    from . import access, technical_query_auto, technical_query_jobs

    owner = row["owner_user_id"]
    if owner:
        scope = access.scope_for_user(owner)
        technical_query_auto.refresh(row["query_id"], scope.readable_with_attachments, owner, scope.is_admin, scope.unrestricted)
    else:
        technical_query_jobs.prepare_unowned(row["query_id"])
    return True


def prepare_again(query_id: str) -> bool:
    """`_write_again` for a query no person has worked on; False when one has: its question and reply stay as they are."""
    with connect() as conn:
        if conn.execute(_UNTOUCHED, (query_id,)).fetchone() is None:
            return False
        row = conn.execute("SELECT id AS query_id, owner_user_id FROM technical_queries WHERE id=?", (query_id,)).fetchone()
    return _write_again(row)


#: The random id a signing or printing service stamps on each copy (8-4-4-4-12 hexadecimal): two copies of one form differ in it.
_COPY_ID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.IGNORECASE)


def _lines(text: str) -> list[str]:
    """The printed lines of a page, spaces levelled, without a bare page counter ("Page 3 of 41") or a copy's random id."""
    levelled = (" ".join(_COPY_ID.sub(" ", line).split()) for line in (text or "").splitlines())
    return [line for line in levelled if line and not re.fullmatch(r"(?:page|sheet)[: ]{0,2}\d{1,4}(?: ?(?:of|/) ?\d{1,4})?", line, re.IGNORECASE)]


#: A line of a sign-off row: nothing but its labels ("Prepared by  Reviewed by  Approved by"). The two lines after it are titles and names.
_SIGN_LINE = re.compile(r"(?:(?:prepared|revised|reviewed|checked|approved)(?: by)?[ :/|]{0,4}){1,6}", re.IGNORECASE)
_SIGN_LINES = 2
#: A name or a title: a capitalised word, no figure.
_NAME = re.compile(r"[(]?[A-Z][A-Za-z.'\u2019-]{0,30}[),.]?|[&/,-]|of|and")
_DECIDES = frozenset(["no", "not", "none", "never", "yes", "only", "without", "accepted", "acceptable", "rejected", "required", "hold"])


def _signers(lines: list[str]) -> set[int]:
    """The places of the titles and names printed in the lines right after a sign-off row (a line with a word of decision is neither)."""
    out: set[int] = set()
    at = 0
    for i, line in enumerate(lines):
        for back in range(1, _SIGN_LINES + 1):
            row = i - back
            under = " ".join(lines[max(0, row + 1) : i + 1]).split()
            if row >= 0 and _SIGN_LINE.fullmatch(lines[row]) and all(_NAME.fullmatch(w) and w.casefold().strip("().,") not in _DECIDES for w in under):
                labels = " ".join(lines[max(0, row - 2) : row + 1]).casefold()
                if "approved" in labels and re.search(r"prepared|revised|reviewed|checked", labels):
                    out.update(range(at, at + len(line.split())))
        at += len(line.split())
    return out


def _flat(pages: list[str]) -> list[str]:
    """The lines of a paper as if it had one long page: the head and the foot every page repeats stand once, so a line that a page break
    puts on the one or the other page stands in the same place."""
    each = [_lines(p) for p in pages]
    head = foot = 0
    if len(each) > 1:
        room = min(map(len, each))
        while head < room and len({p[head] for p in each}) == 1:
            head += 1
        while foot < room - head and len({p[-1 - foot] for p in each}) == 1:
            foot += 1
    body = [line for p in each for line in p[head : len(p) - foot]]
    return [*each[0][:head], *body, *each[0][len(each[0]) - foot :]] if each else []


def _prints(copy: list[str], form: list[str]) -> bool:
    """`copy` (its pages) is the same form as `form` (its pages): the same words in the same order, wherever lines and pages break, with
    nothing added and nothing left out. One difference only is let pass: more titles and names under the sign-off row. Any other says no,
    and a no loses nothing: the form is then read by the e-mail's query (`_split`)."""
    copied = _flat(copy)
    said, held, people = " ".join(_flat(form)).split(), " ".join(copied).split(), _signers(copied)
    apart = [c for c in SequenceMatcher(None, said, held, autojunk=False).get_opcodes() if c[0] != "equal"]
    return bool(said) and all(c[0] == "insert" and set(range(c[3], c[4])) <= people for c in apart)


def _reads_already(query_id: str, form_pages: list[str]) -> bool:
    """One paper the query reads prints the whole form. A paper that cannot be read holds nothing."""
    from . import stored_paths

    with connect() as conn:
        paths = [
            r[0]
            for r in conn.execute(
                "SELECT d.stored_path FROM query_attachments a JOIN query_messages m ON m.id=a.message_id JOIN documents d ON d.id=a.document_id"
                " WHERE m.query_id=? AND m.is_inbound=1 AND a.split_at IS NULL AND d.stored_path LIKE '%.pdf'",
                (query_id,),
            )
        ]
    for path in paths:
        try:
            pages = _texts(str(stored_paths.local(path)))
        except Exception as exc:  # noqa: BLE001 - logged by its class; the form is then not counted as read here
            log.warning("technical query: a paper was not compared with a form (%s)", type(exc).__name__)
            continue
        if _prints(pages, form_pages):
            return True
    return False


def _place(row, form: dict, pages: list[str]) -> str:
    """Where a form of the file is read: "opened" (its own query, or joined to one nobody worked on), "held" (its query reads these words
    already), or "" (by no query of its own: its pages stay with the e-mail's query)."""
    from . import technical_queries as tq

    with connect() as conn:
        ours = conn.execute("SELECT 1 FROM query_messages WHERE provider_message_id=?", (_message_id(row, form),)).fetchone()
        others = [r[0] for r in conn.execute("SELECT id FROM technical_queries WHERE ref_key=?", (form["reference"],))]
        joins = conn.execute(  # the queries a message of this mailbox joins (`import_message`)
            "SELECT 1 FROM technical_queries q WHERE q.ref_key=? AND (EXISTS (SELECT 1 FROM query_messages m WHERE m.query_id=q.id AND m.mailbox_id IS ?)"
            " OR NOT EXISTS (SELECT 1 FROM query_messages m WHERE m.query_id=q.id AND m.provider<>'library'))",
            (form["reference"], row["mailbox_id"]),
        ).fetchone()
    if not ours and others:
        if any(_reads_already(q, [pages[n - 1] for n in form["pages"]]) for q in others):
            return "held"
        if not joins:
            return ""
    try:
        return "opened" if _open_query(row, form) else ""
    except tq.NotJoined:
        return ""


def split_attachment(attachment_id: str) -> int:
    """Split one stored attachment when it clearly holds many forms; how many queries were opened. Checked once (`bundle_checked_at`, set
    last, so a stop in the middle is taken up again)."""
    from . import technical_queries as tq

    with _ONE_SPLIT:
        with connect() as conn:
            row = conn.execute(
                "SELECT a.id, a.message_id, a.filename, a.document_id, d.stored_path, m.query_id, m.provider, m.mailbox_id, m.provider_message_id,"
                " m.from_address, m.subject, m.received_at, m.sent_at, q.ref_key, q.owner_user_id FROM query_attachments a"
                " JOIN documents d ON d.id=a.document_id JOIN query_messages m ON m.id=a.message_id JOIN technical_queries q ON q.id=m.query_id"
                " WHERE a.id=? AND a.bundle_checked_at IS NULL AND a.split_from IS NULL"
                " AND a.scan_status<>'static_check_flagged' AND m.is_inbound=1 AND m.provider<>'library'",
                (attachment_id,),
            ).fetchone()
        opened, said = _split(dict(row)) if row is not None and str(row["filename"]).lower().endswith(".pdf") else (0, None)
        with connect() as conn:
            if said:
                tq._event(conn, row["query_id"], "file_split" if opened or "own form=yes" in said else "file_not_split", None, said)
            conn.execute("UPDATE query_attachments SET bundle_checked_at=? WHERE id=?", (tq.now(), attachment_id))
    return opened


def _split(row: dict) -> tuple[int, str | None]:
    """(queries opened, what the query's history says; None when the file does not look like several forms)."""
    from . import stored_paths
    from .technical_query_return import FormError

    try:
        pages = _texts(str(stored_paths.local(row["stored_path"])))
    except FormError:
        return 0, "a page of the file draws too much to be read for its forms"
    found, unclear = forms(pages)
    if len(found) < 2:
        return 0, None
    seen = f"forms={len(found)}"
    if len(found) < MIN_FORMS or unclear:
        why = f"pages with no single number of their own: {said_pages(unclear)}" if unclear else "two forms: one may be an annex of the other"
        return 0, f"{seen};{why}"
    if len({form["reference"].rsplit("-", 1)[0] for form in found}) > 1:
        return 0, f"{seen};forms of different kinds: some may be annexes of the others"
    if _blocked(row["document_id"]):
        return 0, f"{seen};the file is on the owner's block list"
    placed: dict[str, list[str]] = {"opened": [], "held": [], "": []}
    kept: list[int] = []
    for form in found:
        if form["reference"] != row["ref_key"]:
            where = _place(row, form, pages)
            placed[where].append(form["number"])
            kept += [] if where else form["pages"]
    own = next((f for f in found if f["reference"] == row["ref_key"]), None)
    said = f"{seen};opened={len(placed['opened'])};own form={'yes' if own and _narrow(row, own | {'pages': sorted(own['pages'] + kept)}) else 'no'}"
    said += f";read by their own query already: {', '.join(placed['held'])}" if placed["held"] else ""
    said += f";no query of its own reads it, kept here: {', '.join(placed[''])}" if placed[""] else ""
    return len(placed["opened"]), said


def _split_all(where: str, args: tuple, stopping=lambda: False) -> int:
    if not enabled():
        return 0
    with connect() as conn:
        ids = [
            r[0]
            for r in conn.execute(
                "SELECT a.id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id WHERE a.document_id IS NOT NULL"
                f" AND a.bundle_checked_at IS NULL AND {where} ORDER BY m.received_at, a.created_at",
                args,
            )
        ]
    opened = 0
    for attachment_id in ids:
        if stopping():
            break
        try:
            opened += split_attachment(attachment_id)
        except Exception as exc:  # noqa: BLE001 - logged by its class; the query stands as it is and the next start tries again
            log.warning("technical query: a file was not checked for several forms (%s)", type(exc).__name__)
    return opened


def split_query(query_id: str) -> int:
    """The attachments of one query just imported."""
    return _split_all("m.query_id=?", (query_id,))


def split_stored(stopping=lambda: False) -> int:
    """Every stored attachment not checked yet (once each)."""
    return _split_all("1=1", (), stopping)
