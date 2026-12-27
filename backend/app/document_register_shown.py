"""WHAT THE REGISTER SHOWS FOR A CONTRACT OR A STANDARD WHOSE NUMBER, TITLE OR REVISION IS BLANK (owner, 24 Dec 2026: "our system
is like a document controller who will handle all documents, organise them, manage them").

The register reader never WRITES the number, title and revision of a contract or a rule book (`document_register_store.protected`):
the general review reads those columns. So every such paper stood in the register with blank columns. Here the same facts are READ
from the file name and the first pages and SHOWN only: no column is written, no revision link is made, no review reads them, and
a value already stored or a field an engineer set or cleared is left alone (`document_register_list.all_rows`).

NOTHING IS GUESSED: the number must stand at the START of the file name in a known shape (the shapes only, never a real number); a
revision is taken only when the name states one, once, about the paper itself; the title is taken only from between the two lines
that frame it on the page, or from two or more words of the file name; anything else stays blank and flagged as before.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from . import document_register as R

WHERE_NAME = "file name (shown only, not stored)"
WHERE_PAGE = "title block on page {n} (shown only, not stored)"
FIELDS = ("number", "title", "revision", "date")
#: Pages looked at for the title: a comment sheet often stands before the title page. Their text layer only, never a scan's reading.
TITLE_PAGES = 8

_END = r"(?![0-9A-Za-z-])"
_FEED_SHAPE = r"\d{6}[A-Z]-\d{4}-[A-Z]{2,4}-\d{4}(?:-\d{4})?(?:-\d{3,4})?"
_STANDARD_SHAPE = (r"(?:SAES|SABP)-[A-Z]{1,2}-\d{3}[A-Z]?|(?:SAEP|SAER)-\d{1,5}|\d{2}-SAMSS-\d{3}|SATIP-[A-Z]-\d{3}-\d{2}"
                   r"|(?:SAF|SEC)-\d{2}|\d{2}-SAIP-\d{2,3}")
#: A FEED paper: `<6 digits><letter>-<4 digits>-<2 to 4 letters>-<4 digits>[-<4 digits>][-<3 or 4 digits>]`, the last part never a
#: year from 1900 to 2039. The end must be a real end: a longer number, or one with a part this shape does not know, is never cut short.
_FEED = re.compile(rf"^(?P<n>{_FEED_SHAPE})(?<!-19\d\d)(?<!-20[0-3]\d){_END}", re.I)
#: "...-1700-2001_02": a number and its revision, or a year and a month. A number only when the contract's own list names it (`listed`).
_LIKE_A_YEAR = re.compile(rf"^(?P<n>{_FEED_SHAPE})_(?P<r>\d\d)$", re.I)
#: An underscore typed for the dash inside a FEED number ("...-1960_0851-001"): only where a three-digit sheet follows, so it is no revision.
_SLIP = re.compile(r"^(\d{6}[A-Z]-\d{4}-[A-Z]{2,4}-\d{4})_(?=\d{4}-\d{3}(?![0-9A-Za-z]))", re.I)
#: A company standard ("SAES-Z-999", "SAEP-9999", "99-SAMSS-001", "SAF-99"). Dashes only: "SEC 12" may be a section.
_STANDARD = re.compile(rf"^(?P<n>{_STANDARD_SHAPE}){_END}", re.I)
_PAPER_NUMBER = re.compile(rf"(?<![0-9A-Za-z])(?:{_FEED_SHAPE}|{_STANDARD_SHAPE})", re.I)
#: The revision of a NUMBERED paper stands right after its number: "_01" as the whole rest of the name ("_1_" is a downloaded copy,
#: "_24.01.2024" a date, "_24 Inch" words), or "Rev 07" and then the end or " - " and the title.
_NUMBERED_REVISION = re.compile(r"^(?:_(?P<a>\d{1,2}|[A-Z]\d?)|[ _-]{1,3}rev[ ._]{0,2}(?P<b>\d{1,2}|[A-Z]\d?)(?=$|[ _]+-[ _]+\S))(?P<rest>.*)$", re.I)
#: ... or two figures from "00" to "09" and then the title ("_02_Interface Plan"); a month, a second "Rev" or a mark of a part
#: or a size ("_01_Sheet 2", "_05_Inch") decides nothing.
_REVISION_THEN_TITLE = re.compile(r"^_(?P<r>0\d)_(?!(?:sheets?|sht|copy|parts?|pages?|vol(?:ume)?|section|attachment|appendix|annex|inch|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?"
    r"|nov(?:ember)?|dec(?:ember)?)(?![a-z]))(?!.*(?<![a-z])(?:rev(?:ision)?(?![a-z])|r\d{1,2}(?![0-9a-z])))(?=[A-Z]{3})", re.I)
#: The revision of a paper with NO number: "Rev 08" as the very end of the name.
_LAST_REVISION = re.compile(r"[ _-]rev[ ._]{0,2}(?P<r>\d{1,2}|[A-Z]\d?)$", re.I)
#: The name speaks of another paper: its revision and words may be that paper's.
_ABOUT_ANOTHER = re.compile(
    r"\b(?:comments?|repl(?:y|ies)|respon[sd]\w*|answers?|review|deviation|waiver|vs|versus|supersed\w*|replac\w*|cancel\w*)\b", re.I)
_COPY_NOTE = re.compile(r"\b(?:editorial|clean copy|revision)\b", re.I)

_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATE = re.compile(rf"^(?:\d{{1,2}}[ /.-](?:\d{{1,2}}|{_MONTH})[ /.,-]+\d{{4}}|{_MONTH} \d{{1,2}},? \d{{4}}|\d{{4}}-\d{{1,2}}-\d{{1,2}})$", re.I)
#: What a plain title line never holds: a colon, a clause number at its start, a sentence, a month and a year, a page count, a label or
#: a fixed line of the page. One such line between the two framing lines and no title is taken.
_FURNITURE = re.compile(
    rf":|^\d+(?:\.\d+)*[.)]?(?:\s|$)|\bshall\b|\.$|©|\.{{4,}}|\b{_MONTH}[ -]*\d{{2,4}}\b|\d[/.-]\d{{1,2}}[/.-]\d{{2,4}}"
    r"|\b\d+ of \d+\b|^(?:page|sheet|previous|next|issued?|contact|rev|revision|date|effective|approved|prepared|checked|scale|client"
    r"|contents|table of|scope|conflicts|references|(?:company )?(?:doc|document|contract|order|service order)\.? no)\b"
    r"|general use|uncontrolled|confidential|all rights reserved|^rev(?:ision)?\.? ?\w{1,3}$", re.I)
_FEED_TOP = re.compile(r"^(?:uncontrolled when printed|rev\. [0-9A-Z]{1,2})$", re.I)
_FEED_END = re.compile(r"^contractor doc(?:ument)?\.? no\b\.?\s*:?\s*(?P<v>.*)$", re.I)
_STANDARD_END = re.compile(r"^document responsibility\s*:", re.I)
_MAX_LINES = 5


#: The running head of a standard's inner pages: its own number, its issue line, then the title, down to the copyright or page line.
_HEAD_LINE = re.compile(r"^(?:issue date|next (?:planned update|revision|issue)|previous (?:issue|revision))\b", re.I)
_HEAD_DATE = re.compile(rf"(?:\d{{1,2}} {_MONTH} \d{{4}}|{_MONTH} \d{{1,2}},? \d{{4}}|TBD)", re.I)
_HEAD_END = re.compile(r"^(?:©|page \d+ of \d+|saudi aramco:)", re.I)
WHERE_HEAD = "running head on page {n} (shown only, not stored)"
WHERE_LIST = "the contract's own document list, page {n} (shown only, not stored)"
#: Said beside the paper's own revision, which stays: a person asks for the newer paper.
NEWER_LISTED = "; the contract's own index, page {n}, names revision {r}, which is newer than this paper"
WHERE_ISSUE = "issue date printed on page {n} (shown only, not stored)"
WHERE_FORM = "the form's own heading on page {n} (shown only, not stored)"
WHERE_REVISION = "revision printed on page {n} (shown only, not stored)"
#: A line that is ONLY a revision ("Rev. 00", "Rev. No. 02", "Revision 3"): the paper's own footer or title block.
#: A letter stands apart: the heading "REVISIONS" of a drawing's revision table is not revision "S".
_REVISION_LINE = re.compile(r"^(?:page \d+ of \d+ ?[/|,-]? ?)?rev(?:ision)?\.?(?: ?no\.?)? ?[:.]? ?(?P<r>\d{1,2}|(?<![a-z])[A-Z]\d?)$", re.I)


def _name_match(filename: str) -> re.Match | None:
    stem = _SLIP.sub(r"\1-", R._stem(filename).strip())
    return _FEED.match(stem) or _STANDARD.match(stem)


def name_number(filename: str) -> str | None:
    """The paper's own number, when its file name STARTS with one of a known shape."""
    m = _name_match(filename)
    return m["n"].upper() if m else None


