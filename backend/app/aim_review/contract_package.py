"""A CONTRACT paper's rule books by its SUBJECT, and its own CONTRACT PACKAGE as context (owner, 2 Dec 2026: "For contract and commercial
papers, rule-book choice must come from the paper's subject: the contract's own general terms, related schedules and agreed
clarifications; equipment standards only when the paper is technical. Fix this generally.").

BOOKS BY SUBJECT (`by_subject`, plan time, read by `library.candidates`). Only a paper whose decided kind is "contract" is touched; every
other kind keeps its list exactly. A contract paper is TECHNICAL when its first page names an equipment type (`book_names.first_page_types`),
its stored reading names one, or it cites a held rule book whose committee role is the equipment-design role (`library.committee_role`:
named so in standard_roles.json, or governing an equipment type). Otherwise it is COMMERCIAL (a disputes, payment or HSE schedule):
  * commercial: only the books the paper itself CITES stay (an HSE schedule citing a safety standard keeps it); no governing, method,
    service, saved-checklist or "applied last time" book, and no "rules of this kind" book;
  * technical: every book stays except the "rules of this kind" pool, which comes only from the contract kind's label (agreement clauses
    inside equipment standards: shared words, not the paper's subject).
The books left out are counted (never named) with the reason, for the plan's record.

THE PACKAGE AS CONTEXT (`propose`, plan time and run time). The package of a contract paper is the documents split off the same merged
file (`merged_pdf_parts`, same parent) and the contract papers with the same RECORDED project (`references.project_of`: the existing
link of a package, never a likeness of names or numbers). Within it, by the code's own reading, no model:
  (a) the GENERAL TERMS: a document whose recorded title, split title or file name reads as general terms / general conditions /
      conditions of contract / form of agreement;
  (b) the SCHEDULES THIS PAPER NAMES: a document that IS a part ("Schedule B", "Appendix 3", "Attachment II", "Exhibit 1") the paper
      names in its text (`contract_checks`: its first heading lines, else its title, say so); a part two documents are is not chosen;
  (c) the AGREED CLARIFICATIONS: a document whose title reads as clarifications / pre-bid / questions and answers / addendum / notice
      to bidders.
At most MAX_PACKAGE, each with its reason. Only documents the person may read (a package document outside `allowed` is counted, never
named; CLAUDE.md rule 5: intersection only); never a blocked one (the block file and the built-in name block; an unreadable block list
proposes nothing); never a rule book and never the paper itself. The plan lists them in `documents.leaving` as reference papers through
the same send gate as any contract (`review_leaving`), so they are on the list shown before the start and in the run's consent record;
the run reads them as CONTEXT for its open questions (`references.check`), never as rule books whose clauses are cited as standards.

The way back: CONTRACT_PACKAGE_CONTEXT_ENABLED=false (both parts off: the list and the run are as before). Nothing here writes, asks a
model or opens a socket, and nothing here logs document text.
"""

from __future__ import annotations

import contextlib
import logging
import re
import sqlite3
from dataclasses import dataclass

from app import contract_checks as CC
from app.config import settings

from . import WHY_CITED, WHY_RULES

log = logging.getLogger(__name__)

CONTRACT_KIND = "contract"
COMMERCIAL, TECHNICAL = "commercial", "technical"
#: Why a book of the kind's pool is not on a contract paper's list (a count, recorded with the plan).
WHY_NOT_SUBJECT = {
    COMMERCIAL: "hold rules labelled for contracts, but this contract paper is commercial: only the books it cites are listed",
    TECHNICAL: "hold rules labelled for contracts only: a technical contract paper keeps the books it cites and those of its "
    "equipment",
}

WHY_GENERAL_TERMS = "general terms of this contract"
WHY_NAMED_PART = "schedule this paper names"
WHY_CLARIFICATIONS = "agreed clarifications"
#: The names a context paper carries in the run's record and on a settled line (never its file name).
NAME_GENERAL_TERMS = "General terms of this contract"
NAME_CLARIFICATIONS = "Agreed clarifications of this contract"
#: At most this many package papers are proposed for one paper.
MAX_PACKAGE = 6

_GENERAL_TERMS = re.compile(
    r"\bgeneral (?:terms|conditions)\b|\bconditions of (?:the )?contract\b|\bform of (?:the )?agreement\b"
)
_CLARIFICATIONS = re.compile(
    r"\bclarifications?\b|\bpre ?bid\b|\bquestions? (?:and|&) answers?\b|\bq ?& ?a\b|\baddend(?:um|a)\b"
    r"|\bnotice to (?:bidders|tenderers)\b"
)


