"""The Standards Library: clause hierarchy, atomic requirements, revisions.

WHAT THIS MODULE IS NOT

It is not a second index and not a second retrieval path. A COMPANY_STANDARD
PDF already goes through the whole pipeline - it is chunked, it is in
`chunks_fts`, and it is embedded in `chunk_vectors`. This module is a LAYER
POINTING INTO THOSE CHUNKS. `standard_requirements.chunk_id` is the pointer.

A parallel store would duplicate retrieval and, worse, bypass the
`allowed_document_ids` masking that only the existing path enforces - the
masking is applied to the score vector before top-k precisely so the size of
the shrinkage cannot disclose how much matching material exists in documents
the caller cannot read. A second store would have none of that.

It is also not a second clause parser. `chunker.looks_like_heading`,
`_validate_heading`, `plausible_heading_numbers` and `segment_document` already
decide what a clause heading is, strictly, and the result is already stored on
`chunks.section`. This module reads that column. What it adds is the HIERARCHY
- parent clause, depth - which the chunker has no reason to compute.

THE LIBRARY IS LOGICALLY SEPARATE AND PHYSICALLY THE SAME DATABASE. One SQLite
file, one set of grant tables, one retrieval path. "Separate library" is a
statement about what a reader sees, never about where the bytes live.

PHASE 3B ADDED THE STRUCTURED SHAPE

Numeric limits, units, conditions, exceptions, applicability tags, the
conflict report and the verification queue. The parsing itself lives in
`requirements_3b.py` and the unit handling in `claims.py`; this module is where
they meet the database.

All of it is DETERMINISTIC AND MODEL-FREE (master plan section 14). A limit
that depends on a language model is a limit nobody can reproduce, and the point
of reading a standard once is that the answer is stable.

`confirmed_by` and `confirmed_at` came from phase 1 and are now written by
`decide_requirement`, which is what turns a machine's guess into a person's
statement.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from . import chunker, claims, classification, document_copies, evidence_authority, orphan_guard, provenance, requirement_quality, requirements_3b
from . import recommendations, rule_equipment_scope, submittal_review, table_cells
from .config import settings
from . import tables as tables_mod
from .db import connect
from .shared_helpers import scope_clause as _scope_clause

#: Mandatory wording. A requirement is a sentence that OBLIGES something.
#:
#: `should` is deliberately absent: it is a RECOMMENDATION, recorded apart as its own
#: type with no limit (`recommendations`, order 288.2), so it cannot manufacture
#: non-compliance against advice. `may` is permission and is not recorded.
_MANDATORY = re.compile(
    r"\b(shall|must\s+not|must|is\s+required\s+to|are\s+required\s+to"
    r"|is\s+to\s+be|are\s+to\s+be|may\s+not\s+exceed\s+[-+]?\d)",
    re.IGNORECASE,
)

#: A negated obligation is still an obligation, and is kept because "shall not
#: be painted" is a requirement whose violation is a real finding.
_PROHIBITION = re.compile(
    r"\bshall\s+not\b|\bmust\s+not\b|\bmay\s+not\s+exceed\s+[-+]?\d",
    re.IGNORECASE,
)

#: Below this, a requirement is presented as AWAITING VERIFICATION rather than
#: as a fact. The number is a threshold on a heuristic, not a measurement, and
#: it is named here so it has exactly one home.
VERIFICATION_THRESHOLD = 0.75

#: The confidence a limit is held at when it contradicts its own sentence.
#: Below `VERIFICATION_THRESHOLD` on purpose, and stated as its own constant so
#: that raising the threshold can never silently promote a contradicted row
#: into the library.
CONTRADICTED_CONFIDENCE = 0.2

#: A sentence shorter than this is a fragment - a table cell, a heading that
#: happened to contain "shall" - not a requirement anyone can comply with.
MIN_REQUIREMENT_WORDS = 5

# A clause heading found in extracted source, rather than inferred from the
# chunk. This is intentionally narrower than `clause_number`: a sentence that
# merely starts with a quantity such as "90 dB" must never become clause 90.
_INLINE_CLAUSE = re.compile(r"^\s*(?P<clause>\d+(?:\.\d+)+)\b")

# Numbered exception lists often survive PDF extraction as one sentence. Only
# short list labels are candidates; this excludes embedded three-digit
# parenthetical references found in the measured passage.
_NUMBERED_ITEM = re.compile(r"(?<!\w)(?P<number>\d{1,2})[.)]\s+")

#: The role a document must hold before this module will touch it.
COMPANY_STANDARD = "COMPANY_STANDARD"


# ------------------------------------------------- the responsibility header
#
# WHY THE DOCUMENT'S OWN HEADER AND NOT THE LETTER IN ITS NUMBER.
#
# The obvious rule is a letter-to-discipline map: SAES-B is Loss Prevention,
# SAES-W is Welding. Measured against this corpus it is wrong often enough to
# be dangerous - SAES-A alone spans eleven committees (Process Engineering,
# Industrial Drainage, Corrosion Control, Environmental Protection, Energy
# Systems Optimization, Asset Management, Aviation Fuel Quality and more), L
# spans five, P six, K four. A map would assign every one of those a single
# confident value, and `applicability` would then select standards by a
# discipline the document does not belong to.
#
# The header states it. Each standard carries "Document Responsibility: <the
# committee>" on its cover, so the answer is read from the document rather than
# inferred from its name.

#: The header, and everything that could be the value. Bounded at 140
#: characters because the cover page runs straight on into the issue date and
#: the contents list, and `[^:]` stops at the next field's colon - the value
#: itself never contains one.
_RESPONSIBILITY = re.compile(
    r"Document\s+Responsibility\s*:\s*(?P<window>[^:]{0,140})", re.IGNORECASE | re.DOTALL)

#: The usual value: a committee name. DOTALL matters - the cover page wraps
#: "... Standards \nCommittee" on 9 of the documents that carry it, and a
#: pattern that stopped at the newline read those as having no value at all.
_COMMITTEE = re.compile(r"^(?P<value>.{3,90}?Committee)\b", re.IGNORECASE | re.DOTALL)

#: The value when it does NOT end in "Committee" - SAES-A-302's "Aviation Fuel
#: Quality" is the only one in this corpus. Deliberately narrow: letters and
#: ordinary title punctuation, nothing else. A digit here means the cut ran
#: into the issue date or the document number, and a value like
#: "Aviation Fuel Quality 15 March 2021 SAES-A" is worse than no value.
_PLAIN_VALUE = re.compile(r"^[A-Za-z][A-Za-z&.,'\-/ ]{2,60}$")

#: THE FORM THAT MUST NOT BE PARSED, and the reason the colon is required.
#:
#: Four standards mention the phrase only in their revision history: "Editorial
#: revision to transfer document responsibility from the Offshore Structures
#: Standards Committee to the Geotechnical Standards Committee". There is no
#: colon, and reading the first committee named would record the SUPERSEDED
#: owner - a confidently wrong discipline, which is the one outcome worse than
#: none. Those documents are left NULL and listed for a human.


def responsibility_in(text: str) -> list[str]:
    """Every committee named by a `Document Responsibility:` header in `text`.

    Returns a list because a chunk can carry the header more than once - the
    cover block repeats on continuation pages - and the caller decides what to
    do with disagreement rather than this function guessing.
    """
    found = []
    for match in _RESPONSIBILITY.finditer(text or ""):
        window = match.group("window")
        committee = _COMMITTEE.match(window)
        if committee is not None:
            found.append(" ".join(committee.group("value").split()))
            continue
        # No "Committee" in range: take the rest of the LINE only. The cover
        # page separates fields by a line break or a run of spaces, so that is
        # the boundary - not a character count, which would cut a long name in
        # half and store the half.
        head = re.split(r"\s*\n|\s{2,}", window.strip(), maxsplit=1)[0].strip()
        if _PLAIN_VALUE.match(head):
            found.append(" ".join(head.split()))
    return found


def responsibility_of(document_id: str) -> str | None:
    """The committee this standard's own header names, or None.

    THE MOST FREQUENT VALUE WINS, not the first. The header repeats on every
    page of some documents and a single garbled page would otherwise decide
    for the whole standard; when several pages agree and one does not, the
    agreement is the better evidence. A genuine tie returns None rather than
    picking one - two different committees named equally often is a document
    this function does not understand, and NULL says so honestly.
    """
    counts: dict[str, int] = {}
    for row in connect().execute(
            "SELECT text FROM chunks WHERE document_id = ? AND text LIKE"
            " '%Document Responsibility%'", (document_id,)):
        for value in responsibility_in(row["text"]):
            counts[value] = counts.get(value, 0) + 1
    if not counts:
        return None
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return None
    return ranked[0][0]


def backfill_disciplines(*, only_if_unset: bool = True) -> dict:
    """Read every standard's header and store the committee as its discipline.

    NEVER A FALLBACK. A document whose header cannot be read is left NULL and
    named in the result. `applicability` treats NULL on either side as "not a
    match" (its docstring says so), so a missing discipline WEAKENS selection
    while a wrong one MISDIRECTS it - and the letter-based guess that would
    fill these in is wrong for whole families of this corpus.

    `equipment_type` is deliberately untouched. No published scheme exists to
    parse it from, and inventing one would put a guess in a column that reads
    like a fact.
    """
    rows = connect().execute(
        "SELECT d.id, d.filename FROM documents d"
        " ORDER BY d.filename").fetchall()
    result = {"documents": len(rows), "set": [], "unchanged": [], "without": []}
    for row in rows:
        value = responsibility_of(row["id"])
        if value is None:
            result["without"].append(row["filename"])
            continue
        changed = classification.set_discipline(
            row["id"], value, only_if_unset=only_if_unset)
        (result["set"] if changed else result["unchanged"]).append(row["filename"])
    return result


# ------------------------------------------------ page furniture and subject

#: The running footer every page of every SAES standard carries. Measured
#: shape, in both orders it occurs in:
#:
#:   "(c)Saudi Arabian Oil Company 2022 Page 4 of 38 Saudi Aramco: Company
#:    General Use"
#:   "Page 2 of 38 (c)Saudi Arabian Oil Company 2022 Saudi Aramco: Company
#:    General Use"
#:
#: It matters because extraction reads CHUNKS, not pages, and a chunk that
#: spans a page break has the footer sitting in the middle of a sentence. The
#: measured result was 38 of 718 requirement rows (5.3%) carrying text like
#: "However, the Page 42 of 57 (c)Saudi Arabian Oil Company, 2022 Saudi
#: Aramco: Company General Use welder performance shall be evaluated" - a
#: quotation that is not what the standard says, in a system whose whole claim
#: is that it quotes the document.
#:
#: The copyright symbol is matched as a non-word character: the extractor
#: decodes it as U+FFFD on this corpus, and hard-coding the replacement
#: character would break on a file that decoded it correctly.
_FOOTER = re.compile(
    r"\s*(?:\W{0,2}\s*Saudi Arabian Oil Company,?\s*\d{4}\s*)?"
    r"Page\s+\d+\s+of\s+\d+\s*"
    r"(?:\W{0,2}\s*Saudi Arabian Oil Company,?\s*\d{4}\s*)?"
    r"(?:Saudi Aramco:\s*Company General Use\s*)?",
    re.IGNORECASE)

#: The same furniture where it appears without a page number beside it.
#: "All rights reserved." is the tail of the same copyright line and arrives
#: on its own when the chunk boundary falls between them, which is how two
#: rows still opened with it after the footer pattern alone was applied.
_FURNITURE = re.compile(
    r"\s*(?:\W{0,2}\s*Saudi Arabian Oil Company,?\s*\d{4}"
    r"|All rights reserved\.?"
    r"|Saudi Aramco:\s*Company General Use)\s*", re.IGNORECASE)


def strip_page_furniture(text: str) -> str:
    """Remove the running header/footer so it cannot land inside a sentence.

    Applied BEFORE sentence splitting, which is the only place it works: once
    the splitter has run, the footer has already joined two half-sentences
    into one wrong sentence and no later cleanup can separate them again.
    """
    cleaned = _FOOTER.sub(" ", text or "")
    cleaned = _FURNITURE.sub(" ", cleaned)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


#: Leading noise on a subject: a clause number, then any number of articles and
#: modal fragments. Applied repeatedly, because "the a" and "shall be a" both
#: occur once the comparator phrase has been cut away.
_SUBJECT_LEAD = re.compile(
    r"^(?:\d+(?:\.\d+)*\s*|the\s+|a\s+|an\s+|shall\s+be\s+|shall\s+|must\s+be\s+"
    r"|must\s+|is\s+|are\s+|be\s+|of\s+)", re.IGNORECASE)

#: The same fragments where they TRAIL the subject rather than lead it. The
#: comparator pattern cuts at "less than", so "the scale density shall be less
#: than 50 g/m2" leaves "scale density shall be" - a subject with a dangling
#: verb, which reads as a truncation rather than as a thing.
_SUBJECT_TAIL = re.compile(
    r"(?:\s+(?:shall|must|is|are|be|being|of|with|to|a|an|the))+$", re.IGNORECASE)


def subject_of(sentence: str) -> str | None:
    """What the clause is ABOUT, in the document's own words. Never a join key.

    THIS IS NOT `field` AND MUST NOT BECOME IT. `field` joins by exact
    equality against a datasheet's normalised caption (A13/#927:
    `comparison._match_fact`, the function that once did this join, was dead
    code and has been removed; `field`'s contract is unchanged), and
    measured over this corpus the phrase before the operator is a descriptive
    clause - "the material stress in the bottom parts of the vessel" - which
    no caption will ever equal. Writing these into `field` would make the
    column look populated while matching nothing, which is worse than the
    honest NULL it holds now.

    So this is for a person reading the requirements list, and for nothing
    else. It is allowed to be long, and it is allowed to be imperfect.
    """
    head = requirements_3b.subject_phrase(strip_page_furniture(sentence))
    if not head:
        return None
    # The last comma-separated part: "In outdoor plant areas, equipment shall
    # be..." is about the equipment, not about outdoor plant areas.
    head = head.split(",")[-1].strip()
    previous = None
    while head and head != previous:
        previous = head
        head = _SUBJECT_LEAD.sub("", head, count=1).strip()
    previous = None
    while head and head != previous:
        previous = head
        head = _SUBJECT_TAIL.sub("", head).strip()
    head = head.strip(" .;:")
    # A subject of one or two characters is a fragment, not a subject.
    return head if len(head) > 2 else None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _audit(action: str, actor: dict | None, resource_id: str | None,
           detail: str | None = None, outcome: str = "ok") -> None:
    """Durable record of a standards decision.

    The same shape as `admin._audit` and written directly rather than imported:
    `admin` resolves identity through `auth` and pulls the whole admin surface
    in with it, which is the same reason `access.py` declines to import it.
    Four modules in this codebase already write this row directly.

    `detail` carries IDS AND CLAUSE NUMBERS ONLY. Never requirement text, never
    a document title - the audit table is the one most likely to be exported.

    P5: NO LONGER SWALLOWED. It used to be "an unwritable audit must not block
    the change it describes", which let a supersession or an engineer's
    requirement decision stand with no record of who made it. A failure now
    raises; the caller's request fails loudly instead of succeeding silently.
    """
    conn = connect()
    with conn:
        conn.execute(
            """INSERT INTO audit_events
                   (at, actor_user_id, actor_username, action,
                    resource_type, resource_id, outcome, detail)
               VALUES (?, ?, ?, ?, 'standard', ?, ?, ?)""",
            (_now(), (actor or {}).get("id"),
             ((actor or {}).get("email") or "unauthenticated")[:200],
             action, resource_id, outcome, detail),
        )


# ------------------------------------------------------------ clause hierarchy

def clause_number(section: str | None) -> str | None:
    """The clause number off a `chunks.section` value, or None.

    `chunks.section` is a validated heading - "5.3.3 Coating systems" - because
    `chunker._validate_heading` refused everything that was not one. The number
    is the first token, which is exactly what `chunker._heading_number` takes.

    NEVER GUESSED. A chunk with no section yields None, and a requirement read
    from it is recorded with a null clause and a low confidence rather than
    being attached to whichever clause happened to precede it. An inherited
    clause number is a citation that resolves to the wrong place, which is
    worse than one that says it does not know.
    """
    if not section:
        return None
    head = section.split(" ", 1)[0].strip().rstrip(".")
    if not head:
        return None
    if chunker.DASH_ID.fullmatch(head):  # a code paragraph id, "UG-150" / "44-2" (chunker, CHUNKER_VERSION 12)
        return head
    parts = [p for p in head.split(".") if p]
    # It came through _validate_heading, so it is digits with at most one
    # single-letter annex prefix. Re-checked rather than trusted: this function
    # is also reachable from a hand-written section on an older row.
    if not parts or not any(p.isdigit() for p in parts):
        return None
    return head


def parent_clause(clause: str | None) -> str | None:
    """`5.3.3` -> `5.3`, `5` -> None, `A.4` -> `A`.

    A top-level clause has no parent, and that is a real answer rather than a
    missing one: it is the root of the hierarchy.
    """
    if not clause:
        return None
    parts = [p for p in clause.split(".") if p]
    if len(parts) <= 1:
        return None
    return ".".join(parts[:-1])


def clause_depth(clause: str | None) -> int | None:
    if not clause:
        return None
    return len([p for p in clause.split(".") if p])


def clause_hierarchy(document_id: str, *, allowed_document_ids: frozenset[str]) -> list[dict]:
    """The clause structure of one standard, read from its chunks.

    One row per distinct clause, with its parent, the page it starts on and the
    chunk it was read from - so every clause in the library resolves to a real
    passage a reader can open.

    Ordered by page then by the chunk's ordinal, which is the document's own
    order. Sorting by clause number as a STRING would put 5.10 before 5.9, and
    sorting it numerically would impose an order the document may not have.
    """
    where, args = _scope_clause(allowed_document_ids, "document_id")
    rows = connect().execute(
        "SELECT id, section, page_start, ordinal FROM chunks" + where +
        " AND document_id = ? AND section IS NOT NULL"
        " ORDER BY page_start, ordinal", [*args, document_id],
    ).fetchall()
    seen: dict[str, dict] = {}
    for row in rows:
        clause = clause_number(row["section"])
        if clause is None or clause in seen:
            continue
        seen[clause] = {
            "clause": clause,
            "parent_clause": parent_clause(clause),
            "depth": clause_depth(clause),
            "title": row["section"].split(" ", 1)[1].strip()
                     if " " in row["section"] else None,
            "page": row["page_start"],
            "chunk_id": row["id"],
        }
    return list(seen.values())


# --------------------------------------------------------------- requirements

class RequirementError(ValueError):
    """A requirement could not be created. Carries a reason, never a row."""


def _confidence(clause: str | None, sentence: str) -> float:
    """How far this row should be trusted before a human has looked at it.

    A HEURISTIC, AND LABELLED AS ONE. It is not a probability and nothing
    treats it as one: its only job is to decide whether a row is presented as a
    requirement or as something awaiting verification.

    Two things lower it, and both are about whether the CITATION resolves
    rather than about whether the sentence is well written:
      * no clause number - the row cannot say where in the standard it came
        from, only which page;
      * a weak obligation - "is to be" is an obligation in some drafting and a
        description of intent in others.
    """
    score = 0.9
    if clause is None:
        # The dominant term. A requirement that cannot name its clause is the
        # case this threshold exists for.
        score -= 0.3
    if not re.search(r"\b(shall|must)\b", sentence, re.IGNORECASE):
        score -= 0.2
    return round(max(0.1, min(1.0, score)), 2)


def _requirement_parts(sentence: str) -> list[str]:
    """Return atomic numbered obligations when extraction joined a list.

    Splitting is deliberately gated on a complete 1..N sequence with at least
    two items. A lone numbered reference or a non-sequential group is returned
    unchanged. The list marker remains in `source_text`, preserving the exact
    extracted evidence.
    """
    markers = list(_NUMBERED_ITEM.finditer(sentence))
    numbers = [int(marker.group("number")) for marker in markers]
    if len(markers) < 2 or numbers != list(range(1, len(markers) + 1)):
        return [sentence]

    parts: list[str] = []
    prefix = sentence[:markers[0].start()].strip()
    if prefix:
        parts.append(prefix)
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(sentence)
        part = sentence[marker.start():end].strip()
        if part:
            parts.append(part)
    return parts


def needs_verification(row: dict | sqlite3.Row) -> bool:
    """True while a human has not confirmed a row this module is unsure of.

    Confirmation wins over confidence: once `confirmed_by` is set the row is a
    human's statement, whatever the extractor thought of it. Phase 3A never
    sets it - the queue's storage is waiting for 3B.
    """
    if row["confirmed_by"]:
        return False
    # #597: unreadable text is held whatever its confidence says.
    if _column(row, "quality_reason"):
        return True
    confidence = row["confidence"]
    return confidence is None or confidence < VERIFICATION_THRESHOLD


def _column(row, name: str):
    """A column of a row that may predate it (dict or sqlite3.Row), else None."""
    try:
        return row[name]
    except (KeyError, IndexError):
        return None


#: Confidence a row is capped at when its text fails the quality gate. Below
#: `VERIFICATION_THRESHOLD`, so it also lands in the verification queue.
TEXT_QUALITY_CONFIDENCE = 0.1


def is_reviewable(row) -> bool:
    """May a review compare against this requirement?

    #596/#597: a definition never, and unreadable text never until a human has
    confirmed it. A human's confirmation outranks the extractor's doubt about
    the text, but it cannot turn a definition into a requirement: for that the
    engineer edits the type. Used by every review that loads requirements.
    """
    if _column(row, "requirement_type") in recommendations.NOT_REVIEWED:
        return False
    if _column(row, "quality_reason") and not _column(row, "confirmed_by"):
        return False
    return True


def create_requirement(
    *, standard_document_id: str, chunk_id: str, requirement_text: str,
    source_text: str, clause: str | None, page: int | None,
    extraction_method: str = "extracted", confidence: float | None = None,
    category: str | None = None, structured: dict | None = None,
    extractor_version: str | None = None, input_hash: str | None = None,
    extraction_run_id: str | None = None,
) -> dict:
    """Write one requirement. REFUSES a row whose citation does not resolve.

    The enforcement is here rather than in the schema because the column was
    added by ALTER, and SQLite cannot add a column with a foreign key to an
    existing table - so a migrated database has no constraint to lean on. This
    check holds on both.

    What "resolves" means, precisely: the chunk exists, it belongs to the
    standard being written about, and the page recorded is a page that chunk
    actually spans. A chunk id from another document would be a citation that
    opens something real and wrong, which is the worst of the three failures.
    """
    submittal_review.ensure_schema()
    if not requirement_text.strip():
        raise RequirementError("a requirement with no text is not a requirement")
    chunk = connect().execute(
        "SELECT id, document_id, page_start, page_end FROM chunks WHERE id = ?",
        (chunk_id,),
    ).fetchone()
    if chunk is None:
        raise RequirementError(f"no chunk {chunk_id!r}: the citation does not resolve")
    if chunk["document_id"] != standard_document_id:
        raise RequirementError(
            "the cited chunk belongs to a different document - a citation that "
            "opens the wrong passage is worse than one that opens nothing")
    if page is not None and not (chunk["page_start"] <= page <= chunk["page_end"]):
        raise RequirementError(
            f"page {page} is outside the cited chunk "
            f"({chunk['page_start']}-{chunk['page_end']})")

    structured = structured or {}
    identity_key = structured.get("identity_key")
    if identity_key:
        # #594 UPSERT, NOT INSERT. A table cell is identified by standard +
        # table + row key + column (+ written value). Meeting it again - the
        # same table repeated on another page, or the same page read twice -
        # adds the page as evidence to the row that exists instead of writing a
        # second requirement with the same text.
        existing = connect().execute(
            "SELECT * FROM standard_requirements"
            " WHERE standard_document_id = ? AND identity_key = ?"
            " AND superseded_at IS NULL"
            " ORDER BY created_at, id LIMIT 1",
            (standard_document_id, identity_key)).fetchone()
        if existing is not None:
            return _add_evidence(
                existing, chunk_id=chunk_id,
                page=page if page is not None else chunk["page_start"],
                run_id=extraction_run_id)

    now = _now()
    row = {
        "id": str(uuid.uuid4()),
        "standard_document_id": standard_document_id,
        "clause": clause,
        "page": page if page is not None else chunk["page_start"],
        "chunk_id": chunk_id,
        "requirement_text": requirement_text.strip(),
        "source_text": source_text.strip(),
        "category": category,
        "extraction_method": extraction_method,
        "confidence": confidence,
        # #177 provenance - see `provenance.py`. NULL for a row no extractor
        # wrote (a human's, or a test's).
        "extractor_version": extractor_version,
        "input_hash": input_hash,
        "extraction_run_id": extraction_run_id,
        "created_at": now,
        "updated_at": now,
    }
    # Phase 3B's structured shape. Absent keys stay NULL, which is what an
    # unrecognised limit looks like - never 0, and never a requirement_type
    # invented for text the parser did not understand.
    for key in ("requirement_type", "field", "operator", "value", "unit",
                "raw_value", "raw_unit", "condition", "exceptions",
                "discipline", "table_row", "subject", "required_evidence_type",
                "unit_from", "identity_key", "value_low", "value_high"):
        row[key] = structured.get(key)
    row["evidence_pages"] = json.dumps(
        [{"page": row["page"], "chunk_id": chunk_id}]) if identity_key else None
    # #597 THE TEXT-QUALITY GATE, at the one place every extracted row passes.
    # A human's own row is never gated; an extractor's is, and the row is KEPT
    # with its reason rather than dropped, so nothing disappears silently.
    row["quality_reason"] = None
    if extraction_method == "extracted":
        row["quality_reason"] = requirement_quality.text_quality(
            f"{row['requirement_text']} {row['source_text'] or ''}")
        if row["quality_reason"] and (
                row["confidence"] is None
                or row["confidence"] > TEXT_QUALITY_CONFIDENCE):
            row["confidence"] = TEXT_QUALITY_CONFIDENCE
    conn = connect()
    with conn:
        conn.execute(
            """INSERT INTO standard_requirements
               (id, standard_document_id, clause, page, chunk_id,
                requirement_text, source_text, category, extraction_method,
                confidence, created_at, updated_at,
                requirement_type, field, operator, value, unit,
                value_low, value_high,
                raw_value, raw_unit, condition, exceptions, discipline,
                table_row, subject, required_evidence_type,
                extractor_version, input_hash,
                identity_key, evidence_pages, unit_from, quality_reason,
                extraction_run_id)
               VALUES (:id, :standard_document_id, :clause, :page, :chunk_id,
                       :requirement_text, :source_text, :category,
                       :extraction_method, :confidence, :created_at,
                       :updated_at,
                       :requirement_type, :field, :operator, :value, :unit,
                       :value_low, :value_high,
                       :raw_value, :raw_unit, :condition, :exceptions,
                       :discipline, :table_row, :subject,
                       :required_evidence_type,
                       :extractor_version, :input_hash,
                       :identity_key, :evidence_pages, :unit_from,
                       :quality_reason, :extraction_run_id)""", row)
    row["upserted"] = "created"
    return row


def _decode_evidence(raw) -> list[dict]:
    """The evidence pages of a requirement; a malformed value reads as none."""
    try:
        value = json.loads(raw) if raw else []
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _add_evidence(existing, *, chunk_id: str, page: int | None,
                  run_id: str | None = None) -> dict:
    """Record one more page a requirement was read from; return the row.
    `run_id`: the extraction run that met it again (#640), stamped on it."""
    row = dict(existing)
    if run_id and row.get("extraction_run_id") != run_id:
        row["extraction_run_id"] = run_id
        conn = connect()
        with conn:
            conn.execute(
                "UPDATE standard_requirements SET extraction_run_id = ?,"
                " updated_at = ? WHERE id = ?", (run_id, _now(), row["id"]))
    try:
        pages = json.loads(row.get("evidence_pages") or "[]")
    except ValueError:
        pages = []
    if not pages:
        pages = [{"page": row["page"], "chunk_id": row["chunk_id"]}]
    entry = {"page": page, "chunk_id": chunk_id}
    if entry not in pages:
        pages.append(entry)
        row["evidence_pages"] = json.dumps(pages)
        conn = connect()
        with conn:
            conn.execute(
                "UPDATE standard_requirements SET evidence_pages = ?,"
                " updated_at = ? WHERE id = ?",
                (row["evidence_pages"], _now(), row["id"]))
    row["upserted"] = "merged"
    return row


#: #640 the rows `extract_requirements` owns (sentences) and the rows
#: `extract_table_values` owns (table cells). Each extractor supersedes only
#: its own, so a sentence run never marks a table cell it does not produce.
_SENTENCE_ROWS = "COALESCE(requirement_type, '') != 'table_value'"
_TABLE_ROWS = "requirement_type = 'table_value'"
#: What a re-extraction may supersede: active and not confirmed by a human.
_SUPERSEDABLE = "confirmed_by IS NULL AND superseded_at IS NULL"


def new_extraction_run_id() -> str:
    """One id per extraction run, stamped on what it writes and supersedes."""
    return f"xrun_{uuid.uuid4().hex[:16]}"


_ALNUM = re.compile(r"[\W_]+", re.UNICODE)
#: How much of a sentence is looked for on a page. Long enough to be this
#: sentence and not a phrase every page repeats, short enough to survive a
#: line-break hyphen or a running footer later in the sentence.
_PAGE_PROBE_CHARS = 48


def _fold_for_page(text: str) -> str:
    return _ALNUM.sub("", (text or "").lower())


def sentence_page(chunk, sentence: str, page_texts: dict[int, str] | None) -> int:
    """The page a requirement sentence is ON, for a chunk that spans pages.

    #660: a requirement recorded `page_start` of its chunk, so a clause that
    began on the next page cited the wrong one and "found on the page" could
    call a correct quote missing. The chunk's pages are searched for the start
    of the sentence (letters and digits only, so line breaks, hyphens and
    spacing do not matter). A sentence found nowhere (the chunk text was
    cleaned after the page was read) keeps `page_start`: the old, still
    resolving citation, never an invented page. A sentence that runs over the
    page break cites the page it STARTS on.
    """
    first, last = chunk["page_start"], chunk["page_end"]
    if not page_texts or last <= first:
        return first
    probe = _fold_for_page(sentence)[:_PAGE_PROBE_CHARS]
    if len(probe) < 12:
        return first
    for page_no in range(first, last + 1):
        if probe in page_texts.get(page_no, ""):
            return page_no
    return first


def _page_texts(document_id: str, chunk) -> dict[int, str] | None:
    """Folded text of each page a chunk spans, or None for a one-page chunk."""
    if chunk["page_end"] <= chunk["page_start"]:
        return None
    rows = connect().execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? AND page_no BETWEEN ? AND ?",
        (document_id, chunk["page_start"], chunk["page_end"])).fetchall()
    return {r["page_no"]: _fold_for_page(r["text"]) for r in rows}


