"""Technical-query records and the first safe import slice.

This module stores an imported message and its attachment metadata; it does not
connect to a mailbox or send email. Provider adapters and document ingestion
remain separate stages so untrusted messages cannot trigger actions.
"""

from __future__ import annotations

import contextlib
import json
import re
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from email.utils import parseaddr
from typing import Any, Sequence

from . import document_copies
from . import technical_query_direction as _direction
from . import technical_query_follow_up
from . import technical_query_unread
from .db import connect, rows_at_once
from .number_pictures import without

#: A query in one of these needs nothing more from the team: never waiting, never late (answered and confirmed, or set aside).
CLOSED_STATUSES = ("resolved", "duplicate", "cancelled")
STATUSES = (
    "received",
    "triage",
    "drafting",
    "awaiting_review",
    "changes_requested",
    "approved",
    "send_pending",
    "sent",
    "awaiting_confirmation",
    "resolved",
    "duplicate",
    "cancelled",
    "failed",
)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


#: The capability that makes a person a qualified technical-query reviewer. It is
#: NOT implied by `admin`: an administrator runs the system, and an administrator's
#: account alone proves nothing about engineering qualification.
REVIEWER_CAPABILITY = "technical_query_reviewer"
REVIEWER_DESCRIPTION = "Confirm questions, review evidence, approve and send technical query responses"
#: Evidence states. `needs_review` is set by the system on a source it no longer
#: trusts; only a reviewer can move a row out of it.
#: `proposed` is a passage the SEARCH found: its quote is checked by code to stand on the page, but no person has judged that it answers the
#: question. Only a reviewer moves it to `verified` (or rejects it); until then it blocks approval and send (reviewer's blocker B5).
EVIDENCE_STATES = ("verified", "missing", "conflicting", "ambiguous", "needs_review", "proposed", "rejected")


#: Evidence in these states is unresolved: a response resting on it is neither approved nor sent.
UNRESOLVED_EVIDENCE_STATES = ("needs_review", "proposed", "conflicting", "ambiguous")


def unresolved_evidence_message(state: str, action: str) -> str:
    if state == "proposed":
        return f"a passage found by the system is not yet kept as evidence by a reviewer, which must happen before {action}"
    if state == "needs_review":
        return f"evidence from a contractor attachment needs a reviewer's decision before {action}"
    return f"evidence marked {state} must be resolved by a reviewer before {action}"


def is_reviewer(capabilities: frozenset[str] | set[str], unrestricted: bool = False) -> bool:
    return unrestricted or REVIEWER_CAPABILITY in capabilities


def _require_reviewer(reviewer: bool, unrestricted: bool, what: str) -> None:
    if not (reviewer or unrestricted):
        raise PermissionError(f"a qualified technical-query reviewer is required to {what}")


_READY_FOR: str | None = None

OFF_WORDS = "Technical queries are switched off on this server."


CLAUDE_DRAFT_OFF_WORDS = "Claude for the draft is not enabled on this server."
#: Sending an answer to a contractor, or to any address but the connected mailbox itself, is NOT approved by the owner (25 Nov 2026). No
#: setting lifts this: it takes the owner's written "sending approved" and a code change. The one send there is, a TEST copy to the
#: mailbox the query came from (owner, 26 Nov 2026), is `technical_query_send`, behind TECHNICAL_QUERY_TEST_SEND_ENABLED; with that
#: switch off the send route answers with these words.
SEND_OFF_WORDS = "Sending is not approved by the owner: the answer is prepared as a Word file, never emailed."


class FeatureOff(RuntimeError):
    """The technical-query feature is switched off (`TECHNICAL_QUERIES_ENABLED`); nothing was done."""


def enabled() -> bool:
    """The ONE way-back switch of the whole feature (routes, mailbox poller, Gmail sockets, menu entry). Default off."""
    from .config import settings

    return bool(settings.technical_queries_enabled)


def require_enabled() -> None:
    """Raise `FeatureOff` when the switch is off. Every Gmail call that would open a socket asks this first."""
    if not enabled():
        raise FeatureOff(OFF_WORDS)


def ensure_ready() -> None:
    """Switch off: 404, nothing done (not even the tables). On: create the tables once per database. The app does it at start; this
    makes every route safe on a database the start-up step never saw (a test, a restored copy, a new data folder)."""
    from fastapi import HTTPException

    from .config import settings

    if not enabled():
        raise HTTPException(status_code=404, detail=OFF_WORDS)
    if str(settings.db_path) != _READY_FOR:
        ensure_schema()


def ensure_schema() -> None:
    """Create the tables and bring them up to date. Memoised per database by `ensure_ready`, so a
    request made after start-up writes nothing."""
    global _READY_FOR
    from .config import settings

    _ensure_schema()
    _READY_FOR = str(settings.db_path)


#: A form cut from an e-mail's file stays readable by exactly that file's readers: a role added or removed later reaches the form too.
_PART_READERS = """
CREATE TRIGGER IF NOT EXISTS trg_query_form_grants AFTER INSERT ON document_role_access
BEGIN
    INSERT OR IGNORE INTO document_role_access (document_id, role_id, permission, granted_at, granted_by)
    SELECT DISTINCT p.document_id, NEW.role_id, NEW.permission, NEW.granted_at, NEW.granted_by
    FROM query_attachments p JOIN query_attachments w ON w.id = p.split_from
    WHERE w.document_id = NEW.document_id AND p.document_id IS NOT NULL;
END;
CREATE TRIGGER IF NOT EXISTS trg_query_form_revokes AFTER DELETE ON document_role_access
WHEN EXISTS (SELECT 1 FROM documents WHERE id = OLD.document_id)
BEGIN
    DELETE FROM document_role_access WHERE role_id = OLD.role_id AND permission = OLD.permission AND document_id IN (
        SELECT p.document_id FROM query_attachments p JOIN query_attachments w ON w.id = p.split_from
        WHERE w.document_id = OLD.document_id AND p.document_id IS NOT NULL);
END;
"""


