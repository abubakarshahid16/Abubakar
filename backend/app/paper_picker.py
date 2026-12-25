"""The review page's paper picker: every paper the caller may read, in six plain groups (owner correction C.10, 6 Dec 2026).

The old picker was one mixed list cut to the newest papers the page had loaded plus 50 found by a typed search. This lists every
document the caller may read, with no cap, each in ONE group, and the counts are taken from the lists themselves so they cannot
differ. Classification, never access (rule 5): the groups say what a paper is; the caller's access scope decides which papers
exist here at all, and the optional `exclude_role` can only narrow it. Reads the stored role, kind and register type; no model, no
network, no document text.
"""

from __future__ import annotations

from . import document_names, document_register, document_register_list, document_register_search
from .db import connect

SUBMITTALS = "Submittals"
CONTRACTS = "Contracts and Specifications"
DRAWINGS = "Drawings"
CORRESPONDENCE = "Letters and messages"
STANDARDS = "Standards"
OTHER = "Other"
#: The groups, in the order the picker shows them.
GROUPS: tuple[str, ...] = (SUBMITTALS, CONTRACTS, DRAWINGS, CORRESPONDENCE, OTHER, STANDARDS)

def picker(scope, exclude_roles: tuple[str, ...] = ()) -> dict:
    """{groups: [{name, count, items: [{id, name, file_name, number, title, role}]}], total, boundary}: the papers `scope` may read, newest first inside a
    group. `exclude_roles` only narrows (the CRS template is never a paper). `count` is len(items), always."""
    conn = connect()
    rows = conn.execute(
        f"""SELECT d.id AS id, {document_names.shown_sql('d')} AS name, d.filename AS file_name, d.uploaded_at AS uploaded_at,
                   c.document_role AS role, c.document_number AS number, c.title AS title
            FROM documents d
            LEFT JOIN document_classification c ON c.document_id = d.id
            ORDER BY d.uploaded_at DESC, d.id"""
    ).fetchall()
    allowed = scope.allowed_document_ids
    skip = frozenset(exclude_roles)
    # THE ONE KIND HOME (C.6): the group follows the kind the register, the Dashboard and Chat's counts use, computed once per call from the
    # caller's own ids, so the picker can never put a paper in a group the other counts would not.
    kind_of = document_register_list.kinds(allowed)
    # THE ONE BOUNDARY (17 Dec 2026): the Documents page counts the library less the merged files kept as the original (their parts are
    # the documents); the picker counted them too and said 2 more. The same set now, and the sentence says what it leaves out.
    counted = document_register_list.library_ids(allowed)
    kept, copies = document_register_list.counted_apart(allowed)
    buckets: dict[str, list[dict]] = {g: [] for g in GROUPS}
    for r in rows:
        if r["id"] not in counted:
            continue  # intersection only: a paper outside the caller's access is not here, not counted, not named; nor a merged original
        if r["role"] in skip:
            continue
        group = document_register_list.picker_group_of(kind_of.get(r["id"]), r["role"])
        buckets[group].append(
            {"id": r["id"], "name": r["name"], "file_name": r["file_name"], "number": r["number"] or None, "title": r["title"] or None, "role": r["role"] or None}
        )
    groups = [{"name": g, "count": len(buckets[g]), "items": buckets[g]} for g in GROUPS]
    total = sum(g["count"] for g in groups)
    return {
        "groups": groups,
        "total": total,
        "boundary": f"{total:,} document{'s' if total != 1 else ''} you may open"
        + (", not counting the CRS template" if skip else "")
        + (f"; {kept} merged file{'' if kept == 1 else 's'} kept as the original {'is' if kept == 1 else 'are'} left out (the parts are listed)" if kept else "")
        + (f"; {document_register_list.copy_words(copies)}" if copies else ""),
    }


def found(scope, q: str) -> dict:
    """{ids, partial}: the papers the find box of the Documents page finds for the same words (any order, its own titles and tags), best
    first, so the two boxes never disagree (walk of 24 Dec 2026: none here, six there). Only papers `scope` may read."""
    rows = document_register_list.all_rows(scope)
    matches, partial, *_ = document_register_search.rank(connect(), rows, q, dict(document_register.BUTTONS))
    return {"ids": sorted(matches, key=lambda i: (-matches[i], i)), "partial": partial and bool(matches)}


def matching_ids(query: str, allowed: frozenset[str] | None) -> frozenset[str]:
    """The ids of the documents whose shown name, file name, number or title holds every typed word (any case). `allowed` None: no
    narrowing by the caller's access (the caller then intersects); a set: only those ids can come back (intersection, never union)."""
    words = [w for w in query.lower().split() if w]
    if not words:
        return frozenset(allowed) if allowed is not None else frozenset()
    rows = connect().execute(
        f"""SELECT d.id AS id,
                   LOWER({document_names.shown_sql('d')} || ' ' || d.filename || ' ' || COALESCE(c.document_number, '') || ' '
                         || COALESCE(c.title, '')) AS hay
            FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"""
    ).fetchall()
    found = frozenset(r["id"] for r in rows if all(w in r["hay"] for w in words))
    return found if allowed is None else found & allowed
