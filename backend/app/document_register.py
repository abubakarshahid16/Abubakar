"""THE DOCUMENT REGISTER'S READER (owner, 2 Dec 2026 20:15 PKT: "the Documents page works like a document controller's register").

One row per document: number, title, revision, type, discipline, originator, status, date. Every value is READ from the file name and
the FIRST PAGE, and each comes with where it was read. NOTHING IS INVENTED: a value that is not there, or that the first page states
in two different ways, stays blank and is flagged "could not be read" with the reason.

THE NUMBER SHAPES are regexes here (the shapes only; never a real number): an EPC document number
`<6 digits><letter>-<4 digits>-<2 letters>-<4 digits>-<4 digits>-<3 digits>` and a correspondence number
`<5 digits>-<letters>-<letters>-<CFC|TQ|IQ>-<5 digits>`; else a number written on a "Document No." line (the submittal reader's own
label, `classification._DOC_NUMBER`). The revision is written "Rev 04", "Rev. B", "Revision 2", "REV: 0".

THE TYPES come from the client's document groups (`document_groups`, the local file in the data folder: never in code or tests),
plus Contract, Standard, Correspondence (TQ, CFC, IQ, letter), P&ID and Unknown. Unknown is a real answer and never refused. A type
is stored as an id (a group id such as "g07", a kind of the one kind list, or one of the fixed ids below) and its words are looked up
when shown, so a group's name is read from the local file at runtime and never written anywhere else.

THE TYPE BUTTONS (owner item 9) group the types into twelve plain words (`BUTTONS`, `button_of`).

Pure: no database, no network, no model. `document_register_store` stores and links; `document_register_list` lists and counts.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)

READER_VERSION = "register-reader-v1"
#: Written in the field history for a value the reader filled (a person's change names the person).
BY_READER = "the register reader"
NOT_READ = "could not be read"

#: API name -> column of `document_classification`. One list, so the reader, the store, the list and the edit route cannot disagree.
FIELDS: dict[str, str] = {
    "number": "document_number",
    "title": "title",
    "revision": "revision",
    "type": "register_kind",
    "discipline": "discipline",
    "originator": "originator",
    "status": "issue_status",
    "date": "document_date",
}
COLUMNS = tuple(FIELDS.values())
WORDS: dict[str, str] = {
    "number": "Number",
    "title": "Title",
    "revision": "Revision",
    "type": "Type",
    "discipline": "Discipline",
    "originator": "Originator",
    "status": "Status",
    "date": "Date",
}

# ------------------------------------------------------------------ the number shapes (shapes only: tests use invented numbers)

EPC_NUMBER = re.compile(r"(?<![A-Za-z0-9])(\d{6}[A-Za-z]-\d{4}-[A-Za-z]{2}-\d{4}-\d{4}-\d{3})(?!\d)")
CORRESPONDENCE_NUMBER = re.compile(
    r"(?<![A-Za-z0-9])(\d{5}-[A-Za-z]+-[A-Za-z]+-(CFC|TQ|IQ)-\d{5})(?!\d)", re.IGNORECASE
)
#: "Rev 04", "Rev.04", "REV: B", "Revision 2", "Rev No. 3", "_Rev04". A value that is a word ("Rev No", "Revision History") is no
#: revision: the value is one or two letters with up to three digits after, or one to three digits, standing alone, on the label's
#: own line (a table's "REV" header over a column of numbers is not one revision).
#: The value has a REAL revision shape (review A of #2094: "Rev up to date" is no revision UP, "Revision: ID 4" no ID, "Rev Ex" no
#: EX): one to three digits, ONE capital letter, or one or two capital letters with one to three digits (C01, AB2). The label is read
#: in any case; the value's letters must be capitals.
REVISION = re.compile(
    r"(?<![A-Za-z0-9])(?i:rev(?:ision)?)(?:[ \t._:#-]*(?i:no\b\.?|number\b))?[ \t._:#-]*(\d{1,3}|[A-Z]{1,2}\d{1,3}|[A-Z])(?![A-Za-z0-9])"
)
_NOT_A_REVISION: frozenset[str] = frozenset()
#: Where a number may come from and still be LINKED as a revision (review A of #2094, M3): the file name, the first page's own
#: number line, or a person.
WHERE_FILE_NAME = "file name"
WHERE_NUMBER_LINE = "first page, the Document No. line"
WHERE_OUR_REF = "first page, the Our Ref line"
WHERE_BY_HAND = "set by hand"
LINKABLE_WHERE = (WHERE_FILE_NAME, WHERE_NUMBER_LINE, WHERE_OUR_REF, WHERE_BY_HAND)
#: The first page's own number line (`_own_numbers`). "Ref:" alone is not one (a query form's "Ref:" often cites another query).
_OWN_NUMBER_LINE = re.compile(
    r"^[ \t]*(?P<label>(?:contractor[ \t]+)?doc(?:ument)?\.?[ \t]*(?:no\b\.?|number)|data[ \t]*sheet[ \t]*no\b\.?"
    r"|our[ \t]+ref(?:erence)?\b\.?(?:[ \t]*no\b\.?)?|code|(?:tq|cfc|iq)[ \t]*(?:no\b\.?|number))"
    r"[ \t]*[:.#]?[ \t]*(?P<v>\S+)",
    re.IGNORECASE | re.MULTILINE,
)
_TITLE_LINE = re.compile(r"^[ \t]*(?:document[ \t]+)?title[ \t]*[:\-][ \t]*(?P<v>\S[^\n]*?)[ \t]*$", re.IGNORECASE | re.MULTILINE)
_DISCIPLINE_LINE = re.compile(r"^[ \t]*discipline[ \t]*[:\-][ \t]*(?P<v>\S[^\n]*?)[ \t]*$", re.IGNORECASE | re.MULTILINE)
_ORIGINATOR_LINE = re.compile(
    r"^[ \t]*(?:originator|originated[ \t]+by|contractor|vendor|supplier)[ \t]*(?:name)?[ \t]*[:\-][ \t]*(?P<v>\S[^\n]*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_STATUS_LINE = re.compile(
    r"^[ \t]*(?:status|issue[ \t]+status|document[ \t]+status|purpose[ \t]+of[ \t]+issue|issue[ \t]+purpose)[ \t]*[:\-][ \t]*"
    r"(?P<v>\S[^\n]*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_DATE_LINE = re.compile(
    r"^[ \t]*(?:date|issue[ \t]+date|date[ \t]+of[ \t]+issue|rev(?:ision)?\.?[ \t]+date)[ \t]*[:\-][ \t]*(?P<v>\S[^\n]*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
#: A first-page line is a cell: a run of 3+ spaces ends it ("Title: X      Sheet 1 of 4").
_CELL_END = re.compile(r"[ \t]{3,}")
_TITLE_LINES = 12
_MAX_VALUE = 150

# ------------------------------------------------------------------ the types

CONTRACT, STANDARD, PID, UNKNOWN = "contract", "standard", "pid", "unknown"
TQ, CFC, IQ, LETTER = "tq", "cfc", "iq", "letter"
#: The fixed types beside the client's groups and the kind list, with their words.
FIXED_TYPES: dict[str, str] = {
    CONTRACT: "Contract",
    STANDARD: "Standard",
    PID: "P&ID",
    TQ: "Technical query (TQ)",
    CFC: "Conflict finding clarification (CFC)",
    IQ: "Information query (IQ)",
    LETTER: "Letter",
    "company_procedure": "Company procedure or regulation",
    "list": "List or register",
    "requisition": "Requisition or purchase order",
    "design_paper": "Design paper, type unclear",
    UNKNOWN: "Unknown",
}
#: The type buttons, in the owner's order, with their plain words (owner item 9).
BUTTONS: tuple[tuple[str, str], ...] = (
    ("contract", "Contract"),
    ("standard", "Standard"),
    ("company", "Company procedures and regulations"),
    ("datasheet", "Datasheet"),
    ("procedure", "Procedure"),
    ("drawing", "Drawing"),
    ("pid", "P&ID"),
    ("calculation", "Calculation"),
    ("specification", "Specification"),
    ("study", "Studies and reports"),
    ("list", "Lists and registers"),
    ("requisition", "Requisition"),
    ("design", "Design paper, type unclear"),
    ("correspondence", "Letters and messages"),
    ("submittal", "Submittal"),
    ("other", "Type unclear"),
)
BUTTON_IDS = tuple(b for b, _w in BUTTONS)
#: Two ids, one fact for a reader: nobody knows yet what the paper is (owner, 24 Dec 2026: no catch-all group). Every page shows them as one.
SHOWN_AS = {"design": "other"}
#: A base kind (of the kind list or the fixed types) -> its button. Anything else falls to the role, then "other".
_BUTTON_OF_KIND = {
    "contract": "contract",
    "standard": "standard",
    "datasheet": "datasheet",
    "procedure": "procedure",
    "drawing": "drawing",
    "pid": "pid",
    "calculation": "calculation",
    "specification": "specification",
    "hazop": "study",
    "study": "study",
    "report": "study",
    "company_procedure": "company",
    "list": "list",
    "requisition": "requisition",
    "design_paper": "design",
    "tq": "correspondence",
    "cfc": "correspondence",
    "iq": "correspondence",
    "letter": "correspondence",
    "transmittal": "correspondence",
}
#: A client group with no kind of the list is placed by its family.
_BUTTON_OF_FAMILY = {"drawing_diagram": "drawing", "datasheet": "datasheet", "study_calculation": "study"}
#: "Piping and instrument diagram" in its usual spellings (the class pattern `classification.DOC_CLASS_PATTERNS` uses).
_PID = re.compile(r"\bp\s?&\s?id(?:s)?\b|\bp&ids?\b|\bpids?\b|\bpiping\s+(?:and|&)\s+instrument", re.IGNORECASE)


def _groups() -> dict:
    """The groups a paper may be placed in: the client's own list when its local file is there, else the repository's examples."""
    from . import document_groups

    try:
        data = document_groups.table()
    except document_groups.DocumentGroupsError:
        return {}
    groups = data.get("groups") or {}
    local = set(data.get("local_groups") or [])
    return {g: r for g, r in groups.items() if g in local} if local else dict(groups)


def types() -> list[dict]:
    """Every type an engineer may choose, with its words and its button: the client's groups (read now from the local file), the
    kinds of the one kind list, then the fixed types. Ids only are stored."""
    from . import kind_list

    out: list[dict] = []
    seen: set[str] = set()
    for gid, row in _groups().items():
        out.append({"id": gid, "label": str(row.get("label") or gid), "button": button_of(gid, None)})
        seen.add(gid)
    for kid, row in kind_list.kinds().items():
        if kid not in seen and kid not in FIXED_TYPES:
            out.append({"id": kid, "label": row["label"], "button": button_of(kid, None)})
            seen.add(kid)
    for kid, words in FIXED_TYPES.items():
        if kid not in seen:
            out.append({"id": kid, "label": words, "button": button_of(kid, None)})
    return out


def label_of(kind: str | None) -> str | None:
    """The words of a stored type id (None for none stored). An id no list holds any more is shown as itself, never dropped."""
    if not kind:
        return None
    from . import kind_list

    group = _groups().get(kind)
    if group:
        return str(group.get("label") or kind)
    if kind in FIXED_TYPES:
        return FIXED_TYPES[kind]
    row = kind_list.row(kind)
    return row["label"] if row else kind


def known_type(kind: str) -> bool:
    return any(t["id"] == kind for t in types())


#: What a paper IS outranks the broad "contract document" role: a drawing, a P&ID or a letter in a contract package is still a
#: drawing, a P&ID or a letter (owner C.10 and C.6, 6 Dec 2026: one answer for the register, the Dashboard, Chat, the drawing / P&ID
#: counts and the review page's paper picker).
_KIND_OUTRANKS_CONTRACT_ROLE = frozenset({"drawing", "pid", "correspondence"})


def button_of(kind: str | None, role: str | None) -> str:
    """The button a document falls under. The role an administrator set decides Standard, and Contract unless the type says the paper
    is a drawing, a P&ID or a letter; else the type's base kind; else a contractor submittal is Submittal and a specification role is
    Specification; everything else is Other."""
    if role == "COMPANY_STANDARD":
        return "standard"
    if role == "CONTRACT_DOCUMENT":
        own = button_of(kind, None) if kind else "other"
        return own if own in _KIND_OUTRANKS_CONTRACT_ROLE else "contract"
    base = kind
    group = _groups().get(kind or "")
    if group:
        base = group.get("kind") or None
        if base is None:
            fam = _BUTTON_OF_FAMILY.get(str(group.get("family") or ""))
            if fam:
                return fam
    hit = _BUTTON_OF_KIND.get(str(base or ""))
    if hit:
        return hit
    if role == "SPECIFICATION":
        return "specification"
    if role == "CONTRACTOR_SUBMITTAL":
        return "submittal"
    return "other"


# ------------------------------------------------------------------ reading


@dataclass(frozen=True)
class Reading:
    """One field: its value and where it was read, or why it could not be read."""

    value: str | None
    where: str | None = None
    why: str | None = None
    #: A value SEEN but not taken (a number quoted on the first page outside its Document No. line): shown, never stored as the
    #: field, never linked.
    seen: str | None = None

    @property
    def read(self) -> bool:
        return self.value is not None

    def as_evidence(self) -> dict:
        if self.read:
            return {"read": True, "where": self.where, "reader": READER_VERSION}
        out = {"read": False, "why": self.why or NOT_READ, "reader": READER_VERSION}
        if self.seen:
            out["seen"] = self.seen
        return out


@dataclass(frozen=True)
class RegisterReading:
    fields: dict[str, Reading] = field(default_factory=dict)  # API name -> Reading

    def value(self, name: str) -> str | None:
        r = self.fields.get(name)
        return r.value if r else None


def _clean(value: str) -> str | None:
    v = _CELL_END.split(value.strip())[0].strip(" \t_*.,;:|")
    v = " ".join(v.split())
    if not v or len(v) > _MAX_VALUE or not re.search(r"[A-Za-z0-9]", v):
        return None
    if any(ord(c) < 32 for c in v):
        return None
    return v


def _stem(filename: str) -> str:
    return re.sub(r"\.[A-Za-z0-9]{1,5}$", "", Path(str(filename or "")).name)


def _one(values: list[str], key=lambda v: v.upper()) -> tuple[str | None, bool]:
    """(the value, True) when all the values are one; (None, True) for several different ones; (None, False) for none."""
    distinct = list(dict.fromkeys(values))
    keys = {key(v) for v in distinct}
    if not distinct:
        return None, False
    if len(keys) > 1:
        return None, True
    return distinct[0], True


def _own_numbers(first: str) -> list[tuple[str, str]]:
    """(value, where) of every number on the first page's OWN number lines: "Document No.", "Doc. No.", "Data sheet No.", a
    letter's "Our Ref", a query form's "Code:" or "TQ No.:" field. A value carries a digit and a separator."""
    out = []
    for m in _OWN_NUMBER_LINE.finditer(first):
        v = _clean(m.group("v"))
        label = m.group("label").lower()
        shaped = bool(v) and bool(EPC_NUMBER.fullmatch(v) or CORRESPONDENCE_NUMBER.fullmatch(v))
        # review A of #2094: a bare "Code:" line counts only with a number of a known shape ("Code: 2020-11" is no number); every
        # number line needs a letter as well as a digit and a separator, so a telephone number ("Doc No.: +966-...") or a date
        # is never read as one
        if label == "code" and not shaped:
            continue
        if v and not v.startswith("+") and re.search(r"\d", v) and re.search(r"[A-Za-z]", v) and re.search(r"[-/]", v):
            where = WHERE_OUR_REF if label.startswith("our") else WHERE_NUMBER_LINE
            out.append((v.upper() if EPC_NUMBER.fullmatch(v) or CORRESPONDENCE_NUMBER.fullmatch(v) else v, where))
    return out


#: A TQ / CFC / IQ LABEL anywhere in a file name outside its shaped correspondence number ("CFC-00012 ...", "TQ 7 - ...", "...
#: reply to TQ-000027"): kind and running number, any number of digits and leading zeros.
_LABEL = re.compile(r"(?<![A-Za-z0-9])(TQ|CFC|IQ)[\s_#.-]*(?:no\b\.?[\s_#.-]*)?0*(\d{1,9})(?![0-9])", re.IGNORECASE)


def _labels(stem: str) -> tuple[str, list[re.Match]]:
    """(the file name with its shaped numbers blanked, the labels found in what is left). EPC numbers are blanked too: their
    two-letter code may be TQ or IQ ("...-1234-TQ-0001-..."), which is part of the number, never a label."""
    rest = stem
    for shape in (EPC_NUMBER, CORRESPONDENCE_NUMBER):
        rest = shape.sub(lambda m: " " * len(m.group(0)), rest)
    return rest, list(_LABEL.finditer(rest))


_ATTACHED = re.compile(r"(?<![A-Za-z])(?:attachments?|att|annex(?:es|ures?)?|appendix|appendices|encl(?:osures?)?)(?![A-Za-z])", re.IGNORECASE)
#: The query or its reply itself, sent together with its attachments.
_WITH_IT = re.compile(r"(?<![A-Za-z])(?:repl(?:y|ies)|responses?|with|incl(?:uding)?)(?![A-Za-z])", re.IGNORECASE)


def is_attached_file(filename: str) -> bool:
    """Is this a file that came WITH a query ("<query number>-ATTACHMENT_1")? It carries the query's number and is no revision of it."""
    stem = _stem(filename)
    if not (CORRESPONDENCE_NUMBER.search(stem) or _LABEL.search(stem)) or _WITH_IT.search(stem):
        return False
    return bool(_ATTACHED.search(CORRESPONDENCE_NUMBER.sub(" ", stem)))


