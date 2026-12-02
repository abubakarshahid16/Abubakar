"""WHAT EACH SOURCE IS: its AUTHORITY (owner, 2 Dec 2026, mandatory corrective action 2, "engineering and contractual authority":
Chat, CRS and TQ/CFC must tell apart governing contract requirements, applicable engineering standards, approved COMPANY positions,
contractor proposals and requests, unapproved correspondence and AI interpretations; never present a contractor's proposal as an
approved requirement or a COMPANY position; apply the contract's own order of precedence where it has one; disclose a conflict the
contract does not resolve).

ONE home for every feature (chat, the technical-query and CFC drafts, the general review's comment sheet). A passage's class is decided
from RECORDED facts only, never from its words:
  * the passage itself: a reading made by an AI (a picture reading, `part_search` origin "ai_interpretation") -> ai_interpretation;
  * the document's recorded role (`document_classification.document_role`, a person's or the classifier's record): a contract document
    -> contract_requirement; a company standard -> engineering_standard; a contractor submittal -> contractor_proposal;
  * no role (or a supporting document): the correspondence record (`correspondence_items`): a reply signed AND dated on its form, with a
    number -> company_position_approved (the same rule as `technical_query_contracts.approved_reply_ids`); a query form holding only the
    contractor's request -> contractor_proposal; any other letter or form (an unsigned reply, a letter, a form that could not be read)
    -> correspondence_unapproved;
  * no role: a technical query's INBOUND attachment (the contractor's own mail) -> contractor_proposal;
  * no role: a public standard by its identifier (`aim_review.library.is_public`) -> engineering_standard;
  * anything else (a specification, whose approval is not recorded; a document with no record) -> unknown, never guessed.

What it is used for:
  * `prompt_label` / `PROMPT_RULE`: each numbered source given to a model says what it is;
  * `check_answer`: a sentence that states a requirement or a COMPANY position while citing ONLY contractor proposals, unapproved
    correspondence or AI readings is marked for the engineer (never stopped, never rewritten); a sentence that says two cited contract
    parts conflict is completed by the contract's own order of precedence (`contract_checks.precedence_list`), or the mark says plainly
    that the contract does not resolve it;
  * `label_points`: a comment-sheet point's source says its class, and a point resting only on the contractor's own words is never
    worded as a requirement.

`check_answer(answer, passages, allowed)` is the function another lane (the agentic answer) can call as it is. Read-only: nothing is
written, sent or logged here, and a class is never a grant (CLAUDE.md rule 5): only documents the caller already has are looked at.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Iterable

log = logging.getLogger(__name__)

CONTRACT = "contract_requirement"
STANDARD = "engineering_standard"
COMPANY_APPROVED = "company_position_approved"
CONTRACTOR = "contractor_proposal"
CORRESPONDENCE = "correspondence_unapproved"
AI = "ai_interpretation"
UNKNOWN = "unknown"
CLASSES = (
    CONTRACT,
    STANDARD,
    COMPANY_APPROVED,
    CONTRACTOR,
    CORRESPONDENCE,
    AI,
    UNKNOWN,
)

#: The plain words a person reads beside each source.
WORDS = {
    CONTRACT: "contract requirement",
    STANDARD: "engineering standard",
    COMPANY_APPROVED: "approved COMPANY position (signed and dated reply)",
    CONTRACTOR: "contractor's proposal or request, not approved",
    CORRESPONDENCE: "correspondence, not approved by COMPANY",
    AI: "AI reading, to be checked",
    UNKNOWN: "what this source is, is not recorded",
}
#: The classes that may never carry a requirement or a COMPANY position on their own.
WEAK = frozenset({CONTRACTOR, CORRESPONDENCE, AI})
#: What a sentence resting only on such sources is (the mark's own words).
RESTS_ON = {
    CONTRACTOR: "This rests only on the contractor's own proposal; it is not a COMPANY requirement until approved.",
    CORRESPONDENCE: "This rests only on unapproved correspondence; it is not a COMPANY requirement until approved.",
    AI: "This rests only on an AI reading; it is not a COMPANY requirement until an engineer checks it and COMPANY approves it.",
}
RESTS_ON_MIXED = (
    "This rests only on the contractor's proposal, unapproved correspondence or an AI reading; it is not a COMPANY requirement "
    "until approved."
)
#: Every authority mark starts with one of these (read back by `technical_query_auto.stored_reply_marks`).
MARK_START = "Not a COMPANY requirement yet"
CONFLICT_START = "Contract conflict"
MARK_STARTS = (MARK_START, CONFLICT_START)

#: Told to the model once, above the numbered sources, when any source's class is known.
PROMPT_RULE = (
    "Each source below says what it is. Only a contract requirement, an engineering standard or an approved COMPANY position may "
    "carry a requirement or COMPANY's position. A contractor's proposal or request, correspondence not approved by COMPANY and an "
    'AI reading never do: when you use one, say whose words they are ("the contractor proposes ...") and never state it as '
    "required or as COMPANY's position. Where two contract parts disagree, say so; do not decide which governs unless a source "
    "states the contract's order of precedence."
)

_CONTRACT_ROLE, _STANDARD_ROLE, _SUBMITTAL_ROLE = (
    "CONTRACT_DOCUMENT",
    "COMPANY_STANDARD",
    "CONTRACTOR_SUBMITTAL",
)
#: Roles that say nothing of authority: the correspondence record and the rest decide.
_OPEN_ROLES = frozenset({"", "SUPPORTING_DOCUMENT"})
_QUERY_FORMS = frozenset({"TQ", "CFC"})


def classify(facts: dict | None) -> str:
    """The class from recorded facts (see the module text): `ai_reading`, `role`, `correspondence_kind`, `correspondence_state`,
    `correspondence_reference`, `query_attachment`, `public_standard`. Pure; a missing fact is never guessed."""
    f = facts or {}
    if f.get("ai_reading"):
        return AI
    role = str(f.get("role") or "")
    if role == _CONTRACT_ROLE:
        return CONTRACT
    if role == _STANDARD_ROLE:
        return STANDARD
    if role == _SUBMITTAL_ROLE:
        return CONTRACTOR
    if role not in _OPEN_ROLES:
        return UNKNOWN  # a specification (approval not recorded), a CRS template, a role this module does not know
    kind, state = f.get("correspondence_kind"), f.get("correspondence_state")
    if kind or state:
        if state == "approved" and f.get("correspondence_reference"):
            return COMPANY_APPROVED
        if kind in _QUERY_FORMS and state == "unanswered":
            return CONTRACTOR  # the form holds only the contractor's request
        return CORRESPONDENCE
    if f.get("query_attachment"):
        return CONTRACTOR
    if f.get("public_standard"):
        return STANDARD
    return UNKNOWN


def words(cls: str | None) -> str:
    return WORDS.get(cls or UNKNOWN, WORDS[UNKNOWN])


def _rows(conn, sql: str, ids: list[str]) -> list:
    marks = ",".join("?" for _ in ids)
    try:
        return conn.execute(sql.format(marks=marks), ids).fetchall()
    except (
        sqlite3.OperationalError
    ):  # a table not made yet in this database: that fact is not recorded
        return []


def facts_of(conn, document_ids: Iterable[str]) -> dict[str, dict]:
    """{document id: recorded facts} for the given documents (read-only; a document with no record gets {})."""
    from .aim_review import library as L

    ids = sorted({str(d) for d in document_ids if d})
    out: dict[str, dict] = {d: {} for d in ids}
    if not ids:
        return out
    for r in _rows(conn, "SELECT d.id, d.filename, c.document_role, c.document_number FROM documents d "
                         "LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id IN ({marks})", ids):  # fmt: skip
        role = str(r[2] or "")
        out[r[0]].update(
            role=role,
            public_standard=not role
            and L.is_public({"filename": r[1], "document_number": r[3]}),
        )
    for r in _rows(
        conn,
        "SELECT document_id, kind, state, reference FROM correspondence_items WHERE document_id IN ({marks})",
        ids,
    ):
        out[r[0]].update(
            correspondence_kind=r[1],
            correspondence_state=r[2],
            correspondence_reference=r[3],
        )
    for r in _rows(conn, "SELECT DISTINCT a.document_id FROM query_attachments a JOIN query_messages m ON m.id = a.message_id "
                         "WHERE m.is_inbound = 1 AND a.document_id IN ({marks})", ids):  # fmt: skip
        out[r[0]]["query_attachment"] = True
    return out


def classes_of(conn, document_ids: Iterable[str]) -> dict[str, str]:
    return {d: classify(f) for d, f in facts_of(conn, document_ids).items()}


def _ai_reading(passage: dict) -> bool:
    from .part_search import AI_INTERPRETATION

    return passage.get("origin") == AI_INTERPRETATION or bool(passage.get("ai_reading"))


def of_passages(passages: list[dict], conn=None) -> list[str]:
    """The class of each passage, in order. A passage that already carries `authority` keeps it; a database that cannot be read
    gives unknown (never a guess)."""
    passages = list(passages or [])
    need = {
        str(p.get("document_id"))
        for p in passages
        if p.get("document_id") and p.get("authority") not in CLASSES
    }
    by_doc: dict[str, str] = {}
    if need:
        try:
            if conn is None:
                from .db import connect

                conn = connect()
            by_doc = classes_of(conn, need)
        except Exception as exc:  # noqa: BLE001 - the class is then not known, and said so; nothing else changes
            log.info("evidence authority: classes not read (%s)", type(exc).__name__)
    out = []
    for p in passages:
        if p.get("authority") in CLASSES:
            out.append(p["authority"])
        elif _ai_reading(p):
            out.append(AI)
        else:
            out.append(by_doc.get(str(p.get("document_id") or ""), UNKNOWN))
    return out


def label(passages: list[dict], conn=None) -> list[dict]:
    """The passages with `authority` and `authority_words` set (new dicts; the input is not changed)."""
    return [
        {**p, "authority": c, "authority_words": words(c)}
        for p, c in zip(passages, of_passages(passages, conn), strict=True)
    ]


def prompt_label(cls: str | None) -> str:
    """The words after a source's place in a prompt ("; contract requirement"); "" for unknown (the prompt then reads as before)."""
    return "" if not cls or cls == UNKNOWN else f"; {words(cls)}"


