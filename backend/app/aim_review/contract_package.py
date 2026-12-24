"""A CONTRACT paper's rule books by its SUBJECT, and its own CONTRACT PACKAGE as context (owner, 2 Dec 2026: "For contract and commercial
papers, rule-book choice must come from the paper's subject: the contract's own general terms, related schedules and agreed
clarifications; equipment standards only when the paper is technical. Fix this generally.").

BOOKS BY SUBJECT (`by_subject`, plan time, read by `library.candidates`). Only a paper whose decided kind is "contract" is touched; every
other kind keeps its list exactly. Whether it is COMMERCIAL or TECHNICAL is decided by its title, then its headings, then its body
(`contract_subject`):
  * commercial: only the books the paper itself CITES stay (an HSE schedule citing a safety standard keeps it); no governing, method,
    service, saved-checklist or "applied last time" book, and no "rules of this kind" book. A saved checklist's books are dropped too: at
    plan time a contract paper's checklist key is its EQUIPMENT TYPE (`library.checklist_key`), never its commercial subject;
  * technical: every book stays except the "rules of this kind" pool, which comes only from the contract kind's label (agreement clauses
    inside equipment standards: shared words, not the paper's subject).
The books left out that the person may read are counted (never named) with the reason, for the plan's record.

THE PACKAGE AS CONTEXT (`propose`, plan time and run time). The package of a contract paper is the documents split off the same merged
file (`merged_pdf_parts`, same parent) and the contract papers with the same RECORDED project (`references.project_of`: the existing
link of a package, never a likeness of names or numbers). Within it, by the code's own reading, no model:
  (a) the GENERAL TERMS: a document whose recorded title, split title or file name reads as general terms / general conditions /
      conditions of contract / form of agreement;
  (b) the SCHEDULES THIS PAPER NAMES: a document that IS a part ("Schedule B", "Appendix 3", "Attachment II", "Exhibit 1") the paper
      names in its text (`contract_checks`: its first heading lines, else its title, say so); a part two documents are is not chosen;
  (c) the CLARIFICATIONS ISSUED: a document whose correspondence record (`correspondence_items`) holds an APPROVED company reply, or,
      with no record, whose title reads as issued or answered (clarifications issued, Q&A responses, notice to bidders, addendum No. N,
      tender addendum); never one whose title reads as a request, a query, a datasheet, a form, minutes or a log, and never one whose
      record is not approved (an unanswered contractor request is never read as the contract's answer).
At most MAX_PACKAGE, each with its reason; more are counted ("N more package papers"). Only documents the person may read (a package
document outside `allowed` is counted, never named; CLAUDE.md rule 5: intersection only); never a blocked one (counted, never named; an
unreadable block list proposes nothing, and says so); never a rule book and never the paper itself. The plan lists them in `documents.leaving` as reference papers through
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

from . import MAX_BOOKS, WHY_CITED, WHY_RULES

log = logging.getLogger(__name__)

CONTRACT_KIND = "contract"
COMMERCIAL, TECHNICAL = "commercial", "technical"
#: Why a book is not on a contract paper's list: a count of the books the list by kind would have shown this person (readable, at most
#: MAX_BOOKS), recorded with the plan.
WHY_NOT_SUBJECT = {
    COMMERCIAL: "rule book(s) the list by kind would have shown you, not listed: this contract paper is commercial, only the books it "
    "cites are listed",
    TECHNICAL: "rule book(s) the list by kind would have shown you, not listed: they hold rules labelled for contracts only; a technical "
    "contract paper keeps "
    "the books it cites and those of its equipment",
}

WHY_GENERAL_TERMS = "general terms of this contract"
WHY_NAMED_PART = "schedule this paper names"
WHY_CLARIFICATIONS = "clarifications issued for this contract"
#: The names a context paper carries in the run's record and on a settled line (never its file name).
NAME_GENERAL_TERMS = "General terms of this contract"
NAME_CLARIFICATION = "A clarification of this contract"
NAME_AGREED = "An agreed clarification of this contract"  # only when its correspondence record holds an approved reply
#: At most this many package papers are proposed for one paper.
MAX_PACKAGE = 6
#: The words of the plan's counts (every count states its boundary: the package papers the person may read).
BOUNDARY = "of this contract's package papers you may read"
CUT_REASON = f"not listed: at most {MAX_PACKAGE} package papers are proposed"
BLOCK_UNREADABLE = "not proposed: the block list could not be read"

_GENERAL_TERMS = re.compile(
    r"\bgeneral (?:terms|conditions)\b|\bconditions of (?:the )?contract\b|\bform of (?:the )?agreement\b"
)
_CLAR_ISSUED = re.compile(
    r"\bclarifications? issued\b|\bissued clarifications?\b|\bpre ?bid clarifications?\b"
    r"|\b(?:q ?& ?a|questions? (?:and|&) answers?|clarifications?|bidders?|tenderers?) responses?\b"
    r"|\bresponses? to (?:bidders?|tenderers?|clarifications?|questions?|bid|tender)\b|\bnotices? to (?:bidders|tenderers)\b"
    r"|\baddend(?:um|a) (?:no |number |nr )?\d+\b|\b(?:tender|bid|contract) addend(?:um|a)\b"
)
#: A title that reads as a request or a working record is never the contract's issued answer, nor its terms.
_NOT_ISSUED = re.compile(
    r"\brequests?\b|\bquery\b|\bdata ?sheets?\b|\bform\b|\bminutes\b|\blog\b|\bdraft\b"
)
_NOT_TERMS = re.compile(
    r"\brequests?\b|\bquery\b|\bdata ?sheets?\b|\bminutes\b|\blog\b"
)


def on() -> bool:
    """The way-back switch (CONTRACT_PACKAGE_CONTEXT_ENABLED, default on)."""
    return bool(getattr(settings, "contract_package_context_enabled", True))


# ------------------------------------------------------------------ books by subject


def subject(
    conn, paper_id: str, kind: str | None, lib: list[dict], allowed=frozenset()
) -> str | None:
    """COMMERCIAL or TECHNICAL for a paper whose decided kind is "contract" (`contract_subject.decide`: title, headings, then body);
    None for every other kind (or the switch off)."""
    from . import book_names
    from . import contract_subject as CS
    from . import library as L

    if not on() or kind != CONTRACT_KIND:
        return None
    design = L._json("standard_roles.json").get("governing_books_role")
    cites = any(
        e is not None and design and L.committee_role(e) == design
        for e, _name in L.cited_rule_books(conn, str(paper_id), lib)
    )
    typed = _stored_equipment(paper_id, allowed) or bool(
        book_names.last_run_type(conn, str(paper_id))
    )
    return CS.decide(conn, str(paper_id), _titles(conn, str(paper_id)), typed, cites)


def _stored_equipment(paper_id: str, allowed) -> bool:
    """The paper's STORED equipment reading names a type of the taxonomy."""
    from app import agent_review_kind

    from . import faults
    from . import library as L

    try:
        equipment, _where = agent_review_kind.read_equipment(
            str(paper_id), frozenset(allowed or ())
        )
    except Exception as exc:  # noqa: BLE001 - an unreadable reading names nothing (it decides nothing)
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
    # counted against what the list by kind WOULD have shown this person (readable, after the cap), never the whole library
    mine = set(allowed or ())
    would = [d for d, _w in order if d in mine][:MAX_BOOKS]
    now = {d for d, _w in kept if d in mine}
    left = sum(1 for d in would if d not in now)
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
    from . import kept_out_books as KO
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
            " WHERE c.document_role = ? AND c.superseded_by IS NULL ORDER BY d.id",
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
    books |= set(
        KO.kept_out(conn)
    )  # a replaced part, whichever list it came from, is no part of the package
    return [d for d in dict.fromkeys(out) if d != str(paper_id) and d not in books]


