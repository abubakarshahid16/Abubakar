"""What a document IS. Never who may read it.

THE SEPARATION, stated once here and enforced by
tests/test_classification_independence.py rather than by anybody's care:
`disciplines` and `document_role_access` decide WHO MAY READ a document; this
module decides WHAT IT IS ABOUT. Nothing here reads, writes or references an
access table. A classification filter may only ever NARROW what a caller
already may read - intersection, never union - and `narrow_to_scope` below is
the only place that arithmetic happens.

It matters because the two look alike. `document_classification.discipline`
holds the same strings a discipline ROLE holds: "Process (AXENS)" is both a
column value here and the name of a role people are granted. A foreign key
between them would look like normalisation and would mean that reclassifying a
document silently regranted it.

THREE AXES, and each was chosen by measurement against the client's register
rather than designed:

  type        Document | Drawing | LicensorFinalBEP    (register column 1)
  discipline  24 values, vendor INSIDE the label exactly as the register
              writes it - "Process (AXENS)"            (register column 2)
  subject     ~25 systems, 6 facilities, plus "Project-wide"      (derived)

WHY SUBJECT IS THE COMPARISON AXIS AND DISCIPLINE IS NOT. Measured on 1,354
titles: subject terms cover 82% of them, and a subject spans 5.5 disciplines
on average with 18 of 22 systems spanning three or more. A discipline says who
WROTE a document; a subject says what it is ABOUT. Comparison happens along
subject, so filtering by discipline would slice a comparison set along the
wrong axis and silently drop the documents that make it a comparison.

WHAT WAS REJECTED, BY MEASUREMENT, and is deliberately not built here:

  * vendor as its own axis - already inside the discipline label, and
    splitting it would create two sources of truth for one field;
  * equipment tag as the linking key - only 16% of titles carry one, most of
    those are building codes, and it averages 1.7 documents per tag, so it
    links almost nothing;
  * document class as a filter - 88% derivable but nobody searches by it, so
    it is recorded and shown as a chip and is not a filter axis.

A SUGGESTION IS NOT A CLASSIFICATION. Nothing in this module auto-confirms.
`confirmed_by` stays NULL until an administrator says otherwise, because a
wrong classification misroutes searches for everyone rather than only for the
person who set it.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import get_args

from . import access, claude_auto_approve, merged_split
from . import numparse
from . import schemas
from . import disciplines as disciplines_mod
from .db import connect
from .shared_helpers import json_object as _load_evidence

import logging

_log = logging.getLogger(__name__)

# ------------------------------------------------------------------- types

#: The register's own three. Not a database CHECK constraint - the importer
#: refuses a fourth value by name, which reads better than an IntegrityError,
#: and a future revision that legitimately adds one should fail where a human
#: is reading output rather than inside SQLite.
DOC_TYPES: tuple[str, ...] = ("Document", "Drawing", "LicensorFinalBEP")

#: The explicit subject for documents that apply to everything. 18% of the
#: register - philosophies, design criteria, overall block diagrams - and
#: exactly what gap analysis should hold as baselines.
PROJECT_WIDE = "Project-wide"

#: Which tier produced a value. Recorded per row so a reader can tell a
#: client-authoritative classification from a filename pattern match, and kept
#: after confirmation: an admin confirming what the register already said is
#: a different fact from an admin confirming a guess.
SOURCE_REGISTER = "register"
SOURCE_PATTERN = "pattern"
SOURCE_NONE = "none"

#: Document class patterns, longest-first so "SCOPE OF WORK" is not matched as
#: "WORK" and "PLOT PLAN" is not matched as "PLAN". Chip only.
DOC_CLASS_PATTERNS: tuple[tuple[str, str], ...] = (
    ("SCOPE OF WORK", r"\bscope\s+of\s+work\b"),
    ("PLOT PLAN", r"\bplot\s+plan\b"),
    ("SPECIFICATION", r"\bspecification\b|\bspec\b"),
    ("PHILOSOPHY", r"\bphilosoph(?:y|ies)\b"),
    ("CALCULATION", r"\bcalculation(?:s)?\b"),
    ("DATASHEET", r"\bdata\s?sheet(?:s)?\b"),
    # Matched against the NORMALISED text, where "&" has already become a
    # space - so the register's "P&ID" arrives as "p id" and a filename's
    # "PID" as "pid". Both spellings are listed rather than relying on one.
    ("P&ID", r"\bp\s?&?\s?id(?:s)?\b|\bpids?\b|\bpiping\s+and\s+instrument"),
    ("SLD", r"\bsld\b|\bsingle\s+line\s+diagram\b"),
    ("REPORT", r"\breport\b"),
)

#: The classes that mean "this applies to the whole project". Used only when a
#: register row matched and no subject term was found - see `suggest`.
PROJECT_WIDE_CLASSES: frozenset[str] = frozenset({"PHILOSOPHY"})
PROJECT_WIDE_WORDS = re.compile(
    r"\bphilosoph(?:y|ies)\b|\bdesign\s+basis\b|\bdesign\s+criteria\b"
    r"|\bbasis\s+of\s+design\b|\boverall\b", re.I)


@dataclass(frozen=True)
class Suggestion:
    """What the system thinks a document is, and where each field came from.

    Every field is nullable and a NULL is a real answer: nothing matched and
    nothing was guessed. A discipline inferred from one word in a filename is
    worse than no discipline, because it routes searches confidently to the
    wrong place and nobody discovers it by reading the value.
    """

    doc_type: str | None = None
    discipline: str | None = None
    doc_class: str | None = None
    register_id: str | None = None
    subject_ids: tuple[str, ...] = ()
    #: field name -> SOURCE_*. Per FIELD, not per suggestion: a title can match
    #: the register for its discipline while its subjects come from the
    #: vocabulary, and collapsing that to one label would lose which half is
    #: the client's own.
    source: dict = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return (self.doc_type is None and self.discipline is None
                and self.doc_class is None and not self.subject_ids)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# --------------------------------------------------------------- normalising

_PUNCT = re.compile(r"[^\w\s]+")
_SPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    """Case, punctuation and whitespace ONLY. NEVER meaning.

    A register title and an uploaded filename differ in punctuation and
    capitalisation constantly - "Hot Oil System P&ID" against
    "hot-oil-system-pid.pdf" - and matching those is the point. What this must
    never do is stem, synonym-map or drop words: "firewater pump" and
    "firewater pumps" are the same document and "firewater header" is not, and
    a normaliser that cannot tell those apart would attach the client's
    authoritative type and discipline to the wrong deliverable.
    """
    stripped = re.sub(r"\.[A-Za-z0-9]{1,8}$", "", str(text or ""))
    return _SPACE.sub(" ", _PUNCT.sub(" ", stripped.lower())).strip()


def normalise_tight(text: str) -> str:
    """`normalise` with the separators removed as well as replaced.

    WHY A SECOND FORM. `normalise` turns punctuation into a SPACE, which is
    right for finding a term inside a title - but it splits "P&ID" into
    "p id", and a filename writing the same thing as "PID" then does not
    match the register's "P&ID". Measured on this project's own naming: the
    register writes "Hot Oil System P&ID" and uploads arrive as
    "HOT-OIL-SYSTEM-PID.pdf".

    Still case, punctuation and whitespace ONLY - nothing here touches
    meaning. Used for WHOLE-TITLE EQUALITY and never for substring search,
    because a tight form makes substrings dangerous: "meg" is inside "omega",
    so matching subjects this way would attach a MEG subject to a document
    about omega values.
    """
    return re.sub(r"[^a-z0-9]+", "", normalise(text))


# ------------------------------------------------------ the register lookup

def register_revision() -> str | None:
    """The newest imported revision, or None when no register is loaded.

    None is load-bearing: the coverage route reports `in_register: null`
    rather than a zero, so the frontend cannot compute a percentage against a
    denominator it was never handed.
    """
    row = connect().execute(
        "SELECT register_revision FROM deliverables_register"
        " ORDER BY imported_at DESC, register_revision DESC LIMIT 1").fetchone()
    return row[0] if row else None


def match_register(title: str, revision: str | None) -> dict | None:
    """The register row this title IS, or None.

    AUTHORITATIVE WHEN IT HITS. The register is the client's official list of
    deliverables, so a matched row's type and discipline are the client's own
    answer and not this system's guess. That is why tier 1 beats every pattern
    below it: a filename pattern is evidence, and the register is a fact.

    Matched on the normalised title and nothing else. No fuzzy distance, no
    partial credit: a near-miss would attach the wrong deliverable's official
    discipline to a document, which is worse than leaving it NULL.
    """
    if revision is None:
        return None
    key = normalise(title)
    tight = normalise_tight(title)
    if not key:
        return None
    for row in connect().execute(
            "SELECT id, doc_type, discipline, vendor, title FROM"
            " deliverables_register WHERE register_revision = ?", (revision,)):
        # Either normalisation, and both are whole-string equality. The tight
        # form is what lets "HOT-OIL-SYSTEM-PID.pdf" match "Hot Oil System
        # P&ID"; it is safe here precisely because it compares complete titles
        # rather than searching for a substring.
        if normalise(row["title"]) == key or normalise_tight(row["title"]) == tight:
            return dict(row)
    return None


#: The subject vocabulary named by the Claude app from documents' own text (`library_classify`), kept apart from a register's
#: revision: with no register imported (the root cause of an empty `document_subjects`), this is the only vocabulary there is.
AI_SUBJECTS_REVISION = "ai-named"


def ai_subjects_for(scope) -> list[dict]:
    """The AI-named subjects that name at least one document `scope` may read. A subject's name is copied from a document's
    text, so a caller sees only the names of documents they may open (rule 5: never wider than the caller's own reading)."""
    if scope is None:
        return []
    rows = connect().execute(
        "SELECT DISTINCT s.id, s.name, s.kind, ds.document_id FROM subjects s"
        " JOIN document_subjects ds ON ds.subject_id = s.id WHERE s.register_revision = ?"
        " ORDER BY s.kind, s.name", (AI_SUBJECTS_REVISION,)).fetchall()
    out: dict[str, dict] = {}
    for r in rows:
        if r["id"] not in out and scope.may_read(r["document_id"]):
            out[r["id"]] = {"id": r["id"], "name": r["name"], "kind": r["kind"]}
    return list(out.values())


def subjects_for_revision(revision: str | None) -> list[dict]:
    if revision is None:
        return []
    return [dict(r) for r in connect().execute(
        "SELECT id, name, kind FROM subjects WHERE register_revision = ?"
        " ORDER BY kind, name", (revision,))]


def match_subjects(text: str, revision: str | None) -> list[str]:
    """Subject ids whose name appears in the text. Zero or more.

    MANY, NOT ONE. A firewater layout for the substation has two subjects, and
    picking the "best" would lose the link that makes comparison work - the
    document would appear under one and vanish from the other, with the reader
    given no sign that the set they are comparing is incomplete.

    Matched on word boundaries over the normalised text, so "MEG" does not fire
    inside "omega" and "diesel" does not fire inside "diesels" - the latter
    would be a miss, not a false hit, which is the safer direction here.
    """
    if revision is None:
        return []
    haystack = f" {normalise(text)} "
    found: list[str] = []
    for row in subjects_for_revision(revision):
        if row["kind"] == "project_wide":
            continue          # never matched by text; see `suggest`
        needle = f" {normalise(row['name'])} "
        if needle in haystack and row["id"] not in found:
            found.append(row["id"])
    return found


#: A P&ID's own title block: the phrase alone on a short line (a form that
#: only cites "P&ID <number>" in a reference field never has this). Bounded
#: repeats, no overlapping whitespace runs; the text read is capped.
_PID_TITLE_LINE = re.compile(
    r"^[ \t]{0,8}(?:[A-Za-z0-9.\-]{1,20}[ \t]){0,3}"
    r"(?:piping[ \t]{1,3}(?:and|&)[ \t]{1,3}instrument\w{0,6}[ \t]{1,3}diagram"
    r"|p[ \t]?&[ \t]?id)"
    r"(?:[ \t][A-Za-z0-9.\-]{1,20}){0,3}[ \t]{0,8}$", re.I | re.M)
_PID_LINE_NO = re.compile(r"\b\d{1,2}\"?-[A-Z]{1,4}-\d{3,5}\b")
_BODY_CAP = 6000
_PID_PATTERN = dict(DOC_CLASS_PATTERNS)["P&ID"]


def name_says_pid(filename: str) -> bool:
    return bool(re.search(_PID_PATTERN, normalise(filename), re.I))


def body_reads_as_pid_drawing(body: str) -> bool:
    """True only when the first page's text is shaped like a P&ID: its own
    title line AND at least three line numbers (a form or letter that cites a
    P&ID in a reference field has neither, or at most one). Chip evidence only."""
    head = str(body or "")[:_BODY_CAP]
    return bool(_PID_TITLE_LINE.search(head)) and len(_PID_LINE_NO.findall(head)) >= 3


def match_doc_class(text: str, *, pid_from_body: bool = True) -> str | None:
    """The document class, for the CHIP ONLY. Longest pattern first.

    `pid_from_body=False` skips the P&ID label (the caller found it only in
    body text that is not a drawing's title block)."""
    lowered = normalise(text)
    for label, pattern in DOC_CLASS_PATTERNS:
        if label == "P&ID" and not pid_from_body:
            continue
        if re.search(pattern, lowered, re.I):
            return label
    return None


def project_wide_id(revision: str | None) -> str | None:
    if revision is None:
        return None
    row = connect().execute(
        "SELECT id FROM subjects WHERE register_revision = ? AND"
        " kind = 'project_wide' LIMIT 1", (revision,)).fetchone()
    return row[0] if row else None


# ------------------------------------------------------------- the suggestion

def suggest(filename: str, first_page_text: str,
            register_revision: str | None) -> Suggestion:
    """Three tiers, in order, and a NULL rather than a guess.

    TIER 1 - the title matches a register row. `doc_type` and `discipline`
    come from the CLIENT'S OWN ROW and are authoritative: the register is the
    official deliverables list, so a hit here is a fact rather than an
    inference, and it beats every pattern below.

    TIER 2 - the title and first page are matched against the derived subject
    vocabulary, giving zero or more subjects, and against the class patterns,
    giving a chip. Evidence, not authority: it never produces a discipline,
    because a discipline guessed from one word in a filename routes searches
    confidently to the wrong place.

    TIER 3 - nothing matched. Every field NULL. This is a real answer and the
    needs-classification queue is built from it.

    THE ONE INFERENCE, and its guard rails: if a register row matched, no
    subject term was found, AND the document reads as a philosophy, design
    basis, design criteria or an "overall" drawing, then "Project-wide" is
    suggested. All three conditions, because that combination is what the
    register's 18% project-wide group looks like. Without a register hit it
    would be a guess; with a subject term found it would be wrong; with
    neither condition it stays empty rather than becoming a wrong baseline -
    and a wrong Project-wide is expensive, because gap analysis holds those as
    the documents everything else is compared against.
    """
    title_text = str(filename or "")
    body = str(first_page_text or "")
    both = f"{title_text}\n{body}"

    source: dict = {}
    row = match_register(title_text, register_revision)

    doc_type = discipline = register_id = None
    if row is not None:
        doc_type = row["doc_type"]
        discipline = row["discipline"]
        register_id = row["id"]
        source["doc_type"] = SOURCE_REGISTER
        source["discipline"] = SOURCE_REGISTER

    # A P&ID is named by its file name, or its first page is shaped like one.
    # A technical query / CFC form that only cites a P&ID is not a P&ID.
    pid_ok = name_says_pid(title_text) or body_reads_as_pid_drawing(body)
    doc_class = match_doc_class(both, pid_from_body=pid_ok)
    if doc_class is not None:
        source["doc_class"] = SOURCE_PATTERN

    subject_ids = match_subjects(both, register_revision)
    if subject_ids:
        source["subjects"] = SOURCE_PATTERN
    elif row is not None and (
            doc_class in PROJECT_WIDE_CLASSES
            or PROJECT_WIDE_WORDS.search(both)):
        wide = project_wide_id(register_revision)
        if wide is not None:
            subject_ids = [wide]
            source["subjects"] = SOURCE_REGISTER

    if not source:
        source = {"doc_type": SOURCE_NONE, "discipline": SOURCE_NONE}

    return Suggestion(
        doc_type=doc_type, discipline=discipline, doc_class=doc_class,
        register_id=register_id, subject_ids=tuple(subject_ids), source=source,
    )


# ------------------------------------------------------ equipment type (B9)
#
# WHY TIER 1 NEVER REACHES `equipment_type`. `match_register` above requires a
# loaded `deliverables_register`; on this corpus that table has zero rows, so
# `suggest()` is legitimately always Tier 3 for every document uploaded so
# far - not a bug, an empty register. `equipment_type` is not a register
# column anyway (see the module docstring's THREE AXES): it is submittal-
# review metadata, set only by an administrator through `confirm()` until
# now. This section is the automated, evidence-based alternative, scoped to
# CONTRACTOR_SUBMITTAL documents only - a company standard has no equipment.
#
# EVIDENCE, NOT INFERENCE. Every pattern below is a phrase measured on the
# real submittal corpus's own page text (a centrifugal-pump datasheet, a PSV
# datasheet, a pressure-vessel datasheet - see the classifier's caller for
# which documents). No pattern here is a generic guess: each one is the exact
# wording those documents use to name themselves. A document whose text
# carries none of them gets NULL, never a default.

#: Bumped whenever the pattern list or matching logic changes, so a stored
#: `equipment_type_evidence.classifier_version` tells a reader whether a row
#: was produced by the version currently running.
#: v2 (#183): the title block is read from page text before the chunks.
#: v3 (#897): a title naming one type of the equipment vocabulary is read.
EQUIPMENT_TYPE_CLASSIFIER_VERSION = "equipment-type-v3"
#: What a title read from the vocabulary scores: the generic pattern's level.
_VOCABULARY_TITLE_CONFIDENCE = 0.75

#: Matched directly against a CHUNK'S OWN TEXT (not `normalise`d - the quote
#: stored alongside a hit is exactly what matched, and lower-casing it first
#: would make "exact quoted text" a lie). Case-insensitive, whitespace-
#: tolerant. ORDER IS PRIORITY: checked top to bottom, first pattern with any
#: hit anywhere in the document wins - "Pressure Safety Valve" is checked
#: before the generic "Pump" pattern so a PSV sheet that happens to mention a
#: pump elsewhere is never mislabelled. Titles only (#897): what these miss,
#: `suggest_equipment_type_from_title` reads from the equipment vocabulary.
_EQUIPMENT_TYPE_PATTERNS: tuple[tuple[str, "re.Pattern[str]", float], ...] = (
    ("Pressure Safety Valve",
     re.compile(r"pressure\s+safety\s+valves?(?:\s*\(\s*psvs?\s*\))?|\bpsvs?\b", re.I),
     0.85),
    ("Centrifugal Pump", re.compile(r"centrifugal\s+pumps?", re.I), 0.85),
    ("Pump", re.compile(r"pumps?\s+data\s*sheet", re.I), 0.75),
    # 2026-09-27: two categories `datasheet_checks.json`'s mandatory table
    # names but the classifier never recognised - measured the same way as
    # the patterns above, the exact wording a real cover sheet uses to name
    # itself, never a generic word alone (a "compressor" mentioned in a
    # pump sheet's utility air supply is not a compressor datasheet).
    ("Centrifugal Compressor", re.compile(r"centrifugal\s+compressors?", re.I), 0.85),
    ("Reciprocating Compressor", re.compile(r"reciprocating\s+compressors?", re.I), 0.85),
    ("Compressor", re.compile(r"compressors?\s+data\s*sheet", re.I), 0.75),
    ("Heat Exchanger",
     re.compile(r"heat\s+exchangers?|shell\s*(?:-|and)?\s*(?:-|and)?\s*tube\s+exchangers?", re.I),
     0.8),
    ("Pressure Vessel", re.compile(r"pressure\s+vessels?", re.I), 0.8),
)

#: Every `equipment_type` value the patterns above can write - the labels the
#: mandatory-fields table of datasheet_checks must resolve (a test enumerates
#: this tuple so a new label that falls through to the generic list fails
#: loudly instead of silently checking less). A title read from the equipment
#: vocabulary (#897) is title-cased and gets the generic list unless named there.
EQUIPMENT_TYPE_LABELS: tuple[str, ...] = tuple(
    label for label, _pattern, _confidence in _EQUIPMENT_TYPE_PATTERNS)


@dataclass(frozen=True)
class EquipmentTypeEvidence:
    """What was matched, where, and how sure the classifier is.

    Every field here is what CLAUDE.md rule 4 requires of a claim: a page it
    can be checked against, the exact text that produced it, which method
    produced it, and a confidence that is never "high" (capped at 0.85 below
    by `_EQUIPMENT_TYPE_PATTERNS`).
    """

    equipment_type: str
    page: int | None
    quote: str
    method: str
    confidence: float
    classifier_version: str
    classified_at: str

    def as_dict(self) -> dict:
        return {"page": self.page, "quote": self.quote, "method": self.method,
                "confidence": self.confidence, "classifier_version": self.classifier_version,
                "classified_at": self.classified_at}


def suggest_equipment_type(chunks: Sequence[dict]) -> EquipmentTypeEvidence | None:
    """The equipment type a submittal's OWN TEXT names, or None.

    `chunks` is a sequence of `{"page_start": int, "ordinal": int, "text":
    str}` - exactly the shape a `SELECT page_start, ordinal, text FROM
    chunks` row gives when read with `sqlite3.Row` and `dict()`. Sorted here
    by page then ordinal so "first hit wins" means the earliest occurrence in
    reading order, not the order SQLite happened to return rows in.

    NEVER GUESSES. A document whose chunks carry none of
    `_EQUIPMENT_TYPE_PATTERNS` returns None, and the caller leaves
    `equipment_type` exactly as it was - NULL if it had no value, because an
    unmatched document is a real answer and not a prompt to invent one.
    """
    ordered = sorted(
        chunks, key=lambda c: (c.get("page_start") or 0, c.get("ordinal") or 0))
    for label, pattern, base_confidence in _EQUIPMENT_TYPE_PATTERNS:
        for chunk in ordered:
            text = chunk.get("text") or ""
            match = pattern.search(text)
            if match is None:
                continue
            page = chunk.get("page_start")
            # ON PAGE 1, this is almost always the title block - where a human
            # reads what a datasheet is for. Deeper in the document (the
            # pressure-vessel phrase, carried mainly in welding and inspection
            # clauses) it is evidence from the BODY, recorded and scored as
            # such rather than claimed to be a title match it is not.
            is_title = (page or 0) <= 1
            method = "title_phrase_match" if is_title else "body_phrase_match"
            confidence = base_confidence if is_title else round(
                max(0.5, base_confidence - 0.1), 2)
            quote = _SPACE.sub(" ", match.group(0)).strip()
            return EquipmentTypeEvidence(
                equipment_type=label, page=page, quote=quote, method=method,
                confidence=confidence,
                classifier_version=EQUIPMENT_TYPE_CLASSIFIER_VERSION,
                classified_at=_now())
    return None


def title_block_lines(pages: Sequence[dict]) -> list[tuple[int, str]]:
    """`(page, line)` for the lines a datasheet uses to NAME ITSELF (#183).

    WHY NOT THE CHUNKS. Measured on the regression datasheets: a short
    datasheet repeats its title block at the top of every page, so the
    chunker's running-line stripping (`chunker.detect_running_lines`, meant
    for a book's page headers) removes it from EVERY page, page 1 included -
    and what survives on the PSV sheet's page 1 then fails the quality gate.
    The classifier read retrievable chunks only, so it took its evidence from
    a later page's body, or never saw "CENTRIFUGAL PUMP DATA SHEET" at all.

    WHAT COUNTS AS THE TITLE BLOCK, using the chunker's own definition of a
    page edge (`running_line_scan_lines`) so the two never disagree:
      - the edge lines (top and bottom) of the FIRST page;
      - every running line - repeated at the edge of many pages - at its
        first occurrence, which is the title block the sheet reprints.
    Never the middle of a page: a body sentence naming other equipment is not
    the document naming itself. From `pages` (line-shaped, exact page), never
    `page_ocr`: recognised text nobody checked does not name a document.

    The chunker is untouched, so a STANDARD's cover page stays exactly as
    excluded as it was.
    """
    from .chunker import detect_running_lines, normalise_line
    from .config import settings

    texts = [(p["page_no"], p.get("text") or "") for p in
             sorted(pages, key=lambda p: p["page_no"])]
    if not texts:
        return []
    running = detect_running_lines(texts)
    n = settings.running_line_scan_lines
    first_page = texts[0][0]
    out: list[tuple[int, str]] = []
    seen: set[str] = set()
    for page_no, text in texts:
        lines = [line for line in text.splitlines() if line.strip()]
        edge = lines[:n] + lines[-n:] if len(lines) > 2 * n else lines
        for line in edge:
            norm = normalise_line(line)
            if page_no == first_page or (norm in running and norm not in seen):
                out.append((page_no, line.strip()))
                seen.add(norm)
    return out


def suggest_equipment_type_from_title(lines: Sequence[tuple[int, str]]
                                      ) -> EquipmentTypeEvidence | None:
    """The equipment type the title block names: `_EQUIPMENT_TYPE_PATTERNS` in
    priority order (their exact cover-sheet wording and labels), else the ONE
    type of the equipment vocabulary the title names (#897,
    `subject_scope.title_equipment`); none, or two, stays unknown."""
    from . import subject_scope
    found = next(((label, page, match.group(0), confidence)
                  for label, pattern, confidence in _EQUIPMENT_TYPE_PATTERNS
                  for page, line in lines if (match := pattern.search(line))), None)
    if found is None and (named := subject_scope.title_equipment(lines, subject_scope.vocabulary())):
        found = (named[0].title(), named[1], named[2], _VOCABULARY_TITLE_CONFIDENCE)
    if found is None:
        return None
    return EquipmentTypeEvidence(
        equipment_type=found[0], page=found[1], quote=_SPACE.sub(" ", found[2]).strip(),
        method="title_phrase_match", confidence=found[3],
        classifier_version=EQUIPMENT_TYPE_CLASSIFIER_VERSION, classified_at=_now())


def _audit_equipment_type_change(document_id: str, *, old_value: str | None,
                                 evidence: EquipmentTypeEvidence, classified_by: str) -> None:
    """One row in `audit_events` per RECLASSIFICATION, never silently dropped.

    RESPONSE-SAFE DETAIL ONLY, the same rule `applicability._audit` and the
    `audit_events` schema comment both state: the old and new EQUIPMENT TYPE
    LABELS (a short controlled word like "Pump" or "Pressure Vessel", not a
    sentence from the document), the method and the confidence. Never the
    quote and never the page - those are excerpts of the document's own text,
    and the audit log is "the one table most likely to be exported" (schema
    comment on `audit_events.detail`).

    Swallows its own failure for the same reason every other write in this
    module that touches a side table does: an unwritable audit log must not
    turn an otherwise-successful classification into a failed ingest.
    """
    try:
        conn = connect()
        with conn:
            conn.execute(
                """INSERT INTO audit_events
                       (at, actor_user_id, actor_username, action,
                        resource_type, resource_id, outcome, detail)
                   VALUES (?, NULL, ?, 'equipment_type_reclassified',
                           'document_classification', ?, 'ok', ?)""",
                (_now(), classified_by, document_id,
                 json.dumps({
                     "field": "equipment_type", "old": old_value,
                     "new": evidence.equipment_type, "method": evidence.method,
                     "confidence": evidence.confidence,
                     "classifier_version": evidence.classifier_version,
                 })))
    except Exception as exc:  # noqa: BLE001 - see docstring
        _log.warning("the equipment-type audit event for %s was not written (%s)",
                     document_id, type(exc).__name__)


def _record_kind_first(document_id: str) -> bool:
    """#1474: with the switch on, record the kind of a CONTRACTOR_SUBMITTAL
    first (a failure never blocks the equipment type) and say the switch is on.
    Other roles (standards included) are left alone here."""
    from .config import settings

    if not settings.document_kind_enabled:
        return False
    try:
        role = (
            connect()
            .execute(
                "SELECT document_role FROM document_classification"
                " WHERE document_id = ?",
                (document_id,),
            )
            .fetchone()
        )
        if role is not None and role["document_role"] == "CONTRACTOR_SUBMITTAL":
            classify_document_kind(document_id)
    except Exception as exc:  # noqa: BLE001
        _log.warning(
            "the document kind of %s was not written (%s)",
            document_id,
            type(exc).__name__,
        )
    return True


def _body_fallback_ok(kind_on: bool, pages, document_id: str, role) -> bool:
    """Body text may name the equipment only for a datasheet, or when the kind
    is unknown (then marked a guess). Switch off: as before."""
    if not kind_on:
        return True
    from . import document_kind

    return document_kind.body_equipment_allowed(pages, document_id, role)


def _equipment_from_body(conn, document_id: str, kind_on: bool):
    """The old chunk-text fallback; with the switch on, an unknown kind that
    got its equipment from here is marked a guess and an engineer is asked."""
    chunks = [
        dict(r)
        for r in conn.execute(
            "SELECT page_start, ordinal, text FROM chunks"
            " WHERE document_id = ? AND retrievable = 1",
            (document_id,),
        )
    ]
    evidence = suggest_equipment_type(chunks)
    if evidence is not None and kind_on:
        from . import document_kind

        document_kind.mark_equipment_guessed_from_body(document_id)
    return evidence


def classify_equipment_type_for_submittal(
    document_id: str, *, classified_by: str = "equipment_type_classifier",
) -> EquipmentTypeEvidence | None:
    """Infer and store `equipment_type` for ONE CONTRACTOR_SUBMITTAL document.

    THE GUARDS, IN ORDER, each a reason to do nothing rather than guess:

      1. No classification row, or `document_role` is not CONTRACTOR_SUBMITTAL
         (NULL included - an unclassified document is not assumed to be one).
         `document_classification.equipment_type` does not apply to a
         COMPANY_STANDARD (CLAUDE.md rule 4: a claim needs a resolving
         citation, and "what equipment is this standard about" has none).
      2. `confirmed_by` is already set. An administrator's confirmed record -
         set through `confirm()`, which may deliberately hold `equipment_type
         = NULL` because nobody could tell from the sheet - is not this
         function's to override, the same principle `write_suggestion` already
         applies to `doc_type`/`discipline`.
      3. No pattern matched. Returns None; the stored value, including NULL,
         is left exactly as it was - except with
         `equipment_from_title_block_enabled` on, where a title block naming
         no type (or two) overwrites it with NULL marked "engineer to confirm"
         (`equipment_title_block.store_to_confirm`, the old value audited).

    RECLASSIFICATION IS VERSIONED. When the new evidence's `equipment_type`
    differs from a PREVIOUSLY STORED VALUE (not from NULL - a first
    classification has no prior fact to lose), `_audit_equipment_type_change`
    writes the OLD value to `audit_events` before it is overwritten - the
    established pattern for "a fact that used to be true and is not any more"
    in this codebase (`audit_events`' own schema comment: actor_username is
    written at event time "so deletion cannot take it away"; the same
    principle applies to a superseded value). When the new value equals the
    old one, the evidence (page/quote/method/confidence) is still refreshed -
    a later re-run with a newer classifier version should not leave a stale
    quote behind - but nothing is audited, because nothing about the STORED
    VALUE changed.
    """
    from . import equipment_title_block

    kind_on = _record_kind_first(document_id)
    conn = connect()
    existing = conn.execute(
        "SELECT document_role, equipment_type, confirmed_by"
        " FROM document_classification WHERE document_id = ?",
        (document_id,)).fetchone()
    if existing is None or existing["document_role"] != "CONTRACTOR_SUBMITTAL":
        return None
    if existing["confirmed_by"] is not None:
        return None

    # #183: THE TITLE BLOCK FIRST, from page text; the chunks only when it
    # names no equipment type (then as body evidence, exactly as before).
    pages = [dict(r) for r in conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ?"
        " ORDER BY page_no", (document_id,))]
    evidence = equipment_title_block.decide(
        conn, document_id, pages, kind_on, existing["document_role"]
    )
    if evidence is None:
        return None

    old_value = existing["equipment_type"]
    with conn:
        conn.execute(
            "UPDATE document_classification SET equipment_type = ?,"
            " equipment_type_evidence = ? WHERE document_id = ?",
            (evidence.equipment_type, json.dumps(evidence.as_dict()), document_id))
    # AUDITED ONLY WHEN A REAL VALUE IS REPLACED. `old_value is None` is the
    # FIRST classification, not a reclassification - there is no prior fact to
    # lose, and auditing it would put an "equipment_type_reclassified" row in
    # the trail for every ordinary first-time ingest, drowning the rows that
    # actually matter: the ones where a stored value changed under a reader
    # who had already seen the old one.
    if old_value is not None and evidence.equipment_type != old_value:
        _audit_equipment_type_change(
            document_id, old_value=old_value, evidence=evidence,
            classified_by=classified_by)
    return evidence


