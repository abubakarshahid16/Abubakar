"""CRS Round 2's stored record (`aim_round2`): ONE row per run that is a Round 2 (which earlier paper and review, how they were
linked) and ONE row per earlier comment, written when the review STARTS (in the start's own transaction) with its status
"pending", and given its status when the review ends (`keep`). Every earlier comment keeps its row on every path: a step that
did not run, failed or was not answered leaves "not checked" with the reason, so the page, this table and the sheet always hold
the same rows (completeness, `aim_round2_sheet.extend_report`). Local data only; nothing here is sent anywhere.
"""

from __future__ import annotations

import json
import logging

log = logging.getLogger(__name__)

RUNS = "aim_round2_runs"
ROWS = "aim_round2_rows"

PENDING = "pending"
CLOSED_AI = "closed"
CLOSED_CODE = "closed_by_code"
OPEN_AI = "open"
OPEN_CODE = "open_by_code"
NOT_CHECKED = "not_checked"
#: What a person sees for each status. Only code's own comparison earns "compared by code"; everything else is the AI's, to be
#: checked by an engineer (honesty rule).
WORDS = {
    CLOSED_AI: "Closed (AI, to be checked)",
    CLOSED_CODE: "Closed, compared by code",
    OPEN_AI: "Still open (AI, to be checked)",
    OPEN_CODE: "Still open, compared by code",
    NOT_CHECKED: "Not checked",
    PENDING: "Not checked",
}
CLOSED = (CLOSED_AI, CLOSED_CODE)
OPEN = (OPEN_AI, OPEN_CODE)
STOPPED_BEFORE = "the review stopped before the Round 2 step ({why})"
NOT_RECORDED = "no status was recorded for this comment"

_SCHEMA = (
    f"""CREATE TABLE IF NOT EXISTS {RUNS} (
        run_id              TEXT PRIMARY KEY,
        earlier_document_id TEXT NOT NULL,
        earlier_run_id      TEXT NOT NULL,
        earlier_revision    TEXT,
        how                 TEXT,
        signed              INTEGER,
        comments            INTEGER NOT NULL,
        removed             INTEGER
    )""",
    f"""CREATE TABLE IF NOT EXISTS {ROWS} (
        run_id          TEXT NOT NULL,
        n               INTEGER NOT NULL,
        earlier_n       INTEGER,
        field           TEXT,
        title           TEXT,
        comment         TEXT,
        we_ask          TEXT,
        paper_says      TEXT,
        earlier_page    INTEGER,
        standard        TEXT,
        clause          TEXT,
        books_json      TEXT,
        numbers_json    TEXT,
        earlier_status  TEXT,
        status          TEXT NOT NULL,
        page            INTEGER,
        quote           TEXT,
        reason          TEXT,
        compared        TEXT,
        code_limit_json TEXT,
        PRIMARY KEY (run_id, n)
    )""",
)
_ROW_COLUMNS = (
    "run_id", "n", "earlier_n", "field", "title", "comment", "we_ask", "paper_says", "earlier_page", "standard", "clause",
    "books_json", "numbers_json", "earlier_status", "status", "code_limit_json",
)  # fmt: skip


def ensure(conn) -> None:
    """The two tables, WITHOUT committing (the start's transaction commits them). A table made before the code-read limit had its
    own column gets it (empty on its older rows: no limit, so Round 2 gives the AI's status there)."""
    for statement in _SCHEMA:
        conn.execute(statement)
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({ROWS})")}
    if "code_limit_json" not in have:
        conn.execute(f"ALTER TABLE {ROWS} ADD COLUMN code_limit_json TEXT")


def has_tables(conn) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (RUNS,)
        ).fetchone()
        is not None
    )


