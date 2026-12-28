"""WHO HAS THE WORK AND WHAT THE QUESTIONS ARE ABOUT (owner, 24 Dec 2026, step 2 of the Dashboard): the person a person named for each kind of
contractor work, and the standards the open contractor questions name most.

THE NAME IS A LABEL, not a permission: it is typed by an administrator, one for each kind of work (`dashboard_work.WORDS`), and changes neither
who may open a paper nor who answers it. How much waits is not counted here: the Dashboard's own board says it.

THE STANDARDS are read by code (`standard_ids.cited_standards`) from the contractor's own forms, COMPANY's words taken out first. A form names a
standard to ask about it or in passing: the page says "named", never "caused by". The contract clauses were tried first on the real forms: one
question of 129 wrote its clause clearly enough to be placed without a guess, so no clause is shown. No model, nothing leaves the computer.

ACCESS (rule 5). Only the questions the caller may open are counted, and a question with a paper the caller may not open is not read.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from . import access, technical_queries, technical_query_inbox
from .db import connect, dicts_at_once

TABLE = "work_people"
NAME_MAX = 80
#: A standard is shown only when more than one question names it; the page shows the first few.
AT_LEAST, SHOWN, AT_MOST = 2, 6, 9
#: {query id: (a mark of the words read, {standard: as the form writes it})}: a form's pages are read once, not at every opening of the page.
_kept: dict[str, tuple[int, dict[str, str] | None]] = {}
#: (a mark of the held names, their finder): the library's names are read again only when one changed.
_library: tuple[int, Any] | None = None


def _create(conn) -> None:
    conn.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (kind TEXT PRIMARY KEY, name TEXT NOT NULL, set_by TEXT, set_at TEXT NOT NULL)")


def names(conn) -> dict[str, str]:
    """{kind of work: the person named}."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone():
        return {}
    return {r["kind"]: r["name"] for r in conn.execute(f"SELECT kind, name FROM {TABLE}")}


def set_name(kind: str, name: str, actor: str | None) -> None:
    """Name the person for one kind of work; an empty name takes it away again."""
    said = " ".join((name or "").split())
    if len(said) > NAME_MAX or not 0 < len(kind) <= NAME_MAX:
        raise ValueError(f"a name has at most {NAME_MAX} letters")
    with connect() as conn:
        _create(conn)
        if said:
            conn.execute(
                f"INSERT INTO {TABLE}(kind,name,set_by,set_at) VALUES (?,?,?,?) "
                "ON CONFLICT(kind) DO UPDATE SET name=excluded.name, set_by=excluded.set_by, set_at=excluded.set_at",
                (kind, said, actor, technical_queries.now()),
            )
        else:
            conn.execute(f"DELETE FROM {TABLE} WHERE kind=?", (kind,))
        conn.commit()


def insight(scope: access.AccessScope) -> dict[str, Any]:
    with connect() as conn:
        people = names(conn)
        found = None  # technical queries are switched off on this computer
        if technical_queries.enabled():
            rows = technical_queries.list_queries(scope.user_id, scope.is_admin, scope.unrestricted)
            may_open = None if scope.unrestricted else frozenset(scope.readable_with_attachments)
            inbox = technical_query_inbox.describe(conn, rows, may_open)
            done = (*technical_query_inbox.DONE, technical_query_inbox.ON_RECORD)
            found = standards(conn, [r for r in rows if not inbox[r["id"]]["test"] and inbox[r["id"]]["status"] not in done], may_open)
            if scope.is_admin:  # to anybody else a paper they may not open would read as one the library lacks
                _say_held(conn, found["rows"])
        accounts = _accounts(conn) if scope.is_admin else []
    return {"people": people, "standards": found, "may_name": bool(scope.is_admin), "accounts": accounts}


def _accounts(conn) -> list[str]:
    """The people with an active account, by the name they are shown with (an account without one: its address); accounts made for tests are left out."""
    from .admin import is_test_account

    rows = conn.execute("SELECT email, display_name FROM users WHERE is_active = 1").fetchall()
    return sorted({str(r["display_name"] or r["email"]).strip() for r in rows if not is_test_account(r["email"], r["display_name"])} - {""}, key=str.casefold)


