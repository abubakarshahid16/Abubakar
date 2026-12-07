"""WHICH HELD COMPANY STANDARDS NOBODY CITES (7 Dec 2026, acceptance benchmark of the general review: on two datasheets of one owner, 39
issued comment rows rested on company standards of a family that neither the paper nor its contract cites, offered like the paper's own).

A FACT, NOT A GUESS ABOUT AN OWNER (coordinator, 7 Dec 2026): code reads which standard FAMILIES the paper and the contract parts on the run's
list cite (S1's `cited` names, and the company-style numbers and public standards printed in their text; held or not held, any revision).
A held company-role book is marked when the paper cites at least one standard and NEITHER the paper NOR its contract parts cite any standard
of the book's family (a family sharing a prefix with a cited one counts as cited: `_related`). The AI reads it in the catalog and the books
line, the plan and the basis line carry it: "a company standard of a family that neither this paper nor its contract cites: reference
practice only, applicability to be confirmed". No owner is named or inferred. The AI still decides: a book is still offered, sent and used;
no label, comment or class is changed. NEVER GOVERNING (8 Dec 2026): such a book is taken out of the type's governing / method /
service selection (`not_governing`, read by `checklist.wanted`: not required, offered in the catalog as reference practice), and every
run marks its checklist's books again for its own paper (`mark_checklist`: a saved checklist is shared by its type), giving a marked
book the reason `SEE_ALSO_WHY`. A book the paper or its contract cites, or of a cited family, keeps its place. A public code (API, ASME, ISO ... `standards_web_search.FAMILIES`), a book the paper cites, a book
with no company-style family, and a paper that cites no standard at all are never marked. POSITIVE EVIDENCE ONLY (review of #2198): a
book is marked only when the paper or its contract cites a family of some held company-role book (`_evidence`); a public family
(API, ASME, ISO ...) or a family of no held company book is no evidence, and without evidence nothing is marked (a paper citing only
public codes keeps every company book as the tables give it). WHOLE-TOKEN EQUALITY (round 6 of #2198, final design): the evidence
of the paper's owner is the set of HELD company books whose number is cited as a WHOLE TOKEN, and nothing else (`_alone_in`, a
whitelist): an S1 `cited` name that IS the held number (leading words without digits and an edition year aside), and the held
number as a whole token in one line of the paper's or a contract part's text. A number inside a tag, a line or a document number
(joined by any character), a name that is not the held number, the books cited by id (`cited_ids`) and any other token read in
the text only KEEP a book governing; no shape, prefix or `_related` match decides a demotion. Every fault marks nothing. Way back:
AIM_OTHER_OWNER_BOOKS_ENABLED=false (a checklist saved with marks then reads as on main: `mark_checklist` strips them).
No model, no network, no write.
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger(__name__)

#: Said beside the book in the catalog and the books line (what the AI reads).
REFERENCE_WORDS = "a company standard of a family that neither this paper nor its contract cites: reference practice only, applicability to be confirmed"
#: Said once above the catalog (the choice step).
CATALOG_NOTE = (
    'Books marked "other_owner" are company standards of a family that neither this paper nor its contract cites: reference practice only, '
    "applicability to be confirmed. Choose one only for a subject no book the paper or its contract cites, and no industry code "
    '(API, ASME, ISO, ...), covers, and say so in "why".'
)
#: Said once with the books of the checklist step.
BOOKS_NOTE = (
    'A book marked "'
    + REFERENCE_WORDS
    + '" is not known to apply: write its items as reference practice (word what_to_check as good '
    "practice, not as a requirement of this paper) and prefer a book the paper or its contract cites for the same subject."
)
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
_SEP = re.compile(r"[\u2010-\u2015\u2212/\\_]")
_IN_TEXT = re.compile(r"\b([A-Z]{2,10})-(?:[A-Z0-9]{1,8}-)*[A-Z0-9]*\d")


def _spelled(text) -> str:
    """One spelling for scanning: every dash, slash and underscore a hyphen, upper case."""
    return _SEP.sub("-", str(text or "")).upper()


def _held_in(text: str, held) -> set[str]:
    """The held families written in the folded text as a number in any spelling (spaces, dots and hyphens, up to two letter codes)."""
    return {
        f
        for f in held
        if re.search(
            rf"(?<![A-Z0-9]){re.escape(f)}[-. ]+(?:[A-Z]{{1,8}}[-. ]+){{0,2}}[A-Z0-9]*\d",
            text,
        )
    }


def _name_family(name, held=()) -> str | None:
    """KEEP SIDE ONLY: the family of one cited NAME in any spelling, wherever it stands in the name ("Company spec ZQ-ENG-900"):
    the first company-style number, else a held family's number in any spelling (`_held_in`). Never evidence."""
    one = _spelled(name).replace(".", "-")
    found = [m for m in (_IN_TEXT.search(one), _NAME.search(one)) if m]
    if found:
        # the first family token in the name
        return min(found, key=lambda m: m.start()).group(1)
    got = _held_in(one, held)
    return min(got) if got else None