def _ensure_schema() -> None:
    with connect() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS technical_queries (
            id TEXT PRIMARY KEY, owner_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
            assignee_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
            contractor_name TEXT, department TEXT, subject TEXT NOT NULL, extracted_question TEXT,
            status TEXT NOT NULL CHECK(status IN ('received','triage','drafting','awaiting_review','changes_requested','approved','send_pending','sent','awaiting_confirmation','resolved','duplicate','cancelled','failed')),
            priority TEXT NOT NULL DEFAULT 'normal', received_at TEXT NOT NULL, due_at TEXT,
            resolved_at TEXT, resolution_reason TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_tq_owner_status ON technical_queries(owner_user_id, status, updated_at DESC);
        CREATE TABLE IF NOT EXISTS query_messages (
            id TEXT PRIMARY KEY, query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
            provider TEXT NOT NULL, mailbox_id TEXT, provider_message_id TEXT NOT NULL,
            provider_thread_id TEXT, internet_message_id TEXT, from_address TEXT NOT NULL,
            to_addresses TEXT NOT NULL, cc_addresses TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
            sent_at TEXT, received_at TEXT NOT NULL, raw_message_hash TEXT, raw_storage_ref TEXT, is_inbound INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, UNIQUE(provider, mailbox_id, provider_message_id)
        );
        CREATE INDEX IF NOT EXISTS idx_query_messages_thread ON query_messages(provider, mailbox_id, provider_thread_id);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_query_messages_identity ON query_messages(provider, COALESCE(mailbox_id, ''), provider_message_id);
        CREATE TABLE IF NOT EXISTS query_attachments (
            id TEXT PRIMARY KEY, message_id TEXT NOT NULL REFERENCES query_messages(id) ON DELETE CASCADE,
            filename TEXT NOT NULL, media_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT,
            storage_ref TEXT, scan_status TEXT NOT NULL DEFAULT 'pending', parse_status TEXT NOT NULL DEFAULT 'pending',
            document_id TEXT REFERENCES documents(id) ON DELETE SET NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS query_drafts (
            id TEXT PRIMARY KEY, query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
            version INTEGER NOT NULL, answer TEXT NOT NULL, assumptions_json TEXT NOT NULL DEFAULT '[]',
            unresolved_json TEXT NOT NULL DEFAULT '[]', citations_json TEXT NOT NULL DEFAULT '[]',
            model TEXT, prompt_version TEXT,
            created_by TEXT REFERENCES users(id) ON DELETE SET NULL, created_at TEXT NOT NULL,
            UNIQUE(query_id, version)
        );
        CREATE TABLE IF NOT EXISTS query_evidence (
            id TEXT PRIMARY KEY, query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
            page_start INTEGER, page_end INTEGER, locator TEXT, exact_quote TEXT NOT NULL,
            quote_hash TEXT NOT NULL, evidence_state TEXT NOT NULL DEFAULT 'verified',
            conflict_group TEXT, supersession_state TEXT NOT NULL DEFAULT 'unknown',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_query_evidence_query ON query_evidence(query_id);
        CREATE TABLE IF NOT EXISTS query_routing_rules (
            id TEXT PRIMARY KEY, match_type TEXT NOT NULL CHECK(match_type IN ('address','domain')),
            match_value TEXT NOT NULL, contractor_name TEXT, department TEXT,
            created_by TEXT REFERENCES users(id) ON DELETE SET NULL, created_at TEXT NOT NULL,
            UNIQUE(match_type, match_value)
        );
        CREATE TABLE IF NOT EXISTS query_decisions (
            id TEXT PRIMARY KEY, query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
            draft_id TEXT REFERENCES query_drafts(id) ON DELETE SET NULL, actor_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
            decision TEXT NOT NULL CHECK(decision IN ('request_changes','approve','reject','close')),
            comment TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS query_sends (
            id TEXT PRIMARY KEY, query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
            draft_id TEXT REFERENCES query_drafts(id) ON DELETE SET NULL, idempotency_key TEXT NOT NULL UNIQUE,
            to_addresses TEXT NOT NULL, cc_addresses TEXT NOT NULL, state TEXT NOT NULL,
            provider_message_id TEXT, error TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS query_test_address (
            id INTEGER PRIMARY KEY CHECK(id=1), address TEXT,
            set_by TEXT REFERENCES users(id) ON DELETE SET NULL, set_at TEXT NOT NULL,
            not_contractor INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS gmail_oauth_states (
            state TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL, used_at TEXT
        );
        CREATE TABLE IF NOT EXISTS gmail_mailboxes (
            id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            email TEXT NOT NULL, last_history_id TEXT NOT NULL, label_id TEXT,
            connection_state TEXT NOT NULL CHECK(connection_state IN ('needs_label','active','revoked','error')),
            connected_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_gmail_mailboxes_email ON gmail_mailboxes(lower(email));
        CREATE TABLE IF NOT EXISTS query_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
            actor_user_id TEXT REFERENCES users(id) ON DELETE SET NULL, event TEXT NOT NULL, detail TEXT, created_at TEXT NOT NULL
        );
        """)
        from . import gmail_import_jobs, technical_query_jobs

        technical_query_jobs.create_table(conn)
        gmail_import_jobs.create_tables(conn)
        from . import technical_query_pictures

        technical_query_pictures.ensure_table(conn)  # the attachment-picture pass record (ids and counts only)
        from . import technical_query_approval

        from . import technical_query_word_import

        technical_query_word_import.create_tables(conn)  # corrected Word replies and their internal review (23 Dec 2026)
        technical_query_approval.create_tables(conn)  # how replies are approved: one audit row per reply and act (22 Dec 2026)
        from . import technical_query_check_mail, technical_query_redraft

        technical_query_check_mail.create_tables(conn)  # replies sent to COMPANY's own engineer for a check, and the answers
        technical_query_redraft.create_tables(conn)  # the administrator's "redraft on the Claude app" runs (ids and counts only)
        from . import technical_query_inbox

        technical_query_inbox.create_table(conn)  # the deadlines read from the forms, and who confirmed one (the page's inbox)
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(technical_queries)")
        }
        if "assignee_user_id" not in columns:
            conn.execute(
                "ALTER TABLE technical_queries ADD COLUMN assignee_user_id TEXT REFERENCES users(id) ON DELETE SET NULL"
            )
        for column in ("ref_key", "ref_type", "ref_number", "discipline_code", "title_short"):  # read from the subject by code
            if column not in columns:
                conn.execute(f"ALTER TABLE technical_queries ADD COLUMN {column} TEXT")
        if "needs_person" not in columns:
            conn.execute("ALTER TABLE technical_queries ADD COLUMN needs_person INTEGER NOT NULL DEFAULT 0")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_technical_queries_ref ON technical_queries(ref_key)")
        for column in (
            "routing_source",
            "attachment_context",
            "proposed_question",
            "proposed_questions",
            "proposal_note",
            "evidence_coverage",
            "attachment_reading",
            "confirmed_question",
            "confirmed_question_by",
            "confirmed_question_at",
            "edited_question",  # an engineer's own wording, saved but not confirmed (technical_query_auto)
            "evidence_question",  # the wording the current evidence was found for
            "draft_note",  # why the system wrote no draft, in plain words
            "evidence_search_version",  # the search that found the current evidence (technical_query_items.SEARCH_VERSION)
            "evidence_library",  # the contract parts and company standards held at that search (technical_query_items.library_stamp)
        ):
            if column not in columns:
                conn.execute(f"ALTER TABLE technical_queries ADD COLUMN {column} TEXT")
        attachment_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(query_attachments)")
        }
        if "scan_detail" not in attachment_columns:
            conn.execute("ALTER TABLE query_attachments ADD COLUMN scan_detail TEXT")
        if "not_contractor" not in {r[1] for r in conn.execute("PRAGMA table_info(query_test_address)")}:
            conn.execute("ALTER TABLE query_test_address ADD COLUMN not_contractor INTEGER NOT NULL DEFAULT 0")
        # filed_at / filed_by: an engineer filed the attachment into the library on purpose; split_at / split_from / bundle_checked_at: a file
        # holding many query forms and the one form cut from it (`technical_query_bundle`); from_zip: the zip a file came in (`technical_query_zip`)
        for column in ("filed_at", "filed_by", "split_at", "split_from", "bundle_checked_at", "from_zip"):
            if column not in attachment_columns:
                conn.execute(f"ALTER TABLE query_attachments ADD COLUMN {column} TEXT")
        conn.executescript(_PART_READERS)
        # a picture inside the mail body (a signature logo): never an attachment to read
        if "inline_picture" not in attachment_columns:
            conn.execute(
                "ALTER TABLE query_attachments ADD COLUMN inline_picture INTEGER NOT NULL DEFAULT 0"
            )
        evidence_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(query_evidence)")
        }
        if "attachment_checked_at" not in evidence_columns:
            conn.execute("ALTER TABLE query_evidence ADD COLUMN attachment_checked_at TEXT")
        if "item_no" not in evidence_columns:  # the numbered item of the request a passage was found for (technical_query_items)
            conn.execute("ALTER TABLE query_evidence ADD COLUMN item_no INTEGER")
        if "found_for" not in evidence_columns:  # the fingerprint of the wording that last found the passage (technical_query_auto.key)
            conn.execute("ALTER TABLE query_evidence ADD COLUMN found_for TEXT")
        if "evidence_kind" not in evidence_columns:  # NULL: a quote verbatim on a page; else what it is (EVIDENCE_AI_READING)
            conn.execute("ALTER TABLE query_evidence ADD COLUMN evidence_kind TEXT")
        if "rank_score" not in evidence_columns:
            conn.execute("ALTER TABLE query_evidence ADD COLUMN rank_score REAL")  # the reranker's own score of the passage for this question
        for column in ("match_count", "match_terms", "match_ok"):  # how many of the question's key terms the passage holds (technical_query_match)
            if column not in evidence_columns:
                conn.execute(f"ALTER TABLE query_evidence ADD COLUMN {column} INTEGER")
        # A database without the roles table has no users to grant the role to.
        has_roles = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='roles'"
        ).fetchone()
        if has_roles and conn.execute(
            "SELECT 1 FROM roles WHERE name=?", (REVIEWER_CAPABILITY,)
        ).fetchone() is None:
            conn.execute(
                "INSERT INTO roles(id,name,description,kind,created_at) VALUES (?,?,?,?,?)",
                (
                    f"role_{REVIEWER_CAPABILITY}",
                    REVIEWER_CAPABILITY,
                    REVIEWER_DESCRIPTION,
                    "capability",
                    now(),
                ),
            )
        invalidate_attachment_evidence(conn)
        message_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(query_messages)")
        }
        if "raw_storage_ref" not in message_columns:
            conn.execute("ALTER TABLE query_messages ADD COLUMN raw_storage_ref TEXT")
        if "files_checked_at" not in message_columns:  # the e-mail's files were looked at for several forms (technical_query_files)
            conn.execute("ALTER TABLE query_messages ADD COLUMN files_checked_at TEXT")
        draft_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(query_drafts)")
        }
        if "citations_json" not in draft_columns:
            conn.execute(
                "ALTER TABLE query_drafts ADD COLUMN citations_json TEXT NOT NULL DEFAULT '[]'"
            )
        if "question" not in draft_columns:  # the wording the draft answers
            conn.execute("ALTER TABLE query_drafts ADD COLUMN question TEXT")
        if "earlier_rulings_json" not in draft_columns:  # what the draft rests on besides its sources: earlier query and document ids
            conn.execute("ALTER TABLE query_drafts ADD COLUMN earlier_rulings_json TEXT NOT NULL DEFAULT '{}'")
        if "direction_json" not in draft_columns:  # who asks whom, fixed words only (`technical_query_direction`)
            conn.execute("ALTER TABLE query_drafts ADD COLUMN direction_json TEXT NOT NULL DEFAULT '{}'")
        mailbox_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(gmail_mailboxes)")
        }
        if "label_id" not in mailbox_columns:
            conn.execute("ALTER TABLE gmail_mailboxes ADD COLUMN label_id TEXT")
        if "granted_scopes" not in mailbox_columns:  # what Google said it gave; empty on an older row: read only (`gmail_auth.may_send`)
            conn.execute("ALTER TABLE gmail_mailboxes ADD COLUMN granted_scopes TEXT")
        state_columns = {row["name"] for row in conn.execute("PRAGMA table_info(gmail_oauth_states)")}
        if "sending_for" not in state_columns:  # the connected mailbox a send permission is asked for; empty: an ordinary connection
            conn.execute("ALTER TABLE gmail_oauth_states ADD COLUMN sending_for TEXT")
        send_columns = {row["name"] for row in conn.execute("PRAGMA table_info(query_sends)")}
        if "is_test" not in send_columns:  # a test copy to the own mailbox (`technical_query_send`): never an answer to the contractor
            conn.execute("ALTER TABLE query_sends ADD COLUMN is_test INTEGER NOT NULL DEFAULT 0")
        if "finished_at" not in send_columns:
            conn.execute("ALTER TABLE query_sends ADD COLUMN finished_at TEXT")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tq_assignee_status ON technical_queries(assignee_user_id,status,updated_at DESC)"
        )


def invalidate_attachment_evidence(conn, query_id: str | None = None) -> int:
    """Evidence taken from a contractor's own attachment is not an authority. Rows
    saved before that rule existed are moved to `needs_review` once; a reviewer then
    keeps or rejects each one. The row is stamped so a deliberate decision is never
    undone by a later sweep, and a row an engineer added from an attachment by hand
    is stamped when it is made."""
    marks = "SELECT DISTINCT document_id FROM query_attachments WHERE document_id IS NOT NULL"
    where = "evidence_state='verified' AND attachment_checked_at IS NULL AND document_id IN (" + marks + ")"
    args: list[Any] = [now()]
    if query_id is not None:
        where += " AND query_id=?"
        args.append(query_id)
    return conn.execute(
        "UPDATE query_evidence SET evidence_state='needs_review',attachment_checked_at=? WHERE " + where,
        args,
    ).rowcount


#: Set while a preparation NO PERSON asked for runs on this thread (`technical_query_jobs.prepare_unowned`): the words that say so. Its
#: history lines name no person as their actor, say whose read scope was used, and its preparation and draft lines carry their own
#: automatic names, so "a person worked on this query" is never read from them (review A of #2266).
AUTOMATIC: ContextVar[str | None] = ContextVar("technical_query_automatic", default=None)
AUTO_EVENTS = {"evidence_prepared": "auto_evidence_prepared", "draft_created": "auto_draft_created"}


def _approval_withdrawn(conn, query_id: str, actor_user_id: str | None, why: str) -> None:
    """A change to an approved reply's sources sets it back (status changes_requested, as before) and the approval stops counting: one
    audit row names the version it was for (`technical_query_approval.withdrawn`)."""
    changed = conn.execute(
        "UPDATE technical_queries SET status='changes_requested',updated_at=? WHERE id=? AND status='approved'",
        (now(), query_id),
    ).rowcount
    if changed:
        from . import technical_query_approval

        technical_query_approval.withdrawn(conn, query_id, actor_user_id, why)


def _event(
    conn, query_id: str, event: str, actor: str | None, detail: str | None = None
) -> None:
    automatic = AUTOMATIC.get()
    if automatic is not None:
        event, actor = AUTO_EVENTS.get(event, event), None
        detail = f"{automatic}; {detail}" if detail else automatic
    conn.execute(
        "INSERT INTO query_events(query_id, actor_user_id, event, detail, created_at) VALUES (?,?,?,?,?)",
        (query_id, actor, event, detail, now()),
    )


def passage_standing(stored: str, source: str) -> str:
    """A passage's revision standing follows its SOURCE document (F's live check, 26 Nov 2026: a kept passage stayed "unknown" after
    its source was confirmed, so no query could ever reach a draft). Superseded when either the stored standing or the source says
    so; current once the source is confirmed; else what was stored (a reviewer's own choice). One home: every reader of a query's
    evidence goes through `get`, which applies it."""
    if "superseded" in (stored, source):
        return "superseded"
    return "current" if source == "current" else (stored or "unknown")


def _source_supersession(conn, document_id: str) -> str:
    row = conn.execute(
        "SELECT superseded_by,confirmed_by,confirmed_at FROM document_classification WHERE document_id=?",
        (document_id,),
    ).fetchone()
    if row and row["superseded_by"]:
        return "superseded"
    # confirmed by a person: `confirmed_at` is set by every human confirmation (classification.set_classification) and never by a
    # suggestion; `confirmed_by` is empty when sign-in is off (builder C's walk, 26 Nov 2026: such a source could never become current)
    return "current" if row and (row["confirmed_by"] or row["confirmed_at"]) else "unknown"


def _static_check_for(conn, document_id: str) -> dict[str, Any]:
    """The honest result for a stored file: checked, or not checked when it cannot be found."""
    from pathlib import Path

    from . import attachment_safety, stored_paths

    row = conn.execute("SELECT stored_path FROM documents WHERE id=?", (document_id,)).fetchone()
    local = stored_paths.local(row["stored_path"]) if row else None
    if not local or not Path(local).is_file():
        return {"status": attachment_safety.NOT_SCANNED, "findings": []}
    with open(local, "rb") as stored:  # the check picks itself by the file's first bytes: a Word file is not read as a PDF
        return attachment_safety.check_before_library(stored)


def _source_pages(conn, document_id: str, start: int, end: int):
    return conn.execute(
        "SELECT p.page_no,p.text AS native,p.needs_ocr,o.text AS ocr_text "
        "FROM pages p LEFT JOIN page_ocr o ON o.document_id=p.document_id AND o.page_no=p.page_no "
        "WHERE p.document_id=? AND p.page_no BETWEEN ? AND ? ORDER BY p.page_no",
        (document_id, start, end),
    ).fetchall()


def _page_text(row) -> str:
    return (row["ocr_text"] or "") if row["needs_ocr"] else (row["native"] or "")


def _squash(text: str | None) -> str:
    """Collapse every run of whitespace to one space. A PDF wraps a clause across
    lines ("film\nthickness") while a stored passage reads on one line; the words and
    numbers are the same. Only layout whitespace is ignored, never a character."""
    return " ".join((text or "").split())


#: The shortest verbatim run that may stand for a passage whose whole text is not on its pages.
MIN_VERBATIM_RUN = 60


def _verbatim_quote(
    conn, document_id: str, start: int, end: int, text: str
) -> str | None:
    """The quote of a passage that stands VERBATIM on its own pages: the whole passage, else its longest run of words found there (at
    least MIN_VERBATIM_RUN characters); None when neither is on the pages. Never a word that is not on the page."""
    on = " ".join(
        _squash(_page_text(row)) for row in _source_pages(conn, document_id, start, end)
    )
    wanted = _squash(text)
    if not wanted or not on:
        return None
    if wanted in on:
        return text
    from . import technical_query_tables

    if technical_query_tables.has_rows(text):  # a table row is no run of words on its page: its cells are, each alone
        kept = technical_query_tables.on_page(text, on, lambda words: _longest_run(on, words))
        if kept:
            return kept
    run = _longest_run(on, wanted)
    if "|" not in text or not run:
        return run
    run = technical_query_tables.whole_words(run, on)
    # a part of a passage with cells never looks like the whole of it: a bidder's question read as the ruling
    return f"| {technical_query_tables.LEFT_OUT} {run} {technical_query_tables.LEFT_OUT} |" if run else None


def _longest_run(on: str, wanted: str) -> str | None:
    """The longest run of the words `wanted` that stands on the page text `on`, widened to its sentences; None below MIN_VERBATIM_RUN."""
    from .technical_query_match import whole_sentences

    words, best, i = wanted.split(" "), "", 0
    while i < len(words):
        j, run = i + 1, ""
        while j <= len(words) and " ".join(words[i:j]) in on:
            run, j = " ".join(words[i:j]), j + 1
        best = run if len(run) > len(best) else best
        i += max(1, len(run.split(" ")) // 2) if run else 1
    return whole_sentences(on, best) if len(best) >= MIN_VERBATIM_RUN else None


def _quote_on_pages(conn, document_id: str, start: int, end: int, quote: str, *, rows: bool = False) -> bool:
    """`rows`: a passage the app itself kept with its table rows is checked cell by cell; a quote a person types is not."""
    wanted = _squash(quote)
    if not wanted:
        return False
    # read ACROSS the passage's own pages: a passage running from one page onto the next is on its pages, never "not found"
    from . import technical_query_tables

    texts = [_page_text(row) for row in _source_pages(conn, document_id, start, end)]
    # a quote kept before the page was read with its pictured clause numbers stands on the page without them
    for read in (texts, [without(t) for t in texts]):
        pages = " ".join(_squash(t) for t in read)
        if wanted in pages or (rows and technical_query_tables.still_on_page(quote, pages)):
            return True
    return False


def quote_span(conn, document_id: str, start: int | None, end: int | None, quote: str | None) -> tuple[int | None, int | None]:
    """The pages the quote check actually matched: the page the quote's first word is on and the page its last word is on, found in
    the same squashed text across the passage's pages that `_quote_on_pages` reads. A quote that runs from page N onto page N+1 gives
    (N, N+1); one that sits wholly on N+1 gives (N+1, N+1). The stored pages are returned when the quote is not found by that exact
    reading (nothing is guessed) or the passage is one page."""
    if start is None or end is None or end <= start:
        return start, end
    wanted = _squash(quote)
    if not wanted:
        return start, end
    read = [(row["page_no"], _page_text(row)) for row in _source_pages(conn, document_id, start, end)]
    if wanted not in " ".join(_squash(t) for _, t in read):
        read = [(no, without(t)) for no, t in read]  # as `_quote_on_pages`
    joined, bounds = "", []  # bounds: (first offset of the page's text, page number)
    for no, text in read:
        bounds.append((len(joined), no))
        joined += _squash(text) + " "
    # on word boundaries, as the quote check reads it ("10 bar at inlet" is not in "110 bar at inlet")
    edge_l = r"(?<![A-Za-z0-9])" if wanted[0].isalnum() else ""
    edge_r = r"(?![A-Za-z0-9])" if wanted[-1].isalnum() else ""
    found = re.search(edge_l + re.escape(wanted) + edge_r, joined)
    if found is None:
        return start, end
    at = found.start()

    def page_at(offset: int) -> int:
        return [p for first, p in bounds if first <= offset][-1]

    return page_at(at), page_at(at + len(wanted) - 1)


def pages_words(first: int | None, last: int | None = None) -> str:
    """"page 12" or "pages 12-13": where a quote stands, from the pages the quote check matched."""
    if first is None:
        return "page unknown"
    return f"pages {first}-{last}" if last is not None and last > first else f"page {first}"


def _reading_still_there(conn, document_id: str, page, quote: str) -> bool:
    """Are the words of an AI-reading quote (after its label line) still in the document's CURRENT stored reading of that page?"""
    from . import part_search

    body = quote.split("\n", 1)[1].strip() if "\n" in quote else quote.strip()
    return bool(body) and any(
        h.get("page_no") == page and body in str(h.get("text") or "")
        for h in part_search.readings_of(conn, document_id, {document_id}, full=True)
    )


def validate_send_evidence(
    item: dict[str, Any], allowed_document_ids: frozenset[str], unrestricted: bool
) -> None:
    """Check that approved source quotes remain readable and unreplaced."""
    with connect() as conn:
        for evidence in item.get("evidence", []):
            document_id = evidence["document_id"]
            if evidence.get("evidence_state") in UNRESOLVED_EVIDENCE_STATES:
                raise ValueError(
                    unresolved_evidence_message(evidence["evidence_state"], "sending")
                )
            if not unrestricted and document_id not in allowed_document_ids:
                raise PermissionError("source document access changed after approval")
            if (
                evidence["supersession_state"] == "superseded"
                or _source_supersession(conn, document_id) == "superseded"
            ):
                raise ValueError("a cited source has been superseded since approval")
            quote = evidence["exact_quote"]
            if evidence.get("evidence_kind") == EVIDENCE_AI_READING:
                # an AI's reading of a picture is not on a page's text: it may go once the engineer has approved the draft, provided
                # its words are still in the document's CURRENT stored reading of that page (the label stays with it)
                if not _reading_still_there(conn, document_id, evidence["page_start"], quote):
                    raise ValueError("a cited AI reading of a picture has changed or is no longer stored, so its quote cannot be checked")
                continue
            if not _quote_on_pages(
                conn, document_id, evidence["page_start"], evidence["page_end"], quote, rows=True
            ):
                raise ValueError("a cited quote is no longer on its recorded page")


def _insert_attachments(
    conn, message_id: str, attachments: list[dict[str, Any]]
) -> None:
    for attachment in attachments:
        conn.execute(
            "INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,sha256,storage_ref,created_at,inline_picture)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (
                str(uuid.uuid4()),
                message_id,
                attachment["filename"],
                attachment["media_type"],
                attachment["size_bytes"],
                attachment.get("sha256"),
                attachment.get("storage_ref"),
                now(),
                1 if attachment.get("inline_picture") else 0,
            ),
        )


def _visible_where(
    user_id: str | None, is_admin: bool, unrestricted: bool
) -> tuple[str, list[Any]]:
    if unrestricted or is_admin:
        return "", []
    if user_id is None:
        return " WHERE 1 = 0", []
    return " WHERE (owner_user_id = ? OR assignee_user_id = ?)", [user_id, user_id]


#: Whose view of the OTHER queries an earlier-ruling lookup uses when narrower than the caller's (`rulings_as`): {"user_id", "is_admin"}.
_RULINGS_VIEWER: ContextVar[dict | None] = ContextVar("tq_rulings_viewer", default=None)


@contextlib.contextmanager
def rulings_as(viewer: dict | None):
    """Earlier rulings looked up, inside this block, only among the queries `viewer` may see too (the redraft on the Claude app: the
    query's assigned engineer; review A of #2329, round 2). None: the caller's own view, as always."""
    token = _RULINGS_VIEWER.set(viewer)
    try:
        yield
    finally:
        _RULINGS_VIEWER.reset(token)


def rulings_visible(user_id: str | None, is_admin: bool, unrestricted: bool) -> tuple[str, list[Any]]:
    """The query filter of an earlier-ruling lookup: the caller's own view, narrowed to `rulings_as`'s viewer when one is set (the
    narrower of the two, never wider: an administrator sees every query, so the viewer's view is the intersection)."""
    viewer = _RULINGS_VIEWER.get()
    if viewer is None:
        return _visible_where(user_id, is_admin, unrestricted)
    if not (unrestricted or is_admin):  # the caller is narrower already: both filters
        where, args = _visible_where(user_id, is_admin, unrestricted)
        theirs, their_args = _visible_where(viewer.get("user_id"), bool(viewer.get("is_admin")), False)
        if not theirs:
            return where, args
        return where + " AND" + theirs.replace(" WHERE", "", 1), args + their_args
    return _visible_where(viewer.get("user_id"), bool(viewer.get("is_admin")), False)


def _filtered_where(
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    *,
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
) -> tuple[str, list[Any]]:
    where, args = _visible_where(user_id, is_admin, unrestricted)
    filters = (
        ("status = ?", status),
        ("contractor_name = ?", contractor),
        ("department = ?", department),
        ("assignee_user_id = ?", assignee_user_id),
        ("received_at >= ?", received_from),
        ("received_at <= ?", received_to),
        ("ref_type = ?", ref_type.upper() if ref_type else None),
        ("discipline_code = ?", discipline.upper() if discipline else None),
        ("ref_number = ?", str(int(number)) if number and str(number).strip().isdigit() else None),
        ("needs_person = ?", None if needs_person is None else int(needs_person)),
    )
    for clause, value in filters:
        if value is not None:
            where += " AND " if where else " WHERE "
            where += clause
            args.append(value)
    if evidence_state is not None:
        where += " AND " if where else " WHERE "
        where += "EXISTS (SELECT 1 FROM query_evidence e WHERE e.query_id=technical_queries.id AND e.evidence_state=?)"
        args.append(evidence_state)
    return where, args


class NotJoined(ValueError):
    """The message was not added: the query it belongs to is not free to take it (`import_message(join_if=...)`)."""


def _sender(written: str) -> str:
    """The address in a "From" line; the whole line where none is written in it."""
    address = parseaddr(written)[1]
    return (address if "@" in address else written).strip().casefold()


def import_message(
    data: dict[str, Any],
    actor_user_id: str | None,
    is_admin: bool = False,
    unrestricted: bool = False,
    join_if: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """`join_if`: a query (one "?", the query's id) that must find a row before the message joins a query already there; else `NotJoined`."""
    if data.get("provider") not in {"synthetic", "gmail", "microsoft_graph", "manual", "library"}:
        raise ValueError("unknown message provider")
    received = data.get("received_at") or now()
    mailbox_id = data.get("mailbox_id") or ""
    qid, mid = str(uuid.uuid4()), str(uuid.uuid4())
    with connect() as conn:
        existing = conn.execute(
            "SELECT query_id FROM query_messages WHERE provider=? AND mailbox_id IS ? AND provider_message_id=?",
            (data["provider"], mailbox_id, data["provider_message_id"]),
        ).fetchone()
        if existing:
            visible = get(existing["query_id"], actor_user_id, is_admin, unrestricted)
            if visible is None:
                raise PermissionError("technical query is not visible to this user")
            return visible, True
        # A new provider message on the same thread is a follow-up, not a new
        # query. The provider message id remains unique, so retries still
        # collapse to the duplicate branch above.
        thread = data.get("provider_thread_id")
        threaded = None
        from . import technical_query_subject

        ref = None if technical_query_subject.is_range(data.get("subject")) else technical_query_subject.parse(data.get("subject"))
        if ref and ref["prefixed"]:  # the full number in the subject IS the query's identity: a forward or a reply with the same reference joins the same query, in the same mailbox only, or a query the library opened for that number (2 Dec 2026)
            same = conn.execute(
                "SELECT q.id FROM technical_queries q WHERE q.ref_key=? AND (EXISTS (SELECT 1 FROM query_messages m WHERE m.query_id=q.id AND m.mailbox_id IS ?)"
                " OR NOT EXISTS (SELECT 1 FROM query_messages m WHERE m.query_id=q.id AND m.provider<>'library')) "
                "ORDER BY q.created_at LIMIT 1",
                (ref["reference"], mailbox_id),
            ).fetchone()
            if same:
                threaded = {"query_id": same["id"], "from_address": data["from_address"]}
        if thread and not threaded:
            threaded = conn.execute(
                "SELECT query_id,from_address FROM query_messages WHERE provider=? AND mailbox_id IS ? AND provider_thread_id=? ORDER BY received_at LIMIT 1",
                (data["provider"], mailbox_id, thread),
            ).fetchone()
            # the address decides, not the name written beside it (E10, 28 Dec 2026: a correction became a query of its own, unsaid on the first)
            if threaded and _sender(threaded["from_address"]) != _sender(data["from_address"]):
                threaded = None
            if threaded and ref and ref["prefixed"]:  # sent as an answer in another query's thread: its own full number says it is another query
                known = conn.execute("SELECT ref_key FROM technical_queries WHERE id=?", (threaded["query_id"],)).fetchone()[0]
                if known and known != ref["reference"]:
                    threaded = None
        if threaded:
            visible = get(threaded["query_id"], actor_user_id, is_admin, unrestricted) if join_if else {}
            if visible is None:
                raise PermissionError("technical query is not visible to this user")
            if join_if:  # asked and joined in one step (nothing below commits): a person's work meanwhile keeps the query as it is
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute(join_if, (threaded["query_id"],)).fetchone() is None:
                    raise NotJoined("a person has worked on this query")
            if actor_user_id:  # a query the library opened has no owner: the first person whose mail or entry joins it owns it
                conn.execute(
                    "UPDATE technical_queries SET owner_user_id=? WHERE id=? AND owner_user_id IS NULL AND NOT EXISTS"
                    " (SELECT 1 FROM query_messages m WHERE m.query_id=technical_queries.id AND m.provider<>'library')",
                    (actor_user_id, threaded["query_id"]),
                )
            visible = visible or get(threaded["query_id"], actor_user_id, is_admin, unrestricted)
            if visible is None:
                raise PermissionError("technical query is not visible to this user")
            conn.execute(
                "INSERT INTO query_messages(id,query_id,provider,mailbox_id,provider_message_id,provider_thread_id,internet_message_id,from_address,to_addresses,cc_addresses,subject,body,sent_at,received_at,raw_message_hash,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    mid,
                    threaded["query_id"],
                    data["provider"],
                    mailbox_id,
                    data["provider_message_id"],
                    thread,
                    data.get("internet_message_id"),
                    data["from_address"],
                    json.dumps(data.get("to_addresses", [])),
                    json.dumps(data.get("cc_addresses", [])),
                    data["subject"],
                    data["body"],
                    data.get("sent_at"),
                    received,
                    data.get("raw_message_hash"),
                    now(),
                ),
            )
            conn.execute(
                "UPDATE query_messages SET raw_storage_ref=? WHERE id=?",
                (data.get("raw_storage_ref"), mid),
            )
            _insert_attachments(conn, mid, data.get("attachments", []))
            from . import technical_query_approval

            # a thank-you or a reminder leaves a reply that is being made, waits for its engineer or is approved as it is; one that went out is looked at
            idle = data["provider"] != "library" and technical_query_follow_up.adds_nothing(conn, mid)
            was_approved = technical_query_approval.approved_in_store(conn, threaded["query_id"])
            reopened = conn.execute(
                "UPDATE technical_queries SET status='triage',resolved_at=NULL,resolution_reason=NULL,updated_at=? "
                "WHERE id=? AND status NOT IN ('received','triage','cancelled') AND NOT (? AND status IN ('drafting','awaiting_review','changes_requested','approved'))",
                (now(), threaded["query_id"], int(idle)),
            ).rowcount
            if reopened and was_approved:  # a follow-up mail reopened an approved reply: the approval stops counting, said in the audit
                technical_query_approval.withdrawn(conn, threaded["query_id"], actor_user_id, "follow_up_received")
            _event(
                conn,
                threaded["query_id"],
                "follow_up_received",
                actor_user_id,
                "provider thread matched" if not idle else "it only thanks or asks for the answer: nothing was started again",
            )
            return get(
                threaded["query_id"], actor_user_id, is_admin, unrestricted
            ) or {}, False
        from . import technical_query_routing

        # the codes in the number first (contractor, discipline), then the sender's address / domain rule
        contractor, department, routed_by = technical_query_routing.routed(
            conn, data, data.get("contractor_name"), data.get("department"), _routed
        )
        conn.execute(
            "INSERT INTO technical_queries(id,owner_user_id,contractor_name,department,routing_source,subject,extracted_question,status,priority,received_at,created_at,updated_at,ref_key,ref_type,ref_number,discipline_code,title_short,needs_person) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                qid,
                actor_user_id,
                contractor,
                department,
                routed_by,
                data["subject"],
                data.get("question"),
                "received",
                data.get("priority", "normal"),
                received,
                now(),
                now(),
                ref["reference"] if ref and ref["prefixed"] else None,  # a bare number is not an identity: no key, so nothing can join it
                ref["type"] if ref else None,
                ref["number"] if ref else None,
                ref["discipline"] if ref else None,
                ref["title"] if ref else None,
                0 if ref and ref["prefixed"] else 1,  # no number, or a bare one, in the subject: kept, and flagged for a person; never dropped
            ),
        )
        conn.execute(
            "INSERT INTO query_messages(id,query_id,provider,mailbox_id,provider_message_id,provider_thread_id,internet_message_id,from_address,to_addresses,cc_addresses,subject,body,sent_at,received_at,raw_message_hash,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                mid,
                qid,
                data["provider"],
                mailbox_id,
                data["provider_message_id"],
                data.get("provider_thread_id"),
                data.get("internet_message_id"),
                data["from_address"],
                json.dumps(data.get("to_addresses", [])),
                json.dumps(data.get("cc_addresses", [])),
                data["subject"],
                data["body"],
                data.get("sent_at"),
                received,
                data.get("raw_message_hash"),
                now(),
            ),
        )
        conn.execute(
            "UPDATE query_messages SET raw_storage_ref=? WHERE id=?",
            (data.get("raw_storage_ref"), mid),
        )
        _insert_attachments(conn, mid, data.get("attachments", []))
        _event(conn, qid, "received", actor_user_id, "provider message imported")
    return get(qid, actor_user_id, is_admin, unrestricted) or {}, False


def list_queries(
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    status: str | None = None,
    *,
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
) -> list[dict[str, Any]]:
    where, args = _filtered_where(
        user_id,
        is_admin,
        unrestricted,
        status=status,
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
    from . import technical_query_approval, technical_query_jobs

    with connect() as conn:
        rows = [
            {**dict(row), "contractor_code": contractor_code_of(row["subject"])}
            for row in conn.execute(
                "SELECT * FROM technical_queries" + where + " ORDER BY updated_at DESC",
                args,
            ).fetchall()
        ]
        waiting = technical_query_jobs.waiting_on_person(conn, rows)
        by = {
            r["query_id"]: "person" if not (r["model"] or "").strip() else "old" if technical_query_approval.working_notes(dict(r)) else "claude" if "claude" in r["model"].lower() else "local"
            for r in conn.execute("SELECT query_id, model, prompt_version, earlier_rulings_json, CASE WHEN instr(answer, '" + technical_query_approval.WORKING_NOTE + "') THEN answer END AS answer FROM query_drafts d WHERE version=(SELECT MAX(version) FROM query_drafts WHERE query_id=d.query_id)")
        }
    # "drafting" with nothing queued or running and the system's part done: the screens say it waits for a person (stored status kept)
    return [{**row, "waiting_on_person": row["id"] in waiting, "reply_by": by.get(row["id"])} for row in rows]


def contractor_code_of(subject: str | None) -> str | None:
    """The contractor CODE printed in the query's reference number ("<project>-<contractor>-<company>-<TYPE>-<n>"), or None. Shown when
    no rule names the contractor yet, so the queue says which code to name instead of "not set" (lead-4, 26 Nov 2026: all 33 said
    "contractor not set" while 32 carried the code). A code read from the number, never a guessed name; it fills no field."""
    from .technical_query_subject import parse

    return (parse(subject) or {}).get("contractor_code")


def metrics(
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    *,
    contractor: str | None = None,
    department: str | None = None,
    assignee_user_id: str | None = None,
    received_from: str | None = None,
    received_to: str | None = None,
    evidence_state: str | None = None,
) -> dict[str, int]:
    where, args = _filtered_where(
        user_id,
        is_admin,
        unrestricted,
        contractor=contractor,
        department=department,
        assignee_user_id=assignee_user_id,
        received_from=received_from,
        received_to=received_to,
        evidence_state=evidence_state,
    )
    with connect() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS count FROM technical_queries"
            + where
            + " GROUP BY status",
            args,
        ).fetchall()
    result = dict.fromkeys(STATUSES, 0)
    result.update({row["status"]: row["count"] for row in rows})
    result["total"] = sum(result.values())
    # LATE (owner's E5, 26 Nov 2026: in, waiting, late, done): an open query whose due date has passed, and how many open ones have a
    # due date at all (the boundary of "late"; a query with none is never called late)
    marks = ",".join("?" for _ in CLOSED_STATUSES)
    with connect() as conn:
        due = conn.execute(
            # an empty due date is no due date (NULLIF); the day is UTC on both sides (date('now'), the screen's toISOString), so
            # between 00:00 and 05:00 PKT a query due "yesterday" by the clock in Karachi is not late yet: consistent, said here
            "SELECT COUNT(NULLIF(due_at,'')) AS with_due,"
            " SUM(CASE WHEN NULLIF(due_at,'') IS NOT NULL AND substr(due_at,1,10) < date('now') THEN 1 ELSE 0 END) AS late"
            " FROM technical_queries" + where + (" AND " if where else " WHERE ") + f"status NOT IN ({marks})",
            (*args, *CLOSED_STATUSES),
        ).fetchone()
    result["open_with_due_date"] = int(due["with_due"] or 0)
    result["overdue"] = int(due["late"] or 0)
    return result


def assign_query(
    query_id: str,
    assignee_user_id: str,
    actor_user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
) -> dict[str, Any] | None:
    if not (is_admin or unrestricted):
        raise PermissionError("an administrator is required to assign a query")
    with connect() as conn:
        if (
            conn.execute(
                "SELECT 1 FROM technical_queries WHERE id=?", (query_id,)
            ).fetchone()
            is None
        ):
            return None
        if (
            conn.execute(
                "SELECT 1 FROM users WHERE id=? AND is_active=1", (assignee_user_id,)
            ).fetchone()
            is None
        ):
            raise ValueError("assignee does not exist or is inactive")
        conn.execute(
            "UPDATE technical_queries SET assignee_user_id=?,updated_at=? WHERE id=?",
            (assignee_user_id, now(), query_id),
        )
        _event(
            conn, query_id, "assigned", actor_user_id, f"assignee={assignee_user_id}"
        )
    return get(query_id, actor_user_id, is_admin, unrestricted)


def triage_query(
    query_id: str,
    contractor_name: str | None,
    department: str | None,
    priority: str,
    due_at: str | None,
    actor_user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
) -> dict[str, Any] | None:
    if not (is_admin or unrestricted):
        raise PermissionError("an administrator is required to triage a query")
    if priority not in {"low", "normal", "high", "urgent"}:
        raise ValueError("invalid priority")
    if due_at:
        try:
            datetime.fromisoformat(due_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("due date must be an ISO date or timestamp") from exc
    with connect() as conn:
        current = conn.execute(
            "SELECT status FROM technical_queries WHERE id=?", (query_id,)
        ).fetchone()
        if current is None:
            return None
        if current["status"] in {"duplicate", "cancelled"}:
            raise ValueError("this query cannot be triaged in its current state")
        status = "triage" if current["status"] == "received" else current["status"]
        conn.execute(
            "UPDATE technical_queries SET contractor_name=?,department=?,routing_source='manual',priority=?,due_at=?,status=?,updated_at=? WHERE id=?",
            (contractor_name, department, priority, due_at, status, now(), query_id),
        )
        _event(
            conn,
            query_id,
            "triaged",
            actor_user_id,
            json.dumps(
                {
                    "contractor_name": contractor_name,
                    "department": department,
                    "priority": priority,
                    "due_at": due_at,
                }
            ),
        )
    return get(query_id, actor_user_id, is_admin, unrestricted)


def reply_version(query_id: str, user_id: str | None, is_admin: bool, unrestricted: bool) -> int | None:
    """The newest reply's version (0: no reply yet); None when this person may not see the query. One small read (`get` builds it all)."""
    where, args = _visible_where(user_id, is_admin, unrestricted)
    with connect() as conn:
        row = conn.execute("SELECT id FROM technical_queries" + (where + " AND " if where else " WHERE ") + "id = ?", [*args, query_id]).fetchone()
        if row is None:
            return None
        return int(conn.execute("SELECT COALESCE(MAX(version), 0) FROM query_drafts WHERE query_id=?", (query_id,)).fetchone()[0])


def get(
    query_id: str, user_id: str | None, is_admin: bool, unrestricted: bool
) -> dict[str, Any] | None:
    where, args = _visible_where(user_id, is_admin, unrestricted)
    where += " AND " if where else " WHERE "
    where += "id = ?"
    args.append(query_id)
    with connect() as conn:
        row = conn.execute("SELECT * FROM technical_queries" + where, args).fetchone()
        if not row:
            return None
        result = dict(row)
        from .technical_query_subject import display_number

        result["ref_display"] = display_number(result)  # the number as the screen and the letter both write it
        try:
            result["attachment_context"] = json.loads(
                result.get("attachment_context") or "[]"
            )
        except ValueError:
            result["attachment_context"] = []
        from . import technical_query_company_words

        # an older query's pages were stored with COMPANY's own words: nothing that works on the query reads them
        stored_pages = result["attachment_context"]
        result["attachment_context"] = technical_query_company_words.context(stored_pages, result.get("ref_key"))
        for name, empty in (("proposed_questions", []), ("evidence_coverage", None), ("attachment_reading", [])):
            try:
                result[name] = json.loads(result.get(name) or "null") or empty
            except ValueError:
                result[name] = empty
        # said on a query prepared before this rule too, and of the pictures, which are read after the pages (a scan may have no page text at all)
        told = {str(r.get("line")) for r in result["attachment_reading"]}
        lines = [*technical_query_company_words.said_of(stored_pages, [], result.get("ref_key")), *technical_query_company_words.pictures_left_out(query_id)]
        result["attachment_reading"] += [{"filename": "", "pages_read": 0, "page_count": None, "line": line} for line in lines if line not in told]
        from . import technical_query_jobs

        result["evidence_job"] = technical_query_jobs.latest(conn, query_id)
        result["waiting_on_person"] = query_id in technical_query_jobs.waiting_on_person(conn, [result])
        result["messages"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM query_messages WHERE query_id=? ORDER BY received_at, rowid",
                (query_id,),
            )
        ]
        from .technical_query_mail import page_bodies, shown_question

        from .technical_query_word_import import is_review_mail, reviews_sent

        reviewed = reviews_sent(conn, query_id)
        bodies = page_bodies([m.get("body") for m in result["messages"]])
        for message, (main, folded) in zip(result["messages"], bodies, strict=True):
            # the message itself and, folded on the page, its signature, notices and the earlier mail already shown above (stored body unchanged)
            message["body_main"], message["body_folded"] = main, folded
            message["to_addresses"], message["cc_addresses"] = (
                json.loads(message["to_addresses"] or "[]"),
                json.loads(message["cc_addresses"] or "[]"),
            )
            if message.get("is_inbound", 1) in (0, False):
                message["internal_review"] = is_review_mail(message, reviewed)
            message["attachments"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT a.*,d.status AS document_status FROM query_attachments a "
                    "LEFT JOIN documents d ON d.id=a.document_id WHERE a.message_id=?",
                    (message["id"],),
                )
            ]
            for attachment in message["attachments"]:
                if attachment.get("split_at"):  # a file of many forms: listed, never read here (the query's own form is beside it)
                    attachment.update(split_document_id=attachment["document_id"], document_id=None, document_status=None, parse_status="split")
                elif attachment["document_status"] == "ready":
                    attachment["parse_status"] = "ready"
                elif attachment["document_status"] in {"failed", "stored_not_indexed", "stopped"}:
                    # "stopped": a person stopped its reading; the screen says so, never "not read yet"
                    attachment["parse_status"] = attachment["document_status"]
        # the email's question by the CURRENT rules, never an older stored copy
        result.update(shown_question(result))
        result["drafts"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM query_drafts WHERE query_id=? ORDER BY version",
                (query_id,),
            )
        ]
        result["evidence"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM query_evidence WHERE query_id=? ORDER BY (rank_score IS NULL), rank_score DESC, created_at",
                (query_id,),
            )
        ]
        from . import technical_query_contracts as _tqc

        # which source each passage comes from (owner, 26 Nov 2026)
        sources = _tqc.sources_of(conn, {row["document_id"] for row in result["evidence"]})
        for row in result["evidence"]:
            row["source_kind"], row["source_name"] = sources[str(row["document_id"])]
            # the pages the quote check matched (a quote may run onto the next page, or sit wholly on it), read now, never stored
            row["quote_page_start"], row["quote_page_end"] = quote_span(
                conn, row["document_id"], row.get("page_start"), row.get("page_end"), row.get("exact_quote")
            )
            row["pages_label"] = pages_words(row["quote_page_start"], row["quote_page_end"])
        from . import evidence_authority as _ea

        # what each source IS (owner, 2 Dec 2026, corrective action 2): a contract requirement, a standard, an approved COMPANY
        # reply, the contractor's own proposal, unapproved correspondence or an AI reading, from recorded facts only
        for row, cls in zip(result["evidence"], _ea.of_passages(result["evidence"], conn), strict=True):
            row["authority"], row["authority_words"] = cls, _ea.words(cls)
        # the standing follows the source document, read now
        for row in result["evidence"]:
            row["supersession_state"] = passage_standing(
                row["supersession_state"], _source_supersession(conn, row["document_id"])
            )
        # two revisions of one contract part both held (live read of 22 Dec 2026): the newest ranked first, an older one listed after
        # the rest with a plain "older revision" mark, a copy whose order is not known said so (stored facts only; read now)
        from . import technical_query_revisions as _rev

        if result["evidence"]:
            held = {d for (d,) in rows_at_once(conn, "SELECT document_id FROM document_classification WHERE document_role='CONTRACT_DOCUMENT'")}
            result["evidence"] = _rev.ranked(result["evidence"], _rev.standings(conn, held | {r["document_id"] for r in result["evidence"]}))
            for row in result["evidence"]:  # said beside the source's name, where every screen and file already shows it
                if row.get("revision_words"):
                    row["source_name"] = f"{row.get('source_name') or ''} ({row['revision_words']})".strip()
        from . import technical_query_auto as _auto

        now_key = _auto.key(_auto.working(result)[0])
        for row in result["evidence"]:  # found for the wording the system works from now (an older wording's finds fold away)
            row["for_current_question"] = now_key is not None and row.get("found_for") == now_key  # no wording: nothing is "for" it
        for draft in result["drafts"]:
            draft["system"] = bool(draft.get("model"))  # written by a model, not typed by an engineer
            # who wrote it, from its own record, in the one wording reviews and chat use (`technical_query_writer`, `model_words`)
            from . import technical_query_writer

            draft["written_by"] = technical_query_writer.written_by(draft)
            # the reply in two layers: the clean letter and, team only, the evidence of each of its sentences (technical_query_letter)
            from . import technical_query_letter

            letter = technical_query_letter.split(draft, result["evidence"])
            if letter is not None:
                try:
                    marks = json.loads(draft.get("unresolved_json") or "[]")
                except (TypeError, ValueError):
                    marks = []
                letter["checks"] = technical_query_letter.checks(marks)
                # who asks whom, the frame the reply was written in, for the draft's header (`technical_query_direction`)
                letter["direction"] = _direction.words(_direction.stored(draft.get("direction_json")))
                from . import technical_query_run_notes

                technical_query_run_notes.beside_numbers(letter, draft)
            draft["letter"] = letter
        _mark_draft_currency(result["drafts"], _auto.working(result)[0])
        result["decisions"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM query_decisions WHERE query_id=? ORDER BY created_at",
                (query_id,),
            )
        ]
        result["sends"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM query_sends WHERE query_id=? ORDER BY created_at",
                (query_id,),
            )
        ]
        for send in result["sends"]:
            send["to_addresses"] = json.loads(send["to_addresses"] or "[]")
            send["cc_addresses"] = json.loads(send["cc_addresses"] or "[]")
        result["events"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM query_events WHERE query_id=? ORDER BY id", (query_id,)
            )
        ]
        result["attachment_reading"] += [{"filename": "", "pages_read": 0, "page_count": None, "line": line} for line in technical_query_unread.lines(conn, result)]
        result["question_changed"] = bool(result["drafts"] and result["drafts"][-1].get("for_earlier_wording"))
        result["package_mail"] = technical_query_follow_up.package_mail(conn, query_id)
        result["mail_cut"] = technical_query_unread.mail_cut(conn, query_id)
        result["files_missing"] = technical_query_unread.files_missing(conn, query_id)
        in_mail = set(technical_query_unread.sketches(conn, query_id))
        for attachment in (a for m in result["messages"] for a in m["attachments"]):
            attachment["picture_not_read"] = bool(attachment.get("inline_picture")) and attachment["filename"] in in_mail
        from . import technical_query_refs

        # another query the request NAMES (a CFC / TQ number), looked up with the caller's own visibility (technical_query_refs)
        seen_where, seen_args = _visible_where(user_id, is_admin, unrestricted)
        result["cross_refs"] = technical_query_refs.cross_refs(conn, result, seen_where, seen_args)
    result["ready"] = _auto.ready(result)  # question, evidence and draft: there, refreshing, and made for the current wording
    result["item_sources"] = item_source_counts(result)  # read now, beside `ready` (whose shape is fixed)
    return result