# ------------------------------------------------------------------------------------------------ the answer's sentences

_TAG = re.compile(r"\[S(\d+)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|(?<=[.!?]\*\*)\s+")
_QUOTED = re.compile(r'["“][^"“”\n]*["”]')
#: A sentence that states a requirement or COMPANY's position.
_REQUIRES = re.compile(
    r"\b(?:shall|must|is\s+required|are\s+required|required\s+to|requires?|mandatory|(?:is|are)\s+(?:not\s+)?(?:permitted|acceptable)"
    r"|not\s+acceptable|COMPANY\s+(?:hereby\s+)?(?:confirms|accepts|agrees|approves|requires|rejects|finds|considers|has\s+no\s+objection"
    r"|does\s+not\s+(?:accept|agree|approve|object)|cannot\s+accept|is\s+not\s+in\s+agreement)|COMPANY['’]s\s+position)\b",
    re.IGNORECASE,
)
#: A sentence that already says whose words they are ("the contractor proposes ...", "according to the AI reading"): not a claim.
_ATTRIBUTED = re.compile(
    r"\b(?:the\s+)?(?:contractor|vendor|supplier|bidder)(?:['’]s)?\s+(?:proposes|proposed|proposal|requests?|requested|asks|asked|"
    r"states|stated|suggests|suggested|offers|offered|letter|own)\b|\baccording\s+to\s+the\s+(?:contractor|vendor|AI)\b"
    r"|\bnot\s+(?:yet\s+)?approved\b|\bunapproved\b|\bAI\s+reading\b",
    re.IGNORECASE,
)
#: Two parts that do not agree, and a sentence that already says which prevails (the general review's own words).
_CONFLICT = re.compile(
    r"\b(?:conflicts?|conflicting|inconsisten\w*|contradict\w*|discrepan\w*|differs?|different|mismatch\w*|whereas)\b",
    re.I,
)
_DECIDED = re.compile(
    r"\b(?:prevails?|governs?|takes? precedence|order of precedence|ranks? (?:above|below|higher|lower|first|ahead))\b",
    re.I,
)


