"""References to OTHER documents in what a route returns, kept to the ones the caller may open (CLAUDE.md rule 5).

A row the caller may read can still point at a document they may not: the paper that replaced it (`superseded_by`), or a
rule book its review used (`standard_document_id` and its name in a run's stored outcome). Such a pointer is an id or a
name of a document outside the caller's grants, so it is COUNTED, NEVER NAMED: the id goes, the name goes, and what stays
says how many ("1 rule book you cannot open", "replaced by a document you cannot open").

ONE RULE, the one `review.withhold_unreadable_standards` uses for findings: a reference is hidden when it names a document
that EXISTS and is not in the caller's `allowed_document_ids` (an intersection with the grants, never a union). A pointer
to a document that no longer exists names nothing and is left as it was. `allowed_document_ids=None` means no scoping.
"""

from __future__ import annotations

import copy
import json

from .db import connect

#: what a hidden rule book is called where its name stood
BOOK_HIDDEN = "a rule book you cannot open"
#: the key every hidden rule book of a per-standard dict is counted under (never a document id)
HIDDEN_KEY = "not_readable"
#: the name fields of an entry that carries `standard_document_id`
_NAME_KEYS = (
    "standard_name",
    "standard",
    "label",
    "filename",
    "standard_filename",
    "title",
)
#: lists of an entry that quote the hidden book (its clause numbers, tables, pages, table labels)
_EMPTIED = ("clauses", "clauses_not_found", "tables", "pages", "examples")


def books_word(n: int) -> str:
    return f"{n} rule book{'s' if n != 1 else ''} you cannot open"


def hidden(document_ids, allowed_document_ids) -> frozenset[str]:
    """Of `document_ids`, the ones that name an existing document the caller may NOT open."""
    if allowed_document_ids is None:
        return frozenset()
    outside = sorted(
        {str(d) for d in (document_ids or ()) if d} - set(allowed_document_ids)
    )
    if not outside:
        return frozenset()
    found: set[str] = set()
    conn = connect()
    for start in range(0, len(outside), 500):
        chunk = outside[start : start + 500]
        marks = ",".join("?" * len(chunk))
        found.update(
            r["id"]
            for r in conn.execute(
                f"SELECT id FROM documents WHERE id IN ({marks})", chunk
            )
        )
    return frozenset(found)


def readable(document_ids, allowed_document_ids) -> frozenset[str]:
    """Of `document_ids`, the ones the caller may name (a pointer to nothing included: it names no document)."""
    ids = frozenset(str(d) for d in (document_ids or ()) if d)
    return ids - hidden(ids, allowed_document_ids)


def hide_superseded(records: list[dict], allowed_document_ids) -> list[dict]:
    """In place: a `superseded_by` naming a document the caller may not open becomes null, and
    `superseded_by_unreadable` says the record WAS replaced, by a document they cannot open. Returns the list."""
    hid = hidden([r.get("superseded_by") for r in records if r], allowed_document_ids)
    for record in records:
        if not record or "superseded_by" not in record:
            continue
        unreadable = record.get("superseded_by") in hid
        if unreadable:
            record["superseded_by"] = None
        record["superseded_by_unreadable"] = unreadable
    return records


def _ids_in(value, out: set[str]) -> None:
    if isinstance(value, dict):
        sid = value.get("standard_document_id")
        if isinstance(sid, str) and sid:
            out.add(sid)
        for v in value.values():
            _ids_in(v, out)
    elif isinstance(value, list):
        for v in value:
            _ids_in(v, out)


def _by_standard_dicts(outcome: dict) -> list[dict]:
    """The per-standard dicts KEYED by a standard's id in a stored outcome."""
    checks = (outcome.get("requirement_split") or {}).get("clause_checks") or {}
    by = checks.get("by_standard") if isinstance(checks, dict) else None
    return [by] if isinstance(by, dict) else []


def _hide_entries(value, hid: frozenset[str], names: set[str]) -> None:
    if isinstance(value, dict):
        if value.get("standard_document_id") in hid:
            for key in _NAME_KEYS:
                if isinstance(value.get(key), str):
                    names.add(value[key])
                    value[key] = BOOK_HIDDEN
            for key in _EMPTIED:
                if isinstance(value.get(key), list):
                    value[key] = []
            value["standard_document_id"] = None
            value["standard_withheld"] = True
        for v in value.values():
            _hide_entries(v, hid, names)
    elif isinstance(value, list):
        for v in value:
            _hide_entries(v, hid, names)


def _scrub(value, names: list[str]):
    if isinstance(value, str):
        for name in names:
            value = value.replace(name, BOOK_HIDDEN)
        return value
    if isinstance(value, dict):
        return {k: _scrub(v, names) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, names) for v in value]
    return value


def outcome_for(outcome: dict | None, allowed_document_ids) -> dict | None:
    """A run's stored outcome as THIS caller may see it: every rule book they may not open loses its id and its name
    (also inside the sentences that named it), its clause numbers, tables and pages; per-standard counts keyed by a
    hidden book's id are added up under one key; `rule_books_not_readable` counts the books hidden. Counts of points,
    requirements and table values are unchanged. The stored outcome is never changed (a copy is returned)."""
    if not isinstance(outcome, dict) or not outcome or allowed_document_ids is None:
        return outcome
    ids: set[str] = set()
    _ids_in(outcome, ids)
    for by in _by_standard_dicts(outcome):
        ids.update(k for k in by if isinstance(k, str))
    hid = hidden(ids, allowed_document_ids)
    if not hid:
        return outcome
    out = copy.deepcopy(outcome)
    names: set[str] = set()
    _hide_entries(out, hid, names)
    for by in _by_standard_dicts(out):
        merged: dict = {}
        for key in [k for k in by if k in hid]:
            entry = by.pop(key)
            if isinstance(entry, dict):
                if isinstance(entry.get("label"), str):
                    names.add(entry["label"])
                for k, v in entry.items():
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        merged[k] = merged.get(k, 0) + v
            merged["books"] = merged.get("books", 0) + 1
        if merged:
            merged["label"] = books_word(merged["books"])
            by[HIDDEN_KEY] = merged
    marks = ",".join("?" * len(hid))
    for row in connect().execute(
        f"SELECT filename, display_name FROM documents WHERE id IN ({marks})",
        sorted(hid),
    ):
        names.update(v for v in (row["filename"], row["display_name"]) if v)
    names.discard(BOOK_HIDDEN)
    # longest first, so a name that holds a shorter one is replaced whole; a name of 1-2 characters is no name
    out = _scrub(
        out, sorted((n for n in names if len(n.strip()) > 2), key=len, reverse=True)
    )
    out["rule_books_not_readable"] = len(hid)
    return out


def run_row(run: dict, allowed_document_ids) -> dict:
    """A review run row as THIS caller may see it (`submittal_review.get_review_run` / `list_review_runs`): its stored
    outcome through `outcome_for`, so every reader of the row (`comparison.run_outcome` included) gets it so. In place."""
    raw = run.get("outcome_json")
    if (
        not isinstance(raw, str)
        or allowed_document_ids is None
        or "standard_document_id" not in raw
        and "by_standard" not in raw
    ):
        return run
    try:
        outcome = json.loads(raw)
    except ValueError:
        return run
    shown = outcome_for(outcome, allowed_document_ids)
    if shown is not outcome:
        run["outcome_json"] = json.dumps(shown)
    return run
