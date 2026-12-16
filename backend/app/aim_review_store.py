"""The general review's storage (order 14, piece D): its runs, its lines, its saved checklists.

BASE BRANCH VERSION (integrator): the real schema, `EXCLUDE_SQL` and `exclude`, and simple working stand-ins of the readers and
writers so the other pieces can run against them. Piece D replaces the stand-ins (and owns `shown_label`'s one home).

Tables (CREATE ... IF NOT EXISTS, additive only; nothing old is altered):
  aim_runs        one row per general review run; `run_id` is the run's `review_runs.id`.
  aim_lines       one row per checklist item judged in a run.
  aim_checklists  saved checklists; a new build never overwrites: the older row stays with `current = 0`.

THE OLD READERS. A general run is a `review_runs` row like any other, so every old reader that takes "not an AI run" to mean
"a rule check" (the latest rule-check run of a paper, the run list, the latest cancelled run, ...) adds `exclude(conn, alias)`:
the general run is invisible to it. Ids and counts only: this module holds no rule of what a line says.
"""

from __future__ import annotations

import hashlib
import json
import logging

from .db import connect

RUNS = "aim_runs"
LINES = "aim_lines"
CHECKLISTS = "aim_checklists"
#: The engineer's decision on each comment (append-only; `aim_review_decisions`).
DECISIONS = "aim_comment_decisions"
#: The engineer's sign-off of a run and the contractor copy issued with it (append-only; `aim_review_signoff`).
SIGNOFFS = "aim_signoffs"
ISSUED = "aim_issued_copies"
#: THE CANONICAL ISSUE RECORD (ARCHITECTURE-CONSOLIDATION step 2): one row per issue of a run, and the append-only links of its lines
#: to it. Written only for a run that recorded `ISSUE_RECORD` when it started; nothing reads it to group, word or count rows yet.
ISSUES = "aim_issues"
ISSUE_LINKS = "aim_issue_links"
#: The marker a run records WHEN IT STARTS (`start_run`, column `issue_record_version`): its lines get the record's columns and its
#: issues are written at store time. A run without it (every run made before, signed or not) is left exactly as it was.
ISSUE_RECORD = "issue-1"
#: The line columns the record adds (`aim_lines`): kept apart from `lines()`, so every page, file and count reads what it read before.
ISSUE_LINE_COLUMNS = ("requirement_item_id", "producer", "action", "subject_tag")
#: The only `built_from` a saved checklist may have: it was written from the rule books alone, never from a paper.
BUILT_FROM = "standards only, no paper"
#: A checklist that also holds engineering-knowledge items where a governing book is not held (still no paper).
BUILT_FROM_KNOWLEDGE = (
    "standards only, no paper; engineering knowledge where a book is not held"
)
#: The only ways a saved checklist may have been built: never from the paper.
BUILT_FROMS = (BUILT_FROM, BUILT_FROM_KNOWLEDGE)
#: The key `DbChecklistStore.get` adds to the body: the current row's sha256 (ASK A -> D).
SHA_KEY = "sha256"

#: For every old reader of `review_runs` (alias `r`): a general run is not one of its runs.
EXCLUDE_SQL = "r.id NOT IN (SELECT run_id FROM aim_runs)"

