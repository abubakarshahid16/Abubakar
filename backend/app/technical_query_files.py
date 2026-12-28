"""ONE E-MAIL BRINGING SEVERAL QUERY FORMS AS SEPARATE FILES gives one query per form (owner, 23 Dec 2026: an e-mail with six forms, each
as a Word file and a PDF, became ONE query under the package's number, and one long reply answered all six without saying which).
`technical_query_bundle` does the same for one PDF that holds many forms.

WHOSE FORM A FILE IS (`number_of`), by code: the number the form prints in its own header, else the number its file name starts with.

WHEN THE E-MAIL'S SUBJECT DECIDES AND WHEN THE FORMS DO (`plan`):
  * the subject names one number of the forms' own project ("<project>-<contractor>-<company>-CFC-155"): the e-mail is about that one.
    Forms with other numbers are split off only when the e-mail holds `MIN_FORMS` or more, all of one kind; with fewer they may be papers the
    query refers to, and nothing is changed;
  * the subject names no number, a range ("CFC-1 to 7") or a number of another series (a package or transmittal number): the forms decide,
    whatever their kinds. A number with project, contractor and company in it is never taken for a package number, unless it says so
    itself ("...-PKG-3-CFC-8": the third package, whose files begin with form 8).

WHAT IS MADE: for each number a query of its own (or the query already there, while no person has worked on it), with every file of that
number together (Word and PDF of one form are one form). A readable file that prints no number goes with every form of the e-mail. The
files are not copied: the same stored documents, with the same readers. A question in the e-mail's own text goes with every form too.
A file that was not read (a list, an old .doc) is named on every new query; one that looks like a form keeps the e-mail's query open.
The e-mail's query keeps its own form when it has one. When none is left it is closed, with a sentence that names the new queries; its
e-mail, its files and any reply written for it stay there. Nothing is deleted and nothing is sent.

A form COMPANY HAS ALREADY ANSWERED (`given_answer`) gets the app's own reply too (owner, 24 Dec 2026) when COMPANY's words can be told apart for certain: the page shows COMPANY's own words beside it.

Each stored e-mail is looked at once (`query_messages.files_checked_at`, set last, so a stop half way is taken up again). The way back:
TECHNICAL_QUERY_BUNDLE_SPLIT_ENABLED=false."""

from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .db import connect

log = logging.getLogger(__name__)

MIN_FORMS = 3
#: The start of the sentence an e-mail's query is closed with once every form it brought has its own query.
SPLIT_WORDS = "This e-mail brought several forms. Each has its own query now: "
MOVED_WORDS = "The form this e-mail brought has its own query now: "
#: The note on a query whose form COMPANY has answered already (`technical_query_app_draft`).
ANSWERED_NOTE = "COMPANY has already answered this form"
_WORD_PARTS = re.compile(r"word/(?:header\d{0,3}|document)\.xml")
_PARA = re.compile(r"<w:p[ >].*?</w:p>", re.DOTALL)
_MAIL_CHARS = 6000
#: The words of a covering note that only sends the reader to its files ("Please find attached two CFCs for your review and response.").
_SENDS_TO_FILES = frozenset(
    "please kindly find see refer review reply respond response responses find dear sir sirs madam all team hi hello regards best kind thanks thank you your our we us "
    "are is be to on for the and of at in with as a an by this these attached attachment attachments enclosed herewith forwarded two three four five six seven eight nine "
    "ten tq tqs cfc cfcs iq iqs query queries clarification clarifications conflict finding technical form forms file files document documents email mail earliest soonest "
    "soon possible prompt convenience submitted sent company contractor".split()
)
#: A part of a number, right before its kind (TQ, CFC), that says it numbers a package of papers; further to the left it is a project's code.
_PACKAGE = re.compile(r"(?:^|-)(?:PKG|PACKAGE|PACK)[-_.]?\d{0,4}-(?=[A-Z]{1,5}-?\d{1,6}$)", re.IGNORECASE)
_SHEETS = (".xlsx", ".xlsm", ".xls", ".csv")
_TEXT = re.compile(r"<w:t(?:\s[^>]{0,80})?>([^<]*)</w:t>|<w:(tab|br)\b")


@dataclass
class File:
    id: str
    filename: str
    document_id: str
    number: str | None  # as printed
    reference: str | None  # the number's key
    title: str = ""
    several: bool = False  # prints more than one form's number


