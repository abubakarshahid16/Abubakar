"""Small, scope-aware search over EPC workflow records.

B42. Every branch here now narrows through the SAME mask before a row is read.
Three things were wrong, and they were one mistake at three strengths:

* **The stakeholder branch never consulted the mask at all.** The route built a
  correct scope and passed it in; this branch discarded it and returned every
  user's email and display name through `deliverable_stakeholders`. It is
  reachable from the UI, which offers `stakeholder` in its own `kind` selector.
  A stakeholder is now visible only through a deliverable the caller may read -
  people are scoped by the documents they are attached to, because that is the
  only relationship this table records.
* **`allowed_document_ids` defaulted to `None`, meaning EVERYTHING.** It is now
  required. `access.unrestricted_scope()` deliberately materialises every id
  rather than passing `None`, so "the enforcement path is IDENTICAL in both
  modes"; a permissive default here reintroduced exactly the short-circuit that
  module went out of its way to remove. Every sibling - `applicability`,
  `comparison`, `answer`, `acronyms`, `claude_selection`, `corpus` - declares it
  required, and this module was the one outlier.
* **Rows belonging to no document were admitted to every scoped result.**
  `access.py:105-111` gives an unowned row to the admin capability and to nobody
  else. The two rules disagreed; `include_unowned` makes them agree, and it is
  required too, so the caller states the decision rather than inheriting it.

An empty scope means NOTHING, never everything - and it no longer returns early
from the whole function, which used to make the answer depend on which `kind`
was asked for.
"""
from __future__ import annotations

from . import deliverables, review, risks
from .db import connect


def _scope_sql(column: str, allowed_document_ids: frozenset[str],
               include_unowned: bool) -> tuple[str, list[object]]:
    """The mask as a WHERE fragment, applied in SQL before any row is read.

    Never returns an empty fragment: a caller with no grants and no claim on
    the unowned rows gets `1=0`, which is "nothing" spelled so that a future
    edit cannot turn it into "everything" by dropping a clause.
    """
    parts: list[str] = []
    args: list[object] = []
    if allowed_document_ids:
        marks = ",".join("?" for _ in allowed_document_ids)
        parts.append(f"{column} IN ({marks})")
        args.extend(sorted(allowed_document_ids))
    if include_unowned:
        parts.append(f"{column} IS NULL")
    if not parts:
        return " AND 1=0", []
    return " AND (" + " OR ".join(parts) + ")", args


_KINDS = ("deliverable", "finding", "risk", "stakeholder")


def search(query: str, *, allowed_document_ids: frozenset[str],
           include_unowned: bool, kind: str | None = None, exclude_run_ids=None) -> list[dict]:
    """Records matching `query`, never more than the caller may read.

    `include_unowned` is the admin capability's entitlement to rows with no
    document, and comes from `AccessScope.is_admin` - which is already
    "unrestricted or holds admin", the same test `owns_conversation` applies.
    """
    term = f"%{query.strip()}%"
    if not query.strip():
        return []
    # #1105: it reads these modules' tables, and can be the first call on a
    # fresh database; it must not fail on a table not created yet.
    for module in (deliverables, review, risks):
        module.ensure_schema()
    out: list[dict] = []
    if kind in (None, "deliverable"):
        where, scope_args = _scope_sql("document_id", allowed_document_ids,
                                       include_unowned)
        sql = ("SELECT id, 'deliverable' AS kind, title AS label, wbs_code,"
               " document_id FROM deliverables"
               " WHERE (title LIKE ? OR wbs_code LIKE ?)" + where)
        out.extend(dict(row) for row in
                   connect().execute(sql, [term, term, *scope_args]).fetchall())
    if kind in (None, "finding"):
        # Findings are never unowned: `review_findings.document_id` is NOT NULL
        # in the schema, so there is no unowned row for the admin rule to reach.
        # Passing False rather than `include_unowned` states that in code.
        where, scope_args = _scope_sql("document_id", allowed_document_ids, False)
        # A grant on the SUBMITTAL is not a grant on the STANDARD the finding
        # was compared against. `requirement` and `required_action` carry the
        # standard's wording, and the label is returned verbatim, so a caller
        # without a grant on the standard must not match on or read them. The
        # same rule `review.withhold_unreadable_standards` applies to a read,
        # applied here in SQL so a LIKE cannot probe the withheld text. A
        # standard that no longer exists as a document is left visible, as
        # there it has no grant to test.
        where += (" AND (standard_document_id IS NULL"
                  " OR standard_document_id NOT IN (SELECT id FROM documents)")
        if allowed_document_ids:
            marks = ",".join("?" for _ in allowed_document_ids)
            where += f" OR standard_document_id IN ({marks})"
            scope_args = [*scope_args, *sorted(allowed_document_ids)]
        where += ")"
        # rule 5, the run gate (`readable_refs`): a run that used a book the caller cannot open shows none of its findings.
        # Not handed the gated runs, they are worked out from the grants (fail closed).
        from . import readable_refs

        gated = (readable_refs.gated_runs(allowed_document_ids) if exclude_run_ids is None else exclude_run_ids)
        gate_sql, gate_args = readable_refs.run_filter_sql(gated)
        where += gate_sql
        scope_args = [*scope_args, *gate_args]
        sql = ("SELECT id, 'finding' AS kind, finding AS label,"
               " NULL AS wbs_code, document_id FROM review_findings"
               " WHERE (finding LIKE ? OR requirement LIKE ?"
               " OR required_action LIKE ?)" + where)
        out.extend(dict(row) for row in
                   connect().execute(sql, [term, term, term, *scope_args]).fetchall())
    if kind in (None, "risk"):
        where, scope_args = _scope_sql("document_id", allowed_document_ids,
                                       include_unowned)
        sql = ("SELECT id, 'risk' AS kind, title AS label, NULL AS wbs_code,"
               " document_id FROM risks"
               " WHERE (title LIKE ? OR description LIKE ? OR risk_type LIKE ?)"
               + where)
        out.extend(dict(row) for row in
                   connect().execute(sql, [term, term, term, *scope_args]).fetchall())
    if kind in (None, "stakeholder"):
        # Scoped through the deliverable the person is attached to. The join is
        # the mask: a stakeholder reachable by no readable deliverable is not
        # reachable at all, so an unmatched person cannot fall through it.
        where, scope_args = _scope_sql("d.document_id", allowed_document_ids,
                                       include_unowned)
        sql = ("SELECT DISTINCT u.id, u.email, u.display_name FROM users u"
               " JOIN deliverable_stakeholders ds ON ds.user_id = u.id"
               " JOIN deliverables d ON d.id = ds.deliverable_id"
               " WHERE (u.email LIKE ? OR u.display_name LIKE ?)" + where)
        out.extend(
            dict(row) | {"kind": "stakeholder",
                         "label": row["display_name"] or row["email"],
                         "wbs_code": None, "document_id": None}
            for row in connect().execute(sql, [term, term, *scope_args]).fetchall())
    # EVERY MATCH, NEVER A SILENT CUT (order 117 item 5): this used to end in
    # `out[:100]`, so a 101st match vanished and `/records` said "Found 100".
    # The route pages it and states the total; the order is fixed so a page
    # is the same page each time.
    out.sort(key=lambda row: (_KINDS.index(row["kind"]), str(row["id"])))
    return out
