"""WHICH HELD COMPANY STANDARDS NOBODY CITES (7 Dec 2026, acceptance benchmark of the general review: on two datasheets of one owner, 39
issued comment rows rested on company standards of a family that neither the paper nor its contract cites, offered like the paper's own).

THE RULE (final, after #2198): a held company-role book is marked "see also: reference practice only, not governing for this paper"
when, and only when,
  * EVIDENCE: an S1 `cited` name (the AI's list of what the paper cites, reference lists included) is EXACTLY the number of a held
    company book of another family (`_is_number`: leading words without digits and an edition ":YYYY", " YYYY" or "(YYYY)" aside;
    case and one dash, space or dot between parts folded), and
  * nothing KEEPS the book: no family read anywhere in an S1 name (every family in a name, `_name_families`), in the paper's page
    text or in the text of the contract parts on the run's list, and no book the paper cites by id (`cited_ids`), is of the book's
    family or a family sharing its prefix (`_related`).
Page text, contract parts, ids and any name that is not exactly a held number only KEEP; a citation found only in a contract part
demotes nothing. A public code (API, ASME, ISO ... `standards_web_search.FAMILIES`), a book with no company-style family, and a paper
with no evidence are never marked; with no evidence no page text is read at all. No owner is named or inferred.

WHERE IT ACTS: the checklist is built for the paper's TYPE (no citation), so it never marks; every run marks its checklist's books
for its own paper (`mark_checklist`: a marked book gets `other_owner`, required False and the reason `SEE_ALSO_WHY`, never
"governs"; a saved checklist is shared by its type and stays untouched), the run records the marked books (`of_run`), the plan shows
them (`mark_plan`) and the sheet's basis line says `BASIS_WORDS` (`mark_points`). A checklist saved with marks by an older build is
still read (`book_names._reference_only`). Every fault marks nothing. Way back: AIM_OTHER_OWNER_BOOKS_ENABLED=false (a checklist
saved with marks then reads as on main: `mark_checklist` strips them).
No model, no network, no write.

THE AI JUDGEMENT (8 Dec 2026, `book_judgement`, its own switch): on real papers the owner's own books are cited but not held, so the
rule above has no evidence and marks nothing. S1 now also judges each held company standard on the run's list (governs / reference
practice, with a quote code verifies on the paper). Its marks are applied by the same functions (`mark_checklist`, `run_marks`,
`mark_plan`, `mark_points`) with `BY` saying they are the AI's and their own words (`words`); they only ADD to this module's marks.
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger(__name__)

#: Said beside a marked book (the writer, the checking engineer, the plan and the sheet read it).
REFERENCE_WORDS = "a company standard of a family that neither this paper nor its contract cites: reference practice only, applicability to be confirmed"
#: The basis line's words for a point resting on such a book (`aim_review_client_crs.basis_line`).
BASIS_WORDS = REFERENCE_WORDS
#: NEVER GOVERNING (8 Dec 2026, live after #2196: two datasheets of one owner listed another owner's company books as governing their
#: equipment type, and 13 comment lines rested only on them): the reason a marked book is on a run's list, in place of "governs the
#: equipment type" (the table's) or a reason the scope step wrote for it ("Governs ..."). The writer, the checking engineer and the
#: run record (`books_json`) read it.
SEE_ALSO_WHY = "see also: " + REFERENCE_WORDS + "; not governing for this paper"

_FAMILY = re.compile(r"\s*([A-Za-z]{2,10})-(?=[A-Za-z0-9-]*\d)")


def on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_other_owner_books_enabled", True))


def family_of(name) -> str | None:
    """The issuing family of a company-style standard number ("XY-MECH-102" -> "XY"): the letters before the first dash when the number
    holds a digit; None for a public body's number (`standards_web_search.FAMILIES`) and for any other shape. By shape only."""
    from app import standards_web_search

    m = _FAMILY.match(str(name or ""))
    if not m:
        return None
    fam = m.group(1).upper()
    return None if fam in standards_web_search.FAMILIES else fam