def earlier_wording(draft: dict[str, Any], question: str) -> bool | None:
    """The reply was written for a different wording than the one the system works from now; None when either is not known."""
    wrote_for = (draft.get("question") or "").strip()
    # a corrected Word reply was checked against the contractor's form itself, not against the question the app read out of it
    loaded = str(draft.get("prompt_version") or "").startswith("word-import-")
    return (wrote_for != question.strip() and not loaded) if (wrote_for and question.strip()) else None


def _mark_draft_currency(drafts: list[dict[str, Any]], question: str) -> None:
    """READ-ONLY fields on each draft (computed now, nothing stored): only the newest draft is the current reply. `is_current` is true for
    the newest one alone; `replaced_by_newer` for every older one; `for_earlier_wording` when the draft was written for a different wording
    than the one the system works from now (None when the draft carries no wording: unknown is never called earlier)."""
    for index, draft in enumerate(drafts):
        draft["is_current"] = index == len(drafts) - 1
        draft["replaced_by_newer"] = index < len(drafts) - 1
        draft["for_earlier_wording"] = earlier_wording(draft, question)


def item_source_counts(item: dict[str, Any]) -> dict[str, Any] | None:
    """How many of the numbered request items have a kept source, counted from the stored sources of the CURRENT wording (read now).
    None when the request has fewer than two numbered items or no source carries an item number: nothing is then claimed."""
    from . import technical_query_auto as _auto

    items = _auto.items_of_question(_auto.working(item)[0])
    if len(items) < 2:
        return None
    rows = [e for e in item.get("evidence", []) if e.get("for_current_question") and isinstance(e.get("item_no"), int)]
    if not rows:
        return None
    numbers = range(1, len(items) + 1)
    return {
        "items": len(items),
        "with_kept_source": sum(1 for n in numbers if any(e["item_no"] == n and e["evidence_state"] == "verified" for e in rows)),
        "with_found_source": sum(1 for n in numbers if any(e["item_no"] == n and e["evidence_state"] != "rejected" for e in rows)),
    }