def like_a_year(filename: str) -> re.Match | None:
    """The number and the revision of a name whose number ends like a year; the contract's list must name that number before it counts."""
    return None if name_number(filename) else _LIKE_A_YEAR.match(R._stem(filename).strip())


def _about_another(filename: str) -> bool:
    """Does the name speak of another paper: a word such as "comments", or a known number that is not the one it starts with?"""
    stem = R._stem(filename).strip()
    m = _name_match(filename)
    rest = stem[m.end() :] if m else stem
    return bool(_ABOUT_ANOTHER.search(rest.replace("_", " ")) or _PAPER_NUMBER.search(rest))


def name_revision(filename: str) -> str | None:
    """The revision the file name states about the paper itself, only in its exact place (see the two shapes above); else None."""
    if _about_another(filename) or len(re.findall(r"(?<![A-Za-z])rev(?:ision)?(?![A-Za-z])", filename, re.I)) > 1:
        return None
    stem = R._stem(filename).strip()
    m = _name_match(filename)
    if not m:
        last = _LAST_REVISION.search(stem)
        return last["r"].upper() if last else None
    if titled := _REVISION_THEN_TITLE.match(stem[m.end() :]):
        return titled["r"]
    got = _NUMBERED_REVISION.match(stem[m.end() :])
    if not got or (got["a"] and got["rest"]):
        return None
    return (got["a"] or got["b"]).upper()


