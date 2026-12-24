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
    ("aim_issues", "run_id", ("book_document_id", "source_document_id")),
    # CRS Round 2: the earlier revision whose comments a later run carries, and the books those comments cite
    ("aim_round2_runs", "run_id", ("earlier_document_id",)),
    ("aim_round2_rows", "run_id", ("books_json",)),
    ("review_shown_lists", "run_id", ("documents_json",)),
    ("review_claude_consent", "run_id", ("documents_json",)),
    ("agent_review_role_read", "run_id", ("document_id",)),
)

#: Columns read for ids only (an AI step's full prompt and answer: long, and every book named there is also named by id)
_IDS_ONLY = frozenset({"trace_json"})

#: Tables with a run id column that are NOT read, each with why: they hold the paper's own values, ids of other things, money
#: or timing, or they are not about a review run at all. Their rows are only shown through a run's content routes (gated).
NOT_SCANNED: dict[str, str] = {
    "jobs": "queue state of the run's job",
    "tq_redraft_runs": ("a technical-query redraft run: its state, cap and the pressing administrator's caller record (ids only), "
                        "never served; the status route gives counts and query ids"),
    "tq_redraft_items": ("a technical-query redraft run (run_id is that run, not a review run): query ids and states only, "
                         "shown to administrators"),
    "standard_requirements": "requirements of a rule book, keyed by the book, shown only through a run's routes",
    "submittal_facts": "values read from the paper itself",
    "review_scope_decisions": "requirement ids and decisions; requirement text is shown only through gated routes",
    "crs_comment_numbers": ("CONTENT: comments carried from run to run (first_/last_review_run_id); a comment written on a "
                            "gated run is withheld and counted on every sheet (`records_from_gated_runs`)"),
    "review_code_open_points": "counts of undecided points (numbers only)",
    "agent_review_role": "each role's state, engine, calls and money (its documents are in agent_review_role_read, read)",
    "agent_review_role_call": "each call's state, model and size (its documents are in agent_review_role_read, read)",
    "rule_finish_step": "the rule approval steps' own runs, not review runs",
    "agent_review_answer": ("cache of AI answers (from_run_id), read only by the review worker; a reused answer is written "
                            "into the new run's lines, which are read"),
    "agent_review_answer_run": "a flag per run (fresh or reused)",
    "aim_checklists": ("saved checklists (made_by_run): listed to admins only; a run that reuses one is gated by the "
                       "checklist's books too (joined in `run_hidden`)"),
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
    "aim_issue_links": "which line of a run belongs to which issue, by whom and why; no route serves it, and the run's books"
                       " are read from aim_lines and aim_issues",
    "crs_issued_copies": "issued files: stored with the ids their comments rest on, served only after `copy_withheld`",
    "review_engine_choice": "engine chosen",
    "crs_completeness": "counts",
    "standards_web_search": "public standard names searched online, not held documents",
    "clause_review_batches": "batch state",
    "aim_comment_decisions": "engineer decisions, shown only through gated routes",
    "aim_signoffs": "sign-off records",
    "aim_issued_copies": "issued files, served only through gated routes",
    "record_seals": "seal records of runs (`sealed_access`): ids and dates only, never text",
}



def _fresh_database(empty):
    """A database without the documents or runs tables yet holds no run to gate (a fresh install, before its first
    upload): answer `empty`. Any other database error is raised."""
    import functools

    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except sqlite3.OperationalError as exc:
                if "no such table" not in str(exc):
                    raise
                return empty() if callable(empty) else empty
        return inner
    return wrap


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
    shown = ", display_name" if "display_name" in _columns(conn, "documents") else ""  # an older database has no display name
    for r in conn.execute(f"SELECT id, filename{shown} FROM documents"):
        if r["id"] in allowed:
            continue
        ids.add(r["id"])
        for name in (r["filename"], r["display_name"] if shown else None):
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