#: #904: WHAT THE READER SAYS ABOUT A SENTENCE - everything a re-read may find
#: differently in the same words. The text, the clause and the id are not in
#: it: they are what made the row "the same requirement".
_READING_FIELDS = ("requirement_type", "operator", "value", "unit", "raw_value", "raw_unit",
                   "value_low", "value_high", "unit_from", "condition", "exceptions", "subject",
                   "required_evidence_type", "category", "confidence")


def _same_reading(old, new) -> bool:
    """Is a stored value the value read now? Nothing and "" are the same
    nothing; two numbers are compared as numbers (the column is REAL)."""
    if old in (None, "") or new in (None, ""):
        return old in (None, "") and new in (None, "")
    try:
        return abs(float(old) - float(new)) <= 1e-9 * max(1.0, abs(float(old)))
    except (TypeError, ValueError):
        return str(old) == str(new)


def _reproduced(requirement_id: str, chunk, run_id: str,
                extractor_version: str | None, inputs: str | None, *,
                page: int | None = None, reading: dict | None = None) -> list[str]:
    """A requirement met again by a re-extraction: same row, new provenance,
    AND THE READING OF THE CODE THAT IS STAMPED ON IT. Returns the fields
    whose stored value changed.

    #904: until 13 Oct 2026 this kept the row's old operator, value, unit and
    condition and stamped it with the new `extractor_version` - the row said
    it was read by today's code while it held yesterday's reading, and no fix
    to the reader ever reached a sentence already stored. The text is not
    touched (it is the same text, which is why it matched), and neither is a
    row a person confirmed (`_SUPERSEDABLE`)."""
    conn = connect()
    changed: list[str] = []
    assignments = ["chunk_id = ?", "page = ?", "extraction_run_id = ?", "extractor_version = ?",
                   "input_hash = ?", "updated_at = ?"]
    values: list = [chunk["id"], page if page is not None else chunk["page_start"], run_id,
                    extractor_version, inputs, _now()]
    if reading is not None:
        stored = conn.execute(
            "SELECT " + ", ".join(_READING_FIELDS) + ", quality_reason FROM standard_requirements"
            " WHERE id = ? AND " + _SUPERSEDABLE, (requirement_id,)).fetchone()
        if stored is not None:
            fresh = {name: reading.get(name) for name in _READING_FIELDS}
            # the text-quality gate caps the confidence of a row it flagged, as on a first write
            if stored["quality_reason"] and (fresh["confidence"] is None
                                             or fresh["confidence"] > TEXT_QUALITY_CONFIDENCE):
                fresh["confidence"] = TEXT_QUALITY_CONFIDENCE
            for name in _READING_FIELDS:
                if not _same_reading(stored[name], fresh[name]):
                    changed.append(name)
                    assignments.append(f"{name} = ?")
                    values.append(fresh[name])
    with conn:
        conn.execute("UPDATE standard_requirements SET " + ", ".join(assignments)
                     + " WHERE id = ? AND " + _SUPERSEDABLE, (*values, requirement_id))
    return changed


