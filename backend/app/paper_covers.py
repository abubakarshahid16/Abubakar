"""WHAT A PAPER COVERS, WHAT IT REFERS TO AND WHAT REFERS TO IT (owner, 24 Dec 2026: "the library keeps growing; more files must make the
answers better, never worse").

A question needs a few papers out of thousands. This module gives whoever chooses them (an engine, a person) short facts to choose by:

  scope     the paper's own sentence on what it covers, word for word from its Scope or Purpose clause, with its page
  contents  its clauses with their first words and pages (`contents`): a contract paper is best told by these
  refers_to / referred_by   the held papers it names, and those that name it, each with the page where the name stands

THREE RULES. (1) It only HELPS to choose: a paper with no scope line or no link is given as such (`scope` None), never left out, and a
search over the whole library stays possible. (2) Every line carries its page, and `guessed` is True when code took the line without a
Scope or Purpose heading, could not find the clause on a page, or read it from the recognised words of a scan. (3) `about` answers within the caller's readable ids only: a paper the
caller may not open is not named, counted or hinted at (CLAUDE.md rule 5).

Read by code from stored page text, once per document and version (`read`, in idle time `backfill_one`); no model, no request, no cost.
Nothing here says which edition governs, and no document, role or number is written.
"""

from __future__ import annotations

import logging
import re
import time
from contextlib import contextmanager
from datetime import UTC, datetime

from . import standard_ids
from .config import settings
from .document_register import number_key

log = logging.getLogger(__name__)

VERSION = "covers-5"
#: A page with fewer characters than this in its own text layer is a scan: its recognised words (`page_ocr`) are read instead.
SCAN_CHARS = 40
#: Pages looked at for the scope clause, and how much of it is kept.
SCOPE_PAGES, SCOPE_CHARS = 15, 320
READY = ("ready", "ready_partial")
#: A document whose reading failed waits this long, so the ones behind it are read.
SET_ASIDE_SECONDS = 3600
_SET_ASIDE: dict[str, float] = {}

TABLES = """
CREATE TABLE IF NOT EXISTS paper_covers (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    stamp TEXT NOT NULL, scope TEXT, page INTEGER, guessed INTEGER NOT NULL DEFAULT 0, read_at TEXT NOT NULL,
    blank INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS paper_refers (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    number_key TEXT NOT NULL, printed TEXT NOT NULL, page INTEGER NOT NULL, times INTEGER NOT NULL, scanned INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (document_id, number_key));
CREATE INDEX IF NOT EXISTS idx_paper_refers_key ON paper_refers(number_key);
"""

_HEADING = re.compile(
    r"^(?:\d{1,2}(?:\.\d{1,2}){0,2}\.?\s+)?(?P<h>PURPOSE(?:\s+AND\s+SCOPE|\s*/\s*SCOPE)?|SCOPE(?:\s+AND\s+PURPOSE|\s+OF\s+(?:THIS\s+)?"
    r"(?:DOCUMENT|STANDARD|SPECIFICATION|PROCEDURE|REPORT))?|OBJECTIVES?|INTRODUCTION)\s*:?$", re.I)
#: "Scope: This procedure ..." on one line.
_INLINE = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2}){0,2}\.?\s+)?(?:PURPOSE|SCOPE)\s*(?::|[-\u2013])\s*(?P<rest>\S.{30,})$", re.I)
#: A sentence that says what the paper is for.
_SAYS = re.compile(
    r"\b(?:this|these|the)\b.{0,160}?\b(?:cover|defin|describ|establish|specif|provid|prescrib|outlin|address|present|detail|govern|appl(?:y|ies)|"
    r"purpose|scope|intended|objective)", re.I | re.S)