_SCHEMA = (
    f"""CREATE TABLE IF NOT EXISTS {RUNS} (
        run_id            TEXT PRIMARY KEY,
        paper_document_id TEXT NOT NULL,
        status            TEXT NOT NULL,
        method_version    TEXT,
        identity_json     TEXT,
        checklist_key     TEXT,
        checklist_sha256  TEXT,
        checklist_reused  INTEGER,
        books_json        TEXT,
        not_held_json     TEXT,
        unlisted_json     TEXT,
        usd               REAL,
        seconds           REAL,
        calls_json        TEXT,
        completeness_json TEXT,
        stop_reason       TEXT,
        created_at        TEXT NOT NULL,
        finished_at       TEXT
    )""",
    f"CREATE INDEX IF NOT EXISTS ix_{RUNS}_paper ON {RUNS} (paper_document_id, created_at)",
    f"""CREATE TABLE IF NOT EXISTS {LINES} (
        run_id            TEXT NOT NULL,
        line_no           INTEGER NOT NULL,
        item_id           TEXT,
        label             TEXT NOT NULL,
        shown_label       TEXT NOT NULL,
        field             TEXT,
        page              INTEGER,
        quote             TEXT,
        quote_unverified  TEXT,
        comment           TEXT,
        standard          TEXT,
        book_document_id  TEXT,
        clause            TEXT,
        source            TEXT,
        topic             TEXT,
        code_note         TEXT,
        numbers_json      TEXT,
        code_compare_json TEXT,
        named_books_json  TEXT,
        ask               TEXT,
        deferred          INTEGER,
        PRIMARY KEY (run_id, line_no)
    )""",
    f"""CREATE TABLE IF NOT EXISTS {CHECKLISTS} (
        key            TEXT NOT NULL,
        sha256         TEXT NOT NULL,
        current        INTEGER NOT NULL DEFAULT 1,
        kind           TEXT,
        equipment_type TEXT,
        subject_key    TEXT,
        built_from     TEXT NOT NULL,
        body_json      TEXT NOT NULL,
        books_json     TEXT,
        items          INTEGER,
        made_at        TEXT NOT NULL,
        made_by_run    TEXT,
        usd            REAL,
        PRIMARY KEY (key, sha256)
    )""",
    f"""CREATE TABLE IF NOT EXISTS {DECISIONS} (
        id                TEXT PRIMARY KEY,
        run_id            TEXT NOT NULL,
        paper_document_id TEXT NOT NULL,
        comment_key       TEXT NOT NULL,
        part              TEXT NOT NULL CHECK (part IN ('comment', 'confirmation')),
        state             TEXT NOT NULL CHECK (state IN ('accept', 'edit', 'reject')),
        text              TEXT,
        original          TEXT,
        reason            TEXT,
        decided_by        TEXT NOT NULL,
        decided_at        TEXT NOT NULL
    )""",
    f"CREATE INDEX IF NOT EXISTS {DECISIONS}_run ON {DECISIONS} (run_id, part, comment_key)",
    f"""CREATE TABLE IF NOT EXISTS {SIGNOFFS} (
        id                TEXT PRIMARY KEY,
        run_id            TEXT NOT NULL,
        paper_document_id TEXT NOT NULL,
        signed_by         TEXT NOT NULL,
        signed_at         TEXT NOT NULL,
        review_code       TEXT NOT NULL,
        statement         TEXT,
        counts_json       TEXT NOT NULL,
        decisions_digest  TEXT NOT NULL,
        team_sha256       TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {ISSUED} (
        id          TEXT PRIMARY KEY,
        run_id      TEXT NOT NULL,
        signoff_id  TEXT NOT NULL,
        filename    TEXT NOT NULL,
        sha256      TEXT NOT NULL,
        content     BLOB NOT NULL,
        issued_by   TEXT NOT NULL,
        issued_at   TEXT NOT NULL
    )""",
    f"CREATE INDEX IF NOT EXISTS {SIGNOFFS}_run ON {SIGNOFFS} (run_id, signed_at)",
    # one row per issue: the requirement key (book, checklist item, clause), where (paper, its revision then, page), what (subject tag,
    # deviation kind, corrective action), the evidence lines, applicability and status. `decision_key`: the `comment_key` under which
    # the engineer's decisions on it are held (null until a step joins decisions to issues; `aim_comment_decisions.issue_id` likewise)
    f"""CREATE TABLE IF NOT EXISTS {ISSUES} (
        run_id              TEXT NOT NULL,
        issue_id            TEXT NOT NULL,
        requirement_item_id TEXT,
        book_document_id    TEXT,
        clause              TEXT,
        source_document_id  TEXT NOT NULL,
        source_revision     TEXT,
        page                INTEGER,
        subject_tag         TEXT,
        deviation           TEXT NOT NULL,
        action              TEXT,
        evidence_lines_json TEXT NOT NULL,
        applicability       TEXT NOT NULL,
        status              TEXT NOT NULL,
        decision_key        TEXT,
        made_by             TEXT NOT NULL,
        made_at             TEXT NOT NULL,
        PRIMARY KEY (run_id, issue_id)
    )""",
    # append-only: which line belongs to which issue, how (relation), decided by whom (code / ai / engineer), why and when
    f"""CREATE TABLE IF NOT EXISTS {ISSUE_LINKS} (
        run_id    TEXT NOT NULL,
        line_no   INTEGER NOT NULL,
        issue_id  TEXT NOT NULL,
        relation  TEXT NOT NULL,
        made_by   TEXT NOT NULL,
        reason    TEXT NOT NULL,
        made_at   TEXT NOT NULL
    )""",
    f"CREATE INDEX IF NOT EXISTS {ISSUE_LINKS}_run ON {ISSUE_LINKS} (run_id, line_no)",
)


def _unverified_text(value) -> str:
    """The words the model gave as a quote that code did NOT find on the page ("" when none). Kept as text so a person can see
    what was claimed; the page and the file show it apart from `quote` and never as a quote (ASK A -> D, decided in the join)."""
    return value if isinstance(value, str) else ""


def ensure_schema(conn=None) -> None:
    """The three tables exist afterwards. Wired into the app's schema start-up (`main.lifespan`)."""
    conn = conn or connect()
    _create(conn)
    conn.commit()


