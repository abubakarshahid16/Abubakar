"""Which held vendor lists name the companies of a contractor's letter. A letter that asks COMPANY to accept vendors carries a table for one item; the
lists held are long, print the item before the company in one and behind it in another, and use their own vendor numbers. The writer looked under the number the letter
gives and missed a company that stood in another list for the same item (letter read on 28 Dec 2026). So code reads every row of that item in all lists and
says which of them the letter names. It says where a company stands, never whether it is acceptable or which list is in force."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any, NamedTuple

from .db import rows_at_once

#: The item's ten digits (one list prints zeros before them), and its other code, "KM 24.99".
_ITEM = re.compile(r"(?<!\d)0*(6000\d{6})(?!\d)")
_CODE = re.compile(r"\bKM[ \t]?(\d{2}\.\d{2})(?!\d)")
#: The same code in a letter: "9COM/KM: 6000009999/24.99", "NA/24.99", "6000009999/KM 24.99".
_ASKED = re.compile(r"\bKM\b[^\w\n]{0,4}(?:(?:\d{10}|N\.?/?A\.?)[ \t]*/[ \t]*)?(\d{2}\.\d{2})(?!\d)", re.IGNORECASE)
_LONG = re.compile(r"(?<!\d)(300\d{5})(?!\d)")
#: A list with short vendor numbers begins the row with the number and the name on one line.
_SHORT = re.compile(r"^[ \t]*(\d{2,5})[ \t]+(?=[A-Z][A-Z&.,'\- ]{3,})", re.MULTILINE)
_LEAST = 5  # rows on a page of a list; a letter or a specification that names the item has fewer
_ITEMS, _SHOWN = 5, 60
_ENDINGS = frozenset(["CO", "LTD", "LLC", "LLP", "INC", "SPA", "SRL", "GMBH", "BV", "NV", "SA", "SAS", "AG", "KG", "PLC", "PVT", "PTE", "CORP", "CORPORATION", "COMPANY", "LIMITED", "INDUSTRIES", "INDUSTRY", "INDUSTRIAL", "INTERNATIONAL", "GROUP", "THE", "AND", "OF", "FOR", "SAUDI", "ARABIA", "ARABIAN", "KUWAIT", "GULF", "NATIONAL", "GENERAL", "AL", "EL", "DE", "LA", "FACTORY", "WORKS", "MANUFACTURING", "ENGINEERING", "EQUIPMENT", "TRADING"])  # fmt: skip
NAMED, NEAR, OTHER = "named in the letter", "the first word of this name stands in the letter: compare the names", "the letter gives this vendor number to another name"
UNOPENED = "The held vendor lists name companies of this letter on pages the AI did not open: {pages}. Compare them before you approve."


class Row(NamedTuple):
    document_id: str
    page: int
    number: str
    name: str
    how: str  # NAMED, NEAR, OTHER, or empty: the letter does not name it


class Found(NamedTuple):
    told: str  # for the writer and the second reader
    pages: dict[tuple[str, int], str]  # the pages with a company of the letter: how the page is called for a person


def items(text: str) -> tuple[list[str], list[str]]:
    """The item numbers and the item codes a letter or its attachment asks about."""
    return list(dict.fromkeys(m[1] for m in _ITEM.finditer(text)))[:_ITEMS], list(dict.fromkeys(m[1] for m in _ASKED.finditer(text)))[:_ITEMS]


def words(name: str) -> list[str]:
    """What tells a company from others: its first three words without legal endings and words that many share."""
    plain = re.sub(r"\b([A-Z])\.(?=[A-Z]\b)", r"\1", name.upper()).replace("'", "")  # "S.P.A" is one word
    return [w for w in re.findall(r"[^\W_]+", plain) if len(w) > 1 and w not in _ENDINGS and not w.isdigit()][:3]


def _item_first(pages: list[str]) -> bool:
    """In this list the item stands before the vendor. By how its pages begin and end, for in the middle both orders look alike."""
    votes = 0
    for text in pages:
        marks = sorted([(m.start(), 1) for m in _ITEM.finditer(text)] + [(m.start(), -1) for m in _LONG.finditer(text)])
        if marks:
            votes += marks[0][1] - marks[-1][1]
    return votes > 0


def _company(text: str) -> str:
    """The name behind a vendor number: the first line there with a word in it."""
    line = next((x for x in text.split("\n") if re.search(r"[A-Za-z]{2}", x)), "")
    return " ".join(line.split())[:90]


def rows_of(text: str, asked: tuple[list[str], list[str]], item_first: bool) -> list[tuple[str, str]]:
    """(vendor number, name) of each row of this page that holds one of the items."""
    out = []
    vendors = list(_LONG.finditer(text))
    marks = list(_ITEM.finditer(text))
    for m in marks:
        if m[1] not in asked[0]:
            continue
        if item_first:
            until = next((x.start() for x in marks if x.start() > m.start()), len(text))
            mine = next((v for v in vendors if m.end() <= v.start() < until), None)
        else:
            mine = next((v for v in reversed(vendors) if v.end() <= m.start()), None)
        if mine:
            out.append((mine[1], _company(text[mine.end() :])))
    starts = list(_SHORT.finditer(text))
    for m in _CODE.finditer(text):
        if m[1] in asked[1] and (mine := next((v for v in reversed(starts) if v.end() <= m.start()), None)):
            out.append((mine[1], _company(text[mine.end() :])))
    return list(dict.fromkeys(out))


def _how(number: str, name: str, lines: list[tuple[str, frozenset[str]]]) -> str:
    """How the letter names this company: all its words in one line, its first word, or only its number."""
    mine = words(name)
    if mine and (len(mine) > 1 or len(mine[0]) > 3) and any(there >= set(mine) for _line, there in lines):
        return NAMED
    # a short number is one only in a table's row, for elsewhere it is a year or a page
    by_number = [there for line, there in lines if re.search(rf"(?<![\d.,]){number}(?![\d.,]\d|\d)", line) and (len(number) == 8 or "|" in line)]
    if any(set(mine[:1]) & there for there in by_number):
        return NAMED
    if mine and len(mine[0]) > 4 and any(mine[0] in there for _line, there in lines):
        return NEAR
    return OTHER if by_number else ""


def _shown(name: str, page: int) -> str:
    return f"{name}, page {page}"


def look(conn, letter: str, readable: frozenset[str], gate: Callable[[frozenset[str]], frozenset[str]], leave_out: frozenset[str] = frozenset()) -> Found:
    """Every row of the letter's items in the lists held. `letter`: its own words with those of its attachments; `leave_out`: the project's letters and
    their papers, for a contractor's table is no list of COMPANY."""
    asked = items(letter)
    if not any(asked):
        return Found("", {})
    text = "COALESCE(p.text, '') || char(10) || COALESCE(o.text, '')"
    source = "pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id AND o.page_no = p.page_no AND o.error IS NULL"
    ids = json.dumps(sorted(readable - leave_out))
    like = [f"%{x}%" for x in asked[0]] + [f"%KM%{x}%" for x in asked[1]]
    hits = rows_at_once(conn, f"SELECT p.document_id, p.page_no, {text} FROM {source} WHERE p.document_id IN (SELECT value FROM json_each(?)) AND ("
                        + " OR ".join([f"{text} LIKE ?"] * len(like)) + ") ORDER BY p.document_id, p.page_no", (ids, *like))  # fmt: skip
    listed = [(d, n, t) for d, n, t in hits if max(len(set(_LONG.findall(t))), len(_CODE.findall(t))) >= _LEAST]
    given = gate(frozenset(d for d, _n, _t in listed)) if listed else frozenset()
    listed = [x for x in listed if x[0] in given]
    if not listed:
        return Found("", {})
    names = {d: a or b for d, a, b in conn.execute("SELECT id, display_name, filename FROM documents WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(given)),))}
    lines = [(x, frozenset(re.findall(r"[^\W_]+", re.sub(r"\b([A-Z])\.(?=[A-Z]\b)", r"\1", x.upper()).replace("'", "")))) for x in letter.split("\n") if x.strip()]
    found: dict[str, list[Row]] = {}
    unread: dict[str, list[int]] = {}
    for d in sorted(given):
        some = [t for (t,) in conn.execute(f"SELECT {text} FROM {source} WHERE p.document_id=? AND p.page_no > 1 ORDER BY p.page_no LIMIT 20", (d,))]
        first = _item_first(some or [t for x, _n, t in listed if x == d])
        for _d, n, t in (x for x in listed if x[0] == d):
            rows = rows_of(t, asked, first)
            found.setdefault(d, []).extend(Row(d, n, number, name, _how(number, name, lines)) for number, name in rows)
            if not rows:
                unread.setdefault(d, []).append(n)
    return _told(asked, names, found, unread)


def _told(asked: tuple[list[str], list[str]], names: dict[str, str], found: dict[str, list[Row]], unread: dict[str, list[int]]) -> Found:
    parts, pages = [], {}
    for d in sorted({*found, *unread}, key=lambda d: names.get(d) or d):
        rows = found.get(d, [])
        mine = [r for r in rows if r.how]
        rest = [r for r in rows if not r.how]
        parts.append(f"{names.get(d) or d} | document {d} | {len(rows)} row(s) for the item, {len(mine)} of them touch the letter")
        parts += [f"- page {r.page} | {r.number} | {r.name} | {r.how}" for r in mine[:_SHOWN]]
        if len(mine) > _SHOWN:
            parts.append(f"- and {len(mine) - _SHOWN} more that touch the letter")
        if rest:
            parts.append(f"- {len(rest)} other(s) that the letter does not name, on page(s) {', '.join(str(n) for n in sorted({r.page for r in rest})[:12])}")
        if d in unread:
            parts.append(f"- the item also stands on page(s) {', '.join(map(str, unread[d][:12]))}, and code could not read the row there: open them")
        pages |= {(d, r.page): _shown(names.get(d) or d, r.page) for r in mine if r.how == NAMED}
    item = " / ".join([*asked[0], *(f"KM {x}" for x in asked[1])])
    head = (f"WHERE THE VENDOR LISTS HELD NAME THE COMPANIES OF THIS LETTER, FOR ITEM {item} (read by code from the rows of that item in every list; it does not say which list is in force or "
            "that a company is acceptable). Look at every list for every company of the letter, also under another vendor number, and open the page before you decide on it: limits and remarks stand there. "
            "A company that stands on one list and not on another is a matter of its own. For a company of the letter without a row here, search its name with find_words before you say that it is on no list.")  # fmt: skip
    return Found("\n".join([head, *parts]), pages)


def unopened(found: Found, opened: set[tuple[str, int]]) -> str:
    """What a person has to compare, when the AI decided without a page that names a company of the letter."""
    left: list[Any] = [name for at, name in found.pages.items() if at not in opened]
    return UNOPENED.format(pages="; ".join(left[:12]) + (f" and {len(left) - 12} more" if len(left) > 12 else "")) if left else ""
