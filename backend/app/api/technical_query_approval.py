"""The routes of "How replies are approved" (owner, 22 Dec 2026; `technical_query_approval`). Every per-mode rule is enforced HERE, on
the server; the screens only mirror it. Behind the technical-query switch (404 when off) and `TQ_APPROVAL_MODES_ENABLED` (every write
here refuses when off: Individual only, as before).

  GET  /api/technical-query-approval/mode            the mode, who chose it and when; whether the caller may change it or approve
  PUT  /api/technical-query-approval/mode            an administrator chooses the mode (audited)
  GET  /api/technical-query-approval/waiting         the replies waiting for approval the caller may open, with warnings and refusals
  POST /api/technical-query-approval/bulk            approve several replies at once (Bulk mode): one audit row per reply
  GET  /api/technical-query-approval/{id}            what the page says about this reply's approval
  POST /api/technical-query-approval/{id}/check      mark the reply checked (recorded as checked by <role>, never approved)
  POST /api/technical-query-approval/{id}/release.docx   the reply before approval (Optional mode), marked DRAFT: not approved by COMPANY

A query the caller may not open (not theirs, or resting on a source, an earlier ruling or an attachment they may not read) is refused
and COUNTED, never named. Nothing here sends anything.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .. import access, technical_queries
from .. import technical_query_approval as approval
from ..api_utils import _require_identity_to_write
from ..config import settings
from ..db import connect
from . import technical_queries as tq_api

router = APIRouter(dependencies=[Depends(technical_queries.ensure_ready)])
log = logging.getLogger(__name__)
_WAITING = "awaiting_review"
PERSON_WORDS = "Sign in first: approving or marking a reply checked is recorded with your name."
BULK_ROW_FAULT = "This reply could not be approved because of a fault on the server. Open it and try again."
#: The most waiting rows the list route returns (the bulk action itself takes at most `approval.BULK_CAP`).
WAITING_LIMIT = 200


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a field the server does not know (an "approved": true) is refused, never ignored


class ModeIn(_Strict):
    mode: str = Field(min_length=1, max_length=20)


class BulkItem(_Strict):
    query_id: str = Field(min_length=1, max_length=200)
    draft_id: str = Field(min_length=1, max_length=200)


class BulkIn(_Strict):
    items: list[BulkItem] = Field(min_length=1, max_length=1000)
    include_warnings: bool = False


class CheckIn(_Strict):
    draft_id: str = Field(min_length=1, max_length=200)


class _ApprovalOpen(BaseModel):
    model_config = ConfigDict(extra="allow")


def _visible(scope: access.AccessScope) -> tuple[str | None, bool, bool]:
    return scope.user_id, scope.is_admin, scope.unrestricted


def _may_not_open(item: dict, scope: access.AccessScope) -> bool:
    """The same refusals as the reply file (`GET .../response.docx`): a source, an earlier ruling or an attachment this person may not
    read. Such a query is counted, never named."""
    if scope.unrestricted:
        return False
    if any(e["document_id"] not in scope.allowed_document_ids for e in item.get("evidence", [])):
        return True
    if tq_api._earlier_rulings_hidden(item, scope):
        return True
    return tq_api._hide_unreadable_attachment_text(item, scope) is not item


def _open(query_id: str, scope: access.AccessScope) -> dict | None:
    item = technical_queries.get(query_id, *_visible(scope))
    if item is None or _may_not_open(item, scope):
        return None
    return item


def _require_on() -> None:
    if not approval.enabled():
        raise tq_api._refuse(409, approval.OFF_WORDS)


def _require_person(scope: access.AccessScope) -> None:
    """An act recorded against a person needs a signed-in person: with sign-in off (no user id) nothing is approved or marked
    checked, as the mode change already refuses (review A of #2328, S1)."""
    if not scope.user_id:
        raise tq_api._refuse(403, PERSON_WORDS)


def _require_mode(wanted: str) -> None:
    _require_on()
    if approval.mode() != wanted:
        raise tq_api._refuse(409, approval.NOT_IN_MODE[wanted])


def _ref(item: dict) -> str:
    return str(item.get("ref_display") or "").strip() or "a query without a number"


@router.get("/api/technical-query-approval/mode", response_model=_ApprovalOpen)
def approval_mode(scope: access.AccessScope = Depends(access.current_scope)):
    with connect() as conn:
        out = approval.setting(conn)
    return {**out, "can_change": bool(scope.is_admin and scope.user_id and approval.enabled()),
            "can_approve": tq_api._reviewer(scope)}  # fmt: skip


@router.put("/api/technical-query-approval/mode", response_model=_ApprovalOpen)
def change_approval_mode(body: ModeIn, scope: access.AccessScope = Depends(access.current_scope)):
    """An administrator (a signed-in one: the audit names who) chooses the mode. It never approves or withdraws an approval."""
    if not scope.is_admin or not scope.user_id:
        raise tq_api._refuse(403, approval.ADMIN_WORDS)
    _require_on()
    if body.mode not in approval.MODES:
        raise tq_api._refuse(422, "Choose one of: " + ", ".join(approval.MODES) + ".")
    with connect() as conn:
        out = approval.set_mode(conn, body.mode, scope.user_id)
    return {**out, "can_change": True, "can_approve": tq_api._reviewer(scope)}


@router.get("/api/technical-query-approval/waiting", response_model=_ApprovalOpen)
def waiting_for_approval(scope: access.AccessScope = Depends(access.current_scope)):
    """The replies waiting for approval this person may open: each with its warnings (left out of a bulk approval unless asked) and the
    reason an approval would be refused (never approvable in bulk). A query they may not open is counted, never named. Only Bulk mode shows them,
    so in every other mode nothing is read (24 Dec 2026: each visit to the page opened every waiting query in full, 4 to 5 seconds on live)."""
    enabled, mode = approval.enabled(), approval.mode()
    if not enabled or mode != approval.BULK:
        return {"mode": mode, "enabled": enabled, "can_approve": tq_api._reviewer(scope), "cap": approval.BULK_CAP, "rows": [], "not_shown": 0, "more": False}
    where, args = technical_queries._visible_where(*_visible(scope))
    where += (" AND " if where else " WHERE ") + "status=?"
    with connect() as conn:
        ids = [r["id"] for r in conn.execute(
            f"SELECT id FROM technical_queries{where} ORDER BY updated_at DESC, id LIMIT ?", (*args, _WAITING, WAITING_LIMIT + 1)
        )]  # fmt: skip
    rows, hidden = [], 0
    for query_id in ids[:WAITING_LIMIT]:
        item = _open(query_id, scope)
        if item is None:
            hidden += 1
            continue
        latest = (item.get("drafts") or [None])[-1]
        if latest is None:
            continue
        rows.append({
            "query_id": query_id, "ref": _ref(item), "title": item.get("title_short") or None, "draft_id": latest["id"],
            "version": latest["version"], "ai_written": approval.ai_written(latest),
            "problem": technical_queries.approval_problem(item, latest["id"]), "warnings": approval.warnings(item),
        })  # fmt: skip
    return {"mode": approval.mode(), "enabled": approval.enabled(), "can_approve": tq_api._reviewer(scope), "cap": approval.BULK_CAP,
            "rows": rows, "not_shown": hidden, "more": len(ids) > WAITING_LIMIT}  # fmt: skip


@router.post("/api/technical-query-approval/bulk", response_model=_ApprovalOpen)
def bulk_approve(body: BulkIn, scope: access.AccessScope = Depends(access.current_scope)):
    """Approve several replies at once (Bulk mode). Each reply passes the SAME checks as approving it on its own page and gets its OWN
    audit row (batch id, version, sha256). A row with an open warning is left out unless `include_warnings`; a row an approval would
    refuse is refused with its reason; a row the person may not open is counted, never named. A person without the Query reviewer role
    records each reply as checked by their role; nothing is approved. The result lists exactly what happened to each row."""
    _require_identity_to_write(scope)
    _require_mode(approval.BULK)
    _require_person(scope)
    chosen_by_query: dict[str, BulkItem] = {}
    for one in body.items:  # one row per query: the first choice is kept, the order is kept
        chosen_by_query.setdefault(one.query_id, one)
    items = list(chosen_by_query.values())
    if len(items) > approval.BULK_CAP:
        raise tq_api._refuse(409, f"At most {approval.BULK_CAP} replies can be approved at once; {len(items)} were chosen.")
    reviewer = tq_api._reviewer(scope)
    role = approval.role_of(reviewer=reviewer, admin=scope.is_admin)
    batch = str(uuid.uuid4())
    rows: list[dict[str, Any]] = []
    not_open = 0
    for chosen in items:
        item = _open(chosen.query_id, scope)
        if item is None:
            not_open += 1
            continue
        row = {"query_id": chosen.query_id, "ref": _ref(item)}
        try:
            rows.append({**row, **_bulk_one(chosen, item, scope, reviewer=reviewer, role=role, batch=batch,
                                            include_warnings=body.include_warnings)})  # fmt: skip
        except (PermissionError, ValueError) as exc:
            rows.append({**row, "outcome": "failed", "reason": str(exc)})
        except Exception:  # noqa: BLE001 - any other fault on one row (a busy database): that row failed, every earlier result is still reported
            log.exception("technical query bulk approval: one row failed")
            rows.append({**row, "outcome": "failed", "reason": BULK_ROW_FAULT})
    counts = {k: sum(1 for r in rows if r["outcome"] == k) for k in ("approved", "checked", "left_out", "refused", "failed")}
    return {"batch_id": batch, **counts, "may_not_open": not_open, "rows": rows}


def _bulk_one(chosen: BulkItem, item: dict, scope: access.AccessScope, *, reviewer: bool, role: str, batch: str,
              include_warnings: bool) -> dict[str, Any]:  # fmt: skip
    """One row of a bulk approval: refused (its reason), left out (its warnings), checked (no reviewer role) or approved."""
    problem = technical_queries.approval_problem(item, chosen.draft_id)
    if problem:
        return {"outcome": "refused", "reason": problem}
    warned = approval.warnings(item)
    if warned and not include_warnings:
        return {"outcome": "left_out", "reason": " ".join(warned)}
    if not reviewer:
        with connect() as conn:
            approval.record(conn, chosen.query_id, item["drafts"][-1], approval.CHECKED, approval.BULK, scope.user_id, role,
                            batch_id=batch)  # fmt: skip
        return {"outcome": "checked", "reason": f"Checked by {role}; not approved by COMPANY."}
    technical_queries.decide(chosen.query_id, "approve", scope.user_id, None, chosen.draft_id, *_visible(scope),
                             reviewer=True, approval_mode=approval.BULK, batch_id=batch)  # fmt: skip
    return {"outcome": "approved", "reason": None}


@router.get("/api/technical-query-approval/{query_id}", response_model=_ApprovalOpen)
def reply_approval(query_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    item = _open(query_id, scope)
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    latest = (item.get("drafts") or [None])[-1]
    with connect() as conn:
        out = approval.summary(conn, item)
    problem = technical_queries.approval_problem(item, latest["id"]) if latest else "No reply yet."
    return {**out, "query_id": query_id, "draft_id": latest["id"] if latest else None, "can_approve": tq_api._reviewer(scope),
            "can_check": bool(approval.enabled() and latest and item["status"] == _WAITING),
            "can_release": bool(out["mode"] == approval.OPTIONAL and latest and item["status"] == _WAITING and not problem
                                and approval.release_refusal(item) is None),
            "problem": problem}  # fmt: skip


@router.post("/api/technical-query-approval/{query_id}/check", response_model=_ApprovalOpen)
def check_reply(query_id: str, body: CheckIn, scope: access.AccessScope = Depends(access.current_scope)):
    """Mark the reply checked: recorded as checked by the person's role, in any mode; the status does not change and it never reads
    approved."""
    _require_identity_to_write(scope)
    _require_on()
    _require_person(scope)
    item = _open(query_id, scope)
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    latest = (item.get("drafts") or [None])[-1]
    if latest is None or latest["id"] != body.draft_id:
        raise tq_api._refuse(409, "the check must name the latest reply")
    if item["status"] != _WAITING:
        raise tq_api._refuse(409, "Only a reply waiting for approval can be marked checked.")
    role = approval.role_of(reviewer=tq_api._reviewer(scope), admin=scope.is_admin)
    with connect() as conn:
        approval.record(conn, query_id, latest, approval.CHECKED, approval.mode(conn), scope.user_id, role)
    return reply_approval(query_id, scope)


@router.post(
    "/api/technical-query-approval/{query_id}/release.docx",
    response_class=FileResponse,
    responses={200: {"content": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document": {"schema": {"type": "string", "format": "binary"}}}}},
)
def release_reply(query_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """Optional mode: the reply as the clean letter BEFORE approval, its first line "DRAFT: not approved by COMPANY" (and "AI, to be
    checked" when an AI wrote it). The reply's own checks still hold (a false quote or a missing source never goes into a letter), and
    nothing is released while any hold or label stands (`technical_query_auto.letter_may_be_released`); only the person's approval is
    not needed. No reply email file is ever made from it (that needs `technical_query_return.is_approved_version`). Each file produced writes a "released without approval" audit row. The status never changes."""
    from .. import technical_query_docx

    _require_identity_to_write(scope)
    _require_mode(approval.OPTIONAL)
    item = _open(query_id, scope)
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    latest = (item.get("drafts") or [None])[-1]
    if latest is None:
        raise tq_api._refuse(409, "There is no reply yet.")
    if item["status"] != _WAITING:
        raise tq_api._refuse(409, "Only a reply waiting for approval can be downloaded as a draft; an approved reply has its own download.")
    problem = technical_queries.approval_problem(item, latest["id"]) or approval.release_refusal(item)
    if problem:
        raise tq_api._refuse(409, problem)
    # THE ONE HOME of the reply files' access checks, as response.docx: the looked-up lines in the file are this viewer's too
    # (`technical_query_cited.coverage_for`, rule 5; review A of #2328, M1), and the off-subject marks are this viewer's
    shown = tq_api._off_subject(tq_api._reply_item(query_id, scope), scope)
    if shown["status"] != _WAITING or (shown.get("drafts") or [{}])[-1].get("id") != latest["id"]:
        raise tq_api._refuse(409, "This reply changed a moment ago; open it again.")
    # each viewer has their own file: two people with different access never write or read one file at the same moment
    viewer = hashlib.sha256(json.dumps([scope.user_id, shown.get("evidence_coverage"), shown.get("off_subject_mark")],
                                       sort_keys=True, default=str).encode()).hexdigest()[:12]  # fmt: skip
    target = settings.data_dir / "query_responses" / f"{query_id}-v{latest['version']}-{viewer}-draft-not-approved.docx"
    try:
        path = technical_query_docx.render(shown, target, release=True)
    except ValueError as exc:
        raise tq_api._refuse(409, str(exc)) from exc
    with connect() as conn:
        approval.record(conn, query_id, latest, approval.RELEASED, approval.OPTIONAL, scope.user_id,
                        approval.role_of(reviewer=tq_api._reviewer(scope), admin=scope.is_admin))  # fmt: skip
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"technical-query-{query_id}-DRAFT-not-approved.docx",
    )
