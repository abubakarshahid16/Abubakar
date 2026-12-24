"""Request-scoped authorisation. Computed once, server-side, per request.

WHAT THIS MODULE REFUSES TO DO, and why each refusal is load-bearing:

  * It never reads a SCOPE from anything the client sends. Identity may come
    from the request - that is what a bearer token is - but the set of
    documents that identity may see is derived server-side from the grant
    tables and from nothing else. The distinction is the whole design: a
    client can claim who it is, and the server decides what that means.
    Anything the client could write, the client could widen.

  * It never caches a scope in module state. A module-level dict or a mutable
    default keyed by "current user" is shared across concurrent requests, and
    under two simultaneous requests from different roles it hands one of them
    the other's documents. That is a confidentiality failure that no test of a
    single request can see, which is why `test_two_concurrent_requests_never_
    share_scope` exists and why it runs them genuinely in parallel.

  * It never defaults to "everything". `AccessScope` has no default
    constructor argument. A scope must be built by a function that names where
    it came from - `scope_for_user` from the grant tables, or
    `unrestricted_scope` which says in its own name that it is not restricting
    anything.

DENY BY DEFAULT is a property of the schema (there is no row meaning
"everyone"), so this module cannot accidentally widen a scope: the only way to
see a document is a `document_role_access` row reachable through `user_roles`.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Request

from .config import settings
from .db import connect

#: Authentication is not wired into the routes yet, and every existing test
#: runs with it off. `disabled` must therefore keep behaving exactly as the
#: system did before this module existed - which is also what makes the
#: rollback a config change rather than a revert.
AUTH_DISABLED = "disabled"
AUTH_REQUIRED = "demo_required"

#: The one capability role. Same spelling as `admin.ADMIN_ROLE`, asserted by
#: test_conversations_ownership so the two can never drift into two concepts.
#: Not imported from admin.py: that module resolves identity through auth and
#: would pull the whole admin surface into every request's scope resolution.
ADMIN_CAPABILITY = "admin"


@dataclass(frozen=True, slots=True)
class AccessScope:
    """What one request is allowed to see. Immutable, and never global.

    `allowed_document_ids` is the whole authorisation decision, resolved before
    any retrieval runs. Frozen so a downstream caller cannot widen it: a
    mutable set passed through five layers is a set that eventually gets
    `.update()` called on it by something trying to be helpful.
    """

    user_id: str | None
    allowed_document_ids: frozenset[str]
    #: True only for the unauthenticated development mode. Recorded so a route
    #: or a test can assert which kind of scope it is holding rather than
    #: inferring it from the size of the id set.
    unrestricted: bool = False
    #: Names of the CAPABILITY roles this identity holds (`roles.kind =
    #: 'capability'`), from the grant tables like everything else here. Today
    #: that is `admin` or nothing. Carried on the scope so the routes never
    #: re-derive "is this caller an admin" from a second source.
    capabilities: frozenset[str] = frozenset()
    #: Technical-query attachments this person could read but that nobody has filed into the library (`technical_queries.unfiled_attachment_ids`).
    #: They are NOT in `allowed_document_ids`, so search, Chat, the review picker and the approval routes never see them; only the technical-query
    #: screens ask `may_read_attachment`.
    query_attachment_ids: frozenset[str] = frozenset()

    def may_read(self, document_id: str) -> bool:
        return document_id in self.allowed_document_ids

    def may_read_attachment(self, document_id: str) -> bool:
        return document_id in self.allowed_document_ids or document_id in self.query_attachment_ids

    @property
    def readable_with_attachments(self) -> frozenset[str]:
        return self.allowed_document_ids | self.query_attachment_ids

    @property
    def is_admin(self) -> bool:
        return self.unrestricted or ADMIN_CAPABILITY in self.capabilities

    def owns_conversation(self, owner_user_id: str | None) -> bool:
        """THE ownership rule for conversations. Every /api/conversations route
        goes through this and nothing else decides it (#81, #80).

          * unrestricted (auth off)     -> yes, as the system always behaved
          * no identity                 -> no, whatever the row says
          * the row's owner is me       -> yes
          * the row has NO owner        -> yes ONLY for the admin capability
          * anyone else's               -> no

        The NULL-owner branch is the DECISION for the 81 legacy rows written
        before ownership was stamped: plan line 1017 says "deny them to
        ordinary users", and they are assigned to the admin capability - not
        ordinary, and already holding every document grant. Nobody else can
        ever own NULL: `None == user_id` is false for every real user, and an
        unidentified caller is refused a line earlier.

        The list route cannot call this per row without dropping rows in
        Python after a LIMIT - the leak /api/documents already documents - so
        it uses `conversation_filter`, which is this same rule spelled as a
        WHERE clause. Change one and the test file changes the other.
        """
        if self.unrestricted:
            return True
        if self.user_id is None:
            return False
        if owner_user_id == self.user_id:
            return True
        return owner_user_id is None and self.is_admin

    def conversation_filter(self) -> tuple[str | None, bool] | None:
        """`owns_conversation` as a query filter: `(owner_user_id,
        include_unowned)`, or None meaning no filter (unrestricted). An
        unidentified caller filters on owner None, which no row can match
        in SQL, and never includes the unowned - so it sees nothing."""
        if self.unrestricted:
            return None
        return (self.user_id, self.user_id is not None and self.is_admin)


def _unfiled_attachments() -> frozenset[str]:
    """The technical-query attachments nobody has filed into the library: kept out of every scope's readable set (see `AccessScope`)."""
    from . import technical_queries

    try:
        return technical_queries.unfiled_attachment_ids(connect())
    except sqlite3.Error:
        return frozenset()


def _held_out() -> frozenset[str]:
    """Documents an administrator held out of search (`correspondence_store.held_out_ids`): out of every scope, a filter that only narrows."""
    from . import correspondence_store

    try:
        return correspondence_store.held_out_ids(connect())
    except sqlite3.Error:
        return frozenset()


def held_out_ids() -> frozenset[str]:
    """The same papers, for a screen that says how many there are (never which)."""
    return _held_out()


def _ids(sql: str, params: tuple = ()) -> frozenset[str]:
    """The `id` column of `sql`, read as ONE row. Every request asks this for the whole library, and Python hands its turn to another
    thread at every row it fetches: with background work running, 2,000 rows cost a page seconds (24 Dec 2026)."""
    return frozenset(json.loads(connect().execute(f"SELECT json_group_array(id) FROM ({sql}) WHERE id IS NOT NULL", params).fetchone()[0]))


def unrestricted_scope() -> AccessScope:
    """Every document. Named so it can never be reached by accident.

    Used when AUTH_MODE is `disabled`, which is the default and what every
    pre-existing test runs under. It is a real scope object rather than a
    `None` meaning "no filtering", so the enforcement path is IDENTICAL in both
    modes - the filter always runs, and only its contents differ. A `None`
    short-circuit would mean the enforced path was never exercised by the
    tests that run with auth off, which is most of them.
    """
    ids = _ids("SELECT id FROM documents")
    apart = _unfiled_attachments() & ids
    held = _held_out()
    return AccessScope(user_id=None, allowed_document_ids=ids - apart - held, unrestricted=True, query_attachment_ids=apart - held)


def scope_for_user(user_id: str) -> AccessScope:
    """Everything `user_id` may read, from the grant tables alone.

    One query, deliberately. A fallback branch in Python - "if the join
    returned nothing, try X" - is where a deny-by-default schema turns into an
    allow-by-accident system.
    """
    conn = connect()
    ids = _ids(
        """SELECT DISTINCT dra.document_id AS id
           FROM user_roles ur
           JOIN document_role_access dra ON dra.role_id = ur.role_id
           WHERE ur.user_id = ? AND dra.permission = 'read'""",
        (user_id,),
    )
    # A second query for a different question - "which capabilities does this
    # identity hold" - not a fallback for the first. `kind` is re-asserted for
    # the admin role on every init_db, so a role named admin is always found.
    capabilities = frozenset(
        r["name"]
        for r in conn.execute(
            """SELECT r.name FROM user_roles ur JOIN roles r ON r.id = ur.role_id
               WHERE ur.user_id = ? AND r.kind = 'capability'""",
            (user_id,),
        )
    )
    apart = _unfiled_attachments() & ids
    held = _held_out()
    return AccessScope(user_id=user_id, allowed_document_ids=ids - apart - held,
                       capabilities=capabilities, query_attachment_ids=apart - held)


def disciplines_for(document_id: str) -> list[str]:
    """The disciplines a document is granted to - what the Documents screen
    shows as its category.

    Lives here because the grant tables are the single source of truth for
    "who may read this", and a category shown anywhere else would be a second
    one. Capabilities are excluded on purpose: `admin` holds every document,
    so listing it would badge every card "admin" and say nothing. Sorted, so
    two cards granted to the same disciplines read the same.
    """
    return [
        r["name"]
        for r in connect().execute(
            """SELECT DISTINCT r.name
               FROM document_role_access dra
               JOIN roles r ON r.id = dra.role_id
               WHERE dra.document_id = ? AND dra.permission = 'read'
                 AND r.kind = 'discipline'
               ORDER BY r.name""",
            (document_id,),
        )
    ]


def empty_scope(user_id: str | None = None) -> AccessScope:
    """Sees nothing. The correct answer for an unidentified caller when
    AUTH_MODE requires identity - not an error, and not everything."""
    return AccessScope(user_id=user_id, allowed_document_ids=frozenset())


def upload_admin_role(user_id: str) -> tuple[str, bool]:
    """Return the admin role and whether ``user_id`` holds it.

    This preflight runs before bytes are accepted, preventing an incomplete
    access configuration from creating a document that nobody can manage.
    """
    conn = connect()
    role = conn.execute("SELECT id FROM roles WHERE name = 'admin'").fetchone()
    if role is None:
        raise RuntimeError("the admin role is not configured")
    held = conn.execute(
        "SELECT 1 FROM user_roles WHERE user_id = ? AND role_id = ?",
        (user_id, role["id"]),
    ).fetchone()
    return str(role["id"]), held is not None


def is_admin(user_id: str | None) -> bool:
    if not user_id:
        return False
    with connect() as conn:
        return conn.execute(
            """SELECT 1 FROM user_roles ur JOIN roles r ON r.id = ur.role_id
               WHERE ur.user_id = ? AND r.name = 'admin' LIMIT 1""",
            (user_id,),
        ).fetchone() is not None


class UploadDisciplineRefused(ValueError):
    """An upload that names no discipline, or one the uploader may not choose."""


def upload_discipline_choices(user_id: str) -> dict[str, list[str]]:
    """Which disciplines `user_id` may make an upload visible to (#609).

    `default` is the uploader's own disciplines, so their upload stays on
    their own screen. `choices` is the same list for an engineer, because
    sharing a document with a discipline you are not in is a grant, and grants
    belong to an administrator. An administrator may choose any discipline.
    Capabilities (`admin`) are never a choice: every administrator already
    holds every document, so it says nothing about who else can see it.
    """
    conn = connect()
    own = [r["name"] for r in conn.execute(
        """SELECT r.name FROM roles r JOIN user_roles ur ON ur.role_id = r.id
           WHERE ur.user_id = ? AND r.kind = 'discipline' ORDER BY r.name""",
        (user_id,))]
    if is_admin(user_id):
        choices = [r["name"] for r in conn.execute(
            "SELECT name FROM roles WHERE kind = 'discipline' ORDER BY name")]
    else:
        choices = own
    return {"choices": choices, "default": own}


def resolve_upload_disciplines(user_id: str, requested: list[str] | None) -> list[str]:
    """The role ids an upload will be granted to, or `UploadDisciplineRefused`.

    Called BEFORE the bytes are stored, so a refused upload leaves nothing
    behind: no document, no job, and no orphan only an administrator can see.
    An unknown name and a name the uploader may not choose get the same
    answer, so the refusal does not confirm which disciplines exist.
    """
    names = sorted({n.strip() for n in (requested or []) if n and n.strip()})
    if not names:
        raise UploadDisciplineRefused(
            "choose at least one discipline that may see this document; "
            "a document no discipline can see is invisible in every search")
    allowed = set(upload_discipline_choices(user_id)["choices"])
    if any(n not in allowed for n in names):
        raise UploadDisciplineRefused(
            "a chosen discipline is not one you may share uploads with; "
            "choose from your own disciplines or ask an administrator")
    rows = connect().execute(
        "SELECT id FROM roles WHERE kind = 'discipline' AND name IN (%s)"
        % ",".join("?" * len(names)), names).fetchall()
    return sorted(str(r["id"]) for r in rows)


def write_upload_grants(conn, document_id: str, admin_role_id: str | None, role_ids: list[str],
                        actor_user_id: str) -> None:
    """A new upload's grants - the administrator capability's (so an administrator can always manage it) and
    the disciplines its uploader chose - written on the CALLER'S connection, inside the caller's transaction.
    `upload.ingest` calls it in the same transaction that inserts the document row, so a crash or restart
    can never leave a stored document visible to nobody (#79): the row and its grants commit together or
    not at all."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    for role_id in ([admin_role_id] if admin_role_id else []) + list(role_ids):
        conn.execute(
            """INSERT OR IGNORE INTO document_role_access
                   (document_id, role_id, permission, granted_at, granted_by)
               VALUES (?, ?, 'read', ?, ?)""",
            (document_id, role_id, now, actor_user_id),
        )


def grant_uploaded_document_to_disciplines(
    document_id: str, role_ids: list[str], actor_user_id: str
) -> None:
    """Make a new upload readable by the disciplines its uploader chose."""
    with connect() as conn:
        write_upload_grants(conn, document_id, None, role_ids, actor_user_id)


def grant_uploaded_document_to_admin(
    document_id: str, admin_role_id: str, actor_user_id: str
) -> None:
    """The administrator capability's grant on every new upload, so an
    administrator can always manage it. Its disciplines come from
    `grant_uploaded_document_to_disciplines`."""
    with connect() as conn:
        write_upload_grants(conn, document_id, admin_role_id, [], actor_user_id)


def copy_grants(conn, parent_id: str, child_id: str) -> None:
    """A part of a merged PDF (`merged_split`) is readable by EXACTLY the roles that read its parent: the same
    rows, never one more. Rule 5: a part is never wider than the file it came from. A grant written on the
    parent later reaches its parts by the trigger `trg_merged_part_grants` (db.py), whatever path wrote it."""
    conn.execute(
        """INSERT OR IGNORE INTO document_role_access
               (document_id, role_id, permission, granted_at, granted_by)
           SELECT ?, role_id, permission, granted_at, granted_by
           FROM document_role_access WHERE document_id = ?""",
        (child_id, parent_id),
    )


# --------------------------------------------------------------- the hook

#: How a request's identity is resolved, injected rather than imported.
#:
#: Login does not exist yet and is deliberately not built here: it is the easy
#: part, and it is the part that would make this feature feel finished while
#: the enforcement was still untested. Tests install their own resolver, which
#: is also how the concurrency test drives two different users at once.
_resolve_user_id = None


def set_user_resolver(fn) -> None:
    """Install the identity resolver. Called by the auth layer, or by a test."""
    global _resolve_user_id
    _resolve_user_id = fn


def request_identity(request: Request) -> str | None:
    """Who this request says it is, through the SAME resolver `current_scope`
    uses - or None. Under `disabled` nobody has to identify, so this is only
    meaningful where `settings.auth_mode != AUTH_DISABLED`."""
    if _resolve_user_id is None:
        return None
    return _resolve_user_id(request) or None


def current_scope(request: Request) -> AccessScope:
    """The scope for THIS request. The single place a scope is created.

    Every route depends on this and nothing builds an AccessScope any other
    way, so there is exactly one line in the system where "what may this
    request see" is decided.

    The resolver is handed the Request because that is where identity lives -
    a bearer token, a session cookie - and reading it per request is what makes
    the scope request-local by construction. Note the distinction that matters:
    IDENTITY comes from the request, and the SCOPE is then derived server-side
    from the grant tables. A client can claim who it is; it can never state
    what it may see.
    """
    if settings.auth_mode == AUTH_DISABLED:
        return unrestricted_scope()
    if _resolve_user_id is None:
        return empty_scope()
    user_id = _resolve_user_id(request)
    if not user_id:
        return empty_scope()
    return scope_for_user(user_id)
