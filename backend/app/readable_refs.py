"""References to OTHER documents in what a route returns, kept to the ones the caller may open (CLAUDE.md rule 5).

Two shapes, one rule:
- A POINTER: a row the caller may read points at the paper that replaced it (`superseded_by`). A pointer outside the
  caller's grants is COUNTED, NEVER NAMED (`hide_superseded`: the id goes, a flag says it was replaced).
- THE RUN GATE: a review run is written from the rule books it used, and its findings, sheets, trace and summaries quote
  and paraphrase them. Hiding a book's words inside that text cannot be proven complete (REVIEW.md, #2216 and #2277: four
  review rounds each found a new spelling or table), so a NARROW caller (not admin, not unrestricted) who may not open
  EVERY document the run used gets the run's frame only: its id, paper, status, dates and counts, and `gate_line(n)`.
  Every content route of the run answers 403 with that line (`unreadable_book_gate` in main.py, by path, so a route
  added later under the same path is covered). What a run used (`run_hidden`) is read from every table that stores the
  run's content (`SOURCES`): every word of those columns that is a document id, and every value equal to a document's
  name. A name can only ADD to the set, never take away from it. Admins and callers who may open every such document
  see exactly what they saw before.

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


#: an id can stand alone or inside a longer word: both the hyphen-joined words and their parts are looked up
_TOKEN = re.compile(r"[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*")
_PART = re.compile(r"[A-Za-z0-9_]+")
_EXT = re.compile(r"\.(pdf|docx?|xlsx?|txt|md)$")

#: The line a gated run shows, everywhere it would have shown content.
GATE_LINE = (
    "This review used {n} rule book(s) you cannot open, so its findings are not shown. "
    "An administrator, or someone with access to those books, can open it."
)

#: Every table that stores a run's content, the column holding the run id, and the columns that can name a document (an id
#: or a name, plain or inside JSON). `tests/test_o14_unreadable_ids_hidden.py` fails on a table with a run id column that is
#: in neither this list nor `NOT_SCANNED`, so a new table is decided before it ships.
SOURCES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("review_runs", "id", ("outcome_json",)),
    ("review_applicable_standards", "review_run_id", ("standard_document_id",)),
    ("review_findings", "review_run_id", ("standard_document_id", "baseline_document_id", "citation_ids", "governing_sources")),
    ("agent_review_rule", "run_id", ("standard_document_id", "rule_book")),
    ("agent_review_line", "run_id", ("rule_book", "line_json", "trace_json")),
    ("agent_review_general", "run_id", ("requested_json", "project_json")),
    ("aim_runs", "run_id", ("books_json", "not_held_json", "unlisted_json", "identity_json", "references_json",
                            "listed_papers_json")),
    ("aim_lines", "run_id", ("book_document_id", "standard", "named_books_json")),
    ("review_shown_lists", "run_id", ("documents_json",)),
    ("review_claude_consent", "run_id", ("documents_json",)),
)

#: Columns read for ids only (an AI step's full prompt and answer: long, and every book named there is also named by id)
_IDS_ONLY = frozenset({"trace_json"})

#: Tables with a run id column that are NOT read, each with why: they hold the paper's own values, ids of other things, money
#: or timing, or they are not about a review run at all. Their rows are only shown through a run's content routes (gated).
NOT_SCANNED: dict[str, str] = {
    "jobs": "queue state of the run's job",
    "standard_requirements": "requirements of a rule book, keyed by the book, shown only through a run's routes",
    "submittal_facts": "values read from the paper itself",
    "review_scope_decisions": "requirement ids and decisions; requirement text is shown only through gated routes",
    "crs_comment_numbers": "comment numbering",
    "crs_ai_wording": "sheet wording, shown only through gated routes",
    "crs_ai_wording_runs": "wording step state",
    "review_run_traces": "timings, shown only through the gated trace route",
    "clause_check_drafts": "drafts shown only through gated routes",
    "model_call_metrics": "timing and token counts",
    "agent_review_run": "the run's counts and kind",
    "agent_review_line_before_general_20261112105908": "an old copy no route reads",
    "agent_review_missing_book": "names of books NOT held (no document)",
    "crs_ai_review": "sheet AI review, shown only through gated routes",
    "crs_ai_review_runs": "step state",
    "crs_ai_review_override": "engineer overrides, shown only through gated routes",
    "project_specification_run": "the project specification step's state",
    "crs_issue_decisions": "issue decisions, shown only through gated routes",
    "crs_issued_copies": "issued files, served only through gated routes",
    "review_engine_choice": "engine chosen",
    "crs_completeness": "counts",
    "standards_web_search": "public standard names searched online, not held documents",
    "clause_review_batches": "batch state",
    "aim_comment_decisions": "engineer decisions, shown only through gated routes",
    "aim_signoffs": "sign-off records",
    "aim_issued_copies": "issued files, served only through gated routes",
}


def gate_line(n: int) -> str:
    return GATE_LINE.format(n=n)


def is_narrow(scope) -> bool:
    """Admins and the unrestricted scope are never gated: they see what they saw before."""
    return not (getattr(scope, "unrestricted", False) or getattr(scope, "is_admin", False))


def _name_key(text: str) -> str:
    return _EXT.sub("", " ".join(str(text).split()).casefold())


def _hidden_documents(scope, conn) -> tuple[frozenset[str], dict[str, set[str]]]:
    """(ids, name key -> ids) of every existing document the caller may NOT open."""
    allowed = set(scope.allowed_document_ids or ()) | set(getattr(scope, "query_attachment_ids", None) or ())
    ids: set[str] = set()
    names: dict[str, set[str]] = {}
    for r in conn.execute("SELECT id, filename, display_name FROM documents"):
        if r["id"] in allowed:
            continue
        ids.add(r["id"])
        for name in (r["filename"], r["display_name"]):
            if name and str(name).strip():
                names.setdefault(_name_key(name), set()).add(r["id"])
    return frozenset(ids), names


def _strings(value):
    """Every string inside a stored value: the value itself, and each string inside it when it is JSON."""
    if value is None:
        return
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", "replace")
    if not isinstance(value, str):
        yield str(value)
        return
    yield value
    head = value.lstrip()[:1]
    if head in ("{", "[", '"'):
        try:
            parsed = json.loads(value)
        except ValueError:
            return
        stack = [parsed]
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                yield item
            elif isinstance(item, dict):
                stack.extend(item.keys())
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)


def _columns(conn, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def run_hidden(scope, run_ids, conn=None) -> dict[str, int]:
    """run id -> how many documents the caller may NOT open that the run used; only runs with one or more are keys.
    Empty for an admin or the unrestricted scope (`is_narrow`). Grouped: one query per source table for any number of runs."""
    run_ids = sorted({str(r) for r in (run_ids or ()) if r})
    if not run_ids or not is_narrow(scope):
        return {}
    conn = conn or connect()
    hid_ids, hid_names = _hidden_documents(scope, conn)
    if not hid_ids:
        return {}
    used: dict[str, set[str]] = {}
    hyphenated = any("-" in d for d in hid_ids)
    for table, run_col, cols in SOURCES:
        have = _columns(conn, table)
        if not have:
            continue  # the table was never made here: it holds nothing
        wanted = [c for c in cols if c in have]
        if run_col not in have or not wanted:
            continue
        select = ", ".join(wanted)
        for start in range(0, len(run_ids), 500):
            chunk = run_ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            rows = conn.execute(
                f"SELECT DISTINCT {run_col} AS rid, {select} FROM {table} WHERE {run_col} IN ({marks})", chunk
            )
            for row in rows:
                rid = row["rid"]
                for col in wanted:
                    value = row[col]
                    if value is None:
                        continue
                    raw = value.decode("utf-8", "replace") if isinstance(value, (bytes, bytearray)) else str(value)
                    found = hid_ids.intersection(_PART.findall(raw))
                    if hyphenated:
                        found |= hid_ids.intersection(_TOKEN.findall(raw))
                    if col not in _IDS_ONLY:
                        for text in _strings(raw):
                            key = _name_key(text) if len(text) <= 300 else ""
                            if key in hid_names:
                                found |= hid_names[key]
                    if found:
                        used.setdefault(rid, set()).update(found)
    return {rid: len(books) for rid, books in used.items() if books}


def _paper_of(conn, run_id: str) -> str | None:
    row = conn.execute("SELECT submittal_document_id AS p FROM review_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None and _columns(conn, "aim_runs"):
        row = conn.execute("SELECT paper_document_id AS p FROM aim_runs WHERE run_id = ?", (run_id,)).fetchone()
    return row["p"] if row else None


def run_gate(scope, run_id: str, conn=None) -> int:
    """How many unreadable documents gate this run for this caller; 0 when it is not gated, or when the caller may not read
    the run's paper at all (the route then answers its own 404, so the gate never says the run exists)."""
    if not run_id or not is_narrow(scope):
        return 0
    conn = conn or connect()
    paper = _paper_of(conn, run_id)
    if paper is None or paper not in (scope.allowed_document_ids or ()):
        return 0
    return run_hidden(scope, [run_id], conn).get(run_id, 0)