def _lead_conflict(stem: str) -> bool:
    """Does a TQ / CFC / IQ label in the file name disagree with its shaped correspondence number: another kind, or another running
    number? The running numbers are compared as INTEGERS (a six-digit "TQ-000027" against "...-TQ-00028" disagrees; "TQ-000028"
    agrees), never as strings of equal shape."""
    shaped = CORRESPONDENCE_NUMBER.search(stem)
    if not shaped:
        return False
    running = int(re.search(r"(\d+)$", shaped.group(1)).group(1))
    return any(m.group(1).upper() != shaped.group(2).upper() or int(m.group(2)) != running for m in _labels(stem)[1])


def read_number(filename: str, first: str) -> Reading:
    """The document's OWN number: from the file name, or from the first page's own number line (`_own_numbers`). A number of a
    known shape quoted elsewhere on the first page (a calculation citing a datasheet) is SEEN, never taken: it would link the
    wrong document as a revision (review A of #2094, M3). Two different numbers in the file name are settled only by the first
    page's own number line; else none is taken."""
    stem = _stem(filename)
    in_name = list(dict.fromkeys(m.group(1).upper() for shape in (EPC_NUMBER, CORRESPONDENCE_NUMBER) for m in shape.finditer(stem)))
    own = _own_numbers(first)
    if len(in_name) == 1 and _lead_conflict(stem):
        if any(number_key(in_name[0]) == number_key(v) for v, _w in own):
            return Reading(in_name[0], WHERE_FILE_NAME)
        return Reading(None, why="a TQ / CFC label in the file name and its number disagree, and the first page's number "
                                 "line does not settle it")
    if len(in_name) == 1:
        return Reading(in_name[0], WHERE_FILE_NAME)
    if len(in_name) > 1:
        agreed = [n for n in in_name if any(number_key(n) == number_key(v) for v, _w in own)]
        if len(agreed) == 1:
            return Reading(agreed[0], WHERE_FILE_NAME)
        return Reading(None, why="the file name holds more than one document number and the first page does not say which is its own")
    values = list(dict.fromkeys(v for v, _w in own))
    keys = {number_key(v) for v in values}
    if len(keys) == 1:
        return Reading(values[0], next(w for v, w in own if v == values[0]))
    if len(keys) > 1:
        return Reading(None, why="the first page's number lines show more than one document number")
    loose = list(dict.fromkeys(m.group(1).upper() for shape in (EPC_NUMBER, CORRESPONDENCE_NUMBER) for m in shape.finditer(first)))
    if loose:
        return Reading(None, why="a number is quoted on the first page but not on its Document No. line: it may be another "
                                 "document's, so it is not taken as this one's", seen=", ".join(loose[:3]))
    return Reading(None, why="no document number of a known shape in the file name or on the first page's number line")


