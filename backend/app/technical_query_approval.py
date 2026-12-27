"""How replies to technical queries and CFCs are approved (owner, 22 Dec 2026: "Make the application-level approval process
configurable rather than mandatory for every answer ... Never falsely mark an unapproved response as approved.").

THREE MODES, one setting an administrator picks in Administration ("How replies are approved"):

  * INDIVIDUAL (the default, and the only mode while `TQ_APPROVAL_MODES_ENABLED` is off): each reply is approved on its own page by a
    Query reviewer, exactly as before.
  * BULK: as Individual, plus several replies waiting for approval are approved in one action (at most `BULK_CAP`). Each reply goes
    through the SAME checks as an individual approval (`technical_queries.decide`) and gets its OWN audit row (mode bulk, batch id,
    version, sha256 of the words approved). A row with an open warning is left out unless the person asks for it.
  * OPTIONAL: approval is not needed to produce the reply file. The file says "DRAFT: not approved by COMPANY" on its first line, the
    status never reads approved, and every file produced writes a "released without approval" audit row.

COMPANY AUTHORISATION is the Query reviewer capability (`technical_queries.REVIEWER_CAPABILITY`) in every mode: only it makes a reply
"approved". Anyone else who approves in bulk, or marks a reply checked, is recorded as "checked by <role>"; the status does not change.

AUDIT (`query_approvals`, one row per reply and per act, never one for a batch): approved / checked / released without approval /
approval withdrawn. A mode change is its own row (`query_approval_mode_changes`) and an admin audit row. Ids, counts, role words and
hashes only: never the reply's words. Nothing here sends anything; no model, no socket.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

INDIVIDUAL, BULK, OPTIONAL = "individual", "bulk", "optional"
MODES = (INDIVIDUAL, BULK, OPTIONAL)
DEFAULT_MODE = INDIVIDUAL
#: The most replies one bulk approval takes.
BULK_CAP = 50

#: The audit row kinds.
APPROVED, CHECKED, RELEASED, WITHDRAWN = "approved", "checked", "released_without_approval", "approval_withdrawn"
KINDS = (APPROVED, CHECKED, RELEASED, WITHDRAWN)

#: One plain sentence per mode: the Administration radio group shows these (one home).
MODE_WORDS = {
    INDIVIDUAL: "Each reply is approved on its own page by a Query reviewer.",
    BULK: "A Query reviewer can also approve several waiting replies at once from the list.",
    OPTIONAL: "A reply can be downloaded before approval. The file says it is a draft, not approved by COMPANY.",
}
MODE_TITLES = {INDIVIDUAL: "One at a time", BULK: "Several at once", OPTIONAL: "Approval optional"}

#: The line a reply file produced without approval carries first, in the file itself (and in its page header and footer).
DRAFT_LINE = "DRAFT: not approved by COMPANY"
OFF_WORDS = "Choosing how replies are approved is switched off on this server: each reply is approved on its own page."
NOT_IN_MODE = {
    BULK: "Approving several replies at once is not chosen in Administration (How replies are approved).",
    OPTIONAL: "Downloading a reply before approval is not chosen in Administration (How replies are approved).",
}
ADMIN_WORDS = "An administrator is required to choose how replies are approved."
#: Why an unapproved reply is not given as a letter while something in it is still held or labelled (Optional mode).
HELD_WORDS = "The reply still has points to check, so no letter is made before approval. Clear them first."
ROLE_REVIEWER, ROLE_ADMIN, ROLE_MEMBER = "Query reviewer", "administrator", "team member without the approval role"


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "tq_approval_modes_enabled", False))


def create_tables(conn) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS query_approvals (
        id TEXT PRIMARY KEY, query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
        draft_id TEXT REFERENCES query_drafts(id) ON DELETE SET NULL, draft_version INTEGER, answer_sha256 TEXT,
        kind TEXT NOT NULL CHECK(kind IN ('approved','checked','released_without_approval','approval_withdrawn')),
        mode TEXT NOT NULL, batch_id TEXT, actor_user_id TEXT REFERENCES users(id) ON DELETE SET NULL, actor_role TEXT,
        detail TEXT, created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_query_approvals_query ON query_approvals(query_id, created_at);
    CREATE TABLE IF NOT EXISTS query_approval_mode (
        id INTEGER PRIMARY KEY CHECK(id = 1), mode TEXT NOT NULL CHECK(mode IN ('individual','bulk','optional')),
        changed_by TEXT REFERENCES users(id) ON DELETE SET NULL, changed_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS query_approval_mode_changes (
        id TEXT PRIMARY KEY, actor_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
        from_mode TEXT NOT NULL, to_mode TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS query_approval_since (
        id INTEGER PRIMARY KEY CHECK(id = 1), started_at TEXT NOT NULL
    );
    """)
    from .technical_queries import now

    # when approvals began to be recorded with their version (kept from the first start): only an approval decided BEFORE it may
    # read "approved (recorded before versions were kept)"; a later one with no row is never approved (review A of #2328, S2)
    conn.execute("INSERT OR IGNORE INTO query_approval_since(id, started_at) VALUES (1, ?)", (now(),))


