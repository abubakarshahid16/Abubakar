"""THE OTHER EDITION OF A STANDARD, SAID BESIDE WHAT WAS QUOTED (owner's order for two editions, 24 Dec 2026).

Some standards are in the library in two editions. Which one governs is written in the contract and, where the contract leaves it open,
is an engineer's decision; code never makes it. What code can say, and says here, is whether that matters for the words in hand: a
quoted passage stands in the other edition word for word, or it stands there with other words or values, or it is not found there.

`others` gives the other editions of a paper: company standards with the same number whose printed issue date is another one. A copy set
aside, a paper marked as replaced and a best practice are no edition, and neither is a file without a date (nothing is guessed).
`compare` puts one passage beside the other paper's words. `note` is the sentence a person reads.

An engineer's note, never a verdict: no result, number or count changes with it. A paper the reader may not open is never named or
hinted at (rule 5): `allowed` is the reader's own set. Reads only; nothing is stored, and no document text leaves the machine.
"""

from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache

from . import (
    company_standard_clear,
    document_copies,
    document_same_number,
    errors,
    evidence_authority,
)
from . import document_register_shown as shown

SAME, OTHER_VALUES, OTHER_WORDS, NOT_FOUND = "same", "other values", "other words", "not found"
#: Fewer words than this say nothing about a clause.
_FEWEST = 6
#: A line on more pages than this is a page head or foot.
_HEAD_PAGES = 3
#: The part of the passage's words the other paper must hold in one place, to be called the same passage.
_SAME_PLACE = 0.7


@lru_cache(maxsize=20000)
def _names(filename: str, number: str | None) -> frozenset[str]:
    return frozenset(company_standard_clear._names({"filename": filename, "number": number or shown.name_number(filename)}))


def others(conn, document_ids, allowed) -> dict[str, list[dict]]:
    """{document: [{"id", "filename", "date", "own_date"}]}, the newest first; only papers in `allowed`, asked and answered."""
    from .standards import COMPANY_STANDARD

    allowed = frozenset(allowed)
    wanted = set(document_ids) & allowed
    if not wanted:
        return {}
    papers = {r["id"]: dict(r) for r in conn.execute(
        "SELECT d.id, d.filename, c.document_number, c.document_date FROM documents d JOIN document_classification c"
        " ON c.document_id = d.id WHERE c.document_role = ? AND c.superseded_by IS NULL", (COMPANY_STANDARD,)) if r["id"] in allowed}  # fmt: skip
    papers = {d: r for d, r in papers.items() if not evidence_authority.is_guidance(r)}
    aside = document_copies.aside(conn)
    by_name: dict[str, set[str]] = {}
    for doc_id, r in papers.items():
        if doc_id not in aside:
            for name in _names(r["filename"] or "", r["document_number"]):
                by_name.setdefault(name, set()).add(doc_id)
    beside = {d: set().union(*(by_name.get(n, set()) for n in _names(papers[d]["filename"] or "", papers[d]["document_number"]))) - {d, aside.get(d)}
              for d in wanted & papers.keys()}  # fmt: skip
    asked = {d for mine, them in beside.items() if them for d in (mine, *them)}
    read = shown.for_documents(conn, {d: papers[d]["filename"] for d in asked}, issuer=False)
    date = {d: papers[d]["document_date"] or read[d].get("date", (None, ""))[0] for d in asked}
    out = {}
    for mine, them in beside.items():
        found = sorted((d for d in them if date[d] and date.get(mine) and date[d] != date[mine]), key=lambda d: (date[d], d), reverse=True)
        if found:
            out[mine] = [{"id": d, "filename": papers[d]["filename"], "date": date[d], "own_date": date[mine]} for d in found]
    return out


#: A clause number or a list letter is the paper's own counting: a clause that moved is still the same clause. Three parts anywhere, two
#: parts only in front of a line's text ("5.5 bar" stays a value). "Page 3 of 9" and the heading "Commentary Note" say nothing either.
_COUNTING = re.compile(r"(?i:\bpage\s+\d+\s+of\s+\d+)|(?i:\bcommentary notes?\b:?)|(?<![\w.])\d{1,2}(?:\.\d{1,2}){2,5}(?![\w])\.?|^[ \t]*(?:\d{1,2}\.\d{1,2}\.?(?=[ \t]+[A-Z])|\(?[a-z0-9]{1,2}[.)](?=[ \t]))", re.M)


def _words(text: str | None) -> list[str]:
    """The words in order without the paper's own counting, signs and comparisons kept beside their value."""
    return [w for line in document_same_number._lines(_COUNTING.sub(" ", text or "")) for w in line]


@lru_cache(maxsize=24)
def _paper(path: str, document_id: str, _stamp: str | None) -> tuple[tuple[str, ...], tuple[int, ...]]:
    from .db import connect

    words, pages = [], []
    read = connect().execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,)).fetchall()
    on = Counter(line.strip() for r in read for line in set((r[1] or "").splitlines()))
    for page_no, text in read:
        # the line every page repeats is the page's head or foot, not a word of a clause that runs over the page
        found = _words("\n".join(line for line in (text or "").splitlines() if on[line.strip()] <= _HEAD_PAGES))
        words += found
        pages += [page_no] * len(found)
    return tuple(words), tuple(pages)


