"""WHO HAS THE WORK AND WHAT CAUSES IT (owner, 24 Dec 2026, step 2 of the Dashboard): the open contractor questions by discipline with the
person a person named for them, and the contract clauses the contractor's own reference lines name most often.

THE NAME IS A LABEL, not a permission: it is typed by an administrator, one for each discipline, and changes neither who may open a question nor who
answers it. A question given to a person on the TQ and CFC page (`assignee_user_id`) counts as that person's.

THE CLAUSES are read by code from the form's REFERENCE lines only (`technical_query_cited.reference_lines`): the rest of a form quotes the
contract's procedure for asking, which says nothing about the question. A clause counts only when the whole
entry says nothing but a schedule and its clause ("Schedule B, Attachment V, Rev 6, Section 7.2"; "clause 4.2 of Schedule B"): each part numbers
its own clauses, and a wrong pair would be an invented reference. Any other is left out, and the page says how many questions gave one. No model, nothing leaves the computer.

ACCESS (rule 5). Only the questions the caller may open are counted, and a question with a paper the caller may not open gives no clause.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from . import access, technical_queries, technical_query_inbox
from .db import connect

TABLE = "query_people"
NAME_MAX = 80
#: A clause is a cause only when more than one question names it; the page shows the first few.
AT_LEAST, SHOWN = 2, 5
#: {query id: (a mark of the words read, the clauses they name)}: a form's pages are read once, not at every opening of the page.
_kept: dict[str, tuple[int, list[str]]] = {}


def _create(conn) -> None:
    conn.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (discipline TEXT PRIMARY KEY, name TEXT NOT NULL, set_by TEXT, set_at TEXT NOT NULL)")


def names(conn) -> dict[str, str]:
    """{discipline code ("" for the questions with none): the person named}."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone():
        return {}
    return {r["discipline"]: r["name"] for r in conn.execute(f"SELECT discipline, name FROM {TABLE}")}


def set_name(discipline: str, name: str, actor: str | None) -> None:
    """Name the person for one discipline; an empty name takes it away again."""
    code, said = (discipline or "").strip().upper(), " ".join((name or "").split())
    if len(said) > NAME_MAX or len(code) > 12:
        raise ValueError(f"a name has at most {NAME_MAX} letters")
    with connect() as conn:
        _create(conn)
        if said:
            conn.execute(
                f"INSERT INTO {TABLE}(discipline,name,set_by,set_at) VALUES (?,?,?,?) "
                "ON CONFLICT(discipline) DO UPDATE SET name=excluded.name, set_by=excluded.set_by, set_at=excluded.set_at",
                (code, said, actor, technical_queries.now()),
            )
        else:
            conn.execute(f"DELETE FROM {TABLE} WHERE discipline=?", (code,))
        conn.commit()


def insight(scope: access.AccessScope) -> dict[str, Any] | None:
    """None: technical queries are switched off on this computer."""
    if not technical_queries.enabled():
        return None
    rows = technical_queries.list_queries(scope.user_id, scope.is_admin, scope.unrestricted)
    may_open = None if scope.unrestricted else frozenset(scope.readable_with_attachments)
    with connect() as conn:
        inbox = technical_query_inbox.describe(conn, rows, may_open)
        rows = [r for r in rows if not inbox[r["id"]]["test"]]
        done = (*technical_query_inbox.DONE, technical_query_inbox.ON_RECORD)
        owed = [r for r in rows if inbox[r["id"]]["status"] not in done]
        return {"people": _people(conn, owed), "clauses": clauses(conn, owed, may_open), "may_name": bool(scope.is_admin)}


def _people(conn, owed: list[dict]) -> list[dict]:
    """The open questions by discipline, the most first and those with no discipline last."""
    given = names(conn)
    open_, own = Counter(), Counter()
    for r in owed:
        code = str(r.get("discipline_code") or "").upper()
        open_[code] += 1
        own[code] += bool(r.get("assignee_user_id"))
    return [
        {"discipline": code or None, "open": n, "name": given.get(code), "named": n if code in given else own[code]}
        for code, n in sorted(open_.items(), key=lambda x: (not x[0], -x[1], x[0]))
    ]  # fmt: skip


