"""WHAT KIND OF PROJECT CORRESPONDENCE A DOCUMENT IS, AND WHETHER IT HOLDS A COMPANY REPLY (owner, 2 Dec 2026: "Classify individual TQs,
CFCs, IQs and letters. Distinguish formally approved COMPANY replies from contractor proposals, drafts and unanswered queries.").

Pure reading, no database: `recognise(filename, pages)` names the kind (TQ, CFC, IQ, LETTER or None), the reference (the same identity
`technical_query_subject.parse` gives a query, so a document and a query with one number meet), and the reply state read from the form:

  * "approved"      a COMPANY reply proven signed by COMPANY. Page text never gives it (7 Dec 2026: no text rule tells COMPANY's
                    signature from the contractor's own approval rows); only the AI reading of the signature table, a later change;
  * "reply_unsigned" a reply is written; whether COMPANY signed it is not proven: never shown or cited as an approved reply;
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
    #: the LATEST reading of any date in the form's head: the date the form counts as having when it is an ITEM the tested query
    #: might see (a benchmark admits it only when this is before the query; the query's own date is `form_date`, the earliest)
    form_date_latest: str | None = None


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


def _reply_area(lines: list[str], whole: bool = False) -> tuple[bool, str, list[str]]:
    """(a reply heading was found, the reply text, the lines after the reply area). A COMPANY heading ("Company response", "Company
    evaluation ...") wins wherever it is; with none, the LAST reply heading counts (a form names its sections in order and the reply
    comes last). A reply written on the heading's own line ("Reply: Agreed, proceed") counts. `whole`: short lines too (the end of a sentence)."""
    pick = _reply_span(lines)
    if pick is None:
        return False, "", []
    start, inline, end = pick
    keep = inline and (len(inline.split()) >= _PROSE_WORDS or _DECISION.search(inline))
    body = [inline] if keep else []
    for ln in lines[start + 1 : end]:
        if ln.casefold().rstrip(" :") in _REPLY_SUBHEADINGS or _PLACEHOLDER.match(ln):
            continue
        if whole or len(ln.split()) >= _PROSE_WORDS or _DECISION.search(ln):
            body.append(ln)
    return True, " ".join(body).strip(), lines[end:]


def _reply_span(lines: list[str]) -> tuple[int, str, int] | None:
    """(the line of the reply heading, the reply written on it, the first line after the reply), or None."""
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
        return None
    # the form's next label, another reply heading, or the contractor's own section ends the reply
    end = next((j for j in range(pick[0] + 1, len(lines))
                if _REPLY_END.match(lines[j]) or _heading(lines[j])[0] is not None or _OTHER_PARTY.match(lines[j])), len(lines))  # fmt: skip
    return pick[0], pick[1], end


#: Stands in place of COMPANY's words where the one who writes a reply reads the form.
REPLY_HIDDEN = "(COMPANY has begun its own answer in this box. It is not shown here: decide from the contract, on your own.)"
#: What ends a reply box for certain: the form's closing line, a part of the contractor's own, the form's question field.
_BOX_ENDS = re.compile(
    r"^\W*(?:query closed\b|contractor(?:['\u2019]?s)?\s+(?:(?:final|further|proposed|own)\s+)?(?:reply|response|comments?|remarks|section|part|answer|acceptance|acknowledge?ment|proposal|solution|"
    r"question|query|clarification|request)\W*$|(?:technical\s+)?(?:question|query|clarification required|(?:description|details) of (?:the )?(?:question|query))\s*(?::|$))", re.IGNORECASE)  # fmt: skip
#: What may stand under a box, and may open a line of COMPANY's own words too: the table of signatures, an annex. It ends the box only where no closing line follows.
_BOX_FOOT = re.compile(
    r"^\W*(?:docusign envelope id\b|(?:position|name|signature|approved(?: by)?|date)\W*(?:$|\b(?:position|name|date|signature)\b)|(?:position|name|approved by|responsible engineer)\b.*\bsignature\b"
    r"|(?:attachment|annex|appendix|enclosure)\b\W*\w{0,3}\W*(?:$|[:\u2013-]))", re.IGNORECASE)  # fmt: skip
