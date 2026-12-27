"""Close every contract paper, price and letter that is still open to a team or a person, in one press; take it back in one press.

The owner's decision of 25 Dec 2026: only an administrator opens these papers, and gives them out by hand. New ones start closed
(`admin_only_papers`); this is the same decision for the papers that were here before. The app proposes, a person ticks and presses.

WHAT IS PROPOSED. The kind of the one decision every page uses, plus the merged files that show such a paper. A paper that came with
the contract and whose kind nobody knows is proposed too; when its name carries a project's document number (a technical paper) it is
shown without a tick.

EXACTLY WHAT IS TICKED. A merged file closes and its other parts stay as open as they were: a file of the day's mail holds letters and
technical queries, and the queries stay with the teams. Two triggers on `document_role_access` let the parts follow their file, so the
wanted rows are worked out first and the table is brought to them (`_bring_to`).

TAKING IT BACK writes the rows that were taken, as they were, unless an administrator said something newer about that paper and team.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from pydantic import BaseModel, Field

from . import admin, admin_access
from .db import connect

CLOSED, REOPENED = "contract_paper_closed", "contract_papers_reopened"
CONTRACT, LETTER, UNKNOWN, FILE = "contract", "letter", "unknown", "file"
NOTHING = "nothing_to_take_back"
CHANGED = "access_did_not_settle"
#: A project's own document number in a file name: groups of letters and digits joined by hyphens, beginning with a digit.
_NUMBERED = re.compile(r"\d[A-Za-z0-9.]*(?:[-_][A-Za-z0-9.]+){2,}")


class TakeBackIn(BaseModel):
    model_config = {"extra": "forbid"}
    #: the closing the page showed: when another one was made or taken back since, nothing happens
    closing: str = Field(min_length=1, max_length=64)


Row = tuple[str, str]  # the paper, the role


class CloseIn(BaseModel):
    model_config = {"extra": "forbid"}
    document_ids: list[str] = Field(min_length=1, max_length=admin_access.MOST)


def _open_rows(conn) -> dict[Row, tuple[str, str | None]]:
    """Who may read what, without the capabilities (an administrator opens everything)."""
    return {
        (r["document_id"], r["role_id"]): (r["granted_at"], r["granted_by"])
        for r in conn.execute(
            "SELECT a.document_id, a.role_id, a.granted_at, a.granted_by FROM document_role_access a "
            "JOIN roles r ON r.id = a.role_id WHERE r.kind != 'capability' AND a.permission = 'read'"
        )
    }


def _bring_to(conn, wanted: dict[Row, tuple[str, str | None]]) -> None:
    """The table holds exactly `wanted` afterwards. The triggers move the parts of a file with it, so it looks again after each step."""
    for _ in range(8):
        now = _open_rows(conn)
        # a part that a trigger wrote carries its file's time and giver: its own come back
        conn.executemany(
            "UPDATE document_role_access SET granted_at = ?, granted_by = ? "
            "WHERE document_id = ? AND role_id = ? AND permission = 'read'",
            [(*wanted[k], *k) for k in now if k in wanted and now[k] != wanted[k]],
        )
        extra = [k for k in now if k not in wanted]
        missing = [(k, wanted[k]) for k in wanted if k not in now]
        if not extra and not missing:
            return
        conn.executemany(
            "DELETE FROM document_role_access WHERE document_id = ? AND role_id = ? AND permission = 'read'",
            extra,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO document_role_access (document_id, role_id, permission, granted_at, granted_by) "
            "VALUES (?, ?, 'read', ?, ?)",
            [(d, r, at, by) for (d, r), (at, by) in missing],
        )
    raise admin._fail(409, CHANGED, "the access could not be brought to what was asked")


def _roles(conn) -> dict[str, tuple[str, str]]:
    return {
        r["id"]: (r["name"], r["kind"])
        for r in conn.execute("SELECT id, name, kind FROM roles")
    }


def _who(role: tuple[str, str]) -> str:
    """A role in an audit line, as `admin_access.change` writes it: the team's name, or the person's id."""
    return (
        role[0].removeprefix("person:") if role[1] == admin_access.PERSON else role[0]
    )


def _why(conn) -> dict[str, tuple[str, bool]]:
    """Per paper that may belong to the administrator alone, open or closed: why, and whether it is ticked. A closed one counts too,
    because an open merged file can still show it."""
    from . import access, admin_only_papers, document_register_list, letters
    from .document_register_shown import is_schedule

    about = {
        r["id"]: r
        for r in conn.execute(
            "SELECT d.id, d.filename, c.document_role, COALESCE((SELECT kind FROM document_kinds k WHERE k.document_id = d.id "
            "AND k.state = 'confirmed'), c.register_kind) AS kind FROM documents d LEFT JOIN document_classification c "
            "ON c.document_id = d.id WHERE COALESCE(c.document_role, '') != 'COMPANY_STANDARD'"
        )
    }
    # asked of every paper, the second copy of one that is held twice too: a copy can be read as well
    kinds = document_register_list._kinds(
        conn,
        set(about),
        access.unrestricted_scope().allowed_document_ids,
        sheets=False,  # a loose sheet of unknown kind is proposed as unknown, never ticked as the contract
    )
    read_as_letter = (
        {
            r[0]
            for r in conn.execute(
                "SELECT document_id FROM letter_files WHERE is_letter = 1"
            )
        }
        if letters._tables(conn)
        else set()
    )
    out: dict[str, tuple[str, bool]] = {}
    for doc, r in about.items():
        kind, name = kinds.get(doc), r["filename"]
        if admin_only_papers.is_contract(kind, name):
            out[doc] = CONTRACT, True
        elif r["kind"] in admin_only_papers._LETTERS:
            out[doc] = LETTER, True
        elif (
            doc in read_as_letter
        ):  # a letter that is filed as a query or a CFC: the engineers may need it, so a person says
            out[doc] = LETTER, not admin_only_papers.asked_as_query(r["kind"])
        elif kind and is_schedule(
            name
        ):  # "Cable Schedule B", a query about a schedule: a person says
            out[doc] = CONTRACT, False
        elif kind in ("other", "design") and r["document_role"] == "CONTRACT_DOCUMENT":
            out[doc] = UNKNOWN, not _NUMBERED.search(name)
    return out


def proposal() -> dict[str, Any]:
    """The papers to close with why, each with who may open it now, and the last closing that can be taken back."""
    conn = connect()
    rows, roles = _open_rows(conn), _roles(conn)
    readers: dict[str, set[str]] = {}
    for doc, role in rows:
        readers.setdefault(doc, set()).add(role)
    names = {
        r["id"]: r["filename"]
        for r in conn.execute("SELECT id, filename FROM documents")
    }
    inside: dict[str, set[str]] = {}
    for r in conn.execute(
        "SELECT parent_id, COALESCE(child_id, duplicate_of) AS paper FROM merged_pdf_parts "
        "WHERE state IN ('written', 'duplicate') AND COALESCE(child_id, duplicate_of) IS NOT NULL"
    ):
        inside.setdefault(r["parent_id"], set()).add(r["paper"])
    found = _why(conn)
    why = {d: w for d, (w, _on) in found.items()}
    # the papers a file shows, through files inside files; one the app is not sure about counts once nobody can open it by itself
    held = {d: 1 for d, (_w, on) in found.items() if on or d not in readers}
    again = True
    while again:
        again = False
        for file, papers in inside.items():
            if (n := sum(1 for p in papers if p in held)) and held.get(file) is None:
                held[file], again = n, True
    items = []
    for doc in {*why, *(f for f in held if f in inside)} & set(readers):
        others = inside.get(doc, set())
        items.append(
            {
                "document_id": doc,
                "filename": names[doc],
                "why": FILE if doc in inside else why[doc],
                "suggested": doc in held,
                "disciplines": sorted(
                    roles[r][0]
                    for r in readers[doc]
                    if roles[r][1] != admin_access.PERSON
                ),
                "people": sum(roles[r][1] == admin_access.PERSON for r in readers[doc]),
                "stay_open": sum(1 for p in others if p in readers and p not in held),
            }
        )
    order = {CONTRACT: 0, LETTER: 1, UNKNOWN: 2, FILE: 3}
    items.sort(
        key=lambda i: (order[i["why"]], not i["suggested"], i["filename"].lower())
    )
    return {"items": items, "last": _last(conn)}


def close(body: CloseIn, actor: dict | None) -> dict[str, Any]:
    asked = set(body.document_ids)
    conn = connect()
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        known = {r["id"] for r in conn.execute("SELECT id FROM documents")}
        if missing := asked - known:
            raise admin._fail(
                404,
                admin.UNKNOWN_DOCUMENT,
                f"{len(missing)} of the papers are not in the library",
            )
        roles, before = _roles(conn), _open_rows(conn)
        _bring_to(conn, {k: v for k, v in before.items() if k[0] not in asked})
        taken: dict[str, list[list[str | None]]] = {}
        for (doc, role), (at, by) in before.items():
            if doc in asked:
                taken.setdefault(doc, []).append([role, at, by])
        closing, first = uuid.uuid4().hex, _newest_line(conn)
        for doc, was in sorted(taken.items()):
            for role, _at, _by in was:
                admin._audit(
                    "admin_revoke",
                    actor,
                    "document",
                    doc,
                    detail=_who(roles[str(role)]),
                    conn=conn,
                )
            admin._audit(
                CLOSED,
                actor,
                "document",
                doc,
                detail=json.dumps({"closing": closing, "rows": was, "after": first}),
                conn=conn,
            )
        last, still = _last(conn), _still_shown_in(conn, asked)
    return {"documents": len(taken), "last": last, "still_shown_in": still}


def _still_shown_in(conn, closed: set[str]) -> list[str]:
    """The names of the merged files that somebody can still open and that show a paper just closed."""
    listed = json.dumps(sorted(closed))
    return [
        r["filename"]
        for r in conn.execute(
            "WITH RECURSIVE up(id) AS (SELECT value FROM json_each(?) UNION SELECT p.parent_id FROM merged_pdf_parts p JOIN up u "
            "ON COALESCE(p.child_id, p.duplicate_of) = u.id WHERE p.state IN ('written', 'duplicate')) "
            "SELECT d.filename FROM documents d WHERE d.id IN (SELECT id FROM up) AND d.id NOT IN (SELECT value FROM json_each(?)) "
            "AND EXISTS (SELECT 1 FROM document_role_access a JOIN roles r ON r.id = a.role_id WHERE a.document_id = d.id "
            "AND a.permission = 'read' AND r.kind != 'capability') ORDER BY d.filename",
            (listed, listed),
        )
    ]


def _newest_line(conn) -> int:
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM audit_events").fetchone()[0]


def _own_lines(conn, after: int) -> list[tuple[int, int]]:
    """(from, to): the audit lines a closing or a take-back wrote itself in its one transaction. They are nobody's newer word."""
    return [
        (json.loads(r["detail"])["after"], r["id"])
        for r in conn.execute(
            "SELECT id, detail FROM audit_events WHERE id > ? AND action IN (?, ?)",
            (after, CLOSED, REOPENED),
        )
    ]