_NO = r"\d{1,3}(?:\.\d{1,3}){0,4}"
_WORD = r"(?i:sub-?clause|clause|section|article|para(?:graph)?)s?\s*(?:(?i:no)\.?\s*)?"
_LABEL = r"[\"\u201c']?([A-Z]{1,5}|\d{1,2})[\"\u201d']?"
_SCHEDULE = rf"(?i:schedule)\s+{_LABEL}"
_LOWER = rf"(?i:(attachment|appendix|annex|exhibit))\s+{_LABEL}"
_TITLE = r"(?:\s*\([^()\d]{1,60}\))?"  # the part's own title in brackets; a number in it could be another paper's
_REV = r"(?:[\s,\u2013-]*\(?(?i:rev(?:ision)?)\.?\s*\d{1,3}\)?)?"
_GAP = r"[\s,:\u2013-]+"
_LIST = rf"({_NO}(?:\s*(?:,|&|(?i:and))\s*(?:{_WORD})?{_NO})*)"
#: The two ways a reference is written that leave no doubt whose clause it is.
_FORMS = (
    re.compile(rf"{_SCHEDULE}{_TITLE}{_REV}(?:{_GAP}{_LOWER}{_TITLE}{_REV})?{_GAP}{_WORD}{_LIST}"),
    re.compile(rf"(?P<list>{_WORD}{_NO})\s+(?i:of|in)\s+{_SCHEDULE}{_TITLE}{_REV}"),
)
_ENTRY = re.compile(r"^[\s|]*(?:(?i:ref)\.?\s*\d{1,2}\b[\s|.:)\u2013-]*)?")


def placed(line: str) -> list[str]:
    """The clauses of a reference line, each once: "Schedule B, Attachment V, clause 7.2". The WHOLE entry (between semicolons) must be one of the
    two forms: with any other word in it, whose clause it is would be a guess (three reviews of 24 Dec 2026 each found such a pair)."""
    out = []
    for piece in _ENTRY.sub("", line).split(";"):
        piece = piece.strip(" \t|.,")
        if m := _FORMS[0].fullmatch(piece):
            schedule, word, lower, numbers = m.groups()
            part = f"Schedule {schedule}{f', {word.capitalize()} {lower}' if word else ''}"
        elif m := _FORMS[1].fullmatch(piece):
            numbers, part = m.group("list"), f"Schedule {m.group(2)}"
        else:
            continue
        out += [f"{part}, clause {number}" for number in re.findall(_NO, numbers)]
    return list(dict.fromkeys(out))


def _named(row: dict) -> list[str]:
    """The clauses one question's form names, in the contractor's words only (COMPANY's own words are taken out first)."""
    from . import technical_query_cited, technical_query_company_words

    kept = _kept.get(row["id"])
    mark = hash((row["ref_key"], row["extracted_question"], row["attachment_context"]))
    if kept and kept[0] == mark:
        return kept[1]
    try:
        pages = json.loads(row["attachment_context"] or "[]")
    except ValueError:
        pages = []
    pages = technical_query_company_words.context([p for p in pages if isinstance(p, dict)], row["ref_key"])
    pages = technical_query_company_words.for_the_app(pages, row["ref_key"])[0]  # whose words are not certain: only what stands before COMPANY's box
    texts = [technical_query_company_words.mail(str(row["extracted_question"] or "")), *(str(p.get("text") or "") for p in pages)]
    found = list(dict.fromkeys(c for line in technical_query_cited.reference_lines(texts) for c in placed(line)))
    _kept[row["id"]] = (mark, found)
    return found


def clauses(conn, rows: list[dict], may_open: frozenset[str] | None) -> dict[str, Any]:
    """The clauses most questions name, for any screen that shows them: `rows` are the questions to count, all open to the caller, `may_open` the papers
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
    read = 0
    for r in conn.execute("SELECT id, ref_key, extracted_question, attachment_context FROM technical_queries ORDER BY received_at, id"):
        if r["id"] not in show:
            continue
        named = _named(dict(r))
        read += bool(named)
        for clause in named:
            of.setdefault(clause, []).append({"id": r["id"], "ref": display_number(show[r["id"]]), "kind": show[r["id"]].get("ref_type")})
    top = sorted(((c, q) for c, q in of.items() if len(q) >= AT_LEAST), key=lambda x: (-len(x[1]), x[0]))[:SHOWN]
    # `naming` of `of` questions name a clause of a known part at all; `closed` were not read: the page says what the list rests on
    return {"rows": [{"clause": c, "queries": q} for c, q in top], "naming": read, "of": len(show), "closed": len(rows) - len(show)}
