"""Standards inventory (B5 part 2): family, edition/revision, licence status,
cover-page backfill, and which standards a submittal or requirement cites.

Per the owner's 2026-09-24 order. Scope of THIS module: the data model, the
cover-page metadata extractor the backfill script calls, the read-side query
that assembles one inventory row per COMPANY_STANDARD document, and the
"cited but not held" report (`cited_but_not_held`) - every standard cited by
a submittal or by a SAES requirement's own normative reference that is not
in the local library, with where it was cited. The licensed-lookup
transport and the Standards Library UI page are later stages, listed and
NOT yet built at the bottom of this docstring so nobody mistakes silence
for completion.

WHY LICENCE STATUS AND FAMILY ARE COMPUTED, NOT STORED AS A DUMPED GUESS.
`default_licence_status` and `family_from_identifier` only ever assert what
the presence of a file, or the text of an identifier, actually establishes
(CLAUDE.md rule 4: a guess is shown as a guess until a human confirms it).
Neither function invents a family or a licence position it cannot support.

WHY CITATIONS ARE COMPUTED LIVE, NEVER STORED. `classification.py`'s own
design note (on why it does not persist a submittal's cited-standards list)
applies here without change: a stored copy goes stale the moment a document
is re-chunked or re-extracted. This module recomputes a submittal's
citations from `datasheets.referenced_standards` over the SAME chunks
`applicability.py` already reads for review selection, and a requirement's
own citation from `requirements_3b.cited_document` over the SAME
`standard_requirements` row extraction already produced - so this report
can never disagree with what a real review, or a real extraction, saw.

CITED_BUT_NOT_HELD IS DELIBERATELY NOT MERGED INTO THE PER-SUBMITTAL CRS
MISSING-REFERENCE ROW. `crs_mapping.build_crs_rows`'s existing
`ROW_KIND_MISSING_REFERENCE` rows say "this submittal cites standard X" -
true only for a citation that submittal's own text actually makes. A SAES
requirement's citation was never made BY that submittal, and folding it
into the same per-submittal row would misattribute it. `cited_but_not_held`
is the combined, run-wide report (`GET /api/standards/cited-but-not-held`)
the owner asked for to take to the standards body - the CRS's own
per-submittal rows are unchanged and remain accurate to what that one
submittal actually cites.

BUILT SINCE (2026-09-29, `standards_acquisition.py`): the lookup, as the
publisher's own catalogue page for each missing standard (every family here
is sold under licence, NORSOK included, so nothing is fetched), a request
recorded under an engineer's name, and an uploaded copy marked as obtained
externally with its hash; shown on the Standards Library page.

NOT BUILT (the client's open decision 3, "Is online lookup permitted, and who
approves retrieved documents?"): automatically fetching a FREELY published
source. Nothing in this system downloads a standard.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Sequence

from . import datasheets, db, standard_ids, standards
from .db import connect, dicts_at_once, schema_once

log = logging.getLogger("uvicorn.error")

# --------------------------------------------------------------- vocabulary

FAMILY_SAES = "SAES"
FAMILY_SAMSS = "SAMSS"
FAMILY_API = "API"
FAMILY_ASME = "ASME"
FAMILY_ASTM = "ASTM"
FAMILY_ISO = "ISO"
FAMILY_IEC = "IEC"
FAMILY_NFPA = "NFPA"
FAMILY_NACE = "NACE"
FAMILY_KOC = "KOC"
FAMILY_OTHER = "OTHER"

FAMILIES = (FAMILY_SAES, FAMILY_SAMSS, FAMILY_API, FAMILY_ASME, FAMILY_ASTM,
            FAMILY_ISO, FAMILY_IEC, FAMILY_NFPA, FAMILY_NACE, FAMILY_KOC,
            FAMILY_OTHER)

#: Families this project's own client issues - present in the library
#: because the client (or KOC) wrote them, not because a third party's
#: copyrighted text was licensed.
_OWN_STANDARD_FAMILIES = frozenset({FAMILY_SAES, FAMILY_SAMSS, FAMILY_KOC})

#: Families a standards body publishes and normally sells under licence.
#: CLAUDE.md rule 1 and the owner's instruction: never fetch one of these
#: from an unlicensed source; a missing one is recorded MISSING_LOCALLY, not
#: downloaded.
COPYRIGHTED_FAMILIES = frozenset({FAMILY_API, FAMILY_ASME, FAMILY_ASTM,
                                  FAMILY_ISO, FAMILY_IEC, FAMILY_NFPA,
                                  FAMILY_NACE})

LICENCE_HELD = "held"
LICENCE_LICENSED_NOT_HELD = "licensed_not_held"
LICENCE_NOT_LICENSED = "not_licensed"
LICENCE_UNKNOWN = "unknown"

LICENCE_STATUSES = (LICENCE_HELD, LICENCE_LICENSED_NOT_HELD,
                     LICENCE_NOT_LICENSED, LICENCE_UNKNOWN)

#: The family token anywhere in an identifier, not anchored at the start -
#: a SAMSS citation is written number-first ("02-SAMSS-014"), so anchoring
#: at position 0 would silently read every SAMSS document as OTHER.
_FAMILY_TOKEN = re.compile(
    r"\b(SAES|SAMSS|API|ASME|ASTM|ISO|IEC|NFPA|NACE|KOC)\b", re.IGNORECASE)


def family_from_identifier(identifier: str | None) -> str:
    """The standard family named anywhere in `identifier`, or OTHER.

    Never UNKNOWN. UNKNOWN is reserved for "this system has not looked yet" -
    given actual text, a family classifier that has looked and found nothing
    recognisable reports OTHER, a real (if uninformative) answer, not the
    absence of one.
    """
    match = _FAMILY_TOKEN.search(identifier or "")
    return match.group(1).upper() if match else FAMILY_OTHER


def default_licence_status(family: str, *, held: bool) -> str:
    """The licence status this system may assert WITHOUT being told.

    `held`: the file is in the local library right now, so regardless of its
    origin this system already has a copy - `held`, unconditionally.

    Missing and a `COPYRIGHTED_FAMILIES` member: a real inference, not a
    guess. A body that sells API/ASME/ASTM/ISO/IEC/NFPA/NACE content would
    require a licence for any copy of it, so "we do not have this one" is
    honestly `licensed_not_held` - the owner's instruction is to record such
    gaps this way until a licensed copy is supplied.

    Missing and an owned family (SAES/SAMSS/KOC) or OTHER: this system has
    no basis to assert a licence position either way - `unknown`, for the
    owner to resolve (simply not yet uploaded, vs something else).
    """
    if held:
        return LICENCE_HELD
    if family in COPYRIGHTED_FAMILIES:
        return LICENCE_LICENSED_NOT_HELD
    return LICENCE_UNKNOWN


# ------------------------------------------------------------------ schema

@schema_once
def ensure_schema() -> None:
    """Additive columns on `document_classification`. Safe to call every
    request; `add_column_if_missing` is the project's own race-safe helper.

    `document_number_evidence`/`revision_evidence` follow the same JSON-blob
    shape `equipment_type_evidence` already uses (`classification.py`) - one
    home for "how did this system arrive at this field", not a second shape
    to keep in step with the first."""
    conn = connect()
    with conn:
        db.add_column_if_missing(conn, "document_classification",
                                  "standard_family", "TEXT")
        db.add_column_if_missing(conn, "document_classification",
                                  "licence_status", "TEXT")
        db.add_column_if_missing(conn, "document_classification",
                                  "document_number_evidence", "TEXT")
        db.add_column_if_missing(conn, "document_classification",
                                  "revision_evidence", "TEXT")
        db.add_column_if_missing(conn, "document_classification",
                                  "effective_date_evidence", "TEXT")


# ------------------------------------------------------- cover-page backfill

@dataclass(frozen=True)
class CoverField:
    """One fact read off a standard's own cover pages, with where it came
    from - never asserted without a page and the exact text it was read
    from."""
    value: str
    page: int
    quote: str


@dataclass(frozen=True)
class CoverMetadata:
    document_number: CoverField | None
    revision: CoverField | None
    effective_date: CoverField | None


#: A client standard's own number, as its cover page prints it. NOT
#: zero-padded here - `applicability.library_identifier` reads FILENAMES and
#: normalises for matching; this reads the document's own printed text and
#: keeps it as printed, because a backfilled field is a transcription, not a
#: derived key.
_COVER_SAES_NUMBER = re.compile(r"\bSAES[-\s]*([A-Z])[-\s]*(\d{1,4})\b")

#: "Revision 3", "Rev. C", "REVISION: 03", "Rev: NEW" (a first issue, with no
#: prior revision - a real value, not a missing one).
#:
#: TWO GUARDS, BOTH FOUND BY RUNNING THIS AGAINST THE REAL 272-STANDARD
#: CORPUS BEFORE TRUSTING IT.
#:
#: `REV` MUST NOT CONTINUE AS MORE LETTERS. "under REVIEW", "was REVISED",
#: "management REVIEW" all contain the substring "REV" followed by ordinary
#: English letters; an unguarded `REV(?:ISION)?` read "IEW" and "ISE" out of
#: them as if they were revision codes. Either the full word "REVISION"
#: follows, or nothing that could extend "REV" into a longer English word
#: does - `(?![A-Za-z])` is checked right after "REV".
#:
#: "ISION" ITSELF NEEDS A TRAILING BOUNDARY. Plain "revisions" (plural, no
#: colon, in an ordinary sentence - "revisions, addenda and supplements
#: unless...") contains "revision" as a PREFIX; without `\b` after "ISION"
#: the match consumed "revision" and then read the plural's own "s" as a
#: one-letter revision code "S".
#:
#: THE CODE ITSELF MUST LOOK LIKE A REVISION, not just be 1-3 letters or
#: digits. A generic `[A-Z0-9]{1,3}` also matched "REVISION HISTORY" as
#: revision "HIS", and a genuine revision-log table header ("FROM REV TO
#: REV") as revision "TO" - both syntactically identical to a real "Rev: C".
#: A real revision code in this corpus is a small number, a single letter
#: (draft/lettered revisions), or the word NEW (first issue) - nothing else
#: is accepted, closing off the ordinary-English-word failure mode at its
#: root instead of chasing individual false positives with a blocklist.
_COVER_REVISION = re.compile(
    r"\bREV(?:ISION\b|(?![A-Za-z]))\.?\s*[:#]?\s*([0-9]{1,3}|[A-Z]|NEW)\b",
    re.IGNORECASE)

#: The date THIS revision took effect - "Issue Date: 18 August 2019" or the
#: older-format "Effective Date: ...". Deliberately NOT "Previous Issue"
#: (the date the PRIOR revision took effect - a real date, but the wrong
#: one) and NOT "Next Planned Update" (a future date that has not happened
#: yet). A newer client cover format states Issue Date/Previous Issue/Next
#: Planned Update instead of a bare "Revision: N" (found while sampling the
#: real corpus's UNKNOWN revisions - these covers are not missing wording a
#: reader failed to catch; they are a genuinely different, date-based
#: format), so recognising the right ONE OF THE THREE matters: matching
#: "Previous Issue" or "Next Planned Update" into `effective_date` would
#: record a real date under the wrong claim, which this project's honesty
#: rules treat as worse than leaving the field UNKNOWN.
_COVER_ISSUE_DATE = re.compile(
    r"\b(?:Issue\s+Date|Effective\s+Date)\s*[:#]?\s*"
    r"(\d{1,2}\s+[A-Za-z]+\s+\d{4}"          # "18 August 2019"
    r"|[A-Za-z]+\s+\d{1,2},?\s+\d{4}"        # "August 18, 2019"
    r"|\d{4}-\d{2}-\d{2})",                  # "2019-08-18"
    re.IGNORECASE)

#: The three shapes `_COVER_ISSUE_DATE` can capture, each parsed to ISO.
_DATE_INPUT_FORMATS = ("%d %B %Y", "%B %d, %Y", "%B %d %Y", "%Y-%m-%d")


def _to_iso_date(raw: str) -> str | None:
    """`raw`, as `_COVER_ISSUE_DATE` captured it, as `YYYY-MM-DD` - or None
    if it does not parse as any of the shapes the pattern can produce.

    STORED AS ISO, QUOTED AS PRINTED. `CoverField.value` becomes the ISO
    form so every effective_date in the inventory sorts and compares the
    same way regardless of which of the three cover-page phrasings produced
    it; `CoverField.quote` keeps the document's own words, so the original
    text is never lost - a caller who wants "18 August 2019" reads the
    evidence, not the stored field.
    """
    from datetime import datetime

    text = " ".join(raw.split())
    for fmt in _DATE_INPUT_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None

#: How many of a standard's own leading pages to read for cover metadata.
#: Cover sheet plus one following revision-log page, no further - reading
#: into the body risks matching an unrelated internal revision reference
#: instead of the document's own.
_COVER_PAGES = 2


def extract_cover_metadata(pages: Sequence[dict]) -> CoverMetadata:
    """The document number, revision and issue date AS PRINTED on a
    standard's own cover pages, each with the page and exact quote it was
    read from.

    A field this system cannot find on the cover pages stays None - UNKNOWN,
    never guessed, never filled from a filename or a later body page.
    """
    ordered = sorted(pages, key=lambda p: p["page_no"])[:_COVER_PAGES]
    number: CoverField | None = None
    revision: CoverField | None = None
    effective_date: CoverField | None = None
    for page in ordered:
        text = page.get("text") or ""
        if number is None:
            match = _COVER_SAES_NUMBER.search(text)
            if match:
                number = CoverField(
                    value=f"SAES-{match.group(1).upper()}-{int(match.group(2)):03d}",
                    page=page["page_no"], quote=match.group(0).strip())
        if revision is None:
            match = _COVER_REVISION.search(text)
            if match:
                revision = CoverField(
                    value=match.group(1).upper(),
                    page=page["page_no"], quote=match.group(0).strip())
        if effective_date is None:
            match = _COVER_ISSUE_DATE.search(text)
            if match:
                iso = _to_iso_date(match.group(1))
                # A DATE THAT DOES NOT PARSE STAYS UNKNOWN, never stored as
                # the raw text - a caller comparing `effective_date` values
                # must be able to trust every one is ISO, not sometimes a
                # sentence fragment the pattern happened to match.
                if iso is not None:
                    effective_date = CoverField(
                        value=iso, page=page["page_no"],
                        quote=match.group(0).strip())
        if number is not None and revision is not None and effective_date is not None:
            break
    return CoverMetadata(document_number=number, revision=revision,
                         effective_date=effective_date)


def backfill_cover_metadata(document_id: str) -> dict:
    """Fill `document_number`/`revision`/`effective_date`/`standard_family`
    for ONE standard from its own cover pages, each write carrying a page +
    quote citation.

    NEVER OVERWRITES A REAL ANSWER. A `document_number`, `revision` or
    `effective_date` that is already non-NULL - confirmed by a human or set
    by an earlier run - is left untouched; this function only fills a field
    that is currently NULL. A cover page with nothing recognisable leaves
    the field NULL - UNKNOWN, not guessed, and not silently left looking the
    same as "not yet tried" (the caller distinguishes the two from
    `attempted` in the return value).
    """
    ensure_schema()
    conn = connect()
    existing = conn.execute(
        "SELECT document_number, revision, effective_date"
        " FROM document_classification WHERE document_id = ?",
        (document_id,)).fetchone()
    if existing is None:
        return {"document_id": document_id, "attempted": False,
                "reason": "no classification row"}
    pages = [dict(r) for r in conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ?"
        " ORDER BY page_no", (document_id,))]
    if not pages:
        return {"document_id": document_id, "attempted": False,
                "reason": "no page text ingested"}
    meta = extract_cover_metadata(pages)

    assignments: list[str] = []
    params: list[object] = []
    result: dict = {"document_id": document_id, "attempted": True}

    if existing["document_number"] is None and meta.document_number is not None:
        family = family_from_identifier(meta.document_number.value)
        assignments += ["document_number = ?", "standard_family = ?",
                        "document_number_evidence = ?"]
        params += [meta.document_number.value, family, _evidence_json(
            meta.document_number, method="cover_page_match")]
        result["document_number"] = meta.document_number.value
        result["document_number_page"] = meta.document_number.page

    if existing["revision"] is None and meta.revision is not None:
        assignments += ["revision = ?", "revision_evidence = ?"]
        params += [meta.revision.value, _evidence_json(
            meta.revision, method="cover_page_match")]
        result["revision"] = meta.revision.value
        result["revision_page"] = meta.revision.page

    if existing["effective_date"] is None and meta.effective_date is not None:
        assignments += ["effective_date = ?", "effective_date_evidence = ?"]
        params += [meta.effective_date.value, _evidence_json(
            meta.effective_date, method="cover_page_match")]
        result["effective_date"] = meta.effective_date.value
        result["effective_date_page"] = meta.effective_date.page

    if not assignments:
        result["changed"] = False
        return result
    with conn:
        conn.execute(
            f"UPDATE document_classification SET {', '.join(assignments)}"
            " WHERE document_id = ?", [*params, document_id])
    result["changed"] = True
    return result


def _evidence_json(field: CoverField, *, method: str) -> str:
    import json
    return json.dumps({"page": field.page, "quote": field.quote,
                       "method": method})


# ------------------------------------------------------------- inventory read

def _cited_identifiers(*, allowed_document_ids: frozenset[str]) -> list[str]:
    """Every standard identifier cited by any CONTRACTOR_SUBMITTAL the caller
    may read, one per standard, as written - the union `applicability.py`
    computes per submittal, taken here across every submittal at once.

    The identifiers themselves, not exact keys: whether one names a held
    standard is `applicability.find_standard`'s question (#452), so "API RP
    520 Pt-1" counts as citing the API 520 Part I document."""
    from . import standard_ids

    if not allowed_document_ids:
        return []
    marks = ",".join("?" for _ in allowed_document_ids)
    rows = connect().execute(
        f"""SELECT ch.text FROM chunks ch
            JOIN document_classification c ON c.document_id = ch.document_id
            WHERE ch.document_id IN ({marks})
              AND c.document_role = 'CONTRACTOR_SUBMITTAL'""",
        sorted(allowed_document_ids)).fetchall()
    text = " ".join(r["text"] or "" for r in rows)
    out: dict[str, str] = {}
    for ident in datasheets.referenced_standards(text):
        out.setdefault(standard_ids.key(ident), ident)
    return list(out.values())