def _revisions(text: str, *, line_start: bool | None = None) -> list[str]:
    """The revision values in the text; `line_start` True: only those written at the start of a line (the document's own
    "Revision:" field), False: only those inside a line (a sentence citing another document's revision)."""
    out = []
    for m in REVISION.finditer(text):
        v = m.group(1).upper()
        if v in _NOT_A_REVISION:
            continue
        starts = text[text.rfind("\n", 0, m.start()) + 1 : m.start()].strip() == ""
        if line_start is None or starts == line_start:
            out.append(v)
    return out


def read_revision(filename: str, first: str) -> Reading:
    value, seen = _one(_revisions(_stem(filename)))
    if value:
        return Reading(value, "file name")
    if seen:
        return Reading(None, why="the file name shows more than one revision")
    # the document's own field ("Revision: B" at the start of a line) before a revision written inside a sentence, which is
    # usually another document's ("... as shown in drawing X Rev. 2")
    value, seen = _one(_revisions(first, line_start=True))
    if value:
        return Reading(value, "first page, the Revision line")
    if not seen:
        value, seen = _one(_revisions(first, line_start=False))
        if value:
            return Reading(value, "first page")
    if seen:
        return Reading(None, why="the first page shows more than one revision (a revision table): which one is current is not read")
    return Reading(None, why="no revision (\"Rev 04\") in the file name or on the first page")