def _name_title(filename: str) -> str | None:
    """The words of the file name (after its number) when they are a title: two words or more, not only a note on the copy
    ("Editorial Revision", "clean copy"), and not about another paper."""
    if _about_another(filename):
        return None
    m = _name_match(filename)
    if m:
        rest = R.REVISION.sub(" ", R._stem(filename).strip()[m.end() :]).replace("_", " ")
    else:
        rest = R.read_title(re.sub(r"[ _]_\d{1,2}_$", "", R._stem(filename).strip()) + ".pdf", "").value or ""  # less a copy mark
    if (m and _COPY_NOTE.search(rest)) or len(re.findall(r"[A-Za-z]{3,}", rest)) < 2:
        return None
    return _join([rest])


def _join(lines: list[str]) -> str | None:
    text = " ".join(" ".join(lines).split()).strip(" .;:-")
    if len(lines) > _MAX_LINES or len(text) > R._MAX_VALUE or not re.search(r"[A-Za-z]{3}", text):
        return None
    return text


def _is(number: str, written: str) -> bool:
    """Is the written value exactly this number and nothing more?"""
    return written.strip().rstrip(".").upper() == number.upper()


def page_title(number: str, page: str) -> str | None:
    """The title on one page, only when it stands between the lines that frame it: on a standard, its own number and "Document
    Responsibility:"; on a FEED paper, "Uncontrolled When Printed" and "CONTRACTOR DOC NO:" with exactly the paper's OWN number.
    Dates standing alone are left out; any other page furniture between them means the title is not certain: none is taken."""
    lines = [" ".join(ln.split()) for ln in (page or "").splitlines() if ln.strip()]
    feed = bool(_FEED.match(number))
    for end, line in enumerate(lines):
        frame = (_FEED_END if feed else _STANDARD_END).match(line)
        if not frame:
            continue
        if feed and not _is(number, frame["v"] or (lines[end + 1] if end + 1 < len(lines) else "")):
            continue
        for top in range(end - 1, max(-1, end - _MAX_LINES - 4), -1):
            if _FEED_TOP.match(lines[top]) if feed else R.number_key(lines[top]) == R.number_key(number):
                words = [ln for ln in lines[top + 1 : end] if not _DATE.match(ln)]
                return None if any(_FURNITURE.search(ln) for ln in words) else _join(words)
        return None
    return None


#: A file that is a slice of a merged file: its pages may be several papers'.
_MERGED = re.compile(r"\bmerged pages\b", re.I)


def head_title(number: str, page: str) -> str | None:
    """The title in a standard's running head: the lines after its own number and its issue line(s), down to the copyright or page line.
    A title may hold a colon ("Valves: Gate"); any other page furniture among the lines means it is not certain: none is taken."""
    lines = [" ".join(ln.split()) for ln in (page or "").splitlines() if ln.strip()]
    for top, line in enumerate(lines[:12]):
        if not re.search(rf"(?:^| ){re.escape(number)}$", line, re.I):
            continue
        rest = lines[top + 1 : top + 10]
        words, seen_issue = [], False
        for ln in rest:
            if _HEAD_END.match(ln):
                got = _join(words) if seen_issue and words else None
                return None if got and any(_FURNITURE.search(w.replace(":", " ")) for w in words) else got
            if _HEAD_LINE.match(ln):
                seen_issue = True
                tail = _HEAD_DATE.split(ln)[-1].strip() if _HEAD_DATE.search(ln) else ""
                if re.search(r"[A-Za-z]{3}", tail):
                    words.append(tail)  # the title begins on the same line as the last date
            elif seen_issue:
                words.append(ln)
        return None
    return None


_FOOT_PAGES = 5


def page_revision(pages: list[tuple[int, str]]) -> tuple[str, int] | None:
    """(revision, page) when a line that is ONLY a revision stands on at least half of the first pages that have text (the paper's running
    foot) and all of them say the same one; else None. A revision table prints several, and a file made of several papers prints
    one here and there: both decide nothing. One page of the foot that also quotes an OLDER revision does not hide a foot that stands on five pages or more."""
    found: dict[str, list[int]] = {}
    with_text = [n for n, text in pages if (text or "").strip()]
    for n, text in pages:
        for ln in (text or "").splitlines():
            if m := _REVISION_LINE.match(" ".join(ln.split())):
                on = found.setdefault(m["r"].upper(), [])
                if n not in on:
                    on.append(n)
    if not found:
        return None
    (revision, on), *others = sorted(found.items(), key=lambda f: -len(f[1]))
    if others:
        (quoted, at), *more = others
        older = quoted.isdigit() and revision.isdigit() and int(quoted) < int(revision)
        if len(on) < _FOOT_PAGES or more or len(at) > 1 or at[0] not in on or not older:
            return None
    return (revision, on[0]) if 2 * len(on) >= len(with_text) else None


_ORDINAL = re.compile(r"(?<=\d)(?:st|nd|rd|th)\b")


#: "Previous Issue:" or "Next Revision" alone on its line: the date beside it is another edition's.
_OTHER_ISSUE = re.compile(r"^(?:previous|next)\b[^0-9]*$", re.I)