def inventory_rows(*, allowed_document_ids: frozenset[str],
                   include_superseded: bool = True) -> list[dict]:
    """One row per COMPANY_STANDARD the caller may read: family, number,
    revision, effective date, source file hash, licence status, and whether
    any submittal under the caller's own grants cites it.

    `standards.list_standards` already assembles the scoped, permission-
    filtered base rows; this adds the inventory axes on top rather than
    re-deriving the scope query, so the two can never disagree about which
    documents are in scope.
    """
    from .applicability import find_standard, library_identifier

    ensure_schema()
    base = standards.list_standards(
        allowed_document_ids=allowed_document_ids,
        include_superseded=include_superseded)
    if not base:
        return []
    ids = [row["id"] for row in base]
    marks = ",".join("?" for _ in ids)
    extra = {r["document_id"]: r for r in dicts_at_once(connect(),
        f"""SELECT c.document_id, c.standard_family, c.licence_status,
                   d.sha256
            FROM document_classification c
            JOIN documents d ON d.id = c.document_id
            WHERE c.document_id IN ({marks})""", ids)}
    cited = _cited_identifiers(allowed_document_ids=allowed_document_ids)

    out = []
    for row in base:
        info = extra.get(row["id"], {})
        identifier = row.get("document_number") or library_identifier(
            row.get("filename") or "") or ""
        family = info.get("standard_family") or family_from_identifier(identifier)
        licence = info.get("licence_status") or default_licence_status(
            family, held=True)  # a row here is, by construction, held
        out.append({
            **row,
            "standard_family": family,
            "licence_status": licence,
            "source_file_sha256": info.get("sha256"),
            "cited_by_submittal": any(find_standard([row], c) is not None for c in cited),
        })
    return out