def add_evidence(
    query_id: str,
    document_id: str,
    exact_quote: str,
    page_start: int | None,
    page_end: int | None,
    locator: str | None,
    allowed_document_ids: frozenset[str],
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    actor_user_id: str | None,
    *,
    found_for: str | None = None,
) -> dict[str, Any] | None:
    """`found_for`: found by code for this wording, not chosen by a person: it is only proposed until the approval keeps it."""
    current = get(query_id, user_id, is_admin, unrestricted)
    if current is None:
        return None
    if current["status"] in {
        "send_pending",
        "sent",
        "awaiting_confirmation",
        "resolved",
    }:
        raise ValueError("sent query evidence is locked; import a follow-up first")
    if not unrestricted and document_id not in allowed_document_ids:
        raise PermissionError("source document is not readable")
    quote = exact_quote.strip()
    if not quote:
        raise ValueError("exact_quote is required")
    if page_start is None or page_end is None or page_end < page_start:
        raise ValueError("a valid source page range is required")
    with connect() as conn:
        if not _quote_on_pages(conn, document_id, page_start, page_end, quote):
            raise ValueError("exact_quote was not found in the selected source")
        evidence_id = str(uuid.uuid4())
        import hashlib

        conn.execute(
            "INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,locator,exact_quote,quote_hash,supersession_state,created_at,attachment_checked_at,evidence_state,found_for) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                evidence_id,
                query_id,
                document_id,
                page_start,
                page_end,
                locator,
                quote,
                hashlib.sha256(quote.encode()).hexdigest(),
                _source_supersession(conn, document_id),
                now(),
                None if found_for else now(),  # chosen by a person, so it is not swept as an automatic find
                "proposed" if found_for else "verified",
                found_for,
            ),
        )
        if found_for and conn.execute("SELECT 1 FROM technical_queries WHERE id=? AND status='approved'", (query_id,)).fetchone():
            raise ValueError("this reply was approved in the meantime: code adds no source to it")  # nothing is kept, the approval stands
        _approval_withdrawn(conn, query_id, actor_user_id, "evidence_added")
        _event(
            conn,
            query_id,
            "evidence_added",
            actor_user_id,
            f"evidence={evidence_id};document={document_id}",
        )
    return get(query_id, user_id, is_admin, unrestricted)


