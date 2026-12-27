"""THE CORRESPONDENCE INBOX of the TQ and CFC page (owner, 23 Dec 2026): for every query when it came, its latest follow-up, the day it
stands under, its response deadline, its status and what to do next. The one home of these answers; the list and the query page both ask here.

TIMES. A stored time is UTC. "Today" and every day are Saudi days (UTC+3, no summer time). A query stands under the day of its LATEST
inbound e-mail, so a follow-up brings the same one row to the top again and never makes a second one.

THE DEADLINE is read from the contractor's own form by code, no AI: the date beside a label such as "Response required by". What is not plain
(day and month could be swapped, a date before the e-mail came, two dates, a scan, no year) is shown as `uncertain` for a person to confirm.
A form that gives none says so; no period is ever assumed from the contract. A person's date is `technical_queries.due_at`, as before.
Each stored file is read once, on a background line (`read_waiting`), and only its dates and its form number are kept (`query_form_deadlines`).
A date read from a file is told only to a person who may open that file."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import technical_query_hold, technical_query_records
from .chat_gantt import _MONTH, _MONTHS
from .db import connect

log = logging.getLogger(__name__)

SAUDI = timezone(timedelta(hours=3))
#: A new number reads every form again.
READER = 2
#: A form says its deadline on its first pages; what stands behind them is an enclosure.
PAGES_READ = 5
FAR_DAYS = 366
#: A form often reaches the reviewer after its own date: that date is late, not doubtful. Longer ago, the year may be wrong.
LATE_DAYS = 60

DRAFT, AWAITING, APPROVED, SENT, FAILED, CLOSED, IN_PROGRESS = "Draft", "Awaiting approval", "Approved", "Sent", "Failed", "Closed", "In progress"
#: A register or an e-mail records a reply the app never sent (`technical_query_records`): a person looks at it and closes the query.
ON_RECORD = "Reply on record"
#: Nothing is owed any more: never shown as due or overdue.
DONE = frozenset({SENT, CLOSED})

NOT_STATED = "Not stated in the form"
NOTES = {
    "day_or_month": "The day and the month could be the other way round.",
    "year": "The form gives no readable year.",
    "unreadable": "The form has a place for this date, but it could not be read.",
    "whose": "It is not certain that this date is the deadline.",
    "two_dates": "The form gives more than one date.",
    "before": "The date is before the e-mail came.",
    "late": "The date had passed when the e-mail came.",
    "far": "The date is more than a year away.",
    "scan": "The date was read from a scan.",
    "not_own": "The date is in an attached file that may not be the form itself.",
    "days": "The form gives a number of days, not a date.",
    "contract": "The form says \u201cas per Contract\u201d: find the date in the contract, then enter it here.",
}


def create_table(conn) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS query_form_deadlines (
        document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
        stamp TEXT NOT NULL, numbers_json TEXT NOT NULL, dates_json TEXT NOT NULL, has_text INTEGER NOT NULL DEFAULT 0, read_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS query_deadline_confirmed (
        query_id TEXT PRIMARY KEY REFERENCES technical_queries(id) ON DELETE CASCADE,
        confirmed_by TEXT REFERENCES users(id) ON DELETE SET NULL, confirmed_at TEXT NOT NULL
    );
    """)


# ------------------------------------------------------------------------------------------------------------------ times


