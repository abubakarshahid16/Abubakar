"""COUNTS IN CHAT, BY CODE, ON BOTH ENGINES (owner's item 8, 2 Dec 2026: "how many documents / standards / contracts / queries /
reviews must be answered from the app's own records for any kind and the total, on both engines").

A count question ("how many standards", "total documents", "number of CFCs", "how many signed reviews") is answered here, from
the app's own tables, BEFORE any model is asked (`chat.ask`). Nothing is sent anywhere on either engine: the answer is numbers and
the words around them, written by code. It never names a document, and holds no document text.

WHY CLAUDE SAID IT COULD NOT COUNT: the older library count (`corpus.inventory_question`) knows only "how many / number of / count
<documents>", so "total documents", "how many queries" or "how many reviews" fell through to Claude-first. In Claude mode with
nothing picked, Claude-first has no document and no counting tool, so it answered that it could not count. This module is asked
first, on both engines, and covers every kind below and the total.

THE RULES (CLAUDE.md rules 4 and 5):
  * only what the person may read: documents in `allowed` (their grants, already without the technical-query attachments nobody filed
    and the held-out documents: `access.scope_for_user`); technical queries they may see (`technical_queries._visible_where`); general
    reviews of papers they may read (`aim_review_runs._rows`). A document outside it is never counted, never named;
  * every count states its boundary ("documents you may open"; how many query attachments are kept apart; how many documents have no
    recorded kind yet);
  * the documents total is the Documents page's own count (`api.documents.list_documents`: every document of the scope, whatever its
    reading state); query attachments are kept apart and said apart, as the owner counts them ("628 + 55");
  * standards: company standards by role plus held public standards with no role (`technical_query_contracts.standard_entries`, the
    general review's rule-book definition); contracts: role CONTRACT_DOCUMENT or a recorded kind "contract"; specifications: role
    SPECIFICATION; submittals: role CONTRACTOR_SUBMITTAL; procedures, datasheets, drawings, calculations, studies: the recorded kind.

NOT BEHIND CHAT_DATABASE_TOOLS_ENABLED: that switch guards answers that NAME documents and could later reach Claude as chat history
(`chat_records`, `chat_db_tools`). A count names nothing, quotes nothing and is written by code; it is the same kind of answer the
library count (`corpus`) already gives on both engines without that switch.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from .db import connect

REASON = "counted from the app's own records, not from document text"
YOU = "you may open"

#: The noun a reader types -> what is counted. Plural and singular; longest phrases first when matched.
SUBJECTS: dict[str, str] = {
    "documents": "documents", "document": "documents", "files": "documents", "file": "documents", "papers": "documents",
    "paper": "documents", "pdfs": "documents",
    "standards": "standards", "standard": "standards", "rule books": "standards",
    "company standards": "standards:company", "company standard": "standards:company",
    "public standards": "standards:public", "public standard": "standards:public",
    "contracts": "contracts", "contract": "contracts", "contract documents": "contracts",
    "specifications": "specifications", "specification": "specifications", "specs": "specifications",
    "submittals": "submittals", "submittal": "submittals", "contractor submittals": "submittals",
    "procedures": "kind:procedure", "procedure": "kind:procedure",
    "datasheets": "kind:datasheet", "datasheet": "kind:datasheet", "data sheets": "kind:datasheet",
    "drawings": "kind:drawing", "drawing": "kind:drawing",
    "calculations": "kind:calculation", "calculation": "kind:calculation",
    "studies": "kind:study", "study": "kind:study",
    "technical queries": "queries", "technical query": "queries", "queries": "queries", "query": "queries",
    "tqs": "queries:TQ", "tq": "queries:TQ", "cfcs": "queries:CFC", "cfc": "queries:CFC",
    "signed reviews": "reviews:signed", "reviews": "reviews", "review": "reviews",
}  # fmt: skip
_SUBJECT = re.compile(
    r"\b("
    + "|".join(
        re.escape(s).replace(r"\ ", r"\s+")
        for s in sorted(SUBJECTS, key=len, reverse=True)
    )
    + r")\b"
)
#: The words that ask for a count.
_COUNT = re.compile(
    r"\b(?:how\s+many|number\s+of|count(?:\s+of)?|total|in\s+total|altogether)\b"
)
#: Words that ask about the collection without narrowing it; anything else left is CONTENT or a NARROWING the count does not apply
#: ("open queries", "uploaded today", "contractor documents", "in this contract", "standards 610", "so far"), and the question is not
#: answered here: a count that silently drops a narrowing word would be the wrong number (review of bdc422da).
#: Content too ("how many standards cover hydrotesting") is for the documents, not for a count.
_NEUTRAL = frozenset(
    re.findall(
        r"\w+",
        """a an the all any every each of in on to for is are was were be been has have had do does did you your we our i my me us it
    its there here how many much what which whats number count total altogether overall tell give see can could would will please
    available held hold holds library system app database repository machine exist exists existing got distinct different unique separate
    individual readable accessible and plus also both with by sum""",
    )
)
#: The paper kinds and how they are said.
KIND_WORDS = {"procedure": "procedures", "datasheet": "datasheets", "drawing": "drawings", "calculation": "calculations",
              "study": "studies"}  # fmt: skip


@dataclass(frozen=True)
class Asked:
    subjects: tuple[str, ...]


def asked(question: str) -> Asked | None:
    """The things a PURE count question counts, or None (not a count question, or content beyond the count: the documents answer it)."""
    text = re.sub(r"[^\w\s'-]", " ", (question or "").lower())
    text = " ".join(text.split())
    if not _COUNT.search(text):
        return None
    from . import corpus

    if corpus.narrowed(question):  # the ONE list of narrowing words both library counts read (corpus.NARROWING), never two lists
        return None
    found = list(
        dict.fromkeys(
            SUBJECTS[" ".join(m.group(1).split())] for m in _SUBJECT.finditer(text)
        )
    )
    if not found:
        return None
    rest = _COUNT.sub(" ", _SUBJECT.sub(" ", text)).split()
    if "signed" in rest and "reviews" in found:  # "how many reviews are signed"
        found[found.index("reviews")] = "reviews:signed"
        rest = [w for w in rest if w != "signed"]
    if any(
        w.strip("'-") not in _NEUTRAL for w in rest
    ):  # a digit too: "how many standards 610" is not a plain count
        return None
    if "reviews:signed" in found and "reviews" in found:
        found.remove("reviews")
    return Asked(tuple(found))


# ------------------------------------------------------------------ the counts


def _in(ids) -> tuple[str, list[str]]:
    ids = sorted(str(d) for d in ids)
    return ",".join("?" for _ in ids) or "NULL", ids


def documents_total(conn, allowed: frozenset[str]) -> int:
    """The Documents page's own count (`api.documents.list_documents` with no filter): every document of the scope."""
    marks, ids = _in(allowed)
    return (
        int(
            conn.execute(
                f"SELECT COUNT(*) FROM documents WHERE id IN ({marks})", ids
            ).fetchone()[0]
        )
        if ids
        else 0
    )