def classify_document_kind(document_id: str):
    """#1474: decide and store the document's kind (see `document_kind`)."""
    from . import document_kind

    return document_kind.classify_document_kind(document_id)


# ------------------------------------------- submittal title-block fields (#176)
#
# THE SAME DISCIPLINE AS B9's equipment type above, for the fields a
# datasheet's TITLE BLOCK labels: document number, revision, project, service,
# equipment tags and - from the title phrase only - discipline. Scoped to
# CONTRACTOR_SUBMITTAL, never auto-confirmed, never over a human's record,
# NULL whenever the document's own text does not say.
#
# READ FROM `pages`, NOT `chunks`, and this is the one place it differs from
# the equipment-type classifier. Measured on the three real regression
# datasheets: chunk text has every newline collapsed to a space, so "Rev."
# followed by a table ROW NUMBER on the next line reads as "Rev. 2" - a
# revision that does not exist - and a chunk's `page_start` puts page 2's
# "Rev. No.: 4" on page 1. The title-block labels are LINE-shaped, and the
# `pages` table is the only stored text that still has lines and exact pages.
# A page whose text came only from OCR (`page_ocr`) is NOT read, so a scanned
# submittal gets NULL here rather than a value from recognised text nobody
# has checked.
#
# EVERY PATTERN IS A LABEL, NEVER A GUESS. Each field is written only when a
# LABEL the datasheet prints ("Doc. No.:", "PROJECT NO.", "Rev. No.:", "Tag
# No.", a "SERVICE" form cell) is followed by a value; an unlabelled string
# that merely looks like a document number or a tag is not evidence of which
# one it is. Scalar fields that DISAGREE across pages are a conflict and stay
# NULL - picking one would be the guess this module exists not to make.
#
# CONFIDENCE is an ordinal ranking of how directly the label names the field,
# not a calibrated probability, and it is capped below 0.9 so it never reads
# as "high" (CLAUDE.md rule 4).