def _labelled(pattern: re.Pattern, first: str) -> list[str]:
    return [v for v in (_clean(m.group("v")) for m in pattern.finditer(first)) if v]


_SUBJECT_LINE = re.compile(r"^[ \t]*(?:subject|re)[ \t]*:[ \t]*(?P<v>\S[^\n]*?)[ \t]*$", re.IGNORECASE | re.MULTILINE)


def read_title(filename: str, first: str, correspondence: bool = False) -> Reading:
    """The Title line; for a letter or a query its Subject line; else the words of the file name (never a leading TQ / CFC label,
    which is a reference, not a title)."""
    value, seen = _one(_labelled(_TITLE_LINE, first), key=lambda v: v.casefold())
    if value:
        return Reading(value, "first page, the Title line")
    if correspondence:
        subject, seen_s = _one(_labelled(_SUBJECT_LINE, first), key=lambda v: v.casefold())
        if subject:
            return Reading(subject, "first page, the Subject line")
        seen = seen or seen_s
    # the shaped numbers go FIRST (an EPC number's code may be TQ or IQ: removing that as a label would break the number), then
    # every TQ / CFC / IQ label (a reference, never a title; a label that conflicts with the code above all), then the revision
    stem = _labels(_stem(filename))[0]
    stem = REVISION.sub(" ", _LABEL.sub(" ", stem))
    from .aim_round2 import ISSUE_CODES

    words = [w for w in re.split(r"[\s_]+|(?<=\s)-|-(?=\s)", stem) if w]
    words = [w.strip("-.") for w in words if w.strip("-.") and w.strip("-.").upper() not in ISSUE_CODES]
    text = " ".join(words).strip()
    if re.search(r"[A-Za-z]{3}", text) and len(text) <= _MAX_VALUE:
        return Reading(text, "file name")
    if seen:
        return Reading(None, why="the first page shows more than one title")
    return Reading(None, why="no Title line on the first page and no words in the file name")