@dataclass
class Plan:
    forms: dict[str, list[File]] = field(default_factory=dict)  # the forms that get their own query, by key
    own: str | None = None  # the key the e-mail's query keeps
    shared: list[File] = field(default_factory=list)  # files with no number: they go with every form
    why: str | None = None  # why nothing is changed, for the history


def word_pages(path: str) -> list[str]:
    """[the words of a Word file, one line per paragraph]: its page headers first, as a reader sees them."""
    import html

    from . import technical_query_return as R

    lines: list[str] = []
    with R.open_word(Path(path).read_bytes()) as book:
        parts = sorted((n for n in book.namelist() if _WORD_PARTS.fullmatch(n)), key=lambda n: ("document" in n, n))
        for part in parts:
            xml = book.read(part).decode("utf-8", "replace")
            for para in _PARA.findall(xml):
                said = "".join(" " if m.group(2) else html.unescape(m.group(1)) for m in _TEXT.finditer(para)).strip()
                if said:
                    lines.append(said)
    return ["\n".join(lines)]


def pages_of(document_id: str) -> list[str]:
    """The text of a stored Word or PDF file, page by page (a scan: the app's own reading of it, once there is one); [] when it is not
    there or cannot be read."""
    from . import stored_paths, technical_query_bundle
    from . import technical_queries as tq
    from .technical_query_return import FormError

    with connect() as conn:
        row = conn.execute("SELECT stored_path FROM documents WHERE id=?", (document_id,)).fetchone()
    if row is None or not row[0]:
        return []
    path = str(stored_paths.local(row[0]))
    try:
        if path.lower().endswith(".docx"):
            return word_pages(path)
        try:
            pages = technical_query_bundle._texts(path)
        except FormError:  # it draws too much to be read here: what the app read when the file came in
            pages = []
        if any(p.strip() for p in pages):
            with connect() as conn:  # a scan with only a stamp of its own text: the app's reading of the page, as every other step reads it
                read = {r["page_no"]: r["ocr_text"] for r in tq._source_pages(conn, document_id, 1, len(pages)) if r["needs_ocr"] and (r["ocr_text"] or "").strip()}
            return [read.get(n, p) for n, p in enumerate(pages, start=1)]
        with connect() as conn:
            return [tq._page_text(p) for p in tq._source_pages(conn, document_id, 1, tq.ATTACHMENT_PAGES_READ)]
    except Exception as exc:  # noqa: BLE001 - logged by its class; the file name still gives a number
        log.warning("technical query: a form's number was not read (%s)", type(exc).__name__)
        return []


def _named(filename: str) -> tuple[str, str] | None:
    """(key, number) of the prefixed number a file's name STARTS with."""
    from . import technical_query_subject as S

    found = S.REF.match(Path(str(filename or "")).name.strip())
    parsed = S.parse(found.group(0)) if found else None
    return (parsed["reference"], found.group(0)) if parsed and parsed["prefixed"] else None


def number_of(filename: str, pages: list[str]) -> tuple[str | None, str | None, bool]:
    """(key, number as printed, the file prints several forms' numbers). A form with other papers behind it is the form of its first page
    when its file name says the same."""
    from . import technical_query_bundle as B

    printed = [B.own_numbers(p) for p in pages]
    keys = dict(n for page in printed for n in page)
    named = _named(filename)
    if len(keys) == 1:
        return (*next(iter(keys.items())), False)
    if keys:
        first = dict(printed[0])
        if named and list(first) == [named[0]]:
            return named[0], first[named[0]], False
        return None, None, True
    return (*named, False) if named else (None, None, False)


def same_number(form: str | None, own: str | None) -> bool:
    """The form's number is the query's own. One letter left out or written twice in one code of the prefix ("ABCD" and "ABBCD") is the same
    number when its type, its running number and every other code agree (live, 23 Dec 2026: an e-mail wrote its own form's number that way)."""
    if not form or not own or form == own:
        return bool(form) and form == own
    a, b = form.split("-"), own.split("-")
    apart = [(x, y) for x, y in zip(a, b, strict=False) if x != y]
    if len(a) != len(b) or len(a) < 5 or a[-2:] != b[-2:] or len(apart) != 1:
        return False
    x, y = sorted(apart[0], key=len)
    return x.isalpha() and y.isalpha() and len(x) >= 3 and len(y) == len(x) + 1 and any(y[:i] + y[i + 1 :] == x for i in range(len(y)))