def _titles(conn, doc_id: str) -> list[str]:
    """The document's titles as lower-case words (`contract_subject.norm`)."""
    from .contract_subject import norm

    return [norm(t) for t in _raw_titles(conn, doc_id)]


def _raw_titles(conn, doc_id: str) -> list[str]:
    """The document's recorded title, its split title and its file name, as stored."""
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
    return [t for t in got if t.strip()]


def _parts_of(conn, doc_id: str) -> list[tuple[str, str]]:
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
    for t in _raw_titles(conn, doc_id):
        head = CC._heading_part(re.sub(r"[_]+", " ", t))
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


@dataclass(frozen=True)
class Package:
    """What `propose` found: the papers proposed, and the counts of the rest (never their names)."""

    found: list[Proposal]
    hidden: int = 0  # package papers the person may not read
    cut: int = 0  # readable ones past MAX_PACKAGE
    blocked: int = 0  # readable ones that are blocked
    block_unreadable: bool = False  # the block list could not be read: nothing proposed


def propose(conn, paper_id: str, pages: dict[int, str], allowed) -> Package:
    """The package papers proposed as context for a contract paper, in order: general terms, the parts it names, the clarifications
    issued; with the counts of the package papers the person may not read (every one, whatever it is), of those blocked and of those
    past the cap. Nothing with the switch off."""
    if not on():
        return Package([])
    # access FIRST (review A of #2065): a package paper outside it is counted, and nothing of it is read (no title, no record, no page)
    every = _package_ids(conn, str(paper_id))
    allowed = {str(a) for a in allowed or ()}
    ids = [d for d in every if d in allowed]
    hidden = len(every) - len(ids)
    blocked = _blocked(conn, ids)
    if blocked is None:
        return Package([], hidden=hidden, block_unreadable=bool(ids))
    titles = {d: _titles(conn, d) for d in ids}
    running = _running_headers(conn, ids)
    clar = {d: n for d in ids if (n := _clarification(conn, d, titles[d], running))}
    general = [
        d for d in ids if d not in clar and _general_terms(conn, d, titles[d], running)
    ]
    parts: dict[tuple[str, str], list[str]] = {}
    for d in ids:
        if d not in general and d not in clar:
            for key in _parts_of(conn, d):
                parts.setdefault(key, []).append(d)
    found = [Proposal(d, WHY_GENERAL_TERMS, NAME_GENERAL_TERMS) for d in general]
    for key in _named(pages):
        held = parts.get(key) or []
        if len(held) == 1:  # a part two documents are is not chosen and not guessed
            found.append(Proposal(held[0], WHY_NAMED_PART, _part_name(key), key))
    found += [Proposal(d, WHY_CLARIFICATIONS, n) for d, n in clar.items()]
    seen: set[str] = set()
    found = [p for p in found if not (p.doc_id in seen or seen.add(p.doc_id))]
    usable = [p for p in found if p.doc_id not in blocked]
    return Package(
        usable[:MAX_PACKAGE],
        hidden=hidden,
        cut=max(0, len(usable) - MAX_PACKAGE),
        blocked=len(found) - len(usable),
    )


