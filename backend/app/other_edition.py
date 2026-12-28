"""THE OTHER EDITION OF A STANDARD, SAID BESIDE WHAT WAS QUOTED (owner's order for two editions, 24 Dec 2026).

Some standards are in the library in two editions. Which one governs is written in the contract and, where the contract leaves it open,
is an engineer's decision; code never makes it. What code can say, and says here, is whether that matters for the words in hand.

`others` gives the other editions of a paper: company standards with the same number whose printed issue date is another one. A copy set
aside, a paper marked as replaced and a best practice are no edition, and neither is a file without a date (nothing is guessed).
`compare` puts one passage beside the other paper's words. It says only what code can prove, about words and never about meaning:
  same       the passage stands there once, word for word and sign for sign, the words around it are the same too (but for the count of the
             clauses, which is said), and no second place says nearly the same
  differs    the same words stand there, but not that surely (`words`), or it is worded in another way (`changes`: the first words)
  not found  no place holds most of its words
ANY DOUBT IS "DIFFERS": a wrong "the same" would keep an engineer from looking. `note` is the sentence a person reads.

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
    errors,
    evidence_authority,
)
from . import document_register_shown as shown
from .db import dicts_at_once

#: So many words on each side of a passage are looked at.
_AROUND = 25
SAME, DIFFERS, NOT_FOUND = "same", "differs", "not found"
#: What is known of the place where the same words stand.
ALL = f"and the {_AROUND} words on each side are the same too"
BUT_NUMBERS = f"and the {_AROUND} words on each side are the same too, but for numbers or letters at the head of a line"
AROUND = "but what is said around them is not all the same, so look at the place"
TWICE = "but they, or nearly the same words, stand in more than one place in one of the two papers, so look at the place"
ALONE = "but the words around them could not be compared, so look at the place"
#: Fewer words than this say nothing about a clause.
_FEWEST = 6
#: The part of the passage's words the other paper must hold in one place, to be called the same passage.
_SAME_PLACE = 0.7
#: A second place that holds this much of the passage says nearly the same: which of the two answers to the clause is not known.
_NEARLY = 0.85
#: A line on more pages than this, at the head or the foot of the page, is the page's own and no word of a clause. A short one is kept: it
#: may be a value, or the "not" of a sentence.
_HEAD_PAGES, _HEAD_LINES, _HEAD_WORDS = 3, 4, 4
#: One way of writing for what a reader takes as one sign. Nothing else is folded: every other sign, unit and mark counts.
_SIGNS = str.maketrans({**dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2212", "-"), "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"',
                        "\u00b5": "\u03bc", "\u00ad": None, "\u2264": "\u2a7d", "\u2265": "\u2a7e"})  # fmt: skip
#: A number with its decimals and its fraction, a word, or one sign. Nothing is left out: ".5" is not "5".
_TOKEN = re.compile(r"\.?\d+(?:[.,/:]\d+)*|[^\W\d_]+|[^\w\s]|_")
#: What may stand at the two ends of a passage and says nothing: the end of the sentence, the mark of a list.
_ENDS = frozenset(".;:,\u2022\u25aa\u25cf\uf0b7")
#: The number of a clause or of a list entry at the head of a line: another count is no difference in the words around a passage.
_CLAUSE = re.compile(r"^\s*(?:\d{1,2}(?:\.\d{1,2}){1,5}\.?|\(?(?:[a-z]|\d{1,2})[.)])\s+", re.IGNORECASE)


@lru_cache(maxsize=20000)
def _names(filename: str, number: str | None) -> frozenset[str]:
    # the whole number only: "-002V" is a drawing of its own, not another edition of "-002"
    return frozenset(filter(None, [company_standard_clear._key(number or shown.name_number(filename))]))


def others(conn, document_ids, allowed) -> dict[str, list[dict]]:
    """{document: [{"id", "filename", "date", "own_date"}]}, the newest first; only papers in `allowed`, asked and answered."""
    from .standards import COMPANY_STANDARD

    allowed = frozenset(allowed)
    wanted = set(document_ids) & allowed
    if not wanted:
        return {}
    papers = {r["id"]: r for r in dicts_at_once(conn,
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


class Words(tuple):
    """The words and signs of a paper or a passage in order. `at`: the page of each; `count`: the places of the clause numbers."""

    at: tuple[int, ...] = ()
    count: frozenset[int] = frozenset()


def words_of(pages: list[tuple[int, str]]) -> Words:
    words, at, count = [], [], set()
    for page_no, text in pages:
        for raw in text.splitlines():
            line = raw.translate(_SIGNS)
            number = _CLAUSE.match(line)
            count.update(range(len(words), len(words) + (len(_TOKEN.findall(number.group())) if number else 0)))
            for token in _TOKEN.findall(line):
                # the first word of a sentence is the word; "MW" is not "mW", and "M" is not "m"
                words.append(token.casefold() if len(token) > 1 and token.istitle() else token)
                at.append(page_no)
    out = Words(words)
    out.at, out.count = tuple(at), frozenset(count)
    return out


def _passage(quote: str) -> Words:
    q = words_of([(0, quote)])
    first, last = 0, len(q)
    while first < last and q[first] in _ENDS:
        first += 1
    while last > first and q[last - 1] in _ENDS:
        last -= 1
    return Words(q[first:last])


def _own_lines(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """The pages without their repeated heads and feet, so a clause that runs over a page is one text."""
    split = [(no, (text or "").splitlines()) for no, text in pages]
    on = Counter(line.strip() for _, lines in split for line in set(lines))
    out = []
    for no, lines in split:
        edge = {*range(_HEAD_LINES), *range(len(lines) - _HEAD_LINES, len(lines))}
        out.append((no, "\n".join(line for k, line in enumerate(lines) if not (
            k in edge and on[line.strip()] > _HEAD_PAGES and len(line.split()) >= _HEAD_WORDS))))  # fmt: skip
    return out


@lru_cache(maxsize=64)
def _paper(path: str, document_id: str, _stamp: str | None) -> Words:
    from .db import connect

    return words_of(_own_lines(connect().execute(
        "SELECT p.page_no, CASE WHEN p.needs_ocr AND trim(coalesce(o.text, '')) <> '' THEN o.text ELSE p.text END FROM pages p"
        " LEFT JOIN page_ocr o ON o.document_id = p.document_id AND o.page_no = p.page_no WHERE p.document_id = ? ORDER BY p.page_no",
        (document_id,)).fetchall()))  # fmt: skip  # a scanned page keeps its words in page_ocr


def _places(q: Words, words: Words) -> list[tuple[int, int]]:
    """[(shared words, where)] of the stretches of the passage's length that hold most of it, the best first, none over another."""
    size, want = len(q), Counter(q)
    if len(words) < size:
        words = Words((*words, *[""] * (size - len(words))))
    have = Counter(words[:size])
    common = sum((want & have).values())
    found = [(common, 0)]
    for i in range(size, len(words)):
        come, go = words[i], words[i - size]
        if come != go:
            if have[go] <= want[go]:
                common -= 1
            have[go] -= 1
            have[come] += 1
            if have[come] <= want[come]:
                common += 1
        if common >= _SAME_PLACE * size:
            found.append((common, i - size + 1))
    apart: list[tuple[int, int]] = []
    for common, at in sorted(found, key=lambda f: (-f[0], f[1])):
        if common >= _SAME_PLACE * size and all(abs(at - other) >= size for _, other in apart):
            apart.append((common, at))
    return apart


