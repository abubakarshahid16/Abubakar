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
_SHORT = re.compile(r"^[ \t]*+(\d{2,5})[ \t]++(?=[^\n]*[A-Za-z]{2})", re.MULTILINE)
_LEAST = 5  # rows on a page of a list; a letter or a specification that names the item has fewer
_ITEMS, _SHOWN, _PAGES = 30, 60, 12
#: How a firm is registered: the name ends there, and a country may stand behind it.
_ENDINGS = frozenset(["CO", "LTD", "LLC", "LLP", "INC", "SPA", "SRL", "SL", "GMBH", "BV", "NV", "SA", "SAS", "AG", "KG", "PLC", "PVT", "PTE", "CORP", "CORPORATION", "COMPANY", "LIMITED", "WLL", "FZE", "FZCO"])
_SMALL = frozenset(["THE", "AND", "OF", "FOR", "AL", "EL", "DE", "LA"])
#: Lines between the beginning of a row and its item, in a list with short and with long numbers; more than that and a row in between was not seen.
_FAR, _FAR_LONG = 5, 12
NAMED = "named in the letter"
NUMBER = "the letter gives this vendor number: compare the names, one of the two may only be written otherwise"
SHORTER = "a name in the letter's table begins like this one: compare"
UNOPENED = "On these pages of the vendor lists held a company of this letter stands under a number that the letter does not give, or the app could not read a row, and the AI did not open them: {pages}. Compare them before you approve."
NOT_ALL = "The letter names more items than the app looks up in the vendor lists. Compare these by hand: {items}."
FAILED = "The app could not look into the vendor lists held. Search each company of the letter there before you approve."
#: Only then "no row names a company of this letter" says something; a schedule names items too.
_ASKS = re.compile(r"\b(?:vendors?|manufacturers?|suppliers?|bidders?)\b", re.IGNORECASE)


class Row(NamedTuple):
    document_id: str
    page: int
    number: str
    name: str
    how: str  # NAMED, NUMBER, SHORTER, or empty: not found in the letter
    known: bool  # the letter gives this vendor number itself


class Found(NamedTuple):
    told: str  # for the writer and the second reader
    pages: dict[tuple[str, int], str]  # the pages where a company of the letter stands under a number that the letter does not give: how a person finds them
    left: tuple[str, ...] = ()  # the items beyond the most, when the letter asks about companies


def items(text: str) -> tuple[list[str], list[str]]:
    """The item numbers and the item codes a letter or its attachment asks about."""
    return list(dict.fromkeys(m[1] for m in _ITEM.finditer(text))), list(dict.fromkeys(m[1] for m in _ASKED.finditer(text)))


def _plain(text: str) -> list[str]:
    joined = re.sub(r"\b([A-Z])\.[ ]?(?=[A-Z]\b)", r"\1", text.upper()).replace("'", "")  # "S.P.A" is one word
    return re.findall(r"[^\W_]+", joined)


def words(name: str) -> list[str]:
    """What tells a company from others: its first three words, up to its legal ending."""
    out: list[str] = []
    for w in _plain(name):
        if w in _ENDINGS and out:
            break
        if w not in _SMALL and w not in _ENDINGS:
            out.append(w)
    return out[:3]


def _in_a_row(line: str) -> str:
    return f" {' '.join(w for w in _plain(line) if w not in _SMALL and w not in _ENDINGS)} "


def _item_first(pages: list[str]) -> int:
    """Above 0: in this list the item stands before the vendor. By how its pages begin and end, for in the middle both orders look alike."""
    votes = 0
    for text in pages:
        marks = sorted([(m.start(), 1) for m in _ITEM.finditer(text)] + [(m.start(), -1) for m in _LONG.finditer(text)])
        if marks:
            votes += marks[0][1] - marks[-1][1]
    return votes


def _company(text: str) -> str:
    """The name behind a vendor number: the first line there with a word in it."""
    line = next((x for x in text.split("\n") if re.search(r"[A-Za-z]{2}", x)), "")
    return " ".join(line.split())[:90]


