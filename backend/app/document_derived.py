"""What a document delete does to the OLDER tables that hold its text without a foreign key (owner, 16 Dec 2026, the approved
deletion design; filed in `document_refs.REGISTRY`, found by the source scan `tests/schema_scan.py`).

Three rules, the design's own:
  * derived text of the document (its OCR boxes, its drawing readings, its picture-reading states, the reuse cache of model answers
    about it) is DELETED with it, inside the delete's transaction;
  * review content that no engineer signed is ERASED IN PLACE (ids, states, people and dates stay): the older review's rule quotes
    from a deleted rule book, and the review-point decisions and added points on a deleted paper; when the older review of that
    paper was ISSUED (an issued copy exists), those rows are the signed record and are KEPT (sealed: every route that serves them
    needs the paper, and a deleted id is hidden from every narrow reader, `readable_refs`);
  * rules compiled from a deleted rule book: a rule still held (nobody decided on it) is deleted with its compile; a rule a person
    decided on is RETIRED (status 'retired', its quote erased; who decided and when stay). The append-only rule book (version 2:
    provenance and snapshots, never updated or deleted by trigger) cannot be erased, so the delete of a rule book it cites is
    REFUSED with a plain sentence, nothing removed.
Every function commits nothing; a table never made here is passed over.
"""

from __future__ import annotations

#: The sentence of a refused rule-book delete (`refusal`).
RULES_DECIDED_WORDS = (
    "This rule book cannot be deleted: {n} approved rule(s) rest on it. An administrator must retire those rules first;"
    " nothing was removed."
)


def _has(conn, table: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
        is not None
    )


def _columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def refusal(conn, document_id: str) -> str | None:
    """The sentence refusing the delete of a rule book the append-only rule book cites (`rulebook_provenance`,
    `rulebook_snapshot`), else None."""
    rules = snapshots = 0
    if _has(conn, "rulebook_provenance"):  # each rule version that quotes this book
        rules = conn.execute(
            "SELECT COUNT(DISTINCT rule_version_id) FROM rulebook_provenance WHERE standard_document_id = ?",
            (document_id,),
        ).fetchone()[0]
    if _has(
        conn, "rulebook_snapshot"
    ):  # a released book built from it, counted by its rules in force
        snapshots = conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(rules_in_force), 0) FROM rulebook_snapshot WHERE standard_document_id = ?",
            (document_id,),
        ).fetchone()
        if snapshots[0]:
            rules = max(rules, snapshots[1], 1)
    return RULES_DECIDED_WORDS.format(n=rules) if rules else None


def _delete(conn, table: str, column: str, document_id: str) -> int:
    if not _has(conn, table) or column not in _columns(conn, table):
        return 0
    return max(
        conn.execute(
            f"DELETE FROM {table} WHERE {column} = ?", (document_id,)
        ).rowcount,
        0,
    )


def _issued_paper(conn, document_id: str) -> bool:
    """An older review of this paper was issued (its signed copy exists): its point decisions are the signed record."""
    if not (_has(conn, "crs_issued_copies") and _has(conn, "review_runs")):
        return False
    return (
        conn.execute(
            "SELECT 1 FROM crs_issued_copies c JOIN review_runs r ON r.id = c.review_run_id"
            " WHERE r.submittal_document_id = ? LIMIT 1",
            (document_id,),
        ).fetchone()
        is not None
    )


def _erase(
    conn, table: str, key: str, document_id: str, columns: tuple[str, ...]
) -> int:
    from .document_refs import ERASED

    if not _has(conn, table):
        return 0
    have = _columns(conn, table)
    cols = [c for c in columns if c in have]
    if key not in have or not cols:
        return 0
    sets = ", ".join(f"{c} = CASE WHEN {c} IS NULL THEN NULL ELSE ? END" for c in cols)
    return max(
        conn.execute(
            f"UPDATE {table} SET {sets} WHERE {key} = ?",
            (*[ERASED] * len(cols), document_id),
        ).rowcount,
        0,
    )


def forget(conn, document_id: str) -> dict[str, int]:
    """Before the `documents` row goes: everything above but the OCR boxes (`forget_ocr_boxes`, after it). Rows changed by table."""
    out: dict[str, int] = {}
    out["page_picture_reads"] = _delete(
        conn, "page_picture_reads", "document_id", document_id
    )
    out["pid_drawing_readings"] = _delete(
        conn, "pid_drawing_readings", "document_id", document_id
    )
    out["agent_review_answer"] = _delete(
        conn, "agent_review_answer", "submittal_document_id", document_id
    )
    # rules still held (no person decided on them): derived rows of the rule book, deleted with their compile runs; a rule a
    # person decided on is retired, its quote erased
    if _has(conn, "compiled_rules"):
        from .document_refs import ERASED

        out["compiled_rules_retired"] = max(
            conn.execute(
                "UPDATE compiled_rules SET status = 'retired', quote = ? WHERE standard_document_id = ? AND status != 'held'",
                (ERASED, document_id),
            ).rowcount,
            0,
        )
        out["compiled_rules"] = max(
            conn.execute(
                "DELETE FROM compiled_rules WHERE standard_document_id = ? AND status = 'held'",
                (document_id,),
            ).rowcount,
            0,
        )
        if _has(conn, "compile_runs"):
            out["compile_runs"] = max(
                conn.execute(
                    "DELETE FROM compile_runs WHERE standard_document_id = ?"
                    " AND id NOT IN (SELECT run_id FROM compiled_rules)",
                    (document_id,),
                ).rowcount,
                0,
            )
    # the older review: a rule's quote from the deleted rule book, erased in place unless that review was issued
    if _has(conn, "agent_review_rule"):
        issued_runs = set()
        if _has(conn, "crs_issued_copies"):
            issued_runs = {
                r[0]
                for r in conn.execute("SELECT review_run_id FROM crs_issued_copies")
            }
        from .document_refs import ERASED

        n = 0
        for row in conn.execute(
            "SELECT run_id, rule_key FROM agent_review_rule WHERE standard_document_id = ? AND quote IS NOT NULL",
            (document_id,),
        ).fetchall():
            if row[0] in issued_runs:
                continue
            n += conn.execute(
                "UPDATE agent_review_rule SET quote = ? WHERE run_id = ? AND rule_key = ?",
                (ERASED, row[0], row[1]),
            ).rowcount
        out["agent_review_rule"] = n
    # the review-point decisions and added points on a deleted paper: erased in place unless its older review was issued
    if not _issued_paper(conn, document_id):
        out["review_point_decision"] = _erase(
            conn,
            "review_point_decision",
            "paper_document_id",
            document_id,
            ("text", "original", "reason"),
        )
        out["review_point_added"] = _erase(
            conn, "review_point_added", "paper_document_id", document_id, ("text",)
        )
    return {k: v for k, v in out.items() if v}


#: The OCR box tables are append-only by trigger; a row may be deleted only once its document is gone (`ocr_box_import`).
def forget_ocr_boxes(conn, document_id: str) -> int:
    """AFTER the `documents` row is deleted (same transaction): the document's OCR boxes and their page records."""
    return sum(
        _delete(conn, table, "document_id", document_id)
        for table in ("ocr_box", "ocr_box_page")
    )