def number_note(item: dict[str, Any]) -> str | None:
    """The contractor's own form writes the query's number another way than the e-mail (`same_number`): the two are one query, and which writing is right is a
    person's to say before the reply leaves, for the reply file keeps the form's number and the e-mail keeps its own (live, 24 Dec 2026)."""
    from . import technical_query_bundle as B

    own = item.get("ref_key")
    written = [n for m in item.get("messages") or [] if m.get("is_inbound", 1) for a in m.get("attachments") or [] if (n := _named(str(a.get("filename") or "")))]
    written += [n for part in item.get("attachment_context") or [] if isinstance(part, dict) for n in B.own_numbers(str(part.get("text") or ""))]
    other = next((said for key, said in written if key != own and same_number(key, own)), None)
    if other is None:
        return None
    return (f"The contractor's form writes the number {other}, the e-mail {item.get('ref_display') or own}. The reply file keeps the form's number, the reply e-mail "
            "keeps the e-mail's. Check which one is right before the reply leaves.")  # fmt: skip


#: What may follow the number in the name of the form itself; any other word ("Attachment", "drawing list") names an enclosure of it.
_STILL_THE_FORM = frozenset("form rev revision signed scan scanned copy final word pdf part page pages draft".split())


def named_bare(name: str) -> bool:
    """The file's name is a query's number and nothing that names an enclosure of it."""
    from . import technical_query_subject as S

    stem = Path(name).stem.strip()
    found = S.REF.match(stem)
    rest = re.findall(r"[^\W\d_]{3,}", stem[found.end() :]) if found else ["other"]
    return all(word.casefold() in _STILL_THE_FORM for word in rest)


def own_forms(own: str | None, files: list[tuple[str, list[str]]]) -> list[int]:
    """The places in `files` [(file name, its pages' text)] of the query's own form: the files whose first page prints the query's number, then those whose name
    is that number (a scan prints none). An enclosure named "<number> Attachment_1" is no form, unless nothing better is there; [] when no file has the number."""
    from . import technical_query_bundle as B

    if not own:
        return []
    printed = [n for n, (_name, pages) in enumerate(files) if any(same_number(key, own) for key, _said in B.own_numbers(pages[0] if pages else ""))]
    named = [n for n, (name, _pages) in enumerate(files) if n not in printed and (found := _named(name)) and same_number(found[0], own)]
    return [*printed, *(n for n in named if named_bare(files[n][0]))] or named


def _files(rows) -> list[File]:
    from . import technical_query_bundle as B

    out = []
    for a in rows:
        pages = pages_of(a["document_id"])
        reference, number, several = number_of(a["filename"], pages)
        out.append(File(a["id"], a["filename"], a["document_id"], number, reference, next((t for p in pages if (t := B.title(p))), ""), several))
    return out


def plan(subject: str, files: list[File]) -> Plan:
    """What to do with an e-mail's files (see the module text). `Plan.forms` is empty when nothing is to be changed."""
    from . import technical_query_subject as S

    groups: dict[str, list[File]] = {}
    for f in files:
        if f.reference:
            groups.setdefault(f.reference, []).append(f)
    out = Plan(shared=[f for f in files if not f.reference and not f.several])
    if not groups:
        return out
    if any(f.several for f in files):
        out.why = "one file prints several forms' numbers"
        return out
    said = None if S.is_range(subject) else S.parse(subject)
    if said and said["prefixed"] and not whole_number(said["reference"]) and S.series(said["reference"]) not in {S.series(k) for k in groups}:
        said = None  # a package or transmittal number: it names none of the forms
    if not said:
        out.forms = groups
        return out
    own = [k for k in groups if k == said["reference"] or (not said["prefixed"] and k.endswith(f"-{said['type']}-{said['number']}"))]
    if len(groups) == 1:
        out.forms = groups if own and not said["prefixed"] else {}  # a bare "TQ-5" gets its full number from its form
    elif not own:
        out.why = "the subject names another number: these forms may be papers it refers to"
    elif len(groups) < MIN_FORMS or len({k.rsplit("-", 1)[0] for k in groups}) > 1:
        out.why = "few forms or forms of different kinds: some may be papers the query refers to"
    elif said["prefixed"]:
        out.own = own[0]
        out.forms = {k: v for k, v in groups.items() if k != own[0]}
    else:
        out.forms = groups
    return out