def _create(conn) -> None:
    """The tables, WITHOUT committing. A table made before a column was added gets it (additive, never a rewrite)."""
    from .db import add_column_if_missing

    for statement in _SCHEMA:
        conn.execute(statement)
    # the listed books an always-on line's words name (rule 5: the page hides a name a viewer may not read)
    add_column_if_missing(conn, LINES, "named_books_json", "TEXT")
    # what a Question asks and whether its value is left open (recorded 18 Nov 2026; an older line reads null: unknown)
    add_column_if_missing(conn, LINES, "ask", "TEXT")
    add_column_if_missing(conn, LINES, "deferred", "INTEGER")
    # the reference papers of a contract review and what was done with each (order 14): not rule books, so not in books_json
    add_column_if_missing(conn, RUNS, "references_json", "TEXT")
    # the whole-paper check's verdicts as answered (18 Nov 2026): the team's record of what it was told and did; never sent
    add_column_if_missing(conn, RUNS, "answered_json", "TEXT")
    # how the run's comments are grouped, recorded when it STARTS (`aim_review_merge.SAME_ISSUE`); an older run reads null: as before
    add_column_if_missing(conn, RUNS, "grouping_version", "TEXT")
    # the CRS editor pass's accepted changes and refusal counts (`aim_review_editor_pass`); an older run reads null: no pass
    add_column_if_missing(conn, RUNS, "editor_json", "TEXT")
    # the figures the paper derives and what code's calculation found (`aim_review.derived`); null: the step was off or an older run
    add_column_if_missing(conn, RUNS, "derived_json", "TEXT")
    # the other papers on the list shown and what became of each (`aim_review.listed_papers`); null: an older run or the switch off
    add_column_if_missing(conn, RUNS, "listed_papers_json", "TEXT")
    # the canonical issue record (ARCHITECTURE-CONSOLIDATION step 2), all nullable: an older run reads null and is left as it was
    add_column_if_missing(conn, RUNS, "issue_record_version", "TEXT")
    for column in ISSUE_LINE_COLUMNS:
        add_column_if_missing(conn, LINES, column, "TEXT")
    add_column_if_missing(conn, DECISIONS, "issue_id", "TEXT")


def has_tables(conn) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (RUNS,)
        ).fetchone()
        is not None
    )


def exclude(conn, alias: str = "r") -> str:
    """` AND <alias>.id NOT IN (SELECT run_id FROM aim_runs)` for an old reader's WHERE, or "" when the table does not exist
    yet (a database made before the general review holds no general run)."""
    if not has_tables(conn):
        return ""
    return " AND " + EXCLUDE_SQL.replace("r.id", f"{alias}.id", 1)


def is_general(conn, run_id: str) -> bool:
    if not run_id or not has_tables(conn):
        return False
    return (
        conn.execute(f"SELECT 1 FROM {RUNS} WHERE run_id = ?", (run_id,)).fetchone()
        is not None
    )


def start_run(conn, run_id: str, paper_id: str, now: str) -> None:
    """The run's row, WITHOUT committing (it joins the transaction that makes the `review_runs` row and the job), with the grouping it
    is made for (`aim_review_merge.PER_ISSUE`: the same-issue grouping, one accept/reject line per issue and the company's wording on a
    company-issued paper): its comments are grouped and worded by that marker, never by a date."""
    from .aim_review_merge import PER_ISSUE

    _create(conn)
    conn.execute(
        f"INSERT INTO {RUNS} (run_id, paper_document_id, status, created_at, grouping_version, issue_record_version)"
        " VALUES (?,?,?,?,?,?)",
        (run_id, paper_id, "queued", now, PER_ISSUE, ISSUE_RECORD),
    )


def keep_identity(conn, run_id: str, identity: dict) -> None:
    """`set_identity`, but a failure (a locked or older database) is only logged by its class: it never stops a review."""
    try:
        set_identity(conn, run_id, identity)
    except Exception as exc:  # noqa: BLE001 - never stops a review; logged by its class only
        logging.getLogger(__name__).info(
            "run identity not stored early (%s)", type(exc).__name__
        )


def set_identity(conn, run_id: str, identity: dict) -> None:
    """What the run has recorded so far (the local models it started with, then the kind it named), MERGED into its record while it still
    runs, so its progress page reads the run's own record; `finish_run` writes the final record over it. Only a run that has not ended;
    commits."""
    with conn:
        conn.execute(
            f"UPDATE {RUNS} SET identity_json = json_patch(COALESCE(identity_json, '{{}}'), ?)"
            " WHERE run_id = ? AND status IN ('queued', 'running')",
            (json.dumps(identity, ensure_ascii=False), run_id),
        )


# ---- the run and its lines -------------------------------------------------------------------------------------------------

#: A run's stored status. `done` is the only one the page and the next plan treat as a finished review.
STATUSES = ("queued", "running", "done", "stopped", "failed", "cancelled")

# shown_label: what a PERSON sees as a line's verdict. ONE home (CONTRACT section 4). The stored `label` keeps the method's five
# words for the score; code's own comparison is the only thing that earns "compared by code".
FAIL_BY_CODE = "Fail, compared by code"
PASS_BY_CODE = "Pass, compared by code"
_SHOWN = {
    "Not met": "AI opinion: not met",
    "Met": "AI opinion: met",
    "Does not apply": "AI opinion: does not apply",
    "AI opinion": "AI opinion",
    "Question": "Question",
}


