from __future__ import annotations

import hashlib
import json
import logging
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .. import (
    access,
    attachment_safety,
    chat_model,
    claude_approved,
    errors,
    gmail_auth,
    gmail_import_jobs,
    gmail_inbox_look,
    gmail_worker,
    gmail_sync,
    stored_paths,
    technical_queries,
    technical_query_about,
    technical_query_agent,
    technical_query_auto,
    technical_query_check_mail,
    technical_query_claude,
    technical_query_contracts,
    technical_query_direct,
    technical_query_direction,
    technical_query_docx,
    technical_query_eml,
    technical_query_files,
    technical_query_follow_up,
    technical_query_inbox,
    technical_query_jobs,
    technical_query_position,
    technical_query_records,
    technical_query_hold,
    technical_query_remark,
    technical_query_return,
    technical_query_send,
    technical_query_unfinished,
    technical_query_word_import,
    technical_query_wording,
    tq_word_copy,
    verified_passages,
)
from .. import upload as upload_mod
from ..api_utils import _require_identity_to_write, reject_unknown_params
from ..config import settings
from ..db import connect
from ..gmail_client import GmailApiClient

log = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(technical_queries.ensure_ready)])


class _Open(BaseModel):
    """A response model that names the fields every client relies on and lets the rest through."""

    model_config = ConfigDict(extra="allow")


class OnRecordOut(BaseModel):
    """A reply known from outside the app (`technical_query_records`): who says so, and whether the app holds it."""

    state: Literal["replied", "company_text"]
    replied_on: str | None = None
    held: bool
    source: str


class InboxOut(BaseModel):
    """A query's line in the correspondence inbox (`technical_query_inbox`). Every day is a Saudi day, every time is UTC as stored."""

    received_at: str | None = None  # the first e-mail
    follow_up_at: str | None = None  # the latest e-mail after it; None: no follow-up
    latest_at: str | None = None  # the newest of the two: the list's order
    day: str | None = None  # the day it stands under (of the latest e-mail)
    status: Literal["In progress", "Draft", "Awaiting approval", "Approved", "Reply on record", "Sent", "Failed", "Closed"]
    deadline: str | None = None
    deadline_state: Literal["confirmed", "form", "uncertain", "none", "reading"]
    deadline_note: str | None = None
    days_left: int | None = None  # below 0: overdue; None: no certain date, or nothing is owed any more
    next_action: str
    compare_first: bool = False  # approved, but COMPANY's own text in the form waits for a comparison
    on_hold: bool = False  # approved, but its e-mail is held for another reason
    on_record: OnRecordOut | None = None  # a reply recorded outside the app
    test: bool = False  # made to try the app: no figure counts it


class QueryOut(_Open):
    id: str
    subject: str
    status: str
    can_review: bool | None = None
    inbox: InboxOut | None = None


class QueryList(BaseModel):
    items: list[QueryOut]
    today: str | None = None  # the Saudi day the inbox was read on
    can_review: bool | None = None  # whether the caller is a technical-query reviewer (the page shows reviewer-only parts by it)


class ImportOut(BaseModel):
    item: QueryOut
    duplicate: bool


class AttachmentOut(_Open):
    item: QueryOut
    document_id: str | None = None


class SendOut(_Open):
    item: QueryOut
    sent: bool
    provider_message_id: str | None = None
    #: "sent", "failed" (nothing left the computer) or "uncertain" (Google may have it), with the plain words and the time
    state: str | None = None
    words: str | None = None
    at: str | None = None


class MetricsOut(BaseModel):
    received: int = 0
    triage: int = 0
    drafting: int = 0
    awaiting_review: int = 0
    changes_requested: int = 0
    approved: int = 0
    send_pending: int = 0
    sent: int = 0
    awaiting_confirmation: int = 0
    resolved: int = 0
    duplicate: int = 0
    cancelled: int = 0
    failed: int = 0
    total: int = 0
    open_with_due_date: int = 0
    overdue: int = 0


class MailboxConnectedOut(BaseModel):
    mailbox_id: str
    email: str
    connection_state: str


class StopOut(BaseModel):
    stopped: bool


class InvestigationOut(BaseModel):
    running: bool
    requests: int
    sources: int
    seconds: float
    reply_version: int = 0  # the newest reply's version (0: none), so the screen reads the whole query only when a new one landed


class WebhookAckOut(BaseModel):
    accepted: bool


class RowsOut(BaseModel):
    items: list[dict[str, Any]]


class OauthStartOut(BaseModel):
    authorization_url: str


class ActivateOut(BaseModel):
    imported: int
    connection_state: str
    import_job: str | None = None


class CheckNowOut(BaseModel):
    import_job: str


class AttachmentIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    media_type: str = Field(min_length=1, max_length=200)
    size_bytes: int = Field(ge=0, le=100_000_000)
    sha256: str | None = Field(default=None, min_length=64, max_length=64)
    storage_ref: str | None = None


class ImportIn(BaseModel):
    provider: Literal["synthetic", "microsoft_graph", "gmail"]
    mailbox_id: str | None = None
    provider_message_id: str = Field(min_length=1, max_length=500)
    provider_thread_id: str | None = None
    internet_message_id: str | None = None
    from_address: str = Field(min_length=3, max_length=320)
    to_addresses: list[str] = Field(default_factory=list)
    cc_addresses: list[str] = Field(default_factory=list)
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=500_000)
    question: str | None = Field(default=None, max_length=50_000)
    contractor_name: str | None = Field(default=None, max_length=300)
    department: str | None = Field(default=None, max_length=300)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    sent_at: str | None = None
    received_at: str | None = None
    raw_message_hash: str | None = None
    attachments: list[AttachmentIn] = Field(default_factory=list, max_length=20)


class EmailHoldIn(BaseModel):
    """`why`: the point to settle before the approved reply's e-mail is prepared; null, said in so many words: it is settled."""

    model_config = ConfigDict(extra="forbid")

    why: str | None = Field(max_length=technical_query_hold.MAX_CHARS, pattern=r"\S")


class GenerateDraftIn(BaseModel):
    """Which engine writes the draft answer. Local by default. `claude` (owner approved, #1584 comment 7170031292) sends only the
    contract documents named in `document_ids` (the engineer's choice for this one query) and the query's own text; any other engine
    is refused as not approved by the owner."""

    engine: str = Field(default="local", max_length=40)
    document_ids: list[str] = Field(default_factory=list, max_length=100)
    #: the page's own press: put on the Claude app's line and answered at once. A press answered only when its reply was written held one of
    #: the few connections a browser has for the app: after six of them no page of the app opened any more (23 Dec 2026)
    in_line: bool = False
    #: what COMPANY's engineer wants changed in the reply that stands now: Claude writes it again with it (`technical_query_remark`)
    remark: str | None = Field(default=None, max_length=technical_query_remark.MAX_CHARS)


class ManualOut(_Open):
    item: QueryOut
    uploaded: int = 0


class DraftIn(BaseModel):
    answer: str = Field(min_length=1, max_length=100_000)
    assumptions: list[str] = Field(default_factory=list, max_length=100)
    unresolved: list[str] = Field(default_factory=list, max_length=100)
    #: The reply the engineer had before them; "" when there was none yet; left out: not compared.
    based_on: str | None = Field(default=None, max_length=100)


class CheckedIn(BaseModel):
    n: int = Field(ge=1, le=1000)
    sentence: str = Field(min_length=1, max_length=5000)


class RoutingRuleIn(BaseModel):
    match_type: Literal["address", "domain", "contractor_code", "discipline"]
    match_value: str = Field(min_length=3, max_length=320)
    contractor_name: str | None = Field(default=None, max_length=300)
    department: str | None = Field(default=None, max_length=300)


class QuestionIn(BaseModel):
    question: str = Field(min_length=1, max_length=technical_queries.MAX_CONFIRMED_QUESTION)


class EvidenceIn(BaseModel):
    document_id: str
    exact_quote: str = Field(min_length=1, max_length=20_000)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    locator: str | None = Field(default=None, max_length=500)


class EvidenceClassificationIn(BaseModel):
    evidence_state: Literal["verified", "missing", "conflicting", "ambiguous", "rejected"]  # a reviewer sets these; "proposed" is the system's own
    supersession_state: Literal["current", "superseded", "unknown"] = "unknown"
    conflict_group: str | None = Field(default=None, max_length=200)


class EvidenceDecisionIn(EvidenceClassificationIn):
    evidence_id: str = Field(min_length=1, max_length=200)


class EvidenceDecisionsIn(BaseModel):
    decisions: list[EvidenceDecisionIn] = Field(min_length=1, max_length=5000)


class DecisionIn(BaseModel):
    decision: Literal["request_changes", "approve", "reject", "close"]
    comment: str | None = Field(default=None, max_length=10_000)
    draft_id: str | None = None


class SendIn(BaseModel):
    draft_id: str = Field(min_length=1, max_length=200)
    mailbox_id: str = Field(min_length=1, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=200)
    #: The address the person saw and confirmed. Only the mailbox's own or the stored test address is accepted; a Cc, a Bcc or a second To is refused in words.
    to: str | list[str] | None = Field(default=None, max_length=1000)
    cc: str | list[str] | None = Field(default=None, max_length=1000)
    bcc: str | list[str] | None = Field(default=None, max_length=1000)
    attachment_id: str | None = Field(default=None, max_length=80)
    #: The person confirmed sending the same approved reply once more.
    send_again: bool = False


class AssignmentIn(BaseModel):
    assignee_user_id: str = Field(min_length=1, max_length=200)


class TriageIn(BaseModel):
    contractor_name: str | None = Field(default=None, max_length=300)
    department: str | None = Field(default=None, max_length=300)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    due_at: str | None = Field(default=None, max_length=40)


class ReconcileSendIn(BaseModel):
    outcome: Literal["sent", "not_sent"]
    provider_message_id: str | None = Field(default=None, max_length=500)
    comment: str = Field(min_length=1, max_length=1000)


class GmailLabelIn(BaseModel):
    label_id: str = Field(min_length=1, max_length=200)


def _refuse(status_code: int, message: str, code: str = errors.INVALID_PARAMETER):
    """A refusal the screen can show in words: the shared client renders a server
    reason only when it arrives as {code, message}, never as a bare string."""
    return HTTPException(status_code=status_code, detail=errors.safe_error(code, message))


def _reviewer(scope: access.AccessScope) -> bool:
    return technical_queries.is_reviewer(scope.capabilities, scope.unrestricted)


def _visible(scope: access.AccessScope) -> tuple[str | None, bool, bool]:
    return scope.user_id, scope.is_admin, scope.unrestricted


LIST_COLUMNS = (
    "id", "subject", "status", "priority", "contractor_name", "department", "assignee_user_id",
    "received_at", "due_at", "routing_source", "confirmed_question_at",
    "ref_type", "ref_number", "discipline_code", "title_short", "needs_person", "contractor_code",
    "waiting_on_person", "ref_display",
    "reply_by",  # who wrote the latest reply: "claude", "local" (a model on this computer), "old" (Claude, the earlier way, with working notes in the letter), "person"; None without a reply
    "about",  # one line of the request, only for a caller who may read every attachment of the query (technical_query_about.lines)
)  # fmt: skip


def _attachment_documents(item: dict) -> set[str]:
    return {
        document_id
        for m in item.get("messages", [])
        for a in m.get("attachments", [])
        if (document_id := a.get("document_id") or a.get("split_document_id"))  # a file of many forms counts here though it is not read
    }


def _hide_unreadable_attachment_text(item: dict, scope: access.AccessScope) -> dict:
    """Text copied out of an attachment is shown only to a person who may read that attachment's document (rule 5: a copy never widens
    access). When a person may not, the copy, the questions found in it and the wording built from it are left out, and it says so."""
    if _attachment_documents(item) <= set(scope.readable_with_attachments):
        return item
    return {
        **item,
        "attachment_context": [],
        "proposed_questions": [],
        "proposed_question": None,
        "attachment_text_hidden": True,
    }


#: Why Claude cannot write a query's reply now, in plain words, by the lane's own reason code (never the key, only whether one is set).
_CLAUDE_WHY = {
    "PROVIDER_OFF": "Claude is switched off on this computer",
    "TASK_ENGINE_LOCAL": "Claude is switched off for query replies on this computer",
    "EGRESS_OFF": "sending to Claude is switched off on this computer",
    "KEY_MISSING": "no Claude key is set on this computer",
}


#: Said beside the Claude choice when the Claude app connected to this computer writes the draft.
CLAUDE_NOT_WRITTEN = (
    "Claude was asked but did not answer, so it did not write this reply; nothing was saved and no other AI's reply was put "
    "in its place. Waiting for the Claude app. Open the Claude app on this computer and try again"
)
CLAUDE_APP_NOTE = "written by the Claude app connected to this computer (no Claude API cost)"


class _AppAway(Exception):
    """The connected Claude app dropped during a Claude-only draft request: the reply waits for it."""


def claude_draft_possible() -> bool:
    """A Claude draft can be asked for now: the Claude app is connected (MCP lane) or the Claude API lane is set for drafts."""
    from .. import claude_host

    if claude_host.ready(claude_host.TECHNICAL_QUERY)[0]:
        return True
    return settings.technical_query_draft_engine.strip().lower() == "claude"


def _draft_engines() -> dict:
    """Which engine may write a draft now (owner, 27 Nov 2026 00:02: "Claude shown unavailable + why"): the same two checks the draft
    route makes before any request (the draft-engine setting, then the lane), read only. The account's own credit is not known here:
    a press that the account refuses still shows the server's refusal."""
    from .. import claude_host, claude_session, reasoning_provider

    via_app, app_why = claude_host.ready(claude_host.TECHNICAL_QUERY)
    if claude_host.lane_on(claude_host.TECHNICAL_QUERY):
        # CLAUDE ONLY (owner, 16 Dec 2026): the Claude app writes every reply; when it is away a press waits for it (`connected` False,
        # `why` says why) and the AI on this computer is not offered (`local`); the way back is the lane's own switch
        minutes = settings.technical_query_agent_minutes if technical_query_agent.enabled() else None
        return {"claude": {"available": True, "why": None if via_app else app_why, "via": "mcp", "note": CLAUDE_APP_NOTE,
                           "look_minutes": minutes, "connected": bool(via_app), "sign_in_ends": claude_session.sign_in_ends()},
                "local": {"available": False}, "claude_only": True}  # fmt: skip
    if claude_host.lane_on(claude_host.TECHNICAL_QUERY) and settings.technical_query_draft_engine.strip().lower() != "claude":
        return {"claude": {"available": False, "why": app_why}}
    if settings.technical_query_draft_engine.strip().lower() != "claude":
        return {"claude": {"available": False, "why": _CLAUDE_WHY["TASK_ENGINE_LOCAL"]}}
    code, words = reasoning_provider.claude_unavailable_for_task(settings.technical_query_draft_engine)
    if code is None:
        return {"claude": {"available": True, "why": None}}
    return {"claude": {"available": False, "why": _CLAUDE_WHY.get(code, words)}}


def _subject_codes(item: dict) -> dict:
    """The contractor code the subject's number holds (`technical_query_subject`, the same reading the routing rules use), so an empty
    Contractor field can say what the subject holds; nothing when the subject carries no TQ/CFC number."""
    from .. import technical_query_subject

    ref = technical_query_subject.parse(item.get("subject")) or {}
    return {"contractor_code": ref.get("contractor_code") or None}


