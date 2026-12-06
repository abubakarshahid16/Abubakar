"""THE SUBJECT ROUTE OF A CONTRACTOR PAPER'S CONTRACT REQUIREMENTS (owner's correction C.4, 6 Dec 2026: "contractor reviews genuinely
investigate applicable project contracts and specifications alongside standards. Do not depend solely on explicit contractor references,
equipment tags or an arbitrary six-part limit").

Routes 1 to 3 of `contract_reqs` need a citation, a recorded tag or a recorded contract package. On the live copy of 6 Dec 2026 none of
the 91 contract documents had a project recorded and the papers cited no part, so 4 of 5 contractor papers got no part at all. This
route finds the held contract parts and specifications that STATE REQUIREMENTS ABOUT what the paper is about, the way the general
review picks rule books: by the paper's EQUIPMENT TYPE (the app's taxonomy), never by words the paper and a part happen to share.

HOW (`found`), with the app's own search and readers, nothing new:
  1. THE SUBJECT (`paper_types`): the review's own equipment type (the stored reading at plan time, the AI's "named the paper" at run
     time), else the type the paper's first page names (`book_names.first_page_types`), else the paper's RECORDED equipment
     (`document_classification.equipment_type`) read by the app's vocabulary (`subject_scope`). The search phrase is the type's own
     name in the taxonomy (`library.taxonomy`), never the paper's words. No type: this route finds nothing.
  2. THE SEARCH (`search_hits`): the app's hybrid search (`search.search`: keyword and dense, fused, reranked; the technical query's
     wide reach), INSIDE the ids it is given only (the parts the person may read; at run time the parts on the run's stored list).
     Nothing leaves this computer: the search is local.
  3. A REQUIREMENT ABOUT THE TYPE, by code (`about`): a sentence of a found passage (`claims.split_sentences`) that OBLIGES something
     (shall, must, is to be: `standards.subject_of` reads a subject only before a mandatory verb or a limit) and whose SUBJECT names
     the type by the app's vocabulary, unambiguously (a family word that can mean several types, one of them the paper's, does
     not count). A mention in a table, a legend, a man-hour or training list states no obligation, so it never counts (measured on the
     live copy: the first form of this route, which counted mentions, gave 3 WRONG of 3 parts read).
  4. A part APPLIES when at least MIN_REQUIREMENTS different such sentences were found in it, and it is TECHNICAL by its own title
     and headings (`contract_subject`), so a commercial schedule never applies.
The parts are in the order of their count, then of their best passage. Read only: no model, no write, no socket."""

from __future__ import annotations

import logging
import re
from collections import defaultdict

log = logging.getLogger(__name__)

WHY_SUBJECT = "contract requirement: found by subject (it states requirements about this paper's equipment type)"
#: Passages the search returns and the reranker reads (the technical query's wide reach, `technical_query_contracts`).
LIMIT = 60
CANDIDATES = 80
#: A part applies when at least this many different requirement sentences about the type were found in it (one is a passing word).
MIN_REQUIREMENTS = 2
#: Said when the search could not be run: the other routes still stand.
SEARCH_FAILED = "the search for contract parts by subject could not be run: only the parts found by citation, tag or package are listed"


def _taxonomy_name(type_id: str) -> str:
    from . import library as L

    name = next((t["name"] for t in L.taxonomy() if t["id"] == type_id), type_id)
    return re.sub(r"\s*\([^)]*\)", "", str(name)).strip() or str(type_id)


def recorded_types(conn, paper_id: str) -> list[str]:
    """The taxonomy ids the paper's RECORDED equipment names, read by the app's vocabulary (a recorded name the taxonomy maps is
    taken as it is)."""
    from app import subject_scope

    from . import library as L

    row = conn.execute(
        "SELECT equipment_type FROM document_classification WHERE document_id = ?",
        (str(paper_id),),
    ).fetchone()
    said = str((row[0] if row else "") or "").strip()
    if not said:
        return []
    direct = L.type_id_of(said)
    if direct:
        return [direct]
    named = subject_scope.vocabulary().equipment_in(said)
    return sorted({L.type_id_of(n) for n in named} - {None, ""})