def _general_terms(conn, doc_id: str, titles: list[str], running=frozenset()) -> bool:
    return _reads(conn, doc_id, titles, _GENERAL_TERMS, _NOT_TERMS, running)


#: A page that opens with these is a list of contents, not a part with a heading.
_CONTENTS = re.compile(r"^(?:table of )?contents\b|^index\b")
#: A line that is a list or clause entry ("2. Notices", "4.1 Scope", "(a) ...") or a letter's opening is never a heading.
_NOT_HEADING = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*\.?|\(?[a-z0-9]{1,3}\)|[ivx]+\.)\s|^\s*(?:re|subject)\s*:|^\s*dear\b",
    re.I,
)
#: The phrase a heading reads as must cover at least this share of the heading's words ("General terms of payment" is no general terms).
MIN_SPAN = 0.5


def _heading(conn, doc_id: str, running=frozenset()) -> list[str]:
    """The first ONE or TWO non-empty lines of page 1 (never lines 3 and 4), after the package's running headers; a contents page, a
    numbered line and a letter's opening are no heading. As normalised lines; [] when none."""
    from . import contract_subject as CS

    row = conn.execute(
        "SELECT text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT 1",
        (doc_id,),
    ).fetchone()
    lines = [ln for ln in str((row or [""])[0] or "").splitlines() if ln.strip()]
    lines = [ln for ln in lines if CS.norm(ln) not in running][:2]
    if lines and _CONTENTS.search(CS.norm(lines[0])):
        return []
    return [_spelled(CS.norm(ln)) for ln in lines if not _NOT_HEADING.search(ln)]