def _not_ready(conn, allowed: frozenset[str]) -> int:
    marks, ids = _in(allowed)
    if not ids:
        return 0
    return int(conn.execute(f"SELECT COUNT(*) FROM documents WHERE id IN ({marks}) AND status NOT IN ('ready', 'partially_searchable')",
                            ids).fetchone()[0])  # fmt: skip


def _role(conn, allowed: frozenset[str], role: str) -> frozenset[str]:
    marks, ids = _in(allowed)
    if not ids:
        return frozenset()
    rows = conn.execute(f"SELECT document_id FROM document_classification WHERE document_role = ? AND document_id IN ({marks})",
                        [role, *ids])  # fmt: skip
    return frozenset(r[0] for r in rows)


def _kind(conn, allowed: frozenset[str], kind: str | None) -> frozenset[str]:
    """The readable documents whose recorded kind is `kind`; with None, those with no recorded kind."""
    marks, ids = _in(allowed)
    if not ids:
        return frozenset()
    if kind is None:
        sql = (f"SELECT d.id FROM documents d LEFT JOIN document_kinds k ON k.document_id = d.id "
               f"WHERE d.id IN ({marks}) AND (k.kind IS NULL OR k.kind = '')")  # fmt: skip
        return frozenset(r[0] for r in conn.execute(sql, ids))
    rows = conn.execute(
        f"SELECT document_id FROM document_kinds WHERE kind = ? AND document_id IN ({marks})",
        [kind, *ids],
    )
    return frozenset(r[0] for r in rows)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _documents(conn, allowed, attachments: int) -> str:
    total = documents_total(conn, allowed)
    line = f"{_plural(total, 'document', 'documents')} {YOU}"
    waiting = _not_ready(conn, allowed)
    if waiting:
        line += f"; {waiting} of them {'is' if waiting == 1 else 'are'} still being read or could not be read"
    line += "."
    if attachments:
        line += (f" {_plural(attachments, 'technical-query attachment', 'technical-query attachments')} you may see "
                 f"{'is' if attachments == 1 else 'are'} kept apart and not counted (not filed into the library).")  # fmt: skip
    return line


def _standards(conn, allowed, only: str | None = None) -> str:
    from . import technical_query_contracts as C

    held = C.standard_ids(allowed)
    company = _role(conn, held, "COMPANY_STANDARD")
    public = len(held) - len(company)
    if only == "company":
        return f"{_plural(len(company), 'company standard', 'company standards')} {YOU} (by the role recorded for each)."
    if only == "public":
        return f"{_plural(public, 'public standard', 'public standards')} {YOU} (held with no role recorded)."
    return (f"{_plural(len(held), 'standard', 'standards')} {YOU}: {_plural(len(company), 'company standard', 'company standards')} "
            f"and {_plural(public, 'public standard', 'public standards')} held with no role recorded.")  # fmt: skip


def _contracts(conn, allowed) -> str:
    found = _role(conn, allowed, "CONTRACT_DOCUMENT") | _kind(conn, allowed, "contract")
    return f"{_plural(len(found), 'contract document', 'contract documents')} {YOU} (role contract document, or recorded as a contract)."


