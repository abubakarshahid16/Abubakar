"""WHAT A PAPER COVERS, WHAT IT REFERS TO AND WHAT REFERS TO IT (owner, 24 Dec 2026: "the library keeps growing; more files must make the
answers better, never worse").

A question needs a few papers out of thousands. This module gives whoever chooses them (an engine, a person) short facts to choose by:

  scope     the paper's own sentence on what it covers, word for word from its Scope or Purpose clause, with its page
  contents  its clauses with their first words and pages (`contents`): a contract paper is best told by these
  refers_to / referred_by   the held papers it names, and those that name it, each with the page where the name stands

THREE RULES. (1) It only HELPS to choose: a paper with no scope line or no link is given as such (`scope` None), never left out, and a
search over the whole library stays possible. (2) Every line carries its page, and `guessed` is True when code took the line without a
Scope or Purpose heading or could not find the clause on a page. (3) `about` answers within the caller's readable ids only: a paper the
caller may not open is not named, counted or hinted at (CLAUDE.md rule 5).

Read by code from stored page text, once per document and version (`read`, in idle time `backfill_one`); no model, no request, no cost.
Nothing here says which edition governs, and no document, role or number is written.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime

from . import standard_ids
from .config import settings
from .document_register import number_key

log = logging.getLogger(__name__)

VERSION = "covers-1"
#: Pages looked at for the scope clause, and how much of it is kept.
SCOPE_PAGES, SCOPE_CHARS = 15, 320
READY = ("ready", "ready_partial")
#: A document whose reading failed waits this long, so the ones behind it are read.
SET_ASIDE_SECONDS = 3600
_SET_ASIDE: dict[str, float] = {}

TABLES = """
CREATE TABLE IF NOT EXISTS paper_covers (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    stamp TEXT NOT NULL, scope TEXT, page INTEGER, guessed INTEGER NOT NULL DEFAULT 0, read_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS paper_refers (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    number_key TEXT NOT NULL, printed TEXT NOT NULL, page INTEGER NOT NULL, times INTEGER NOT NULL,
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
_PROJECT = re.compile(r"(?<![\w./-])[A-Z0-9]{2,8}(?:-[A-Z0-9]{1,8}){3,6}(?![\w-])")


def enabled() -> bool:
    return bool(settings.paper_covers_enabled)


def ensure(conn) -> None:
    """The two tables, made once; looked for first, so a caller's open transaction is not ended by `executescript`."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'idx_paper_refers_key'").fetchone() is None:
        conn.executescript(TABLES)


def _lines(text: str | None) -> list[str]:
    return [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]


def _cut(body: str) -> str:
    """The first sentences of `body` up to `SCOPE_CHARS`, whole words, the cut marked."""
    body = _CLAUSE_NO.sub("", body).strip()
    if len(body) <= SCOPE_CHARS:
        return body
    ends = [m.end() for m in re.finditer(r"[.;](?=\s+[A-Z0-9])", body[:SCOPE_CHARS])]
    if ends and ends[-1] >= 80:
        return body[: ends[-1]].strip()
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
            words = heading["h"].upper() if heading else "SCOPE"
            if words.startswith(("INTRODUCTION", "OBJECTIVE")):
                later = later or (_cut(body), page, True)
                continue
            return _cut(body), page, False
    return later


def refers_of(pages: list[tuple[int, str]], own: str) -> dict[str, tuple[str, int, int]]:
    """{number key: (as printed, first page, on how many pages)} of the standards and project documents the pages name, less `own`."""
    found: dict[str, tuple[str, int, int]] = {}
    for page, text in pages:
        text = text or ""
        names = {m[0] for m in standard_ids.find_citations(text)}
        names |= {m for m in _PROJECT.findall(text) if re.search(r"[A-Z]{2}", m) and re.search(r"\d{3}", m)}
        for key, name in sorted({number_key(n): n for n in names}.items()):
            if len(key) < 5 or key == own:
                continue
            had = found.get(key)
            found[key] = (had[0], had[1], had[2] + 1) if had else (" ".join(name.split()), page, 1)
    return found


def _stamp(row) -> str:
    return f"{VERSION}|{row['sha256']}|{row['indexed_at']}"


def read(conn, document_id: str) -> bool:
    """Read one document and store its lines. False when it is not ready."""
    ensure(conn)
    row = conn.execute(f"SELECT sha256, indexed_at, filename FROM documents WHERE id = ? AND status IN ({','.join('?' * len(READY))})",
                       (document_id, *READY)).fetchone()  # fmt: skip
    if row is None:
        return False
    from . import document_register_shown as shown

    pages = [(int(r[0]), r[1] or "") for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,))]
    got = scope_of(pages)
    refers = refers_of(pages, number_key(shown.name_number(row["filename"])))
    with conn:
        conn.execute("DELETE FROM paper_refers WHERE document_id = ?", (document_id,))
        conn.executemany("INSERT INTO paper_refers VALUES (?, ?, ?, ?, ?)", [(document_id, k, *v) for k, v in refers.items()])
        conn.execute("INSERT OR REPLACE INTO paper_covers VALUES (?, ?, ?, ?, ?, ?)",
                     (document_id, _stamp(row), got and got[0], got and got[1], int(bool(got and got[2])), datetime.now(UTC).isoformat(timespec="seconds")))  # fmt: skip
    return True


def pending(conn, limit: int = 1) -> list[str]:
    """Ready documents not read yet in their present version."""
    ensure(conn)
    return [r[0] for r in conn.execute(
        f"""SELECT d.id FROM documents d LEFT JOIN paper_covers p ON p.document_id = d.id
            WHERE d.status IN ({','.join('?' * len(READY))}) AND (p.stamp IS NULL OR p.stamp <> ? || '|' || d.sha256 || '|' || COALESCE(d.indexed_at, 'None'))
            ORDER BY d.uploaded_at DESC, d.id LIMIT ?""", (*READY, VERSION, limit))]  # fmt: skip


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
    """The clause list of a paper the caller may read (else empty): `_contents`."""
    if document_id not in allowed:
        return []
    from .db import connect

    return _contents(connect(), document_id)


def _contents(conn, document_id: str) -> list[dict]:
    """[{"clause", "title", "page", "guessed"}] of a paper in reading order: the clause numbers the app stored with its text, each with its
    heading or its first words. A number out of step with the clauses before it (a dimension or a drawing note) is left out."""
    out: list[dict] = []
    last: tuple[int, ...] = ()
    seen: set[tuple[tuple[int, ...], int]] = set()
    for r in conn.execute("SELECT section, page_start, text FROM chunks WHERE document_id = ? AND section <> '' ORDER BY ordinal", (document_id,)):
        m = re.match(r"^(\d{1,2}(?:\.\d{1,3}){0,3})\.?(?:\s+(.*))?$", " ".join((r["section"] or "").split()))
        if not m:
            continue
        at = tuple(int(x) for x in m[1].split("."))
        if (at, r["page_start"]) in seen or at == last or not _next(last, at):
            continue
        title = m[2] or ""
        if not title:
            first = " ".join((r["text"] or "").split())
            title = first.split(m[1], 1)[-1].lstrip(". ") if m[1] in first[:200] else first
        if len(re.findall(r"[A-Za-z]", title)) < 4:
            continue
        seen.add((at, r["page_start"]))
        out.append({"clause": m[1], "title": title if len(title) <= 90 else title[:90].rsplit(" ", 1)[0] + " ...", "page": r["page_start"], "guessed": False})
        last = at
    pages = [(int(r[0]), r[1] or "") for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,))]
    have = {(r["clause"], r["page"]) for r in out}
    top = [h for h in main_headings(pages) if (h["clause"], h["page"]) not in have]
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
    return out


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
    """{document id: {"scope", "page", "guessed", "read", "refers_to", "referred_by", "refers_to_count", "referred_by_count"}} for the asked papers the caller may read. Each link is
    {"document_id", "number", "page", "pages"} to a held paper among `allowed`, the one named on most pages first, at most `links` (the
    counts say how many there are); another copy of the paper's own number is no link; a number held twice gives both papers (which edition governs is not said here). `read` False: not looked at yet, so nothing is known."""
    from .db import connect

    conn = connect()
    ensure(conn)
    allowed = frozenset(allowed)
    by_key, key_of = _numbers(conn, allowed)
    out: dict[str, dict] = {}
    for doc in document_ids:
        if doc not in allowed:
            continue
        row = conn.execute("SELECT scope, page, guessed FROM paper_covers WHERE document_id = ?", (doc,)).fetchone()
        to = [
            {"document_id": d, "number": r["printed"], "page": r["page"], "pages": r["times"]}
            for r in conn.execute("SELECT * FROM paper_refers WHERE document_id = ? ORDER BY times DESC, page, number_key", (doc,))
            for d in by_key.get(r["number_key"], ()) if d != doc and r["number_key"] != key_of.get(doc)
        ]  # fmt: skip
        by = [] if doc not in key_of else [
            {"document_id": r["document_id"], "number": r["printed"], "page": r["page"], "pages": r["times"]}
            for r in conn.execute("SELECT * FROM paper_refers WHERE number_key = ? ORDER BY times DESC, document_id", (key_of[doc],))
            if r["document_id"] in allowed and r["document_id"] != doc and key_of.get(r["document_id"]) != key_of[doc]
        ]  # fmt: skip
        out[doc] = {"scope": row and row["scope"], "page": row and row["page"], "guessed": bool(row and row["guessed"]), "read": row is not None,
                    "refers_to": to[:links], "referred_by": by[:links], "refers_to_count": len(to), "referred_by_count": len(by)}
    return out


def _numbers(conn, allowed) -> tuple[dict[str, list[str]], dict[str, str]]:
    """({number key: papers}, {paper: number key}) of the readable library papers: the recorded number, else the one in the file's name."""
    from . import document_register_shown as shown

    by_key: dict[str, list[str]] = {}
    key_of: dict[str, str] = {}
    for r in conn.execute("SELECT d.id, d.filename, c.document_number AS n FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"):
        key = number_key(r["n"] or shown.name_number(r["filename"]))
        if r["id"] in allowed and len(key) >= 5 and re.search(r"\d", key):
            by_key.setdefault(key, []).append(r["id"])
            key_of[r["id"]] = key
    return by_key, key_of
