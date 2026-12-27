"""WHAT EACH SOURCE IS: its AUTHORITY (owner, 2 Dec 2026, mandatory corrective action 2, "engineering and contractual authority":
Chat, CRS and TQ/CFC must tell apart governing contract requirements, applicable engineering standards, approved COMPANY positions,
contractor proposals and requests, unapproved correspondence and AI interpretations; never present a contractor's proposal as an
approved requirement or a COMPANY position; apply the contract's own order of precedence where it has one; disclose a conflict the
contract does not resolve).

ONE home for every feature (chat, the technical-query and CFC drafts, the general review's comment sheet). A passage's class is decided
from RECORDED facts only, never from its words:
  * the passage itself: a reading made by an AI (a picture reading, `part_search` origin "ai_interpretation") -> ai_interpretation;
  * the document's recorded role (`document_classification.document_role`, a person's or the classifier's record): a contract document
    -> contract_requirement; a company standard -> engineering_standard; a contractor submittal -> contractor_proposal; any other
    recorded role but a supporting document (a specification, whose approval is not recorded) -> unknown;
  * no role (or a supporting document): a correspondence record of a known kind (`correspondence.KINDS`: TQ, CFC, IQ, letter): a reply
    signed AND dated on its form, with a number -> company_position_approved (the rule of `technical_query_contracts.approved_reply_ids`);
    a query form holding only the contractor's request -> contractor_proposal; any other (an unsigned reply, a letter, a form that could
    not be read) -> correspondence_unapproved. A record with no known kind is no correspondence record and decides nothing;
  * no role: a technical query's INBOUND attachment (the contractor's own mail) -> contractor_proposal;
  * no role: a public standard by its identifier (`aim_review.library.is_public`) -> engineering_standard;
  * a company or public standard that is a best practice (`is_guidance`) -> best_practice, guidance only;
  * anything else -> unknown, never guessed.

What it is used for:
  * `prompt_label` / `PROMPT_RULE`: each numbered source given to a model says what it is;
  * `check_answer`: a sentence that states a requirement or a COMPANY position while citing ONLY the contractor's documents,
    correspondence that is not a signed reply, or AI readings is marked for the engineer (never stopped, never rewritten); a sentence
    that says two cited contract parts conflict is completed by the order of precedence of THEIR OWN contract package
    (`contract_package`: same merged file or same recorded project; `contract_checks.precedence_list`), naming the document that holds
    it, or the mark says plainly that the contract does not resolve it (no list, lists that disagree, parts code cannot tell);
  * `label_points`: a comment-sheet point's Source says its class; a point resting only on the contractor's own words gets a TEAM-ONLY
    note (`authority_note`, in the Source cell). The comment itself is never changed: the contractor copy and a signed review show
    exactly what they were made and signed with.

`check_answer(answer, passages, allowed)` is the function another lane (the agentic answer) can call as it is. Read-only: nothing is
written, sent or logged here, and a class is never a grant (CLAUDE.md rule 5): only documents the caller may read are looked at.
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
GUIDANCE = "best_practice"
UNKNOWN = "unknown"
CLASSES = (
    CONTRACT,
    STANDARD,
    COMPANY_APPROVED,
    CONTRACTOR,
    CORRESPONDENCE,
    AI,
    GUIDANCE,
    UNKNOWN,
)

#: The plain words a person reads beside each source. "unknown" is shown only on a technical query's evidence rows; a chat source
#: and a comment-sheet cell show nothing for it (`shown_words`).
WORDS = {
    CONTRACT: "contract requirement",
    STANDARD: "engineering standard",
    COMPANY_APPROVED: "approved COMPANY position (signed and dated reply)",
    CONTRACTOR: "contractor's document, not a COMPANY requirement",
    CORRESPONDENCE: "a letter or message, not a signed reply",
    AI: "AI reading, to be checked",
    GUIDANCE: "best practice: guidance, not a requirement",
    UNKNOWN: "source type not recorded",
}
#: The classes that may never carry a requirement or a COMPANY position on their own.
WEAK = frozenset({CONTRACTOR, CORRESPONDENCE, AI, GUIDANCE})
#: What a sentence resting only on such sources is (the mark's own words).
RESTS_ON = {
    CONTRACTOR: "This rests only on the contractor's own document; it is not a COMPANY requirement until approved.",
    CORRESPONDENCE: "This rests only on a letter or message that is not a signed reply; it is not a COMPANY requirement until approved.",
    AI: "This rests only on an AI reading; it is not a COMPANY requirement until an engineer checks it and COMPANY approves it.",
    GUIDANCE: "This rests only on a best practice, which is guidance; it is a requirement only where the contract makes it one.",
}
RESTS_ON_MIXED = (
    "This rests only on the contractor's documents, a letter or message that is not a signed reply, an AI reading or a best practice; it is not a COMPANY "
    "requirement until approved."
)
#: Every authority mark starts with one of these (read back by `technical_query_auto.stored_reply_marks`).
MARK_START = "Not a COMPANY requirement yet"
CONFLICT_START = "Contract conflict"
#: A reply that cites an AI's reading of a picture says so, even for a plain fact (6 Dec 2026: label, never block).
READING_START = "This reply cites an AI's reading of a picture"
READING_MARK = (
    READING_START
    + " (AI reading of the picture, to be checked): its quotes were checked against that reading, not against the document's own text."
)
MARK_STARTS = (MARK_START, CONFLICT_START, READING_START)

#: Told to the model once, above the numbered sources, when any source's class is known.
PROMPT_RULE = (
    "Each numbered source, here or in a later result, says what it is after its place. Only a contract requirement, an engineering standard or an approved COMPANY position may "
    "carry a requirement or COMPANY's position. A contractor's document, correspondence that is not a signed reply and an AI reading "
    'never do: when you use one, say whose words they are ("the contractor proposes ...") and never state it as required or as '
    "COMPANY's position. Where two contract parts disagree, say so; do not decide which governs unless a source states the contract's "
    "order of precedence."
)

_CONTRACT_ROLE, _STANDARD_ROLE, _SUBMITTAL_ROLE = (
    "CONTRACT_DOCUMENT",
    "COMPANY_STANDARD",
    "CONTRACTOR_SUBMITTAL",
)
#: Roles that say nothing of authority: the correspondence record and the rest decide.
_OPEN_ROLES = frozenset({"", "SUPPORTING_DOCUMENT"})
#: The owner company's best practices, by the family its own documents are numbered in: guidance, never a mandatory standard.
_GUIDANCE_NUMBER = re.compile(r"\s*SABP(?![A-Za-z])", re.IGNORECASE)
_QUERY_FORMS = frozenset({"TQ", "CFC"})
#: The correspondence kinds a record must carry to count (`correspondence.KINDS`); kept here so this module reads no other.
_CORRESPONDENCE_KINDS = frozenset({"TQ", "CFC", "IQ", "LETTER"})


def is_guidance(entry: dict) -> bool:
    """Is this document a best practice (24 Dec 2026)? By its recorded number, or by how its file name starts. It may support
    what a reply says; it is no requirement by itself (only what the contract makes of it), so no review judges by it."""
    return any(
        _GUIDANCE_NUMBER.match(str(entry.get(k) or ""))
        for k in ("document_number", "filename")
    )


def guidance_ids(conn) -> frozenset[str]:
    """The best practices among the held standards, whoever uploaded or confirmed them."""
    rows = conn.execute(
        "SELECT d.id, d.filename, c.document_number FROM documents d JOIN document_classification c ON c.document_id = d.id"
        " WHERE c.document_role = ? AND (d.filename LIKE '%SABP%' OR c.document_number LIKE '%SABP%')",
        (_STANDARD_ROLE,),
    )
    return frozenset(
        r[0] for r in rows if is_guidance({"filename": r[1], "document_number": r[2]})
    )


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
        return GUIDANCE if f.get("guidance") else STANDARD
    if role == _SUBMITTAL_ROLE:
        return CONTRACTOR
    if role not in _OPEN_ROLES:
        return UNKNOWN  # a specification (approval not recorded), a CRS template, a role this module does not know
    kind, state = (
        str(f.get("correspondence_kind") or "").upper(),
        f.get("correspondence_state"),
    )
    if kind in _CORRESPONDENCE_KINDS:
        if state == "approved" and f.get("correspondence_reference"):
            return COMPANY_APPROVED
        if kind in _QUERY_FORMS and state == "unanswered":
            return CONTRACTOR  # the form holds only the contractor's request
        return CORRESPONDENCE
    if f.get("query_attachment"):
        return CONTRACTOR
    if f.get("public_standard"):
        return GUIDANCE if f.get("guidance") else STANDARD
    return UNKNOWN


def words(cls: str | None) -> str:
    """The class's words, unknown included (a technical query's evidence rows)."""
    return WORDS.get(cls or UNKNOWN, WORDS[UNKNOWN])


def shown_words(cls: str | None) -> str:
    """The words beside a chat source or in a comment-sheet cell: nothing for unknown."""
    return "" if not cls or cls == UNKNOWN else words(cls)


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
            guidance=is_guidance({"filename": r[1], "document_number": r[3]}),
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
    return f"; {shown_words(cls)}" if shown_words(cls) else ""


# ------------------------------------------------------------------------------------------------ the answer's sentences

#: A citation bracket: "[S1]", "[S1, S2]", "[S1 "quoted words."]" (the quote may hold full stops).
_BRACKET = re.compile(r"\[\s*S\d+[^\]]*\]")
_BRACKET_NUMBER = re.compile(r"(?:^|[,;&]|\band\b)\s*S?(\d+)", re.I)
_TAG = re.compile(r"\[S(\d+)\]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|(?<=[.!?]\*\*)\s+")
_QUOTED = re.compile(r'["“][^"“”\n]*["”]')
#: A sentence that states a requirement or COMPANY's position.
_REQUIRES = re.compile(
    r"\b(?:shall|must|is\s+required|are\s+required|required\s+to|requires?|mandatory|(?:is|are)\s+(?:not\s+)?(?:permitted|acceptable)"
    r"|not\s+acceptable|COMPANY\s+(?:hereby\s+)?(?:confirms|accepts|agrees|approves|requires|rejects|finds|considers|has\s+no\s+objection"
    r"|does\s+not\s+(?:accept|agree|approve|object)|cannot\s+accept|is\s+not\s+in\s+agreement)|COMPANY['’]s\s+position)\b",
    re.IGNORECASE,
)
#: Before the requirement word: the contractor (or the AI reading) is the sentence's subject, so it says whose words they are.
_ATTRIBUTED = re.compile(
    r"\b(?:the\s+)?(?:contractor|vendor|supplier|bidder)(?:['’]s)?\s+(?:proposes|proposed|proposal|requests?|requested|asks|asked|"
    r"states|stated|suggests|suggested|offers|offered|letter|own)\b|\baccording\s+to\s+the\s+(?:contractor|vendor|AI)\b"
    r"|\bthe\s+AI\s+reading\b",
    re.IGNORECASE,
)
#: The HEAD noun of the clause right before the requirement word is a document itself ("The TQ form requires a reply within 14
#: days"): it describes the source, it states no requirement. Only the head counts: "In response to the query, the valve shall be
#: WCB" names a document in an opening phrase and still states a requirement ("note" is not here: a note on a drawing states one).
_SOURCE_HEAD = re.compile(
    r"(?:form|letter|document|submittal|datasheet|sheet|drawing|attachment|e-?mail|query|TQ|CFC|IQ|proposal|reply|response)s?",
    re.IGNORECASE,
)
_HEAD_WORD = re.compile(r"([A-Za-z][\w-]*)[^\w]*$")
#: Where a clause's subject phrase ends: a preposition or a participle that starts what qualifies it ("The nozzle shown on the
#: drawing": the head is "nozzle", never "drawing").
_PHRASE_END = re.compile(
    r"\s(?:on|in|of|with|for|to|from|by|at|under|per|as|within|shown|given|listed|stated|described|named|referred)\s",
    re.IGNORECASE,
)
#: A sentence that says what a source does NOT state, or asks whether: no requirement is stated.
_DESCRIBES = re.compile(
    r"\b(?:do|does|did)\s+not\s+(?:state|say|specify|mention|give|confirm|define)\b|\bwhether\b|\bnot\s+(?:stated|specified|mentioned)\b"
    r"|\bsilent\s+on\b",
    re.IGNORECASE,
)
#: Two parts that do not agree: a conflict, a contradiction, an inconsistency or a discrepancy only ("different", "differs" and
#: "whereas" also describe parts that simply cover different things: review of #2090). A sentence that says which prevails is decided.
_CONFLICT = re.compile(
    r"\b(?:conflict\w*|contradict\w*|inconsisten\w*|discrepan\w*)\b", re.I
)
_DECIDED = re.compile(
    r"\b(?:prevails?|governs?|takes? precedence|order of precedence|ranks? (?:above|below|higher|lower|first|ahead))\b",
    re.I,
)


def _plain_tags(text: str) -> str:
    """Every citation bracket as plain tags: "[S1, S2]" -> "[S1][S2]"; a quote inside a bracket is dropped (its full stops never
    split a sentence and its words are never read as the reply's)."""

    def one(m: re.Match) -> str:
        inner = _QUOTED.sub(" ", m.group(0)[1:-1])
        return "".join(
            f"[S{n}]" for n in dict.fromkeys(_BRACKET_NUMBER.findall(inner.strip()))
        )

    return _BRACKET.sub(one, text or "")


def sentences(answer: str) -> list[str]:
    out: list[str] = []
    for line in _plain_tags(answer).replace("\r", "").split("\n"):
        out += [s for s in _SENTENCE.split(line) if s.strip()]
    return out


def _tags(sentence: str, count: int) -> list[int]:
    return list(
        dict.fromkeys(int(n) for n in _TAG.findall(sentence) if 1 <= int(n) <= count)
    )


#: A comma part that is an aside, not the subject: "The proposal, as submitted, requires ..." (its subject is "The proposal").
_ASIDE = re.compile(
    r"\s*(?:as|which|who|whom|whose|including|if|when|where|however|therefore|though|although)\b",
    re.IGNORECASE,
)


def _subject_clause(subject: str) -> str:
    """The clause right before the requirement word (an opening phrase is not the subject); an aside between commas, or nothing,
    right before the word is passed over to the clause it qualifies."""
    parts = subject.split(",")
    while len(parts) > 1 and (not parts[-1].strip() or _ASIDE.match(parts[-1])):
        parts.pop()
    return parts[-1]


def _states_requirement(sentence: str) -> bool:
    """The sentence itself states a requirement or COMPANY's position: a requirement word outside quotes, and neither a description of
    what a source does not state, nor a sentence whose subject (the clause right before that word) is the contractor, the AI
    reading, or has a document as its head noun."""
    bare = _QUOTED.sub(" ", _TAG.sub(" ", sentence))
    found = _REQUIRES.search(bare)
    if not found or _DESCRIBES.search(bare):
        return False
    subject = bare[: found.start()]
    if found.group(0).upper().startswith("COMPANY") or "COMPANY" in subject:
        return True  # COMPANY is the subject: "COMPANY requires WCB, as the contractor proposed" is a COMPANY position
    clause = _subject_clause(subject)
    head = _HEAD_WORD.search(
        _PHRASE_END.split(f" {clause} ", 1)[0]
    )  # the head noun of the subject phrase
    return not (
        _ATTRIBUTED.search(clause) or (head and _SOURCE_HEAD.fullmatch(head.group(1)))
    )


def weak_marks(answer: str, classes: list[str]) -> list[str]:
    """One mark per sentence that states a requirement or a COMPANY position and cites ONLY weak sources (`WEAK`). A sentence citing
    any contract requirement, engineering standard or approved COMPANY position, or none whose class is known, is not marked."""
    out = []
    for sentence in sentences(answer):
        tags = _tags(sentence, len(classes))
        if not tags or not _states_requirement(sentence):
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


def _list_of(conn, doc: str) -> list:
    """The order of precedence one document states (`contract_checks.precedence_list`), or []."""
    from . import contract_checks as CC

    try:
        hits = [int(r[0]) for r in conn.execute(
            "SELECT page_no FROM pages WHERE document_id = ? AND lower(text) LIKE '%precedence%' ORDER BY page_no", (doc,))]  # fmt: skip
        for page in hits:
            rows = conn.execute(
                "SELECT page_no, text FROM pages WHERE document_id = ? AND page_no >= ? AND page_no < ? ORDER BY page_no",
                (doc, page, page + _LIST_PAGES),
            ).fetchall()
            ranks = CC.precedence_list([(int(r[0]), str(r[1] or "")) for r in rows])
            if len(ranks) >= 2:
                return ranks
    except sqlite3.OperationalError:
        return []
    return []


def package_of(conn, cited: Iterable[str], allowed=None) -> list[str]:
    """The cited documents and their own contract package (`contract_package._package_ids`: the same merged file, the same recorded
    project), only those the caller may read (`allowed`; None: the cited documents only), contract documents only, in a stable order."""
    from .aim_review import contract_package

    cited = [str(d) for d in cited if d]
    ids = set(cited)
    if allowed is not None:
        for doc in cited:
            try:
                ids |= set(contract_package._package_ids(conn, doc))
            except sqlite3.OperationalError:
                continue
        ids &= {str(d) for d in allowed} | set(cited)
    return [r[0] for r in _rows(conn, "SELECT document_id FROM document_classification WHERE document_role = 'CONTRACT_DOCUMENT' "
                                      "AND document_id IN ({marks}) ORDER BY document_id", sorted(ids))] if ids else []  # fmt: skip


def precedence_of(conn, cited: Iterable[str], allowed=None) -> tuple[list, list[str]]:
    """(the package's order of precedence, the documents that state it). Every readable package document is read: two that state
    DIFFERENT orders give ([], [both]) (unresolved, never one picked); none gives ([], [])."""
    cited = [str(d) for d in cited if d]
    lists: dict[tuple, tuple[list, list[str]]] = {}
    docs = package_of(conn, cited, allowed)
    held = {doc: _list_of(conn, doc) for doc in docs}
    if not any(held.values()) and allowed is not None:
        # the package states none: the contract documents the caller may read whose project nobody recorded are looked in too (audit of 23 Dec
        # 2026: the Form of Agreement was held outside the package, and its order of precedence was "not found")
        from .aim_review.references import project_of

        loose = [
            str(d)
            for d in allowed
            if str(d) not in held and project_of(conn, str(d)) is None
        ]
        held |= {doc: _list_of(conn, doc) for doc in package_of(conn, loose)}
    for doc, ranks in held.items():
        if ranks:
            lists.setdefault(tuple(k for _r, k, _p in ranks), (ranks, []))[1].append(
                doc
            )
    if len(lists) == 1:
        return next(iter(lists.values()))
    if (
        lists
    ):  # a shorter list that keeps the order of the longest one is no other order
        longest = max(lists, key=len)
        if all(_same_order(longest, other) for other in lists if other != longest):
            return lists[longest]
    return [], [d for _ranks, docs in lists.values() for d in docs]


def _same_order(longest: tuple, other: tuple) -> bool:
    shared = [k for k in other if k in longest]
    return len(shared) >= 2 and shared == [k for k in longest if k in shared]


def _name_of(conn, doc: str) -> str:
    """A readable document's own title, number or file name (it is shown only to a caller who may read it)."""
    row = conn.execute(
        "SELECT c.title, c.document_number, d.filename FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id "
        "WHERE d.id = ?",
        (doc,),
    ).fetchone()
    return next(
        (str(x) for x in (row or ()) if x and str(x).strip()), "a contract document"
    )


def _part_of(conn, document_id: str):
    """The contract part a document IS ("Schedule B"), by its own first heading lines or its title; None when not known."""
    from .aim_review import contract_package

    try:
        found = contract_package._parts_of(conn, document_id)
    except sqlite3.OperationalError:
        return None
    return found[0] if len(found) == 1 else None


COULD_NOT_TELL = (
    "code could not tell which contract parts these documents are; an engineer decides."
)


LOOSE_AGREEMENT = "That paper is held as a loose copy, outside the contract book: confirm that the signed agreement ranks them the same."


def _conflict_words(conn, docs: list[str], allowed) -> str:
    """What the contract says about a conflict between the cited contract documents `docs`."""
    from . import contract_checks as CC

    ranks, holders = precedence_of(conn, docs, allowed)
    if not ranks and len(holders) > 1:
        names = " and ".join(_name_of(conn, d) for d in holders[:3])
        return f"{names} state different orders of precedence, so this conflict is not resolved by the contract. An engineer decides."
    if not ranks:
        return ("code could not read an order of precedence in the contract documents you may read; that is no proof that there is none. "
                "An engineer decides.")  # fmt: skip
    parts = [_part_of(conn, d) for d in docs]
    if len(docs) != 2 or any(p is None for p in parts) or parts[0] == parts[1]:
        return COULD_NOT_TELL
    where = (
        f"the order of precedence in {_name_of(conn, holders[0])} (page {ranks[0][2]})"
    )
    rank_of = {k: r for r, k, _p in ranks}
    kinds = {k[0] for _r, k, _p in ranks}
    missing = [p for p in parts if p not in rank_of]
    if any(
        p[0] not in kinds for p in missing
    ):  # a part of another kind may sit inside a ranked one: never called unranked
        return COULD_NOT_TELL
    if missing:
        named = " or ".join(CC._name((p, None)) for p in missing)
        return f"{where} does not rank {named}, so this conflict is not resolved by the contract. An engineer decides."
    hi, lo = sorted(parts, key=lambda k: rank_of[k])
    top, low = CC._name((hi, None)), CC._name((lo, None))
    from .technical_query_revisions import in_the_book

    loose = in_the_book(conn, docs) and not in_the_book(
        conn, holders
    )  # a tender copy of the agreement, while the contract itself is held as one book
    return f"{where} ranks {top} above {low}, so {top} governs where they differ." + (
        " " + LOOSE_AGREEMENT if loose else ""
    )


def conflict_marks(
    conn, answer: str, passages: list[dict], classes: list[str], allowed=None
) -> list[str]:
    """For each sentence with a conflict word that cites two or more CONTRACT documents and does not already say which prevails: what
    the contract's own order of precedence says (`_conflict_words`)."""
    out: list[str] = []
    for sentence in sentences(answer):
        tags = [n for n in _tags(sentence, len(classes)) if classes[n - 1] == CONTRACT]
        docs = list(
            dict.fromkeys(str(passages[n - 1].get("document_id") or "") for n in tags)
        )
        bare = _QUOTED.sub(" ", sentence)
        if len(docs) < 2 or not _CONFLICT.search(bare) or _DECIDED.search(bare):
            continue
        cited = " and ".join(f"[S{n}]" for n in tags)
        out.append(
            f"{CONFLICT_START} ({cited}): {_conflict_words(conn, docs, allowed)}"
        )
    return list(dict.fromkeys(out))


def check_answer(
    answer: str, passages: list[dict], allowed=None, conn=None
) -> list[str]:
    """Every authority mark of one answer or draft reply: `weak_marks` and `conflict_marks`, each on its own (one that fails never
    drops the other). `passages` are the numbered sources ([S1] is the first); `allowed` the ids the caller may read. Marks only:
    the answer is never changed or stopped here. A failure is logged by its class and gives no mark (never a false one)."""
    if not answer or not passages:
        return []
    try:
        if conn is None:
            from .db import connect

            conn = connect()
        classes = of_passages(passages, conn)
    except Exception as exc:  # noqa: BLE001 - a mark is help for the engineer; its failure never stops an answer
        log.info("evidence authority: answer not checked (%s)", type(exc).__name__)
        return []
    out: list[str] = []
    for step in (
        lambda: weak_marks(answer, classes),
        lambda: conflict_marks(conn, answer, list(passages), classes, allowed),
    ):
        try:
            out += step()
        except Exception as exc:  # noqa: BLE001 - one check's failure never drops the other's marks
            log.info("evidence authority: one check not run (%s)", type(exc).__name__)
    return out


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
    """Each point gets `authority`, `authority_words` and, when it rests only on the contractor's own document, a best practice or correspondence
    that is not a signed reply and its comment reads as a requirement, the TEAM-ONLY `authority_note` (shown in the Source cell).
    The comment is never changed: the contractor copy and a signed review keep their words. A point whose book is hidden from the
    viewer has no book id here and is not classed by it."""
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
        p["authority"], p["authority_words"] = cls, shown_words(cls)
        comment = str(p.get("comment") or "")
        weak = cls in (CONTRACTOR, CORRESPONDENCE, GUIDANCE) and _REQUIRES.search(
            _QUOTED.sub(" ", comment)
        )
        p["authority_note"] = RESTS_ON[cls] if weak else ""
    from . import rule_approval

    try:  # a point resting on a held rule book says how far its rule is approved (team sheet, Source cell)
        rule_approval.label_points(conn, points)
    except Exception as exc:  # noqa: BLE001 - not read: every point says "not yet approved by an engineer"
        log.info("evidence authority: rule approval not read (%s)", type(exc).__name__)
        for p in points:
            p["rule_approval"] = (
                rule_approval.WORDS[rule_approval.TEXT_ONLY]
                if p.get("book_document_id")
                else ""
            )


def group_words(members: list[dict]) -> tuple[str, str]:
    """(class, words) of a comment made of several points: one class when they agree, else unknown with each known class's words."""
    kinds = list(dict.fromkeys(m.get("authority") or UNKNOWN for m in members))
    if len(kinds) == 1:
        return kinds[0], shown_words(kinds[0])
    return UNKNOWN, "; ".join(w for w in (shown_words(k) for k in kinds) if w)


def label_groups(points: list[dict], groups: list[dict]) -> None:
    """Each comment or confirmation gets the class of the points it is made of (`group_words`) and their team-only notes, in place."""
    by_n = {p["n"]: p for p in points}
    for g in groups:
        members = [by_n[n] for n in g.get("lines") or [g.get("n")] if n in by_n]
        if members:
            g["authority"], g["authority_words"] = group_words(members)
            g["authority_note"] = " ".join(
                dict.fromkeys(
                    m["authority_note"] for m in members if m.get("authority_note")
                )
            )
            g["rule_approval"] = "; ".join(
                dict.fromkeys(
                    m["rule_approval"] for m in members if m.get("rule_approval")
                )
            )


def source_cell(
    source: str | None,
    authority_words: str | None,
    note: str | None = None,
    approval: str | None = None,
) -> str:
    """The sheet's Source cell (team file): the recorded source, what it is, the team-only note and the rule's approval status
    (`rule_approval`); each said once (a contract requirement's source and class are the same words)."""
    return " · ".join(
        dict.fromkeys(
            x
            for x in (
                str(source or "").strip(),
                str(authority_words or "").strip(),
                str(note or "").strip(),
                str(approval or "").strip(),
            )
            if x
        )
    )