_KIND_AND_DATE = re.compile(
    r"^(?:Engineering (?:Standard|Procedure|Report)|Materials System Specification|Best Practice)\s+(?P<date>\S.{5,24})$", re.I)


def _of_another_issue(cover: list[str], at: int) -> bool:
    """The date on this line belongs to the edition before or after: such a label stands under it, or above it with nothing but labels and
    dates between."""
    if at + 1 < len(cover) and _OTHER_ISSUE.match(cover[at + 1]):
        return True
    up = at - 1
    while up >= 0 and _DATE.match(cover[up]):
        up -= 1
    return up >= 0 and bool(_OTHER_ISSUE.match(cover[up]))


def _cover_date(number: str | None, pages: list[tuple[int, str]]) -> str | None:
    """The one date standing alone right beside a standard's own number on its cover (a design paper prints a table of dates there)."""
    from .agent_edition import as_iso_date

    if not number or not _STANDARD.match(number):
        return None
    cover = [_ORDINAL.sub("", " ".join(ln.split())) for n, text in pages if n == 1 for ln in (text or "").splitlines() if ln.strip()]
    for i, ln in enumerate(cover):
        if _is(number, ln):
            beside = {d for j in (i - 1, i + 1) if 0 <= j < len(cover) and _DATE.match(cover[j]) and (d := as_iso_date(cover[j]))
                      and not _of_another_issue(cover, j)}
            if len(beside) != 1:  # "Engineering Standard 05 April 2023": the date on the line that says what kind of paper it is
                beside = {d for j in range(max(0, i - 2), i + 3) if j < len(cover) and (m := _KIND_AND_DATE.match(cover[j])) and (d := as_iso_date(m["date"]))}
            return beside.pop() if len(beside) == 1 else None
    return None


def printed_issue(number: str | None, pages: list[tuple[int, str]]) -> tuple[str, int, str] | None:
    """(date, page, a note) the paper prints for its own issue: the date beside a standard's own number on its cover, else a labelled
    "Issue Date" (one value over the first pages), else a month and year alone on a line of every page read. The cover is what was
    issued: an inside page's heading is sometimes left from the edition before, and then the note says what it prints. Never the
    "Previous" or "Next" date; without a cover date, two different labelled dates decide nothing."""
    from .agent_edition import _ISSUE_LABEL, as_iso_date

    labelled: dict[str, int] = {}
    for n, text in pages[:3]:
        for ln in (text or "").splitlines():
            m = _ISSUE_LABEL.match(" ".join(ln.split())[:120])
            if m and (d := as_iso_date(m.group("value"))):
                labelled.setdefault(d, n)
    if cover := _cover_date(number, pages):
        others = [f"page {n} says {d}" for d, n in sorted(labelled.items(), key=lambda x: x[1]) if d != cover]
        return cover, 1, f"the cover's date; {', '.join(others)}" if others else ""
    if labelled:
        return (*next(iter(labelled.items())), "") if len(labelled) == 1 else None
    months = [{m.group(0) for ln in (text or "").splitlines() if (m := re.fullmatch(r"(?:0[1-9]|1[0-2])/(?:19|20)\d\d", ln.strip()))}
              for _n, text in pages[:3]]
    if len(months) > 1 and all(len(m) == 1 for m in months) and len(set.union(*months)) == 1:
        month, year = months[0].pop().split("/")
        return f"{year}-{month}", 1, ""
    return None


#: What a FEED paper IS, by the words of its own title, the surest first.
_TITLE_KIND = tuple((kind, re.compile(words, re.I)) for kind, words in (
    ("datasheet", r"\bdata ?-?sheets?\b"),
    ("pid", R._PID.pattern),
    ("calculation", r"\bcalculations?\b|\bsizing\b"),
    ("specification", r"\bspecifications?\b|\bphilosophy\b|\bbasis\b|\bcriteria\b|\bdesign data\b|\brequirements?\b"),
    ("procedure", r"\bprocedures?\b"),  # "Procedure for the study" is the procedure, not the study
    ("study", r"\breports?\b|\bstudy\b|\bassessment\b|\banalysis\b|\bhazop\b|\bhazid\b"),
    ("specification", r"\bprocess description\b"),
    ("study", r"\btechnical note\b"),
    ("list", r"\bdesignation table\b|\blist(?:ing)?\b|\bregister\b|\bindex\b(?! \()|\bschedule\b|\bsummary\b|\bbalances?\b"),
    ("drawing", r"\bdiagrams?\b|\blayouts?\b|\bplot plan\b|\bdrawings?\b|\bcauses? (?:&|and) effects?\b"),
    ("requisition", r"\brequisitions?\b|\bpurchase orders?\b"),
    ("procedure", r"\bprocedures?\b|\bplan\b|\bstrategy\b|\bmanual\b|\binstructions?\b|\bguidelines?\b"),
    ("study", r"\btopographic\b|\bgeophysical\b|\bgeotechnical\b|\bsurvey\b"),
))
#: Asked last, and only of a paper that carries a project number: a whole phrase of its title that no word above decides (25 Dec 2026).
_NUMBERED_TITLE_KIND = tuple((kind, re.compile(words, re.I)) for kind, words in (
    ("procedure", r"\bmanagement program(?:me)?\b"),
    ("calculation", r"\bpower consumption\b"),
    ("study", r"\bdensity index\b|\bprocess hazards\b"),
    ("specification", r"\bguarantee data\b|\bbooklet\b"),
))
#: The type code in a FEED number, used only when no title could be read (a drawing often has none), and only a code whose papers are
#: all of one kind. The codes used for several kinds (SP, CN, JSS, JSD, NM, RT, PP) are left out: their papers wait for a title.
_CODE_KIND = {"PDS": "datasheet", "PID": "pid", "PFD": "drawing", "MSD": "drawing", "EL": "list"}
#: The codes of the contract's drawings (its own index calls every paper with one a drawing). The number decides: "FLOOR PLAN" is no
#: procedure and "FOUNDATION SCHEDULE" no list when the paper is a drawing.
_DRAWING_CODES = frozenset({"DW", "PFD", "MSD", "STD"})
_COVER_LINE = 70
_NOT_A_TITLE = re.compile(r"schedule$|revision", re.I)
_FEED_CODE = re.compile(rf"(?=(?:{_FEED_SHAPE}){_END})\d{{6}}[A-Z]-\d{{4}}-(?P<code>[A-Z]{{2,4}})-", re.I)
_CONTRACT_WORDS = re.compile(
    r"\bschedule [A-Z]\b|\bagreement\b|\bannexure\b|\bcontract\b|\bterms (?:and|&) conditions\b|\bcompensation for changes\b", re.I)
