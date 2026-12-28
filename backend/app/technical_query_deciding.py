"""THE CLAUSES A REPLY DECIDES BY, EACH WHOLE, FOR THE ENGINEER WHO APPROVES IT (28 Dec 2026).

Of 37 points a blind marking missed, 20 stood on a page that the AI had open and did not use, 11 of them in the very clause the letter names. More
text, more checkers and more thinking time did not bring them into the letter. A person who reads that clause to its end sees them. So the page shows
the clause around each source of the letter as it is printed, with the words the letter quotes marked.

The order: the clause of the first sentence of the evaluation, which answers the request; then those whose sentences order, accept or refuse
something, those of the instruction to the contractor before the reasons.

A person takes what stands here for the whole clause, so `cut` is stricter than the one for the AI sessions, which can open the page: a line is a
heading only where its number follows the one before it in the paper's own order (a list, a wrapped line and a table's value do not), and what is no
whole clause says so in `note`. Code never says that a clause is followed, or that nothing else decides: it lays out, the person reads.

Reading only, on this computer; no AI, nothing is stored or logged. A paper that the person may not open is counted, never named."""

from __future__ import annotations

import re
from typing import Any

from . import technical_query_whole_clause as W

#: How many are shown at once; the others are one press away.
FIRST = 3
#: A sentence that orders, accepts, refuses or settles cost or time.
_DECIDES = re.compile(r"\b(?:shall|must|not|confirm\w*|accept\w*|agree\w*|reject\w*|approv\w*|required|governs?|applies|cost|time|stays?|remains?)\b", re.IGNORECASE)
#: The most sentences named beside one clause, and characters of one.
_SENTENCES, _LONGEST = 4, 400


def _sections(letter: dict[str, Any]) -> dict[int, str]:
    """{number of a sentence: the heading it stands under, in small letters}."""
    out, now = {}, ""
    for pieces in letter.get("lines") or []:
        words = "".join(p["t"] for p in pieces).strip()
        if m := re.fullmatch(r"\*\*([^*\n]{1,80})\*\*:?", words):
            now = m.group(1).lower()
        out |= {p["n"]: now for p in pieces if p.get("n") is not None}
    return out


def marked(text: str, quotes: list[str]) -> list[dict[str, Any]]:
    """The text in pieces, those that the letter quotes with `used`; put together again they are the text. Spacing, signs and capitals aside, as `cut` finds a quote."""
    at, letters = [], []
    for n, c in enumerate(text):
        for x in W._squash(c):
            at.append(n)
            letters.append(x)
    plain, on = "".join(letters), [False] * len(text)
    for quote in quotes:
        wanted = W._squash(quote)
        found = plain.find(wanted) if len(wanted) >= 8 else -1
        while found >= 0:
            on[at[found] : at[found + len(wanted) - 1] + 1] = [True] * (at[found + len(wanted) - 1] + 1 - at[found])
            found = plain.find(wanted, found + len(wanted))
    out: list[dict[str, Any]] = []
    for n, c in enumerate(text):
        if out and out[-1]["used"] == on[n]:
            out[-1]["t"] += c
        else:
            out.append({"t": c, "used": on[n]})
    return out


#: The number of a clause at the beginning of a line, alone or before a title: "7.2", "A.7.2", "Sec. 2103.2".
_HEAD = re.compile(r"^\s{0,12}(?:(?:Sec(?:tion|\.)|Clause)\s*)?((?:[A-Z]\.)?[1-9]\d{0,3}(?:\.\d{1,3}){1,6})\.?(?:\s+(?=[\"'(\u201c]?[A-Z])|\s*$)")
#: How far a number may jump from one heading to the next one found, and how much of the next heading is shown.
_STEP, _NEXT = 3, 90
Line = tuple[int, str]

AROUND = "These are only the lines around the quoted words, not a whole clause. Open the page to read the rest."
NO_END = "The app did not find where this clause ends. Read on in the paper."
SHORTENED = "This is too long to be shown whole. Open the page to read the rest."
UNTIL = "It ends here. Next in the paper: {next}"


def _number(text: str) -> tuple[int, ...]:
    return tuple(ord(x) if x.isalpha() else int(x) for x in text.split("."))


