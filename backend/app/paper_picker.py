"""The review page's paper picker: every paper the caller may read, in six plain groups (owner correction C.10, 6 Dec 2026).

The old picker was one mixed list cut to the newest papers the page had loaded plus 50 found by a typed search. This lists every
document the caller may read, with no cap, each in ONE group, and the counts are taken from the lists themselves so they cannot
differ. Classification, never access (rule 5): the groups say what a paper is; the caller's access scope decides which papers
exist here at all, and the optional `exclude_role` can only narrow it. Reads the stored role, kind and register type; no model, no
network, no document text.
"""

from __future__ import annotations

from . import document_names, kind_list
from .db import connect

SUBMITTALS = "Submittals"
CONTRACTS = "Contracts and Specifications"
DRAWINGS = "Drawings"
CORRESPONDENCE = "Correspondence"
STANDARDS = "Standards"
OTHER = "Other"
#: The groups, in the order the picker shows them.
GROUPS: tuple[str, ...] = (SUBMITTALS, CONTRACTS, DRAWINGS, CORRESPONDENCE, OTHER, STANDARDS)

_CONTRACT_ROLES = frozenset({"CONTRACT_DOCUMENT", "SPECIFICATION"})
_CONTRACT_KINDS = frozenset({"contract", "specification"})
_CORRESPONDENCE_KINDS = frozenset({"letter", "transmittal"})
_CORRESPONDENCE_WORDS = ("correspondence", "letter", "transmittal", "minutes", "memo")


def group_of(role: str | None, kind: str | None, doc_type: str | None) -> str:
    """The one group of a paper. A contractor submittal (by role) is a Submittal. Otherwise what the paper IS comes first: a drawing or a
    letter by the kind the sorter read (or the register's type), even when its role is the broad "contract document" (a drawing in a
    contract package is still a drawing); then the contract and specification roles and kinds. A paper with none of these is "Other":
    never dropped."""
    if role == "CONTRACTOR_SUBMITTAL":
        return SUBMITTALS
    if role == "COMPANY_STANDARD":
        return STANDARDS
    type_words = (doc_type or "").lower()
    if (kind and kind_list.family_of(kind) == "drawing_diagram") or "drawing" in type_words:
        return DRAWINGS
    if kind in _CORRESPONDENCE_KINDS or any(w in type_words for w in _CORRESPONDENCE_WORDS):
        return CORRESPONDENCE
    if role in _CONTRACT_ROLES or kind in _CONTRACT_KINDS:
        return CONTRACTS
    return OTHER


def picker(scope, exclude_roles: tuple[str, ...] = ()) -> dict:
    """{groups: [{name, count, items: [{id, name, file_name, number, title, role}]}], total, boundary}: the papers `scope` may read, newest first inside a
    group. `exclude_roles` only narrows (the CRS template is never a paper). `count` is len(items), always."""
    conn = connect()
    rows = conn.execute(
        f"""SELECT d.id AS id, {document_names.shown_sql('d')} AS name, d.filename AS file_name, d.uploaded_at AS uploaded_at,
                   c.document_role AS role, c.document_number AS number, c.title AS title, c.doc_type AS doc_type,
                   k.kind AS kind
            FROM documents d
            LEFT JOIN document_classification c ON c.document_id = d.id
            LEFT JOIN document_kinds k ON k.document_id = d.id
            ORDER BY d.uploaded_at DESC, d.id"""
    ).fetchall()
    enumerate_ids = (not scope.unrestricted) or bool(scope.query_attachment_ids)
    allowed = scope.allowed_document_ids
    skip = frozenset(exclude_roles)
    buckets: dict[str, list[dict]] = {g: [] for g in GROUPS}
    for r in rows:
        if enumerate_ids and r["id"] not in allowed:
            continue  # intersection only: a paper outside the caller's access is not here, not counted, not named
        if r["role"] in skip:
            continue
        group = group_of(r["role"], r["kind"], r["doc_type"])
        buckets[group].append(
            {"id": r["id"], "name": r["name"], "file_name": r["file_name"], "number": r["number"] or None, "title": r["title"] or None, "role": r["role"] or None}
        )
    groups = [{"name": g, "count": len(buckets[g]), "items": buckets[g]} for g in GROUPS]
    total = sum(g["count"] for g in groups)
    return {
        "groups": groups,
        "total": total,
        "boundary": f"{total:,} document{'s' if total != 1 else ''} you may open"
        + (", not counting the CRS template" if skip else ""),
    }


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