# --------------------------------------------------- cited but not held

#: The papers whose citations make the missing list, by recorded role: a contractor's submittal, and (second reviewer, 2 Dec 2026) a
#: paper the COMPANY issued for review, a contract document or a specification: a rule book it names that is not held is missing too.
_CITING_ROLES = {"CONTRACTOR_SUBMITTAL": "submittal", "CONTRACT_DOCUMENT": "company paper", "SPECIFICATION": "company paper"}


def _submittal_citations(*, allowed_document_ids: frozenset[str],
                         families: frozenset[str] = frozenset()) -> list[dict]:
    """One row per standard identifier cited by a CONTRACTOR_SUBMITTAL, a
    CONTRACT_DOCUMENT or a SPECIFICATION the caller may read, attributed to the
    document it was read from. `families`: the held rule books' families, read
    in the paper too (`standard_ids.held_family`)."""
    out: list[dict] = []
    for row in _citing_papers(allowed_document_ids):
        for identifier in _cited_in(row["id"], (row["chunk_signature"], row["held"]), families)[0]:
            out.append({
                "identifier": identifier, "source_type": _CITING_ROLES[row["document_role"]],
                "document_id": row["id"], "filename": row["filename"],
            })
    return out


def named_by_submittals(allowed_document_ids: frozenset[str]) -> list[list[str]]:
    """For each contractor's paper the caller may read, the standards its own text names (`datasheets.referenced_standards`' answer): from
    what is remembered of each paper. The Dashboard asks this again and again; it read and searched every paper's whole text each time."""
    return [_cited_in(row["id"], (row["chunk_signature"], row["held"]), frozenset())[0]
            for row in _citing_papers(allowed_document_ids, ("CONTRACTOR_SUBMITTAL",))]


