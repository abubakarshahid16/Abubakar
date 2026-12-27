"""THE SAME PAPER HELD TWICE (owner, 24 Dec 2026: no duplicates): one file is used and shown, the other is SET ASIDE as its copy.

Nothing is deleted: the copy stays stored, and a reply, a finding or a link that names it still opens it. It only leaves the searches,
the counts and the lists, and no new review chooses it (`kept_out_books.kept_out`). A person's decision, recorded with the words that
differ and an audit row, and taken back with `take_back`.

A copy is aside ONLY WHILE the kept paper can stand in for it (`_conditions`, the one list): it is read as far, serves the same role,
is found under the same number, has its rules, is not replaced or kept out of use, not waiting for confirmation, not a copy itself, and every role that may open the copy
may open it too. Otherwise the copy is simply in use again: nobody loses a paper or a rule. `back_in_use` names those for a person.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from functools import lru_cache

SUBMITTAL_ROLE = "CONTRACTOR_SUBMITTAL"
SET_ASIDE, TAKEN_BACK = "document_copy.set_aside", "document_copy.taken_back"


class NotACopy(ValueError):
    """The two papers may not be tied together; says why."""


def _has_table(conn, name: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (name,)).fetchone()
        is not None
    )


def _conditions(conn) -> list[tuple[str, str, list]]:
    """(what is wrong, SQL true when it is, its parameters) for a pair `c` (document_id, kept_id). The one list: `aside` and the words
    said to a person are both read from it."""
    from . import correspondence_store, merged_state, states
    from .company_standard_confirm import held_clause
    from .standards import COMPANY_STANDARD

    held, held_params = held_clause("c.kept_id")
    out_of_use = merged_state.never_books(conn) | correspondence_store.held_out_ids(
        conn
    )
    answerable = ",".join(f"'{s}'" for s in sorted(states.ANSWERABLE_STATES))
    role = "COALESCE((SELECT document_role FROM document_classification WHERE document_id = {}), '')"
    status = "(SELECT status FROM documents WHERE id = {})"
    has_rules = _has_table(
        conn, "standard_requirements"
    )  # made when the first standard is read
    rules = (
        "(SELECT COUNT(*) FROM standard_requirements WHERE standard_document_id = {} AND superseded_at IS NULL)"
        if has_rules
        else "0"
    )
    return [
        (
            "the paper to keep is not in the library",
            "NOT EXISTS (SELECT 1 FROM documents WHERE id = c.kept_id)",
            [],
        ),
        (
            "the paper to keep cannot be searched yet",
            f"{status.format('c.kept_id')} NOT IN ({answerable})",
            [],
        ),
        (
            "the paper to keep is not read to the end, and the copy is",
            f"{status.format('c.kept_id')} <> '{states.READY}' AND {status.format('c.document_id')} = '{states.READY}'",
            [],
        ),
        (
            "the paper to keep is itself set aside as a copy",
            "EXISTS (SELECT 1 FROM document_copies x WHERE x.document_id = c.kept_id)",
            [],
        ),
        (
            "the paper to keep is marked as replaced",
            "EXISTS (SELECT 1 FROM document_classification WHERE document_id = c.kept_id AND superseded_by IS NOT NULL)",
            [],
        ),
        (
            "the paper to keep is itself kept out of use (an attachment nobody filed, a merged file being split, or held out of search)",
            "c.kept_id IN (SELECT value FROM json_each(?))",
            [json.dumps(sorted(out_of_use))],
        ),
        (
            "the two papers have different roles",
            f"{role.format('c.document_id')} <> {role.format('c.kept_id')}",
            [],
        ),
        (
            "the paper to keep has less than half of the copy's rules",
            f"{rules.format('c.kept_id')} * 2 < {rules.format('c.document_id')}",
            [],
        ),
        (
            "the paper to keep waits for confirmation",
            f"{role.format('c.kept_id')} = '{COMPANY_STANDARD}' AND {held}",
            held_params,
        ),
        (
            "not everyone who may open the copy may open the paper to keep",
            "EXISTS (SELECT 1 FROM document_role_access a WHERE a.document_id = c.document_id AND NOT EXISTS (SELECT 1 FROM"
            " document_role_access b WHERE b.document_id = c.kept_id AND b.role_id = a.role_id AND b.permission = a.permission))",
            [],
        ),
    ]


def _why_not(conn, document_id: str, kept_id: str) -> str | None:
    """Why `kept_id` cannot stand in for `document_id` now, or None: the first of `_conditions` that is true."""
    for why, sql, params in _conditions(conn):
        if conn.execute(
            f"WITH c(document_id, kept_id) AS (SELECT ?, ?) SELECT 1 FROM c WHERE {sql}",
            [document_id, kept_id, *params],
        ).fetchone():
            return why
    papers = _papers(conn, {document_id, kept_id})
    return NOT_FOUND if _not_found(papers[document_id], papers[kept_id]) else None


def aside(conn) -> dict[str, str]:
    """{copy: the paper that stands in for it now}. The one reading every search, count, list and review goes by."""
    try:
        if conn.execute("SELECT 1 FROM document_copies LIMIT 1").fetchone() is None:
            return {}
    except sqlite3.OperationalError as exc:
        if "document_copies" not in str(exc):
            raise
        return {}  # a database made before this table: nothing is set aside
    tests = _conditions(conn)
    where = " AND ".join(f"NOT ({sql})" for _, sql, _ in tests)
    rows = conn.execute(
        f"SELECT c.document_id, c.kept_id FROM document_copies c WHERE {where}",
        [p for _, _, ps in tests for p in ps],
    ).fetchall()
    papers = _papers(conn, {i for r in rows for i in (r[0], r[1])})
    return {
        str(r[0]): str(r[1]) for r in rows if not _not_found(papers[r[0]], papers[r[1]])
    }


def back_in_use(conn) -> dict[str, str]:
    """{copy: why} of the copies in use again because the kept paper cannot stand in for them now: for a person to settle."""
    if not _has_table(conn, "document_copies"):
        return {}
    pairs = conn.execute("SELECT document_id, kept_id FROM document_copies").fetchall()
    now = aside(conn)
    return {
        str(r[0]): _why_not(conn, r[0], r[1]) or "" for r in pairs if r[0] not in now
    }


def without_copies(conn, allowed) -> frozenset[str]:
    """`allowed` less the copies whose kept paper is in it too. Only ever narrows (rule 5); a copy asked for by itself stays."""
    allowed = frozenset(allowed)
    return allowed - {copy for copy, kept in aside(conn).items() if kept in allowed}


def copies_of(
    conn, kept_id: str, allowed, now: dict[str, str] | None = None
) -> list[dict]:
    """The copies set aside for one paper that the reader may open: {id, filename, difference, set_at}. `now`: `aside`, when known."""
    mine = [
        c
        for c, k in (aside(conn) if now is None else now).items()
        if k == kept_id and c in allowed
    ]
    marks = ",".join("?" * len(mine))
    rows = conn.execute(
        "SELECT c.document_id AS id, d.filename AS filename, c.difference AS difference, c.set_at AS set_at FROM document_copies c"
        f" JOIN documents d ON d.id = c.document_id WHERE c.document_id IN ({marks}) ORDER BY c.set_at, d.filename",
        mine,
    ).fetchall()
    return [{k: r[k] for k in ("id", "filename", "difference", "set_at")} for r in rows]


def _audit(
    conn, action: str, document_id: str, actor: tuple[str | None, str], detail: dict
) -> None:
    conn.execute(
        "INSERT INTO audit_events (at, actor_user_id, actor_username, action, resource_type, resource_id, outcome, detail)"
        " VALUES (?, ?, ?, ?, 'document', ?, 'ok', ?)",
        (
            datetime.now(UTC).isoformat(timespec="seconds"),
            *actor,
            action,
            document_id,
            json.dumps(detail),
        ),
    )


def refusal(conn, document_id: str, kept_id: str) -> str | None:
    """Why `document_id` may not be set aside as a copy of `kept_id`, or None."""
    if document_id == kept_id:
        return "a paper is not its own copy"
    if not _has_table(conn, "document_copies"):
        return "this database has no table for copies yet: start the new version on it once"
    if (
        conn.execute("SELECT 1 FROM documents WHERE id = ?", (document_id,)).fetchone()
        is None
    ):
        return "the copy is not in the library"
    if conn.execute(
        "SELECT 1 FROM document_copies WHERE kept_id = ?", (document_id,)
    ).fetchone():
        return "another paper is set aside as a copy of this one"
    now = conn.execute(
        "SELECT kept_id FROM document_copies WHERE document_id = ?", (document_id,)
    ).fetchone()
    if now is not None and now[0] != kept_id:
        return "it is set aside as a copy of another paper already"
    if _papers(conn, {document_id})[document_id]["document_role"] == SUBMITTAL_ROLE:
        return (
            "this is for standards and contract papers, not for what a contractor sent"
        )
    why = _why_not(conn, document_id, kept_id)
    if why or now is not None:
        return why  # a pair on record is not asked for its rules again
    return _other_revision(conn, document_id, kept_id) or _loses_rules(
        conn, document_id, kept_id
    )


def _papers(conn, ids) -> dict[str, dict]:
    return {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT d.id AS id, d.filename AS filename, c.document_number AS document_number, c.document_role AS document_role,"
            " c.revision AS revision FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"
            " WHERE d.id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(ids)),),
        )
    }


def numbers_of(paper: dict) -> list[str]:
    """The standard numbers a paper is cited by: the recorded one, and those its file name carries."""
    from . import applicability, standard_ids

    name = paper["filename"] or ""
    read = [
        paper["document_number"],
        applicability.library_identifier(name),
        applicability._file_identifier(name),
        *(c[0] for c in standard_ids.find_citations(name)),
    ]
    return list(dict.fromkeys(n for n in read if n))


@lru_cache(maxsize=2048)
def _answers_to(copy: tuple, kept: tuple) -> bool:
    """Is the kept standard found under every number its copy is cited by? (number, file name) of each."""
    from . import applicability

    keys = ("document_number", "filename")
    library = [dict(zip(keys, kept, strict=True))]
    return all(
        applicability.find_standard(library, number)
        for number in numbers_of(dict(zip(keys, copy, strict=True)))
    )


def _not_found(copy: dict, kept: dict) -> bool:
    """A review that cites the copy's number would not find the paper to keep. Asked of rule books only."""
    from .aim_review.library import usable

    if not usable(copy):
        return False
    return not _answers_to(
        (copy["document_number"], copy["filename"]),
        (kept["document_number"], kept["filename"]),
    )


