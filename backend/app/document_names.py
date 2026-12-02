"""The shown name of a document, in ONE place (WP011; owner, 2 Dec 2026).

An automatically made name can be wrong. An authorised engineer may correct what is SHOWN, and only that:
  - `documents.display_name` (NULL = nothing chosen) holds the shown name; `documents.filename` stays the automatic name
    and is what the code goes by (the file kind, the register block, the stored file). Nothing here touches the id, the
    checksum, the stored file, the chunks and index, the grants, the role, the classification, a citation or a review run.
  - `document_name_history` keeps every rename: the old name, the new name, who, when. It is never updated or deleted
    (triggers refuse both). The first rename records the automatic name as the old name. Undo is another rename.
  - `shown(row)` is the one resolver; `shown_sql` is the same rule for a query; `shown_by_ids` for a list of ids.
Names keep only the characters every upload's file name keeps (letters, digits, space, dot, underscore, dash), at most
150, no control characters.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from .db import connect

MAX_CHARS = 150
_UNSAFE = re.compile(r"[^A-Za-z0-9._ -]")


class InvalidName(ValueError):
    """The name is not acceptable; the message is plain words for the person."""


def shown_sql(alias: str = "d") -> str:
    """SQL for the shown name of `documents` aliased `alias` (display name if set, else the automatic one)."""
    a = f"{alias}." if alias else ""
    return f"COALESCE(NULLIF({a}display_name, ''), {a}filename)"


def shown(row) -> str:
    """The name to show for a documents row (a sqlite Row or a dict)."""
    keys = row.keys()
    chosen = row["display_name"] if "display_name" in keys else None
    return chosen if chosen else row["filename"]


def shown_by_ids(ids) -> dict[str, str]:
    """{document id: shown name} for the ids given (an id that does not exist is left out)."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    rows = connect().execute(f"SELECT d.id, {shown_sql('d')} AS name FROM documents d WHERE d.id IN ({marks})", ids)
    return {r["id"]: r["name"] for r in rows}


def validate(raw) -> str:
    if not isinstance(raw, str):
        raise InvalidName("the name must be text")
    if any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise InvalidName("the name may not hold control characters")
    name = " ".join(raw.split())
    if not name:
        raise InvalidName("the name may not be empty")
    if len(name) > MAX_CHARS:
        raise InvalidName(f"the name may be at most {MAX_CHARS} characters")
    if _UNSAFE.search(name):
        raise InvalidName("use only letters, digits, space, dot, underscore and dash")
    return name


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def history(document_id: str) -> list[dict]:
    rows = connect().execute(
        "SELECT h.old_name, h.new_name, h.renamed_by, h.renamed_at,"
        " COALESCE(NULLIF(u.display_name, ''), u.email) AS renamed_by_name"
        " FROM document_name_history h LEFT JOIN users u ON u.id = h.renamed_by"
        " WHERE h.document_id = ? ORDER BY h.id", (document_id,)).fetchall()
    return [dict(r) for r in rows]


def rename(document_id: str, raw_name, user_id: str | None) -> dict:
    """Set the shown name and record it, in one transaction. A name equal to the one shown now changes nothing."""
    name = validate(raw_name)
    conn = connect()
    with conn:
        row = conn.execute("SELECT filename, display_name FROM documents WHERE id = ?", (document_id,)).fetchone()
        if row is None:
            raise KeyError(document_id)
        current = shown(row)
        if name == current:
            return {"document_id": document_id, "name": current, "changed": False}
        conn.execute("UPDATE documents SET display_name = ? WHERE id = ?", (name, document_id))
        conn.execute(
            "INSERT INTO document_name_history (document_id, old_name, new_name, renamed_by, renamed_at)"
            " VALUES (?, ?, ?, ?, ?)", (document_id, current, name, user_id, _now()))
    return {"document_id": document_id, "name": name, "changed": True}