_LEADER = re.compile(r"\.{4,}|(?:\. ){4,}")
_CLAUSE_NO = re.compile(r"^\d{1,2}(?:\.\d{1,2}){0,3}\.?\s*")
#: A project document number in running text: four parts or more. A shorter code is as often a tag or a line number.
_PROJECT = re.compile(r"(?<![\w./-])[A-Z0-9]{2,8}(?:-[A-Z0-9]{1,8}){3,6}(?![\w-]|/\d)")
#: A company number of one word and one number ("ABCD-12"); read only for the words the library itself holds (`families`).
_SHORT = re.compile(r"^([A-Z]{3,6})-\d{1,4}$")
#: A summary-of-changes table names the Scope clause too, beside what was done to it: an edit note, not the scope.
_CHANGES = re.compile(r"\b(?:summary of (?:the )?(?:changes|revisions)|(?:change|revision) (?:summary|history))\b", re.I)
_EDIT_NOTE = re.compile(r"^(?:scope\s+)?(?:(?:minor|major|editorial|technical|new)\s+)?(?:modif|addition|added|add\b|revis|delet|editorial|chang|clarif|updat|amend|replac|new\b)", re.I)


def enabled() -> bool:
    return bool(settings.paper_covers_enabled)


def ensure(conn) -> None:
    """The two tables, made once. Never ends a transaction the caller has open."""
    from .paper_governs import TABLE

    if not _made(conn):
        for table in ("paper_refers", "paper_covers", "paper_governs"):  # none, or of an older shape: made again, every line in them is read again
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        for statement in (*TABLES.split(";"), TABLE):  # one by one: `executescript` would commit what the caller has open
            if statement.strip():
                conn.execute(statement)


def _made(conn) -> bool:
    columns = {r[1] for table in ("paper_covers", "paper_refers", "paper_governs") for r in conn.execute(f"PRAGMA table_info({table})")}
    return {"blank", "scanned", "clauses_json"} <= columns


def _lines(text: str | None) -> list[str]:
    return [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]


def _cut(body: str) -> str:
    """The first sentences of `body` up to `SCOPE_CHARS`, whole words, the cut marked."""
    body = _CLAUSE_NO.sub("", body).strip()
    if len(body) <= SCOPE_CHARS:
        return body
    ends = [m.end() for m in re.finditer(r"[.;](?=\s+[A-Z0-9])", body[:SCOPE_CHARS])]
    if ends and ends[-1] >= 80:
        return re.sub(r"(?<=[.;]) \d{1,2}\.$", "", body[: ends[-1]].strip())  # the number of the next heading is no part of it
    return body[:SCOPE_CHARS].rsplit(" ", 1)[0] + " ..."


def scope_of(pages: list[tuple[int, str]]) -> tuple[str, int, bool] | None:
    """(the paper's own words on what it covers, page, guessed) from its Scope or Purpose clause; else, `guessed`, from its Introduction.
    A contents line is no clause. None when the paper has neither: nothing is made up."""
    later: tuple[str, int, bool] | None = None
    for page, text in pages[:SCOPE_PAGES]:
        lines = _lines(text)
        if sum(bool(_LEADER.search(ln)) for ln in lines) >= 4:
            continue
        for i, line in enumerate(lines):
            inline = _INLINE.match(line)
            heading = _HEADING.match(line)
            if not inline and not heading:
                continue
            after = lines[i + 1 : i + 9]
            body = " ".join([inline["rest"], *after] if inline else after)
            if len(body) < 40 or not _SAYS.search(body[:400]):
                continue
            if _EDIT_NOTE.match(_CLAUSE_NO.sub("", body)) or _CHANGES.search(text or ""):
                later = later or (_cut(body), page, True)
                continue
            words = heading["h"].upper() if heading else "SCOPE"
            if words.startswith(("INTRODUCTION", "OBJECTIVE")):
                later = later or (_cut(body), page, True)
                continue
            return _cut(body), page, False
    return later


