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
import re

from .db import connect

#: what a hidden rule book is called where its name stood
BOOK_HIDDEN = "a rule book you cannot open"
#: the key every hidden rule book of a per-standard dict is counted under (never a document id)
HIDDEN_KEY = "not_readable"
#: what stands where a sentence (a reason, a detail, a line) named a book the caller may not open: the WHOLE sentence
#: goes, never a pattern edit inside it (another spelling or a quote would survive an edit)
LINE_HIDDEN = "Not shown: it names a rule book you cannot open."
#: a name of letters only shorter than this is too common a word to recognise a document by
_MIN_NAME = 12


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


def _norm(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


def _variants(*names) -> set[str]:
    """The spellings of a document's names that are matched: letters and digits only, with and without the extension."""
    out: set[str] = set()
    for name in names:
        if not isinstance(name, str) or not name.strip():
            continue
        for one in (name, re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name.strip())):
            n = _norm(one)
            # a name with letters AND digits is recognisable from 4 characters (API6D); a plain word only when long
            if len(n) >= _MIN_NAME or (len(n) >= 4 and re.search(r"\d", n) and re.search(r"[a-z]", n)):
                out.add(n)
    return out


def _unreadable_names(allowed_document_ids: frozenset[str]) -> dict[str, set[str]]:
    """{document id: its name spellings} of every document the caller may NOT open."""
    allowed = set(allowed_document_ids)
    return {
        r["id"]: _variants(r["filename"], r["display_name"], r["document_number"])
        for r in connect().execute(
            "SELECT d.id, d.filename, d.display_name, c.document_number FROM documents d"
            " LEFT JOIN document_classification c ON c.document_id = d.id"
        )
        if r["id"] not in allowed
    }


def _ids_in(value, out: set[str]) -> None:
    """Every string that can be a document id: dict keys, values and list items, at any depth."""
    if isinstance(value, dict):
        for k, v in value.items():
            out.add(str(k))
            _ids_in(v, out)
    elif isinstance(value, list):
        for v in value:
            _ids_in(v, out)
    elif isinstance(value, str) and len(value) < 100:
        out.add(value)


class _Hider:
    """Removes WHOLE what comes from or names a hidden book: list items, sentences, dict keys. Counts what it removed."""

    def __init__(self, hid: frozenset[str], names: set[str]):
        self.hid, self.names, self.removed = hid, names, 0

    def names_one(self, text: str) -> bool:
        if text in self.hid:
            return True
        flat = _norm(text)
        return any(n in flat for n in self.names)

    def _about(self, item) -> bool:
        """An item is about a hidden book when its id says so, or any of its own words (not a nested list) name one."""
        if isinstance(item, str):
            return self.names_one(item)
        if isinstance(item, dict):
            if item.get("standard_document_id") in self.hid or item.get("document_id") in self.hid:
                return True
            return any(isinstance(v, str) and self.names_one(v) for v in item.values())
        return False

    def walk(self, value):
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if k in self.hid:
                    self.removed += 1
                    continue
                if isinstance(v, str) and self.names_one(v):
                    out[k] = None if v in self.hid else LINE_HIDDEN
                    self.removed += 1
                    continue
                out[k] = self.walk(v)
            return out
        if isinstance(value, list):
            kept = []
            for item in value:
                if self._about(item):
                    self.removed += 1
                    continue
                kept.append(self.walk(item))
            return kept
        return value


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n != 1 else ''}"


def _fold_tables(lines: list, h: _Hider) -> list:
    """`table_values_not_compared`: every hidden book's line folded into ONE summed line, no reasons, no tables."""
    kept, count, tables, books = [], 0, 0, 0
    for line in lines:
        if isinstance(line, dict) and h._about(line):
            count += int(line.get("count") or 0)
            tables += int(line.get("table_count") or 0)
            books += 1
        else:
            kept.append(line)
    if books:
        kept.append({
            "standard_document_id": None, "standard_name": books_word(books), "count": count, "table_count": tables,
            "reasons": {}, "tables": [],
            "line": f"{_plural(count, 'table value')} in {books_word(books)} not compared",
        })  # fmt: skip
    return kept