class Cited(frozenset):
    """`cited_families`' answer: the families that KEEP a book (every family read, text too) and `.owner`, the EVIDENCE: the families
    of the held company books that a citation RESOLVES to (`library.resolve`), nothing else."""

    owner: frozenset = frozenset()

    def __new__(cls, keep, owner=()):
        self = super().__new__(cls, keep)
        self.owner = frozenset(owner)
        return self


def cited_families(conn, paper_id, identity, allowed=(), etype=None) -> Cited:
    """What the paper (S1's `cited` names, its text) and the contract parts that apply to it cite: a `Cited` (the families that keep a
    book; `.owner`, the EVIDENCE: the families of the HELD company books whose number is cited as a WHOLE TOKEN, `_alone_in`: an
    S1 name that is the held number, and the held number as a whole token in the paper's or a contract part's text). A number
    inside a longer code (a tag "90-PV-1234", a line number, a document number "ZQ-ENG-501-DS-0001") and a name that is not the
    held number are never evidence, whatever their shape. Empty when they cite nothing. Raises on any fault (the callers then mark
    nothing): a contract part not read is never left out quietly."""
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
            if f := _name_family(n, held):
                fams.add(f)  # KEEP side only
    # the contract parts that apply, among those the caller may read (`allowed`): the evidence can only narrow with access
    # (privacy rule 5: a part the person may not read never decides anything for them)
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
        # KEEP side: any token read in the text; EVIDENCE: only a held company book's number standing alone
        fams |= found
        owner |= _held_alone(text, own)
    return Cited(fams | owner, owner)


#: An edition after the number: ":YYYY" or "-YYYY" (dash or en dash), a year of 19xx or 20xx only.
_EDITION = r"(?:[:\-\u2010-\u2015\u2212](?:19|20)\d\d)?"
#: One character between two parts of the number: a dash (any kind), a space, a dot, or none.
_PART_SEP = r"[\-\u2010-\u2015\u2212 .]?"
#: What may touch the number on either side in text (besides the start or end of the line and whitespace).
_BOUND = "()[],;\"'"


def _number_re(identifier: str) -> str | None:
    """The held number's pattern: its letter and digit parts in order, each pair joined by at most one dash, space or dot."""
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", str(identifier or "")) if p]
    return _PART_SEP.join(re.escape(p.upper()) for p in parts) if parts else None


def _is_number(name: str, identifier: str) -> bool:
    """An S1 NAME is the held number: the whole name, after leading words without digits ("per", "Company spec") and an edition
    year, equals the number (case and separators folded). "ZQ-ENG-501-0001", "ZQ-ENG-501 Part 2" or "ZQ-ENG-501/DS-0001" is not."""
    num = _number_re(identifier)
    if not num:
        return False
    one = " ".join(str(name or "").upper().split())
    return bool(re.fullmatch(rf"(?:[^\W\d_]+ )*{num}{_EDITION}", one))


def _alone_in(text: str, identifier: str) -> bool:
    """One book: `_held_alone` for a single held number."""
    return bool(_held_alone(text, [("", identifier)]))