def _pages(conn, document_id: str) -> tuple[list[tuple[int, str]], frozenset[int]]:
    """([(page, its words)], the scanned pages): a page without a text layer gives its recognised words, which nobody checked."""
    rows = conn.execute("SELECT p.page_no, p.text, o.text AS seen FROM pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id"
                        " AND o.page_no = p.page_no AND o.error IS NULL WHERE p.document_id = ? ORDER BY p.page_no", (document_id,)).fetchall()  # fmt: skip
    scans = {int(r["page_no"]) for r in rows if len((r["text"] or "").strip()) < SCAN_CHARS and (r["seen"] or "").strip()}
    return [(int(r["page_no"]), (r["seen"] if int(r["page_no"]) in scans else r["text"]) or "") for r in rows], frozenset(scans)


def scope_line(lines: list[str]) -> int | None:
    """The line of a page whose heading opens the scope clause `scope_of` took."""
    for i, line in enumerate(lines):
        inline, heading = _INLINE.match(line), _HEADING.match(line)
        body = " ".join([inline["rest"], *lines[i + 1 : i + 9]] if inline else lines[i + 1 : i + 9])
        if (inline or heading) and len(body) >= 40 and _SAYS.search(body[:400]):
            return i
    return None


def families(conn, allowed=None) -> frozenset[str]:
    """The words of the short company numbers the library holds ("ABCD" of ABCD-12): recorded, or the start of the file's name. With
    `allowed`, of those papers only: what a reader is told never depends on a paper they may not open."""
    from . import document_register_shown as shown

    rows = conn.execute("SELECT c.document_number, d.filename, d.id FROM document_classification c JOIN documents d ON d.id = c.document_id"
                        " WHERE c.document_role = 'COMPANY_STANDARD'")  # fmt: skip
    numbers = {str(r[0] or shown.name_number(r[1]) or "").upper().strip() for r in rows if allowed is None or r[2] in allowed}
    return frozenset(m[1] for n in numbers if (m := _SHORT.match(n)))


def refers_of(pages: list[tuple[int, str]], own: str, short: frozenset[str] = frozenset()) -> dict[str, tuple[str, int, int]]:
    """{number key: (as printed, first page, on how many pages)} of the standards and project documents the pages name, less `own`.
    `short`: the words of the short company numbers to read (`families`)."""
    brief = re.compile(rf"(?<![\w-])(?:{'|'.join(sorted(short))}) ?- ?\d{{1,4}}(?![\w-]|\.\d|/\d)") if short else None
    found: dict[str, tuple[str, int, int]] = {}
    for page, text in pages:
        text = text or ""
        names = {m[0] for m in standard_ids.find_citations(text)}
        names |= {m for m in _PROJECT.findall(text) if re.search(r"[A-Z]{2}", m) and re.search(r"\d{3}", m)}
        names |= set(brief.findall(text)) if brief else set()
        for key, name in sorted({number_key(n): n for n in names}.items()):
            if len(key) < 5 or key == own:
                continue
            had = found.get(key)
            found[key] = (had[0], had[1], had[2] + 1) if had else (" ".join(name.split()), page, 1)
    return found


#: The recognised pages of a document and when the last was recognised: words recognised later, or again, are read then.
_SEEN = "(SELECT COUNT(*) || ' ' || COALESCE(MAX(o.recognised_at), '') FROM page_ocr o WHERE o.document_id = d.id AND o.error IS NULL)"


def _stamp(row) -> str:
    """The version a document's lines are read from: this module's, the file's, and its recognised pages. Stored with the short families
    known then behind it (`read`): a new family means read again, and until then the lines there are still true."""
    return f"{VERSION}|{row['sha256']}|{row['indexed_at']}|{row['seen']}"


