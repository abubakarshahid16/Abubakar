"""Error codes and safe error reporting.

Two rules, both learned the hard way.

1. NO INTERNAL DETAIL EVER LEAVES THE API. A traceback tells a reader the
   absolute path of your source tree, your module layout and your line
   numbers. It reached `GET /api/health` through the worker's `last_error`
   field, which was added after the hostile-input audit had already scanned
   every other endpoint and found nothing. Full tracebacks go to the local
   log file; the API returns a code, a short message, and an identifier.

2. A CLIENT MISTAKE IS NOT AN INTERNAL FAILURE. Returning `"internal"` for a
   missing `confirm=true` makes a caller's own typo indistinguishable from a
   crash, and makes the one code that should alarm an operator meaningless.
"""

from __future__ import annotations

import logging
import traceback
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from typing import Any

from . import request_times
from .config import settings

# --------------------------------------------------------------- error codes

# Caller's fault - the request was malformed or asked for something absent.
NOT_FOUND = "not_found"
INVALID_PARAMETER = "invalid_parameter"
UNKNOWN_PARAMETER = "unknown_parameter"
CONFIRM_REQUIRED = "confirm_required"

# The uploaded file was not acceptable.
NOT_PDF = "not_pdf"
ENCRYPTED_PDF = "encrypted_pdf"
TOO_LARGE = "too_large"
DUPLICATE = "duplicate"

# Processing failed on our side, but for an identifiable reason.
EXTRACT_FAILED = "extract_failed"
CHUNK_FAILED = "chunk_failed"
EMBED_FAILED = "embed_failed"
MODEL_UNAVAILABLE = "model_unavailable"
DISK_FULL = "disk_full"
NO_SEARCHABLE_CONTENT = "no_searchable_content"

# Reserved for genuine, unexpected internal failure. If an operator sees this
# it should mean something is actually wrong.
INTERNAL = "internal"

#: Authentication. These MUST be here and not only in the route.
#: `safe_error` coerces an unknown code to `internal` (see below), so a login
#: refusal would be reported to the client as a server crash - exactly the
#: failure this module exists to prevent, and it would look like a backend
#: fault rather than a wrong password.
UNAUTHENTICATED = "unauthenticated"
INVALID_CREDENTIALS = "invalid_credentials"
RATE_LIMITED = "rate_limited"
INVALID_RESET_TOKEN = "invalid_reset_token"
WEAK_PASSWORD = "weak_password"

#: B38: a deletion would orphan review findings and was not acknowledged.
#: A deliberate refusal, so it MUST be a client code - `safe_error` would
#: otherwise coerce it to `internal` and it would read as a crash.
ORPHANING_REFUSED = "orphaning_refused"

#: The contractor's copy of the CRS was requested before an engineer recorded
#: `engineer_final_code` on the run. A deliberate refusal, not a crash - see
#: `export_review_crs` - so it MUST be a client code.
CODE_NOT_DECIDED = "code_not_decided"

#: PF5 (#885): the contractor's copy was requested while a page is unread or
#: a finding is undecided (`crs_issue.open_items`), or through the GET route,
#: which cannot archive what it hands out. A deliberate refusal, not a crash.
CRS_NOT_FINISHED = "crs_not_finished"
ISSUE_THROUGH_POST = "issue_through_post"

#: A general review's sign-off and contractor copy need the admin capability ("super user" on screen) until the owner names engineer
#: accounts. The route is visible to every reader of the paper, so a plain 403 reveals nothing.
SUPER_USER_ONLY = "super_user_only"

#: A deliverable decision: the same decision again, or one on a replaced item (409), or from someone who is not an engineer (403).
#: Deliberate refusals the screen shows in plain words, so they MUST be client codes.
DECISION_CONFLICT = "decision_conflict"
DECISION_ENGINEER_ONLY = "decision_engineer_only"

#: A resumable upload (`upload_sessions`, owner order of 2 Dec 2026). Each is a deliberate refusal the screen
#: acts on (send a part again, wait, start over), never a crash, so each MUST be a client code.
UPLOAD_CHANGED = "upload_changed"          # a part or the whole file did not match its check code
UPLOAD_INCOMPLETE = "upload_incomplete"    # finish asked while parts are missing
UPLOAD_BUSY = "upload_busy"                # already finished or being finished
UPLOAD_LIMIT = "upload_limit"              # too many (or too large) unfinished uploads for one person
#: "Stop reading" asked of a document that is not being read, or "read again" of one that was not stopped.
READING_NOT_STOPPABLE = "reading_not_stoppable"
#: Stopping or restarting a document's reading is for the person who uploaded it or an administrator.
UPLOADER_ONLY = "uploader_only"
#: A review asked of a paper whose reading a person stopped.
PAPER_STOPPED = "paper_stopped"
#: Renaming a document (display name) is for the library editor permission (the admin capability).
EDITOR_ONLY = "editor_only"
#: rule 5: a review run that used a rule book the caller cannot open shows its frame only (`readable_refs`, the run gate).
RULE_BOOK_NOT_READABLE = "rule_book_not_readable"
#: owner, 16 Dec 2026: a review run sealed because a document it rests on was deleted shows its frame only, and is read only
#: (`sealed_access`).
RECORD_SEALED = "record_sealed"
#: a document a general review is using right now (its paper, a book on its list) is not deleted until the review ends.
DOCUMENT_IN_REVIEW = "document_in_review"

