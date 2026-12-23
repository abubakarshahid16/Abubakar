"""WHAT IN AN UNQUOTED SENTENCE IS A CHECKABLE FACT (blind CFC benchmark, 1 Dec 2026: a Claude query reply lost 8 of its 16 points and
started mid-list, another 5 of 6, because the page check counted these as "a figure, code or abbreviation with no quoted source").
Exactly three things are set aside, each as narrowly as possible:
  * a HEADING line that is nothing but an item label, optionally with a subject in brackets that holds no figure or code:
    "**Item 2 (line sizing)**", "Items 1, 3 and 4:", "Request No. 3" (the reply's own structure, never a sentence after it);
  * a contract party's role word, as a whole word in capitals: COMPANY, CONTRACTOR, LICENSOR ... (a query reply speaks for COMPANY);
  * a DOCUMENT-NUMBER-shaped identifier the question itself names (several hyphen-separated parts with a run of at least three
    digits, e.g. a drawing or query number) when the sentence says that very document is missing: "X is not found / not mentioned /
    not in the sources", "the documents do not mention X" (never "X does not include ...", a claim about what X says).
Everything else stays checkable exactly as before: a value, a unit, a clause number, a grade, a standard, a code, a plain number or an
acronym in an unquoted sentence still drops it ("set point 5 barg", "Item 2 - 3 sets", "API-610 applies", "SS316L" all stay facts).
The quote check of cited claims is not touched.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

_CHECKABLE = re.compile(r"\d|\b[A-Z]{2,}[-/]?\w*")
_HEADING = re.compile(
    r"^[\s>*#\-_]*(?:items?|requests?|questions?)\s+(?:no\.?\s*|#\s*)?\d{1,2}"
    r"(?:\s*(?:,|and|&|to|-|–)\s*\d{1,2})*\s*(?:\((?P<subject>[^()]*)\))?[\s:*_.]*$",
    re.IGNORECASE,
)
ROLE_WORDS = frozenset(
    "COMPANY CONTRACTOR CONTRACTORS LICENSOR LICENSORS SUBCONTRACTOR SUBCONTRACTORS VENDOR VENDORS SUPPLIER SUPPLIERS MANUFACTURER "
    "MANUFACTURERS OWNER ENGINEER PURCHASER SELLER".split()
)
_ROLE = re.compile(r"\b(?:" + "|".join(sorted(ROLE_WORDS)) + r")\b(?:'s|’s)?")
_DOC_NUMBER = re.compile(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}\b")
_SOURCES = r"(?:sources?|documents?|papers?|library|files?)"
#: "X is not found / not mentioned / not held / not provided / not in the sources": X itself is what is missing (X = the number).
_MISSING_AFTER = re.compile(
    r"^\W*(?:is|are|was|were)?\s*not\s+(?:found|mentioned|held|provided|given|in\s+the\s+(?:\w+\s+)?"
    + _SOURCES
    + r")\b",
    re.IGNORECASE,
)
#: "the sources / the documents provided do not mention / contain X": X is what the sources lack.
_MISSING_BEFORE = re.compile(
    r"\b"
    + _SOURCES
    + r"(?:\s+\w+){0,3}\s+(?:do|does|did)\s+not\s+(?:mention|contain|name|include)\s+(?:the\s+|any\s+)?\W*$",
    re.IGNORECASE,
)


def _doc_numbers(text: str | None) -> frozenset[str]:
    return frozenset(
        m.group(0).casefold()
        for m in _DOC_NUMBER.finditer(text or "")
        if re.search(r"\d{3,}", m.group(0))
    )


def checkable(bare: str, question: str | None = None) -> bool:
    """Does this unquoted sentence state something checkable (a value, unit, clause number, code or abbreviation of a SOURCE)?"""
    heading = _HEADING.match(bare)
    if heading:  # a pure item heading: only its bracketed subject is looked at
        return checkable(heading.group("subject") or "", question)
    text = _ROLE.sub(" ", bare)
    asked = _doc_numbers(question)

    def missing(
        m: re.Match,
    ) -> str:  # set aside only a named document that is itself said to be missing
        said_missing = _MISSING_AFTER.match(text[m.end() :]) or _MISSING_BEFORE.search(
            text[: m.start()]
        )
        return " " if m.group(0).casefold() in asked and said_missing else m.group(0)

    text = _DOC_NUMBER.sub(missing, text)
    return bool(_CHECKABLE.search(text))


# ------------------------------------------------ a query reply's names, requests and open points (label count of 23 Dec 2026)
#
# 26 live replies held 146 "to be checked" labels; the audit found 125 of them false. What follows says, narrowly, what is no claim.

#: A request for information, in the reply's own "Information required" list only: it opens with the word that asks.
_ASKS = re.compile(
    r"^(?:please\s+|kindly\s+|also\s+)?(?:give|submit|provide|send|confirm|state|identify|list|show|name|attach|clarify|demonstrate|specify|describe|explain|advise)\b",
    re.IGNORECASE,
)
#: Words with which an asking line says something too: a reason, an authority, an obligation, a decision, a time, a cost, a stated fact.
_SAYS_MORE = re.compile(
    r"\b(?:that|which|who|because|as|since|so|therefore|requir\w*|shall|must|will|should|limit\w*|clause|section|article|accept\w*|approv\w*|agree\w*|reject\w*|"
    r"contract|contractual|company|allow\w*|permit\w*|prohibit\w*|per|according|against|comply|complies|compliance|value|under|free|specified|"
    r"prior|during|immediately|promptly|upon|once|without|payment|account|additional|line|accordance|conform\w*|following|meet\w*|to|in|radiograph\w*|hydrotest\w*|inspect\w*|test\w*|"
    r"within|before|after|by|until|days?|weeks?|months?|costs?|prices?|expense|charge|is|are|was|were|has|have|had|not|no|only|maximum|minimum|least|most)\b",
    re.IGNORECASE,
)
INFORMATION_HEAD = re.compile(r"^[ \t]{0,3}\*\*Information required\b[^*\n]{0,90}\*\*[ \t:]{0,8}$", re.IGNORECASE)
LIST_LINE = re.compile(r"^[ \t]{0,8}(?:[-*\u2022]|\(?\d{1,2}[.)])[ \t]+(?!\*\*)")
_ITEM_OPENING = re.compile(r"^\W{0,6}(?:items?|requests?|questions?|points?)\s+\d{1,2}(?:\s*(?:,|and|&|to|-|\u2013)\s*\d{1,2}){0,9}\b", re.IGNORECASE)
_CODE = re.compile(r"\b(?=[A-Z0-9-]*[A-Z])(?=[A-Z0-9-]*\d)[A-Z0-9]{1,24}(?:-[A-Z0-9]{1,24}){1,9}\b")
#: One plain subject and the words that leave it open, nothing else: no second clause, no other verb.
_LEFT_OPEN = re.compile(
    r"[\s*\-\u2013\u2014:]*(?:(?:the|this|these)\s+)?(?:(?!(?:and|or|but|so|as|if|when|while|is|are|was|were|be|has|have|had|do|does|did|shall|must|may|can|will|would|should|"
    r"not|no|that|which|because|since|company|we|under|per|proceed|agreed|reject\w*|accept\w*|approv\w*|grant\w*|allow\w*|permit\w*)\b)[a-z/-]{1,30}\s+){0,6}(?:[\-\u2013\u2014:]\s+)?(?:(?:is|are|has|have)\s+)?(?:still\s+)?not\s+yet\s+(?:been\s+)?"
    r"(?:confirmed|accepted|approved|agreed|decided)[\s.*]*",
    re.IGNORECASE,
)


_MEASURED = re.compile(r"(?<![\w.,-])\d[\d,]*(?:\.\d+)?[ \t]?(?:\u00b0[ \t]?)?[a-z%\u00b0/]{0,12}", re.IGNORECASE)
#: Every word with a figure in it, and every name in capitals: a code, a standard, a grade.
_NAMED = re.compile(r"[\w./-]*\d[\w./-]*|\b[A-Z][A-Z&]+\b")


def asks_only(bare: str, question: str | None = None) -> bool:
    """A line of the "Information required" list that asks and says nothing else. Every code, standard, name in capitals and value in it (unit
    included) must be the question's own: a new one is a requirement somebody has to prove."""
    if len(bare) > 300 or not _ASKS.match(bare) or _SAYS_MORE.search(bare) or re.search(r"[.;:]\s+\S", bare.strip()):
        return False

    def found(pattern: re.Pattern[str], text: str) -> set[str]:
        return {"".join(m.group(0).split()).strip("./-").casefold() for m in pattern.finditer(text)}

    return all(found(p, _ROLE.sub(" ", bare)) <= found(p, question or "") for p in (_NAMED, _MEASURED))


