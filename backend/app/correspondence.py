"""WHAT KIND OF PROJECT CORRESPONDENCE A DOCUMENT IS, AND WHETHER IT HOLDS A COMPANY REPLY (owner, 2 Dec 2026: "Classify individual TQs,
CFCs, IQs and letters. Distinguish formally approved COMPANY replies from contractor proposals, drafts and unanswered queries.").

Pure reading, no database: `recognise(filename, pages)` names the kind (TQ, CFC, IQ, LETTER or None), the reference (the same identity
`technical_query_subject.parse` gives a query, so a document and a query with one number meet), and the reply state read from the form:

  * "approved"      a COMPANY reply is written in the form's reply area AND the COMPANY block below it carries a date (signed and dated);
  * "reply_unsigned" a reply is written but the COMPANY block is not dated: a draft or a proposal, never shown as an approved reply;
  * "unanswered"    the form's reply area is there and empty (or holds only the form's own placeholder);
  * "unread"        the item is (almost) all pictures: its reply cannot be read from text, so nothing is assumed;
  * "no_form"       no reply area was found (a letter, a covering note): the kind stands, no reply state is claimed.

General by design: the reply headings and end markers are the common vocabulary of query forms (response, reply, company evaluation,
company resolution, query closed, position / name / date / signature), not one project's wording; a line repeated on every page of an item
(its page header or footer) is set aside before reading. Shapes only here: no real number, name or wording is in this file or its tests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from . import technical_query_subject

KINDS = ("TQ", "CFC", "IQ", "LETTER")
QUEUE_KINDS = ("TQ", "CFC")  # the kinds the technical-query work queue takes
STATES = ("approved", "reply_unsigned", "unanswered", "unread", "no_form")
_MIN_TEXT = (
    40  # fewer readable characters per page than this, on average: the item is pictures
)
_MIN_REPLY = 20  # a reply area holding less than this (after placeholders) is empty
_IQ = re.compile(
    r"(?<![A-Za-z0-9])(?P<pre>(?:[A-Za-z0-9._]+-){0,5})IQ(?:-[A-Za-z])?-(?P<num>\d{1,9})(?!\d)",
    re.IGNORECASE,
)
_LETTER_WORD = re.compile(r"^\s*(?:letters?|ltr)\b", re.IGNORECASE)
_LETTER_CODE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z0-9._]+-){1,6}(?:LTR|LET)-?\d{1,9}(?!\d)", re.IGNORECASE
)
_NUMBERISH = re.compile(r"[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+){2,}")
_REPLY_HEADINGS = (
    "response",
    "reply",
    "company response",
    "company reply",
    "company comments",
    "company answer",
    "company evaluation of the conflict finding clarification",
    "company evaluation",
)
_REPLY_SUBHEADINGS = (
    "company resolution/instruction to proceed according to evaluation",
    "company resolution",
    "company instruction",
)
_REPLY_END = re.compile(
    r"^(?:query closed\b|position\b|name\b|approved\b|signature\b|docusign envelope id\b|note\s*:)",
    re.IGNORECASE,
)
_PLACEHOLDER = re.compile(
    r"^(?:write here|x{3,}|n/?a|-+|_+|\.+|tbd|tba)$", re.IGNORECASE
)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATE = re.compile(
    r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{1,2}\.\d{1,2}\.\d{4}\b|\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}[- ]"
    + _MONTH
    + r"[- ,]*\d{2,4}\b|\b"
    + _MONTH
    + r"\s+\d{1,2},?\s+\d{4}\b",
    re.IGNORECASE,
)
#: the COMPANY block ends at the form's footer: a date after this (a revision line, a print stamp, a template number) is not a signature
_BLOCK_END = re.compile(
    r"^(?:note\s*:|docusign envelope id\b|page\s+\d+\s+of\s+\d+|contract\s+no\b)",
    re.IGNORECASE,
)
#: footer lines that may also stand between the reply and the COMPANY block (a printed note under the reply, a page break)
_BEFORE_BLOCK = re.compile(r"^(?:note\s*:|page\s+\d+\s+of\s+\d+)", re.IGNORECASE)
#: a label of the COMPANY block itself, alone on its line or opening it ("Date", "Name:", "Signature")
_BLOCK_LABEL = re.compile(r"^(?:position|name|date|signature)\b", re.IGNORECASE)
_NOT_A_SIGNATURE = re.compile(
    r"\b(?:rev(?:ision)?|issue|print(?:ed)?|template|form)\b", re.IGNORECASE
)
#: on page 1 a number counts only on the form's own number field ("Code: ...", "Ref. No: ..."), never one the text merely cites
#: a short line naming the contractor's own section ("Contractor reply", "Contractor's comments:"): never part of the COMPANY's reply
_OTHER_PARTY = re.compile(
    r"^\s*contractor'?s?(?:\s+(?:reply|response|comments?|remarks|section|part|answer|proposal))?\s*:?\s*$|^\s*contractor'?s?\b[^.]{0,40}:\s*$",
    re.IGNORECASE,
)
#: a form's OWN number field (not "Ref:", which often cites another query): a second different one on a later page means the file
#: holds more than one form, so no single state is claimed
_OWN_NUMBER_FIELD = re.compile(
    r"^\s*(?:code|doc(?:ument)?\.?\s*(?:no\.?|number)|(?:tq|cfc|iq)\s*(?:no\.?|number))\s*[:.#]",
    re.IGNORECASE,
)
_NUMBER_FIELD = re.compile(
    r"^\s*(?:code|ref(?:erence)?(?:\s*no\.?)?|doc(?:ument)?\.?\s*(?:no\.?|number)|(?:tq|cfc|iq)\s*(?:no\.?|number)|number)\s*[:.#]",
    re.IGNORECASE,
)
#: a reply is written in sentences, or is a short decision ("Accepted.", "Agreed, proceed"): a line of form labels ("company rep.",
#: "yes / no", a role title) is neither, so a blank form never reads as answered
_DECISION = re.compile(
    r"\b(?:agreed|accepted|approved|rejected|confirmed|noted|acceptable|not acceptable|proceed|comply|refer to|see attached)\b",
    re.IGNORECASE,
)
_PROSE_WORDS = 5
_KIND_WORD = re.compile(r"^\s*(TQ|CFC|IQ)\b", re.IGNORECASE)
_SUBJECT = re.compile(r"^\s*subject\s*:\s*(?P<s>.+)$", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class Item:
    kind: str | None
    reference: (
        str | None
    )  # the identity ("<prefix>-TQ-7"), None when the item carries no number
    number: str | None  # the running number without leading zeros
    state: str
    subject: str | None  # the form's own subject line, at most 200 characters
    reply_chars: int  # readable characters in the reply area (0 when none)
    #: EVERY prefixed number in the name and the page's number fields (also when two different ones leave no identity): a held-out
    #: number among them holds the document out, so the hold-out fails closed (review A of e938d427)
    numbers: tuple[str, ...] = ()
    #: dates as ISO text, for the benchmark rule "an earlier reply counts only when dated BEFORE the tested query"
    #: (`correspondence_store.not_dated_before_ids`). Day and month can be read either way round, so each is the reading that
    #: fails closed: the EARLIEST reading of any date in the form's head (its raise date), the LATEST reading of the COMPANY block's date
    form_date: str | None = None
    reply_date: str | None = None


class _Ambiguous(Exception):
    """Two different prefixed numbers in one name or number field: no identity is taken (never the first one by chance)."""


def _query_ref(text: str) -> dict | None:
    """The number that carries its project-contractor-company prefix ("TQ TQ-5 - P-C-K-TQ-5.pdf": the second one); two different
    ones raise `_Ambiguous`."""
    refs = {}
    for found in technical_query_subject.REF.finditer(text or ""):
        if found.group("pre"):
            ref = technical_query_subject.parse(found.group(0))
            refs[ref["reference"]] = ref
    if len(refs) > 1:
        raise _Ambiguous
    return next(iter(refs.values()), None)


def _iq_ref(text: str) -> tuple[str, str] | None:
    for found in _IQ.finditer(text or ""):
        if found.group("pre"):
            number = str(int(found.group("num")))
            return f"{found.group('pre').upper()}IQ-{number}", number
    return None


def _kind_and_ref(
    filename: str, first_text: str
) -> tuple[str | None, str | None, str | None]:
    """The kind and identity, from the file name first (a merged file's bookmark is the original file name), then the first page."""
    fields = "\n".join(
        ln for ln in (first_text or "").splitlines() if _NUMBER_FIELD.match(ln)
    )
    letter = _LETTER_CODE.search(filename or "")
    if (
        letter or _LETTER_WORD.match(filename or "")
    ):  # a letter is a letter even when it cites a query's number ("reply to ...-TQ-42")
        stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", filename or "")
        code = (
            letter.group(0)
            if letter
            else (_NUMBERISH.search(stem).group(0) if _NUMBERISH.search(stem) else None)
        )
        return "LETTER", (code.upper() if code else None), None
    try:
        return _numbered(filename, fields)
    except _Ambiguous:
        word = _KIND_WORD.match(filename or "")
        return (word.group(1).upper() if word else None), None, None


def _numbered(filename: str, fields: str) -> tuple[str | None, str | None, str | None]:
    for source in (filename or "", fields):
        ref = _query_ref(source)
        if ref:
            return ref["type"], ref["reference"], ref["number"]
        iq = _iq_ref(source)
        if iq:
            return "IQ", iq[0], iq[1]
    word = _KIND_WORD.match(filename or "")
    if word:  # "IQ IQ-<letters> - ..." with no usable number: the kind is known, the identity is not
        return word.group(1).upper(), None, None
    return None, None, None


def all_numbers(filename: str, first_text: str = "") -> tuple[str, ...]:
    """Every TQ / CFC / IQ number a document carries, for HOLDING OUT only (never its identity): each prefixed number in the file
    name and ANYWHERE on page 1 (a "Your ref" or subject line cites the answered query), and each BARE number in the file name as
    "<TYPE>-<n>" ("CFC-00003 approved reply.pdf"). Matching too much only costs a benchmark some recall, never a leak."""
    out: list[str] = []
    for source in (filename or "", first_text or ""):
        for found in technical_query_subject.REF.finditer(source):
            ref = technical_query_subject.parse(found.group(0))
            if found.group("pre"):
                out.append(ref["reference"])
            elif source is filename:
                out.append(f"{ref['type']}-{ref['number']}")
        for found in _IQ.finditer(source):
            if found.group("pre"):
                out.append(f"{found.group('pre').upper()}IQ-{int(found.group('num'))}")
    return tuple(dict.fromkeys(out))


def _several_forms(pages: list[str]) -> bool:
    own: set[str] = set()
    for page in pages:
        for ln in page.splitlines():
            if _OWN_NUMBER_FIELD.match(ln):
                ref = None
                try:
                    ref = _query_ref(ln)
                except _Ambiguous:
                    return True
                if ref:
                    own.add(ref["reference"])
    return len(own) > 1


def _repeated_lines(pages: list[str]) -> set[str]:
    """Lines that appear on every page of a multi-page item: its page header and footer, set aside before the form is read."""
    if len(pages) < 2:
        return set()
    sets = [
        {ln.strip().casefold() for ln in p.splitlines() if ln.strip()} for p in pages
    ]
    common = set.intersection(*sets)
    return {
        ln
        for ln in common
        if ln not in _REPLY_HEADINGS
        and not _REPLY_END.match(ln)
        and ln.rstrip(" :") != "date"
    }


def _lines(pages: list[str]) -> list[str]:
    return [ln for ln, _page in _paged_lines(pages)]


def _paged_lines(pages: list[str]) -> list[tuple[str, int]]:
    """Each kept line with the index of its page (`_lines`)."""
    skip = _repeated_lines(pages)
    out = []
    for n, page in enumerate(pages):
        for ln in page.splitlines():
            bare = ln.strip()
            if bare and bare.casefold() not in skip:
                out.append((bare, n))
    return out


def _reply_area(lines: list[str]) -> tuple[bool, str, list[str]]:
    """(a reply heading was found, the reply text, the lines after the reply area). A COMPANY heading ("Company response", "Company
    evaluation ...") wins wherever it is; with none, the LAST reply heading counts (a form names its sections in order and the reply
    comes last). A reply written on the heading's own line ("Reply: Agreed, proceed") counts."""
    last = company = None
    for i, ln in enumerate(lines):
        head, rest = _heading(ln)
        if head is None:
            continue
        last = (i, rest)
        if head.startswith("company"):
            company = (i, rest)
    pick = company or last
    if pick is None:
        return False, "", []
    start, inline = pick
    keep = inline and (len(inline.split()) >= _PROSE_WORDS or _DECISION.search(inline))
    body, end = ([inline] if keep else []), len(lines)
    for j in range(start + 1, len(lines)):
        ln = lines[j]
        if (
            _REPLY_END.match(ln)
            or _heading(ln)[0] is not None
            or _OTHER_PARTY.match(ln)
        ):
            end = j  # the form's next label, another reply heading, or the contractor's own section ends the reply
            break
        if ln.casefold().rstrip(" :") in _REPLY_SUBHEADINGS or _PLACEHOLDER.match(ln):
            continue
        if len(ln.split()) >= _PROSE_WORDS or _DECISION.search(ln):
            body.append(ln)
    return True, " ".join(body).strip(), lines[end:]


def _heading(line: str) -> tuple[str | None, str]:
    """(the reply heading this line is, the reply written on the same line after it), or (None, "")."""
    bare = line.casefold().rstrip(" :")
    if bare in _REPLY_HEADINGS:
        return bare, ""
    for head in sorted(_REPLY_HEADINGS, key=len, reverse=True):
        low = line.casefold()
        if low.startswith(head) and low[len(head) : len(head) + 1] in (":", "\t"):
            return head, line[len(head) + 1 :].strip()
    return None, ""


def reply_state(pages: list[str]) -> tuple[str, int]:
    """(state, readable characters of the reply). See the module text for the five states."""
    state, chars, _signed = _reading(pages)
    return state, chars


def _reading(pages: list[str]) -> tuple[str, int, str | None]:
    """`reply_state`, and the line holding the COMPANY block's date (None unless approved)."""
    readable = sum(len(re.sub(r"\s+", "", p)) for p in pages)
    if not pages or readable < _MIN_TEXT * len(pages):
        return "unread", 0, None
    paged = _paged_lines(pages)
    found, reply, after = _reply_area([ln for ln, _page in paged])
    if not found:
        return "no_form", 0, None
    if len(reply) < _MIN_REPLY and not _DECISION.search(reply):
        return "unanswered", 0, None
    on = [page for _ln, page in paged[len(paged) - len(after) :]]
    signed = _company_block_dated(after, on)
    return ("approved" if signed else "reply_unsigned"), len(reply), signed


def _company_block_dated(after: list[str], pages: list[int] | None = None) -> str | None:
    """A date written in the COMPANY block itself: on its own line (the value under the block's Date column) or on a "Date:" line, before
    the form's footer, never on a revision, issue or print line, and on the page the reply area ends on (a date on a later page, an
    attachment's or a sketch's, proves no signature). A date anywhere else after the reply proves no signature. `pages`: each line's
    page (all on one page when not given).

    A printed note under the reply, or a page footer, before any of the block's labels: the block may still follow (7 Dec 2026: forms
    whose note sits under the reply read as unsigned although signed and dated), but ONLY on positive evidence (`_dated_span`). When
    in doubt the reply stays unsigned: a signed reply missed is a weakness, an unsigned one read as signed is wrong. Returns the line
    holding the signature date, or None."""
    pages = list(pages) if pages is not None else [0] * len(after)
    labels = False
    for i, ln in enumerate(after):
        if "contractor" in ln.casefold():
            return None
        if _BLOCK_END.match(ln):
            if labels or not _BEFORE_BLOCK.match(ln):
                return None
            return _dated_span(after, pages, i)
        if pages[i] != pages[0]:
            return None
        labels = labels or _label_count(ln) > 0
        if _NOT_A_SIGNATURE.search(ln) or not _DATE.search(ln):
            continue
        if _signature_date(ln):
            return ln
    return None


def _signature_date(line: str) -> bool:
    """The line is a date alone, or "Date: <date>" ("dated", "signed", "signature date")."""
    bare = _DATE.sub("", line).strip(" :-\t").casefold()
    return bool(_DATE.search(line)) and bare in ("", "date", "dated", "signed", "signature date")


_LABEL_WORDS = ("position", "name", "date", "signature")
#: the most value lines under the block's labels in which its date is looked for
_SPAN_VALUES = 8


def _label_count(line: str) -> int:
    """How many different block labels a line holds when it is made of block labels only ("DATE", "Position | Name | Date"), else 0."""
    words = re.findall(r"[a-z]+", line.casefold())
    return len(set(words)) if words and all(w in _LABEL_WORDS for w in words) else 0


def _dated_span(after: list[str], pages: list[int], at: int) -> str | None:
    """After a note or a page footer (`after[at]`): signed only when a real COMPANY block comes next, with nothing else first, and its
    date is inside it. Positive evidence only:
      * before the block: more notes or footers, and at most ONE line straight after a note (the note's own next line), holding no
        date and no label; a footer moves to a new page, and the block must then open that page;
      * the block: at least 3 of its 4 labels (Position, Name, Date, Signature), as consecutive lines or on one line;
      * its date: among the value lines straight under the labels, on the labels' page, before another label, a footer, a
        contractor's line or `_SPAN_VALUES` lines.
    Anything else (an attachment, a letter, a transmittal, another form, a third party's name and date): not signed."""
    i, after_note = at, False
    while i < len(after):
        ln = after[i]
        if "contractor" in ln.casefold():
            return None
        if _BLOCK_END.match(ln):
            if not _BEFORE_BLOCK.match(ln):
                return None
            after_note, i = ln.casefold().startswith("note"), i + 1
            continue
        if _label_count(ln):
            break
        if not after_note or _DATE.search(ln) or _BLOCK_LABEL.match(ln) or (i and pages[i] != pages[i - 1]):
            return None
        after_note, i = False, i + 1
    found: set[str] = set()
    while i < len(after) and _label_count(after[i]) and (not found or pages[i] == pages[i - 1]):
        found |= set(re.findall(r"[a-z]+", after[i].casefold()))
        i += 1
    if len(found) < 3:
        return None
    page = pages[i - 1]
    for j in range(i, min(len(after), i + _SPAN_VALUES)):
        ln = after[j]
        if pages[j] != page or _label_count(ln) or _BLOCK_END.match(ln) or "contractor" in ln.casefold() or _heading(ln)[0]:
            return None
        if not _NOT_A_SIGNATURE.search(ln) and _signature_date(ln):
            return ln
    return None


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def date_readings(text: str) -> list[date]:
    """Every calendar date the first date written in `text` can be (`_DATE`): "03/04/2026" is 3 April or 4 March; "30 Nov 2026" is one.
    A two-figure year is 20xx. Nothing when no date is written or no reading is a real day."""
    found = _DATE.search(text or "")
    if not found:
        return []
    said = found.group(0).casefold()
    figures = [int(f) for f in re.findall(r"\d+", said)]
    month = next((n for n, m in enumerate(_MONTHS, 1) if m in said), None)
    if month is not None and len(figures) == 2:
        day, year = (figures[0], figures[1]) if figures[0] <= 31 and len(str(figures[1])) >= 2 else (figures[1], figures[0])
        tries = [(year, month, day)]
    elif len(figures) == 3 and figures[0] > 999:
        tries = [(figures[0], figures[1], figures[2])]
    elif len(figures) == 3:
        tries = [(figures[2], figures[1], figures[0]), (figures[2], figures[0], figures[1])]
    else:
        return []
    out = []
    for year, mon, day in tries:
        try:
            out.append(date(year + 2000 if year < 100 else year, mon, day))
        except ValueError:
            continue
    return sorted(set(out))


def _latest(line: str) -> str | None:
    readings = date_readings(line)
    return readings[-1].isoformat() if readings else None


def form_date(pages: list[str]) -> str | None:
    """The EARLIEST reading of a date in the form's head (the lines before its first reply heading): its raise date. A head line that
    says "date" is preferred; with none, any date in the head. None when the head holds no date."""
    head = []
    for ln in _lines(pages):
        if _heading(ln)[0] is not None:
            break
        head.append(ln)
    dated = [ln for ln in head if "date" in ln.casefold() and _DATE.search(ln)] or [ln for ln in head if _DATE.search(ln)]
    readings = [d for ln in dated for d in date_readings(ln)]
    return min(readings).isoformat() if readings else None


def recognise(filename: str, pages: list[str]) -> Item:
    """What this document is, as correspondence. `pages` is the item's page text in order (empty strings for pages with no text)."""
    first = pages[0] if pages else ""
    kind, reference, number = _kind_and_ref(filename, first)
    numbers = all_numbers(filename, first)
    if kind is None:
        return Item(None, None, None, "no_form", None, 0, numbers)
    state, chars, signed = _reading(pages) if kind != "LETTER" else ("no_form", 0, None)
    if _several_forms(
        pages
    ):  # a file of several forms (not split): no identity and no state is claimed for it as one item
        return Item(
            kind,
            None,
            None,
            "no_form",
            None,
            0,
            tuple(dict.fromkeys(numbers + all_numbers("", "\n".join(pages)))),
        )
    subject = _SUBJECT.search("\n".join(pages[:1]))
    return Item(
        kind,
        reference,
        number,
        state,
        subject.group("s").strip()[:200] if subject else None,
        chars,
        numbers,
        form_date(pages),
        _latest(signed) if signed else None,
    )


def recognise_name(filename: str) -> Item:
    """From the file name alone, before any page is read (used at upload so a held-out reference is held before indexing)."""
    kind, reference, number = _kind_and_ref(filename, "")
    return Item(
        kind,
        reference,
        number,
        "unread" if kind and kind != "LETTER" else "no_form",
        None,
        0,
        all_numbers(filename),
    )


def question_text(pages: list[str], limit: int = 20_000) -> str:
    """The contractor's part of the form: every line before the reply area (page headers and footers set aside), for the query's body."""
    lines = _lines(pages)
    cut = len(lines)
    for i, ln in enumerate(lines):
        if ln.casefold().rstrip(" :") in _REPLY_HEADINGS:
            cut = i
    return "\n".join(lines[:cut])[:limit]