_CONTRACT_PAGE = re.compile(r"(?i:\b(?:contract|tender) no\b)|\bSCHEDULE\s*[\"“”']?[A-Z][\"“”']?(?![A-Za-z'])")
_STANDARD_NAME = re.compile(
    r"^\W*(?:(?:SAES|SAEP|SAER|SAIR|SABP|SATIP|SAIP|SAIC|SATR|HCIS|API|ASME|ASTM|ISO|IEC|IEEE|NACE|NFPA|AWS|EN|BS|SSPC|MSS|PIP)(?![A-Za-z])"
    r"|(?:SAF|SEC)-\d|\d{2}[- ]?(?:SAMSS|SAIP|SATIP)(?![A-Za-z]))", re.I)
#: A name that is only a drawing or form number ("ZA-999999-001"), as the standard drawings and forms are named.
_ONLY_A_CODE = re.compile(
    r"(?!IMG|SCAN|LETTER|MINUTES|DOC|FILE|REPORT|COPY)(?:(?=.*[A-Z])(?=.*\d\d)[A-Z0-9]+(?:-[A-Z0-9]+)*(?: ?_\d_)?|\d{6}(?: ?_\d_)?"
    r"|(?:[A-Z]{2}|\d{3,6})-[ ]?\d{4,6}(?![0-9]).*)", re.I)  # ... and a drawing or form number with a note on the copy after it
_COMPANY_WORDS = re.compile(
    r"\bprocedures?\b|\binstructions?\b|\bcirculars?\b|\bregulations?\b|\bpolicy\b|\bmanual\b|\bguidelines?\b|\bwaste management\b", re.I)
#: The company's own procedure series ({"company": ["ABC"]}), in the data folder and never in the public repository. No file: words only.
LOCAL_SERIES = "register_series.local.json"


def _company_series() -> tuple[str, ...]:
    return tuple(s.upper() for s in _local("company"))


def company_mail_domains() -> tuple[str, ...]:
    """COMPANY's own mail domains ("mail_domains" of the same file), in small letters; none without the file."""
    return tuple(s.lower().lstrip("@") for s in _local("mail_domains"))


def _local(key: str) -> tuple[str, ...]:
    from .config import settings

    path = Path(settings.data_dir) / LOCAL_SERIES
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return ()
    return _series(str(path), stamp, key)


@lru_cache(maxsize=4)
def _series(path: str, _stamp: int, key: str) -> tuple[str, ...]:
    try:
        got = json.loads(Path(path).read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError, AttributeError):
        return ()
    return tuple(s.strip() for s in got if isinstance(s, str) and s.strip()) if isinstance(got, list) else ()


def _block_words(pages: list[tuple[int, str]]) -> str | None:
    """The words in the title block of the first page, for the KIND only: here the number beside them may be written differently from
    the file name's (that is why they are not shown as the title), but the first page's block is still about this paper."""
    lines = [" ".join(ln.split()) for n, text in pages if n == 1 for ln in text.splitlines() if ln.strip()]
    for end, line in enumerate(lines):
        if _FEED_END.match(line):
            for top in range(end - 1, max(-1, end - _MAX_LINES - 4), -1):
                if _FEED_TOP.match(lines[top]):
                    return _join([ln for ln in lines[top + 1 : end] if not _DATE.match(ln)])
            return None
    return None


def _title_kind(words: str, numbered: bool = False) -> str | None:
    """`numbered`: the paper carries a project number, so the last words may be asked too."""
    return next((kind for kind, pattern in _TITLE_KIND + (_NUMBERED_TITLE_KIND if numbered else ()) if pattern.search(words)), None)