#: Bumped whenever a pattern or rule below changes, so a stored
#: `field_evidence[<field>].classifier_version` says which rules produced it.
SUBMITTAL_METADATA_CLASSIFIER_VERSION = "submittal-metadata-v1"

#: The `audit_events.action` written when a stored value is REPLACED.
FIELD_RECLASSIFIED_ACTION = "classification_field_reclassified"

#: The fields in this issue's scope that have NO automated writer, and why.
#: Stated in code rather than only in an issue comment, so the next reader of
#: `classify_metadata_for_submittal` finds the decision where the writer is.
OUT_OF_SCOPE_FIELDS: dict[str, str] = {
    "contractor_vendor": (
        "No real submittal in the corpus names one: all three regression "
        "datasheets are purchaser-issued forms whose vendor cells are blank "
        "placeholders ('* MANUFACTURER / SUPPLIER TO ADVISE', an empty 'MAKE / "
        "MFR.' cell, no vendor field at all on the vessel sheet). Where the "
        "label exists it is COMPONENT-scoped - the pump form prints "
        "MANUFACTURER for the pump, the driver and the coupling - and nothing "
        "in the extracted text binds a line to its component, so a filled "
        "sheet would let a writer record the motor maker as the vendor. The "
        "authoritative source is the transmittal, outside the document: an "
        "administrator records it through confirm()."),
    "cited_standards": (
        "Not stored on the classification row. Re-read from the submittal's "
        "own chunks with datasheets.referenced_standards (A13/#927: the "
        "wrapper this comment once named, applicability."
        "_referenced_in_submittal, was dead code and has been removed - "
        "every real caller already called referenced_standards directly) "
        "every time a review, the dashboard or the CRS export asks, so a "
        "stored copy would be a second source of truth that goes stale on "
        "re-chunk."),
}