def _exact(q: Words, words: Words) -> list[int]:
    return [i for i, w in enumerate(words) if w == q[0] and words[i : i + len(q)] == tuple(q)] if q else []


def _around(words: Words, at: int, size: int, numbers: bool) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The words before and after a passage; without `numbers`, the ones at the head of a line are left out."""
    before = [words[i] for i in range(max(0, at - 2 * _AROUND), at) if numbers or i not in words.count]
    after = [words[i] for i in range(at + size, min(len(words), at + size + 2 * _AROUND)) if numbers or i not in words.count]
    return tuple(before[-_AROUND:]), tuple(after[:_AROUND])


def compare(quote: str, there: Words, own: Words = Words(), clause: str | None = None) -> dict | None:
    """{"is": SAME | DIFFERS | NOT_FOUND, "page", "changes": [(here, there)], "words"}; None when the passage is too short to say
    anything. `words`: the same words stand there, and what is known of the place (`ALL` to `ALONE`); "" when they do not.
    `own`: the paper it was quoted from. `clause`: its clause number, which the other edition may count otherwise. Pure."""
    number = _CLAUSE.match(quote or "")
    if number and clause and number.group().strip(" .\t") == str(clause).strip(" ."):
        quote = quote[number.end() :]
    q = _passage(quote or "")
    if len(q) < _FEWEST:
        return None
    places = _places(q, there)
    if not places:
        return {"is": NOT_FOUND, "page": None, "changes": [], "words": ""}
    exact = _exact(q, there)
    best = exact[0] if exact else places[0][1]
    page = there.at[best] if best < len(there.at) else None
    out = {"is": DIFFERS, "page": page, "changes": [], "words": ""}
    if not exact:
        return {**out, "changes": _changes(q, there, best)}
    mine = _exact(q, own)
    if len(exact) > 1 or len(mine) > 1 or sum(n >= _NEARLY * len(q) for n, _ in places) > 1:
        return {**out, "words": TWICE}
    if not mine:
        return {**out, "words": ALONE}
    for numbers, words in ((True, ALL), (False, BUT_NUMBERS)):
        if _around(there, best, len(q), numbers) == _around(own, mine[0], len(q), numbers):
            return {**out, "is": SAME, "words": words}
    return {**out, "words": AROUND}


def _changes(q: Words, there: Words, at: int) -> list[tuple[str, str]]:
    """The first few short differences inside the passage, as words here and words there."""
    more = len(q) // 4
    near = there[max(0, at - more) : at + len(q) + more]
    steps = SequenceMatcher(None, q, near, autojunk=False).get_opcodes()
    runs = [k for k, s in enumerate(steps) if s[0] == "equal" and s[2] - s[1] > 1] or [0]
    out = [(" ".join(q[a:b]), " ".join(near[c:d])) for k, (what, a, b, c, d) in enumerate(steps)
           if what != "equal" and runs[0] < k < runs[-1] and b - a <= _SHORT and d - c <= _SHORT
           and any(w[-1].isalnum() for w in (*q[a:b], *near[c:d]))]  # fmt: skip
    return out[:_SHOWN]


#: A difference is shown when it is this short, and so many of them.
_SHORT, _SHOWN = 6, 2


@lru_cache(maxsize=20000)
def _said(path: str, quote: str, clause: str | None, own: tuple[str, str | None], other: tuple[str, str | None]) -> dict | None:
    return compare(quote, _paper(path, *other), _paper(path, *own), clause)


def beside(conn, document_id: str, quote: str, editions: list[dict], clause: str | None = None) -> list[dict]:
    """`compare` of one quoted passage with each other edition of its paper: [{**edition, "is", "page", "changes"}]."""
    path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    ids = [document_id, *(e["id"] for e in editions)]
    stamp = {r[0]: r[1] for r in conn.execute(f"SELECT id, indexed_at FROM documents WHERE id IN ({','.join('?' * len(ids))})", ids)}
    out = []
    for e in editions:
        got = _said(path, quote, clause, (document_id, stamp.get(document_id)), (e["id"], stamp.get(e["id"])))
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
                p["_editions"] = beside(conn, doc, p["clause_quote"], of[doc], p.get("clause"))
                p["other_edition"] = note(p["_editions"]) or None
    except Exception as exc:  # noqa: BLE001 - a side note never fails the review page or its sheet
        errors.fell_back("other_edition: a look at the other editions failed, logged; the points say nothing about it", exc, None)


def beside_sources(rows: list[dict], cited: set[str], readable: frozenset[str]) -> None:
    """The same sentence, `other_edition`, on every source row a reply cites (a TQ or CFC) whose standard is held in two editions; a
    row without it says nothing. A look that fails leaves the rows as they are, and is logged."""
    from .db import connect

    quoted = [r for r in rows if r.get("id") in cited and r.get("exact_quote") and not r.get("evidence_kind")]  # an AI's reading of a picture is no quote
    if not quoted:
        return
    try:
        conn = connect()
        of = others(conn, {str(r["document_id"]) for r in quoted}, readable)
        for r in quoted:
            if doc := of.get(str(r["document_id"])):
                number = re.match(r"\d+(?:\.\d+)+", r.get("locator") or "")
                said = note(beside(conn, str(r["document_id"]), r["exact_quote"], doc, number and number.group()))
                if said:
                    r["other_edition"] = said
    except Exception as exc:  # noqa: BLE001 - a side note never fails the query page
        errors.fell_back("other_edition: a look at the other editions failed, logged; the sources say nothing about it", exc, None)


def _sentence(e: dict) -> str:
    page = f" (page {e['page']})" if e.get("page") else ""
    if e["words"]:
        return f"the same words stand there{page}, {e['words']}"
    decides = ": compare the two, an engineer decides which edition governs"
    if e["is"] == NOT_FOUND:
        return "the app did not find this passage there, it may stand there in other words" + decides
    said = "; ".join(f"here \u201c{a or 'nothing'}\u201d, there \u201c{b or 'nothing'}\u201d" for a, b in e["changes"])
    return f"it is not worded the same there{page}" + (f", for example {said}" if said else "") + decides


def note(found: list[dict]) -> str:
    """The sentence beside a quoted passage; "" when there is no other edition or the passage is too short to compare."""
    if not found:
        return ""
    parts = [f"the edition of {e['date']} is in the library too, and {_sentence(e)}" for e in found]
    return f"Quoted from the edition of {found[0]['own_date']}; " + "; ".join(parts) + "."


def of_book(document_id: str, points: list[dict]) -> str:
    """One book's line on the sheet Editions: each other edition with how many quoted clauses stand there, and which to look at."""
    by_date: dict[str, dict] = {}
    for p in points:
        if (p.get("books") or [{}])[0].get("id") != document_id:
            continue
        for e in p.get("_editions") or []:
            held = by_date.setdefault(e["date"], {"same": 0, "look": [], "not": []})
            if e["is"] == SAME:
                held["same"] += 1
            else:
                held["look" if e.get("words") else "not"].append(str(p.get("clause") or "no clause number"))
    said = (("look", "with the same words, but look at the place"), ("not", "in other words or not found, to compare by an engineer"))
    return "; ".join(
        f"edition of {date}: {h['same']} quoted clause(s) with the same words, also around them (numbers and letters at the head of a line aside)"
        + "".join(f", {len(h[k])} {words}: {', '.join(dict.fromkeys(h[k]))}" for k, words in said if h[k])
        for date, h in sorted(by_date.items(), reverse=True)
    )