def rows_of(text: str, asked: tuple[list[str], list[str]], item_first: bool | None) -> tuple[list[tuple[str, str]], bool]:
    """((vendor number, name) of each row of this page that holds one of the items, whether there is an item whose row could not be read).
    `item_first`: None when nothing shows the order; then no row is guessed."""
    out, unread = [], False
    vendors = list(_LONG.finditer(text))
    marks = list(_ITEM.finditer(text))
    for m in marks:
        if m[1] not in asked[0]:
            continue
        if item_first is None:
            mine = None
        elif item_first:
            until = next((x.start() for x in marks if x.start() > m.start()), len(text))
            mine = next((v for v in vendors if m.end() <= v.start() < until), None)
        else:
            mine = next((v for v in reversed(vendors) if v.end() <= m.start()), None)
            if mine and text.count("\n", mine.end(), m.start()) > _FAR_LONG:
                mine = None
        if mine and _company(text[mine.end() :]):
            out.append((mine[1], _company(text[mine.end() :])))
        else:
            unread = True  # the row runs over the page's edge
    starts = list(_SHORT.finditer(text))
    for m in (m for m in _CODE.finditer(text) if m[1] in asked[1]):
        mine = next((v for v in reversed(starts) if v.end() <= m.start()), None)
        if mine and text.count("\n", mine.end(), m.start()) <= _FAR:
            out.append((mine[1], _company(text[mine.end() :])))
        else:
            unread = True
    return list(dict.fromkeys(out)), unread


def _cells(lines: list[tuple[str, str]]) -> frozenset[str]:
    """What stands in the cells of the letter's table."""
    return frozenset(_in_a_row(cell).strip() for line, _row in lines if "|" in line for cell in line.split("|"))


def _how(number: str, name: str, lines: list[tuple[str, str]], cells: frozenset[str]) -> tuple[str, bool]:
    """(how the letter names this company, whether it gives this list's number for it)."""
    mine, there = words(name), re.compile(rf"(?<![\d.,]){number}(?![\d.,]\d|\d)")
    # a short number is one only in a table's row or alone on its line, for elsewhere it is a year, a page or a number of days
    given = any(there.search(line) and (len(number) == 8 or "|" in line or line.strip() == number) for line, _row in lines)
    by_number = [row for line, row in lines if there.search(line) and (len(number) == 8 or "|" in line)]
    if len(mine) > 1 and any(f" {' '.join(mine)} " in row for _line, row in lines):
        return NAMED, given
    if len(mine) == 1 and len(mine[0]) > 2 and any(re.search(rf"\b(?:{mine[0]}|{mine[0].capitalize()})\b", line) for line, _row in lines):
        return NAMED, given  # one word is a name only with a capital: "the pipe is steel" names nobody
    if any(f" {' '.join(mine[:2])} " in row for row in by_number if mine):
        return NAMED, True
    if by_number:  # never "another name": a typing error, a badly read list or a table with one cell a line looks the same
        return NUMBER, True
    if any(len(cell) > 4 and f"{' '.join(mine)} ".startswith(f"{cell} ") for cell in cells):
        return SHORTER, False
    return "", False


def _shown(name: str, page: int) -> str:
    return f"{name}, page {page}"