#: Fields whose values are a SHORT CONTROLLED VOCABULARY, and therefore
#: response-safe enough for `audit_events.detail` - the same test the
#: equipment-type audit applies to its labels. Every other field here is free
#: document text (a document number, a project number, a service name) and
#: its values never enter the audit log; the superseded value is kept beside
#: the field in `field_evidence` instead.
_CONTROLLED_VOCABULARY_FIELDS = frozenset({"discipline"})

#: The columns this classifier may write. `field` names are interpolated into
#: SQL below and are NEVER caller data - this tuple is the whitelist.
SUBMITTAL_METADATA_FIELDS: tuple[str, ...] = (
    "document_number", "revision", "project", "service", "discipline",
    "equipment_tags",
)

_FLAGS = re.I | re.M

#: "Doc. No.:", "DOCUMENT NO.", "DATA SHEET NO.:", "CONTRACTOR DOC NO:".
#: ANCHORED AT LINE START, which is what refuses "SUBCONTRACTOR DOC NO: NA"
#: and "LICENSOR DOC NO: NA" (the vessel sheet prints both beneath the real
#: number) - they are other parties' numbers, not this document's.
_DOC_NUMBER = re.compile(
    r"^[ \t]*(?:CONTRACTOR[ \t]+)?(?:DOC(?:UMENT)?\.?|DATA[ \t]*SHEET)"
    r"[ \t]*NO\b\.?[ \t]*:?[ \t]*(?P<value>\S+)", _FLAGS)

#: "Rev. No.: 4", "Rev. 1", "Rev. 00". The value must be ON THE LABEL'S OWN
#: LINE: the pump sheet's revision-table header prints "Rev." with the form's
#: ROW NUMBER on the next line, and `\s` here instead of `[ \t]` would read
#: that row number as a revision. One or two digits, or ONE letter - so
#: "REV NO" can never read as revision "NO".
_REVISION = re.compile(
    r"^[ \t]*REV(?:ISION)?\b\.?[ \t]*(?:NO\b\.?)?[ \t]*:?[ \t]*"
    r"(?P<value>\d{1,2}|[A-Z])[ \t]*$", _FLAGS)

#: "Project: RFP - 1234567", "PROJECT NO.: ...", "PROJECT NO. AB/1234". The
#: label must be PROJECT followed directly by NO/NUMBER or a colon, which is
#: what refuses "Project country :" and "Project region :".
_PROJECT = re.compile(
    r"^[ \t]*PROJECT[ \t]*(?:(?:NO\b\.?|NUMBER)[ \t]*:?|:)[ \t]*"
    r"(?P<value>[^\n]*?)[ \t]*$", _FLAGS)

#: A SERVICE label: either "SERVICE: <value>" on one line (the colon is
#: required, so "SERVICE ORDER NO." and "SERVICE FACTOR" never match), or a
#: bare "SERVICE" line whose value is the form cell on the NEXT line, written
#: as an underscore-filled blank ("______RECYCLE WATER PUMPS______" - the
#: pump sheet's own shape). A bare next line that is NOT a filled form cell -
#: a nozzle table's "Service" header over "2003" or "Inlet" - is not a value.
_SERVICE_SAME_LINE = re.compile(
    r"^[ \t]*SERVICE[ \t]*:[ \t]*(?P<value>[^\n]*[A-Za-z][^\n]*?)[ \t]*$", _FLAGS)
_SERVICE_LABEL_LINE = re.compile(r"^[ \t]*SERVICE[ \t]*:?[ \t]*$", re.I)
_FORM_CELL = re.compile(r"^[ \t]*_{2,}(?P<value>[^_\n]+?)_*[ \t]*$")

#: API 610's "SERVICE: CONTINUOUS / INTERMITTENT" is the DUTY CYCLE, printed
#: under the same word on the same form as the equipment's service. A duty
#: word is never what the equipment is for.
_SERVICE_DUTY_WORDS = frozenset({
    "CONTINUOUS", "INTERMITTENT", "STANDBY", "SPARE", "CYCLIC", "BATCH",
    "YES", "NO", "NA", "N/A", "TBA", "TBC", "TBD"})

#: "Tag No.", "Tag number", "TAG No. :", "Item No.:". A value ending in "&"
#: or "," continues on the next line (the pump sheet wraps its item list).
_TAGS = re.compile(
    r"^[ \t]*(?:TAG[ \t]*(?:NO\b\.?|NUMBER)|ITEM[ \t]*NO\b\.?)[ \t]*:?[ \t]*"
    r"(?P<value>[^\n]*)$", _FLAGS)
#: One tag: hyphenated alphanumeric groups with a digit, an optional "/B"
#: joined suffix and an optional spaced "A/B" train suffix - kept VERBATIM,
#: never expanded into A and B, because expansion is an inference.
_TAG_TOKEN = re.compile(
    r"\b[A-Z0-9]+(?:-[A-Z0-9]+)+(?:/[A-Z0-9]+)*(?:[ \t][A-Z](?:/[A-Z])+)?")
_PARENTHETICAL = re.compile(r"\([^()]*\)")

#: "MECHANICAL DATASHEET" as the TITLE of the document: line start, and on
#: the FIRST page only. The same phrase deeper in a document names a section
#: or another deliverable ("based on the Process Datasheet ..."), not this
#: one's discipline. A closed list, mapped to one spelling each.
_DISCIPLINE_TITLE = re.compile(
    r"^[ \t]*(?P<value>MECHANICAL|PROCESS|INSTRUMENT(?:ATION)?|ELECTRICAL"
    r"|PIPING|CIVIL|STRUCTURAL|TELECOM(?:MUNICATIONS?)?|HVAC)"
    r"[ \t]+DATA[ \t]*SHEETS?\b", _FLAGS)
_DISCIPLINE_LABELS = {
    "MECHANICAL": "Mechanical", "PROCESS": "Process",
    "INSTRUMENT": "Instrumentation", "INSTRUMENTATION": "Instrumentation",
    "ELECTRICAL": "Electrical", "PIPING": "Piping", "CIVIL": "Civil",
    "STRUCTURAL": "Structural", "TELECOM": "Telecommunications",
    "TELECOMMUNICATION": "Telecommunications",
    "TELECOMMUNICATIONS": "Telecommunications", "HVAC": "HVAC",
}

_CONFIDENCE = {
    "document_number": 0.8, "revision": 0.75, "project": 0.75,
    "equipment_tags": 0.75, "service": 0.7, "discipline": 0.7,
}

#: A6/#922: this was `re.compile(r"[?-??]")` - the source held literal "?"
#: characters (encoding damage), so dash normalisation below did nothing; an
#: en-dash or em-dash project number never folded to the hyphenated one.
#: One vocabulary (#928 rule 3): the same hyphen and dash characters
#: `numparse` already defines, not a second guess at the list here.
_DASHES = re.compile(f"[{re.escape(numparse.HYPHENS + numparse.DASHES)}]")


@dataclass(frozen=True)
class FieldEvidence:
    """One field's value and where the document says it.

    `page`/`quote` are the FIRST occurrence in reading order; `pages` is every
    page that stated the same value, so a reader can see a title-block field
    repeated on every sheet rather than asserted once.
    """

    field: str
    value: object
    page: int
    quote: str
    pages: list
    method: str
    confidence: float
    classifier_version: str

    def as_dict(self, classified_at: str) -> dict:
        return {
            "value": self.value, "page": self.page, "quote": self.quote,
            "pages": list(self.pages), "method": self.method,
            "confidence": self.confidence,
            "classifier_version": self.classifier_version,
            "classified_at": classified_at,
        }


@dataclass(frozen=True)
class MetadataSuggestion:
    """What the title block says. `conflicts` holds every field whose pages
    disagreed - reported, and deliberately NOT resolved."""

    found: dict
    conflicts: dict


def _identity(value: str) -> str:
    """Punctuation, dash style and case are not identity; the characters are.
    "RFP - 1234567" and "RFP ? 1234567" (an en dash, on the next sheet) are one
    project number."""
    return re.sub(r"[^A-Z0-9]", "", _DASHES.sub("-", value).upper())


