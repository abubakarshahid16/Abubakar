"""ONE FILE HOLDING MANY QUERIES IS SPLIT, one query per form (live read of 22 Dec 2026: one e-mail's 41-page PDF held 20 conflict
clarification forms and the app kept them as ONE query: 17 had no entry of their own, four got no answer, and the reply did not say
which form each answer was for).

HOW A FORM IS KNOWN, by code: a page prints its own full number beside a number label ("Code: <project>-<contractor>-<company>-CFC-<n>",
`own_number`). A page with no such line belongs to the form before it. A number met only in a sentence never starts a form. A file is
split when it holds `MIN_FORMS` or more different numbers; two are left alone (a form with an earlier one annexed looks the same) and
the query's history says so.

WHAT IS MADE, for each number: a PDF of its own pages (copied page for page under `pdf_guard`; the e-mail's file is only read), taken in
through the same `upload.ingest` as every attachment, readable by exactly those who read the e-mail's file (`access.copy_grants`).
  * a number with no query yet: a new query in the same mailbox, from the same sender, with its own form attached. It says which e-mail,
    file and pages it came from, and is prepared like any other.
  * a number that has a query already: nothing is added to it.
  * the query the e-mail made: it reads its own form from now on; the whole file stays listed, marked `split_at`, and is no longer read
    for its question. Only while no person has decided on it.

Runs after an e-mail is imported and, once per stored attachment, for those already held (`split_stored`). Repeating it changes nothing.
Nothing is deleted and nothing is sent. The way back: TECHNICAL_QUERY_BUNDLE_SPLIT_ENABLED=false.
"""

from __future__ import annotations

import io
import logging
import re
import uuid

from .db import connect

log = logging.getLogger(__name__)

MIN_FORMS = 3
#: A line that names the form's own number. "Reference" is not one: a form's reference line names other papers.
_LABEL = re.compile(
    r"^[ \t]{0,20}(?:(?:document|doc\.?|form|query|clarification|tq|cfc|iq)[ \t]{1,4}){0,2}(?:code|no\.?|number|nr\.?)[ \t]{0,4}[:.\-]?[ \t]{0,20}(?P<rest>.{0,120})$",
    re.IGNORECASE,
)
_TITLE = re.compile(r"^[ \t]{0,20}(?:subject|title)[ \t]{0,4}:[ \t]{0,20}(?P<rest>.{0,200})$", re.IGNORECASE)
_TAIL = re.compile(r"[ \t]{0,20}(?:(?:rev(?:ision)?\.?|page|date|sheet)\b.{0,60})?", re.IGNORECASE)


def enabled() -> bool:
    from .config import settings

    return bool(settings.technical_query_bundle_split_enabled)


def own_number(text: str) -> tuple[str, str] | None:
    """(the number's key, the number as printed) of the form this page belongs to, from its own number line; else None."""
    from . import technical_query_subject as S

    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for i, line in enumerate(lines):
        label = _LABEL.match(line)
        if not label:
            continue
        rest = label.group("rest").strip() or (lines[i + 1][:160] if i + 1 < len(lines) else "")
        found = S.REF.match(rest)
        if found is None or not _TAIL.fullmatch(rest[found.end() :]):
            continue
        parsed = S.parse(found.group(0))
        if parsed and parsed["prefixed"]:
            return parsed["reference"], found.group(0)
    return None


