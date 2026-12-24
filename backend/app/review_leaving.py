"""The documents a Claude review of one paper may send, worked out BEFORE the start, for the caller's access scope (owner decision,
12 Nov 2026, #1584: "the screen lists every document that will leave the Mac before the review starts").

`leaving_for` answers `documents.leaving` of `review_engine.plan_for`: the paper, the held rule books the AI reviewer may ask
rules from (cited by the paper, or governing its equipment type), the cited specifications on the approved list and the papers
the user chose for a general review; each with its display title, kind and why. `not_sent` lists what a review cites that will NOT
go, and why. A document the caller may not read is counted, never named (CLAUDE.md rule 5: intersection, never union).

The rule books are the review's own selection (`applicability.select`, read-only, without its model step); cited specifications and
contracts are matched by `standard_ids.cited_standards` and `applicability.find_standard`.
This module only decides what is LISTED. What is sent stays under `claude_approved.refusal` and, with a stored list
(`review_shown`), only what the list names. It reads page text to find citations and returns no text of it.
"""

from __future__ import annotations

import logging
import sqlite3

from . import aim_round2, claude_approved

log = logging.getLogger(__name__)

OTHER_DOCUMENT = "document"
PAPER, RULE_BOOK, SPECIFICATION, PROJECT_PAPER, CONTRACT = (
    "paper",
    "rule book",
    "specification",
    "project paper",
    "contract",
)
WHY_PAPER = "paper under review"
WHY_CITED = "cited by the paper"
WHY_GOVERNS = "governs the equipment type"
#: Said beside a held company book that is another owner's on the plan's list (`aim_review.book_owner`).
BASIS_WORDS_PLAN = "a company standard of a family that neither this paper nor its contract cites: reference practice only, applicability to be confirmed"
WHY_CHOSEN = "chosen by you for this review"
WHY_EARLIER_SCOPE = "applied by scope in the last review of this paper"
CONTRACT_WORDS = "a contract goes to Claude only when you choose Claude for the review"
NOT_HELD = "not held in the library"
BLOCKED_WORDS = "blocked by the owner"
NOT_APPROVED_BOOK = "not approved for Claude; the owner approves it"
NOT_APPROVED_SPEC = "a specification that is not on the owner's approved list"
NOT_READABLE = "documents you may not read"
LOCAL_WORDS = "Nothing leaves this Mac"
#: Why a standard the review's own selection applies is on the list, by the method that chose it.
METHOD_WORDS = {
    "referenced": "cited by the paper",
    "possible_citation": "possibly cited by the paper",
    "governing_standard": "governs the equipment type",
    "equipment_type": "applies by equipment type",
    "service": "applies by service",
    "project": "applies by project",
    "scope": "applies by scope",
    "equipment_rules": "holds rules tagged for the equipment type",
    "manual": "added by an engineer",
}


def _title(row) -> str:
    return str(row["filename"] or "")


def _doc_rows(conn, ids) -> dict[str, dict]:
    ids = sorted({str(i) for i in ids if i})
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT d.id AS id, d.filename AS filename, d.sha256 AS sha256, c.document_role AS role"
        " FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"
        f" WHERE d.id IN ({marks})",
        ids,
    ).fetchall()
    return {r["id"]: dict(r) for r in rows}


def _specification_library(conn, paper_id: str) -> list[dict]:
    from . import applicability

    # ANY OTHER DOCUMENT the paper may cite (a specification, a contract, a procedure, a supporting document...), not the paper itself
    # and not a rule book the review's own selection covers (those come from `applicability.select`).
    rows = conn.execute(
        "SELECT d.id AS id, d.filename AS filename FROM documents d WHERE d.id != ?"
        " AND d.id NOT IN (SELECT DISTINCT standard_document_id FROM standard_requirements)",
        (paper_id,),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "filename": r["filename"],
            "document_number": applicability.library_identifier(r["filename"] or ""),
        }
        for r in rows
        if applicability.library_identifier(r["filename"] or "")
    ]