def _citing_papers(allowed_document_ids: frozenset[str], wanted: Iterable[str] | None = None) -> list:
    """The papers among these whose citations count (`_CITING_ROLES`, or only the `wanted` ones), each with the mark of its text."""
    wanted = list(_CITING_ROLES if wanted is None else wanted)
    if not allowed_document_ids:
        return []
    marks = ",".join("?" for _ in allowed_document_ids)
    roles = ",".join("?" for _ in wanted)
    return dicts_at_once(connect(),
        f"""SELECT d.id, d.filename, d.chunk_signature, c.document_role,
                   (SELECT COUNT(*) || ':' || COALESCE(MAX(ch.rowid), 0) FROM chunks ch WHERE ch.document_id = d.id) AS held
            FROM documents d JOIN document_classification c ON c.document_id = d.id
            WHERE d.id IN ({marks})
              AND c.document_role IN ({roles})
            ORDER BY d.id""",
        [*sorted(allowed_document_ids), *wanted])


#: (database, paper) -> its text's mark, and for each set of held families asked with (two callers may hold different rule books) the
#: standards it names. A paper is read again only when its text or the families changed: reading every contract at every opening of the page
#: held all other pages up (24 Dec 2026). Names only, for a paper the caller may read (the caller's scope chooses the papers above; nothing
#: here widens it). `citations_ahead` fills it after a start, from what the database remembers (`paper_citations`) where the paper's text,
#: the families and the reader itself are the same: after a restart no paper is read again.
_citations: dict[tuple[str, str], tuple[tuple, dict[frozenset[str], list[str]]]] = {}
STORE_WAIT_MS = 200  # a page never waits longer than this for another writer; the names are then read again after the next restart
MOST_FAMILY_SETS = 4  # sets of families remembered per paper, the oldest goes first
_reading = threading.Lock()  # two requests never read one paper twice


