"""What the screens are told about a merged PDF and its parts (WP008). Reads only.

On a MERGED FILE: how many parts, how many are done, how many were added and how many were already held.
On a PART: which merged file it came from and where (its page n is page first_page + n - 1 of the merged file),
so the evidence viewer can say "page 3 (page 41 of the merged file)".

ACCESS (rule 5): a merged file, a part or a held twin the caller may not read is never named: the link is left
out and only counted.
"""

from __future__ import annotations

from . import access
from .db import connect

WRITTEN, DUPLICATE, PLANNED = "written", "duplicate", "planned"


def _marks(ids: list[str]) -> str:
    return ",".join("?" * len(ids))


def _splits(conn, ids: list[str]) -> dict[str, dict]:
    plans = conn.execute(
        f"SELECT document_id, method, parts_total, finished_at FROM merged_pdf_plans"
        f" WHERE outcome = 'merged' AND document_id IN ({_marks(ids)})",
        ids,
    ).fetchall()
    out: dict[str, dict] = {}
    for plan in plans:
        counts = {
            r["state"]: r["n"]
            for r in conn.execute(
                "SELECT state, COUNT(*) AS n FROM merged_pdf_parts WHERE parent_id = ? GROUP BY state",
                (plan["document_id"],),
            )
        }
        out[plan["document_id"]] = {
            "method": plan["method"],
            "parts_total": plan["parts_total"],
            "parts_done": counts.get(WRITTEN, 0) + counts.get(DUPLICATE, 0),
            "parts_added": counts.get(WRITTEN, 0),
            "parts_already_held": counts.get(DUPLICATE, 0),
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
    splits, parents = _splits(conn, ids), _parents(conn, ids, scope)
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
            }
        )
    return out