def _held_alone(text: str, own) -> set[str]:
    """WHOLE-TOKEN EQUALITY (a whitelist): the families among `own` ((family, held number) pairs) whose number stands in one line
    of `text` as a whole token. Accepted: "ZQ-ENG-501", "ZQ ENG 501", "ZQ.ENG.501", "ZQENG501", any case, en dash, with an edition
    ":2019" or "-2019" (19xx or 20xx). On both sides only the start or end of the line, whitespace or one of ( ) [ ] , ; " ' may
    touch it; a final "." or ":" only before whitespace or the end of the line. Never across a line break; never with a number or
    a short code ("0001", "A1") as the next or the previous word. TRADE-OFF (the safe side): a part or revision form
    ("ZQ-ENG-501-1", "-01", "-Rev2", " R1") is not evidence, so the book stays governing as on main.
    SPEED (reviewer B): the text is upper-cased ONCE per document, and a book is searched only when its first part occurs in it."""
    if not text:
        return set()
    upper = str(text).upper()
    out: set[str] = set()
    for fam, identifier in own:
        parts = [
            p.upper() for p in re.split(r"[^A-Za-z0-9]+", str(identifier or "")) if p
        ]
        if not parts or fam in out or parts[0] not in upper:
            continue
        for m in re.finditer(_PART_SEP.join(map(re.escape, parts)) + _EDITION, upper):
            # the pattern never crosses a line break: check the match within its own line
            ls = upper.rfind("\n", 0, m.start()) + 1
            le = upper.find("\n", m.end())
            line = upper[ls : le if le >= 0 else len(upper)]
            if _whole(line, m.start() - ls, m.end() - ls):
                out.add(fam)
                break
    return out


def _code_word(word: str) -> bool:
    """A neighbouring word that makes the number part of a longer code: it holds a digit, or it is a short letter code with digits."""
    w = word.strip("()[],;\"'.:")
    return bool(re.search(r"\d", w)) or bool(re.fullmatch(r"[A-Z]{1,3}\d+[A-Z0-9]*", w))


def _whole(line: str, start: int, end: int) -> bool:
    """The match `line[start:end]` is a whole token (see `_held_alone`)."""
    if start > 0:
        before = line[start - 1]
        if not (before.isspace() or before in _BOUND):
            return False
        prev = line[max(0, start - 80) : start].split()  # the word before
        if before.isspace() and prev and _code_word(prev[-1]):
            return False
    if end < len(line):
        after = line[end]
        if after in ".:":
            if end + 1 < len(line) and not line[end + 1].isspace():
                return False
        elif not (after.isspace() or after in _BOUND):
            return False
        # the next word only
        nxt = line[end : end + 80].split() if after.isspace() else []
        if nxt and _code_word(nxt[0]):
            return False
    return True


def catalog_families(conn, paper_id, identity, allowed):
    """`cited_families` for the choice step: None when the switch is off or on any fault (nothing is then marked)."""
    if not on():
        return None
    try:
        return cited_families(
            conn, paper_id, identity, allowed, (identity or {}).get("equipment_type")
        )
    except Exception as exc:  # noqa: BLE001 - nothing is marked
        log.info("book owner not read for the catalog (%s)", type(exc).__name__)
        return None


def _evidence(families) -> set[str]:
    """POSITIVE EVIDENCE of the paper's owner: a `Cited`'s `.owner` only (held company books cited standing alone, `cited_families`).
    The held books the paper cites by id (`cited_ids`: the text path may read a number inside a longer code) and a plain set of
    families only KEEP a book; no shape, prefix or `_related` match is evidence."""
    return set(getattr(families, "owner", ()) or ())


def cited_ids(conn, paper_id, by_id, cited=()) -> frozenset[str]:
    """The held books the paper cites: the job's / run's ids (`cited`) and the paper's own stored citations (`book_names.paper_cited`).
    One home for every caller (`not_governing`, `mark_checklist`, `of_run`), so the selection and the run's mark never disagree."""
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