def _citations(conn, document_id: str) -> list[str]:
    """The standards the paper cites, in its own spelling (names of standards only, no paper text)."""
    from . import standard_ids

    text = "\n".join(
        r[0] or ""
        for r in conn.execute(
            "SELECT text FROM pages WHERE document_id = ? ORDER BY page_no",
            (document_id,),
        )
    )
    return standard_ids.cited_standards(text)


def _is_contract(document_id: str) -> bool:
    """By role or by the code's own kind decision (unreadable counts as a contract): the screen says so before the start."""
    from . import claude_auto_approve

    return bool(claude_auto_approve.is_contract_paper(document_id))


class _Gate:
    """What the send gate would say about one document, read once."""

    def __init__(self, facts, explicit: bool = False) -> None:
        #: The EXPLICIT choice of Claude is the consent for a listed document of any kind (owner, 12 Nov 2026, #1584). The block
        #: list is asked first and is never lifted by it.
        self.explicit = explicit
        self.approved = claude_approved.approved_hashes()
        self.enforced = bool(claude_approved.settings.claude_approved_list_enforced)
        self.auto = (
            claude_approved.auto_approve_on()
            and bool(facts.paper_approved)
            and not facts.is_contract
        )
        try:
            self.blocks = claude_approved.blocked_hashes()
            self.marked = claude_approved.marked_name_keys()
            self.unreadable = False
        except claude_approved.BlockListUnreadable:
            self.blocks, self.marked, self.unreadable = frozenset(), frozenset(), True

    def why_not(self, row: dict, kind: str) -> str | None:
        from . import claude_auto_approve

        sha = (row["sha256"] or "").strip().lower()
        if (
            self.unreadable
            or sha in self.blocks
            or claude_approved.name_is_blocked(row["filename"], self.marked)
        ):
            return BLOCKED_WORDS
        if self.explicit:
            return None
        if claude_auto_approve.is_contract_paper(row["id"]):
            return CONTRACT_WORDS  # Automatic never sends a contract by itself, a recorded yes or not
        if not self.enforced or sha in self.approved:
            return None
        if (
            kind == RULE_BOOK
            and self.auto
            and row["role"] == claude_approved.STANDARD_ROLE
        ):
            return None  # joins the list when the review starts (`claude_auto_approve`)
        return NOT_APPROVED_BOOK if kind == RULE_BOOK else NOT_APPROVED_SPEC


def leaving_for(
    conn,
    document_id: str,
    allowed: frozenset[str],
    facts,
    *,
    equipment_type: str | None,
    leaves: bool,
    project_ids=(),
    explicit: bool = False,
) -> dict:
    """`{"leaving": [...], "not_sent": [...], "not_readable": n, "count": {...}, "summary": str}`. Never raises: a fault yields an
    EMPTY leaving list with the reason (the screen then offers no Claude start)."""
    out: dict = {"leaving": [], "not_sent": [], "not_readable": 0}
    if not leaves:
        out["summary"] = LOCAL_WORDS
        return _finish(out)
    try:
        _fill(
            conn,
            document_id,
            allowed,
            facts,
            equipment_type,
            project_ids,
            out,
            explicit,
        )
    except (sqlite3.Error, ValueError, OSError) as exc:
        log.warning("review leaving list unreadable (%s)", type(exc).__name__)
        out["leaving"], out["not_sent"], out["not_readable"] = [], [], 0
        out["unreadable"] = True
        out["summary"] = (
            "The list of documents that would leave could not be worked out, so no Claude start is offered"
        )
        return _finish(out)
    out["summary"] = (
        f"{len(out['leaving'])} document(s) will be sent to Claude"
        if out["leaving"]
        else LOCAL_WORDS
    )
    return _finish(out)