def whole_number(reference: str | None) -> bool:
    """The number carries project, contractor and company: a real query's identity, never a package or transmittal number."""
    from . import technical_query_subject as S

    return bool(reference) and not _PACKAGE.search(str(reference)) and S.parts_code(S.series(str(reference))) is not None


def _asked(body: str) -> str:
    """The e-mail's own text for each form's query; "" when it holds nothing but words that send the reader to its files. Code never decides
    which of its sentences is a request: any other word, and the whole text goes along, so no request is lost."""
    said = str(body or "").strip()  # as it came: a clean-up made for the page or the question finder may take a list of requests out
    if all(w in _SENDS_TO_FILES or (w.isdigit() and len(w) == 1) for w in re.findall(r"[^\W_]+", said.lower())):
        return ""
    return f"\n\nThe e-mail itself said: {said[:_MAIL_CHARS]}" + (" ... (cut here: the rest stands in the e-mail's own query)" if len(said) > _MAIL_CHARS else "")


def _open(row, files: list[File], shared: list[File], unread: list[str]) -> str | None:
    """The form's own query, with its files; None when a person's work on a query already there keeps the form out of it."""
    from . import technical_queries as tq
    from . import technical_query_bundle as B
    from .gmail_worker import auto_prepare

    first = files[0]
    title = next((f.title for f in files if f.title), "")
    names = " and ".join(f.filename for f in files)
    also = f" It also brought {', '.join(f.filename for f in shared)}, which names no form and is kept with every form." if shared else ""
    also += _unread_words(unread)
    with connect() as conn:
        given = {
            a["id"]: a
            for a in conn.execute("SELECT id, filename, media_type, size_bytes, sha256, scan_status, scan_detail, document_id FROM query_attachments WHERE message_id=?", (row["id"],))
        }
    mine = [given[f.id] for f in [*files, *shared]]
    message_id = f"{row['provider_message_id']}#{first.reference}"
    try:
        item, _again = tq.import_message(
            {
                "provider": row["provider"], "mailbox_id": row["mailbox_id"], "provider_message_id": message_id,
                "from_address": row["from_address"], "to_addresses": [], "cc_addresses": [], "received_at": row["received_at"], "sent_at": row["sent_at"],
                "subject": f"{first.number}: {title}".rstrip(": "),
                "body": f"This query is the form in {names}, which came with the e-mail “{row['subject']}”.{also}{_asked(row['body'])}",
                "attachments": [{k: a[k] for k in ("filename", "media_type", "size_bytes", "sha256")} for a in mine],
            },
            row["owner_user_id"], True, True, join_if=B._UNTOUCHED)  # fmt: skip
    except tq.NotJoined:
        return None
    message = next(m for m in item["messages"] if m["provider_message_id"] == message_id)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for a in mine:
            conn.execute(  # the very same stored file: one row of this query for each, filled once
                "UPDATE query_attachments SET document_id=?, scan_status=?, scan_detail=?, split_from=? WHERE id=("
                "SELECT id FROM query_attachments WHERE message_id=? AND filename=? AND sha256 IS ? AND document_id IS NULL AND split_from IS NULL LIMIT 1)",
                (a["document_id"], a["scan_status"], a["scan_detail"], a["id"], message["id"], a["filename"], a["sha256"]),
            )
        tq._event(conn, item["id"], "attachment_linked", None, f"files={len(mine)};from the e-mail's query={row['query_id']}")
        conn.execute("COMMIT")
    if len(item["messages"]) > 1:
        B._write_again({"query_id": item["id"], "owner_user_id": item["owner_user_id"]})
    else:
        auto_prepare(item["id"], row["owner_user_id"])
    return item["id"]


def _unread_words(unread: list[str]) -> str:
    return f" The e-mail also brought {', '.join(unread)}, which was not read." if unread else ""