def reconcile_send(
    query_id: str,
    send_id: str,
    outcome: str,
    provider_message_id: str | None,
    comment: str,
    actor_user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
) -> dict[str, Any] | None:
    if not (is_admin or unrestricted):
        raise PermissionError("an administrator is required to reconcile a send")
    if outcome not in {"sent", "not_sent"} or not comment.strip():
        raise ValueError("a confirmed outcome and explanation are required")
    if outcome == "sent" and not provider_message_id:
        raise ValueError("the provider message id is required for a confirmed send")
    with connect() as conn:
        row = conn.execute(
            "SELECT state,is_test,created_at FROM query_sends WHERE id=? AND query_id=?",
            (send_id, query_id),
        ).fetchone()
        if row is None:
            return None
        from .technical_query_send import _state

        if _state(row) != "uncertain":  # a press that never finished counts as one
            raise ValueError("only an uncertain send can be reconciled")
        conn.execute(
            "UPDATE query_sends SET state=?,provider_message_id=?,error=NULL WHERE id=?",
            (
                "sent" if outcome == "sent" else "confirmed_not_sent",
                provider_message_id,
                send_id,
            ),
        )
        if not row["is_test"]:  # a test copy to the own mailbox answers nobody: the query's status stays
            conn.execute(
                "UPDATE technical_queries SET status=?,updated_at=? WHERE id=?",
                ("sent" if outcome == "sent" else "approved", now(), query_id),
            )
        _event(
            conn,
            query_id,
            "send_reconciled",
            actor_user_id,
            f"outcome={outcome};send={send_id};comment={comment.strip()[:500]}",
        )
    return get(query_id, actor_user_id, is_admin, unrestricted)


def update_evidence(
    query_id: str,
    evidence_id: str,
    evidence_state: str,
    supersession_state: str,
    conflict_group: str | None,
    actor_user_id: str | None,
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    *,
    reviewer: bool = False,
) -> dict[str, Any] | None:
    return update_evidence_many(
        query_id, [(evidence_id, evidence_state, supersession_state, conflict_group)], actor_user_id, user_id, is_admin, unrestricted, reviewer=reviewer
    )


def update_evidence_many(
    query_id: str,
    decisions: Sequence[tuple[str, str, str, str | None]],
    actor_user_id: str | None,
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    *,
    reviewer: bool = False,
) -> dict[str, Any] | None:
    """A person's decisions on sources of one query (id, state, supersession, conflict group), saved together or not at all: approving a
    reply with 74 sources took a minute when each was its own request (25 Dec 2026). None: the query or one of the sources is not there."""
    _require_reviewer(reviewer, unrestricted, "change evidence")
    for _id, evidence_state, supersession_state, _group in decisions:
        if evidence_state not in EVIDENCE_STATES:
            raise ValueError("unknown evidence state")
        if supersession_state not in {"current", "superseded", "unknown"}:
            raise ValueError("unknown supersession state")
    current = get(query_id, user_id, is_admin, unrestricted)
    if current is None:
        return None
    if current["status"] in {
        "send_pending",
        "sent",
        "awaiting_confirmation",
        "resolved",
    }:
        raise ValueError("sent query evidence is locked; import a follow-up first")
    with connect() as conn:
        held = {r["id"]: r["document_id"] for r in conn.execute("SELECT id, document_id FROM query_evidence WHERE query_id=?", (query_id,))}
        if any(evidence_id not in held for evidence_id, *_rest in decisions):
            return None
        for evidence_id, evidence_state, supersession_state, conflict_group in decisions:
            supersession_state = passage_standing(  # the source's own standing wins over a stale one sent back by the screen
                supersession_state, _source_supersession(conn, held[evidence_id])
            )
            conn.execute(
                "UPDATE query_evidence SET evidence_state=?,supersession_state=?,conflict_group=? WHERE id=?",
                (evidence_state, supersession_state, conflict_group, evidence_id),
            )
            _approval_withdrawn(conn, query_id, actor_user_id, "evidence_classified")
            _event(
                conn,
                query_id,
                "evidence_classified",
                actor_user_id,
                f"evidence={evidence_id};state={evidence_state};supersession={supersession_state}",
            )
    return get(query_id, user_id, is_admin, unrestricted)


_ATTACHMENT_MARK = "\n\n[Attachment "
MAX_PROPOSED_QUESTION = 12_000
#: Pages of each attachment read for questions: every page up to this many (lead-4, 26 Nov 2026: 5 left 36 of 72 pages of the found-
#: question attachments unread; the longest held is 41 pages). Past it the screen says which pages were not read and why (completeness).
ATTACHMENT_PAGES_READ = 60
NOT_READ_WHY = "the reading stops at {n} pages per attachment"
CUT_MARK = "… The rest of the question is in the email files."
MAX_CONFIRMED_QUESTION = 5_000


def unfiled_attachment_ids(conn) -> frozenset[str]:
    """The FLAG: documents that arrived as a technical-query attachment and that nobody has filed into the library. They are kept out of
    library search, Chat, the review picker and every automatic Claude-approval route (the scope of every request leaves them out:
    `access.scope_for_user`), until an engineer files one on purpose with a role (`file_into_library`). Reads only: with the feature never
    switched on there is no table and the answer is empty."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='query_attachments'").fetchone() is None:
        return frozenset()
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(query_attachments)")}
    if "filed_at" not in columns:
        return frozenset(r["document_id"] for r in conn.execute("SELECT DISTINCT document_id FROM query_attachments WHERE document_id IS NOT NULL"))
    return frozenset(
        r["document_id"]
        for r in conn.execute(
            "SELECT DISTINCT document_id FROM query_attachments WHERE document_id IS NOT NULL AND document_id NOT IN "
            "(SELECT document_id FROM query_attachments WHERE document_id IS NOT NULL AND filed_at IS NOT NULL)"
        )
    )


def mark_filed(conn, document_id: str, user_id: str | None) -> None:
    conn.execute(
        "UPDATE query_attachments SET filed_at=?, filed_by=? WHERE document_id=? AND filed_at IS NULL", (now(), user_id, document_id)
    )


def file_into_library(document_id: str, role: str, user_id: str | None) -> bool:
    """File an unfiled attachment document into the library on purpose, with a role (an engineer's act). The role goes through the one
    `classification.set_role`, which brings the ordinary hooks (extraction, the approval check of the role) with it. False when the
    document is not an unfiled technical-query attachment."""
    from . import classification

    with connect() as conn:
        if document_id not in unfiled_attachment_ids(conn):
            return False
    if role:
        classification.set_role(document_id, role)
    with connect() as conn:
        mark_filed(conn, document_id, user_id)
    from . import claude_auto_approve

    claude_auto_approve.on_upload(document_id)  # now an ordinary library document: the approval routes look at it by its role
    return True


def file_if_unfiled_attachment(document_id: str, scope, role: str | None) -> bool:
    """An ORDINARY UPLOAD of a file already held as an unfiled technical-query attachment FILES it (the person uploaded it on purpose): the
    filing is stamped, and the role the uploader chose (if any) is set through `classification.set_role`. Only for a person who may read
    that attachment (a stranger is told "awaiting grant", as for any held document they may not read). True when it was filed now."""
    if not scope.may_read_attachment(document_id) or scope.may_read(document_id):
        return False
    return file_into_library(document_id, role or "", scope.user_id)


def query_attachment_document_ids(conn) -> frozenset[str]:
    """Every document that arrived as a query attachment, from any query. A
    contractor's attachment is context for its own query, never an authority for
    anyone's answer, so none of them is searched as evidence."""
    return frozenset(
        row["document_id"]
        for row in conn.execute(
            "SELECT DISTINCT document_id FROM query_attachments WHERE document_id IS NOT NULL"
        )
    )


NOT_SEARCHED = (
    "Nothing was searched for: no question was proposed. "
    "Read the attachment text, write the question and confirm it."
)


def original_email_question(saved: str | None) -> str:
    """The email's own question. Older rows stored the email question and the
    attachment text joined under "[Attachment ...]" labels; only the first part is
    the email's."""
    text = (saved or "").strip()
    cut = text.find(_ATTACHMENT_MARK)
    if cut >= 0:
        return text[:cut].strip()
    if text.startswith("[Attachment "):
        return ""
    return text


def propose_question(email_question: str, proposals: list[dict[str, Any]] | None = None, about: str | None = None) -> str:
    """The wording evidence is searched for until an engineer confirms one, and the ONE home of what the page shows as the proposed ask
    (builder C's screen reads it as `ready.question`): the email's own question, then the questions the model found in the attachment that
    the email does not already say, each once and numbered on its own line, every one kept (none is cut: a missed request is the worst
    fault). When the email asks nothing, a lead-in makes the list read as a question (owner, 26 Nov 2026 21:29, item 2): "About <the
    query's title>, the contractor asks for the following:". No attachment page is copied in bulk (F4), and no label or file name. It is a
    proposal, not an answer to anything."""
    from .technical_query_questions import (
        _CONTAINED_MIN,
        _item_key,
        fold,
        joined_already,
    )

    own = (email_question or "").strip()
    extra: list[tuple[str, bool]] = []  # (words, is a lead-in line): a lead-in is shown unnumbered above the items it introduces
    for p in fold(proposals or []):  # a request wholly inside another is shown once, as the longer (#2329, round 5)
        q = (p.get("question") or "").strip()
        k = _item_key(q)
        # each request once: one the e-mail already says, or one listed already (equal, or inside a longer copy), is not listed again
        # (live read of 22 Dec 2026: three items listed twice as six)
        if q and k and not joined_already(q, [own]) and not any(
                k == _item_key(e) or (len(k) >= _CONTAINED_MIN and joined_already(q, [e])) for e, _ in extra):  # whole words (#2329 r5)
            extra.append((q, bool(p.get("lead"))))
    while extra and extra[-1][1]:  # a lead-in with nothing after it introduces nothing: it is a request after all
        extra[-1] = (extra[-1][0], False)
        break
    lead = own
    if extra and not lead:
        if extra[0][1]:  # the form's own lead-in says it better than a made-up one
            lead = extra.pop(0)[0]
        else:
            from .technical_query_about import only_a_number

            title = re.sub(r"^\s*((fw|fwd|re)\s*:\s*)+", "", (about or "").strip(), flags=re.IGNORECASE).strip()
            title = "" if only_a_number(title) else title  # "About TQ-00012 - 90000-ABC-TQ-00012.pdf, ..." says nothing
            lead = f"About {title}, the contractor asks for the following:" if title else "The contractor asks for the following:"
    lines = [lead] if lead else []
    n = 0
    for q, is_lead in extra:
        if is_lead:  # after a blank line, so it never reads as the wrapped end of the item above it
            lines += ["", q]
        else:
            n += 1
            lines.append(q if re.match(rf"{n}[.)]\s", q) else f"{n}. {q}")  # the form's own number, when it is the same, stands once
    text = "\n".join(lines)
    if len(text) > MAX_PROPOSED_QUESTION:
        from .technical_query_items import cut_whole_words

        text = cut_whole_words(text, MAX_PROPOSED_QUESTION, CUT_MARK)
    return text


def confirm_question(
    query_id: str,
    question: str,
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    actor_user_id: str | None,
    *,
    reviewer: bool = False,
) -> dict[str, Any] | None:
    _require_reviewer(reviewer, unrestricted, "confirm a question")
    current = get(query_id, user_id, is_admin, unrestricted)
    if current is None:
        return None
    # awaiting review too: a model wrote the draft before anyone confirmed (technical_query_auto); confirming another wording refreshes it
    if current["status"] not in {"received", "triage", "drafting", "changes_requested", "awaiting_review"}:
        raise ValueError("the question cannot be confirmed in the current query state")
    text = question.strip()
    if not text:
        raise ValueError("the confirmed question cannot be empty")
    if len(text) > MAX_CONFIRMED_QUESTION:
        raise ValueError(
            f"the confirmed question is longer than {MAX_CONFIRMED_QUESTION} characters"
        )
    with connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET confirmed_question=?,confirmed_question_by=?,"
            "confirmed_question_at=?,updated_at=? WHERE id=?",
            (text, actor_user_id, now(), now(), query_id),
        )
        _event(conn, query_id, "question_confirmed", actor_user_id, f"chars={len(text)}")
    return get(query_id, user_id, is_admin, unrestricted)


def _matched_clause(conn, passage: dict, quote: str, terms: list[str]) -> str | None:
    """The heading above the passage's sentence holding the most of the question's key terms, when that sentence is not the passage's
    first (the passage spans clauses); None otherwise."""
    from . import technical_query_match

    start, document_id = passage.get("page_start"), passage.get("document_id")
    if not start or not document_id:
        return None
    end = max(start, passage.get("page_end") or start)
    on = "\n".join(_page_text(r) for r in _source_pages(conn, document_id, start, end))
    if item := technical_query_match.table_item(terms or [], passage.get("text") or ""):
        return item  # a numbered table: the row holding the matched words (run 9, Q7)
    # the whole passage first (a short quote may hold none of the matched words), then the quote
    for text in (passage.get("text") or "", quote):
        best = technical_query_match.best_sentence(terms or [], text)
        if best and not _squash(text).startswith(_squash(best)):
            if found := technical_query_match.heading_above(on, best):
                return found
    return None


def _titled(conn, passage: dict, locator: str | None) -> str | None:
    """A bare clause number ("7.5") as its titled heading from the passage's own pages ("7.5 Invented Coating"), when they hold one."""
    from . import technical_query_match

    bare = locator and re.fullmatch(r"\d+(\.\d+)*\.?", locator.strip())
    if not bare or not passage.get("page_start"):
        return locator
    start = passage["page_start"]
    end = max(start, passage.get("page_end") or start)
    pages = _source_pages(conn, passage["document_id"], start, end)
    on = "\n".join(_page_text(r) for r in pages)
    return technical_query_match.titled(locator.strip().rstrip("."), on) or locator


def _locator_of(
    conn, passage: dict, quote: str, terms: list[str] | None = None
) -> str | None:
    """The clause a passage answers under: the heading above the passage's sentence holding the most of the question's key terms (a passage
    may span several clauses), else the heading the passage starts under ("6.1 Painting", from the search's own heading or the stored page
    text); None when none is found."""
    from . import technical_query_match

    start = passage.get("page_start")
    document_id = passage.get("document_id")
    if not start or not document_id:
        return None
    found = _matched_clause(conn, passage, quote, terms or [])
    if found:  # the matched words sit further in: their own clause
        return found
    rows = {
        r["page_no"]: _page_text(r)
        for r in _source_pages(conn, document_id, max(1, start - 1), start)
    }
    return technical_query_match.locator_for(
        rows.get(start, ""),
        rows.get(start - 1) if start > 1 else None,
        quote,
        passage.get("context") or passage.get("section"),
    )