def _cited_in(document_id: str, mark: tuple, families: frozenset[str]) -> tuple[list[str], bool]:
    """(the standards this paper names, whether it had to be read now)."""
    from . import helper_process
    from .config import settings

    key = (str(settings.db_path), document_id)

    def remembered() -> list[str] | None:
        known = _citations.get(key)
        return known[1].get(families) if known is not None and known[0] == mark else None

    if (names := remembered()) is not None:
        return names, False
    with _reading:
        if (names := remembered()) is not None:
            return names, False
        names = _stored_citations(document_id, mark, families)
        if read_now := names is None:
            names = helper_process.LOOKUP.run(read_citations, document_id, families)
        known = _citations.get(key)
        others = known[1] if known is not None and known[0] == mark else {}
        _citations[key] = (mark, {**dict(list(others.items())[1 - MOST_FAMILY_SETS:]), families: names})
    if read_now:  # outside the turn: a page waiting for another paper never waits for this write
        _store_citations(document_id, mark, families, names)
    return names, read_now


@schema_once
def ensure_citations_schema() -> None:
    """What each paper names, kept over a restart. Written only by `_store_citations`; a row goes with its paper."""
    conn = connect()
    with conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS paper_citations (
                document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                families TEXT NOT NULL, mark TEXT NOT NULL, names TEXT NOT NULL, read_at TEXT NOT NULL,
                PRIMARY KEY (document_id, families))""")


#: The modules whose code decides what `read_citations` finds: the reader, and the units that tell "Part 1 and 2" from "1 and 2 bar".
#: `test_app_speed_lookups` runs a reading and fails when it enters a module that is not named here.
CITATION_READER = ("standard_ids", "claims", "numparse", "rate_units", "time_units", "unit_case")


@lru_cache(maxsize=1)
def _citation_reader_mark() -> str:
    """Changes when the reader's own code or its vocabulary file does: what an older reader found is then read again."""
    files = [*(Path(__file__).with_name(f"{name}.py") for name in CITATION_READER), standard_ids.VOCABULARY_PATH]
    return hashlib.sha256(b"\0".join(f.read_bytes() for f in files)).hexdigest()[:16]