def read(conn, document_id: str) -> bool:
    """Read one document and store its lines. False when it is not ready."""
    ensure(conn)
    row = conn.execute(f"SELECT d.sha256, d.indexed_at, d.filename, {_SEEN} AS seen FROM documents d WHERE d.id = ? AND d.status IN ({','.join('?' * len(READY))})",
                       (document_id, *READY)).fetchone()  # fmt: skip
    if row is None:
        return False
    from . import document_register_shown as shown

    pages, scans = _pages(conn, document_id)
    got = scope_of(pages)
    short = families(conn)
    refers = refers_of(pages, number_key(shown.name_number(row["filename"])), short)
    from . import paper_governs

    with _own_changes(conn):
        paper_governs.store(conn, document_id, pages, scans, got, short)
        conn.execute("DELETE FROM paper_refers WHERE document_id = ?", (document_id,))
        conn.executemany("INSERT INTO paper_refers VALUES (?, ?, ?, ?, ?, ?)", [(document_id, k, *v, int(v[1] in scans)) for k, v in refers.items()])
        conn.execute("INSERT OR REPLACE INTO paper_covers VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (document_id, f"{_stamp(row)}|{','.join(sorted(short))}", got and got[0], got and got[1], int(bool(got and (got[2] or got[1] in scans))), datetime.now(UTC).isoformat(timespec="seconds"),
                      sum(not text.strip() for _, text in pages)))  # fmt: skip
    return True


@contextmanager
def _own_changes(conn):
    """These changes together or not at all; inside a caller's transaction they wait for the caller's own commit."""
    if not conn.in_transaction:
        with conn:
            yield
        return
    conn.execute("SAVEPOINT paper_covers")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK TO paper_covers")
        raise
    finally:
        conn.execute("RELEASE paper_covers")


def pending(conn, limit: int = 1) -> list[str]:
    """Ready documents not read yet in their present version."""
    ensure(conn)
    return [r[0] for r in conn.execute(
        f"""SELECT d.id FROM documents d LEFT JOIN paper_covers p ON p.document_id = d.id
            WHERE d.status IN ({','.join('?' * len(READY))}) AND (p.stamp IS NULL OR p.stamp <> ? || '|' || d.sha256 || '|' || COALESCE(d.indexed_at, 'None') || '|' || {_SEEN} || '|' || ?)
            ORDER BY d.uploaded_at DESC, d.id LIMIT ?""", (*READY, VERSION, ",".join(sorted(families(conn))), limit))]  # fmt: skip


def backfill_one(conn=None) -> bool:
    """ONE step of the idle-time reading; False when nothing is left or the switch is off."""
    if not enabled():
        return False
    from .db import connect

    conn = conn or connect()
    waiting = next((d for d in pending(conn, limit=len(_SET_ASIDE) + 1) if _SET_ASIDE.get(d, 0) <= time.monotonic()), None)
    if waiting is None:
        return False
    try:
        return read(conn, waiting)
    except Exception:  # noqa: BLE001 - one paper that cannot be read never holds up the others; it is tried again later
        _SET_ASIDE[waiting] = time.monotonic() + SET_ASIDE_SECONDS
        log.warning("what a paper covers: a document was set aside for an hour", exc_info=True)
        return True


def contents(document_id: str, *, allowed) -> list[dict]:
    """The clause list of a paper the caller may read (else empty): `_contents`. Empty with the switch off."""
    if document_id not in allowed or not enabled():
        return []
    from .db import connect

    return _contents(connect(), document_id)


