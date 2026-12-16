"""THE CANONICAL ISSUE RECORD of the general review (ARCHITECTURE-CONSOLIDATION step 2): additive, written for new runs at store time.

  aim_issues       one row per issue of a run: the requirement key (rule book, checklist item, clause), where (the paper, its
                   revision then, the page), what (subject tag, deviation kind, corrective action), the evidence lines,
                   applicability, status and `decision_key` (the `comment_key` under which the engineer's decisions on it are held:
                   null until a later step joins decisions to issues; `aim_comment_decisions.issue_id` likewise).
  aim_issue_links  append-only: which line belongs to which issue, how (`relation`), decided by whom (code / ai / engineer), why, when.
  aim_lines        four nullable columns (`ISSUE_LINE_COLUMNS`): the checklist requirement id a focused line used to lose when it took
                   the comment's id (D9), who wrote the line (`producer`), the writer's own action, the paper's recorded equipment tag
                   its verified quote prints (`subject_tag`).

ONLY a run that recorded `ISSUE_RECORD` when it started (`aim_review_store.start_run`, column `aim_runs.issue_record_version`) gets
it, from data the pipeline already has (no AI call); a run made before, or a signed run, is never touched. Step 2 writes one issue
per line (`own`). Step 3 (`aim_review_issue_join`, every lane) then appends an `exact` link for each line that is the same issue as an
earlier one word for word (quote, page, field, class, action, comment sentence, tags and requirement), a `proposed_same` link for a
possible repeat, and a `kept_apart` link for the same field and page under two rule books (never joined); `joins` reads them back and `aim_review_ai_first.groups` shows each joined issue
as one row of its lines' own words. Nothing else reads the record to group, word or count rows (`aim_review_store.lines` leaves the
line columns out).
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3

from .aim_review_store import (
    DECISIONS,
    FAIL_BY_CODE,
    LINES,
    RUNS,
    SIGNOFFS,
    _json_of,
    has_tables,
)

ISSUES = "aim_issues"
ISSUE_LINKS = "aim_issue_links"
#: The marker a run records WHEN IT STARTS; a run without it (every run made before, signed or not) is left exactly as it was.
ISSUE_RECORD = "issue-1"
#: The line columns the record adds (`aim_lines`): kept out of `aim_review_store.lines`, read by `issue_fields`.
ISSUE_LINE_COLUMNS = ("requirement_item_id", "producer", "action", "subject_tag")
#: The keys a decided line carries for the record (`engine.to_line` passes them on); `subject_tag` is code's, read at store time.
LINE_KEYS = ("requirement_item_id", "producer", "action")
#: Who wrote a line (set by the step that made it, `aim_review.focused.review`); any other: "other".
PRODUCERS = ("writer", "checker", "sweep", "page pass", "judge", "code")
#: How a line is tied to an issue. Step 2 writes `own` (every line its own issue); step 3 appends `exact` (joined by code) and
#: `proposed_same` (not joined: the engineer to confirm) and `kept_apart` (two rule books on one point, never joined by code); step 4
#: (`aim_review_same_issue`, the connected Claude app) appends `ai_joined` (made by "ai": a flagged pair the AI judged one point and
#: code's guards passed). A line belongs to the issue of its LATEST `own` / `exact` / `ai_joined` link.
RELATIONS = ("own", "exact", "ai_joined", "proposed_same", "kept_apart")
MEMBER_RELATIONS = ("own", "exact", "ai_joined")
OWN_REASON = "one line, one issue"

_SCHEMA = (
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


def create(conn) -> None:
    """The two tables and the added columns, WITHOUT committing (called by `aim_review_store._create`). Additive, all nullable."""
    from .db import add_column_if_missing

    for statement in _SCHEMA:
        conn.execute(statement)
    add_column_if_missing(conn, RUNS, "issue_record_version", "TEXT")
    for column in ISSUE_LINE_COLUMNS:
        add_column_if_missing(conn, LINES, column, "TEXT")
    add_column_if_missing(conn, DECISIONS, "issue_id", "TEXT")


def line_keys(d: dict) -> dict:
    """The record's keys a decided line carries (only those its step set)."""
    return {k: d[k] for k in LINE_KEYS if d.get(k)}


def producer_of(c: dict) -> str:
    """A comment no step tagged (the observations' group Question): the writer for a W id, the checking engineer for an E id, else code."""
    cid = str(c.get("id") or "")
    return (
        "writer"
        if cid.startswith("W")
        else "checker"
        if cid.startswith("E")
        else "code"
    )


def deviation_kind(line: dict) -> str:
    """What kind of finding a stored line is (ONE function): question, value (code compared a value and it failed), not met, concern
    (an AI opinion), met, does not apply. Read from the line's own stored label, never from its words."""
    shown = str(line.get("shown_label") or "")
    if shown == "Question" or line.get("label") == "Question":
        return "question"
    if shown == FAIL_BY_CODE:
        return "value"
    words = {
        "Not met": "not met",
        "AI opinion": "concern",
        "Met": "met",
        "Does not apply": "does not apply",
    }
    return words.get(str(line.get("label") or ""), "question")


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