def not_governing(
    conn, paper_id, ident, allowed, ids, by_id=None, cited=()
) -> frozenset[str]:
    """THE GOVERNING SELECTION (`checklist.wanted`): the ids among `ids` (the type's governing, method and service books) that are
    marked (`other_owner_ids`, with the books the paper itself cites never marked): they are not required and never "governs", only
    offered as reference practice. frozenset() when the switch is off or on any fault (the selection is then as before)."""
    if not on() or not ids:
        return frozenset()
    from . import library as L

    try:
        if by_id is None:
            by_id = {
                e["id"]: e for e in L.library(conn, exclude=frozenset({str(paper_id)}))
            }
        return other_owner_ids(
            by_id,
            ids,
            cited_ids(conn, paper_id, by_id, cited),
            catalog_families(conn, paper_id, ident, allowed),
        )
    except Exception as exc:  # noqa: BLE001 - nothing is taken out of the governing selection
        log.info("book owner not read for the governing books (%s)", type(exc).__name__)
        return frozenset()


def mark_checklist(conn, state, checklist, allowed=()):
    """THE RUN'S OWN MARK ON ITS CHECKLIST'S BOOKS (8 Dec 2026): a SAVED checklist is reused by every paper of its type, so a mark
    (or a "governs" reason) saved with it belongs to the paper it was built for. Each run marks again, from THIS paper's and its
    contract's citations: a marked book gets `other_owner` and the reason `SEE_ALSO_WHY` (never "governs"), an unmarked one loses a
    saved mark. A copy; the saved checklist and its sha are untouched. Switch off: the checklist as main (a saved `other_owner` mark dropped; the saved why and required are the build's own); a fault: no book
    is marked."""
    if not isinstance(checklist, dict):
        return checklist
    books = [b for b in checklist.get("books") or [] if isinstance(b, dict)]
    if not books:
        return checklist
    if not on():  # the way back: a mark saved while the switch was on is dropped, so every reader sees main's checklist
        if not any(b.get("other_owner") for b in books):
            return checklist
        return {**checklist, "books": [{k: v for k, v in b.items() if k != "other_owner"} for b in books]}  # fmt: skip
    from . import library as L

    try:
        by_id = {
            e["id"]: e
            for e in L.library(conn, exclude=frozenset({str(state.paper_id)}))
        }
        fams = catalog_families(conn, state.paper_id, state.identity, allowed)
        other = other_owner_ids(
            by_id,
            [str(b.get("book") or "") for b in books],
            cited_ids(conn, state.paper_id, by_id, state.cited),
            fams,
        )
    except Exception as exc:  # noqa: BLE001 - no book is marked
        log.info("book owner not read for the checklist (%s)", type(exc).__name__)
        other = frozenset()
    out = []
    for b in books:
        b = {k: v for k, v in b.items() if k != "other_owner"}
        if str(b.get("book") or "") in other:
            b |= {"other_owner": True, "why": SEE_ALSO_WHY, "required": False}
        out.append(b)
    return {**checklist, "books": out}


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
    if not on() or not books:
        return books
    from app import aim_review_store

    from . import library as L

    try:
        run = aim_review_store.latest_run(conn, str(paper_id), ended=True)
        ident = json.loads((run or {}).get("identity_json") or "{}") or {}
        fams = cited_families(
            conn, paper_id, ident, allowed, ident.get("equipment_type")
        )
        cited = frozenset(
            e["id"] for e, _n in L.cited_rule_books(conn, str(paper_id)) if e
        )
        other = other_owner_ids(by_id, [b["id"] for b in books], cited, fams)
    except Exception as exc:  # noqa: BLE001 - nothing is marked on the plan
        log.info("book owner not read for the plan (%s)", type(exc).__name__)
        return books
    return [{**b, "other_owner": True} if b["id"] in other else b for b in books]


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
        str(b.get("id")) for b in books if isinstance(b, dict) and b.get("other_owner")
    }
    if not marked:
        return
    for p in points:
        if str(p.get("book_document_id") or "") in marked:
            p["other_owner"] = True