def _contents(conn, document_id: str) -> list[dict]:
    """[{"clause", "title", "page", "guessed"}] of a paper in reading order: the main headings of its own contents page, and the clause
    numbers the app stored with its text, each with its heading or its first words.

    PROVEN (`guessed` False) is a line whose words stand on the page given, and which the paper's own contents page confirms: a main
    heading found as a heading, or a clause under a main heading of the list, on the pages of that heading. Everything else is guessed: a
    paper with no contents page, a row of a table that only looks like a clause, words not found on the page, the recognised words of a scan. A number out of step with
    the clauses before it (a dimension, a drawing note) is left out."""
    listed, scans = _pages(conn, document_id)
    pages = dict(listed)
    top = main_headings(listed)
    unsure = _contents_at(listed) in scans  # a list nobody checked confirms nothing
    spans = _spans(top, max(pages, default=0))
    folded: dict[int, str] = {}

    def stands_on(words: str, page: int) -> bool:
        if page not in folded:
            folded[page] = _folded(pages.get(page, ""))
        return bool(words) and words in folded[page]

    out: list[dict] = []
    last: tuple[int, ...] = ()
    seen: set[tuple[tuple[int, ...], int]] = set()
    for r in conn.execute("SELECT section, page_start, page_end, text FROM chunks WHERE document_id = ? AND section <> '' ORDER BY ordinal", (document_id,)):
        m = re.match(r"^(\d{1,2}(?:\.\d{1,3}){0,3})\.?(?:\s+(.*))?$", " ".join((r["section"] or "").split()))
        if not m:
            continue
        at = tuple(int(x) for x in m[1].split("."))
        if at == last or not _next(last, at):
            continue
        title = m[2] or ""
        if not title:
            first = " ".join((r["text"] or "").split())
            title = first.split(m[1], 1)[-1].lstrip(". ") if m[1] in first[:200] else first
        if len(re.findall(r"[A-Za-z]", title)) < 4:
            continue
        # the number and its first words together: on the page stored, or at the foot of the page before it, or later in the piece
        words = _folded(m[1] + title[:60].rsplit(" ", 1)[0] if len(title) > 60 else m[1] + title)
        start, end = int(r["page_start"]), int(r["page_end"] or r["page_start"])
        page = next((p for p in (start, start - 1, *range(start + 1, end + 1)) if stands_on(words, p)), None)
        if (at, page or start) in seen:
            continue
        seen.add((at, page or start))
        span = spans.get(at[0])
        proven = page is not None and span is not None and span[0] <= page <= span[1]
        out.append({"clause": m[1], "title": title if len(title) <= 90 else title[:90].rsplit(" ", 1)[0] + " ...", "page": page or start, "guessed": not proven})
        last = at
    if top:
        known = {h["clause"] for h in top}
        out = [r for r in out if "." in r["clause"] or r["clause"] not in known]
        for h in top:  # each main heading before its own first clause on that page or later
            if not h["guessed"]:
                n = int(h["clause"])
                at = next((i for i, r in enumerate(out) if (r["page"], int(r["clause"].split(".")[0])) >= (h["page"], n)), len(out))
                out.insert(at, h)
        for i in reversed(range(len(top))):  # one whose place was not found stands before the next main heading
            if top[i]["guessed"]:
                out.insert(out.index(top[i + 1]) if i + 1 < len(top) else len(out), top[i])
    return [{**r, "guessed": r["guessed"] or unsure or r["page"] in scans} for r in out]


def _spans(top: list[dict], last_page: int) -> dict[int, tuple[int, int]]:
    """{main heading number: (its page, the page where the next one found starts)} of the headings whose place was found."""
    found = [h for h in top if not h["guessed"]]
    return {int(h["clause"]): (h["page"], found[i + 1]["page"] if i + 1 < len(found) else last_page) for i, h in enumerate(found)}


_CONTENTS_PAGE = re.compile(r"^(?:TABLE OF )?CONTENTS?$", re.I)
_TOP = re.compile(r"^(?P<n>\d{1,2})(?:\.0|\.)?(?:\s+(?P<t>[A-Z\u201c\"].{2,110}))?$")