def _clean(value: str) -> str:
    value = _DASHES.sub("-", value)
    # A run of 3+ spaces ends a cell: "PROJECT NO.: X      Sheet 2 of 7".
    value = re.split(r"[ \t]{3,}", value.strip())[0]
    return value.strip(" \t_*.,;:")


def _is_placeholder(value: str) -> bool:
    upper = value.strip().upper()
    return (not upper or upper in _SERVICE_DUTY_WORDS
            or upper.startswith("BY ") or not re.search(r"[A-Z0-9]", upper))


def _line_of(text: str, match: "re.Match[str]") -> str:
    start = text.rfind("\n", 0, match.start()) + 1
    end = text.find("\n", match.start())
    return _SPACE.sub(" ", text[start:end if end != -1 else None]).strip()


def _document_number_hits(page_no: int, text: str) -> list[tuple[str, str]]:
    hits = []
    for match in _DOC_NUMBER.finditer(text):
        value = _clean(match.group("value"))
        # A document number carries a digit AND a separator. "NA", a blank
        # form cell and a bare word are not one.
        if re.search(r"\d", value) and re.search(r"[-/]", value) \
                and not _is_placeholder(value):
            hits.append((value, _line_of(text, match)))
    return hits


def _revision_hits(page_no: int, text: str) -> list[tuple[str, str]]:
    return [(m.group("value").upper(), _line_of(text, m))
            for m in _REVISION.finditer(text)]


def _project_hits(page_no: int, text: str) -> list[tuple[str, str]]:
    hits = []
    for match in _PROJECT.finditer(text):
        value = _clean(match.group("value"))
        # A project IDENTIFIER, which carries a digit. "Project: A Refinery
        # Debottlenecking Project" is a name, and names vary between sheets
        # of the same project; recording one as the filter key would split
        # one project into several.
        if re.search(r"\d", value) and not _is_placeholder(value):
            hits.append((value, _line_of(text, match)))
    return hits


def _service_hits(page_no: int, text: str) -> list[tuple[str, str]]:
    hits = []
    for match in _SERVICE_SAME_LINE.finditer(text):
        value = _clean(match.group("value"))
        if not _is_placeholder(value):
            hits.append((value, _line_of(text, match)))
    lines = text.split("\n")
    for index, line in enumerate(lines[:-1]):
        if not _SERVICE_LABEL_LINE.match(line):
            continue
        cell = _FORM_CELL.match(lines[index + 1])
        if cell is None:
            continue
        value = _clean(cell.group("value"))
        if not _is_placeholder(value) and re.search(r"[A-Za-z]{3}", value):
            quote = _SPACE.sub(" ", f"{line.strip()} {lines[index + 1].strip()}")
            hits.append((value, quote))
    return hits


def _tag_hits(page_no: int, text: str) -> list[tuple[list[str], str]]:
    hits = []
    lines = text.split("\n")
    for match in _TAGS.finditer(text):
        value = match.group("value")
        quote = _line_of(text, match)
        if value.rstrip().endswith(("&", ",")):
            # The wrapped continuation: the pump sheet's item list breaks
            # after "&" and finishes on the next line.
            line_index = text.count("\n", 0, match.start())
            if line_index + 1 < len(lines):
                value = f"{value} {lines[line_index + 1]}"
                quote = _SPACE.sub(" ", f"{quote} {lines[line_index + 1].strip()}")
        # Remarks in brackets name LOCATIONS ("for AREA-9, 10 & 19"), never
        # tags, and their hyphenated area codes look exactly like one.
        value = _PARENTHETICAL.sub(" ", value)
        tags = [t.strip() for t in _TAG_TOKEN.findall(value)
                if re.search(r"\d", t)]
        if tags:
            hits.append((tags, quote))
    return hits


def _discipline_hits(page_no: int, text: str) -> list[tuple[str, str]]:
    return [(_DISCIPLINE_LABELS[m.group("value").upper()], _line_of(text, m))
            for m in _DISCIPLINE_TITLE.finditer(text)]


_SCALAR_READERS = (
    ("document_number", _document_number_hits),
    ("revision", _revision_hits),
    ("project", _project_hits),
    ("service", _service_hits),
    ("discipline", _discipline_hits),
)


def suggest_submittal_metadata(pages: Sequence[dict]) -> MetadataSuggestion:
    """The title-block fields a submittal's OWN PAGE TEXT labels.

    `pages` is `[{"page_no": int, "text": str}, ...]` - a `pages` row read
    with `dict()`. Sorted here so "first occurrence" means reading order.

    NEVER GUESSES: a field with no labelled value is simply absent from
    `found`, and a scalar field whose pages DISAGREE is absent from `found`
    and listed in `conflicts` with every value seen.
    """
    ordered = sorted(pages, key=lambda p: p.get("page_no") or 0)
    first_page = ordered[0].get("page_no") if ordered else None
    found: dict = {}
    conflicts: dict = {}

    for field_name, reader in _SCALAR_READERS:
        occurrences: list[tuple[int, str, str]] = []
        for page in ordered:
            page_no = page.get("page_no")
            if field_name == "discipline" and page_no != first_page:
                continue
            for value, quote in reader(page_no, page.get("text") or ""):
                occurrences.append((page_no, value, quote))
        if not occurrences:
            continue
        keys = {_identity(value) for _p, value, _q in occurrences}
        if len(keys) > 1:
            conflicts[field_name] = sorted({value for _p, value, _q in occurrences})
            continue
        page_no, value, quote = occurrences[0]
        found[field_name] = FieldEvidence(
            field=field_name, value=value, page=page_no, quote=quote,
            pages=sorted({p for p, _v, _q in occurrences}),
            method="title_block_label" if field_name != "discipline"
            else "title_phrase_match",
            confidence=_CONFIDENCE[field_name],
            classifier_version=SUBMITTAL_METADATA_CLASSIFIER_VERSION)

    # Tags are MANY by nature: a union in reading order, not a conflict.
    tags: list[str] = []
    tag_pages: list[int] = []
    first: tuple[int, str] | None = None
    for page in ordered:
        for page_tags, quote in _tag_hits(page.get("page_no"), page.get("text") or ""):
            if first is None:
                first = (page.get("page_no"), quote)
            if page.get("page_no") not in tag_pages:
                tag_pages.append(page.get("page_no"))
            for tag in page_tags:
                if tag not in tags:
                    tags.append(tag)
    if tags and first is not None:
        found["equipment_tags"] = FieldEvidence(
            field="equipment_tags", value=tags, page=first[0], quote=first[1],
            pages=tag_pages, method="title_block_label",
            confidence=_CONFIDENCE["equipment_tags"],
            classifier_version=SUBMITTAL_METADATA_CLASSIFIER_VERSION)

    return MetadataSuggestion(found=found, conflicts=conflicts)


def _stored_value(row, field_name: str):
    value = row[field_name]
    if field_name == "equipment_tags":
        try:
            decoded = json.loads(value or "[]")
        except (TypeError, ValueError):
            decoded = []
        return decoded if isinstance(decoded, list) and decoded else None
    return value


def _audit_field_change(document_id: str, *, field_name: str, old_value,
                        evidence: FieldEvidence, classified_by: str) -> None:
    """One `audit_events` row per REPLACED value - the equipment-type pattern.

    Old and new values are included ONLY for a controlled-vocabulary field.
    A document number, project number or service name is the document's own
    text, and `audit_events.detail` is "response-safe detail only" (its
    schema comment); for those the superseded value is kept in
    `field_evidence[field].superseded` on the row instead, which is where a
    reader looking at the field will look for its history.

    Swallows its own failure for the reason `_audit_equipment_type_change`
    gives: an unwritable audit log must not fail an otherwise good ingest.
    """
    detail = {
        "field": field_name, "method": evidence.method,
        "confidence": evidence.confidence,
        "classifier_version": evidence.classifier_version,
    }
    if field_name in _CONTROLLED_VOCABULARY_FIELDS:
        detail["old"] = old_value
        detail["new"] = evidence.value
    else:
        detail["previous_value_kept_in"] = "document_classification.field_evidence"
    try:
        conn = connect()
        with conn:
            conn.execute(
                "INSERT INTO audit_events (at, actor_user_id, actor_username,"
                " action, resource_type, resource_id, outcome, detail)"
                " VALUES (?, NULL, ?, ?, 'document_classification', ?, 'ok', ?)",
                (_now(), classified_by, FIELD_RECLASSIFIED_ACTION, document_id,
                 json.dumps(detail)))
    except Exception as exc:  # noqa: BLE001 - see docstring
        _log.warning("the field-reclassified audit event for %s was not written (%s)",
                     document_id, type(exc).__name__)


def classify_metadata_for_submittal(
    document_id: str, *, classified_by: str = "submittal_metadata_classifier",
) -> dict:
    """Infer and store the title-block fields of ONE CONTRACTOR_SUBMITTAL.

    Returns `{field: FieldEvidence}` for every field actually WRITTEN (empty
    when nothing was). THE GUARDS, each a reason to write nothing:

      1. No classification row, or the role is not CONTRACTOR_SUBMITTAL.
      2. `confirmed_by` is set: an administrator's record is not ours.
      3. PER FIELD: the column already holds a value this classifier did not
         write (no `field_evidence` entry of its own) - the register tier, a
         `set_discipline` backfill, anything a person put there. Unknown
         provenance is treated as somebody else's decision.
      4. PER FIELD: no labelled value, or pages that disagree.

    A value the classifier wrote before and that no longer matches is LEFT as
    it was - the equipment-type rule: a re-run that finds nothing has found
    no evidence against the old value either.

    RECLASSIFICATION IS VERSIONED: replacing a stored value appends the old
    value to `field_evidence[field].superseded` and writes one
    `audit_events` row; the first classification of a NULL field does not.
    """
    conn = connect()
    existing = conn.execute(
        "SELECT * FROM document_classification WHERE document_id = ?",
        (document_id,)).fetchone()
    if existing is None or existing["document_role"] != "CONTRACTOR_SUBMITTAL":
        return {}
    if existing["confirmed_by"] is not None:
        return {}

    pages = [dict(r) for r in conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ?"
        " ORDER BY page_no", (document_id,))]
    suggestion = suggest_submittal_metadata(pages)
    if not suggestion.found:
        return {}

    evidence_map = _load_evidence(existing["field_evidence"])
    now = _now()
    written: dict = {}
    replaced: list[tuple[str, object, FieldEvidence]] = []
    for field_name in SUBMITTAL_METADATA_FIELDS:
        evidence = suggestion.found.get(field_name)
        if evidence is None:
            continue
        current = _stored_value(existing, field_name)
        ours = field_name in evidence_map
        if current is not None and not ours:
            continue
        entry = evidence.as_dict(now)
        superseded = list((evidence_map.get(field_name) or {}).get("superseded") or [])
        if current is not None and current != evidence.value:
            previous = evidence_map.get(field_name) or {}
            superseded.append({
                "value": current, "page": previous.get("page"),
                "classifier_version": previous.get("classifier_version"),
                "classified_at": previous.get("classified_at"),
                "superseded_at": now})
            replaced.append((field_name, current, evidence))
        if superseded:
            entry["superseded"] = superseded
        evidence_map[field_name] = entry
        written[field_name] = evidence

    if not written:
        return {}

    assignments: list[str] = []
    values: list[object] = []
    for field_name, evidence in written.items():
        assignments.append(f"{field_name} = ?")
        values.append(json.dumps(evidence.value) if field_name == "equipment_tags"
                      else evidence.value)
        if field_name == "discipline":
            # Rule 8: both columns at the same write, as `write_suggestion`
            # and `confirm` do, so the canonical one can never lag.
            assignments.append("discipline_canonical = ?")
            values.append(disciplines_mod.canonical(evidence.value))
    assignments.append("field_evidence = ?")
    values.append(json.dumps(evidence_map))
    with conn:
        conn.execute(
            f"UPDATE document_classification SET {', '.join(assignments)}"
            " WHERE document_id = ?", [*values, document_id])

    for field_name, old_value, evidence in replaced:
        _audit_field_change(document_id, field_name=field_name,
                            old_value=old_value, evidence=evidence,
                            classified_by=classified_by)
    return written


