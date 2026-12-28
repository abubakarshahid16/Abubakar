"""WHAT A PROJECT LETTER SAYS ABOUT ITSELF: its number, its dates, the letters it answers and what kind of letter it is.

Pure reading of the letter's own words: no database, no AI, nothing sent, no app state. It is separate from the TQ/CFC number reader on
purpose (`technical_query_subject`): a letter that names a TQ in its subject must never join that query.

The kind is a SUGGESTION a person can correct, and it says what the letter is ABOUT: its subject decides, and only words that claim or refuse
something in the letter itself outweigh it. A word such as "payment" in passing makes no payment letter. `needs_person` is the safe side and
apart from the kind: only a technical letter without a single sign of contract, money or law needs none; every other goes to a person.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

KINDS = (
    "contract",
    "subcontractor",
    "staff",
    "vendor_list",
    "access",
    "admin",
    "technical",
    "unsure",
)

# "<project>-<contractor>-<company>-L-<number>", with a two-figure year at the end on some letters ("-L-0014-26"). "IQ-L-0001"
# is an interface query, never a letter. Who writes to whom takes three parts before the L: with fewer it is a standard's or a
# drawing's number ("ABCD-L-105").
LETTER_NO = re.compile(
    r"(?<![A-Za-z0-9-])(?P<series>(?:[A-Za-z0-9]+-){3,6})(?<![IT]Q-)(?<!CFC-)L(?:TR|ET)?-(?P<num>\d{3,6})(?:-(?P<year>\d{2}))?(?![\dA-Za-z])",
    re.IGNORECASE,
)
_SHORT = re.compile(r"(?<![A-Za-z0-9-])L-(?P<num>\d{3,6})(?![\d-])")
_MONTHS = (
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "oct",
    "nov",
    "dec",
)
_MON = r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_DAY = r"(?P<d>\d{1,2})(?:\s?(?:st|nd|rd|th)\b|[\"'°*\u201d\u2019]{1,2})?"
_DATES = (
    re.compile(rf"\b{_MON}\s+{_DAY}\s*,?\s*(?P<y>20\d\d)\b", re.IGNORECASE),
    re.compile(
        rf"(?<!\d){_DAY}\s*(?:of\s+)?[-\s]?{_MON}[-\s]*,?\s*(?P<y>20\d\d)\b",
        re.IGNORECASE,
    ),
)
_SOON = re.compile(
    r"\b(?:at\s+(?:the|your)\s+earli\w*|as\s+soon\s+as\s+possible|asap|urgent(?:ly)?|immediate(?:ly)?)\b",
    re.IGNORECASE,
)
_OWN = re.compile(
    r"^[ \t]*our\s+ref[^:\n]*:[ \t]*(?P<v>.*)$", re.IGNORECASE | re.MULTILINE
)
_DATE_LINE = re.compile(
    r"^[ \t]*date[ \t]*:[ \t]*(?P<v>.*)$", re.IGNORECASE | re.MULTILINE
)
_ADDRESSED = re.compile(r"^[ \t]*(?:attention\b|attn\b|dear\b)", re.IGNORECASE | re.MULTILINE)
_SUBJECT = re.compile(r"^[ \t]*subject[ \t]*:[ \t]*", re.IGNORECASE | re.MULTILINE)
# "Subject", and the colon alone on the next line
_LONE_COLON = re.compile(
    r"^(?P<label>[ \t]*(?:subject|references?|date|attention(?:[ \t]+to)?|(?:our|your)[ \t]+ref[^:\n]{0,12}))[ \t]*\n[ \t]*:",
    re.IGNORECASE | re.MULTILINE,
)
_STACKED = re.compile(
    r"^(?P<subject>[ \t]*subject[ \t]*:)[ \t]*\n(?P<reference>[ \t]*references?[ \t]*:)[ \t]*\n(?P<words>(?:(?!with\s|dear\b)[ \t]*\S[^\n]{0,400}\n){2,6})",
    re.IGNORECASE | re.MULTILINE,
)
_REFERENCE = re.compile(
    r"^[ \t]*(?:your\s+ref[^:\n]*|references?)[ \t]*:", re.IGNORECASE | re.MULTILINE
)
_REPLY_BY = re.compile(
    r"^[ \t]*(?:reply|response)\s+(?:date|(?:required\s+)?by)[ \t]*:[ \t]*(?P<v>.*)$",
    re.IGNORECASE | re.MULTILINE,
)
_REPLY_WANTED = re.compile(
    r"^[ \t]*(?:(?:reply|response)\s+required|requires?\s+(?:response|reply))[ \t]*:[ \t]*(?P<v>.*)$",
    re.IGNORECASE | re.MULTILINE,
)
# a letter's own fields: a subject or a reference list written over several lines ends at the next one
_NEXT = re.compile(
    r"^[ \t]*(?:dear\b|(?:our|your)\s+ref|references?[ \t]*:|subject[ \t]*:|attention|with\s+(?:further\s+)?reference|reference\s+is\s+made|"
    r"further\s+to|in\s+response|pursuant|project[ \t]*:|date[ \t]*:|[ \t]*$)",
    re.IGNORECASE | re.MULTILINE,
)
#: The letter's own number on a line of its own (the one in the file's name) ends a block that has something in it; below a bare
#: "Reference:" or in a list of such lines it is a reference.
_LETTER_LINE = re.compile(r"[ \t]*letter\s+(?:no|ref)", re.IGNORECASE)
_END = re.compile(
    r"^[ \t]*(?:yours\s+(?:faithfully|sincerely|truly)|(?:best|kind)\s+regards|thank\s+you\s*,)",
    re.IGNORECASE | re.MULTILINE,
)

# Signs of contract, money or law. One is enough: the letter goes to a person.
_CONTRACT = tuple(
    (word, re.compile(pattern, re.IGNORECASE))
    for word, pattern in (
        ("reserves its rights", r"\breserv(?:e|es|ing|ation)\b[^.]{0,40}\brights?\b"),
        ("without prejudice", r"\bwithout\s+prejudice\b"),
        ("entitlement", r"\bentitle(?:d|ment|s)?\b"),
        ("claim", r"\bclaims?\b"),
        ("dispute", r"\bdisputes?\b|\barbitration\b"),
        (
            "change",
            r"\b(?:change\s+(?:orders?|requests?|proposals?)|variation\s+(?:orders?|requests?)|(?:a|this)\s+(?:change|variation)\b)",
        ),
        ("extension of time", r"\bextension\s+of\s+time\b|\btime\s+extension\b"),
        (
            "delay",
            r"\bdelay(?:s|ed)?\b[^.]{0,60}\b(?:attribut|caus|compan|contractor|damages)\w*",
        ),
        ("cost", r"\b(?:cost|costs|price|compensation|reimburse\w*|remuneration)\b"),
        (
            "schedule impact",
            r"\b(?:schedule|time)\s+(?:impacts?|implications?)\b|\bimpacts?\b[^.]{0,60}\bschedule\b",
        ),
        ("milestone", r"\bcritical\s+milestones?\b|\bscheduled\s+completion\s+date\b"),
        (
            "payment",
            r"\b(?:payments?|invoices?|bonds?|bank\s+guarantees?|retention|penalt(?:y|ies)|taxe?s?|taxation)\b",
        ),
        (
            "liability",
            r"\bliab(?:le|ility|ilities)\b|\bindemni\w+\b|\bwaive\w*\b|\binsurance\b",
        ),
        ("amendment", r"\bamendments?\b|\bamend\s+(?:the|this)\s+contract\b"),
        (
            "subcontractor consent",
            r"\bnon[-\s]?objection\b|\bsubcontract(?:s|ing|ors?)?\b",
        ),
        (
            "notice",
            r"\bnotice\s+of\b|\bformal\s+notice\b|\bhereby\s+(?:gives?\s+notice|notif(?:y|ies))\b",
        ),
        (
            "breach or stop",
            r"\bbreach\w*\b|\btermination\b|\bsuspen(?:d|sion)\b|\bforce\s+majeure\b|\bnon[-\s]?complian\w+",
        ),
        ("confidentiality", r"\bconfidentiality\b|\bnon[-\s]?disclosure\b"),
    )
)
#: Of these, the ones that make a letter a contract letter whatever its subject says: somebody claims, refuses or threatens something.
_STRONG = {
    "reserves its rights",
    "without prejudice",
    "entitlement",
    "claim",
    "dispute",
    "extension of time",
    "delay",
    "liability",
    "breach or stop",
}
_SUBJECT_KIND = (  # read from the subject only, the first that fits: a body names people, meetings and vendors in every kind of letter
    (
        "contract",
        re.compile(
            r"\b(?:change|variation)\s+(?:orders?|requests?|proposals?)\b|\bclaims?\b|\bpayments?\b|\binvoices?\b|\bbank\b|\bbonds?\b|\btax(?:es|ation)?\b|"
            r"\bmilestones?\b|\bcontractual\b|\bamendments?\b|\bextension\s+of\s+time\b|\bpenalt(?:y|ies)\b|\binsurance\b|\bnotice\s+of\b|"
            r"\bnon[-\s]?complian\w+|\bconfidentiality\b|\bwaiver\b|\bimpacts?\s+of\b|\bcosts?\b|\bdelays?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "access",
        re.compile(
            r"\baccess\b|\buser\s+accounts?\b|\bpermits?\b|\bptw\b|\bgate\s+pass\w*|\bvisas?\b|\bsecurity\b|\bportal\b|\bsoftware\b|"
            r"\b(?:it|network|service)\s+(?:disruption|outage)\b|\baccommodation\b",
            re.IGNORECASE,
        ),
    ),
    (
        "subcontractor",
        re.compile(
            r"\bsub[-\s]?contract(?:s|ing|ors?)?\b|\bnon[-\s]?objection\b|\bnol\b",
            re.IGNORECASE,
        ),
    ),
    (
        "vendor_list",
        re.compile(
            r"\b(?:bidders?|vendors?|suppliers?)['\u2019]?s?\s+lists?\b|\blists?\s+of\s+(?:\w+\s+)?(?:bidders|vendors|suppliers)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "staff",
        re.compile(
            r"\bcvs?\b|\bcurricul\w+|\bkey\s+personnel\b|\borgani[sz]ation(?:al)?\s+charts?\b|\bnominat\w+|\b(?:manager|coordinator|representative|engineer)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "admin",
        re.compile(
            r"\bmeetings?\b|\bminutes\b|\binvitation\b|\bworkshops?\b|\bvisits?\b|\bgovernance\b|\bmou\b|\bmemorandum\b|\bcoordination\b",
            re.IGNORECASE,
        ),
    ),
)
_TECHNICAL = re.compile(
    r"\b(?:drawings?|data\s?sheets?|specifications?|p&ids?|technical|calculations?|(?:tag|sequence)\s+numbers?|numbering|procedures?|documents?|"
    r"documentation|standards?|design|engineering|equipment|materials?|inspection|test(?:ing|s)?|survey|mapping|study|deliverables?|schedule|feed|"
    r"(?:plant|fluid)\s+codes?|area\s+breakdown|satips?|saics?|satrs?|saes)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Letter:
    reference: str | None  # the letter's own number, capitals, without spaces
    series: str | None  # the part before "L-"
    number: int | None
    printed: bool  # its number stands on the page itself, not only in the file's name
    addressed: bool  # it names whom it is for ("Attention:", "Dear Sir"), as every letter does and no drawing
    subject: str | None
    dated: date | None
    date_doubt: bool  # the printed year is not the year in the letter's own number: a person looks
    answers: tuple[str, ...]  # the letters its reference lines name
    mentions: tuple[str, ...]  # other letters named in its text
    reply_wanted: bool | None  # None = not said, or the tick could not be read
    reply_by: date | None
    #: The Date line, when it is filled and cannot be read.
    dated_said: str | None
    reply_by_said: (
        str | None
    )  # the words of the field, so that a person sees what could not be read
    reply_soon: bool  # "at the earliest": wanted soon, no day given
    kind: str
    needs_person: bool
    signs: tuple[str, ...]  # what in the letter speaks of contract, money or law


def is_letter(found: Letter) -> bool:
    """Read as a letter for sure: its own number, its subject and whom it is for all stand on the page."""
    return found.printed and found.addressed and bool(found.subject)


def _joined(text: str) -> str:
    """The text with what a page's layout tore apart put together again: a number broken over two lines ("...-L-\\n00045"), a label
    whose colon stands on the line below it, and the labels "Subject:" and "Reference:" printed above each other before their words."""
    whole = re.sub(
        r"(?<=[A-Za-z0-9])-[ \t]*\n[ \t]*(?=[A-Z0-9]+(?:-|\b))",
        "-",
        text.replace("\r", "").replace("\u2011", "-"),
    )
    whole = _LONE_COLON.sub(r"\g<label>:", whole)
    return _STACKED.sub(_unstacked, whole)


def _unstacked(found: re.Match[str]) -> str:
    """The reference begins at the first line that names a letter; what stands before it is the subject. Without one: left as printed."""
    lines = found["words"].splitlines(keepends=True)
    at = next((i for i, line in enumerate(lines) if LETTER_NO.search(line)), 0)
    if not at:
        return found[0]
    return f"{found['subject']} {''.join(lines[:at])}{found['reference']} {''.join(lines[at:])}"


def _reference(found: re.Match[str]) -> str:
    year = f"-{found['year']}" if found["year"] else ""
    return f"{found['series']}L-{found['num']}{year}".upper()


def numbers(text: str | None) -> tuple[str, ...]:
    """Every letter number in the text, once, in order. A short "L-00033" takes the series of the full number before it."""
    found: list[str] = []
    series = ""
    spots = [(m.start(), m, True) for m in LETTER_NO.finditer(text or "")] + [
        (m.start(), m, False) for m in _SHORT.finditer(text or "")
    ]
    for _, m, full in sorted(spots, key=lambda s: s[0]):
        if full:
            series, one = m["series"].upper(), _reference(m)
        elif series:
            one = f"{series}L-{m['num']}"
        else:
            continue
        if one not in found:
            found.append(one)
    return tuple(found)


#: A date that stands there, with figures or a month's name ("05/12/2031", "5-Dec-31", "6th of December 2", "5 Dec"): when `day` cannot read it, it
#: is shown. A page number under an empty field, a letter number or "within 7 days" is none.
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?![a-z])"
FIGURES = re.compile(
    rf"(?<!\d)\d{{1,4}}\s?[./-]\s?(?:\d{{1,2}}|{_MONTH})\s?[./-]\s?\d{{2,4}}(?!\d)|(?<!\d)\d{{1,2}}(?:st|nd|rd|th)?(?:\s+of)?[\s.,-]*{_MONTH}"
    rf"|(?<![a-z]){_MONTH}[\s.,-]*\d|^\W*\d{{1,2}}[./]\d{{1,2}}\b", re.IGNORECASE)


def day(text: str | None) -> date | None:
    """The first full date written with a month's name. 03/04/2026 is not read: which figure is the day cannot be known."""
    spots = [m for pattern in _DATES for m in pattern.finditer(text or "")]
    for m in sorted(spots, key=lambda m: m.start()):
        try:
            return date(
                int(m["y"]), _MONTHS.index(m["mon"][:3].lower()) + 1, int(m["d"])
            )
        except ValueError:  # 31 November
            continue
    return None