def _fold_not_applied(lines: list, h: _Hider) -> list:
    """`requirements_not_applied`: the hidden books' share of every subject line folded into ONE summed line with no
    subject; a subject line left with readable books keeps them and says its new count."""
    kept, count, books = [], 0, 0
    for line in lines:
        if not isinstance(line, dict):
            kept.append(line)
            continue
        mine = [s for s in line.get("standards") or [] if not h._about(s)]
        gone = [s for s in line.get("standards") or [] if h._about(s)]
        if not gone:
            kept.append(line)
            continue
        hidden_n = sum(int(s.get("count") or 0) for s in gone if isinstance(s, dict))
        count, books = count + hidden_n, books + len(gone)
        if mine:
            n = max(int(line.get("count") or 0) - hidden_n, 0)
            kept.append({**line, "count": n, "standards": mine, "line": (
                f"{_plural(n, 'requirement')} not applied: they are about {line.get('subject')}, "
                f"this submittal is {line.get('submittal_equipment')}")})  # fmt: skip
    if books:
        kept.append({
            "subject": None, "submittal_equipment": None, "count": count,
            "line": f"{_plural(count, 'requirement')} not applied from {books_word(books)}",
            "standards": [{"standard_document_id": None, "standard_name": books_word(books), "count": count,
                           "clauses": []}],
        })  # fmt: skip
    return kept


def _fold_by_standard(by: dict, hid: frozenset[str]) -> dict:
    merged: dict = {}
    out = {}
    for key, entry in by.items():
        if key not in hid:
            out[key] = entry
            continue
        for k, v in (entry or {}).items() if isinstance(entry, dict) else ():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                merged[k] = merged.get(k, 0) + v
        merged["books"] = merged.get("books", 0) + 1
    if merged:
        out[HIDDEN_KEY] = {**merged, "label": books_word(merged["books"])}
    return out


def outcome_for(outcome: dict | None, allowed_document_ids, run_id: str | None = None) -> dict | None:
    """A run's stored outcome as THIS caller may see it. A book they may not open is found by its id (anywhere, also
    as a key or a list item), by the run's own list of applicable standards, and by any of its names in any spelling.
    Everything that comes from it or names it is removed WHOLE: a list item, a sentence (one fixed sentence stands in
    its place), a key. The two per-book lists and the clause checks per standard keep their counts, summed into one
    entry for the hidden books. `rule_books_not_readable` counts the books, `items_not_shown` what was removed. The
    stored outcome is never changed (a copy is returned)."""
    if not isinstance(outcome, dict) or not outcome or allowed_document_ids is None:
        return outcome
    unreadable = _unreadable_names(frozenset(allowed_document_ids))
    if not unreadable:
        return outcome
    ids: set[str] = set()
    _ids_in(outcome, ids)
    if run_id:
        ids.update(r[0] for r in connect().execute(
            "SELECT standard_document_id FROM review_applicable_standards WHERE review_run_id = ?", (run_id,)))
    hid = {i for i in ids if i in unreadable}
    flat = _norm(json.dumps(outcome, ensure_ascii=False))
    hid.update(d for d, names in unreadable.items() if any(n in flat for n in names))
    if not hid:
        return outcome
    hid = frozenset(hid)
    h = _Hider(hid, set().union(*(unreadable[d] for d in hid)))
    out = copy.deepcopy(outcome)
    if isinstance(out.get("table_values_not_compared"), list):
        out["table_values_not_compared"] = _fold_tables(out["table_values_not_compared"], h)
    if isinstance(out.get("requirements_not_applied"), list):
        out["requirements_not_applied"] = _fold_not_applied(out["requirements_not_applied"], h)
    checks = (out.get("requirement_split") or {}).get("clause_checks")
    if isinstance(checks, dict) and isinstance(checks.get("by_standard"), dict):
        checks["by_standard"] = _fold_by_standard(checks["by_standard"], hid)
    out = h.walk(out)
    out["rule_books_not_readable"] = len(hid)
    out["items_not_shown"] = h.removed
    return out


def run_row(run: dict, allowed_document_ids) -> dict:
    """A review run row as THIS caller may see it (`submittal_review.get_review_run` / `list_review_runs`): its stored
    outcome through `outcome_for`, so every reader of the row (`comparison.run_outcome` included) gets it so. In place."""
    raw = run.get("outcome_json")
    if not isinstance(raw, str) or allowed_document_ids is None:
        return run
    try:
        outcome = json.loads(raw)
    except ValueError:
        return run
    shown = outcome_for(outcome, allowed_document_ids, run.get("id"))
    if shown is not outcome:
        run["outcome_json"] = json.dumps(shown)
    return run


def names_hidden(allowed_document_ids):
    """A test for one row: `test(document_id, *names)` is true when the id, or any name in any spelling, is of a
    document the caller may not open. None when nothing is hidden (no scoping, or the caller opens every document)."""
    if allowed_document_ids is None:
        return None
    unreadable = _unreadable_names(frozenset(allowed_document_ids))
    if not unreadable:
        return None
    every = set().union(*unreadable.values())

    def test(document_id, *names) -> bool:
        if document_id and document_id in unreadable:
            return True
        return any(isinstance(n, str) and any(v in _norm(n) for v in every) for n in names)

    return test