# ------------------------------------------------------------------- storage

def write_suggestion(document_id: str, suggestion: Suggestion, *,
                     suggested_by: str) -> None:
    """Store a suggestion. `confirmed_by` stays NULL - nothing auto-confirms.

    Idempotent per document: re-running ingestion replaces the SUGGESTION and
    leaves a human confirmation alone, because a re-suggest must never quietly
    un-confirm what an administrator decided.
    """
    conn = connect()
    with conn:
        existing = conn.execute(
            "SELECT confirmed_by, confirmed_at FROM document_classification"
            " WHERE document_id = ?", (document_id,)).fetchone()
        if existing is not None and existing["confirmed_by"] is not None:
            return          # confirmed: a suggestion does not overwrite it
        conn.execute(
            "INSERT INTO document_classification (document_id, doc_type,"
            " discipline, discipline_canonical, doc_class, register_id,"
            " suggested_by, confirmed_by, confirmed_at)"
            # Nine columns, seven bound values and two NULLs. This read
            # `(?,?,?,?,?,?,NULL,NULL)` - eight - when `discipline_canonical`
            # was added, and every document ingest would have failed to
            # classify: "8 values for 9 columns".
            " VALUES (?,?,?,?,?,?,?,NULL,NULL)"
            " ON CONFLICT(document_id) DO UPDATE SET"
            " doc_type=excluded.doc_type, discipline=excluded.discipline,"
            " discipline_canonical=excluded.discipline_canonical,"
            " doc_class=excluded.doc_class, register_id=excluded.register_id,"
            " suggested_by=excluded.suggested_by",
            # BOTH, ALWAYS, AND DERIVED HERE. The canonical value is computed
            # at the write rather than by a nightly job, so the two columns
            # cannot drift: there is no window in which a row has a raw value
            # and a stale canonical one.
            (document_id, suggestion.doc_type, suggestion.discipline,
             disciplines_mod.canonical(suggestion.discipline),
             suggestion.doc_class, suggestion.register_id, suggested_by))
        conn.execute(
            "DELETE FROM document_subjects WHERE document_id = ?"
            " AND confirmed_by IS NULL", (document_id,))
        for subject_id in suggestion.subject_ids:
            conn.execute(
                "INSERT OR IGNORE INTO document_subjects (document_id,"
                " subject_id, suggested_by, confirmed_by) VALUES (?,?,?,NULL)",
                (document_id, subject_id, suggested_by))


#: The submittal-review metadata an administrator may set, in the order the
#: columns are declared. Kept as one tuple because it is written in `confirm`,
#: read in `of_document` and filtered in `narrow_to_scope`, and a field added
#: to one of those and forgotten in another is exactly the "fixed in one of two
#: places" defect CLAUDE.md rule 8 names.
#:
#: `equipment_tags` is absent on purpose: it is a JSON list, not a scalar, and
#: is handled separately in `confirm`.
METADATA_FIELDS = (
    "document_role", "document_number", "title", "revision", "effective_date",
    "project", "contractor_vendor", "equipment_type", "service",
    "transmittal_number", "superseded_by",
)


#: Every value `set_role` will accept, and the ONLY vocabulary check that
#: stands between a caller and the column. It has to live here rather than only
#: in Pydantic because `set_role`'s other caller is the WATCHER, which reaches
#: this module directly and never crosses a route - `confirm` documents its own
#: vocabulary as unchecked and names that a known limitation, and repeating the
#: limitation for a function a background thread calls unattended would be
#: choosing it a second time rather than inheriting it.
#:
#: DERIVED from `schemas.DocumentRole`, not retyped. Rule 8 - a claim fixed in
#: one of two homes is this project's most common review finding, and a role
#: added to the API vocabulary but not to a hand-written tuple here would be
#: accepted by the route and refused by the watcher.
ROLES: tuple[str, ...] = get_args(schemas.DocumentRole)


class UnknownRole(ValueError):
    """A role outside `ROLES`. Raised rather than stored, because the column is
    plain TEXT with no CHECK and a typo there is a document no filter matches -
    invisible in exactly the way a missing document is not."""


def set_role(document_id: str, role: str, *, only_if_unset: bool = False) -> bool:
    """Set `document_role` ALONE. Returns True if the column actually changed.

    NOT `confirm`, and the difference is the whole reason this exists.
    `confirm` is a PUT: it replaces the record, so a caller sending only a role
    CLEARS the title, the revision, the project and the rest. That is correct
    for an editor sending a whole form and catastrophic for a bulk action whose
    entire intent is "change one field on forty documents". Bulk-assigning a
    role through `confirm` would silently erase metadata somebody typed, on
    every document selected, with nothing in the response to say so.

    So this writes one column and touches nothing else - not the subjects, not
    the equipment tags, not `confirmed_by`. Setting a role is not confirming a
    classification, and stamping it as confirmed would claim a human had
    reviewed the type axis when nobody looked at it.

    A document with no classification row gets one, holding only the role.

    `only_if_unset` is for the WATCHER. A file re-appearing in a role subfolder
    must never overwrite a role a person set: the folder is a convenience, and
    a human's correction that a folder undoes on the next scan is a correction
    that does not survive. With it, a document that already has any role is
    left exactly as it is and this returns False.
    """
    if role not in ROLES:
        raise UnknownRole(
            f"{role!r} is not a document role; expected one of {', '.join(ROLES)}")
    changed = _set_one_column("document_role", document_id, role,
                              only_if_unset=only_if_unset)
    if changed:
        # #195: the READY hooks, for a role set after READY (standards
        # extraction, and a submittal's facts and classifiers). READY-gated,
        # idempotent and never raising.
        from . import ingest
        ingest.on_role_changed(document_id)
        # WP008: the parts of a merged PDF take its role
        merged_split.pass_role(document_id)
        # the register: a contract's or a standard's review fields are not the register reader's; its links are settled
        from . import document_register_store

        document_register_store.on_role_changed(document_id)
        from . import admin_only_papers

        admin_only_papers.on_indexed(document_id)  # its role says now that it is a contract paper
    return changed


def set_discipline(document_id: str, discipline: str, *,
                   only_if_unset: bool = True) -> bool:
    """Set `discipline` ALONE. Returns True if the column actually changed.

    Same contract as `set_role`, same reasons, and `only_if_unset` defaults
    TRUE here rather than False: the caller is a backfill over the whole
    corpus, and a backfill that overwrites is one accidental re-run away from
    undoing every correction a human has made.

    NO VOCABULARY CHECK, and unlike the role that is not an oversight. The
    role column has five legal values; `discipline` holds whatever the client's
    register and the standards' own covers say, which measured 52 distinct
    committee names across this corpus and will grow. An allowlist here would
    have to be edited every time the client renames a committee, and the
    failure mode would be a standard silently left unclassified.
    """
    if not (discipline or "").strip():
        # An empty string is not a discipline, and storing one makes a document
        # look classified to every reader while matching nothing. NULL is the
        # honest value for "not known" and this refuses to blur the two.
        raise ValueError("discipline must not be blank; leave it NULL instead")
    return _set_one_column("discipline", document_id, discipline.strip(),
                           only_if_unset=only_if_unset)


def _set_one_column(column: str, document_id: str, value: str, *,
                    only_if_unset: bool) -> bool:
    """The one writer behind `set_role` and `set_discipline`.

    ONE FUNCTION, because the interesting part is not the column name - it is
    the `IS NOT` comparison and the `only_if_unset` guard, and two copies of
    that would be two places for the next person to fix half of (rule 8).

    `column` is interpolated into SQL and is therefore NEVER caller data: both
    call sites pass a literal, and this refuses anything else rather than
    trusting that they always will.
    """
    if column not in ("document_role", "discipline"):
        raise ValueError(f"{column!r} is not a column this function may write")
    conn = connect()
    with conn:
        # ON CONFLICT ... WHERE, rather than a SELECT and then an UPDATE: two
        # statements would let a concurrent writer land between them, and the
        # loser would report False having actually been overwritten. `changes()`
        # after this is the count of rows the database really wrote.
        #
        # `IS NOT excluded.<column>` is not decoration. Without it SQLite
        # counts a row it rewrote with the SAME value as an update, so setting
        # COMPANY_STANDARD on a document that already held COMPANY_STANDARD
        # reported a change - and the bulk endpoint would then tell an
        # administrator it had updated forty documents when it had changed
        # none. `IS NOT` rather than `<>` because the existing value is usually
        # NULL, and `NULL <> 'X'` is NULL, which is not true, which would make
        # the only case that matters the one case that never writes.
        guard = (f" AND document_classification.{column} IS NULL"
                 if only_if_unset else "")
        cur = conn.execute(
            "INSERT INTO document_classification (document_id, suggested_by,"
            f" {column}) VALUES (?, ?, ?)"
            " ON CONFLICT(document_id) DO UPDATE SET"
            f" {column} = excluded.{column}"
            f" WHERE document_classification.{column}"
            f" IS NOT excluded.{column}{guard}",
            (document_id, SOURCE_NONE, value))
        return cur.rowcount > 0