def read_discipline(first: str) -> Reading:
    value, seen = _one(_labelled(_DISCIPLINE_LINE, first), key=lambda v: v.casefold())
    if value:
        return Reading(value, "first page, the Discipline line")
    # A sheet's title ("MECHANICAL DATASHEET") is NOT taken: the form's discipline is not always the subject's (a mechanical sheet
    # of an instrument), and code cannot judge that reliably, so it is left blank (review B of #2094).
    if seen:
        return Reading(None, why="the first page names more than one discipline")
    return Reading(None, why="no Discipline line on the first page")


def read_originator(first: str) -> Reading:
    value, seen = _one(_labelled(_ORIGINATOR_LINE, first), key=lambda v: v.casefold())
    if value:
        return Reading(value, "first page, the Originator line")
    if seen:
        return Reading(None, why="the first page names more than one originator")
    return Reading(None, why="no Originator, Contractor or Vendor line on the first page")


def read_status(filename: str, first: str) -> Reading:
    from .aim_round2 import ISSUE_CODES

    codes = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(sorted(ISSUE_CODES)) + r")(?![A-Za-z0-9])")
    value, seen = _one(codes.findall(_stem(filename)))
    if value:
        return Reading(value, "file name")
    labelled = _labelled(_STATUS_LINE, first)
    value, seen_l = _one(labelled)
    if value:
        return Reading(value.upper() if value.upper() in ISSUE_CODES else value, "first page, the Status line")
    value, seen_p = _one(codes.findall(first))
    if value:
        return Reading(value, "first page")
    if seen or seen_l or seen_p:
        return Reading(None, why="more than one status is shown (a form lists every status): which one is ticked is not read")
    return Reading(None, why="no status (IFR, IFA, IFC, AFC ...) in the file name or on the first page")


