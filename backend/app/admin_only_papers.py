"""New contract papers, prices and letters start closed: only an administrator opens them (owner, 25 Dec 2026).

WHEN. Once, when a paper that came in on or after `RULE_FROM` has been read and its kind is known. A paper that was in the library before
is the administrator's own decision and is never touched here, however often it is read again.

WHAT. The kind of the one decision every page uses (`document_register_list.kinds_among`): "contract" (the agreement, its schedules and
prices), or a letter. Drawings, datasheets, standards, technical queries and CFCs keep the teams their uploader chose.

A PERSON'S WORD STANDS. A paper an administrator opened by hand (an `admin_grant` line in the audit log) stays open.

ONLY NARROWER. It takes team rows away and never writes one; the administrator's own row stays. A part of a merged file cannot be closed
alone, because the whole file would still show its pages: the file closes, and the triggers on `document_role_access` close its parts.
"""

from __future__ import annotations

import logging

from .config import settings
from .db import connect

log = logging.getLogger(__name__)

RULE_FROM = "2026-12-25T12:00:00"
#: The register's kinds that are letters: a letter, and an inquiry that is answered by one.
_LETTERS = frozenset({"letter", "iq"})


def _wants_admin(conn, document_id: str) -> str | None:
    """Why this paper is an administrator's alone ("contract", "letter"), or None."""
    from . import document_register_list

    if (
        document_register_list.kinds_among({document_id}, {document_id}).get(
            document_id
        )
        == "contract"
    ):
        return "contract"
    row = conn.execute(
        "SELECT register_kind FROM document_classification WHERE document_id = ?",
        (document_id,),
    ).fetchone()
    return "letter" if row is not None and row["register_kind"] in _LETTERS else None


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


def on_indexed(document_id: str) -> None:
    """The ingestion worker's hook, after the register has read the paper. It never raises: a failure is logged as an error, because the
    paper then stays open to the teams its uploader chose."""
    if not settings.contract_papers_admin_only:
        return
    try:
        close_if_new(document_id)
    except Exception:
        log.exception("a new paper could not be closed to the teams: %s", document_id)


def close_if_new(document_id: str) -> int:
    """How many team rows were taken away."""
    from . import admin

    conn = connect()
    row = conn.execute(
        "SELECT uploaded_at FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    if row is None or str(row["uploaded_at"] or "") < RULE_FROM:
        return 0
    why = _wants_admin(conn, document_id)
    if why is None:
        return 0
    closed = 0
    for paper in [*_files_above(conn, document_id)[::-1], document_id]:
        by_hand = conn.execute(
            "SELECT 1 FROM audit_events WHERE action = 'admin_grant' AND resource_id = ? LIMIT 1",
            (paper,),
        ).fetchone()
        if by_hand is not None:
            continue
        teams = "document_id = ? AND permission = 'read' AND role_id IN (SELECT id FROM roles WHERE kind = 'discipline')"
        with conn:
            n = conn.execute(
                f"DELETE FROM document_role_access WHERE {teams}", (paper,)
            ).rowcount
            if n:
                admin._audit(
                    "paper_starts_closed",
                    None,
                    "document",
                    paper,
                    detail=why,
                    conn=conn,
                )
        closed += n
    return closed