def confirm(document_id: str, *, doc_type: str | None,
            discipline: str | None, doc_class: str | None,
            subject_ids: Sequence[str], confirmed_by: str | None,
            metadata: dict | None = None,
            equipment_tags: Sequence[str] | None = None) -> dict:
    """An administrator's decision. Sets `confirmed_by` and `confirmed_at`.

    THE AUTHORITY IS THE ADMIN CAPABILITY, checked at the route rather than
    here - this module does not read roles. The reason it is privileged: a
    wrong classification misroutes searches for EVERYONE, not only for the
    person who set it, so it needs a role that answers for everyone.

    The subject set is REPLACED, not merged. An administrator removing a
    subject must be able to remove it; merging would make removal impossible
    and leave a document permanently attached to a comparison it does not
    belong in.

    `metadata` and `equipment_tags` carry the submittal-review fields and are
    REPLACED on the same principle: a PUT sends the whole record, so a field
    left out is cleared rather than silently kept. `None` for the whole
    `metadata` argument is different from an empty dict - it means this caller
    is not touching metadata at all, which is what keeps every pre-phase-2
    caller (and every existing test) behaving exactly as before.

    THE ROLE VOCABULARY IS NOT CHECKED HERE. It is enforced in Pydantic at the
    route, because that is where a bad value can be refused with a message
    naming the field. A direct caller of this function is trusted to have
    validated, and `docs/AI_SUBMITTAL_REVIEW_PROGRESS.md` records that as a
    known limitation rather than pretending the column constrains itself.
    """
    now = _now()
    conn = connect()
    from . import document_register_store as register_store

    with conn:
        before = conn.execute("SELECT * FROM document_classification WHERE document_id = ?", (document_id,)).fetchone()
        conn.execute(
            "INSERT INTO document_classification (document_id, doc_type,"
            " discipline, discipline_canonical, doc_class, register_id,"
            " suggested_by, confirmed_by, confirmed_at)"
            " VALUES (?,?,?,?,?,NULL,?,?,?)"
            " ON CONFLICT(document_id) DO UPDATE SET"
            " doc_type=excluded.doc_type, discipline=excluded.discipline,"
            " discipline_canonical=excluded.discipline_canonical,"
            " doc_class=excluded.doc_class, confirmed_by=excluded.confirmed_by,"
            " confirmed_at=excluded.confirmed_at",
            (document_id, doc_type, discipline,
             disciplines_mod.canonical(discipline), doc_class, SOURCE_NONE,
             confirmed_by, now))
        if metadata is not None:
            # Built from METADATA_FIELDS rather than spelled out, so a column
            # added to that tuple cannot be written in one place and forgotten
            # in another. `equipment_type_evidence` is cleared alongside it,
            # off the same tuple's inclusion of `equipment_type`: an admin's
            # PUT REPLACES the record (this function's own docstring), and a
            # classifier's page/quote from a PREVIOUS automated value would
            # misdescribe whatever the admin just typed.
            assignments = ", ".join(f"{name} = ?" for name in METADATA_FIELDS)
            values = [metadata.get(name) for name in METADATA_FIELDS]
            if "equipment_type" in METADATA_FIELDS:
                assignments += ", equipment_type_evidence = NULL"
            conn.execute(
                f"UPDATE document_classification SET {assignments}"
                " WHERE document_id = ?", [*values, document_id])
        if equipment_tags is not None:
            # Stored as a JSON array in one TEXT column. An empty list is
            # stored as '[]' and reads back as "none recorded", which is the
            # same answer as NULL and is why the read path tolerates both.
            conn.execute(
                "UPDATE document_classification SET equipment_tags = ?"
                " WHERE document_id = ?",
                (json.dumps([str(t) for t in equipment_tags]), document_id))
        # #176's per-field evidence, cleared for EXACTLY the fields this PUT
        # replaced - the same reason `equipment_type_evidence` is cleared
        # above: a classifier's page and quote for a value an administrator
        # has just overwritten would misdescribe the new value. `discipline`
        # is always replaced here; the metadata columns only when `metadata`
        # was sent; the tags only when they were. Evidence for a field this
        # call did not touch still describes that field and is kept.
        replaced = {"discipline"}
        if metadata is not None:
            replaced.update(METADATA_FIELDS)
        if equipment_tags is not None:
            replaced.add("equipment_tags")
        row = conn.execute(
            "SELECT field_evidence FROM document_classification"
            " WHERE document_id = ?", (document_id,)).fetchone()
        kept = {name: entry for name, entry in
                _load_evidence(row["field_evidence"] if row else None).items()
                if name not in replaced}
        conn.execute(
            "UPDATE document_classification SET field_evidence = ?"
            " WHERE document_id = ?",
            (json.dumps(kept) if kept else None, document_id))
        conn.execute("DELETE FROM document_subjects WHERE document_id = ?",
                     (document_id,))
        for subject_id in subject_ids or ():
            conn.execute(
                "INSERT OR IGNORE INTO document_subjects (document_id,"
                " subject_id, suggested_by, confirmed_by) VALUES (?,?,?,?)",
                (document_id, subject_id, SOURCE_NONE, confirmed_by))
        # the register's history: a field this form changed or CLEARED is a person's choice the register reader never undoes
        register_store.record_person_changes(conn, document_id, dict(before) if before else None, confirmed_by)
    register_store.after_person_change(document_id, dict(before) if before else None)
    # THE OTHER HOME OF THE SAME CLAIM (rule 8, CLAUDE.md). `set_role` queues
    # extraction the moment a document BECOMES a COMPANY_STANDARD via the bulk
    # role action; this PUT is the other place `document_role` can become
    # COMPANY_STANDARD - the per-document "Details" form an administrator uses
    # one document at a time - and it had no such hook. Found 2026-09-28: a
    # document confirmed here as COMPANY_STANDARD after it finished ingesting
    # sat fully indexed with zero requirements extracted, forever, with
    # nothing on screen to say why. `ingest.on_role_changed` is the same
    # hook `set_role` already calls, READY-gated and idempotent; it also reads
    # a submittal's facts (#195). Without the classifiers: this form IS the
    # classification, and it must not be overwritten a moment later.
    if metadata is not None:
        claude_auto_approve.on_upload(document_id)  # #1584: a role can stop qualifying
        # WP008: the parts of a merged PDF take its role
        merged_split.pass_role(document_id)
    if metadata is not None and metadata.get("document_role") in (
            "COMPANY_STANDARD", "CONTRACTOR_SUBMITTAL"):
        from . import ingest
        ingest.on_role_changed(document_id, classify=False)
    return of_document(document_id) or {}


def _decode(row, subjects: list[dict]) -> dict:
    """One stored row as the API shape. Shared by `of_document` and
    `of_documents` so the list and the single read can never disagree."""
    out = dict(row)
    # Stored as a JSON array in one TEXT column; decoded here so no caller has
    # to know that. A row written before this column existed holds NULL, and a
    # malformed value is read as "none recorded" rather than raising - the same
    # tolerance review._row applies to its own JSON columns.
    try:
        tags = json.loads(out.get("equipment_tags") or "[]")
    except (TypeError, ValueError):
        tags = []
    out["equipment_tags"] = tags if isinstance(tags, list) else []
    # Same tolerance, for the classifier's own provenance object (B9). NULL
    # for a row an admin confirmed by hand, or one no classifier has reached.
    try:
        evidence = json.loads(out.get("equipment_type_evidence") or "null")
    except (TypeError, ValueError):
        evidence = None
    out["equipment_type_evidence"] = evidence if isinstance(evidence, dict) else None
    # #176's per-field provenance map, same tolerance. NULL/malformed -> None.
    out["field_evidence"] = _load_evidence(out.get("field_evidence")) or None
    out["subjects"] = subjects
    out["confirmed"] = row["confirmed_by"] is not None
    return out


def empty_record(document_id: str) -> dict:
    """In scope but never classified: an empty, honest record, not a 404."""
    return {"document_id": document_id, "doc_type": None,
            "discipline": None, "doc_class": None, "register_id": None,
            "suggested_by": SOURCE_NONE,
            "confirmed_by": None, "confirmed_at": None,
            "confirmed": False, "subjects": [],
            "document_kind": None, "document_kind_state": None,
            "document_kind_evidence": None}


def of_document(document_id: str) -> dict | None:
    """The stored classification, or None. No scope check - the ROUTE scopes.
    (`equipment_type_used`, below, says whether the stored equipment type is used.)"""
    return of_documents([document_id]).get(document_id)


def equipment_type_used(document_id: str, record: dict) -> bool:
    """Is the stored equipment type of this document used (by a review and by the header)?
    True when there is none to judge, when an engineer confirmed it, or when the paper is
    not a procedure, contract, specification or the like; for those an unconfirmed type is
    used only when the paper's own title names it - the store-time rule, read again, so an
    old row written before the rule (a header or body mention) is ignored without a write."""
    equipment = record.get("equipment_type")
    if not equipment or record.get("confirmed") or record.get("confirmed_by"):
        return True
    from . import document_kind

    pages = [dict(r) for r in connect().execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no",
        (document_id,))]
    return document_kind.equipment_suggestion_allowed(
        pages, document_id, record.get("document_role"), str(equipment))


def of_documents(document_ids: list[str]) -> dict[str, dict]:
    """The stored classification of every given document that has one, in TWO
    queries however many ids (the Documents page used to make one request per
    document). No scope check - the CALLER passes ids it has already scoped.
    A document with no row is absent from the result, as `of_document` says
    None for it."""
    ids = list(dict.fromkeys(document_ids))
    out: dict[str, dict] = {}
    conn = connect()
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(
            f"SELECT * FROM document_classification WHERE document_id IN ({marks})",
            chunk).fetchall()
        subjects: dict[str, list[dict]] = {}
        for r in conn.execute(
                "SELECT ds.document_id, s.id, s.name, s.kind, ds.suggested_by,"
                " ds.confirmed_by FROM document_subjects ds"
                f" JOIN subjects s ON s.id = ds.subject_id"
                f" WHERE ds.document_id IN ({marks}) ORDER BY s.kind, s.name", chunk):
            item = dict(r)
            subjects.setdefault(item.pop("document_id"), []).append(item)
        for row in rows:
            out[row["document_id"]] = _decode(row, subjects.get(row["document_id"], []))
    # W5b-02: what SORT of document each is (datasheet, procedure, ...), from the
    # document-type router. A document routed but never classified still gets a
    # record (empty apart from its kind), so the list shows it.
    from . import doc_router

    for record in out.values():
        record.update(document_kind=None, document_kind_state=None, document_kind_evidence=None)
    for document_id, kind in doc_router.of_documents(ids).items():
        out.setdefault(document_id, empty_record(document_id)).update(kind)
    return out


# -------------------------------------------------------------- the filter

@dataclass(frozen=True)
class ScopeFilter:
    """A caller's classification filter. Absent fields mean "do not filter"."""

    types: tuple[str, ...] = ()
    disciplines: tuple[str, ...] = ()
    subject_ids: tuple[str, ...] = ()
    # ------------------------------------------ AI submittal review, phase 2
    # Three more axes over the SAME table, deliberately routed through this
    # same filter object rather than added to the documents route as extra
    # WHERE clauses. The intersection that makes a filter safe is written once,
    # in `narrow_to_scope`; a second filtering path would be a second place to
    # get it wrong, and the one that got it wrong would be the new one.
    roles: tuple[str, ...] = ()
    equipment_types: tuple[str, ...] = ()
    projects: tuple[str, ...] = ()
    #: What a paper IS, as the Documents page's type buttons say it (`document_register.BUTTON_IDS`).
    kinds: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not (self.types or self.disciplines or self.subject_ids
                    or self.roles or self.equipment_types or self.projects
                    or self.kinds)

    def as_api(self) -> dict:
        return {"types": list(self.types), "disciplines": list(self.disciplines),
                "subject_ids": list(self.subject_ids),
                "roles": list(self.roles),
                "equipment_types": list(self.equipment_types),
                "projects": list(self.projects),
                "kinds": list(self.kinds)}


