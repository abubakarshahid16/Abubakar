"""The figures of the management report, read from the SAME functions the Dashboard's own requests use (no second calculation).

Each part is what its own route answers: the brief (/api/dashboard/brief), reviews (/api/reviews/dashboard), missing standards
(/api/standards/missing), suggested roles (/api/document-kinds/role-suggestions/pending), deliverables (/api/management/summary) and the
system's warnings (/api/metrics). A part that could not be read is None and the report names it; it is never printed as 0. Every part is
counted over what the caller may open.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from . import access

log = logging.getLogger(__name__)


def collect(scope: access.AccessScope) -> dict[str, Any]:
    from . import dashboard_brief, main, metrics, standards_acquisition
    from .api import deliverables as deliverables_api
    from .api import upload_role_suggestion

    allowed = scope.allowed_document_ids
    parts: dict[str, Callable[[], Any]] = {
        "brief": lambda: dashboard_brief.brief(scope),
        "reviews": lambda: main.review_dashboard_figures(scope),
        "missing": lambda: standards_acquisition.missing_standards(
            allowed_document_ids=allowed
        ),
        "roles": lambda: upload_role_suggestion.pending_role_suggestions(scope),
        "delivery": lambda: deliverables_api.management_summary(scope),
        "warnings": lambda: metrics.all_warnings(*main.metrics_scope(scope)),
    }
    # said on page one: a manager must not take a part for the whole project (only an administrator opens every question)
    out: dict[str, Any] = {"own_only": not scope.is_admin}
    for name, read in parts.items():
        try:
            out[name] = read()
        except Exception as exc:  # noqa: BLE001 - any fault in one part: said in the report, never shown as 0, and the rest is still printed
            log.warning(
                "management report: %s could not be read (%s)",
                name,
                type(exc).__name__,
            )
            out[name] = None
    return out