CLIENT_ERROR_CODES = frozenset(
    {NOT_FOUND, INVALID_PARAMETER, UNKNOWN_PARAMETER, CONFIRM_REQUIRED,
     NOT_PDF, ENCRYPTED_PDF, TOO_LARGE, DUPLICATE,
     UNAUTHENTICATED, INVALID_CREDENTIALS, RATE_LIMITED,
     INVALID_RESET_TOKEN, WEAK_PASSWORD, ORPHANING_REFUSED, CODE_NOT_DECIDED,
     CRS_NOT_FINISHED, ISSUE_THROUGH_POST, SUPER_USER_ONLY, DECISION_CONFLICT, DECISION_ENGINEER_ONLY,
     UPLOAD_CHANGED, UPLOAD_INCOMPLETE, UPLOAD_BUSY, UPLOAD_LIMIT, READING_NOT_STOPPABLE,
     UPLOADER_ONLY, PAPER_STOPPED, EDITOR_ONLY, RULE_BOOK_NOT_READABLE, RECORD_SEALED, DOCUMENT_IN_REVIEW}
)

ALL_CODES = CLIENT_ERROR_CODES | {
    EXTRACT_FAILED, CHUNK_FAILED, EMBED_FAILED, MODEL_UNAVAILABLE,
    DISK_FULL, NO_SEARCHABLE_CONTENT, INTERNAL,
}


# ------------------------------------------------------------------ logging

_logger: logging.Logger | None = None


def logger() -> logging.Logger:
    """Local rotating log. The only place a traceback is ever written.

    The handler follows `settings.data_dir` rather than being cached once, so
    a reconfigured data directory does not leave the log writing to the old
    location - which is exactly how a test can pass while logging nothing.
    """
    global _logger
    target = (settings.data_dir / "logs" / "rag-intelligence.log").resolve()

    lg = logging.getLogger("rag_intelligence")
    lg.setLevel(logging.INFO)
    current = next(
        (h for h in lg.handlers if isinstance(h, RotatingFileHandler)), None
    )
    if current is not None:
        if getattr(current, "baseFilename", None) == str(target):
            _logger = lg
            return lg
        lg.removeHandler(current)
        current.close()

    target.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        target, maxBytes=5_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    lg.addHandler(handler)
    lg.propagate = False
    _logger = lg
    return lg


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def record_failure(
    exc: BaseException,
    *,
    code: str = INTERNAL,
    document_id: str | None = None,
    stage: str | None = None,
) -> dict[str, Any]:
    """Log the full traceback locally; return only what is safe to expose.

    The returned dict is the ONLY thing that may reach an API response.
    """
    logger().error(
        "failure code=%s document=%s stage=%s request=%s\n%s",
        code, document_id, stage, request_times.current.get(), traceback.format_exc(),
    )
    return safe_error(code, str(exc), document_id=document_id, stage=stage)


def fell_back(where: str, exc: BaseException | None, fallback: Any) -> Any:
    """Order 79c: a broad catch that keeps its fallback says so in the log.

    `where` is "<module>: <what failed>; <what happens instead>" and goes to
    that module's logger with the error's TYPE only - never its message, which
    can carry document text (the #655 pattern). Returns `fallback` unchanged,
    so a handler stays one line: `return errors.fell_back(..., exc, value)`.

    At WARNING (order 117 item 8): a step that failed and was replaced is
    something an operator should see at the default log level, not only
    when INFO is switched on.
    """
    if exc is not None:
        logging.getLogger(f"app.{where.split(':', 1)[0]}").warning(
            "%s (%s)", where, type(exc).__name__)
    return fallback


def safe_error(
    code: str,
    message: str,
    *,
    document_id: str | None = None,
    stage: str | None = None,
) -> dict[str, Any]:
    """A response-safe error: code, short message, identifier, timestamp.

    The message is truncated and stripped of anything that looks like a path
    or a traceback, so a raw exception string cannot smuggle internals out.
    """
    return {
        "code": code if code in ALL_CODES else INTERNAL,
        "message": redact(message),
        "document_id": document_id,
        "stage": stage,
        "at": _now(),
    }


_LEAK_MARKERS = ("Traceback (most recent call last)", 'File "', "\\project\\", "/project/")


def redact(message: str, limit: int = 200) -> str:
    """Strip anything that would expose the source tree or a stack."""
    if not message:
        return ""
    text = str(message).replace("\n", " ").strip()
    for marker in _LEAK_MARKERS:
        if marker in text:
            return "an internal error occurred; see the local log for details"
    # a bare absolute path anywhere in the message is also unsafe
    if ":\\" in text or text.count("/") > 3:
        return "an internal error occurred; see the local log for details"
    return text[:limit]