def _related(a: str, b: str) -> bool:
    """Two families of one numbering (ZQ / ZQP, SAES / SAEP): one starts with the other, or they share three leading letters."""
    return a.startswith(b) or b.startswith(a) or a[:3] == b[:3]


#: KEEP side: a family token with a number after it anywhere in a name ("Company spec ZQ ENG 900", "XW MECH-012").
_NAME = re.compile(r"(?<![A-Z0-9])([A-Z]{2,10})[- ](?:[A-Z]{1,8}[- ])?[A-Z0-9]*\d")
# a citation is matched in any spelling: every kind of dash, slashes and case are folded first (a missed family would mark a book the
# paper relies on). A number written with spaces ("XY MECH 102", "XY MECH-102") is looked for only by the families of the company books
# actually held (`_held_in`), so an ordinary word before a number never becomes a family.
_SEP = re.compile(r"[\u00ad\u2010-\u2015\u2212\ufe63\uff0d/\\_]")
_IN_TEXT = re.compile(r"\b([A-Z]{2,10})-(?:[A-Z0-9]{1,8}-)*[A-Z0-9]*\d")


def _spelled(text) -> str:
    """One spelling for scanning: every dash, slash and underscore a hyphen, upper case."""
    return _SEP.sub("-", str(text or "")).upper()


#: KEEP side: between the parts of a held number, a hyphen, dot or space (and, should an unfolded text come here, every dash `_SEP` folds).
_HELD_SEP = r"[-. \u00ad\u2010-\u2015\u2212\ufe63\uff0d]"


def _held_in(text: str, held) -> set[str]:
    """The held families written in the folded text as a number in any spelling (spaces, dots and hyphens, up to two letter codes)."""
    return {
        f
        for f in held
        if re.search(
            rf"(?<![A-Z0-9]){re.escape(f)}{_HELD_SEP}+(?:[A-Z]{{1,8}}{_HELD_SEP}+){{0,2}}[A-Z0-9]*\d",
            text,
        )
    }


def _name_families(name, held=()) -> set[str]:
    """KEEP SIDE ONLY: EVERY family one cited NAME carries, in any spelling, wherever it stands ("Company spec ZQ-ENG-900",
    "ZQ-ENG-501 & XW-MECH-077", "XW ZQ-ENG-501"): each company-style number in it and each held family written as a number in any
    spelling (`_held_in`). Never evidence (`_is_number` alone is)."""
    one = _spelled(name).replace(".", "-")
    found = {m.group(1) for m in _IN_TEXT.finditer(one)}
    found |= {m.group(1) for m in _NAME.finditer(one)}
    return found | _held_in(one, held)


class Cited(frozenset):
    """`cited_families`' answer: the families that KEEP a book (every family read: S1 names, page text, contract parts) and `.owner`,
    the EVIDENCE: the families of the held company books whose number an S1 `cited` name is EXACTLY (`_is_number`), nothing else."""

    owner: frozenset = frozenset()

    def __new__(cls, keep, owner=()):
        self = super().__new__(cls, keep)
        self.owner = frozenset(owner)
        return self