#: A paper ABOUT another paper: "Comments on the pump datasheet" is no datasheet.
_ABOUT_ANOTHER = re.compile(r"\b(?:letters?|e-?mails?|transmittals?|minutes|comments?|repl(?:y|ies)|response|quer(?:y|ies)|tq|cfc|crs|re|fw|fwd)\b", re.I)


def named_kind(filename: str, title: str | None) -> str | None:
    """What a paper is by the plain words of its title ("Welding procedure"), or of its file name when it has none; None when they do not
    say, or when the paper is about another one. Asked only when nothing else decided the type (owner, 24 Dec 2026: a title that says
    "procedure" stood beside "Type unclear")."""
    words = (title or R._stem(filename)).replace("_", " ")
    return None if _ABOUT_ANOTHER.search(words) else _title_kind(words)


def _cover_kind(number: str, pages: list[tuple[int, str]]) -> str | None:
    """The kind when no title could be cut out (the page's text comes in table order): on the first page that carries the paper's OWN
    number, the short lines that name a kind must all name the same one; else None. Checked on the live library, 24 Dec 2026: on
    every one of the 253 papers whose title is also readable, it gives the title's kind."""
    for _n, text in pages:
        lines = [" ".join(ln.split()) for ln in text.splitlines() if ln.strip()]
        if any(m and _is(number, m["v"]) for m in map(_FEED_END.match, lines)):
            found = {_title_kind(ln, True) for ln in lines if len(ln) <= _COVER_LINE and not _NOT_A_TITLE.search(ln)} - {None}
            return found.pop() if len(found) == 1 else None
    return None


def is_schedule(filename: str) -> bool:
    """A paper with no role whose name says it is a contract schedule ("SCHEDULE Z - Att II")."""
    return bool(re.search(r"\bschedule [A-Z]\b(?![-'\u2019])", R._stem(filename).replace("_", " "), re.I))


ROLE_WORDS = {"CONTRACT_DOCUMENT": "Contract document", "SUPPORTING_DOCUMENT": "Supporting document"}


def role_suggestion(filename: str, kind: str | None) -> dict | None:
    """A role for a paper that has none, for a person to confirm; never stored here. None when nothing on the paper says it."""
    if is_schedule(filename):
        role, reason = "CONTRACT_DOCUMENT", "its name says it is a schedule of the contract"
    elif kind == "correspondence":
        role, reason = "SUPPORTING_DOCUMENT", "it is a letter, a technical query or a CFC, kept as a supporting paper"
    else:
        return None
    return {"role": role, "label": ROLE_WORDS[role], "reason": reason}


def contract_kind(filename: str, title: str | None, pages: list[tuple[int, str]]) -> str | None:
    """What a paper of the contract package is. A FEED paper: a drawing when its number says so, else its title's words, else its
    cover page, else its number's type code, else "design" (nothing decided it: never a guess). Any other: the contract itself when its name, title or the
    first line of its first pages says so; "design" when they were read and do not; None when not read yet."""
    own = _FEED_CODE.match(R._stem(filename).strip())
    code = own["code"].upper() if own else None
    if code == "SOW":
        return "contract"  # the scope of work is an attachment of the contract
    if code:
        title = title or _block_words(pages)
        own_number = R._stem(filename).strip().split("_")[0].split(" ")[0]
        kind = _title_kind(title, True) if title else _cover_kind(own_number, pages)
        if code in _DRAWING_CODES:
            return kind if kind == "pid" else "drawing"
        if kind:
            return kind
        if not title:
            return _CODE_KIND.get(code, "design")
        return "design"
    if _CONTRACT_WORDS.search(filename.replace("_", " ")):
        return "contract"  # named as a schedule or an agreement, even when its first page is a design paper's title page
    if any(_FEED_END.match(" ".join(ln.split())) for n, t in pages if n <= 2 for ln in t.splitlines()):
        # a design paper's own title page, under a file name with no number: that page prints the contract's number too
        return _title_kind(_block_words(pages) or "") or "design"
    if _CONTRACT_WORDS.search(title or "") or any(
            _CONTRACT_PAGE.search(" ".join(t.split())[:200]) for _n, t in pages[:2]):
        return "contract"
    return "design" if any(t.strip() for _n, t in pages) else None


_VENDOR_LIST = re.compile(r"\bapproved vendors\b|\bvendors?\b.*\blist\b|\blist\b.*\bvendors?\b", re.I)


def supporting_kind(filename: str) -> str | None:
    """What a supporting paper with no known kind is, only when its name says so."""
    name = R._stem(filename).replace("_", " ")
    return "list" if _VENDOR_LIST.search(name) else ("company" if _COMPANY_WORDS.search(name) else None)


def _company_name(name: str) -> bool:
    ours = _company_series()
    return bool(ours and re.match(rf"\W*(?:{'|'.join(map(re.escape, ours))})(?![A-Za-z])", name, re.I))


def standard_kind(filename: str, title: str | None) -> str | None:
    """What a paper kept with the standards is: None (a standard) when its name is of a known standard series, says "standard", or is only
    a drawing or form number; "company" for the company's own procedure, an instruction or a regulation; "other" when its name does not say."""
    name = R._stem(filename).strip()
    if _STANDARD_NAME.match(name):
        return None
    if _company_name(name) or _COMPANY_WORDS.search(f"{name} {title or ''}".replace("_", " ")):
        return "company"
    return None if _ONLY_A_CODE.fullmatch(name) or re.search(r"\bstandards?\b", name.replace("_", " "), re.I) else "other"