def sentences(answer: str) -> list[str]:
    out: list[str] = []
    for line in (answer or "").replace("\r", "").split("\n"):
        out += [s for s in _SENTENCE.split(line) if s.strip()]
    return out


def _tags(sentence: str, count: int) -> list[int]:
    return list(
        dict.fromkeys(int(n) for n in _TAG.findall(sentence) if 1 <= int(n) <= count)
    )


def weak_marks(answer: str, classes: list[str]) -> list[str]:
    """One mark per sentence that states a requirement or a COMPANY position and cites ONLY weak sources (`WEAK`). A sentence citing
    any contract requirement, engineering standard or approved COMPANY position, or none whose class is known, is not marked."""
    out = []
    for sentence in sentences(answer):
        tags = _tags(sentence, len(classes))
        if not tags:
            continue
        bare = _QUOTED.sub(" ", sentence)
        if not _REQUIRES.search(bare) or _ATTRIBUTED.search(bare):
            continue
        kinds = {classes[n - 1] for n in tags}
        if not kinds <= WEAK:
            continue
        why = RESTS_ON[next(iter(kinds))] if len(kinds) == 1 else RESTS_ON_MIXED
        out.append(f"{MARK_START} ({' and '.join(f'[S{n}]' for n in tags)}): {why}")
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------------------------------------ the contract's order of precedence