def prepare_evidence(
    query_id: str,
    allowed_document_ids: frozenset[str],
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    actor_user_id: str | None,
    *,
    progress=None,
    keep_question: bool = False,
    on_question=None,
) -> dict[str, Any] | None:
    """Extract a conservative question and prepare evidence without generating an answer. `keep_question`: only the search is done again, for
    the question as it stands: no AI reads the form again. `on_question()` is
    called once the question is stored and before the search, so a reply that opens the papers itself need not wait for it. `progress(done, total, label)` is told how far
    each of the two long steps has got (the technical-query job shows it)."""
    current = get(query_id, user_id, is_admin, unrestricted)
    if current is None:
        return None
    if current["status"] not in {"received", "triage", "drafting", "changes_requested"}:
        raise ValueError("evidence cannot be prepared in the current query state")
    with connect() as conn:
        invalidate_attachment_evidence(conn, query_id)
        technical_query_unread.read_by_code(conn, query_id)  # the words of text boxes and notes: before the reply, not after it
    from .technical_query_mail import shown_question

    # the attachments of EVERY mail the contractor sent, oldest first, each paper once (lead-4, 26 Nov 2026: a paper sent with a later
    # mail of the thread was never read); our own replies' attachments are not the contractor's query
    attachments_in: list[dict[str, Any]] = []
    from . import technical_query_material

    with connect() as conn:  # a benchmark: the attachments of every inbound mail after the first are held out (none in normal use)
        held_messages = technical_query_material.held_out_message_ids(conn, query_id)
    first_docs = {
        attachment.get("document_id")
        for message_row in current.get("messages") or []
        if message_row.get("is_inbound", 1) not in (0, False) and str(message_row.get("id")) not in held_messages
        for attachment in message_row.get("attachments", [])
        if attachment.get("document_id")
    }
    held_attachments: set[str] = set()
    for message_row in current.get("messages") or []:
        if message_row.get("is_inbound", 1) in (0, False):
            continue
        if str(message_row.get("id")) in held_messages:
            held_attachments |= {
                str(attachment.get("document_id") or attachment.get("id"))
                for attachment in message_row.get("attachments", [])
                if attachment.get("document_id") not in first_docs or not attachment.get("document_id")
            }
            continue
        for attachment in message_row.get("attachments", []):
            if not any(seen.get("document_id") and seen.get("document_id") == attachment.get("document_id") for seen in attachments_in):
                attachments_in.append(attachment)
    # the email's question by the CURRENT rules: never its headers, people lists, signatures, notices or an older stored copy
    email_question = shown_question({**current, "messages": [m for m in current.get("messages") or [] if str(m.get("id")) not in held_messages]})["extracted_question_main"]
    attachment_ids = {
        attachment["document_id"]
        for message_row in current.get("messages", [])
        for attachment in message_row.get("attachments", [])
        if attachment.get("document_id")
        and (unrestricted or attachment["document_id"] in allowed_document_ids)
    }
    context: list[dict[str, Any]] = []
    page_docs: list[str] = []
    reading: list[dict[str, Any]] = []
    with connect() as conn:
        for attachment in attachments_in:
            document_id = attachment.get("document_id")
            if (
                not document_id
                or document_id not in attachment_ids
                or attachment.get("document_status") != "ready"
                or attachment.get("scan_status") == "static_check_flagged"
            ):
                continue
            page_rows = _source_pages(conn, document_id, 1, ATTACHMENT_PAGES_READ)
            total = conn.execute("SELECT page_count FROM documents WHERE id=?", (document_id,)).fetchone()
            total_pages = int((total["page_count"] if total else 0) or 0)
            read_to = min(ATTACHMENT_PAGES_READ, total_pages or ATTACHMENT_PAGES_READ)
            blank = [int(page["page_no"]) for page in page_rows if not _page_text(page).strip()]
            reading.append(
                {
                    "filename": attachment["filename"],
                    "pages_read": read_to - len(blank),
                    "page_count": total_pages or None,
                    "line": f"{attachment['filename']}: pages 1 to {read_to}"
                    + (f" of {total_pages}" if total_pages else "")
                    + (f", but no word could be read on {technical_query_unread.pages(blank)}: empty, or a scan not read" if blank else " read")
                    + (
                        f"; pages {read_to + 1} to {total_pages} were not read: " + NOT_READ_WHY.format(n=ATTACHMENT_PAGES_READ)
                        if total_pages > read_to
                        else ""
                    )
                    + ".",
                }
            )
            for page in page_rows:
                text = _page_text(page).strip()
                if text:
                    context.append(
                        {
                            "filename": attachment["filename"],
                            "page": page["page_no"],
                            "text": text,
                        }
                    )
                    page_docs.append(document_id)  # declared to the send gate when the page is read; never stored with the page
    if held_attachments:  # counted as held out by the benchmark, never as unreadable
        reading.append(
            {
                "filename": "",
                "pages_read": 0,
                "page_count": None,
                "line": f"{len(held_attachments)} attachment(s) of later e-mails were not read: the benchmark holds out "
                "every e-mail received after the query's first one.",
            }
        )
    from . import technical_query_company_words, technical_query_questions

    # COMPANY's own words leave here, once: the question, the sources and the reply are all worked out from what the contractor wrote
    own_words = technical_query_company_words.said_of(context, [m.get("body") for m in current.get("messages") or []], current.get("ref_key"))
    context = technical_query_company_words.context(context, current.get("ref_key"))
    pages_sent = technical_query_questions.asking([{**c, "document_id": d} for c, d in zip(context, page_docs, strict=True)], current.get("ref_key"))
    asked_in = technical_query_questions.asking(context, current.get("ref_key"))  # the same pages, as they are stored
    stored = None
    if keep_question:
        with connect() as conn:
            stored = conn.execute("SELECT proposed_question, proposed_questions, proposal_note FROM technical_queries WHERE id=?", (query_id,)).fetchone()
        proposals, proposal_note = json.loads(stored["proposed_questions"] or "[]"), stored["proposal_note"] or ""
    else:
        to_ask, _unsure = technical_query_company_words.for_the_app(pages_sent, current.get("ref_key"))
        technical_query_questions.record_consent(query_id, to_ask, actor_user_id or user_id)  # before anything goes to the Claude app
        proposals, proposal_note = technical_query_questions.from_pages(to_ask, progress)
    reading += [{"filename": "", "pages_read": 0, "page_count": None, "line": line} for line in own_words]
    # a question read from fewer pages of the form than ask something, or short beside its request section, is said on the query
    # (live read of 22 Dec 2026: the real ask was on page 2)
    reading += [*technical_query_questions.reading_notes(asked_in, proposals), *technical_query_questions.not_asked_in(context, asked_in)]
    # when the mail asks nothing, the attached form's own question field: never the mail's introduction (lead-4, 26 Nov 2026)
    fallback = "" if proposals else technical_query_questions.form_question(asked_in)
    from . import technical_query_wording

    proposal = propose_question(email_question or fallback, technical_query_wording.settled(proposals, asked_in),
                                technical_query_questions.topic(current.get("title_short") or current.get("subject"), context))
    if stored is not None and stored["proposed_question"]:
        proposal = stored["proposed_question"]
    # An engineer's confirmed wording, else their own saved wording, else the proposal, is what evidence is found for
    # (technical_query_auto.working: confirming is never needed first; owner, 26 Nov 2026 21:36)
    question = current.get("confirmed_question") or current.get("edited_question") or proposal
    from .technical_query_auto import key as _wording_key

    found_for = _wording_key(question)
    # no question but an attachment: what was read, the pages not read and why nothing was proposed are stored for the engineer to write
    # the question; nothing is searched for (lead-4, 26 Nov 2026: the mail's introduction is never searched for instead)
    if not question and not attachments_in:
        raise ValueError("the query contains no extractable question")
    if on_question and question:
        _store_question(query_id, email_question, context, proposal, proposals, proposal_note, reading)
        on_question()
    # The query's own attachments are context, never an authority, so they are never searched: every CONTRACT the caller may read is
    # searched on its own (dense + rerank), and the coverage is stored beside the passages.
    from . import correspondence_store, technical_query_contracts, technical_query_match

    with connect() as conn:
        attachment_documents = query_attachment_document_ids(conn)
        own_answer = correspondence_store.benchmark_out_ids(  # a benchmark: never the tested answer, never a later reply
            conn, current.get("ref_key"), current.get("ref_type"), current.get("ref_number")
        )
    allowed = frozenset(allowed_document_ids) - attachment_documents - own_answer
    from . import technical_query_items, technical_query_revisions

    with connect() as conn:  # an older copy of a contract part whose newer revision is held is not searched
        allowed = allowed - technical_query_revisions.older_copies(conn, allowed, question)
        library = technical_query_items.library_stamp(conn)  # what is held as the search begins
    cut = question[:MAX_PROPOSED_QUESTION]
    # the form's own citations (its reference lines: part and clause) are looked up first (owner's fault 4)
    form_texts = [c["text"] for c in context]
    field = (  # a request of many numbered items: each item is also searched on its own (technical_query_items)
        technical_query_items.search(cut, allowed, progress, form_texts)
        if question
        else {"coverage": {"line": NOT_SEARCHED}}
    )
    coverage = field["coverage"]
    hits = field.get("hits") or []
    # THE DOCUMENTS THE QUERY NAMES by their numbers (a drawing, a calculation, a design basis) are searched first and listed right
    # after the form's own clause citations (technical_query_named; goal 17)
    if question:
        from . import technical_query_named as named_docs

        named_item = {**current, "proposed_question": proposal, "attachment_context": context}
        with connect() as conn:
            named = named_docs.readable_named(conn, named_item, allowed, attachment_documents, unrestricted=unrestricted)
        named_hits = named_docs.search(cut, named)
        hits = named_docs.first(hits, named_hits)
        coverage["line"] = (coverage.get("line") or "") + named_docs.coverage_line(
            named, named_hits, named_docs.numbers_in(named_docs.query_texts(named_item)))
        coverage["named_documents"] = len(named)
        # then the project's own design documents on the subject (FEED, design basis, specifications held as such)
        with connect() as conn:
            design = named_docs.design_ids(conn, named_item, allowed, attachment_documents)
        design_hits = named_docs.design_search(cut, design, frozenset(named))
        hits = named_docs.with_design(hits, design_hits)
        coverage["line"] = (coverage.get("line") or "") + named_docs.design_line(design, design_hits)
    terms = technical_query_match.key_terms(question)
    scores: list[dict] = []
    # earlier rulings: the library replies to the queries the request names and to the same subject, and the earlier query records
    # (technical_query_rulings: the person's own reach, a benchmark's hold-out); searched before the write below holds the database
    from . import technical_query_rulings

    rulings = None
    if question:
        with connect() as conn:
            rulings = technical_query_rulings.find(conn, {**current, "proposed_question": proposal, "attachment_context": context}, allowed,
                                                   unrestricted=unrestricted,
                                                   visible=rulings_visible(user_id, is_admin, unrestricted),
                                                   attachment_documents=attachment_documents)  # fmt: skip
    if not (on_question and question):  # stored already; the wording may have been renewed since
        _store_question(query_id, email_question, context, proposal, proposals, proposal_note, reading)
    with connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET evidence_coverage=?,evidence_question=?,evidence_search_version=?,evidence_library=?,updated_at=? WHERE id=?",
            (
                json.dumps(coverage),
                question or None,
                str(technical_query_items.SEARCH_VERSION),
                library,
                now(),
                query_id,
            ),
        )
        listed = 0  # the best LISTED passages that stand on their pages are listed (from the fair-share pool of MAX_PASSAGES)
        for passage in hits:  # the cited clauses first (never held back), then the fair-share pool of MAX_PASSAGES
            if not passage.get("item") and technical_query_contracts.held_back(hits, listed, passage):
                break
            quote = (passage.get("text") or "").strip()
            if not quote:
                continue
            if passage.get("page_start") is None or passage.get("page_end") is None:
                continue
            if (
                not unrestricted
                and passage.get("document_id") not in allowed_document_ids
            ):
                continue
            if passage.get("document_id") in attachment_documents:
                # A contractor's attachment is context, not an authority for any answer.
                continue
            stored = store_found(conn, query_id, passage, terms=terms, found_for=found_for)
            if stored is None or stored.get("turned_down"):
                continue
            listed += 1
            scores.append(stored["score"])
        if rulings is not None:  # earlier rulings (found before this write): the library replies kept as proposed sources
            kept = technical_query_rulings.store(conn, query_id, rulings, question)
            coverage["rulings"] = {"library_replies": kept, "records": len(rulings.records), "not_held": len(rulings.not_held)}
        coverage.update(technical_query_match.coverage_of(terms, scores))  # counts, as information only
        note = technical_query_contracts.floor_note(hits, listed)
        coverage["line"] = (coverage.get("line") or "") + note
        top = max((h.get("rerank_score") for h in hits if h.get("rerank_score") is not None), default=None)
        coverage["top_rerank_score"] = None if top is None else round(float(top), 3)  # the best passage's own reranker score, a plain number
        conn.execute("UPDATE technical_queries SET evidence_coverage=? WHERE id=?", (json.dumps(coverage), query_id))
        _event(
            conn,
            query_id,
            "evidence_prepared",
            actor_user_id,
            f"passages={len(hits)}; {coverage['line']}",
        )
    return get(query_id, user_id, is_admin, unrestricted)


def _store_question(query_id: str, email_question: str, context: list, proposal: str, proposals: list, proposal_note: str, reading: list) -> None:
    """What the contractor asks, as read from the mail and its papers."""
    with connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET extracted_question=?,attachment_context=?,proposed_question=?,proposed_questions=?,proposal_note=?,attachment_reading=?,"
            "status=CASE WHEN status IN ('received','triage','drafting','changes_requested') THEN 'drafting' ELSE status END,updated_at=? WHERE id=?",
            (email_question or None, json.dumps(context), proposal, json.dumps(proposals), proposal_note or None, json.dumps(reading), now(), query_id),
        )


