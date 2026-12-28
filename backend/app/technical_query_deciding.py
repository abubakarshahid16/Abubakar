"""THE CLAUSES A REPLY DECIDES BY, EACH IN ITS PRINTED TEXT, FOR THE ENGINEER WHO APPROVES IT (28 Dec 2026).

Of 37 points a blind marking missed, 20 stood on a page that the AI had open and did not use, 11 of them in the very clause the letter names. More
text, more checkers and more thinking time did not bring them into the letter. A person who reads that clause to its end sees them. So the page shows
the printed text around each source of the letter, with the words the letter quotes marked.

The order: the clause of the first sentence of the evaluation, which answers the request; then those whose sentences order, accept or refuse
something, those of the instruction to the contractor before the reasons.

NOTHING IS CUT. Two reviews of 28 Dec 2026 showed that code cannot tell surely where a clause ends (a table's row or a list looks like a heading), and
a condition lost without a word is worse than none shown. So the printed text of the page stands there in full, with the page before and after it; the
clause as code finds it is only shaded. Its number is not said: 11 of 537 names were wrong on stored replies, and the printed text holds it.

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


Line = tuple[int, str]


def _sections(letter: dict[str, Any]) -> dict[int, str]:
    """{number of a sentence: the heading it stands under, in small letters}."""
    out, now = {}, ""
    for pieces in letter.get("lines") or []:
        words = "".join(p["t"] for p in pieces).strip()
        if m := re.fullmatch(r"\*\*([^*\n]{1,80})\*\*:?", words):
            now = m.group(1).lower()
        out |= {p["n"]: now for p in pieces if p.get("n") is not None}
    return out


def _marks(text: str, quotes: list[str]) -> list[bool]:
    """For each character whether the letter quotes it. Spacing, signs and capitals aside, as `technical_query_whole_clause.cut` finds a quote."""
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
    return on


def printed(lines: list[Line], quotes: list[str], clause: tuple[int, int] | None) -> list[dict[str, Any]]:
    """[{"page", "pieces": [{"t", "used", "near"}]}]: these lines page by page, nothing left out; `used`: the letter quotes it, `near`: it stands in the
    lines of `clause`."""
    rows = [" ".join(line.split()) for _no, line in lines]
    on, out, at = _marks("\n".join(rows), quotes), [], 0
    for n, ((page, _line), row) in enumerate(zip(lines, rows, strict=True)):
        if not out or out[-1]["page"] != page:
            out.append({"page": page, "pieces": []})
        pieces, near = out[-1]["pieces"], bool(clause and clause[0] <= n < clause[1])
        for c, used in zip(row + "\n", [*on[at : at + len(row)], on[at + len(row)] if at + len(row) < len(on) else False], strict=True):
            if pieces and (pieces[-1]["used"], pieces[-1]["near"]) == (used, near):
                pieces[-1]["t"] += c
            else:
                pieces.append({"t": c, "used": used, "near": near})
        at += len(row) + 1
    return out


#: The number of a clause at the beginning of a line, alone or before a title: "7.2", "A.7.2", "Sec. 2103.2".
_HEAD = re.compile(r"^\s{0,12}(?:(?:Sec(?:tion|\.)|Clause)\s*)?((?:[A-Z]\.)?[1-9]\d{0,3}(?:\.\d{1,3}){1,6})\.?(?:\s+(?=[\"'(\u201c]?[A-Z])|\s*$)")
#: How far a number may jump from one heading to the next one found; and with more numbered lines than this on three pages it is a table: no guess.
_STEP, _MOST = 3, 120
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
    if len(marks) > _MOST:
        return {}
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


def clause_at(lines: list[Line], place: tuple[int, int]) -> tuple[int, int] | None:
    """(the first line of the clause, the one after its last) as code finds them. None where the number of the next heading is not the very next one
    at its level or above: one of the two may be a table's row, or the stored text has lost a heading between them."""
    heads, (first, last) = headings(lines), place
    top = max((n for n in heads if n <= first), default=None)
    end = next((n for n in sorted(heads) if top is not None and n > last and heads[n][: len(heads[top])] != heads[top]), None)
    if top is None or end is None:
        return None
    here, after = heads[top], heads[end][:-1] if heads[end][-1] == 0 else heads[end]  # "8.0" is chapter 8
    return (top, end) if len(after) <= len(here) and after == (*here[: len(after) - 1], here[len(after) - 1] + 1) else None


def _page(value: Any) -> int | None:
    found = re.search(r"\d{1,5}", str(value or ""))
    return int(found.group(0)) if found and int(found.group(0)) > 0 else None


def clauses(conn, letter: dict[str, Any] | None, readable: frozenset[str], own: frozenset[str] = frozenset()) -> dict[str, Any]:
    """{"clauses": the clauses the letter's sentences rest on, the deciding ones first, "first": how many to show at once, "closed": how many sources
    stand in papers that this person may not open}. A source whose words code does not find in the text (a drawing, a table) has no `pages`: its page is opened instead. `own`: the query's own papers, what the contractor sent: no clause that COMPANY decides by."""
    sections = _sections(letter or {})
    main = True  # until the first sentence of the evaluation that rests on a source
    found: dict[tuple, dict[str, Any]] = {}
    closed: set[tuple] = set()
    texts: dict[tuple[str, int], list[Line]] = {}
    empty: dict[tuple[str, int], list[int]] = {}  # pages of the three without a readable word: said, never passed over
    for entry in (letter or {}).get("evidence") or []:
        under = sections.get(entry.get("n"), "")
        for source in entry.get("sources") or [] if entry.get("in_letter") else []:
            doc, page, quote = source.get("document_id"), _page(source.get("page")), str(source.get("quote") or "").strip()
            if not doc or page is None or doc in own:
                continue
            if doc not in readable:
                closed.add((doc, page, quote))
                continue
            if (doc, page) not in texts:
                stored = W._pages(conn, doc, page)
                empty[doc, page] = [no for no, text in stored if not (text or "").strip()]
                texts[doc, page] = [(no, line) for no, text in stored for line in (text or "").splitlines() if line.strip()]
            lines = texts[doc, page]
            place = _find(lines, quote, page) if quote else None
            span = clause_at(lines, place) if place else None
            key = (doc, page, span or quote)
            row = found.setdefault(key, {"document_id": doc, "document": source.get("document") or "", "page": page, "lines": lines if place else [], "empty": empty[doc, page] if place else [], "span": span, "quotes": [], "sentences": [], "weight": 0})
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
    out = [{**{k: r[k] for k in ("document_id", "document", "page", "quotes")}, "sentences": [s if len(s) <= _LONGEST else s[:_LONGEST].rsplit(" ", 1)[0] + " \u2026" for s in r["sentences"][:_SENTENCES]],
            "more_sentences": max(0, len(r["sentences"]) - _SENTENCES), "pages": sorted([*printed(r["lines"], r["quotes"], r["span"]), *({"page": no, "pieces": []} for no in r["empty"])], key=lambda p: p["page"])} for r in rows]  # fmt: skip
    return {"clauses": out, "first": FIRST, "closed": len(closed)}