def _supersede(document_id: str, ids: list[str], run_id: str, *, action: str) -> int:
    """Mark these rows superseded by `run_id`. Never a confirmed row, never
    a row already superseded (the WHERE says so, whatever the caller passed).
    The audit row, with the count of findings that cite them, is written in
    the same transaction - they keep resolving, by id."""
    if not ids:
        return 0
    conn = connect()
    marked = 0
    with conn:
        for start in range(0, len(ids), 500):
            part = ids[start:start + 500]
            marks = ",".join("?" for _ in part)
            where = f"id IN ({marks}) AND " + _SUPERSEDABLE
            citing = orphan_guard.findings_orphaned_by(where, part)
            now = _now()
            marked_now = conn.execute(
                "UPDATE standard_requirements SET superseded_at = ?,"
                " superseded_by_run = ?, updated_at = ? WHERE " + where,
                (now, run_id, now, *part)).rowcount
            if marked_now:
                orphan_guard.record_requirements_superseded(
                    conn, action, document_id, superseded=marked_now,
                    findings_citing=citing, run_id=run_id)
            marked += marked_now
    return marked


#: A clause number or list mark a paper prints before a sentence. A bare whole number ("316 Stainless steel", "150 Class") is a value.
_CLAUSE_MARK = re.compile(r"^((?:(?:[A-Z]|\d{1,2})(?:\.\d{1,3})+[.)]?|\d{1,2}[.)]|[A-Za-z][.)])(?: [A-Za-z][.)])?) (?=\S)")