def _json_of(value):
    """A column's value as a python value: a json string is parsed, a python value is kept, anything unreadable is None."""
    if value is None or value == "":
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


#: What a person sees for a line code decided does not apply because its rule book is a company standard this paper does not cite
#: (`aim_review.engine.NOT_CITED`): code's decision, so never "AI opinion" (the lead, 18 Nov 2026).
NOT_CITED_SHOWN = "Does not apply (rule book not cited by this paper)"


def _not_cited(code_note) -> bool:
    from .aim_review.engine import NOT_CITED

    return NOT_CITED in {part.strip() for part in str(code_note or "").split(";")}


def shown_label(
    label: str, code_compare=None, deferred: bool = False, code_note: str = ""
) -> str:
    """The words a person sees for a line. `Fail, compared by code` / `Pass, compared by code` ONLY when code compared a value
    (`code_compare.result` is fail / pass) AND the line's label agrees with that result; a vendor-deferred value is always a
    `Question`; everything else is an AI opinion or a question. An unknown label is a `Question` (never a verdict)."""
    if deferred:
        return "Question"
    if label == "Does not apply" and _not_cited(code_note):
        return NOT_CITED_SHOWN
    compare = _json_of(code_compare)
    result = (
        str(compare.get("result") or "").casefold() if isinstance(compare, dict) else ""
    )
    if result == "fail" and label == "Not met":
        return FAIL_BY_CODE
    if result == "pass" and label == "Met":
        return PASS_BY_CODE
    return _SHOWN.get(label, "Question")


def _dump(value) -> str | None:
    return (
        None if value is None else json.dumps(value, ensure_ascii=False, sort_keys=True)
    )


#: The stored columns of a line, in `_line_row`'s order (named, so a table that got a column later takes the same insert).
LINE_COLUMNS = (
    "run_id", "line_no", "item_id", "label", "shown_label", "field", "page", "quote", "quote_unverified", "comment", "standard",
    "book_document_id", "clause", "source", "topic", "code_note", "numbers_json", "code_compare_json", "named_books_json", "ask",
    "deferred",
)  # fmt: skip
#: What a Question line may record as its ask (`aim_review.steps._ask`); anything else is stored as null (unknown).
ASKS = ("concern", "confirm", "open")


def _line_row(run_id: str, n: int, line: dict) -> tuple:
    """One `aim_lines` row. The stored `label` must be one of the method's five words, so a bad line fails the whole finish."""
    label = line.get("label")
    if label not in _SHOWN:
        raise ValueError(f"line {n}: not one of the method's labels")
    compare = line.get("code_compare", line.get("code_compare_json"))
    numbers = _json_of(line.get("numbers", line.get("numbers_json")))
    deferred = bool(line.get("deferred")) or (
        isinstance(numbers, dict) and bool(numbers.get("deferred"))
    )
    page = line.get("page")
    return (
        run_id,
        n,
        line.get("item_id"),
        label,
        shown_label(
            label, compare, deferred, line.get("code_note", line.get("code")) or ""
        ),
        line.get("field") or "",
        page if isinstance(page, int) and not isinstance(page, bool) else None,
        line.get("quote") or "",
        _unverified_text(line.get("quote_unverified")),
        line.get("comment") or "",
        line.get("standard") or "",
        line.get("book_document_id"),
        line.get("clause") or "",
        line.get("source") or "",
        line.get("topic") or "",
        line.get("code_note", line.get("code")) or "",
        _dump(numbers),
        _dump(_json_of(compare)),
        _dump(_named(line)),
        line.get("ask") if line.get("ask") in ASKS else None,
        1 if deferred else 0,
    )


def _named(line: dict) -> list | None:
    """The [{id, name}] of the listed books the line's words name (an always-on line), or None."""
    named = _json_of(line.get("named_books", line.get("named_books_json")))
    return named if isinstance(named, list) and named else None