def _without_kept_out(raw: str) -> str:
    """A run's "not held" list without the names of books it was not given (`kept_out_books.is_kept_out`): the name is the paper's own citation
    and says no use. Only names are left out here; an id anywhere in the list still counts. Anything unreadable stays whole."""
    from .aim_review.kept_out_books import is_kept_out

    try:
        rows = json.loads(raw)
    except ValueError:
        return raw
    return json.dumps([r for r in rows if not is_kept_out(r)]) if isinstance(rows, list) else raw


def _columns(conn, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


#: Columns that hold one document id, and JSON keys that hold one or several.
_ID_COLUMNS = frozenset({"standard_document_id", "baseline_document_id", "book_document_id", "document_id"})
#: The shape of a document id this app gives (`upload.py`: "doc_" + 12 hex), found anywhere in stored text.
_ID_SHAPE = re.compile(r"\bdoc_[0-9a-f]{12}\b")


class _Gone:
    """The ids of documents that no longer exist: every id the app's delete recorded (`document_refs.record_document_deleted`,
    audit_events "document.deleted"), and every id of the app's own shape that is not in the library."""

    def __init__(self, conn, existing: frozenset[str]) -> None:
        self.existing = existing
        try:
            self.recorded = frozenset(r[0] for r in conn.execute(
                "SELECT resource_id FROM audit_events WHERE action = 'document.deleted'"))
        except sqlite3.OperationalError:
            self.recorded = frozenset()

    def __contains__(self, value: str) -> bool:
        return value not in self.existing and (value in self.recorded or bool(_ID_SHAPE.fullmatch(value)))


def _deleted_ids(col: str, raw: str, gone: _Gone) -> set[str]:
    """Ids of documents that NO LONGER EXIST, named by a run: a deleted rule book is not readable by anyone but an admin
    (fail closed). Found in an id column, under a JSON key naming document ids, or in the app's id shape anywhere."""
    out = {d for d in _ID_SHAPE.findall(raw) if d in gone}
    if col in _ID_COLUMNS:
        if raw and raw in gone:
            out.add(raw)
        return out
    if "document_id" in raw and raw.lstrip()[:1] in ("{", "["):
        try:
            stack = [json.loads(raw)]
        except ValueError:
            return out
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                for key, value in item.items():
                    if isinstance(key, str) and key.endswith(("document_id", "document_ids")):
                        for v in value if isinstance(value, list) else [value]:
                            if isinstance(v, str) and v and v in gone:
                                out.add(v)
                    stack.append(value)
            elif isinstance(item, list):
                stack.extend(item)
    return out


@_fresh_database(dict)
def run_hidden(scope, run_ids, conn=None, *, count_deleted: bool = True) -> dict[str, int]:
    """run id -> how many documents the caller may NOT open that the run used; only runs with one or more are keys.
    Empty for an admin or the unrestricted scope (`is_narrow`). Grouped: one query per source table for any number of runs.
    `count_deleted=False` leaves deleted documents out of the count (only `sealed_access.may_read` for a run's signing engineer)."""
    run_ids = sorted({str(r) for r in (run_ids or ()) if r})
    if not run_ids or not is_narrow(scope):
        return {}
    conn = conn or connect()
    from .aim_review.book_names import SOURCE_KEPT_OUT

    hid_ids, hid_names = _hidden_documents(scope, conn)
    existing = _Gone(conn, frozenset(r["id"] for r in conn.execute("SELECT id FROM documents")))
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
            # the line of a cited book the run was not given ("not available to this review") is no use of that book
            apart = " AND COALESCE(source, '') <> ?" if table == "aim_lines" and "source" in have else ""
            rows = conn.execute(
                f"SELECT DISTINCT {run_col} AS rid, {select} FROM {table} WHERE {run_col} IN ({marks}){apart}",
                [*chunk, *([SOURCE_KEPT_OUT] if apart else [])],
            )
            for row in rows:
                rid = row["rid"]
                for col in wanted:
                    value = row[col]
                    if value is None:
                        continue
                    raw = value.decode("utf-8", "replace") if isinstance(value, (bytes, bytearray)) else str(value)
                    found = hid_ids.intersection(_PART.findall(raw))
                    if count_deleted:
                        found |= _deleted_ids(col, raw, existing)
                    if hyphenated:
                        found |= hid_ids.intersection(_TOKEN.findall(raw))
                    if col not in _IDS_ONLY:
                        for text in _strings(_without_kept_out(raw) if col == "not_held_json" else raw):
                            key = _name_key(text) if len(text) <= 300 else ""
                            if key in hid_names:
                                found |= hid_names[key]
                    if found:
                        used.setdefault(rid, set()).update(found)
    # a run that REUSED a saved checklist used that checklist's books, whatever its own rows say
    if _columns(conn, "aim_checklists") and _columns(conn, "aim_runs"):
        for start in range(0, len(run_ids), 500):
            chunk = run_ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            for row in conn.execute(
                "SELECT r.run_id AS rid, c.books_json FROM aim_runs r JOIN aim_checklists c"
                f" ON c.key = r.checklist_key AND c.sha256 = r.checklist_sha256 WHERE r.run_id IN ({marks})", chunk):
                found = hid_ids.intersection(_PART.findall(row["books_json"] or ""))
                if count_deleted:
                    found |= _deleted_ids("books_json", row["books_json"] or "", existing)
                if found:
                    used.setdefault(row["rid"], set()).update(found)
    return {rid: len(books) for rid, books in used.items() if books}


def _paper_of(conn, run_id: str) -> str | None:
    row = conn.execute("SELECT submittal_document_id AS p FROM review_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None and _columns(conn, "aim_runs"):
        row = conn.execute("SELECT paper_document_id AS p FROM aim_runs WHERE run_id = ?", (run_id,)).fetchone()
    return row["p"] if row else None


@_fresh_database(0)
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


@_fresh_database(0)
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


def finding_gate(scope, finding_id: str, conn=None, skip: frozenset = frozenset()) -> int:
    if not finding_id or not is_narrow(scope):
        return 0
    conn = conn or connect()
    with contextlib.suppress(sqlite3.OperationalError):
        row = conn.execute("SELECT review_run_id FROM review_findings WHERE id = ?", (finding_id,)).fetchone()
        if row and row["review_run_id"] and row["review_run_id"] not in skip:
            return run_gate(scope, row["review_run_id"], conn)
    return 0


class _Grants:
    """A caller known only by its grants (a reader that is handed `allowed_document_ids`, not the scope): narrow unless the
    grants are None (a script asked for no scoping). An admin seen only by grants is treated as its grants: fail closed."""

    unrestricted = False
    is_admin = False
    query_attachment_ids = frozenset()

    def __init__(self, allowed) -> None:
        self.allowed_document_ids = frozenset(allowed or ())


def _as_scope(who):
    if who is None:
        return None
    return who if hasattr(who, "allowed_document_ids") else _Grants(who)


@_fresh_database(frozenset)
def gated_runs(who, conn=None) -> frozenset[str]:
    """THE DATA-LEVEL RULE: every run of a paper this caller may read that is gated for them. `who` is the scope, or the
    grants alone (`_Grants`); None (no scoping asked) gates nothing. Every reader of run content outside the run's own
    routes leaves these runs out (`READERS`)."""
    scope = _as_scope(who)
    if scope is None or not is_narrow(scope) or not scope.allowed_document_ids:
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


def run_filter_sql(gated, column: str = "review_run_id") -> tuple[str, list]:
    """(" AND (...)", args): leaves out the rows of `gated` runs; ("", []) when there are none."""
    if not gated:
        return "", []
    ids = sorted(gated)
    return f" AND ({column} IS NULL OR {column} NOT IN ({','.join('?' * len(ids))}))", ids


#: The line a list shows when it left findings of gated runs out (rule 4: the count states its boundary).
FINDINGS_HIDDEN = "{n} finding(s) from reviews that used rule books you cannot open are not shown."
#: The line a paper's page shows when it shows some of its reviews and not others.
OTHER_REVIEWS_HIDDEN = "{n} other review(s) of this paper used rule books you cannot open and are not shown."


def findings_line(n: int) -> str | None:
    return FINDINGS_HIDDEN.format(n=n) if n else None


#: The line a sheet shows when it withheld carried comments (rule 4: counted).
CARRIED_HIDDEN = "{n} carried comment(s) from reviews that used rule books you cannot open are not shown."


def carried_line(n: int) -> str:
    return CARRIED_HIDDEN.format(n=n)


@_fresh_database(frozenset)
def records_from_gated_runs(scope, records, conn=None) -> frozenset[str]:
    """Of numbered CRS comments (`crs_numbers`, carried from run to run and revision to revision), the row keys of those
    this caller may not see: written on a run gated for them (its first or its last run), or on a PAPER they may not open
    (`first_document_id`, or the paper of its first or last run; revisions share a number, not their access). By id only;
    a paper that no longer exists counts as one they may not open (fail closed). Empty for an admin (`is_narrow`)."""
    records = list(records or ())
    if not records or not is_narrow(scope):
        return frozenset()
    conn = conn or connect()
    runs = {r.get(k) for r in records for k in ("first_review_run_id", "last_review_run_id") if r.get(k)}
    gated = run_hidden(scope, runs, conn) if runs else {}
    allowed = set(scope.allowed_document_ids or ()) | set(getattr(scope, "query_attachment_ids", None) or ())
    papers = {run: _paper_of(conn, run) for run in runs}
    out = set()
    for r in records:
        own = {r.get("first_document_id")} | {papers.get(r.get(k)) for k in ("first_review_run_id", "last_review_run_id")}
        if (r.get("first_review_run_id") in gated or r.get("last_review_run_id") in gated
                or any(p and p not in allowed for p in own)):
            out.add(r["row_key"])
    return frozenset(out)


#: An issued CRS copy that holds a comment the caller may not see (`copy_withheld`).
COPY_HIDDEN = ("This issued copy holds {n} comment(s) from reviews or papers you cannot open, so it is not shown."
               " An administrator, or someone with access to them, can open it.")


def copy_line(n: int) -> str:
    return COPY_HIDDEN.format(n=n)


def _scope_records(conn, run_id: str) -> list[dict]:
    """Ids only: every numbered comment of the CRS sequence of the run's paper (`crs_numbers`, shared by its revisions),
    whatever its status. A superset of what any copy of this run carried: numbers are never deleted or reused."""
    from . import crs_numbers

    paper = _paper_of(conn, run_id)
    if not paper or not _columns(conn, "crs_comment_numbers"):
        return []
    number = None
    if _columns(conn, "document_classification"):
        row = conn.execute("SELECT document_number FROM document_classification WHERE document_id = ?", (paper,)).fetchone()
        number = row["document_number"] if row is not None else None
    key, _label = crs_numbers.scope_of_document(paper, number or "")
    return [{"row_key": str(i), "first_document_id": r["first_document_id"], "first_review_run_id": r["first_review_run_id"],
             "last_review_run_id": r["last_review_run_id"]}
            for i, r in enumerate(conn.execute(
                "SELECT first_document_id, first_review_run_id, last_review_run_id FROM crs_comment_numbers"
                " WHERE scope_key = ? ORDER BY seq", (key,)))]


def copy_sources(run_id: str, conn=None) -> str:
    """What an issued copy is stored with (`crs_issue.archive`): the ids its comments rest on, as JSON. Ids only."""
    return json.dumps(_scope_records(conn or connect(), run_id))


@_fresh_database(0)
def copy_withheld(scope, run_id: str, copy_id: str, conn=None) -> int:
    """How many comments of an issued copy (run `run_id`) this caller may not see, by the same rule as a carried comment
    (`records_from_gated_runs`): the copy's stored ids, or, for a copy kept before they were stored, the ids of its
    paper's whole sequence (a superset). 0 for an admin. The run itself is gated by `run_gate` before this."""
    if not is_narrow(scope):
        return 0
    conn = conn or connect()
    stored = None
    if "sources_json" in _columns(conn, "crs_issued_copies"):
        row = conn.execute("SELECT sources_json FROM crs_issued_copies WHERE id = ? AND review_run_id = ?",
                           (copy_id, run_id)).fetchone()
        stored = row["sources_json"] if row is not None else None
    records = json.loads(stored) if stored else _scope_records(conn, run_id)
    return len(records_from_gated_runs(scope, records, conn))


_RUN_PATH = re.compile(r"^/api/reviews/runs/([^/]+)/.+")
_FINDING_PATH = re.compile(r"^/api/reviews/findings/([^/]+)(?:/.*)?$")
_PAPER_PATH = re.compile(r"^/api/reviews/papers/([^/]+)/(.+)$")


def _paper_runs(conn, paper_id: str) -> list[str]:
    runs = [r["id"] for r in conn.execute("SELECT id FROM review_runs WHERE submittal_document_id = ?", (paper_id,))]
    if _columns(conn, "aim_runs"):
        runs += [r["run_id"] for r in conn.execute("SELECT run_id FROM aim_runs WHERE paper_document_id = ?", (paper_id,))]
    return sorted(set(runs))


def shown_paper_runs(conn, paper_id: str, sub: str, run_id: str | None) -> list[str] | None:
    """The runs a paper route shows: the asked run; else the general review's latest ended run (`general...`,
    `aim_review_view.resolve`), or the latest rule check and AI review (`points...`, `crs...`, `review_points_service`).
    `history` shows every run as a frame (its route marks the gated ones). None: a route not known here, so EVERY run of
    the paper counts (fail closed)."""
    if run_id:
        return [run_id]
    if sub == "history":
        return []
    if sub.startswith("general"):
        from . import aim_review_store

        run = aim_review_store.latest_run(conn, paper_id, ended=True) if aim_review_store.has_tables(conn) else None
        return [run["run_id"]] if run else []
    if sub.startswith(("points", "crs")):
        from . import review_points_service

        return [r for r in review_points_service.runs_of_paper(conn, paper_id) if r]
    return None


@_fresh_database(None)
def other_reviews_line(scope, paper_id: str, shown, conn=None) -> str | None:
    """On a paper's page: how many of its OTHER runs are gated for this caller (None when none)."""
    if not is_narrow(scope) or paper_id not in (scope.allowed_document_ids or ()):
        return None
    conn = conn or connect()
    others = [r for r in _paper_runs(conn, paper_id) if r not in set(shown or ())]
    n = len(run_hidden(scope, others, conn))
    return OTHER_REVIEWS_HIDDEN.format(n=n) if n else None


@_fresh_database(0)
def request_gate(scope, path: str, query: dict, body: dict | None = None, skip: frozenset = frozenset()) -> int:
    """The gate for one request by its path, query and JSON body (`main.unreadable_book_gate`): every route under a run or
    a finding, the runs a paper route shows (`shown_paper_runs`), and any review route asked about one run
    (`review_run_id` / `run_id`, in the query or the body). 0 = not gated. Runs in `skip` are SEALED records whose access the
    seal rule already decided (`sealed_access.may_read`): not counted here."""
    if not path.startswith("/api/reviews/") or not is_narrow(scope):
        return 0
    conn = connect()
    n = 0
    asked = None
    for source in (query, body or {}):
        for key in ("review_run_id", "run_id"):
            value = source.get(key) if isinstance(source, dict) else None
            if isinstance(value, str) and value:
                asked = asked or value
                if value not in skip:
                    n = max(n, run_gate(scope, value, conn))
    m = _RUN_PATH.match(path)
    if m and m.group(1) not in skip:
        n = max(n, run_gate(scope, m.group(1), conn))
    m = _FINDING_PATH.match(path)
    if m:
        n = max(n, finding_gate(scope, m.group(1), conn, skip))
    m = _PAPER_PATH.match(path)
    if m:
        paper = m.group(1)
        if paper in (scope.allowed_document_ids or ()):
            shown = shown_paper_runs(conn, paper, m.group(2), asked)
            runs = _paper_runs(conn, paper) if shown is None else shown
            counts = run_hidden(scope, [r for r in runs if r not in skip], conn)
            if counts:
                n = max(n, max(counts.values()))
    return n


@_fresh_database(list)
def request_runs(scope, path: str, query: dict, body: dict | None = None) -> list[str]:
    """The review runs one request reads, by the same reading of its path, query and body as `request_gate`: a run asked by id
    (`review_run_id` / `run_id`), the run in the path, a finding's run, and the runs a paper route shows (`shown_paper_runs`; every
    run of the paper for a route not known there). Only runs of a paper the caller may read (else the route answers its own 404).
    For the SEALED-record gate (`sealed_access`, `main.unreadable_book_gate`)."""
    if not path.startswith("/api/reviews/"):
        return []
    conn = connect()
    allowed = scope.allowed_document_ids or frozenset()
    unrestricted = not is_narrow(scope)
    runs: list[str] = []
    asked = None
    for source in (query, body or {}):
        for key in ("review_run_id", "run_id"):
            value = source.get(key) if isinstance(source, dict) else None
            if isinstance(value, str) and value:
                asked = asked or value
                runs.append(value)
    m = _RUN_PATH.match(path)
    if m:
        runs.append(m.group(1))
    m = _FINDING_PATH.match(path)
    if m:
        with contextlib.suppress(sqlite3.OperationalError):
            row = conn.execute("SELECT review_run_id FROM review_findings WHERE id = ?", (m.group(1),)).fetchone()
            if row and row["review_run_id"]:
                runs.append(row["review_run_id"])
    m = _PAPER_PATH.match(path)
    if m:
        paper = m.group(1)
        from . import sealed_access

        gone = sealed_access.deleted_paper_runs(conn, paper)
        if not gone and (unrestricted or paper in allowed):
            shown = shown_paper_runs(conn, paper, m.group(2), asked)
            runs += _paper_runs(conn, paper) if shown is None else shown
        else:  # a DELETED paper: the asked sealed run, else its newest, from their own record (`sealed_access`)
            runs += [asked] if asked in gone else gone[:1]
    out = []
    for run in dict.fromkeys(runs):
        paper = _paper_of(conn, run)
        if paper is None:
            continue
        exists = conn.execute("SELECT 1 FROM documents WHERE id = ?", (paper,)).fetchone() is not None
        if exists and (unrestricted or paper in allowed):
            out.append(run)
        elif not exists:  # a run of a deleted paper: only a SEALED one is served (`sealed_access.may_read` decides who opens it)
            from . import sealed_access

            if sealed_access.is_sealed(conn, run):
                out.append(run)
    return out


#: What a gated row keeps: its frame and counts, nothing written from the books. A count the row does not hold is null
#: (renders as nothing, never 0).
_FRAME = ("review_run_id", "submittal_document_id", "submittal_filename", "method", "status", "created_at", "completed_at",
          "findings_total", "by_status", "general_counts", "engine", "engine_words", "face", "job")


def gated_row(row: dict, n: int) -> dict:
    """A run row reduced to its frame, with the count and the line."""
    out = {k: row[k] for k in _FRAME if k in row}
    out["standards_in_scope"] = None
    out["rule_books_not_readable"] = n
    out["not_shown"] = gate_line(n)
    return out


#: EVERY module that reads a run's content from its tables (`review_findings`, `aim_lines`, `agent_review_line`,
#: `agent_review_rule`, `agent_review_general`, `review_runs.outcome_json`), and how a caller's view of it is gated.
#: `tests/test_o14_unreadable_ids_hidden.py` greps app/ and fails on a reader not listed here.
_ROUTE = "served only through a run, finding or paper route (gated by path, `main.unreadable_book_gate`)"
_WORK = "review work or bookkeeping (writes, cost, audit or delete); serves no caller"
READERS: dict[str, str] = {
    "aim_review_issues": _WORK,
    "aim_review_same_issue": _WORK + "; it offers the AI only lines whose rule book the run starter may open and whose documents"
    " pass the send check (`offer`); the joined rows it leads to are built from each viewer's masked lines",
    "agent_general_job": _WORK,
    "agent_review_book_table": _ROUTE,
    "agent_review_jobs": _WORK,
    "agent_review_open_points": _ROUTE,
    "agent_review_page_record": _ROUTE,
    "agent_review_steady": _WORK,
    "ai_check_drafts": _ROUTE,
    "ai_engineering_check": _WORK,
    "aim_review_child": _WORK,
    "aim_review_completeness": _ROUTE,
    "aim_review_audit": _ROUTE + "; the read-only audit of one run (GET /api/reviews/runs/<run>/audit, scripts/review_audit.py)",
    "aim_review_history": "paper history: a gated run is its frame only (`api/aim_history`)",
    "aim_review_live": _ROUTE,
    "aim_review_runs": "run rows: gated rows reduced by `gated_row` (runs list, dashboard); chat drops them (chat_records)",
    "aim_review_store": "storage; its readers are listed here",
    "api.agent_review": _ROUTE,
    "chat_actions": "files a chat comment on a run: refused for a gated run; counts on the paper's own run only",
    "claude_auto_approve": _WORK,
    "claude_models": _WORK,
    "claude_recheck": _ROUTE,
    "claude_spend_report": _WORK + " (money only)",
    "clause_review": _WORK,
    "clause_review_claude": _WORK,
    "company_standard_confirm": _WORK,
    "comparison": _ROUTE,
    "compliance_list": _ROUTE,
    "coverage_pair": _ROUTE + "; run detail is gated (`gated_row`)",
    "coverage_values": _ROUTE,
    "crs_completeness": _ROUTE,
    "crs_one": _ROUTE,
    "document_refs": _WORK + " (ids, on delete)",
    "engineer_feedback": "feedback report: leaves gated runs out (`gated_runs`)",
    "export_status": _ROUTE + "; the PDF report is refused for a paper with a gated run",
    "fact_api": _ROUTE,
    "finding_query": "findings lists and counts: leave gated runs out (`exclude_run_ids`), counted",
    "kind_words": _ROUTE,
    "local_engine_bar": _WORK,
    "main": "run summary, findings list, dashboard and report routes: gated (`gated_row`, `gated_runs`, middleware)",
    "orphan_guard": _WORK + " (counts, on delete)",
    "presence_check": _WORK,
    "readable_refs": "the gate itself",
    "review": "findings readers: `list_findings` leaves gated runs out when handed them; finding routes gated by path",
    "review_audit": _ROUTE,
    "review_engine": _WORK,
    "review_engine_ran": _WORK,
    "review_jobs": _WORK,
    "review_points": _ROUTE,
    "review_points_service": _ROUTE,
    "review_recovery": _WORK,
    "review_shown": _WORK + " (the list shown before a start)",
    "risks": "risk register: fixed wording and counts per paper, no finding text",
    "run_record": _WORK,
    "sealed_access": "sealed review records: a sealed run's frame (ids, counts, dates); serves no text",
    "sealed_delete": _WORK + " (a delete's plan, erase and seal rows)",
    "document_derived": _WORK + " (a delete erases an older review's rule quotes; it serves nothing)",
    "spec_kit": _WORK,
    "standards_compiler": _WORK,
    "structured_search": "structured search: leaves gated runs' findings out (`gated_runs`)",
    "submittal_review": "run rows: reduced by `gated_row` in every route that lists them",
    "web_standards": _WORK,
    "chat_db_tools": "chat database tools (switch off by default): a gated face review answers the line only",
    "chat_records": "chat records (switch off by default): gated reviews are left out, counted",
    "deliverables": "deliverable workspace: leaves gated runs' findings out",
}