_CLOSED = re.compile(r"^\W*query closed\b", re.IGNORECASE)
#: What a form prints of itself under a box: who signs ("Senior Engineer"), a tick line ("Time effect: Yes No"), and then its own closing note.
_SIGNS = re.compile(r"^(?:[A-Z][\w.'\u2019()-]{0,20}[ /&,]{1,3}(?:(?:of|and)[ ])?){0,4}(?:Engineer|ENGINEER|Rep|REP|Representative|REPRESENTATIVE|Manager|MANAGER|Coordinator|COORDINATOR|Director|DIRECTOR)[\s.:)]*$")
#: A place of the signing block, empty or with a name or a date in it ("Name: J. Doe", "Date:"), and a person's name alone on its line.
_PLACE = r"(?:name|signatures?|signed(?:[ ]by)?|date|position|designation|responsible[ ]engineer|(?:approved|reviewed|prepared|checked|issued)[ ]by)"
_SIGN_ROW = re.compile(rf"^\W{{0,5}}(?:{_PLACE}\b\W{{0,40}}){{1,8}}$", re.IGNORECASE)
_SIGN_PLACE = re.compile(rf"^\W{{0,5}}{_PLACE}\s{{0,5}}:[^.;?!:]{{0,40}}\.?[^;?!:]{{0,30}}$", re.IGNORECASE)
_PERSON = re.compile(r"^(?:[A-Z][\w'\u2019-]{0,20}\.?[ ]){1,3}[A-Z][\w'\u2019-]{1,20}$")
_TICK = re.compile(r"\b(?:yes|y)\W{1,8}(?:no|n)\b", re.IGNORECASE)
#: A box somebody has marked: that is an answer.
_MARKED = re.compile(r"[\u2611\u2612\u2713\u2714\u2716\u2717\u2718\u22a0\u2297\u25a0\u25a3\u25fc\u2b1b\u25cf\u25c9\u2705\u221a\u2327\U0001f5f8\U0001f5f9\U0001f5f7\U0001f5f5\U0001f5f4\uf0fb\uf0fc\uf0fd\uf0fe\uf051\uf052\uf053\uf054]|[\[(]\s?[xX]\s?[\])]")
#: The name of a tick line that stands above its boxes, and the words that make such a line a sentence instead.
_TICK_LABEL = re.compile(r":\s*$|\b(?:impact|effect|affected|delay|change)s?\b", re.IGNORECASE)
_SAYS = re.compile(r"\b(?:is|are|was|has|have|had|shall|will|may|can|must|does|do|no|not|none|use)\b|[.;?!]\s*$", re.IGNORECASE)
_FORM_NOTE = re.compile(r"^\W*notes?\s*:", re.IGNORECASE)


def _ticks(line: str) -> bool:
    """The line is only labels and their "Yes No": no sentence, no word of a decision beside them."""
    *labels, after = _TICK.split(line)
    return bool(labels) and not _MARKED.search(line) and not re.search(r"\w", after) and all(len(p.split()) <= 8 and not re.search(r"[.;?!]\s", p.strip() + " ") and not _DECISION.search(p) for p in labels)