#: Pages read for an order of precedence: the page holding the word, and the next one (a list may run over a page end).
_LIST_PAGES = 2


def precedence_of(conn, document_ids: Iterable[str]) -> tuple[list, str | None]:
    """(the contract's order of precedence as `contract_checks.precedence_list` gives it, the document holding it) from the CONTRACT
    documents among `document_ids` (ids the caller may read: a filter only narrows); ([], None) when none states one."""
    from . import contract_checks as CC

    ids = sorted({str(d) for d in document_ids if d})
    if not ids:
        return [], None
    contracts = [r[0] for r in _rows(conn, "SELECT document_id FROM document_classification WHERE document_role = 'CONTRACT_DOCUMENT' "
                                           "AND document_id IN ({marks}) ORDER BY document_id", ids)]  # fmt: skip
    for doc in contracts:
        try:
            hits = [int(r[0]) for r in conn.execute(
                "SELECT page_no FROM pages WHERE document_id = ? AND lower(text) LIKE '%precedence%' ORDER BY page_no", (doc,))]  # fmt: skip
        except sqlite3.OperationalError:
            return [], None
        for page in hits:
            rows = conn.execute(
                "SELECT page_no, text FROM pages WHERE document_id = ? AND page_no >= ? AND page_no < ? ORDER BY page_no",
                (doc, page, page + _LIST_PAGES),
            ).fetchall()
            ranks = CC.precedence_list([(int(r[0]), str(r[1] or "")) for r in rows])
            if len(ranks) >= 2:
                return ranks, doc
    return [], None


def _part_of(conn, document_id: str):
    """The contract part a document IS ("Schedule B"), by its own first heading lines or its title; None when not known."""
    from .aim_review import contract_package

    try:
        found = contract_package._parts_of(conn, document_id)
    except sqlite3.OperationalError:
        return None
    return found[0] if len(found) == 1 else None


def conflict_marks(
    conn, answer: str, passages: list[dict], classes: list[str], allowed=None
) -> list[str]:
    """For each sentence that says two cited CONTRACT documents disagree and does not already say which prevails: which part governs
    by the contract's own order of precedence, or a plain statement that the contract does not resolve it. The order of precedence
    is looked for in the contract documents of `allowed` (the caller's readable ids), else in the cited ones only."""
    from . import contract_checks as CC

    out: list[str] = []
    found: tuple | None = None
    for sentence in sentences(answer):
        tags = [n for n in _tags(sentence, len(classes)) if classes[n - 1] == CONTRACT]
        docs = list(
            dict.fromkeys(str(passages[n - 1].get("document_id") or "") for n in tags)
        )
        bare = _QUOTED.sub(" ", sentence)
        if len(docs) < 2 or not _CONFLICT.search(bare) or _DECIDED.search(bare):
            continue
        cited = " and ".join(f"[S{n}]" for n in tags)
        if found is None:
            found = precedence_of(conn, set(allowed or ()) | set(docs))
        ranks, _holder = found
        parts = [_part_of(conn, d) for d in docs]
        rank_of = {k: (r, p) for r, k, p in ranks}
        known = [k for k in dict.fromkeys(parts) if k is not None]
        if (
            ranks
            and len(docs) == 2
            and len(known) == 2
            and all(k in rank_of for k in known)
        ):
            hi, lo = sorted(known, key=lambda k: rank_of[k][0])
            top, low = CC._name((hi, None)), CC._name((lo, None))
            out.append(f"{CONFLICT_START} ({cited}): the contract's order of precedence (page {rank_of[hi][1]}) ranks {top} above "
                       f"{low}, so {top} governs where they differ.")  # fmt: skip
        elif ranks:
            out.append(f"{CONFLICT_START} ({cited}): the contract's order of precedence does not rank these parts, so this conflict is "
                       "not resolved by the contract. An engineer decides.")  # fmt: skip
        else:
            out.append(f"{CONFLICT_START} ({cited}): no order of precedence was found in the contract documents you may read, so this "
                       "conflict is not resolved by the contract. An engineer decides.")  # fmt: skip
    return list(dict.fromkeys(out))