def paper_type(conn, paper_id: str, type_id: str | None) -> str | None:
    """The ONE type the review reads the paper as: the review's own, else its first page's, else its recorded equipment's (only when
    that names one type)."""
    from .book_names import first_page_types

    if type_id:
        return type_id
    first = first_page_types(conn, str(paper_id))
    if first:
        return first[0]
    recorded = recorded_types(conn, paper_id)
    return recorded[0] if len(recorded) == 1 else None


def paper_types(conn, paper_id: str, type_id: str | None) -> tuple[set[str], str]:
    """(the taxonomy types the paper is about: its type and the types it also applies as; the search phrase: the type's name)."""
    from . import library as L

    tid = paper_type(conn, paper_id, type_id)
    types, _family = L.type_set(tid)
    return types, (_taxonomy_name(tid) if tid and types else "")


def search_hits(phrase: str, ids: frozenset[str]) -> list[dict]:
    """The app's hybrid search (`search.search`) of `phrase`, inside `ids` only (the access scope is applied inside its SQL)."""
    from app import search

    if not phrase or not ids:
        return []
    res = search.search(phrase, limit=LIMIT, candidates=CANDIDATES, rerank=True, dense=True,
                        allowed_document_ids=frozenset(ids), rerank_candidates=LIMIT)  # fmt: skip
    return list(res.get("hits") or [])


def technical(conn, doc_id: str) -> bool:
    """A part is TECHNICAL by its own title, headings and body (`contract_subject.decide`), as route 3 reads it."""
    from . import contract_package as CP
    from . import contract_subject as CS

    return (
        CS.decide(conn, doc_id, CP._titles(conn, doc_id), True, False) == CS.TECHNICAL
    )


def names_type(subject: str, types: set[str]) -> bool:
    """Does a requirement's SUBJECT name one of `types` unambiguously: a spelling of the app's vocabulary whose every meaning is one
    of `types` (the type's own name; never a family word that also means a sibling type the paper is not)."""
    from app import subject_scope

    from . import library as L

    vocab = subject_scope.vocabulary()
    if vocab.pattern is None:
        return False
    for m in vocab.pattern.finditer(subject_scope._fold(subject)):
        meant = {L.type_id_of(n) for n in vocab.equipment_in(m.group(0))} - {None, ""}
        if meant and meant <= types:
            return True
    return False


def about(text: str, types: set[str]) -> list[str]:
    """The sentences of `text` that oblige something and whose subject names the type (`names_type`), each in one line."""
    from app import claims, standards

    out = []
    for sentence in claims.split_sentences(str(text or "")):
        subject = standards.subject_of(sentence)
        if subject and names_type(subject, types):
            out.append(" ".join(sentence.split()))
    return out


def found(conn, paper_id: str, ids, type_id: str | None) -> list[str]:
    """Of `ids` (contract parts and specifications the person may read), those that state requirements about the paper's equipment
    type (the module says how), best first. Raises what the search raises (the caller says it and keeps the other routes)."""
    ids = frozenset(str(d) for d in ids or ())
    types, phrase = paper_types(conn, paper_id, type_id)
    if not types or not ids:
        return []
    said: dict[str, set[str]] = defaultdict(set)
    best: dict[str, float] = {}
    for h in search_hits(phrase, ids):
        d = str(h.get("document_id") or "")
        if d not in ids:
            continue  # outside the scope given: never (the search applies it); kept as a second fence
        got = about(h.get("text"), types)
        if got:
            said[d].update(got)
            score = h.get("rerank_score")
            best[d] = max(
                best.get(d, float("-inf")), float(score) if score is not None else 0.0
            )
    hit = [d for d, s in said.items() if len(s) >= MIN_REQUIREMENTS]
    return sorted(
        (d for d in hit if technical(conn, d)),
        key=lambda d: (-len(said[d]), -best[d], d),
    )