def _carry_text(text: str | None) -> tuple[str, str]:
    """(the words a label is about, the clause number the paper prints in front of them or "")."""
    words = " ".join(str(text or "").split())
    mark = _CLAUSE_MARK.match(words)
    return (words[mark.end() :], mark.group(1)) if mark else (words, "")


def _carried_from(gone: dict, req: str, src: str) -> list[str]:
    """The old rules whose label a current rule takes: those with its very text, else those with its words where only ONE of the two has a
    clause number (it was printed as a picture, and is read now). Two different numbers before the same words are two rules."""
    (req, req_mark), (src, src_mark) = _carry_text(req), _carry_text(src)
    old = gone.get((req, src), [])
    exact = [rid for rid, marks in old if marks == (req_mark, src_mark)]
    return exact or [rid for rid, marks in old if all(not a or not b or a == b for a, b in zip(marks, (req_mark, src_mark), strict=True))]


#: The run id a RE-CHUNK writes on the rules whose chunk it removed (`orphan_guard`, "xrun_rechunk_<time>"): they are
#: superseded before the extraction runs, so the label carry reads them too.
RECHUNK_RUN_PREFIX = "xrun_rechunk_"


def carry_labels(conn: sqlite3.Connection, document_id: str, run_id: str) -> dict:
    """Order 14 lane C: a rule this re-extraction (`run_id`), or a re-chunk of the book, superseded keeps its AI LABELS on its successors in the same
    book. A label describes the TEXT, not the clause, so it goes to EVERY current rule whose requirement text and source
    text are (a) identical to the old rule's (whitespace aside), or (b) identical once the successor's own heading line
    (its chunk's section, "UCI-2 SERVICE RESTRICTIONS") is put back in front: the old rule had read the heading as the
    start of its sentence. Exact string matches only; nothing fuzzy. When several superseded rules lead to one successor,
    their labels must agree (state, paper kind, field, reading), else nothing is carried ("conflicting"). A successor that
    already has a label keeps its own. The label rows (`rule_label`, `rule_equipment_label`) are copied verbatim under the
    successor's id (same models, prompt, hashes, quote page), with the successor's OWN rule-book version link: the version
    whose quote is the successor's own text on its own page (`rule_labels.bridge_map`, as the labeller links), never the
    old rule's (R93, R95); so a person's LATER decision on the successor's own version reaches it (R92). No such version:
    no link, and a person decides it afresh. Logged by the tables' own event triggers and once in the
    audit. A PERSON's approval or refusal (the rule book's approvals, keyed by its version) is NEVER carried, and an
    old rule a person decided (approved OR refused) carries NOTHING, not even its AI label, so a refusal is never
    bypassed: the successor waits for a person; both are counted for the owner. No model; no network."""
    out = {"carried": 0, "carried_identical": 0, "carried_heading_restored": 0, "carried_equipment": 0,
           "old_rules_carried": 0, "old_rules_not_carried": 0, "conflicting": 0, "successor_labelled": 0,
           "person_decided_not_carried": 0, "person_decisions_not_carried": 0,
           "version_link_own": 0, "version_link_none": 0}
    held = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "rule_label" not in held:
        return out
    labelled = {r[0]: r[1:] for r in conn.execute(
        "SELECT rule_ref, state, paper_kind, field, reading_json, rule_version_id FROM rule_label"
        " WHERE source = 'requirement'")}
    from . import compiled_rule_report

    _decided: dict[str, bool] = {}

    def decided(version: str | None) -> bool:
        """A PERSON decided this rule-book version (approve or refuse), read through the rule book's own module."""
        if not version:
            return False
        if version not in _decided:
            _decided[version] = bool(compiled_rule_report.book_approval_rows(conn, version))
        return _decided[version]

    # the rules the NEWEST re-chunk of this book superseded (it runs just before this extraction); an older re-chunk's
    # rows belong to an earlier re-extraction and are not read again
    latest_rechunk = conn.execute(
        "SELECT superseded_by_run FROM standard_requirements WHERE standard_document_id = ? AND superseded_by_run LIKE ?"
        " ORDER BY superseded_at DESC LIMIT 1", (document_id, RECHUNK_RUN_PREFIX + "%")).fetchone()
    gone: dict[tuple, list[tuple[str, tuple[str, str]]]] = {}
    for rid, req, src in conn.execute(
            "SELECT id, requirement_text, source_text FROM standard_requirements"
            " WHERE standard_document_id = ? AND superseded_by_run IN (?, ?)",
            (document_id, run_id, latest_rechunk[0] if latest_rechunk else run_id)):
        if rid in labelled:
            (req, req_mark), (src, src_mark) = _carry_text(req), _carry_text(src)
            gone.setdefault((req, src), []).append((rid, (req_mark, src_mark)))
    if not gone:
        return out
    has_section = "chunks" in held
    sources_used: set[str] = set()
    targets: list[tuple[str, list[str], str]] = []
    for rid, req, src, section, page in conn.execute(
            "SELECT r.id, r.requirement_text, r.source_text, "
            + ("c.section" if has_section else "NULL") + ", r.page"
            + " FROM standard_requirements r"
            + (" LEFT JOIN chunks c ON c.id = r.chunk_id" if has_section else "")
            + " WHERE r.standard_document_id = ? AND r.superseded_at IS NULL", (document_id,)):
        how, old = "identical", _carried_from(gone, req, src)
        if not old and section:
            how, old = "heading_restored", _carried_from(gone, f"{section} {req}", f"{section} {src}")
        if not old:
            continue
        if rid in labelled:
            out["successor_labelled"] += 1
            sources_used.update(old)
            continue
        if any(decided(labelled[o][4]) for o in old):
            out["person_decided_not_carried"] += 1  # a person's word on the old rule: the successor waits for a person
            continue
        if len({labelled[o][:4] for o in old}) != 1:
            out["conflicting"] += 1
            continue
        targets.append((rid, sorted(old), how, page, src))
    cols = [r[1] for r in conn.execute("PRAGMA table_info(rule_label)")]
    keep = [c for c in cols if c not in ("rule_ref", "rule_version_id")]

    from . import rule_labels

    bridge = rule_labels.bridge_map(conn)

    def link_for(dst_page, dst_src) -> str | None:
        """The successor's OWN rule-book version (R95): the version whose quote is the successor's own text on its own
        page of this book, found as the labeller finds it (`rule_labels.bridge_map`), never the old rule's link. None
        when there is no such version or the successor has no page: then a person decides it afresh."""
        if dst_page is None:
            return None
        return bridge.get((document_id, dst_page, " ".join(str(dst_src or "").split())))

    has_equipment = "rule_equipment_label" in held
    eq_cols = [r[1] for r in conn.execute("PRAGMA table_info(rule_equipment_label)")] if has_equipment else []
    with conn:
        for dst_id, old, how, dst_page, dst_src in targets:
            src_id = old[0]  # they agree; the first by id is copied
            conn.execute(
                f"INSERT INTO rule_label (rule_ref, rule_version_id, {', '.join(keep)})"
                f" SELECT ?, ?, {', '.join(keep)} FROM rule_label WHERE source = 'requirement' AND rule_ref = ?",
                (dst_id, link := link_for(dst_page, dst_src), src_id))
            out["version_link_own" if link else "version_link_none"] += 1
            out["carried"] += 1
            out[f"carried_{how}"] += 1
            sources_used.update(old)
            if has_equipment and conn.execute(
                "SELECT 1 FROM rule_equipment_label WHERE source = 'requirement' AND rule_ref = ?", (src_id,)
            ).fetchone() and not conn.execute(  # a successor's own equipment label is kept (the table never replaces a row)
                "SELECT 1 FROM rule_equipment_label WHERE source = 'requirement' AND rule_ref = ?", (dst_id,)
            ).fetchone():
                conn.execute(
                    f"INSERT INTO rule_equipment_label (rule_ref, {', '.join(c for c in eq_cols if c != 'rule_ref')})"
                    f" SELECT ?, {', '.join(c for c in eq_cols if c != 'rule_ref')} FROM rule_equipment_label"
                    " WHERE source = 'requirement' AND rule_ref = ?", (dst_id, src_id))
                out["carried_equipment"] += 1
    all_old = [o for ids in gone.values() for o, _ in ids]
    out["old_rules_carried"] = sum(1 for o in all_old if o in sources_used)
    out["old_rules_not_carried"] = sum(1 for o in all_old if o not in sources_used)
    out["person_decisions_not_carried"] = sum(1 for o in all_old if decided(labelled[o][4]))
    return out


