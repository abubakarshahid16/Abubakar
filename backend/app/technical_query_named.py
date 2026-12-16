"""THE DOCUMENTS A QUERY NAMES, LOOKED UP FIRST (goal 17, owner's live check of 16 Dec 2026: a conflict finding named the drawing and
the calculation it was about, and the evidence search never opened either; the reply rested on general contract clauses and on
sources about other subjects).

A contractor's TQ or CFC names the papers it is about by their numbers: "drawing ABC-1234-DW-0001 shows ...", "calculation
ABC-91-CA-0007 gives ...". Code reads those numbers from the query's own words (subject, question, the e-mail's question and the
pages of its attached form), matches them to held documents the person may read (by the recorded document number, the standard's
identifier or the file name), and searches THOSE documents first for the question. Their best passages are listed before the general
search's, are always handed to the draft (as the form's own clause citations are), and each says why it is there ("the query names
this document: <number>").

Never: a query's own attachment (context, never an authority), a held-out document of a benchmark (`technical_query_auto._held_out`),
a document the person may not read, a file on the block list. Under a benchmark policy no correspondence item is opened by number
(it could hold any query's answer). A contractor's own submittal held in the library IS opened when named (a named calculation is
often the contractor's); its authority is said beside it as for every source (`evidence_authority`). A query's own TQ / CFC number is never a document number here. Text handling and local search only: nothing leaves.
"""

from __future__ import annotations

import logging
import sqlite3
import re
from typing import Any

log = logging.getLogger(__name__)

#: A document number: three or more groups of letters / digits joined by "-", "_" or "/" ("ABC-1234-DW-0001", "12-345-678").
_DOCUMENT_NUMBER = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]+(?:[-_/][A-Za-z0-9]+){2,}(?![A-Za-z0-9])")
#: A date written with separators is never a document number.
_DATE = re.compile(r"^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})$")
#: Groups that mark a query's own reference (a TQ / CFC / RFI / IQ number), never a document's.
_QUERY_GROUPS = frozenset({"TQ", "CFC", "RFI", "IQ", "TQR"})
#: The fewest letters and digits a number holds (shorter strings match too many file names).
MIN_CHARS = 8
#: How many named documents are searched, and how many passages of each are listed.
MAX_DOCUMENTS = 5
PER_DOCUMENT = 2
#: How many named passages a draft is given at most (they come right after the kept ones and the earlier rulings).
MAX_DRAFT = 4


def norm(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (number or "").upper())


def numbers_in(texts: list[str]) -> list[str]:
    """The document numbers written in `texts`, each once, in order (as written)."""
    out: list[str] = []
    seen: set[str] = set()
    for text in texts:
        for m in _DOCUMENT_NUMBER.finditer(text or ""):
            token = m.group(0).strip("-_/")
            key = norm(token)
            groups = {g.upper() for g in re.split(r"[-_/]", token)}
            if len(key) < MIN_CHARS or key in seen or _DATE.match(token) or groups & _QUERY_GROUPS:
                continue
            if not re.search(r"[A-Za-z]", key) and len(key) < 10:  # an all-digit number needs to be long to be a document's
                continue
            seen.add(key)
            out.append(token)
    return out


def query_texts(item: dict[str, Any]) -> list[str]:
    """The query's own words: subject, the wording the system works from, the e-mail's question, its attached form's pages."""
    from .technical_query_auto import working

    texts = [str(item.get("subject") or ""), working(item)[0], str(item.get("extracted_question_main") or item.get("extracted_question") or "")]
    for part in item.get("attachment_context") or []:
        if isinstance(part, dict):
            texts.append(str(part.get("text") or ""))
    return texts


def _candidates(conn, ids: frozenset[str]) -> list[dict[str, Any]]:
    if not ids:
        return []
    rows: list[dict[str, Any]] = []
    ordered = sorted(ids)
    for start in range(0, len(ordered), 500):
        chunk = ordered[start:start + 500]
        marks = ",".join("?" for _ in chunk)
        rows += [dict(r) for r in conn.execute(
            f"SELECT d.id AS id, d.filename AS filename, c.document_number AS document_number, c.title AS title "
            f"FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id IN ({marks})", tuple(chunk))]  # fmt: skip
    return rows


def _names(row: dict[str, Any]) -> set[str]:
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", str(row.get("filename") or ""))
    return {n for n in (norm(str(row.get("document_number") or "")), norm(stem)) if n}