def parse_date(text: str) -> str | None:
    """An ISO date when the text writes one date unambiguously; None otherwise (03/04/2025 could be March or April: not read)."""
    t = text.strip()
    tries: list[tuple[int, int, int]] = []
    if m := re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t):
        tries.append((int(m[1]), int(m[2]), int(m[3])))
    elif m := re.search(r"\b(\d{1,2})[-\s.]([A-Za-z]{3,9})[-\s.,]*(\d{4})\b", t):
        mon = _MONTHS.get(m[2][:3].lower())
        if mon:
            tries.append((int(m[3]), mon, int(m[1])))
    elif m := re.search(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})\b", t):
        mon = _MONTHS.get(m[1][:3].lower())
        if mon:
            tries.append((int(m[3]), mon, int(m[2])))
    elif m := re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b", t):
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        if a == b or a > 12:
            tries.append((y, b, a))
        elif b > 12:
            tries.append((y, a, b))
    for y, mo, d in tries:
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return None
    return None


def read_date(first: str) -> Reading:
    raw = _labelled(_DATE_LINE, first)
    parsed = [p for p in (parse_date(v) for v in raw) if p]
    value, seen = _one(parsed)
    if value:
        return Reading(value, "first page, the Date line")
    if seen:
        return Reading(None, why="the first page shows more than one date (a revision table): which one is current is not read")
    if raw:
        return Reading(None, why="the Date line on the first page does not say one date for certain (day and month could swap)")
    return Reading(None, why="no Date line on the first page")