def extract_requirements(
    document_id: str, *, allowed_document_ids: frozenset[str],
    actor: dict | None = None, replace: bool = True,
    acknowledge_orphaned_findings: bool = False,
) -> dict:
    """Read one standard's chunks and record every obligation it states.

    B38: with replace=True, a re-extraction that would delete rows review
    findings cite is RECORDED and REFUSED unless
    `acknowledge_orphaned_findings` - see `orphan_guard`.

    EXTRACTION IS A GUESS AND STAYS LABELLED ONE. Every row is written with
    `extraction_method='extracted'` and `confirmed_by` NULL, so nothing here
    can be mistaken for a human's statement. CLAUDE.md rule 4.

    It reads the EXISTING chunks - the ones retrieval already searches - so a
    requirement's citation and a chat answer's citation point at the same
    passage. Chunks are read under the caller's grants like every other read
    in this module.

    `replace` re-runs cleanly, and since #640 DELETES NOTHING. A sentence
    this run produces again keeps its row - same id, so every finding citing
    it still points at the live requirement - and gets this run's provenance.
    An unconfirmed sentence row it no longer produces is marked
    `superseded_at` / `superseded_by_run` and stays: findings that cited it
    still resolve it by id, and no reader of CURRENT requirements lists it.
    CONFIRMED ROWS ARE NEVER SUPERSEDED OR DELETED - a human's decision
    outranks a re-parse. Table cells are `extract_table_values`'s own rows
    and are superseded there, by the same rule.

    `acknowledge_orphaned_findings` is kept for callers; a re-extraction no
    longer orphans anything, so it is not needed.
    """
    submittal_review.ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "document_id")
    chunks = connect().execute(
        "SELECT id, section, page_start, page_end, text, kind FROM chunks" + where +
        " AND document_id = ? AND retrievable = 1 ORDER BY ordinal",
        [*args, document_id],
    ).fetchall()
    # The discipline this standard is classified under, stamped on every
    # requirement it yields. An applicability tag, not a grant: it says what
    # the requirement is ABOUT, and the grant tables still decide who may read
    # it (CLAUDE.md rule 5).
    classification = connect().execute(
        "SELECT discipline, equipment_type, service FROM document_classification"
        " WHERE document_id = ?", (document_id,)).fetchone()
    discipline = classification["discipline"] if classification else None
    # #177 PROVENANCE: the code that reads the clauses and exactly what it
    # read - the stored file's hash plus every chunk's text, in order. See
    # `provenance.py`.
    stored = connect().execute(
        "SELECT sha256 FROM documents WHERE id = ?", (document_id,)).fetchone()
    extractor_version = provenance.code_version(
        "standards", "requirements_3b", "claims")
    inputs = provenance.input_hash(
        stored["sha256"] if stored else None, *(c["text"] for c in chunks))

    run_id, scoper = new_extraction_run_id(), rule_equipment_scope.for_chunks(chunks)
    #: #640 the ACTIVE unconfirmed sentence rows this run may re-produce, by
    #: (clause, sentence). Met again: kept (same id). Not met: superseded.
    reproducible: dict[tuple[str | None, str], str] = {}
    if replace:
        reproducible = {
            (r["clause"], r["requirement_text"]): r["id"]
            for r in connect().execute(
                "SELECT id, clause, requirement_text FROM standard_requirements"
                " WHERE standard_document_id = ? AND " + _SENTENCE_ROWS +
                " AND " + _SUPERSEDABLE + " ORDER BY created_at DESC, id DESC",
                (document_id,))}
    kept: set[str] = set()
    #: #904 the kept rows whose stored reading this run changed: id -> fields.
    reread: dict[str, list[str]] = {}

    written = 0
    low_confidence = 0
    contradicted = 0
    #: (clause, sentence) already written for THIS document. The same clause
    #: repeats across chunks when a page break splits it and both halves carry
    #: the full sentence, which produced 54 of 762 rows (7.1%) that were
    #: byte-identical to another row. A duplicate requirement is not a second
    #: requirement: it double-counts in every total, and an engineer resolving
    #: findings sees the same clause twice with no way to tell which is which.
    #:
    #: Skipped BEFORE the write rather than deleted after, so the count this
    #: function reports is the count of rows that exist.
    seen: set[tuple[str | None, str]] = set()
    # SEEDED WITH THE ROWS THAT SURVIVED `replace`. Only unconfirmed rows are
    # deleted above, so a requirement a human has CONFIRMED is still there -
    # and re-extracting its sentence would write a second, unconfirmed copy
    # beside it. Every re-run would add another, and since every fix to this
    # extractor is delivered by re-running it, a confirmed requirement would
    # accumulate duplicates for as long as the system is maintained.
    #
    # The confirmed row IS that requirement. Finding it here means the sentence
    # is already recorded, by someone whose decision outranks this parse.
    seen.update(
        (r["clause"], r["requirement_text"])
        for r in connect().execute(
            "SELECT clause, requirement_text FROM standard_requirements"
            " WHERE standard_document_id = ? AND superseded_at IS NULL",
            (document_id,))
        if (r["clause"], r["requirement_text"]) not in reproducible)
    # #596 WHERE THE DEFINITIONS SECTION IS. A heading titled "Terms and
    # definitions" opens it; it runs over the chunks filed under that clause
    # (3, 3.1, 3.2.1 ...) and closes at the first chunk filed elsewhere.
    definitions = requirement_quality.SectionRun(
        requirement_quality.is_definitions_heading, clause_number
    )
    references = requirement_quality.SectionRun(
        requirement_quality.is_references_heading, clause_number
    )
    for chunk in chunks:
        in_definitions = definitions.step(chunk["section"])
        if references.step(chunk["section"]):
            continue  # a list of cited documents states no obligation of its own
        if chunker.is_revision_history(chunk["section"]):
            # A record of what changed between revisions states no obligation:
            # "No CSD recommendation is required to conduct retroactive PMI
            # testing" in a Summary of Changes describes a deleted paragraph,
            # and read as a requirement it said the opposite of the standard.
            continue
        clause = clause_number(chunk["section"])
        pages_of_chunk = _page_texts(document_id, chunk)    # #660
        # The running footer is removed BEFORE splitting. After the split it is
        # already inside a sentence, having joined the tail of one page to the
        # head of the next.
        for joined_sentence in claims.split_sentences(strip_page_furniture(chunk["text"])):
            # Some extracted chunks begin under an earlier section but retain
            # later clause headings in their text. Track only an explicit
            # dotted heading and only within this chunk; never inherit context
            # from another chunk or manufacture a clause from a bare number.
            inline_clause = _INLINE_CLAUSE.match(joined_sentence)
            if inline_clause:
                clause = inline_clause.group("clause")
            for sentence in _requirement_parts(joined_sentence):
                mandatory = bool(_MANDATORY.search(sentence))
                if not mandatory and not recommendations.is_recommendation(sentence):
                    continue
                if requirement_quality.is_reference_list_sentence(sentence):
                    continue  # a references list run into one line (order 267.1)
                if len(sentence.split()) < MIN_REQUIREMENT_WORDS:
                    # A heading or a table cell that happens to contain "shall".
                    continue
                key = (clause, sentence)
                if key in seen:
                    continue
                seen.add(key)
                confidence = _confidence(clause, sentence)
                # Phase 3B: the structured shape, parsed deterministically. A
                # sentence with no recognisable limit becomes a `statement`, which
                # is a true description of it rather than a numeric_limit with a
                # null value - a shape that reads as a limit nobody recorded.
                limit = requirements_3b.parse_limit_or_range(sentence)
                # THE SELF-AUDIT. A limit that points the opposite way to its
                # own sentence is the one failure a reviewer cannot catch by
                # checking the citation, because the citation is correct. It
                # is not dropped - dropping it would lose a real obligation
                # and say nothing - it is held below the verification
                # threshold, so it reaches a human as something to confirm
                # rather than the library as a rule to compare against.
                if requirements_3b.contradicts_source(limit, sentence):
                    confidence = min(confidence, CONTRADICTED_CONFIDENCE)
                    contradicted += 1
                exceptions = requirements_3b.parse_exceptions(sentence)
                # #596 a definition, and advice (288.2), state no limit: no number is kept.
                is_definition = in_definitions or requirement_quality.is_defining_sentence(sentence)
                if is_definition or not mandatory:
                    limit = None
                structured = {
                    "requirement_type": (
                        requirements_3b.DEFINITION if is_definition
                        else recommendations.classify(sentence, limit, mandatory)),
                    "condition": requirements_3b.parse_condition(sentence),
                    "exceptions": requirements_3b.encode_exceptions(exceptions),
                    "discipline": discipline,
                    # Descriptive, for a human reading the list. NOT `field` - see
                    # `subject_of`, which explains at length why these two must not
                    # become the same column.
                    "subject": subject_of(sentence),
                    "required_evidence_type": requirements_3b.required_evidence_type(sentence),
                    **(limit or {}),
                }
                category = "prohibition" if _PROHIBITION.search(sentence) else None
                if key in reproducible:
                    # #640 the same requirement, met again: the row stays (same
                    # id, so findings keep resolving) with this run's provenance
                    # - and, #904, with THIS run's reading of it.
                    met_on = sentence_page(chunk, sentence, pages_of_chunk)
                    fields = _reproduced(reproducible[key], chunk, run_id,
                                         extractor_version, inputs, page=met_on,
                                         reading={**structured, "category": category,
                                                  "confidence": confidence})
                    if fields:
                        reread[reproducible[key]] = fields
                    kept.add(reproducible[key])
                    written += 1
                    if confidence < VERIFICATION_THRESHOLD:
                        low_confidence += 1
                    continue
                try:
                    created = create_requirement(
                        standard_document_id=document_id,
                        chunk_id=chunk["id"],
                        structured=structured,
                        # The requirement text IS the verbatim sentence in this
                        # phase. They are separate columns because 3B will
                        # normalise one and must not lose the other - a paraphrase
                        # that replaces its source is a claim with no citation.
                        requirement_text=sentence,
                        source_text=sentence,
                        clause=clause,
                        page=sentence_page(chunk, sentence, pages_of_chunk),
                        extraction_method="extracted",
                        confidence=confidence,
                        category=category,
                        extractor_version=extractor_version,
                        input_hash=inputs,
                        extraction_run_id=run_id,
                    )
                except RequirementError:
                    # A chunk that vanished between the read and the write. Skipped
                    # rather than written without a resolving citation.
                    continue
                scoper.store(created, sentence, clause, chunk)
                written += 1
                if confidence < VERIFICATION_THRESHOLD:
                    low_confidence += 1
    superseded = _supersede(
        document_id, [i for i in reproducible.values() if i not in kept],
        run_id, action="re_extraction")
    carried = carry_labels(connect(), document_id, run_id) if superseded else None
    if carried and carried["carried"]:
        _audit("standard.rule_labels_carried", actor, document_id,
               detail=f"run={run_id} " + " ".join(f"{k}={v}" for k, v in carried.items()))
    fields_changed: dict[str, int] = {}
    for names in reread.values():
        for name in names:
            fields_changed[name] = fields_changed.get(name, 0) + 1
    _audit("standard.requirements_extracted", actor, document_id,
           detail=f"run={run_id} chunks={len(chunks)} requirements={written} "
                  f"kept={len(kept)} superseded={superseded} "
                  f"awaiting_verification={low_confidence} "
                  f"contradicted_source={contradicted} "
                  f"readings_changed={len(reread)}")
    if reread:
        # WHICH rows now read differently, and in what - ids and field names,
        # never the sentence. Findings written against the old reading still
        # cite these ids; this is how someone finds them.
        _audit("standard.requirement_readings_changed", actor, document_id,
               detail=f"run={run_id} rows={len(reread)} fields="
                      + ",".join(f"{k}:{v}" for k, v in sorted(fields_changed.items()))
                      + " ids=" + ",".join(sorted(reread)[:200]))
    return {
        "extraction_run_id": run_id,
        # #640: of `requirements`, how many were the same rows met again, and
        # how many unconfirmed rows this run no longer produced (kept, marked).
        "kept": len(kept),
        # #904: of `kept`, the rows whose stored reading (operator, value,
        # unit, condition, type...) this run changed, and how often each field.
        "readings_changed": len(reread),
        "reading_fields_changed": fields_changed,
        "superseded": superseded,
        # order 14 lane C: AI labels carried from superseded rules to their identical successors (None: nothing superseded)
        "labels_carried": carried,
        "document_id": document_id,
        "chunks_read": len(chunks),
        "requirements": written,
        "awaiting_verification": low_confidence,
        # Reported separately from `awaiting_verification`, which it is a
        # subset of. A run where this is not zero has found the failure class
        # that cost this corpus 129 rows, and folding it into a larger number
        # would hide exactly the thing worth looking at.
        "contradicted_source": contradicted,
    }