#: A heading that names what is left open: "Pipe and tube of 316/316L, lid content \u2013 not yet confirmed."
_OPEN_HEAD = re.compile(r"\W{0,6}(?P<what>[^.;:\n\u2013\u2014]{3,120}?)[ ](?:-|\u2013|\u2014)[ ]not[ ]yet[ ](?:confirmed|accepted|approved|agreed|decided)[\s.*]*", re.IGNORECASE)
_HEAD_SAYS = re.compile(r"\b(?:is|are|was|were|be|has|have|had|do|does|did|shall|must|may|can|will|would|should|not|no|that|which|because|since|company|we|under|per|if|as|when|while|but|or|so|"
                        r"proceed|agreed|reject\w*|accept\w*|approv\w*|grant\w*|allow\w*|permit\w*|requir\w*|contract\w*|clause|specified|limit\w*|minimum|maximum|govern\w*|prevail\w*|meets?|fails?|compl\w*|exceed\w*|appl(?:y|ies)|"
                        r"needs?|suits?|too|greater|less|more|than|below|above|outside|mandatory)\b", re.IGNORECASE)  # fmt: skip


def left_open(bare: str, question: str | None = None) -> bool:
    """ "Item 1 \u2013 not yet confirmed", "ABC-12 is not yet approved": a point left open, which decides and claims nothing. A heading may name it in more
    words, with "and" and with figures, when the query itself writes every figure and name in it."""
    if len(bare) > 160:
        return False
    if _LEFT_OPEN.fullmatch(_CODE.sub(" ", _ITEM_OPENING.sub(" ", bare))):
        return True
    head = _OPEN_HEAD.fullmatch(_ITEM_OPENING.sub(" ", bare)) if question else None
    if head is None or _HEAD_SAYS.search(head.group("what")):
        return False
    asked = " ".join(str(question).split()).casefold()
    return all(re.search(r"(?<![\w./-])" + re.escape(name.strip("./-").casefold()) + r"(?![\w-]|[./]\w)", asked) for name in _NAMED.findall(head.group("what")))