def _by_role(conn, allowed, role: str, one: str, many: str) -> str:
    return f"{_plural(len(_role(conn, allowed, role)), one, many)} {YOU} (by the role recorded for each)."


def _by_kind(conn, allowed, kind: str) -> str:
    n = len(_kind(conn, allowed, kind))
    line = f"{n} document{'' if n == 1 else 's'} {YOU} {'is' if n == 1 else 'are'} recorded as {KIND_WORDS.get(kind, kind + 's')}."
    unrecorded = len(_kind(conn, allowed, None))
    if unrecorded:
        line += (f" The kind is counted as the app recorded it: {unrecorded} document{'' if unrecorded == 1 else 's'} {YOU} "
                 f"{'has' if unrecorded == 1 else 'have'} no recorded kind yet and {'is' if unrecorded == 1 else 'are'} not in this count.")  # fmt: skip
    return line


def _queries(conn, user_id: str | None, is_admin: bool, only: str | None) -> str:
    from . import technical_queries

    if not technical_queries.enabled():
        return "Technical queries are switched off in this app, so none are recorded to count."
    where, args = technical_queries._visible_where(user_id, is_admin, False)
    try:
        rows = conn.execute(
            f"SELECT ref_type FROM technical_queries{where}", args
        ).fetchall()
    except (
        sqlite3.OperationalError
    ):  # the feature never ran here: no table, nothing recorded
        rows = []
    kinds = [str(r[0] or "").upper() for r in rows]
    tq, cfc = kinds.count("TQ"), kinds.count("CFC")
    other = len(kinds) - tq - cfc
    boundary = "you may see (your own or assigned to you; an administrator sees all)"
    if only == "TQ":
        return f"{_plural(tq, 'TQ', 'TQs')} {boundary}, of {_plural(len(kinds), 'technical query', 'technical queries')}."
    if only == "CFC":
        return f"{_plural(cfc, 'CFC', 'CFCs')} {boundary}, of {_plural(len(kinds), 'technical query', 'technical queries')}."
    line = f"{_plural(len(kinds), 'technical query', 'technical queries')} {boundary}: {tq} TQ{'' if tq == 1 else 's'}, {cfc} CFC{'' if cfc == 1 else 's'}"
    return line + (f" and {other} not marked TQ or CFC." if other else ".")


def _reviews(conn, allowed, signed_only: bool) -> str:
    from . import aim_review_runs

    rows = aim_review_runs._rows(conn, allowed)
    meta = aim_review_runs._meta(conn, rows).values()
    done = [m for m in meta if m["status"] == "done"]
    signed = sum(1 for m in done if m["general_signoff"] == "signed")
    of = "of the papers you may open"
    if signed_only:
        return f"{_plural(signed, 'signed review', 'signed reviews')} {of}, of {_plural(len(done), 'finished review', 'finished reviews')}."
    return (f"{_plural(len(rows), 'review', 'reviews')} {of}: {len(done)} finished, {signed} of them signed; "
            f"{len(rows) - len(done)} not finished (running, stopped or failed).")  # fmt: skip


def answer(question: str, *, allowed_document_ids: frozenset[str], query_attachment_ids: frozenset[str] = frozenset(),
           user_id: str | None = None, is_admin: bool = False) -> dict | None:  # fmt: skip
    """The chat answer to a pure count question, by code from the records (None: not a count question). Nothing is sent anywhere."""
    got = asked(question)
    if got is None:
        return None
    allowed = frozenset(str(d) for d in allowed_document_ids)
    conn = connect()
    lines = []
    for subject in got.subjects:
        if subject == "documents":
            lines.append(_documents(conn, allowed, len(query_attachment_ids)))
        elif subject.startswith("standards"):
            lines.append(_standards(conn, allowed, subject.partition(":")[2] or None))
        elif subject == "contracts":
            lines.append(_contracts(conn, allowed))
        elif subject == "specifications":
            lines.append(
                _by_role(
                    conn, allowed, "SPECIFICATION", "specification", "specifications"
                )
            )
        elif subject == "submittals":
            lines.append(
                _by_role(
                    conn,
                    allowed,
                    "CONTRACTOR_SUBMITTAL",
                    "contractor submittal",
                    "contractor submittals",
                )
            )
        elif subject.startswith("kind:"):
            lines.append(_by_kind(conn, allowed, subject[5:]))
        elif subject.startswith("queries"):
            lines.append(
                _queries(conn, user_id, is_admin, subject.partition(":")[2] or None)
            )
        elif subject.startswith("reviews"):
            lines.append(_reviews(conn, allowed, subject == "reviews:signed"))
    text = "\n".join(lines)
    return {
        "question": question, "retrieval_mode": "metadata", "reranked": False, "timings": {}, "candidates_considered": 0,
        "answer_type": "metadata", "answer": text, "reason": REASON, "input_kind": "corpus_question", "examples": [],
        "passages": [], "seconds": 0.0,
    }  # fmt: skip