def _finish(out: dict) -> dict:
    # a standard not held is said ONCE (one number spelled with or without a dash, "Pt-2" and "Part II", a table name and the AI's
    # longer name): the same key as the review's own not-held list (`book_names.unique_not_held`); a document that is held and not sent
    # for another reason is never touched
    from .aim_review import book_names, kept_out_books

    by_name = (NOT_HELD, kept_out_books.WAITING, kept_out_books.REPLACED)  # rows known by a name only
    named = [n for n in out["not_sent"] if n.get("reason") in by_name]
    keep = {id(n) for n in book_names.unique_not_held(named)}
    out["not_sent"] = [
        n for n in out["not_sent"] if n.get("reason") not in by_name or id(n) in keep
    ]
    out["count"] = {
        "leaving": len(out["leaving"]),
        "boundary": "documents you may read",
    }
    return out


def _fill(
    conn, document_id, allowed, facts, equipment_type, project_ids, out, explicit=False
) -> None:
    from . import applicability

    seen: set[str] = set()

    def put(row: dict, kind: str, why: str) -> None:
        if row["id"] in seen:
            return
        seen.add(row["id"])
        if row["id"] not in allowed:  # counted, never named
            out["not_readable"] += 1
            return
        reason = gate.why_not(row, kind)
        if reason:
            out["not_sent"].append(
                {
                    "id": row["id"],
                    "title": _title(row),
                    "kind": kind,
                    "why": why,
                    "reason": reason,
                }
            )
        else:
            out["leaving"].append(
                {
                    "id": row["id"],
                    "title": _title(row),
                    "kind": kind,
                    "why": why,
                    "contract": _is_contract(row["id"]),
                }
            )

    gate = _Gate(facts, explicit)
    paper = _doc_rows(conn, [document_id]).get(document_id)
    if paper is None or document_id not in allowed:
        return
    seen.add(document_id)
    out["leaving"].append(
        {
            "id": document_id,
            "title": _title(paper),
            "kind": PAPER,
            "why": WHY_PAPER,
            "contract": _is_contract(document_id),
        }
    )

    # THE RULE BOOKS: the review's own selection (`applicability.select`, the function the run calls), read-only and without the
    # step that asks a model. Every standard it would apply is listed, whatever method chose it. What only the model step would
    # add (a scope clause) is found during the run: it is held and the result says so (`claude_auto_approve.SHOWN_KEY`).
    chosen_by = applicability.select(
        document_id, allowed_document_ids=allowed, persist=False, ask_model=False
    )
    applied = [r for r in chosen_by["selected"] if r.get("included")]
    rows = _doc_rows(conn, [r["standard_document_id"] for r in applied])
    for r in applied:
        row = rows.get(r["standard_document_id"])
        if row is not None:
            kind = (
                SPECIFICATION
                if row["role"] == claude_approved.SPECIFICATION_ROLE
                else RULE_BOOK
            )
            put(row, kind, METHOD_WORDS.get(r["method"], "applies to this paper"))
    _earlier_scope_books(conn, document_id, allowed, put, rows_of=_doc_rows)
    for m in chosen_by["missing_references"]:
        out["not_sent"].append(
            {
                "name": m["identifier"],
                "kind": RULE_BOOK,
                "why": WHY_CITED,
                "reason": NOT_HELD,
            }
        )
    for g in chosen_by["governing_not_held"]:
        out["not_sent"].append(
            {
                "name": g["identifier"],
                "kind": RULE_BOOK,
                "why": WHY_GOVERNS,
                "reason": NOT_HELD,
            }
        )
    # CITED SPECIFICATIONS AND CONTRACTS (not selectable standards): named by the paper's own citations.
    cited = _citations(conn, document_id)
    specs = _specification_library(conn, document_id)
    spec_rows = _doc_rows(conn, [e["id"] for e in specs])
    for name in cited:
        hit = applicability.find_standard(specs, name)
        if hit is not None:
            role = spec_rows[hit["id"]]["role"]
            other = (
                CONTRACT
                if role == "CONTRACT_DOCUMENT"
                else SPECIFICATION
                if role == claude_approved.SPECIFICATION_ROLE
                else OTHER_DOCUMENT
            )
            put(spec_rows[hit["id"]], other, WHY_CITED)
    chosen = _doc_rows(conn, project_ids)
    for pid in project_ids:
        row = chosen.get(pid)
        if row is not None and pid not in seen:
            kind = (
                SPECIFICATION
                if row["role"] == claude_approved.SPECIFICATION_ROLE
                else PROJECT_PAPER
            )
            put(row, kind, WHY_CHOSEN)


