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

import contextlib
import json
import re
import sqlite3

from .db import connect

#: what a hidden rule book is called where its name stood
BOOK_HIDDEN = "a rule book you cannot open"
#: the key every hidden rule book of a per-standard dict is counted under (never a document id)
HIDDEN_KEY = "not_readable"
#: what stands where items were removed, counted
ITEMS_HIDDEN = "{n} item(s) not shown: they rest on rule books you cannot open"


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


def _compact(text) -> str:
    return re.sub(r"[^0-9a-z]", "", str(text).lower())


def _keys(*names) -> set[str]:
    """A name's exact spellings: letters and digits only, with and without its file extension."""
    out: set[str] = set()
    for name in names:
        if isinstance(name, str) and name.strip():
            for one in (name, re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name.strip())):
                if key := _compact(one):
                    out.add(key)
    return out


_NARROW: list = []  # [(db path, the caller's id set, narrow)]: one answer per request's id set (the same object)


def narrow(allowed_document_ids) -> bool:
    """True when the caller may not open every document of the library (held-out and unfiled ones aside)."""
    from . import access
    from .config import settings

    if allowed_document_ids is None:
        return False
    for path, ids, answer in _NARROW:
        if ids is allowed_document_ids and path == str(settings.db_path):
            return answer
    answer = not access.unrestricted_scope().allowed_document_ids <= set(
        allowed_document_ids
    )
    _NARROW[:] = [(str(settings.db_path), allowed_document_ids, answer)]
    return answer


#: where an outcome stores book ids (a key, the dicts keyed by book id, the lists of book ids or names)
_ID_KEYS = ("standard_document_id",)
_NAME_FIELDS = ("standard_document_id", "standard_name", "standard", "rule_book")


def _book_list(key) -> bool:
    return isinstance(key, str) and ("standard" in key or "book" in key)