#: The long words the heading rules look for. A heading word one letter away from one of them is read as it (a typed or OCR slip in
#: the document itself, e.g. a heading spelling "clarifcation"); never a short word, never a word the rules exclude.
_KEY_WORDS = (
    "clarification",
    "clarifications",
    "conditions",
    "condition",
    "addendum",
    "addenda",
    "responses",
    "tenderers",
)


def _one_apart(a: str, b: str) -> bool:
    """`a` and `b` differ by exactly one letter added, dropped or changed."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) == 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1 :] == short for i in range(len(long_)))


def _spelled(line: str) -> str:
    """The heading with a word one letter away from a key word (8 letters or more) read as that key word."""
    out = []
    for word in line.split(" "):
        core = word.strip("\"'\u201c\u201d\u2018\u2019()[]:;,.")
        fix = (
            None
            if core in _KEY_WORDS
            else next(
                (k for k in _KEY_WORDS if len(core) >= 8 and _one_apart(core, k)), None
            )
        )
        out.append(word.replace(core, fix) if fix else word)
    return " ".join(out)


def _running_headers(conn, ids: list[str]) -> frozenset[str]:
    """A first line repeated on most (more than half, at least 3) of the package's parts: a running header, never a heading."""
    from collections import Counter

    from . import contract_subject as CS

    firsts = Counter()
    for d in ids:
        head = CS.headings(conn, d)
        if head:
            firsts[CS.norm(head[0])] += 1
    return frozenset(t for t, n in firsts.items() if n >= 3 and n * 2 > len(ids))


def _covers(want: re.Pattern, line: str) -> bool:
    """`want` reads in the line and its longest match covers at least MIN_SPAN of the line's words."""
    words = len(line.split())
    best = max((len(m.group(0).split()) for m in want.finditer(line)), default=0)
    return bool(words) and best >= MIN_SPAN * words


def _reads(
    conn,
    doc_id: str,
    titles: list[str],
    want: re.Pattern,
    never: re.Pattern,
    running=frozenset(),
) -> bool:
    """The paper reads as `want`: its TITLES first (a title with a `never` word decides no, one that reads as `want` decides yes); when
    the titles decide nothing ("SCHEDULE J.pdf"), its HEADING (`_heading`: the first one or two lines): a `never` word in the heading
    decides no; else one heading line, or the two joined, must read as `want` over at least half its words (`_covers`)."""
    if any(never.search(t) for t in titles):
        return False
    if any(want.search(t) for t in titles):
        return True
    head = _heading(conn, doc_id, running)
    if not head or any(never.search(h) for h in head):
        return False
    return any(_covers(want, h) for h in [*head, " ".join(head)])


def _clarification(
    conn, doc_id: str, titles: list[str], running=frozenset()
) -> str | None:
    """The name of a package paper that holds clarifications ISSUED for the contract, else None. Its correspondence record decides
    when there is one (an approved company reply: agreed; any other state: not a clarification of the contract); else its title, then
    its first page's heading lines, must read as issued or answered and not as a request or a working record (`_reads`)."""
    with contextlib.suppress(sqlite3.OperationalError):  # no correspondence table
        row = conn.execute(
            "SELECT state FROM correspondence_items WHERE document_id = ?", (doc_id,)
        ).fetchone()
        if row is not None:
            return NAME_AGREED if row[0] == "approved" else None
    ok = _reads(conn, doc_id, titles, _CLAR_ISSUED, _NOT_ISSUED, running)
    return NAME_CLARIFICATION if ok else None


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
        found = propose(conn, paper.paper_id, paper.pages, allowed_books).found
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