def title(text: str) -> str:
    """The form's own subject line, or ""."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for i, line in enumerate(lines):
        if found := _TITLE.match(line):
            return (found.group("rest").strip() or (lines[i + 1] if i + 1 < len(lines) else ""))[:150]
    return ""


def forms(pages: list[str]) -> list[dict]:
    """[{"reference", "number", "title", "pages": [1-based]}] in reading order: each page with its own number, a page without one with the
    form before it. Pages before the first number belong to none (a covering letter)."""
    out: dict[str, dict] = {}
    current = None
    for page_no, text in enumerate(pages, 1):
        if number := own_number(text):
            current = out.setdefault(number[0], {"reference": number[0], "number": number[1], "title": "", "pages": []})
            current["title"] = current["title"] or title(text)
        if current is not None:
            current["pages"].append(page_no)
    return list(out.values())


def _texts(path: str) -> list[str]:
    from . import pdf_guard

    with pdf_guard.opened(path) as pdf:
        with pdf_guard.held():
            count = pdf.page_count
        texts = []
        for n in range(count):
            with pdf_guard.held():
                texts.append(pdf.load_page(n).get_text("text") or "")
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


def _take_in(row, form: dict) -> dict | None:
    """The form's own PDF as a document readable by exactly those who read the e-mail's file; None when it did not pass the safety check."""
    from . import access, attachment_safety, stored_paths, upload

    content = _own_pdf(str(stored_paths.local(row["stored_path"])), form["pages"])
    if attachment_safety.check_before_library(content)["status"] != attachment_safety.CLEAN:
        return None
    name = f"{form['number']}.pdf"
    doc, _job, duplicate_of = upload.ingest(io.BytesIO(content), name, split_merged=False)
    if duplicate_of is None:
        with connect() as conn:
            access.copy_grants(conn, row["document_id"], doc["id"])
    return {"document_id": doc["id"], "filename": name, "size": len(content), "sha256": doc["sha256"], "held": duplicate_of is not None}


def _readable(document_id: str, bundle_id: str, owner: str | None) -> bool:
    """A file already held is attached only when its owner may read it, as an e-mail's own attachment is (`gmail_worker`)."""
    from . import access
    from .config import settings

    if settings.auth_mode == access.AUTH_DISABLED or document_id == bundle_id:
        return True
    return bool(owner) and access.scope_for_user(owner).may_read_attachment(document_id)


def _open_query(row, form: dict) -> str | None:
    """A query of its own for `form`; its id, or None when it was not made."""
    from . import technical_queries as tq
    from .gmail_worker import auto_prepare

    owner = row["owner_user_id"]
    with connect() as conn:
        flagged = tq.unfiled_attachment_ids(conn)
    taken = _take_in(row, form)
    if taken is None or (taken["held"] and not _readable(taken["document_id"], row["document_id"], owner)):
        return None
    item, _again = tq.import_message(
        {
            "provider": row["provider"], "mailbox_id": row["mailbox_id"], "provider_message_id": f"{row['provider_message_id']}#{form['reference']}",
            "from_address": row["from_address"], "to_addresses": [], "cc_addresses": [], "received_at": row["received_at"], "sent_at": row["sent_at"],
            "subject": f"{form['number']}: {form['title']}".rstrip(": "),  # a dash would make the first word read as a discipline code
            "body": f"This query is {said_pages(form['pages'])} of the file {row['filename']}, which came with the e-mail \u201c{row['subject']}\u201d.",
            "raw_message_hash": row["raw_message_hash"], "raw_storage_ref": row["raw_storage_ref"],
            "attachments": [{"filename": taken["filename"], "media_type": "application/pdf", "size_bytes": taken["size"], "sha256": taken["sha256"]}],
        },
        owner, True, True)  # fmt: skip
    attachment = next(a for m in item["messages"] for a in m["attachments"] if a["sha256"] == taken["sha256"])
    if not attachment["document_id"]:
        tq.link_attachment(item["id"], attachment["id"], taken["document_id"], owner, owner, True, True)
    if taken["held"] and taken["document_id"] not in flagged:
        with connect() as conn:  # a paper the library already held is not hidden by being attached to a query
            tq.mark_filed(conn, taken["document_id"], owner)
    auto_prepare(item["id"], owner)
    return item["id"]


def _untouched(item: dict) -> bool:
    """No person has decided on the query or typed its reply, and it is not approved or closed."""
    drafts = item.get("drafts") or []
    return (
        item["status"] in ("received", "triage", "drafting", "awaiting_review")
        and not item.get("decisions")
        and not (drafts and not drafts[-1].get("model"))
    )