def _stored_mark(mark: tuple) -> str:
    return json.dumps([_citation_reader_mark(), *mark])


def _stored_citations(document_id: str, mark: tuple, families: frozenset[str]) -> list[str] | None:
    """What the database remembers of this paper, only when its text, the families and the reader are the same; else None."""
    try:
        row = connect().execute(
            "SELECT names FROM paper_citations WHERE document_id = ? AND families = ? AND mark = ?",
            (document_id, json.dumps(sorted(families)), _stored_mark(mark))).fetchone()
    except sqlite3.Error:  # no table yet (`_store_citations` makes it), or it cannot be read just now: the paper itself is read
        return None
    return json.loads(row["names"]) if row is not None else None


def _store_citations(document_id: str, mark: tuple, families: frozenset[str], names: list[str]) -> None:
    """Remember them. A paper deleted meanwhile, or a database busy with another writer, costs only a second reading later."""
    conn = connect()
    if conn.in_transaction:
        return  # never commit a caller's unfinished work
    stored = _stored_mark(mark)
    waits = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    try:
        conn.execute(f"PRAGMA busy_timeout = {STORE_WAIT_MS}")
        ensure_citations_schema()
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO paper_citations (document_id, families, mark, names, read_at) VALUES (?, ?, ?, ?, ?)",
                (document_id, json.dumps(sorted(families)), stored, json.dumps(names),
                 datetime.now(UTC).isoformat(timespec="seconds")))
            conn.execute(
                "DELETE FROM paper_citations WHERE document_id = ? AND (mark != ? OR rowid NOT IN "
                "(SELECT rowid FROM paper_citations WHERE document_id = ? ORDER BY rowid DESC LIMIT ?))",
                (document_id, stored, document_id, MOST_FAMILY_SETS))
    except sqlite3.Error as exc:
        log.warning("the standards named in %s were not remembered (%s)", document_id, type(exc).__name__)
    finally:
        conn.execute(f"PRAGMA busy_timeout = {waits}")