def check_answer(
    answer: str, passages: list[dict], allowed=None, conn=None
) -> list[str]:
    """Every authority mark of one answer or draft reply: `weak_marks` and `conflict_marks`. `passages` are the numbered sources
    ([S1] is the first). Marks only: the answer is never changed or stopped here. A failure to read is logged by its class and
    gives no mark (never a false one)."""
    if not answer or not passages:
        return []
    try:
        if conn is None:
            from .db import connect

            conn = connect()
        classes = of_passages(passages, conn)
        return weak_marks(answer, classes) + conflict_marks(
            conn, answer, list(passages), classes, allowed
        )
    except Exception as exc:  # noqa: BLE001 - a mark is help for the engineer; its failure never stops an answer
        log.info("evidence authority: answer not checked (%s)", type(exc).__name__)
        return []


# ------------------------------------------------------------------------------------------------ the comment sheet


def point_class(
    point: dict, book_classes: dict[str, str], paper_class: str | None = None
) -> str:
    """A comment-sheet point's class: its rule book's (by the book's recorded facts), a point code read off the paper itself (the
    contract checked by code) by the paper's own class, a point from engineering knowledge (no held book) an AI reading, and
    anything else unknown."""
    from .aim_review.checklist import KNOWLEDGE, KNOWLEDGE_NOT_HELD
    from .aim_review.contract_code import TOPIC as PAPER_ITSELF

    book = str(point.get("book_document_id") or "")
    if book:
        return book_classes.get(book, UNKNOWN)
    source = str(point.get("source") or "")
    if source == "held contract paper (same package)":
        return CONTRACT
    if str(point.get("topic") or "") == PAPER_ITSELF:
        return paper_class or UNKNOWN
    if (
        source in (KNOWLEDGE, KNOWLEDGE_NOT_HELD)
        or "book not held" in source
        or "not from a held standard" in source
    ):
        return AI
    return UNKNOWN


def label_points(conn, points: list[dict], paper_id: str | None = None) -> None:
    """Each point gets `authority` and `authority_words`, in place; a point whose class is the contractor's proposal or unapproved
    correspondence and whose comment states a requirement gets the plain qualifier after its comment (never worded as a
    requirement). A point whose book is hidden from the viewer has no book id here and is not classed by it."""
    books = {
        str(p.get("book_document_id")) for p in points if p.get("book_document_id")
    }
    try:
        book_classes = classes_of(conn, books | ({paper_id} if paper_id else set()))
    except Exception as exc:  # noqa: BLE001 - the class is then not known; the sheet is built as before
        log.info("evidence authority: sheet classes not read (%s)", type(exc).__name__)
        book_classes = {}
    paper_class = book_classes.get(str(paper_id or ""))
    for p in points:
        cls = point_class(p, book_classes, paper_class)
        p["authority"], p["authority_words"] = cls, words(cls)
        comment = str(p.get("comment") or "")
        if (
            cls in (CONTRACTOR, CORRESPONDENCE)
            and _REQUIRES.search(_QUOTED.sub(" ", comment))
            and RESTS_ON[cls] not in comment
        ):
            p["comment"] = f"{comment.rstrip()} {RESTS_ON[cls]}".strip()


def group_words(members: list[dict]) -> tuple[str, str]:
    """(class, words) of a comment made of several points: one class when they agree, else unknown with each class's words."""
    kinds = list(dict.fromkeys(m.get("authority") or UNKNOWN for m in members))
    if len(kinds) == 1:
        return kinds[0], words(kinds[0])
    return UNKNOWN, "; ".join(words(k) for k in kinds)


def label_groups(points: list[dict], groups: list[dict]) -> None:
    """Each comment or confirmation gets the class of the points it is made of (`group_words`), in place."""
    by_n = {p["n"]: p for p in points}
    for g in groups:
        members = [by_n[n] for n in g.get("lines") or [g.get("n")] if n in by_n]
        if members:
            g["authority"], g["authority_words"] = group_words(members)


def source_cell(source: str | None, authority_words: str | None) -> str:
    """The sheet's Source cell: the recorded source and, after it, what it is."""
    return " · ".join(
        x for x in (str(source or "").strip(), str(authority_words or "").strip()) if x
    )