#: "Drawing AB-12 is not held", "Not compared: lid sheet AB-12": a paper that was not seen can have no source. Closed: a paper word or a paper's number, plain
#: describing words round it, and nothing else ("A deviation from SAES-X-001 is not available" refuses something and is no such line).
_PAPER_NOUN = r"(?:drawings?|sheets?|data[ ]?sheets?|diagrams?|specifications?|standards?|procedures?|reports?|calculations?|documents?|papers?|cop(?:y|ies)|extracts?|registers?)"
_PAPER_NUMBER = r"(?:[A-Z]{2,6}[ ]\d{3,6}(?:-\d{1,3})?|[A-Z0-9]{1,24}(?:-[A-Z0-9]{1,24}){1,9})"
_ONE_PAPER = rf"(?:(?:the[ ]|contractor's[ ])?(?:[a-z]{{3,14}}[ ]){{0,2}}{_PAPER_NOUN}(?:[ ]{_PAPER_NUMBER})?|{_PAPER_NUMBER})"
_PAPERS = rf"{_ONE_PAPER}(?:(?:,[ ](?:and[ ])?|[ ]and[ ]){_ONE_PAPER}){{0,5}}"
_NOT_SEEN = r"not[ ](?:held|seen|compared|among[ ]the[ ](?:sources|documents[ ]held))(?:[ ]either)?"
_PAPER_NOT_SEEN = re.compile(rf"(?:the[ ]text[ ]of[ ])?(?:{_PAPERS})(?:[ ]itself)?[ ](?:is|are|was|were)[ ]{_NOT_SEEN}(?:,?[ ](?:so|and)[ ](?:it[ ]|they[ ])?(?:was|were)[ ]not[ ](?:compared|checked|read)|,?[ ]so[ ]no[ ]comparison[ ](?:is[ ]given|is[ ]made|was[ ]made|could[ ]be[ ]made))?\.?|[Nn]ot[ ](?:held|seen|compared):[ ](?:{_PAPERS})\.?")
_NO_PAPER = re.compile(r"\b(?:UNS|SS|class|SCH|PN|DN|IP|MAWP|NPS|ANSI|\d+-\d+(?![\w-])|deviat\w*|exten[sd]\w*|relief|waiver\w*|relax\w*|substitut\w*|alternativ\w*|equivalent\w*|use|exempt\w*|approv\w*|accept\w*|required|valid|binding|applicable)\b", re.IGNORECASE)