#: The title block of a company standard or library drawing, as its fields stand in the text layer: number and sheet, index letter, STD or
#: LIB, revision, its date (month first), what the revision is, the title, the six or eight digits of the job order. 1,662 of 2,687 real
#: drawings have it, and none said another number than its file name (25 Dec 2026).
_DRAWING_BLOCK = re.compile(
    r"^(?P<n>[A-Z]{2}-\d{6})(?:[ -]|\s*\n)(?P<s>\d{3})\s*\n[A-Z]\s*\n(?:STD|LIB)\s*\n(?P<r>\d{2})\s*\n(?P<m>\d\d)/(?P<d>\d\d)/(?P<y>\d\d)\s*\n[^\n]+\n"
    r"(?P<t>(?:[^\n]+\n){1,4}?)(?:\d{6}|\d{8})\s*$", re.M)
#: The other order of the same block, in one row: "STD. DWG.", plant, index letter, then number, sheet and revision. No title or date.
_DRAWING_ROW = re.compile(r"^(?:LIB|STD)\. ?DWG\.\s*\n(?:M88|\d{3})\s*\n[A-Z]\s*\n(?P<n>[A-Z]{2}-\d{6})\s(?P<s>\d{3})\s(?P<r>\d{2})\s*$", re.M)


def drawing_block(pages: list[tuple[int, str]]) -> dict[str, str] | None:
    """{number, title, revision, date} of a standard drawing, from the one title block its first page prints; None for any other paper,
    and for a page with several."""
    found = list(_DRAWING_BLOCK.finditer(pages[0][1])) if pages else []
    if len(found) != 1:
        rows = list(_DRAWING_ROW.finditer(pages[0][1])) if pages and not found else []
        return {"number": f"{rows[0]['n']}-{rows[0]['s']}", "revision": rows[0]["r"]} if len(rows) == 1 else None
    m, now = found[0], datetime.now().year % 100
    out = {"number": f"{m['n']}-{m['s']}", "title": " ".join(m["t"].split()), "revision": m["r"]}
    if 1 <= int(m["m"]) <= 12 and 1 <= int(m["d"]) <= 31:
        out["date"] = f"{'20' if int(m['y']) <= now + 1 else '19'}{m['y']}-{m['m']}-{m['d']}"
    return out


#: An inspection requirement form: its code number, and what it is for between its own two headings.
_FORM_CODE = re.compile(r"^\s*CODE NUMBER:\s*(IR\d{6})\s*$", re.I | re.M)
_FORM_SCOPE = re.compile(r"^\s*SCOPE:\s*(.+?)^\s*TEST AND INSPECTION PER", re.I | re.M | re.S)
_FORM_TITLE = 160
#: The form's own edition is the date beside its first "REVISION:" (month first); "REPLACES:" below it is the edition before.
_FORM_DATE = re.compile(rf"^\s*REVISION:\s*(?:(\d{{1,2}})/(\d{{1,2}})/((?:19|20)\d\d)|({_MONTH}) ((?:19|20)\d\d))\s*$", re.I | re.M)
#: An industry practice prints the month of its edition alone on a line of its cover, under or over the words "Process Industry Practices".
_PRACTICE = re.compile(r"^\s*Process Industry Practices\s*$", re.M)
_PRACTICE_MONTH = re.compile(rf"^\s*({_MONTH}),? ((?:19|20)\d\d)\s*$", re.I | re.M)


def _month(word: str, year: str) -> str:
    return f"{datetime.strptime(word[:3], '%b'):{year}-%m}"


def practice_month(pages: list[tuple[int, str]]) -> str | None:
    """"2006-08" of an industry practice, when its first page prints one month and no other."""
    page, text = pages[0] if pages else (0, "")
    found = {_month(*m) for m in _PRACTICE_MONTH.findall(text)} if page == 1 and _PRACTICE.search(text) else set()
    return found.pop() if len(found) == 1 else None


def form_lines(pages: list[tuple[int, str]]) -> tuple[str, str | None, str | None, int] | None:
    """(code number, scope, date, page) of an inspection requirement form, from its first page; None for any other paper."""
    page, text = pages[0] if pages else (1, "")
    code, scope = _FORM_CODE.search(text), _FORM_SCOPE.search(text)
    if not code:
        return None
    said = " ".join(scope[1].split()) if scope else ""
    dated = _FORM_DATE.search(text)
    if dated and dated[4]:
        date = _month(dated[4], dated[5])
    else:
        fits = dated and 1 <= int(dated[1]) <= 12 and 1 <= int(dated[2]) <= 31
        date = f"{dated[3]}-{int(dated[1]):02}-{int(dated[2]):02}" if fits else None
    return code[1].upper(), said if 0 < len(said) <= _FORM_TITLE else None, date, page