def subject_tag(tags: list[str], quote: str, field: str) -> str:
    """The paper's RECORDED equipment tags that stand in the line's verified quote (else in its field), joined; "" when none. Code's
    reading only: a tag the AI names but the record or the page does not hold is never a subject tag."""
    from .aim_review.contract_reqs import _token_in

    for text in (quote, field):
        got = [t for t in tags if text and _token_in(t, text)]
        if got:
            return ", ".join(got)
    return ""


def _paper_facts(conn, paper_id: str) -> tuple[list[str], str | None]:
    """The paper's recorded equipment tags and revision; none on a database without the classification record."""
    from .aim_review.contract_reqs import tags_of

    try:
        tags = tags_of(conn, paper_id)
        row = conn.execute(
            "SELECT revision FROM document_classification WHERE document_id = ?",
            (paper_id,),
        ).fetchone()
    except sqlite3.Error:
        return [], None
    return tags, (str(row[0]) if row and row[0] not in (None, "") else None)


def keep(conn, run_id: str, lines: list, now: str) -> None:
    """For a run that recorded `ISSUE_RECORD` (inside `finish_run`'s transaction): each stored line's record columns, and one issue
    per line with its `own` link. A run without the marker, or a signed one, is not touched. Its own savepoint: a fault here is logged
    by its class and the run's lines and row are stored as before (the record is then absent, never half written)."""
    try:
        row = conn.execute(
            f"SELECT paper_document_id, issue_record_version FROM {RUNS} WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        signed = conn.execute(
            f"SELECT 1 FROM {SIGNOFFS} WHERE run_id = ? LIMIT 1", (run_id,)
        ).fetchone()
    except (
        sqlite3.Error
    ):  # a database made before the marker column: an older run, left as it was
        return
    if row is None or row[1] != ISSUE_RECORD or signed:
        return
    conn.execute("SAVEPOINT aim_issue_record")
    try:
        _write(conn, run_id, str(row[0]), lines, now)
        conn.execute("RELEASE SAVEPOINT aim_issue_record")
    except Exception as exc:  # noqa: BLE001 - the record never stops a review's store; logged by its class only
        conn.execute("ROLLBACK TO SAVEPOINT aim_issue_record")
        conn.execute("RELEASE SAVEPOINT aim_issue_record")
        logging.getLogger(__name__).warning(
            "issue record not written (%s)", type(exc).__name__
        )


def _write(conn, run_id: str, paper_id: str, lines: list, now: str) -> None:
    tags, revision = _paper_facts(conn, paper_id)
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
        tag = subject_tag(tags, kept["quote"] or "", kept["field"] or "") or None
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
    _join(conn, run_id, now)


def _join(conn, run_id: str, now: str) -> None:
    """Step 3 (`aim_review_issue_join.plan`): the `exact`, `proposed_same` and `kept_apart` links over the lines just stored (line
    numbers only)."""
    from . import aim_review_issue_join as J

    cur = conn.execute(f"SELECT * FROM {LINES} WHERE run_id = ?", (run_id,))
    names = [d[0] for d in cur.description]
    lines = [dict(zip(names, r, strict=True)) for r in cur]
    issue = {
        r[0]: r[1]
        for r in conn.execute(
            f"SELECT line_no, issue_id FROM {ISSUE_LINKS} WHERE run_id = ? AND relation = 'own'",
            (run_id,),
        )
    }
    joined, apart = J.plan(lines)
    link = f"INSERT INTO {ISSUE_LINKS} (run_id, line_no, issue_id, relation, made_by, reason, made_at) VALUES (?,?,?,?,?,?,?)"
    for members, why in joined:
        lead = issue[members[0]]
        for n in members[1:]:
            conn.execute(link, (run_id, n, lead, "exact", "code", why, now))
            conn.execute(
                f"UPDATE {ISSUES} SET status = 'joined' WHERE run_id = ? AND issue_id = ?",
                (run_id, issue[n]),
            )
        conn.execute(
            f"UPDATE {ISSUES} SET evidence_lines_json = ? WHERE run_id = ? AND issue_id = ?",
            (json.dumps(members), run_id, lead),
        )
    for n, other, kind in apart:
        relation, why = J.APART[kind]
        conn.execute(link, (run_id, n, issue[other], relation, "code", why, now))


AI_REASON = "the AI judged these lines one decision for the contractor; code checked every pair (flagged, page or field, numbers)"