def _leave(row, moved: list[File], numbers: list[str], closes: bool, unread: list[str]) -> bool:
    """The e-mail's query no longer reads the files that have their own query; closed when it has no form left. False when a person took it
    up meanwhile: then it stays exactly as it is."""
    from . import technical_queries as tq
    from . import technical_query_bundle as B

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        free = conn.execute(B._UNTOUCHED, (row["query_id"],)).fetchone() is not None
        if free:
            conn.executemany("UPDATE query_attachments SET split_at=? WHERE id=? AND split_at IS NULL", [(tq.now(), f.id) for f in moved])
            if closes:
                words = (SPLIT_WORDS if len(numbers) > 1 else MOVED_WORDS) + ", ".join(numbers) + "." + _unread_words(unread)
                conn.execute(
                    "UPDATE technical_queries SET status='resolved', resolved_at=?, resolution_reason=?, updated_at=? WHERE id=?",
                    (tq.now(), words, tq.now(), row["query_id"]),
                )
        conn.execute("COMMIT")
    return free


def split_message(message_id: str) -> int:
    """Look at one stored e-mail's files once; how many forms got their own query."""
    from . import technical_queries as tq
    from . import technical_query_bundle as B

    with B._ONE_SPLIT:
        with connect() as conn:
            row = conn.execute(
                "SELECT m.*, q.owner_user_id, q.ref_key FROM query_messages m JOIN technical_queries q ON q.id=m.query_id"
                " WHERE m.id=? AND m.files_checked_at IS NULL AND m.is_inbound=1 AND m.provider NOT IN ('library','manual')",
                (message_id,),
            ).fetchone()
            rows = conn.execute(
                "SELECT a.id, a.filename, a.document_id FROM query_attachments a WHERE a.message_id=? AND a.document_id IS NOT NULL AND a.split_at IS NULL"
                " AND a.split_from IS NULL AND a.scan_status<>'static_check_flagged' AND (lower(a.filename) LIKE '%.pdf' OR lower(a.filename) LIKE '%.docx')"
                " ORDER BY a.created_at, a.rowid",
                (message_id,),
            ).fetchall()
            others = [dict(a) for a in conn.execute(  # what the e-mail brought besides: a signature's picture is nothing
                "SELECT id, filename, document_id, scan_status, split_at FROM query_attachments WHERE message_id=? AND split_from IS NULL AND inline_picture=0"
                " AND NOT EXISTS (SELECT 1 FROM query_attachments z WHERE z.from_zip=query_attachments.id)", (message_id,)  # an opened zip is its files
            ) if a["id"] not in {r["id"] for r in rows}]  # fmt: skip
            free = row is not None and conn.execute(B._UNTOUCHED, (row["query_id"],)).fetchone() is not None
            alone = row is not None and conn.execute(  # an earlier or later e-mail in the query: it is about more than these files
                "SELECT COUNT(*) FROM query_messages WHERE query_id=? AND is_inbound=1", (row["query_id"],)
            ).fetchone()[0] == 1
        if row is None or any(_awaited(a) for a in others):  # a file still to come: looked at again when the e-mail is complete
            return 0
        if any(a["split_at"] for a in others) and not closed(row["query_id"]):  # stopped after its files were moved, before it was prepared
            B._write_again(dict(row))
        unread = [a["filename"] for a in others if not a["split_at"]]
        opened, said = _split(dict(row), _files(rows), free, alone, unread) if rows else (0, None)
        with connect() as conn:
            if said:
                tq._event(conn, row["query_id"], "email_split" if opened else "email_not_split", None, said)
            conn.execute("UPDATE query_messages SET files_checked_at=? WHERE id=?", (tq.now(), message_id))
    return opened


def _awaited(a: dict) -> bool:
    """A Word or PDF file of the e-mail that is not stored yet and was not refused by the safety check."""
    return not a["document_id"] and not a["split_at"] and a["scan_status"] == "pending" and str(a["filename"]).lower().endswith((".pdf", ".docx", ".zip"))