def match(conn, numbers: list[str], ids: frozenset[str]) -> dict[str, str]:
    """{document id: the number that names it} for the documents among `ids` that carry one of `numbers` (their recorded number, or
    their file name holds it). One number may name several documents (revisions, split parts); every one is returned."""
    if not numbers or not ids:
        return {}
    wanted = [(n, norm(n)) for n in numbers]
    out: dict[str, str] = {}
    for row in _candidates(conn, ids):
        names = _names(row)
        for shown, key in wanted:
            if any(key == n or key in n for n in names):
                out[str(row["id"])] = shown
                break
    return out


def _excluded(conn, item: dict[str, Any], attachment_documents) -> frozenset[str]:
    """The documents never opened by number: attachments, held-out ones, and under a benchmark policy every correspondence item."""
    from . import correspondence_store
    from .technical_query_auto import _held_out

    out = frozenset(attachment_documents or ()) | _held_out(item)
    if correspondence_store.policy() != "normal":
        try:
            out |= frozenset(r[0] for r in conn.execute("SELECT document_id FROM correspondence_items").fetchall())
        except sqlite3.OperationalError as exc:  # no correspondence table: nothing more to hold out
            log.info("technical query: no correspondence table to hold out (%s)", type(exc).__name__)
    return out


def readable_named(conn, item: dict[str, Any], allowed, attachment_documents, *, unrestricted: bool = False) -> dict[str, str]:
    """{document id: number} of the held documents the query names that this person may read (never blocked, never excluded)."""
    from . import technical_query_material

    numbers = numbers_in(query_texts(item))
    if not numbers:
        return {}
    if unrestricted:
        ids = frozenset(str(r[0]) for r in conn.execute("SELECT id FROM documents").fetchall())
    else:
        ids = frozenset(str(d) for d in allowed or ())
    ids -= _excluded(conn, item, attachment_documents)
    found = match(conn, numbers, ids)
    return {d: n for d, n in found.items() if not technical_query_material._blocked(conn, d)}


def search(question: str, named: dict[str, str]) -> list[dict[str, Any]]:
    """The best passages of the named documents for the question (local dense + keyword search, one rerank): at most PER_DOCUMENT of
    each of the first MAX_DOCUMENTS documents, best document first. Each is tagged `named` (the number) and `cited` (listed first,
    never held back by the listing's cut, as the form's own clause citations are). A search that fails is logged and gives none."""
    from . import search as S
    from .technical_query_contracts import WIDE_CANDIDATES, WIDE_SHORTLIST

    if not named or not question.strip():
        return []
    try:
        res = S.search(question, limit=MAX_DOCUMENTS * PER_DOCUMENT * 3, rerank=True, dense=True,
                       allowed_document_ids=frozenset(named), candidates=WIDE_CANDIDATES, rerank_candidates=WIDE_SHORTLIST)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - the general search still runs; the coverage line says this one did not
        log.warning("technical query: the documents the query names could not be searched (%s)", type(exc).__name__)
        return []
    per: dict[str, list[dict[str, Any]]] = {}
    for hit in res.get("hits") or []:
        doc = str(hit.get("document_id") or "")
        if doc not in named or not (hit.get("text") or "").strip() or hit.get("page_start") is None:
            continue
        if doc not in per and len(per) >= MAX_DOCUMENTS:
            continue
        if len(per.setdefault(doc, [])) < PER_DOCUMENT:
            per[doc].append({**hit, "named": named[doc], "cited": True})
    return [h for hits in per.values() for h in hits]


def coverage_line(named: dict[str, str], hits: list[dict[str, Any]], numbers: list[str]) -> str:
    """One sentence for the coverage: how many numbers the query names, how many are held and readable, how many gave a passage."""
    if not numbers:
        return ""
    held = len(set(named.values()))
    used = len({h["document_id"] for h in hits})
    return (f" The query names {len(numbers)} document number(s); {held} of them held and readable by you"
            + (f", searched first ({used} document(s) gave a passage)." if held else "."))  # fmt: skip