def _follows(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    """`b` can be the next heading after `a`: its first part inside, or the next one beside it or above it; one or two may be missed between them."""
    same = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    if same == len(b) or (same < len(a) and not 1 <= b[same] - a[same] <= _STEP):
        return False
    return all(x <= _STEP for x in b[same + (same < len(a)):])


def _run(marks: list[tuple[int, tuple[int, ...]]]) -> list[tuple[int, tuple[int, ...]]]:
    """The headings among these lines ((line, number)): the longest row in which each can follow the one before, and the same before and after it."""
    if not marks:
        return []
    length, back = [], []
    for i, (_line, number) in enumerate(marks):
        n, k = max(((length[j], j) for j in range(i) if _follows(marks[j][1], number)), default=(0, -1))
        length.append(n + 1)
        back.append(k)
    if max(length) < 2:
        return []
    at = length.index(max(length))
    row = [at]
    while (at := back[at]) >= 0:
        row.append(at)
    row.reverse()
    return [*_run(marks[: row[0]]), *(marks[i] for i in row), *_run(marks[row[-1] + 1 :])]


def headings(lines: list[Line]) -> dict[int, tuple[int, ...]]:
    """{a line: the number of the clause that begins there}."""
    on: dict[str, set[int]] = {}
    for no, line in lines:
        on.setdefault(W._squash(line), set()).add(no)
    marks = [(n, _number(m.group(1))) for n, (_no, line) in enumerate(lines)
             if (m := _HEAD.match(line)) and not W._DATE.fullmatch(m.group(1)) and not W._MEASURED.match(line) and len(on[W._squash(line)]) == 1]  # fmt: skip
    chapters = [(n, int(m.group(1))) for n, (_no, line) in enumerate(lines) if (m := W._CHAPTER.match(line)) and int(m.group(1)) and len(on[W._squash(line)]) == 1]
    for n, number in chapters:  # "8 Testing": only between clauses 7.x and 8.x, and never an item of a list
        before = next((m for m in reversed(marks) if m[0] < n), None)
        after = next((m for m in marks if m[0] > n), None)
        in_list = any(number - c in (1, -1) and (before is None or k > before[0]) and (after is None or k < after[0]) for k, c in chapters)
        opens = after and after[1][0] == number and not any(n < k < after[0] for k, _c in chapters)
        if opens or (not in_list and before and before[1][0] == number - 1):
            marks = sorted([*marks, (n, (number,))])
    return dict(_run(marks)) or (dict(marks) if len(marks) == 1 else {})


def _find(lines: list[Line], quote: str, page: int) -> tuple[int, int] | None:
    """(the first, the last line of the quoted words), those on the page the letter names before the same words on a neighbour."""
    wanted, starts, all_of_it = W._squash(quote), [], ""
    if len(wanted) < 8:
        return None
    for _no, line in lines:
        starts.append(len(all_of_it))
        all_of_it += W._squash(line)
    places, at = [], all_of_it.find(wanted)
    while at >= 0:
        places.append((max(n for n, s in enumerate(starts) if s <= at), max(n for n, s in enumerate(starts) if s < at + len(wanted))))
        at = all_of_it.find(wanted, at + 1)
    return min(places, key=lambda p: not lines[p[0]][0] <= page <= lines[p[1]][0], default=None)


def _laid(lines: list[Line], begin: int, end: int, first: int) -> tuple[str, bool]:
    """(the lines as text, whether some of it had to be left out); the quoted words always stay in."""
    text = "\n".join(" ".join(line.split()) for _no, line in lines[begin:end])
    if len(text) <= W.CLAUSE_CHARS:
        return text, False
    here = len("\n".join(" ".join(line.split()) for _no, line in lines[begin:first]))
    low = 0 if here < W.CLAUSE_CHARS * 2 // 3 else here - W.CLAUSE_CHARS // 3
    return ("\u2026 " if low else "") + text[low : low + W.CLAUSE_CHARS] + (" \u2026" if low + W.CLAUSE_CHARS < len(text) else ""), True


def cut(pages: list[Line], quote: str, page: int) -> dict[str, Any] | None:
    """{"text", "page" (of the quoted words), "clause", "note" (what a person must know of its end), "whole"}. None: the words are not in the text."""
    lines = [(no, line) for no, text in pages for line in (text or "").splitlines() if line.strip()]
    place = _find(lines, quote, page)
    if place is None:
        return None
    (first, last), heads = place, headings(lines)
    top = max((n for n in heads if n <= first), default=None)
    at = page if lines[first][0] <= page <= lines[last][0] else lines[first][0]
    if top is None:
        text, _short = _laid(lines, max(0, first - W.AROUND), min(len(lines), last + W.AROUND + 1), first)
        return {"text": text, "page": at, "clause": "", "note": AROUND, "whole": False}
    number = heads[top]
    end = next((n for n in sorted(heads) if n > last and heads[n][: len(number)] != number), None)
    text, short = _laid(lines, top, len(lines) if end is None else end, first)
    after = "" if end is None else " ".join(" ".join(line for _no, line in lines[end : end + (1 if re.search(r"[A-Za-z]", lines[end][1]) else 2)]).split())[:_NEXT]
    name = (_HEAD.match(lines[top][1]) or W._CHAPTER.match(lines[top][1])).group(1)
    return {"text": text, "page": at, "clause": name, "note": SHORTENED if short else UNTIL.format(next=after) if after else NO_END, "whole": bool(after) and not short}


def _answer(conn, doc: str, page: int, quote: str) -> dict[str, Any] | None:
    """The same for a written bid answer, from its serial number to the next one, with its question."""
    entries, wanted = W.bid_answers(conn, [doc]), W._squash(quote)
    for n, e in enumerate(entries):
        if len(wanted) >= 8 and e["page_start"] <= page <= e["page_end"] and W._SERIAL.match(e["text"]) and wanted in W._squash(e["text"]):
            lines = [(page, line) for line in e["text"].splitlines()]
            place = _find(lines, quote, page)
            text, short = _laid(lines, 0, len(lines), place[0] if place else 0)
            after = " ".join(entries[n + 1]["text"].split())[:_NEXT] if n + 1 < len(entries) else ""
            return {"text": text, "page": page, "clause": "", "note": SHORTENED if short else UNTIL.format(next=after) if after else NO_END, "whole": bool(after) and not short}
    return None


def _page(value: Any) -> int | None:
    found = re.search(r"\d{1,5}", str(value or ""))
    return int(found.group(0)) if found and int(found.group(0)) > 0 else None


def clauses(conn, letter: dict[str, Any] | None, readable: frozenset[str], own: frozenset[str] = frozenset()) -> dict[str, Any]:
    """{"clauses": the clauses the letter's sentences rest on, the deciding ones first, "first": how many to show at once, "closed": how many sources
    stand in papers that this person may not open}. A source whose words code does not find in the text (a drawing, a table) has no `pieces`: its page is opened instead. `own`: the query's own papers, what the contractor sent: no clause that COMPANY decides by."""
    sections = _sections(letter or {})
    main = True  # until the first sentence of the evaluation that rests on a source
    found: dict[tuple, dict[str, Any]] = {}
    closed: set[tuple] = set()
    for entry in (letter or {}).get("evidence") or []:
        under = sections.get(entry.get("n"), "")
        for source in entry.get("sources") or [] if entry.get("in_letter") else []:
            doc, page, quote = source.get("document_id"), _page(source.get("page")), str(source.get("quote") or "").strip()
            if not doc or page is None or doc in own:
                continue
            if doc not in readable:
                closed.add((doc, page, quote))
                continue
            whole = (_answer(conn, doc, page, quote) or cut(W._pages(conn, doc, page), quote, page)) if quote else None
            key = next((k for k, r in found.items() if whole and k[0] == doc and (r["clause"], r["page"] if not r["clause"] else 0) == (whole["clause"], whole["page"] if not whole["clause"] else 0) and W._squash(quote) in W._squash(r["text"])), (doc, page, quote))
            row = found.setdefault(key, {"document_id": doc, "document": source.get("document") or "", "page": page, "clause": "", "text": "", "note": "", "whole": False, **(whole or {}), "quotes": [], "sentences": [], "weight": 0})
            if quote and quote not in row["quotes"]:
                row["quotes"].append(quote)
            if under == "basis":  # the list of sources decides nothing by itself
                continue
            said = " ".join(str(entry.get("sentence") or "").replace("*", "").split())
            if said and said not in row["sentences"]:
                row["sentences"].append(said)
                row["weight"] += (3 if under.startswith("resolution") else 1) + (2 if _DECIDES.search(said) else 0) + (100 if main and "evaluation" in under else 0)
        if entry.get("sources") and entry.get("in_letter") and "evaluation" in under:
            main = False
    rows = sorted(found.values(), key=lambda r: -r["weight"])  # as in the letter where they weigh the same
    out = [{**{k: r[k] for k in ("document_id", "document", "page", "clause", "note", "whole", "quotes")}, "sentences": [s if len(s) <= _LONGEST else s[:_LONGEST].rsplit(" ", 1)[0] + " \u2026" for s in r["sentences"][:_SENTENCES]],
            "more_sentences": max(0, len(r["sentences"]) - _SENTENCES), "pieces": marked(r["text"], r["quotes"]) if r["text"] else []} for r in rows]  # fmt: skip
    return {"clauses": out, "first": FIRST, "closed": len(closed)}