def _split(row: dict, files: list[File], free: bool, alone: bool, unread: list[str]) -> tuple[int, str | None]:
    from . import technical_query_bundle as B
    from . import technical_query_subject as S

    todo = plan(row["subject"], files)
    if row["ref_key"] in todo.forms:  # the query has this number already (a follow-up without a number in its subject)
        todo.own = row["ref_key"]
        todo.forms = {k: v for k, v in todo.forms.items() if k != todo.own}
    elif todo.forms and todo.own != row["ref_key"] and whole_number(row["ref_key"]) and not (alone and S.is_range(row["subject"])):  # a follow-up in a real query's thread
        return 0, "the e-mail belongs to another number: its forms may be papers it refers to"
    if not todo.forms:
        return 0, todo.why and f"forms={len({f.reference for f in files if f.reference})};{todo.why}"
    if not free:
        return 0, "a person has worked on this query: it stays as it is"
    opened, moved, numbers, kept = 0, [], [], []
    for key, group in todo.forms.items():
        if _open(row, group, todo.shared, unread) is None:
            kept.append(group[0].number)
            continue
        opened += 1
        moved += group
        numbers.append(group[0].number)
    # it may be a form nobody has read; a list in a sheet is none, whatever number its name carries (live copy, 23 Dec 2026)
    formlike = [n for n in unread if str(n).lower().endswith((".doc", ".pdf", ".docx", ".zip")) or (_named(n) and not str(n).lower().endswith(_SHEETS))]
    closes = alone and not todo.own and not kept and not formlike
    said = f"forms={len(todo.forms) + bool(todo.own)};opened={opened}" + (f";kept here, a person works on their query: {', '.join(kept)}" if kept else "")
    said += f";kept open, not read: {', '.join(formlike)}" if formlike else ""
    if not opened:
        return 0, said
    if not _leave(row, [*moved, *(todo.shared if closes else [])], numbers, closes, unread):
        return opened, said + ";a person took this query up meanwhile: it keeps all its files"
    if not closes:
        from .technical_query_word_import import KEPT

        with connect() as conn:  # a reply written for all the forms can no longer be approved
            conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'" + KEPT, (row["query_id"],))
        B._write_again(row)
    return opened, said


def _split_where(where: str, args: tuple, stopping=lambda: False) -> int:
    from . import technical_query_bundle as B

    if not B.enabled():
        return 0
    with connect() as conn:
        ids = [r[0] for r in conn.execute(f"SELECT m.id FROM query_messages m WHERE m.files_checked_at IS NULL AND {where} ORDER BY m.received_at", args)]
    opened = 0
    for message_id in ids:
        if stopping():
            break
        try:
            opened += split_message(message_id)
        except Exception as exc:  # noqa: BLE001 - logged by its class; the query stands as it is and the next start tries again
            log.warning("technical query: an e-mail was not checked for several forms (%s)", type(exc).__name__)
    return opened


def split_query(query_id: str) -> int:
    """The e-mails of one query just imported."""
    return _split_where("m.query_id=?", (query_id,))


def split_stored(stopping=lambda: False) -> int:
    """Every stored e-mail not looked at yet (once each)."""
    return _split_where("1=1", (), stopping)


def check_stored(stopping=lambda: False) -> int:
    """The static safety check on every query paper that is held but was never checked; how many were. A paper the library opened a query for came
    past the upload's own check, so its row said "pending" for ever and the reply could not be put in the contractor's form (audit of 23 Dec 2026:
    54 queries). Only the check's own answer is written: a paper that is not clean stays closed there, as every other one."""
    import json

    from .technical_queries import _static_check_for

    done = 0
    with connect() as conn:
        papers = [str(r[0]) for r in conn.execute("SELECT DISTINCT document_id FROM query_attachments WHERE scan_status='pending' AND document_id IS NOT NULL")]
    for document_id in papers:
        if stopping():
            break
        with connect() as conn:
            found = _static_check_for(conn, document_id)
        with connect() as conn:
            done += conn.execute("UPDATE query_attachments SET scan_status=?, scan_detail=? WHERE document_id=? AND scan_status='pending'",
                                 (found["status"], json.dumps(found["findings"]), document_id)).rowcount  # fmt: skip
    return done


def closed(query_id: str | None) -> bool:
    """The e-mail's query was closed here: every form it brought has its own query."""
    with connect() as conn:
        row = conn.execute("SELECT status, resolution_reason FROM technical_queries WHERE id=?", (query_id,)).fetchone()
    return row is not None and row[0] == "resolved" and str(row[1] or "").startswith((SPLIT_WORDS, MOVED_WORDS))


def _reads(query_id: str) -> tuple[Any, list[Any]]:
    with connect() as conn:
        query = conn.execute("SELECT ref_key FROM technical_queries WHERE id=?", (query_id,)).fetchone()
        rows = conn.execute(
            "SELECT DISTINCT a.filename, a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id"
            " WHERE m.query_id=? AND m.is_inbound=1 AND a.document_id IS NOT NULL AND a.split_at IS NULL AND a.scan_status<>'static_check_flagged'",
            (query_id,),
        ).fetchall()
    return query, rows