def _claude_usable(item: dict, attachment_documents, allowed_document_ids) -> list[dict]:
    """The evidence a Claude draft may carry: kept (verified), of a current revision, never a query attachment, readable by the caller.
    ONE rule for the draft route and for the list the screen offers (`_claude_documents`), so nothing is offered and then refused."""
    from .. import technical_query_auto

    out_of_bounds = technical_query_auto._held_out(item)  # held-out numbers and, in a benchmark, the query's own answer
    return [
        e
        for e in item.get("evidence", [])
        if e["document_id"] not in attachment_documents
        and e["document_id"] not in out_of_bounds
        and e["evidence_state"] == "verified"
        and e["supersession_state"] == "current"
        and e["document_id"] in allowed_document_ids
    ]


def _claude_documents(item: dict, scope: access.AccessScope) -> dict:
    """What the screen offers for a Claude draft, by the draft route's own rule: the contract documents the engineer may tick, the held
    standards that go with them anyway, and how many kept documents wait for their revision to be confirmed (counted, never offered)."""
    if not item.get("evidence"):
        return {"contracts": [], "standards": [], "waiting_revision": 0}
    with connect() as conn:
        attachments = technical_queries.query_attachment_document_ids(conn)
    allowed = scope.allowed_document_ids
    usable = frozenset(e["document_id"] for e in _claude_usable(item, attachments, allowed))
    names = {e["document_id"]: e.get("source_name") or e["document_id"] for e in item.get("evidence", [])}
    unknown = frozenset(
        e["document_id"]
        for e in item.get("evidence", [])
        if e["evidence_state"] == "verified"
        and e["supersession_state"] == "unknown"
        and e["document_id"] not in attachments
        and e["document_id"] in allowed
    ) - usable
    waiting = len(technical_query_contracts.contract_ids(unknown)) + len(
        technical_query_contracts.standard_ids(unknown)
    )
    return {
        "contracts": [
            {"document_id": d, "name": names.get(d, d)}
            for d in technical_query_contracts.contract_ids(usable)
        ],
        "standards": [
            {"document_id": d, "name": names.get(d, d)}
            for d in sorted(technical_query_contracts.standard_ids(usable))
        ],
        "waiting_revision": waiting,
    }


def _earlier_rulings_hidden(item: dict, scope: access.AccessScope) -> int:
    """How many earlier records the query's drafts rest on (`query_drafts.earlier_rulings_json`, ids only) that this viewer may not see:
    an earlier query outside their view (owner, assignee or admin: `technical_queries._visible_where`) or a document it cites that
    they may not read. 0 for an unrestricted viewer. A stored value that cannot be read counts as one (fails closed)."""
    if scope.unrestricted:
        return 0
    queries: set[str] = set()
    documents: set[str] = set()
    unreadable = 0
    for draft in item.get("drafts") or []:
        try:
            refs = json.loads(draft.get("earlier_rulings_json") or "{}") or {}
            queries |= {str(q) for q in refs.get("queries") or []}
            documents |= {str(d) for d in refs.get("documents") or []}
        except (TypeError, ValueError, AttributeError):
            unreadable += 1
    hidden = unreadable + len(documents - frozenset(scope.allowed_document_ids))
    if queries:
        where, args = technical_queries._visible_where(*_visible(scope))
        ids = sorted(queries)
        clause = (" AND " if where else " WHERE ") + f"id IN ({','.join('?' * len(ids))})"
        with connect() as conn:
            seen = {r[0] for r in conn.execute("SELECT id FROM technical_queries" + where + clause, [*args, *ids])}
        hidden += len(queries - seen)
    return hidden


#: The one line a viewer is shown in place of everything derived from a draft hidden from them (counted, never quoted).
DRAFTS_HIDDEN_MARK = "{n} reply draft(s) hidden: they rest on a source you may not see."


def _drafts_hidden(item: dict) -> dict:
    """THE one rule for a draft hidden from a viewer, for any reason (review A of #2268): the drafts go, and every field derived from
    them goes with them. `ready` (its marks hold the stored lines of the latest draft, some quoting its sentences; its approval hold,
    position offer and draft states read that draft) is worked out again as if no draft were held, and one plain count line is
    added. Nothing of a hidden draft's text, lines or dates stays in the item."""
    hidden = len(item.get("drafts") or [])
    shown = {**item, "drafts": []}
    if item.get("events"):  # an engineer's remark or open point speaks of the reply and may quote it
        shown["events"] = [e for e in item["events"] if e.get("event") not in (technical_query_remark.EVENT, technical_query_hold.HELD_EVENT)]
    try:
        ready = technical_query_auto.ready(shown)
    except Exception as exc:  # noqa: BLE001 - never fall back to the old block: it may carry the hidden draft's lines
        log.info("technical query: ready block not rebuilt for a hidden draft (%s)", type(exc).__name__)
        ready = {"marks": []}
    if hidden:
        ready = {**ready, "marks": [*(ready.get("marks") or []), DRAFTS_HIDDEN_MARK.format(n=hidden)]}
    return {**shown, "ready": ready, "source_access_revoked": True}


def _safe_item(item: dict, scope: access.AccessScope) -> dict:
    """Hide source material retained after a document grant is revoked; then mark the found sources this person can see that a draft
    is not given (`technical_query_auto.annotate_off_subject`, counted over what they see); then the points of the reply this person is
    shown that hold its approval, one per sentence with its reasons (`reply_holds`: the engineer checks it, `check_reply_sentence`, or edits the reply)."""
    shown = _off_subject(_safe_item_rows(item, scope), scope)
    drafts = shown.get("drafts") or []
    latest = drafts[-1] if drafts and isinstance(drafts[-1], dict) and drafts[-1].get("answer") else None
    from .. import technical_query_checked

    # the letter only: a mark in the engineer's notes holds nothing (`technical_query_auto.approval_reasons`)
    shown["reply_holds"] = {"draft_id": latest["id"], "points": technical_query_checked.points(latest)} if latest else None
    if latest and shown.get("evidence"):  # beside a cited standard held in two editions: whether the other one says the same
        from .. import other_edition

        cited = {str(c.get("evidence_id")) for c in technical_query_checked._list(latest.get("citations_json")) if isinstance(c, dict)}
        shown["evidence"] = [dict(e) for e in shown["evidence"]]
        other_edition.beside_sources(shown["evidence"], cited, scope.allowed_document_ids)
    if shown.get("id") and shown.get("status"):
        with connect() as conn:
            shown["inbox"] = technical_query_inbox.describe(conn, [shown], _may_open(scope)).get(shown["id"])
            # what COMPANY's engineer answered speaks of the reply and may quote it: only for a person who may read the reply
            shown["check_mails"] = [] if shown.get("source_access_revoked") else technical_query_check_mail.shown(conn, shown["id"])
        # the button beside the reply: on, or why it is off and what to do about it
        hidden = shown.get("source_access_revoked") or shown.get("attachment_text_hidden")
        shown["check_send"] = _check_send(shown, scope) if not hidden and _may_review_mail(shown, scope) else None
        # sentences of the letter that may show the contractor a way to a claim (25 Dec 2026: eight of seventeen approved replies did)
        shown["claim_ways"] = technical_query_position.claim_ways(latest) if latest and not hidden else []
    return shown


def _check_send(shown: dict, scope: access.AccessScope) -> dict:
    try:
        return technical_query_check_mail.by_hand(shown, scope.user_id, is_admin=bool(scope.is_admin))
    except Exception as exc:  # noqa: BLE001 - a stored row that cannot be read never keeps the question from being opened
        log.warning("technical query: whether the check e-mail can go was not decided (%s)", type(exc).__name__)
        return {"can": False, "why": "The app could not decide whether this reply can go by e-mail.", "go": None, "mailbox_id": None}


def _may_open(scope: access.AccessScope) -> frozenset[str] | None:
    """The files whose words this person may be told (None: all of them)."""
    return None if scope.unrestricted else frozenset(scope.readable_with_attachments)


def _off_subject(item: dict, scope: access.AccessScope) -> dict:
    """The not-given-to-the-draft marks, judged by the draft's own selection over exactly the rows this person is shown."""
    if not item.get("evidence") or not technical_query_auto.working(item)[0]:  # nothing found, or no wording: nothing to judge
        return {**item, "off_subject_mark": None}
    with connect() as conn:
        attachments = technical_queries.query_attachment_document_ids(conn)
    return technical_query_auto.annotate_off_subject(item, scope.allowed_document_ids, attachments, unrestricted=scope.unrestricted)


def _safe_item_rows(item: dict, scope: access.AccessScope) -> dict:
    """Hide source material retained after a document grant is revoked."""
    if item.get("sends") and not _may_make_email(item, scope):  # who a test copy went to: only for those who may send one
        item = {**item, "sends": [{**s, "to_addresses": [], "cc_addresses": []} for s in item["sends"]]}
    item = {
        **item,
        **_subject_codes(item),
        "draft_engines": _draft_engines(),
        "claude_documents": _claude_documents(item, scope),
        "can_review": _reviewer(scope),
        "messages": [
            {key: value for key, value in message.items() if key != "raw_storage_ref"}
            for message in item.get("messages", [])
        ],
    }
    # what was looked up first, written for THIS viewer (rule 5, review A of #2329): a line resting on a document they may not open is
    # left out and counted; the ready block's copy of those lines follows
    coverage = item.get("evidence_coverage")
    if isinstance(coverage, dict) and "cited_first" in coverage:
        from .. import technical_query_cited

        item["evidence_coverage"] = technical_query_cited.coverage_for(coverage, scope.may_read, scope.unrestricted)
        if isinstance(item.get("ready"), dict):
            item["ready"] = {**item["ready"], "cited": technical_query_auto.cited_by_contractor(item)}
    if scope.unrestricted:
        return {**technical_query_files.with_answer(item), "about": technical_query_about.line(item)}
    item = technical_query_files.with_answer(_hide_unreadable_attachment_text(item, scope))
    item = {**item, "about": None if item.get("attachment_text_hidden") else technical_query_about.line(item)}
    hidden_earlier = _earlier_rulings_hidden(item, scope)
    if hidden_earlier:  # a draft resting on an earlier query or paper this viewer may not see: hidden with its lines, counted
        item = _drafts_hidden({**item, "earlier_rulings_hidden": hidden_earlier})
    inaccessible = {
        evidence["document_id"]
        for evidence in item.get("evidence", [])
        if evidence["document_id"] not in scope.allowed_document_ids
    }
    if not inaccessible:
        return item
    return _drafts_hidden(
        {
            **item,
            "evidence": [
                evidence
                for evidence in item["evidence"]
                if evidence["document_id"] not in inaccessible
            ],
        }
    )


@router.get("/api/technical-queries", response_model=QueryList)
def list_technical_queries(
    status: str | None = None,
    contractor: str | None = None,
    department: str | None = None,
    assignee_user_id: str | None = None,
    received_from: str | None = None,
    received_to: str | None = None,
    evidence_state: str | None = None,
    ref_type: str | None = None,
    discipline: str | None = None,
    number: str | None = None,
    needs_person: bool | None = None,
    scope: access.AccessScope = Depends(access.current_scope),
):
    rows = technical_queries.list_queries(
        *_visible(scope),
        status,
        contractor=contractor,
        department=department,
        assignee_user_id=assignee_user_id,
        received_from=received_from,
        received_to=received_to,
        evidence_state=evidence_state,
        ref_type=ref_type,
        discipline=discipline,
        number=number,
        needs_person=needs_person,
    )
    # The queue shows a fixed set of columns: stored attachment text and the questions found in it are in the detail, behind the grant check.
    from ..technical_query_subject import display_number

    items = [{key: row.get(key) for key in LIST_COLUMNS if key in row} for row in rows]
    about = technical_query_about.lines(rows, _may_open(scope))
    with connect() as conn:
        inbox = technical_query_inbox.describe(conn, rows, _may_open(scope))
    for item, row in zip(items, rows, strict=True):
        item["about"] = about.get(row["id"])  # what a query is about, when its subject is only a number or a file name
        item["ref_display"] = display_number(row)  # the same number the Word letter prints
        item["reply_by"] = row.get("reply_by")
        item["inbox"] = inbox.get(row["id"])
    return {"items": items, "can_review": _reviewer(scope), "today": technical_query_inbox.today().isoformat()}


@router.get("/api/technical-queries/metrics", response_model=MetricsOut)
def technical_query_metrics(
    contractor: str | None = None,
    department: str | None = None,
    assignee_user_id: str | None = None,
    received_from: str | None = None,
    received_to: str | None = None,
    evidence_state: str | None = None,
    scope: access.AccessScope = Depends(access.current_scope),
):
    return technical_queries.metrics(
        *_visible(scope),
        contractor=contractor,
        department=department,
        assignee_user_id=assignee_user_id,
        received_from=received_from,
        received_to=received_to,
        evidence_state=evidence_state,
    )


@router.get("/api/technical-queries/providers/microsoft-graph/webhook", response_class=PlainTextResponse, responses={200: {"content": {"text/plain": {"schema": {"type": "string"}}}}})
def graph_validation(validationToken: str | None = Query(default=None)):
    if validationToken is None:
        raise HTTPException(status_code=400, detail="validation token is required")
    return PlainTextResponse(validationToken)


@router.get("/api/technical-queries/providers/gmail/oauth/start", response_model=OauthStartOut)
def gmail_oauth_start(
    sending_for: str | None = None, scope: access.AccessScope = Depends(access.current_scope)
):
    """Google's consent page. `sending_for` (a mailbox this administrator connected) also asks for the send permission of the test copy to
    that same mailbox; it is refused while TECHNICAL_QUERY_TEST_SEND_ENABLED is off. Without it the request is read only."""
    _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise HTTPException(
            status_code=403, detail="only an administrator can connect a mailbox"
        )
    try:
        gmail_auth.connection_ready()
        return {"authorization_url": gmail_auth.start(scope.user_id, sending_for)}
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc
    except RuntimeError as exc:
        raise _refuse(424, str(exc)) from exc