def read_citations(document_id: str, families: frozenset[str]) -> list[str]:
    """The standards one paper's text names, in reading order (in the look-up process when the server asks)."""
    rows = connect().execute("SELECT text FROM chunks WHERE document_id = ? ORDER BY ordinal", (document_id,)).fetchall()
    return list(standard_ids_cited(" ".join(r["text"] or "" for r in rows), families))


def standard_ids_cited(text: str, families: frozenset[str]) -> list[str]:
    """The standards named in `text`, with the held families read too."""
    return standard_ids.cited_standards(text or "", families)


def held_families(library: list[dict]) -> frozenset[str]:
    """The issuing families of the held company standards the caller may read (`library` is already that list): the same filter as a
    review's plan (`aim_review.book_names.held_identifiers`: no equipment word, four letters or more)."""
    from . import standard_ids
    from .aim_review import book_names

    books = [{**e, "document_role": "COMPANY_STANDARD"} for e in library]  # `list_standards` holds that role only
    with standard_ids.readable_books(e["id"] for e in books):
        return frozenset(f for i in book_names.held_identifiers(books) if (f := standard_ids.held_family(i)))


def _requirement_citations(*, allowed_document_ids: frozenset[str]) -> list[dict]:
    """One row per normative reference a COMPANY_STANDARD's own requirement
    text names, attributed to the clause/page it was read from.

    Scoped to NON-SUPERSEDED standards only (`c.superseded_by IS NULL`) - the
    same currency rule `standards.selectable_standard_ids` applies elsewhere:
    a superseded revision's own citations are history, not a live gap to
    report.
    """
    from .requirements_3b import APPLICABILITY_TRIGGER, cited_document

    if not allowed_document_ids:
        return []
    marks = ",".join("?" for _ in allowed_document_ids)
    rows = connect().execute(
        f"""SELECT r.standard_document_id, d.filename, r.clause, r.page,
                   COALESCE(r.source_text, r.requirement_text) AS text
            FROM standard_requirements r
            JOIN document_classification c
                ON c.document_id = r.standard_document_id
            JOIN documents d ON d.id = r.standard_document_id
            WHERE r.standard_document_id IN ({marks})
              AND c.document_role = 'COMPANY_STANDARD'
              AND c.superseded_by IS NULL
              AND r.superseded_at IS NULL
              AND r.requirement_type = ?""",
        [*sorted(allowed_document_ids), APPLICABILITY_TRIGGER]).fetchall()

    out: list[dict] = []
    for row in rows:
        identifier = cited_document(row["text"] or "")
        if identifier is None:
            continue
        # A deferral names A DOCUMENT; only one the citation reader recognises
        # as a standard - an issuing body and a number (#623) - can be held or
        # missing. `cited_document` takes any upper-case designation, so "HVAC"
        # or "CMP" after "in accordance with" was listed as a missing standard.
        # The designation itself first, else the first standard the sentence
        # names ("per the HVAC design guide, SAES-K-001" names SAES-K-001).
        found = standard_ids.find_citations(identifier) or standard_ids.find_citations(row["text"] or "")
        if not found:
            continue
        identifier = found[0][0]
        out.append({
            "identifier": identifier, "source_type": "requirement",
            "document_id": row["standard_document_id"],
            "filename": row["filename"], "clause": row["clause"],
            "page": row["page"],
        })
    return out