NOT_FOUND = "a paper that cites the copy's number would not find the paper to keep"


def revisions_of(paper: dict) -> set[str]:
    """The revisions a paper is known by: the recorded one and the one its file name states ("Rev 08", "8" and "08" are one)."""
    from .document_register_shown import name_revision

    said = [paper["revision"], name_revision(paper["filename"] or "")]
    plain = (
        re.sub(r"^(?:revision|rev)?[\s.]*(?:no)?[\s.]*0*(?=\w)", "", str(s).strip().lower())
        for s in said
        if s
    )
    return {p for p in plain if p}


def _other_revision(conn, document_id: str, kept_id: str) -> str | None:
    """Two revisions are two papers, never a paper and its copy: which one governs is recorded elsewhere, by a person."""
    papers = _papers(conn, {document_id, kept_id})
    of_copy, of_kept = revisions_of(papers[document_id]), revisions_of(papers[kept_id])
    if of_copy and of_kept and of_copy.isdisjoint(of_kept):
        return f"the copy is revision {', '.join(sorted(of_copy))} and the paper to keep is revision {', '.join(sorted(of_kept))}"
    return None


def words_shared(conn, document_id: str, kept_id: str) -> int | None:
    """How many of a hundred words of the copy stand in the paper to keep too, as often; None when the copy has no words. For a person."""
    from collections import Counter

    copy, kept = (
        Counter(
            w
            for r in conn.execute(
                "SELECT COALESCE((SELECT NULLIF(o.text, '') FROM page_ocr o WHERE o.document_id = p.document_id AND o.page_no = p.page_no),"
                " p.text) FROM pages p WHERE p.document_id = ?",
                (i,),
            )
            for w in re.findall(r"\w+", (r[0] or "").lower())
        )
        for i in (document_id, kept_id)
    )
    return (copy & kept).total() * 100 // copy.total() if copy else None