def paper_gate(scope, paper_id: str, conn=None) -> int:
    """A paper's own routes show its runs (history, points, sheets of the latest or a chosen run): gated when ANY run of the
    paper is gated (fail closed); the count is of distinct documents across those runs."""
    if not paper_id or not is_narrow(scope) or paper_id not in (scope.allowed_document_ids or ()):
        return 0
    conn = conn or connect()
    runs = [r["id"] for r in conn.execute("SELECT id FROM review_runs WHERE submittal_document_id = ?", (paper_id,))]
    if _columns(conn, "aim_runs"):
        runs += [r["run_id"] for r in conn.execute("SELECT run_id FROM aim_runs WHERE paper_document_id = ?", (paper_id,))]
    counts = run_hidden(scope, runs, conn)
    return max(counts.values()) if counts else 0


def finding_gate(scope, finding_id: str, conn=None) -> int:
    if not finding_id or not is_narrow(scope):
        return 0
    conn = conn or connect()
    with contextlib.suppress(sqlite3.OperationalError):
        row = conn.execute("SELECT review_run_id FROM review_findings WHERE id = ?", (finding_id,)).fetchone()
        if row and row["review_run_id"]:
            return run_gate(scope, row["review_run_id"], conn)
    return 0


def gated_runs(scope, conn=None) -> frozenset[str]:
    """Every run of a paper this caller may read that is gated for them (findings lists outside one run leave these out)."""
    if not is_narrow(scope) or not scope.allowed_document_ids:
        return frozenset()
    conn = conn or connect()
    papers = sorted(scope.allowed_document_ids)
    runs: list[str] = []
    for start in range(0, len(papers), 500):
        chunk = papers[start : start + 500]
        marks = ",".join("?" * len(chunk))
        runs += [r["id"] for r in conn.execute(f"SELECT id FROM review_runs WHERE submittal_document_id IN ({marks})", chunk)]
        if _columns(conn, "aim_runs"):
            runs += [r["run_id"] for r in conn.execute(
                f"SELECT run_id FROM aim_runs WHERE paper_document_id IN ({marks})", chunk)]
    return frozenset(run_hidden(scope, runs, conn))