def _folded(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def _top_list(lines: list[str]) -> list[tuple[int, str]]:
    """The main headings a page lists, 1, 2, 3 in step, each on its number's line or on the next one; a dotted leader is cut off."""
    out: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        m = _TOP.match(re.sub(r"\s*(?:\.{3,}|(?:\. ){3,}).*$", "", line))
        if not m or int(m["n"]) != len(out) + 1:
            continue
        title = m["t"] or (lines[i + 1] if i + 1 < len(lines) else "")
        title = re.sub(r"\s*(?:\.{3,}|(?:\. ){3,}).*$", "", title).strip()
        if len(re.findall(r"[A-Za-z]", title)) >= 4 and len(title) <= 110:
            out.append((len(out) + 1, title))
    return out


def _contents_at(pages: list[tuple[int, str]]) -> int | None:
    """The page of the contents list `main_headings` reads."""
    for page, text in pages[:8]:
        lines = _lines(text)
        start = next((i for i, ln in enumerate(lines) if _CONTENTS_PAGE.match(ln)), None)
        if start is not None and len(_top_list(lines[start + 1 :])) >= 3:
            return page
    return None


def main_headings(pages: list[tuple[int, str]]) -> list[dict]:
    """The paper's main headings from its own contents page, each with the page where it stands as a heading later on; `guessed`, with the
    contents page itself, where it was not found again. None from a paper that prints no contents page."""
    for at, (page, text) in enumerate(pages[:8]):
        lines = _lines(text)
        start = next((i for i, ln in enumerate(lines) if _CONTENTS_PAGE.match(ln)), None)
        if start is None:
            continue
        top = _top_list(lines[start + 1 :])
        if len(top) < 3:
            continue
        end = {(n, _folded(t)): None for n, t in top}
        after = lines[start + 1 :]
        begun = len(after)  # what follows the list on its own page belongs to the text, not to the list
        for i, ln in enumerate(after):
            if _folded(top[-1][1]) in _folded(ln):
                begun = i + 1
                break
        rest = [(page, after[begun:])] + [(p, _lines(t)) for p, t in pages[at + 1 :]]
        floor = page  # headings stand in the order of the list: a name met before the last heading found is only a mention
        for n, title in top:
            want = _folded(title)
            for p, ls in rest:
                if p >= floor and any(_folded(ln) in (want, f"{n}{want}", f"{n}0{want}") for ln in ls):
                    end[n, want] = floor = p
                    break
        return [{"clause": str(n), "title": t, "page": end[n, _folded(t)] or page, "guessed": end[n, _folded(t)] is None} for n, t in top]
    return []


def _next(last: tuple[int, ...], at: tuple[int, ...]) -> bool:
    """May clause `at` follow clause `last`: its first child, a later one at a level already open (up to five may have no heading
    stored), or the start of a new part."""
    if not last or at in ((1,), (1, 0), (1, 1)):
        return at[0] <= 5
    n = next((i for i, (a, b) in enumerate(zip(last, at, strict=False)) if a != b), min(len(last), len(at)))
    if n == len(at):  # back to a parent already passed
        return False
    step = at[n] - (last[n] if n < len(last) else 0)
    return 0 < step <= 5 and all(x <= 5 for x in at[n + 1 :])


def about(document_ids, *, allowed, links: int = 40) -> dict[str, dict]:
    """{document id: {"scope", "page", "guessed", "read", "refers_to", "referred_by", "refers_to_count", "referred_by_count"}} for the
    asked papers the caller may read. Each link is {"document_id", "number", "page", "pages", "guessed"} (`guessed`: read from a scan) to a held paper among `allowed`, the one
    named on most pages first, at most `links` (the counts say how many there are). Another copy of the paper's own number is no link; a
    number held twice gives both papers (which edition governs is not said here).

    NOT KNOWN is never said as none: `read` False (not read yet in its present version, or the switch is off) has None for its scope and
    `refers_to_count`; a paper with pages nobody could read has None where nothing was found; and where no paper was found to name it,
    `referred_by_count` is 0 only when its number is one a text is read for and every readable paper has been read, else None."""
    from .db import connect

    conn = connect()
    allowed = frozenset(allowed)
    asked = [d for d in document_ids if d in allowed]
    on = enabled() and _made(conn)
    current = _current(conn, allowed) if on else {}
    by_key, key_of, readable = _numbers(conn, allowed) if on else ({}, {}, frozenset())
    all_read = on and _all_read(conn, allowed, current)
    known = families(conn, allowed) if on else frozenset()
    out: dict[str, dict] = {}
    for doc in asked:
        row, key = current.get(doc), key_of.get(doc)
        to = [
            {"document_id": d, "number": r["printed"], "page": r["page"], "pages": r["times"], "guessed": bool(r["scanned"])}
            for r in conn.execute("SELECT * FROM paper_refers WHERE document_id = ? ORDER BY times DESC, page, number_key", (doc,))
            for d in by_key.get(r["number_key"], ()) if d != doc and r["number_key"] != key and _told(r["printed"], known)
        ] if row else []  # fmt: skip
        by = [
            {"document_id": r["document_id"], "number": r["printed"], "page": r["page"], "pages": r["times"], "guessed": bool(r["scanned"])}
            for r in conn.execute("SELECT * FROM paper_refers WHERE number_key = ? ORDER BY times DESC, document_id", (key,))
            if r["document_id"] in current and key_of.get(r["document_id"]) != key and _told(r["printed"], known)
        ] if key else []  # fmt: skip
        out[doc] = {"scope": row and row["scope"], "page": row and row["page"], "guessed": bool(row and row["guessed"]), "read": row is not None,
                    "refers_to": to[:links], "referred_by": by[:links], "refers_to_count": len(to) if row and (to or not row["blank"]) else None,
                    "referred_by_count": len(by) if by or (doc in readable and all_read) else None}  # fmt: skip
    return out


def _current(conn, allowed) -> dict:
    """{paper: its stored row} of the readable papers whose lines were read from the present version of the file."""
    rows = conn.execute(f"SELECT p.document_id, p.stamp, p.scope, p.page, p.guessed, p.blank, d.sha256, d.indexed_at, d.status, {_SEEN} AS seen FROM paper_covers p"
                        " JOIN documents d ON d.id = p.document_id")  # fmt: skip
    return {r["document_id"]: r for r in rows if r["document_id"] in allowed and r["status"] in READY and r["stamp"].rpartition("|")[0] == _stamp(r)}


def _all_read(conn, allowed, current: dict) -> bool:
    """Has every readable paper been read, with every short family among the readable papers known then?"""
    ready = {r[0] for r in conn.execute(f"SELECT id FROM documents WHERE status IN ({','.join('?' * len(READY))})", READY)} & allowed
    known = families(conn, allowed)
    return ready <= current.keys() and all(known <= set(r["stamp"].rpartition("|")[2].split(",")) for d, r in current.items())


def _told(printed: str, known: frozenset[str]) -> bool:
    """May a reader be told of this number? Not of a short one read only because of a family among papers they may not open."""
    m = _SHORT.match(re.sub(r"\s+", "", printed.upper()))
    return m is None or m[1] in known or bool(standard_ids.find_citations(printed))


def _numbers(conn, allowed) -> tuple[dict[str, list[str]], dict[str, str], frozenset[str]]:
    """({number key: papers}, {paper: number key}, the papers whose number a text would be read with) of the readable library papers: the
    recorded number, else the one the file's name starts with."""
    from . import document_register_shown as shown

    short = families(conn, allowed)
    by_key: dict[str, list[str]] = {}
    key_of: dict[str, str] = {}
    readable: set[str] = set()
    for r in conn.execute("SELECT d.id, d.filename, c.document_number AS n, c.document_role AS role FROM documents d"
                          " LEFT JOIN document_classification c ON c.document_id = d.id"):  # fmt: skip
        if r["id"] not in allowed:
            continue
        number, sure = r["n"] or shown.name_number(r["filename"]), True
        if not number and r["role"] == "COMPANY_STANDARD":  # a public standard's file: "ABC-B99.9.pdf"
            first = standard_ids.find_citations(re.sub(r"\.[A-Za-z0-9]{2,5}$", "", r["filename"] or "").upper())
            number, sure = first[0][0] if first and first[0][1] == 0 else None, False  # its part or year may be written otherwise
        key = number_key(number)
        if len(key) >= 5 and re.search(r"\d", key):
            by_key.setdefault(key, []).append(r["id"])
            key_of[r["id"]] = key
            if sure and key in refers_of([(1, f"See {str(number).upper()} for it.")], "", short):
                readable.add(r["id"])
    return by_key, key_of, frozenset(readable)