def on() -> bool:
    """The way-back switch (CONTRACT_PACKAGE_CONTEXT_ENABLED, default on)."""
    return bool(getattr(settings, "contract_package_context_enabled", True))


# ------------------------------------------------------------------ books by subject


def subject(
    conn, paper_id: str, kind: str | None, lib: list[dict], allowed=frozenset()
) -> str | None:
    """COMMERCIAL or TECHNICAL for a paper whose decided kind is "contract"; None for every other kind (or the switch off)."""
    from . import book_names
    from . import library as L

    if not on() or kind != CONTRACT_KIND:
        return None
    if book_names.first_page_types(conn, str(paper_id)):
        return TECHNICAL
    if _stored_equipment(paper_id, allowed):
        return TECHNICAL
    roles = L._json("standard_roles.json")
    design = roles.get("governing_books_role")
    for e, _name in L.cited_rule_books(conn, str(paper_id), lib):
        if e is not None and design and L.committee_role(e) == design:
            return TECHNICAL
    return COMMERCIAL


def _stored_equipment(paper_id: str, allowed) -> bool:
    """The paper's STORED equipment reading names a type of the taxonomy (not the type a last review named: that one came from the
    books it was given)."""
    from app import agent_review_kind

    from . import library as L

    try:
        equipment, _where = agent_review_kind.read_equipment(
            str(paper_id), frozenset(allowed or ())
        )
    except Exception as exc:  # noqa: BLE001 - an unreadable reading names nothing (commercial: fewer books, never more)
        from . import faults

        faults.record(
            "aim_contract_subject", "the stored reading of the paper's equipment", exc
        )
        return False
    return bool(L.type_id_of(equipment))


def by_subject(
    conn, paper_id: str, kind: str | None, order: list[tuple[str, str]], allowed
) -> tuple[list[tuple[str, str]], list[dict]]:
    """(the plan's (book id, why) list for the paper's subject, [{"count", "why"}] of the books left out). Unchanged for every
    kind but "contract"."""
    from . import library as L

    if not on() or kind != CONTRACT_KIND:
        return order, []
    lib = L.library(conn, exclude=frozenset({str(paper_id)}))
    which = subject(conn, paper_id, kind, lib, allowed)
    if which is None:
        return order, []
    keep = (
        (lambda w: w == WHY_CITED)
        if which == COMMERCIAL
        else (lambda w: w != WHY_RULES)
    )
    kept = [(d, w) for d, w in order if keep(w)]
    left = len(order) - len(kept)
    return kept, ([{"count": left, "why": WHY_NOT_SUBJECT[which]}] if left else [])


# ------------------------------------------------------------------ the package as context


@dataclass(frozen=True)
class Proposal:
    doc_id: str
    why: str
    #: The part's name for a named part ("Appendix 3"), else the context name.
    name: str
    #: The part's (word, label) for a named part, else None (general terms, clarifications).
    key: tuple[str, str] | None = None


def _package_ids(conn, paper_id: str) -> list[str]:
    """The paper's package: the documents split off the same merged file (`merged_pdf_parts`), then the contract papers with the
    same recorded project. Never the paper itself; never a rule book."""
    from . import library as L
    from . import references as R

    out: list[str] = []
    tables = L._tables(conn)
    if "merged_pdf_parts" in tables:
        rows = conn.execute(
            "SELECT DISTINCT COALESCE(s.child_id, s.duplicate_of) FROM merged_pdf_parts p"
            " JOIN merged_pdf_parts s ON s.parent_id = p.parent_id"
            " WHERE COALESCE(p.child_id, p.duplicate_of) = ? AND COALESCE(s.child_id, s.duplicate_of) IS NOT NULL"
            " ORDER BY s.part_no",
            (str(paper_id),),
        ).fetchall()
        out += [str(r[0]) for r in rows]
    mine = R.project_of(conn, str(paper_id))
    if mine is not None:
        rows = conn.execute(
            "SELECT d.id FROM documents d JOIN document_classification c ON c.document_id = d.id"
            " WHERE c.document_role = ? ORDER BY d.id",
            (R.PACKAGE_ROLE,),
        ).fetchall()
        out += [str(r[0]) for r in rows if R.project_of(conn, str(r[0])) == mine]
    books = (
        {
            str(r[0])
            for r in conn.execute(
                "SELECT DISTINCT standard_document_id FROM standard_requirements"
            )
        }
        if "standard_requirements" in tables
        else set()
    )
    return [d for d in dict.fromkeys(out) if d != str(paper_id) and d not in books]