def look(conn, letter: str, readable: frozenset[str], gate: Callable[[frozenset[str]], frozenset[str]], leave_out: frozenset[str] = frozenset(), came: dict[str, str] | None = None) -> Found:
    """Every row of the letter's items in the lists held. `letter`: its own words with those of its attachments; `leave_out`: the project's letters and
    the contractor's papers, for its table is no list of COMPANY; `came`: with which letter of COMPANY a list came, for the reader of the line."""
    every = items(letter)
    asked = (every[0][:_ITEMS], every[1][:_ITEMS])
    if not any(asked):
        return Found("", {})
    left = [*every[0][_ITEMS:], *(f"KM {x}" for x in every[1][_ITEMS:])]
    nothing = Found(_not_looked_up(left), {}, tuple(left) if _ASKS.search(letter) else ())
    text = "COALESCE(p.text, '') || char(10) || COALESCE(o.text, '')"
    source = "pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id AND o.page_no = p.page_no AND o.error IS NULL"
    ids = json.dumps(sorted(readable - leave_out))
    like = [f"%{x}%" for x in asked[0]] + [f"%KM%{x}%" for x in asked[1]]
    hits = rows_at_once(conn, f"SELECT p.document_id, p.page_no, {text} FROM {source} WHERE p.document_id IN (SELECT value FROM json_each(?)) AND ("
                        + " OR ".join([f"{text} LIKE ?"] * len(like)) + ") ORDER BY p.document_id, p.page_no", (ids, *like))  # fmt: skip
    # the last page of a list has few rows, so the pages beside it count too
    beside = rows_at_once(conn, f"SELECT p.document_id, p.page_no, {text} FROM json_each(?) j JOIN {source} WHERE p.document_id = json_extract(j.value, '$[0]') "
                          "AND p.page_no BETWEEN json_extract(j.value, '$[1]') - 1 AND json_extract(j.value, '$[1]') + 1", (json.dumps([(d, n) for d, n, _t in hits]),)) if hits else []  # fmt: skip
    full = {(d, n) for d, n, t in beside if max(len(set(_LONG.findall(t))), len(_CODE.findall(t))) >= _LEAST}
    listed = [(d, n, t) for d, n, t in hits if full & {(d, n - 1), (d, n), (d, n + 1)}]
    given = gate(frozenset(d for d, _n, _t in listed)) if listed else frozenset()
    listed = [x for x in listed if x[0] in given]
    if not listed:
        return nothing
    names = {d: a or b for d, a, b in conn.execute("SELECT id, display_name, filename FROM documents WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(given)),))}
    lines = [(x, _in_a_row(x)) for x in letter.split("\n") if x.strip()]
    cells = _cells(lines)
    found: dict[str, list[Row]] = {}
    unread: dict[str, list[int]] = {}
    for d in sorted(given):
        some = [t for (t,) in conn.execute(f"SELECT {text} FROM {source} WHERE p.document_id=? ORDER BY p.page_no LIMIT 20", (d,))]
        votes = _item_first(some[1:]) or _item_first([t for x, _n, t in listed if x == d]) or _item_first(some)
        first = votes > 0 if votes else None
        for _d, n, t in (x for x in listed if x[0] == d):
            rows, missed = rows_of(t, asked, first)
            found.setdefault(d, []).extend(Row(d, n, number, name, *_how(number, name, lines, cells)) for number, name in rows)
            if missed:
                unread.setdefault(d, []).append(n)
    if not any(r.how for rows in found.values() for r in rows) and not _ASKS.search(letter):
        return nothing
    return _told(asked, left, {d: f"{n}{f' ({came[d]})' if came and d in came else ''}" for d, n in names.items()}, found, unread)


def _not_looked_up(left: list[str]) -> str:
    return f"NOT looked up in the vendor lists by code, because the letter names more than {_ITEMS} items: {', '.join(left)}" if left else ""


def _numbers(pages: set[int]) -> str:
    more = len(pages) - _PAGES
    return ", ".join(map(str, sorted(pages)[:_PAGES])) + (f" and {more} more" if more > 0 else "")


def _told(asked: tuple[list[str], list[str]], left: list[str], names: dict[str, str], found: dict[str, list[Row]], unread: dict[str, list[int]]) -> Found:
    parts, pages = [], {}
    for d in sorted({*found, *unread}, key=lambda d: names.get(d) or d):
        rows = found.get(d, [])
        mine = [r for r in rows if r.how]
        rest = [r for r in rows if not r.how]
        parts.append(f"{names.get(d) or d} | document {d} | {len(rows)} row(s) for the item, {len(mine)} of them touch the letter")
        parts += [f"- page {r.page} | {r.number} | {r.name} | {r.how}{'' if r.known else ', which does not give this number'}" for r in mine[:_SHOWN]]
        if len(mine) > _SHOWN:
            parts.append(f"- and {len(mine) - _SHOWN} more that touch the letter")
        if rest:
            parts.append(f"- {len(rest)} other(s) whose name code did not find in the letter, on page(s) {_numbers({r.page for r in rest})}")
        if d in unread:
            parts.append(f"- the item also stands on page(s) {_numbers(set(unread[d]))}, and code could not read every row there: open them")
        pages |= {(d, r.page): _shown(names.get(d) or d, r.page) for r in mine if r.how == NAMED and not r.known} | {(d, n): _shown(names.get(d) or d, n) for n in unread.get(d, [])}
    item = " / ".join([*asked[0], *(f"KM {x}" for x in asked[1])])
    head = (f"WHERE THE VENDOR LISTS HELD NAME THE COMPANIES OF THIS LETTER, FOR ITEM {item} (read by code from the rows of that item in every list; it does not say which list is in force or "
            "that a company is acceptable). Look at every list for every company of the letter, also under another vendor number, and open the page before you decide on it: limits and remarks stand there. "
            "A company that stands on one list and not on another is a matter of its own. For a company of the letter without a row here, search its name with find_words before you say that it is on no list.")  # fmt: skip
    if left:
        parts.append(_not_looked_up(left))
    return Found("\n".join([head, *parts]), pages, tuple(left))


def unopened(found: Found, opened: set[tuple[str, int]]) -> str:
    """What a person has to compare, when the AI decided without a page that names a company of the letter."""
    left: list[Any] = [name for at, name in found.pages.items() if at not in opened]

    def short(some: Any) -> str:
        return "; ".join(some[:12]) + (f" and {len(some) - 12} more" if len(some) > 12 else "")

    return " ".join([*([UNOPENED.format(pages=short(left))] if left else []), *([NOT_ALL.format(items=short(found.left))] if found.left else [])])
