"""A PART OF A CONTRACT IS NEVER SUGGESTED AS A CONTRACTOR SUBMITTAL (owner's correction C.5, 6 Dec 2026: "Prevent incorrect
contractor-submittal role suggestions for contract parts").

A role is SUGGESTED in three places, all read by a person before one click sets it: the kind row's evidence written after a file is
read in (`document_kind.suggest_kind_and_role`), the same evidence as the screens are served it (`doc_router.of_documents`), and the
groups of role-less papers offered for one click (`api.upload_role_suggestion.pending_groups`). Each suggests "contractor submittal"
for a datasheet, a procedure, a drawing or a transmittal, or for any file uploaded on the review page; a datasheet or a procedure
that is an attachment of a contract was offered as a contractor's paper.

THE ONE RULE (`guarded`, `contract_part_ids`): when the code's own kind decision reads a paper as a PART OF A CONTRACT
(`paper_issuer.contract_parts`: a confirmed contract kind, a contract role, split from a contract file, a stored contract kind, or a
contract-part label), or its decided kind is "contract", the suggestion is a CONTRACT DOCUMENT with the reason, never a contractor
submittal. A person's own choice still decides: a confirmed kind or a recorded role is never overruled (`contract_parts` reads them
first), and a suggestion is never a role (nothing here writes; the role is set only by the existing role write). The safe side: a
contract never joins the Claude approved list by itself, a contractor submittal can.
Words and ids only; no model, no socket, no write."""

from __future__ import annotations

SUBMITTAL, CONTRACT_DOC = "CONTRACTOR_SUBMITTAL", "CONTRACT_DOCUMENT"
CONTRACT_KIND = "contract"
WHY_KIND = "its contents read as a contract document"


def contract_part_ids(conn, document_ids) -> dict[str, str]:
    """{id: why it is a part of a contract} for each given paper the code's own kind decision reads as one."""
    from . import paper_issuer

    return paper_issuer.contract_parts(conn, document_ids)


def as_contract_part(why: str, was: dict | None = None) -> dict:
    """The suggestion for a part of a contract: a contract document, with the reason (and the page it came from, if any)."""
    out = {
        "role": CONTRACT_DOC,
        "basis": "kind",
        "kind": CONTRACT_KIND,
        "why": f"a part of a contract: {why}",
    }
    if was:
        out["page"] = was.get("page")
        if was.get("role") and was.get("role") != CONTRACT_DOC:
            # what the page or the kind alone would have suggested (said, never hidden)
            out["instead_of"] = was["role"]
    return out


def guarded(
    conn, document_id: str, suggestion: dict | None, why: str | None = None
) -> dict | None:
    """`suggestion` as it is, unless it says contractor submittal for a paper that is a part of a contract (`why`, when the caller
    already decided it, else read here): then the contract document suggestion."""
    if not isinstance(suggestion, dict) or suggestion.get("role") != SUBMITTAL:
        return suggestion
    if why is None:
        why = contract_part_ids(conn, [str(document_id)]).get(str(document_id))
    if not why and str(suggestion.get("kind") or "") == CONTRACT_KIND:
        why = WHY_KIND
    return as_contract_part(why, suggestion) if why else suggestion