def _block(text: str, start: int, most: int = 6, named: tuple[str, ...] = ()) -> str:
    """The field's lines from `start` to the next field, a blank line or `most` lines. A list of letters goes on as long as each line names one.
    `named`: the letter's own number by its file name (`_file_says`)."""
    first, _, rest = text[start:].partition("\n")
    lines = [first]
    for n, line in enumerate(rest.split("\n"), 2):
        if n > most and (most < 6 or not numbers(line)):
            break
        if _NEXT.match(line) or (
            _LETTER_LINE.match(line) and any(x.strip() for x in lines) and not any(re.search(r"letter\s+(?:no|ref)", x, re.IGNORECASE) for x in lines) and set(numbers(line)) & set(named)):
            break
        lines.append(line)
    return "\n".join(lines)


def _value(pattern: re.Pattern[str], text: str) -> str:
    """The value beside a label, or on the next line when the label stands alone."""
    m = pattern.search(text)
    if not m:
        return ""
    if m["v"].strip():
        return m["v"].strip()
    following = text[m.end() :].lstrip("\n").split("\n", 1)[0].strip()
    return "" if ":" in following else following


def _letter_only(text: str) -> str:
    """The letter without what is attached behind it: another letter in the file has its own dates and numbers."""
    end = _END.search(text)
    if not end:
        return text
    page = text.find("\f", end.end())
    again = _SUBJECT.search(text, end.end())
    stops = [p for p in (page, again.start() if again else -1) if p >= 0]
    return text[: min(stops)] if stops else text