def first(hits: list[dict[str, Any]], named_hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The listing order: the form's own clause citations, then the named documents' passages, then the rest; each passage once."""
    def key(h: dict[str, Any]) -> tuple:
        return (h.get("document_id"), h.get("page_start"), (h.get("text") or "")[:200])

    taken = {key(h) for h in named_hits}
    rest = [h for h in hits if key(h) not in taken]
    cited = [h for h in rest if h.get("cited")]
    return cited + named_hits + [h for h in rest if not h.get("cited")]


# ------------------------------------------------------------------ the project's design documents on the subject

#: The recorded roles of the project's own design papers (a FEED drawing, a design basis, a calculation the library holds as a
#: supporting document, a specification). A contract, a standard, an earlier reply, a contractor submittal: searched elsewhere.
DESIGN_ROLES = ("SUPPORTING_DOCUMENT", "SPECIFICATION")
#: How many design-document passages join the listing at most, and of one document.
DESIGN_HITS = 4
DESIGN_PER_DOCUMENT = 2


def design_ids(conn, item: dict[str, Any], allowed, attachment_documents) -> frozenset[str]:
    """The readable design documents (`DESIGN_ROLES`), never an attachment, a held-out one, a correspondence item or a blocked file."""
    from . import technical_query_material

    ids = sorted(str(d) for d in allowed or ())
    if not ids:
        return frozenset()
    out: set[str] = set()
    roles = ",".join("?" for _ in DESIGN_ROLES)
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ",".join("?" for _ in chunk)
        out |= {str(r[0]) for r in conn.execute(
            f"SELECT document_id FROM document_classification WHERE document_role IN ({roles}) AND document_id IN ({marks})",
            (*DESIGN_ROLES, *chunk))}  # fmt: skip
    try:
        correspondence = frozenset(str(r[0]) for r in conn.execute("SELECT document_id FROM correspondence_items").fetchall())
    except sqlite3.OperationalError:  # no correspondence table: none to leave out
        correspondence = frozenset()
    out -= _excluded(conn, item, attachment_documents) | correspondence
    return frozenset(d for d in out if not technical_query_material._blocked(conn, d))


def design_search(question: str, ids: frozenset[str], already: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """The project design documents' best passages for the question, above the draft's relevance floor (`RELEVANCE_FLOOR`): at most
    DESIGN_HITS, DESIGN_PER_DOCUMENT of a document; a document already searched by its number (`already`) is not searched twice."""
    from . import search as S
    from .technical_query_auto import RELEVANCE_FLOOR
    from .technical_query_contracts import WIDE_CANDIDATES, WIDE_SHORTLIST

    inside = frozenset(ids) - frozenset(already)
    if not inside or not question.strip():
        return []
    try:
        res = S.search(question, limit=DESIGN_HITS * 3, rerank=True, dense=True, allowed_document_ids=inside,
                       candidates=WIDE_CANDIDATES, rerank_candidates=WIDE_SHORTLIST)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - the contracts and standards still stand
        log.warning("technical query: the design documents could not be searched (%s)", type(exc).__name__)
        return []
    out: list[dict[str, Any]] = []
    per: dict[str, int] = {}
    for hit in res.get("hits") or []:
        doc = str(hit.get("document_id") or "")
        score = hit.get("rerank_score")
        if doc not in inside or not (hit.get("text") or "").strip() or hit.get("page_start") is None:
            continue
        if score is None or float(score) < RELEVANCE_FLOOR or per.get(doc, 0) >= DESIGN_PER_DOCUMENT:
            continue
        per[doc] = per.get(doc, 0) + 1
        # listed with the cited ones (never cut by the listing's floor, which is measured from the first searched passage); they
        # are already above the draft's floor and at most DESIGN_HITS
        out.append({**hit, "design": True, "cited": True})
        if len(out) >= DESIGN_HITS:
            break
    return out


def design_line(ids: frozenset[str], hits: list[dict[str, Any]]) -> str:
    if not ids:
        return ""
    return (f" Searched the {len(ids)} project design document(s) you may read (supporting documents and specifications); "
            f"passages in {len({h['document_id'] for h in hits})}.")


def with_design(hits: list[dict[str, Any]], design: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The design passages right after the cited (form and named) ones, before the general search's; each passage once."""
    def key(h: dict[str, Any]) -> tuple:
        return (h.get("document_id"), h.get("page_start"), (h.get("text") or "")[:200])

    taken = {key(h) for h in hits}
    design = [h for h in design if key(h) not in taken]
    cited = [h for h in hits if h.get("cited")]
    return cited + design + [h for h in hits if not h.get("cited")]