def store_found(conn, query_id: str, passage: dict[str, Any], *, terms: list[str], found_for: str | None,
                refresh: bool = True) -> dict[str, Any] | None:  # fmt: skip
    """Keep one FOUND passage as a proposed source of the query (the evidence job, and the investigation through the connected Claude
    app: `technical_query_agent`): its quote is what stands VERBATIM on its pages (the whole passage, else its longest verbatim run of
    words), located at the clause holding the matched words; a passage already kept for this query is updated, never copied.
    `refresh=False` (the investigation) leaves a passage already kept for the query exactly as it is (its score, item, wording).
    Returns {"evidence_id", "score", "quote"}, or None when nothing of it stands on its pages. The caller checks read access."""
    import hashlib

    from . import technical_query_cited, technical_query_entries, technical_query_match, technical_query_tables

    # a passage of a clarification record is kept WHOLE, with COMPANY's answer (live read of 22 Dec 2026: a passage cut before the answer
    # made the bidder's request read as the ruling)
    passage = technical_query_tables.joined(conn, technical_query_entries.widened(conn, passage))
    quote = _verbatim_quote(conn, passage["document_id"], passage["page_start"], passage["page_end"], (passage.get("text") or "").strip())
    longer = technical_query_cited.run_on(conn, passage) if quote and not passage.get("one_page") else passage  # `one_page`: given as that page alone
    if quote and longer is not passage:  # with the rest of its clause, only where nothing that was kept without it is lost
        whole = _verbatim_quote(conn, longer["document_id"], longer["page_start"], longer["page_end"], longer["text"].strip())
        if whole and len(_squash(whole)) > len(_squash(quote)) and _squash(quote) in _squash(whole):
            passage, quote = longer, whole
    if not quote:
        return None
    sc = technical_query_match.score(terms, quote)
    # the clause holding the matched words wins over the clause the search named for the passage's start (review of evidence run 5: Q1)
    locator = (  # a cited clause's passage is located at the cited clause
        (passage.get("cited") and passage.get("locator")) or _matched_clause(conn, passage, quote, terms)
        or passage.get("locator")
        or _locator_of(conn, passage, quote, terms)
    )
    locator = _titled(conn, passage, locator)  # never a bare "7.5" when its page names the clause (review of update 14)
    quote_hash = hashlib.sha256(quote.encode()).hexdigest()
    _begin_write(conn)
    with _STORE_LOCK:  # two runs storing the same passage at once store it once (review A of b6afb313)
        return _store_row(conn, query_id, passage, quote, quote_hash, sc, locator, found_for, refresh)


#: The evidence kind of a quote that is an AI's reading of a picture, not words on a page (6 Dec 2026): never stored or shown as
#: verbatim page text; a reply that cites one says it is an AI reading, to be checked, and it never decides a COMPANY position alone.
EVIDENCE_AI_READING = "AI reading of the picture"
#: The fewest words of a reading that may be kept as a quote (a word or two proves nothing).
MIN_READING_WORDS = 4


def store_reading(conn, query_id: str, passage: dict[str, Any], *, terms: list[str], found_for: str | None) -> dict[str, Any] | None:
    """Keep one piece of an AI's reading of a picture as a proposed source of the query, as a quote of THE READING (evidence_kind
    `EVIDENCE_AI_READING`), never as page text. The piece must be words of the document's CURRENT stored reading of that page (a
    passage a model made up is refused); the caller checks read access. Returns {"evidence_id", "score", "quote"}, or None."""
    import hashlib

    from . import technical_query_match

    doc, page = passage.get("document_id"), passage.get("page_start")
    text = (passage.get("text") or "").strip()
    if not doc or page is None or not text:
        return None
    body = text.split("\n", 1)[1].strip() if "\n" in text else text  # the piece after its label line
    if len(body.split()) < MIN_READING_WORDS or not _reading_still_there(conn, doc, page, text):
        return None
    sc = technical_query_match.score(terms, text)
    quote_hash = hashlib.sha256(text.encode()).hexdigest()
    _begin_write(conn)
    with _STORE_LOCK:
        return _store_row(conn, query_id, {**passage, "page_end": passage.get("page_end", page)}, text, quote_hash, sc, None,
                          found_for, False, kind=EVIDENCE_AI_READING)


#: One writer at a time decides "known or new" for a found passage, so the same passage is never inserted twice.
_STORE_LOCK = __import__("threading").Lock()


def _begin_write(conn) -> None:
    """The database's write turn is taken BEFORE `_STORE_LOCK`, always in this order. The other way round two queries prepared side by
    side waited for each other: one held `_STORE_LOCK` and waited for the database, the other held the database and waited for
    `_STORE_LOCK`, until the database gave up after 30 seconds and a whole look-through was lost (22 Dec 2026)."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")




def _store_row(conn, query_id: str, passage: dict[str, Any], quote: str, quote_hash: str, sc: dict, locator, found_for, refresh: bool,
               kind: str | None = None):
    known = conn.execute(
        "SELECT id,supersession_state FROM query_evidence WHERE query_id=? AND document_id=? AND quote_hash=? AND page_start IS ? "
        "AND page_end IS ?",
        (query_id, passage["document_id"], quote_hash, passage.get("page_start"), passage.get("page_end")),
    ).fetchone()
    other = None if known else document_copies.kept_from_a_copy(conn, query_id, passage["document_id"], quote_hash)
    if other and other["evidence_state"] == "rejected":  # a person turned these words down in the paper's other file
        return {"evidence_id": other["id"], "score": sc, "quote": quote, "other_file": True, "turned_down": True}
    known = known or other  # the same words of the same paper, kept from its other file: one source, never two
    where = {"other_file": True} if other else {}
    if known and not refresh:
        return {"evidence_id": known["id"], "score": sc, "quote": quote, **where}
    if known:
        # Preparing again must not stack up copies of the same passage, but the source's standing may have changed since the row was
        # made: a newly superseded source is always recorded; "unknown" becomes "current" once an engineer has confirmed the document.
        standing = _source_supersession(conn, other["document_id"] if other else passage["document_id"])
        if standing == "superseded" or (known["supersession_state"] == "unknown" and standing == "current"):
            conn.execute("UPDATE query_evidence SET supersession_state=? WHERE id=?", (standing, known["id"]))
        conn.execute(  # the match for THIS question and a locator when there was none; never an overwrite of a locator
            "UPDATE query_evidence SET match_count=?,match_terms=?,match_ok=?,rank_score=?,locator=COALESCE(locator,?),found_for=?,item_no=? WHERE id=?",
            (sc["count"], sc["terms"], int(sc["matches"]), passage.get("rerank_score"), locator, found_for, passage.get("item"), known["id"]),
        )
        return {"evidence_id": known["id"], "score": sc, "quote": quote, **where}
    evidence_id = str(uuid.uuid4())
    inserted = conn.execute(  # one statement that inserts only when no row of this passage exists yet (never a second copy)
        "INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,locator,exact_quote,quote_hash,evidence_state,supersession_state,created_at,match_count,match_terms,match_ok,rank_score,found_for,item_no,evidence_kind) "
        "SELECT ?,?,?,?,?,?,?,?,'proposed',?,?,?,?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM query_evidence WHERE query_id=? AND document_id=? "
        "AND quote_hash=? AND page_start IS ? AND page_end IS ?)",
        (evidence_id, query_id, passage["document_id"], passage.get("page_start"), passage.get("page_end"), locator, quote, quote_hash,
         _source_supersession(conn, passage["document_id"]), now(), sc["count"], sc["terms"], int(sc["matches"]),
         passage.get("rerank_score"), found_for, passage.get("item"), kind,
         query_id, passage["document_id"], quote_hash, passage.get("page_start"), passage.get("page_end")),
    ).rowcount  # fmt: skip
    if not inserted:
        row = conn.execute("SELECT id FROM query_evidence WHERE query_id=? AND document_id=? AND quote_hash=? AND page_start IS ? "
                           "AND page_end IS ?", (query_id, passage["document_id"], quote_hash, passage.get("page_start"),
                                                 passage.get("page_end"))).fetchone()  # fmt: skip
        evidence_id = row["id"]
    return {"evidence_id": evidence_id, "score": sc, "quote": quote}


#: Said to an engineer who saves words typed beside a reply that is no longer the newest.
NEWER_REPLY = "A newer reply was saved while you were typing. Your words are still in the box and nothing is lost: read the newer reply first, then save again."


def add_draft(
    query_id: str,
    answer: str,
    assumptions: list[str],
    unresolved: list[str],
    actor_user_id: str | None,
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    *,
    citations: list[dict[str, Any]] | None = None,
    model: str | None = None,
    prompt_version: str | None = None,
    question: str | None = None,
    earlier_rulings: dict[str, list[str]] | None = None,
    direction: dict[str, Any] | None = None,
    checked_from: str | None = None,
    from_word=None,
    based_on: str | None = None,
) -> dict[str, Any] | None:
    """`from_word`: called as (conn, draft id) in the same write, by `technical_query_word_import` only: the reply is a corrected Word file, which may
    replace a reply that awaits approval. `checked_from`: the reply this version is, with one sentence checked by an engineer (`technical_query_checked`): written only while
    that reply is still the latest and awaits approval. `earlier_rulings`: what the draft rests on besides its sources, ids only (`technical_query_rulings.refs_of`): the earlier query
    records and the documents their replies cite; a viewer who may not see each is not shown the draft (`api._safe_item`).
    `based_on`: the reply an engineer had before them while typing; a newer one saved meanwhile is never covered unseen.
    `direction`: who asks whom, the frame the draft was written in (`technical_query_direction`; fixed words only)."""
    current = get(query_id, user_id, is_admin, unrestricted)
    if current is None:
        return None
    # an engineer's OWN typed reply (no model) may also replace a reply that awaits approval (lead-4, 27 Nov 2026): it becomes the new
    # version awaiting approval, the old one stays in the history and the event names it; approving is unchanged
    typed_under_review = current["status"] == "awaiting_review" and model is None
    checked = checked_from is not None and current["status"] == "awaiting_review"
    loaded = from_word is not None and current["status"] == "awaiting_review"
    if current["status"] not in {"received", "triage", "drafting", "changes_requested"} and not typed_under_review and not checked and not loaded:
        raise ValueError("a draft cannot be added in the current query state")
    if from_word is None and model is None:
        from .technical_query_word_import import EDIT_IN_WORD, is_import

        if is_import((current.get("drafts") or [None])[-1]):
            raise ValueError(EDIT_IN_WORD)
    if citations is None and model is None:
        citations = carried_citations(current, answer)
    if from_word is None and model is None and checked_from is None:  # an engineer's edit never clears a point nobody settled
        from .technical_query_checked import AI_COST, CHECKED, EDITED, kept_through_edit

        kept = kept_through_edit((current.get("drafts") or [None])[-1], answer)
        unresolved = [m for m in unresolved if not m.startswith((CHECKED, AI_COST, EDITED))]  # the app's own records are never typed in
        unresolved = [*unresolved, *(m for m in kept if m not in unresolved)]
    if question is None:  # the wording the draft answers: the one the system works from now
        from .technical_query_auto import working

        question = working(current)[0] or None
    with connect() as conn:
        if checked_from is not None:
            conn.execute("UPDATE technical_queries SET updated_at=updated_at WHERE id=?", (query_id,))  # the write lock first: no two at once
            last = conn.execute("SELECT d.id, q.status FROM query_drafts d JOIN technical_queries q ON q.id=d.query_id WHERE d.query_id=? "
                                "ORDER BY d.version DESC LIMIT 1", (query_id,)).fetchone()  # fmt: skip
            if last is None or last["id"] != checked_from or last["status"] != "awaiting_review":
                raise ValueError("this reply changed or was decided a moment ago; open it again")
        if based_on is not None:
            conn.execute("UPDATE technical_queries SET updated_at=updated_at WHERE id=?", (query_id,))
            last = conn.execute("SELECT id FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
            if (last["id"] if last else "") != based_on:
                raise ValueError(NEWER_REPLY)
        version = conn.execute(
            "SELECT COALESCE(MAX(version),0)+1 AS v FROM query_drafts WHERE query_id=?",
            (query_id,),
        ).fetchone()["v"]
        did = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO query_drafts(id,query_id,version,answer,assumptions_json,unresolved_json,citations_json,model,prompt_version,created_by,created_at,question,earlier_rulings_json,direction_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                did,
                query_id,
                version,
                answer,
                json.dumps(assumptions),
                json.dumps(unresolved),
                json.dumps(citations or []),
                model,
                prompt_version,
                actor_user_id,
                now(),
                question,
                json.dumps(earlier_rulings or {}),
                _direction.dumps(direction),
            ),
        )
        if from_word is not None:
            moved = conn.execute(
                "UPDATE technical_queries SET status='awaiting_review',updated_at=? WHERE id=? AND status IN "
                "('received','triage','drafting','awaiting_review','changes_requested') AND NOT EXISTS (SELECT 1 FROM query_drafts d WHERE "
                "d.query_id=technical_queries.id AND d.version=? AND COALESCE(d.model,'')='')",
                (now(), query_id, version - 1),
            ).rowcount
            if not moved:
                raise ValueError("this reply changed or was decided a moment ago; open it again")
            from_word(conn, did)
        conn.execute(
            "UPDATE technical_queries SET status='awaiting_review',updated_at=? WHERE id=?",
            (now(), query_id),
        )
        _event(
            conn,
            query_id,
            "draft_created",
            actor_user_id,
            f"draft={did};version={version}" + (f";one_sentence_checked_in={checked_from}" if checked_from else ";replaces_reply_awaiting_approval" if typed_under_review else ""),
        )
    return get(query_id, user_id, is_admin, unrestricted)


def carried_citations(current: dict[str, Any], answer: str) -> list[dict[str, Any]]:
    """An engineer's typed reply keeps the latest draft's citations whose label ("[S2]") it still carries, so approving it keeps those
    sources instead of rejecting them all (an engineer who adds one sentence to the drafted reply keeps its sources); a label the
    engineer took out is not carried."""
    latest = (current.get("drafts") or [{}])[-1]
    try:
        cites = json.loads(latest.get("citations_json") or "[]")
    except ValueError:
        return []
    return [c for c in cites if isinstance(c, dict) and c.get("label") and f"[{c['label']}]" in (answer or "")]


def link_attachment(
    query_id: str,
    attachment_id: str,
    document_id: str,
    actor_user_id: str | None,
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
) -> dict[str, Any] | None:
    current = get(query_id, user_id, is_admin, unrestricted)
    if current is None:
        return None
    if current["status"] in {
        "send_pending",
        "sent",
        "awaiting_confirmation",
        "resolved",
    }:
        raise ValueError("sent query attachments are locked; import a follow-up first")
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM query_attachments WHERE id=? AND message_id IN "
            "(SELECT id FROM query_messages WHERE query_id=?)",
            (attachment_id, query_id),
        ).fetchone()
        if row is None:
            return None
        scan = _static_check_for(conn, document_id)
        conn.execute(
            "UPDATE query_attachments SET document_id=?, scan_status=?, scan_detail=?, parse_status='pending' WHERE id=?",
            (document_id, scan["status"], json.dumps(scan["findings"]), attachment_id),
        )
        _approval_withdrawn(conn, query_id, actor_user_id, "attachment_linked")
        _event(
            conn,
            query_id,
            "attachment_linked",
            actor_user_id,
            f"attachment={attachment_id};document={document_id}",
        )
    return get(query_id, user_id, is_admin, unrestricted)


def attachment_for_query(
    query_id: str,
    attachment_id: str,
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
) -> dict[str, Any] | None:
    if get(query_id, user_id, is_admin, unrestricted) is None:
        return None
    with connect() as conn:
        row = conn.execute(
            "SELECT a.* FROM query_attachments a JOIN query_messages m ON m.id=a.message_id "
            "WHERE m.query_id=? AND a.id=?",
            (query_id, attachment_id),
        ).fetchone()
    return dict(row) if row else None


def decide(
    query_id: str,
    decision: str,
    actor_user_id: str | None,
    comment: str | None,
    draft_id: str | None,
    user_id: str | None,
    is_admin: bool,
    unrestricted: bool,
    *,
    reviewer: bool = False,
    approval_mode: str = "individual",
    batch_id: str | None = None,
) -> dict[str, Any] | None:
    """A reviewer's decision on the latest reply. An approval writes its own audit row (`technical_query_approval`: who, when, how
    (`approval_mode`: individual or bulk), `batch_id`, the version and the sha256 of its words). The status moves only from a state the
    decision is allowed in, checked again in the same write: two people deciding at once give one decision, the second is refused."""
    if decision not in {"request_changes", "approve", "reject", "close"}:
        raise ValueError("unknown technical-query decision")
    _require_reviewer(reviewer, unrestricted, "decide on a response")
    if get(query_id, user_id, is_admin, unrestricted) is None:
        return None
    current = get(query_id, user_id, is_admin, unrestricted)
    if decision == "approve" and current is not None:
        _evidence_decided(current)
    may_from = set(_ALLOWED[decision])
    if decision == "close" and current is not None and current["status"] not in may_from and (known := _recorded(current)):
        from . import technical_query_records

        may_from.add(current["status"])  # a reply exists outside the app: a person closes the question without approving another one
        comment = f"{technical_query_records.RECORDED}{known['source']}{', ' + known['replied_on'] if known['replied_on'] else ''}"
    if current is not None and current["status"] not in may_from:
        raise ValueError(
            f"decision {decision} is not allowed in state {current['status']}"
        )
    if decision in {"approve", "request_changes", "reject"}:
        latest = current["drafts"][-1] if current and current["drafts"] else None
        if latest is None or draft_id != latest["id"]:
            raise ValueError("the decision must name the latest draft")
        if decision == "approve":
            _approval_checks(current, latest)
    target = {
        "request_changes": "changes_requested",
        "approve": "approved",
        "reject": "failed",
        "close": "resolved",
    }[decision]
    # an approval taken back for a correction (walk of 23 Dec 2026: an approved reply had no way back): the reply waits for approval again and can be
    # typed over; nothing rewrites it by itself. Only from the state read above: an approval given in the meantime is not taken back unseen
    took_back = decision == "request_changes" and current is not None and current["status"] == "approved"
    if took_back:
        if (comment or "").strip():  # "Send back with a note" on a page opened before the approval: never takes it back unseen
            raise ValueError("this reply was approved in the meantime; open it again")
        target = "awaiting_review"
    with connect() as conn:
        if decision == "approve" and current is not None:  # the approval confirms the wording the draft answers (technical_query_auto)
            from .technical_query_auto import approve_question

            approve_question(conn, current, actor_user_id)
        allowed = ["approved"] if took_back else sorted(may_from - ({"approved"} if decision == "request_changes" else set()))
        # an approval also needs the version it names to be the latest still (a reply typed in the meantime is a new version)
        newer = " AND NOT EXISTS (SELECT 1 FROM query_drafts d WHERE d.query_id=technical_queries.id AND d.version>?)" if (
            decision == "approve" and current is not None) else ""  # fmt: skip
        moved = conn.execute(
            "UPDATE technical_queries SET status=?,resolved_at=?,resolution_reason=?,updated_at=? WHERE id=? AND status IN "
            f"({','.join('?' * len(allowed))})" + newer,
            (
                target,
                now() if target == "resolved" else None,
                comment if target == "resolved" else None,
                now(),
                query_id,
                *allowed,
                *((current["drafts"][-1]["version"],) if newer else ()),
            ),
        ).rowcount
        if not moved:  # someone decided it between the read above and this write: nothing is written (the block rolls back)
            raise ValueError("this reply changed or was decided by someone else a moment ago; open it again")
        conn.execute(
            "INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,comment,created_at) VALUES (?,?,?,?,?,?,?)",
            (
                str(uuid.uuid4()),
                query_id,
                draft_id,
                actor_user_id,
                decision,
                comment,
                now(),
            ),
        )
        if decision == "approve" and current is not None:
            from . import technical_query_approval as approval

            approval.record(conn, query_id, current["drafts"][-1], approval.APPROVED, approval_mode, actor_user_id,
                            approval.ROLE_REVIEWER, batch_id=batch_id)  # fmt: skip
        if took_back:
            from . import technical_query_approval as approval

            approval.withdrawn(conn, query_id, actor_user_id, "taken_back_to_correct")
        _event(conn, query_id, "decision", actor_user_id, f"decision={decision}")
    return get(query_id, user_id, is_admin, unrestricted)


_ALLOWED = {
    "request_changes": {"awaiting_review", "changes_requested", "approved"},  # approved: taken back, to be corrected (below)
    "approve": {"awaiting_review"},
    "reject": {"awaiting_review", "changes_requested"},
    "close": {"approved", "sent", "awaiting_confirmation"},  # approved: the engineer handed the Word file over; nothing is emailed from here
}


def _recorded(current: dict[str, Any]) -> dict | None:
    """The reply known from outside the app (`technical_query_records`), as the inbox says it; None while an e-mail is being sent."""
    from . import technical_query_inbox as inbox

    if current["status"] == "send_pending":
        return None
    with connect() as conn:
        return (inbox.describe(conn, [current], read=False).get(current["id"]) or {}).get("on_record")


def _evidence_decided(current: dict[str, Any]) -> None:
    """Every passage found for the current wording is decided (ValueError otherwise), and every clause this reply only suggests, whatever the wording."""
    from .technical_query_word_sources import suggested_in

    asked = suggested_in(current["drafts"][-1].get("citations_json")) if current.get("drafts") else set()
    if any(row["id"] in asked and row["evidence_state"] == "proposed" for row in current.get("evidence", [])):
        raise ValueError("the app suggests a passage for this reply that nobody has checked: press Keep or Do not use beside it, then approve")
    for row in current.get("evidence", []):
        # a passage the system found for an EARLIER wording, untouched by anyone, is not part of this answer: it is folded on the page
        # and needs no decision (builder C's walk, 26 Nov 2026); every passage found for the current wording still does (lead-4)
        # a row with no record of its wording, on a query prepared again since wordings are recorded (evidence_question set), was
        # not found by the current search: every passage that search finds is stamped, old rows found again included (lead-4)
        if row["evidence_state"] == "proposed" and not row.get("for_current_question") and (
            row.get("found_for") or current.get("evidence_question")
        ):
            continue  # another wording's find; on a query never prepared again, a row with no record still needs a decision
        if row["evidence_state"] in UNRESOLVED_EVIDENCE_STATES:
            raise ValueError(unresolved_evidence_message(row["evidence_state"], "approval"))


def _approval_checks(current: dict[str, Any], latest: dict[str, Any]) -> None:
    """The reply's own checks before approval (ValueError with the reason in words)."""
    _require_cited(current)
    from .technical_query_auto import approval_refusal

    # also a labelled point or an open quote-check count, whoever is named as the draft's writer (review A of #2231); each
    # reason named in its own sentence (a false quote, no source, kept unconfirmed, an AI recommendation still open); the
    # screen's `approval_hold` shows the same words (`ready`)
    refusal = approval_refusal(latest, current)
    if refusal:
        raise ValueError(refusal)
    from .technical_query_reply_checks import FIRST_PERSON_MARK, stored_first_person

    if stored_first_person(latest):  # never approve an AI reply that speaks as "I" instead of as COMPANY
        raise ValueError(f"{FIRST_PERSON_MARK} Press Write the reply again (under Redo), or write the reply yourself, before approval.")
    from .technical_query_auto import approval_hold

    hold = approval_hold(latest)  # a source the AI was not given, or a bare "Yes" / "No": labelled, and held here
    if hold:
        raise ValueError(hold)