def cited_families(conn, paper_id, identity, allowed=(), etype=None) -> Cited:
    """What the paper (S1's `cited` names, its text) and the contract parts that apply to it cite: a `Cited` (the families that keep a
    book; `.owner`, the EVIDENCE: the families of the held company books whose number an S1 `cited` name is EXACTLY, `_is_number`).
    Page text (the paper's and the contract parts') only keeps a book: a number inside a tag, a line or a document number, and a
    name that is not exactly the held number, are never evidence. With no evidence only the names are read (nothing can be marked).
    Raises on any fault (the callers then mark nothing): a contract part not read is never left out quietly."""
    from app import agent_review_standards

    from . import contract_reqs as CR
    from . import library as L

    fams: set[str] = set()
    owner: set[str] = set()
    lib = L.library(conn, exclude=frozenset({str(paper_id)}))
    rules = [e for e in lib if L.is_rule_book(e)]
    held = frozenset(
        f for e in lib if L.is_own(e) and (f := family_of(L.identifier_of(e)))
    )

    own = [
        (f, L.identifier_of(e))
        for e in rules
        if L.is_own(e) and (f := family_of(L.identifier_of(e)))
    ]

    for c in (identity or {}).get("cited") or []:
        n = c.get("name") if isinstance(c, dict) else c
        if n and str(n).strip():
            # the whole name IS a held number (a prefix resolve is not enough)
            owner |= {f for f, ident in own if _is_number(str(n), ident)}
            fams |= _name_families(n, held)  # KEEP side only
    if not owner:  # no evidence: nothing can be marked (`other_owner_ids`), so no page text is read
        return Cited(fams, owner)
    # the contract parts that apply, among those the caller may read (`allowed`; privacy rule 5): KEEP side only, never evidence
    parts = [d for d, _w in CR.ordered(conn, str(paper_id), allowed, etype)[0]]
    for doc in [str(paper_id), *parts]:
        text = "\n".join(
            t
            for _n, t in sorted(
                agent_review_standards.read_book(conn, doc).pages.items()
            )
        )
        one = _spelled(text)
        found = {m.group(1) for m in _IN_TEXT.finditer(one)} | _held_in(one, held)
        # KEEP side only: page text is never evidence (round 7 of #2198)
        fams |= found
    return Cited(fams | owner, owner)


#: An edition after the number: ":YYYY", " YYYY" or "(YYYY)", a year of 19xx or 20xx only. Never "-YYYY" (ambiguous with a serial).
_EDITION = r"(?::(?:19|20)\d\d| (?:19|20)\d\d| ?\((?:19|20)\d\d\))?"
#: One character between two parts of the number: a dash (any kind), a space, a dot, or none.
_PART_SEP = r"[\-\u2010-\u2015\u2212 .]?"


def _number_re(identifier: str) -> str | None:
    """The held number's pattern: its letter and digit parts in order, each pair joined by at most one dash, space or dot."""
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", str(identifier or "")) if p]
    return _PART_SEP.join(re.escape(p.upper()) for p in parts) if parts else None


def _is_number(name: str, identifier: str) -> bool:
    """THE ONLY OWNER EVIDENCE: an S1 NAME that is EXACTLY the held number: the whole name, after leading words without digits
    ("per", "Company spec") and an edition ":YYYY", " YYYY" or "(YYYY)" (19xx or 20xx), equals the number (case and one dash, space
    or dot between parts folded). "ZQ-ENG-501-0001", "ZQ-ENG-501-2015" (a serial or an edition: not known), "ZQ-ENG-501 Part 2",
    "ZQ-ENG-501, 0001" or "ZQ-ENG-501/DS-0001" is not: the book then stays governing, as on main."""
    num = _number_re(identifier)
    if not num:
        return False
    one = " ".join(str(name or "").upper().split())
    return bool(re.fullmatch(rf"(?:[^\W\d_]+ )*{num}{_EDITION}", one))


def catalog_families(conn, paper_id, identity, allowed):
    """`cited_families` for a run (`mark_checklist`, `of_run`, `book_names._reference_only`): None when the switch is off or on any
    fault (nothing is then marked)."""
    if not on():
        return None
    try:
        return cited_families(
            conn, paper_id, identity, allowed, (identity or {}).get("equipment_type")
        )
    except Exception as exc:  # noqa: BLE001 - nothing is marked
        log.info("book owner not read (%s)", type(exc).__name__)
        return None


def _evidence(families) -> set[str]:
    """POSITIVE EVIDENCE of the paper's owner: a `Cited`'s `.owner` only (S1 names that are exactly a held company number,
    `cited_families`). The held books the paper cites by id (`cited_ids`), page text and a plain set of families only KEEP a book;
    no shape, prefix or `_related` match is evidence."""
    return set(getattr(families, "owner", ()) or ())