def _loses_rules(conn, document_id: str, kept_id: str) -> str | None:
    """Asked when the pair is made: nine in ten of the copy's rules. `_conditions` asks for half, so a new reading of the kept paper does
    not bring the copy back and forth."""
    if not _has_table(conn, "standard_requirements"):
        return None
    rules = [
        conn.execute(
            "SELECT COUNT(*) FROM standard_requirements WHERE standard_document_id = ? AND superseded_at IS NULL",
            (i,),
        ).fetchone()[0]
        for i in (kept_id, document_id)
    ]
    if rules[0] * 10 < rules[1] * 9:
        return f"the paper to keep has {rules[0]} rules and the copy {rules[1]}"
    return None


def kept_from_a_copy(conn, query_id: str, document_id: str, quote_hash: str):
    """This query's evidence row with the same words from a copy of this paper, or None: one passage is one source, whichever file it was
    read in, and what a person turned down stays turned down. A row in use counts only when everyone who may open this paper may open
    the copy too, and while the copy is not marked as replaced (a person's "superseded" on the passage itself holds): a source its reader cannot open, or may not cite, is no source."""
    copies = [c for c, kept in aside(conn).items() if kept == document_id]
    if not copies:
        return None
    return conn.execute(
        "SELECT id, supersession_state, evidence_state, document_id FROM query_evidence WHERE query_id = ? AND quote_hash = ?"
        " AND document_id IN (SELECT value FROM json_each(?)) AND (evidence_state = 'rejected' OR (NOT EXISTS (SELECT 1 FROM"
        " document_role_access a WHERE a.document_id = ? AND NOT EXISTS (SELECT 1 FROM document_role_access b WHERE"
        " b.document_id = query_evidence.document_id AND b.role_id = a.role_id AND b.permission = a.permission))"
        " AND NOT EXISTS (SELECT 1 FROM document_classification s WHERE"
        " s.document_id = query_evidence.document_id AND s.superseded_by IS NOT NULL))) ORDER BY evidence_state = 'rejected' DESC, created_at",
        (query_id, quote_hash, json.dumps(copies), document_id),
    ).fetchone()