def recorded_since(conn) -> str | None:
    row = conn.execute("SELECT started_at FROM query_approval_since WHERE id=1").fetchone()
    return row["started_at"] if row else None


def sha(answer: str | None) -> str:
    return hashlib.sha256((answer or "").encode("utf-8")).hexdigest()


def role_of(*, reviewer: bool, admin: bool) -> str:
    return ROLE_REVIEWER if reviewer else ROLE_ADMIN if admin else ROLE_MEMBER


# ---------------------------------------------------------------- the mode


def _stored(conn) -> dict[str, Any] | None:
    row = conn.execute("SELECT mode, changed_by, changed_at FROM query_approval_mode WHERE id=1").fetchone()
    return dict(row) if row else None


def mode(conn=None) -> str:
    """The mode in force: Individual whenever the switch is off, whatever is stored."""
    if not enabled():
        return INDIVIDUAL
    from .db import connect

    stored = _stored(conn or connect())
    return stored["mode"] if stored and stored["mode"] in MODES else DEFAULT_MODE


def setting(conn) -> dict[str, Any]:
    """The mode, who chose it and when (a name, never an address), for the Administration section."""
    stored = _stored(conn) if enabled() else None
    who = None
    if stored and stored.get("changed_by"):
        row = conn.execute("SELECT display_name FROM users WHERE id=?", (stored["changed_by"],)).fetchone()
        who = (row["display_name"] if row else None) or "a former user"
    return {
        "enabled": enabled(),
        "mode": mode(conn),
        "changed_by": who,
        "changed_at": stored["changed_at"] if stored else None,
        "modes": [{"mode": m, "title": MODE_TITLES[m], "words": MODE_WORDS[m]} for m in MODES],
        "bulk_cap": BULK_CAP,
    }


def set_mode(conn, new: str, actor_user_id: str) -> dict[str, Any]:
    """An administrator's choice, audited (who, from, to, when). It never approves or withdraws an approval."""
    from .admin import _audit
    from .technical_queries import now

    if new not in MODES:
        raise ValueError("unknown approval mode")
    old = mode(conn)
    if new != old:
        at = now()
        conn.execute(
            "INSERT INTO query_approval_mode(id,mode,changed_by,changed_at) VALUES (1,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET mode=excluded.mode, changed_by=excluded.changed_by, changed_at=excluded.changed_at",
            (new, actor_user_id, at),
        )
        conn.execute(
            "INSERT INTO query_approval_mode_changes(id,actor_user_id,from_mode,to_mode,created_at) VALUES (?,?,?,?,?)",
            (str(uuid.uuid4()), actor_user_id, old, new, at),
        )
        _audit("technical_query_approval_mode_changed", {"id": actor_user_id, "email": None}, "setting",
               "technical_query_approval_mode", "ok", f"from={old};to={new}", conn=conn)  # fmt: skip
    return setting(conn)


# ---------------------------------------------------------------- the audit rows


def record(conn, query_id: str, draft: dict[str, Any] | None, kind: str, how: str, actor_user_id: str | None, role: str | None,
           *, batch_id: str | None = None, detail: str | None = None) -> None:  # fmt: skip
    from .technical_queries import now

    if kind not in KINDS:
        raise ValueError("unknown approval record")
    conn.execute(
        "INSERT INTO query_approvals(id,query_id,draft_id,draft_version,answer_sha256,kind,mode,batch_id,actor_user_id,actor_role,"
        "detail,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (str(uuid.uuid4()), query_id, (draft or {}).get("id"), (draft or {}).get("version"),
         sha((draft or {}).get("answer")) if draft else None, kind, how, batch_id, actor_user_id, role, detail, now()),
    )  # fmt: skip


def withdrawn(conn, query_id: str, actor_user_id: str | None, why: str) -> None:
    """The reply's approval stopped counting (a source changed after it): one audit row, the version it was for."""
    draft = conn.execute(
        "SELECT id, version, answer FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)
    ).fetchone()
    record(conn, query_id, dict(draft) if draft else None, WITHDRAWN, "automatic", actor_user_id, None, detail=why)