def _narrow(row, form: dict) -> bool:
    """The e-mail's own query reads its own form instead of the whole file. True when it does from now on."""
    from . import technical_queries as tq
    from . import technical_query_auto

    owner = row["owner_user_id"]
    item = tq.get(row["query_id"], owner, True, True)
    if item is None or not _untouched(item):
        return False
    taken = _take_in(row, form)
    if taken is None or (taken["held"] and not _readable(taken["document_id"], row["document_id"], owner)):
        return False
    new_id = str(uuid.uuid4())
    with connect() as conn:
        filed = tq.now() if taken["held"] and taken["document_id"] not in tq.unfiled_attachment_ids(conn) else None
        conn.execute(
            "INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,sha256,created_at,split_from,filed_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (new_id, row["message_id"], taken["filename"], "application/pdf", taken["size"], taken["sha256"], tq.now(), row["id"], filed),
        )
    tq.link_attachment(row["query_id"], new_id, taken["document_id"], owner, owner, True, True)
    with connect() as conn:
        conn.execute("UPDATE query_attachments SET split_at=? WHERE id=?", (tq.now(), row["id"]))
    if owner:
        from . import access

        scope = access.scope_for_user(owner)
        technical_query_auto.refresh(row["query_id"], scope.readable_with_attachments, owner, scope.is_admin, scope.unrestricted)
    return True


def split_attachment(attachment_id: str) -> int:
    """Split one stored attachment when it holds many forms; how many queries were opened. Checked once (`bundle_checked_at`, set last, so
    a stop in the middle is taken up again)."""
    from . import stored_paths
    from . import technical_queries as tq

    with connect() as conn:
        row = conn.execute(
            "SELECT a.id, a.message_id, a.filename, a.document_id, d.stored_path, m.query_id, m.provider, m.mailbox_id, m.provider_message_id, m.from_address,"
            " m.subject, m.received_at, m.sent_at, m.raw_message_hash, m.raw_storage_ref, q.ref_key, q.owner_user_id"
            " FROM query_attachments a JOIN documents d ON d.id=a.document_id JOIN query_messages m ON m.id=a.message_id"
            " JOIN technical_queries q ON q.id=m.query_id WHERE a.id=? AND a.split_at IS NULL AND a.split_from IS NULL"
            " AND a.scan_status<>'static_check_flagged' AND m.is_inbound=1 AND m.provider<>'library'",
            (attachment_id,),
        ).fetchone()
    opened = 0
    if row is not None and str(row["filename"]).lower().endswith(".pdf"):
        row = dict(row)
        found = forms(_texts(str(stored_paths.local(row["stored_path"]))))
        if len(found) >= MIN_FORMS:
            missed = []
            for form in found:
                if form["reference"] == row["ref_key"]:
                    continue
                with connect() as conn:
                    held = conn.execute("SELECT 1 FROM technical_queries WHERE ref_key=?", (form["reference"],)).fetchone()
                if held:
                    continue
                if _open_query(row, form):
                    opened += 1
                else:
                    missed.append(form["number"])
            own = next((f for f in found if f["reference"] == row["ref_key"]), None)
            narrowed = bool(own) and _narrow(row, own)
            with connect() as conn:
                tq._event(conn, row["query_id"], "file_split", None, f"forms={len(found)};opened={opened};own form={'yes' if narrowed else 'no'}"
                          + (f";not opened: {', '.join(missed)}" if missed else ""))  # fmt: skip
        elif len(found) == 2:
            with connect() as conn:
                tq._event(conn, row["query_id"], "file_holds_two_forms", None, ", ".join(f["number"] for f in found))
    with connect() as conn:
        conn.execute("UPDATE query_attachments SET bundle_checked_at=? WHERE id=?", (tq.now(), attachment_id))
    return opened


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