def _only_print(box: list[str]) -> bool:
    """Nothing in the box is COMPANY's: only the form's signing places and tick lines, and behind them the form's printed note (132 stored forms, 24 Dec 2026: a page
    break inside the table of signatures left these under the title printed again, and nine empty forms read as answered)."""
    def printed(n: int) -> int:
        """How many lines from here are print: a label may stand above its "Yes No", or above "Yes" and "No" on a line each. A "Yes" alone is an answer."""
        ln = box[n]
        if _ticks(ln) or _SIGNS.match(ln) or _SIGN_ROW.match(ln):
            return 1
        if not _DECISION.search(ln) and not _SAYS.search(ln) and (_SIGN_PLACE.match(ln) or (_PERSON.match(ln) and n + 1 < len(box) and _SIGNS.match(box[n + 1]))):
            return 1
        if len(ln.split()) <= 8 and _TICK_LABEL.search(ln) and not _SAYS.search(ln) and not _DECISION.search(ln):
            for size in (1, 2):
                under = " ".join(box[n + 1 : n + 1 + size])
                if len(under) <= 40 and re.fullmatch(r"\W*(?:yes|y)\W{1,8}(?:no|n)\W*", under, re.IGNORECASE) and not _MARKED.search(under):
                    return 1 + size
        return 0

    if len(box) == 1 and _SIGN_PLACE.match(box[0]) and re.match(r"\W*(?:date|position|designation)\b", box[0], re.IGNORECASE) and not re.search(r"\bdate\s*:\s*(?=.{0,20}\d)[\w./-]{1,12}(?:[ ][\w./-]{1,12}){0,2}\W*$", box[0], re.IGNORECASE):
        return False  # "Position: option B" with nothing else of a signing block is an answer
    own = 0
    while own < len(box) and (size := printed(own)):
        own += size
    return own == len(box) or (own > 0 and bool(_FORM_NOTE.match(box[own])) and not _DECISION.search(" ".join(box[own:])))


