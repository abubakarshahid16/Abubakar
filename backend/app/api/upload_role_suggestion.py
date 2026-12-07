"""One upload for the whole app (order 14 lane E, owner 16 Nov 2026): what the screens need to know about the suggested role.

    GET /api/document-kinds/role-suggestion   {"enabled": bool, "review_roles": [...]}

`enabled` mirrors `upload_role_suggestion_enabled`; `review_roles` are the roles the AI Submittal Review page lists (contractor
submittals; with the switch on, contract documents too). Read only: no document, no text, no write. Confirming a suggested role
uses the existing role write (POST /api/documents/bulk/role, administrators only), so the role rules, the approval hook and the
audit stay the existing ones.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from .. import access, aim_review_gate
from ..config import settings

router = APIRouter()

SUBMITTAL, CONTRACT = "CONTRACTOR_SUBMITTAL", "CONTRACT_DOCUMENT"


#: The roles that are never a paper under review: a rule book and the CRS template. With the general review on, the review page
#: lists EVERY other readable paper (a paper with no role recorded included): the general review takes every kind of paper.
NOT_A_PAPER_ROLES = ["COMPANY_STANDARD", "CRS_TEMPLATE"]


class UploadRoleSuggestionOut(BaseModel):
    enabled: bool
    review_roles: list[str]
    #: Non-empty: the review page lists every paper EXCEPT these roles (`GET /api/documents?exclude_role=`), not only `review_roles`.
    exclude_roles: list[str] = []


def review_roles() -> list[str]:
    """The roles the review page lists: contractor submittals; with the switch on, contract documents too."""
    return (
        [SUBMITTAL, CONTRACT]
        if settings.upload_role_suggestion_enabled
        else [SUBMITTAL]
    )


@router.get(
    "/api/document-kinds/role-suggestion", response_model=UploadRoleSuggestionOut
)
def upload_role_suggestion(
    _scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    return {
        "enabled": bool(settings.upload_role_suggestion_enabled),
        "review_roles": review_roles(),
        "exclude_roles": list(NOT_A_PAPER_ROLES)
        if aim_review_gate.general_on()
        else [],
    }


# ----------------------------------------------------------------------------------------------- pending suggestions
# A role-less paper whose KIND the code decided (a contract, a standard, ...) is offered one role for the whole group, with ONE
# administrator click (the existing bulk role write). A suggestion is never a role: nothing here writes (rule 4).

#: At most this many ids per group are returned (the count is always the whole number).
MAX_IDS = 500


class PendingGroup(BaseModel):
    #: "package": the parts of one split merged file; "loose": papers on their own.
    scope: str
    role: str
    #: The kind the code decided for these papers (the same for every paper of the group).
    kind: str
    count: int
    #: How many ids are returned (at most MAX_IDS); the click sets the role on these only.
    sent: int
    #: How many of them are a guess from the opening words or from a title-number disagreement (said, never hidden).
    guesses: int
    parent_id: str | None = None
    #: True when the code read these papers as parts of a contract (so the role is contract document though the kind alone says submittal).
    contract_part: bool = False
    document_ids: list[str]


class PendingSuggestionsOut(BaseModel):
    can_confirm: bool
    total: int
    groups: list[PendingGroup]


def pending_groups(conn, scope: access.AccessScope) -> list[dict]:
    """The offers for papers the caller may read that have NO role and whose kind (suggested or confirmed, never "needs an
    engineer") points to one. Read only. One group per (split file, role, kind); the loose papers one per (role, kind)."""
    import json

    from .. import document_kind

    rows = conn.execute(
        "SELECT k.document_id, k.kind, k.evidence, p.parent_id FROM document_kinds k"
        " LEFT JOIN document_classification c ON c.document_id = k.document_id"
        " LEFT JOIN merged_pdf_parts p ON p.child_id = k.document_id"
        " WHERE k.state IN ('suggested','confirmed') AND (c.document_role IS NULL OR c.document_role = '')"
        " ORDER BY k.document_id"
    ).fetchall()
    from .. import role_suggestion_guard as G

    rows = [
        r for r in rows if scope.may_read(r["document_id"])
    ]  # ACCESS FIRST: nothing of a paper the caller may not read is read
    # C.5: a paper the code's own kind decision reads as a part of a contract is offered as a contract document, never a submittal
    parts = G.contract_part_ids(conn, [r["document_id"] for r in rows
                                       if document_kind.ROLE_FOR_KIND.get(r["kind"] or "") == G.SUBMITTAL])  # fmt: skip
    groups: dict[tuple, dict] = {}
    for r in rows:
        doc = r["document_id"]
        role = document_kind.ROLE_FOR_KIND.get(r["kind"] or "")
        as_part = role == G.SUBMITTAL and doc in parts
        role = G.CONTRACT_DOC if as_part else role
        if role is None:
            continue
        try:
            held = json.loads(r["evidence"] or "{}")
        except ValueError:
            held = {}
        guess = bool(held.get("guess")) if isinstance(held, dict) else False
        parent = r["parent_id"]
        if parent is not None and not scope.may_read(parent):
            parent = None  # a merged file the caller may not read is never named; its parts are listed as their own
        key = (parent, role, r["kind"])
        g = groups.setdefault(
            key,
            {
                "scope": "package" if parent else "loose",
                "sent": 0,
                "role": role,
                "kind": r["kind"],
                "count": 0,
                "guesses": 0,
                "parent_id": parent,
                "contract_part": as_part,
                "document_ids": [],
            },
        )
        g["count"] += 1
        g["guesses"] += int(guess)
        if len(g["document_ids"]) < MAX_IDS:
            g["document_ids"].append(doc)
            g["sent"] += 1
    return sorted(groups.values(), key=lambda g: (g["scope"] != "package", -g["count"]))


@router.get(
    "/api/document-kinds/role-suggestions/pending", response_model=PendingSuggestionsOut
)
def pending_role_suggestions(
    scope: access.AccessScope = Depends(access.current_scope),
) -> dict:
    from ..db import connect

    groups = pending_groups(connect(), scope)
    return {
        "can_confirm": bool(scope.is_admin),
        "total": sum(g["count"] for g in groups),
        "groups": groups,
    }