def _store_table_cell(document_id: str, parse, label: str, column: str, raw_value: str,
                      structured: dict, stamp: tuple) -> dict | None:
    """One table cell as a requirement; None when the requirement gate refuses it."""
    extractor_version, inputs, run_id = stamp
    try:
        return create_requirement(
            standard_document_id=document_id,
            chunk_id=parse.chunk_id,
            requirement_text=f"{label} - {column}: {raw_value}",
            source_text=f"{label} | {column} | {raw_value}",
            clause=None, page=parse.page,
            extraction_method="extracted",
            # A table cell carries no obligation word, so it is recorded at the
            # verification threshold: a human decides whether this number is a
            # requirement or a reference value. It is never presented as confirmed.
            confidence=0.5,
            structured=structured,
            extractor_version=extractor_version,
            input_hash=inputs,
            extraction_run_id=run_id)
    except RequirementError:
        return None


def extract_table_values(
    document_id: str, *, allowed_document_ids: frozenset[str],
    actor: dict | None = None, replace: bool = True,
) -> dict:
    """Record one requirement per numeric cell of every parsed table.

    TABLES FIRST, because a requirement set built from the sentences and none
    of the tables looks complete and is missing the numbers an engineer checks
    against. A standard states its noise criterion curves, octave band levels
    and permissible exposure durations in tables, not in prose.

    Each row becomes `table_value` requirements: the row label is the subject,
    the column header is the field, the header's parenthesised spelling is the
    unit, and the cell is the value. Every one carries the chunk id and page of
    the table it came from, so it resolves exactly as a sentence-derived
    requirement does.

    AN UNPARSED TABLE PRODUCES NOTHING AND IS COUNTED. It lowers completeness
    rather than passing silently - see `tables.completeness`.

    #640 `replace`: an unconfirmed table cell this run neither wrote nor met
    again is marked superseded (by this run), never deleted - the twin of
    `extract_requirements`, which supersedes only sentence rows. Before #640
    that function's DELETE removed every unconfirmed cell first.
    """
    run_id = new_extraction_run_id()
    touched: set[str] = set()
    submittal_review.ensure_schema()
    parses = tables_mod.parse_document_tables(
        document_id, allowed_document_ids=allowed_document_ids)
    # #177 PROVENANCE, as in `extract_requirements`: the table parser is part
    # of this extractor's code, and the parsed cells are what it read.
    stored = connect().execute(
        "SELECT sha256 FROM documents WHERE id = ?", (document_id,)).fetchone()
    extractor_version = provenance.code_version("standards", "tables", "requirements_3b")
    inputs = provenance.input_hash(
        stored["sha256"] if stored else None,
        *("\x1e".join("\x1f".join(c or "" for c in row) for row in (p.rows or []))
          for p in parses))
    written = 0
    merged = 0
    # #695: where a table's cells go that are NOT recorded, by reason.
    skipped = {"no_row_label": 0, "empty": 0, "not_a_number": 0}
    for parse in parses:
        if not parse.parsed or len(parse.rows) < 2:
            continue
        header = parse.columns
        signature = requirements_3b.table_signature(header)
        for row_index, row in enumerate(parse.rows[1:], start=1):
            label = (row[0] if row else "").strip()
            if not label:
                skipped["no_row_label"] += sum(1 for c in row[1:] if (c or "").strip())
                continue
            for column_index, cell in enumerate(row[1:], start=1):
                if column_index >= len(header):
                    continue
                raw_value = (cell or "").strip()
                # A cell that is not a number is not a value: a repeated label, an empty
                # cell or a footnote marker would invent a requirement out of formatting.
                # A number with its own unit ("50 mm") IS one (#695); every cell skipped is
                # counted by reason. With TABLE_TEXT_CELLS_ENABLED a TEXT cell is recorded
                # with no value (order 271.4 fix B, `table_text_cells`).
                reading = requirements_3b.cell_reading(raw_value)
                span = requirements_3b.cell_range(raw_value) if reading is None else None
                if reading is None and span is None:
                    stored = None
                    if (settings.table_text_cells_enabled
                            and table_cells.is_text_cell(raw_value, label)):
                        stored = _store_table_cell(
                            document_id, parse, label, header[column_index], raw_value,
                            table_cells.text_structured(label, header[column_index], raw_value,
                                                        row_index, signature),
                            (extractor_version, inputs, run_id))
                    if stored is None:
                        skipped["empty" if not raw_value else "not_a_number"] += 1
                        continue
                    touched.add(stored["id"])
                    if stored.get("upserted") == "merged":
                        merged += 1
                    else:
                        written += 1
                    continue
                column = header[column_index]
                stored = _store_table_cell(
                    document_id, parse, label, column, raw_value,
                    table_cells.numeric_structured(label, column, raw_value, reading, span,
                                                   row_index, signature),
                    (extractor_version, inputs, run_id))
                if stored is None:
                    continue
                touched.add(stored["id"])
                if stored.get("upserted") == "merged":
                    merged += 1
                else:
                    written += 1
    superseded = 0
    if replace:
        stale = [r["id"] for r in connect().execute(
            "SELECT id FROM standard_requirements WHERE standard_document_id = ?"
            " AND " + _TABLE_ROWS + " AND " + _SUPERSEDABLE, (document_id,))
            if r["id"] not in touched]
        superseded = _supersede(document_id, stale, run_id,
                                action="re_extraction_tables")
    stats = tables_mod.completeness(parses)
    _audit("standard.table_values_extracted", actor, document_id,
           detail=f"run={run_id} tables={stats['tables_total']} "
                  f"parsed={stats['tables_parsed']} values={written} "
                  f"merged_repeats={merged} superseded={superseded}")
    return {"document_id": document_id, "values": written,
            "merged_repeats": merged, "extraction_run_id": run_id,
            "superseded": superseded, "cells_skipped": skipped, **stats}


def table_report(document_id: str, *,
                 allowed_document_ids: frozenset[str]) -> dict:
    """Every table of a standard, parsed or explicitly unparsed, with the rate.

    The unparsed ones are the point. `parsed_fraction` is the honest measure of
    how much of a standard's tabular content this system actually read, and it
    is None - not 0 - when the standard has no tables at all.
    """
    parses = tables_mod.parse_document_tables(
        document_id, allowed_document_ids=allowed_document_ids)
    return {
        "document_id": document_id,
        "tables": [p.as_api() for p in parses],
        **tables_mod.completeness(parses),
    }


# ------------------------------------------------- verification queue (3B)

def verification_queue(*, allowed_document_ids: frozenset[str],
                       limit: int = 200) -> list[dict]:
    """Requirements awaiting a human, across every standard the caller may read.

    Filtered IN THE QUERY, and the LIMIT is exactly why that matters: dropping
    unauthorised rows in Python after a limit is the leak /api/documents
    already documents.
    """
    submittal_review.ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "r.standard_document_id")
    rows = connect().execute(
        "SELECT r.*, c.page_start AS chunk_page FROM standard_requirements r"
        " LEFT JOIN chunks c ON c.id = r.chunk_id" + where +
        " AND r.confirmed_by IS NULL AND r.superseded_at IS NULL"
        " AND COALESCE(r.requirement_type, '') NOT IN ('definition', 'recommendation')"
        " AND (r.confidence IS NULL OR r.confidence < ?"
        "      OR r.quality_reason IS NOT NULL)"
        " ORDER BY r.confidence, r.created_at LIMIT ?",
        [*args, VERIFICATION_THRESHOLD, limit],
    ).fetchall()
    return [{**dict(r), "needs_verification": True,
             "needs_verification_reason": r["quality_reason"],
             "evidence_pages": _decode_evidence(r["evidence_pages"]),
             "citation_resolves": r["chunk_page"] is not None} for r in rows]


def decide_requirement(
    requirement_id: str, *, decision: str, allowed_document_ids: frozenset[str],
    actor: dict | None = None, edits: dict | None = None,
    acknowledge_orphaned_findings: bool = False,
) -> dict:
    """An engineer's decision on one extracted requirement.

    `decision` is `confirm`, `edit` or `reject`.

    A CORRECTION SETS extraction_method TO 'human'. That is the whole point of
    the column: after this, the row is a person's statement and no longer a
    machine's guess, and nothing downstream may present it as extracted.
    Confirming sets `confirmed_by`/`confirmed_at`, which `needs_verification`
    already reads, so a confirmed row leaves the queue whatever its confidence
    was.

    REJECT DELETES THE ROW. An extraction that is wrong is not evidence of
    anything and leaving it with a flag would put it in front of the next
    reader to judge again. The AUDIT is what survives - the record that
    somebody looked and said no.

    Scoped: a requirement whose standard the caller cannot read is not found,
    and "not found" is the same answer as "not yours".
    """
    submittal_review.ensure_schema()
    if decision not in {"confirm", "edit", "reject"}:
        raise RequirementError(f"unknown decision {decision!r}")
    where, args = _scope_clause(allowed_document_ids, "standard_document_id")
    row = connect().execute(
        "SELECT * FROM standard_requirements" + where + " AND id = ?",
        [*args, requirement_id]).fetchone()
    if row is None:
        raise RequirementError("no requirement with that id")

    conn = connect()
    now = _now()
    if decision == "reject":
        # B38: a rejected row that findings cite would orphan them.
        orphan_guard.check(
            "reject", requirement_where="id = ?", params=(requirement_id,),
            document_id=row["standard_document_id"],
            acknowledge=acknowledge_orphaned_findings, actor=actor)
        with conn:
            conn.execute("DELETE FROM standard_requirements WHERE id = ?",
                         (requirement_id,))
        _audit("standard.requirement_rejected", actor, row["standard_document_id"],
               detail=f"requirement={requirement_id} clause={row['clause']}")
        return {"id": requirement_id, "decision": "reject", "deleted": True}

    fields = {
        "extraction_method": "human",
        "confirmed_by": (actor or {}).get("id"),
        "confirmed_at": now,
        "updated_at": now,
    }
    if decision == "edit":
        for key in ("requirement_text", "clause", "field", "operator", "value",
                    "unit", "raw_value", "raw_unit", "condition",
                    "requirement_type", "discipline"):
            if edits and key in edits:
                fields[key] = edits[key]
        if edits and "exceptions" in edits:
            fields["exceptions"] = requirements_3b.encode_exceptions(
                edits["exceptions"] or [])
    assignments = ", ".join(f"{k} = ?" for k in fields)
    with conn:
        conn.execute(
            f"UPDATE standard_requirements SET {assignments} WHERE id = ?",
            [*fields.values(), requirement_id])
    _audit(f"standard.requirement_{decision}ed", actor,
           row["standard_document_id"],
           detail=f"requirement={requirement_id} clause={row['clause']}")
    updated = connect().execute(
        "SELECT * FROM standard_requirements WHERE id = ?",
        (requirement_id,)).fetchone()
    return {**dict(updated), "decision": decision}