def narrow_to_scope(
    scope: access.AccessScope, wanted: ScopeFilter,
) -> tuple[frozenset[str], bool]:
    """`(ids to search, whether the filter applied)`. INTERSECTION, ALWAYS.

    THE SAME MECHANISM AS `analysis.narrow_to_named`: resolve a candidate id
    set, intersect it with `scope.allowed_document_ids`, and return the pair so
    the caller can echo whether narrowing happened. The intersection is the
    part that matters and it is written once, here.

    IT DELIBERATELY DOES NOT SHARE THAT FUNCTION'S FALLBACK, and this is the
    one place the two must differ. `narrow_to_named` treats "nothing resolved"
    as "do not narrow", because a question that names a misspelt document is
    better answered broadly than emptily. A classification filter is the
    opposite: the caller ASKED for hot oil, so a filter that matched nothing
    must return NOTHING. Falling back to the whole corpus there would widen a
    filter into a no-op and hand the reader results they had explicitly
    excluded - and worse, it would be indistinguishable from the filter
    working. Fail closed.

    A subject whose documents this caller may not read therefore yields an
    empty set rather than a leak, and it yields it without saying whether any
    such document exists.
    """
    if wanted.is_empty:
        return scope.allowed_document_ids, False

    clauses: list[str] = []
    params: list[str] = []
    if wanted.types:
        marks = ",".join("?" * len(wanted.types))
        clauses.append(f"c.doc_type IN ({marks})")
        params.extend(wanted.types)
    if wanted.disciplines:
        # FILTERED ON THE CANONICAL VALUE, and the REQUESTED values are
        # canonicalised too. A caller asking for "Non-metallic Standards
        # Committee" and a caller asking for "Nonmetallic Standards Committee"
        # are asking the same question, and before this they got different
        # answers depending on which spelling their document happened to use.
        # COALESCE because a row written before the column existed has NULL
        # there until the startup backfill runs; falling back to the raw value
        # means such a row is still findable by its own spelling rather than
        # silently dropping out of every filtered result.
        wantedcanon = [disciplines_mod.canonical(d) or d
                       for d in wanted.disciplines]
        marks = ",".join("?" * len(wantedcanon))
        clauses.append(
            f"COALESCE(c.discipline_canonical, c.discipline) IN ({marks})")
        params.extend(wantedcanon)
    # The phase 2 axes. Each is ANDed with the others - selecting a role and a
    # discipline means "documents that are both", never "either". An OR here
    # would widen a filter the more the caller narrowed it, which is the one
    # way a filter can surprise a reader with MORE than they asked for.
    if wanted.roles:
        marks = ",".join("?" * len(wanted.roles))
        clauses.append(f"c.document_role IN ({marks})")
        params.extend(wanted.roles)
    if wanted.equipment_types:
        marks = ",".join("?" * len(wanted.equipment_types))
        clauses.append(f"c.equipment_type IN ({marks})")
        params.extend(wanted.equipment_types)
    if wanted.projects:
        marks = ",".join("?" * len(wanted.projects))
        clauses.append(f"c.project IN ({marks})")
        params.extend(wanted.projects)

    of_kind = None
    if wanted.kinds:
        # THE one answer to "what is this paper" (owner C.6), so a filter finds exactly the papers its button counted. It covers
        # papers with no classification row too, so it is not one more clause over that table.
        from . import document_register, document_register_list

        of_kind = {d for d, kind in document_register_list.kinds(scope.allowed_document_ids).items()
                   if document_register.SHOWN_AS.get(kind, kind) in wanted.kinds}
        if not (clauses or wanted.subject_ids):
            return frozenset(of_kind & set(scope.allowed_document_ids)), True

    sql = ["SELECT DISTINCT c.document_id FROM document_classification c"]
    if wanted.subject_ids:
        marks = ",".join("?" * len(wanted.subject_ids))
        sql.append(" JOIN document_subjects ds ON"
                   " ds.document_id = c.document_id")
        clauses.append(f"ds.subject_id IN ({marks})")
        params.extend(wanted.subject_ids)
    if clauses:
        sql.append(" WHERE " + " AND ".join(clauses))

    matched = {r[0] for r in connect().execute("".join(sql), params)}
    if of_kind is not None:
        matched &= of_kind
    # THE INTERSECTION. Never a union, and never the matched set on its own:
    # a classification says nothing about who may read a document.
    return frozenset(matched & set(scope.allowed_document_ids)), True


def restrict(scope: access.AccessScope,
             wanted: ScopeFilter) -> tuple[access.AccessScope, bool]:
    """A NARROWER scope, and whether the filter applied.

    Returning a scope rather than an id set is what makes widening
    structurally impossible. Every retrieval path in this system already takes
    `allowed_document_ids` from the scope it is handed, so a narrowed scope
    needs no change anywhere downstream - and there is no second code path on
    which an unfiltered set could be used by mistake.

    `dataclasses.replace` keeps `user_id`, `capabilities` and `unrestricted`
    exactly as they were: a classification filter changes WHAT IS SEARCHED and
    never WHO THE CALLER IS. In particular `unrestricted` is carried through
    untouched - narrowing an unrestricted scope narrows the search and does
    not turn the caller into a restricted one.
    """
    ids, applied = narrow_to_scope(scope, wanted)
    if not applied:
        return scope, False
    return replace(scope, allowed_document_ids=frozenset(ids)), True


# --------------------------------------------------------------- vocabulary

def vocabulary(scope=None) -> dict:
    """Types, disciplines and subjects. NOT SCOPED, on purpose - except the AI-named subjects (`AI_SUBJECTS_REVISION`), whose names
    come from documents' text: listed only when they name a document `scope` may read (none without a scope).

    A DISCIPLINE THE CALLER CANNOT READ STAYS VISIBLE. Discipline names are
    project structure - the client's org chart, effectively - and not evidence
    that any document exists. Hiding one teaches a user that the system is
    broken rather than that they need access; showing it with a zero count
    tells them the truth. The COUNTS are scoped; the vocabulary is not.
    """
    revision = register_revision()
    conn = connect()
    disciplines = [r[0] for r in conn.execute(
        "SELECT DISTINCT discipline FROM deliverables_register"
        " WHERE register_revision = ? ORDER BY discipline", (revision,))
    ] if revision else []
    types = [r[0] for r in conn.execute(
        "SELECT DISTINCT doc_type FROM deliverables_register"
        " WHERE register_revision = ? ORDER BY doc_type", (revision,))
    ] if revision else []
    return {
        "register_revision": revision,
        "types": types or list(DOC_TYPES),
        "disciplines": disciplines,
        "subjects": subjects_for_revision(revision) + ai_subjects_for(scope),
    }


def needs_classification(scope: access.AccessScope) -> int:
    """How many documents IN THIS CALLER'S SCOPE await confirmation.

    Scoped, unlike the vocabulary: a count is a statement about documents, and
    a document outside the caller's scope is not theirs to be told about. A
    document with no classification row at all counts too - it needs one.
    """
    allowed = list(scope.allowed_document_ids)
    if not allowed:
        return 0
    marks = ",".join("?" * len(allowed))
    return connect().execute(
        f"SELECT COUNT(*) FROM documents d"
        f" LEFT JOIN document_classification c ON c.document_id = d.id"
        f" WHERE d.id IN ({marks})"
        f"   AND (c.document_id IS NULL OR c.confirmed_by IS NULL)",
        allowed).fetchone()[0]


def _scoped_marks(allowed: Iterable[str]) -> tuple[str, list[str]]:
    ids = list(allowed)
    return ",".join("?" * len(ids)), ids


def coverage(scope: access.AccessScope) -> dict:
    """Counts per axis, scoped, with `in_register` NULL when none is loaded.

    `in_register` IS NULL RATHER THAN ZERO when no register has been imported.
    A zero denominator invites a percentage; a null cannot be divided by, so
    the frontend is structurally prevented from printing "0% classified" about
    a project whose register simply has not been loaded yet.
    """
    revision = register_revision()
    conn = connect()
    marks, allowed = _scoped_marks(scope.allowed_document_ids)

    def rows(sql: str, params: Sequence = ()) -> list:
        return [] if not allowed else list(conn.execute(sql, params))

    reg_types: dict = {}
    reg_disc: dict = {}
    if revision:
        reg_types = {r[0]: r[1] for r in conn.execute(
            "SELECT doc_type, COUNT(*) FROM deliverables_register"
            " WHERE register_revision = ? GROUP BY doc_type", (revision,))}
        reg_disc = {r[0]: r[1] for r in conn.execute(
            "SELECT discipline, COUNT(*) FROM deliverables_register"
            " WHERE register_revision = ? GROUP BY discipline", (revision,))}

    by_type_rows = rows(
        f"SELECT c.doc_type AS k, COUNT(*) AS uploaded,"
        f" SUM(CASE WHEN c.confirmed_by IS NULL THEN 1 ELSE 0 END) AS unconf"
        f" FROM document_classification c WHERE c.document_id IN ({marks})"
        f" AND c.doc_type IS NOT NULL GROUP BY c.doc_type", allowed)
    by_disc_rows = rows(
        f"SELECT c.discipline AS k, COUNT(*) AS uploaded,"
        f" SUM(CASE WHEN c.confirmed_by IS NULL THEN 1 ELSE 0 END) AS unconf"
        f" FROM document_classification c WHERE c.document_id IN ({marks})"
        f" AND c.discipline IS NOT NULL GROUP BY c.discipline", allowed)

    uploaded_types = {r["k"]: (r["uploaded"], r["unconf"]) for r in by_type_rows}
    uploaded_disc = {r["k"]: (r["uploaded"], r["unconf"]) for r in by_disc_rows}

    by_type = [
        {"type": name,
         "in_register": reg_types.get(name) if revision else None,
         "uploaded": uploaded_types.get(name, (0, 0))[0],
         "unconfirmed": uploaded_types.get(name, (0, 0))[1]}
        for name in sorted(set(reg_types) | set(uploaded_types))
    ]
    by_discipline = [
        {"discipline": name,
         "in_register": reg_disc.get(name) if revision else None,
         "uploaded": uploaded_disc.get(name, (0, 0))[0],
         "unconfirmed": uploaded_disc.get(name, (0, 0))[1]}
        for name in sorted(set(reg_disc) | set(uploaded_disc))
    ]

    # `disciplines_spanned` is the measurement that justified making subject
    # the comparison axis, reported per subject so a reader can see it on
    # their own corpus rather than taking 5.5 on trust.
    by_subject = [
        {"subject": r["name"], "kind": r["kind"], "uploaded": r["uploaded"],
         "disciplines_spanned": r["spanned"]}
        for r in rows(
            f"SELECT s.name, s.kind, COUNT(DISTINCT ds.document_id) AS uploaded,"
            f" COUNT(DISTINCT c.discipline) AS spanned"
            f" FROM subjects s"
            f" JOIN document_subjects ds ON ds.subject_id = s.id"
            f" LEFT JOIN document_classification c ON c.document_id = ds.document_id"
            f" WHERE ds.document_id IN ({marks})"
            f" GROUP BY s.id ORDER BY uploaded DESC, s.name", allowed)
    ]

    return {
        "register_loaded": revision is not None,
        "register_revision": revision,
        "by_type": by_type,
        "by_discipline": by_discipline,
        "by_subject": by_subject,
        "needs_classification": needs_classification(scope),
        # owner C.6: the counts by kind are THE one count (`document_register_list.kind_counts`): the register's buttons say the same
        **_by_kind(scope),
        "corpus_wide": bool(scope.unrestricted or scope.is_admin),
    }


def _by_kind(scope: access.AccessScope) -> dict:
    """{"by_kind", "kind_boundary", "awaiting_type"} from the one count by kind, so the Dashboard, the Documents page's buttons and
    Chat never say two numbers for one kind (owner C.6)."""
    from . import document_register_list

    counted = document_register_list.kind_counts(scope.allowed_document_ids)
    return {"by_kind": counted["by_kind"], "kind_boundary": counted["boundary"], "awaiting_type": counted["awaiting_type"]}


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"