def finish_run(conn, run_id: str, result: dict, now: str) -> None:
    """Store a finished run: its lines AND its row, in ONE transaction. All or nothing: any failure (an unknown run, a line without
    a method label) leaves the database as it was and raises. Lines get `line_no` 1, 2, 3 ... in the order given."""
    status = str(result.get("status") or "")
    if status not in STATUSES:
        raise ValueError("unknown run status")
    rows = [
        _line_row(run_id, n, dict(line))
        for n, line in enumerate(result.get("lines") or [], start=1)
    ]
    conn.execute("SAVEPOINT aim_finish_run")
    try:
        conn.execute(f"DELETE FROM {LINES} WHERE run_id = ?", (run_id,))
        conn.executemany(
            f"INSERT INTO {LINES} ({', '.join(LINE_COLUMNS)}) VALUES ({','.join('?' * len(LINE_COLUMNS))})",
            rows,
        )
        cur = conn.execute(
            f"UPDATE {RUNS} SET status = ?, method_version = ?, identity_json = ?, checklist_key = ?, checklist_sha256 = ?,"
            " checklist_reused = ?, books_json = ?, not_held_json = ?, unlisted_json = ?, usd = ?, seconds = ?, calls_json = ?,"
            " stop_reason = ?, finished_at = ?, references_json = ?, answered_json = ?, derived_json = ? WHERE run_id = ?",
            (
                status,
                result.get("method_version") or _method_version(),
                _dump(result.get("identity")),
                result.get("checklist_key"),
                result.get("checklist_sha256"),
                1 if result.get("checklist_reused") else 0,
                _dump(_books_with_why(result)),
                _dump(list(result.get("not_held") or [])),
                _dump(list(result.get("unlisted_books") or [])),
                result.get("usd"),
                result.get("seconds"),
                _dump(list(result.get("calls") or [])),
                result.get("stop_reason") or "",
                now,
                _dump(list(result.get("references") or [])),
                _dump(list(result.get("answered") or [])),
                _dump(result.get("derived")),  # None stays NULL (the step off)
                run_id,
            ),
        )
        if cur.rowcount != 1:
            raise LookupError("no such general run")
        _keep_issue_record(conn, run_id, result.get("lines") or [], now)
        if result.get(
            "listed_papers"
        ):  # none (the switch off, an older run): the column stays null, the row as before
            conn.execute(
                f"UPDATE {RUNS} SET listed_papers_json = ? WHERE run_id = ?",
                (_dump(list(result["listed_papers"])), run_id),
            )
        conn.execute("RELEASE SAVEPOINT aim_finish_run")
    except BaseException:
        conn.execute("ROLLBACK TO SAVEPOINT aim_finish_run")
        conn.execute("RELEASE SAVEPOINT aim_finish_run")
        conn.commit()
        raise
    conn.commit()


# ---- the canonical issue record (ARCHITECTURE-CONSOLIDATION step 2) ------------------------------------------------------------

#: How a line is tied to an issue (`aim_issue_links.relation`). Step 2 writes only `own`: every line is its own issue until the
#: finalization step (step 4) joins or keeps apart.
#: Who wrote a line (`aim_lines.producer`; set by the step that made it, `aim_review.focused.review`); any other: "other".
PRODUCERS = ("writer", "checker", "sweep", "page pass", "judge", "code")
RELATIONS = ("own", "exact", "ai_joined", "proposed_same", "kept_apart")
OWN_REASON = "one line, one issue: nothing joins lines in the record yet"


def deviation_kind(line: dict) -> str:
    """What kind of finding a stored line is (ONE function): question, value (code compared a value and it failed), not met, concern
    (an AI opinion), met, does not apply. Read from the line's own stored label, never from its words."""
    shown = str(line.get("shown_label") or "")
    if shown == "Question" or line.get("label") == "Question":
        return "question"
    if shown == FAIL_BY_CODE:
        return "value"
    return {
        "Not met": "not met",
        "AI opinion": "concern",
        "Met": "met",
        "Does not apply": "does not apply",
    }.get(str(line.get("label") or ""), "question")


def _taken_off(code_note: str) -> bool:
    from .aim_review import EDITED

    return any(
        part.strip().startswith(EDITED) for part in str(code_note or "").split(";")
    )


def issue_id_of(
    run_id: str,
    line_no: int,
    book: str | None,
    requirement: str | None,
    clause: str | None,
) -> str:
    """hash(run, lead line, requirement key): unique to its run and lead line, so never reused."""
    key = "\x1f".join(
        (run_id, str(line_no), book or "", requirement or "", clause or "")
    )
    return "iss-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def _subject_tag(tags: list[str], quote: str, field: str) -> str:
    """The paper's RECORDED equipment tags that stand in the line's verified quote (else in its field), joined; "" when none. Code's
    reading only: a tag the AI names but the record or the page does not hold is never a subject tag."""
    from .aim_review.contract_reqs import _token_in

    for text in (quote, field):
        got = [t for t in tags if text and _token_in(t, text)]
        if got:
            return ", ".join(got)
    return ""


def _revision(conn, paper_id: str) -> str | None:
    try:
        row = conn.execute(
            "SELECT revision FROM document_classification WHERE document_id = ?",
            (paper_id,),
        ).fetchone()
    except Exception:  # noqa: BLE001 - an older database without the column: no revision recorded
        return None
    return str(row[0]) if row and row[0] not in (None, "") else None