def _place(quote: list[str], words: tuple[str, ...]) -> tuple[int, int] | None:
    """Where the passage stands in the other paper: the stretch of its length that shares the most words with it."""
    size, want = len(quote), Counter(quote)
    if len(words) < size:
        return None
    have = Counter(words[:size])
    common = sum((want & have).values())
    best = (common, 0)
    for i in range(size, len(words)):
        come, go = words[i], words[i - size]
        if come != go:
            if have[go] <= want[go]:
                common -= 1
            have[go] -= 1
            have[come] += 1
            if have[come] <= want[come]:
                common += 1
        if common > best[0]:
            best = (common, i - size + 1)
    return (best[1], best[1] + size) if best[0] >= _SAME_PLACE * size else None


def _weighs(word: str) -> bool:
    return bool(re.search(r"\d", word)) or word in document_same_number._WEIGHTY


def compare(quote: str, words: tuple[str, ...], pages: tuple[int, ...] = ()) -> dict | None:
    """{"is": SAME | OTHER_VALUES | OTHER_WORDS | NOT_FOUND, "page"}; None when the passage is too short to say anything. Pure."""
    q = _words(quote)
    if len(q) < _FEWEST:
        return None
    text, whole = " " + " ".join(words) + " ", " " + " ".join(q) + " "
    at = text.find(whole)
    if at >= 0:
        start = text.count(" ", 0, at)
        return {"is": SAME, "page": pages[start] if start < len(pages) else None}
    place = _place(q, words)
    if place is None:
        return {"is": NOT_FOUND, "page": None}
    # a word added or left out moves the ends of the passage: a wider stretch, from the first run of shared words to the last one
    there = words[max(0, place[0] - len(q) // 4) : place[1] + len(q) // 4]
    steps = SequenceMatcher(None, q, there, autojunk=False).get_opcodes()
    runs = [k for k, s in enumerate(steps) if s[0] == "equal" and s[2] - s[1] > 1] or [0]
    changed = [w for k, (what, a, b, c, d) in enumerate(steps) if what != "equal" for w in (*q[a:b], *(there[c:d] if runs[0] < k < runs[-1] else ()))]
    page = pages[place[0]] if place[0] < len(pages) else None
    return {"is": OTHER_VALUES if any(_weighs(w) for w in changed) else OTHER_WORDS if changed else SAME, "page": page}


def beside(conn, document_id: str, quote: str, editions: list[dict]) -> list[dict]:
    """`compare` of one quoted passage with each other edition of its paper: [{**edition, "is", "page"}]."""
    path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    out = []
    for e in editions:
        stamp = conn.execute("SELECT indexed_at FROM documents WHERE id = ?", (e["id"],)).fetchone()
        got = compare(quote, *_paper(path, e["id"], stamp and stamp[0]))
        if got:
            out.append({**e, **got})
    return out


def add_to(points: list[dict], readable: frozenset[str]) -> None:
    """`other_edition` (the sentence, or None) for every point of the review page that quotes a clause of a book with two editions, and
    `_editions` (the facts, for the comment sheet). A look that fails leaves the points as they are, and is logged."""
    from .db import connect

    for p in points:
        p["other_edition"], p["_editions"] = None, []
    quoted = [p for p in points if p.get("clause_quote") and p.get("books")]
    if not quoted:
        return
    try:
        conn = connect()
        of = others(conn, {p["books"][0]["id"] for p in quoted}, readable)
        for p in quoted:
            doc = p["books"][0]["id"]
            if doc in of:
                p["_editions"] = beside(conn, doc, p["clause_quote"], of[doc])
                p["other_edition"] = note(p["_editions"]) or None
    except Exception as exc:  # noqa: BLE001 - a side note never fails the review page or its sheet
        errors.fell_back("other_edition: a look at the other editions failed, logged; the points say nothing about it", exc, None)


def note(found: list[dict]) -> str:
    """The sentence beside a quoted passage; "" when there is no other edition or the passage is too short to compare."""
    if not found:
        return ""
    said = {
        SAME: "it says the same there",
        OTHER_VALUES: "it stands there with another value or a stronger or weaker word: an engineer decides which edition governs",
        OTHER_WORDS: "it stands there in other words",
        NOT_FOUND: "this passage was not found there: an engineer decides which edition governs",
    }
    parts = [f"the edition of {e['date']} is in the library too, and {said[e['is']]}" + (f" (page {e['page']})" if e.get("page") else "") for e in found]
    return f"Quoted from the edition of {found[0]['own_date']}; " + "; ".join(parts) + "."


def of_book(document_id: str, points: list[dict]) -> str:
    """One book's line on the sheet Editions: each other edition with how many quoted clauses say the same there, and which do not."""
    by_date: dict[str, dict] = {}
    for p in points:
        if (p.get("books") or [{}])[0].get("id") != document_id:
            continue
        for e in p.get("_editions") or []:
            held = by_date.setdefault(e["date"], {"same": 0, "not": []})
            if e["is"] == SAME:
                held["same"] += 1
            else:
                held["not"].append(str(p.get("clause") or "no clause number"))
    return "; ".join(
        f"edition of {date}: {h['same']} quoted clause(s) the same"
        + (f", {len(h['not'])} not the same, to compare by an engineer: {', '.join(dict.fromkeys(h['not']))}" if h["not"] else "")
        for date, h in sorted(by_date.items(), reverse=True)
    )