def printed_apart(text: str) -> str:
    """The reply as `reply_text` gives it, or "" when it is only what the form prints of itself."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "" if _only_print(lines) else " ".join(lines)


_PAGE_NUMBER = re.compile(r"^\W*(?:page|sheet)\W{0,3}\d{1,3}(?:\s?(?:of|/)\s?\d{1,3})?\W*$|^\W?[-\u2013\u2014]\s?\d{1,3}\s?[-\u2013\u2014]\W?$", re.IGNORECASE)


def own_reply(pages: list[str]) -> tuple[str, list[str], bool]:
    """(the words COMPANY has written in the reply boxes of ONE query's own form, the form's pages without them, whether each box has its end on the form). Every
    box is read, also one whose title a page break prints again. Its title stays; a "Note:", a "CONTRACTOR shall:" or a wrapped "Attachment 3 ..." inside COMPANY's
    words does not end them. A box with nothing under it that ends it goes to the end of its page."""
    from . import tq_form_boxes

    skip = _repeated_lines(pages)
    raw = [(n, ln) for n, page in enumerate(pages) for ln in page.splitlines()]
    # a title printed again on every page still ends the box above it, a page's own number is nobody's words
    kept = [i for i, (_n, ln) in enumerate(raw) if (said := ln.strip()) and not _PAGE_NUMBER.match(said)
            and (said.casefold() not in skip or tq_form_boxes.label_kind(said) or (_BOX_ENDS.match(said) and not said.casefold().startswith("technical")))]  # fmt: skip
    lines = [raw[i][1].strip() for i in kept]

    def title(ln: str) -> tuple[bool, str]:
        head, rest = _heading(ln)
        if head is not None:
            return True, rest
        if tq_form_boxes.label_kind(ln) is not None or ln.casefold().rstrip(" :") in _REPLY_SUBHEADINGS:
            return True, ""
        name, colon, rest = ln.partition(":")
        return (True, rest.strip()) if colon and tq_form_boxes.label_kind(name) is not None else (False, "")

    titles = {j: rest for j, ln in enumerate(lines) if (found := title(ln))[0] for rest in (found[1],)}
    if company := {j: rest for j, rest in titles.items() if "company" in lines[j].casefold()}:
        titles = {j: rest for j, rest in titles.items() if j in company or tq_form_boxes.label_kind(lines[j]) is not None}  # "Response" beside COMPANY's own titles is the contractor's
    parts = (tq_form_boxes.EVALUATION, tq_form_boxes.RESOLUTION)
    if any(tq_form_boxes.label_kind(lines[j].partition(":")[0]) in parts for j in titles):
        # a form with COMPANY's own evaluation or resolution box: "Client Response:" on it heads an earlier answer the contractor quotes in its request (live, 24 Dec 2026)
        titles = {j: rest for j, rest in titles.items() if j in company or tq_form_boxes.label_kind(lines[j].partition(":")[0]) in parts}
    words: list[str] = []
    gone: set[int] = set()
    marked: dict[int, str] = {}
    ended = bool(titles)
    order = sorted(titles)
    for at, start in enumerate(order):
        limit = order[at + 1] if at + 1 < len(order) else len(lines)
        end = next((j for j in range(start + 1, limit) if _BOX_ENDS.match(lines[j])), None)
        if end is None or not _CLOSED.match(lines[end]):
            end = next((j for j in range(start + 1, limit if end is None else end) if _BOX_FOOT.match(lines[j])), end)
        if end is None and limit == len(lines):
            page = raw[kept[start + 1]][0] if start + 1 < limit and not titles[start] else raw[kept[start]][0]  # a title at a page's end: its answer may stand on the next page
            end, ended = next((j for j in range(start + 1, limit) if raw[kept[j]][0] != page), limit), False
        box = [j for j in range(start + 1, limit if end is None else end)
               if not _PLACEHOLDER.match(lines[j]) and not tq_form_boxes.is_prompt(lines[j]) and not tq_form_boxes.is_foot(lines[j])]  # fmt: skip
        beside = "" if _PLACEHOLDER.match(titles[start]) or tq_form_boxes.is_prompt(titles[start]) else titles[start]
        if _only_print([part for part in (beside, *(lines[j] for j in box)) if part]):
            box = []
        elif beside:
            words.append(titles[start])
            marked[kept[start]] = titles[start]
        else:
            marked[kept[start]] = ""
        if box and not titles[start] and raw[kept[box[0]]][0] != raw[kept[start]][0]:
            ended = False  # nothing under the title on its own page: what the next page opens with may be the contractor's text that runs on
        words += [lines[j] for j in box]
        gone |= {kept[j] for j in box}
    if not words:
        return "", pages, ended
    out: list[list[str]] = [[] for _ in pages]
    for i, (n, ln) in enumerate(raw):
        if i in marked:
            out[n] += [ln[: ln.rindex(marked[i])].rstrip() if marked[i] else ln, REPLY_HIDDEN]
        elif i not in gone:
            out[n].append(ln)
    touched = {raw[i][0] for i in (*marked, *gone)}  # every other page is handed back exactly as it came
    return " ".join(words), ["\n".join(page) if n in touched else pages[n] for n, page in enumerate(out)], ended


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


def reply_text(pages: list[str]) -> str:
    """The written reply in full, line after line; "" when the form holds none."""
    return _reply_area(_lines(pages), whole=True)[1]


def reply_state(pages: list[str]) -> tuple[str, int]:
    """(state, readable characters of the reply). See the module text for the five states."""
    state, chars, _signed = _reading(pages)
    return state, chars


def _reading(pages: list[str]) -> tuple[str, int, str | None]:
    """`reply_state`, and the line that would sign the reply: ALWAYS None, so a written reply is always "reply_unsigned".

    No text rule can tell a COMPANY signature from the contractor's own originator / approval rows (owner's finding, 7 Dec 2026, and
    three review rounds on #2181: column-ordered tables, rows with no role word, placeholder and "not signed" values). Page text
    never proves a reply signed; the signed state ("approved") will come only from the AI reading of the signature table as a
    picture (a later change). Until then no reply in the library is cited as an earlier signed COMPANY ruling."""
    readable = sum(len(re.sub(r"\s+", "", p)) for p in pages)
    if not pages or readable < _MIN_TEXT * len(pages):
        return "unread", 0, None
    found, reply, _after = _reply_area(_lines(pages))
    if not found:
        return "no_form", 0, None
    if len(reply) < _MIN_REPLY and not _DECISION.search(reply):
        return "unanswered", 0, None
    return "reply_unsigned", len(reply), None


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


def form_date_latest(pages: list[str]) -> str | None:
    """The LATEST reading of any date written in the form's head (every head line that holds a date, not only "date" lines): the
    benchmark's rule for an item the tested query might see fails closed on it. None when the head holds no date."""
    head = []
    for ln in _lines(pages):
        if _heading(ln)[0] is not None:
            break
        head.append(ln)
    readings = [d for ln in head for d in date_readings(ln)]
    return max(readings).isoformat() if readings else None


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
        form_date_latest(pages),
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