@router.get("/api/technical-queries/providers/gmail/mailboxes", response_model=RowsOut)
def gmail_mailboxes(scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise HTTPException(
            status_code=403, detail="only an administrator can view connected mailboxes"
        )
    with connect() as conn:
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(gmail_mailboxes)")}
        checked = "last_checked_at" if "last_checked_at" in columns else "NULL AS last_checked_at"
        checked += ",status_note" if "status_note" in columns else ",NULL AS status_note"
        rows = conn.execute(
            f"SELECT id,email,label_id,connection_state,{checked} FROM gmail_mailboxes WHERE owner_user_id=? ORDER BY email",
            (scope.user_id,),
        ).fetchall()
        items = [{**dict(row), "import_job": gmail_import_jobs.latest(conn, row["id"]), "given_up": gmail_worker.given_up(conn, row["id"]), "not_taken": gmail_inbox_look.not_taken(conn, row["id"])} for row in rows]
    return {"items": items}


@router.get("/api/technical-queries/providers/gmail/mailboxes/{mailbox_id}/labels", response_model=RowsOut)
def gmail_mailbox_labels(
    mailbox_id: str, scope: access.AccessScope = Depends(access.current_scope)
):
    _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise HTTPException(status_code=403, detail="an administrator is required")
    with connect() as conn:
        mailbox = conn.execute(
            "SELECT 1 FROM gmail_mailboxes WHERE id=? AND owner_user_id=? AND connection_state='needs_label'",
            (mailbox_id, scope.user_id),
        ).fetchone()
    if mailbox is None:
        raise HTTPException(
            status_code=404, detail="mailbox is not awaiting label selection"
        )
    try:
        return {"items": GmailApiClient(gmail_auth.access_token(mailbox_id)).labels()}
    except Exception as exc:
        raise _refuse(
            424, "Gmail could not be reached, so the labels could not be listed. Try again in a moment."
        ) from exc


@router.post("/api/technical-queries/providers/gmail/mailboxes/{mailbox_id}/activate", response_model=ActivateOut)
def activate_gmail_mailbox(
    mailbox_id: str,
    body: GmailLabelIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Save the label and set the mailbox ACTIVE first, in this one short request; the existing mail is imported by a background job (one message at a
    time, progress on the screen). A failure here says one plain sentence and changes nothing."""
    _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise HTTPException(status_code=403, detail="an administrator is required")
    with connect() as conn:
        mailbox = conn.execute(
            "SELECT 1 FROM gmail_mailboxes WHERE id=? AND owner_user_id=? AND connection_state='needs_label'",
            (mailbox_id, scope.user_id),
        ).fetchone()
    if mailbox is None:
        raise HTTPException(status_code=404, detail="mailbox is not awaiting label selection")
    try:
        labels = {label.get("id") for label in GmailApiClient(gmail_auth.access_token(mailbox_id)).labels()}
    except Exception as exc:
        raise _refuse(424, "Gmail could not be reached, so nothing was changed. Try again in a moment.") from exc
    if body.label_id not in labels:
        raise _refuse(422, "That is not one of your own Gmail labels. Choose a label you created.")
    with connect() as conn:
        changed = conn.execute(
            "UPDATE gmail_mailboxes SET label_id=?,connection_state='active',updated_at=? WHERE id=? AND connection_state='needs_label'",
            (body.label_id, technical_queries.now(), mailbox_id),
        )
    if changed.rowcount != 1:
        raise _refuse(409, "The mailbox changed while you were choosing. Reload the page and try again.")
    job_id = gmail_import_jobs.enqueue(mailbox_id, "import", body.label_id)
    gmail_sync.start()
    return {"imported": 0, "connection_state": "active", "import_job": job_id}


@router.post("/api/technical-queries/providers/gmail/mailboxes/{mailbox_id}/check-now", response_model=CheckNowOut)
def check_gmail_mailbox_now(mailbox_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """"Check now": a waiting job runs at once; if the last import ended failed it is queued again; else ONE poll is queued (the failed messages of the last import are tried once more, then the new mail). Answers at once."""
    _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise HTTPException(status_code=403, detail="an administrator is required")
    with connect() as conn:
        mailbox = conn.execute(
            "SELECT 1 FROM gmail_mailboxes WHERE id=? AND owner_user_id=? AND connection_state IN ('active','error')", (mailbox_id, scope.user_id)
        ).fetchone()
    if mailbox is None:
        raise HTTPException(status_code=404, detail="mailbox is not active")
    return {"import_job": gmail_import_jobs.check_now(mailbox_id)}


@router.post(
    "/api/technical-queries/providers/gmail/mailboxes/{mailbox_id}/import-again",
    response_model=CheckNowOut,
)
def import_gmail_label_again(
    mailbox_id: str, scope: access.AccessScope = Depends(access.current_scope)
):
    """ "Import the label again" (lead-4, 26 Nov 2026): reads every message of the label again and stores only what is missing (a message held
    is counted "already stored", never a second query; our replies join their query; an attachment not yet taken in is taken in now)."""
    _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise HTTPException(status_code=403, detail="an administrator is required")
    with connect() as conn:
        mailbox = conn.execute(
            "SELECT label_id FROM gmail_mailboxes WHERE id=? AND owner_user_id=? AND connection_state='active'",
            (mailbox_id, scope.user_id),
        ).fetchone()
    if mailbox is None or not mailbox["label_id"]:
        raise HTTPException(status_code=404, detail="mailbox is not active")
    return {
        "import_job": gmail_import_jobs.enqueue(
            mailbox_id, "import", mailbox["label_id"], run_now=True
        )
    }


@router.post("/api/technical-queries/providers/gmail/mailboxes/{mailbox_id}/given-up-seen", response_model=RowsOut)
def gmail_given_up_seen(mailbox_id: str, up_to: str | None = Query(default=None, max_length=40), scope: access.AccessScope = Depends(access.current_scope)):
    """A person has looked in the mailbox at the e-mails the app could not read in: they are not said on the page any more. The mailboxes, as now."""
    _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise HTTPException(status_code=403, detail="an administrator is required")
    with connect() as conn:
        if conn.execute("SELECT 1 FROM gmail_mailboxes WHERE id=? AND owner_user_id=?", (mailbox_id, scope.user_id)).fetchone() is None:
            raise HTTPException(status_code=404, detail="mailbox not found")
    gmail_worker.forget_failure(mailbox_id, up_to=up_to)  # one given up after the page was loaded is still said
    return gmail_mailboxes(scope)


class NotTakenIn(BaseModel):
    read_it_in: bool


@router.post("/api/technical-queries/providers/gmail/mailboxes/{mailbox_id}/not-taken/{message_id}", response_model=RowsOut)
def gmail_not_taken(mailbox_id: str, message_id: str, body: NotTakenIn, scope: access.AccessScope = Depends(access.current_scope)):
    """A person says what a mail without the label is: a question to read in now, or none. The mailboxes, as now."""
    _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise HTTPException(status_code=403, detail="an administrator is required")
    with connect() as conn:
        if conn.execute("SELECT 1 FROM gmail_mailboxes WHERE id=? AND owner_user_id=? AND connection_state='active'", (mailbox_id, scope.user_id)).fetchone() is None:
            raise HTTPException(status_code=404, detail="mailbox not found")
    if gmail_inbox_look.decide(mailbox_id, message_id, body.read_it_in) and body.read_it_in:
        gmail_import_jobs.check_now(mailbox_id)
    return gmail_mailboxes(scope)


class OauthCompleteIn(BaseModel):
    code: str | None = Field(default=None, max_length=2000)
    state: str | None = Field(default=None, max_length=500)
    error: str | None = Field(default=None, max_length=200)


class OauthCompleteOut(BaseModel):
    result: Literal["connected", "admin_must_allow"]
    mailbox_id: str | None = None


@router.post("/api/technical-queries/providers/gmail/oauth/complete", response_model=OauthCompleteOut)
def gmail_oauth_complete(body: OauthCompleteIn, scope: access.AccessScope = Depends(access.current_scope)):
    """The end of the Google connection. Google sends the person to a page of THIS APP (the registered return address is the app's own
    screen, not this server), and that page posts the code and state here as an ordinary same-site request: so the sign-in cookie
    (SameSite=Strict) is sent, the person must be the administrator who started the connection (the state names them), and the one-time
    code never sits in a server log or in the address bar after the page has cleared it."""
    _require_identity_to_write(scope)
    if body.error in gmail_auth.ADMIN_BLOCKS:  # the company's Google admin has not allowed the app: the screen says so in one line
        return {"result": "admin_must_allow"}
    if not body.code or not body.state:
        raise HTTPException(status_code=400, detail="Google did not give the permission. Nothing was changed. You can press the button again.")
    if not scope.is_admin or not scope.user_id or gmail_auth.validate_state(body.state) != scope.user_id:
        raise _refuse(403, "this connection was started by another person; start it again from your own sign-in")
    try:
        mailbox = gmail_auth.complete(body.code, body.state)
        gmail_sync.start()
    except gmail_auth.CompanyAdminMustAllow:
        return {"result": "admin_must_allow"}
    except ValueError as exc:
        raise _refuse(400, str(exc)) from exc
    except Exception as exc:
        raise _refuse(424, "Gmail connection could not be completed. Try again.") from exc
    return {"result": "connected", "mailbox_id": str((mailbox or {}).get("id") or "") or None}


@router.post("/api/technical-queries/providers/microsoft-graph/webhook", response_model=WebhookAckOut)
def graph_webhook(_payload: dict):
    # No subscription secret or signature validation has been configured.
    # A public endpoint must not claim to have accepted unverified events.
    raise HTTPException(status_code=503, detail="mailbox webhook is not configured")


@router.post("/api/technical-queries/providers/gmail/webhook", response_model=WebhookAckOut)
def gmail_webhook(_payload: dict):
    # Pub/Sub push authentication and durable queueing are prerequisites.
    raise HTTPException(status_code=503, detail="mailbox webhook is not configured")


class PrepareAllOut(BaseModel):
    unprepared: int
    minutes_each: int | None = None
    waiting_or_running: int
    queued_now: int | None = None


class ReopenOfferOut(BaseModel):
    items: list[dict[str, Any]]
    boundary: str


class ReopenOut(BaseModel):
    result: str
    query_id: str | None = None


@router.get("/api/technical-queries/reopen-offers", response_model=ReopenOfferOut)
def reopen_offers(scope: access.AccessScope = Depends(access.current_scope)):
    """Items treated as answered under an earlier rule (a contractor approval read as COMPANY's signed reply) that an engineer may reopen."""
    if not _reviewer(scope):
        raise _refuse(403, "a qualified technical-query reviewer is required")
    from .. import correspondence_reopen

    return {
        "items": correspondence_reopen.offered(None if scope.unrestricted else scope.readable_with_attachments),
        "boundary": "documents you may read",
    }


@router.post("/api/technical-queries/reopen/{item_id}", response_model=ReopenOut)
def reopen_for_review(item_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """An engineer's click: put one such item back in the work queue (never automatic; a second click does nothing)."""
    _require_identity_to_write(scope)
    if not _reviewer(scope):
        raise _refuse(403, "a qualified technical-query reviewer is required")
    from .. import correspondence_reopen

    try:
        return correspondence_reopen.reopen(item_id, scope.user_id, None if scope.unrestricted else scope.readable_with_attachments)
    except PermissionError as exc:
        raise _refuse(403, "this document is not readable by you") from exc


@router.get("/api/technical-queries/prepare-all", response_model=PrepareAllOut)
def prepare_all_plan(scope: access.AccessScope = Depends(access.current_scope)):
    """What "Prepare evidence for all unprepared queries" would do (counts only), and how far a started round has got."""
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    with connect() as conn:
        return technical_query_jobs.all_plan(conn)


@router.post("/api/technical-queries/prepare-all", response_model=PrepareAllOut)
def prepare_all_start(scope: access.AccessScope = Depends(access.current_scope)):
    """Queue every query not prepared yet; the one evidence thread prepares them one at a time in the background (prepared ones are skipped)."""
    _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    return technical_query_jobs.queue_all(
        scope.readable_with_attachments,
        scope.user_id,
        scope.is_admin,
        scope.unrestricted,
    )


class RedraftIn(BaseModel):
    cap: int | None = Field(default=None, ge=1, le=100)


class RedraftItemOut(BaseModel):
    query_id: str
    state: str
    words: str
    previous_draft_id: str | None = None
    new_draft_id: str | None = None


class RedraftRunOut(BaseModel):
    id: str
    state: str
    cap: int
    total: int
    counts: dict[str, int]
    words: str
    note: str | None = None
    created_at: str
    updated_at: str
    items: list[RedraftItemOut]


class RedraftOut(BaseModel):
    run: RedraftRunOut | None = None
    candidates: int
    max_per_run: int
    app: str | None = None


def _redraft_admin(scope: access.AccessScope, *, write: bool) -> None:
    if write:
        _require_identity_to_write(scope)
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")


@router.get("/api/technical-queries/redraft-local", response_model=RedraftOut)
def redraft_local_status(scope: access.AccessScope = Depends(access.current_scope)):
    """"Redraft replies written by the local model on the Claude app": the latest run (counts and query ids only), how many replies a
    new run would take, and whether the Claude app can write now. Reads only."""
    _redraft_admin(scope, write=False)
    from .. import technical_query_redraft

    return technical_query_redraft.status()


@router.post("/api/technical-queries/redraft-local", response_model=RedraftOut)
def redraft_local_start(body: RedraftIn | None = None, scope: access.AccessScope = Depends(access.current_scope)):
    """Start a run: one query at a time, its sources found again, its reply written by the Claude app (never the local model); the
    earlier reply is kept as an earlier version."""
    _redraft_admin(scope, write=True)
    from .. import technical_query_app_draft, technical_query_redraft

    caller = {**technical_query_app_draft.caller_of(scope), "allowed": sorted(scope.readable_with_attachments)}
    try:
        return technical_query_redraft.start(caller, (body.cap if body else None))
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc


@router.post("/api/technical-queries/redraft-local/resume", response_model=RedraftOut)
def redraft_local_resume(scope: access.AccessScope = Depends(access.current_scope)):
    _redraft_admin(scope, write=True)
    from .. import technical_query_app_draft, technical_query_redraft

    caller = {**technical_query_app_draft.caller_of(scope), "allowed": sorted(scope.readable_with_attachments)}
    try:
        return technical_query_redraft.resume(caller)
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc


@router.post("/api/technical-queries/redraft-local/cancel", response_model=RedraftOut)
def redraft_local_cancel(scope: access.AccessScope = Depends(access.current_scope)):
    _redraft_admin(scope, write=True)
    from .. import technical_query_redraft

    return technical_query_redraft.cancel()


class StatusCountsOut(BaseModel):
    mailboxes: list[dict[str, Any]]
    boundary: str


@router.get("/api/technical-queries/status-counts", response_model=StatusCountsOut)
def technical_query_status_counts(
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Technical queries by COUNTS ONLY, per mailbox id (no subject, name, address, file name or body text): the planner's view."""
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    from .. import technical_query_status

    with connect() as conn:
        return technical_query_status.counts(conn)


@router.get("/api/technical-queries/routing-rules", response_model=RowsOut)
def get_routing_rules(scope: access.AccessScope = Depends(access.current_scope)):
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    return {"items": technical_queries.list_routing_rules()}


@router.put("/api/technical-queries/routing-rules", response_model=RowsOut)
def put_routing_rule(
    body: RoutingRuleIn, scope: access.AccessScope = Depends(access.current_scope)
):
    if not scope.user_id:
        raise _refuse(403, "an administrator is required")
    try:
        items = technical_queries.set_routing_rule(
            body.match_type, body.match_value, body.contractor_name, body.department,
            scope.user_id, scope.is_admin,
        )
    except PermissionError as exc:
        raise _refuse(403, str(exc)) from exc
    except ValueError as exc:
        raise _refuse(422, str(exc)) from exc
    return {"items": items}


@router.delete("/api/technical-queries/routing-rules/{rule_id}", response_model=RowsOut)
def remove_routing_rule(
    rule_id: str, scope: access.AccessScope = Depends(access.current_scope)
):
    if not scope.user_id:
        raise _refuse(403, "an administrator is required")
    try:
        return {"items": technical_queries.delete_routing_rule(rule_id, scope.is_admin)}
    except PermissionError as exc:
        raise _refuse(403, str(exc)) from exc


class TestAddressIn(BaseModel):
    #: null or empty clears it
    address: str | None = Field(default=None, max_length=320)
    #: the administrator says an address seen in a query email is not a contractor's
    not_contractor: bool = False


class TestAddressOut(BaseModel):
    """The one extra address a test copy may go to (owner, 22 Dec 2026); null: none is set."""

    address: str | None
    set_by: str | None
    set_at: str | None
    not_contractor: bool = False
    #: why the stored address is not used now, in plain words
    problem: str | None


@router.get("/api/technical-queries/test-address", response_model=TestAddressOut)
def get_test_address(scope: access.AccessScope = Depends(access.current_scope)):
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    return technical_query_send.test_address_setting()


@router.put("/api/technical-queries/test-address", response_model=TestAddressOut)
def put_test_address(body: TestAddressIn, scope: access.AccessScope = Depends(access.current_scope)):
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    try:
        return technical_query_send.set_test_address(body.address, scope.user_id, body.not_contractor)
    except technical_query_send.SendRefused as exc:
        raise _refuse(exc.status, str(exc)) from exc


class CheckMailIn(BaseModel):
    address: str | None = Field(default=None, max_length=320)
    #: the administrator says that it is COMPANY's own engineer's address
    own_engineer: bool = False
    on: bool = False
    per_day: int = Field(default=technical_query_check_mail.PER_DAY, ge=0, le=technical_query_check_mail.MOST_A_DAY)


class CheckMailOut(BaseModel):
    """Finished replies sent by themselves to COMPANY's own engineer (`technical_query_check_mail`)."""

    address: str | None
    on: bool
    own_engineer: bool
    per_day: int
    problem: str | None  # why nothing goes out now, in plain words
    mailbox_id: str | None
    needs_permission: bool
    can_grant: bool
    sent_today: int
    last_at: str | None
    gave_up: int  # replies whose e-mail failed as often as it is tried
    left_out: int  # replies never mailed: the paper reads like a claim or another letter, or its source is the client's register


@router.get("/api/technical-queries/check-mail", response_model=CheckMailOut)
def get_check_mail(scope: access.AccessScope = Depends(access.current_scope)):
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    return technical_query_check_mail.setting(scope.user_id)


@router.put("/api/technical-queries/check-mail", response_model=CheckMailOut)
def put_check_mail(body: CheckMailIn, scope: access.AccessScope = Depends(access.current_scope)):
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    try:
        technical_query_check_mail.put(body.address, body.own_engineer, body.on, body.per_day, scope.user_id)
    except technical_query_check_mail.Refused as exc:
        raise _refuse(409, str(exc)) from exc
    return technical_query_check_mail.setting(scope.user_id)


@router.get("/api/technical-queries/reviewers", response_model=RowsOut)
def list_technical_query_reviewers(scope: access.AccessScope = Depends(access.current_scope)):
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    return {"items": technical_queries.list_reviewers()}


@router.put("/api/technical-queries/reviewers/{user_id}", response_model=RowsOut)
def grant_technical_query_reviewer(
    user_id: str, scope: access.AccessScope = Depends(access.current_scope)
):
    return _change_reviewer(user_id, True, scope)


@router.delete("/api/technical-queries/reviewers/{user_id}", response_model=RowsOut)
def revoke_technical_query_reviewer(
    user_id: str, scope: access.AccessScope = Depends(access.current_scope)
):
    return _change_reviewer(user_id, False, scope)


def _change_reviewer(user_id: str, granted: bool, scope: access.AccessScope):
    if not scope.is_admin or not scope.user_id:
        raise _refuse(403, "an administrator is required")
    actor = {"id": scope.user_id, "email": None}
    try:
        found = technical_queries.set_reviewer(user_id, granted, actor)
    except PermissionError as exc:
        raise _refuse(403, str(exc)) from exc
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc
    if not found:
        raise HTTPException(status_code=404, detail="user not found")
    return {"items": technical_queries.list_reviewers()}


@router.get("/api/technical-queries/assignees", response_model=RowsOut)
def technical_query_assignees(
    scope: access.AccessScope = Depends(access.current_scope),
):
    _require_identity_to_write(scope)
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="an administrator is required")
    with connect() as conn:
        rows = conn.execute(
            "SELECT id,display_name FROM users WHERE is_active=1 ORDER BY display_name"
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@router.get("/api/technical-queries/{query_id}", response_model=QueryOut)
def get_technical_query(
    query_id: str, scope: access.AccessScope = Depends(access.current_scope)
):
    item = technical_queries.get(query_id, *_visible(scope))
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    # attachments never read (e.g. a query prepared before the feature) are read now, in the background, with this person's access
    from .. import technical_query_pictures

    technical_query_pictures.catch_up(query_id, scope.allowed_document_ids, scope.user_id)
    return _safe_item(item, scope)


@router.get("/api/technical-queries/{query_id}/messages/{message_id}/original.eml", response_class=FileResponse, responses={200: {"content": {"message/rfc822": {"schema": {"type": "string", "format": "binary"}}}}})
def download_original_query_email(
    query_id: str,
    message_id: str,
    scope: access.AccessScope = Depends(access.current_scope),
):
    item = technical_queries.get(query_id, *_visible(scope))
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    message = next((row for row in item["messages"] if row["id"] == message_id), None)
    if message is None or not message.get("raw_storage_ref"):
        raise HTTPException(status_code=404, detail="original email not stored")
    if not scope.unrestricted and not {
        d for a in message.get("attachments", []) if (d := a.get("document_id") or a.get("split_document_id"))
    } <= set(scope.readable_with_attachments):
        # the stored message holds its attachments' bytes: a person who may not read one of them does not get the whole message
        raise _refuse(403, "the original email carries an attachment you may not read")
    path = stored_paths.stored_mail(message["raw_storage_ref"])
    if path is None:
        raise HTTPException(status_code=404, detail="original email not stored")
    if hashlib.sha256(path.read_bytes()).hexdigest() != message["raw_message_hash"]:
        raise HTTPException(
            status_code=409, detail="stored original email failed integrity check"
        )
    return FileResponse(
        path, media_type="message/rfc822", filename=f"query-message-{message_id}.eml"
    )


@router.post("/api/technical-queries/{query_id}/assignment", response_model=QueryOut)
def assign_technical_query(
    query_id: str,
    body: AssignmentIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    _require_identity_to_write(scope)
    try:
        item = technical_queries.assign_query(
            query_id,
            body.assignee_user_id,
            scope.user_id,
            scope.is_admin,
            scope.unrestricted,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return _safe_item(item, scope)


@router.post("/api/technical-queries/{query_id}/triage", response_model=QueryOut)
def triage_technical_query(
    query_id: str,
    body: TriageIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    _require_identity_to_write(scope)
    try:
        item = technical_queries.triage_query(
            query_id,
            body.contractor_name.strip() or None if body.contractor_name else None,
            body.department.strip() or None if body.department else None,
            body.priority,
            body.due_at,
            scope.user_id,
            scope.is_admin,
            scope.unrestricted,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return _safe_item(item, scope)


class DeadlineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deadline: str | None = Field(max_length=10)  # "2026-01-31"; null takes a person's date back


@router.put("/api/technical-queries/{query_id}/deadline", response_model=QueryOut)
def set_technical_query_deadline(query_id: str, body: DeadlineIn, scope: access.AccessScope = Depends(access.current_scope)):
    """A person confirms or corrects the response deadline read from the contractor's form."""
    _require_identity_to_write(scope)
    try:
        saved = technical_query_inbox.set_deadline(query_id, body.deadline, *_visible(scope))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    item = technical_queries.get(query_id, *_visible(scope)) if saved else None
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return _safe_item(item, scope)


@router.post("/api/technical-queries/import", response_model=ImportOut)
def import_technical_query(
    body: ImportIn, scope: access.AccessScope = Depends(access.current_scope)
):
    _require_identity_to_write(scope)
    if body.provider != "synthetic":
        raise HTTPException(
            status_code=422,
            detail="provider messages must arrive through a verified mailbox connection",
        )
    if not scope.unrestricted:
        raise HTTPException(
            status_code=403,
            detail="synthetic import is limited to isolated development mode",
        )
    try:
        item, duplicate = technical_queries.import_message(
            body.model_dump(), scope.user_id, scope.is_admin, scope.unrestricted
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"item": _safe_item(item, scope), "duplicate": duplicate}


@router.post("/api/technical-queries/manual", response_model=ManualOut)
async def new_query_by_hand(
    subject: str = Form(..., min_length=1, max_length=500),
    body: str = Form(..., min_length=1, max_length=500_000),
    contractor_name: str | None = Form(default=None, max_length=300),
    from_address: str = Form(default="entered by hand", min_length=3, max_length=320),
    question: str | None = Form(default=None, max_length=50_000),
    files: list[UploadFile] = File(default_factory=list),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """A query entered by hand, with its papers uploaded, so the feature works with no mailbox. A qualified reviewer or an administrator
    makes it; the files (administrator only, as for any query attachment) go through the guarded document pipeline and the attachment
    safety check, exactly like an emailed attachment."""
    _require_identity_to_write(scope)
    if not (_reviewer(scope) or scope.is_admin or scope.unrestricted):
        raise _refuse(403, "a qualified technical-query reviewer or an administrator is required to enter a query")
    if files and not (scope.unrestricted or scope.is_admin):
        raise _refuse(403, "uploading the papers of a query requires administrator access")
    attachments = []
    for upload in files:
        digest, size = hashlib.sha256(), 0
        while block := upload.file.read(1024 * 1024):
            size += len(block)
            if size > 100_000_000:
                raise HTTPException(status_code=413, detail="attachment is too large")
            digest.update(block)
        upload.file.seek(0)
        attachments.append(
            {
                "filename": upload.filename or "",
                "media_type": upload.content_type or "application/octet-stream",
                "size_bytes": size,
                "sha256": digest.hexdigest(),
            }
        )
    envelope = {
        "provider": "manual",
        "mailbox_id": None,
        "provider_message_id": f"manual-{uuid.uuid4()}",
        "from_address": from_address,
        "to_addresses": [],
        "cc_addresses": [],
        "subject": subject,
        "body": body,
        "question": question,
        "contractor_name": contractor_name,
        "attachments": attachments,
    }
    try:
        item, _dup = technical_queries.import_message(envelope, scope.user_id, scope.is_admin, scope.unrestricted)
    except (PermissionError, ValueError) as exc:
        raise HTTPException(status_code=403 if isinstance(exc, PermissionError) else 422, detail=str(exc)) from exc
    rows = [a for m in item.get("messages", []) for a in m.get("attachments", [])]
    uploaded = 0
    for upload, row in zip(files, rows, strict=False):
        _ingest_query_attachment(item["id"], row, upload, scope)
        uploaded += 1

    # a query typed in by hand opens READY too: its evidence and local draft are prepared in the background, as for an imported mail
    # (the job waits for its papers to be read); a fault here never stops the query from being saved
    gmail_worker.auto_prepare(item["id"], scope.user_id)
    refreshed = technical_queries.get(item["id"], *_visible(scope)) or item
    return {"item": _safe_item(refreshed, scope), "uploaded": uploaded}


@router.post("/api/technical-queries/{query_id}/drafts", response_model=QueryOut)
def create_query_draft(
    query_id: str,
    body: DraftIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    _require_identity_to_write(scope)
    held = technical_queries.get(query_id, *_visible(scope)) if body.based_on == "" else None
    # the reply that stands is hidden from this person: they were told so, and cannot be asked to read it first
    hidden = bool(held and held["drafts"] and not _safe_item(held, scope)["drafts"])
    try:
        item = technical_queries.add_draft(
            query_id,
            body.answer,
            body.assumptions,
            body.unresolved,
            scope.user_id,
            *_visible(scope),
            based_on=None if hidden else body.based_on,
        )
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return _safe_item(item, scope)


@router.post("/api/technical-queries/{query_id}/drafts/{draft_id}/checked", response_model=QueryOut)
def check_reply_sentence(
    query_id: str,
    draft_id: str,
    body: CheckedIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """A reviewer read one held sentence beside its source and says it is right (`technical_query_checked`). Nothing is approved or sent."""
    _require_identity_to_write(scope)
    from .. import technical_query_checked

    current = technical_queries.get(query_id, *_visible(scope))
    if current is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    if not _safe_item(current, scope).get("reply_holds"):  # a reply hidden from this person is never checked by them
        raise _refuse(409, "there is no reply you can check here")
    try:
        item = technical_query_checked.check(query_id, draft_id, body.n, body.sentence, scope.user_id, _visible(scope), reviewer=_reviewer(scope))
    except PermissionError as exc:
        raise _refuse(403, str(exc)) from exc
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return _safe_item(item, scope)


@router.post("/api/technical-queries/{query_id}/confirm-question", response_model=QueryOut)
def confirm_query_question(
    query_id: str,
    body: QuestionIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """An engineer confirms the wording the draft will answer. The email stays as
    received; this is the clean question the answer checks are run on."""
    _require_identity_to_write(scope)
    try:
        item = technical_queries.confirm_question(
            query_id, body.question, *_visible(scope), scope.user_id, reviewer=_reviewer(scope)
        )
    except PermissionError as exc:
        raise _refuse(403, str(exc)) from exc
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    if (item.get("evidence_question") or "") != (item.get("confirmed_question") or ""):  # confirmed another wording: refresh from it
        technical_query_auto.refresh(query_id, scope.readable_with_attachments, scope.user_id, scope.is_admin, scope.unrestricted)
        item = technical_queries.get(query_id, *_visible(scope)) or item
    return _safe_item(item, scope)


@router.post("/api/technical-queries/{query_id}/question", response_model=QueryOut)
def edit_query_question(
    query_id: str,
    body: QuestionIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """An engineer saves their own wording of the question WITHOUT confirming it; the evidence and the local draft refresh from it at once
    (owner, 26 Nov 2026 21:36: the proposed question stays editable, and evidence and draft follow it). Confirming stays a separate step."""
    _require_identity_to_write(scope)
    try:
        item = technical_query_auto.edit(query_id, body.question, scope.readable_with_attachments, scope.user_id, scope.is_admin,
                                         scope.unrestricted, scope.user_id)  # fmt: skip
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return _safe_item(item, scope)


def _no_usable_evidence(current: dict, attachment_documents, scope) -> str:
    """Why no draft can be made yet, and what the engineer does about it (F's live check, 26 Nov 2026: the page never said that a kept
    passage counts as current only once its source document is confirmed)."""
    kept = [e for e in current.get("evidence", []) if e["evidence_state"] == "verified" and e["document_id"] not in attachment_documents
            and e["document_id"] in scope.allowed_document_ids]  # fmt: skip
    head = "a reply needs a kept source from a current document"
    if not kept:
        return f"{head}. Keep at least one source first"
    ids = sorted(
        {e["document_id"] for e in kept if e["supersession_state"] != "superseded"}
    )
    with connect() as conn:
        named = {r["id"]: r["filename"] for r in conn.execute(
            f"SELECT id, filename FROM documents WHERE id IN ({','.join('?' for _ in ids)})", tuple(ids)).fetchall()} if ids else {}  # fmt: skip
    names = [named.get(d) or d for d in ids]
    if not names:
        return f"{head}. Every kept source is from a replaced revision"
    return f"{head}. Confirm the document under Documents, Details, then Save details: {', '.join(names)}"


def _source_check_app(via_app: bool, result: dict, lane):
    """The connected Claude app as the source check's second judge (`technical_query_source_fit.marks`), or None: only for a reply the
    app itself wrote, only while it is connected, and each request carries only the documents of the sources it checks, inside the
    reply's own lane (`lane()`), so the send gate and consent are the reply's. Never the Claude API (`HostProvider` cannot call it)."""
    from .. import chat_model, claude_host

    if not via_app or not claude_host.ready(claude_host.TECHNICAL_QUERY)[0]:
        return None
    passages = result.get("passages") or []

    def ask(system: str, prompt: str, tags: list[int]) -> str:
        documents = {passages[n - 1].get("document_id") for n in tags if 0 < n <= len(passages)} - {None}
        host = claude_host.HostProvider(claude_host.TECHNICAL_QUERY, step="technical_query_source_check")
        with lane(), claude_approved.carrying(documents):
            return chat_model.generate(system, prompt, temperature=0.0, engine=host, timeout=300).get("response") or ""

    return ask


@router.post("/api/technical-queries/{query_id}/generate-draft", response_model=QueryOut)
def generate_query_draft(
    query_id: str,
    scope: access.AccessScope = Depends(access.current_scope),
    body: GenerateDraftIn | None = None,
):
    """Generate a grounded draft through the existing citation-checked answer lane. The engine is the local model unless the request asks
    for Claude. Through the connected Claude app with nothing ticked: the automatic selection (`technical_query_auto.app_passages`: the
    best sources found for the current wording, any library document the caller may read; owner, #1584, 1 Dec 2026 21:43 PKT), sent to
    the app only. Otherwise: only the contract documents the engineer chose and the held standards of the query's kept, current evidence the
    caller may read (owner, 26 Nov 2026 23:00 PKT; a consent record of this lane, stored first) and the query's own text are sent, through
    the ordinary Claude path under the spend caps, and only when the server's draft-engine setting says claude. Never a submittal, the
    register or any other document. Any other vendor is refused. Chat's per-request consent is chat's lane only and is never used here."""
    _require_identity_to_write(scope)
    reopened: list[tuple[str, str]] = []
    try:
        return _generated(query_id, scope, body, reopened)
    except BaseException:  # whatever stopped it: the earlier reply waits for approval again, as it did before the press
        from ..technical_query_redraft import _put_back

        for status, draft_id in reopened:
            _put_back(query_id, status, draft_id)
        raise


def _generated(query_id: str, scope: access.AccessScope, body: GenerateDraftIn | None, reopened: list[tuple[str, str]]) -> dict:
    """The press itself. `reopened` takes the status and reply of a query it set back to drafting."""
    engine = (body.engine if body else "local").strip().lower()
    if engine not in {"local", "claude"}:
        raise _refuse(409, f"The engine {engine!r} is not approved by the owner: only the local model and Claude can write a draft.")
    from .. import claude_host, technical_query_app_draft

    # CLAUDE ONLY (owner, 16 Dec 2026: "Claude-only reasoning is now an explicit owner requirement across the entire application"):
    # while the Claude app lane is switched on, a reply is written by the Claude app only; the AI on this computer writes one only with
    # that lane switched off (TECHNICAL_QUERY_MCP_ENABLED=false, the way back)
    if engine == "local" and claude_host.lane_on(claude_host.TECHNICAL_QUERY):
        raise _refuse(409, technical_query_app_draft.CLAUDE_ONLY_WORDS)
    claude_only = engine == "claude" and claude_host.lane_on(claude_host.TECHNICAL_QUERY)
    if body and (body.remark or "").strip():  # kept first: a press that waits on the line is written with it too
        spoken_of = technical_queries.get(query_id, *_visible(scope))
        if spoken_of is None:
            raise HTTPException(status_code=404, detail="technical query not found")
        if not (claude_only and technical_query_direct.enabled() and not body.document_ids and technical_query_remark.may(spoken_of)) or not _safe_item(spoken_of, scope).get("drafts") or technical_query_direction.is_interface(_who_asks(spoken_of)[0]):
            raise _refuse(409, "a remark is for a reply Claude wrote that is not approved yet; change any other reply yourself")
        with connect() as conn:
            technical_query_remark.keep(conn, spoken_of, body.remark or "", scope.user_id)

    def wait_for_app():
        """The app is away or answering a review step: a person's press waits on the app's line (written when the app can take it);
        the line's own request is refused so the line waits. Never the paid API under Claude only (#2294 review A)."""
        if technical_query_app_draft.on_line():
            raise _refuse(503, technical_query_app_draft.APP_NOT_READY, errors.MODEL_UNAVAILABLE)
        if technical_queries.get(query_id, *_visible(scope)) is None:
            raise HTTPException(status_code=404, detail="technical query not found")
        technical_query_app_draft.enqueue(query_id, technical_query_app_draft.caller_of(scope))
        return _safe_item(technical_queries.get(query_id, *_visible(scope)), scope)

    asked = technical_queries.get(query_id, *_visible(scope))
    if asked is not None and (held := technical_query_auto.keeps_its_reply(asked)):  # said before the line and the writing, never minutes later
        raise _refuse(409, held)
    in_line = bool(body and body.in_line and not body.document_ids) and not technical_query_app_draft.on_line()
    if claude_only and (in_line or claude_host.state(claude_host.TECHNICAL_QUERY) != "ready"):
        return wait_for_app()
    if engine == "claude" and not claude_only and not claude_draft_possible():
        raise _refuse(409, technical_queries.CLAUDE_DRAFT_OFF_WORDS)

    via_app = engine == "claude" and claude_host.ready(claude_host.TECHNICAL_QUERY)[0]
    if claude_only and (not via_app or claude_host.busy_with_review()):  # it dropped or got busy since the check above: still the app
        return wait_for_app()
    current = technical_queries.get(query_id, *_visible(scope))
    if current is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    began = current  # the e-mails this reply knows
    # the wording is settled from the form's own pages first: never a reply to a cut, doubled or older wording (23 Dec 2026)
    if via_app and technical_query_agent.enabled() and technical_query_wording.renew(query_id):
        current = technical_queries.get(query_id, *_visible(scope)) or current
    was = current["status"]
    if technical_query_auto.reopen(current):  # a new draft replaces a model-written one that is awaiting review
        reopened.append((was, current["drafts"][-1]["id"]))
    with connect() as conn:
        attachment_documents = technical_queries.query_attachment_document_ids(conn)
    # the wording the system works from: confirmed, else the engineer's own, else the proposal (confirming is never needed first)
    question, _source = technical_query_auto.working(current)
    if not question:
        raise _refuse(409, technical_query_auto.NO_QUESTION)
    picked = frozenset(body.document_ids if body else ())
    # the connected Claude app with nothing ticked: the best sources found for this question, chosen by the app's own rules (owner and
    # planner, 1 Dec 2026, goal-first direction: no mandatory manual source selection); ticks, when given, still narrow it
    automatic = via_app and not picked
    from .. import (
        technical_query_clause_exists,
        technical_query_design_duty,
        technical_query_revisions,
        technical_query_rulings,
    )

    if automatic:  # an earlier COMPANY reply returned as another query's attachment is an earlier reply, never left out (owner, 16 Dec)
        with connect() as conn:
            attachment_documents = attachment_documents - technical_query_rulings.earlier_reply_attachments(conn, query_id)
    # earlier rulings (technical_query_rulings): the library replies to the queries the request names are kept as proposed sources
    # now, and the earlier query records are found for the marks and the app; the app's own selection also searches by subject now
    # (owner, 16 Dec 2026: earlier rulings of the same project were reported "not found")
    readable = scope.allowed_document_ids
    if automatic:  # a newer revision of the same contract part is held: the older one is never read for a new reply (audit, 23 Dec 2026)
        with connect() as conn:
            readable = readable - technical_query_revisions.older_copies(conn, readable, question)
    rulings = technical_query_rulings.prepare(current, readable, unrestricted=False, search=automatic,
                                              visible=technical_queries.rulings_visible(*_visible(scope)),
                                              attachment_documents=attachment_documents)  # fmt: skip
    if rulings.passages:
        current = technical_queries.get(query_id, *_visible(scope)) or current
    if automatic and technical_query_direct.enabled():
        direction, unread = _who_asks(current)
        if not technical_query_direction.is_interface(direction):  # a letter to another project's contractor keeps its own form below
            return _direct_draft(query_id, current, question, readable, attachment_documents, scope, direction, unread)
    investigated = None
    # where the contract puts design responsibility (technical_query_design_duty) and whether each clause the contractor cites is in
    # the held contract (technical_query_clause_exists): found by code for the app's reply; code never writes either into the reply
    design_kept: list[str] = []
    clause_results: list[dict] = []
    if via_app:
        clause_results = technical_query_clause_exists.safe_check(current, readable)
    if automatic:
        usable_evidence = technical_query_auto.app_passages(current, readable, attachment_documents)
        if technical_query_agent.enabled():  # the app investigates first: searches, whole clauses, documents by number, challenge
            with technical_query_jobs.drafting_now(query_id):  # the query is being worked on, never "waiting for a person"
                investigated = technical_query_agent.investigate_for_draft(
                    query_id, current, question, usable_evidence, allowed=readable,
                    attachment_documents=attachment_documents, user_id=scope.user_id, rulings=rulings)
            if investigated.first_failed:  # the app did not answer the very first question: said now, no reply written
                raise _refuse(503, claude_host.DID_NOT_ANSWER, errors.MODEL_UNAVAILABLE)
            asked_job, current = current.get("evidence_job"), technical_queries.get(query_id, *_visible(scope)) or current
            if technical_query_unfinished.finished_meanwhile(asked_job, current.get("evidence_job"), technical_query_jobs.DRAFTING_LABEL):
                # the search finished during the look-through: the reply is written from the finished search's sources
                usable_evidence = technical_query_auto.app_passages(current, readable, attachment_documents)
            usable_evidence = technical_query_agent.draft_evidence(current, investigated, usable_evidence)
        # added after the app's own selection and look-through, never in place of a source they chose
        design_kept = technical_query_design_duty.prepare(current, readable)
        if design_kept:
            current = technical_queries.get(query_id, *_visible(scope)) or current
            usable_evidence = technical_query_design_duty.with_rows(usable_evidence, current, design_kept)
    elif engine == "claude":  # the Claude lane: only kept, current passages: the contracts the engineer chooses and the held standards
        usable_evidence = _claude_usable(current, attachment_documents, scope.allowed_document_ids)
    else:  # the local model: the kept passages, else the best the system found for this wording (each draft says which)
        usable_evidence = technical_query_auto.draft_passages(current, scope.allowed_document_ids, attachment_documents)
    if not usable_evidence:
        raise _refuse(409, _no_usable_evidence(current, attachment_documents, scope) if engine == "claude" and not automatic
                      else technical_query_auto.none_usable_note(current))  # fmt: skip
    # the evidence search queued, running or failed when the sources were read: the reply is still written, and says so at its top
    # (owner, 2 Dec 2026); judged on the same read of the query the sources came from
    with connect() as conn:
        by_hand = technical_query_unfinished.added_by_hand(conn, query_id)
    search_unfinished = technical_query_unfinished.search_note(current.get("evidence_job"), technical_query_jobs.DRAFTING_LABEL,
                                                               used=[e.get("id") for e in usable_evidence], by_hand=by_hand)  # fmt: skip
    scope_ids = frozenset(item["document_id"] for item in usable_evidence)
    chosen: frozenset[str] = frozenset()
    unread_standards = 0
    if engine == "claude":
        if automatic:  # every document of the automatic selection (owner, #1584, 1 Dec 2026 21:43 PKT: every project document)
            picked = scope_ids
        if not picked <= scope_ids:
            raise _refuse(409, "a chosen document is not verified, current evidence of this query that you may read")
        # the engineer's contracts, and the HELD STANDARDS of this query's kept, current evidence that the caller may read (owner,
        # 26 Nov 2026 23:00 PKT: "Claude may read standards passages to write a query reply, same as it does for reviews"; rule 1)
        standards = technical_query_contracts.standard_ids(scope_ids)
        not_allowed = frozenset() if automatic else picked - frozenset(technical_query_contracts.contract_ids(picked)) - standards
        if not_allowed:  # a TICKED document: a contract or a held standard (the screen offers no other kind)
            raise _refuse(409, f"not a contract or a held standard: not sent ({', '.join(sorted(not_allowed))})")
        chosen = picked | standards
        if not chosen:
            raise _refuse(409, "choose the contract documents Claude may read for this query before asking for a Claude draft")
        unreadable = {e["document_id"] for e in current.get("evidence", []) if e["evidence_state"] == "verified"
                      and e["document_id"] not in scope.allowed_document_ids}  # fmt: skip
        unread_standards = len(technical_query_contracts.standard_ids(frozenset(unreadable)))  # counted, never named
    material, own, cited_earlier = "", frozenset(), frozenset()
    if via_app:  # the query's own e-mail and attachments, as context, to the connected Claude app only (owner, 1 Dec 2026)
        from .. import technical_query_material

        with connect() as conn:
            material, own = technical_query_material.material(conn, query_id, scope.allowed_document_ids, answered=technical_query_records.replied(current))
            earlier = technical_query_rulings.app_context(conn, rulings)  # the earlier query records: context, never a source
        material = "\n\n".join(t for t in (material, earlier, technical_query_clause_exists.prompt_text(clause_results)) if t)
        # an approved earlier reply given as context carries the documents it cites: declared and recorded with the rest (rule 1), as
        # cited library documents, never as this query's own attachments (review A of #2268)
        cited_earlier = frozenset(d for r in rulings.records if r["text"] for d in r.get("cites") or [])
        if investigated and (route := investigated.route_text(usable_evidence)):
            material = "\n\n".join(t for t in (material, route) if t)
            cited_earlier |= investigated.route_documents - own
        if investigated and (left := investigated.open_text()):
            material = "\n\n".join(t for t in (material, left) if t)
        if investigated and (seen := investigated.pictures_text()):  # what it saw on the pictures it looked at: context, with their documents
            material = "\n\n".join(t for t in (material, seen) if t)
            cited_earlier |= frozenset(p["document_id"] for p in investigated.pictures_seen) - own
        from .. import (
            technical_query_pictures,  # pictures not read yet are read in the background for the next reply
        )

        technical_query_pictures.enqueue(query_id, scope.allowed_document_ids, scope.user_id)
    if engine == "claude":
        with connect() as conn:  # the files sent are recorded BEFORE anything can be sent: ids only
            technical_query_claude.record(conn, query_id, chosen | own | cited_earlier, scope.user_id)
    from ..answer import app_passages_at_least, query_material, query_reply

    def lane():  # the query's own attachments AND an automatic selection go to the connected app only (claude_app_lane)
        return claude_approved.technical_query_lane(chosen | own | cited_earlier, own_attachments=own | (chosen if automatic else frozenset()))

    # WHO ASKS WHOM, before the reply is written (`technical_query_direction`): by code from the query's type, else read by the connected
    # Claude app (its own step, inside the reply's lane and send gate, given ONLY the query's own subject and question: no document,
    # no attachment, no earlier reply), else the contractor frame with the failure said beside the draft

    def ask_direction(system: str, prompt: str) -> str:
        host = claude_host.HostProvider(claude_host.TECHNICAL_QUERY, step=technical_query_direction.STEP)
        with lane(), claude_approved.carrying(()):  # declared: no document content (the query's own words only)
            return chat_model.generate(system, prompt, temperature=0.0, engine=host, timeout=300,
                                       json_schema=technical_query_direction.SCHEMA).get("response") or ""

    direction, direction_failed = technical_query_direction.decide(
        current, ask=ask_direction if via_app and technical_query_direction.ai_enabled() else None)

    def write() -> dict:
        try:
            # the query-reply prompt (no "Yes." / "No." opening); while it is written the query is not "waiting for a person"
            with (
                # the query's own attachments AND an automatic selection go to the connected app only: consented to inside its request
                # alone (claude_app_lane), never to the Claude API should the app drop after this point
                lane(),
                query_reply(direction),
                app_passages_at_least(len(usable_evidence) if investigated else 0),
                query_material(material, own | cited_earlier),
            ):
                return verified_passages.answer(
                    question,
                    evidence=usable_evidence,
                    tier="generated",
                    allowed_document_ids=chosen if engine == "claude" else scope_ids,
                    model="local" if engine == "local" else chat_model.TQ_DRAFT,
                )
        except (
            Exception
        ) as exc:  # model availability is an operational failure, not a 500 leak; it names the engine that was asked
            if claude_only and claude_host.state(claude_host.TECHNICAL_QUERY) != "ready":
                raise _AppAway from exc  # the app dropped during the request: the reply waits for it (below), never another engine
            raise _refuse(
                503,
                CLAUDE_NOT_WRITTEN if engine == "claude" else "the configured local drafting model is unavailable",
                errors.MODEL_UNAVAILABLE,
            ) from exc

    # ONE correction retry when the reply has a fault it is never shown with (a false quote, the first person, a source it was not
    # given, a bare "Yes."/"No."), as the system draft has had since 27 Nov 2026; the same sources, never a second look-through; the
    # second reply faces the same checks. A reply whose only fault is a false quote is then KEPT, each such point labelled in plain
    # words and counted, and it is never approved while one stands (owner, 6 Dec 2026, goals first; scorer, 8 Dec 2026: a whole draft
    # was refused with 409 for it). When both attempts fail: the latest attempt whose ONLY fault is a false quote is kept, labelled
    # (also when the other attempt failed for the first person, a source it was not given or a bare answer); only when neither
    # attempt is of that kind is the draft stopped with the last fault
    # ONE "being written" span over both attempts, so the background draft never races into the gap between them (review A of #2181)
    decided_first = settings.technical_query_decide_first_enabled and via_app and not technical_query_direction.is_interface(direction)
    labelled = None
    app_dropped = False
    with technical_query_jobs.drafting_now(query_id):
        for attempt in range(1 + technical_query_auto.FALSE_QUOTE_RETRIES):
            try:
                result = write()
            except _AppAway:
                result = {"answer_type": "model_unavailable"}
            if via_app and result.get("answer_type") == "model_unavailable":  # the app did not answer: never blamed on the evidence
                if claude_only and claude_host.state(claude_host.TECHNICAL_QUERY) != "ready":
                    app_dropped = True
                    break  # it dropped: the reply waits for the app (after this span), never another engine
                from ..technical_query_reply_format import WORDS as UNREADABLE

                said = UNREADABLE if result.get("reason") == UNREADABLE else claude_host.DID_NOT_ANSWER  # a format failure says so
                raise _refuse(503, said, errors.MODEL_UNAVAILABLE)
            # Claude was asked and something else wrote it (the lane closed after the choice): never kept as if Claude had answered, never
            # silently replaced by the local model's reply (planner, 1 Dec 2026); nothing is saved and the page says so
            if engine == "claude" and result.get("answer") and not str(result.get("model") or "").lower().startswith("claude"):
                raise _refuse(503, CLAUDE_NOT_WRITTEN, errors.MODEL_UNAVAILABLE)
            if result.get("answer_type") != "generated" or not result.get("answer"):
                reason = (result.get("reason") or "").strip()
                raise _refuse(
                    409,
                    "the evidence was insufficient for a grounded draft"
                    + (f": {reason}" if reason else ""),
                )
            raw = result
            result, citations, advice, fault = technical_query_auto.checked_reply(raw, usable_evidence, question)
            if citations is None:
                raise _refuse(
                    409,
                    "the generated answer cited passages outside the query's verified evidence",
                )
            if not fault:
                break
            if fault in technical_query_auto.LABELLED_FAULTS:  # kept, labelled, should the retry not do better
                labelled = technical_query_auto.kept_attempt(technical_query_auto.labelled_reply(raw, usable_evidence, question), labelled)
                log.info("technical query draft: attempt %d has a fault that is labelled (%s)", attempt + 1, fault)
                if decided_first and labelled is not None:  # its faulty sentence is labelled and holds approval: writing it again would decide it again (5 to 6 minutes, and
                    result, citations, advice, fault = labelled  # a decision that was right can turn, 23 Dec 2026)
                    break
            if attempt == technical_query_auto.FALSE_QUOTE_RETRIES:
                if labelled is None:  # nothing could be kept (an empty reply): the reason is said
                    raise _refuse(409, fault)
                result, citations, advice, fault = labelled
    if app_dropped:
        return wait_for_app()
    unresolved = [result.get("reason")] if result.get("reason") else []
    unresolved += [direction_failed] if direction_failed else []
    unresolved += investigated.marks() if investigated else []
    unresolved += technical_query_auto.reply_marks(result, advice, scope.allowed_document_ids)
    # the check that each source says its sentence never rests on the local AI alone: a reply the connected Claude app wrote may be
    # checked by the same app, through the same gate and the same consent as the reply (USD 0, never the Claude API); else labelled.
    # A sentence it finds unsupported, a COMPANY position with no source and an abbreviation meaning no source holds are LABELLED in the
    # reply (never kept in the letter as fact) and hold approval (technical_query_unsupported; live read of 22 Dec 2026)
    result, kept_out = technical_query_auto.unsupported_labelled(result, current, question, app=_source_check_app(via_app, result, lane))
    unresolved += kept_out
    result = {**result, "answer": technical_query_clause_exists.proven_absent(result["answer"], clause_results)}
    unresolved += technical_query_auto.marks(current, {c["evidence_id"] for c in citations})
    # as the system draft says them: a numbered request the reply leaves unanswered, and another held query the request names
    gap = technical_query_auto.unanswered_mark(result["answer"], question)
    if gap:
        unresolved.append(gap)
    from ..technical_query_refs import mark as refs_mark

    named = refs_mark(current.get("cross_refs") or [])
    if named:
        unresolved.append(named)
    unresolved += technical_query_rulings.marks(rulings, given=sum(1 for e in usable_evidence if technical_query_rulings.is_ruling_row(e)),
                                                records_given=via_app)  # fmt: skip
    unresolved += [r["line"] for r in clause_results]  # each cited clause as code found it (or did not), for the evidence panel
    design_mark = technical_query_design_duty.mark([e for e in design_kept if any(u.get("id") == e for u in usable_evidence)])
    if design_mark:
        unresolved.append(design_mark)
    if unread_standards:
        unresolved.append(f"{unread_standards} held standard(s) you may not read were not sent.")
    unresolved = technical_query_unfinished.first(unresolved, search_unfinished, technical_query_unfinished.look_note(investigated))
    try:
        # the query may have moved while the reply was written (a minute or an hour): a MODEL's draft written meanwhile, with no
        # engineer's decision, is replaced by this newer one; an engineer's own reply or a decided query is never touched
        technical_query_auto.reopen_for_new_draft(query_id, *_visible(scope))
        with connect() as conn:
            unresolved = technical_query_follow_up.with_note(conn, began, unresolved)
        item = technical_queries.add_draft(
            query_id,
            result["answer"],
            [],
            unresolved,
            scope.user_id,
            *_visible(scope),
            citations=citations,
            model=result.get("model"),
            question=question,
            earlier_rulings=technical_query_rulings.refs_of(rulings),
            direction=direction,
        )
    except ValueError as exc:
        raise _refuse(409, f"{exc}. The reply that was written is not saved; it was written after the query moved on, so ask for it again if it is still needed.") from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    if technical_query_app_draft.written(query_id):  # a reply waiting on the app's line is no longer waited for: this one stands
        item = technical_queries.get(query_id, *_visible(scope)) or item
    return _safe_item(item, scope)


def _who_asks(current: dict) -> tuple[dict, str | None]:
    """Who asks whom (`technical_query_direction`): from the query's type or number, else read by the connected Claude app from the query's own
    subject and question alone (no document goes with it), else the contractor's, with a line that says so."""
    from .. import claude_host

    def ask(system: str, prompt: str) -> str:
        host = claude_host.HostProvider(claude_host.TECHNICAL_QUERY, step=technical_query_direction.STEP)
        with claude_approved.technical_query_lane(()), claude_approved.carrying(()):
            return chat_model.generate(system, prompt, temperature=0.0, engine=host, timeout=300,
                                       json_schema=technical_query_direction.SCHEMA).get("response") or ""  # fmt: skip

    return technical_query_direction.decide(current, ask=ask if technical_query_direction.ai_enabled() else None)


def _direct_draft(query_id: str, current: dict, question: str, readable, attachment_documents, scope: access.AccessScope, direction: dict, unread: str | None) -> dict:
    """The reply written by one Claude session that opens the papers itself (`technical_query_direct`), checked and stored as every reply."""
    from .. import technical_query_app_draft, technical_query_refs

    def again() -> dict | None:
        return technical_queries.get(query_id, *_visible(scope))

    try:
        with technical_query_jobs.drafting_now(query_id):  # the query is being worked on, never "waiting for a person"
            made = technical_query_direct.drafted(query_id, current, question, allowed=readable, attachment_documents=attachment_documents,
                                                  user_id=scope.user_id, evidence_of=again)  # fmt: skip
    except technical_query_direct.Busy as exc:
        raise _refuse(409, str(exc)) from exc
    except technical_query_direct.NotWritten as exc:
        raise _refuse(503, technical_query_direct.NOT_WRITTEN.format(why=exc), errors.MODEL_UNAVAILABLE) from exc
    result, citations = made["result"], made["citations"]
    unresolved = [*made["unresolved"], *([unread] if unread else []), *technical_query_auto.marks(current, {c["evidence_id"] for c in citations})]
    if gap := technical_query_auto.unanswered_mark(result["answer"], question):
        unresolved.append(gap)
    if named := technical_query_refs.mark(current.get("cross_refs") or []):
        unresolved.append(named)
    try:
        technical_query_auto.reopen_for_new_draft(query_id, *_visible(scope))  # a model's draft is replaced, an engineer's own never
        with connect() as conn:
            unresolved = technical_query_follow_up.with_note(conn, current, unresolved)
        item = technical_queries.add_draft(query_id, result["answer"], [], unresolved, scope.user_id, *_visible(scope), citations=citations,
                                           model=result["model"], question=question, earlier_rulings=made["earlier"], direction=direction)  # fmt: skip
    except ValueError as exc:
        raise _refuse(409, f"{exc}. The reply that was written is not saved; it was written after the query moved on, so ask for it again if it is still needed.") from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    if technical_query_app_draft.written(query_id):  # a reply waiting on the app's line is no longer waited for: this one stands
        item = again() or item
    return _safe_item(item, scope)


@router.post("/api/technical-queries/{query_id}/stop-investigation", response_model=StopOut)
def stop_query_investigation(query_id: str, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """Stop the Claude app's investigation of this query now: the waiting request ends and the reply is written from what was found."""
    _require_identity_to_write(scope)
    if technical_queries.get(query_id, *_visible(scope)) is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return {"stopped": technical_query_agent.stop(query_id)}


@router.get("/api/technical-queries/{query_id}/investigation", response_model=InvestigationOut)
def query_investigation(query_id: str, scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """Whether the Claude app is looking through the documents for this query now, and how far it got (counts only). Asked every
    few seconds while a reply is written, so it never builds the whole query."""
    version = technical_queries.reply_version(query_id, *_visible(scope))
    if version is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return {**technical_query_agent.progress(query_id), "reply_version": version}


@router.post("/api/technical-queries/{query_id}/evidence", response_model=QueryOut)
def add_query_evidence(
    query_id: str,
    body: EvidenceIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    _require_identity_to_write(scope)
    try:
        item = technical_queries.add_evidence(
            query_id,
            body.document_id,
            body.exact_quote,
            body.page_start,
            body.page_end,
            body.locator,
            scope.allowed_document_ids,
            scope.user_id,
            scope.is_admin,
            scope.unrestricted,
            scope.user_id,
        )
    except (PermissionError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return _safe_item(item, scope)


@router.post("/api/technical-queries/{query_id}/prepare-evidence", response_model=QueryOut)
def prepare_query_evidence(
    query_id: str,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Queue the preparation as a job and answer at once: it takes minutes (the local model reads the attachment pages and every contract
    is searched). The query carries `evidence_job` with its progress; the screen polls it."""
    _require_identity_to_write(scope)
    current = technical_queries.get(query_id, *_visible(scope))
    if current is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    if not technical_query_auto.refresh(query_id, scope.readable_with_attachments, scope.user_id, scope.is_admin, scope.unrestricted):
        raise _refuse(422, "evidence cannot be prepared in the current query state")
    return _safe_item(technical_queries.get(query_id, *_visible(scope)) or current, scope)


@router.patch("/api/technical-queries/{query_id}/evidence/{evidence_id}", response_model=QueryOut)
def classify_query_evidence(
    query_id: str,
    evidence_id: str,
    body: EvidenceClassificationIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    return _classify(query_id, [(evidence_id, body.evidence_state, body.supersession_state, body.conflict_group)], scope)


@router.patch("/api/technical-queries/{query_id}/evidence", response_model=QueryOut)
def classify_query_evidence_together(
    query_id: str,
    body: EvidenceDecisionsIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """A person's decisions on several sources, saved together or not at all (the one press before an approval)."""
    return _classify(query_id, [(d.evidence_id, d.evidence_state, d.supersession_state, d.conflict_group) for d in body.decisions], scope)


def _classify(query_id: str, decisions: list[tuple[str, str, str, str | None]], scope: access.AccessScope) -> dict:
    _require_identity_to_write(scope)
    try:
        item = technical_queries.update_evidence_many(query_id, decisions, scope.user_id, *_visible(scope), reviewer=_reviewer(scope))
    except PermissionError as exc:
        raise _refuse(403, str(exc)) from exc
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="query or evidence not found")
    return _safe_item(item, scope)


@router.post("/api/technical-queries/{query_id}/attachments/{attachment_id}/file", response_model=AttachmentOut)
async def upload_query_attachment(
    query_id: str,
    attachment_id: str,
    file: UploadFile = File(...),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Ingest an attachment through the existing guarded document pipeline.

    This first slice permits the isolated development mode and administrators;
    department-specific grants are added with the query workspace in phase 2.
    """
    _require_identity_to_write(scope)
    if not (scope.unrestricted or scope.is_admin):
        raise HTTPException(
            status_code=403,
            detail="query attachment upload requires administrator access",
        )
    attachment = technical_queries.attachment_for_query(
        query_id, attachment_id, *_visible(scope)
    )
    if attachment is None:
        raise HTTPException(status_code=404, detail="query attachment not found")
    current = technical_queries.get(query_id, *_visible(scope))
    if current and current["status"] in {
        "send_pending",
        "sent",
        "awaiting_confirmation",
        "resolved",
    }:
        raise HTTPException(status_code=409, detail="sent query attachments are locked")
    return _ingest_query_attachment(query_id, attachment, file, scope)


def _ingest_query_attachment(query_id: str, attachment: dict, file: UploadFile, scope: access.AccessScope) -> dict:
    """Check one uploaded file against its attachment row (name, size, digest) and ingest it through the guarded document pipeline; the
    link then runs the static safety check (`attachment_safety`). Shared by the attachment route and the by-hand route."""
    if attachment["document_id"]:
        raise HTTPException(status_code=409, detail="query attachment already uploaded")
    if file.filename != attachment["filename"]:
        raise HTTPException(
            status_code=422, detail="attachment filename does not match the message"
        )
    digest = hashlib.sha256()
    size = 0
    while block := file.file.read(1024 * 1024):
        size += len(block)
        if size > 100_000_000:
            raise HTTPException(status_code=413, detail="attachment is too large")
        digest.update(block)
    file.file.seek(0)
    if attachment["size_bytes"] and size != attachment["size_bytes"]:
        raise HTTPException(
            status_code=422, detail="attachment size does not match the message"
        )
    if attachment["sha256"] and digest.hexdigest() != attachment["sha256"]:
        raise HTTPException(
            status_code=422, detail="attachment digest does not match the message"
        )
    admin_role = None
    if not scope.unrestricted and scope.user_id:
        try:
            admin_role, _ = access.upload_admin_role(scope.user_id)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    checked = attachment_safety.check_before_library(file.file)
    if checked["status"] != attachment_safety.CLEAN:
        # the file is NOT ingested: it never becomes a library document; the attachment row says why
        with connect() as conn:
            conn.execute(
                "UPDATE query_attachments SET scan_status=?,scan_detail=? WHERE id=?",
                (checked["status"], ", ".join(checked["findings"]) or None, attachment["id"]),
            )
        raise _refuse(
            422,
            "the attachment was not accepted: the static check "
            + ("found active content in it" if checked["status"] == attachment_safety.FLAGGED else "could not check it"),
        )
    with connect() as conn:
        flagged_before = technical_queries.unfiled_attachment_ids(conn)
    try:
        row, job_id, duplicate_of = upload_mod.ingest(
            file.file, file.filename or "", split_merged=False
        )
    except upload_mod.UploadError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    if (
        duplicate_of is not None
        and not scope.may_read_attachment(row["id"])
        and not scope.unrestricted
    ):
        raise HTTPException(
            status_code=403, detail="the existing document is not readable"
        )
    if duplicate_of is None and admin_role is not None and scope.user_id:
        access.grant_uploaded_document_to_admin(row["id"], admin_role, scope.user_id)
    item = technical_queries.link_attachment(
        query_id, attachment["id"], row["id"], scope.user_id, *_visible(scope)
    )
    if item is None:
        raise HTTPException(status_code=404, detail="query attachment not found")
    if duplicate_of is not None and row["id"] not in flagged_before:
        with connect() as conn:  # a paper the library already held is not hidden by being attached to a query
            technical_queries.mark_filed(conn, row["id"], scope.user_id)
    return {
        "item": _safe_item(item, scope),
        "document_id": row["id"],
        "job_id": job_id or "",
        "duplicate_of": duplicate_of,
    }


@router.get(
    "/api/technical-queries/{query_id}/attachments/{attachment_id}/original",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}, "description": "The original bytes of the query's attachment"}},
)
def query_attachment_original(
    query_id: str,
    attachment_id: str,
    request: Request,
    download: bool = Query(False),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Open a query's attachment. An attachment nobody has filed into the library is out of the general document routes (they answer 404);
    the person who may see the query and may read the attachment opens it here, so the engineer can read the paper BEFORE deciding to file it."""
    from . import document_files

    reject_unknown_params(request, {"download"})
    attachment = technical_queries.attachment_for_query(query_id, attachment_id, *_visible(scope))
    if attachment is None or not attachment["document_id"]:
        raise HTTPException(status_code=404, detail="query attachment not found")
    if not scope.may_read_attachment(attachment["document_id"]):
        raise HTTPException(status_code=404, detail="query attachment not found")  # as if it were not there: no hint it exists
    with connect() as conn:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (attachment["document_id"],)).fetchone()
    if doc is None:
        raise HTTPException(status_code=404, detail="query attachment not found")
    return document_files.original_response(doc, attachment["document_id"], download)


class FileIntoLibraryIn(BaseModel):
    role: Literal["CONTRACTOR_SUBMITTAL", "COMPANY_STANDARD", "CONTRACT_DOCUMENT", "SPECIFICATION", "SUPPORTING_DOCUMENT"]


@router.post("/api/technical-queries/{query_id}/attachments/{attachment_id}/file-into-library", response_model=QueryOut)
def file_attachment_into_library(
    query_id: str,
    attachment_id: str,
    body: FileIntoLibraryIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """An engineer files a query's attachment into the library ON PURPOSE, with a role. Until then the attachment is kept out of library
    search, Chat, the review picker and every automatic Claude-approval route; the query's own screens keep working. Then it is an ordinary
    library document: its role decides what the approval routes do with it, as for any upload."""
    _require_identity_to_write(scope)
    if not (_reviewer(scope) or scope.is_admin):
        raise _refuse(403, "a qualified technical-query reviewer or an administrator is required to file an attachment into the library")
    attachment = technical_queries.attachment_for_query(query_id, attachment_id, *_visible(scope))
    if attachment is None or not attachment["document_id"]:
        raise HTTPException(status_code=404, detail="query attachment not found")
    if not scope.may_read_attachment(attachment["document_id"]):
        raise _refuse(403, "you may not read this attachment")
    if not technical_queries.file_into_library(attachment["document_id"], body.role, scope.user_id):
        raise _refuse(409, "this attachment is already in the library")
    item = technical_queries.get(query_id, *_visible(scope))
    return _safe_item(item, scope)


@router.post("/api/technical-queries/{query_id}/decisions", response_model=QueryOut)
def decide_query(
    query_id: str,
    body: DecisionIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    _require_identity_to_write(scope)
    if not _reviewer(scope):
        raise _refuse(403, "a qualified technical-query reviewer is required")
    try:
        item = technical_queries.decide(
            query_id,
            body.decision,
            scope.user_id,
            body.comment,
            body.draft_id,
            *_visible(scope),
            reviewer=_reviewer(scope),
        )
    except (PermissionError, ValueError) as exc:
        raise _refuse(409, str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return _safe_item(item, scope)


def _reply_item(query_id: str, scope: access.AccessScope) -> dict:
    """THE access checks of every file made from a query's reply (the Word letter, the contractor's own form, the reply email): the
    query must be visible, and every source, earlier ruling and attachment the reply rests on readable by this viewer; else nothing."""
    item = technical_queries.get(query_id, *_visible(scope))
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    if not scope.unrestricted and any(
        evidence["document_id"] not in scope.allowed_document_ids
        for evidence in item.get("evidence", [])
    ):
        raise HTTPException(
            status_code=403,
            detail="source access has changed; response must be reviewed again",
        )
    if _earlier_rulings_hidden(item, scope):
        raise HTTPException(
            status_code=403,
            detail="the response rests on an earlier query or paper you may not see",
        )
    if not scope.unrestricted and _hide_unreadable_attachment_text(item, scope) is not item:
        raise HTTPException(
            status_code=403,
            detail="the response quotes an attachment you may not read",
        )
    from .. import technical_query_cited

    # the looked-up lines in the file are this viewer's too (rule 5, review A of #2329)
    item = {**item, "evidence_coverage": technical_query_cited.coverage_for(item.get("evidence_coverage"), scope.may_read,
                                                                           scope.unrestricted)}  # fmt: skip
    return item


@router.get("/api/technical-queries/{query_id}/response.docx", response_class=FileResponse, responses={200: {"content": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document": {"schema": {"type": "string", "format": "binary"}}}}})
def query_response_docx(
    query_id: str, scope: access.AccessScope = Depends(access.current_scope)
):
    item = _reply_item(query_id, scope)
    shown = _off_subject(item, scope)
    if not technical_query_return.is_approved_version(item):
        # THE ONE APPROVAL CHECK (review A of #2328, M2): a status alone never gives the clean letter (a query closed by an answered
        # mail with no approval of this version stays the team copy: DRAFT banner and the AI mark of aim_review_gate.AI_MARK), as the returned form does
        shown = {**shown, "status": "awaiting_review"}
    try:
        path = technical_query_docx.render(shown)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"technical-query-{query_id}.docx",
    )


class ReturnChoiceOut(BaseModel):
    attachment_id: str
    filename: str | None
    kind: str


class TestSendResultOut(BaseModel):
    send_id: str
    state: str
    words: str
    at: str | None


class TestSendOut(BaseModel):
    """The test copy (`technical_query_send`): can it be sent now, why not, and for each allowed address its last result: the own mailbox
    (`to`, `last`) and the stored test address (`test_to`, `test_last`; null when none is set)."""

    ready: bool
    why_not: str | None
    to: str | None
    subject: str
    attachment: str
    mailbox_id: str | None
    draft_id: str
    needs_permission: bool
    can_grant: bool
    last: TestSendResultOut | None
    test_to: str | None = None
    test_last: TestSendResultOut | None = None
    can_set_test_address: bool = False


class ReviewEmailOut(BaseModel):
    """The e-mail that takes a draft to COMPANY's own engineer (owner, 23 Dec 2026): no recipient is ever filled in, and the app sends nothing."""

    to: None = None
    to_words: str
    subject: str
    body: str
    attachment: str
    in_thread: bool
    permitted: bool
    locked: str
    draft_id: str
    status: Literal["Not prepared", "Prepared, not sent", "Sent for internal review"]
    sent_at: str | None


class ReviewSentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_id: str = Field(max_length=80)


class WordReplyOut(BaseModel):
    """One corrected Word file and what became of it."""

    filename: str
    query_id: str | None
    reference: str | None
    state: Literal["loaded", "same", "refused"]
    words: str


class ReturnedDocumentOut(BaseModel):
    """The reply inside the contractor's own document (owner, 22 Dec 2026): what was made and where the answer is, in plain words."""

    kind: Literal["word", "pdf", "letter"]
    approved: bool
    label: str | None
    filename: str
    sentence: str
    placed: Literal["in_form", "appended", "letter"]
    fallback: str | None
    attachment_id: str | None
    choices: list[ReturnChoiceOut]
    email_enabled: bool
    email_caution: str | None
    email_ready: bool
    email_why_not: str | None
    email_held: bool = False  # an open point holds the e-mail: a person says when it is settled
    email_may_hold: bool = False
    email_on_record: bool = False  # held only because a reply is on record: the person may say they looked
    email_how: str
    reply_text: str | None
    email_to: str | None
    email_to_from: str
    email_cc: list[str]
    #: the e-mail to the contractor as it will be (shown before the approval too; its file is made only after it)
    email_subject: str | None = None
    email_body: str | None = None
    email_in_thread: bool = False
    #: the draft for internal engineering review: its own e-mail, permission and record, never the contractor's
    review: ReviewEmailOut | None = None
    #: null while the test send is switched off: the screen shows nothing of it
    test_send: TestSendOut | None = None


class ReturnedViewOut(BaseModel):
    pages: list[str]
    total_pages: int
    html: str | None
    note: str | None
    #: the page the reply was written on (1-based) when the placement names it; the viewer opens there
    reply_page: int | None = None


def _returned(query_id: str, attachment_id: str | None, scope: access.AccessScope) -> tuple[dict, dict]:
    """The query (after every reply-file access check) and its returned document, made from what this viewer may open."""
    if not settings.technical_query_return_form_enabled:
        raise _refuse(404, "the reply in the contractor's own form is switched off on this computer; use the reply letter", errors.NOT_FOUND)
    # the viewer's own off-subject marks, as response.docx carries them (the letter fallback renders from this item)
    item = _off_subject(_reply_item(query_id, scope), scope)
    may_read = (lambda _d: True) if scope.unrestricted else scope.may_read_attachment
    try:
        return item, technical_query_return.build(item, may_read, attachment_id)
    except LookupError as exc:
        raise _refuse(404, str(exc), errors.NOT_FOUND) from exc
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc


_NOT_APPROVED_EMAIL = technical_query_eml.NOT_APPROVED_WORDS


def _may_make_email(item: dict, scope: access.AccessScope) -> bool:
    return technical_query_eml.may_export(scope.capabilities, scope.unrestricted, scope.user_id, item)


def _email_state(item: dict, made: dict, scope: access.AccessScope) -> str | None:
    """None when the reply email file can be made for this viewer now; else the plain reason (switch, approval, permission)."""
    if not technical_query_eml.enabled():
        return technical_query_eml.SWITCH_OFF_WORDS
    if not made["approved"]:
        return _NOT_APPROVED_EMAIL
    if not _may_make_email(item, scope):
        return technical_query_eml.NOT_PERMITTED_WORDS
    if technical_query_eml.original_sender(item, made["attachment_id"]) is None:
        return technical_query_eml.NO_SENDER_WORDS
    return technical_query_hold.email_hold(item) or technical_query_records.email_hold(item)


@router.post("/api/technical-queries/{query_id}/on-record-looked", response_model=QueryOut)
def reply_on_record_looked_at(query_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """A person looked at the reply on record and wants an e-mail prepared all the same. Recorded with their name; nothing is sent."""
    _require_identity_to_write(scope)
    item, made = _returned(query_id, None, scope)
    if not _may_make_email(item, scope):
        raise _refuse(403, technical_query_eml.NOT_PERMITTED_WORDS)
    known = technical_query_records.for_email(item)
    if known is None or not made["approved"]:
        raise _refuse(409, "no reply is on record for this question, or this reply is not approved yet")
    with connect() as conn:
        technical_queries._event(conn, query_id, technical_query_records.LOOKED_EVENT, scope.user_id, technical_query_records.mark(known, item))
    return _safe_item(technical_queries.get(query_id, *_visible(scope)), scope)


@router.post("/api/technical-queries/{query_id}/email-hold", response_model=QueryOut)
def hold_reply_email(query_id: str, body: EmailHoldIn, scope: access.AccessScope = Depends(access.current_scope)):
    """An open point holds the e-mail of an approved reply, or is settled. The approval is not touched and nothing is sent."""
    _require_identity_to_write(scope)
    item, made = _returned(query_id, None, scope)
    if not _may_make_email(item, scope):
        raise _refuse(403, technical_query_eml.NOT_PERMITTED_WORDS)
    if not made["approved"]:
        raise _refuse(409, "this reply is not approved yet, so no e-mail can be prepared from it")
    with connect() as conn:
        technical_query_hold.put(conn, item, body.why, scope.user_id)
    return _safe_item(technical_queries.get(query_id, *_visible(scope)), scope)


@router.get("/api/technical-queries/{query_id}/returned-document", response_model=ReturnedDocumentOut)
def query_returned_document(
    query_id: str,
    request: Request,
    attachment_id: str | None = Query(None, max_length=80),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """What the contractor gets back: the approved reply written into their own Word or PDF form (a labelled team draft before
    approval), where it was written in one plain sentence, and whether the reply email can be made. Nothing is sent or stored."""
    reject_unknown_params(request, {"attachment_id"})
    item, made = _returned(query_id, attachment_id, scope)
    why_not = _email_state(item, made, scope)
    text = None
    if made["approved"] and why_not is None:
        text = technical_query_return.reply_text(made["paras"], "letter" if made["kind"] == "letter" else "form")
    people = technical_query_return.email_people(item, made["attachment_id"])
    mail = technical_query_eml.preview(item, made)
    return {
        **{k: made[k] for k in ("kind", "approved", "label", "filename", "placed", "fallback", "attachment_id", "choices")},
        "sentence": technical_query_return.sentence(made),
        "email_enabled": technical_query_eml.enabled(),
        "email_caution": technical_query_eml.caution(item, made["attachment_id"]) if why_not is None else None,
        "email_ready": why_not is None,
        "email_why_not": why_not,
        "email_held": made["approved"] and technical_query_hold.why(item) is not None,
        "email_may_hold": made["approved"] and _may_make_email(item, scope),
        "email_on_record": why_not in technical_query_records.HOLD.values(),
        "email_how": technical_query_return.EMAIL_HOW,
        "reply_text": text,
        "email_to": people["to"],
        "email_to_from": technical_query_return.EMAIL_TO_FROM,
        "email_cc": people["cc"],
        "email_subject": mail["subject"],
        "email_body": mail["body"],
        "email_in_thread": mail["in_thread"],
        "review": technical_query_word_import.review_state(item, made, permitted=_may_review_mail(item, scope)),
        "test_send": technical_query_send.state(
            item, made, permitted=_may_make_email(item, scope), user_id=scope.user_id, is_admin=scope.is_admin
        ),
    }


@router.get(
    "/api/technical-queries/{query_id}/returned-document/file",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}, "description": "The contractor's form with the reply written in"}},
)
def query_returned_document_file(
    query_id: str,
    request: Request,
    attachment_id: str | None = Query(None, max_length=80),
    scope: access.AccessScope = Depends(access.current_scope),
):
    reject_unknown_params(request, {"attachment_id"})
    _item, made = _returned(query_id, attachment_id, scope)
    media = {"pdf": technical_query_return.PDF_MEDIA}.get(made["kind"], technical_query_return.WORD_MEDIA)
    return FileResponse(made["path"], media_type=media, filename=made["filename"], headers={"Cache-Control": "private, no-store"})


@router.get(
    "/api/technical-queries/{query_id}/returned-document/word",
    response_class=Response,
    responses={200: {"content": {technical_query_return.WORD_MEDIA: {"schema": {"type": "string", "format": "binary"}}}}},
)
def query_returned_document_word(
    query_id: str,
    request: Request,
    attachment_id: str | None = Query(None, max_length=80),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """An editable Word copy of the filled PDF form (`tq_word_copy`): the same access checks, form and approval state as the PDF."""
    reject_unknown_params(request, {"attachment_id"})
    _item, made = _returned(query_id, attachment_id, scope)
    try:
        data, name = tq_word_copy.make(made)
    except (LookupError, technical_query_return.FormError) as exc:
        raise _refuse(409, str(exc)) from exc
    return Response(data, media_type=technical_query_return.WORD_MEDIA,
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})


@router.get("/api/technical-queries/{query_id}/returned-document/view", response_model=ReturnedViewOut)
def query_returned_document_view(
    query_id: str,
    request: Request,
    attachment_id: str | None = Query(None, max_length=80),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Pictures of the returned document's pages, for the in-app viewer (Word drawn by LibreOffice on this computer, sandboxed)."""
    reject_unknown_params(request, {"attachment_id"})
    _item, made = _returned(query_id, attachment_id, scope)
    return technical_query_return.view(made)


@router.get(
    "/api/technical-queries/{query_id}/reply-email.eml",
    response_class=FileResponse,
    responses={200: {"content": {"message/rfc822": {"schema": {"type": "string", "format": "binary"}}}}},
)
def query_reply_email(
    query_id: str,
    request: Request,
    attachment_id: str | None = Query(None, max_length=80),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """A ready reply email file for the engineer's own mail program, made ONLY after approval. The app sends nothing (sending stays
    off until the owner writes "sending approved"): the engineer opens the file, checks it and presses Send in that program."""
    reject_unknown_params(request, {"attachment_id"})
    if not technical_query_eml.enabled():
        raise _refuse(404, technical_query_eml.SWITCH_OFF_WORDS, errors.NOT_FOUND)
    item, made = _returned(query_id, attachment_id, scope)
    why_not = _email_state(item, made, scope)
    if why_not is not None:
        raise _refuse(403 if why_not == technical_query_eml.NOT_PERMITTED_WORDS else 409, why_not)
    try:
        data, info = technical_query_eml.build(item, made)
    except technical_query_eml.EmlRefused as exc:
        raise _refuse(409, str(exc)) from exc
    with connect() as conn:  # the audit row: who, which query, which draft, counts and a short file mark; no text, no address
        technical_queries._event(conn, query_id, technical_query_eml.AUDIT_EVENT, scope.user_id,
                                 f"draft={made['draft_id']}; paragraphs={info['paragraphs']}; attachment={info['attachment_sha']}; "
                                 f"draft_mark={'yes' if info['draft'] else 'no'}; not sent by the app")
    return Response(content=data, media_type="message/rfc822", headers={
        "Content-Disposition": f'attachment; filename="reply-{technical_query_return._safe_stem(made["filename"])}.eml"',
        "Cache-Control": "private, no-store",
    })


def _may_review_mail(item: dict, scope: access.AccessScope) -> bool:
    """Who may take a draft to COMPANY's own engineer: an administrator, a reviewer or the query's own engineer. Never an approval."""
    return bool(scope.is_admin) or _may_make_email(item, scope)


NOT_REVIEW_PERMITTED = "Only an administrator, a query reviewer or the engineer of this query may prepare the internal review e-mail."


@router.get(
    "/api/technical-queries/{query_id}/review-email.eml",
    response_class=Response,
    responses={200: {"content": {"message/rfc822": {"schema": {"type": "string", "format": "binary"}}}}},
)
def query_review_email(
    query_id: str,
    request: Request,
    attachment_id: str | None = Query(None, max_length=80),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The draft reply as an e-mail file for INTERNAL engineering review: no recipient, never an approval, not sent by the app."""
    reject_unknown_params(request, {"attachment_id"})
    _require_identity_to_write(scope)
    item, made = _returned(query_id, attachment_id, scope)
    if not _may_review_mail(item, scope):
        raise _refuse(403, NOT_REVIEW_PERMITTED)
    try:
        data = technical_query_word_import.review_email(item, made)
        technical_query_word_import.record_review(query_id, made["draft_id"], scope.user_id, sent=False)
    except technical_query_word_import.Refused as exc:
        raise _refuse(409, str(exc)) from exc
    return Response(content=data, media_type="message/rfc822", headers={
        "Content-Disposition": f'attachment; filename="internal-review-{technical_query_return._safe_stem(made["filename"])}.eml"',
        "Cache-Control": "private, no-store",
    })


@router.post("/api/technical-queries/{query_id}/review-sent", response_model=QueryOut)
def query_review_sent(query_id: str, body: ReviewSentIn, scope: access.AccessScope = Depends(access.current_scope)):
    """The person records that they sent the internal review e-mail from their own mail program. Once per reply version."""
    _require_identity_to_write(scope)
    item = _reply_item(query_id, scope)
    if not _may_review_mail(item, scope):
        raise _refuse(403, NOT_REVIEW_PERMITTED)
    try:
        if not technical_query_word_import.record_review(query_id, body.draft_id, scope.user_id, sent=True):
            raise _refuse(409, "this reply is recorded as sent for internal review already")
    except technical_query_word_import.Refused as exc:
        raise _refuse(409, str(exc)) from exc
    return _safe_item(technical_queries.get(query_id, *_visible(scope)), scope)


class CheckMailPreviewOut(BaseModel):
    """The e-mail for COMPANY's own engineer, as it goes out (`technical_query_check_mail`)."""

    subject: str
    html: str
    attachment: str


@router.get("/api/technical-queries/{query_id}/check-mail-preview", response_model=CheckMailPreviewOut)
def query_check_mail_preview(query_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """The check e-mail to look at before it goes, made from what this person may open. Nothing is sent or written down."""
    _require_identity_to_write(scope)
    item, made = technical_query_check_mail.made_for(query_id, scope)
    if not _may_review_mail(item, scope):
        raise _refuse(403, NOT_REVIEW_PERMITTED)
    return technical_query_check_mail.preview(item, made)


class LetterClauseOut(BaseModel):
    """One place the letter rests on, its page and the neighbours in full, with the quoted words marked (`technical_query_deciding`)."""

    document_id: str
    document: str
    page: int
    clause: str
    quotes: list[str]
    sentences: list[str]
    more_sentences: int
    pages: list[dict[str, Any]]


class LetterClausesOut(BaseModel):
    draft_id: str | None
    clauses: list[LetterClauseOut]
    first: int
    closed: int


@router.get("/api/technical-queries/{query_id}/letter-clauses", response_model=LetterClausesOut)
def query_letter_clauses(query_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """The clauses the newest reply rests on, each in its printed text, for the person who checks it: only from papers this person may open. Reading only."""
    from .. import technical_query_deciding

    item = technical_queries.get(query_id, *_visible(scope))
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    newest = (_safe_item(item, scope).get("drafts") or [None])[-1]
    # the query's own papers are what the contractor sent: no clause that COMPANY decides by
    own = frozenset(_attachment_documents(item))
    with connect() as conn:
        return {"draft_id": (newest or {}).get("id"), **technical_query_deciding.clauses(conn, (newest or {}).get("letter"), frozenset(scope.allowed_document_ids), own)}


class CheckMailSendIn(ReviewSentIn):
    #: what the page showed the person: an approved reply to pass on, or one that waits for the check
    approved: bool = False


@router.post("/api/technical-queries/{query_id}/check-mail-send", response_model=QueryOut)
def query_check_mail_send(query_id: str, body: CheckMailSendIn, scope: access.AccessScope = Depends(access.current_scope)):
    """A person sends the reply they see to the ONE stored address of COMPANY's own engineer (owner, 25 Dec 2026). No address is taken from the request."""
    _require_identity_to_write(scope)
    item = _reply_item(query_id, scope)
    if not _may_review_mail(item, scope):
        raise _refuse(403, NOT_REVIEW_PERMITTED)
    if not item.get("drafts") or item["drafts"][-1]["id"] != body.draft_id:
        raise _refuse(409, "The reply has changed since this page was opened. Load the page again.")
    if not technical_query_check_mail.seen_right(item, body.approved):
        raise _refuse(409, "The approval of this reply has changed since this page was opened. Load the page again.")
    now = _check_send(item, scope)
    if not now["can"]:
        raise _refuse(409, now["why"])
    if not technical_query_check_mail.send(query_id, pressed_by=scope.user_id, draft_id=body.draft_id, passes_on=body.approved):
        raise _refuse(409, technical_query_check_mail.NOT_SENT_YET)
    return _safe_item(technical_queries.get(query_id, *_visible(scope)), scope)


@router.post("/api/technical-query-word-replies", response_model=WordReplyOut)
def load_word_reply(file: UploadFile = File(...), scope: access.AccessScope = Depends(access.current_scope)):
    """A corrected Word reply, matched to its query by the number printed in it, stored as the newest version waiting for approval."""
    _require_identity_to_write(scope)
    technical_queries.require_enabled()
    if not (scope.unrestricted or scope.is_admin or _reviewer(scope)):
        raise _refuse(403, "only an administrator or a query reviewer may load a corrected Word reply")
    name = Path(file.filename or "").name[:200]
    out = {"filename": name, "query_id": None, "reference": None, "state": "refused"}
    if not name.lower().endswith(".docx"):
        return {**out, "words": "only Word files (.docx) can be loaded here"}
    data = file.file.read(technical_query_word_import.MAX_BYTES + 1)
    may_read = (lambda _d: True) if scope.unrestricted else scope.may_read_attachment

    try:
        query_id = technical_query_word_import.query_for(technical_query_word_import.number_in(name, data), _visible(scope))
        _reply_item(query_id, scope)  # the same access checks as every file made from this query's reply
        return {**out, **technical_query_word_import.load(query_id, name, data, user_id=scope.user_id, visible=_visible(scope), may_read=may_read)}
    except ValueError as exc:
        return {**out, "words": str(exc)}
    except HTTPException as exc:
        return {**out, "words": str(exc.detail if isinstance(exc.detail, str) else "you may not change this query")}


@router.post("/api/technical-queries/{query_id}/send", response_model=SendOut)
def prepare_query_send(
    query_id: str,
    body: SendIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Sends a TEST copy of the approved reply to the connected mailbox the query came from or the one stored test address, and to no other
    (`technical_query_send`, the one home of that rule). Sending to a contractor is NOT approved by the owner and no code can do it. With
    TECHNICAL_QUERY_TEST_SEND_ENABLED off (the default) this route only says so: nothing is read, stored or sent."""
    _require_identity_to_write(scope)
    if not technical_query_send.enabled():
        raise _refuse(409, technical_queries.SEND_OFF_WORDS)
    item, made = _returned(query_id, body.attachment_id, scope)
    try:
        done = technical_query_send.send(
            item,
            made,
            to=body.to,
            cc=body.cc,
            bcc=body.bcc,
            draft_id=body.draft_id,
            mailbox_id=body.mailbox_id,
            idempotency_key=body.idempotency_key,
            send_again=body.send_again,
            permitted=_may_make_email(item, scope),
            user_id=scope.user_id,
        )
    except technical_query_send.SendRefused as exc:
        raise _refuse(exc.status, str(exc)) from exc
    fresh = technical_queries.get(query_id, *_visible(scope)) or item
    return {
        "item": _safe_item(fresh, scope),
        "sent": done["state"] == technical_query_send.SENT,
        "provider_message_id": done["provider_message_id"],
        "state": done["state"],
        "words": done["words"],
        "at": done["at"],
    }


@router.post("/api/technical-queries/{query_id}/sends/{send_id}/reconcile", response_model=QueryOut)
def reconcile_query_send(
    query_id: str,
    send_id: str,
    body: ReconcileSendIn,
    scope: access.AccessScope = Depends(access.current_scope),
):
    _require_identity_to_write(scope)
    try:
        item = technical_queries.reconcile_send(
            query_id,
            send_id,
            body.outcome,
            body.provider_message_id,
            body.comment,
            scope.user_id,
            scope.is_admin,
            scope.unrestricted,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query send not found")
    return _safe_item(item, scope)


@router.post("/api/technical-queries/{query_id}/confirm-resolution", response_model=QueryOut)
def confirm_query_resolution(
    query_id: str,
    scope: access.AccessScope = Depends(access.current_scope),
):
    _require_identity_to_write(scope)
    if not _reviewer(scope):
        raise _refuse(403, "a qualified technical-query reviewer is required")
    try:
        item = technical_queries.decide(
            query_id,
            "close",
            scope.user_id,
            "contractor or authorised internal confirmation",
            None,
            *_visible(scope),
            reviewer=_reviewer(scope),
        )
    except ValueError as exc:
        raise _refuse(409, str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="technical query not found")
    return _safe_item(item, scope)
