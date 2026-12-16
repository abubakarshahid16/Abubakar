"""The figures of the management report, read from the SAME functions the dashboard's own routes use (no second calculation).

Reviews: `main.review_dashboard_figures` (the route /api/reviews/dashboard). Queries: `technical_queries.metrics` (the route
/api/technical-queries/metrics). Findings and deliverables: the route function behind /api/management/summary. A figure that could not
be read is None and the report says so; it is never printed as 0. Every figure is counted over the documents the caller may read.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import HTTPException

from . import access
from . import technical_queries as tq

_UNREADABLE = (KeyError, TypeError, ValueError, OSError, sqlite3.Error, HTTPException)
BOUNDARY = "of the documents you may read"
#: a query is WAITING for a person in these states (the dashboard's own At-a-glance rule), DRAFTED once a reply exists
WAITING_STATES = ("awaiting_review", "approved", "send_pending")
DRAFTED_STATES = ("awaiting_review", "changes_requested", "approved", "send_pending")
ANSWERED_STATES = ("resolved",)


def collect(scope: access.AccessScope) -> dict[str, Any]:
    from . import main
    from .api import deliverables as deliverables_api

    out: dict[str, Any] = {"boundary": BOUNDARY}
    try:
        d = main.review_dashboard_figures(scope)
        out["reviews"] = {
            "waiting": d["reviews_awaiting_decision"] + d["reviews_running"],
            "awaiting_decision": d["reviews_awaiting_decision"],
            "running": d["reviews_running"],
            "done": d["reviews_signed"],
            "papers_with_a_review": d["papers_with_a_review"],
        }
    except _UNREADABLE:  # a missing figure is said, never shown as 0
        out["reviews"] = None
    try:
        m = tq.metrics(scope.user_id, scope.is_admin, scope.unrestricted)
        out["queries"] = {
            "total": m["total"],
            "waiting": sum(m.get(k, 0) for k in WAITING_STATES),
            "drafted": sum(m.get(k, 0) for k in DRAFTED_STATES),
            "answered": sum(m.get(k, 0) for k in ANSWERED_STATES),
            "overdue": m.get("overdue"),
            "open_with_due_date": m.get("open_with_due_date"),
        }
    except _UNREADABLE:
        out["queries"] = None
    try:
        s = deliverables_api.management_summary(scope)
        out["findings"] = {
            "total": s["review_findings_total"],
            "by_status": s["findings_by_status"],
            "boundary": s["findings_boundary"],
            "escalated": s["escalated_findings"],
        }
        out["deliverables"] = {"total": s["deliverables_total"], "overdue_alerts": s["overdue_alerts"]}
    except _UNREADABLE:
        out["findings"] = None
        out["deliverables"] = None
    return out