_RUN_PATH = re.compile(r"^/api/reviews/runs/([^/]+)/.+")
_FINDING_PATH = re.compile(r"^/api/reviews/findings/([^/]+)(?:/.*)?$")
_PAPER_PATH = re.compile(r"^/api/reviews/papers/([^/]+)/.+")


def request_gate(scope, path: str, query: dict) -> int:
    """The gate for one request by its path and query (`main.unreadable_book_gate`): every route under a run, a finding or
    a paper, and any review route asked about one run (`review_run_id` / `run_id`). 0 = not gated."""
    if not path.startswith("/api/reviews/") or not is_narrow(scope):
        return 0
    conn = connect()
    n = 0
    m = _RUN_PATH.match(path)
    if m:
        n = max(n, run_gate(scope, m.group(1), conn))
    m = _FINDING_PATH.match(path)
    if m:
        n = max(n, finding_gate(scope, m.group(1), conn))
    m = _PAPER_PATH.match(path)
    if m:
        n = max(n, paper_gate(scope, m.group(1), conn))
    for key in ("review_run_id", "run_id"):
        value = query.get(key)
        if value:
            n = max(n, run_gate(scope, value, conn))
    return n


#: What a gated row keeps: its frame and counts, nothing written from the books.
_FRAME = ("review_run_id", "submittal_document_id", "submittal_filename", "method", "status", "created_at", "completed_at",
          "findings_total", "by_status", "general_counts", "engine", "engine_words", "face", "job")


def gated_row(row: dict, n: int) -> dict:
    """A run row reduced to its frame, with the count and the line."""
    out = {k: row[k] for k in _FRAME if k in row}
    out["rule_books_not_readable"] = n
    out["not_shown"] = gate_line(n)
    return out