#: The finished states of a run: the app writes "completed"; "complete" is kept because older rows and readers used it.
DONE = ("complete", "completed")


def last_rule_check_run(conn, document_id) -> str | None:
    """The paper's newest COMPLETED run that selected the applicable standards. One review start usually makes two runs: the rule
    check (it records the applicable standards) and, seconds later, the AI review, which reuses the rule check's selection and
    records none of its own; the newest completed run is then the AI run, and reading it found no books (live, 17 Nov 2026). So an
    AI run (told apart by its explicit marker, its job's stage `agent_review_gate.STAGE`, written with the run in one transaction
    by `agent_review_jobs`) counts only when it holds rows of its own: with no reusable rule check, `agent_review_jobs._scope_run_id`
    runs the selection inline under the AI run's id. A run without a job (older rule-check paths) counts. None: no such run."""
    from . import agent_review_gate, aim_review_store

    marks = ",".join("?" for _ in DONE)
    row = conn.execute(
        "SELECT r.id FROM review_runs r WHERE r.submittal_document_id = ? AND r.status IN ("
        + marks
        + ")"
        # a general review run (order 14) is not a rule check
        + aim_review_store.exclude(conn)
        + " AND (NOT EXISTS (SELECT 1 FROM jobs j WHERE j.review_run_id = r.id AND j.stage = ?)"
        " OR EXISTS (SELECT 1 FROM review_applicable_standards s WHERE s.review_run_id = r.id))"
        " ORDER BY r.started_at DESC, r.id DESC LIMIT 1",
        (document_id, *DONE, agent_review_gate.STAGE),
    ).fetchone()
    return row["id"] if row else None


def _earlier_scope_books(conn, document_id, allowed, put, rows_of) -> None:
    """The books the paper's last completed RULE-CHECK run applied by scope (the one step the plan cannot take without a model), so
    from the second review on nothing it found is lost. Only those still held in the library (selectable) and, by `put`, inside
    the caller's scope and approved or approvable as the gate says."""
    from . import standards

    last = last_rule_check_run(conn, document_id)
    if last is None:
        return
    ids = [
        r["standard_document_id"]
        for r in conn.execute(
            "SELECT standard_document_id FROM review_applicable_standards WHERE review_run_id = ?"
            " AND selection_method = 'scope' AND COALESCE(included, 1) = 1",
            (last,),
        )
    ]
    held = standards.selectable_standard_ids(allowed_document_ids=allowed)
    rows = rows_of(conn, [i for i in ids if i in held])
    for row in rows.values():
        kind = (
            SPECIFICATION
            if row["role"] == claude_approved.SPECIFICATION_ROLE
            else RULE_BOOK
        )
        put(row, kind, WHY_EARLIER_SCOPE)


GENERAL_BOOKS_NOTE = "chosen from the library's own records before the start; the general review uses only the books on this list"


def general_leaving(
    conn,
    document_id,
    allowed,
    facts,
    *,
    leaves: bool,
    explicit: bool,
    project_ids=(),
    on_app: bool = False,
) -> dict:
    """The general review's list (order 14, CONTRACT section 2): the paper and the rule books `aim_review.candidates` chooses from
    the library's own records (no model, no write), each through the same send gate as the older list; books not held are named
    as not sent; a book the caller may not read is counted, never named. Never raises (an EMPTY list with the reason). `on_app`:
    the plan puts the AI review on the connected Claude app (MCP), so the contract parts are listed in that lane's size."""
    out: dict = {"leaving": [], "not_sent": [], "not_readable": 0}
    if not leaves:
        out["summary"] = LOCAL_WORDS
        return _finish(out)
    try:
        _general_fill(
            conn, document_id, allowed, facts, out, explicit, project_ids, on_app
        )
    except (sqlite3.Error, ValueError, OSError, LookupError) as exc:
        log.warning("general review leaving list unreadable (%s)", type(exc).__name__)
        out.update(leaving=[], not_sent=[], not_readable=0, unreadable=True)
        out["summary"] = (
            "The list of documents that would leave could not be worked out, so no Claude start is offered"
        )
        return _finish(out)
    out["summary"] = (
        f"{len(out['leaving'])} document(s) will be sent to Claude"
        if out["leaving"]
        else LOCAL_WORDS
    )
    return _finish(out)


