"""Is a CONTRACT paper COMMERCIAL or TECHNICAL? (owner, 2 Dec 2026: "equipment standards only when the paper is technical"; review B of
#2065: a passing equipment word on page 1 made a payment schedule technical, and a fabrication specification came out commercial).

Decided by the paper's own TITLE first, then its HEADING lines, then its body; by code, no model:
  1. the titles (the recorded title, the split title of a merged file's part, the file name): a commercial word (payment, price,
     liquidated damages, disputes, insurance, taxes, HSE, general terms or conditions, bonds, termination...) makes it COMMERCIAL
     whatever equipment word follows, unless the same line holds a technical word too (then that line decides nothing); a technical word (specification, datasheet, welding, NDE, hydrotest, fabrication,
     design, drawing, P&ID, inspection and test...) or an equipment type of the app's vocabulary makes it TECHNICAL;
  2. the same reading of the first heading lines of page 1, when the titles decide nothing;
  3. only when neither decides: a cited held book of the equipment-design role is TECHNICAL; the body's lines are counted (lines with a
     technical word or an equipment type, lines with a commercial word): TECHNICAL when the technical lines clearly dominate (at least
     MIN_TECH_LINES and at least twice the commercial ones), or when the stored equipment reading or the last review's equipment type
     names a type and the technical lines outnumber the commercial ones. Otherwise COMMERCIAL.
The words are data of this module, English, case-insensitive; nothing here names a client, a standard or a document. Read-only.
"""

from __future__ import annotations

import re

COMMERCIAL, TECHNICAL = "commercial", "technical"
#: Body reading (step 3): technical when at least this many lines read technical and twice as many as read commercial.
MIN_TECH_LINES = 3
HEADING_LINES = 4  # the first non-empty lines of page 1 read as headings
BODY_PAGES = 20  # the body is counted on its first pages only

_COMMERCIAL = re.compile(
    r"\b(?:payments?|prices?|pricing|liquidated damages|delay damages|disputes?|arbitration|insurances?|tax(?:es|ation)?|hse"
    r"|health (?:and )?safety|safety and environment|general (?:terms|conditions)|conditions of (?:the )?contract"
    r"|form of (?:the )?agreement|bonds?|termination|invoic(?:e|es|ing)|retention|penalt(?:y|ies))\b"
)
_TECHNICAL = re.compile(
    r"\b(?:technical|specifications?|datasheets?|data sheets?|welding|welds?|nde|ndt|non destructive|hydro ?tests?|hydrostatic"
    r"|pressure tests?|fabrication|design|drawings?|p ?& ?id|p and id|inspection and test|itp|nozzles?)\b"
)


def norm(text: str) -> str:
    """Lower case, a file extension dropped, separators and punctuation as spaces ('&' kept)."""
    t = re.sub(r"\.[a-z0-9]{1,5}$", "", str(text or "").casefold())
    return " ".join(re.sub(r"[_\-/.,;:()\[\]]+", " ", t).split())


def _equipment(line: str) -> bool:
    from app import subject_scope

    from . import library as L

    return any(L.type_id_of(n) for n in subject_scope.vocabulary().equipment_in(line))


def line_reads(line: str) -> str | None:
    """One normalised line: COMMERCIAL (a commercial word, no technical word), TECHNICAL (a technical word or an equipment type, no
    commercial word), or None (neither, or a commercial AND a technical word: "HSE specification" decides nothing)."""
    comm, tech = bool(_COMMERCIAL.search(line)), bool(_TECHNICAL.search(line))
    if comm and tech:
        return None
    if comm:
        return COMMERCIAL
    return TECHNICAL if tech or _equipment(line) else None


def read_lines(lines: list[str]) -> str | None:
    """COMMERCIAL or TECHNICAL when the lines that decide all say so; None when none decides or they disagree (the next step reads)."""
    said = {line_reads(norm(x)) for x in lines if str(x or "").strip()} - {None}
    return said.pop() if len(said) == 1 else None


def headings(conn, paper_id: str) -> list[str]:
    row = conn.execute(
        "SELECT text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT 1",
        (str(paper_id),),
    ).fetchone()
    lines = [ln for ln in str((row or [""])[0] or "").splitlines() if ln.strip()]
    return lines[:HEADING_LINES]


def body_counts(conn, paper_id: str) -> tuple[int, int]:
    """(lines that read technical, lines that read commercial) on the paper's first BODY_PAGES pages."""
    rows = conn.execute(
        "SELECT text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT ?",
        (str(paper_id), BODY_PAGES),
    ).fetchall()
    tech = comm = 0
    for r in rows:
        for line in str(r[0] or "").splitlines():
            n = norm(line)
            if not n:
                continue
            said = line_reads(n)
            comm += said == COMMERCIAL
            tech += said == TECHNICAL
    return tech, comm


def decide(
    conn, paper_id: str, titles: list[str], typed: bool, cites_design: bool
) -> str:
    """COMMERCIAL or TECHNICAL (see the module note). `typed`: the stored equipment reading or the last review names a type;
    `cites_design`: the paper cites a held book of the equipment-design role."""
    for lines in (titles, headings(conn, paper_id)):
        found = read_lines(lines)
        if found:
            return found
    if cites_design:
        return TECHNICAL
    tech, comm = body_counts(conn, paper_id)
    if tech >= MIN_TECH_LINES and tech >= 2 * comm:
        return TECHNICAL
    return TECHNICAL if typed and tech > comm else COMMERCIAL