def _title_lines(first: str) -> str:
    return "\n".join([ln.strip() for ln in first.splitlines() if ln.strip()][:_TITLE_LINES])


def _group_type(group: str | None) -> str | None:
    """A client group is itself a type (its words are looked up when shown). A group id the groups list does not hold is never
    a type: None is Unknown."""
    return str(group) if group and group in _groups() else None


#: A reference word: a line like "P&ID Reference: 12" or "P&ID Number: 1234" points at a P&ID, it does not name the paper.
_PID_REFERENCE = re.compile(r"\b(?:ref(?:erence)?s?|no|number|nr|tag)\b", re.IGNORECASE)


def _pid_title(head: str) -> bool:
    """A first-page line that names a P&ID as the paper's title: "P&ID DRAWING", "P&ID: Unit 12", a long title with "(P&ID)".
    A short line that holds a reference word is a pointer to a P&ID, not a title."""
    for line in head.splitlines():
        if not _PID.search(line):
            continue
        before, colon, _after = line.partition(":")
        if colon and not (_PID.search(before) and len(before.split()) <= 4 and not _PID_REFERENCE.search(before)):
            continue  # "Notes: see P&ID", "P&ID Reference: 12": a label with a value
        if _PID_REFERENCE.search(line) and len(line.split()) <= 8 and not colon:
            continue
        return True
    return False


