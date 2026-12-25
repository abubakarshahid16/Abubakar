"""New contract papers, prices and letters start closed: only an administrator opens them (owner, 25 Dec 2026).

WHEN. When a paper that came in on or after `RULE_FROM` (UTC) has been read and its kind is known, and again when its role or type is set later.
Until it is read, the teams its uploader chose can open it. A paper that was in the library before is the administrator's own decision
and is never touched here; nor is a new part of a file that was here before.

WHAT. The kind of the one decision every page uses (`document_register_list.kinds_among`): "contract" (the agreement, its schedules and
prices), or a letter. Drawings, datasheets, standards, technical queries and CFCs keep the teams their uploader chose. A paper whose
name and pages do not say that it is a price or a contract paper is not recognised.

A PERSON'S WORD STANDS, PER TEAM. A team an administrator opened the paper to by hand, or its merged file, or another part of that file,
keeps it. A paper opened for one person says nothing about a team.

ONLY NARROWER. It takes team rows away and never writes one; the administrator's own row stays. A part of a merged file cannot be closed
alone, because the whole file would still show its pages: the file closes, and the triggers on `document_role_access` close its parts.
A merged file that repeats such a paper already held closes too.

PAPERS READ IN A SEPARATE COPY (`scripts/library_transfer.py`) are new to the library whatever their date says: `close_moved_in` closes
them in the transaction that brings them in, so no team ever sees one, and what the copy let a team open says nothing here.
"""

from __future__ import annotations

import json
import logging

from .config import settings
from .db import connect

log = logging.getLogger(__name__)

RULE_FROM = "2026-12-25T12:00:00"
#: The register's kinds that are letters: a letter, and an inquiry that is answered by one.
_LETTERS = frozenset({"letter", "iq"})
#: The reading of these ended without an index: nothing will ask about them again, but their file can be opened.
_NEVER_READ = ("failed", "stopped")
#: The buttons whose papers may have "schedule" in their name without being a schedule of the contract.
_OWN_SCHEDULES = frozenset(
    {
        "standard",
        "correspondence",
        "drawing",
        "pid",
        "datasheet",
        "list",
        "calculation",
    }
)


class CannotClose(RuntimeError):
    """A paper that a transfer brings in and that cannot be closed: the paper and the reason."""


def asked_as_query(kind: str | None) -> bool:
    """A technical query or a CFC, by its confirmed or register kind: it stays with the teams, also when its pages read as a letter."""
    return kind in ("tq", "cfc")


def is_contract(button: str | None, filename: str) -> bool:
    """A contract paper by the one decision every page uses, or by a schedule's name. The name says nothing about a paper of a kind that
    has schedules of its own (a door schedule, a cable schedule) or about a letter or query that speaks of a schedule."""
    from .document_register_shown import is_schedule

    return button == "contract" or bool(
        button and button not in _OWN_SCHEDULES and is_schedule(filename)
    )


