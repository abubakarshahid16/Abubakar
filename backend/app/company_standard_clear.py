"""A NEW STANDARD WHOSE NUMBER AND EDITION ARE CLEAR COMES INTO USE BY ITSELF (owner, 24 Dec 2026, in place of the rule of 8 Oct 2026
that an administrator confirms each one; an unclear one is still asked about).

A standard that `company_standard_confirm` holds is CLEAR when all of this is so:
  * its number is known: recorded, printed on it, in its file name, or in the publisher's list (`document_register_shown`);
  * its edition is known: a revision or an issue date from the same places;
  * no other standard in the library carries that number. With two files somebody has to say which one governs, so neither moves. A file
    set aside as the copy of another (`document_copies`) is no second file;
  * it is read to its end and has words to search.
It is then confirmed with the words of `NAME` and the reason, once, in the audit log. Nothing else changes: an administrator still marks a
standard as replaced, and what an administrator confirmed stays. Way back: COMPANY_STANDARD_CLEAR_BY_ITSELF=false.
"""

from __future__ import annotations

import json
import logging
import re
import threading

from . import company_standard_confirm, document_copies, document_register_shown, errors
from . import document_register as R
from .config import settings
from .db import connect

log = logging.getLogger(__name__)

#: Who confirmed it, where an administrator's name would stand.
NAME = "the app: number and edition are clear"
#: The held standards the last look left held: while nothing new is held there is nothing to do.
_LEFT: set[frozenset[str]] = set()
_LOCK = threading.Lock()


def _key(number: str | None) -> str | None:
    key = R.number_key(number)
    return key if key and re.search(r"\d", key) else None


def look(conn=None) -> dict[str, dict]:
    """{held standard: {"clear": bool, "why": words, "number", "edition"}}. Reads only."""
    from .standards import COMPANY_STANDARD

    conn = conn or connect()
    held = {row["id"] for row in company_standard_confirm.list_held()}
    if not held:
        return {}
    rows = {r["id"]: dict(r) for r in conn.execute(
        "SELECT d.id, d.filename, d.status, c.document_number AS number, c.revision, c.document_date AS date,"
        " EXISTS (SELECT 1 FROM chunks k WHERE k.document_id = d.id) AS words FROM documents d"
        " JOIN document_classification c ON c.document_id = d.id WHERE c.document_role = ?", (COMPANY_STANDARD,))}  # fmt: skip
    shown = document_register_shown.for_documents(
        conn, {d: r["filename"] for d, r in rows.items()}
    )
    for doc_id, row in rows.items():
        for field in ("number", "revision", "date"):
            row[field] = row[field] or shown.get(doc_id, {}).get(field, (None,))[0]
    copies = document_copies.aside(conn)
    files: dict[str, int] = {}
    for doc_id, row in rows.items():
        if (key := _key(row["number"])) and doc_id not in copies:
            files[key] = files.get(key, 0) + 1
    out = {}
    for doc_id in held & rows.keys():
        row = rows[doc_id]
        key, edition = _key(row["number"]), row["revision"] or row["date"]
        if not key:
            why = "its number is not known"
        elif files.get(key, 0) > 1:
            why = "another file carries the same number"
        elif not edition:
            why = "it shows no revision and no issue date"
        elif row["status"] != "ready" or not row["words"]:
            why = "it is not read, or has no words to search"
        else:
            why = ""
        out[doc_id] = {
            "clear": not why,
            "why": why,
            "number": row["number"],
            "edition": edition,
        }
    return out


def confirm_clear(conn=None) -> int:
    """Bring the clear ones into use; how many. Asks nobody and touches no other standard."""
    conn = conn or connect()
    clear = {d: seen for d, seen in look(conn).items() if seen["clear"]}
    done = 0
    with conn:
        for doc_id, seen in sorted(clear.items()):
            at = company_standard_confirm._now()
            if conn.execute(
                "INSERT OR IGNORE INTO company_standard_confirmations (document_id, confirmed_by, confirmed_by_name, confirmed_at)"
                " VALUES (?, NULL, ?, ?)", (doc_id, NAME, at)).rowcount:  # fmt: skip
                conn.execute(
                    "INSERT INTO audit_events (at, actor_user_id, actor_username, action, resource_type, resource_id, outcome, detail)"
                    " VALUES (?, NULL, ?, ?, 'document', ?, 'ok', ?)",
                    (at, NAME, company_standard_confirm.CONFIRMED_ACTION, doc_id,
                     json.dumps({"number": seen["number"], "edition": seen["edition"]})))  # fmt: skip
                done += 1
    return done


def step() -> bool:
    """The reading worker's idle step: True when a standard came into use. A look costs a second, so it is made only when the set of
    held standards is another than after the last look."""
    if not settings.company_standard_clear_by_itself:
        return False
    with _LOCK:
        try:
            held = company_standard_confirm.held_everywhere()
            if not held or held in _LEFT:
                return False
            done = confirm_clear()
            _LEFT.clear()
            _LEFT.add(company_standard_confirm.held_everywhere())
        except Exception as exc:  # noqa: BLE001 - never stops the reading of papers; the standards stay held
            return errors.fell_back(
                "company_standard_clear: a look failed, logged; the standards stay held",
                exc,
                False,
            )
    if done:
        log.info(
            "company standards: %d with a clear number and edition came into use", done
        )
    return done > 0