def _candidates(value, out: set[str], names: set[str], key=None) -> None:
    """Book ids (an id field, a key of a per-standard dict, an item of a list of standards) and book NAMES (a name
    field, an item of a list of standards) a stored outcome holds."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k in _ID_KEYS and isinstance(v, str):
                out.add(v)
            elif k in _NAME_FIELDS and isinstance(v, str):
                names.add(v)
            if key == "by_standard":
                out.add(str(k))
            _candidates(v, out, names, k)
    elif isinstance(value, list):
        for v in value:
            if isinstance(v, str) and _book_list(key):
                out.add(v)
                names.add(v)
            _candidates(v, out, names, key)


#: what stands where AI or run-level free text was written while a rule book the caller may not open was in the run
TEXT_HIDDEN = "Not shown: written using a rule book you cannot open."
#: the keys whose value is free text whatever its length
_PROSE_KEYS = frozenset({"reason", "details", "detail", "line", "note", "plain", "sentence", "text", "quote",
                         "requirement", "comment", "summary", "explanation", "why", "message", "clause_quote",
                         "paper_quote", "rationale", "ai_rationale", "finding", "words", "recommended_reason",
                         "recommended_details", "failure_reason"})  # fmt: skip


def _prose(key, value: str) -> bool:
    return key in _PROSE_KEYS or len(value.split()) >= 4


class Books:
    """The CLOSED set of rule books ONE run used (its applicable standards, the ids its outcome and its rules store, the
    books it names by exact file name or number), as one caller may see them.

    STRUCTURED fields (a book's id, name, clause, quote) are attributed by ID; with no id, by EXACT equality of a name
    with a name of a book of this set (a readable book's name wins). A hidden id, or (narrow caller) an id that is no
    book of the run, is withheld. FREE TEXT is never searched for names to decide what to show: an item resting on a
    hidden book goes whole, and when the run has ANY book hidden from the caller, every free-text value that is not
    inside an item resting on a readable book is replaced by `TEXT_HIDDEN`. A book outside the run's set named in text
    is not hidden: the reviewer reads only the run's books, so such a name comes from the readable paper (a stated
    boundary). Nothing changes for a caller who may open every book of the run."""

    def __init__(self, books: dict[str, set[str]], allowed, is_narrow: bool):
        allowed = set(allowed)
        self.readable = frozenset(b for b in books if b in allowed)
        self.hidden = frozenset(b for b in books if b not in allowed)
        self.narrow = is_narrow
        self.shown_names = set().union(*(books[b] for b in self.readable)) if self.readable else set()
        hidden_names = set().union(*(books[b] for b in self.hidden)) if self.hidden else set()
        self.hidden_names = hidden_names - self.shown_names
        self.removed = 0

    @property
    def active(self) -> bool:
        return bool(self.hidden)

    def keep(self, document_id=None, *names) -> bool:
        """Show a structured item: its id is a readable book of the run; with no id, its name is not a hidden book's."""
        ids = [document_id] if isinstance(document_id, str) and document_id else []
        if ids:
            if ids[0] in self.hidden:
                return False
            return ids[0] in self.readable or not self.narrow
        for name in names:
            keys = _keys(name) if isinstance(name, str) else set()
            if keys & self.shown_names:
                return True
            if keys & self.hidden_names:
                return False
        return True

    def keep_line(self, ids=(), names=()) -> bool:
        """An agent line or rule: no id of it hidden or (narrow caller) unknown to the run, no name of it a hidden book's."""
        for i in ids:
            if isinstance(i, str) and i and not self.keep(i):
                return False
        return all(self.keep(None, n) for n in names)

    def keep_item(self, item, key=None) -> bool:
        if isinstance(item, dict):
            if item.get("standard_withheld"):
                return True
            if any(k in item for k in _NAME_FIELDS):
                return self.keep(item.get("standard_document_id"), *(item.get(k) for k in _NAME_FIELDS[1:]))
            return True
        if isinstance(item, str) and _book_list(key):
            return self.keep(item if item in self.readable | self.hidden else None, item)
        return True

    def _text(self, key, value: str, trusted: bool):
        if value in self.hidden:
            self.removed += 1
            return None
        if self.hidden and not trusted and _prose(key, value):
            self.removed += 1
            return TEXT_HIDDEN
        return value

    def walk(self, value, key=None, trusted: bool = False):
        if isinstance(value, dict):
            if any(k in value for k in _NAME_FIELDS) or value.get("standard_withheld"):
                trusted = self.keep_item(value)  # an item resting on a readable book keeps its own words
            elif isinstance(value.get("standards"), list) and value["standards"]:
                trusted = all(isinstance(x, dict) and self.keep_item(x) for x in value["standards"])
            out = {}
            for k, v in value.items():
                if k in self.hidden:
                    self.removed += 1
                elif isinstance(v, dict) and not self.keep_item(v):
                    out[k] = None
                    self.removed += 1
                else:
                    out[k] = self.walk(v, k, trusted)
            return out
        if isinstance(value, list):
            kept = []
            for item in value:
                if self.keep_item(item, key):
                    kept.append(self.walk(item, key, trusted))
                else:
                    self.removed += 1
            return kept
        if isinstance(value, str):
            return self._text(key, value, trusted)
        return value


def _chunks(values: list, size: int = 300):
    for start in range(0, len(values), size):
        chunk = values[start : start + size]
        yield chunk, ",".join("?" * len(chunk))


def books_of_runs(
    runs: dict[str, dict | None], allowed_document_ids
) -> dict[str, Books]:
    """{run id: its closed set of books for this caller} for many runs in four queries in all (a list of runs reads
    them once, not once per run). `runs`: run id -> its stored outcome (or None). Empty when not scoped."""
    if allowed_document_ids is None or not runs:
        return {}
    conn = connect()
    per_run: dict[str, set[str]] = {r: set() for r in runs}
    named: dict[str, set[str]] = {r: set() for r in runs}
    for run_id, outcome in runs.items():
        _candidates(outcome or {}, per_run[run_id], named[run_id])
    run_ids = [r for r in runs if r]
    for chunk, marks in _chunks(run_ids):
        for r in conn.execute(
            "SELECT review_run_id, standard_document_id FROM review_applicable_standards"
            f" WHERE review_run_id IN ({marks})",
            chunk,
        ):
            per_run[r[0]].add(r[1])
    aliases: dict[str, set[str]] = {}
    try:
        for chunk, marks in _chunks(run_ids):
            for r in conn.execute(
                "SELECT DISTINCT run_id, standard_document_id, rule_book FROM agent_review_rule"
                f" WHERE run_id IN ({marks}) AND standard_document_id IS NOT NULL",
                chunk,
            ):
                per_run[r[0]].add(r[1])
                aliases.setdefault(r[1], set()).update(_keys(r[2]))
    except sqlite3.Error:  # no AI-reviewer tables on this database
        pass
    # a book an outcome names only by its file name or number (a book not checked): its id, by EXACT equality
    by_name: dict[str, set[str]] = {}
    for chunk, marks in _chunks(
        sorted({n for ns in named.values() for n in ns if 0 < len(n) < 300})
    ):
        for r in conn.execute(
            "SELECT d.id, d.filename, d.display_name, c.document_number FROM documents d"
            " LEFT JOIN document_classification c ON c.document_id = d.id"
            f" WHERE d.filename IN ({marks}) OR d.display_name IN ({marks}) OR c.document_number IN ({marks})",
            chunk * 3,
        ):
            for value in (r["filename"], r["display_name"], r["document_number"]):
                by_name.setdefault(value, set()).add(r["id"])
    for run_id, names in named.items():
        for n in names:
            per_run[run_id].update(by_name.get(n, ()))
    keys: dict[str, set[str]] = {}
    every = sorted(
        {
            i
            for ids in per_run.values()
            for i in ids
            if isinstance(i, str) and 0 < len(i) < 200
        }
    )
    for chunk, marks in _chunks(every):
        for r in conn.execute(
            "SELECT d.id, d.filename, d.display_name, c.document_number FROM documents d"
            f" LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id IN ({marks})",
            chunk,
        ):
            keys[r["id"]] = _keys(
                r["filename"], r["display_name"], r["document_number"]
            ) | aliases.get(r["id"], set())
    is_narrow = narrow(allowed_document_ids)
    return {run_id: Books({i: keys[i] for i in ids if i in keys}, allowed_document_ids, is_narrow)
            for run_id, ids in per_run.items()}  # fmt: skip


def run_books(
    review_run_id: str | None, allowed_document_ids, outcome: dict | None = None
) -> Books | None:
    """One run's closed set of books for this caller (`books_of_runs`); None when not scoped."""
    return books_of_runs({review_run_id or "": outcome}, allowed_document_ids).get(
        review_run_id or ""
    )


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n != 1 else ''}"