def _wants_admin(
    conn, document_id: str, moved_in: dict[str, str] | None = None
) -> str | None:
    """Why this paper is an administrator's alone ("contract", "letter"), or None. `moved_in`: the papers a transfer brings in just now,
    with their kinds: read to the end, but the letter reader has not come to them yet."""
    from . import access, document_register_list, letters

    # what a person confirmed comes before what the register read
    row = conn.execute(
        "SELECT d.filename, d.status, c.document_role, c.register_evidence, COALESCE((SELECT kind FROM document_kinds WHERE document_id = d.id "
        "AND state = 'confirmed'), c.register_kind) AS kind FROM documents d LEFT JOIN document_classification c "
        "ON c.document_id = d.id WHERE d.id = ?",
        (document_id,),
    ).fetchone()
    if row is None or row["document_role"] == "COMPANY_STANDARD":
        return None  # a standard stays with the teams, whatever its name or its pages look like
    # asked of the paper itself, a second copy of one that is held too: a copy can be read as well
    new = document_id in (moved_in or ())
    button = (
        moved_in
        if new
        else document_register_list._kinds(
            conn,
            {document_id},
            access.unrestricted_scope().allowed_document_ids,
            sheets=False,  # a loose sheet of unknown kind is said by its role below, as before
        )
    ).get(document_id)
    if is_contract(button, row["filename"]):
        return "contract"
    if row["kind"] in _LETTERS:
        return "letter"
    if (
        new
        and not asked_as_query(row["kind"])
        and letters.reads_as_letter(conn, document_id, row["filename"])
    ):
        return "letter"
    # Its pages read as a letter (`letters.read_files`). The letter reader can come before the register: until the register has said
    # what the paper is, it may be a query, and the end of the reading asks again.
    if (
        (row["register_evidence"] is not None or row["status"] in _NEVER_READ)
        and not asked_as_query(row["kind"])
        and letters._tables(conn)
        and conn.execute(
            "SELECT 1 FROM letter_files WHERE document_id = ? AND is_letter = 1",
            (document_id,),
        ).fetchone()
    ):
        return "letter"
    held = conn.execute(
        "SELECT DISTINCT duplicate_of FROM merged_pdf_parts WHERE parent_id = ? AND state = 'duplicate' AND duplicate_of IS NOT NULL",
        (document_id,),
    ).fetchall()
    return next(
        (
            w
            for (h,) in held
            if h != document_id and (w := _wants_admin(conn, h, moved_in))
        ),
        None,
    )


def _files_above(conn, document_id: str) -> list[str]:
    """The merged files this paper is a part of, the outermost last."""
    out = [document_id]
    while (
        row := conn.execute(
            "SELECT parent_id FROM merged_pdf_parts WHERE child_id = ? AND state = 'written'",
            (out[-1],),
        ).fetchone()
    ) and row["parent_id"] not in out:
        out.append(row["parent_id"])
    return out[1:]


def _opened_by_hand(conn, outermost: str) -> set[str]:
    """The teams whose newest word from an administrator on this file, or on any part of it, is "open"."""
    rows = conn.execute(
        "WITH RECURSIVE tree(id) AS (SELECT ? UNION SELECT p.child_id FROM merged_pdf_parts p JOIN tree t ON p.parent_id = t.id "
        "WHERE p.state = 'written' AND p.child_id IS NOT NULL) "
        "SELECT detail, action, MAX(id) FROM audit_events WHERE action IN ('admin_grant', 'admin_revoke') "
        "AND resource_id IN (SELECT id FROM tree) GROUP BY resource_id, detail",
        (outermost,),
    )
    return {r["detail"] for r in rows if r["action"] == "admin_grant"}


def on_indexed(document_id: str) -> None:
    """The ingestion worker's hook, after the register has read the paper. It never raises: a failure is logged as an error, because the
    paper then stays open to the teams its uploader chose."""
    if not settings.contract_papers_admin_only:
        return
    try:
        close_if_new(document_id)
        for (file,) in (
            connect()
            .execute(  # a merged file that repeats this paper shows it too
                "SELECT DISTINCT parent_id FROM merged_pdf_parts WHERE state = 'duplicate' AND duplicate_of = ?",
                (document_id,),
            )
            .fetchall()
        ):
            close_if_new(file)
    except Exception:
        log.exception("a new paper could not be closed to the teams: %s", document_id)


def close_new_letters() -> None:
    """Ask about every new paper that reads as a letter and that a team can still open (`letters.read_files`, after each round)."""
    rows = (
        connect()
        .execute(
            "SELECT f.document_id FROM letter_files f JOIN documents d ON d.id = f.document_id WHERE f.is_letter = 1 AND d.uploaded_at >= ? "
            "AND EXISTS (SELECT 1 FROM document_role_access a JOIN roles r ON r.id = a.role_id WHERE a.document_id = d.id "
            "AND a.permission = 'read' AND r.kind = 'discipline') ORDER BY f.document_id",
            (RULE_FROM,),
        )
        .fetchall()
    )
    for (doc,) in rows:
        on_indexed(doc)