def kind_of(subject: str | None, body: str | None) -> tuple[str, tuple[str, ...]]:
    """What the letter is about, and every sign of contract, money or law in it."""
    whole = " ".join(f"{subject or ''}\n{body or ''}".split())
    signs = tuple(word for word, pattern in _CONTRACT if pattern.search(whole))
    if _STRONG & set(signs):
        return "contract", signs
    title = " ".join((subject or "").split())
    for kind, pattern in _SUBJECT_KIND:
        if pattern.search(title):
            return kind, signs
    if _TECHNICAL.search(title):
        return "technical", signs
    return ("contract" if signs else "unsure"), signs


def _file_says(filename: str | None, named: tuple[str, ...]) -> tuple[str, ...]:
    """The letter's own number when the file is called just that. "Reply to ...", a second number or words before it name another letter too."""
    own = len(named) == 1 and LETTER_NO.match((filename or "").strip().replace("_", " ")) and not re.search(r"\b(?:reply|response|answer|re)\b", filename or "", re.IGNORECASE)
    return named if own else ()


def read(text: str | None, filename: str | None = None) -> Letter:
    """Read one letter from its text. What is not found is None: nothing is guessed."""
    text = _letter_only(_joined(text or ""))
    named = numbers(
        re.sub(r"\.[A-Za-z0-9]{2,5}$", "", filename or "").replace("_", " ")
    )
    subject_at = _SUBJECT.search(text)
    head = text[: subject_at.start()] if subject_at else text[:1500]
    said, own_line = _file_says(filename, named), numbers(_value(_OWN, head))
    reference_lines = [
        text[m.start() : m.end()] + _block(text, m.end(), named=() if own_line else said)
        for m in _REFERENCE.finditer(text)
    ]
    if own_line:  # a reminder may print the older letter's number beside its own: the file's name then says which is which
        own = next((n for n in own_line if n in named), own_line[0])
    else:
        bare = head
        for block in reference_lines:
            bare = bare.replace(block, " ")
        # "Ref" above "Letter No": the one on the letter's own line, when the file's name says the same
        printed = numbers("\n".join(x for x in bare.split("\n") if _LETTER_LINE.match(x)))
        own = next((n for n in said if n in printed), None) or next(iter(numbers(bare) or named), None)
    answers = tuple(n for n in numbers("\n".join(reference_lines)) if n != own)
    answers += tuple(n for n in own_line if n != own and n not in answers)
    mentions = tuple(n for n in numbers(text) if n != own and n not in answers)
    subject = (
        " ".join(_block(text, subject_at.end(), 4).split()) if subject_at else None
    )
    line = _value(_DATE_LINE, head)
    unread = line if FIGURES.search(line) and not day(line) else None
    dated = day(line) or (None if unread else day(head))  # a filled Date line that cannot be read borrows no other date of the page
    parts = LETTER_NO.search(own) if own else None
    year = parts["year"] if parts else None
    # "Yes [] : No [x]" prints both words and loses the tick: only a field with one word is an answer
    wanted = _value(_REPLY_WANTED, text).strip(" .:").lower()
    by = _value(_REPLY_BY, text)
    end = _END.search(text)
    kind, signs = kind_of(
        subject,
        text[subject_at.end() if subject_at else 0 : end.start() if end else len(text)],
    )
    return Letter(
        reference=own,
        series=parts["series"].rstrip("-") if parts else None,
        number=int(parts["num"]) if parts else None,
        printed=own in numbers(text) if own else False,
        addressed=bool(_ADDRESSED.search(text)),
        subject=subject or None,
        dated=dated,
        dated_said=unread,
        date_doubt=bool(dated and year and dated.year % 100 != int(year)),
        answers=answers,
        mentions=mentions,
        reply_wanted={"yes": True, "no": False}.get(wanted),
        reply_by=day(by),
        reply_by_said=by or None,
        reply_soon=bool(_SOON.search(by)),
        kind=kind,
        needs_person=kind != "technical" or bool(signs),
        signs=signs,
    )