def _closings(conn) -> list[dict[str, Any]]:
    """The papers of the newest closing that was not taken back."""
    done = {
        r["resource_id"]
        for r in conn.execute(
            "SELECT resource_id FROM audit_events WHERE action = ?", (REOPENED,)
        )
    }
    out: list[dict[str, Any]] = []
    for r in conn.execute(
        "SELECT id, at, resource_id, detail FROM audit_events WHERE action = ? ORDER BY id DESC",
        (CLOSED,),
    ):
        said = json.loads(r["detail"])
        if said["closing"] in done:
            continue
        if out and said["closing"] != out[0]["closing"]:
            break
        out.append(
            {"event": r["id"], "at": r["at"], "document_id": r["resource_id"], **said}
        )
    return out


def _last(conn) -> dict[str, Any] | None:
    got = _closings(conn)
    return (
        {"closing": got[0]["closing"], "at": got[0]["at"], "documents": len(got)}
        if got
        else None
    )


def take_back(body: TakeBackIn, actor: dict | None) -> dict[str, Any]:
    conn = connect()
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        papers = _closings(conn)
        if not papers or papers[0]["closing"] != body.closing:
            raise admin._fail(
                409,
                NOTHING,
                "this closing is not the last one any more: open the page again",
            )
        roles, wanted = _roles(conn), _open_rows(conn)
        known = {r["id"] for r in conn.execute("SELECT id FROM documents")}
        newest = max(p["event"] for p in papers)
        own, first = _own_lines(conn, newest), _newest_line(conn)
        since = {
            (r["resource_id"], r["detail"])
            for r in conn.execute(
                "SELECT id, resource_id, detail FROM audit_events WHERE id > ? AND action IN ('admin_grant', 'admin_revoke')",
                (newest,),
            )
            if not any(a < r["id"] < b for a, b in own)
        }
        file_of = {
            r["child_id"]: r["parent_id"]
            for r in conn.execute(
                "SELECT child_id, parent_id FROM merged_pdf_parts WHERE state = 'written' AND child_id IS NOT NULL"
            )
        }

        def newer(doc: str | None, who: str) -> bool:
            """An administrator said something later about this team and the paper, or a file it is a part of (a part follows its file)."""
            seen: set[str] = set()
            while doc and doc not in seen:
                if (doc, who) in since:
                    return True
                seen.add(doc)
                doc = file_of.get(doc)
            return False

        back: set[str] = set()
        for p in papers:
            for role, at, by in p["rows"]:
                doc = p["document_id"]
                if (
                    doc not in known
                    or role not in roles
                    or newer(doc, _who(roles[role]))
                ):
                    continue
                if (doc, role) not in wanted:
                    wanted[(doc, role)] = (at, by)
                    back.add(doc)
                    admin._audit(
                        "admin_grant",
                        actor,
                        "document",
                        doc,
                        detail=_who(roles[role]),
                        conn=conn,
                    )
        _bring_to(conn, wanted)
        admin._audit(
            REOPENED,
            actor,
            "access",
            papers[0]["closing"],
            detail=json.dumps({"after": first}),
            conn=conn,
        )
        last = _last(conn)
    return {"documents": len(back), "last": last}