def cited_ids(conn, paper_id, by_id, cited=()) -> frozenset[str]:
    """The held books the paper cites: the job's / run's ids (`cited`) and the paper's own stored citations (`book_names.paper_cited`).
    One home for every caller (`mark_checklist`, `of_run`, `book_names._reference_only`), so they never disagree."""
    from . import book_names as BN

    return frozenset(cited or ()) | BN.paper_cited(
        conn, str(paper_id), frozenset(by_id)
    )


def other_owner_ids(
    lib_by_id: dict, book_ids, cited_ids=frozenset(), families=None
) -> frozenset[str]:
    """The ids among `book_ids` that are held company-role books of a family that nothing the paper or its contract cites (see the module).
    `families`: `cited_families` (None: a fault, nothing is marked); `cited_ids`: the held books the paper cites (never marked)."""
    if not on() or families is None:
        return frozenset()
    from . import library as L

    cited_ids = frozenset(cited_ids or ())
    evidence = _evidence(families)
    if not evidence:
        return frozenset()  # no held company book cited standing alone: nothing is known about the paper's owner
    # KEEP side (`_related` allowed here only: it can only keep a book governing); the cited books' families keep too
    fams = (
        set(families)
        | evidence
        | {
            f
            for c in cited_ids
            if c in lib_by_id and (f := family_of(L.identifier_of(lib_by_id[c])))
        }
    )
    out = set()
    for b in book_ids:
        e = lib_by_id.get(b)
        if e is None or b in cited_ids or not L.is_own(e):
            continue
        fam = family_of(L.identifier_of(e))
        if fam and not any(_related(fam, o) for o in fams):
            out.add(b)
    return frozenset(out)


#: The key beside `other_owner` saying the mark is the AI judgement's (`book_judgement.REFERENCE` / `TO_CONFIRM`); absent: the code's.
BY = "other_owner_by"


def words(by=None) -> str:
    """The words said beside a marked book or a point resting on one: the AI judgement's (`book_judgement.words`) for an AI mark,
    else the code's `REFERENCE_WORDS`."""
    from . import book_judgement as BJ

    return BJ.words(by) or REFERENCE_WORDS


def mark_checklist(conn, state, checklist, allowed=()):
    """THE RUN'S OWN MARK ON ITS CHECKLIST'S BOOKS (8 Dec 2026): a SAVED checklist is reused by every paper of its type, so a mark
    (or a "governs" reason) saved with it belongs to the paper it was built for. Each run marks again, from THIS paper's and its
    contract's citations: a marked book gets `other_owner` and the reason `SEE_ALSO_WHY` (never "governs"), an unmarked one loses a
    saved mark. A copy; the saved checklist and its sha are untouched. Switch off: the checklist as main (a saved `other_owner` mark dropped; the saved why and required are the build's own); a fault: no book
    is marked.
    THE AI JUDGEMENT (`book_judgement`, its own switch): a book this run's S1 judged reference practice (or whose judgement code could
    not verify) and that code did not mark gets `other_owner`, `BY` and the judgement's reason (`book_judgement.why`), never "governs".
    It only adds: a code mark is never removed or reworded by it, a book the paper cites is never marked by it.
    A BOOK OF THE OTHER SCOPE (`book_scope`, its own switch): a book whose verified scope is the other side of the paper's (onshore /
    offshore) and that nothing else marked gets the same mark with the scope words, cited or not."""
    from . import book_judgement as BJ
    from . import book_scope as BS

    if not isinstance(checklist, dict):
        return checklist
    books = [b for b in checklist.get("books") or [] if isinstance(b, dict)]
    if not books:
        return checklist
    ai = BJ.marks(
        getattr(state, "identity", None)
    )  # {} when its switch is off or nothing was judged so
    if (
        not on()
        and not ai
        and not BS.marks(
            getattr(state, "identity", None), [str(b.get("book") or "") for b in books]
        )
    ):  # the way back: a mark saved while the switch was on is dropped, so every reader sees main's checklist
        if not any(b.get("other_owner") for b in books):
            return checklist
        return {**checklist, "books": [{k: v for k, v in b.items() if k not in ("other_owner", BY)} for b in books]}  # fmt: skip
    from . import library as L

    other, by_ai = frozenset(), {}
    try:
        by_id = {
            e["id"]: e
            for e in L.library(conn, exclude=frozenset({str(state.paper_id)}))
        }
        cited = cited_ids(conn, state.paper_id, by_id, state.cited)
        if on():
            fams = catalog_families(conn, state.paper_id, state.identity, allowed)
            other = other_owner_ids(
                by_id, [str(b.get("book") or "") for b in books], cited, fams
            )
        by_ai = BJ.applicable(ai, by_id, cited, other)
    except Exception as exc:  # noqa: BLE001 - no book is marked
        log.info("book owner not read for the checklist (%s)", type(exc).__name__)
        other, by_ai = frozenset(), {}
    by_ai = _with_scope(
        by_ai,
        other,
        getattr(state, "identity", None),
        [str(b.get("book") or "") for b in books],
    )
    out = []
    for b in books:
        b = {k: v for k, v in b.items() if k not in ("other_owner", BY)}
        bid = str(b.get("book") or "")
        if bid in other:
            b |= {"other_owner": True, "why": SEE_ALSO_WHY, "required": False}
        elif bid in by_ai:
            b |= {"other_owner": True, BY: by_ai[bid], "why": BJ.why(by_ai[bid], BJ.rows(state.identity).get(bid)), "required": False}  # fmt: skip
        out.append(b)
    return {**checklist, "books": out}