def paper_not_seen(bare: str) -> bool:
    """The whole line says that a paper was not held, seen or compared, and nothing else."""
    line = " ".join(bare.replace("*", "").split())
    return len(line) <= 300 and not _NO_PAPER.search(line) and bool(_PAPER_NOT_SEEN.fullmatch(line[:1].lower() + line[1:]) or _PAPER_NOT_SEEN.fullmatch(line))


def asked_names(question: str | None) -> frozenset[str]:
    """The document numbers the question itself names (three parts or more with a run of three digits)."""
    return _doc_numbers(question)


PAGES_READ = 4


def names_printed(passages: list[dict]) -> str:
    """The titles, numbers and whole cited pages of the documents a sentence cites: where a document's own number is printed (the head of a page is
    not in the passage taken from it). Read for NAMES only, never for a value. Empty when they cannot be read: the sentence is held as before."""
    from .db import connect

    out: list[str] = []
    try:
        with connect() as conn:
            for p in passages:
                doc, first = str(p.get("document_id") or ""), p.get("page_start")
                if not doc:
                    continue
                row = conn.execute("SELECT d.filename, c.title, c.document_number FROM documents d LEFT JOIN document_classification c ON "
                                   "c.document_id=d.id WHERE d.id=?", (doc,)).fetchone()  # fmt: skip
                out += [str(x) for x in (row or ()) if x]
                if first is None:
                    continue
                last = min(int(p.get("page_end") or first), int(first) + PAGES_READ - 1)
                out += [str((r["ocr"] or "") if r["needs_ocr"] else (r["native"] or "")) for r in conn.execute(
                    "SELECT p.text AS native, p.needs_ocr, o.text AS ocr FROM pages p LEFT JOIN page_ocr o ON o.document_id=p.document_id AND "
                    "o.page_no=p.page_no WHERE p.document_id=? AND p.page_no BETWEEN ? AND ?", (doc, int(first), last))]  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - no name proven: the sentence keeps its label
        log.info("query reply: the pages' own names were not read (%s)", type(exc).__name__)
        return ""
    return " ".join(" ".join(t.split()) for t in out)


_SIDE = r"(\d[\d,]*(?:\.\d+)?)[ \t]*[^\s()\[\];,]{0,20}[ \t]*\(([^()\n]{1,160})\)"
_COMPARED = re.compile(
    r"[ \t>*_\-\u2022]{0,8}Numbers compared:[ \t]*" + _SIDE + r"[ \t]*against[ \t]*" + _SIDE
    + r"[ \t]*[;,][ \t]*difference[ \t]*(?:of[ \t]*)?[-+]?\d[\d,]*(?:\.\d+)?[ \t]*[^\s()\[\];,.]{0,20}[ \t]*(?:\([-+]?\d+(?:\.\d+)?[ \t]?%\))?[ \t.*]*",
    re.IGNORECASE,
)
_FIGURE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_THEIRS = re.compile(r"\b(?:proposed|proposal|requested|submitted|offered|contractor|contractor's|query|question)\b", re.IGNORECASE)


def compared_from(segment: str, question: str | None, said: list[str]) -> bool:
    """A "Numbers compared" line and nothing after it, whose figures are shown already: the one it calls the contractor's stands in the question (or
    above), every other one in a sentence of this reply whose quote was found (`said`). The difference is code's own work and has its own check."""
    line = _COMPARED.fullmatch(segment) if len(segment) <= 700 else None
    if line is None:
        return False
    def theirs(what: str) -> bool:
        return bool(_THEIRS.search(what)) and not re.search(r"\b(?:contract|required|requires|limit|clause|sets|standard|specified)\b", what, re.IGNORECASE)

    proven, asked = ({f.replace(",", "") for f in _FIGURE.findall(t)} for t in (" ".join(said), question or ""))
    sides = [(line.group(1), line.group(2)), (line.group(3), line.group(4))]
    return not all(theirs(what) for _f, what in sides) and all(
        f in proven or (f in asked and theirs(what)) for value, what in sides for f in [value.replace(",", ""), *(x.replace(",", "") for x in _FIGURE.findall(what))])