def _review_citations(*, allowed_document_ids: frozenset[str]) -> list[dict]:
    """One row per standard a GENERAL REVIEW found its paper citing and not held (`aim_review.book_names.WHY_CITED_NOT_HELD`: the
    name read on the paper, its quote verified by code there), from the latest finished review of each paper the caller may read
    (owner directive "goals first", 6 Dec 2026: the review lists such a book on its first sheet, and it is missing here too)."""
    import json

    from .aim_review.book_names import STANDARD, WHY_CITED_NOT_HELD, reference_kind
    from .aim_review_store import RUNS

    if not allowed_document_ids:
        return []
    conn = connect()
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (RUNS,)).fetchone() is None:
        return []
    marks = ",".join("?" for _ in allowed_document_ids)
    rows = conn.execute(
        f"""SELECT r.paper_document_id, r.not_held_json, d.filename FROM {RUNS} r
            JOIN documents d ON d.id = r.paper_document_id
            WHERE r.status = 'done' AND r.paper_document_id IN ({marks})
              AND r.created_at = (SELECT MAX(x.created_at) FROM {RUNS} x
                                  WHERE x.paper_document_id = r.paper_document_id AND x.status = 'done')""",
        sorted(allowed_document_ids)).fetchall()
    out: list[dict] = []
    for row in rows:
        try:
            named = json.loads(row["not_held_json"] or "[]")
        except (TypeError, ValueError):
            continue
        for n in named if isinstance(named, list) else []:
            name = " ".join(str(n.get("name") or "").split()) if isinstance(n, dict) else ""
            if name and n.get("why") == WHY_CITED_NOT_HELD and reference_kind(name) == STANDARD:  # W37: a project number is no standard
                out.append({"identifier": name, "source_type": "general review",
                            "document_id": row["paper_document_id"], "filename": row["filename"]})
    return out


def cited_but_not_held(*, allowed_document_ids: frozenset[str]) -> list[dict]:
    """Every standard cited by a submittal, a company paper or a SAES requirement that is NOT
    in the local library, with where it was cited - the missing list for
    the CRS and for the owner to take to the standards body.

    ONE HOME FOR THE MATCHING RULE, reusing `applicability.find_standard`
    exactly as `applicability.missing_references` does (#452; that function's own
    docstring: two independent copies of this rule disagreed about whether a
    submittal citation was a document id or an identifier, and one of them
    reported six held standards as missing). Matching here is by-name against
    the SAME held library `standards.list_standards` returns, so a standard
    reported "cited but not held" here can never be one this system actually
    has under a different key.

    Each returned row groups every citation for the SAME cited identifier
    (a standard can be cited by more than one submittal, or by more than one
    requirement) under one entry, listing every place it was cited - never
    one row per citation, which would make "3 mentions of API 610" look like
    three different missing standards. "The same" is `standard_ids.key`: two
    spellings of one standard ("API RP 520 Pt-1", "API 520 Part 1") are one row.
    What is no standard's name at all, and spellings only a person would join, are settled by `cited_names`.
    """
    from . import cited_names, standard_ids
    from .standard_finder import StandardFinder

    library = standards.list_standards(
        allowed_document_ids=allowed_document_ids, include_superseded=True)
    citations = (
        _submittal_citations(allowed_document_ids=allowed_document_ids, families=held_families(library))
        + _requirement_citations(allowed_document_ids=allowed_document_ids)
        + _review_citations(allowed_document_ids=allowed_document_ids))

    held = StandardFinder(library)  # `applicability.find_standard`'s answer, each held name read once
    by_key: dict[str, dict] = {}
    for citation in citations:
        if held.find(citation["identifier"]) is not None:
            continue  # held - not a gap
        identifier, _why = cited_names.read(citation["identifier"])
        if identifier is None:
            continue  # a pressure class, a line of a form, a family with no number: nothing anybody could buy
        key = standard_ids.key(identifier)
        if not key or held.find(identifier) is not None:
            continue
        entry = by_key.setdefault(key, {
            "identifier": identifier,
            "standard_family": family_from_identifier(identifier),
            "licence_status": default_licence_status(
                family_from_identifier(identifier), held=False),
            "cited_by": [],
            "cited_as": [],  # every spelling met: a request may have been made under any of them
        })
        if citation["identifier"] not in entry["cited_as"]:
            entry["cited_as"].append(citation["identifier"])
        entry["cited_by"].append({
            k: v for k, v in citation.items() if k != "identifier"})

    return sorted(by_key.values(), key=lambda e: e["identifier"])