def _fold_tables(lines: list, b: Books) -> list:
    """`table_values_not_compared`: every hidden book's line folded into ONE summed line, no reasons, no tables."""
    kept, count, tables, books = [], 0, 0, 0
    for line in lines:
        if isinstance(line, dict) and not b.keep_item(line):
            count += int(line.get("count") or 0)
            tables += int(line.get("table_count") or 0)
            books += 1
        else:
            kept.append(line)
    if books:
        kept.append({
            "standard_document_id": None, "standard_name": books_word(books), "count": count, "table_count": tables,
            "reasons": {}, "tables": [], "standard_withheld": True,
            "line": f"{_plural(count, 'table value')} in {books_word(books)} not compared",
        })  # fmt: skip
    return kept


def _fold_not_applied(lines: list, b: Books) -> list:
    """`requirements_not_applied`: the hidden books' share of every subject line folded into ONE summed line with no
    subject; a subject line left with readable books keeps them and says its new count."""
    kept, count, books = [], 0, 0
    for line in lines:
        if not isinstance(line, dict):
            kept.append(line)
            continue
        mine = [s for s in line.get("standards") or [] if b.keep_item(s)]
        gone = [s for s in line.get("standards") or [] if not b.keep_item(s)]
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
            "subject": None, "submittal_equipment": None, "count": count, "standard_withheld": True,
            "line": f"{_plural(count, 'requirement')} not applied from {books_word(books)}",
            "standards": [{"standard_document_id": None, "standard_name": books_word(books), "count": count,
                           "clauses": [], "standard_withheld": True}],
        })  # fmt: skip
    return kept


def _fold_by_standard(by: dict, b: Books) -> dict:
    """Clause checks per standard: a hidden book's counts summed under one key (a key that is no book is kept)."""
    merged: dict = {}
    out = {}
    for key, entry in by.items():
        label = entry.get("label") if isinstance(entry, dict) else None
        is_book = key in b.readable or key in b.hidden
        if (is_book and key in b.readable) or (
            not is_book and (not label or b.keep(None, label))
        ):
            out[key] = entry
            continue
        for k, v in entry.items() if isinstance(entry, dict) else ():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                merged[k] = merged.get(k, 0) + v
        merged["books"] = merged.get("books", 0) + 1
    if merged:
        out[HIDDEN_KEY] = {**merged, "label": books_word(merged["books"]), "standard_withheld": True}
    return out


