"""THE PROJECT'S OWN DOCUMENT LIST, READ LIKE A DOCUMENT CONTROLLER WOULD (owner, 24 Dec 2026: every paper says what it is).

Many drawings have their title drawn as lines, and a paper just loaded has no text yet: nothing on the sheet can be read. But the
contract lists its papers in a table: discipline, TITLE, document number. This module reads those tables from the stored text of the
pages and gives {number: title and discipline}, each with the list and the page it stands on. The discipline is taken
only from a list with a column of that name, printed on every row, as the contract prints it, less a firm's name in brackets.

A page is a list page only when at least MIN_ROWS lines are nothing but a paper's number. A row's title is what stands between the
number before it and its own number, less the group label its row starts with (a label is a line that starts at least MIN_LABEL rows).
Nothing is guessed: page furniture between two numbers, a title with no words, or two lists that give one number different titles
give no title. An index sheet of drawings is written the other way round (number, description, revision): `index_rows`.
Only lists the PERSON may open are read (rule 5). `titles` reads the database and writes nothing; the rest takes plain text.
"""

from __future__ import annotations

import re
from collections import Counter

from . import helper_process
from .db import rows_at_once

#: What a list says of a paper: title, the list's own document id, page, its discipline and the page that says so (None: no list does),
#: and the highest revision an index gives it with that index's page (None: no index does).
Listed = tuple[str, str, int, tuple[str, int] | None, tuple[str, int] | None]

MIN_ROWS = 5
MIN_LABEL = 3
MAX_LINES = 6
MAX_TITLE = 220

_PAPER_NUMBER = re.compile(r"^\d{6}[A-Z]-\d{4}-[A-Z]{2,4}-\d{4}(?:-\d{4})?(?:-\d{3,4})?$", re.I)
#: The table's own header words and the page's furniture: a row that crosses them starts after them.
_BREAK = re.compile(
    r"^(?:(?:package )?(?:discipline|(?:table )?title|(?:document|deliverable|drawing) (?:title|reference|no\.?|number)|doc\.? no\.?|rev\.?(?: ?\d{1,2})?|s\.? ?no\.?|item)"
    r"|page \d+ of \d+|\d{1,4})$|contract no\b|\bproject$", re.I)

#: The table's own heading: where it names the title and where the number.
_HEAD_TITLE = re.compile(r"\b(?:title|description)\b", re.I)
_TITLE_ALONE = re.compile(r"^(?:\w+ ){0,2}(?:title|description)$", re.I)
_HEAD_NUMBER = re.compile(r"\b(?:document|deliverable|drawing|dwg|doc)\.? ?(?:reference|ref\b|no\b|number)", re.I)
_HEAD_DISCIPLINE = re.compile(r"^(?:package |project )?discipline$", re.I)
#: A list has a discipline on every row, but for a row or two whose words were read out of order.
_ON_EVERY_ROW, _STRAY = 0.9, 0.005
#: A discipline in an index row, and the firm that did the work behind it ("Process (Example Firm)").
_INDEX_GROUP = re.compile(r"([A-Za-z][A-Za-z &/-]{2,40}?)(?: ?\([^()]{1,40}\))?")
_INDEX_HEAD = re.compile(r"^(?:drawing )?index(?: sheet)?$", re.I)
_INDEX_REVISION = re.compile(r"^(?:\d{2}|[A-Z]\d?)$")


def key(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(number or "").upper())


def title_first(text: str) -> bool | None:
    """What the heading above a page's first number says: True when the title's column comes before the number's and no title or description
    follows it, False when it does not, None when there is no clear heading."""
    lines = [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]
    first = next((i for i, ln in enumerate(lines) if _PAPER_NUMBER.match(ln)), 0)
    for at in range(first + 1, len(lines) - 1):  # a second table further down, its number first
        if _HEAD_NUMBER.search(lines[at]) and len(lines[at]) <= 40 and any(_TITLE_ALONE.match(ln) for ln in lines[at + 1 : at + 4]):
            return False
    order = []  # the heading's columns as they stand; a row's own title ("TITLE OF ...") is no heading
    for ln in lines[:first]:
        number, named = _HEAD_NUMBER.search(ln), _HEAD_TITLE.search(ln)
        if named and not number and not _TITLE_ALONE.match(ln):
            continue
        order += [w for _at, w in sorted([(m.start(), w) for m, w in ((number, "number"), (named, "title")) if m])]
    if "number" not in order or "title" not in order:
        return None
    return order[0] == "title" and order[-1] == "number"