def rows(conn, query_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT a.kind, a.mode, a.batch_id, a.draft_id, a.draft_version, a.answer_sha256, a.actor_role, a.created_at, "
        "COALESCE(u.display_name, CASE WHEN a.actor_user_id IS NULL THEN NULL ELSE 'a former user' END) AS actor "
        "FROM query_approvals a LEFT JOIN users u ON u.id=a.actor_user_id WHERE a.query_id=? ORDER BY a.created_at, a.rowid",
        (query_id,),
    )]  # fmt: skip


# ---------------------------------------------------------------- what the screen and the bulk action read


def ai_written(draft: dict[str, Any] | None) -> bool:
    return bool(draft and str(draft.get("model") or "").strip())


def small_ai(draft: dict[str, Any] | None) -> bool:
    """The reply was written by the earlier small AI on this computer although Claude writes the replies here: nine of these answered another
    question than the one asked (25 Dec 2026), so none is ready for approval. Never a person's own words nor a corrected Word file."""
    from . import claude_host
    from .technical_query_word_import import is_import

    model = str((draft or {}).get("model") or "").strip().lower()
    return bool(model) and "claude" not in model and not is_import(draft) and claude_host.lane_on(claude_host.TECHNICAL_QUERY)


#: How a working note of the way Claude's replies were written before 24 Dec 2026 begins inside the letter (`answer._needed_words`).
WORKING_NOTE = "(cited words: "


def working_notes(draft: dict[str, Any] | None) -> bool:
    """Claude wrote this reply the earlier way and working notes stand inside the letter itself (25 Dec 2026): it is written again, never offered for
    approval. A reply of the present way keeps such words beside a label a person clears; a person's own words are never judged."""
    from .technical_query_reply_format import letter_part
    from .technical_query_word_import import is_import

    text = str((draft or {}).get("answer") or "")
    if WORKING_NOTE not in text or "claude" not in str(draft.get("model") or "").lower() or is_import(draft) or WORKING_NOTE not in letter_part(text):
        return False
    try:
        return "named" not in (json.loads(draft.get("earlier_rulings_json") or "{}") or {})  # kept with every reply of the present way
    except (TypeError, ValueError):
        return True


def old_reply(draft: dict[str, Any] | None) -> bool:
    """A reply that is written again before anybody is asked to approve it."""
    return small_ai(draft) or working_notes(draft)


def _on_record(item: dict[str, Any]) -> bool:
    from . import technical_query_inbox
    from .db import connect

    with connect() as conn:
        return bool((technical_query_inbox.describe(conn, [item], read=False).get(item["id"]) or {}).get("on_record"))


def warnings(item: dict[str, Any]) -> list[str]:
    """Open warnings on the reply waiting for approval, in plain words: a bulk approval leaves such a row out unless the person asks
    for it. Never a substitute for the approval checks themselves (`technical_queries.approval_problem`)."""
    from .technical_query_auto import ready
    from .technical_query_run_notes import MADE
    from .technical_query_unfinished import stored as unfinished

    drafts = item.get("drafts") or []
    latest = drafts[-1] if drafts else None
    out: list[str] = []
    if _on_record(item):
        out.append("A reply to this question is already on record outside the app.")
    if latest and unfinished(latest):
        out.append("The search or the Claude app stopped before it finished when this reply was written.")
    model = str((latest or {}).get("model") or "").lower()
    if model and "claude" not in model:
        out.append("The Claude app was not used for this reply (another AI wrote it).")
    if (item.get("evidence_job") or {}).get("state") == "failed":
        out.append("The last evidence search failed.")
    from .technical_queries import UNRESOLVED_EVIDENCE_STATES

    if any(e.get("evidence_state") in UNRESOLVED_EVIDENCE_STATES for e in item.get("evidence") or []):
        out.append("A source is not yet confirmed by a reviewer.")
    try:
        # how the reply was made (`MADE`) is no point to check: the page folds it away
        marks = [m for m in ready(item).get("marks") or [] if not m.startswith(MADE)]
    except (ValueError, TypeError, KeyError, AttributeError):  # a reading fault is a reason to open the reply, never a silent pass
        marks = ["The reply's checks could not be read."]
    if marks:
        out.append(f"The reply carries {len(marks)} point{'s' if len(marks) != 1 else ''} to check.")
    return out


#: One plain sentence per approval state of a reply (the page shows exactly one).
STATE_WORDS = {
    "changed_since_approval": "Changed since approval: not approved by COMPANY in this version.",
    "approved_unrecorded": "Approved (recorded before versions were kept with the approval).",
    "approval_unrecorded": "No approval record for this version: not approved by COMPANY.",
    "not_approved": "Closed without an approval of this version: not approved by COMPANY.",
    "draft": "Draft (not approved by COMPANY).",
    "no_reply": "No reply yet.",
}


