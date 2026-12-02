"""THE DOCUMENT REGISTER'S LIST AND ITS TYPE BUTTONS, FROM ONE SET OF ROWS (owner, 2 Dec 2026, items 8 to 10).

WHY THE OLD BUTTONS DID NOT MATCH THEIR LISTS. The Documents page counted its type buttons over EVERY document the person may open
(`classification.coverage`), but the list under them held only the rows the page had loaded (the first 100, newest first) and was
narrowed again by the page's filters on the server; the buttons ignored both. So "Awaiting a type 197" opened the 29 of the first 100,
and "Document 1" opened none when that one document was not among them. The team filter offered the teams that hold a document but
filtered on the classified discipline, a different value. And the types were the register import's own words ("LicensorFinalBEP").

HERE, ONE SET: every document the person may open (their read grants, rule 5) is read once into rows; the column filters and the team
filter narrow those rows; the BUTTON COUNTS are counted over exactly those rows and the LIST is the same rows with the button applied,
then sorted and paged. So a button's number is always the number of rows its list holds. A team filter that hides some documents is
said on the button: "12, 3 more hidden by your team filter". Sorting, filtering and paging are done here, on the server.
"""

from __future__ import annotations

import json
import sqlite3

from . import access, document_names
from . import document_register as R
from .db import connect

SORTS = ("number", "title", "revision", "type", "discipline", "originator", "status", "date", "state", "name", "uploaded_at")
FILTERS = ("number", "title", "revision", "type", "discipline", "originator", "status", "date", "state", "name")
MAX_LIMIT = 200
NOT_YET = "not read yet"