def close_moved_in(conn, document_ids) -> int:
    """How many of these papers, just written by the caller's open transaction on `conn`, were closed. Only the administrator's own row
    stays: whom the copy let open a paper, a team or one person, is not an administrator's word in this library. It raises when a paper
    cannot be closed, or would be left without the administrator's row, so that such a paper does not come in at all."""
    from . import admin, document_register_list

    if not settings.contract_papers_admin_only:
        return 0
    ids = set(document_ids)
    everything = frozenset(r[0] for r in conn.execute("SELECT id FROM documents"))
    kinds = document_register_list._kinds(conn, ids, everything, sheets=False)
    why: dict[str, str] = {}
    for doc in sorted(ids):
        try:
            said = _wants_admin(conn, doc, kinds)
        except Exception as exc:
            raise CannotClose(
                f"whether {doc} is a contract paper or a letter could not be read ({type(exc).__name__})"
            ) from exc
        if said:
            for paper in (doc, *_files_above(conn, doc)):
                why.setdefault(paper, said)
    others = "FROM document_role_access WHERE role_id NOT IN (SELECT id FROM roles WHERE name = 'admin')"
    before = {r[0] for r in conn.execute(f"SELECT DISTINCT document_id {others}")}
    for paper in why:
        conn.execute(f"DELETE {others} AND document_id = ?", (paper,))
        if not conn.execute(
            "SELECT 1 FROM document_role_access a JOIN roles r ON r.id = a.role_id WHERE a.document_id = ? AND r.name = 'admin'",
            (paper,),
        ).fetchone():
            raise CannotClose(
                f"{paper} would be open to no administrator: open it to the administrator in the copy first"
            )
    # a trigger closes the other parts of a file that closed: they are said too
    closed = before - {
        r[0] for r in conn.execute(f"SELECT DISTINCT document_id {others}")
    }
    for paper in sorted(closed):
        admin._audit(
            "paper_starts_closed",
            None,
            "document",
            paper,
            detail=why.get(paper, "part of a closed file"),
            conn=conn,
        )
    return len(closed)


def close_if_new(document_id: str) -> int:
    """How many papers were closed to a team or more."""
    from . import admin

    conn = connect()
    papers = [*_files_above(conn, document_id)[::-1], document_id]
    rows = conn.execute(
        "SELECT d.uploaded_at FROM documents d WHERE d.id IN (SELECT value FROM json_each(?))",
        (json.dumps(papers),),
    ).fetchall()
    if len(rows) < len(papers) or any(
        str(r["uploaded_at"] or "") < RULE_FROM for r in rows
    ):
        return 0
    own = conn.execute(
        "SELECT status, indexed_at, (SELECT m.finished_at FROM merged_pdf_plans m WHERE m.document_id = documents.id) AS split_at "
        "FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    if not (own["indexed_at"] or own["split_at"] or own["status"] in _NEVER_READ):
        return 0  # not read yet: its pages may still say what it is, and the end of the reading asks again
    why = _wants_admin(conn, document_id)
    if why is None:
        return 0
    closed = 0
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        keep = json.dumps(sorted(_opened_by_hand(conn, papers[0])))
        for paper in papers:
            taken = conn.execute(
                "DELETE FROM document_role_access WHERE document_id = ? AND permission = 'read' AND role_id IN "
                "(SELECT id FROM roles WHERE kind = 'discipline' AND name NOT IN (SELECT value FROM json_each(?)))",
                (paper, keep),
            ).rowcount
            if taken:
                closed += 1
                admin._audit(
                    "paper_starts_closed",
                    None,
                    "document",
                    paper,
                    detail=why,
                    conn=conn,
                )
    return closed