def _titles(conn, doc_id: str) -> list[str]:
    """The document's recorded title, its split title and its file name, as lower-case words (separators as spaces)."""
    got: list[str] = []
    row = conn.execute(
        "SELECT d.filename, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"
        " WHERE d.id = ?",
        (doc_id,),
    ).fetchone()
    if row is not None:
        got += [str(row[1] or ""), str(row[0] or "")]
    with contextlib.suppress(
        sqlite3.OperationalError
    ):  # a database without the split tables
        got += [
            str(r[0] or "")
            for r in conn.execute(
                "SELECT title FROM merged_pdf_parts WHERE COALESCE(child_id, duplicate_of) = ?",
                (doc_id,),
            )
        ]
    return [
        " ".join(
            re.sub(r"\.[a-z0-9]{1,5}$", "", t.casefold())
            .replace("_", " ")
            .replace("-", " ")
            .split()
        )
        for t in got
        if t.strip()
    ]


def _parts_of(conn, doc_id: str, titles: list[str]) -> list[tuple[str, str]]:
    """The parts a package document IS: its first heading lines say so (`contract_checks.package_part`), else a title that starts with
    a part's label ("Appendix 3 - Drawings")."""
    row = conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT 1",
        (doc_id,),
    ).fetchone()
    found = (
        [k for k, _parent in CC.package_part([(int(row[0]), row[1] or "")])]
        if row
        else []
    )
    if found:
        return found
    for t in titles:
        head = CC._heading_part(t)
        if head:
            return [head[0]]
    return []


def _named(pages: dict[int, str]) -> list[tuple[str, str]]:
    """The parts the paper names in its text, in order of first mention; never the paper's own part."""
    own = {k for k, _p in CC.package_part(sorted(pages.items()))}
    out: list[tuple[str, str]] = []
    for _page, line in CC.lines_of(sorted(pages.items())):
        for (key, _parent), _at in CC.parts(line):
            if key not in own and key not in out:
                out.append(key)
    return out


def _blocked(conn, ids: list[str]) -> set[str] | None:
    """The package documents that are blocked (by checksum or by name); None when the block list cannot be read (propose nothing)."""
    from app import claude_approved

    try:
        hashes = claude_approved.blocked_hashes()
        marked = claude_approved.marked_name_keys()
    except claude_approved.BlockListUnreadable:
        return None
    out = set()
    for d in ids:
        row = conn.execute(
            "SELECT filename, sha256 FROM documents WHERE id = ?", (d,)
        ).fetchone()
        if row is None:
            continue
        if str(
            row[1] or ""
        ).strip().lower() in hashes or claude_approved.name_is_blocked(row[0], marked):
            out.add(d)
    return out


def propose(
    conn, paper_id: str, pages: dict[int, str], allowed
) -> tuple[list[Proposal], int]:
    """(the package papers proposed as context for a contract paper, in order: general terms, the parts it names, clarifications;
    how many more the person may not read: counted, never named). [] for the switch off. Read-only."""
    if not on():
        return [], 0
    ids = _package_ids(conn, str(paper_id))
    blocked = _blocked(conn, ids)
    if blocked is None:
        return [], 0
    ids = [d for d in ids if d not in blocked]
    titles = {d: _titles(conn, d) for d in ids}
    general = [
        d
        for d in ids
        if not _is_clarification(titles[d])
        and any(_GENERAL_TERMS.search(t) for t in titles[d])
    ]
    clar = [d for d in ids if _is_clarification(titles[d])]
    parts: dict[tuple[str, str], list[str]] = {}
    for d in ids:
        if d in general or d in clar:
            continue
        for key in _parts_of(conn, d, titles[d]):
            parts.setdefault(key, []).append(d)
    found: list[Proposal] = [
        Proposal(d, WHY_GENERAL_TERMS, NAME_GENERAL_TERMS) for d in general
    ]
    for key in _named(pages):
        held = parts.get(key) or []
        if len(held) == 1:  # a part two documents are is not chosen and not guessed
            found.append(Proposal(held[0], WHY_NAMED_PART, _part_name(key), key))
    found += [Proposal(d, WHY_CLARIFICATIONS, NAME_CLARIFICATIONS) for d in clar]
    seen: set[str] = set()
    found = [p for p in found if not (p.doc_id in seen or seen.add(p.doc_id))]
    allowed = {str(a) for a in allowed or ()}
    readable = [p for p in found if p.doc_id in allowed]
    return readable[:MAX_PACKAGE], len(found) - len(readable)