def named(*args):
    """S1 for the run, with the AI judgement of the held company books (`book_judgement.named`; the engine's one call)."""
    from . import book_judgement as BJ

    return BJ.named(*args)


def result_marks(conn, state, allowed=()) -> dict:
    """The run result's marked books (`run_marks`): the code's and the AI judgement's, and which ones the AI's are."""
    marks = run_marks(conn, state, allowed)
    return {
        "other_owner_books": sorted(marks),
        "other_owner_by": {b: v for b, v in marks.items() if v},
    }


def run_marks(conn, state, allowed=()) -> dict[str, str]:
    """{id: "" (the code's mark) or the AI judgement's verdict} for the run's books (`of_run` and `book_judgement.applicable`). Only
    the code's marks when the judgement's switch is off or it judged none; a fault in the AI part keeps the code's marks."""
    from . import book_judgement as BJ
    from . import library as L

    code = of_run(conn, state, allowed)
    out = dict.fromkeys(code, "")
    ai = BJ.marks(getattr(state, "identity", None))
    if not ai:
        return _with_scope(
            out, (), getattr(state, "identity", None), state.books - state.reference_ids
        )
    try:
        by_id = {
            e["id"]: e
            for e in L.library(conn, exclude=frozenset({str(state.paper_id)}))
        }
        books = state.books - state.reference_ids
        cited = cited_ids(conn, state.paper_id, by_id, state.cited)
        extra = BJ.applicable({b: v for b, v in ai.items() if b in books}, by_id, cited, set(code))  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - the code's marks only
        log.info("governing judgement not read for the run (%s)", type(exc).__name__)
        extra = {}
    return _with_scope(
        out | extra,
        (),
        getattr(state, "identity", None),
        state.books - state.reference_ids,
    )


def _with_scope(marks: dict, other, identity, book_ids) -> dict:
    """`marks` with the scope marks (`book_scope.marks`) of the books nothing else marked (`other`: the code's own marks)."""
    from . import book_scope

    taken = set(marks) | set(other or ())
    scope = book_scope.marks(
        identity, sorted(b for b in book_ids or () if b and b not in taken)
    )
    return {**marks, **scope} if scope else marks