def when(value: Any) -> datetime | None:
    """A stored time; None when it is not one (never guessed)."""
    try:
        at = datetime.fromisoformat(str(value or "").strip().replace("Z", "+00:00"))
        return (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def saudi_day(value: Any) -> date | None:
    """The Saudi day of a stored time; a bare date is that day itself."""
    text = str(value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    at = when(text)
    return at.astimezone(SAUDI).date() if at else None


def today() -> date:
    return datetime.now(SAUDI).date()


# ------------------------------------------------------------------------------------------------------------- the status


def delivery_status(query_row: dict[str, Any], latest_draft: dict[str, Any] | None, sends: list[dict[str, Any]] | None) -> str:
    """Where the reply stands, in one of the seven words above. `latest_draft`: the newest reply (None: no reply yet). A test copy never
    counts. A query opened again by a later e-mail is not "Sent" any more: its earlier reply went out, the new question is open."""
    status = str(query_row.get("status") or "")
    if status in ("resolved", "duplicate", "cancelled"):
        return CLOSED
    if status in ("sent", "awaiting_confirmation"):
        return SENT
    real = [s for s in sends or [] if not s.get("is_test")]
    opened_again = status in ("received", "triage", "drafting", "changes_requested")
    if not opened_again:
        this = [s for s in real if not latest_draft or not s.get("draft_id") or s["draft_id"] == latest_draft.get("id")]
        if any(s.get("state") == "sent" for s in this):
            return SENT
        if status == "failed" or (this and max(this, key=lambda s: str(s.get("created_at") or "")).get("state") in ("failed", "uncertain")):
            return FAILED
    if status in ("approved", "send_pending"):
        return APPROVED
    if not latest_draft:
        return IN_PROGRESS
    from .technical_query_approval import old_reply

    return AWAITING if status == "awaiting_review" and not old_reply(latest_draft) else DRAFT


#: The question was changed after the reply: no reply to finish or approve, a new one has to be written (audit of 28 Dec 2026).
QUESTION_CHANGED = "The question changed after the reply: write the reply again"
#: The same beside a reply a person wrote or corrected: the AI never writes over it (`technical_query_auto.keeps_its_reply`).
OWN_REPLY_CHANGED = "The question changed after the reply: edit the response"
NEW_REPLY_COMES = "Wait for the new reply"


def _changed(row: dict[str, Any], newest: dict[str, Any]) -> bool:
    """The newest reply answers an earlier wording. `row` is a line of the list, or the page's item, whose drafts were compared with the
    question before anything was hidden from this person."""
    from .technical_queries import earlier_wording
    from .technical_query_auto import working

    shown = (row.get("drafts") or [{}])[-1]
    return bool(shown["for_earlier_wording"] if "for_earlier_wording" in shown else earlier_wording(newest, working(row)[0]))


def _after_a_change(row: dict[str, Any], newest: dict[str, Any], under_way: bool) -> str:
    """The next step beside a reply to an earlier wording."""
    from .technical_query_app_draft import WAITING_NOTE

    if under_way or row.get("draft_note") == WAITING_NOTE:
        return NEW_REPLY_COMES
    return OWN_REPLY_CHANGED if row.get("status") == "awaiting_review" and not newest.get("model") else QUESTION_CHANGED


def next_action(query_row: dict[str, Any], status: str, deadline_state: str, question_changed: str | None = None) -> str:
    """The one thing to do next, in plain words."""
    stored = query_row.get("status")
    if status in DONE:
        return "Nothing to do"
    if status == FAILED:
        return "Open it and see why it stopped" if stored == "failed" else "Check why the email was not sent"
    if status == APPROVED:
        return "Wait: the email is being sent" if stored == "send_pending" else "Prepare the email and send it"
    if question_changed and stored in ("awaiting_review", "changes_requested", "drafting"):
        return question_changed
    if status == AWAITING:
        return "Read the reply and check it"
    if stored == "awaiting_review":
        return "Have this reply written again"
    if stored == "changes_requested":
        return "Correct the reply"
    if query_row.get("waiting_on_person"):
        return "Finish the reply" if status == DRAFT else "Write the reply"
    if deadline_state == "uncertain":  # nothing else waits for a person: the app is writing
        return "Confirm the deadline"
    return "Wait for the new reply" if status == DRAFT else "Wait for the draft"


#: An approved reply beside COMPANY's own text in the form (owner, 25 Dec 2026: eleven of seventeen "ready" replies had one, ten differed on cost or time).
COMPARE_FIRST = "Compare it with COMPANY's text in the form"

#: Approved, and its e-mail is held for another reason: the opened page says which.
ON_HOLD = "Open it and see why its e-mail waits"

#: What a person does with a reply that is recorded outside the app.
_RECORD_ACTION = {
    technical_query_records.REPLIED: "Look at the reply on record, then mark it as answered",
    technical_query_records.COMPANY_TEXT: "Say whether the reply in the form went out",
}

# ------------------------------------------------------------------------------------------------- the deadline on a form

_MON = _MONTH + r"\b\.?"  # the months as the app reads them everywhere (`chat_gantt`)
_DATE = re.compile(
    r"(?<!\d)(?<!\d:)(?:(?P<iso>(?P<iy>\d{4})[-/.](?P<im>\d{1,2})[-/.](?P<id>\d{1,2})(?!\d))"
    r"|(?P<num>(?P<a>\d{1,2})\s?[-/.]\s?(?P<b>\d{1,2})(?:\s?[-/.]\s?(?P<ny>\d{4}|\d{2})(?!\d))?(?!\d))"
    rf"|(?P<dm>\d{{1,2}})(?:st|nd|rd|th)?[\s\-./,]{{0,3}}(?:of\s)?(?P<mon>{_MON})[\s\-./,']{{0,3}}(?P<my>\d{{4}}|\d{{2}}(?!\d))?"
    rf"|(?<![A-Za-z])(?P<mon2>{_MON})\s{{0,2}}(?P<md>\d{{1,2}})(?:st|nd|rd|th)?(?!\d)(?:[\s,]{{1,3}}(?P<my2>\d{{4}}))?)",
    re.IGNORECASE,
)
_R = r"(?:response|reply|answer)"
_N = r"(?:required|requested|needed|expected|due|wanted)"
_END = r"(?:\s*(?:by|date|deadline))*"
#: Words that say by when an answer is wanted. A bare "Response date" is not one: on many forms it is the day COMPANY answered.
_STRONG = re.compile(
    rf"(?<![A-Za-z])(?:{_N}\s+(?:date\s+(?:of|for)\s+)?{_R}{_END}|{_R}\s+(?:date\s+)?(?:is\s+)?{_N}{_END}|{_R}\s+deadline"
    rf"|(?:deadline|(?:latest|due|required)\s+date)\s+(?:for|of)\s+(?:the\s+|a\s+)?{_R}|date\s+(?:a\s+)?{_R}\s+(?:is\s+)?{_N}{_END})(?![A-Za-z])",
    re.IGNORECASE,
)
#: Said of other things too: these count only at the start of a line or a box, with the date right beside them.
_WEAK = re.compile(
    rf"(?:^|[:;|(\n])\s*(?:(?:tq|cfc|iq|query)\s+)?(?:due\s+date|deadline|(?:please\s+|kindly\s+)?(?:respond|reply|answer|response)\s+by|required\s+by{_END}|needed\s+by{_END}"
    r"|date\s+required|required\s+date)(?![A-Za-z])",
    re.IGNORECASE,
)
_HINT = r"(?:\s{0,3}[(\[][^()\[\]\n]{0,40}[)\]])?"
_GAP = re.compile(
    rf"{_HINT}[\s:;.,\-\u2013\u2014_|*]{{0,40}}(?:(?:on|by|or|before|is|the|date|latest|no\s+later\s+than|not\s+later\s+than)\b[\s:]{{0,5}}){{0,4}}"
    r"(?:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?\b[.,\s]{0,3})?",
    re.IGNORECASE,
)
_DAYS = re.compile(rf"{_HINT}[\s:;.,\-\u2013\u2014_|]{{0,20}}(?:within\s+)?\d{{1,3}}\s*(?:\(\w+\)\s*)?(?:calendar|working|business)?\s*days?\b", re.IGNORECASE)
_CONTRACT = re.compile(rf"{_HINT}[\s:;.,\-\u2013\u2014_|]{{0,20}}(?:as?\s+)?per\s+(?:the\s+)?contract\b", re.IGNORECASE)
_NOT = re.compile(r"\b(?:no|not|without)\s+(?:any\s+|a\s+)?$", re.IGNORECASE)
#: Between two dates on one line, when the second is another reading of the same deadline and not another label's date.
_OR_DATE = re.compile(r"(?:[\W\d_]|\b(?:or|and|then|now|to|hrs?|hours|am|pm)\b){0,40}", re.IGNORECASE)
_CHANGED = re.compile(r"\b(?:revis|rev\b|exten|new\b|chang|postpon|supersed|replac|re-?sched|mov(?:ed|ing)|till?\b|until|instead|delay|defer|shift|amend|updat|adjust|now due|latest)", re.IGNORECASE)
_UNTIL = re.compile(r"\b(?:to|till?|until|as)\W*$", re.IGNORECASE)  # "revised to 30 Dec": the year is left out
_BLANK = re.compile(rf"{_HINT}[\s:;.,\-\u2013\u2014_|*]*$")
_ONLY_HINT = re.compile(r"[\s:_.\-]*[(\[]?\s*(?:d{1,2}|m{1,3}|y{2,4})[-/. ](?:d{1,2}|m{1,3}|y{2,4})[-/. ](?:d{1,2}|m{1,3}|y{2,4})\s*[)\]]?[\s:]*", re.IGNORECASE)


def _read(m: re.Match) -> dict[str, Any]:
    """{"dates": what it can mean, the likelier first, "why": why it is not certain}."""

    def made(y: str | None, mo: int, d: int) -> str | None:
        try:
            return date(int(y or 0) + (2000 if y and len(y) == 2 else 0), mo, d).isoformat()
        except ValueError:
            return None

    if m["num"]:
        a, b, y = int(m["a"]), int(m["b"]), m["ny"]
        if not y:
            return {"dates": [], "why": "year"}
        both = [x for x in dict.fromkeys((made(y, b, a), made(y, a, b))) if x and 2000 <= int(x[:4]) <= 2099]
        return {"dates": both, "why": "day_or_month" if len(both) > 1 else None if both else "unreadable"}
    if m["iso"]:
        y, mo, d = m["iy"], int(m["im"]), int(m["id"])
    else:
        y, mo, d = m["my"] or m["my2"], _MONTHS[(m["mon"] or m["mon2"])[:3].lower()], int(m["dm"] or m["md"])
    if not y:
        return {"dates": [], "why": "year"}
    one = made(y, mo, d)
    return {"dates": [one] if one and 2000 <= int(one[:4]) <= 2099 else [], "why": None if one and 2000 <= int(one[:4]) <= 2099 else "unreadable"}


def _beside(text: str, start: int) -> dict[str, Any] | None:
    """What stands right after a label: a date, a number of days, or None."""
    if _DAYS.match(text, start):
        return {"dates": [], "why": "days"}
    if _CONTRACT.match(text, start):
        return {"dates": [], "why": "contract"}
    m = _DATE.match(text, _GAP.match(text, start).end())
    if m is None:
        return None
    said = _read(m)
    for other in _DATE.finditer(text, m.end()):  # a changed date counts without its year too
        apart, more = text[m.end() : other.start()][:80], _read(other)
        changed = bool(_CHANGED.search(apart))
        if more["dates"] == said["dates"] or not (changed or (more["dates"] and _OR_DATE.fullmatch(apart))) or not (more["dates"] or (more["why"] == "year" and _UNTIL.search(apart))):
            continue
        return {"dates": sorted({*said["dates"], *more["dates"]}, reverse=True)[:1], "why": "two_dates"}
    return said


def _labels(text: str):
    """(where the label ends, it is a strong one)."""
    strong = [(m.start(), m.end()) for m in _STRONG.finditer(text) if not _NOT.search(text[max(0, m.start() - 20) : m.start()])]
    yield from ((end, True) for _start, end in strong)
    yield from ((m.end(), False) for m in _WEAK.finditer(text) if not any(s < m.end() and m.start() < e for s, e in strong))


def _only_dates(line: str) -> list[dict[str, Any]]:
    """The dates of a line that holds nothing else."""
    found = list(_DATE.finditer(line))
    return [_read(m) for m in found] if found and not re.search(r"[A-Za-z0-9]", _DATE.sub("", line)) else []


def dates_in_lines(text: str) -> list[dict[str, Any]]:
    """The deadlines a page of plain text gives. A label with nothing beside it is answered by the next line, when that is plainly its own."""
    lines = [ln.strip()[:400] for ln in str(text or "").splitlines() if ln.strip() and not _ONLY_HINT.fullmatch(ln.strip())]
    out = []
    for i, line in enumerate(lines):
        for end, strong in _labels(line):
            found = _beside(line, end)
            if found is None and strong and _BLANK.match(line, end):
                rows = []
                for later in lines[i + 1 : i + 7]:
                    if not (said := _only_dates(later)):
                        break
                    rows += said
                before = lines[i - 1] if i else ""
                shared = bool(re.search(r"\bdate\b|:\s*$", before, re.IGNORECASE)) and not _DATE.search(before)  # two labels, then their dates
                if len(rows) == 1 and not shared:
                    found = rows[0]
                elif rows:
                    found = {"dates": sorted((d for r in rows for d in r["dates"]), reverse=True)[:1], "why": "two_dates" if len(rows) > 1 else "whose"}
                elif any(_only_dates(later) for later in lines[i + 1 : i + 7]):
                    found = {"dates": [], "why": "unreadable"}
            if found:
                out.append(found)
    return out


def dates_in_table(rows: list[list[tuple[int, str]]]) -> list[dict[str, Any]]:
    """The same in a Word table: `rows` of (first column, words). The date stands in the label's own box, the next filled box, or below it."""
    out = []
    for r, row in enumerate(rows):
        for c, (column, text) in enumerate(row):
            for end, strong in _labels(text):
                found = _beside(text, end)
                if found is None and _BLANK.match(text, end):
                    right = next((t for _c, t in row[c + 1 :] if t.strip(" _-.:") and not _ONLY_HINT.fullmatch(t)), "")
                    found = _beside(right, 0) if right else None
                    if found is None and strong:
                        below = next((t for col, t in rows[r + 1] if col == column), "") if r + 1 < len(rows) else ""
                        found = _beside(below, 0) if below.strip() else None
                if found:
                    out.append(found)
    return out


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _words(node) -> str:
    """The words of a part of a Word file; a date box says the date it holds, whatever way round it is written."""
    out: list[str] = []

    def walk(e):
        if e.tag.endswith("}Fallback"):  # the same words a second time, for older programs
            return
        if e.tag == f"{_W}sdt":
            holds = e.find(f"{_W}sdtPr/{_W}date")
            full = (holds.get(f"{_W}fullDate") or "")[:10] if holds is not None and e.find(f"{_W}sdtPr/{_W}showingPlcHdr") is None else ""
            if full:
                out.append(f" {full} ")
                return
        if e.tag == f"{_W}t":
            out.append(e.text or "")
        elif e.tag in (f"{_W}tab", f"{_W}br"):
            out.append(" ")
        for child in e:
            walk(child)
        if e.tag == f"{_W}p":
            out.append("\n")

    walk(node)
    return "".join(out).strip()


def dates_in_word(data: bytes) -> list[dict[str, Any]]:
    from defusedxml.ElementTree import fromstring

    from . import technical_query_return as R

    out: list[dict[str, Any]] = []
    with R.open_word(data) as book:
        for part in sorted(n for n in book.namelist() if re.fullmatch(r"word/(?:header\d{0,3}|document)\.xml", n)):
            loose: list[str] = []

            def walk(e, loose=loose):
                if e.tag.endswith("}Fallback"):
                    return
                if e.tag == f"{_W}tbl":
                    rows = []
                    for tr in e.iter(f"{_W}tr"):
                        at, row = 0, []
                        for tc in tr.iter(f"{_W}tc"):
                            span = tc.find(f"{_W}tcPr/{_W}gridSpan")
                            row.append((at, _words(tc)[:2000]))
                            at += int(span.get(f"{_W}val") or 1) if span is not None else 1
                        rows.append(row)
                    out.extend(dates_in_table(rows))
                elif e.tag in (f"{_W}p", f"{_W}sdt") and e.find(f".//{_W}tbl") is None:
                    loose.append(_words(e))
                else:
                    for child in e:
                        walk(child)

            walk(fromstring(book.read(part)))
            out.extend(dates_in_lines("\n".join(loose)))
    return out


# ------------------------------------------------------------------------------------------------- reading the stored files

_ONE = threading.Lock()
_running = threading.Event()


def _stamps(conn, ids: list[str]) -> dict[str, str]:
    """{document: what its reading rests on}: another reader, a finished import or a scan read meanwhile reads the file again."""
    rows = conn.execute(
        "SELECT d.id, d.status, (SELECT COUNT(*) FROM page_ocr o WHERE o.document_id=d.id AND o.page_no<=?) AS scans FROM documents d"
        " WHERE d.id IN (SELECT value FROM json_each(?))",
        (PAGES_READ, json.dumps(ids)),
    )
    return {r["id"]: f"{READER}|{r['status']}|{r['scans']}" for r in rows}


def read_file(document_id: str) -> tuple[list[str], list[dict[str, Any]], bool]:
    """(the form numbers its first page prints, the deadlines it gives, it had words to read)."""
    from . import stored_paths, technical_query_bundle, technical_query_files
    from . import technical_queries as tq

    with connect() as conn:
        row = conn.execute("SELECT stored_path FROM documents WHERE id=?", (document_id,)).fetchone()
        held = [dict(p) for p in tq._source_pages(conn, document_id, 1, PAGES_READ)]
    path = str(stored_paths.local(row["stored_path"])) if row and row["stored_path"] else ""
    if path.lower().endswith(".docx"):
        pages = technical_query_files.word_pages(path)
        found = dates_in_word(Path(path).read_bytes())
    elif path.lower().endswith(".pdf"):
        pages, scanned = [tq._page_text(p) for p in held], [bool(p["needs_ocr"]) for p in held]
        if not any(p.strip() for p in pages):
            pages = technical_query_files.pages_of(document_id)[:PAGES_READ]
            scanned = [False] * len(pages)
        found = [{**f, "scan": scan} for text, scan in zip(pages, scanned, strict=True) for f in dates_in_lines(text)]
    else:
        return [], [], False
    return [key for key, _said in technical_query_bundle.own_numbers(pages[0] if pages else "")], found, any(p.strip() for p in pages)


def read_waiting(ids: list[str]) -> int:
    """Read the files not read yet; how many. One at a time, and never on the request that asked."""
    from . import technical_queries as tq

    done = 0
    with _ONE:
        for document_id in ids:
            with connect() as conn:
                stamp = _stamps(conn, [document_id]).get(document_id)
                kept = conn.execute("SELECT stamp FROM query_form_deadlines WHERE document_id=?", (document_id,)).fetchone()
            if stamp is None or (kept and kept["stamp"] == stamp):
                continue
            try:
                numbers, found, has_text = read_file(document_id)
            except Exception as exc:  # noqa: BLE001 - logged by its class: a damaged file gives no date, and says so
                log.warning("technical query inbox: a form's deadline was not read (%s)", type(exc).__name__)
                numbers, found, has_text = [], [], False
            with connect() as conn:
                conn.execute(
                    "INSERT INTO query_form_deadlines(document_id,stamp,numbers_json,dates_json,has_text,read_at) SELECT id,?,?,?,?,? FROM documents WHERE id=?"
                    " ON CONFLICT(document_id) DO UPDATE SET stamp=excluded.stamp,numbers_json=excluded.numbers_json,dates_json=excluded.dates_json,"
                    "has_text=excluded.has_text,read_at=excluded.read_at",
                    (stamp, json.dumps(numbers), json.dumps(found), int(has_text), tq.now(), document_id),
                )
            done += 1
            time.sleep(0.01)  # a reply being written goes first
    return done


def _read_later(ids: list[str]) -> None:
    if not ids or _running.is_set():
        return
    _running.set()

    def run():
        try:
            read_waiting(ids)
        except Exception as exc:  # noqa: BLE001 - the next opening of the list tries again
            log.warning("technical query inbox: reading stopped (%s)", type(exc).__name__)
        finally:
            _running.clear()

    threading.Thread(target=run, name="tq-inbox-deadlines", daemon=True).start()


# ------------------------------------------------------------------------------------------------------- the deadline of a query


def _own_files(own: str | None, everything: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """(the files the deadline is read from, they are surely the query's own form). `everything`: every attachment, those not read, without
    words or not for this person too: a paper beside the form is never taken for the form because the form itself could not be read."""
    from . import technical_query_files as F

    files = [f for f in everything if f["has_text"]]
    printed = [f for f in files if any(F.same_number(n, own) for n in f["numbers"])]
    if printed:
        return printed, True
    named = [everything[n] for n in F.own_forms(own, [(f["filename"], [""]) for f in everything])]
    if named:
        read = [f for f in named if f["has_text"]]
        return (read, True) if read else (files, False)
    # one form, as a Word file or a PDF or both under one name: there is nothing else it could be
    return files, len({Path(f["filename"]).stem.strip().casefold() for f in everything}) == 1


def from_form(own: str | None, files: list[dict[str, Any]]) -> dict[str, Any]:
    """{"date", "state": form / uncertain / none, "why"} of a query from its files' readings."""
    mine, sure = _own_files(own, files)
    said = [{**d, "at": f["at"]} for f in mine for d in f["dates"]]
    plain = {d["dates"][0] for d in said if d["why"] is None}
    # the PDF writes 03/04, the Word file's date box says which: no doubt is left
    open_ones = [d for d in said if d["why"] is not None and not (d["why"] == "day_or_month" and plain & set(d["dates"]))]
    if not said:
        return {"date": None, "state": "none", "why": None}
    dated = [d for d in said if d["dates"]]
    if not dated:
        return {"date": None, "state": "uncertain", "why": open_ones[0]["why"]}
    latest = max(dated, key=lambda d: (d["at"] or datetime.min.replace(tzinfo=UTC), d["why"] is None, d["dates"][0]))
    shown = latest["dates"][0]
    # the first e-mail that brought this date: a reminder that brings the form again does not make a late date doubtful
    brought = [d["at"] for d in dated if d["at"] and latest["dates"][0] in d["dates"]]
    came = min(brought).astimezone(SAUDI).date() if brought else None
    if latest["why"] == "day_or_month" and came:  # the reading that can be meant is shown, and still asked about
        shown = next((d for d in latest["dates"] if date.fromisoformat(d) >= came), shown)
    on = date.fromisoformat(shown)
    why = (
        "two_dates" if len(plain) > 1
        else open_ones[0]["why"] if open_ones
        else "not_own" if not sure
        else "before" if came and on < came - timedelta(days=LATE_DAYS)
        else "far" if came and on > came + timedelta(days=FAR_DAYS)
        else "scan" if all(d.get("scan") for d in dated)
        else None
    )  # fmt: skip
    late = why is None and came is not None and on < came
    return {"date": shown, "state": "uncertain" if why else "form", "why": "late" if late else why}


def _deadline(row: dict[str, Any], files: list[dict[str, Any]], confirmed_at: Any, *, waiting: bool, hidden: bool) -> dict[str, Any]:
    form = from_form(row.get("ref_key"), files)
    set_day = saudi_day(row.get("due_at")) if row.get("due_at") else None
    if set_day:
        later = [f for f in files if when(confirmed_at) and f["at"] and f["at"] > when(confirmed_at)]
        newer = from_form(row.get("ref_key"), later) if later else {"date": None}
        if newer["date"] and newer["date"] != set_day.isoformat():
            return {"date": newer["date"], "state": "uncertain", "note": f"A later form gives another date than the confirmed one ({set_day.isoformat()})."}
        return {"date": set_day.isoformat(), "state": "confirmed", "note": None}
    if waiting and form["why"] == "not_own":
        return {"date": None, "state": "reading", "note": "The form is being read"}
    if form["state"] != "none":
        return {"date": form["date"], "state": form["state"], "note": NOTES.get(form["why"] or "")}
    if waiting:
        return {"date": None, "state": "reading", "note": "The form is being read"}
    if hidden:
        return {"date": None, "state": "none", "note": "In a file you cannot open"}
    return {"date": None, "state": "none", "note": NOT_STATED if any(f["has_text"] for f in files) else "No form could be read"}


# --------------------------------------------------------------------------------------------------------- the inbox's answer


def describe(conn, rows: list[dict[str, Any]], readable: frozenset[str] | None = None, *, read: bool = True) -> dict[str, dict[str, Any]]:
    """{query id: its inbox line} for `rows` (query rows the caller may see). `readable`: the files the caller may open (None: all). A
    handful of reads whatever the number of rows; files not read yet are read afterwards, on the background line."""
    ids = json.dumps([r["id"] for r in rows])
    among = "(SELECT value FROM json_each(?))"
    mails, files, sends = defaultdict(list), defaultdict(list), defaultdict(list)
    for m in conn.execute(f"SELECT id, query_id, provider, received_at FROM query_messages WHERE is_inbound=1 AND query_id IN {among} ORDER BY rowid", (ids,)):
        mails[m["query_id"]].append(m)
    held = conn.execute(
        "SELECT m.query_id, m.received_at, a.filename, a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id"
        f" WHERE m.is_inbound=1 AND a.document_id IS NOT NULL AND a.split_at IS NULL AND a.inline_picture=0 AND a.scan_status<>'static_check_flagged' AND m.query_id IN {among}",
        (ids,),
    ).fetchall()
    documents = sorted({a["document_id"] for a in held})
    stamps = _stamps(conn, documents)
    readings = {r["document_id"]: r for r in conn.execute("SELECT * FROM query_form_deadlines WHERE document_id IN (SELECT value FROM json_each(?))", (json.dumps(documents),))}
    unread = {d for d in documents if d in stamps and (d not in readings or readings[d]["stamp"] != stamps[d])}
    waiting, hidden = set(), set()
    for a in held:
        if readable is not None and a["document_id"] not in readable:
            hidden.add(a["query_id"])
            files[a["query_id"]].append({"filename": a["filename"], "at": when(a["received_at"]), "numbers": [], "dates": [], "has_text": False})
            continue
        if a["document_id"] in unread and a["document_id"] not in readings:
            waiting.add(a["query_id"])
        if a["document_id"] in readings:
            r = readings[a["document_id"]]
            files[a["query_id"]].append(
                {"filename": a["filename"], "at": when(a["received_at"]), "numbers": json.loads(r["numbers_json"]), "dates": json.loads(r["dates_json"]), "has_text": bool(r["has_text"])}
            )
        else:
            files[a["query_id"]].append({"filename": a["filename"], "at": when(a["received_at"]), "numbers": [], "dates": [], "has_text": False})
    from .technical_query_approval import WORKING_NOTE
    from .technical_query_jobs import under_way

    drafts = {
        d["query_id"]: dict(d)
        for d in conn.execute(f"SELECT query_id, id, version, question, model, prompt_version, earlier_rulings_json, citations_json, CASE WHEN instr(answer, ?) THEN answer END AS answer FROM query_drafts WHERE query_id IN {among} ORDER BY version", (WORKING_NOTE, ids))  # the newest stays
    }
    for s in conn.execute(f"SELECT query_id, draft_id, state, is_test, created_at FROM query_sends WHERE query_id IN {among}", (ids,)):
        sends[s["query_id"]].append(dict(s))
    confirmed = dict(conn.execute(f"SELECT query_id, confirmed_at FROM query_deadline_confirmed WHERE query_id IN {among}", (ids,)).fetchall())
    if read:
        _read_later(sorted(unread))
    now = today()
    replaced = defaultdict(list)  # as the opened page works it out: a passage, or its paper, marked as replaced
    approved = json.dumps([r["id"] for r in rows if r["status"] == "approved"])
    for e in () if approved == "[]" else conn.execute(
        "SELECT e.id, e.query_id FROM query_evidence e LEFT JOIN document_classification c ON c.document_id=e.document_id "
        "WHERE e.query_id IN (SELECT value FROM json_each(?)) AND (e.supersession_state='superseded' OR c.superseded_by IS NOT NULL)", (approved,)):  # fmt: skip
        replaced[e["query_id"]].append({"id": e["id"], "supersession_state": "superseded"})
    looked = defaultdict(list)
    for e in conn.execute(f"SELECT query_id, event, detail FROM query_events WHERE event IN (?,?,?) AND query_id IN {among} ORDER BY id", (technical_query_records.LOOKED_EVENT, technical_query_hold.HELD_EVENT, technical_query_hold.SETTLED_EVENT, ids)):
        looked[e["query_id"]].append(dict(e))
    out, changed = {}, [r["id"] for r in rows if _changed(r, drafts.get(r["id"]) or {})]
    busy = under_way(conn, changed) if changed else set()
    for row in rows:
        key = row["id"]
        came = [m for m in mails[key] if m["provider"] != "library"] or mails[key]  # a paper of the library is not a mail, unless it is all there is
        times = sorted((at, str(m["received_at"])) for m in came if (at := when(m["received_at"])))
        first, last = (times[0], times[-1]) if times else (None, None)
        if first is None and (at := when(row.get("received_at"))):
            first = last = (at, str(row["received_at"]))
        status = delivery_status(row, drafts.get(key), sends[key])
        known = technical_query_records.of(row, saudi_day(last[1]) if last and any(m["provider"] != "library" for m in mails[key]) else None) if status not in DONE else None
        if known and known["state"] == technical_query_records.REPLIED:
            status = ON_RECORD
        # approved, but COMPANY's own text stands in the form and nobody has said yet which of the two goes out: not ready to send
        beside = {**row, "drafts": [drafts.get(key) or {}], "events": looked[key], "evidence": replaced[key]}
        recorded = status == APPROVED and technical_query_records.email_hold(beside) is not None
        compare = recorded and (technical_query_records.for_email(row) or {}).get("state") == technical_query_records.COMPANY_TEXT
        held = status == APPROVED and not compare and (recorded or technical_query_hold.why(beside) is not None)  # the same holds as the opened page's e-mail
        deadline = _deadline(row, files[key], confirmed.get(key), waiting=key in waiting, hidden=key in hidden)
        # only a date nobody doubts is counted, and only while an answer is owed
        counts = deadline["date"] and deadline["state"] in ("confirmed", "form") and status not in (*DONE, ON_RECORD)
        left = (date.fromisoformat(deadline["date"]) - now).days if counts else None
        out[key] = {
            "received_at": first[1] if first else None,
            "follow_up_at": last[1] if first and last[0] > first[0] else None,
            "latest_at": last[1] if last else None,
            "day": last[0].astimezone(SAUDI).date().isoformat() if last else None,
            "status": status,
            "deadline": deadline["date"],
            "deadline_state": deadline["state"],
            "deadline_note": deadline["note"],
            "days_left": left,
            "next_action": COMPARE_FIRST if compare else ON_HOLD if held else _RECORD_ACTION[known["state"]] if known and status != AWAITING else next_action(row, status, deadline["state"], _after_a_change(row, drafts.get(key) or {}, key in busy) if key in changed else None),
            "on_record": known,
            "compare_first": compare,
            "on_hold": held,
            "test": technical_query_records.is_test(row),
        }
    return out


def set_deadline(query_id: str, day: str | None, user_id: str | None, is_admin: bool, unrestricted: bool) -> bool:
    """A person confirms or corrects the deadline; None takes it back (the form's own date shows again). False: not there, or not theirs."""
    from . import technical_queries as tq

    if day is not None:
        try:
            day = date.fromisoformat(day).isoformat()
        except ValueError as exc:
            raise ValueError("The deadline must be a date.") from exc
        if not 2000 <= int(day[:4]) <= 2099:
            raise ValueError("The year of the deadline must be between 2000 and 2099.")
    where, args = tq._visible_where(user_id, is_admin, unrestricted)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status FROM technical_queries" + (where + " AND " if where else " WHERE ") + "id=?", [*args, query_id]).fetchone()
        if row is None:
            conn.execute("ROLLBACK")
            return False
        if row["status"] in ("duplicate", "cancelled"):
            conn.execute("ROLLBACK")
            raise ValueError("This query is closed. Its deadline cannot be changed.")
        conn.execute("UPDATE technical_queries SET due_at=?, updated_at=? WHERE id=?", (day, tq.now(), query_id))
        conn.execute("DELETE FROM query_deadline_confirmed WHERE query_id=?", (query_id,))
        if day:
            conn.execute("INSERT INTO query_deadline_confirmed(query_id,confirmed_by,confirmed_at) VALUES (?,?,?)", (query_id, user_id, datetime.now(UTC).isoformat()))
        tq._event(conn, query_id, "deadline_confirmed" if day else "deadline_cleared", user_id)
        conn.execute("COMMIT")
    return True