def book_why(book: dict) -> str:
    """The plan's reason for a listed book. A book marked as another owner's (`aim_review.book_owner`) is never said to govern
    (review of #2198): reference practice in place of "governs the equipment type". Wording only; what is sent is unchanged."""
    if book.get("other_owner"):
        from .aim_review import book_judgement

        # the AI judgement's own words for a book it judged (`book_judgement`), else the code's
        ai = book_judgement.why(book.get("other_owner_by"))
        if ai:  # with the AI's reason and page (`book_judgement.said`)
            return ai + str(book.get("other_owner_said") or "")
        return f"see also: {BASIS_WORDS_PLAN}; not governing for this paper"
    return str(book.get("why") or "")


def _general_fill(
    conn, document_id, allowed, facts, out, explicit, project_ids=(), on_app=False
) -> None:
    from . import aim_review, aim_review_store

    gate = _Gate(facts, explicit)
    paper = _doc_rows(conn, [document_id]).get(document_id)
    if paper is None or document_id not in allowed:
        return
    out["leaving"].append(
        {"id": document_id, "title": _title(paper), "kind": PAPER, "why": WHY_PAPER,
         "contract": _is_contract(document_id)}
    )  # fmt: skip
    found = aim_review.candidates(
        conn,
        document_id,
        allowed,
        aim_review_store.DbChecklistStore(conn),
        aim_review_store.unlisted_of_last(conn, document_id),
    )
    rows = _doc_rows(conn, [b["id"] for b in found.books])
    seen = {document_id}
    for book in found.books:
        row = rows.get(book["id"])
        if row is None or row["id"] in seen:
            continue
        seen.add(row["id"])
        if (
            row["id"] not in allowed
        ):  # candidates already narrows; counted, never named, if one ever slips through
            out["not_readable"] += 1
            continue
        kind = (
            SPECIFICATION
            if row["role"] == claude_approved.SPECIFICATION_ROLE
            else RULE_BOOK
        )
        entry = {
            "id": row["id"],
            "title": _title(row),
            "kind": kind,
            "why": book_why(book),
        }
        reason = gate.why_not(row, kind)
        if reason:
            out["not_sent"].append({**entry, "reason": reason})
        else:
            out["leaving"].append({**entry, "contract": _is_contract(row["id"])})
    out["not_readable"] += int(found.unreadable or 0)
    # the rule books of the kind that a FIRST review does not list, with the reason (a count; recorded with the plan)
    from .aim_review import book_names

    out["not_listed"] = book_names.not_listed(
        conn, document_id, found.kind, found.equipment_type, aim_review_store.unlisted_of_last(conn, document_id),
        aim_review_store.DbChecklistStore(conn), allowed,
    ) + list(found.left_out or [])  # fmt: skip
    _reference_papers(conn, document_id, allowed, gate, seen, out)
    proposed = _package_papers(conn, document_id, allowed, gate, seen, out)
    _offered_schedules(
        conn, document_id, allowed, gate, seen, out, project_ids, proposed
    )
    _contract_parts(
        conn, document_id, allowed, gate, seen, out, found.equipment_type, on_app
    )
    aim_round2.leaving_entry(conn, document_id, allowed, gate, seen, out)  # Round 2
    for n in found.not_held:
        out["not_sent"].append(
            {
                "name": str(n.get("name") or ""),
                "kind": RULE_BOOK,
                "why": str(n.get("why") or ""),
                "reason": str(n.get("reason") or NOT_HELD),
            }
        )


