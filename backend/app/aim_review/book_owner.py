"""WHOSE COMPANY STANDARD A HELD BOOK IS (7 Dec 2026, acceptance benchmark of the general review: on two datasheets of one owner,
39 issued comment rows rested on another owner's company standards, which the library holds in quantity, while the paper's own owner
standards and the industry codes govern it).

THE FACT GIVEN TO THE AI, NEVER A DECISION OVER IT (owner's AI-first decision of 7 Dec 2026): every held company standard is a rule
book by its recorded role (`library.is_own`; the client is a joint operation of its owner companies, 18 Nov 2026), and `library.rule_pool`,
`governing_books` and "rules of this kind" choose books by subject and kind only: nothing in the choice, in the catalog the AI reads or
in the CRS basis line said whose standard a book is. Here code reads two facts and states them:
  * the paper's OWNER FAMILIES: the issuing family of every company-style standard number the paper cites (S1's verified `cited` names,
    `family_of`: "<LETTERS>-..." and not a public body of `standards_web_search.FAMILIES`) and of each held book the paper cites;
  * a held book's family, by its identifier the same way.
A held company book whose family is NOT one of the paper's owner families, that the paper does not cite and when the paper names at
least one owner family, is "another owner's company standard": REFERENCE PRACTICE, NOT GOVERNING. The AI reads that in the catalog and
in the books line and is asked to cite it that way (`CATALOG_NOTE`, `BOOKS_NOTE`); the plan and the run's book record carry it
(`other_owner`); the CRS basis line says it instead of "contract applicability to be confirmed" (`BASIS_WORDS`). A book is still offered,
still sent and still used when the AI chooses it: nothing is removed, no label, comment or class is changed. A paper that names no
owner family (nothing to compare with), a public code (API, ASME, ISO ...) or a book with no company-style family: never marked.
Way back: AIM_OTHER_OWNER_BOOKS_ENABLED=false (nothing is marked; the run, the prompts and the sheets are as before).
No model, no network, no write.
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger(__name__)

#: Said beside the book in the catalog and the books line (what the AI reads).
REFERENCE_WORDS = "another owner's company standard: reference practice, not governing"
#: Said once above the catalog (the choice step).
CATALOG_NOTE = (
    'Books marked "other_owner" are another owner\'s company standards: reference practice for this paper, not its governing '
    "standards. Choose them only for a subject no governing book of this paper's own owner or industry code (API, ASME, ISO, ...) "
    'covers, and say so in "why".'
)
#: Said once with the books of the checklist step.
BOOKS_NOTE = (
    'A book marked "'
    + REFERENCE_WORDS
    + "\" is not a requirement of this paper's own owner: write its items as reference practice "
    "(word what_to_check as good practice, never as what the paper's owner requires) and prefer a governing book of the same subject."
)
#: The basis line's words for a point resting on such a book (`aim_review_client_crs.basis_line`).
BASIS_WORDS = "reference practice of another owner; not governing"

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


def owner_families(cited_names, held_cited_identifiers=()) -> frozenset[str]:
    """The paper's owner families: those of the standards it names that are standards (`book_names.reference_kind`) and of the held books
    it cites (`held_cited_identifiers`)."""
    from . import book_names as BN

    out = set()
    for n in cited_names or ():
        if BN.reference_kind(n) == BN.STANDARD and (f := family_of(n)):
            out.add(f)
    out |= {f for i in held_cited_identifiers or () if (f := family_of(i))}
    return frozenset(out)


def cited_names(identity) -> list[str]:
    """The names in a run identity's `cited` list (S1: each as the paper writes it)."""
    out = []
    for c in (identity or {}).get("cited") or []:
        n = c.get("name") if isinstance(c, dict) else c
        if n and str(n).strip():
            out.append(str(n))
    return out


def other_owner_ids(
    lib_by_id: dict, book_ids, identity, cited_ids=frozenset()
) -> frozenset[str]:
    """The ids among `book_ids` that are another owner's company standards for the paper whose S1 identity is `identity`
    (see the module). `lib_by_id`: {id: library entry}; `cited_ids`: the held books the paper cites (never marked)."""
    if not on():
        return frozenset()
    from . import library as L

    cited_ids = frozenset(cited_ids or ())
    fams = owner_families(cited_names(identity), [L.identifier_of(lib_by_id[c]) for c in cited_ids if c in lib_by_id])  # fmt: skip
    if not fams:
        return frozenset()
    out = set()
    for b in book_ids:
        e = lib_by_id.get(b)
        if e is None or b in cited_ids or not L.is_own(e):
            continue
        fam = family_of(L.identifier_of(e))
        if fam and fam not in fams:
            out.add(b)
    return frozenset(out)


def of_run(conn, state) -> list[str]:
    """The sorted ids among a run's books that are another owner's company standards; [] when the switch is off or on any fault (the run,
    its books and its sheets are then as before). `state`: the run's state (paper, books, reference ids, identity, cited ids)."""
    from . import library as L

    if not on():
        return []
    try:
        by_id = {
            e["id"]: e
            for e in L.library(conn, exclude=frozenset({str(state.paper_id)}))
        }
        books = sorted(state.books - state.reference_ids)
        return sorted(other_owner_ids(by_id, books, state.identity, state.cited or ()))
    except Exception as exc:  # noqa: BLE001 - nothing is marked
        log.info("book owner not read (%s)", type(exc).__name__)
        return []


def mark_plan(conn, paper_id, books: list[dict], by_id) -> list[dict]:
    """PLAN TIME: the listed books (`{"id", "why"}`), each of another owner's company standards given `other_owner` True, by the paper's
    last ended review's S1 identity (a first review has none: nothing is marked). Reads only."""
    if not on() or not books:
        return books
    from app import aim_review_store

    from . import library as L

    try:
        run = aim_review_store.latest_run(conn, str(paper_id), ended=True)
        ident = json.loads((run or {}).get("identity_json") or "{}") or {}
        cited = frozenset(
            e["id"] for e, _n in L.cited_rule_books(conn, str(paper_id)) if e
        )
        other = other_owner_ids(by_id, [b["id"] for b in books], ident, cited)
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
