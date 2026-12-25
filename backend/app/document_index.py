"""THE PROJECT'S OWN DOCUMENT LIST, READ LIKE A DOCUMENT CONTROLLER WOULD (owner, 24 Dec 2026: every paper says what it is).

Many drawings have their title drawn as lines, and a paper just loaded has no text yet: nothing on the sheet can be read. But the
contract lists its papers in a table: discipline, TITLE, document number. This module reads those tables from the stored text of the
pages and gives {number: title and discipline}, each with the list and the page it stands on. The discipline is the group label of the
row, as the contract prints it, less a firm's name in brackets.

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

#: What a list says of a paper: title, the list's own document id, page, discipline (None: the list names none), and the highest revision an
#: index gives it with that index's page (None: no index does).
Listed = tuple[str, str, int, str | None, tuple[str, int] | None]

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


def index_rows(text: str) -> list[tuple[str, str, str | None, str]]:
    """[(number, title, discipline, revision)] of an INDEX sheet: each number followed by its description and then its revision, and led by
    its discipline when the sheet has a column of that name. Else []."""
    lines = [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]
    if not any(_INDEX_HEAD.match(ln) for ln in lines):
        return []
    out, grouped = [], any(ln.casefold() == "discipline" for ln in lines)
    for i, ln in enumerate(lines):
        if not _PAPER_NUMBER.match(ln):
            continue
        led = lines[i - 1] if grouped and i and re.fullmatch(r"[A-Za-z][A-Za-z &/-]{2,40}", lines[i - 1]) and lines[i - 1].casefold() != "discipline" else None
        for n in range(1, 4):
            if i + n + 1 < len(lines) and _INDEX_REVISION.match(lines[i + n + 1]):
                words = lines[i + 1 : i + n + 1]
                if not any(_PAPER_NUMBER.match(w) or _INDEX_REVISION.match(w) for w in words) and re.search(r"[A-Za-z]{3}", " ".join(words)):
                    out.append((ln.upper(), " ".join(words), led, lines[i + n + 1].upper()))
                break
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


def _discipline_of(held: list[str], labels: set[str]) -> str | None:
    """The discipline a row starts with: a group label of this list, "Process (Example Firm)" as "Process"."""
    first = held[0].split("(")[0].strip(" -") if len(held) > 1 else ""
    return first if first and first.casefold() in {w.split("(")[0].strip(" -") for w in labels} else None


def merge(pages: list[tuple[str, int, str]]) -> dict[str, Listed]:
    """{number key: (title, document id, page, discipline or None)} from [(document id, page number, text)]. Lists that disagree on a number give none."""
    # a list written number first would give every paper its neighbour's title: only a list whose heading puts the title first is read, and
    # the pages that follow straight after it when they print no heading of their own
    says: dict[tuple[str, int], bool | None] = {}
    rows = []
    for doc, page, text in pages:
        here = title_first(text)
        says[doc, page] = says.get((doc, page - 1)) if here is None else here
        if says[doc, page]:
            rows += [(doc, page, n, held) for n, held in rows_of_page(text)]
    labels = _labels([(n, held) for _d, _p, n, held in rows])
    found: dict[str, dict[str, tuple[str, str, int]]] = {}
    group: dict[str, set[str]] = {}
    spelled: dict[str, str] = {}  # one spelling for "Process" and "PROCESS": the first the lists print
    for doc, page, n, held in rows:
        title = _title_of(held, labels)
        if title is None:
            continue
        discipline = _discipline_of(held, labels)
        if discipline:
            group.setdefault(key(n), set()).add(discipline.casefold())
            spelled.setdefault(discipline.casefold(), discipline)
        found.setdefault(key(n), {}).setdefault(re.sub(r"\W", "", title).casefold(), (title, doc, page))
    revised: dict[str, tuple[str, int]] = {}
    for doc, page, text in pages:
        for n, title, discipline, revision in index_rows(text):
            if discipline:
                group.setdefault(key(n), set()).add(discipline.casefold())
                spelled.setdefault(discipline.casefold(), discipline)
            if revision.isdigit() and int(revision) > int(revised.get(key(n), ("-1", 0))[0]):
                revised[key(n)] = (revision, page)
            if key(n) not in found:
                found[key(n)] = {title.casefold(): (title, doc, page)}
    out = {}
    for n, got in found.items():
        if len(got) == 1:
            named = group.get(n, set())  # two disciplines: neither is taken
            out[n] = (*next(iter(got.values())), spelled[min(named)] if len(named) == 1 else None, revised.get(n))
    return out


def lookup(found: dict[str, Listed], number: str | None) -> Listed | None:
    """The listed title of a number; a drawing's sheet ("...-0001-001") is found under the drawing's own number too."""
    n = str(number or "")
    if got := found.get(key(n)):
        return got
    whole = found.get(key(n[:-4])) if re.search(r"-\d{4}-\d{3}$", n) else None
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
            a, b = (set(re.findall(r"[a-z0-9]{3,}", t.casefold())) for t in (own, got[0]))
            votes.setdefault(got[1:3], []).append(bool(a and b) and 2 * len(a & b) >= min(len(a), len(b)))
    wrong = {at for at, v in votes.items() if len(v) >= 3 and 2 * sum(v) < len(v)}
    return {n: got for n, got in found.items() if got[1:3] not in wrong}


_CACHE: dict[frozenset, dict[str, Listed]] = {}


def titles(conn, allowed) -> dict[str, Listed]:
    """`merge` over the contract package's papers among `allowed` that no later paper replaces, less the design papers that quote lists of
    other papers' numbers with their own words (only an index sheet of those is read)."""
    rows = [r for r in conn.execute(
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