def _page(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def record(conn, run_id: str, block: dict, comments: list[dict], removed: int) -> None:
    """The Round 2 record of a starting run and one PENDING row per earlier comment, WITHOUT committing (the start's transaction)."""
    ensure(conn)
    conn.execute(
        f"INSERT INTO {RUNS} (run_id, earlier_document_id, earlier_run_id, earlier_revision, how, signed, comments, removed)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (run_id, block["earlier_document_id"], block["earlier_run_id"], block.get("earlier_revision"), block.get("how"),
         1 if block.get("signed") else 0, len(comments), int(removed or 0)),
    )  # fmt: skip
    rows = [
        (run_id, n, c.get("earlier_n"), c.get("field") or "", c.get("title") or "", c.get("comment") or "", c.get("we_ask") or "",
         c.get("paper_says") or "", _page(c.get("page")), c.get("standard") or "", c.get("clause") or "",
         json.dumps(list(c.get("books") or [])), json.dumps(c["numbers"]) if c.get("numbers") else None,
         c.get("status") or "", PENDING, json.dumps(c["code_limit"]) if c.get("code_limit") else None)
        for n, c in enumerate(comments, 1)
    ]  # fmt: skip
    conn.executemany(
        f"INSERT INTO {ROWS} ({', '.join(_ROW_COLUMNS)}) VALUES ({','.join('?' * len(_ROW_COLUMNS))})",
        rows,
    )


def run_record(conn, run_id: str) -> dict | None:
    if conn is None or not run_id or not has_tables(conn):
        return None
    row = conn.execute(f"SELECT * FROM {RUNS} WHERE run_id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


def earlier_ids(conn, run_id: str) -> frozenset[str]:
    """The earlier paper of a Round 2 run ({} for any other run): it is not a rule book, so the method never reads it as one."""
    rec = run_record(conn, run_id)
    return frozenset({rec["earlier_document_id"]}) if rec else frozenset()


def rows(conn, run_id: str) -> list[dict]:
    """Every earlier comment's row of the run, in order; `books`, `numbers` (the judge's) and `code_limit` (code's) read back."""
    if not has_tables(conn):
        return []
    out = []
    for r in conn.execute(
        f"SELECT * FROM {ROWS} WHERE run_id = ? ORDER BY n", (run_id,)
    ):
        d = dict(r)
        d["books"] = _json(d.get("books_json"), [])
        d["numbers"] = _json(d.get("numbers_json"), None)
        # code's own limit (`aim_review.round2.code_limit`): its own column, never a key of the judge's numbers
        d["code_limit"] = _json(d.get("code_limit_json"), None)
        out.append(d)
    return out


def count(conn, run_id: str) -> int:
    """The database side of the completeness comparison: a count of its own."""
    if not has_tables(conn):
        return 0
    return int(
        conn.execute(
            f"SELECT COUNT(*) FROM {ROWS} WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
    )


def _json(text, default):
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


def _stop_code(result: dict) -> str:
    words = str(result.get("stop_reason") or result.get("status") or "not finished")
    return words.split(":", 1)[0].strip()[:80] or "not finished"


def keep(conn, run_id: str, result: dict | None) -> None:
    """Give every PENDING earlier comment of the run its status: the step's answer (`result["round2"]["rows"]`, by row number),
    else "not checked" with the reason (the step did not run, or gave nothing for it). Commits. Never raises: a failure is logged
    by its class and the rows stay pending (shown as not checked)."""
    from . import sealed_delete

    try:
        if run_record(conn, run_id) is None:
            return
        sealed_delete.refuse_write(conn, run_id)  # a run whose paper is gone, or sealed: its rows stay as they are
        got = (result or {}).get("round2") or {}
        by_n = {r.get("n"): r for r in got.get("rows") or [] if isinstance(r, dict)}
        why = got.get("why") or STOPPED_BEFORE.format(why=_stop_code(result or {}))
        with conn:
            for r in rows(conn, run_id):
                if r["status"] != PENDING:
                    continue
                a = by_n.get(r["n"]) or {"status": NOT_CHECKED, "reason": why}
                status = (
                    a.get("status")
                    if a.get("status") in WORDS and a.get("status") != PENDING
                    else NOT_CHECKED
                )
                conn.execute(
                    f"UPDATE {ROWS} SET status = ?, page = ?, quote = ?, reason = ?, compared = ? WHERE run_id = ? AND n = ?",
                    (status, _page(a.get("page")), a.get("quote") or "", a.get("reason") or "", a.get("compared") or "",
                     run_id, r["n"]),
                )  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - the review's own lines are stored; the rows stay pending and show as not checked
        log.warning("round 2 statuses not stored (%s)", type(exc).__name__)