def approval_problem(current: dict[str, Any], draft_id: str | None) -> str | None:
    """Why approving `draft_id` now would be refused, in the same words `decide` uses, or None: ONE home for the individual approval,
    the bulk approval's preview and the release of an unapproved reply (`technical_query_approval`). Approval needs a person; this
    only says whether the reply could be approved."""
    try:
        _evidence_decided(current)
        if current["status"] not in _ALLOWED["approve"]:
            raise ValueError(f"decision approve is not allowed in state {current['status']}")
        latest = current["drafts"][-1] if current.get("drafts") else None
        if latest is None or draft_id != latest["id"]:
            raise ValueError("the decision must name the latest draft")
        _approval_checks(current, latest)
    except ValueError as exc:
        return str(exc)
    return None


def _require_cited(current: dict[str, Any]) -> None:
    """A draft is approved only if its latest version cites at least one passage that is verified, current evidence of this query: a claim
    with no citation that resolves is never approved (rule 4; reviewer's M7)."""
    latest = current["drafts"][-1] if current.get("drafts") else None
    try:
        cited = json.loads((latest or {}).get("citations_json") or "[]")
    except ValueError:
        cited = []
    good = {
        row["id"]
        for row in current.get("evidence", [])
        if row["evidence_state"] == "verified" and row["supersession_state"] == "current"
    }
    ids = {c.get("evidence_id") for c in cited if isinstance(c, dict)}
    if not ids & good and any(r["id"] in ids and r["evidence_state"] == "verified" and r["supersession_state"] == "unknown" for r in current.get("evidence", [])):
        raise ValueError("no source of this reply is confirmed as the revision in use yet: press \u201cConfirm source document\u201d beside one of its sources (an administrator), then approve")
    if not ids & good:
        raise ValueError("the draft cites no verified, current evidence of this query; add a citation before approval")


def list_reviewers() -> list[dict[str, Any]]:
    with connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT u.id,u.display_name,u.email FROM users u "
                "JOIN user_roles ur ON ur.user_id=u.id JOIN roles r ON r.id=ur.role_id "
                "WHERE r.name=? AND r.kind='capability' ORDER BY u.display_name",
                (REVIEWER_CAPABILITY,),
            )
        ]


def set_reviewer(user_id: str, granted: bool, actor: dict[str, Any]) -> bool:
    """Grant or revoke the reviewer capability. Recorded in the admin audit log. An
    administrator cannot grant it to themselves: qualification is another person's call."""
    from .admin import _audit

    if granted and actor.get("id") == user_id:
        raise PermissionError("an administrator cannot grant themselves the reviewer role")
    with connect() as conn:
        role = conn.execute(
            "SELECT id FROM roles WHERE name=? AND kind='capability'", (REVIEWER_CAPABILITY,)
        ).fetchone()
        if role is None:
            raise ValueError("the reviewer role is not configured")
        if conn.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone() is None:
            return False
        if granted:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles(user_id,role_id,granted_at) VALUES (?,?,?)",
                (user_id, role["id"], now()),
            )
        else:
            conn.execute(
                "DELETE FROM user_roles WHERE user_id=? AND role_id=?", (user_id, role["id"])
            )
        _audit(
            "technical_query_reviewer_granted" if granted else "technical_query_reviewer_revoked",
            actor, "user", user_id, "ok", f"role={REVIEWER_CAPABILITY}", conn=conn,
        )
    return True


#: Public mail services say nothing about which company a sender works for, so no rule may
#: route on one of these domains. An exact address can still be routed.
PUBLIC_MAIL_DOMAINS = frozenset(
    {
        "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com",
        "yahoo.com", "ymail.com", "icloud.com", "me.com", "aol.com", "proton.me",
        "protonmail.com", "gmx.com", "mail.com", "zoho.com",
    }
)


def _address_parts(address: str) -> tuple[str, str]:
    value = (address or "").strip().casefold()
    if "<" in value and ">" in value:
        value = value[value.rindex("<") + 1 : value.rindex(">")].strip()
    return value, value.rpartition("@")[2]


def _routed(conn, from_address: str, contractor: str | None, department: str | None):
    """Fill only the blank fields from the most specific matching rule. Whatever the
    message already carried is kept. Returns (contractor, department, source)."""
    if contractor and department:
        return contractor, department, None
    address, domain = _address_parts(from_address)
    rule = conn.execute(
        "SELECT * FROM query_routing_rules WHERE match_type='address' AND match_value=?",
        (address,),
    ).fetchone() or conn.execute(
        "SELECT * FROM query_routing_rules WHERE match_type='domain' AND match_value=?",
        (domain,),
    ).fetchone()
    if rule is None:
        return contractor, department, None
    return (
        contractor or rule["contractor_name"],
        department or rule["department"],
        f"rule:{rule['id']}",
    )


def list_routing_rules() -> list[dict[str, Any]]:
    from . import technical_query_routing

    with connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM query_routing_rules ORDER BY match_type,match_value"
            )
        ] + technical_query_routing.rules(conn)


def set_routing_rule(
    match_type: str,
    match_value: str,
    contractor_name: str | None,
    department: str | None,
    actor_user_id: str | None,
    is_admin: bool,
) -> list[dict[str, Any]]:
    if not is_admin:
        raise PermissionError("an administrator is required to change routing rules")
    from . import technical_query_routing

    # a code in the document number: its own map
    if match_type in technical_query_routing.KINDS:
        rule = (match_type, match_value, contractor_name, department, actor_user_id)
        with connect() as conn:
            technical_query_routing.set_rule(conn, *rule)
        return list_routing_rules()
    value = (match_value or "").strip().casefold().lstrip("@")
    if match_type not in {"address", "domain"} or not value:
        raise ValueError("a rule names an address or a domain")
    if match_type == "address" and ("@" not in value or value.startswith("@")):
        raise ValueError("an address rule needs a full email address")
    if match_type == "domain" and ("@" in value or "." not in value):
        raise ValueError("a domain rule needs a company domain such as example.test")
    if match_type == "domain" and value in PUBLIC_MAIL_DOMAINS:
        raise ValueError("a public mail domain does not identify a contractor; route an exact address instead")
    if not (contractor_name or "").strip() and not (department or "").strip():
        raise ValueError("a rule sets a contractor, a department, or both")
    with connect() as conn:
        conn.execute(
            "INSERT INTO query_routing_rules(id,match_type,match_value,contractor_name,department,created_by,created_at) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(match_type,match_value) DO UPDATE SET "
            "contractor_name=excluded.contractor_name,department=excluded.department",
            (
                str(uuid.uuid4()), match_type, value,
                (contractor_name or "").strip() or None, (department or "").strip() or None,
                actor_user_id, now(),
            ),
        )
        _backfill_by_sender(conn)
    return list_routing_rules()


def _backfill_by_sender(conn) -> int:
    """A saved address or domain rule fills the blank contractor / department of the queries already held, from the sender of each
    query's first mail, as the code rules do (lead-4, 26 Nov 2026: every held query kept "contractor not set" after a rule was saved).
    Only blank fields; a value already set is kept. Returns how many queries changed."""
    changed = 0
    for q in conn.execute(
        "SELECT id, contractor_name, department FROM technical_queries WHERE COALESCE(contractor_name,'')='' OR COALESCE(department,'')=''"
    ).fetchall():
        first = conn.execute(
            "SELECT from_address FROM query_messages WHERE query_id=? AND is_inbound=1 ORDER BY received_at LIMIT 1", (q["id"],)
        ).fetchone()
        if first is None:
            continue
        contractor, department, source = _routed(conn, first["from_address"], q["contractor_name"] or None, q["department"] or None)
        if source and (contractor, department) != (q["contractor_name"], q["department"]):
            conn.execute(
                "UPDATE technical_queries SET contractor_name=?, department=?, routing_source=?, updated_at=? WHERE id=?",
                (contractor, department, source, now(), q["id"]),
            )
            changed += 1
    return changed


def delete_routing_rule(rule_id: str, is_admin: bool) -> list[dict[str, Any]]:
    if not is_admin:
        raise PermissionError("an administrator is required to change routing rules")
    from . import technical_query_routing

    with connect() as conn:
        conn.execute("DELETE FROM query_routing_rules WHERE id=?", (rule_id,))
        technical_query_routing.delete_rule(conn, rule_id)
    return list_routing_rules()