def ai_join(conn, run_id: str, groups: list[list[int]], now: str) -> int:
    """Step 4 (`aim_review_same_issue`; inside its write): for each group of lines the AI judged one point and code accepted, an
    `ai_joined` link (made by "ai") for every line of it, and of the issues its lines are in now, into the issue of its first line;
    the issues taken in are marked "joined". Line numbers only. Returns how many links were written."""
    member: dict[int, str] = {}
    for line_no, issue, relation in conn.execute(
        f"SELECT line_no, issue_id, relation FROM {ISSUE_LINKS} WHERE run_id = ? ORDER BY rowid",
        (run_id,),
    ):
        if relation in MEMBER_RELATIONS:
            member[int(line_no)] = issue
    link = f"INSERT INTO {ISSUE_LINKS} (run_id, line_no, issue_id, relation, made_by, reason, made_at) VALUES (?,?,?,?,?,?,?)"
    written = 0
    for group in groups:
        issues = {member[n] for n in group if n in member}
        target = member.get(min(group))
        if target is None:
            continue
        lines = sorted(n for n, i in member.items() if i in issues)
        for n in lines:
            if member[n] != target:
                conn.execute(
                    link, (run_id, n, target, "ai_joined", "ai", AI_REASON, now)
                )
                written += 1
        for issue in issues - {target}:
            conn.execute(
                f"UPDATE {ISSUES} SET status = 'joined' WHERE run_id = ? AND issue_id = ?",
                (run_id, issue),
            )
        conn.execute(
            f"UPDATE {ISSUES} SET evidence_lines_json = ? WHERE run_id = ? AND issue_id = ?",
            (json.dumps(lines), run_id, target),
        )
        for n in lines:
            member[n] = target
    return written


def joins(conn, run_id: str) -> dict:
    """{"groups": [[line numbers of one joined issue, ascending]], "apart": {line: (the lead line of the earlier issue it is kept
    apart from, "possible" | "books")}}, from the links (a line's issue is its LATEST member link); empty for a run made before.
    "by_ai" (only when any): the first line of each joined issue the AI judged one point (an `ai_joined` link, step 4,
    `aim_review_same_issue`), read only while its way-back switch is on or the review is signed (a signed review keeps what it was
    signed with). An issue a later join took in is followed to where its own line now is."""
    empty: dict = {"groups": [], "apart": {}}
    if not has_tables(conn):
        return empty
    try:
        rows = conn.execute(
            f"SELECT line_no, issue_id, relation FROM {ISSUE_LINKS} WHERE run_id = ? ORDER BY rowid",
            (run_id,),
        ).fetchall()
    except sqlite3.Error:  # a database made before the record: nothing joined
        return empty
    ai_read = any(r[2] == "ai_joined" for r in rows) and _ai_joins_shown(conn, run_id)
    member: dict[int, str] = {}
    how: dict[int, str] = {}
    own: dict[str, int] = {}
    apart: dict[int, tuple[str, str]] = {}
    for line_no, issue, relation in rows:
        if relation == "ai_joined" and not ai_read:
            continue
        if relation == "own":
            own[issue] = int(line_no)
        if relation in MEMBER_RELATIONS:
            member[int(line_no)], how[int(line_no)] = issue, relation
        elif relation in ("proposed_same", "kept_apart"):
            apart[int(line_no)] = (
                issue,
                "books" if relation == "kept_apart" else "possible",
            )
    by_issue: dict[str, list[int]] = {}
    for n, issue in sorted(member.items()):
        by_issue.setdefault(issue, []).append(n)
    lead = {issue: ns[0] for issue, ns in by_issue.items()}

    def now_of(
        i: str,
    ) -> str:  # the issue the earlier line's own issue is in now (a later join may have taken it in)
        return member.get(own.get(i, -1), i)

    out: dict = {
        "groups": [ns for ns in by_issue.values() if len(ns) > 1],
        "apart": {
            n: (lead[now_of(i)], k)
            for n, (i, k) in apart.items()
            if lead.get(now_of(i), n) != n
        },
    }
    by_ai = [ns[0] for ns in out["groups"] if any(how[n] == "ai_joined" for n in ns)]
    if by_ai:
        out["by_ai"] = by_ai
    return out


def _ai_joins_shown(conn, run_id: str) -> bool:
    """The AI's joins (step 4) are read while their way-back switch is on, and always for a signed review."""
    from .aim_review_same_issue import on

    if on():
        return True
    try:
        return (
            conn.execute(
                f"SELECT 1 FROM {SIGNOFFS} WHERE run_id = ? LIMIT 1", (run_id,)
            ).fetchone()
            is not None
        )
    except sqlite3.Error:
        return False


def issue_fields(conn, run_id: str) -> list[dict]:
    """Each line's record columns (`ISSUE_LINE_COLUMNS`) by `line_no`; null for a run made before the record."""
    if not has_tables(conn):
        return []
    sql = f"SELECT line_no, {', '.join(ISSUE_LINE_COLUMNS)} FROM {LINES} WHERE run_id = ? ORDER BY line_no"
    return [dict(r) for r in conn.execute(sql, (run_id,))]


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