def _keep_issue_record(conn, run_id: str, lines: list, now: str) -> None:
    """For a run that recorded `ISSUE_RECORD`: each stored line's record columns, and one issue per line with its `own` link. A run
    without the marker, or a signed one, is not touched. Its own savepoint: a fault here is logged by its class and the run's lines
    and row are stored as before (the record is then absent, never half written)."""
    try:
        row = conn.execute(
            f"SELECT paper_document_id, issue_record_version FROM {RUNS} WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        signed = conn.execute(
            f"SELECT 1 FROM {SIGNOFFS} WHERE run_id = ? LIMIT 1", (run_id,)
        ).fetchone()
    except Exception:  # noqa: BLE001 - a database made before the marker column: an older run, left as it was
        return
    if row is None or row[1] != ISSUE_RECORD or signed:
        return
    conn.execute("SAVEPOINT aim_issue_record")
    try:
        _write_issue_record(conn, run_id, str(row[0]), lines, now)
        conn.execute("RELEASE SAVEPOINT aim_issue_record")
    except Exception as exc:  # noqa: BLE001 - the record never stops a review's store; logged by its class only
        conn.execute("ROLLBACK TO SAVEPOINT aim_issue_record")
        conn.execute("RELEASE SAVEPOINT aim_issue_record")
        logging.getLogger(__name__).warning(
            "issue record not written (%s)", type(exc).__name__
        )


def _write_issue_record(
    conn, run_id: str, paper_id: str, lines: list, now: str
) -> None:
    from .aim_review.contract_reqs import tags_of

    try:
        tags = tags_of(conn, paper_id)
    except Exception:  # noqa: BLE001 - a database without the classification table: no recorded tags, so no subject tag
        tags = []
    revision = _revision(conn, paper_id)
    conn.execute(f"DELETE FROM {ISSUES} WHERE run_id = ?", (run_id,))
    conn.execute(f"DELETE FROM {ISSUE_LINKS} WHERE run_id = ?", (run_id,))
    cur = conn.execute(f"SELECT * FROM {LINES} WHERE run_id = ?", (run_id,))
    names = [d[0] for d in cur.description]
    stored = {r[names.index("line_no")]: dict(zip(names, r, strict=True)) for r in cur}
    for n, line in enumerate(lines, start=1):
        line, kept = dict(line), stored[n]
        requirement = str(line.get("requirement_item_id") or "") or None
        producer = (
            line.get("producer") if line.get("producer") in PRODUCERS else "other"
        )
        action = str(line.get("action") or "").strip() or None
        tag = _subject_tag(tags, kept["quote"] or "", kept["field"] or "") or None
        conn.execute(
            f"UPDATE {LINES} SET requirement_item_id = ?, producer = ?, action = ?, subject_tag = ? WHERE run_id = ? AND line_no = ?",
            (requirement, producer, action, tag, run_id, n),
        )
        issue = issue_id_of(
            run_id, n, kept["book_document_id"], requirement, kept["clause"]
        )
        kind = deviation_kind(kept)
        conn.execute(
            f"INSERT INTO {ISSUES} (run_id, issue_id, requirement_item_id, book_document_id, clause, source_document_id, source_revision,"
            " page, subject_tag, deviation, action, evidence_lines_json, applicability, status, decision_key, made_by, made_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?,?)",
            (
                run_id, issue, requirement, kept["book_document_id"], kept["clause"] or None, paper_id, revision, kept["page"], tag,
                kind, action, json.dumps([n]), "does not apply" if kind == "does not apply" else "applies",
                "taken off" if _taken_off(kept["code_note"]) else "open", producer, now,
            ),
        )  # fmt: skip
        conn.execute(
            f"INSERT INTO {ISSUE_LINKS} (run_id, line_no, issue_id, relation, made_by, reason, made_at) VALUES (?,?,?,?,?,?,?)",
            (run_id, n, issue, "own", "code", OWN_REASON, now),
        )


def issue_fields(conn, run_id: str) -> list[dict]:
    """Each line's record columns (`ISSUE_LINE_COLUMNS`) by `line_no`; null for a run made before the record."""
    if not has_tables(conn):
        return []
    cols = ", ".join(ISSUE_LINE_COLUMNS)
    return [
        dict(r)
        for r in conn.execute(
            f"SELECT line_no, {cols} FROM {LINES} WHERE run_id = ? ORDER BY line_no",
            (run_id,),
        )
    ]


def issues(conn, run_id: str) -> list[dict]:
    """The run's issues with their links (`links`: [{line_no, relation, made_by, reason, made_at}]); [] for a run made before."""
    if not has_tables(conn):
        return []
    links: dict[str, list[dict]] = {}
    for r in conn.execute(
        f"SELECT * FROM {ISSUE_LINKS} WHERE run_id = ? ORDER BY rowid", (run_id,)
    ):
        d = dict(r)
        links.setdefault(d.pop("issue_id"), []).append(
            {k: v for k, v in d.items() if k != "run_id"}
        )
    out = []
    for r in conn.execute(
        f"SELECT * FROM {ISSUES} WHERE run_id = ? ORDER BY rowid", (run_id,)
    ):
        d = dict(r)
        d["evidence_lines"] = _json_of(d.pop("evidence_lines_json")) or []
        d["links"] = links.get(d["issue_id"], [])
        out.append(d)
    return out


