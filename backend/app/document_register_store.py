"""THE DOCUMENT REGISTER'S STORE (owner, 2 Dec 2026): what the reader read goes into `document_classification`, every change into
`document_field_history`, and the revisions of one number are linked through `document_classification.superseded_by`.

THREE RULES:
  * THE READER NEVER OVERWRITES. It fills a field only when the field is empty and no person has set it (a person who CLEARED a
    field has set it too: the history says so). A value written by anyone else - the submittal reader, an administrator's form,
    the register import - stays as it is. Its writes are recorded "by the register reader".
  * A PERSON'S CORRECTION (`set_field`) keeps the old value, who and when (`document_field_history`, append-only like the rename
    history of `document_names`, which it generalises to every register field). Nothing else about the document changes: not its
    file, text, pages, grants, name, role or any review.
  * REVISIONS ARE LINKED (`relink`): the documents with one number (the same letters and digits) are ordered by revision with
    `aim_round2._rev_key` (CRS Round 2's own order); each older one is `superseded_by` the next later one, the latest is current.
    A revision code cannot order (an issue code, three letters ...) is never linked. Two documents at the same revision are not
    revisions of each other (the duplicate links are another builder's). A link a person or the standards screen set is never
    changed; a standard's editions are left to the standards screen. CRS Round 2 reads these links (`aim_round2.find_earlier`).

`fill(..., write=False)` says what WOULD be written and writes nothing (the dry run of `scripts/register_fill.py`).
Way back: DOCUMENT_REGISTER_ENABLED=false (`enabled`): nothing is read at ingestion and the register screen is not offered.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime

from . import document_register as R

log = logging.getLogger(__name__)

PERSON, READER = "person", "register_reader"
LINK_FIELD = "superseded_by"
#: Roles whose revisions are never linked here: a standard's editions belong to the standards screen (`standards.supersede`).
_NOT_LINKED_ROLES = frozenset({"COMPANY_STANDARD"})
#: A company standard's number, title, revision and discipline are the standards library's own (its metadata reader and screen);
#: the register reader shows what it read for them but writes only the register's own columns (type, originator, status, date).
_STANDARD_OWN = frozenset({"document_number", "title", "revision", "discipline"})


class InvalidValue(ValueError):
    """A correction that cannot be stored; the message is plain words for the person."""


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "document_register_enabled", True))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _evidence(raw) -> dict:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _last_source(conn, document_id: str, column: str) -> tuple[str, str | None] | None:
    """(source, new value) of the latest history row of one field, or None (also on a database copy made before the register,
    read only by a dry run: no history table yet, so no person has set anything)."""
    try:
        row = conn.execute(
            "SELECT source, new_value FROM document_field_history WHERE document_id = ? AND field = ? ORDER BY id DESC LIMIT 1",
            (document_id, column),
        ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return None
        raise
    return (row["source"], row["new_value"]) if row else None


def _set_by_person(conn, document_id: str, column: str) -> bool:
    last = _last_source(conn, document_id, column)
    return last is not None and last[0] == PERSON


def _history(conn, document_id: str, column: str, old, new, source: str, by: str | None) -> None:
    conn.execute(
        "INSERT INTO document_field_history (document_id, field, old_value, new_value, source, changed_by, changed_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (document_id, column, old, new, source, by, _now()),
    )


def _ensure_row(conn, document_id: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO document_classification (document_id, suggested_by) VALUES (?, 'none')", (document_id,)
    )


def first_page(conn, document_id: str) -> str:
    row = conn.execute(
        "SELECT text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT 1", (document_id,)
    ).fetchone()
    return str(row["text"] or "") if row else ""


@dataclass
class Fill:
    """What the reader read for one document, what it wrote (or would write) and what it left."""

    document_id: str
    read: dict = field(default_factory=dict)  # API field -> (value, where)
    not_read: dict = field(default_factory=dict)  # API field -> why
    written: list = field(default_factory=list)  # API fields filled now (or that a dry run would fill)
    kept: list = field(default_factory=list)  # API fields that already had a value or a person's choice: left alone
    links: list = field(default_factory=list)  # (document id, old superseded_by, new superseded_by)
    assignments: dict = field(default_factory=dict)  # column -> value written (or that a dry run would write)


def fill(conn, document_id: str, *, write: bool = True) -> Fill:
    """Read one document's register fields and store the ones that are empty, then link its number's revisions. `write=False`:
    the same reading and the same decisions, nothing written (and no link: see the end)."""
    doc = conn.execute("SELECT id, filename FROM documents WHERE id = ?", (document_id,)).fetchone()
    if doc is None:
        raise KeyError(document_id)
    cur = conn.execute("SELECT * FROM document_classification WHERE document_id = ?", (document_id,)).fetchone()
    current = dict(cur) if cur else {}
    reading = R.read(doc["filename"], first_page(conn, document_id), current.get("document_role"))
    out = Fill(document_id)
    evidence = _evidence(current.get("register_evidence"))
    assignments: dict[str, str] = {}
    for name, column in R.FIELDS.items():
        got = reading.fields[name]
        if got.read:
            out.read[name] = (got.value, got.where)
        else:
            out.not_read[name] = got.why or R.NOT_READ
        held = current.get(column)
        standard_own = current.get("document_role") in _NOT_LINKED_ROLES and column in _STANDARD_OWN
        if standard_own or held not in (None, "") or _set_by_person(conn, document_id, column):
            out.kept.append(name)
            continue
        evidence[column] = got.as_evidence()
        if got.read:
            assignments[column] = got.value
            out.written.append(name)
    if write:
        with conn:
            _ensure_row(conn, document_id)
            sets = [f"{c} = ?" for c in assignments]
            values: list = list(assignments.values())
            if "discipline" in assignments:
                from . import disciplines

                sets.append("discipline_canonical = ?")
                values.append(disciplines.canonical(assignments["discipline"]))
            sets.append("register_evidence = ?")
            values.append(json.dumps(evidence))
            conn.execute(
                f"UPDATE document_classification SET {', '.join(sets)} WHERE document_id = ?", [*values, document_id]
            )
            for column, value in assignments.items():
                _history(conn, document_id, column, None, value, READER, None)
    out.assignments = assignments
    number = assignments.get("document_number") or current.get("document_number")
    if number and write:
        out.links = relink(conn, number, write=True)
    # a dry run links nothing here: `scripts/register_fill.py` links every number once, after reading every document (`pending`)
    return out


def _linkable(conn, number: str, pending: dict | None) -> list[dict]:
    """The documents carrying this number (case, dashes and spaces aside), with their revision and link; a dry run's pending
    readings count as if written."""
    key = R.number_key(number)
    rows = {}
    for r in conn.execute("SELECT * FROM document_classification WHERE document_number IS NOT NULL"):
        d = dict(r)  # SELECT *: a copy made before the register has no register columns yet (a dry run reads it as it is)
        rows[d["document_id"]] = {k: d.get(k) for k in
                                  ("document_id", "document_number", "revision", "superseded_by", "document_role", "register_kind")}
    for doc_id, assigned in (pending or {}).items():
        row = rows.setdefault(
            doc_id,
            {"document_id": doc_id, "document_number": None, "revision": None, "superseded_by": None,
             "document_role": None, "register_kind": None},
        )
        for column in ("document_number", "revision", "register_kind"):
            if assigned.get(column) and not row.get(column):
                row[column] = assigned[column]
    return [
        r for r in rows.values()
        if R.number_key(r["document_number"]) == key
        and r["document_role"] not in _NOT_LINKED_ROLES and r["register_kind"] != R.STANDARD
    ]


def relink(conn, number: str, *, write: bool = True, pending: dict | None = None) -> list[tuple[str, str | None, str | None]]:
    """Link the revisions of one number: each older revision `superseded_by` the next later one, the latest none. Only links this
    reader made, or empty ones, are changed; a link a person or another screen set stays. Returns (document, old, new) changes."""
    from .aim_round2 import _rev_key

    if not R.number_key(number):
        return []
    rows = _linkable(conn, number, pending)
    ordered = sorted((r for r in rows if _rev_key(r["revision"]) is not None), key=lambda r: (_rev_key(r["revision"]), r["document_id"]))
    levels: list[list[dict]] = []
    for r in ordered:
        if levels and _rev_key(levels[-1][0]["revision"]) == _rev_key(r["revision"]):
            levels[-1].append(r)
        else:
            levels.append([r])
    wanted: dict[str, str | None] = {}
    for i, level in enumerate(levels):
        nxt = levels[i + 1][0]["document_id"] if i + 1 < len(levels) else None
        for r in level:
            wanted[r["document_id"]] = nxt
    changes: list[tuple[str, str | None, str | None]] = []
    for r in rows:
        doc_id = r["document_id"]
        if doc_id not in wanted:
            continue  # a revision code cannot order is never linked
        now, new = r["superseded_by"] or None, wanted[doc_id]
        if now == new:
            continue
        last = _last_source(conn, doc_id, LINK_FIELD)
        ours = (now is None and (last is None or last[0] == READER)) or (last is not None and last[0] == READER and last[1] == now)
        if not ours:
            continue  # set by a person or another screen: never changed here
        changes.append((doc_id, now, new))
    if write and changes:
        with conn:
            for doc_id, old, new in changes:
                conn.execute("UPDATE document_classification SET superseded_by = ? WHERE document_id = ?", (new, doc_id))
                _history(conn, doc_id, LINK_FIELD, old, new, READER, None)
    return changes


# ------------------------------------------------------------------ a person's correction


def _validate(name: str, raw) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise InvalidValue("the value must be text")
    if any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise InvalidValue("the value may not hold control characters")
    value = " ".join(raw.split())
    if not value:
        return None  # clearing a field is a choice too: the reader will not fill it again
    if len(value) > 150:
        raise InvalidValue("the value may be at most 150 characters")
    if name == "type" and not R.known_type(value):
        raise InvalidValue("choose one of the types offered")
    if name == "date" and R.parse_date(value) != value:
        raise InvalidValue("write the date as year-month-day, for example 2026-12-02")
    return value


def set_field(document_id: str, name: str, raw, user_id: str | None) -> dict:
    """An engineer's correction of one register field: the old value, who and when go to the history; the reader never writes the
    field again. A value equal to the one held changes nothing."""
    from .db import connect

    if name not in R.FIELDS:
        raise InvalidValue("that is not a field of the register")
    column = R.FIELDS[name]
    value = _validate(name, raw)
    conn = connect()
    with conn:
        if conn.execute("SELECT 1 FROM documents WHERE id = ?", (document_id,)).fetchone() is None:
            raise KeyError(document_id)
        _ensure_row(conn, document_id)
        row = conn.execute("SELECT * FROM document_classification WHERE document_id = ?", (document_id,)).fetchone()
        old = row[column] if row[column] not in ("",) else None
        if old == value:
            return {"document_id": document_id, "field": name, "value": value, "changed": False}
        evidence = _evidence(row["register_evidence"])
        evidence[column] = {"read": value is not None, "where": "set by hand", "why": None if value else "cleared by hand"}
        sets, values = [f"{column} = ?", "register_evidence = ?"], [value, json.dumps(evidence)]
        if column == "discipline":
            from . import disciplines

            sets.append("discipline_canonical = ?")
            values.append(disciplines.canonical(value))
        # the submittal reader's evidence for this field no longer describes it (as `classification.confirm` clears it)
        kept = {k: v for k, v in _evidence(row["field_evidence"]).items() if k != column}
        sets.append("field_evidence = ?")
        values.append(json.dumps(kept) if kept else None)
        conn.execute(f"UPDATE document_classification SET {', '.join(sets)} WHERE document_id = ?", [*values, document_id])
        _history(conn, document_id, column, old, value, PERSON, user_id)
    if column in ("document_number", "revision"):
        for number in {old if column == "document_number" else None, row["document_number"], value if column == "document_number" else None}:
            if number:
                relink(conn, number)
    return {"document_id": document_id, "field": name, "value": value, "changed": True}


def history(document_id: str) -> list[dict]:
    """Every change of the document's register fields, oldest first: field, was, now, who (a person's name, or the register
    reader), when."""
    from .db import connect

    columns = {c: n for n, c in R.FIELDS.items()} | {LINK_FIELD: "revision link"}
    rows = connect().execute(
        "SELECT h.field, h.old_value, h.new_value, h.source, h.changed_by, h.changed_at,"
        " COALESCE(NULLIF(u.display_name, ''), 'an editor') AS person"
        " FROM document_field_history h LEFT JOIN users u ON u.id = h.changed_by"
        " WHERE h.document_id = ? ORDER BY h.id",
        (document_id,),
    ).fetchall()
    out = []
    for r in rows:
        name = columns.get(r["field"], r["field"])
        old, new = r["old_value"], r["new_value"]
        if name == "type":
            old, new = R.label_of(old), R.label_of(new)
        out.append({
            "field": name,
            "field_words": R.WORDS.get(name, "Revision link"),
            "old_value": old,
            "new_value": new,
            "by": R.BY_READER if r["source"] == READER else r["person"],
            "by_person": r["source"] == PERSON,
            "changed_by": r["changed_by"],
            "changed_at": r["changed_at"],
        })
    return out


def on_indexed(document_id: str) -> None:
    """The ingestion worker's hook when a document is ready: read its register fields and link its revisions. Never raises (the
    register is advice: a failure leaves the fields empty and is logged by type only)."""
    if not enabled():
        return
    try:
        from .db import connect

        fill(connect(), document_id, write=True)
    except Exception as exc:  # noqa: BLE001 - advice must never fail a document that is ready; logged by type only
        log.warning("register reading failed for %s (%s)", document_id, type(exc).__name__)