def outcome_for(
    outcome: dict | None,
    allowed_document_ids,
    run_id: str | None = None,
    books: Books | None = None,
) -> dict | None:
    """A run's stored outcome as THIS caller may see it (`Books`): an item resting on a hidden book of the run goes
    WHOLE, and its free text is replaced by `TEXT_HIDDEN` unless it sits inside an item resting on a readable book.
    The two per-book lists and the clause checks per standard keep their counts, summed into one entry.
    `rule_books_not_readable` counts the run's hidden books, `items_not_shown` what was withheld. Untouched (the same
    object) for a caller who may open every book of the run. The stored outcome is never changed."""
    if not isinstance(outcome, dict) or not outcome:
        return outcome
    b = books or run_books(run_id, allowed_document_ids, outcome)
    if b is None or not b.active:
        return outcome
    out = dict(outcome)  # the walk below builds new lists and dicts; only the folded parts are copied first
    split = out.get("requirement_split")
    if isinstance(split, dict) and isinstance(split.get("clause_checks"), dict):
        out["requirement_split"] = {**split, "clause_checks": dict(split["clause_checks"])}
    if isinstance(out.get("table_values_not_compared"), list):
        out["table_values_not_compared"] = _fold_tables(
            out["table_values_not_compared"], b
        )
    if isinstance(out.get("requirements_not_applied"), list):
        out["requirements_not_applied"] = _fold_not_applied(
            out["requirements_not_applied"], b
        )
    checks = (out.get("requirement_split") or {}).get("clause_checks")
    if isinstance(checks, dict) and isinstance(checks.get("by_standard"), dict):
        checks["by_standard"] = _fold_by_standard(checks["by_standard"], b)
    out = b.walk(out)
    out["rule_books_not_readable"] = len(b.hidden)
    out["items_not_shown"] = b.removed
    if b.removed:
        out["items_not_shown_line"] = ITEMS_HIDDEN.format(n=b.removed)
    return out


def run_rows(runs: list[dict], allowed_document_ids) -> list[dict]:
    """Review run rows as THIS caller may see them (`submittal_review.get_review_run` / `list_review_runs`): each stored
    outcome through `outcome_for`, so every reader of a row (`comparison.run_outcome` included) gets it so. The books
    of every run are read together (`books_of_runs`). In place."""
    if allowed_document_ids is None or not runs:
        return runs
    if not narrow(allowed_document_ids) and not _any_hidden(allowed_document_ids):
        return runs  # the caller opens every document: nothing to hide
    parsed: dict[str, dict] = {}
    for run in runs:
        raw = run.get("outcome_json")
        if isinstance(raw, str) and raw:
            with contextlib.suppress(ValueError):
                parsed[run["id"]] = json.loads(raw)
    books = books_of_runs(
        {r["id"]: parsed.get(r["id"]) for r in runs}, allowed_document_ids
    )
    done: dict = {}  # the same stored outcome under the same books is shown the same way: worked out once
    for run in runs:
        outcome, b = parsed.get(run["id"]), books.get(run["id"])
        if outcome is None or b is None or not b.active:
            continue
        key = (run["outcome_json"], b.readable, b.hidden, b.narrow)
        if key not in done:
            shown = outcome_for(outcome, allowed_document_ids, run["id"], b)
            done[key] = None if shown is outcome else json.dumps(shown)
        if done[key] is not None:
            run["outcome_json"] = done[key]
    return runs


def _any_hidden(allowed_document_ids) -> bool:
    """A caller who is not narrow may still miss a held-out document; a run may have used it."""
    from . import access

    return bool(access._held_out() - set(allowed_document_ids))


def run_row(run: dict, allowed_document_ids) -> dict:
    """One run row (`run_rows`)."""
    return run_rows([run], allowed_document_ids)[0]


def _line_json(raw) -> dict:
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def agent_line_books(review_run_id: str, allowed_document_ids, rows) -> Books | None:
    """An AI-reviewer run's closed set of books, with the ids its stored lines carry (`agent_review_line.line_json`)."""
    lines = [_line_json(r["line_json"]) for r in rows]
    return run_books(review_run_id, allowed_document_ids, {"lines": lines})


def line_withheld(books: Books | None, line_json, rule_book) -> bool:
    """A stored AI-reviewer line rests on a book this caller may not open: its id (in its stored json), its book name
    by exact equality. The one test every agent route asks (lines, trace)."""
    if books is None or not books.active:
        return False
    line = _line_json(line_json)
    return not books.keep_line(ids=[line.get("standard_document_id")], names=[line.get("standard"), rule_book])


def withhold_text(value, key=None):
    """Run-level free text (a summary, a recommendation's words, an AI check's sentences) when a book of the run is
    hidden from the caller: every free-text value replaced by `TEXT_HIDDEN`, codes and numbers kept."""
    if isinstance(value, dict):
        return {k: withhold_text(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [withhold_text(v, key) for v in value]
    if isinstance(value, str) and _prose(key, value):
        return TEXT_HIDDEN
    return value
