"""B38: stop NEW findings being orphaned. Record, then refuse by default.

16,168 of 20,288 historical `review_findings` rows (owner's evaluation,
2026-09-22; not yet verified on the new machine) carry a `requirement_id`
whose `standard_requirements` row is gone. `review_findings.requirement_id`
has no foreign key, so nothing ever refused or recorded the deletion.
NORTH-STAR section 4: "Re-extraction must not destroy historical evidence."

FOUR PATHS DELETED REQUIREMENT ROWS; THREE STILL DO, and each asks this
module first:

  1. `standards.extract_requirements(replace=True)` - re-extraction deleted
     every unconfirmed row of the standard and wrote new ones, new ids. NO
     LONGER (#640): it keeps a row it produces again and marks the rest
     `superseded_at`, as facts do since #179 - see
     `record_requirements_superseded`. Nothing to refuse, so not guarded;
  2. `standards.decide_requirement(decision="reject")` - one row;
  3. `chunker.chunk_document` - re-chunking deletes the document's chunks,
     and `standard_requirements.chunk_id ... ON DELETE CASCADE` took their
     requirements with them, confirmed or not. NO LONGER (#659): the link is
     detached before the delete and re-pointed after the insert; what cannot
     be re-pointed is superseded (confirmed rows stay, with no chunk). See
     `detach_requirements_for_rechunk` / `reattach_requirements_after_rechunk`;
  4. `DELETE /api/documents/{id}` - `standard_requirements.standard_document_id
     ... ON DELETE CASCADE` takes every requirement of a deleted standard.

A FIFTH PATH deletes findings directly, over a different column: deleting the
SUBMITTAL itself - `DELETE /api/documents/{id}` where `id` is the contractor's
document, not a standard - cascades over `review_findings.document_id ...
ON DELETE CASCADE` (review.py) and takes every CRS finding ever recorded
about that submittal with it. This was NOT covered by the guard above: that
one only ever checked `standard_requirements` via `requirement_id`, so a
submittal delete found nothing to refuse and went through silently. Same
`delete_document` call site now also asks `check_submittal_delete`, which
counts `review_findings.document_id` directly - there is no
`standard_requirements` join for this column, so it is its own function
rather than a `requirement_where` fragment for `check`.

THE CHEAP GUARD, NOT THE REDESIGN - for REQUIREMENTS. Without a `superseded`
column there is no way to keep an old row out of future reviews, so keeping
referenced rows would trade orphans for duplicate findings. What is possible
with no schema change: count the findings a deletion would orphan, write that
to `audit_events` whatever happens, and REFUSE unless the caller explicitly
acknowledges it. So orphaning can no longer happen by default or silently.
It does not repair the existing orphans. The requirements redesign for
RE-EXTRACTION has since landed (#640, below the facts paragraph's model:
`standard_requirements.superseded_at`); reject, re-chunk and document delete
still delete and are still guarded here.

FACTS GOT THE REDESIGN (#179, owner-authorised 2026-09-25). B40's fifth path,
`datasheets.extract_facts(replace=True)`, no longer deletes anything:
`submittal_facts.superseded_at` marks the replaced rows, every reader of
current facts leaves them out, and a finding's `fact_id` keeps resolving. So
there is no facts guard left to refuse; `findings_orphaned_by_facts` stays as
the COUNT of findings that cite the rows being superseded, and
`record_facts_superseded` writes that count beside the number of rows marked.

`detail` carries ids and counts only - never requirement text or a title,
because the audit table is the one most likely to be exported.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from .db import connect

#: What the SCREEN says each refused action is. The message is read by a person
#: in the UI, so it names what they pressed, not the internal path.
_BLOCKED = {
    "re_extraction": "Re-extract is blocked",
    "document_delete": "Delete is blocked",
    "submittal_delete": "Delete is blocked",
    "reject": "Rejecting this requirement is blocked",
    "re_chunk": "Re-chunking is blocked",
}

#: The way forward that EXISTS on screen. An updated standard is a new
#: document plus "Superseded by" on the old one, which deletes nothing.
_WHAT_TO_DO = ("To update a standard, upload the new revision and set "
               "\"Superseded by\" on this standard in the Standards page.")

#: The way forward for a SUBMITTAL: there isn't one that keeps the document -
#: the findings ARE the evidence a CRS review produced about it, so the only
#: honest options are to keep the document or lose that evidence knowingly.
_WHAT_TO_DO_SUBMITTAL = (
    "Deleting it destroys the review record of what was found. If that is "
    "really intended, repeat the delete with acknowledgement.")

#: What each kind of citation is called in the message, and what to do about
#: it. `requirements` wording is B38's, unchanged. The `facts` kind B40 added
#: is gone with the facts guard (#179 supersession) - facts are no longer
#: deleted, so no message about deleting them is ever shown. `submittal` is
#: this guard's addition: review_findings.document_id points straight at the
#: contractor's submittal (not through a requirement row), and that column is
#: `ON DELETE CASCADE` (review.py) - so deleting the submittal itself, not
#: just a standard it was checked against, silently destroyed every CRS
#: finding ever recorded about it until this guard.
#: owner, 16 Dec 2026 (DOCUMENT-DELETION-RETENTION-DESIGN, risk 3): the older review engine deletes its runs and findings by cascade;
#: while a finding an engineer made their own exists (`review.UNDECIDED_SQL` is false for it), that delete is refused, even
#: acknowledged, until the general review's seal (`sealed_access`) is ported to it.
ENGINEER = "engineer"
_ENGINEER_WHY = "Nothing was removed."

_KINDS = {
    "requirements": ("this standard's requirements", _WHAT_TO_DO),
    "submittal": ("this submittal", _WHAT_TO_DO_SUBMITTAL),
}


class OrphaningRefused(RuntimeError):
    """A deletion would orphan review findings and nobody acknowledged it.

    THE MESSAGE SAYS WHAT TO DO, not an API flag (owner, 2026-09-22). It used
    to end "repeat with acknowledge_orphaned_findings=true", which nobody can
    do from a screen and which read as a bug. The flag still exists on the
    API for an admin who must re-extract on purpose; the confirm-and-proceed
    dialog that would expose it on screen is agreed but deferred.
    """

    def __init__(self, action: str, document_id: str | None, findings: int,
                 kind: str = "requirements"):
        self.action = action
        self.document_id = document_id
        self.findings = findings
        self.kind = kind
        cite = "cites" if findings == 1 else "cite"
        plural = "" if findings == 1 else "s"
        if kind == ENGINEER:
            carry = "carries" if findings == 1 else "carry"
            super().__init__(
                f"{_BLOCKED.get(action, 'This change is blocked')} because "
                f"{findings} review finding{plural} of this submittal {carry} an engineer's decision, and the older review "
                f"would delete {'it' if findings == 1 else 'them'} with it. {_ENGINEER_WHY}")
            return
        what, advice = _KINDS[kind]
        super().__init__(
            f"{_BLOCKED.get(action, 'This change is blocked')} because "
            f"{findings} review finding{plural} {cite} {what}, and they could "
            f"no longer be traced. {advice}")


def findings_orphaned_by(requirement_where: str, params: tuple | list) -> int:
    """How many review findings cite a requirement row the WHERE selects.

    `requirement_where` is a fragment over `standard_requirements` written by
    the four call sites in this codebase - never built from user input.
    A database that has never run a review has no findings table: 0.
    """
    try:
        return connect().execute(
            "SELECT COUNT(*) FROM review_findings WHERE requirement_id IN"
            f" (SELECT id FROM standard_requirements WHERE {requirement_where})",
            tuple(params)).fetchone()[0]
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return 0
        raise


def findings_orphaned_by_facts(fact_where: str, params: tuple | list) -> int:
    """How many review findings cite a `submittal_facts` row the WHERE selects.

    B40, the same shape as `findings_orphaned_by` one table over:
    `review_findings.fact_id` has no foreign key either. Since #179 nothing
    deletes those rows - `extract_facts(replace=True)` supersedes them - so
    this is no longer a count of findings ABOUT to be orphaned but of
    findings whose cited fact is about to stop being current, recorded by
    `record_facts_superseded`. The name is kept for the callers that read it.
    """
    try:
        return connect().execute(
            "SELECT COUNT(*) FROM review_findings WHERE fact_id IN"
            f" (SELECT id FROM submittal_facts WHERE {fact_where})",
            tuple(params)).fetchone()[0]
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return 0
        raise


def findings_citing_document(document_id: str) -> int:
    """How many review findings are recorded against this submittal directly.

    `review_findings.document_id` points straight at the contractor's
    submittal - not through `standard_requirements` like `requirement_id`
    does - and `review.py` declares it `ON DELETE CASCADE`. Deleting the
    submittal itself (not a standard it was checked against) takes every
    finding ever made about it with it, unless this count is checked first.
    A database that has never run a review has no findings table: 0.
    """
    try:
        return connect().execute(
            "SELECT COUNT(*) FROM review_findings WHERE document_id = ?",
            (document_id,)).fetchone()[0]
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return 0
        raise


def check(action: str, *, requirement_where: str, params: tuple | list,
          document_id: str | None, acknowledge: bool,
          actor: dict | None = None) -> int:
    """Record, then refuse unless acknowledged. Returns the count orphaned.

    Nothing is recorded when nothing would be orphaned - the ordinary case
    for a standard no review has cited yet.
    """
    return _decide(action, findings_orphaned_by(requirement_where, params),
                   document_id, acknowledge, actor, kind="requirements")


def check_submittal_delete(action: str, *, document_id: str, acknowledge: bool,
                           actor: dict | None = None) -> int:
    """Same record-then-refuse contract as `check`, for a SUBMITTAL's own
    findings (`review_findings.document_id`), not a standard's requirements.

    Kept as a separate entry point rather than folded into `check` because
    the count is a direct column match, not a join through
    `standard_requirements` - there is no `requirement_where` fragment to
    write for it.
    """
    owned = engineer_findings_of_document(document_id)
    if owned:  # never acknowledged away (owner, 16 Dec 2026): the engineer's decisions would be deleted by the cascade
        _record(action, document_id, owned, actor, outcome="refused")
        raise OrphaningRefused(action, document_id, owned, ENGINEER)
    return _decide(action, findings_citing_document(document_id),
                   document_id, acknowledge, actor, kind="submittal")


def engineer_findings_of_document(document_id: str) -> int:
    """How many review findings of this submittal (the older review engine) an engineer made their own: confirmed, approved or
    rejected, given a disposition or re-worded (`review.UNDECIDED_SQL` false). A database that never ran a review: 0."""
    from .review import UNDECIDED_SQL

    try:
        return connect().execute(
            f"SELECT COUNT(*) FROM review_findings WHERE document_id = ? AND NOT {UNDECIDED_SQL}", (document_id,)).fetchone()[0]
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return 0
        raise


def record_facts_superseded(conn: sqlite3.Connection, action: str,
                            document_id: str, *, superseded: int,
                            findings_citing: int,
                            actor: dict | None = None) -> None:
    """#179: the record of a re-read that replaced current facts.

    Written ON THE CALLER'S CONNECTION, inside the caller's transaction, so
    the mark and its record commit together or not at all - the opposite of
    `_record`, which must survive a refused deletion. Nothing is refused
    here because nothing is destroyed: the rows stay and the findings still
    resolve. `findings_citing` is how many findings cite one of the rows
    marked, stated so a reader knows how much history now points at a
    non-current reading. Counts only, never a fact's text.
    """
    conn.execute(
        """INSERT INTO audit_events
               (at, actor_user_id, actor_username, action,
                resource_type, resource_id, outcome, detail)
           VALUES (?, ?, ?, ?, 'document', ?, 'ok', ?)""",
        (datetime.now(UTC).isoformat(timespec="seconds"),
         (actor or {}).get("id"),
         ((actor or {}).get("email") or "unauthenticated")[:200],
         f"facts.superseded.{action}", document_id,
         f"facts_superseded={superseded} findings_citing={findings_citing}"))


def record_requirements_superseded(conn: sqlite3.Connection, action: str,
                                   document_id: str, *, superseded: int,
                                   findings_citing: int, run_id: str,
                                   actor: dict | None = None) -> None:
    """#640: the record of a re-extraction that superseded requirements.

    The requirements twin of `record_facts_superseded`: on the caller's
    connection, inside the caller's transaction, so the mark and its record
    commit together or not at all. Nothing is refused because nothing is
    destroyed - the rows stay and every finding citing one still resolves
    it. Ids and counts only, never a requirement's text.
    """
    conn.execute(
        """INSERT INTO audit_events
               (at, actor_user_id, actor_username, action,
                resource_type, resource_id, outcome, detail)
           VALUES (?, ?, ?, ?, 'document', ?, 'ok', ?)""",
        (datetime.now(UTC).isoformat(timespec="seconds"),
         (actor or {}).get("id"),
         ((actor or {}).get("email") or "unauthenticated")[:200],
         f"requirements.superseded.{action}", document_id,
         f"run={run_id} requirements_superseded={superseded} "
         f"findings_citing={findings_citing}"))


def detach_requirements_for_rechunk(conn: sqlite3.Connection, document_id: str) -> list[dict]:
    """#659: take the document's requirements off their chunks BEFORE the
    chunks are deleted, so `ON DELETE CASCADE` has nothing to take.

    Returns what was detached (id, old chunk id, page, text, confirmed,
    superseded, type) for `reattach_requirements_after_rechunk`. On the
    caller's connection, inside the caller's transaction: the detach, the
    delete and the re-point commit together or not at all.
    """
    try:
        rows = conn.execute(
            "SELECT id, chunk_id, page, requirement_text, confirmed_by, superseded_at,"
            " requirement_type FROM standard_requirements WHERE chunk_id IN"
            " (SELECT id FROM chunks WHERE document_id = ?)", (document_id,)).fetchall()
    except sqlite3.OperationalError as exc:
        # A database that has never held a requirement has no such table (it is
        # created with the review schema): nothing to detach.
        if "no such table" in str(exc):
            return []
        raise
    detached = [dict(r) for r in rows]
    if detached:
        conn.execute(
            "UPDATE standard_requirements SET chunk_id = NULL WHERE chunk_id IN"
            " (SELECT id FROM chunks WHERE document_id = ?)", (document_id,))
    return detached


def _fold(text: str | None) -> str:
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def _across_a_number(conn: sqlite3.Connection, document_id: str, page: int | None, needle: str, chunks: list, folded: dict[str, str]) -> str | None:
    """The new chunk a sentence begins in, when it stands on its page except that a clause number printed as a picture now runs through
    it (`number_pictures`); None when the sentence is not on the page even without those numbers."""
    from .number_pictures import without

    row = conn.execute("SELECT text FROM pages WHERE document_id = ? AND page_no = ?", (document_id, page)).fetchone()
    if row is None or needle not in _fold(without(row[0])):
        return None
    here = [c["id"] for c in chunks if c["page_start"] <= page <= c["page_end"]]
    def held(chunk: str) -> int:
        """How many letters of the sentence, from its beginning, stand in this chunk."""
        low, high = 0, len(needle)
        while low < high:
            middle = (low + high + 1) // 2
            low, high = (middle, high) if needle[:middle] in folded[chunk] else (low, middle - 1)
        return low

    most = sorted(((held(i), i) for i in here), reverse=True)
    if not most or most[0][0] < 24 or (len(most) > 1 and most[1][0] == most[0][0]):
        return None  # two passages begin alike and hold as much of it: not known which one
    return most[0][1]


def reattach_requirements_after_rechunk(conn: sqlite3.Connection, document_id: str,
                                        detached: list[dict],
                                        actor: dict | None = None) -> dict:
    """#659: put detached requirements back on the NEW chunks, after they exist.

    In order: (1) the same chunk id exists again (unchanged text and place):
    same link; (2) a new chunk on the requirement's page holds its sentence:
    that chunk; (3) otherwise an UNCONFIRMED row is superseded (kept, marked,
    findings still resolve it by id - the #640 rule); (4) a CONFIRMED row with
    no chunk to go to stays active with no chunk link: a human's decision is
    never superseded or deleted, and it says so on the audit row rather than
    quietly resolving to nothing. Returns the counts (also written to the
    audit table; ids and counts only, never text).
    """
    counts = {"same_chunk": 0, "repointed": 0, "superseded": 0,
              "confirmed_unlinked": 0, "history_unlinked": 0}
    if not detached:
        return counts
    new_chunks = conn.execute(
        "SELECT id, page_start, page_end, text FROM chunks WHERE document_id = ?"
        " ORDER BY ordinal", (document_id,)).fetchall()
    new_ids = {c["id"] for c in new_chunks}
    folded = {c["id"]: _fold(c["text"]) for c in new_chunks}
    now = datetime.now(UTC).isoformat(timespec="seconds")
    run_id = f"xrun_rechunk_{int(datetime.now(UTC).timestamp())}"
    superseded_ids: list[str] = []
    for r in detached:
        target = None
        if r["chunk_id"] in new_ids:
            target = r["chunk_id"]
            counts["same_chunk"] += 1
        elif r["requirement_type"] != "table_value":
            needle = _fold(r["requirement_text"])
            if len(needle) >= 12:
                for c in new_chunks:
                    if (r["page"] is None or c["page_start"] <= r["page"] <= c["page_end"]) \
                            and needle in folded[c["id"]]:
                        target = c["id"]
                        counts["repointed"] += 1
                        break
                else:
                    if target := _across_a_number(conn, document_id, r["page"], needle, new_chunks, folded):
                        counts["repointed"] += 1
        if target is not None:
            conn.execute("UPDATE standard_requirements SET chunk_id = ? WHERE id = ?",
                         (target, r["id"]))
        elif r["confirmed_by"] is not None:
            counts["confirmed_unlinked"] += 1
        elif r["superseded_at"] is not None:
            counts["history_unlinked"] += 1     # already superseded: left as history
        else:
            superseded_ids.append(r["id"])
    for start in range(0, len(superseded_ids), 500):
        part = superseded_ids[start:start + 500]
        marks = ",".join("?" for _ in part)
        counts["superseded"] += conn.execute(
            "UPDATE standard_requirements SET superseded_at = ?, superseded_by_run = ?,"
            " updated_at = ? WHERE id IN (" + marks + ") AND superseded_at IS NULL",
            (now, run_id, now, *part)).rowcount
    citing = 0
    if superseded_ids:
        try:
            for start in range(0, len(superseded_ids), 500):
                part = superseded_ids[start:start + 500]
                marks = ",".join("?" for _ in part)
                citing += conn.execute(
                    "SELECT COUNT(*) FROM review_findings WHERE requirement_id IN (" + marks + ")",
                    part).fetchone()[0]
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise
    conn.execute(
        """INSERT INTO audit_events
               (at, actor_user_id, actor_username, action,
                resource_type, resource_id, outcome, detail)
           VALUES (?, ?, ?, 'requirements.rechunked', 'document', ?, 'ok', ?)""",
        (now, (actor or {}).get("id"),
         ((actor or {}).get("email") or "unauthenticated")[:200], document_id,
         f"run={run_id} detached={len(detached)} same_chunk={counts['same_chunk']}"
         f" repointed={counts['repointed']} superseded={counts['superseded']}"
         f" confirmed_unlinked={counts['confirmed_unlinked']}"
         f" history_unlinked={counts['history_unlinked']} findings_citing_superseded={citing}"))
    return counts


def _decide(action: str, orphaned: int, document_id: str | None,
            acknowledge: bool, actor: dict | None, *, kind: str) -> int:
    if orphaned == 0:
        return 0
    _record(action, document_id, orphaned, actor,
            outcome="ok" if acknowledge else "refused")
    if not acknowledge:
        raise OrphaningRefused(action, document_id, orphaned, kind)
    return orphaned


def _record(action: str, document_id: str | None, orphaned: int,
            actor: dict | None, *, outcome: str) -> None:
    """The row survives whether or not the deletion goes ahead.

    Written in its own transaction BEFORE the caller's delete, so a refused
    attempt is on record too. Unlike `standards._audit`, a failure to write it
    is NOT swallowed: this record is the only trace the evidence was
    destroyed, and a deletion must not proceed without it.
    """
    conn = connect()
    with conn:
        conn.execute(
            """INSERT INTO audit_events
                   (at, actor_user_id, actor_username, action,
                    resource_type, resource_id, outcome, detail)
               VALUES (?, ?, ?, ?, 'document', ?, ?, ?)""",
            (datetime.now(UTC).isoformat(timespec="seconds"),
             (actor or {}).get("id"),
             ((actor or {}).get("email") or "unauthenticated")[:200],
             f"findings.orphaning.{action}", document_id, outcome,
             f"findings_orphaned={orphaned}"))