def of_run(conn, state, allowed=()) -> list[str]:
    """The sorted ids among a run's books that are marked (`other_owner_ids`); [] when the switch is off or on any fault (the run, its books
    and its sheets are then as before). `state`: the run's state (paper, books, reference ids, identity, cited ids)."""
    from . import library as L

    if not on():
        return []
    try:
        by_id = {
            e["id"]: e
            for e in L.library(conn, exclude=frozenset({str(state.paper_id)}))
        }
        fams = catalog_families(conn, state.paper_id, state.identity, allowed)
        books = sorted(state.books - state.reference_ids)
        cited = cited_ids(conn, state.paper_id, by_id, state.cited)
        return sorted(other_owner_ids(by_id, books, cited, fams))
    except Exception as exc:  # noqa: BLE001 - nothing is marked
        log.info("book owner not read (%s)", type(exc).__name__)
        return []


def mark_plan(conn, paper_id, books: list[dict], by_id, allowed=()) -> list[dict]:
    """PLAN TIME: the listed books (`{"id", "why"}`), each one marked (`other_owner_ids`) given `other_owner` True, from the paper's and its
    contract parts' citations read by code (the last ended review's S1 names too). Reads only."""
    from . import book_judgement as BJ
    from . import book_scope as BS

    if not (on() or BJ.on() or BS.on()) or not books:
        return books
    from app import aim_review_store

    from . import library as L

    try:
        run = aim_review_store.latest_run(conn, str(paper_id), ended=True)
        ident = json.loads((run or {}).get("identity_json") or "{}") or {}
        cited = frozenset(
            e["id"] for e, _n in L.cited_rule_books(conn, str(paper_id)) if e
        )
        other = frozenset()
        if on():
            fams = cited_families(
                conn, paper_id, ident, allowed, ident.get("equipment_type")
            )
            other = other_owner_ids(by_id, [b["id"] for b in books], cited, fams)
        # the last ended review's AI judgement (`book_judgement`), on top of the code's mark, never in place of it
        ai = BJ.marks(ident)
        by_ai = BJ.applicable(ai, by_id, cited | cited_ids(conn, paper_id, by_id), other) if ai else {}  # fmt: skip
        by_ai = _with_scope(
            by_ai, other, ident, [b["id"] for b in books]
        )  # a book of the other scope (`book_scope`)
        # the AI's reason as THIS caller may see it (the last run may be another user's): one naming an unreadable book is hidden
        said = BJ.said_for(conn, run, ident, allowed, books, by_ai)
    except Exception as exc:  # noqa: BLE001 - nothing is marked on the plan
        log.info("book owner not read for the plan (%s)", type(exc).__name__)
        return books
    return [
        {**b, "other_owner": True}
        if b["id"] in other
        else {
            **b,
            "other_owner": True,
            BY: by_ai[b["id"]],
            "other_owner_said": said.get(b["id"], ""),
        }
        if b["id"] in by_ai
        else b
        for b in books
    ]


def mark_points(conn, points: list[dict], run_id) -> None:
    """Each point whose rule book the RUN recorded as another owner's gets `other_owner` True (the sheet's basis line reads it). A run
    stored without the record (an older one) marks nothing, so a signed review keeps its files byte for byte."""
    if not run_id or not points:
        return
    try:
        row = conn.execute(
            "SELECT books_json FROM aim_runs WHERE run_id = ?", (str(run_id),)
        ).fetchone()
        books = json.loads(row[0]) if row and row[0] else []
    except Exception as exc:  # noqa: BLE001 - nothing is marked; the sheet is as before
        log.info("book owner record not read (%s)", type(exc).__name__)
        return
    marked = {
        str(b.get("id")): b.get(BY)
        for b in books
        if isinstance(b, dict) and b.get("other_owner")
    }
    if not marked:
        return
    for p in points:
        bid = str(p.get("book_document_id") or "")
        if bid in marked:
            p["other_owner"] = True
            if marked[
                bid
            ]:  # the AI judgement's mark: its own words on the basis line (`words`)
                p[BY] = marked[bid]