def set_aside(
    conn,
    document_id: str,
    kept_id: str,
    *,
    difference: str,
    actor: tuple[str | None, str],
) -> bool:
    """Set one paper aside as the copy of another. `difference`: the words that differ, "" when none. False when it was so already."""
    if conn.execute(
        "SELECT 1 FROM document_copies WHERE document_id = ? AND kept_id = ?",
        (document_id, kept_id),
    ).fetchone():
        return False
    why = refusal(conn, document_id, kept_id)
    if why:
        raise NotACopy(why)
    with conn:
        conn.execute(
            "INSERT INTO document_copies (document_id, kept_id, difference, set_by_name, set_at) VALUES (?, ?, ?, ?, ?)",
            (
                document_id,
                kept_id,
                difference,
                actor[1],
                datetime.now(UTC).isoformat(timespec="seconds"),
            ),
        )
        _audit(conn, SET_ASIDE, document_id, actor, {"kept": kept_id})
    return True


def take_back(conn, document_id: str, *, actor: tuple[str | None, str]) -> bool:
    """The paper is in use again. False when it was not set aside."""
    with conn:
        if (
            conn.execute(
                "DELETE FROM document_copies WHERE document_id = ?", (document_id,)
            ).rowcount
            == 0
        ):
            return False
        _audit(conn, TAKEN_BACK, document_id, actor, {})
    return True
