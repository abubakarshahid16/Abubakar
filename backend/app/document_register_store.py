"""THE DOCUMENT REGISTER'S STORE (owner, 2 Dec 2026): what the reader read goes into `document_classification`, every change into
`document_field_history`, and the revisions of one number are linked through `document_classification.superseded_by`.

THE RULES (review A of #2094 made each of them a tested property):
  * THE READER NEVER OVERWRITES. It fills a field only when the field is empty (a conditional UPDATE: the column must still be
    empty when it writes) and no person has set it; a person who CLEARED a field set it too, on the register's form, on the
    classification form ("Save metadata", `classification.confirm`, which now records its changes here) or by any route that
    records here. Its writes are recorded "by the register reader".
  * THE REVIEW'S OWN FIELDS OF A CONTRACT OR A RULE BOOK ARE NEVER WRITTEN (`protected`): number, title, revision and discipline
    are what the general review reads to pick a schedule's revision, to tell a public book from a rule book and to match
    citations (`aim_review.references.pick`, `aim_review.library.identifier_of`, CRS Round 2). For a contract (by role or by the
    code's kind decision) and for any document that is or may be a rule book (a company standard; no role and a public
    standard's name, number or kind), the reader writes only the register's own columns (type, originator, status, date); a value
    it wrote before the document became one is taken back (`on_role_changed`). So a Claude review is unchanged by the register.
  * A PERSON'S CORRECTION (`set_field`) keeps the old value, who and when (append-only, like the rename history of
    `document_names`, which it generalises).
  * REVISIONS ARE LINKED (`relink`) only between documents of one number that came from a file name, a first page's own number
    line or a person (never a number quoted on a page), of the same role (or, without a role, the same type), neither a contract
    nor a possible rule book, each with a revision `aim_round2._rev_key` can order. Each older one is `superseded_by` the next
    later one (a copy with a finished review first, when one revision is held twice); the latest is current. A link is the
    reader's only while the column still holds the reader's last value: a link a person set or cleared, or the standards
    screen's, is never changed. A reader's link that no longer holds (a number cleared, a revision made unorderable, a role now
    a standard's) is taken back. CRS Round 2 reads these links (`aim_round2.find_earlier`).

`fill(..., write=False)` says what WOULD be written and writes nothing (the dry run of `scripts/register_fill.py`).
Way back: DOCUMENT_REGISTER_ENABLED=false (`enabled`): nothing is read at upload or ingestion and the register screen is not offered.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from . import document_register as R
from . import document_register_shown
from .shared_helpers import json_object as _evidence

log = logging.getLogger(__name__)

PERSON, READER = "person", "register_reader"
LINK_FIELD = "superseded_by"
#: The columns the general review reads (see the module docstring): never written by the reader on a contract or a possible rule book.
OWN_COLUMNS = frozenset({"document_number", "title", "revision", "discipline"})
#: The register's OWN columns: nothing else reads them, so the upload-time reading (file name only, before the other readers of
#: the shared columns have run) writes only these.
REGISTER_OWN = frozenset({"register_kind", "originator", "issue_status", "document_date"})
#: Every column whose changes are recorded in the history (the classification form changes these too).
TRACKED = (*R.COLUMNS, LINK_FIELD)
HIDDEN_LINK = "a document you cannot open"


class InvalidValue(ValueError):
    """A correction that cannot be stored; the message is plain words for the person."""


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "document_register_enabled", True))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _blank(value) -> bool:
    return value is None or value == ""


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


def _readers(conn, document_id: str, column: str, now) -> bool:
    """Is the value now in the column the reader's to change? Only while it still equals the reader's last value (an empty column
    with no history at all is nobody's). A person's value, a person's clear, the standards screen's link: never."""
    last = _last_source(conn, document_id, column)
    if _blank(now):
        return last is None or (last[0] == READER and _blank(last[1]))
    return last is not None and last[0] == READER and last[1] == now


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


def _stored_kind(conn, document_id: str) -> str | None:
    try:
        row = conn.execute("SELECT kind FROM document_kinds WHERE document_id = ?", (document_id,)).fetchone()
    except sqlite3.OperationalError:
        return None
    return (row["kind"] if row else None) or None


def protected(conn, document_id: str, filename: str, current: dict, reading: R.RegisterReading | None = None) -> str | None:
    """Why the review's own fields of this document are never the reader's (a contract, or a document that is or may be a rule
    book), or None. Mirrors the review's own tests: a contract by role or by the code's kind decision; a rule book by role, or with
    no role a public standard's name or number (`aim_review.library.is_rule_book`), or a standard by the code's kind decision."""
    role = current.get("document_role") or ""
    kind = _stored_kind(conn, document_id)
    if role == "CONTRACT_DOCUMENT" or kind == "contract":
        return "a contract"
    if role == "COMPANY_STANDARD":
        return "a company standard"
    if role:
        return None  # any other recorded role is never a rule book (library.is_rule_book)
    from .aim_review import library

    number = reading.value("number") if reading else None
    if (
        kind == "standard"
        or (reading is not None and reading.value("type") in (R.STANDARD, R.CONTRACT))
        or library.is_public({"filename": filename})
        or library.is_public({"filename": filename, "document_number": current.get("document_number")})
        or (number and library.is_public_name(number))
    ):
        return "possibly a rule book"
    return None


@dataclass
class Fill:
    """What the reader read for one document, what it wrote (or would write) and what it left."""

    document_id: str
    read: dict = field(default_factory=dict)  # API field -> (value, where)
    not_read: dict = field(default_factory=dict)  # API field -> why
    written: list = field(default_factory=list)  # API fields filled now (or that a dry run would fill)
    kept: list = field(default_factory=list)  # API fields that already had a value, a person's choice, or are not the reader's
    links: list = field(default_factory=list)  # (document id, old superseded_by, new superseded_by)
    assignments: dict = field(default_factory=dict)  # column -> value written (or that a dry run would write)
    protected: str | None = None  # why the review's own fields are not the reader's (None: they are, when empty)
    where: dict = field(default_factory=dict)  # column -> where the value written was read


def fill(conn, document_id: str, *, write: bool = True, only: frozenset[str] | None = None) -> Fill:
    """Read one document's register fields and store the ones that are empty, then settle its number's revision links.
    `write=False`: the same reading and decisions, nothing written (and no link: the dry run links every number once at its end)."""
    doc = conn.execute("SELECT id, filename FROM documents WHERE id = ?", (document_id,)).fetchone()
    if doc is None:
        raise KeyError(document_id)
    cur = conn.execute("SELECT * FROM document_classification WHERE document_id = ?", (document_id,)).fetchone()
    current = dict(cur) if cur else {}
    reading = R.read(doc["filename"], first_page(conn, document_id), current.get("document_role"))
    out = Fill(document_id, protected=protected(conn, document_id, doc["filename"], current, reading))
    evidence = _evidence(current.get("register_evidence"))
    for name, column in R.FIELDS.items():
        got = reading.fields[name]
        if got.read:
            out.read[name] = (got.value, got.where)
        else:
            out.not_read[name] = got.why or R.NOT_READ
        if (
            (only is not None and column not in only)
            or (out.protected and column in OWN_COLUMNS)
            or not _blank(current.get(column))
            or _set_by_person(conn, document_id, column)
        ):
            out.kept.append(name)
            continue
        evidence[column] = got.as_evidence()
        if got.read:
            out.assignments[column] = got.value
            out.where[column] = got.where
            out.written.append(name)
    if not write or (only is not None and not out.assignments):
        return out  # the upload-time reading writes nothing (not even a row) when the file name gave nothing of its own columns
    with conn:
        _ensure_row(conn, document_id)
        for column, value in list(out.assignments.items()):
            # conditional: the column must still be empty when the reader writes (a person may have written it meanwhile)
            done = conn.execute(
                f"UPDATE document_classification SET {column} = ? WHERE document_id = ? AND ({column} IS NULL OR {column} = '')",
                (value, document_id),
            ).rowcount
            if not done:
                del out.assignments[column]
                out.written.remove(next(n for n, c in R.FIELDS.items() if c == column))
                evidence.pop(column, None)
                continue
            if column == "discipline":
                from . import disciplines

                conn.execute("UPDATE document_classification SET discipline_canonical = ? WHERE document_id = ?",
                             (disciplines.canonical(value), document_id))
            _history(conn, document_id, column, None, value, READER, None)
        conn.execute("UPDATE document_classification SET register_evidence = ? WHERE document_id = ?",
                     (json.dumps(evidence), document_id))
    out.links = settle(conn, document_id)
    return out


# ------------------------------------------------------------------ revision links


def _group(conn, number: str, pending: dict | None) -> list[dict]:
    """Every document carrying this number (case, dashes and spaces aside), with what decides whether it may be linked; a dry run's
    pending readings count as if written."""
    key = R.number_key(number)
    names = {r["id"]: r["filename"] for r in conn.execute("SELECT id, filename FROM documents")}
    rows: dict[str, dict] = {}
    for r in conn.execute("SELECT * FROM document_classification"):
        d = dict(r)  # SELECT *: a copy made before the register has no register columns yet (a dry run reads it as it is)
        rows[d["document_id"]] = d
    for doc_id, assigned in (pending or {}).items():
        d = rows.setdefault(doc_id, {"document_id": doc_id})
        for column, value in assigned.get("columns", {}).items():
            if _blank(d.get(column)):
                d[column] = value
        if assigned.get("where"):
            ev = _evidence(d.get("register_evidence"))
            for column, where in assigned["where"].items():
                ev[column] = {"read": True, "where": where}
            d["register_evidence"] = json.dumps(ev)
    out = []
    for d in rows.values():
        if R.number_key(d.get("document_number")) != key or d["document_id"] not in names:
            continue
        where = (_evidence(d.get("register_evidence")).get("document_number") or {}).get("where")
        from_source = where is None or where in R.LINKABLE_WHERE  # None: another reader's labelled value, or a person's
        safe = protected(conn, d["document_id"], names[d["document_id"]], d) is None
        role = d.get("document_role") or None
        kind = d.get("register_kind") or None
        out.append({
            "document_id": d["document_id"],
            "revision": d.get("revision"),
            "superseded_by": d.get("superseded_by") or None,
            "linkable": from_source and safe and not R.is_attached_file(names[d["document_id"]]),
            "class": ("role", role) if role else (("type", kind) if kind else None),
        })
    return out


def _reviewed(conn, document_id: str) -> bool:
    try:
        from .aim_round2 import earlier_review

        return earlier_review(conn, document_id)[0] is not None
    except (sqlite3.Error, KeyError, ValueError):
        return False


def relink(conn, number: str, *, write: bool = True, pending: dict | None = None) -> list[tuple[str, str | None, str | None]]:
    """Settle the revision links of one number (see the module docstring). Only a link that is the reader's (`_readers`) changes;
    a reader's link that no longer holds is taken back. Returns (document, old, new) changes."""
    from .aim_round2 import _rev_key

    if not R.number_key(number):
        return []
    rows = _group(conn, number, pending)
    classes: dict = defaultdict(list)
    for r in rows:
        if r["linkable"] and r["class"] is not None and _rev_key(r["revision"]) is not None:
            classes[r["class"]].append(r)
    wanted: dict[str, str | None] = {}
    for members in classes.values():
        levels: dict = defaultdict(list)
        for r in members:
            levels[_rev_key(r["revision"])].append(r)
        order = sorted(levels)
        for i, k in enumerate(order):
            nxt = None
            if i + 1 < len(order):
                held = sorted(levels[order[i + 1]], key=lambda r: (not _reviewed(conn, r["document_id"]), r["document_id"]))
                nxt = held[0]["document_id"]
            for r in levels[k]:
                wanted[r["document_id"]] = nxt
    changes: list[tuple[str, str | None, str | None]] = []
    for r in rows:
        now, new = r["superseded_by"], wanted.get(r["document_id"])
        if now != new and _readers(conn, r["document_id"], LINK_FIELD, now):
            changes.append((r["document_id"], now, new))
    if write and changes:
        with conn:
            for doc_id, old, new in changes:
                conn.execute("UPDATE document_classification SET superseded_by = ? WHERE document_id = ?", (new, doc_id))
                _history(conn, doc_id, LINK_FIELD, old, new, READER, None)
    return changes


def settle(conn, document_id: str, *, numbers=()) -> list[tuple[str, str | None, str | None]]:
    """After a change to one document: relink its number and every number it carried before (`numbers`), and take back its own
    reader's link when it no longer belongs to a group (no number)."""
    row = conn.execute("SELECT document_number, superseded_by FROM document_classification WHERE document_id = ?",
                       (document_id,)).fetchone()
    changes: list = []
    keys: dict[str, str] = {}
    for n in (*(numbers or ()), row["document_number"] if row else None):
        if n and R.number_key(n):
            keys.setdefault(R.number_key(n), n)
    for n in keys.values():
        changes += relink(conn, n)
    row = conn.execute("SELECT document_number, superseded_by FROM document_classification WHERE document_id = ?",
                       (document_id,)).fetchone()
    if row and not row["document_number"] and row["superseded_by"] and _readers(conn, document_id, LINK_FIELD, row["superseded_by"]):
        with conn:
            conn.execute("UPDATE document_classification SET superseded_by = NULL WHERE document_id = ?", (document_id,))
            _history(conn, document_id, LINK_FIELD, row["superseded_by"], None, READER, None)
        changes.append((document_id, row["superseded_by"], None))
    return changes


# ------------------------------------------------------------------ a person's change, and a role that changes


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
    field again. A value equal to the one held changes nothing; clearing a field whose
    value was only shown is recorded once, so it is not shown again. A changed number or revision settles the links of both numbers."""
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
        row = dict(conn.execute("SELECT * FROM document_classification WHERE document_id = ?", (document_id,)).fetchone())
        old = None if _blank(row[column]) else row[column]
        # a contract or a standard: the page may SHOW a value it does not store (`document_register_shown`), so clearing the empty
        # field is still a choice, recorded once. On any other paper it changes nothing, as before.
        cleared = (value is None and name in (*document_register_shown.FIELDS, "discipline") and not _set_by_person(conn, document_id, column)
                   and row["document_role"] in ("CONTRACT_DOCUMENT", "COMPANY_STANDARD"))
        if old == value and not cleared:
            return {"document_id": document_id, "field": name, "value": value, "changed": False}
        evidence = _evidence(row["register_evidence"])
        evidence[column] = {"read": value is not None, "where": R.WHERE_BY_HAND, "why": None if value else "cleared by hand"}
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
        settle(conn, document_id, numbers=(row["document_number"],))
    return {"document_id": document_id, "field": name, "value": value, "changed": True}


def record_person_changes(conn, document_id: str, before: dict | None, user_id: str | None) -> list[str]:
    """INSIDE a caller's transaction (`classification.confirm`, the classification form): one history row per register column the
    person's form changed, cleared included, so the reader never puts back what a person took out. Returns the columns changed.
    GUARDED (review A of #2094): it runs inside a savepoint, and any error rolls back only its own rows and is logged by type, so the
    administrator's save is never lost because of the register. It records ALSO with the register switched off: a value a person
    cleared while it was off stays cleared when it is switched back on (the reader would otherwise fill it again)."""
    try:
        conn.execute("SAVEPOINT register_history")
        changed = _record_person_changes(conn, document_id, before, user_id)
        conn.execute("RELEASE SAVEPOINT register_history")
        return changed
    except Exception as exc:  # noqa: BLE001 - the form's save stands; logged by type only
        try:
            conn.execute("ROLLBACK TO SAVEPOINT register_history")
            conn.execute("RELEASE SAVEPOINT register_history")
        except sqlite3.Error as undo:
            log.warning("register: undoing the history rows failed for %s (%s)", document_id, type(undo).__name__)
        log.warning("register: recording a form save failed for %s (%s)", document_id, type(exc).__name__)
        return []


def _record_person_changes(conn, document_id: str, before: dict | None, user_id: str | None) -> list[str]:
    after = conn.execute("SELECT * FROM document_classification WHERE document_id = ?", (document_id,)).fetchone()
    if after is None:
        return []
    after, before = dict(after), dict(before or {})
    changed = []
    evidence = _evidence(after.get("register_evidence"))
    for column in TRACKED:
        old = None if _blank(before.get(column)) else before.get(column)
        new = None if _blank(after.get(column)) else after.get(column)
        if old != new:
            _history(conn, document_id, column, old, new, PERSON, user_id)
            changed.append(column)
            if column != LINK_FIELD:
                evidence[column] = {"read": new is not None, "where": R.WHERE_BY_HAND, "why": None if new else "cleared by hand"}
    if changed:
        conn.execute("UPDATE document_classification SET register_evidence = ? WHERE document_id = ?",
                     (json.dumps(evidence), document_id))
    return changed


def after_person_change(document_id: str, before: dict | None) -> None:
    """After the classification form saved: settle the links of the old and the new number, and apply a role change."""
    from . import admin_only_papers

    admin_only_papers.on_indexed(document_id)
    if not enabled():
        return
    try:
        from .db import connect

        conn = connect()
        before = dict(before or {})
        if (before.get("document_role") or None) != _role(conn, document_id):
            on_role_changed(document_id)
        settle(conn, document_id, numbers=(before.get("document_number"),))
    except Exception as exc:  # noqa: BLE001 - the form's save stands; the next reading settles the links; logged by type only
        log.warning("register: settling after a form save failed for %s (%s)", document_id, type(exc).__name__)


def _role(conn, document_id: str) -> str | None:
    row = conn.execute("SELECT document_role FROM document_classification WHERE document_id = ?", (document_id,)).fetchone()
    return (row["document_role"] if row else None) or None


def on_role_changed(document_id: str) -> None:
    """A document that became a contract or a (possible) rule book: the review's own fields the READER wrote are taken back (only
    while they still hold the reader's value; a person's value stays), and its revision links are settled (a standard is never
    linked here). Never raises: logged by type only."""
    if not enabled():
        return
    try:
        from .db import connect

        conn = connect()
        doc = conn.execute("SELECT filename FROM documents WHERE id = ?", (document_id,)).fetchone()
        cur = conn.execute("SELECT * FROM document_classification WHERE document_id = ?", (document_id,)).fetchone()
        if doc is None or cur is None:
            return
        current = dict(cur)
        if protected(conn, document_id, doc["filename"], current) is None:
            settle(conn, document_id)
            return
        number = current.get("document_number")
        with conn:
            for column in sorted(OWN_COLUMNS):
                held = current.get(column)
                if not _blank(held) and _readers(conn, document_id, column, held):
                    conn.execute(f"UPDATE document_classification SET {column} = NULL WHERE document_id = ?", (document_id,))
                    if column == "discipline":
                        conn.execute("UPDATE document_classification SET discipline_canonical = NULL WHERE document_id = ?",
                                     (document_id,))
                    _history(conn, document_id, column, held, None, READER, None)
        settle(conn, document_id, numbers=(number,))
    except Exception as exc:  # noqa: BLE001 - a role change must never fail because of the register; logged by type only
        log.warning("register: settling a role change failed for %s (%s)", document_id, type(exc).__name__)


def history(document_id: str, readable: frozenset[str] | None = None) -> list[dict]:
    """Every change of the document's register fields, oldest first: field, was, now, who (a person's name, or the register
    reader), when. A revision link names another document by id: one the person may not open (`readable`) is never named."""
    from .db import connect

    columns = {c: n for n, c in R.FIELDS.items()} | {LINK_FIELD: "revision link"}
    rows = connect().execute(
        "SELECT h.field, h.old_value, h.new_value, h.source, h.changed_by, h.changed_at,"
        " COALESCE(NULLIF(u.display_name, ''), 'an editor') AS person"
        " FROM document_field_history h LEFT JOIN users u ON u.id = h.changed_by"
        " WHERE h.document_id = ? ORDER BY h.id",
        (document_id,),
    ).fetchall()

    def link(value):
        if value is None or readable is None or value in readable:
            return value
        return HIDDEN_LINK

    out = []
    for r in rows:
        name = columns.get(r["field"], r["field"])
        old, new = r["old_value"], r["new_value"]
        if name == "type":
            old, new = R.label_of(old), R.label_of(new)
        if r["field"] == LINK_FIELD:
            old, new = link(old), link(new)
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


def _read_now(document_id: str, when: str, only: frozenset[str] | None = None) -> None:
    if not enabled():
        return
    try:
        from .db import connect

        fill(connect(), document_id, write=True, only=only)
    except Exception as exc:  # noqa: BLE001 - advice must never fail an upload or a ready document; logged by type only
        log.warning("register reading at %s failed for %s (%s)", when, document_id, type(exc).__name__)


def on_upload(document_id: str) -> None:
    """At upload, before any page is read: what the FILE NAME says, of the register's OWN columns only (type, status): the shared
    columns (number, title, revision, discipline) are left to the readers that run after the pages (the submittal reader first,
    then this reader at the end), so nothing here pre-empts them. A scan that never gives text is read in full when it ends
    without searchable content (`ingest`). Never raises."""
    _read_now(document_id, "upload", REGISTER_OWN)


def on_indexed(document_id: str) -> None:
    """The ingestion worker's hook when a document is ready: the first page fills what is still empty. Never raises."""
    _read_now(document_id, "ingestion")