def _reference_papers(conn, document_id, allowed, gate, seen, out) -> None:
    """A contract's cited Schedules that ONE held paper of its package is, as reference papers (read, not rule books): listed before
    the start with why "cited by the paper; same package", through the same send gate as any contract. A part the caller may not
    read is counted, never named. Only for a contract paper; nothing for any other paper."""
    from .aim_review import references

    if not _is_contract(document_id):
        return
    refs, hidden = references.plan_entries(conn, document_id, allowed)
    out["not_readable"] += hidden
    rows = _doc_rows(conn, [r.doc_id for r in refs])
    for ref in refs:
        row = rows.get(ref.doc_id)
        if row is None or row["id"] in seen:
            continue
        seen.add(row["id"])
        entry = {
            "id": row["id"],
            "title": _title(row),
            "kind": references.KIND_WORDS,
            "why": references.WHY_REFERENCE,
            "part": ref.name,
        }
        reason = gate.why_not(row, references.KIND_WORDS)
        if reason:
            out["not_sent"].append({**entry, "reason": reason})
        else:
            out["leaving"].append({**entry, "contract": _is_contract(row["id"])})


def _package_papers(conn, document_id, allowed, gate, seen, out) -> set[str]:
    """A contract paper's own PACKAGE as context (`aim_review.contract_package.propose`, owner 2 Dec 2026): its general terms, the
    parts it names and the agreed clarifications, LISTED by default as reference papers with their reason, through the same send gate
    as any contract, so they are on the list shown before the start and in the run's consent. A package paper the caller may not read
    is counted, never named. Returns the ids proposed. Nothing for a paper that is not a contract."""
    from app import agent_review_standards

    from .aim_review import contract_package, references

    if not _is_contract(document_id):
        return set()
    pages = agent_review_standards.read_book(conn, document_id).pages
    pack = contract_package.propose(conn, document_id, pages, allowed)
    out["not_readable"] += pack.hidden
    _package_counts(pack, out)
    rows = _doc_rows(conn, [p.doc_id for p in pack.found])
    for p in pack.found:
        row = rows.get(p.doc_id)
        if row is None or row["id"] in seen:
            continue
        seen.add(row["id"])
        entry = {
            "id": row["id"],
            "title": _title(row),
            "kind": references.KIND_WORDS,
            "why": p.why,
            "part": p.name,
        }
        reason = gate.why_not(row, references.KIND_WORDS)
        if reason:
            out["not_sent"].append({**entry, "reason": reason})
        else:
            out["leaving"].append({**entry, "contract": _is_contract(row["id"])})
    return {p.doc_id for p in pack.found}