def _say_held(conn, shown: list[dict]) -> None:
    """Writes `held` on each standard shown: whether the app holds a copy, by the library's own look-up (`StandardFinder`). A paper nobody
    has said the use of yet counts too: it may be the standard itself, and a held one must never be called missing."""
    global _library
    from .standards import COMPANY_STANDARD
    from .standard_finder import StandardFinder

    rows = dicts_at_once(
        conn,
        "SELECT d.filename, c.document_number FROM documents d JOIN document_classification c ON c.document_id=d.id WHERE c.document_role=? OR c.document_role IS NULL ORDER BY d.id",
        (COMPANY_STANDARD,),
    )
    mark = hash(tuple(tuple(r.values()) for r in rows))
    if _library is None or _library[0] != mark:
        _library = (mark, StandardFinder(rows))
    for row in shown:
        row["held"] = _library[1].find(row["standard"]) is not None


def _named(row: dict) -> dict[str, str] | None:
    """None: the question has no form with words the app could read. Otherwise the standards one question's form and its attachments name, in the contractor's words only (COMPANY's own words are taken out first)."""
    from . import standard_ids, technical_query_company_words

    kept = _kept.get(row["id"])
    mark = hash((row["ref_key"], row["attachment_context"]))
    if kept and kept[0] == mark:
        return kept[1]
    pages = technical_query_company_words.contractors(row)
    found: dict[str, str] | None = {} if any(str(p.get("text") or "").replace(f"({technical_query_company_words.NOT_GIVEN}.)", "").strip() for p in pages) else None
    for page in pages:
        for written in standard_ids.cited_standards(str(page.get("text") or "")):
            if found is not None and (ident := standard_ids.parse(written)):
                found.setdefault(ident.literal_key(), " ".join(written.split()))
    _kept[row["id"]] = (mark, found)
    return found


def standards(conn, rows: list[dict], may_open: frozenset[str] | None) -> dict[str, Any]:
    """The standards most questions name, for any screen that shows them: `rows` are the questions to count, all open to the caller, `may_open` the papers
    (None: every paper)."""
    from .technical_query_subject import display_number

    closed = set()
    if may_open is not None:
        held = conn.execute(
            "SELECT m.query_id AS q, a.document_id AS d FROM query_attachments a JOIN query_messages m ON m.id=a.message_id WHERE a.document_id IS NOT NULL"
        )
        closed = {r["q"] for r in held if r["d"] not in may_open}
    show = {r["id"]: r for r in rows if r["id"] not in closed}
    of: dict[str, list[dict]] = {}
    spelt: dict[str, Counter] = {}
    read = unread = 0
    for r in conn.execute("SELECT id, ref_key, attachment_context FROM technical_queries ORDER BY received_at, id"):
        if r["id"] not in show:
            continue
        named = _named(dict(r))
        unread += named is None
        read += bool(named)
        for key, written in (named or {}).items():
            spelt.setdefault(key, Counter())[written] += 1
            of.setdefault(key, []).append({"id": r["id"], "ref": display_number(show[r["id"]]), "kind": show[r["id"]].get("ref_type")})
    top = sorted(((c, q) for c, q in of.items() if len(q) >= AT_LEAST), key=lambda x: (-len(x[1]), x[0]))
    if len(top) > SHOWN:  # never cut between standards named equally often: the last one shown would be there by its letters only
        last = len(top[SHOWN - 1][1])
        level = [x for x in top if len(x[1]) >= last]
        top = level if len(level) <= AT_MOST else [x for x in top if len(x[1]) > last]
    # `naming` of `of` questions with a readable form name a standard at all; `unread` have none; `closed` were not read: the page says what the list rests on
    return {"rows": [{"standard": max(sorted(spelt[c]), key=spelt[c].__getitem__), "queries": q} for c, q in top], "naming": read, "of": len(show) - unread, "unread": unread, "closed": len(rows) - len(show)}