def rows_of_page(text: str) -> list[tuple[str, list[str]]]:
    """[(number, the lines since the number before it)] of a list page, else []. The first row of a page keeps its lines too."""
    lines = [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]
    if sum(1 for ln in lines if _PAPER_NUMBER.match(ln)) < MIN_ROWS:
        return []
    out, held = [], []
    for ln in lines:
        if _PAPER_NUMBER.match(ln):
            out.append((ln.upper(), held))
            held = []
        elif _BREAK.search(ln):
            held = []
        else:
            held.append(ln)
    return out


def _numbered_titled_revised(lines: list[str], at: int) -> bool:
    """Do the headings number, title and revision stand here, one after the other?"""
    return (at + 2 < len(lines) and bool(_HEAD_NUMBER.search(lines[at]) and _TITLE_ALONE.match(lines[at + 1]))
            and lines[at + 2].casefold() in ("rev", "rev.", "revision"))  # fmt: skip


def index_rows(text: str) -> list[tuple[str, str, str | None, str | None]]:
    """[(number, title, discipline, revision)] of an INDEX sheet: each number followed by its description and then its revision, and led by
    its discipline when the sheet's columns are exactly discipline, number, title, revision. Revision None: the sheet has no such column, or
    its last column only counts the rows. Else []."""
    lines = [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]
    if not any(_INDEX_HEAD.match(ln) for ln in lines):
        return []
    # any other order would give a paper the discipline, or the remark, of the row above it
    at = next((i for i, ln in enumerate(lines) if _HEAD_DISCIPLINE.match(ln)), len(lines))
    grouped = _numbered_titled_revised(lines, at + 1) and at + 5 < len(lines) and bool(_PAPER_NUMBER.match(lines[at + 5]))
    revised = any(_numbered_titled_revised(lines, i) for i in range(len(lines)))
    out: list[tuple[str, str, str | None, str | None]] = []
    for i, ln in enumerate(lines):
        if not _PAPER_NUMBER.match(ln):
            continue
        led = _INDEX_GROUP.fullmatch(lines[i - 1]) if grouped and (i == at + 5 or _INDEX_REVISION.match(lines[i - 2])) else None
        for n in range(1, 4):
            if i + n + 1 < len(lines) and _INDEX_REVISION.match(lines[i + n + 1]):
                words = lines[i + 1 : i + n + 1]
                if not any(_PAPER_NUMBER.match(w) or _INDEX_REVISION.match(w) for w in words) and re.search(r"[A-Za-z]{3}", " ".join(words)):
                    out.append((ln.upper(), " ".join(words), led and led[1], lines[i + n + 1].upper()))
                break
    last = [int(r[3]) for r in out if r[3] and r[3].isdigit()]
    # 10, 11, 12: the number of the row. The revisions of a sheet's papers are a few values, most of them the same
    if not revised or sum(b == a + 1 for a, b in zip(last, last[1:])) * 2 > len(last) or len(set(last)) > max(4, len(last) // 2):
        out = [(*r[:3], None) for r in out]
    return out if len(out) >= MIN_ROWS else []


def _labels(rows: list[tuple[str, list[str]]]) -> set[str]:
    """The group labels: lines that start several rows and never stand alone as a whole title."""
    first = Counter(held[0].casefold() for _n, held in rows if len(held) > 1)
    return {w for w, n in first.items() if n >= MIN_LABEL}


def _title_of(held: list[str], labels: set[str]) -> str | None:
    """The title among the lines before a number: less a known group label, or a first line written in another style than the rest
    ("Electrical" before capitals), or the tail of a wrapped label ("Solutions)"). Too many lines, or no word: None."""
    words = list(held)
    if len(words) > 1 and (words[0].casefold() in labels
                           or (re.search(r"[a-z]{2}", words[0]) and not any(re.search(r"[a-z]{2}", w) for w in words[1:]))):
        words = words[1:]
    if len(words) > 1 and words[0].count(")") > words[0].count("("):
        words = words[1:]
    title = " ".join(words).strip(" .;:-")
    if not words or len(words) > MAX_LINES or len(title) > MAX_TITLE or not re.search(r"[A-Za-z]{3}", title):
        return None
    return title


def _has_disciplines(text: str) -> bool:
    """Does the heading above a page's first number have a column "Discipline", the first one, before the title's? Before it stands the end of
    the page's head or a number column only: another word there would be a column whose values lead the rows."""
    lines = [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]
    first = next((i for i, ln in enumerate(lines) if _PAPER_NUMBER.match(ln)), 0)
    at = next((i for i, ln in enumerate(lines[:first]) if _HEAD_DISCIPLINE.match(ln)), None)
    if at is None or (at and not re.search(r"\d|^(?:s\.? ?no\.?|no\.?|item|#)$", lines[at - 1], re.I)):
        return False
    return any(_HEAD_TITLE.search(ln) for ln in lines[at + 1 : at + 3])


def _disciplines(rows: list[tuple[str, int, str, list[str]]]) -> list[tuple[str, int, str]]:
    """[(number key, page, discipline)] of ONE list whose heading has that column: the label each row starts with, "Process (Example Firm)"
    as "Process". A list whose rows do not all start with a label of its own gives none: its first lines may be words of titles. So does a list where
    more than a stray row starts with two of them ("HVAC", then "HVAC PLANT ROOM"): it prints the discipline once for a group, and the
    common first line of its titles is no discipline."""
    def first(held: list[str]) -> str:
        return held[0].split("(")[0].strip(" -") if len(held) > 1 else ""

    known = {w.split("(")[0].strip(" -") for w in _labels([(n, held) for _d, _p, n, held in rows])}
    out = [(key(n), page, first(held)) for _d, page, n, held in rows if first(held).casefold() in known]
    if not rows or first(rows[0][3]).casefold() not in known:  # its first row's word starts no other: printed once for a group
        return []
    twice = sum(len(held) > 2 and held[1].split("(")[0].strip(" -").casefold() in known for _d, _p, _n, held in rows)
    return out if twice <= _STRAY * len(rows) and len(out) >= _ON_EVERY_ROW * len(rows) else []


def _alike(a: str, b: str) -> bool:
    """Do two titles share at least half of the shorter one's words?"""
    x, y = (set(re.findall(r"[a-z0-9]{3,}", t.casefold())) for t in (a, b))
    return bool(x and y) and 2 * len(x & y) >= min(len(x), len(y))


def merge(pages: list[tuple[str, int, str]]) -> dict[str, Listed]:
    """{number key: `Listed` (title, list, page, discipline, highest revision)} from [(document id, page number, text)]. Lists that disagree on a number give none."""
    # a list written number first would give every paper its neighbour's title: only a list whose heading puts the title first is read, and
    # the pages that follow straight after it when they print no heading of their own
    says: dict[tuple[str, int], bool | None] = {}
    grouped: dict[tuple[str, int], bool] = {}
    rows = []
    for doc, page, text in pages:
        here = title_first(text)
        says[doc, page] = says.get((doc, page - 1)) if here is None else here
        grouped[doc, page] = grouped.get((doc, page - 1), False) if here is None else _has_disciplines(text)
        if says[doc, page]:
            rows += [(doc, page, n, held) for n, held in rows_of_page(text)]
    labels = _labels([(n, held) for _d, _p, n, held in rows])
    found: dict[str, dict[str, tuple[str, str, int]]] = {}
    for doc, page, n, held in rows:
        title = _title_of(held, labels)
        if title is not None:
            found.setdefault(key(n), {}).setdefault(re.sub(r"\W", "", title).casefold(), (title, doc, page))
    named: list[tuple[str, int, str]] = []
    for one in dict.fromkeys(r[0] for r in rows):
        named += _disciplines([r for r in rows if r[0] == one and grouped[r[0], r[1]]])
    revised: dict[str, tuple[str, int]] = {}
    for doc, page, text in pages:
        for n, title, discipline, revision in index_rows(text):
            held_titles = found.setdefault(key(n), {title.casefold(): (title, doc, page)})
            if discipline:
                named.append((key(n), page, discipline))
            # an index row that names the paper by another title may be about another paper
            if (revision and revision.isdigit() and int(revision) > int(revised.get(key(n), ("-1", 0))[0])
                    and any(_alike(title, t[0]) for t in held_titles.values())):  # fmt: skip
                revised[key(n)] = (revision, page)
    group: dict[str, dict[str, tuple[str, int]]] = {}
    spelled: dict[str, str] = {}  # one spelling for "Process" and "PROCESS": the first the lists print
    for n, page, discipline in named:
        word = spelled.setdefault(discipline.casefold(), discipline)
        group.setdefault(n, {}).setdefault(word, (word, page))
    out: dict[str, Listed] = {}
    for n, got in found.items():
        if len(got) == 1:
            said = list(group.get(n, {}).values())  # two disciplines: neither is taken
            out[n] = (*next(iter(got.values())), said[0] if len(said) == 1 else None, revised.get(n))
    return out


def lookup(found: dict[str, Listed], number: str | None) -> Listed | None:
    """The listed title of a number; a drawing's sheet ("...-0001-001") is found under the drawing's own number too, and a drawing under its
    sheet 001 when the lists name no second one."""
    n = str(number or "")
    if got := found.get(key(n)):
        return got
    if re.search(r"-\d{4}-\d{3}$", n):
        whole = found.get(key(n[:-4]))
    else:
        whole = found.get(key(n) + "001") if re.search(r"-\d{4}-\d{4}$", n) and key(n) + "002" not in found else None
    return (*whole[:4], None) if whole else None  # the revision of the drawing is not the revision of its sheet


def _trusted(conn, allowed, found: dict[str, Listed]) -> dict[str, Listed]:
    """`found` less every list page whose titles are not the ones its papers print themselves: of the papers named on the page whose own title
    block can be read, at least half must agree (from three such papers on). A page read one row out of step would agree on none."""
    from . import document_register_shown as S

    votes: dict[tuple[str, int], list[bool]] = {}
    for d, name in conn.execute("SELECT id, filename FROM documents").fetchall():
        number = S.name_number(name)
        if d not in allowed or not number or (got := lookup(found, number)) is None:
            continue
        texts = conn.execute("SELECT text FROM pages WHERE document_id = ? AND page_no <= ? ORDER BY page_no", (d, S.TITLE_PAGES))
        own = next((t for (text,) in texts if (t := S.page_title(number, text or ""))), None)
        if own:
            votes.setdefault(got[1:3], []).append(_alike(own, got[0]))
    wrong = {at for at, v in votes.items() if len(v) >= 3 and 2 * sum(v) < len(v)}
    return {n: got for n, got in found.items() if got[1:3] not in wrong}


_CACHE: dict[frozenset, dict[str, Listed]] = {}


def titles(conn, allowed) -> dict[str, Listed]:
    """`merge` over the contract package's papers among `allowed` that no later paper replaces, less the design papers that quote lists of
    other papers' numbers with their own words (only an index sheet of those is read)."""
    rows = [r for r in rows_at_once(conn,
        "SELECT d.id, d.filename, d.indexed_at FROM documents d JOIN document_classification c ON c.document_id = d.id"
        " WHERE c.document_role = 'CONTRACT_DOCUMENT' AND c.superseded_by IS NULL AND d.indexed_at IS NOT NULL") if r[0] in allowed]
    stamp = frozenset((r[0], r[1], r[2]) for r in rows)
    held = _CACHE.get(stamp)
    if held is None:
        papers = [(r[0], r[1]) for r in rows]
        found = helper_process.LOOKUP.run(read_lists, papers) if len(papers) > 20 else read_lists(papers)
        if len(_CACHE) >= 8:
            _CACHE.clear()
        held = _CACHE[stamp] = found  # only papers in the key: an answer never rests on others (rule 5)
    return held


def read_lists(papers: list[tuple[str, str]]) -> dict[str, Listed]:
    """`titles` read from the stored pages of these (id, file name) alone (beside the pages, in the look-up process, for a library)."""
    from .db import connect

    conn = connect()
    pages: list[tuple[str, int, str]] = []
    for doc, name in papers:
        design = bool(re.match(r"\d{6}[A-Z]-\d{4}-", name or ""))
        for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? AND text LIKE '%-____-%'"
                              + (" AND page_no <= 2 AND text LIKE '%INDEX%'" if design else "") + " ORDER BY page_no", (doc,)):
            if not design or index_rows(r[1]):
                pages.append((doc, r[0], r[1] or ""))
    return _trusted(conn, {doc for doc, _name in papers}, merge(pages))