def _books_with_why(result: dict) -> list:
    """The run's books as `{"id", "why"}` (why = the scope step's reason, "" when none was recorded); a book given as a bare id
    keeps its place. A result without reasons stores the plain ids as before."""
    ids = list(result.get("books") or [])
    why = result.get("book_why")
    other = {
        str(b) for b in result.get("other_owner_books") or []
    }  # another owner's company standards (`aim_review.book_owner`)
    by = (
        result.get("other_owner_by") or {}
    )  # which marks are the AI judgement's (`aim_review.book_judgement`)
    by = by if isinstance(by, dict) else {}
    if (not isinstance(why, dict) or not why) and not other:
        return ids
    why = why if isinstance(why, dict) else {}
    return [
        {
            "id": b,
            "why": str(why.get(b) or ""),
            **({"other_owner": True} if b in other else {}),
            **({"other_owner_by": str(by[b])} if b in other and by.get(b) else {}),
        }
        if isinstance(b, str)
        else b
        for b in ids
    ]


def _method_version() -> str:
    from .aim_review import METHOD_VERSION

    return METHOD_VERSION


def set_completeness(conn, run_id: str, report: dict) -> None:
    """Piece C's completeness report (`aim_review_completeness.record_after_run`) is kept with the run."""
    conn.execute(
        f"UPDATE {RUNS} SET completeness_json = ? WHERE run_id = ?",
        (_dump(report), run_id),
    )
    conn.commit()


_RUN_JSON = {
    "identity": "identity_json",
    "books": "books_json",
    "not_held": "not_held_json",
    "unlisted": "unlisted_json",
    "calls": "calls_json",
    "completeness": "completeness_json",
    "references": "references_json",
    "answered": "answered_json",
    "editor": "editor_json",
    "derived": "derived_json",
    "listed_papers": "listed_papers_json",
}


def _run_dict(row) -> dict:
    """The stored row as is, plus each `*_json` column read as a python value under its plain name."""
    out = dict(row)
    for plain, column in _RUN_JSON.items():
        out[plain] = _json_of(out.get(column))
    out["checklist_reused"] = bool(out.get("checklist_reused"))
    return out


def run(conn, run_id: str) -> dict | None:
    if not has_tables(conn):
        return None
    row = conn.execute(f"SELECT * FROM {RUNS} WHERE run_id = ?", (run_id,)).fetchone()
    return _run_dict(row) if row else None


def lines(conn, run_id: str) -> list[dict]:
    """Every line of the run, in order, as stored; `numbers` and `code_compare` are also given read back (None when absent)."""
    if not has_tables(conn):
        return []
    out = []
    for r in conn.execute(
        f"SELECT * FROM {LINES} WHERE run_id = ? ORDER BY line_no", (run_id,)
    ):
        d = dict(r)
        for column in ISSUE_LINE_COLUMNS:  # the issue record's columns: read by `issue_fields`, never by the page or the files
            d.pop(column, None)
        d["numbers"] = _json_of(d.get("numbers_json"))
        d["code_compare"] = _json_of(d.get("code_compare_json"))
        named = _json_of(d.get("named_books_json"))
        d["named_books"] = named if isinstance(named, list) else []
        d["quote_unverified"] = (
            d.get("quote_unverified")
            if isinstance(d.get("quote_unverified"), str)
            else ""
        )
        out.append(d)
    return out


#: The states of a run that ENDED with lines to show: finished, or stopped early (run cap, lane closed, a fault).
ENDED = ("done", "stopped")


def latest_run(
    conn, paper_id: str, done_only: bool = True, *, ended: bool = False
) -> dict | None:
    """The paper's newest general run: `done_only` a finished one; `ended` a finished OR stopped one (what the page shows: a run
    that stopped early is shown as stopped, never hidden behind an older finished one); neither, any state."""
    if not has_tables(conn):
        return None
    where = (
        f" AND status IN ({','.join(repr(s) for s in ENDED)})"
        if ended
        else (" AND status = 'done'" if done_only else "")
    )
    row = conn.execute(
        f"SELECT * FROM {RUNS} WHERE paper_document_id = ?{where} ORDER BY created_at DESC, run_id DESC LIMIT 1",
        (paper_id,),
    ).fetchone()
    return _run_dict(row) if row else None


def unlisted_of_last(conn, paper_id: str) -> frozenset[str]:
    """The ids of the held rule books the paper's last finished general review wanted but were not on the list shown."""
    last = latest_run(conn, paper_id)
    if not last or not isinstance(last.get("unlisted"), list):
        return frozenset()
    return frozenset(str(d) for d in last["unlisted"])


# ---- saved checklists ----------------------------------------------------------------------------------------------------


def checklist_sha256(checklist: dict) -> str:
    """The checklist's fingerprint: sha256 of its canonical json (sorted keys, no spaces)."""
    body = json.dumps(
        checklist, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _book_ids(books) -> list[str]:
    ids = []
    for b in books or []:
        got = (
            b
            if isinstance(b, str)
            else (
                b.get("book") or b.get("id") or b.get("document_id")
            )  # the checklist names its books by `book` (A)
            if isinstance(b, dict)
            else None
        )
        if got:
            ids.append(str(got))
    return ids


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="seconds")