def _contract_parts(
    conn, document_id, allowed, gate, seen, out, equipment_type, on_app=False
) -> None:
    """A CONTRACTOR paper's contract parts and specifications that apply to it (`aim_review.contract_reqs.applicable`: cited by it,
    naming its equipment tag, or of that contract package about its equipment type; parts by subject alone are not looked for
    yet, said once), LISTED with their reason as a
    requirement source, through the same send gate as any contract (Automatic never sends a contract; the explicit choice of Claude
    does). A part the caller may not read is counted, never named; blocked ones and those past the lane's size (`on_app`: the
    connected Claude app's, else the stated cap) are counted with "N of M". Nothing for any other paper."""
    from .aim_review import contract_reqs as CR

    try:
        found = CR.applicable(conn, document_id, allowed, equipment_type, lane=on_app)
    except Exception as exc:  # noqa: BLE001 - said, never a reason to offer no start at all
        log.warning("contract parts not worked out (%s)", type(exc).__name__)
        out["not_sent"].append({"name": "This paper's contract parts", "kind": CR.KIND_WORDS, "why": CR.BOUNDARY,
                                "reason": "not listed: they could not be worked out"})  # fmt: skip
        return
    out["not_readable"] += found.hidden
    said = [(f"{found.cut} more contract part(s)", found.cut_reason(), found.cut),
            (f"{found.blocked} contract part(s)", BLOCKED_WORDS, found.blocked)]  # fmt: skip
    said = [x for x in said if x[2]]  # a count of 0 is never said
    if found.block_unreadable:
        said.append(
            (
                "This paper's contract parts",
                "not listed: the block list could not be read",
                None,
            )
        )
    for name, reason, n in said:
        out["not_sent"].append(
            {"name": name, "kind": CR.KIND_WORDS, "why": CR.BOUNDARY, "reason": reason}
        )
        if n:
            out.setdefault("not_listed", []).append(
                {"count": n, "why": f"{CR.BOUNDARY}: {reason}"}
            )
    rows = _doc_rows(conn, [d for d, _w in found.parts])
    for doc_id, why in found.parts:
        row = rows.get(doc_id)
        if row is None or doc_id in seen:
            continue
        seen.add(doc_id)
        entry = {"id": doc_id, "title": _title(row), "kind": CR.KIND_WORDS, "why": why}
        reason = gate.why_not(row, CR.KIND_WORDS)
        if reason:
            out["not_sent"].append({**entry, "reason": reason})
        else:
            out["leaving"].append({**entry, "contract": _is_contract(doc_id)})
    if found.note:  # said once, last: what is looked for, and what is not yet
        out["not_sent"].append({"name": "Contract parts by subject", "kind": CR.KIND_WORDS, "why": CR.BOUNDARY,
                                "reason": found.note})  # fmt: skip


def _package_counts(pack, out) -> None:
    """The package papers that are not listed, as counts with their boundary, never named: past the cap, blocked, or none proposed
    because the block list could not be read. On the screen (`not_sent`) and in the plan's record (`not_listed`)."""
    from .aim_review import contract_package as CP
    from .aim_review import references

    said = [(f"{pack.cut} more package paper(s)", CP.CUT_REASON, pack.cut),
            (f"{pack.blocked} package paper(s)", BLOCKED_WORDS, pack.blocked)]  # fmt: skip
    if pack.block_unreadable:
        said.append(("This contract's package papers", CP.BLOCK_UNREADABLE, 0))
    for name, reason, n in said:
        if n or reason == CP.BLOCK_UNREADABLE:
            out["not_sent"].append(
                {
                    "name": name,
                    "kind": references.KIND_WORDS,
                    "why": CP.BOUNDARY,
                    "reason": reason,
                }
            )
            out.setdefault("not_listed", []).append(
                {"count": n, "why": f"{CP.BOUNDARY}: {reason}"}
            )


def _offered_schedules(
    conn, document_id, allowed, gate, seen, out, project_ids, proposed=frozenset()
) -> None:
    """The held papers a paper cites that are not already on the list: OFFERED, unticked (`offered`: id, title, the cited part's name,
    why, `ticked`). A contract's cited Schedules that no recorded link ties to it (`references.plan_offers`), and, for EVERY kind of
    paper, each held schedule, attachment, appendix or exhibit the paper names by its labels (`aim_review.cited_papers`, 16 Dec 2026:
    a contract attachment's held sibling attachments were never offered). The ones the engineer ticked (named in `project_ids`)
    join the list through the same send gate (a contract still goes only on the explicit choice of Claude) and so reach the shown
    list. Names only from the caller's readable set (rule 5); a held cited paper the caller may not read is counted, never named."""
    from .aim_review import cited_papers, references

    offers: list = []
    if _is_contract(document_id):
        offers += [
            (r.doc_id, r.name, references.WHY_OFFER)
            for r in references.plan_offers(conn, document_id, allowed)
        ]
        out["offered"] = []
    try:
        cited, hidden = cited_papers.offers(
            conn, document_id, cited_papers.cited_names(conn, document_id), allowed
        )
    except Exception as exc:  # noqa: BLE001 - an offer is never a reason to offer no start at all
        log.warning("cited papers not worked out (%s)", type(exc).__name__)
        cited, hidden = [], 0
    out["not_readable"] = int(out.get("not_readable") or 0) + hidden
    have = {d for d, _n, _w in offers}
    offers += [
        (
            o.doc_id,
            o.name,
            o.why,
        )  # a bare label: `cited_papers.WHY_SAME_NAME`, a warning
        for o in cited
        if o.doc_id not in have and o.doc_id not in seen
    ]  # never one already listed
    if not offers:
        return
    out.setdefault("offered", [])
    rows = _doc_rows(conn, [d for d, _n, _w in offers])
    for doc_id, part, why in offers:
        row = rows.get(doc_id)
        if row is None:
            continue
        ticked = (
            doc_id in set(project_ids) or doc_id in proposed
        )  # a package paper proposed above is on the list
        out["offered"].append(
            {"id": row["id"], "title": _title(row), "part": part, "why": why, "ticked": ticked,
             **({"warn": True} if why == cited_papers.WHY_SAME_NAME else {})}
        )  # fmt: skip
        if not ticked or row["id"] in seen:
            continue
        seen.add(row["id"])
        entry = {
            "id": row["id"],
            "title": _title(row),
            "kind": references.KIND_WORDS,
            "why": references.WHY_CHOSEN_REFERENCE,
            "part": part,
        }
        reason = gate.why_not(row, references.KIND_WORDS)
        if reason:
            out["not_sent"].append({**entry, "reason": reason})
        else:
            out["leaving"].append({**entry, "contract": _is_contract(row["id"])})


