"""A NEW STANDARD WHOSE NUMBER AND EDITION ARE CLEAR COMES INTO USE BY ITSELF (owner, 24 Dec 2026, in place of the rule of 8 Oct 2026
that an administrator confirms each one; an unclear one is still asked about).

A standard that `company_standard_confirm` holds is CLEAR when all of this is so:
  * its number is known: recorded, printed on it, in its file name, or in the publisher's list (`document_register_shown`);
  * its edition is known: a revision or an issue date the paper itself shows. The publisher's list does not count here: it says which
    edition was issued, not which one this file is;
  * no other standard in the library carries that number, nor one that a review reads as the same (`_names`). With two files somebody has to say which one governs, so neither moves. A file
    set aside as the copy of another (`document_copies`), or marked as replaced, is no second file;
  * it is read to its end, has words to search, and came in at least `SETTLED_HOURS` ago: a load brings two editions hours apart, and
    the first one must not come into use because it was read first.
It is then confirmed with the words of `NAME` and the reason, once, in the audit log. Nothing else changes: an administrator still marks a
standard as replaced, and what an administrator confirmed stays. A confirmation of the app's own opens reviews only: the lane that
sends rule text to Claude (`standards_lane`) still asks for a person's. Way back: COMPANY_STANDARD_CLEAR_BY_ITSELF=false.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import UTC, datetime, timedelta

from . import (
    company_standard_confirm,
    document_copies,
    document_issuer_list,
    document_register_shown,
    errors,
    standard_ids,
)
from . import document_register as R
from .config import settings
from .db import connect

log = logging.getLogger(__name__)

#: Who confirmed it, where an administrator's name would stand.
NAME = "the app: number and edition are clear"
#: A standard younger than this waits: its other edition may still be on the way.
SETTLED_HOURS = 24
#: A look is made when the held standards are others than after the last one, and else after this long: a paper gets its words or its
#: number later. After a failed look nothing is tried before this time either.
AGAIN_SECONDS = 600
_STATE: dict = {"left": None, "next": 0.0}
_LOCK = threading.Lock()


def _key(number: str | None) -> str | None:
    key = R.number_key(number)
    return key if key and re.search(r"\d", key) else None


def _names(row: dict) -> set[str]:
    """What a file answers to: the number shown, and the number a review reads in its file name (`standard_ids`), which can be shorter."""
    read = standard_ids.parse(re.sub(r"\.[A-Za-z0-9]{1,5}$", "", row["filename"] or ""))
    return {k for k in (_key(row["number"]), read and "read " + read.key()) if k}


def look(conn=None) -> dict[str, dict]:
    """{held standard: {"clear": bool, "why": words, "number", "edition"}}. Reads only."""
    from .standards import COMPANY_STANDARD

    conn = conn or connect()
    held = {row["id"] for row in company_standard_confirm.list_held()}
    if not held:
        return {}
    rows = {r["id"]: dict(r) for r in conn.execute(
        "SELECT d.id, d.filename, d.status, d.uploaded_at, c.superseded_by, c.document_number AS number, c.revision, c.document_date AS date,"
        " EXISTS (SELECT 1 FROM chunks k WHERE k.document_id = d.id) AS words FROM documents d"
        " JOIN document_classification c ON c.document_id = d.id WHERE c.document_role = ?", (COMPANY_STANDARD,))}  # fmt: skip
    shown = document_register_shown.for_documents(
        conn, {d: r["filename"] for d, r in rows.items()}
    )
    settled = (datetime.now(UTC) - timedelta(hours=SETTLED_HOURS)).isoformat(
        timespec="seconds"
    )
    for doc_id, row in rows.items():
        for field in ("number", "revision", "date"):
            value, where = shown.get(doc_id, {}).get(field, (None, ""))
            if field == "number" or not document_issuer_list.from_list(where):
                row[field] = row[field] or value
    copies = document_copies.aside(conn)
    files: dict[str, int] = {}
    for doc_id, row in rows.items():
        if doc_id not in copies and not row["superseded_by"]:
            for name in _names(row):
                files[name] = files.get(name, 0) + 1
    out = {}
    for doc_id in held & rows.keys():
        row = rows[doc_id]
        key, edition = _key(row["number"]), row["revision"] or row["date"]
        if not key:
            why = "its number is not known"
        elif any(files.get(name, 0) > 1 for name in _names(row)):
            why = "another file carries the same number"
        elif not edition:
            why = "it shows no revision and no issue date"
        elif row["status"] != "ready" or not row["words"]:
            why = "it is not read, or has no words to search"
        elif str(row["uploaded_at"]) > settled:
            why = "it came in less than a day ago"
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
    """The reading worker's idle step: True when a standard came into use. When a look is made: `AGAIN_SECONDS`."""
    if not settings.company_standard_clear_by_itself:
        return False
    with _LOCK:
        now, failed = time.monotonic(), _STATE["left"] is None
        try:
            if now < _STATE["next"] and (
                failed or company_standard_confirm.held_everywhere() == _STATE["left"]
            ):
                return False
            _STATE.update(left=None, next=now + AGAIN_SECONDS)
            done = confirm_clear()
            _STATE["left"] = company_standard_confirm.held_everywhere()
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