def _decided_before_recording(conn, item: dict[str, Any]) -> bool:
    """The approving decision of the latest version was made before approvals were recorded with their version."""
    since = recorded_since(conn)
    approving = [d for d in item.get("decisions") or [] if d.get("decision") == "approve"]
    return bool(since and approving and str(approving[-1].get("created_at") or "") < since)


def approved_in_store(conn, query_id: str) -> bool:
    """`technical_query_return.is_approved_version` read straight from the database (status, latest version, decisions): for a
    status write that is about to take a query out of its approved state, so the withdrawal is recorded (review A of #2328, S4)."""
    from .technical_query_return import is_approved_version

    row = conn.execute("SELECT status FROM technical_queries WHERE id=?", (query_id,)).fetchone()
    latest = conn.execute("SELECT id FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
    if row is None or latest is None:
        return False
    decisions = [dict(d) for d in conn.execute(
        "SELECT decision, draft_id, created_at FROM query_decisions WHERE query_id=? ORDER BY created_at, rowid", (query_id,))]  # fmt: skip
    return is_approved_version({"status": row["status"], "drafts": [{"id": latest["id"]}], "decisions": decisions})


def summary(conn, item: dict[str, Any]) -> dict[str, Any]:
    """What the page says about approval. THE APPROVAL TRUTH is `technical_query_return.is_approved_version` (the one check the
    reply files and the reply email use: an approved status AND the latest settling decision approves the LATEST version); this only
    ever narrows it. "Approved by COMPANY" ONLY when that check holds AND a Query reviewer's approval row names that version with the
    same sha256 of its words."""
    from .technical_query_docx import APPROVED_STATES
    from .technical_query_return import is_approved_version

    drafts = item.get("drafts") or []
    latest = drafts[-1] if drafts else None
    history = rows(conn, item["id"])
    current = [r for r in history if latest and r["draft_id"] == latest["id"]]
    recorded = next((r for r in reversed(current) if r["kind"] == APPROVED), None)
    approval = None
    if latest and is_approved_version(item) and recorded and recorded["actor_role"] == ROLE_REVIEWER \
            and recorded["answer_sha256"] == sha(latest.get("answer")):  # fmt: skip
        approval = recorded
    if approval:
        state = "approved"
    elif latest and is_approved_version(item) and recorded:  # the words differ from those approved
        state = "changed_since_approval"
    elif latest and is_approved_version(item) and _decided_before_recording(conn, item):
        state = "approved_unrecorded"  # approved before approvals were recorded with their version: said as it is
    elif latest and is_approved_version(item):
        state = "approval_unrecorded"  # an approval after recording began with no row of its own: never read as approved
    elif item.get("status") in APPROVED_STATES and any(r["kind"] == APPROVED for r in history):
        state = "changed_since_approval"  # an approval of an earlier version, or one taken back: never this version's
    elif item.get("status") in APPROVED_STATES:
        state = "not_approved"  # closed (an answered mail) with no approval of this version
    elif latest:
        state = "draft"
    else:
        state = "no_reply"
    words = (f"Approved by COMPANY: {approval['actor'] or 'unknown'}, version {approval['draft_version']}." if approval
             else STATE_WORDS[state])  # fmt: skip
    return {
        "mode": mode(conn),
        "enabled": enabled(),
        "state": state,
        "words": words,
        "ai_written": ai_written(latest) and state != "approved",
        "version": latest["version"] if latest else None,
        "checks": [{"by": r["actor"], "role": r["actor_role"], "at": r["created_at"], "mode": r["mode"]}
                   for r in current if r["kind"] == CHECKED],
        "released_without_approval": sum(1 for r in current if r["kind"] == RELEASED),
        "history": [{k: r[k] for k in ("kind", "mode", "batch_id", "draft_version", "actor", "actor_role", "created_at")} for r in history],
    }


def release_refusal(item: dict[str, Any]) -> str | None:
    """Optional mode: why the reply may not be given as a letter before approval, or None. THE ONE release check is
    `technical_query_auto.letter_may_be_released` (False while the latest reply holds anything: a sentence its source does not
    support, a position with no source, a quote not found, any "to be checked"); the clean letter takes those labels out, so a letter
    released with one standing would show it as plain fact. Asked on every release and by the page before it offers one."""
    from . import technical_query_auto

    return None if technical_query_auto.letter_may_be_released(item) else HELD_WORDS


def draft_line(draft: dict[str, Any] | None) -> str:
    """The first line of a reply file produced without approval (the Word letter; an email file uses the same line on top)."""
    from .aim_review_gate import AI_MARK

    return f"{DRAFT_LINE}." + (f" {AI_MARK}." if ai_written(draft) else "")