# ------------------------------------------------- background extraction (3B)
#
# ONE WORKER, NOT A SECOND ONE. Master plan section 24 says one
# ingestion/review worker and one heavy job at a time, and section 24's
# priority list puts "background standard reprocessing" LAST. So extraction
# does not get a thread of its own: it is drained by the existing
# `IngestionWorker` only when no document needs work, which is exactly what
# "lowest priority" means on a single worker.
#
# ONE WORKER BY DESIGN IS NO LONGER ONE WORKER BY LUCK (#177). Until then the
# sentence above was the only protection: the queue was read with a plain
# SELECT, and a second worker on the same database ran every job twice. Jobs
# are now claimed atomically (`next_extraction_job`), so a second worker is a
# capacity decision rather than a correctness bug.
#
# The queue is the EXISTING `jobs` table with a new stage, not a new table -
# master plan section 25: "Do not create a new table if an existing table can
# be safely extended." `jobs` already carries document_id, stage, state and
# timestamps, which is the whole shape needed.

EXTRACTION_STAGE = "extract_requirements"


def enqueue_extraction(document_id: str, *, actor: dict | None = None,
                       priority: int | None = None) -> str:
    """Queue a standard for background extraction. Idempotent per document.

    A second request while one is pending returns the pending job rather than
    stacking another: re-extraction replaces the same rows, so running it twice
    concurrently is work nobody asked for on a machine with 16 GB. A job
    waiting out a retry backoff is pending too (#177). A POISONED one is not:
    poison ends the automatic retries, and an operator asking again is exactly
    how that standard gets another chance.

    PRIORITY (#177), decided at the call site that knows who is waiting: the
    admin Extract route passes INTERACTIVE, because a person pressed a button
    and is watching for the result. The ingestion and classification hooks
    queue every standard that lands, which is backfill, and take the default.
    """
    import uuid as _uuid
    from . import job_queue
    if priority is None:
        priority = job_queue.PRIORITY_BACKFILL
    from .config import config_version
    submittal_review.ensure_schema()
    conn = connect()
    job_id = f"job_{_uuid.uuid4().hex[:12]}"
    now = _now()
    # B11: THE CHECK AND THE INSERT UNDER ONE WRITE LOCK. They were two steps,
    # so two concurrent requests both saw nothing pending and queued two jobs.
    with job_queue.immediate(conn):
        existing = conn.execute(
            "SELECT id FROM jobs WHERE document_id = ? AND stage = ?"
            " AND state IN ('queued','running','retrying')", (document_id, EXTRACTION_STAGE)
        ).fetchone()
        if existing is not None:
            return existing["id"]
        # PROVENANCE AT ENQUEUE: which extractor code and which settings this
        # job's output will come from, on the job row itself.
        conn.execute(
            """INSERT INTO jobs (id, document_id, stage, state, started_at,
                                 updated_at, priority, created_by, code_version,
                                 config_version)
               VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?)""",
            (job_id, document_id, EXTRACTION_STAGE, now, now, priority,
             (actor or {}).get("id"),
             provenance.code_version("standards", "tables", "requirements_3b"),
             config_version()))
        job_queue.audit(conn, "job.queued", job_id,
                        actor_user_id=(actor or {}).get("id"),
                        detail=f"stage={EXTRACTION_STAGE}")
    _audit("standard.extraction_queued", actor, document_id, detail=f"job={job_id}")
    return job_id


#: How long an extraction may sit in `running` before it is presumed dead.
#:
#: Extraction is deterministic regex over already-chunked text and takes about
#: a fifth of a second per standard; the whole 272 would finish inside a
#: minute. Fifteen minutes is therefore not a guess at how long the work takes,
#: it is a margin so wide that anything past it cannot be running - while still
#: being short enough that a restart does not leave a queue stalled for a day.
STALE_EXTRACTION_MINUTES = 15