def own_reply_of(document_id: str, filename: str, pages: list[str]) -> tuple[str, list[str]] | None:
    """(COMPANY's words in the reply boxes of this form, its pages without them), or None when no box is written. A Word form also says which of its boxes are empty, and
    a form with every box empty is not answered (23 Dec 2026: one form of twenty had its evaluation written and its resolution empty). Any other file shows no empty places: there the text itself has
    to read like a reply (`correspondence.reply_state`, the one judge of that), and the boxes only say which words are COMPANY's (24 Dec 2026: every rule that
    judged a printed form by what stands in its boxes took some form's own print, or the contractor's text, for an answer)."""
    from . import correspondence, tq_form_boxes
    from . import technical_query_return as R

    said, rest, _ended = correspondence.own_reply(pages)
    judged = correspondence.reply_state(pages)[0] in ("approved", "reply_unsigned")
    if not str(filename).lower().endswith(".docx"):
        said = said or correspondence.printed_apart(correspondence.reply_text(pages))
        return (said, rest) if judged and said else None
    if not said or not judged:
        return None
    try:
        with R.open_word(R._stored_bytes(document_id) or b"") as book:
            found = R.locate_word(book.read("word/document.xml").decode("utf-8", "replace"))
    except (R.FormError, KeyError, zipfile.BadZipFile):
        return None
    titles = found.labels[tq_form_boxes.EVALUATION] + found.labels[tq_form_boxes.RESOLUTION]
    if len(found.places) >= max(titles, 1):
        return None
    return said, rest


def given_answer(query_id: str) -> str | None:
    """The words COMPANY has written already in this query's own form (its number must be the query's), or None."""
    query, rows = _reads(query_id)
    if query is None or not query[0]:
        return None
    others = other_forms({"ref_key": query[0]}, [{"attachment_id": r["document_id"], **dict(r)} for r in rows])
    for row in rows:
        filename, document_id = row["filename"], row["document_id"]
        if str(filename).lower().rsplit(".", 1)[-1] not in ("pdf", "docx") or document_id in others:
            continue
        pages = pages_of(document_id)
        if number_of(filename, pages)[0] is not None and (own := own_reply_of(document_id, filename, pages)):
            return own[0]
    return None


def with_answer(item: dict[str, Any]) -> dict[str, Any]:
    """The query as ONE viewer is shown it: the words COMPANY has written in the form already (`company_text`), beside the app's own reply once there is one, only
    when that viewer may read the query's files (`attachment_text_hidden`; rule 5: the words are never stored with the query)."""
    noted = item.get("draft_note") == ANSWERED_NOTE
    if item.get("attachment_text_hidden") or not item.get("id"):
        return item
    said = given_answer(item["id"])
    if not said:
        return item
    item = {**item, "company_text": said}
    if not noted:
        return item
    note = f"{ANSWERED_NOTE}. Its words are shown with the query."
    ready = item.get("ready")
    ready = {**ready, "draft_note": note} if isinstance(ready, dict) and ready.get("draft_note") else ready
    return {**item, "draft_note": note, "ready": ready}


def other_forms(query: dict[str, Any], offered: list[dict[str, Any]]) -> dict[str, str]:
    """{attachment id: the number of the form in it} for each file that is NOT the query's own form: a reply is never written into another
    query's form. A number with a slip of the pen counts as the query's own only when no file carries the number itself."""
    own = query.get("ref_key")
    if not own:
        return {}
    found = {c["attachment_id"]: number_of(c["filename"], pages_of(c["document_id"])) for c in offered}
    exact = any(reference == own for reference, _number, _several in found.values())
    return {a: str(number) for a, (reference, number, _several) in found.items()
            if reference and reference != own and (exact or not same_number(reference, own))}  # fmt: skip


def several_forms(query: dict[str, Any], filename: str, document_id: str) -> bool:
    """The file prints several forms' numbers and does not open with the query's own: it is not this query's own form."""
    from . import technical_query_bundle as B

    pages = pages_of(document_id)
    return number_of(filename, pages)[2] and [k for k, _printed in B.own_numbers(pages[0])] != [query.get("ref_key")]