def _evidence(raw) -> dict:
    try:
        v = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def _teams(conn, ids: set[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in conn.execute(
        "SELECT DISTINCT dra.document_id, r.name FROM document_role_access dra JOIN roles r ON r.id = dra.role_id"
        " WHERE dra.permission = 'read' AND r.kind = 'discipline' ORDER BY r.name"
    ):
        if r["document_id"] in ids:
            out.setdefault(r["document_id"], []).append(r["name"])
    return out


def _duplicates(conn, ids: set[str]) -> dict[str, list[str]]:
    """The duplicate links of the duplicate-links work (`document_links`, another builder's), when that table is there: a copy
    names the kept document only when the person may open it. No table: nothing (this builds no second one)."""
    try:
        has = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'document_links'").fetchone()
        if not has:
            return {}
        rows = conn.execute(
            "SELECT document_id, other_id FROM document_links"
            " WHERE relation IN ('same_content', 'near_same_content') AND state IN ('linked', 'confirmed')"
        ).fetchall()
    except sqlite3.Error:
        return {}
    out: dict[str, list[str]] = {}
    for r in rows:
        if r["document_id"] in ids and r["other_id"] in ids:
            out.setdefault(r["document_id"], []).append(r["other_id"])
    return out


def _flag(evidence: dict, column: str, value) -> dict | None:
    if value not in (None, ""):
        return None
    e = evidence.get(column)
    if isinstance(e, dict) and e.get("read") is False:
        return {"state": "not_read", "words": R.NOT_READ, "why": e.get("why") or R.NOT_READ, "seen": e.get("seen")}
    return {"state": "not_yet", "words": NOT_YET, "why": "the register reader has not read this document yet"}


def all_rows(scope: access.AccessScope) -> list[dict]:
    """One row per document the person may open, every register field with where it was read or why not."""
    allowed = set(scope.allowed_document_ids)
    if not allowed:
        return []
    conn = connect()
    docs = {
        r["id"]: dict(r)
        for r in conn.execute(f"SELECT id, filename, display_name, uploaded_at, {document_names.shown_sql('')} AS shown FROM documents")
        if r["id"] in allowed
    }
    cls = {r["document_id"]: dict(r) for r in conn.execute("SELECT * FROM document_classification") if r["document_id"] in docs}
    pointed: dict[str, str] = {}
    for c in cls.values():
        if c.get("superseded_by"):
            pointed.setdefault(c["superseded_by"], c["document_id"])
    teams = _teams(conn, set(docs))
    dups = _duplicates(conn, set(docs))
    out = []
    for doc_id, d in docs.items():
        c = cls.get(doc_id, {})
        ev = _evidence(c.get("register_evidence"))
        later = c.get("superseded_by") or None
        if later:
            nxt = cls.get(later) if later in docs else None
            state, state_words = "superseded", (f"Superseded by Rev {nxt['revision']}" if nxt and nxt.get("revision") else "Superseded")
        elif doc_id in pointed:
            state, state_words = "current", "Current"
        else:
            state, state_words = None, None
        row = {
            "document_id": doc_id,
            "name": d["shown"],
            "uploaded_at": d["uploaded_at"],
            "role": c.get("document_role"),
            "state": state,
            "state_words": state_words,
            "superseded_by": later if later in docs else None,
            "duplicate_of": dups.get(doc_id, []),
            "teams": teams.get(doc_id, []),
            "flags": {},
            "where": {},
        }
        for name, column in R.FIELDS.items():
            value = c.get(column)
            row[name] = value if value not in ("",) else None
            flag = _flag(ev, column, row[name])
            if flag:
                row["flags"][name] = flag
            e = ev.get(column)
            if row[name] is not None and isinstance(e, dict) and e.get("where"):
                row["where"][name] = e["where"]
        row["type_words"] = R.label_of(row["type"]) or "Unknown"
        row["button"] = R.button_of(row["type"], row["role"])
        out.append(row)
    return out


def _shown(row: dict, column: str) -> str:
    if column == "type":
        return row["type_words"]
    if column == "state":
        return row["state_words"] or ""
    return str(row.get(column) or "")


def _sort_key(column: str):
    from .aim_round2 import _rev_key

    def key(row):
        if column == "revision":
            k = _rev_key(row["revision"])
            return (0, k) if k is not None else (1, (str(row["revision"]).casefold(),))
        return _shown(row, column).casefold()

    return key


def listing(
    scope: access.AccessScope,
    *,
    filters: dict[str, str] | None = None,
    teams: list[str] | None = None,
    button: str | None = None,
    q: str | None = None,
    sort: str = "number",
    direction: str = "asc",
    limit: int = 100,
    offset: int = 0,
) -> dict:
    """The register page: the buttons with their counts and the page of rows, from ONE set of rows (see the module docstring)."""
    rows = all_rows(scope)
    wanted = {k: str(v).strip().casefold() for k, v in (filters or {}).items() if k in FILTERS and str(v or "").strip()}
    words = str(q or "").strip().casefold()

    def passes(row: dict) -> bool:
        if words and not any(words in _shown(row, c).casefold() for c in ("name", "number", "title")):
            return False
        return all(v in _shown(row, k).casefold() for k, v in wanted.items())

    on_teams = [t for t in (teams or []) if t]
    base = [r for r in rows if passes(r)]
    with_team = [r for r in base if not on_teams or set(r["teams"]) & set(on_teams)]
    buttons = []
    for bid, label in (("all", "All"), *R.BUTTONS):
        count = sum(1 for r in with_team if bid == "all" or r["button"] == bid)
        every = sum(1 for r in base if bid == "all" or r["button"] == bid)
        hidden = every - count if on_teams else 0
        buttons.append({"id": bid, "label": label, "count": count, "hidden_by_team": hidden})
    listed = [r for r in with_team if not button or button == "all" or r["button"] == button]
    column = sort if sort in SORTS else "number"
    key = _sort_key(column)
    filled = [r for r in listed if _shown(r, column) != ""]
    blank = [r for r in listed if _shown(r, column) == ""]
    filled.sort(key=lambda r: (key(r), r["document_id"]), reverse=direction == "desc")
    blank.sort(key=lambda r: r["name"].casefold())
    ordered = filled + blank  # an empty value sorts last either way: it is not "smallest"
    limit = max(1, min(int(limit), MAX_LIMIT))
    offset = max(0, int(offset))
    return {
        "enabled": True,
        "buttons": buttons,
        "button": button or "all",
        "total": len(listed),
        "offset": offset,
        "limit": limit,
        "rows": ordered[offset : offset + limit],
        "teams": sorted({t for r in rows for t in r["teams"]}),
        "teams_on": on_teams,
        "types": R.types(),
        # exactly what the counts cover (review A of #2094): the readable set leaves out documents held out of search and query
        # attachments not filed in the library, for an administrator too
        "boundary": "Counts cover every library document you can open; documents held out of search and query attachments not "
        "filed in the library are not counted."
        if scope.is_admin
        else "Counts cover the library documents you can open.",
        "not_read": {name: sum(1 for r in base if r["flags"].get(name, {}).get("state") == "not_read") for name in R.FIELDS},
        "not_read_yet": sum(1 for r in base if any(f["state"] == "not_yet" for f in r["flags"].values())),
    }