def recover_stale_extraction_jobs(*, older_than_minutes: int = STALE_EXTRACTION_MINUTES) -> int:
    """Put abandoned `running` extractions back in the queue. Returns the count.

    THE ORPHAN NOBODY WOULD EVER SEE. `next_extraction_job` selects `queued`
    and only `queued`, so a job that was `running` when the process died is
    never picked up again - by anything, ever. When this was written there was
    no sweeper, no timeout and no retry anywhere in this codebase; #177 added
    retries for a stage that FAILS, but a process that dies mid-job never
    reaches the failure handler, so this sweep is still the only thing that
    finds it. The standard simply never
    gets extracted, `extraction_job_state` reports `running` forever, and the
    screen shows work in progress that no process is doing.

    That is worse than a failure. A failed job says so and can be retried; this
    one claims to be busy.

    Called at STARTUP, where the fact that makes it safe is available: this
    process has just begun, so nothing it owns is running, and a job still
    marked running belongs to a process that is gone. The age threshold guards
    the other case - a second worker on the same database - by refusing to
    reclaim anything recent enough to plausibly still be alive.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=older_than_minutes)
              ).isoformat(timespec="seconds").replace("+00:00", "Z")
    conn = connect()
    with conn:
        # The dead claimant's name is cleared with its claim: it no longer
        # holds anything, and leaving it would let `run_extraction_job` treat
        # a returning stale caller as the owner.
        cur = conn.execute(
            "UPDATE jobs SET state = 'queued', claimed_by = NULL,"
            " claimed_at = NULL, updated_at = ?"
            " WHERE stage = ? AND state = 'running' AND updated_at < ?",
            (_now(), EXTRACTION_STAGE, cutoff))
        return cur.rowcount


#: A job any worker may take right now: waiting its first turn, or a retry
#: whose backoff has elapsed. One string, used by both claim paths below, so
#: the two cannot disagree about what "claimable" means.
_CLAIMABLE = ("(state = 'queued' OR (state = 'retrying'"
              " AND next_attempt_at IS NOT NULL AND next_attempt_at <= :now))")


def next_extraction_job(worker_id: str | None = None) -> str | None:
    """CLAIM the next extraction and return its document id, or None.

    #177: THIS WAS A PLAIN SELECT, and "ONE WORKER, NOT A SECOND ONE" above
    was the only thing standing between it and duplicated work - two pollers
    both read the same queued row and both ran it (test_job_claiming_race.py
    reproduced that deterministically). It is now ONE conditional UPDATE: the
    row moves to 'running' under this worker's name only if it is still
    claimable at the moment of the write, and RETURNING says whether this
    call is the one that moved it. A worker that got nothing back holds
    nothing, whatever it read before.

    Highest priority first, then oldest - so an extraction an administrator
    asked for runs ahead of the backfill the ingestion hook queued.
    """
    from . import job_queue
    from .config import settings
    me = worker_id or job_queue.worker_id()
    now = _now()
    conn = connect()
    with conn:
        row = conn.execute(
            f"""UPDATE jobs SET state = 'running', claimed_by = :me,
                       claimed_at = :now, updated_at = :now
                WHERE id = (SELECT id FROM jobs WHERE stage = :stage
                              AND {_CLAIMABLE}
                            ORDER BY priority DESC, started_at LIMIT 1)
                  AND {_CLAIMABLE}
                  AND {job_queue.under_limit_sql()}
                RETURNING document_id""",
            {"me": me, "now": now, "stage": EXTRACTION_STAGE,
             "stale": job_queue.stale_cutoff(),
             "limit": settings.job_max_running}).fetchone()
    return row["document_id"] if row else None


def run_extraction_job(document_id: str, worker_id: str | None = None) -> dict:
    """Run one claimed extraction to completion. Called by the worker.

    THE CLAIM IS CHECKED HERE, NOT TRUSTED (#177). The job must be 'running'
    under this worker's name - it came from `next_extraction_job` - or still
    claimable, in which case it is claimed now with the same conditional
    UPDATE. Anything else is somebody else's job and nothing is run: the
    pre-#177 code issued its claiming UPDATE and went on to extract whether or
    not that UPDATE touched a row.

    A FAILURE IS RETRIED, THEN POISONED (#177), via `job_queue.fail`: the
    error is kept on the row either way, and a poisoned job is never picked up
    again on its own.

    THE WORKER HAS NO CALLER AND THEREFORE NO SCOPE, so it reads every document
    id and passes it explicitly. That is the same decision `access.
    unrestricted_scope()` makes and it is named here for the same reason: a
    system actor's breadth must be written down at the point it is taken, never
    defaulted into by omitting an argument. The read paths still require the
    parameter; nothing here relaxes them.
    """
    from . import errors, helper_process, job_queue
    from .config import settings
    me = worker_id or job_queue.worker_id()
    conn = connect()
    now = _now()
    with conn:
        job = conn.execute(
            "SELECT id FROM jobs WHERE document_id = ? AND stage = ?"
            " AND state = 'running' AND claimed_by = ?"
            " ORDER BY started_at DESC LIMIT 1",
            (document_id, EXTRACTION_STAGE, me)).fetchone()
        if job is None:
            job = conn.execute(
                f"""UPDATE jobs SET state = 'running', claimed_by = :me,
                           claimed_at = :now, updated_at = :now
                    WHERE id = (SELECT id FROM jobs WHERE document_id = :doc
                                  AND stage = :stage AND {_CLAIMABLE}
                                ORDER BY started_at DESC LIMIT 1)
                      AND {_CLAIMABLE}
                      AND {job_queue.under_limit_sql()}
                    RETURNING id""",
                {"me": me, "now": now, "doc": document_id,
                 "stage": EXTRACTION_STAGE, "stale": job_queue.stale_cutoff(),
                 "limit": settings.job_max_running}).fetchone()
    if job is None:
        return {"document_id": document_id, "state": "not_claimed",
                "requirements": 0, "table_values": 0}
    job_id = job["id"]
    every_document = frozenset(
        r["id"] for r in conn.execute("SELECT id FROM documents"))
    try:
        # in the reading process, so the pages do not wait for it
        sentences = helper_process.READING.run(
            extract_requirements, document_id, allowed_document_ids=every_document)
        tabular = helper_process.READING.run(
            extract_table_values, document_id, allowed_document_ids=every_document)
    except helper_process.ServerStopping:  # not the standard's failure: back in the queue for the next start
        with conn:
            conn.execute(
                "UPDATE jobs SET state = 'queued', claimed_by = NULL, claimed_at = NULL, updated_at = ?"
                " WHERE id = ? AND state = 'running'", (_now(), job_id))
        return {"document_id": document_id, "state": "queued",
                "requirements": 0, "table_values": 0}
    except Exception as exc:  # noqa: BLE001 - a failed job must not kill the worker
        safe = errors.record_failure(exc, document_id=document_id,
                                     stage=EXTRACTION_STAGE)
        with conn:
            # error_code keeps its pre-#177 meaning (the exception's type
            # name); the redacted message is what #177 adds.
            state = job_queue.fail(conn, job_id, code=type(exc).__name__,
                                   message=safe["message"])
        return {"document_id": document_id, "state": state,
                "requirements": 0, "table_values": 0}
    with conn:
        # The retry count is history and is kept; the error and schedule
        # belonged to attempts that are now superseded by a success.
        conn.execute(
            "UPDATE jobs SET state = 'done', error_code = NULL,"
            " error_message = NULL, next_attempt_at = NULL, updated_at = ?"
            " WHERE id = ?", (_now(), job_id))
        job_queue.audit(conn, "job.done", job_id, detail=f"stage={EXTRACTION_STAGE}")
    return {"document_id": document_id, "state": "done",
            "requirements": sentences.get("requirements", 0),
            "table_values": tabular.get("values", 0)}


def extraction_job_state(document_id: str, *,
                         allowed_document_ids: frozenset[str]) -> dict | None:
    """The state of a standard's extraction job, under the caller's grants."""
    if document_id not in allowed_document_ids:
        return None
    row = connect().execute(
        "SELECT id, state, error_code, started_at, updated_at FROM jobs"
        " WHERE document_id = ? AND stage = ? ORDER BY started_at DESC LIMIT 1",
        (document_id, EXTRACTION_STAGE)).fetchone()
    return dict(row) if row else None


def conflicts(*, allowed_document_ids: frozenset[str]) -> list[dict]:
    """Fields two standards limit differently. SURFACED, NEVER RESOLVED.

    Only over standards the caller may read, so a conflict with a document
    they hold no grant for is not disclosed - and is therefore not shown at
    all, rather than shown with one side missing.
    """
    submittal_review.ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "standard_document_id")
    rows = connect().execute(
        "SELECT * FROM standard_requirements" + where +
        " AND value IS NOT NULL AND field IS NOT NULL"
        " AND superseded_at IS NULL", args).fetchall()
    return requirements_3b.find_conflicts([dict(r) for r in rows])


def list_requirements(
    document_id: str, *, allowed_document_ids: frozenset[str],
) -> list[dict]:
    """One standard's requirements, under the caller's grants.

    Joined to `chunks` so every row carries the page and section it resolves
    to - and so a requirement whose chunk has gone is visible as such rather
    than silently dropped by an inner join.
    """
    submittal_review.ensure_schema()
    where, args = _scope_clause(allowed_document_ids, "r.standard_document_id")
    rows = connect().execute(
        "SELECT r.*, c.page_start AS chunk_page, c.section AS chunk_section"
        " FROM standard_requirements r"
        " LEFT JOIN chunks c ON c.id = r.chunk_id" + where +
        " AND r.standard_document_id = ?"
        # #640: active rows only. A superseded row is kept for the findings
        # that cite it (resolved by id) and is never compared again.
        " AND r.superseded_at IS NULL"
        " ORDER BY r.page, r.clause, r.created_at", [*args, document_id],
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["needs_verification"] = needs_verification(row)
        # #597: WHY, when it is not simply a low confidence.
        item["needs_verification_reason"] = item.get("quality_reason")
        item["evidence_pages"] = _decode_evidence(item.get("evidence_pages"))
        item["citation_resolves"] = row["chunk_page"] is not None
        # Decoded here so no caller has to know it is JSON in one column, and
        # a malformed value reads as "none recorded" rather than raising.
        item["exceptions"] = requirements_3b.decode_exceptions(item.get("exceptions"))
        out.append(item)
    return out


def list_standards(*, allowed_document_ids: frozenset[str],
                   include_superseded: bool = True, asked: str | None = None) -> list[dict]:
    """Every COMPANY_STANDARD the caller may read.

    Filtered IN THE QUERY, on the document id, against the caller's grants -
    `metrics._where`'s rule, and the reason it matters here is that this list
    is paginated by the UI: dropping rows in Python after a LIMIT is the leak
    /api/documents already documents.

    THE ROLE IS A CLASSIFICATION, NOT A GRANT. `document_role` decides what
    appears in the library; `allowed_document_ids` decides what the caller may
    see. The two are ANDed, so the library can only ever be a subset of what
    the caller already holds - intersection, never union (CLAUDE.md rule 5).

    A standard with no requirements yet reports `requirements: 0`. Zero is a
    real answer and the UI must render it as "none extracted", never as
    "none required" and never as readiness.
    """
    # a paper held twice is one row (`document_copies`); the paper `asked` for by its id is there also when it is the copy
    rows_of = document_copies.without_copies(connect(), allowed_document_ids) | (frozenset(allowed_document_ids) & {asked})
    where, args = _scope_clause(rows_of, "d.id")
    sql = (
        "SELECT d.id, d.filename, d.status, d.page_count, d.uploaded_at,"
        "       c.title, c.document_number, c.revision, c.effective_date,"
        "       c.discipline, c.discipline_canonical, c.superseded_by,"
        # #596: a definition is not a requirement, so it is not counted as one.
        "       (SELECT COUNT(*) FROM standard_requirements r"
        "         WHERE r.standard_document_id = d.id"
        "           AND r.superseded_at IS NULL"
        "           AND COALESCE(r.requirement_type, '') NOT IN ('definition', 'recommendation')"
        "       ) AS requirement_count,"
        "       (SELECT COUNT(*) FROM standard_requirements r"
        "         WHERE r.standard_document_id = d.id"
        "           AND r.confirmed_by IS NULL AND r.superseded_at IS NULL"
        "           AND COALESCE(r.requirement_type, '') NOT IN ('definition', 'recommendation')"
        "           AND (r.confidence IS NULL OR r.confidence < ?"
        "                OR r.quality_reason IS NOT NULL)"
        "       ) AS awaiting_verification"
        " FROM documents d"
        " JOIN document_classification c ON c.document_id = d.id" + where +
        " AND c.document_role = ?"
    )
    params: list[object] = [VERIFICATION_THRESHOLD, *args, COMPANY_STANDARD]
    if not include_superseded:
        sql += " AND c.superseded_by IS NULL"
    sql += " ORDER BY c.document_number, c.revision, d.uploaded_at DESC"
    rows = connect().execute(sql, params).fetchall()
    return [{**dict(row), "superseded": row["superseded_by"] is not None}
            for row in rows]


def selectable_standard_ids(*, allowed_document_ids: frozenset[str]) -> frozenset[str]:
    """The standards a review may be run AGAINST.

    THE SUPERSESSION RULE, IN ONE PLACE. A superseded standard is excluded from
    SELECTION and remains fully READABLE and CITABLE - those are different
    questions and this project keeps getting them confused. An engineer must
    still be able to open the revision a submittal was reviewed against last
    year; what must not happen is a new review quietly using it.

    Phase 3B consumes this. It is written here, now, because the rule belongs
    with the data that expresses it rather than with the engine that asks.
    """
    where, args = _scope_clause(allowed_document_ids, "d.id")
    # #620: a standard a non-admin uploaded waits for an administrator's
    # confirmation before a review may use it (`company_standard_confirm`).
    from .company_standard_confirm import held_clause

    held, held_args = held_clause("d.id")
    rows = (
        connect()
        .execute(
            "SELECT d.id FROM documents d"
            " JOIN document_classification c ON c.document_id = d.id"
            + where
            + " AND c.document_role = ? AND c.superseded_by IS NULL AND NOT ("
            + held
            + ")",
            [*args, COMPANY_STANDARD, *held_args],
        )
        .fetchall()
    )
    # a paper held twice is offered once (`document_copies`), and a best practice is guidance: never a rule, whoever uploaded or confirmed it
    return frozenset(row["id"] for row in rows) - frozenset(document_copies.aside(connect())) - evidence_authority.guidance_ids(connect())


def revision_history(document_id: str, *,
                     allowed_document_ids: frozenset[str]) -> list[dict]:
    """Every revision of the same standard NUMBER the caller may read.

    Grouped by `document_number` rather than by a revision chain, because a
    chain built from `superseded_by` alone breaks the moment one link is
    missing - and a missing link is the normal state while a library is being
    populated. The number is what an engineer actually asks by.

    A document with no recorded number has no history to show, and says so by
    returning only itself: inventing a group from the filename would put two
    unrelated standards in one another's history.
    """
    where, args = _scope_clause(allowed_document_ids, "d.id")
    row = connect().execute(
        "SELECT c.document_number FROM documents d"
        " JOIN document_classification c ON c.document_id = d.id" + where +
        " AND d.id = ?", [*args, document_id],
    ).fetchone()
    if row is None:
        # Not readable, or not there. The same answer for both.
        return []
    number = row["document_number"]
    if not number:
        return [r for r in list_standards(allowed_document_ids=allowed_document_ids, asked=document_id)
                if r["id"] == document_id]
    return [
        r for r in list_standards(allowed_document_ids=allowed_document_ids, asked=document_id)
        if r["document_number"] == number
    ]


def supersede(document_id: str, superseded_by: str | None, *,
              allowed_document_ids: frozenset[str],
              actor: dict | None = None) -> dict:
    """Mark a standard as replaced - or clear the mark when `superseded_by` is
    None.

    BOTH DOCUMENTS MUST BE READABLE BY THE CALLER. Writing a superseding id the
    caller cannot read would let them learn that a document exists by pointing
    at it, and would put an unresolvable id in front of every later reader.

    AUDITED, because it changes which standards a review will select. The audit
    row carries the two ids and nothing else.

    A standard cannot supersede itself: the result would be a document excluded
    from selection with no replacement, which reads as an error nobody can fix.
    """
    submittal_review.ensure_schema()
    if superseded_by is not None:
        if superseded_by == document_id:
            raise RequirementError("a standard cannot supersede itself")
        if superseded_by not in allowed_document_ids:
            raise RequirementError("no document with that id")
    if document_id not in allowed_document_ids:
        raise RequirementError("no document with that id")

    conn = connect()
    with conn:
        updated = conn.execute(
            "UPDATE document_classification SET superseded_by = ?"
            " WHERE document_id = ?", (superseded_by, document_id)).rowcount
    if not updated:
        raise RequirementError("that document has no classification to update")
    _audit("standard.superseded" if superseded_by else "standard.supersession_cleared",
           actor, document_id, detail=f"superseded_by={superseded_by}")
    return {"document_id": document_id, "superseded_by": superseded_by}


#: A standard whose non-blank clause values are fewer than this share distinct
#: (with at least `PARAGRAPH_IDS_MIN` of them) does not carry paragraph ids:
#: its "clauses" are numbers read from its tables. Measured on the library
#: copy (2026-10-10): ASME VIII Div 1 0.6% (3,456 clause values, 21 distinct),
#: one other standard 2.6%, every other standard 15% or more (median 59%).
PARAGRAPH_IDS_MIN_DISTINCT_SHARE = 0.05
PARAGRAPH_IDS_MIN = 20


def paragraph_ids_known(standard_ids: list[str] | set[str]) -> dict[str, bool]:
    """{standard id: whether its requirements' clause values are paragraph
    ids}. False when they are table numbers (audit A-761b): a CRS then says
    "paragraph not identified" instead of printing "cl. 0.3". A standard with
    too few clause values to tell is trusted (True), as before."""
    ids = sorted({i for i in standard_ids if i})
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    rows = connect().execute(
        "SELECT standard_document_id, count(*) AS n, count(DISTINCT clause) AS k"
        " FROM standard_requirements WHERE standard_document_id IN (%s)"
        " AND superseded_at IS NULL AND clause IS NOT NULL AND trim(clause) != ''"
        " GROUP BY standard_document_id" % marks, ids).fetchall()
    out = {i: True for i in ids}
    for r in rows:
        if r["n"] >= PARAGRAPH_IDS_MIN and r["k"] / r["n"] < PARAGRAPH_IDS_MIN_DISTINCT_SHARE:
            out[r["standard_document_id"]] = False
    return out
