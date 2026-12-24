"""Revision-aware EPC deliverable and WBS records."""
from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pymupdf

from . import notifications, pdf_guard
from .config import settings
from .db import add_column_if_missing, connect, schema_once

log = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@schema_once
def _ensure_tables() -> None:
    with connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS deliverables (
            id TEXT PRIMARY KEY,
            wbs_code TEXT NOT NULL,
            parent_id TEXT REFERENCES deliverables(id) ON DELETE SET NULL,
            title TEXT NOT NULL,
            deliverable_type TEXT NOT NULL,
            revision TEXT NOT NULL DEFAULT '0',
            status TEXT NOT NULL DEFAULT 'planned',
            document_id TEXT REFERENCES documents(id) ON DELETE SET NULL,
            owner_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
            planned_date TEXT,
            due_date TEXT,
            submitted_at TEXT,
            approved_at TEXT,
            created_by TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        # RACE-SAFE: `review.traceability` calls this on a read path, so two
        # requests can reach it together. See `db.add_column_if_missing`.
        add_column_if_missing(
            conn, "deliverables", "parent_id",
            "TEXT REFERENCES deliverables(id) ON DELETE SET NULL")
        # NULL `document_id` USED TO MEAN "VISIBLE TO EVERYONE", AND IT ALSO
        # MEANS "THE DOCUMENT WAS DELETED" (`ON DELETE SET NULL`). The two are
        # different facts: a deliverable tied to a private document became
        # public the moment that document was deleted. `org_wide` is the
        # explicit fact, written only at creation. A deleted document's row
        # keeps org_wide = 0, so it stays out of every scoped read.
        # THE BACKFILL RUNS ONLY WHEN THIS CALL ADDED THE COLUMN. Run on every
        # start it would re-label rows the delete nulled as public. Rows nulled
        # before this fix cannot be told apart from true org-wide rows; they
        # keep their old (visible) behaviour.
        if add_column_if_missing(conn, "deliverables", "org_wide",
                                 "INTEGER NOT NULL DEFAULT 0"):
            conn.execute("UPDATE deliverables SET org_wide = 1 "
                         "WHERE document_id IS NULL")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_deliverables_wbs ON deliverables(wbs_code)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_deliverables_parent ON deliverables(parent_id, wbs_code)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_deliverables_due ON deliverables(due_date, status)")
        conn.execute("""CREATE TABLE IF NOT EXISTS deliverable_expectations (
            id TEXT PRIMARY KEY, wbs_code TEXT NOT NULL, deliverable_type TEXT NOT NULL,
            title TEXT NOT NULL, required INTEGER NOT NULL DEFAULT 1, inferred INTEGER NOT NULL DEFAULT 0,
            source_document_id TEXT, created_at TEXT NOT NULL,
            UNIQUE(wbs_code, deliverable_type)
        )""")
        add_column_if_missing(conn, "deliverable_expectations", "inferred",
                              "INTEGER NOT NULL DEFAULT 0")
        add_column_if_missing(conn, "deliverable_expectations",
                              "source_document_id", "TEXT")
        # V2: the page of the source passage an inferred expectation came from (null for rows made before this).
        add_column_if_missing(conn, "deliverable_expectations", "source_page", "INTEGER")
        conn.execute("""CREATE TABLE IF NOT EXISTS deliverable_events (
            id TEXT PRIMARY KEY,
            deliverable_id TEXT NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
            event_type TEXT NOT NULL,
            changes TEXT NOT NULL DEFAULT '{}',
            actor_user_id TEXT,
            created_at TEXT NOT NULL
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_deliverable_events_item ON deliverable_events(deliverable_id, created_at)")
        conn.execute("""CREATE TABLE IF NOT EXISTS deliverable_stakeholders (
            deliverable_id TEXT NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK(role IN ('owner','reviewer','approver','informed')),
            created_at TEXT NOT NULL,
            PRIMARY KEY (deliverable_id, user_id, role)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_deliverable_stakeholders_role ON deliverable_stakeholders(deliverable_id, role)")
        conn.execute("""CREATE TABLE IF NOT EXISTS reminder_events (
            id TEXT PRIMARY KEY,
            deliverable_id TEXT NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
            level INTEGER NOT NULL,
            due_date TEXT NOT NULL,
            recipient_role TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            acknowledged_at TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(deliverable_id, level, due_date)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS escalation_rules (
            level INTEGER PRIMARY KEY, trigger_days INTEGER NOT NULL,
            recipient_role TEXT NOT NULL, action TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1
        )""")
        defaults = [
            (1, 0, "Deliverable owner", "Send due-date reminder and request status update."),
            (2, 7, "Project manager", "Escalate overdue deliverable for recovery plan."),
            (3, 14, "Engineering manager", "Require formal review and corrective action."),
            (4, 30, "Project controls / contract admin", "Flag contractual delivery risk to management."),
        ]
        for level, days, role, action in defaults:
            conn.execute("INSERT OR IGNORE INTO escalation_rules(level, trigger_days, recipient_role, action) VALUES (?,?,?,?)", (level, days, role, action))
        # Preserve the pre-stakeholder schema's single owner during migration.
        _sync_owner_stakeholders(conn)


def _sync_owner_stakeholders(conn) -> None:
    """Make every item's `owner_user_id` an `owner` stakeholder (idempotent)."""
    conn.execute("""INSERT OR IGNORE INTO deliverable_stakeholders
        (deliverable_id, user_id, role, created_at)
        SELECT id, owner_user_id, 'owner', updated_at
        FROM deliverables WHERE owner_user_id IS NOT NULL""")


def ensure_schema() -> None:
    """The tables (memoised - see `db.schema_once`), and nothing that writes.

    The owner sync used to run HERE, on every call, so every deliverables GET
    wrote to the database (#478). It now runs where an owner can change: once
    when the tables are ensured (the migration of the pre-stakeholder schema)
    and inside `create` and `update`, in the same transaction as the change.
    """
    _ensure_tables()


def escalation_rules() -> list[dict]:
    ensure_schema()
    return [dict(row) for row in connect().execute("SELECT level, trigger_days, recipient_role, action, enabled FROM escalation_rules ORDER BY level").fetchall()]


def update_escalation_rule(level: int, changes: dict) -> dict | None:
    ensure_schema()
    allowed = {"trigger_days", "recipient_role", "action", "enabled"}
    pairs = [(k, changes[k]) for k in allowed if k in changes]
    if pairs:
        with connect() as conn:
            conn.execute(f"UPDATE escalation_rules SET {', '.join(f'{k} = ?' for k, _ in pairs)} WHERE level = ?", [v for _, v in pairs] + [level])
    row = connect().execute("SELECT level, trigger_days, recipient_role, action, enabled FROM escalation_rules WHERE level = ?", (level,)).fetchone()
    return dict(row) if row else None


def create(payload: dict, *, created_by: str | None) -> dict:
    ensure_schema()
    now = _now()
    item = {
        "id": str(uuid.uuid4()), "wbs_code": payload["wbs_code"],
        "parent_id": payload.get("parent_id"),
        "title": payload["title"], "deliverable_type": payload["deliverable_type"],
        "revision": payload.get("revision", "0"), "status": payload.get("status", "planned"),
        "document_id": payload.get("document_id"), "owner_user_id": payload.get("owner_user_id"),
        "planned_date": payload.get("planned_date"), "due_date": payload.get("due_date"),
        "submitted_at": payload.get("submitted_at"), "approved_at": payload.get("approved_at"),
        "created_by": created_by, "created_at": now, "updated_at": now,
    }
    item["org_wide"] = 1 if item["document_id"] is None else 0
    with connect() as conn:
        conn.execute("""INSERT INTO deliverables
            (id,wbs_code,parent_id,title,deliverable_type,revision,status,document_id,owner_user_id,
             planned_date,due_date,submitted_at,approved_at,created_by,created_at,updated_at,org_wide)
            VALUES (:id,:wbs_code,:parent_id,:title,:deliverable_type,:revision,:status,:document_id,:owner_user_id,
                    :planned_date,:due_date,:submitted_at,:approved_at,:created_by,:created_at,:updated_at,:org_wide)""", item)
        conn.execute("INSERT INTO deliverable_events (id, deliverable_id, event_type, changes, actor_user_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (str(uuid.uuid4()), item["id"], "created", json.dumps({"revision": item["revision"], "status": item["status"]}), created_by, now))
        _sync_owner_stakeholders(conn)
    return item


def _decisions(conn, ids: list[str]) -> dict[str, dict]:
    """{deliverable id: who accepted or rejected it last, when, and the reason}: the newest 'accepted' or 'rejected' event of each. Reads only."""
    if not ids:
        return {}
    out: dict[str, dict] = {}
    for start in range(0, len(ids), 500):
        part = ids[start : start + 500]
        marks = ",".join("?" for _ in part)
        rows = conn.execute(
            f"""SELECT e.deliverable_id, e.event_type, e.changes, e.created_at, u.display_name, u.email
                FROM deliverable_events e LEFT JOIN users u ON u.id = e.actor_user_id
                WHERE e.event_type IN ('accepted','rejected') AND e.deliverable_id IN ({marks}) ORDER BY e.rowid""",
            part,
        ).fetchall()
        for r in rows:  # oldest first, so the newest decision of each item is the one kept
            try:
                reason = (json.loads(r["changes"] or "{}") or {}).get("reason")
            except (TypeError, ValueError):
                reason = None
            out[r["deliverable_id"]] = {
                "decision": r["event_type"],
                "decided_at": r["created_at"],
                "decided_by_name": r["display_name"] or r["email"],
                "decision_reason": reason,
            }
    return out


def with_decisions(items: list[dict]) -> list[dict]:
    """The items with their last accept / reject decision (who, when, why) while their status still says so; else without."""
    ensure_schema()
    found = _decisions(connect(), [i["id"] for i in items])
    out = []
    for item in items:
        got = found.get(item["id"])
        keep = got is not None and item.get("status") == DECISIONS[got["decision"]]
        out.append({**item, **got} if keep else item)
    return out


#: An engineer's decision on a deliverable, and the status it sets. Never a delete: the item stays, with the decision in its history.
DECISIONS = {"accepted": "approved", "rejected": "rejected"}


def decide(item_id: str, decision: str, reason: str | None, *, actor_user_id: str | None) -> dict | None:
    """Accept or reject one deliverable: sets its status, records who and when (and, for a rejection, the reason) in its history.
    None when there is no such item; ValueError when the decision is unknown or a rejection has no reason."""
    ensure_schema()
    if decision not in DECISIONS:
        raise ValueError("decision must be accepted or rejected")
    reason = (reason or "").strip()
    if decision == "rejected" and not reason:
        raise ValueError("Say in a few words why it is rejected.")
    now = _now()
    changes = {"status": DECISIONS[decision], **({"reason": reason} if reason else {})}
    with connect() as conn:
        sets, args = ["status = ?", "updated_at = ?"], [DECISIONS[decision], now]
        if decision == "accepted":
            sets.append("approved_at = ?"); args.append(now)
        args.append(item_id)
        if conn.execute(f"UPDATE deliverables SET {', '.join(sets)} WHERE id = ?", args).rowcount == 0:
            return None
        conn.execute(
            "INSERT INTO deliverable_events (id, deliverable_id, event_type, changes, actor_user_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), item_id, decision, json.dumps(changes), actor_user_id, now),
        )
    row = connect().execute("SELECT * FROM deliverables WHERE id = ?", (item_id,)).fetchone()
    return with_decisions([dict(row)])[0] if row else None


def list_items(*, allowed_document_ids: frozenset[str] | None = None) -> list[dict]:
    ensure_schema()
    sql = "SELECT * FROM deliverables"
    args: list[str] = []
    if allowed_document_ids is not None:
        if not allowed_document_ids:
            return []
        marks = ",".join("?" for _ in allowed_document_ids)
        sql += f" WHERE org_wide = 1 OR document_id IN ({marks})"
        args.extend(sorted(allowed_document_ids))
    sql += " ORDER BY wbs_code, due_date, revision"
    return with_decisions([dict(row) for row in connect().execute(sql, args).fetchall()])


def expected_missing(*, wbs_code: str | None = None,
                     allowed_document_ids: frozenset[str] | None = None) -> list[dict]:
    """Return configured expected deliverables and their registered status."""
    ensure_schema()
    # r2 S3: an expectation inferred from a document the caller may not read is
    # not theirs to see, and neither is the status of a deliverable registered
    # against such a document (the join would otherwise report it).
    args: list[str] = []
    join_scope = ""
    where: list[str] = []
    if allowed_document_ids is not None:
        if not allowed_document_ids:
            return []
        marks = ",".join("?" for _ in allowed_document_ids)
        join_scope = f" AND (d.org_wide = 1 OR d.document_id IN ({marks}))"
        args.extend(sorted(allowed_document_ids))
        where.append(f"(e.source_document_id IS NULL OR e.source_document_id IN ({marks}))")
    sql = "SELECT e.*, d.id AS deliverable_id, d.status, s.filename AS source_name FROM deliverable_expectations e " \
          "LEFT JOIN deliverables d ON d.wbs_code=e.wbs_code AND d.deliverable_type=e.deliverable_type" + join_scope + \
          " LEFT JOIN documents s ON s.id = e.source_document_id"
    if allowed_document_ids is not None:
        args.extend(sorted(allowed_document_ids))
    if wbs_code:
        where.append("e.wbs_code = ?"); args.append(wbs_code)
    if where:
        sql += " WHERE " + " AND ".join(where)
    rows = connect().execute(sql, args).fetchall()
    return [dict(row) | {"state": "registered" if row["deliverable_id"] else "missing", "origin": "inferred" if row["inferred"] else "manual"}
            for row in rows]


def configure_expectation(payload: dict) -> dict:
    ensure_schema()
    item = {"id": str(uuid.uuid4()), "inferred": 0, "source_document_id": None, "created_at": _now(), **payload}
    with connect() as conn:
        conn.execute("""INSERT INTO deliverable_expectations
            (id,wbs_code,deliverable_type,title,required,inferred,source_document_id,created_at)
            VALUES (:id,:wbs_code,:deliverable_type,:title,:required,:inferred,:source_document_id,:created_at)
            ON CONFLICT(wbs_code,deliverable_type) DO UPDATE SET title=excluded.title, required=excluded.required, inferred=excluded.inferred, source_document_id=excluded.source_document_id""", item)
    return item


#: (database, paper) -> (its text's mark, what its passages ask for): read again only when the paper's text changed. Reading the whole
#: library's text at every opening of the page took seconds, and more with every paper (24 Dec 2026).
_asked: dict[tuple[str, str], tuple[tuple, list[tuple[str, str, int | None]]]] = {}


def infer_expectations(*, allowed_document_ids: frozenset[str] | None = None) -> list[dict]:
    """Infer expected deliverables from requirement passages using claim text."""
    from . import helper_process
    from .config import settings

    ensure_schema()
    conn = connect()
    base = str(settings.db_path)
    papers = {
        r[0]: (r[1], r[2])
        for r in conn.execute(
            "SELECT d.id, d.chunk_signature, (SELECT COUNT(*) || ':' || COALESCE(MAX(c.rowid), 0) FROM chunks c WHERE c.document_id = d.id)"
            " FROM documents d WHERE d.status IN ('ready','partially_searchable') ORDER BY d.id"
        ).fetchall()
        if allowed_document_ids is None or r[0] in allowed_document_ids
    }
    changed = [d for d, mark in papers.items() if _asked.get((base, d), (None,))[0] != mark]
    for at in range(0, len(changed), READ_AT_ONCE):
        batch = changed[at : at + READ_AT_ONCE]
        found = helper_process.LOOKUP.run(read_asked, batch)
        for document_id in batch:
            _asked[(base, document_id)] = (papers[document_id], found.get(document_id, []))

    wanted: dict[tuple[str, str], tuple[str, int | None]] = {}  # the last passage that asks for it is its source, as before
    for document_id in papers:
        for wbs_code, deliverable_type, page in _asked[(base, document_id)][1]:
            wanted[(wbs_code, deliverable_type)] = (document_id, page)
    held = {
        (r[0], r[1]): (r[2], r[3], r[4])
        for r in conn.execute("SELECT wbs_code, deliverable_type, inferred, source_document_id, source_page FROM deliverable_expectations")
    }
    items = [
        {"wbs_code": code, "deliverable_type": kind, "title": f"Inferred {kind} requirement", "required": 1, "inferred": 1,
         "source_document_id": document_id, "source_page": page, "id": str(uuid.uuid4()), "created_at": _now()}
        for (code, kind), (document_id, page) in wanted.items()
    ]  # fmt: skip
    new = [i for i in items if held.get((i["wbs_code"], i["deliverable_type"])) != (1, i["source_document_id"], i["source_page"])]
    if new:
        with conn:
            conn.executemany(
                "INSERT INTO deliverable_expectations(id,wbs_code,deliverable_type,title,required,inferred,source_document_id,source_page,created_at)"
                " VALUES (:id,:wbs_code,:deliverable_type,:title,:required,:inferred,:source_document_id,:source_page,:created_at)"
                " ON CONFLICT(wbs_code,deliverable_type) DO UPDATE SET inferred=1, source_document_id=excluded.source_document_id,"
                " source_page=excluded.source_page",
                new,
            )
    return items


#: papers read in one go (under SQLite's limit of values in a statement)
READ_AT_ONCE = 500


def read_asked(document_ids: list[str]) -> dict[str, list[tuple[str, str, int | None]]]:
    """paper -> (WBS code, kind of deliverable, page) of each passage that asks for one, in reading order (in the look-up process
    when the server asks)."""
    import re

    marks = ",".join("?" for _ in document_ids)
    rows = connect().execute(
        f"SELECT document_id, page_start, text FROM chunks WHERE document_id IN ({marks})"
        " AND (lower(text) LIKE '%submit%' OR lower(text) LIKE '%deliverable%') ORDER BY document_id, ordinal",
        document_ids,
    ).fetchall()
    found: dict[str, list[tuple[str, str, int | None]]] = {}
    for row in rows:
        wbs = re.search(r"\b(?:WBS|package|section)\s*([0-9]+(?:\.[0-9]+)+)", row["text"], re.I)
        if not wbs:
            continue
        lowered = row["text"].lower()
        kind = "drawing" if "drawing" in lowered else "report" if "report" in lowered else "engineering submittal"
        found.setdefault(row["document_id"], []).append((wbs.group(1), kind, row["page_start"]))
    return found


def get(item_id: str) -> dict | None:
    ensure_schema()
    row = connect().execute("SELECT * FROM deliverables WHERE id = ?", (item_id,)).fetchone()
    return dict(row) if row else None


def _would_cycle(item_id: str, parent_id: str | None) -> bool:
    seen: set[str] = set()
    current = parent_id
    while current:
        if current == item_id or current in seen:
            return True
        seen.add(current)
        row = connect().execute("SELECT parent_id FROM deliverables WHERE id = ?", (current,)).fetchone()
        current = row["parent_id"] if row else None
    return False


def workspace(item_id: str, *, allowed_document_ids: frozenset[str] | None = None, exclude_run_ids=()) -> dict | None:
    """One WBS node view: hierarchy links plus document/review/risk context. `exclude_run_ids`: the caller's gated runs
    (rule 5, `readable_refs.gated_runs`), whose findings are left out."""
    ensure_schema()
    item = get(item_id)
    if item is None:
        return None
    if allowed_document_ids is not None:
        if item.get("document_id"):
            if item["document_id"] not in allowed_document_ids:
                return None
        elif not item.get("org_wide") or not allowed_document_ids:
            return None
    children = [dict(row) for row in connect().execute(
        "SELECT * FROM deliverables WHERE parent_id = ? ORDER BY wbs_code", (item_id,)
    ).fetchall()]
    document_ids = [item["document_id"]] if item.get("document_id") else []
    document_ids.extend(child["document_id"] for child in children if child.get("document_id"))
    if allowed_document_ids is not None:
        document_ids = [doc_id for doc_id in document_ids if doc_id in allowed_document_ids]
    from . import review as review_mod
    findings = review_mod.list_findings(allowed_document_ids=frozenset(document_ids),
                                        exclude_run_ids=exclude_run_ids) if document_ids else []
    return {"node": item, "children": children,
            "documents": [{"id": doc_id} for doc_id in document_ids],
            "reviews": findings,
            "escalations": alerts(allowed_document_ids=allowed_document_ids)}


STAKEHOLDER_ROLES = frozenset({"owner", "reviewer", "approver", "informed"})


def stakeholders(item_id: str) -> list[dict]:
    ensure_schema()
    rows = connect().execute(
        """SELECT ds.deliverable_id, ds.user_id, ds.role, u.email, u.display_name
           FROM deliverable_stakeholders ds JOIN users u ON u.id = ds.user_id
           WHERE ds.deliverable_id = ? ORDER BY ds.role, u.email""", (item_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def stakeholder_emails(item_id: str, role: str) -> list[str]:
    return [row["email"] for row in stakeholders(item_id) if row["role"] == role]


def replace_stakeholders(item_id: str, assignments: list[dict], *, actor_user_id: str | None) -> list[dict] | None:
    ensure_schema()
    if get(item_id) is None:
        return None
    cleaned: list[tuple[str, str]] = []
    for assignment in assignments:
        user_id = str(assignment.get("user_id") or "")
        role = str(assignment.get("role") or "")
        if user_id and role in STAKEHOLDER_ROLES:
            cleaned.append((user_id, role))
    now = _now()
    with connect() as conn:
        conn.execute("DELETE FROM deliverable_stakeholders WHERE deliverable_id = ?", (item_id,))
        for user_id, role in sorted(set(cleaned)):
            if conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone():
                conn.execute("""INSERT INTO deliverable_stakeholders
                    (deliverable_id, user_id, role, created_at) VALUES (?, ?, ?, ?)""",
                    (item_id, user_id, role, now))
        conn.execute("""INSERT INTO deliverable_events
            (id, deliverable_id, event_type, changes, actor_user_id, created_at)
            VALUES (?, ?, 'stakeholders_replaced', ?, ?, ?)""",
            (str(uuid.uuid4()), item_id, json.dumps({"count": len(cleaned)}), actor_user_id, now))
    return stakeholders(item_id)


def update(item_id: str, changes: dict, *, actor_user_id: str | None = None) -> dict | None:
    ensure_schema()
    allowed = {"wbs_code", "parent_id", "title", "deliverable_type", "revision", "status", "document_id",
               "owner_user_id", "planned_date", "due_date", "submitted_at", "approved_at"}
    changed = {k: changes[k] for k in changes if k in allowed and changes[k] is not None}
    if "parent_id" in changed and _would_cycle(item_id, changed["parent_id"]):
        raise ValueError("WBS parent would create a cycle")
    sets = [f"{k} = ?" for k in changed]
    if not sets:
        row = connect().execute("SELECT * FROM deliverables WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None
    args = [changed[k] for k in changed]
    now = _now()
    sets.append("updated_at = ?"); args.extend([now, item_id])
    with connect() as conn:
        if conn.execute(f"UPDATE deliverables SET {', '.join(sets)} WHERE id = ?", args).rowcount == 0:
            return None
        conn.execute("INSERT INTO deliverable_events (id, deliverable_id, event_type, changes, actor_user_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (str(uuid.uuid4()), item_id, "updated", json.dumps(changed), actor_user_id, now))
        if "owner_user_id" in changed:
            _sync_owner_stakeholders(conn)
    row = connect().execute("SELECT * FROM deliverables WHERE id = ?", (item_id,)).fetchone()
    return dict(row) if row else None


def history(item_id: str) -> list[dict]:
    ensure_schema()
    rows = connect().execute("SELECT * FROM deliverable_events WHERE deliverable_id = ? ORDER BY rowid", (item_id,)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["changes"] = json.loads(item.get("changes") or "{}")
        except (TypeError, ValueError):
            item["changes"] = {}
        result.append(item)
    return result


def alerts(*, allowed_document_ids: frozenset[str] | None = None) -> list[dict]:
    """Return deterministic reminder/escalation facts; sending is separate."""
    today = datetime.now(UTC).date()
    rows = list_items(allowed_document_ids=allowed_document_ids)
    result: list[dict] = []
    for row in rows:
        if row["status"] in {"approved", "superseded"} or not row.get("due_date"):
            continue
        try:
            due = datetime.fromisoformat(row["due_date"].replace("Z", "+00:00")).date()
        except ValueError:
            continue
        days = (today - due).days
        if days < 0:
            continue
        result.append({
            "deliverable_id": row["id"], "wbs_code": row["wbs_code"],
            "title": row["title"], "due_date": row["due_date"],
            "days_overdue": days, "escalation_level": min(5, 1 + days // 7),
            "severity": "critical" if days >= 14 else "major" if days >= 7 else "minor",
        })
    return result


def generate_reminders(*, allowed_document_ids: frozenset[str] | None = None) -> int:
    """Create the reminder events that are due and email each stakeholder ONCE.

    This is what `reminder_events` used to do on every GET (#478). It now runs
    from the background job (`risks.run_detection`). An event is created at
    most once (UNIQUE deliverable, level, due date) and its email is sent only
    when it is created. Returns how many new events were created."""
    ensure_schema()
    rules = {r["level"]: r for r in escalation_rules()}
    now = _now()
    conn = connect()
    created = 0
    for alert in alerts(allowed_document_ids=allowed_document_ids):
        rule = rules.get(alert["escalation_level"]) or rules.get(1)
        if rule is None:
            continue
        with conn:
            inserted = conn.execute(
                """INSERT OR IGNORE INTO reminder_events
                   (id, deliverable_id, level, due_date, recipient_role, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (str(uuid.uuid4()), alert["deliverable_id"], alert["escalation_level"],
                 alert["due_date"], rule["recipient_role"], now),
            ).rowcount
        if inserted:
            created += 1
            stakeholder_role = "owner"
            role_name = str(rule["recipient_role"]).lower()
            for candidate in STAKEHOLDER_ROLES:
                if candidate in role_name:
                    stakeholder_role = candidate
                    break
            recipients = stakeholder_emails(alert["deliverable_id"], stakeholder_role)
            if alert["days_overdue"] == 0:
                notifications.send_reminder(deliverable_id=alert["deliverable_id"], title=alert["title"], due_date=alert["due_date"], recipients=recipients or None)
            else:
                notifications.send_escalation(deliverable_id=alert["deliverable_id"], title=alert["title"], level=alert["escalation_level"], recipients=recipients or None)
    return created


def reminder_events(*, allowed_document_ids: frozenset[str] | None = None) -> list[dict]:
    """The reminder events the caller may see. READ ONLY."""
    ensure_schema()
    items = list_items(allowed_document_ids=allowed_document_ids)
    allowed_ids = {item["id"] for item in items}
    rows = connect().execute(
        "SELECT * FROM reminder_events ORDER BY created_at DESC"
    ).fetchall()
    return [dict(row) for row in rows if row["deliverable_id"] in allowed_ids]


def acknowledge_reminder(reminder_id: str) -> dict | None:
    ensure_schema()
    now = _now()
    with connect() as conn:
        conn.execute("UPDATE reminder_events SET status = 'acknowledged', acknowledged_at = ? WHERE id = ?", (now, reminder_id))
    row = connect().execute("SELECT * FROM reminder_events WHERE id = ?", (reminder_id,)).fetchone()
    return dict(row) if row else None


def _figure_lines(figures: dict | None) -> list[tuple[str, str]]:
    """(label, value) rows of the dashboard's own figures; a figure that could not be read says so and is never a 0."""
    if not figures:
        return []
    boundary = figures.get("boundary", "of the documents you may read")
    unknown = "could not be read"
    rows: list[tuple[str, str]] = []
    r = figures.get("reviews")
    rows += [("Document reviews", "")]
    if r is None:
        rows += [("  waiting / done", unknown)]
    else:
        rows += [
            ("  waiting (running or awaiting a decision)", f"{r['waiting']}  ({r['running']} running, {r['awaiting_decision']} awaiting a decision)"),
            ("  done (signed by an engineer)", str(r["done"])),
            ("  papers with a review", f"{r['papers_with_a_review']}  (newest review of each, general or rule-check)"),
        ]
    q = figures.get("queries")
    rows += [("Technical queries and CFCs", "")]
    if q is None:
        rows += [("  waiting / drafted / answered", unknown)]
    else:
        rows += [
            ("  waiting for a person", str(q["waiting"])),
            ("  drafted (a reply exists)", str(q["drafted"])),
            ("  answered (resolved)", str(q["answered"])),
            ("  all queries", str(q["total"])),
        ]
    f = figures.get("findings")
    rows += [("Review findings", "")]
    if f is None:
        rows += [("  open", unknown)]
    else:
        rows += [
            ("  open", str(f["by_status"].get("open", 0))),
            ("  all findings", str(f["total"])),
            ("  counted over", str(f["boundary"])),
        ]
    rows += [("Every figure above counts " + boundary + ".", "")]
    return rows


#: The report's figures (charts): one hue, one series each, so the title names it and no legend is needed; counts written at each bar.
CHART_W, CHART_H = 240.0, 150.0
NO_DATA = "No figure: no data"


#: A status chart shows at most this many bars, the largest; it says how many statuses there are in all.
TOP_BARS = 6


def _top(counts: dict, top: int = TOP_BARS) -> tuple[list[tuple[str, int]], str]:
    """The largest `top` (label, count) of a status count, and the sentence saying the rest are not shown ("" when all are)."""
    bars = sorted(((str(k).replace("_", " ").capitalize(), int(v)) for k, v in counts.items()), key=lambda kv: -kv[1])
    return bars[:top], (f"Top {top} of {len(bars)} statuses; others not shown." if len(bars) > top else "")


def chart_series(figures: dict | None, items: list[dict], stamp: str = "") -> list[dict]:
    """One entry per chart: {"title", "bars" (None when there is nothing to draw), "why" (the reason, for the box), "note" (whose items
    it counts, as of when, and any bars not shown)}. A figure the report could not read is NOT charted (its lines already say so: no
    new box); a figure that was read but cannot be charted, or whose every count is 0, gets a box with its reason."""
    figures = figures or {}
    when = f" As of {stamp} (UTC)." if stamp else ""
    boundary = str(figures.get("boundary") or "of the documents you may read")
    out: list[dict] = []

    def add(title: str, make, note: str) -> None:
        try:
            bars, extra = make()
        except (KeyError, TypeError, ValueError, AttributeError):
            out.append({"title": title, "bars": None, "why": "its figures could not be charted", "note": note + when})
            return
        full = " ".join(x for x in (note + when, extra) if x)
        if not any(v for _, v in bars):
            out.append({"title": title, "bars": None, "why": "every count is 0", "note": full})
        else:
            out.append({"title": title, "bars": bars, "why": "", "note": full})

    if (r := figures.get("reviews")) is not None:
        add("Document reviews", lambda: ([("Running", int(r["running"])), ("Awaiting decision", int(r["awaiting_decision"])),
                                          ("Signed", int(r["done"]))], ""),
            (f"Newest review (general or rule-check) of each of {r['papers_with_a_review']} paper{'' if r['papers_with_a_review'] == 1 else 's'} with a review; counts {boundary}."
             if r.get("papers_with_a_review") is not None else f"Newest review of each paper; counts {boundary}."))
    if (q := figures.get("queries")) is not None:
        add("Technical queries and CFCs", lambda: ([("Waiting", int(q["waiting"])), ("Drafted", int(q["drafted"])),
                                                    ("Answered", int(q["answered"]))], ""),
            "Queries you may see.")
    if (f := figures.get("findings")) is not None:
        add("Review findings by status", lambda: _top(f["by_status"]), f"Counted over {f.get('boundary') or boundary}.")
    by_status: dict[str, int] = {}
    for item in items:
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
    add("Deliverables by status", lambda: _top(by_status), f"Deliverables; counts {boundary}.")
    return out


@pdf_guard.guarded  # re-entrant: the report that calls it holds the same lock
def chart_png(title: str, bars: list[tuple[str, int]]) -> bytes:
    """One bar chart as a PNG picture, drawn with the PDF library itself (no other chart library on the Mac): thin bars from a zero
    baseline, the count above each bar, its label below, a recessive baseline, the title naming the one series."""
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=CHART_W, height=CHART_H)
        ink, muted, bar = (0.12, 0.16, 0.2), (0.4, 0.43, 0.47), (0.07, 0.23, 0.32)
        page.insert_text((6, 14), title, fontsize=9, fontname="hebo", color=ink)
        top, base, left, right = 34.0, CHART_H - 30, 10.0, CHART_W - 10
        page.draw_line((left, base), (right, base), color=(0.75, 0.77, 0.8), width=0.6)
        most = max(v for _, v in bars) or 1
        slot = (right - left) / len(bars)
        width = min(34.0, slot * 0.55)
        for n, (label, value) in enumerate(bars):
            x = left + slot * n + (slot - width) / 2
            h = (base - top) * value / most
            if h > 0:
                page.draw_rect(pymupdf.Rect(x, base - h, x + width, base), color=None, fill=bar, radius=0.08 if h > 6 else None)
            count = str(value)
            page.insert_text((x + width / 2 - pymupdf.get_text_length(count, fontname="hebo", fontsize=8) / 2, base - h - 3), count,
                             fontsize=8, fontname="hebo", color=ink)
            page.insert_textbox(pymupdf.Rect(left + slot * n, base + 3, left + slot * (n + 1), base + 27), label, fontsize=7, fontname="helv",
                                color=muted, align=1)
        return page.get_pixmap(matrix=pymupdf.Matrix(3, 3)).tobytes("png")
    finally:
        doc.close()


@pdf_guard.guarded
def _box_text(page, rect, text: str, *, fontsize: float, fontname: str, color, align: int = 0) -> None:
    """Text in a box, never silently cut: `insert_textbox` answers a negative number when the text did not fit, so the size is reduced
    step by step; at the smallest size the text is written as wrapped lines below the box instead of being dropped."""
    size = fontsize
    while size >= 5:
        if page.insert_textbox(rect, text, fontsize=size, fontname=fontname, color=color, align=align) >= 0:
            return
        size -= 1
    for k, part in enumerate(_wrap(text, rect.width, 5, fontname)):
        page.insert_text((rect.x0, rect.y0 + 6 + 6 * k), part, fontsize=5, fontname=fontname, color=color)


@pdf_guard.guarded
def _wrap(text: str, width: float, fontsize: float = 10, fontname: str = "helv") -> list[str]:
    """`text` as lines no wider than `width` points (a word longer than a line is cut at the width)."""
    if pymupdf.get_text_length(str(text), fontname=fontname, fontsize=fontsize) <= width:
        return [str(text)]  # fits: kept exactly as written
    lines: list[str] = []
    cur = ""
    for word in str(text).split():
        while pymupdf.get_text_length(word, fontname=fontname, fontsize=fontsize) > width:
            cut = len(word)
            while cut > 1 and pymupdf.get_text_length(word[:cut], fontname=fontname, fontsize=fontsize) > width:
                cut -= 1
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:cut])
            word = word[cut:]
        trial = f"{cur} {word}".strip()
        if cur and pymupdf.get_text_length(trial, fontname=fontname, fontsize=fontsize) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + [cur] if cur else lines or [""]


@pdf_guard.guarded
def render_management_report(*, allowed_document_ids: frozenset[str] | None = None, figures: dict | None = None) -> Path:
    """Export the dashboard figures, current WBS, overdue, and reminder controls as a PDF with page numbers.

    `figures` come from `management_figures.collect` (the dashboard's own functions); the report only prints them."""
    items = list_items(allowed_document_ids=allowed_document_ids)
    alerts_now = alerts(allowed_document_ids=allowed_document_ids)
    reminders = reminder_events(allowed_document_ids=allowed_document_ids)
    report_dir = settings.data_dir / "management_reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / f"management-report-{uuid.uuid4()}.pdf"
    pdf = pymupdf.open()
    stamp = _now()
    page = pdf.new_page()
    page.insert_text((48, 52), "EPC MANAGEMENT REPORT", fontsize=18, fontname="hebo", color=(0.07, 0.23, 0.32))
    page.insert_text((48, 74), f"Generated: {stamp} (UTC)", fontsize=9, fontname="helv", color=(0.3, 0.35, 0.4))
    page.insert_text((48, 88), "Team copy: AI, to be checked. Not for the contractor.", fontsize=9, fontname="helv", color=(0.3, 0.35, 0.4))
    y = 118

    def room(need: float) -> None:
        nonlocal page, y
        if y + need > 770:
            page = pdf.new_page()
            y = 56

    for label, value in _figure_lines(figures):
        room(16)
        heading = not value and not label.startswith("  ") and not label.startswith("Every")
        if heading:
            y += 6
            page.insert_text((48, y), label, fontsize=11, fontname="hebo")
        elif not value:
            for k, part in enumerate(_wrap(label, 500, 8.5, "heit")):
                if k:
                    y += 11
                    room(11)
                page.insert_text((48, y), part, fontsize=8.5, fontname="heit", color=(0.3, 0.35, 0.4))
        else:
            page.insert_text((48, y), label, fontsize=10, fontname="helv")
            wrapped = _wrap(value, 548 - 330)  # a long value is wrapped inside the page width, never run off its edge
            for k, part in enumerate(wrapped):
                if k:
                    y += 12
                    room(12)
                page.insert_text((330, y), part, fontsize=10, fontname="helv")
        y += 16
    # the figures: a picture per chart, two to a row; a chart with nothing to draw says so in its place
    y += 6
    charts = chart_series(figures, items, stamp)
    note_lines = [_wrap(c["note"], CHART_W, 7, "heit") for c in charts]  # the boundary line under a picture, every word kept
    row_h = CHART_H + 8
    for n, chart in enumerate(charts):
        if n % 2 == 0:
            row_h = CHART_H + 8 + 9 * max(len(note_lines[m]) for m in range(n, min(n + 2, len(charts))))
            room(row_h)
        x = 48 if n % 2 == 0 else 48 + CHART_W + 20
        box = pymupdf.Rect(x, y, x + CHART_W, y + CHART_H)
        why = chart["why"]
        if chart["bars"]:
            try:
                page.insert_image(box, stream=chart_png(chart["title"], chart["bars"]))
            except (RuntimeError, ValueError) as exc:  # pymupdf's own errors: the box with the reason, never a silent gap
                log.warning("management report: a chart could not be drawn (%s)", type(exc).__name__)
                why = "the chart could not be drawn"
        if why:
            page.draw_rect(box, color=(0.8, 0.82, 0.85), width=0.6)
            page.insert_text((x + 6, y + 14), chart["title"], fontsize=9, fontname="hebo")
            _box_text(page, pymupdf.Rect(x + 6, y + 60, x + CHART_W - 6, y + 100), f"{NO_DATA} ({why}).", fontsize=9, fontname="heit",
                      color=(0.3, 0.35, 0.4), align=1)
        for k, part in enumerate(note_lines[n]):
            page.insert_text((x, y + CHART_H + 10 + 9 * k), part, fontsize=7, fontname="heit", color=(0.3, 0.35, 0.4))
        if n % 2 == 1:
            y += row_h
    if len(charts) % 2 == 1:
        y += row_h
    by_status: dict[str, int] = {}
    for item in items:
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
    y += 10
    lines = [
        f"Deliverables: {len(items)}",
        "Deliverable status: " + (", ".join(f"{k}={v}" for k, v in sorted(by_status.items())) or "none"),
        f"Overdue alerts: {len(alerts_now)}",
        f"Reminder events: {len(reminders)} (pending={sum(r['status'] == 'pending' for r in reminders)}, acknowledged={sum(r['status'] == 'acknowledged' for r in reminders)})",
        "",
        "Management control summary. Engineering findings remain evidence-linked in the submittal review report.",
    ]
    for line in lines:  # every line wrapped to the page width; a new page when the page is full, nothing dropped
        for part in _wrap(line, 500, 11) if line else [""]:
            room(18)
            y += 16
            page.insert_text((48, y), part, fontsize=11, fontname="helv")
    y += 12
    for alert in alerts_now:
        text = f"{alert['wbs_code']} · {alert['title']} · {alert['days_overdue']} days overdue · escalation {alert['escalation_level']}"
        for part in _wrap(text, 500, 9):
            room(14)
            page.insert_text((48, y), part, fontsize=9, fontname="helv", color=(0.55, 0.18, 0.02))
            y += 12
        y += 6
    total = len(pdf)
    for n, pg in enumerate(pdf, start=1):
        pg.insert_text((48, 818), f"RAG Intelligence System · management report · {stamp}", fontsize=8, fontname="helv", color=(0.4, 0.4, 0.4))
        pg.insert_text((500, 818), f"Page {n} of {total}", fontsize=8, fontname="helv", color=(0.4, 0.4, 0.4))
    pdf.save(str(path))
    pdf.close()
    return path
