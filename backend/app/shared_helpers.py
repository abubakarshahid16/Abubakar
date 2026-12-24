"""Small helpers several modules need, written once.

Nothing from the app is imported here, so any module may import this one
without a cycle. Each helper was an exact copy in two or more modules.
"""
from __future__ import annotations

import json
import re


def has_table(conn, name: str) -> bool:
    """Whether the database holds this table."""
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return found is not None


def table_names(conn) -> set[str]:
    return {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def scope_clause(
    allowed_document_ids: frozenset[str], column: str
) -> tuple[str, list[str]]:
    """A WHERE fragment restricting `column` to the caller's grants.

    Shaped after `metrics._where`, with one deliberate difference: there is no
    `None` meaning corpus-wide. "No restriction" is not a state a caller may
    express. An admin's breadth arrives as a wide id set from
    `access.scope_for_user`, through the same parameter as everyone else's.

    An EMPTY set is not "everything". It means the caller holds no grants, and
    `1 = 0` is the honest translation of that.
    """
    if not allowed_document_ids:
        return " WHERE 1 = 0", []
    marks = ",".join("?" for _ in allowed_document_ids)
    return f" WHERE {column} IN ({marks})", sorted(allowed_document_ids)


def contains_words(haystack: str, needle: str) -> bool:
    """Whole-word containment on already-folded text.

    WHOLE WORDS, for `match_by_containment`'s reason: "design pressure" must
    not be found inside "redesign pressure". The lookarounds are used instead
    of `\\b` because a subject or a unit can end in a bracket - "noise level
    dB(A)" - where `\\b` asks about the wrong character.
    """
    if not needle:
        return False
    return re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", haystack) is not None


def rejection_counts(rejected: list[dict]) -> dict:
    """`{reason: n}`, for the sentence a caller has to be able to write:
    "12 proposals rejected: 3 quote-not-in-sentence, 1 value-not-in-quote"."""
    counts: dict = {}
    for r in rejected:
        counts[r["reason"]] = counts.get(r["reason"], 0) + 1
    return counts


def json_object(raw: str | None) -> dict:
    """The stored JSON object, or an empty one when it is missing or unreadable."""
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}