def _is_clarification(titles: list[str]) -> bool:
    return any(_CLARIFICATIONS.search(t) for t in titles)


def _part_name(key: tuple[str, str]) -> str:
    """The references module's own spelling of a part's name ("Appendix 3")."""
    from . import references as R

    return R.name_of(key)


# ------------------------------------------------------------------ the run: the package read as context

#: The S6 check for a package paper read as CONTEXT (the general terms, the agreed clarifications), on the open questions no named
#: part settled. Kept apart from `references.REF_TASK`, so a review with no package paper sends exactly what it sent before.
CONTEXT_TASK = """TASK S6 - CHECK THE OPEN QUESTIONS AGAINST %(name)s. Above is the paper under review. Below is %(name)s, another part
of the same contract package%(range)s, given as CONTEXT: it is not a rule book. Each QUESTION asks the vendor to confirm something the
paper leaves open. For each question decide from THE PART only:
 "agrees": the part states what the question asks about for this paper's matter, and it agrees with the paper's own words;
 "differs": the part states it differently from the paper (or the paper's own words contradict the part);
 "not_stated": the part, as read, does not state it, or speaks of another matter.
For "agrees" and "differs" give "page" (the part's page) and "quote": 5 to 30 words copied EXACTLY from that page of THE PART, and "comment":
what the part states, at most 35 words. A value left open there (TBA, TBD, By Contractor, blank) is "not_stated". Never invent a figure.
Reply with ONE JSON object only: {"checks": [{"n": n, "result": "agrees"|"differs"|"not_stated", "page": p, "quote": "...", "comment": "..."}]}
THE QUESTIONS:
%(items)s
THE PART (%(name)s):
%(part)s"""


def check(
    conn, mdl, paper, lines, allowed_books, lead, carried: set[str]
) -> list[dict]:
    """`references.check`'s last step: the paper's package papers on the run's list (`propose` inside `allowed_books`, the list shown
    before the start), not already read as a Schedule. First a part the paper names (an Appendix, an Attachment, an Exhibit), checked as
    any reference paper; then the general terms and the clarifications, read as CONTEXT for the questions still open. Adds the ids it
    carried to `carried`. Nothing with the way-back switch off."""
    from . import references as R

    try:
        found, _hidden = propose(conn, paper.paper_id, paper.pages, allowed_books)
    except sqlite3.Error as exc:
        log.info("package papers not resolved (%s)", type(exc).__name__)
        return []
    record: list[dict] = []
    for p in sorted(found, key=lambda p: p.key is None):  # named parts first
        if p.doc_id in carried or p.doc_id not in allowed_books:
            continue
        carried.add(p.doc_id)
        if p.key is not None:
            ref = R.Ref(p.doc_id, p.key, p.name)
            record.append(R._check_ref(conn, mdl, paper, ref, lines, lead))
        else:
            ref = R.Ref(p.doc_id, ("package", p.why), p.name)
            record.append(_check_context(conn, mdl, paper, ref, lines, lead))
    return record


def _check_context(conn, mdl, paper, ref, lines: list[dict], lead: str) -> dict:
    """One package paper read as CONTEXT: the open questions (at most `references.MAX_QUESTIONS`, in order) asked with CONTEXT_TASK. A
    question it settles is applied as for a Schedule (a quote code finds on its page, else it stays as it was); one it does not state
    stays exactly as it was (no "was read" note on every question)."""
    from app import agent_review_standards

    from . import references as R

    open_q = [ln for ln in lines if R.eligible(ln)]
    mine = open_q[: R.MAX_QUESTIONS]
    held = set(agent_review_standards.read_book(conn, ref.doc_id).pages)
    zero = {"compared": 0, "agrees": 0, "differs": 0}
    if not mine:
        return {
            **R._status(ref, R.READ, "no open question to check against it"),
            **zero,
        }
    settled, answered, _n, failure = R._ask_part(
        conn, mdl, paper, ref, mine, lead, task=CONTEXT_TASK, say=False
    )
    if failure:
        return R._failed(ref, failure, len(mine), settled, answered, held)
    said = []
    if len(mine) < len(open_q):
        said.append(
            f"the first {len(mine)} of {len(open_q)} open questions were checked"
        )
    unread = held - answered
    if unread:
        said.append(
            f"pages {R._ranges(unread)} were not read: every question was settled"
        )
    status = R.READ_IN_PART if unread else R.READ
    out = R._status(
        ref,
        status,
        "; ".join(said),
        len(mine),
        settled,
        len(answered & held),
        len(held),
    )
    return {**out, **zero}