class DbChecklistStore:
    """Implements `aim_review.ChecklistStore` on `aim_checklists`. A new build never overwrites: the older row stays, `current = 0`."""

    def __init__(self, conn=None):
        self.conn = conn

    def _conn(self):
        if self.conn is None:
            self.conn = connect()
        return self.conn

    def get(self, key: str) -> dict | None:
        """The current checklist for the key, WITH a "sha256" key (the current row's fingerprint, so a reusing run records it), or
        None (also when the stored body cannot be read, or was not built from the standards alone)."""
        conn = self._conn()
        if not has_tables(conn):
            return None
        row = conn.execute(
            f"SELECT sha256, body_json, built_from FROM {CHECKLISTS} WHERE key = ? AND current = 1",
            (key,),
        ).fetchone()
        if row is None or row["built_from"] not in BUILT_FROMS:
            return None
        body = _json_of(row["body_json"])
        return {**body, SHA_KEY: row["sha256"]} if isinstance(body, dict) else None

    def keys(self) -> list[str]:
        """The keys that have a current checklist built from the standards alone, sorted."""
        conn = self._conn()
        if not has_tables(conn):
            return []
        return [
            r["key"]
            for r in conn.execute(
                f"SELECT key FROM {CHECKLISTS} WHERE current = 1 AND built_from IN (?, ?) ORDER BY key",
                BUILT_FROMS,
            )
        ]

    def put(self, key: str, checklist: dict, *, run_id: str, usd: float) -> str:
        """Save a checklist as the current one for the key; returns its sha256. Refused (ValueError) unless it was built from the
        standards alone: `built_from` must be one of BUILT_FROMS (never the paper)."""
        if (
            not isinstance(checklist, dict)
            or checklist.get("built_from") not in BUILT_FROMS
        ):
            raise ValueError(
                'a saved checklist must be built from "'
                + '" or "'.join(BUILT_FROMS)
                + '"'
            )
        # the "sha256" that `get` adds is not part of the body: a body put back unchanged keeps its fingerprint
        checklist = {k: v for k, v in checklist.items() if k != SHA_KEY}
        digest = checklist_sha256(checklist)
        conn = self._conn()
        _create(conn)
        ident = (
            checklist.get("identity")
            if isinstance(checklist.get("identity"), dict)
            else {}
        )
        items = checklist.get("items")
        conn.execute("SAVEPOINT aim_put_checklist")
        try:
            conn.execute(
                f"UPDATE {CHECKLISTS} SET current = 0 WHERE key = ? AND sha256 != ?",
                (key, digest),
            )
            if conn.execute(
                f"SELECT 1 FROM {CHECKLISTS} WHERE key = ? AND sha256 = ?",
                (key, digest),
            ).fetchone():
                conn.execute(
                    f"UPDATE {CHECKLISTS} SET current = 1 WHERE key = ? AND sha256 = ?",
                    (key, digest),
                )
            else:
                conn.execute(
                    f"INSERT INTO {CHECKLISTS} (key, sha256, current, kind, equipment_type, subject_key, built_from, body_json,"
                    " books_json, items, made_at, made_by_run, usd) VALUES (?,?,1,?,?,?,?,?,?,?,?,?,?)",
                    (
                        key,
                        digest,
                        ident.get("kind") or checklist.get("kind"),
                        ident.get("equipment_type") or checklist.get("equipment_type"),
                        ident.get("subject_key") or checklist.get("subject_key"),
                        checklist["built_from"],
                        json.dumps(checklist, ensure_ascii=False, sort_keys=True),
                        _dump(_book_ids(checklist.get("books"))),
                        len(items) if isinstance(items, list) else None,
                        _now(),
                        run_id,
                        usd,
                    ),
                )
            conn.execute("RELEASE SAVEPOINT aim_put_checklist")
        except BaseException:
            conn.execute("ROLLBACK TO SAVEPOINT aim_put_checklist")
            conn.execute("RELEASE SAVEPOINT aim_put_checklist")
            conn.commit()
            raise
        conn.commit()
        return digest


def checklists(conn) -> list[dict]:
    """The saved checklists, the current ones first then the older ones, newest first: key, kind, type, items, books (ids), built
    from, made at, sha256, current. No body (the body is the rule books' own text)."""
    if not has_tables(conn):
        return []
    out = []
    for r in conn.execute(
        f"SELECT * FROM {CHECKLISTS} ORDER BY current DESC, made_at DESC, key"
    ):
        out.append(
            {
                "key": r["key"],
                "kind": r["kind"],
                "equipment_type": r["equipment_type"],
                "items": r["items"],
                "books": _json_of(r["books_json"]) or [],
                "built_from": r["built_from"],
                "made_at": r["made_at"],
                "made_by_run": r["made_by_run"],
                "usd": r["usd"],
                "sha256": r["sha256"],
                "current": bool(r["current"]),
            }
        )
    return out