def read(filename: str, pages: list[tuple[int, str]], listed: tuple | None = None) -> dict[str, tuple[str, str]]:
    """{field: (value, where)} for the number, revision and title that can be read, the paper's own pages first, then the contract's
    document list (`listed`: `document_index.Listed`), then the file name. Pure."""
    out: dict[str, tuple[str, str]] = {}
    number, revision = name_number(filename), name_revision(filename)
    if listed and (named := like_a_year(filename)):
        number, revision = named["n"].upper(), named["r"]
    if number:
        out["number"] = (number, WHERE_NAME)
        readers = [(page_title, WHERE_PAGE)] + ([(head_title, WHERE_HEAD)] if not _FEED.match(number) else [])
        for reader, where in readers:
            got = next(((t, n) for n, text in pages[:TITLE_PAGES] if (t := reader(number, text))), None)
            if got:
                out["title"] = (got[0], where.format(n=got[1]))
                break
    if "number" not in out and (form := form_lines(pages)):
        out |= {field: (value, WHERE_FORM.format(n=form[3])) for field, value in zip(("number", "title", "date"), form) if value}
    if "number" not in out and (block := drawing_block(pages)):
        out |= {field: (value, WHERE_PAGE.format(n=pages[0][0])) for field, value in block.items()}
    if listed:
        out.setdefault("title", (listed[0], WHERE_LIST.format(n=listed[2])))
        if listed[3]:
            out["discipline"] = (listed[3][0], WHERE_LIST.format(n=listed[3][1]))
    if "title" not in out and (title := _name_title(filename)):
        out["title"] = (title, WHERE_NAME)
    if revision:
        out["revision"] = (revision, WHERE_NAME)
    elif "revision" not in out and not _MERGED.search(filename) and (got := page_revision(pages)):
        out["revision"] = (got[0], WHERE_REVISION.format(n=got[1]))
    if listed and listed[4] and "revision" in out and out["revision"][0].isdigit() and int(listed[4][0]) > int(out["revision"][0]):
        out["revision"] = (out["revision"][0], out["revision"][1] + NEWER_LISTED.format(r=listed[4][0], n=listed[4][1]))
    if "date" not in out and (got := printed_issue(number, pages)):
        out["date"] = (got[0], WHERE_ISSUE.format(n=got[1]) + (f" ({got[2]})" if got[2] else ""))
    elif "date" not in out and (month := practice_month(pages)):
        out["date"] = (month, WHERE_ISSUE.format(n=1))
    if kind := contract_kind(filename, out.get("title", (None,))[0], pages):
        out["contract_kind"] = (kind, "")
    return out


#: {document id: (file name, when it was indexed, the listed title, what was read)}: the pages of an indexed paper do not change, so each is
#: read once.
_READ: dict[str, tuple] = {}


def for_documents(conn, wanted: dict[str, str], allowed=None, *, issuer: bool = True) -> dict[str, dict[str, tuple[str, str]]]:
    """`read` for {document id: file name}; only ids the caller may open are passed in. `allowed`: every id the person may open, whose
    contract lists may give a title (default: only these papers). `issuer=False`: without the publisher's list. Reads only."""
    from . import document_index, document_issuer_list, helper_process
    from .db import rows_at_once

    ids = list(wanted)
    if not ids:
        return {}
    index = document_index.titles(conn, set(allowed) if allowed is not None else set(ids))
    listed = {d: document_index.lookup(index, name_number(wanted[d]) or ((m := like_a_year(wanted[d])) and m["n"])) for d in ids}
    stamp: dict[str, str | None] = dict(rows_at_once(conn, "SELECT id, indexed_at FROM documents WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(ids),)))
    # the answer is built here and never read back from `_READ`: another person's request may write there meanwhile (rule 5)
    out: dict[str, dict[str, tuple[str, str]]] = {}
    for d in ids:
        held = _READ.get(d)
        if held is not None and held[:3] == (wanted[d], stamp.get(d), listed[d]):
            out[d] = held[3]
    todo = [d for d in ids if d not in out]
    for i in range(0, len(todo), AT_ONCE):
        part = {d: (wanted[d], listed[d]) for d in todo[i : i + AT_ONCE]}
        # the whole library after a start: seconds of plain reading, beside the pages, never in the server's own process
        got = read_papers(part) if len(todo) <= FEW else helper_process.LOOKUP.run(read_papers, part)
        for d in part:
            out[d] = got[d]
            _READ[d] = (wanted[d], stamp.get(d), listed[d], out[d])
    if not issuer:
        return out
    return {d: document_issuer_list.add(got, wanted[d]) for d, got in out.items()}  # its file may change while the pages do not


#: Papers read in one go, and how many are read right here.
AT_ONCE, FEW = 200, 20


def read_papers(papers: dict[str, tuple[str, tuple | None]]) -> dict[str, dict[str, tuple[str, str]]]:
    """`read` for {document id: (file name, what a contract's list says of it)}, from the stored pages (in the look-up process when the
    server asks for many)."""
    from .db import connect

    pages: dict[str, list[tuple[int, str]]] = {}
    for r in connect().execute(
        f"SELECT document_id, page_no, text FROM pages WHERE document_id IN ({','.join('?' * len(papers))}) AND page_no <= ?"
        " ORDER BY document_id, page_no", (*papers, TITLE_PAGES)):
        pages.setdefault(r[0], []).append((r[1], r[2] or ""))
    return {d: read(name, pages.get(d, []), listed) for d, (name, listed) in papers.items()}
