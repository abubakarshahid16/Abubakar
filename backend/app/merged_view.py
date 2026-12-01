"""What the screens are told about a merged PDF and its parts (WP008). Reads only.

On a MERGED FILE: how many parts, how many are done, how many were added and how many were already held.
On a PART: which merged file it came from and where (its page n is page first_page + n - 1 of the merged file),
so the evidence viewer can say "page 3 (page 41 of the merged file)".

ACCESS (rule 5): a merged file, a part or a held twin the caller may not read is never named: the link is left
out and only counted.
"""

from __future__ import annotations

from . import access, merged_state
from .db import connect

WRITTEN, DUPLICATE, PLANNED = "written", "duplicate", "planned"


#: What a summary says when a person picks a merged file (`analysis.collection_summary`).
SPLIT_WORDS = "This file was split into separate documents: pick those."
SPLITTING_WORDS = (
    "This file is being split into separate documents: pick those once they are ready."
)


def kept_apart(conn, ids) -> frozenset[str]:
    """Which of these documents are kept apart from the counts (`merged_state.kept_apart_sql`: split, or being split)."""
    ids = sorted(ids)
    if not ids:
        return frozenset()
    rows = conn.execute(
        f"SELECT id FROM {merged_state.kept_apart_sql()} WHERE id IN ({_marks(ids)})",
        ids,
    )
    return frozenset(r[0] for r in rows)


def _marks(ids: list[str]) -> str:
    return ",".join("?" * len(ids))


def may_split(conn, document_id: str, scope: access.AccessScope) -> bool:
    """An administrator, or the person who uploaded the file (the grants written at its upload carry their id)."""
    if scope.is_admin:
        return True
    return (
        scope.user_id is not None
        and conn.execute(
            "SELECT 1 FROM document_role_access WHERE document_id = ? AND granted_by = ?",
            (document_id, scope.user_id),
        ).fetchone()
        is not None
    )


def may_withdraw(plan, scope: access.AccessScope) -> bool:
    """An administrator, or the person who accepted the split."""
    return scope.is_admin or (
        scope.user_id is not None and plan["accepted_by"] == scope.user_id
    )


def _counts(conn, parent_id: str) -> dict:
    states = {
        r["state"]: r["n"]
        for r in conn.execute(
            "SELECT state, COUNT(*) AS n FROM merged_pdf_parts WHERE parent_id = ? GROUP BY state",
            (parent_id,),
        )
    }
    elsewhere = conn.execute(
        "SELECT COUNT(*) FROM merged_pdf_parts WHERE parent_id = ? AND held_other_access = 1",
        (parent_id,),
    ).fetchone()[0]
    return {
        "parts_done": states.get(WRITTEN, 0) + states.get(DUPLICATE, 0),
        "parts_added": states.get(WRITTEN, 0),
        "parts_already_held": states.get(DUPLICATE, 0),
        "parts_held_other_access": elsewhere,
    }


def _splits(conn, ids: list[str], scope: access.AccessScope) -> dict[str, dict]:
    plans = conn.execute(
        f"SELECT * FROM merged_pdf_plans WHERE outcome IN ('merged', 'offer') AND document_id IN ({_marks(ids)})",
        ids,
    ).fetchall()
    out: dict[str, dict] = {}
    for plan in plans:
        doc = plan["document_id"]
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc,)).fetchone()
        offer = merged_state.offer_shown(plan, row, conn)
        running = merged_state.active(plan, row)
        if plan["finished_at"] is None and not (offer or running):
            continue  # kept, never shown: too few parts for a button (`merged_state.OFFER_MIN_PARTS`), or not running
        out[doc] = {
            "method": plan["method"],
            "offer": offer,
            "may_split": offer and may_split(conn, doc, scope),
            "may_withdraw": running
            and plan["accepted_at"] is not None
            and may_withdraw(plan, scope),
            "error": plan["error"],
            "parts_total": plan["parts_total"],
            **_counts(conn, doc),
            "finished": plan["finished_at"] is not None,
        }
    return out


def _parents(conn, ids: list[str], scope: access.AccessScope) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for row in conn.execute(
        f"SELECT p.child_id, p.parent_id, p.first_page, p.last_page, p.method, p.incomplete_note, d.filename"
        f" FROM merged_pdf_parts p JOIN documents d ON d.id = p.parent_id WHERE p.child_id IN ({_marks(ids)})",
        ids,
    ):
        if not scope.may_read(row["parent_id"]) or row["child_id"] in out:
            continue
        out[row["child_id"]] = {
            "parent_id": row["parent_id"],
            "parent_filename": row["filename"],
            "first_page": row["first_page"],
            "last_page": row["last_page"],
            "method": row["method"],
            "incomplete_note": row["incomplete_note"],
        }
    return out


def fields_for(ids: list[str], scope: access.AccessScope) -> dict[str, dict]:
    """`split` and `part_of` for each of these documents (ids the route already selected for this caller)."""
    if not ids:
        return {}
    conn = connect()
    splits, parents = _splits(conn, ids, scope), _parents(conn, ids, scope)
    return {doc: {"split": splits.get(doc), "part_of": parents.get(doc)} for doc in ids}


def parts(parent_id: str, scope: access.AccessScope) -> list[dict]:
    """Every part of one merged file, in page order. A linked document the caller may not read is not named."""
    out = []
    for row in (
        connect()
        .execute(
            "SELECT * FROM merged_pdf_parts WHERE parent_id = ? ORDER BY part_no",
            (parent_id,),
        )
        .fetchall()
    ):
        held = row["duplicate_of"]
        revised = row["revision_of"]
        out.append(
            {
                "part_no": row["part_no"],
                "first_page": row["first_page"],
                "last_page": row["last_page"],
                "method": row["method"],
                "title": row["title"],
                "incomplete_note": row["incomplete_note"],
                "state": row["state"],
                "document_id": row["child_id"]
                if row["child_id"] and scope.may_read(row["child_id"])
                else None,
                "already_held_as": held if held and scope.may_read(held) else None,
                "already_held_note": row["duplicate_note"],
                "held_other_access": bool(row["held_other_access"]),
                "error": row["error"],
                "may_be_revision_of": revised
                if revised and scope.may_read(revised)
                else None,
            }
        )
    return out


def pages_through_parts(
    conn, parent_id: str, allowed=lambda child_id: True
) -> list[tuple[int, str]]:
    """A merged file split by itself was never read in whole: its text is its parts' pages, numbered as pages of
    the merged file (a part's page n is the merged file's page first_page + n - 1). Parts it WROTE only, and only
    those `allowed` lets through (a caller's block check applies to each part as to the merged file). A technical
    query whose attachment is such a file reads it this way."""
    parts = conn.execute(
        "SELECT child_id FROM merged_pdf_parts WHERE parent_id = ? AND state = 'written' AND child_id IS NOT NULL",
        (parent_id,),
    ).fetchall()
    wanted = [r[0] for r in parts if allowed(r[0])]
    if not wanted:
        return []
    return [
        (int(r[0]), str(r[1] or ""))
        for r in conn.execute(
            "SELECT p.first_page + pg.page_no - 1, pg.text FROM merged_pdf_parts p"
            " JOIN pages pg ON pg.document_id = p.child_id"
            f" WHERE p.parent_id = ? AND p.child_id IN ({_marks(wanted)}) ORDER BY 1",
            (parent_id, *wanted),
        )
    ]