def read_type(filename: str, first: str, role: str | None) -> Reading:
    """The type, strongest evidence first: the role an administrator set (Contract, Standard); a correspondence number or form
    (TQ, CFC, IQ, letter); "P&ID" in the name or title; the client's group whose words stand in the file name, then in the first
    page's title lines; the type code of the number or a title heading (`document_kind`); else Unknown (allowed, never refused)."""
    if role == "CONTRACT_DOCUMENT":
        return Reading(CONTRACT, "the document's role")
    if role == "COMPANY_STANDARD":
        return Reading(STANDARD, "the document's role")
    stem = _stem(filename)
    m = CORRESPONDENCE_NUMBER.search(stem) or CORRESPONDENCE_NUMBER.search(first)
    if m:
        return Reading(m.group(2).lower(), "file name" if CORRESPONDENCE_NUMBER.search(stem) else "first page")
    from . import correspondence

    try:
        item = correspondence.recognise(filename, [first])
    except Exception as exc:  # noqa: BLE001 - a reading that fails reads nothing; the next evidence is tried
        log.warning("register reader: the correspondence reading failed (%s)", type(exc).__name__)
        item = None
    if item is not None and item.kind:
        return Reading(item.kind.lower(), "file name and first page (correspondence form)")
    head = _title_lines(first)
    from . import document_kind as DK

    # A datasheet's own number code (DAS / DS, with or without a discipline letter before the serial) comes before any "P&ID" word:
    # the discipline letter "I" and a "P&ID Reference" line of a datasheet do not make it a P&ID.
    cover = [(1, ln.strip()) for ln in first.splitlines()[:40] if ln.strip()]
    if (DK._type_code_hit([(1, stem)]) or ("", "", ""))[0] == "datasheet":
        return Reading("datasheet", "the number's type code in the file name")
    if _PID.search(stem.replace("_", " ")):
        return Reading(PID, "file name")
    if _pid_title(head):
        return Reading(PID, "first page title")
    coded = DK._type_code_hit(cover)
    if coded is not None and coded[0] == "datasheet":
        return Reading("datasheet", "the number's type code")
    from . import document_groups

    for text, where in ((stem.replace("_", " ").replace("-", " "), "file name, the client's document groups"),
                        (head, "first page title, the client's document groups")):
        try:
            placed = document_groups.place(None, (text,))
        except document_groups.DocumentGroupsError:
            placed = None
        if placed is not None and placed.how == document_groups.GROUP and placed.group:
            kind = _group_type(placed.group)
            if kind is None:
                continue
            return Reading(kind, where)
    from .document_kind import decide_document_kind

    try:
        found = decide_document_kind([{"page_no": 1, "text": first}], document_role=role)
    except Exception as exc:  # noqa: BLE001 - as above
        log.warning("register reader: the title-block reading failed (%s)", type(exc).__name__)
        found = None
    if found is not None and found.kind and found.kind != UNKNOWN and not found.guess:
        where = "first page, the number's type code" if found.method == "number_type_code" else "first page title"
        groups = [g for g, row in _groups().items() if row.get("kind") == found.kind]
        return Reading(groups[0] if len(groups) == 1 else found.kind, where)
    # The number's code says one thing (e.g. "SP") and a heading on the first page names a data sheet: the title words of page 1
    # decide "datasheet".
    if found is not None and found.guess and found.conflict == "datasheet" and found.method == "number_type_code":
        hit = DK._title_cue_hit(DK._cover_lines([{"page_no": 1, "text": first}]))
        if hit is not None and hit[0] == "datasheet":
            return Reading("datasheet", "first page title (a data sheet heading)")
    # Unknown is allowed and never refused: nothing is stored, the row shows "Unknown" flagged, and a later reading may still name it
    return Reading(None, why="no group, number code or title names the type: Unknown until an engineer sets it")


def read(filename: str, first_page: str | None, role: str | None = None) -> RegisterReading:
    """Every register field of one document from its file name and first page. Pure."""
    first = str(first_page or "")
    number = read_number(filename, first)
    revision = read_revision(filename, first)
    kind = read_type(filename, first, role)
    return RegisterReading(
        {
            "number": number,
            "title": read_title(filename, first, kind.value in (TQ, CFC, IQ, LETTER)),
            "revision": revision,
            "type": kind,
            "discipline": read_discipline(first),
            "originator": read_originator(first),
            "status": read_status(filename, first),
            "date": read_date(first),
        }
    )


def number_key(number: str | None) -> str:
    """Two numbers are one when their letters and digits are (case, dashes and spaces are not identity)."""
    return re.sub(r"[^A-Z0-9]", "", str(number or "").upper())