def _consented_choice(plan, facts) -> bool:
    """The explicit choice of Claude, or Automatic on the connected Claude app (`review_engine_general.consent_by_automatic`)."""
    from .review_engine_general import consent_by_automatic

    return plan.choice == "claude" or consent_by_automatic(plan.choice, facts)


def documents_block(ctx, plan, project_ids) -> dict:  # noqa: PLR0915
    """`documents` of the plan: the older keys (the last review's rule book names) and the list of what would leave.
    `ctx` is `(conn, document_id, allowed, facts, reading)`."""
    from . import aim_review_gate
    from .review_engine import _earlier_books
    from .review_engine_general import on_mcp

    conn, document_id, allowed, facts, reading = ctx
    if aim_review_gate.general_on():
        leaves = bool(plan.text_leaves)
        docs: dict = {"paper": leaves, "rule_books": [], "rule_books_note": None}
        docs.update(
            general_leaving(
                conn,
                document_id,
                allowed,
                facts,
                leaves=leaves,
                explicit=_consented_choice(plan, facts),
                project_ids=tuple(project_ids),
                on_app=leaves and on_mcp(plan),
            )
        )
        # rule books only: a contract part or another listed paper is not counted as a rule book (16 Dec 2026: the plan said
        # "4 rule books" for four contract papers, the result "0")
        books = [d for d in docs["leaving"] if d["kind"] in (RULE_BOOK, SPECIFICATION)]
        docs["rule_books"] = sorted(d["title"] for d in books)
        docs["rule_books_note"] = GENERAL_BOOKS_NOTE if leaves else None
        return docs
    leaves = bool(plan.text_leaves)
    docs: dict = {"paper": leaves, "rule_books": [], "rule_books_note": None}
    if leaves:
        books = [b for b in _earlier_books(conn, document_id) if b["id"] in allowed]
        docs["rule_books"] = sorted(b["filename"] for b in books)
        docs["rule_books_note"] = (
            "named from this paper's last review, only the books you may read; the books are chosen again when the review starts"
            if books
            else "the rule books are chosen when the review starts"
        )
    docs.update(
        leaving_for(
            conn,
            document_id,
            allowed,
            facts,
            equipment_type=getattr(reading, "equipment_type", None),
            leaves=leaves,
            project_ids=tuple(project_ids),
            explicit=_consented_choice(plan, facts),
        )
    )
    # rule 1, the list before the start: the online search for books not held (off: no key, the plan is unchanged)
    from . import standards_web_search

    ai_on_claude = leaves and plan.part("ai_review").engine == "claude"
    if note := standards_web_search.plan_note(ai_on_claude):
        docs["web_search"] = note
    return docs
