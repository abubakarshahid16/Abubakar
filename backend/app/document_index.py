"""THE PROJECT'S OWN DOCUMENT LIST, READ LIKE A DOCUMENT CONTROLLER WOULD (owner, 24 Dec 2026: every paper says what it is).

Many drawings have their title drawn as lines, and a paper just loaded has no text yet: nothing on the sheet can be read. But the
contract lists its papers in a table: discipline, TITLE, document number. This module reads those tables from the stored text of the
pages and gives {number: title}, each with the list and the page it stands on.

A page is a list page only when at least MIN_ROWS lines are nothing but a paper's number. A row's title is what stands between the
number before it and its own number, less the group label its row starts with (a label is a line that starts at least MIN_LABEL rows).
Nothing is guessed: page furniture between two numbers, a title with no words, or two lists that give one number different titles
give no title. An index sheet of drawings is written the other way round (number, description, revision): `index_rows`.
Only lists the PERSON may open are read (rule 5). `titles` reads the database and writes nothing; the rest takes plain text.
"""

from __future__ import annotations

import re
from collections import Counter

MIN_ROWS = 5
MIN_LABEL = 3
MAX_LINES = 6
MAX_TITLE = 220

_PAPER_NUMBER = re.compile(r"^\d{6}[A-Z]-\d{4}-[A-Z]{2,4}-\d{4}(?:-\d{4})?(?:-\d{3,4})?$", re.I)
#: The table's own header words and the page's furniture: a row that crosses them starts after them.
_BREAK = re.compile(
    r"^(?:(?:package )?(?:discipline|(?:table )?title|(?:document|deliverable|drawing) (?:title|reference|no\.?|number)|doc\.? no\.?|rev\.?(?: ?\d{1,2})?|s\.? ?no\.?|item)"
    r"|page \d+ of \d+|\d{1,4})$|contract no\b|\bproject$", re.I)

#: The table's own heading says the number stands before the title.
_NUMBER_FIRST = re.compile(
    r"\b(?:document|doc\.?|drawing|dwg\.?) ?(?:no\.?|number)\s+(?:rev(?:ision)?\.?\s+)?(?:(?:document|drawing) )?(?:title|description)\b", re.I)
_INDEX_HEAD = re.compile(r"^(?:drawing )?index(?: sheet)?$", re.I)
_INDEX_REVISION = re.compile(r"^(?:\d{2}|[A-Z]\d?)$")


def key(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(number or "").upper())


def _title_after(lines: list[str]) -> bool:
    """Every number is followed by words, the last one too, and nothing but one heading stands before the first: a list written number
    first, whose titles would all be given to the next paper."""
    at = [i for i, ln in enumerate(lines) if _PAPER_NUMBER.match(ln)]
    before = [ln for ln in lines[: at[0]] if not _BREAK.search(ln)]
    ends = [*at[1:], len(lines)]
    followed = [any(re.search(r"[A-Za-z]{3}", ln) and not _BREAK.search(ln) for ln in lines[i + 1 : j]) for i, j in zip(at, ends, strict=True)]
    return all(followed) and len(before) <= 1


def rows_of_page(text: str) -> list[tuple[str, list[str]]]:
    """[(number, the lines since the number before it)] of a list page, else []. The first row of a page keeps its lines too."""
    lines = [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]
    if sum(1 for ln in lines if _PAPER_NUMBER.match(ln)) < MIN_ROWS:
        return []
    if _NUMBER_FIRST.search(" ".join(lines[: next(i for i, ln in enumerate(lines) if _PAPER_NUMBER.match(ln))])) or _title_after(lines):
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


def index_rows(text: str) -> list[tuple[str, str]]:
    """[(number, title)] of an INDEX sheet: each number followed by its description and then its revision. Else []."""
    lines = [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]
    if not any(_INDEX_HEAD.match(ln) for ln in lines):
        return []
    out = []
    for i, ln in enumerate(lines):
        if not _PAPER_NUMBER.match(ln):
            continue
        for n in range(1, 4):
            if i + n + 1 < len(lines) and _INDEX_REVISION.match(lines[i + n + 1]):
                words = lines[i + 1 : i + n + 1]
                if not any(_PAPER_NUMBER.match(w) or _INDEX_REVISION.match(w) for w in words) and re.search(r"[A-Za-z]{3}", " ".join(words)):
                    out.append((ln.upper(), " ".join(words)))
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


def merge(pages: list[tuple[str, int, str]]) -> dict[str, tuple[str, str, int]]:
    """{number key: (title, document id, page)} from [(document id, page number, text)]. Lists that disagree on a number give none."""
    rows = [(doc, page, n, held) for doc, page, text in pages for n, held in rows_of_page(text)]
    labels = _labels([(n, held) for _d, _p, n, held in rows])
    found: dict[str, dict[str, tuple[str, str, int]]] = {}
    for doc, page, n, held in rows:
        title = _title_of(held, labels)
        if title is None:
            continue
        found.setdefault(key(n), {}).setdefault(re.sub(r"\W", "", title).casefold(), (title, doc, page))
    for doc, page, text in pages:
        for n, title in index_rows(text):
            if key(n) not in found:
                found[key(n)] = {title.casefold(): (title, doc, page)}
    return {n: next(iter(got.values())) for n, got in found.items() if len(got) == 1}


def lookup(found: dict[str, tuple[str, str, int]], number: str | None) -> tuple[str, str, int] | None:
    """The listed title of a number; a drawing's sheet ("...-0001-001") is found under the drawing's own number too."""
    n = str(number or "")
    return found.get(key(n)) or (found.get(key(n[:-4])) if re.search(r"-\d{4}-\d{3}$", n) else None)


_CACHE: dict[frozenset, dict[str, tuple[str, str, int]]] = {}


def titles(conn, allowed) -> dict[str, tuple[str, str, int]]:
    """`merge` over the contract package's papers among `allowed` that no later paper replaces, less the design papers that quote lists of
    other papers' numbers with their own words (only an index sheet of those is read)."""
    rows = [r for r in conn.execute(
        "SELECT d.id, d.filename, d.indexed_at FROM documents d JOIN document_classification c ON c.document_id = d.id"
        " WHERE c.document_role = 'CONTRACT_DOCUMENT' AND c.superseded_by IS NULL AND d.indexed_at IS NOT NULL") if r[0] in allowed]
    stamp = frozenset((r[0], r[1], r[2]) for r in rows)
    held = _CACHE.get(stamp)
    if held is None:
        pages: list[tuple[str, int, str]] = []
        for doc, name, _at in rows:
            design = bool(re.match(r"\d{6}[A-Z]-\d{4}-", name or ""))
            for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? AND text LIKE '%-____-%'"
                                  + (" AND page_no <= 2 AND text LIKE '%INDEX%'" if design else "") + " ORDER BY page_no", (doc,)):
                if not design or index_rows(r[1]):
                    pages.append((doc, r[0], r[1] or ""))
        if len(_CACHE) >= 8:
            _CACHE.clear()
        held = _CACHE[stamp] = merge(pages)
    return held
